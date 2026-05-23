def detect_loop_order_mismatch(analysis):
    """
    Detect if a 2D array is being accessed with wrong loop order.
    Returns a finding dict if bad pattern detected, None otherwise.
    """
    loop_vars = analysis['loop_vars']
    indices = analysis['indices']

    # Need exactly 2 loop vars and 2 indices
    if len(loop_vars) < 2 or len(indices) < 2:
        return None

    outer_var = loop_vars[0]
    inner_var = loop_vars[1]
    first_index = indices[0]

    # Bad pattern: inner loop variable in leftmost index position
    if first_index == inner_var:
        return {
            'pattern': 'loop_order_mismatch',
            'file': analysis['file'],
            'line': analysis['line'],
            'dlmr': analysis['dlmr'],
            'd1mr': analysis['d1mr'],
            'source': analysis['source'],
            'inner_var': inner_var,
            'outer_var': outer_var,
            'indices': indices
        }

    return None

def detect_pointer_chasing(analysis):
    """
    Detect pointer chasing pattern inside a loop.
    e.g. while (node != NULL) { sum += node->value; node = node->next; }
    """
    if analysis['pointer_chase'] is None:
        return None

    var_name, field_name = analysis['pointer_chase']

    return {
        'pattern': 'pointer_chasing',
        'file': analysis['file'],
        'line': analysis['line'],
        'dlmr': analysis['dlmr'],
        'd1mr': analysis['d1mr'],
        'var_name': var_name,
        'field_name': field_name
    }


def detect_patterns(analyses):
    findings = []

    for analysis in analyses:
        # Pattern 1: loop order mismatch
        result = detect_loop_order_mismatch(analysis)
        if result:
            findings.append(result)
            continue

        # Pattern 2: pointer chasing
        result = detect_pointer_chasing(analysis)
        if result:
            findings.append(result)

    return findings


if __name__ == "__main__":
    from cachegrind_parser import parse_annotated_output
    from source_analyzer import analyze_file

    hot_lines = parse_annotated_output('annotated.txt')
    analyses = analyze_file('matrix.c', hot_lines)
    findings = detect_patterns(analyses)

    for f in findings:
        print(f)