import math
import re
import subprocess
import os

DEFAULT_L1_SIZE = 32 * 1024  # 32KB fallback

PROBED_L1_KB = None  # set by main.py when --probe-cache is used
OVERRIDE_ELEMENT_SIZE = None  # set by main.py when --element-size is used

TYPE_SIZES = {
    'int': 4, 'float': 4, 'double': 8,
    'long': 8, 'short': 2, 'char': 1,
}


def probe_cache_sizes():
    """
    Compile and run cache_probe to measure actual cache sizes.
    Returns (l1_kb, l2_kb, l3_kb) or None if failed.
    """
    probe_src = os.path.join(os.path.dirname(__file__), 'cache_probe', 'cache_probe.cpp')
    probe_bin = '/tmp/cache_probe_bin'

    compile_result = subprocess.run(
        ['g++', '-O2', '-o', probe_bin, probe_src],
        capture_output=True, text=True
    )
    if compile_result.returncode != 0:
        print(f"Cache probe compilation failed: {compile_result.stderr}")
        return None

    try:
        run_result = subprocess.run(
            [probe_bin],
            capture_output=True, text=True,
            timeout=60
        )
    except subprocess.TimeoutExpired:
        print("Cache probe timed out.")
        return None

    if run_result.returncode != 0:
        return None

    output = run_result.stdout.strip()
    try:
        parts = {}
        for token in output.split():
            key, val = token.split('=')
            parts[key] = int(val)
        return parts.get('L1', 32), parts.get('L2', 256), parts.get('L3', 8192)
    except Exception:
        return None


def get_l1_cache_size(probed_kb=None):
    """Get L1 cache size in bytes."""
    if probed_kb is not None:
        return probed_kb * 1024

    if PROBED_L1_KB is not None:
        return PROBED_L1_KB * 1024

    try:
        path = '/sys/devices/system/cpu/cpu0/cache/index0/size'
        with open(path) as f:
            val = f.read().strip()
            if val.endswith('K'):
                return int(val[:-1]) * 1024
            return int(val)
    except Exception:
        pass

    try:
        result = subprocess.run(
            ['getconf', 'LEVEL1_DCACHE_SIZE'],
            capture_output=True, text=True
        )
        val = int(result.stdout.strip())
        if val > 0:
            return val
    except Exception:
        pass

    return DEFAULT_L1_SIZE


def calculate_block_size(l1_size, num_arrays, element_size):
    """
    Calculate optimal block size so all array blocks fit in L1 cache.
    num_arrays * BLOCK^2 * element_size <= l1_size
    """
    block = int(math.sqrt(l1_size / (num_arrays * element_size)))
    if block < 2:
        return 2
    return 2 ** int(math.log2(block))


def detect_element_size(source_code, array_names):
    """
    Detect element type of arrays from source code.
    Uses the largest detected type for conservative block size calculation.
    Returns element size in bytes.
    """
    if OVERRIDE_ELEMENT_SIZE is not None:
        return OVERRIDE_ELEMENT_SIZE

    sizes = []
    for name in array_names:
        pattern = rf'(\w+)\s+{re.escape(name)}\s*[\[\(]'
        match = re.search(pattern, source_code)
        if match:
            type_name = match.group(1)
            if type_name in TYPE_SIZES:
                sizes.append(TYPE_SIZES[type_name])

    if sizes:
        return max(sizes)  # use largest for conservative block size
    return 4  # default to int


def generate_tiled_code(loop_nest, body_lines, block_size):
    """
    Generate tiled version of a loop nest.
    loop_nest: [(var, start, bound, comparator, step), ...]
    """
    indent = '    '
    lines = []
    n = len(loop_nest)

    block_vars = [var + var for var, _, _, _, _ in loop_nest]

    lines.append(f'/* Tiled version - block size: {block_size} */')
    lines.append(f'#define BLOCK {block_size}')
    lines.append('')

    for level, (var, start, bound, comparator, step) in enumerate(loop_nest):
        lines.append(indent * level +
                     f'for (int {var} = {start}; {var} {comparator} {bound}; {var} += BLOCK)')

    for level, (var, start, bound, comparator, step) in enumerate(loop_nest):
        bvar = block_vars[level]
        lines.append(indent * (n + level) +
                     f'for (int {bvar} = {var}; '
                     f'{bvar} < {var} + BLOCK && {bvar} {comparator} {bound}; '
                     f'{bvar}++)')

    for body_line in body_lines:
        renamed = body_line
        for (var, _, _, _, _), bvar in zip(loop_nest, block_vars):
            renamed = re.sub(rf'\b{var}\b', bvar, renamed)
        lines.append(indent * (2 * n) + renamed.strip())

    return '\n'.join(lines)


def resolve_bound(bound_str, source_code):
    """
    Try to resolve a bound variable to an integer.
    Handles #define N 1000 and const/int N = 1000
    """
    # Try #define N 1000
    match = re.search(rf'#define\s+{re.escape(bound_str)}\s+(\d+)', source_code)
    if match:
        return int(match.group(1))

    # Try const int N = 1000 or int N = 1000
    match = re.search(rf'\bint\s+{re.escape(bound_str)}\s*=\s*(\d+)', source_code)
    if match:
        return int(match.group(1))

    return None


def should_suggest_tiling(analysis):
    """
    Suggest tiling when:
    - 2+ nested for loops exist
    - estimated working set exceeds L1 cache size
    """
    loop_nest = analysis.get('loop_nest', [])
    if len(loop_nest) < 2:
        return False

    # Read source to resolve bounds and detect element size
    source_code = ''
    try:
        with open(analysis['file'], 'r') as f:
            source_code = f.read()
    except Exception:
        return True  # can't tell, suggest anyway

    # Get array names and element size
    array_names = []
    if analysis.get('source'):
        array_names = re.findall(r'(\w+)\[', analysis['source'])

    num_arrays = max(len(array_names), 1)
    element_size = detect_element_size(source_code, array_names)
    l1_size = get_l1_cache_size()
    num_loops = len(loop_nest)

    # Try to resolve loop bounds to actual numbers
    bound_value = None
    for var, start, bound, comparator, step in loop_nest:
        # Try direct integer first
        try:
            bound_value = int(bound)
            break
        except ValueError:
            # Try resolving from source code
            resolved = resolve_bound(bound, source_code)
            if resolved:
                bound_value = resolved
                break

    if bound_value is None:
        # Can't determine working set — suggest anyway
        # Reporter shows L1 size so user can judge
        return True

    # Working set = num_arrays * bound^num_loops * element_size
    # e.g. 3 arrays, N=512, 3 loops, double: 3 * 512^3 * 8
    working_set = num_arrays * (bound_value ** num_loops) * element_size
    return working_set > l1_size