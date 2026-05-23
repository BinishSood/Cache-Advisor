import tree_sitter_c
from tree_sitter import Language, Parser

# Set up the parser
C_LANGUAGE = Language(tree_sitter_c.language())
parser = Parser(C_LANGUAGE)

# A simple C code snippet to parse
code = """
int main() {
    int sum = 0;
    for (int j = 0; j < 1000; j++)
        for (int i = 0; i < 1000; i++)
            sum += arr[i][j];
    return 0;
}
""".encode()

# Parse it
tree = parser.parse(code)

# Print the tree
def print_tree(node, indent=0):
    print("  " * indent + f"{node.type}: '{node.text.decode()}'" if node.child_count == 0 else "  " * indent + node.type)
    for child in node.children:
        print_tree(child, indent + 1)

print_tree(tree.root_node)