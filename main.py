import sys
import os
import subprocess
import argparse
import tempfile
import loop_tiler
from cachegrind_parser import parse_annotated_output
from source_analyzer import analyze_files
from pattern_detector import detect_patterns
from reporter import report


def find_source_files(directory):
    """Find all .c and .cpp files in a directory recursively."""
    source_files = []
    for root, dirs, files in os.walk(directory):
        dirs[:] = [d for d in dirs if d != '__pycache__']
        for f in files:
            if f.endswith(('.c', '.cpp', '.cc', '.cxx')):
                source_files.append(os.path.join(root, f))
    return source_files


def find_main_file(source_files):
    """Find which file contains main()."""
    for filepath in source_files:
        with open(filepath, 'r') as f:
            content = f.read()
        if 'int main(' in content or 'int main (' in content:
            return filepath
    return None


def find_makefile(directory):
    """Check if directory has a Makefile or CMake build system."""
    for name in ('Makefile', 'makefile', 'GNUmakefile', 'CMakeLists.txt'):
        if os.path.exists(os.path.join(directory, name)):
            return True
    return False


def compile_files(source_files, binary_path):
    """Compile all source files together."""
    print(f"[1/3] Compiling {len(source_files)} file(s)...")
    has_cpp = any(f.endswith(('.cpp', '.cc', '.cxx')) for f in source_files)
    compiler = 'g++' if has_cpp else 'gcc'
    cmd = [compiler, '-g', '-O1', '-o', binary_path] + source_files
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Compilation failed:\n{result.stderr}")
        sys.exit(1)


def run_cachegrind(binary_path, work_dir):
    """Run cachegrind on the compiled binary."""
    print(f"[2/3] Running Cachegrind (this may take a minute)...")
    subprocess.run(
        ['valgrind', '--tool=cachegrind', '--cache-sim=yes',
         f'--cachegrind-out-file={work_dir}/cachegrind.out',
         binary_path],
        capture_output=True, text=True
    )
    cg_file = os.path.join(work_dir, 'cachegrind.out')
    if not os.path.exists(cg_file):
        print("Cachegrind output not found.")
        sys.exit(1)
    return cg_file


def annotate(cg_file, work_dir):
    """Run cg_annotate and save output."""
    print(f"[3/3] Analyzing cache behavior...")
    result = subprocess.run(
        ['cg_annotate', cg_file],
        capture_output=True, text=True
    )
    annotated_file = os.path.join(work_dir, 'cachegrind_annotated.txt')
    with open(annotated_file, 'w') as f:
        f.write(result.stdout)
    return annotated_file


def main():
    parser = argparse.ArgumentParser(
        description='Cache Advisor - detect cache inefficiency patterns in C/C++ code'
    )
    parser.add_argument('target', help='Source file, directory, or annotated output file')
    parser.add_argument('source_file', nargs='?', help='Source file (manual mode only)')
    parser.add_argument('--probe-cache', action='store_true',
                        help='Measure actual cache sizes using hardware probing')
    parser.add_argument('--threshold', type=float, default=0.01,
                        help='Minimum fraction of total LLC misses to flag a line (default: 0.01 = 1%%)')
    parser.add_argument('--element-size', type=int, default=None,
                        help='Override array element size in bytes (e.g. 8 for double, 4 for int)')

    args = parser.parse_args()

    # Handle --probe-cache flag
    if args.probe_cache:
        print("Probing cache sizes (this takes ~30 seconds)...")
        result = loop_tiler.probe_cache_sizes()
        if result:
            l1, l2, l3 = result
            print(f"Detected: L1={l1}KB, L2={l2}KB, L3={l3}KB")
            loop_tiler.PROBED_L1_KB = l1
        else:
            print("Cache probing failed, using default 32KB.")
            loop_tiler.PROBED_L1_KB = None

    # Handle --element-size override
    if args.element_size:
        loop_tiler.OVERRIDE_ELEMENT_SIZE = args.element_size
    else:
        loop_tiler.OVERRIDE_ELEMENT_SIZE = None

    # Manual mode: target is annotated file, source_file is provided
    if args.source_file and not os.path.isdir(args.target):
        annotated_file = args.target
        source_files = [args.source_file]
        if not os.path.exists(annotated_file):
            print(f"Error: {annotated_file} not found")
            sys.exit(1)
        if not os.path.exists(args.source_file):
            print(f"Error: {args.source_file} not found")
            sys.exit(1)

    # Auto mode: single file or directory
    else:
        target = args.target

        if os.path.isdir(target):
            if find_makefile(target):
                print("Build system detected (Makefile/CMake).")
                print("Cache Advisor cannot auto-compile this project.")
                print("Please compile manually with debug symbols and run in manual mode:")
                print()
                print(f"  cd {target}")
                print(f"  make CFLAGS='-g -O1'          # or cmake --build .")
                print(f"  valgrind --tool=cachegrind --cache-sim=yes ./<your_binary>")
                print(f"  cg_annotate cachegrind.out.<pid> > annotated.txt")
                print(f"  python3 main.py annotated.txt <source_file>")
                sys.exit(1)

            source_files = find_source_files(target)
            if not source_files:
                print(f"No .c or .cpp files found in {target}")
                sys.exit(1)
            print(f"Found {len(source_files)} file(s): {source_files}")
            main_file = find_main_file(source_files)
            if not main_file:
                print("Could not find a file with main(). Please specify manually.")
                sys.exit(1)
            print(f"Main file: {main_file}")

        elif target.endswith(('.c', '.cpp', '.cc', '.cxx')):
            source_files = [target]

        else:
            print(f"Error: {target} is not a source file or directory")
            sys.exit(1)

        with tempfile.TemporaryDirectory() as work_dir:
            binary_path = os.path.join(work_dir, 'cache_advisor_bin')
            compile_files(source_files, binary_path)
            cg_file = run_cachegrind(binary_path, work_dir)
            annotated_file = annotate(cg_file, work_dir)

            hot_lines = parse_annotated_output(annotated_file, threshold=args.threshold)
            analyses = analyze_files(source_files, hot_lines)
            findings = detect_patterns(analyses)
            report(findings)
            return  # exit before the analyze block below

    # Manual mode analyze
    hot_lines = parse_annotated_output(annotated_file, threshold=args.threshold)
    analyses = analyze_files(source_files, hot_lines)
    findings = detect_patterns(analyses)
    report(findings)


if __name__ == "__main__":
    main()