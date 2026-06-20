import re
import sys
import subprocess


def _addr2line(binary_path, code_address):
    """
    Resolve a code address to a source line number using addr2line.
    Returns an integer line number or None if resolution fails.
    """
    if not binary_path:
        return None
    try:
        result = subprocess.run(
            ['addr2line', '-e', binary_path, code_address],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            output = result.stdout.strip()
            # addr2line outputs: /path/to/file.c:42  or  ??:0 on failure
            if ':' in output and '?' not in output:
                line_str = output.rsplit(':', 1)[1]
                return int(line_str)
    except Exception:
        pass
    return None


def parse_c2c_report(filepath, hitm_threshold=0, binary_path=None):
    """
    Parse 'perf c2c report --stdio' output.

    Returns a list of dicts:
        {
            'cacheline':   '0x5940a4a2b000',
            'cl_offset':   32,      # byte offset of this access within the cache line
            'file':        'false_share.c',
            'line':        11,
            'function':    'inc_a',
            'lcl_hitm_pct': 25.0,
            'rmt_hitm_pct':  0.0,
        }

    cl_offset comes directly from perf's Pareto table. It is the byte
    position of the memory access within the 64-byte cache line, so the
    difference between two cl_offsets is the byte distance between two
    contended locations — useful when AST-based offset analysis fails.

    Rows where file == '??' are skipped.
    hitm_threshold filters rows with lcl+rmt HITM% <= threshold.

    binary_path is optional. When provided, addr2line is used to resolve
    source line numbers for perf versions that omit them from the report.
    """
    findings = []
    current_cacheline = None

    cacheline_header_re = re.compile(
        r'^\s*\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+(0x[0-9a-fA-F]+)\s*$'
    )

    # Handles both formats:
    #   old: [.] func  obj  file.c:42   0
    #   new: [.] func  obj  file.c   0    (no line number — resolved via addr2line)
    detail_re = re.compile(
        r'\[\.\]\s+(\S+)\s+(\S+)\s+(\S+?)(?::(\d+|\?\?))?\s+\d+\s*$'
    )

    # Code address: hex value followed by 5 integers then '[.'
    # This is the instruction pointer — used with addr2line when no line number
    # is present in the report. Non-PIE binaries have short addresses (e.g.
    # 0x401377, 6 hex digits) so we accept 1-16 hex digits, not just 8+.
    code_addr_re = re.compile(
        r'(0x[0-9a-fA-F]{1,16})\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+\[\.'
    )

    # The data offset is the hex value immediately after the 5 percentage
    # columns. Build the pattern by concatenating raw strings to avoid
    # escape-sequence warnings.
    _pct = r'(?:[\d.]+|-nan)%'
    _sp  = r'\s+'
    offset_re = re.compile(
        _pct + _sp + _pct + _sp + _pct + _sp + _pct + _sp + _pct +
        _sp + r'(0x[0-9a-fA-F]+)'
    )

    with open(filepath) as f:
        lines = f.readlines()

    for line in lines:
        header_match = cacheline_header_re.match(line)
        if header_match:
            current_cacheline = header_match.group(1)
            continue

        detail_match = detail_re.search(line)
        if not detail_match:
            continue

        function, obj, src_file, src_line = detail_match.groups()
        if src_file == '??':
            continue

        # src_line is None when perf omits it (newer format).
        # Try addr2line using the instruction pointer from the same line.
        if src_line is None or src_line == '??':
            code_addr_match = code_addr_re.search(line)
            if code_addr_match:
                resolved = _addr2line(binary_path, code_addr_match.group(1))
                if resolved:
                    src_line = str(resolved)
            if src_line is None or src_line == '??':
                continue

        pct_fields = re.findall(r'(-?[\d.]+|-nan)%', line)
        rmt_hitm_pct = _safe_float(pct_fields[0]) if len(pct_fields) > 0 else 0.0
        lcl_hitm_pct = _safe_float(pct_fields[1]) if len(pct_fields) > 1 else 0.0

        offset_match = offset_re.search(line)
        cl_offset = int(offset_match.group(1), 16) if offset_match else None

        findings.append({
            'cacheline':    current_cacheline,
            'cl_offset':    cl_offset,
            'file':         src_file,
            'line':         int(src_line),
            'function':     function,
            'rmt_hitm_pct': rmt_hitm_pct,
            'lcl_hitm_pct': lcl_hitm_pct,
        })

    findings = [f for f in findings if f['cacheline'] is not None]

    if hitm_threshold:
        findings = [
            f for f in findings
            if (f['lcl_hitm_pct'] + f['rmt_hitm_pct']) > hitm_threshold
        ]

    return findings


def _safe_float(s):
    if s == '-nan':
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 perf_c2c_parser.py <c2c_report.txt> [binary]")
        sys.exit(1)

    bin_path = sys.argv[2] if len(sys.argv) > 2 else None
    results = parse_c2c_report(sys.argv[1], binary_path=bin_path)
    for r in results:
        print(r)