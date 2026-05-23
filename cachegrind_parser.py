import re
import sys

def parse_annotated_output(filepath):
    """
    Parse cg_annotate output file.
    Returns a list of hot lines:
    [
        {
            'file': '/path/to/file.c',
            'line': 42,
            'd1mr': 1000000,
            'dlmr': 63499
        },
        ...
    ]
    """
    hot_lines = []
    current_file = None

    with open(filepath, 'r') as f:
        lines = f.readlines()

    for line in lines:

        # Detect current source file being annotated
        file_match = re.match(r'-- Annotated source file: (.+)', line)
        if file_match:
            current_file = file_match.group(1).strip()
            continue

        # Skip lines with dots (no data for that line)
        if line.strip().startswith('.'):
            continue

        # Match lines that have actual count data
        # cg_annotate format: counts are comma-separated numbers, then source code
        # Example: "2,000,000 (39.1%)  0   1,000,000 (97.4%)  63,499 ...  sum += arr[i][j]"
        count_match = re.match(r'^\s*([\d,]+)\s', line)
        if count_match and current_file:
            # Extract all comma-separated numbers from the counts portion
            # The line has multiple count columns before the source code
            counts = re.findall(r'([\d,]+)\s+\(\s*[\d.]+%\)', line)
            counts = [int(c.replace(',', '')) for c in counts]

            if len(counts) >= 3:
                # columns are: Ir, I1mr, ILmr, Dr, D1mr, DLmr, Dw, D1mw, DLmw
                # we want D1mr (index 4) and DLmr (index 5)
                # but not all lines have all columns, so we're cautious
                dlmr = counts[5] if len(counts) > 5 else 0
                d1mr = counts[4] if len(counts) > 4 else 0

                if dlmr > 0:
                    hot_lines.append({
                        'file': current_file,
                        'line': None,  # we'll add line numbers next
                        'd1mr': d1mr,
                        'dlmr': dlmr
                    })

    return hot_lines


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python3 cachegrind_parser.py <annotated_output_file>")
        sys.exit(1)

    results = parse_annotated_output(sys.argv[1])
    for r in results:
        print(r)