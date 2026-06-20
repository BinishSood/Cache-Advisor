import re
import os
from loop_tiler import (get_l1_cache_size, calculate_block_size,
                        detect_element_size, generate_tiled_code,
                        should_suggest_tiling)


def _sysfs_l1_readable():
    """Check if L1 data cache size can be read from sysfs."""
    cache_base = '/sys/devices/system/cpu/cpu0/cache'
    try:
        for idx in sorted(os.listdir(cache_base)):
            type_file = f'{cache_base}/{idx}/type'
            size_file = f'{cache_base}/{idx}/size'
            with open(type_file) as f:
                cache_type = f.read().strip()
            if cache_type in ('Data', 'Unified'):
                with open(size_file) as f:
                    val = f.read().strip()
                return val.endswith('K') or val.isdigit()
    except Exception:
        pass
    return False


def get_cache_line_size():
    """Try to detect cache line size from system."""
    try:
        path = '/sys/devices/system/cpu/cpu0/cache/index0/coherency_line_size'
        with open(path) as f:
            return int(f.read().strip())
    except Exception:
        return 64


CACHE_LINE_SIZE = get_cache_line_size()


def detect_loop_order_mismatch(analysis):
    loop_vars = analysis['loop_vars']
    indices = analysis['indices']

    if len(loop_vars) < 2 or len(indices) < 2:
        return None

    var_to_level = {var: i for i, var in enumerate(loop_vars)}

    index_levels = []
    for idx in indices:
        if idx in var_to_level:
            index_levels.append(var_to_level[idx])

    if len(index_levels) < 2:
        return None

    # Find the specific pair that triggered the mismatch
    bad_pair_index = None
    for idx in range(len(index_levels) - 1):
        if index_levels[idx] > index_levels[idx + 1]:
            bad_pair_index = idx
            break

    if bad_pair_index is None:
        return None

    inner_var = loop_vars[index_levels[bad_pair_index]]
    outer_var = loop_vars[index_levels[bad_pair_index + 1]]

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
        'loop_vars': loop_vars,
        'body_lines': analysis.get('body_lines', []),
        'loop_nest': analysis.get('loop_nest', [])
    }


def detect_pointer_chasing(analysis):
    pointer_chases = analysis.get('pointer_chases', [])
    if not pointer_chases and analysis.get('pointer_chase'):
        pointer_chases = [analysis['pointer_chase']]
    if not pointer_chases:
        return None

    return {
        'pattern': 'pointer_chasing',
        'file': analysis['file'],
        'line': analysis['line'],
        'dlmr': analysis['dlmr'],
        'd1mr': analysis['d1mr'],
        'var_name': pointer_chases[0][0],
        'field_name': pointer_chases[0][1],
        'all_chases': pointer_chases
    }


def detect_struct_stride(analysis):
    struct_info = analysis.get('struct_info')
    if not struct_info:
        return None

    struct_size = struct_info.get('struct_size')
    if not struct_size:
        return None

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
        'struct_size': struct_info['struct_size'],
        'size_is_approximate': struct_info.get('size_is_approximate', False)
    }


def detect_loop_tiling(analysis):
    if not should_suggest_tiling(analysis):
        return None

    loop_nest = analysis['loop_nest']
    body_lines = analysis['body_lines']

    if not loop_nest or not body_lines:
        return None

    array_names = []
    if analysis.get('source'):
        array_names = re.findall(r'(\w+)\[', analysis['source'])

    source_code = ''
    try:
        with open(analysis['file'], 'r') as f:
            source_code = f.read()
    except Exception:
        pass

    num_arrays = max(len(array_names), 1)

    # Use AST-detected element sizes if available, fall back to regex
    array_element_sizes = analysis.get('array_element_sizes', {})
    if array_element_sizes:
        element_size = max(array_element_sizes.values())
        element_size_is_default = False
    else:
        element_size = detect_element_size(source_code, array_names)
        # Detect if element size is a default guess
        element_size_is_default = False
        if element_size == 4:
            found_explicit = False
            for name in array_names:
                pattern = rf'(\w+)\s+{re.escape(name)}\s*[\[\(]'
                match = re.search(pattern, source_code)
                if match and match.group(1) in ('int', 'float'):
                    found_explicit = True
                    break
            if not found_explicit:
                element_size_is_default = True

    import loop_tiler
    l1_size = get_l1_cache_size()
    l1_is_default = (l1_size == loop_tiler.DEFAULT_L1_SIZE and
                     loop_tiler.PROBED_L1_KB is None and
                     not _sysfs_l1_readable())
    block_size = calculate_block_size(l1_size, num_arrays, element_size)
    tiled_code = generate_tiled_code(loop_nest, body_lines, block_size)

    return {
        'pattern': 'loop_tiling',
        'file': analysis['file'],
        'line': analysis['line'],
        'dlmr': analysis['dlmr'],
        'd1mr': analysis['d1mr'],
        'source': analysis['source'],
        'loop_nest': loop_nest,
        'block_size': block_size,
        'l1_size': l1_size,
        'l1_is_default': l1_is_default,
        'element_size': element_size,
        'element_size_is_default': element_size_is_default,
        'tiled_code': tiled_code,
        'body_lines': body_lines
    }


def detect_patterns(analyses):
    findings = []

    from collections import defaultdict
    by_line = defaultdict(list)
    for analysis in analyses:
        line_key = (analysis['file'], analysis['line'])
        by_line[line_key].append(analysis)

    for line_key, line_analyses in by_line.items():

        # Pattern 1: loop order mismatch
        mismatch_found = False
        for analysis in line_analyses:
            result = detect_loop_order_mismatch(analysis)
            if result:
                findings.append(result)
                mismatch_found = True
                break

        # Pattern 2: pointer chasing
        chase_found = False
        if not mismatch_found:
            for analysis in line_analyses:
                result = detect_pointer_chasing(analysis)
                if result:
                    findings.append(result)
                    chase_found = True
                    break

        # Pattern 3: struct stride
        struct_found = False
        if not mismatch_found and not chase_found:
            for analysis in line_analyses:
                result = detect_struct_stride(analysis)
                if result:
                    findings.append(result)
                    struct_found = True
                    break

        # Pattern 4: loop tiling
        # Not suggested when pointer chasing is detected — the access pattern
        # is non-contiguous so tiling won't help. Still suggested alongside
        # struct stride, since after splitting the struct the tiling advice remains valid.
        if not chase_found:
            for analysis in line_analyses:
                result = detect_loop_tiling(analysis)
                if result:
                    findings.append(result)
                    break

    return findings


if __name__ == "__main__":
    from cachegrind_parser import parse_annotated_output
    from source_analyzer import analyze_files

    hot_lines = parse_annotated_output('annotated.txt')
    analyses = analyze_files(['matrix.c'], hot_lines)
    findings = detect_patterns(analyses)
    for f in findings:
        print(f)