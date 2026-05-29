import re
import sys

def parse_annotated_output(filepath, threshold=0.01):
    #filepath is cg_annotated file. threshold = 0.01 if nothing provided by user, else the value provided by user
    hot_lines = []
    current_file = None
    in_source_section = False
    source_line_number = 0

    with open(filepath, 'r') as f:
        lines = f.readlines()

    for line in lines:
        # Detect current source file being annotated
        file_match = re.match(r'-- Annotated source file: (.+)', line)
        #(.+) captures the file path
        if file_match:
            current_file = file_match.group(1).strip()
            in_source_section = True
            source_line_number = 0
            continue

        # Stop at annotation summary
        if '-- Annotation summary' in line:
            in_source_section = False
            continue

        if not in_source_section or current_file is None:
            continue

        # Skip separator lines
        if line.startswith('---') or line.startswith('Ir_'):
            continue

        # Skip empty lines
        if line.strip() == '':
            continue

        # Handle "-- line N --" markers
        line_marker = re.match(r'^-- line (\d+) -+', line)
        if line_marker:
            source_line_number = int(line_marker.group(1)) - 1
            continue

        # Every remaining line in source section = one source line
        source_line_number += 1

        # Skip dot lines (no cache activity)
        if re.match(r'^\s+\.\s', line):
            continue

        # Extract all numbers with optional percentage annotations
        raw_numbers = re.findall(r'([\d,]+)(?:\s*\(\s*[\d.]+%(?:,\s*[\d.]+%)?\))?', line)
        numbers = []
        for n in raw_numbers:
            n = n.strip().replace(',', '')
            if n:
                try:
                    numbers.append(int(n))
                except ValueError:
                    continue

        # We need at least 6 columns: Ir I1mr ILmr Dr D1mr DLmr
        if len(numbers) >= 6:
            d1mr = numbers[4]
            dlmr = numbers[5]

            if dlmr > 0:
                hot_lines.append({
                    'file': current_file,
                    'line': source_line_number,
                    'd1mr': d1mr,
                    'dlmr': dlmr
                })

    # Calculate total dlmr across all lines
    total_dlmr = sum(h['dlmr'] for h in hot_lines)

    # Only keep lines above threshold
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