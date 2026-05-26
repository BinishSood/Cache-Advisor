import math
import re
import subprocess
import os

DEFAULT_L1_SIZE = 32 * 1024  # 32KB fallback

PROBED_L1_KB = None  # set by main.py when --probe-cache is used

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

    # Compile
    compile_result = subprocess.run(
        ['g++', '-O2', '-o', probe_bin, probe_src],
        capture_output=True, text=True
    )
    if compile_result.returncode != 0:
        print(f"Cache probe compilation failed: {compile_result.stderr}")
        return None

    # Run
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

    # Parse output: "L1=32 L2=256 L3=8192"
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
    # Use explicitly passed value first
    if probed_kb is not None:
        return probed_kb * 1024

    # Use globally probed value if available
    if PROBED_L1_KB is not None:
        return PROBED_L1_KB * 1024

    # Try sysfs
    try:
        path = '/sys/devices/system/cpu/cpu0/cache/index0/size'
        with open(path) as f:
            val = f.read().strip()
            if val.endswith('K'):
                return int(val[:-1]) * 1024
            return int(val)
    except Exception:
        pass

    # Try getconf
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
    Returns element size in bytes.
    """
    for name in array_names:
        pattern = rf'(\w+)\s+{re.escape(name)}\s*[\[\(]'
        match = re.search(pattern, source_code)
        if match:
            type_name = match.group(1)
            if type_name in TYPE_SIZES:
                return TYPE_SIZES[type_name]
    return 4  # default to int


def generate_tiled_code(loop_nest, body_lines, block_size):
    """
    Generate tiled version of a loop nest.
    loop_nest: [(var, bound, step), ...]
    body_lines: lines of code in innermost loop body
    block_size: the tile size to use
    """
    indent = '    '
    lines = []
    n = len(loop_nest)

    # Generate block variable names: i->ii, j->jj, k->kk
    block_vars = [var + var for var, _, _ in loop_nest]

    lines.append(f'/* Tiled version - block size: {block_size} */')
    lines.append(f'#define BLOCK {block_size}')
    lines.append('')

    # Outer blocking loops
    for level, (var, bound, step) in enumerate(loop_nest):
        lines.append(indent * level +
                     f'for (int {var} = 0; {var} < {bound}; {var} += BLOCK)')

    # Inner loops with block variables
    for level, (var, bound, step) in enumerate(loop_nest):
        bvar = block_vars[level]
        lines.append(indent * (n + level) +
                     f'for (int {bvar} = {var}; '
                     f'{bvar} < {var} + BLOCK && {bvar} < {bound}; '
                     f'{bvar}++)')

    # Body with loop vars replaced by block vars
    for body_line in body_lines:
        renamed = body_line
        for var, bvar in zip([v for v, _, _ in loop_nest], block_vars):
            renamed = re.sub(rf'\b{var}\b', bvar, renamed)
        lines.append(indent * (2 * n) + renamed.strip())

    return '\n'.join(lines)


def should_suggest_tiling(analysis):
    """
    Suggest tiling when:
    - 2+ nested for loops
    - high DLmr count
    """
    loop_nest = analysis.get('loop_nest', [])
    if len(loop_nest) < 2:
        return False
    return True