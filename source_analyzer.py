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
    """
    Detect direct pointer chasing: 'node = node->next' within a loop.
    Returns (var_name, field_name) or None.
    """
    def walk(node, depth=0):
        if depth > 0 and node.type in ('for_statement', 'while_statement'):
            return None
        if node.type == 'assignment_expression':
            children = [c for c in node.children if c.type != '=']
            if len(children) == 2:
                left, right = children
                # Pattern: identifier = field_expression
                # e.g.    node      = node->next
                if (left.type == 'identifier' and
                        right.type == 'field_expression'):
                    right_children = [c for c in right.children
                                      if c.type not in ('->', '.')]
                    if len(right_children) == 2:
                        obj, field = right_children
                        if (obj.type == 'identifier' and
                                obj.text.decode() == left.text.decode()):
                            return (left.text.decode(), field.text.decode())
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
                        if re.search(rf'\b{type_name}\b', field_text):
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
    Handles two forms:
      1. typedef struct { ... } Name;   (type_definition node)
      2. struct Name { ... };           (struct_specifier with named type_identifier)
    Returns (size, is_approximate) or None.
    """
    def walk(node):
        # Form 1: typedef struct { ... } Name;
        if node.type == 'type_definition':
            type_text = node.text.decode()
            if struct_name in type_text and 'struct' in type_text:
                for child in node.children:
                    if child.type == 'struct_specifier':
                        return estimate_struct_size(child)

        # Form 2: struct Name { ... }; — struct_specifier whose first
        # type_identifier child matches the name we are looking for.
        if node.type == 'struct_specifier':
            for child in node.children:
                if child.type == 'type_identifier' and child.text.decode() == struct_name:
                    return estimate_struct_size(node)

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

    Uses tree-sitter named children to cleanly separate the initializer,
    condition, and update clauses, avoiding the previous bug where an update
    expression of the form 'i = i + 1' (no +=) would overwrite the correctly
    parsed init start value.
    """
    var = None
    start = '0'
    bound = None
    comparator = '<'
    step = '1'

    init_node  = for_node.child_by_field_name('initializer')
    cond_node  = for_node.child_by_field_name('condition')
    update_node = for_node.child_by_field_name('update')

    # --- Initializer: 'int i = 0'  or  'i = 0' ---
    if init_node is not None:
        if init_node.type == 'declaration':
            for sub in init_node.children:
                if sub.type == 'init_declarator':
                    tokens = [t for t in sub.children if t.type != '=']
                    if len(tokens) >= 2:
                        var = tokens[0].text.decode()
                        start = tokens[1].text.decode()
        elif init_node.type == 'assignment_expression':
            tokens = [t for t in init_node.children if t.type != '=']
            if len(tokens) >= 2:
                var = tokens[0].text.decode()
                start = tokens[1].text.decode()

    # --- Condition: 'i < N'  or  'i <= N' ---
    if cond_node is not None and cond_node.type == 'binary_expression':
        for c in cond_node.children:
            if c.type in ('<', '<=', '>', '>='):
                comparator = c.type
            elif c.type not in ('identifier',) or (var and c.text.decode() != var):
                bound = c.text.decode()

    # --- Update: 'i++'  or  'i += 2'  or  'i = i + 1' ---
    if update_node is not None:
        if update_node.type == 'update_expression':
            step = '1'
        elif update_node.type == 'assignment_expression':
            operators = [t.type for t in update_node.children]
            if '+=' in operators or '-=' in operators:
                # i += 2  or  i += STEP
                # Skip the loop variable and the operator, take whatever remains.
                step_tokens = [t for t in update_node.children
                               if t.type not in ('+=', '-=')
                               and not (t.type == 'identifier' and var
                                        and t.text.decode() == var)]
                if step_tokens:
                    step = step_tokens[0].text.decode()
            else:
                # i = i + 3  or  i = i - 1  or  i = 3 + i
                # The right-hand side is a binary_expression.
                # Walk its children: skip the loop variable, take the step value.
                rhs = None
                for t in update_node.children:
                    if t.type not in ('identifier', '='):
                        rhs = t
                        break
                if rhs is not None and rhs.type == 'binary_expression':
                    for c in rhs.children:
                        if c.type in ('+', '-'):
                            continue
                        if c.type == 'identifier' and var and c.text.decode() == var:
                            continue
                        # Whatever remains is the step value
                        step = c.text.decode()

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
        # Use the AST body child directly so we never accidentally include
        # the closing brace of the for-loop itself (the text-splitting
        # heuristic that was here before always captured it).
        body_node = innermost.child_by_field_name('body')
        if body_node is not None:
            if body_node.type == 'compound_statement':
                # Braced body: take each statement child, skip the '{' / '}'
                # tokens so we only get the actual statements.
                for child in body_node.children:
                    if child.type in ('{', '}'):
                        continue
                    text = child.text.decode()
                    body_lines.extend(text.splitlines())
            else:
                # Single unbraced statement (e.g. 'sum += arr[i][j];')
                body_lines = body_node.text.decode().splitlines()

    return loop_info, body_lines


def build_file_trees(filepaths):
    """
    Parse each file with the appropriate tree-sitter parser.
    Returns a dict {filepath: (source_bytes, tree)}.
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
    return file_trees


def analyze_files(filepaths, hot_lines):
    """
    Given a list of source files and hot lines,
    analyze each hot line against the correct source file.
    """
    file_trees = build_file_trees(filepaths)

    # Build set of hot line numbers per file for quick lookup
    hot_line_numbers = {}
    for entry in hot_lines:
        f = entry['file']
        if f not in hot_line_numbers:
            hot_line_numbers[f] = set()
        hot_line_numbers[f].add(entry['line'])

    results = []

    # System/library headers (e.g. inlined STL code) can never be
    # provided as source by the user — skip those silently. A hot line
    # in the user's own project that simply wasn't passed as an
    # argument is a different, actionable situation — warn once per
    # distinct missing file, not once per hot line.
    SYSTEM_HEADER_PREFIXES = ('/usr/include', '/usr/lib', '/usr/local/include')
    warned_files = set()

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
            is_system_header = hot_file.startswith(SYSTEM_HEADER_PREFIXES)
            if not is_system_header and hot_file not in warned_files:
                print(f"Warning: hot line in {hot_file} but source not provided — skipping")
                warned_files.add(hot_file)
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
                # Direct pattern: node = node->next
                result = find_pointer_chase(loop)
                if result and result not in pointer_chases:
                    pointer_chases.append(result)
                # Temp-variable pattern: tmp = node->next; node = tmp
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
            # Do NOT continue here — also run subscript analysis so that
            # plain array accesses on the same line (e.g. arr[i][j] alongside
            # structs[k].val) are checked for loop order mismatch and tiling.

        # Build element size map using AST for all arrays on this line.
        # Subscripts that are part of a field access (e.g. the arr[i] inside
        # arr[i].field) are included here; detect_patterns will correctly
        # skip loop_order_mismatch for single-index accesses (len(indices) < 2).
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
        elif not field_accesses:
            # No subscripts and no field accesses — pointer chase only path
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


def find_write_target_on_line(root_node, target_line):
    """
    Find what is being written to on a given line.

    Handles:
        x++           -> ('var', 'x', None)
        x--           -> ('var', 'x', None)
        x += 1        -> ('var', 'x', None)
        x = ...       -> ('var', 'x', None)
        s.field = ... -> ('field', 's', 'field')
        s.field++     -> ('field', 's', 'field')
        p->field = .. -> ('field', 'p', 'field')  (note: p is a pointer here)

    Returns a tuple (kind, base_name, field_name) or None if no
    write target is found on this line.

    'kind' is 'var' for plain variable writes, 'field' for
    struct-field writes (obj.field or obj->field).
    """

    def field_target(node):
        """If node is a field_expression, return (base_name, field_name).

        Handles:
          s.field      -> obj is identifier
          p->field     -> obj is identifier
          arr[0].field -> obj is subscript_expression (base array name used)
          arr[i].field -> obj is subscript_expression
        """
        children = [c for c in node.children if c.type not in ('.', '->')]
        if len(children) == 2:
            obj, field = children
            if field.type != 'field_identifier':
                return None
            if obj.type == 'identifier':
                return obj.text.decode(), field.text.decode()
            # arr[0].field or arr[i].field — extract base array name
            if obj.type == 'subscript_expression':
                base = obj.child_by_field_name('argument')
                if base is not None and base.type == 'identifier':
                    return base.text.decode(), field.text.decode()
        return None

    results = []

    def walk(node):
        if node.start_point[0] + 1 != target_line:
            for child in node.children:
                walk(child)
            return

        # update_expression: x++ / x-- / ++x / --x
        if node.type == 'update_expression':
            for child in node.children:
                if child.type == 'identifier':
                    results.append(('var', child.text.decode(), None))
                if child.type == 'field_expression':
                    ft = field_target(child)
                    if ft:
                        results.append(('field', ft[0], ft[1]))

        # assignment_expression: x = ..., x += ..., s.field = ..., p->field = ...
        if node.type == 'assignment_expression':
            children = [c for c in node.children
                        if c.type not in ('=', '+=', '-=', '*=', '/=', '|=', '&=', '^=')]
            if children:
                lhs = children[0]
                if lhs.type == 'identifier':
                    results.append(('var', lhs.text.decode(), None))
                if lhs.type == 'field_expression':
                    ft = field_target(lhs)
                    if ft:
                        results.append(('field', ft[0], ft[1]))

        # call_expression: atomic method calls like hits.fetch_add(1),
        # hits.store(0), hits.exchange(5) — these all write to the object.
        if node.type == 'call_expression':
            func = node.child_by_field_name('function')
            if func is not None and func.type == 'field_expression':
                children = [c for c in func.children if c.type not in ('.', '->')]
                if len(children) == 2:
                    obj, method = children
                    if (obj.type == 'identifier' and
                            method.type == 'field_identifier' and
                            method.text.decode() in {
                                'fetch_add', 'fetch_sub', 'fetch_and',
                                'fetch_or', 'fetch_xor', 'store',
                                'exchange', 'compare_exchange_weak',
                                'compare_exchange_strong',
                            }):
                        results.append(('var', obj.text.decode(), None))

        for child in node.children:
            walk(child)

    walk(root_node)

    # Prefer field writes (struct field accesses) over plain variable
    # writes — a loop-counter increment (i++) on the same line as the
    # actual statement of interest (d.a++) shouldn't shadow it.
    for r in results:
        if r[0] == 'field':
            return r

    # Among plain var writes, prefer the one that isn't a loop counter.
    # Loop counters are typically single-char variables (i, j, k) that appear
    # in the for-update (i++) on the same line as the actual write of interest.
    # Get the enclosing loop variable to exclude it.
    loop_vars = set()
    loops = get_enclosing_loops(root_node, target_line)
    for loop in loops:
        v = get_loop_variable(loop)
        if v:
            loop_vars.add(v)

    non_loop = [r for r in results if r[0] == 'var' and r[1] not in loop_vars]
    if non_loop:
        return non_loop[0]

    return results[0] if results else None


TYPE_SIZES = {
    'char': 1, 'short': 2, 'int': 4,
    'long': 8, 'float': 4, 'double': 8,
}


def get_field_size(field_decl_node):
    """
    Given a field_declaration node, return its size in bytes.
    Returns (size, is_approximate).
    """
    text = field_decl_node.text.decode()

    # Find a recognized primitive type (longest match wins, e.g.
    # "long" vs "long long" — keep simple: just sum known keywords
    # that map to a base size, take the largest as the base type).
    base_size = None
    for type_name, size in TYPE_SIZES.items():
        if re.search(rf'\b{type_name}\b', text):
            if base_size is None or size > base_size:
                base_size = size

    if base_size is None:
        return None, True

    # Check for array: field[N]
    array_match = re.search(r'\[(\d+)\]', text)
    if array_match:
        return base_size * int(array_match.group(1)), False

    # Check for pointer: pointers are 8 bytes on x86_64
    if '*' in text:
        return 8, False

    return base_size, False


def _extract_field_identifiers(field_decl_node):
    """
    Recursively find field_identifier nodes within a field_declaration,
    handling array_declarator, pointer_declarator, and comma-separated
    declarators (int a, b;).
    """
    names = []

    def walk(node):
        if node.type == 'field_identifier':
            names.append(node.text.decode())
            return
        # Don't descend into nested struct/union definitions —
        # only into declarator wrappers
        if node.type in ('field_declaration_list',):
            return
        for child in node.children:
            walk(child)

    walk(field_decl_node)
    return names


def get_struct_kind(struct_specifier_node):
    """
    Returns 'struct' or 'class' depending on the node type.
    """
    return 'class' if struct_specifier_node.type == 'class_specifier' else 'struct'


def get_field_types(struct_specifier_node):
    """
    Given a struct_specifier or class_specifier node, return a dict
    mapping field_name -> type_string (the declared type, as written
    in source, e.g. 'volatile long', 'int', 'char *').

    Extracts the type from the AST type node rather than stripping the
    field name from raw declaration text, so comma-separated declarations
    like 'volatile long a, b;' are handled correctly.
    """
    field_types = {}

    for child in struct_specifier_node.children:
        if child.type != 'field_declaration_list':
            continue
        for field in child.children:
            if field.type != 'field_declaration':
                continue

            names = _extract_field_identifiers(field)

            # Collect all type-specifier children (there can be more than one,
            # e.g. 'volatile long' has a type_qualifier node AND a primitive_type
            # node). Stop before any declarator or punctuation node.
            DECLARATOR_TYPES = {
                'field_identifier', 'pointer_declarator', 'array_declarator',
                'field_declarator_list', 'field_declaration_list', ';',
            }
            type_parts = []
            for fc in field.children:
                if fc.type in DECLARATOR_TYPES:
                    break
                type_parts.append(fc.text.decode().strip())

            type_str = ' '.join(type_parts).strip()

            for name in names:
                field_types[name] = type_str

    return field_types

    return field_types


def get_struct_field_offsets(struct_specifier_node):
    """
    Given a struct_specifier node (the 'struct Name { ... }' part),
    compute the byte offset of each field, in declaration order,
    applying standard C alignment rules (each field aligned to
    min(field_size, 8) bytes, matching typical x86-64 ABI behaviour).

    Returns a dict: {field_name: (offset, size)}.
    Returns None if the struct contains a field whose size couldn't
    be determined (unknown type, nested struct, etc).
    """
    offsets = {}
    current_offset = 0

    for child in struct_specifier_node.children:
        if child.type != 'field_declaration_list':
            continue
        for field in child.children:
            if field.type != 'field_declaration':
                continue

            size, is_approx = get_field_size(field)
            if size is None:
                return None  # bail — unknown field type makes offsets unreliable

            # Alignment: each field is aligned to min(field_size, 8).
            # For arrays, align on the element size (capped at 8).
            align = min(size, 8)
            if align > 1:
                remainder = current_offset % align
                if remainder:
                    current_offset += align - remainder

            # Find the field name(s) — a single declaration can declare
            # multiple fields: "int a, b;". Field identifiers may be
            # direct children, or nested inside array_declarator /
            # pointer_declarator (e.g. "char pad[56];" or "int *p;").
            field_names = _extract_field_identifiers(field)

            for name in field_names:
                offsets[name] = (current_offset, size)
                current_offset += size

    return offsets


def find_struct_definition_for_variable(root_node, var_name):
    """
    Find the struct_specifier node that defines the type of `var_name`.

    Handles three declaration styles:
      1. struct data { ... } d;          (anonymous struct, instance declared inline)
      2. typedef struct { ... } data_t;
         data_t d;                        (typedef'd struct, instance declared separately)
      3. struct data { ... };             (struct defined separately)
         struct data *d;  /  struct data d;   (variable refers to it by name,
                                                 possibly via pointer)

    Returns the struct_specifier node, or None if not found.
    """
    # Style 1: declaration containing both struct_specifier and the variable name
    result = _find_inline_struct_decl(root_node, var_name)
    if result:
        return result

    # Style 3: declaration is "struct <Name> [*]var;" — find <Name>'s
    # separately-defined struct_specifier (with a field list)
    struct_name = _find_referenced_struct_name(root_node, var_name)
    if struct_name:
        result = _find_named_struct_definition_by_struct_name(root_node, struct_name)
        if result:
            return result

    # Style 2: find var_name's type, then find that type's struct definition
    type_name = _find_variable_type(root_node, var_name)
    if type_name:
        result = _find_named_struct_definition(root_node, type_name)
        if result:
            return result
        # Not a typedef — maybe "Data d;" where Data is a class/struct
        # defined directly (e.g. "class Data { ... };")
        result = _find_named_struct_definition_by_struct_name(root_node, type_name)
        if result:
            return result

    return None


def _find_referenced_struct_name(node, var_name):
    """
    Find declarations like "struct data *d;" or "struct data d;" where
    d is declared via a reference to a named struct (not an inline
    definition). Returns the struct name ('data') or None.
    """
    if node.type == 'declaration':
        struct_name = None
        has_var = False
        for child in node.children:
            if child.type == 'struct_specifier':
                # Only a reference (no field list) — get the name
                has_field_list = any(c.type == 'field_declaration_list'
                                      for c in child.children)
                if not has_field_list:
                    for c in child.children:
                        if c.type == 'type_identifier':
                            struct_name = c.text.decode()
            # var_name might be a direct identifier, or nested inside
            # pointer_declarator (e.g. "*d")
            if _node_declares_identifier(child, var_name):
                has_var = True

        if struct_name and has_var:
            return struct_name

    for child in node.children:
        result = _find_referenced_struct_name(child, var_name)
        if result:
            return result
    return None


def _is_static_declaration(node):
    """Check if a 'declaration' node has a 'static' storage class specifier."""
    for child in node.children:
        if child.type == 'storage_class_specifier' and child.text.decode().strip() == 'static':
            return True
    return False


def find_global_var_info(root_node, var_name):
    """
    Find a variable declaration with static storage duration by name and
    return (type_str, size). This includes:
      - true file-scope globals (direct children of the translation unit)
      - 'static' local variables declared inside a function body

    Both categories live in the same .data/.bss memory class and persist
    for the program's lifetime, so both can genuinely participate in
    cross-thread false sharing. Ordinary automatic/stack locals (loop
    counters, regular local variables) are deliberately excluded — they
    live on a per-call stack frame and cannot be the same memory across
    threads or calls, even if they share a name with something else.

    e.g. 'volatile long g_hits;' -> ('volatile long', 8)
    e.g. 'static long counter;' (inside a function) -> ('static long', 8)
    Returns (None, None) if not found, or type not recognized.
    """
    DECLARATOR_TYPES = {'identifier', 'pointer_declarator', 'array_declarator',
                        'init_declarator', ';'}

    def extract_type_and_size(node):
        type_parts = []
        for child in node.children:
            if child.type in DECLARATOR_TYPES:
                break
            type_parts.append(child.text.decode().strip())
        type_str = ' '.join(type_parts).strip()

        size = None
        for type_name, sz in TYPE_SIZES.items():
            if re.search(rf'\b{type_name}\b', type_str):
                size = sz
                break

        return type_str, size

    # First: true file-scope globals (direct children of translation unit).
    for node in root_node.children:
        if node.type != 'declaration':
            continue
        has_var = any(_node_declares_identifier(c, var_name)
                      for c in node.children)
        if has_var:
            return extract_type_and_size(node)

    # Second: 'static' local variables anywhere in the file (including
    # inside function bodies). The static check filters out ordinary
    # stack locals — only declarations explicitly marked 'static' match.
    def walk_for_static(node):
        if node.type == 'declaration' and _is_static_declaration(node):
            has_var = any(_node_declares_identifier(c, var_name)
                          for c in node.children)
            if has_var:
                return extract_type_and_size(node)
        for child in node.children:
            result = walk_for_static(child)
            if result is not None:
                return result
        return None

    result = walk_for_static(root_node)
    return result if result else (None, None)


def _node_declares_identifier(node, var_name):
    """Check if node is/contains an identifier matching var_name
    (searching through pointer_declarator and array_declarator wrappers,
    and through init_declarator's 'declarator' field only — never its
    'value' field, so an initializer expression like 'g_total = g_base'
    can't cause 'g_base' to be mistaken for the declared name. Does not
    recurse into nested expressions/blocks)."""
    if node.type == 'identifier':
        return node.text.decode() == var_name
    if node.type in ('pointer_declarator', 'array_declarator'):
        for c in node.children:
            if _node_declares_identifier(c, var_name):
                return True
    if node.type == 'init_declarator':
        declarator = node.child_by_field_name('declarator')
        if declarator is not None:
            return _node_declares_identifier(declarator, var_name)
    return False


def _find_named_struct_definition_by_struct_name(node, struct_name):
    """
    Find a struct_specifier OR class_specifier with a matching name AND a
    field_declaration_list (i.e. the actual definition, not just a reference).
    """
    if node.type in ('struct_specifier', 'class_specifier'):
        has_field_list = False
        name_matches = False
        for c in node.children:
            if c.type == 'field_declaration_list':
                has_field_list = True
            if c.type == 'type_identifier' and c.text.decode() == struct_name:
                name_matches = True
        if has_field_list and name_matches:
            return node

    for child in node.children:
        result = _find_named_struct_definition_by_struct_name(child, struct_name)
        if result:
            return result
    return None


def _find_inline_struct_decl(node, var_name):
    if node.type == 'declaration':
        struct_spec = None
        has_var = False
        for child in node.children:
            if child.type == 'struct_specifier':
                struct_spec = child
            if _node_declares_identifier(child, var_name):
                has_var = True
        if struct_spec is not None and has_var:
            # Make sure struct_specifier actually has a field list (i.e.
            # it's a definition, not just a reference like "struct data d;")
            for c in struct_spec.children:
                if c.type == 'field_declaration_list':
                    return struct_spec

    for child in node.children:
        result = _find_inline_struct_decl(child, var_name)
        if result:
            return result
    return None


def _find_variable_type(node, var_name):
    """Find the declared type name of var_name (for typedef'd structs/classes,
    including pointer declarations like 'data_t *d;')."""
    if node.type == 'declaration':
        type_name = None
        has_var = False
        for child in node.children:
            if child.type == 'type_identifier':
                type_name = child.text.decode()
            if _node_declares_identifier(child, var_name):
                has_var = True
        if type_name and has_var:
            return type_name

    for child in node.children:
        result = _find_variable_type(child, var_name)
        if result:
            return result
    return None


def _find_named_struct_definition(node, type_name):
    """Find a typedef'd struct definition matching type_name."""
    if node.type == 'type_definition':
        text = node.text.decode()
        if type_name in text and 'struct' in text:
            for child in node.children:
                if child.type == 'struct_specifier':
                    for c in child.children:
                        if c.type == 'field_declaration_list':
                            return child

    for child in node.children:
        result = _find_named_struct_definition(child, type_name)
        if result:
            return result
    return None


def _find_function_declarator(node):
    """Walk a function_definition's children to find its function_declarator
    (handles plain functions and functions returning pointers, where the
    declarator is wrapped in an extra pointer_declarator layer)."""
    for c in node.children:
        if c.type == 'function_declarator':
            return c
        if c.type == 'pointer_declarator':
            inner = _find_function_declarator(c)
            if inner is not None:
                return inner
    return None


def _find_function_definition_by_name(root_node, function_name):
    """
    Find a function_definition node whose name matches function_name.
    Searches the whole file recursively. Only matches plain free
    functions (not class member functions / qualified names), which
    covers the common case of pthread/std::thread worker functions.
    """
    def walk(node):
        if node.type == 'function_definition':
            declarator = _find_function_declarator(node)
            if declarator is not None:
                for c in declarator.children:
                    if c.type == 'identifier' and c.text.decode() == function_name:
                        return node
        for child in node.children:
            result = walk(child)
            if result is not None:
                return result
        return None

    return walk(root_node)


def find_all_write_targets_in_function(root_node, function_name):
    """
    Locate a function by name and scan its ENTIRE body (not filtered by
    line number) for write targets — variable increments/assignments,
    struct field writes, and atomic method calls (fetch_add, store, etc).

    This exists for perf rows where the reported source file is a
    library header (e.g. atomic_base.h) because GCC inlined a
    std::atomic method call — the function NAME still correctly
    resolves to the user's code even though the line number doesn't.
    Once the right function is located, the actual write target is
    recovered from the AST instead of trusting perf's misattributed
    file:line.

    Returns a list of (kind, base_name, field_name, line) tuples — one
    per distinct write target found in the function body. Callers
    should only trust the result when exactly one entry is returned;
    more than one means the function writes to multiple locations and
    the specific perf sample can't be unambiguously attributed to one
    of them.
    """
    func_node = _find_function_definition_by_name(root_node, function_name)
    if func_node is None:
        return []

    body = None
    for c in func_node.children:
        if c.type == 'compound_statement':
            body = c
            break
    if body is None:
        return []

    results = []

    def field_target(node):
        children = [c for c in node.children if c.type not in ('.', '->')]
        if len(children) == 2:
            obj, field = children
            if field.type != 'field_identifier':
                return None
            if obj.type == 'identifier':
                return obj.text.decode(), field.text.decode()
            if obj.type == 'subscript_expression':
                base = obj.child_by_field_name('argument')
                if base is not None and base.type == 'identifier':
                    return base.text.decode(), field.text.decode()
        return None

    def walk(node):
        line = node.start_point[0] + 1

        if node.type == 'update_expression':
            for child in node.children:
                if child.type == 'identifier':
                    results.append(('var', child.text.decode(), None, line))
                if child.type == 'field_expression':
                    ft = field_target(child)
                    if ft:
                        results.append(('field', ft[0], ft[1], line))

        if node.type == 'assignment_expression':
            children = [c for c in node.children
                        if c.type not in ('=', '+=', '-=', '*=', '/=', '|=', '&=', '^=')]
            if children:
                lhs = children[0]
                if lhs.type == 'identifier':
                    results.append(('var', lhs.text.decode(), None, line))
                if lhs.type == 'field_expression':
                    ft = field_target(lhs)
                    if ft:
                        results.append(('field', ft[0], ft[1], line))

        if node.type == 'call_expression':
            func = node.child_by_field_name('function')
            if func is not None and func.type == 'field_expression':
                children = [c for c in func.children if c.type not in ('.', '->')]
                if len(children) == 2:
                    obj, method = children
                    if (obj.type == 'identifier' and
                            method.type == 'field_identifier' and
                            method.text.decode() in {
                                'fetch_add', 'fetch_sub', 'fetch_and',
                                'fetch_or', 'fetch_xor', 'store',
                                'exchange', 'compare_exchange_weak',
                                'compare_exchange_strong',
                            }):
                        results.append(('var', obj.text.decode(), None, line))

        for child in node.children:
            walk(child)

    walk(body)

    # Deduplicate by (kind, base_name, field_name) — keep the first
    # occurrence if the same target is written via multiple statements.
    seen = {}
    for r in results:
        key = (r[0], r[1], r[2])
        if key not in seen:
            seen[key] = r

    return list(seen.values())


if __name__ == "__main__":
    from cachegrind_parser import parse_annotated_output

    hot_lines = parse_annotated_output('annotated_struct.txt')
    print("Hot lines:", hot_lines)

    results = analyze_files(['test/struct_access.c'], hot_lines)
    for r in results:
        print(r)