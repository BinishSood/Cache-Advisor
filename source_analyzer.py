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


def get_enclosing_for_loops(root_node, target_line):
    """
    Find all for_statement nodes that contain the target line.
    Returns them ordered from outermost to innermost.
    """
    enclosing = []

    def walk(node):
        # tree-sitter lines are 0-indexed, our lines are 1-indexed
        start = node.start_point[0] + 1
        end = node.end_point[0] + 1

        if node.type == 'for_statement':
            if start <= target_line <= end:
                enclosing.append(node)

        for child in node.children:
            walk(child)

    walk(root_node)
    return enclosing


def get_subscript_indices(subscript_node):
    """
    Extract indices from a subscript_expression node.
    arr[i][j] -> returns ['i', 'j']
    Works recursively since arr[i][j] is nested:
    subscript(subscript(arr, i), j)
    """
    indices = []

    def extract(node):
        if node.type == 'subscript_expression':
            # left side might be another subscript_expression
            extract(node.children[0])
            # the index is the child between [ and ]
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
                return  # don't recurse into nested subscripts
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

        # Find enclosing for loops
        loops = get_enclosing_for_loops(root, line)
        loop_vars = [get_loop_variable(l) for l in loops]

        # Find subscript expressions on this line
        subscripts = find_subscript_on_line(root, line)

        for subscript in subscripts:
            indices = get_subscript_indices(subscript)

            results.append({
                'file': filepath,
                'line': line,
                'd1mr': entry['d1mr'],
                'dlmr': entry['dlmr'],
                'loop_vars': loop_vars,       # [outer_var, inner_var]
                'indices': indices,            # [first_index, second_index]
                'source': subscript.text.decode()
            })

    return results


if __name__ == "__main__":
    # Quick test
    from cachegrind_parser import parse_annotated_output

    hot_lines = parse_annotated_output('annotated.txt')
    print("Hot lines:", hot_lines)

    results = analyze_file('matrix.c', hot_lines)
    for r in results:
        print(r)