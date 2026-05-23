import tree_sitter_c
from tree_sitter import Language, Parser

C_LANGUAGE = Language(tree_sitter_c.language())
parser = Parser(C_LANGUAGE)

def get_loop_variable(for_node):
    """
    Extract the loop variable name from a for_statement node.
    e.g. for (int i = 0; ...) -> returns 'i'
    """
    for child in for_node.children:
        if child.type == 'declaration':
            for subchild in child.children:
                if subchild.type == 'init_declarator':
                    for token in subchild.children:
                        if token.type == 'identifier':
                            return token.text.decode()
    return None


def get_enclosing_loops(root_node, target_line):
    """
    Find all for_statement and while_statement nodes containing target line.
    Returns them outermost to innermost.
    """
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
    Look for pattern: var = var->field inside a loop body.
    Returns (var_name, field_name) if found, None otherwise.
    """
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
    """
    Extract indices from a subscript_expression node.
    arr[i][j] -> returns ['i', 'j']
    """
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
    """
    Find outermost subscript_expression nodes on the target line.
    """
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


def analyze_file(filepath, hot_lines):
    """
    Given a source file and list of hot lines,
    return structural analysis for each hot line.
    """
    with open(filepath, 'r') as f:
        source = f.read().encode()

    tree = parser.parse(source)
    root = tree.root_node

    results = []

    for entry in hot_lines:
        line = entry['line']

        # Find enclosing loops (for and while)
        loops = get_enclosing_loops(root, line)

        # Check for pointer chasing in enclosing loops
        pointer_chase = None
        for loop in loops:
            result = find_pointer_chase(loop)
            if result:
                pointer_chase = result
                break

        # Find subscript expressions on this line
        subscripts = find_subscript_on_line(root, line)
        loop_vars = [get_loop_variable(l) for l in loops
                     if l.type == 'for_statement']

        if subscripts:
            for subscript in subscripts:
                indices = get_subscript_indices(subscript)
                results.append({
                    'file': filepath,
                    'line': line,
                    'd1mr': entry['d1mr'],
                    'dlmr': entry['dlmr'],
                    'loop_vars': loop_vars,
                    'indices': indices,
                    'source': subscript.text.decode(),
                    'pointer_chase': pointer_chase
                })
        else:
            # Hot line with no subscript - could be pointer chasing
            results.append({
                'file': filepath,
                'line': line,
                'd1mr': entry['d1mr'],
                'dlmr': entry['dlmr'],
                'loop_vars': loop_vars,
                'indices': [],
                'source': None,
                'pointer_chase': pointer_chase
            })

    return results


if __name__ == "__main__":
    from cachegrind_parser import parse_annotated_output

    hot_lines = parse_annotated_output('annotated_ll.txt')
    print("Hot lines:", hot_lines)

    results = analyze_file('test/linked_list.c', hot_lines)
    for r in results:
        print(r)