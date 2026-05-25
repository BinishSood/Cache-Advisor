import re
import os
import tree_sitter_c
from tree_sitter import Language, Parser

C_LANGUAGE = Language(tree_sitter_c.language())
parser = Parser(C_LANGUAGE)


def get_loop_variable(for_node):
    for child in for_node.children:
        if child.type == 'declaration':
            for subchild in child.children:
                if subchild.type == 'init_declarator':
                    for token in subchild.children:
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
    def walk(node):
        if node.type == 'assignment_expression':
            children = [c for c in node.children if c.type != '=']
            if len(children) == 2:
                left = children[0]
                right = children[1]
                if (left.type == 'identifier' and
                        right.type == 'field_expression'):
                    right_children = [c for c in right.children
                                      if c.type not in ('->', '.')]
                    if len(right_children) == 2:
                        obj = right_children[0]
                        field = right_children[1]
                        if (obj.type == 'identifier' and
                                obj.text.decode() == left.text.decode()):
                            return (left.text.decode(), field.text.decode())
        for child in node.children:
            result = walk(child)
            if result:
                return result
        return None

    return walk(loop_node)


def get_subscript_indices(subscript_node):
    indices = []

    def extract(node):
        if node.type == 'subscript_expression':
            extract(node.children[0])
            for child in node.children:
                if child.type == 'identifier' and child != node.children[0]:
                    indices.append(child.text.decode())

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


def find_field_access_on_line(root_node, target_line):
    """
    Find array[index].field patterns on the target line.
    Returns list of (array_name, index, field_name) tuples.
    """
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
    """
    type_sizes = {
        'char': 1,
        'short': 2,
        'int': 4,
        'long': 8,
        'float': 4,
        'double': 8,
    }
    total = 0
    for child in struct_node.children:
        if child.type == 'field_declaration_list':
            for field in child.children:
                if field.type == 'field_declaration':
                    field_text = field.text.decode()
                    array_match = re.search(r'\[(\d+)\]', field_text)
                    for type_name, size in type_sizes.items():
                        if type_name in field_text:
                            if array_match:
                                total += size * int(array_match.group(1))
                            else:
                                total += size
                            break
    return total if total > 0 else None


def find_struct_size(root_node, struct_name):
    """
    Find a struct definition by name and estimate its size.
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


def find_array_type(root_node, array_name):
    """
    Find the type of an array variable.
    e.g. 'Item items[N]' -> returns 'Item'
    """
    def walk(node):
        if node.type == 'declaration':
            text = node.text.decode()
            if array_name in text and '[' in text:
                parts = text.strip().split()
                if len(parts) >= 2:
                    return parts[0]
        for child in node.children:
            result = walk(child)
            if result is not None:
                return result
        return None

    return walk(root_node)


def analyze_files(filepaths, hot_lines):
    """
    Given a list of source files and hot lines,
    analyze each hot line against the correct source file.
    """
    # Build a map of filepath -> (source, tree)
    file_trees = {}
    for filepath in filepaths:
        try:
            with open(filepath, 'r') as f:
                source = f.read().encode()
            tree = parser.parse(source)
            file_trees[filepath] = (source, tree)
        except Exception as e:
            print(f"Warning: could not parse {filepath}: {e}")

    results = []

    for entry in hot_lines:
        hot_file = entry['file']
        line = entry['line']

        # Find the matching source file
        matched_filepath = None
        for filepath in filepaths:
            if os.path.abspath(filepath) == os.path.abspath(hot_file):
                matched_filepath = filepath
                break
            if filepath.endswith(os.path.basename(hot_file)):
                matched_filepath = filepath
                break

        if matched_filepath is None or matched_filepath not in file_trees:
            continue

        source, tree = file_trees[matched_filepath]
        root = tree.root_node

        # Rest of analysis — same as before
        loops = get_enclosing_loops(root, line)

        pointer_chase = None
        for loop in loops:
            result = find_pointer_chase(loop)
            if result:
                pointer_chase = result
                break

        loop_vars = [get_loop_variable(l) for l in loops
                     if l.type == 'for_statement']

        # Check for array[index].field pattern
        field_accesses = find_field_access_on_line(root, line)
        if field_accesses:
            for array_name, index, field_name in field_accesses:
                array_type = find_array_type(root, array_name)
                struct_size = None
                if array_type:
                    struct_size = find_struct_size(root, array_type)

                results.append({
                    'file': matched_filepath,
                    'line': line,
                    'd1mr': entry['d1mr'],
                    'dlmr': entry['dlmr'],
                    'loop_vars': loop_vars,
                    'indices': [index],
                    'source': f"{array_name}[{index}].{field_name}",
                    'pointer_chase': None,
                    'struct_info': {
                        'array_name': array_name,
                        'field_name': field_name,
                        'array_type': array_type,
                        'struct_size': struct_size
                    }
                })
            continue

        subscripts = find_subscript_on_line(root, line)
        if subscripts:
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
                    'pointer_chase': pointer_chase,
                    'struct_info': None
                })
        else:
            results.append({
                'file': matched_filepath,
                'line': line,
                'd1mr': entry['d1mr'],
                'dlmr': entry['dlmr'],
                'loop_vars': loop_vars,
                'indices': [],
                'source': None,
                'pointer_chase': pointer_chase,
                'struct_info': None
            })

    return results


if __name__ == "__main__":
    from cachegrind_parser import parse_annotated_output

    hot_lines = parse_annotated_output('annotated_struct.txt')
    print("Hot lines:", hot_lines)

    results = analyze_file('test/struct_access.c', hot_lines)
    for r in results:
        print(r)