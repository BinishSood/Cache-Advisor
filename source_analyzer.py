import re
import os
import tree_sitter_c
import tree_sitter_cpp
from tree_sitter import Language, Parser

C_LANGUAGE = Language(tree_sitter_c.language())
parser = Parser(C_LANGUAGE)

CPP_LANGUAGE = Language(tree_sitter_cpp.language())
cpp_parser = Parser(CPP_LANGUAGE)


def get_parser(filepath):
    """Return the right parser based on file extension."""
    if filepath.endswith(('.cpp', '.cc', '.cxx', '.hpp', '.h')):
        return cpp_parser
    return parser


def get_loop_variable(for_node):
    for child in for_node.children:
        # Style 1: for (int i = 0; ...) — declaration in init
        if child.type == 'declaration':
            for subchild in child.children:
                if subchild.type == 'init_declarator':
                    for token in subchild.children:
                        if token.type == 'identifier':
                            return token.text.decode()
        # Style 2: for (i = 0; ...) — assignment in init
        elif child.type == 'assignment_expression':
            for token in child.children:
                if token.type == 'identifier':
                    return token.text.decode()
    return None


def get_enclosing_loops(root_node, target_line):
    enclosing = []

    def walk(node):
        if node.type in ('for_statement', 'while_statement'):
            start = node.start_point[0] + 1
            end = node.end_point[0] + 1
            if start <= target_line <= end:
                enclosing.append(node)
        for child in node.children:
            walk(child)

    walk(root_node)
    return enclosing


def find_pointer_chase(loop_node):
    def walk(node, depth=0):
        if depth > 0 and node.type in ('for_statement', 'while_statement'):
            return None
        if node.type == 'assignment_expression':
            children = [c for c in node.children if c.type != '=']
            if len(children) == 2:
                left, right = children
                if (left.type in ('identifier', 'field_expression') and
                        right.type == 'field_expression'):
                    right_children = [c for c in right.children
                                      if c.type not in ('->', '.')]
                    if len(right_children) == 2:
                        obj = right_children[0]
                        field = right_children[1]

                        if left.type == 'identifier':
                            left_var = left.text.decode()
                        elif left.type == 'field_expression':
                            left_children = [c for c in left.children
                                             if c.type not in ('->', '.')]
                            left_var = left_children[0].text.decode() if left_children else None
                        else:
                            left_var = None

                        if left_var and obj.type == 'identifier' and obj.text.decode() == left_var:
                            return (left_var, field.text.decode())
        for child in node.children:
            result = walk(child, depth + 1)
            if result:
                return result
        return None

    return walk(loop_node)

def find_pointer_chase_tmp(loop_node):
    tmp_assignments = {}

    def collect_tmp(node, depth=0):
        if depth > 0 and node.type in ('for_statement', 'while_statement'):
            return
        if node.type == 'assignment_expression':
            children = [c for c in node.children if c.type != '=']
            if len(children) == 2:
                left, right = children
                if left.type == 'identifier' and right.type == 'field_expression':
                    field_children = [c for c in right.children
                                      if c.type not in ('->', '.')]
                    if len(field_children) == 2:
                        obj, field = field_children
                        if obj.type == 'identifier':
                            tmp_assignments[left.text.decode()] = (obj.text.decode(), field.text.decode())
        for child in node.children:
            collect_tmp(child, depth + 1)

    collect_tmp(loop_node)

    if not tmp_assignments:
        return None

    results = []

    def find_reassign(node, depth=0):
        if depth > 0 and node.type in ('for_statement', 'while_statement'):
            return
        if node.type == 'assignment_expression':
            children = [c for c in node.children if c.type != '=']
            if len(children) == 2:
                left, right = children
                if (left.type == 'identifier' and
                        right.type == 'identifier'):
                    var = left.text.decode()
                    tmp = right.text.decode()
                    if tmp in tmp_assignments:
                        original_var, field = tmp_assignments[tmp]
                        if original_var == var:
                            results.append((var, field))
        for child in node.children:
            find_reassign(child, depth + 1)

    find_reassign(loop_node)
    return results if results else None


def get_subscript_indices(subscript_node):
    indices = []

    def extract(node):
        if node.type == 'subscript_expression':
            extract(node.children[0])
            for child in node.children:
                # C style: direct identifier
                if child.type == 'identifier' and child != node.children[0]:
                    indices.append(child.text.decode())
                # C++ style: subscript_argument_list
                elif child.type == 'subscript_argument_list':
                    for subchild in child.children:
                        if subchild.type == 'identifier':
                            indices.append(subchild.text.decode())

    extract(subscript_node)
    return indices


def find_subscript_on_line(root_node, target_line):
    results = []

    def walk(node):
        if node.type == 'subscript_expression':
            if node.start_point[0] + 1 == target_line:
                results.append(node)
                return
        for child in node.children:
            walk(child)

    walk(root_node)
    return results

def get_array_element_size(root_node, array_name):
    """
    Use tree-sitter AST to find the element type and size of an array.
    Returns size in bytes, or None if not determinable.
    """
    type_sizes = {
        'char': 1, 'short': 2, 'int': 4,
        'long': 8, 'float': 4, 'double': 8,
    }

    def contains_name(node, name):
        """Check if a node subtree contains the array name as an identifier."""
        if node.type == 'identifier' and node.text.decode() == name:
            return True
        for child in node.children:
            if contains_name(child, name):
                return True
        return False

    def walk(node):
        if node.type == 'declaration':
            # Find the type specifier
            type_name = None
            for child in node.children:
                if child.type == 'primitive_type':
                    type_name = child.text.decode().strip()
                    break

            if type_name and type_name in type_sizes:
                # Check if the array name appears anywhere in this declaration
                if contains_name(node, array_name):
                    return type_sizes[type_name]

        for child in node.children:
            result = walk(child)
            if result is not None:
                return result
        return None

    return walk(root_node)


def find_field_access_on_line(root_node, target_line):
    results = []

    def walk(node):
        if node.type == 'field_expression':
            if node.start_point[0] + 1 == target_line:
                children = [c for c in node.children
                            if c.type not in ('.', '->')]
                if len(children) == 2:
                    obj = children[0]
                    field = children[1]
                    if obj.type == 'subscript_expression':
                        sub_children = [c for c in obj.children
                                        if c.type not in ('[', ']')]
                        if len(sub_children) == 2:
                            array_name = sub_children[0].text.decode()
                            index = sub_children[1].text.decode()
                            field_name = field.text.decode()
                            results.append((array_name, index, field_name))
                return
        for child in node.children:
            walk(child)

    walk(root_node)
    return results


def estimate_struct_size(struct_node):
    """
    Estimate struct size by summing field sizes.
    Returns (size, is_approximate) tuple.
    is_approximate is True if any field type was unrecognized.
    """
    type_sizes = {
        'char': 1, 'short': 2, 'int': 4,
        'long': 8, 'float': 4, 'double': 8,
    }
    total = 0
    has_unknown = False

    for child in struct_node.children:
        if child.type == 'field_declaration_list':
            for field in child.children:
                if field.type == 'field_declaration':
                    field_text = field.text.decode()
                    array_match = re.search(r'\[(\d+)\]', field_text)
                    found = False
                    for type_name, size in type_sizes.items():
                        if type_name in field_text:
                            if array_match:
                                total += size * int(array_match.group(1))
                            else:
                                total += size
                            found = True
                            break
                    if not found:
                        has_unknown = True

    if total == 0:
        return None, True
    return total, has_unknown


def find_struct_size(root_node, struct_name):
    """
    Find a struct definition by name and estimate its size.
    Returns (size, is_approximate) or None.
    """
    def walk(node):
        if node.type == 'type_definition':
            type_text = node.text.decode()
            if struct_name in type_text and 'struct' in type_text:
                for child in node.children:
                    if child.type == 'struct_specifier':
                        return estimate_struct_size(child)
        for child in node.children:
            result = walk(child)
            if result is not None:
                return result
        return None

    return walk(root_node)


SKIP_KEYWORDS = {'static', 'const', 'volatile', 'extern', 'register', 'struct', 'unsigned', 'signed'}

def find_array_type(root_node, array_name):
    def walk(node):
        if node.type == 'declaration':
            text = node.text.decode()
            if array_name in text and '[' in text:
                parts = text.strip().split()
                for part in parts:
                    if part not in SKIP_KEYWORDS and part != array_name and '[' not in part:
                        return part
        for child in node.children:
            result = walk(child)
            if result is not None:
                return result
        return None

    return walk(root_node)


def extract_loop_info_from_node(for_node):
    """
    Extract (variable, start, bound, comparator, step) from a for_statement node.
    """
    var = None
    start = '0'
    bound = None
    comparator = '<'
    step = '1'

    for child in for_node.children:
        if child.type == 'declaration':
            for sub in child.children:
                if sub.type == 'init_declarator':
                    tokens = [t for t in sub.children if t.type != '=']
                    if len(tokens) >= 2:
                        var = tokens[0].text.decode()
                        start = tokens[1].text.decode()

        elif child.type == 'assignment_expression':
            operators = [t.type for t in child.children]
            if '+=' in operators or '-=' in operators:
                # Update expression: i += 2
                step_tokens = [t for t in child.children
                               if t.type not in ('identifier', '+=', '-=')]
                if step_tokens:
                    step = step_tokens[0].text.decode()
            else:
                # Init expression: i = 0
                tokens = [t for t in child.children if t.type != '=']
                if len(tokens) >= 2:
                    var = tokens[0].text.decode()
                    start = tokens[1].text.decode()

        elif child.type == 'binary_expression':
            children = [c for c in child.children]
            for c in children:
                if c.type in ('<', '<=', '>', '>='):
                    comparator = c.type
                elif c.type not in ('identifier',) or (var and c.text.decode() != var):
                    bound = c.text.decode()

        elif child.type == 'update_expression':
            step = '1'

    return var, start, bound, comparator, step


def extract_loop_nest(root_node, target_line):
    """
    Extract full loop nest information for tiling.
    """
    loops = get_enclosing_loops(root_node, target_line)
    for_loops = [l for l in loops if l.type == 'for_statement']

    loop_info = []
    for loop in for_loops:
        var, start, bound, comparator, step = extract_loop_info_from_node(loop)
        if var and bound:
            loop_info.append((var, start, bound, comparator, step))

    body_lines = []
    if for_loops:
        innermost = for_loops[-1]
        body_text = innermost.text.decode()
        lines = body_text.split('\n')
        in_body = False
        for line in lines:
            if in_body:
                body_lines.append(line)
            if line.strip().startswith('for') and ')' in line:
                in_body = True

    return loop_info, body_lines


def analyze_files(filepaths, hot_lines):
    """
    Given a list of source files and hot lines,
    analyze each hot line against the correct source file.
    """
    file_trees = {}
    for filepath in filepaths:
        try:
            with open(filepath, 'r') as f:
                source = f.read().encode()
            file_parser = get_parser(filepath)
            tree = file_parser.parse(source)
            file_trees[filepath] = (source, tree)
        except Exception as e:
            print(f"Warning: could not parse {filepath}: {e}")

    # Build set of hot line numbers per file for quick lookup
    hot_line_numbers = {}
    for entry in hot_lines:
        f = entry['file']
        if f not in hot_line_numbers:
            hot_line_numbers[f] = set()
        hot_line_numbers[f].add(entry['line'])

    results = []

    for entry in hot_lines:
        hot_file = entry['file']
        line = entry['line']

        matched_filepath = None
        for filepath in filepaths:
            if os.path.abspath(filepath) == os.path.abspath(hot_file):
                matched_filepath = filepath
                break
            if filepath.endswith(os.path.basename(hot_file)):
                matched_filepath = filepath
                break

        if matched_filepath is None or matched_filepath not in file_trees:
            print(f"Warning: hot line in {hot_file} but source not provided — skipping")
            continue

        source, tree = file_trees[matched_filepath]
        root = tree.root_node

        loops = get_enclosing_loops(root, line)

        # Get hot lines for this file
        this_file_hot_lines = hot_line_numbers.get(hot_file, set())

        # Check pointer chasing only for loops that directly contain a hot line
        pointer_chases = []
        for loop in loops:
            loop_start = loop.start_point[0] + 1
            loop_end = loop.end_point[0] + 1

            loop_has_direct_hot_line = False
            for hot_ln in this_file_hot_lines:
                if not (loop_start <= hot_ln <= loop_end):
                    continue
                is_in_nested = False
                for other_loop in loops:
                    if other_loop == loop:
                        continue
                    other_start = other_loop.start_point[0] + 1
                    other_end = other_loop.end_point[0] + 1
                    if (other_start <= hot_ln <= other_end and
                            loop_start <= other_start and
                            other_end <= loop_end):
                        is_in_nested = True
                        break
                if not is_in_nested:
                    loop_has_direct_hot_line = True
                    break

            if loop_has_direct_hot_line:
                result = find_pointer_chase(loop)
                if result and result not in pointer_chases:
                    pointer_chases.append(result)

                tmp_results = find_pointer_chase_tmp(loop)
                if tmp_results:
                    for r in tmp_results:
                        if r not in pointer_chases:
                            pointer_chases.append(r)

        loop_vars = [get_loop_variable(l) for l in loops
                     if l.type == 'for_statement']

        loop_nest, body_lines = extract_loop_nest(root, line)

        # Check for array[index].field pattern
        field_accesses = find_field_access_on_line(root, line)
        if field_accesses:
            for array_name, index, field_name in field_accesses:
                array_type = find_array_type(root, array_name)
                struct_size = None
                size_is_approximate = False
                if array_type:
                    result = find_struct_size(root, array_type)
                    if result:
                        struct_size, size_is_approximate = result

                results.append({
                    'file': matched_filepath,
                    'line': line,
                    'd1mr': entry['d1mr'],
                    'dlmr': entry['dlmr'],
                    'loop_vars': loop_vars,
                    'indices': [index],
                    'source': f"{array_name}[{index}].{field_name}",
                    'pointer_chase': pointer_chases[0] if pointer_chases else None,
                    'pointer_chases': pointer_chases,
                    'struct_info': {
                        'array_name': array_name,
                        'field_name': field_name,
                        'array_type': array_type,
                        'struct_size': struct_size,
                        'size_is_approximate': size_is_approximate
                    },
                    'loop_nest': loop_nest,
                    'body_lines': body_lines,
                    'array_element_sizes': {}
                })
            continue

        # Build element size map using AST for all arrays on this line
        array_element_sizes = {}
        subscripts = find_subscript_on_line(root, line)
        if subscripts:
            #loop order mismatch or tiling
            for subscript in subscripts:
                # Get the array name — walk left until we hit an identifier
                node = subscript
                while node.type == 'subscript_expression':
                    node = node.children[0]
                if node.type == 'identifier':
                    arr_name = node.text.decode()
                    size = get_array_element_size(root, arr_name)
                    if size:
                        array_element_sizes[arr_name] = size

            for subscript in subscripts:
                indices = get_subscript_indices(subscript)
                results.append({
                    'file': matched_filepath,
                    'line': line,
                    'd1mr': entry['d1mr'],
                    'dlmr': entry['dlmr'],
                    'loop_vars': loop_vars,
                    'indices': indices,
                    'source': subscript.text.decode(),
                    'pointer_chase': pointer_chases[0] if pointer_chases else None,
                    'pointer_chases': pointer_chases,
                    'struct_info': None,
                    'loop_nest': loop_nest,
                    'body_lines': body_lines,
                    'array_element_sizes': array_element_sizes
                })
        else:
            #pointer chase
            results.append({
                'file': matched_filepath,
                'line': line,
                'd1mr': entry['d1mr'],
                'dlmr': entry['dlmr'],
                'loop_vars': loop_vars,
                'indices': [],
                'source': None,
                'pointer_chase': pointer_chases[0] if pointer_chases else None,
                'pointer_chases': pointer_chases,
                'struct_info': None,
                'loop_nest': loop_nest,
                'body_lines': body_lines,
                'array_element_sizes': {}
            })

    return results


if __name__ == "__main__":
    from cachegrind_parser import parse_annotated_output

    hot_lines = parse_annotated_output('annotated_struct.txt')
    print("Hot lines:", hot_lines)

    results = analyze_files(['test/struct_access.c'], hot_lines)
    for r in results:
        print(r)