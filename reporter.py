import re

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
            print(f"    In C/C++, {dims}D arrays are stored row-major, so the leftmost")
            print(f"    index should change slowest (outer loop).")
            print()
            print(f"  {GREEN}{BOLD}Fix:{RESET}")
            print(f"    Change {CYAN}'{finding['source']}'{RESET} to {GREEN}'{fixed}'{RESET}")
            print(f"    or swap your loop order so '{finding['loop_vars'][-1]}' is innermost.")
            print()

            # Multiple arrays disclaimer
            if finding.get('body_lines'):
                body = ' '.join(finding['body_lines'])
                array_accesses = re.findall(r'\w+\[', body)
                if len(array_accesses) > 1:
                    print(f"  {YELLOW}Note: Multiple arrays accessed on this line.")
                    print(f"  Fixing one array's access pattern may affect")
                    print(f"  others. Review all accesses together before")
                    print(f"  applying the fix.{RESET}")
                    print()

            # Tiling suggestion for 2+ loops
            if len(finding['loop_vars']) >= 2 and finding.get('body_lines'):
                from loop_tiler import (get_l1_cache_size, calculate_block_size,
                                        detect_element_size, generate_tiled_code)
                import loop_tiler

                source_code = ''
                try:
                    with open(finding['file'], 'r') as f:
                        source_code = f.read()
                except Exception:
                    pass

                array_names = re.findall(r'(\w+)\[', ' '.join(finding['body_lines']))
                num_arrays = max(len(array_names), 1)
                element_size = detect_element_size(source_code, array_names)
                l1_size = get_l1_cache_size()
                l1_is_default = loop_tiler.PROBED_L1_KB is None
                block_size = calculate_block_size(l1_size, num_arrays, element_size)

                corrected_body = []
                for bl in finding['body_lines']:
                    corrected = bl.replace(finding['source'], fixed)
                    corrected_body.append(corrected)

                loop_nest = finding.get('loop_nest', [])
                if not loop_nest:
                    loop_nest = [(var, '0', 'N', '<', '1') for var in finding['loop_vars']]

                tiled_code = generate_tiled_code(loop_nest, corrected_body, block_size)

                print(f"  {DIM}Tip: After fixing loop order, also consider")
                print(f"  loop tiling for further improvement.")
                print(f"  Here is the tiled version (block size {block_size}):{RESET}")
                print()
                for line in tiled_code.split('\n'):
                    print(f"    {CYAN}{line}{RESET}")
                print()

                if l1_is_default:
                    print(f"  {DIM}Note: Block size calculated assuming L1=32KB (default).")
                    print(f"  Run with --probe-cache for hardware-measured accuracy.{RESET}")
                    print()

            print(f"{DIM}{'='*60}{RESET}\n")

        elif finding['pattern'] == 'pointer_chasing':
            print(f"{RED}{BOLD}[Issue {i}] Pointer Chasing Detected{RESET}")
            print(f"  {YELLOW}{BOLD}File{RESET}  : {finding['file']}")
            print(f"  {YELLOW}{BOLD}Line{RESET}  : {finding['line']}")
            print(f"  {YELLOW}{BOLD}Stats{RESET} : {RED}{finding['dlmr']:,} last-level cache misses{RESET}")
            print()
            print(f"  {MAGENTA}{BOLD}Problem:{RESET}")
            all_chases = finding.get('all_chases',
                                     [(finding['var_name'], finding['field_name'])])
            for var_name, field_name in all_chases:
                print(f"    {CYAN}'{var_name}'{RESET} is updated via "
                      f"{CYAN}'{var_name}->{field_name}'{RESET}")
            print(f"    each iteration. Each pointer may point to a random")
            print(f"    memory location, causing cache misses on every access.")
            print()
            print(f"  {GREEN}{BOLD}Fix:{RESET}")
            print(f"    If traversal is the primary operation, consider")
            print(f"    replacing linked structures with arrays. Sequential")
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

            if finding.get('size_is_approximate'):
                print(f"  {DIM}Note: Struct size is approximate — some field")
                print(f"  types could not be resolved (e.g. typedefs,")
                print(f"  nested structs). Actual size may differ.{RESET}")
                print()

            print(f"  {GREEN}{BOLD}Fix:{RESET}")
            print(f"    Extract {CYAN}'{finding['field_name']}'{RESET} into its own array:")
            print(f"    {GREEN}int {finding['field_name']}s[<size>];{RESET}")
            print(f"    {DIM}// Replace <size> with your array size{RESET}")
            print(f"    Access {GREEN}{finding['field_name']}s[i]{RESET} instead of {CYAN}{finding['source']}{RESET}.")
            print(f"{DIM}{'='*60}{RESET}\n")

        elif finding['pattern'] == 'loop_tiling':
            print(f"{YELLOW}{BOLD}[Issue {i}] Loop Tiling Opportunity{RESET}")
            print(f"  {YELLOW}{BOLD}File{RESET}  : {finding['file']}")
            print(f"  {YELLOW}{BOLD}Line{RESET}  : {finding['line']}")
            print(f"  {YELLOW}{BOLD}Code{RESET}  : {CYAN}{finding['source']}{RESET}")
            print(f"  {YELLOW}{BOLD}Stats{RESET} : {RED}{finding['dlmr']:,} last-level cache misses{RESET}")
            print()
            print(f"  {MAGENTA}{BOLD}Problem:{RESET}")
            print(f"    This loop nest has high cache misses even with")
            print(f"    correct loop order. The working set is too large")
            print(f"    to fit in L1 cache ({finding['l1_size']//1024}KB).")
            print()
            print(f"  {GREEN}{BOLD}Fix — Apply loop tiling with block size {finding['block_size']}:{RESET}")
            print()
            for line in finding['tiled_code'].split('\n'):
                print(f"    {CYAN}{line}{RESET}")
            print()

            if finding.get('l1_is_default'):
                print(f"  {DIM}Note: Block size calculated assuming L1=32KB (default).")
                print(f"  Run with --probe-cache for hardware-measured accuracy.{RESET}")
                print()
            if finding.get('element_size_is_default'):
                print(f"  {DIM}Note: Could not detect array element type.")
                print(f"  Block size assumes int (4 bytes). If your array uses")
                print(f"  a larger type like double (8 bytes), the block size")
                print(f"  may be too large. Use --element-size 8 to override.{RESET}")
                print()

            print(f"{DIM}{'='*60}{RESET}\n")


if __name__ == "__main__":
    from cachegrind_parser import parse_annotated_output
    from source_analyzer import analyze_files
    from pattern_detector import detect_patterns

    hot_lines = parse_annotated_output('annotated.txt')
    analyses = analyze_files(['matrix.c'], hot_lines)
    findings = detect_patterns(analyses)
    report(findings)