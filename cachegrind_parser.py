import re
import sys

def parse_annotated_output(filepath, threshold=0.01):
    hot_lines = []
    current_file = None
    in_source_section = False
    source_line_number = 0
    d1mr_col = 4   # fallback defaults
    dlmr_col = 5

    with open(filepath, 'r') as f:
        lines = f.readlines()

    for line in lines:
        # Detect column layout from header line (e.g. "Ir I1mr ILmr Dr D1mr DLmr Dw ...")
        if re.match(r'^Ir\s+', line):
            headers = line.split()
            if 'D1mr' in headers:
                d1mr_col = headers.index('D1mr')
            if 'DLmr' in headers:
                dlmr_col = headers.index('DLmr')
            continue

        file_match = re.match(r'-- Annotated source file: (.+)', line)
        if file_match:
            current_file = file_match.group(1).strip()
            in_source_section = True
            source_line_number = 0
            continue

        if '-- Annotation summary' in line:
            in_source_section = False
            continue

        if not in_source_section or current_file is None:
            continue

        if line.startswith('---') or line.startswith('Ir_'):
            continue

        if line.strip() == '':
            continue

        line_marker = re.match(r'^-- line (\d+) -+', line)
        if line_marker:
            source_line_number = int(line_marker.group(1)) - 1
            continue

        source_line_number += 1

        if re.match(r'^\s+\.\s', line):
            continue

        raw_numbers = re.findall(r'([\d,]+)(?:\s*\(\s*[\d.]+%(?:,\s*[\d.]+%)?\))?', line)
        numbers = []
        for n in raw_numbers:
            n = n.strip().replace(',', '')
            if n:
                try:
                    numbers.append(int(n))
                except ValueError:
                    continue

        if len(numbers) > max(d1mr_col, dlmr_col):
            d1mr = numbers[d1mr_col]
            dlmr = numbers[dlmr_col]

            if dlmr > 0:
                hot_lines.append({
                    'file': current_file,
                    'line': source_line_number,
                    'd1mr': d1mr,
                    'dlmr': dlmr
                })

    total_dlmr = sum(h['dlmr'] for h in hot_lines)
    if total_dlmr > 0:
        hot_lines = [h for h in hot_lines if h['dlmr'] / total_dlmr > threshold]

    return hot_lines


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 cachegrind_parser.py <annotated_output_file>")
        sys.exit(1)

    results = parse_annotated_output(sys.argv[1])
    for r in results:
        print(r)