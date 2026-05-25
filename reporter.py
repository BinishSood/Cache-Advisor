# ANSI color codes
RED = '\033[91m'
YELLOW = '\033[93m'
GREEN = '\033[92m'
CYAN = '\033[96m'
MAGENTA = '\033[95m'
BOLD = '\033[1m'
DIM = '\033[2m'
RESET = '\033[0m'


def report(findings):
    if not findings:
        print(f"\n{GREEN}{BOLD}✓ No cache inefficiency patterns detected.{RESET}\n")
        return

    print(f"\n{BOLD}{'='*60}{RESET}")
    print(f"{RED}{BOLD}  CACHE ADVISOR — {len(findings)} issue(s) found{RESET}")
    print(f"{BOLD}{'='*60}{RESET}\n")

    for i, finding in enumerate(findings, 1):

        if finding['pattern'] == 'loop_order_mismatch':
            dims = len(finding['indices'])
            correct_indices = sorted(
                finding['indices'],
                key=lambda idx: finding['loop_vars'].index(idx)
                if idx in finding['loop_vars'] else -1
            )
            fixed = finding['source'].split('[')[0] + '[' + ']['.join(correct_indices) + ']'

            print(f"{RED}{BOLD}[Issue {i}] Loop Order Mismatch{RESET}")
            print(f"  {YELLOW}{BOLD}File{RESET}  : {finding['file']}")
            print(f"  {YELLOW}{BOLD}Line{RESET}  : {finding['line']}")
            print(f"  {YELLOW}{BOLD}Code{RESET}  : {CYAN}{finding['source']}{RESET}")
            print(f"  {YELLOW}{BOLD}Stats{RESET} : {RED}{finding['dlmr']:,} last-level cache misses{RESET}")
            print()
            print(f"  {MAGENTA}{BOLD}Problem:{RESET}")
            print(f"    '{finding['inner_var']}' is the inner loop variable but appears")
            print(f"    in the leftmost index of {CYAN}'{finding['source']}'{RESET}.")
            print(f"    In C, {dims}D arrays are stored row-major, so the leftmost")
            print(f"    index should change slowest (outer loop).")
            print()
            print(f"  {GREEN}{BOLD}Fix:{RESET}")
            print(f"    Change {CYAN}'{finding['source']}'{RESET} to {GREEN}'{fixed}'{RESET}")
            print(f"    or swap your loop order so {YELLOW}'{finding['loop_vars'][-1]}'{RESET} is innermost.")
            print(f"{DIM}{'='*60}{RESET}\n")

        elif finding['pattern'] == 'pointer_chasing':
            print(f"{RED}{BOLD}[Issue {i}] Pointer Chasing Detected{RESET}")
            print(f"  {YELLOW}{BOLD}File{RESET}  : {finding['file']}")
            print(f"  {YELLOW}{BOLD}Line{RESET}  : {finding['line']}")
            print(f"  {YELLOW}{BOLD}Stats{RESET} : {RED}{finding['dlmr']:,} last-level cache misses{RESET}")
            print()
            print(f"  {MAGENTA}{BOLD}Problem:{RESET}")
            print(f"    {CYAN}'{finding['var_name']}'{RESET} is updated via {CYAN}'{finding['var_name']}->{finding['field_name']}'{RESET}")
            print(f"    each iteration. Each node may be at a random memory")
            print(f"    location, causing a cache miss on every access.")
            print()
            print(f"  {GREEN}{BOLD}Fix:{RESET}")
            print(f"    If traversal is the primary operation, consider")
            print(f"    replacing the linked list with an array. Sequential")
            print(f"    array access causes significantly fewer cache misses.")
            print(f"{DIM}{'='*60}{RESET}\n")

        elif finding['pattern'] == 'struct_stride':
            print(f"{RED}{BOLD}[Issue {i}] Large Struct Field Access{RESET}")
            print(f"  {YELLOW}{BOLD}File{RESET}  : {finding['file']}")
            print(f"  {YELLOW}{BOLD}Line{RESET}  : {finding['line']}")
            print(f"  {YELLOW}{BOLD}Code{RESET}  : {CYAN}{finding['source']}{RESET}")
            print(f"  {YELLOW}{BOLD}Stats{RESET} : {RED}{finding['dlmr']:,} last-level cache misses{RESET}")
            print()
            print(f"  {MAGENTA}{BOLD}Problem:{RESET}")
            print(f"    {CYAN}'{finding['array_type']}'{RESET} is {YELLOW}{finding['struct_size']} bytes{RESET} —")
            print(f"    {finding['struct_size'] // 64}x larger than a cache line (64 bytes).")
            print(f"    Accessing only {CYAN}'{finding['field_name']}'{RESET} loads the entire")
            print(f"    struct into cache, wasting most of it.")
            print()
            print(f"  {GREEN}{BOLD}Fix:{RESET}")
            print(f"    Extract {CYAN}'{finding['field_name']}'{RESET} into its own array:")
            print(f"    {GREEN}int {finding['field_name']}s[N];{RESET}")
            print(f"    Access {GREEN}{finding['field_name']}s[i]{RESET} instead of {CYAN}{finding['source']}{RESET}.")
            print(f"{DIM}{'='*60}{RESET}\n")


if __name__ == "__main__":
    from cachegrind_parser import parse_annotated_output
    from source_analyzer import analyze_file
    from pattern_detector import detect_patterns

    hot_lines = parse_annotated_output('annotated.txt')
    analyses = analyze_file('matrix.c', hot_lines)
    findings = detect_patterns(analyses)
    report(findings)