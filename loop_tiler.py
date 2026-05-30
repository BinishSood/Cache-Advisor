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

    block_vars = [f"t_{var}" for var, _, _, _, _ in loop_nest]

    lines.append(f'/* Tiled version - block size: {block_size} */')
    lines.append(f'#define BLOCK {block_size}')
    lines.append('')

    # Precompute outer block step for each loop
    block_steps = []
    for var, start, bound, comparator, step in loop_nest:
        if step == '1':
            block_steps.append('BLOCK')
        else:
            block_steps.append(f'BLOCK * {step}')

    # Outer blocking loops — step by BLOCK * original_step
    for level, (var, start, bound, comparator, step) in enumerate(loop_nest):
        lines.append(indent * level +
                     f'for (int {var} = {start}; {var} {comparator} {bound}; {var} += {block_steps[level]})')

    # Inner loops — step by original step
    for level, (var, start, bound, comparator, step) in enumerate(loop_nest):
        bvar = block_vars[level]
        if step == '1':
            inner_step = f'{bvar}++'
        else:
            inner_step = f'{bvar} += {step}'
        lines.append(indent * (n + level) +
                     f'for (int {bvar} = {var}; '
                     f'{bvar} < {var} + {block_steps[level]} && {bvar} {comparator} {bound}; '
                     f'{inner_step})')

    # Body with loop vars renamed to block vars
    rename_map = {var: bvar for (var, _, _, _, _), bvar in zip(loop_nest, block_vars)}

    def rename_vars(line):
        pattern = re.compile(
            r'\b(' + '|'.join(re.escape(v) for v in rename_map) + r')\b'
        )
        return pattern.sub(lambda m: rename_map[m.group(0)], line)

    for body_line in body_lines:
        lines.append(indent * (2 * n) + rename_vars(body_line).strip())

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
    loop_nest = analysis.get('loop_nest', [])
    if len(loop_nest) < 2:
        return False

    source_code = ''
    try:
        with open(analysis['file'], 'r') as f:
            source_code = f.read()
    except Exception:
        return True

    array_names = []
    if analysis.get('source'):
        array_names = re.findall(r'(\w+)\[', analysis['source'])

    num_arrays = max(len(array_names), 1)

    # Use AST-detected sizes if available, fall back to regex
    array_element_sizes = analysis.get('array_element_sizes', {})
    if array_element_sizes:
        element_size = max(array_element_sizes.values())
    else:
        element_size = detect_element_size(source_code, array_names)

    l1_size = get_l1_cache_size()

    # Use number of array dimensions (indices), not number of loops
    num_dims = len(analysis.get('indices', []))
    if num_dims == 0:
        num_dims = len(loop_nest)

    bound_value = None
    for var, start, bound, comparator, step in loop_nest:
        try:
            bound_value = int(bound)
            break
        except ValueError:
            resolved = resolve_bound(bound, source_code)
            if resolved:
                bound_value = resolved
                break

    if bound_value is None:
        return True

    working_set = num_arrays * (bound_value ** num_dims) * element_size
    return working_set > l1_size