import sys
import os
import subprocess
from cachegrind_parser import parse_annotated_output
from source_analyzer import analyze_files
from pattern_detector import detect_patterns
from reporter import report


def find_c_files(directory):
    """Find all .c files in a directory recursively."""
    c_files = []
    for root, dirs, files in os.walk(directory):
        # Skip test directory
        dirs[:] = [d for d in dirs if d != 'test']
        for f in files:
            if f.endswith('.c'):
                c_files.append(os.path.join(root, f))
    return c_files


def find_main_file(c_files):
    """Find which file contains main()."""
    for filepath in c_files:
        with open(filepath, 'r') as f:
            content = f.read()
        if 'int main(' in content or 'int main (' in content:
            return filepath
    return None


def compile_files(c_files, binary_name):
    """Compile all c files together."""
    print(f"[1/3] Compiling {len(c_files)} file(s)...")
    cmd = ['gcc', '-g', '-O1', '-o', binary_name] + c_files
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Compilation failed:\n{result.stderr}")
        sys.exit(1)


def run_cachegrind(binary_name):
    """Run cachegrind on the compiled binary."""
    print(f"[2/3] Running Cachegrind (this may take a minute)...")
    subprocess.run(
        ['valgrind', '--tool=cachegrind', '--cache-sim=yes',
         f'./{binary_name}'],
        capture_output=True, text=True
    )
    cg_files = [f for f in os.listdir('.')
                if f.startswith('cachegrind.out.')]
    if not cg_files:
        print("Cachegrind output not found.")
        sys.exit(1)
    return max(cg_files, key=os.path.getmtime)


def annotate(cg_file):
    """Run cg_annotate and save output."""
    print(f"[3/3] Analyzing cache behavior...")
    result = subprocess.run(
        ['cg_annotate', cg_file],
        capture_output=True, text=True
    )
    annotated_file = 'cachegrind_annotated.txt'
    with open(annotated_file, 'w') as f:
        f.write(result.stdout)
    return annotated_file


def main():
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python3 main.py <source.c>         # single file")
        print("  python3 main.py <directory/>       # all .c files in dir")
        print("  python3 main.py <annotated> <src>  # manual mode")
        sys.exit(1)

    # Manual mode: two arguments, first is annotated file
    if len(sys.argv) == 3 and not os.path.isdir(sys.argv[1]):
        annotated_file = sys.argv[1]
        source_file = sys.argv[2]
        if not os.path.exists(annotated_file):
            print(f"Error: {annotated_file} not found")
            sys.exit(1)
        if not os.path.exists(source_file):
            print(f"Error: {source_file} not found")
            sys.exit(1)
        c_files = [source_file]

    # Auto mode: single file or directory
    else:
        target = sys.argv[1]

        if os.path.isdir(target):
            c_files = find_c_files(target)
            if not c_files:
                print(f"No .c files found in {target}")
                sys.exit(1)
            print(f"Found {len(c_files)} .c file(s): {c_files}")
            main_file = find_main_file(c_files)
            if not main_file:
                print("Could not find a file with main(). Please specify manually.")
                sys.exit(1)
            print(f"Main file: {main_file}")

        elif target.endswith('.c'):
            c_files = [target]
        else:
            print(f"Error: {target} is not a .c file or directory")
            sys.exit(1)

        binary_name = 'cache_advisor_bin'
        compile_files(c_files, binary_name)
        cg_file = run_cachegrind(binary_name)
        annotated_file = annotate(cg_file)

    # Analyze
    hot_lines = parse_annotated_output(annotated_file)
    analyses = analyze_files(c_files, hot_lines)
    findings = detect_patterns(analyses)
    report(findings)


if __name__ == "__main__":
    main()