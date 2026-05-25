import sys
import os
import subprocess
from cachegrind_parser import parse_annotated_output
from source_analyzer import analyze_file
from pattern_detector import detect_patterns
from reporter import report


def run_cachegrind(source_file, binary_name):
    """Compile and run cachegrind on the source file."""

    print(f"[1/3] Compiling {source_file}...")
    compile_result = subprocess.run(
        ['gcc', '-g', '-O1', '-o', binary_name, source_file],
        capture_output=True, text=True
    )
    if compile_result.returncode != 0:
        print(f"Compilation failed:\n{compile_result.stderr}")
        sys.exit(1)

    print(f"[2/3] Running Cachegrind (this may take a minute)...")
    valgrind_result = subprocess.run(
        ['valgrind', '--tool=cachegrind', '--cache-sim=yes',
         f'./{binary_name}'],
        capture_output=True, text=True
    )

    # Find the cachegrind output file
    cg_files = [f for f in os.listdir('.') if f.startswith('cachegrind.out.')]
    if not cg_files:
        print("Cachegrind output not found.")
        sys.exit(1)
    cg_file = max(cg_files, key=os.path.getmtime)

    print(f"[3/3] Analyzing cache behavior...")
    annotated_file = 'cachegrind_annotated.txt'
    annotate_result = subprocess.run(
        ['cg_annotate', cg_file],
        capture_output=True, text=True
    )
    with open(annotated_file, 'w') as f:
        f.write(annotate_result.stdout)

    return annotated_file


def main():
    if len(sys.argv) < 2:
        print("Usage: python3 main.py <source_file.c>")
        print("   or: python3 main.py <cachegrind_annotated_output> <source_file.c>")
        sys.exit(1)

    # Two modes:
    # 1. python3 main.py source.c          -- auto mode
    # 2. python3 main.py annotated.txt source.c  -- manual mode
    if len(sys.argv) == 2:
        source_file = sys.argv[1]
        if not source_file.endswith('.c'):
            print("Error: expected a .c source file")
            sys.exit(1)
        if not os.path.exists(source_file):
            print(f"Error: {source_file} not found")
            sys.exit(1)
        binary_name = source_file.replace('.c', '').replace('/', '_')
        annotated_file = run_cachegrind(source_file, binary_name)
    else:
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