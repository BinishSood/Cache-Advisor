def report(findings):
    if not findings:
        print("No cache inefficiency patterns detected.")
        return

    print(f"\n{'='*60}")
    print(f"  CACHE ADVISOR - {len(findings)} issue(s) found")
    print(f"{'='*60}\n")

    for i, finding in enumerate(findings, 1):
        if finding['pattern'] == 'loop_order_mismatch':
            dims = len(finding['indices'])
            correct_order = finding['loop_vars']
            fixed = 'arr[' + ']['.join(correct_order) + ']'

            print(f"[Issue {i}] Loop Order Mismatch")
            print(f"  File : {finding['file']}")
            print(f"  Line : {finding['line']}")
            print(f"  Code : {finding['source']}")
            print(f"  Stats: {finding['dlmr']:,} last-level cache misses")
            print()
            print(f"  Problem:")
            print(f"    '{finding['inner_var']}' is the inner loop variable but appears")
            print(f"    in the leftmost index of '{finding['source']}'.")
            print(f"    In C, {dims}D arrays are stored row-major, so the leftmost")
            print(f"    index should change slowest (outer loop).")
            print()
            print(f"  Fix:")
            print(f"    Change '{finding['source']}' to '{fixed}'")
            print(f"    or swap your loop order so '{finding['outer_var']}' is innermost.")
            print()
            print(f"  Expected improvement: ~16x fewer cache misses")
            print(f"{'='*60}\n")
        elif finding['pattern'] == 'pointer_chasing':
            print(f"[Issue {i}] Pointer Chasing Detected")
            print(f"  File : {finding['file']}")
            print(f"  Line : {finding['line']}")
            print(f"  Stats: {finding['dlmr']:,} last-level cache misses")
            print()
            print(f"  Problem:")
            print(f"    '{finding['var_name']}' is updated via '{finding['var_name']}->{finding['field_name']}'")
            print(f"    each iteration. Each node may be at a random memory")
            print(f"    location, causing a cache miss on every access.")
            print()
            print(f"  Fix:")
            print(f"    If traversal is the primary operation, consider")
            print(f"    replacing the linked list with an array. Sequential")
            print(f"    array access causes ~16x fewer cache misses.")
            print(f"{'='*60}\n")


if __name__ == "__main__":
    from cachegrind_parser import parse_annotated_output
    from source_analyzer import analyze_file
    from pattern_detector import detect_patterns

    hot_lines = parse_annotated_output('annotated.txt')
    analyses = analyze_file('matrix.c', hot_lines)
    findings = detect_patterns(analyses)
    report(findings)