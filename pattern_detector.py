CACHE_LINE_SIZE = 64

def detect_struct_stride(analysis):
    """
    Detect when only one field of a large struct array is accessed in a loop.
    """
    struct_info = analysis.get('struct_info')
    if not struct_info:
        return None

    struct_size = struct_info.get('struct_size')
    if not struct_size:
        return None

    # Only flag if struct is larger than one cache line
    if struct_size <= CACHE_LINE_SIZE:
        return None

    return {
        'pattern': 'struct_stride',
        'file': analysis['file'],
        'line': analysis['line'],
        'dlmr': analysis['dlmr'],
        'd1mr': analysis['d1mr'],
        'source': analysis['source'],
        'array_name': struct_info['array_name'],
        'field_name': struct_info['field_name'],
        'array_type': struct_info['array_type'],
        'struct_size': struct_size
    }

def detect_loop_order_mismatch(analysis):
    loop_vars = analysis['loop_vars']
    indices = analysis['indices']

    # Need at least 2 loop vars and 2 indices
    if len(loop_vars) < 2 or len(indices) < 2:
        return None

    # Only check indices that are loop variables (ignore constants)
    # Match each index position to which loop level it belongs
    var_to_level = {var: i for i, var in enumerate(loop_vars)}

    # Get the loop level for each index (skip constants)
    index_levels = []
    for idx in indices:
        if idx in var_to_level:
            index_levels.append(var_to_level[idx])

    # If fewer than 2 indices are loop variables, can't determine order
    if len(index_levels) < 2:
        return None

    # Good order: index levels should be increasing (outer to inner)
    # e.g. [0, 1, 2] is good, [2, 1, 0] is bad
    is_bad = any(index_levels[i] > index_levels[i+1] 
                 for i in range(len(index_levels)-1))

    if is_bad:
        inner_var = loop_vars[-1]
        outer_var = loop_vars[0]
        return {
            'pattern': 'loop_order_mismatch',
            'file': analysis['file'],
            'line': analysis['line'],
            'dlmr': analysis['dlmr'],
            'd1mr': analysis['d1mr'],
            'source': analysis['source'],
            'inner_var': inner_var,
            'outer_var': outer_var,
            'indices': indices,
            'loop_vars': loop_vars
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
            continue

        # Pattern 3: struct stride
        result = detect_struct_stride(analysis)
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