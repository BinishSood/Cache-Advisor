import sys
import os
from cachegrind_parser import parse_annotated_output
from source_analyzer import analyze_file
from pattern_detector import detect_patterns
from reporter import report

def main():
    if len(sys.argv) < 3:
        print("Usage: python3 main.py <cachegrind_annotated_output> <source_file>")
        sys.exit(1)

    annotated_file = sys.argv[1]
    source_file = sys.argv[2]

    if not os.path.exists(annotated_file):
        print(f"Error: {annotated_file} not found")
        sys.exit(1)

    if not os.path.exists(source_file):
        print(f"Error: {source_file} not found")
        sys.exit(1)

    hot_lines = parse_annotated_output(annotated_file)
    analyses = analyze_file(source_file, hot_lines)
    findings = detect_patterns(analyses)
    report(findings)

if __name__ == "__main__":
    main()