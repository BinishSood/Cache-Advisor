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
from reporter import GREEN, BOLD, RESET
from false_sharing_pipeline import run_false_sharing_analysis


def is_cachegrind_report(filepath):
    """Detect if a file is a cg_annotate output."""
    try:
        with open(filepath, 'r', errors='ignore') as f:
            head = f.read(500)
        return ('I1 cache:' in head or
                'D1 cache:' in head or
                '---' in head and 'Ir' in head)
    except Exception:
        return False


def is_perf_c2c_report(filepath):
    """Detect if a file is a perf c2c report --stdio output."""
    try:
        with open(filepath, 'r', errors='ignore') as f:
            head = f.read(500)
        return 'Trace Event Information' in head or 'Shared Cache Line' in head
    except Exception:
        return False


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
    print(f"[1/6] Compiling {len(source_files)} file(s)...")
    has_cpp = any(f.endswith(('.cpp', '.cc', '.cxx')) for f in source_files)
    compiler = 'g++' if has_cpp else 'gcc'
    cmd = [compiler, '-g', '-O1', '-o', binary_path] + source_files
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Compilation failed:\n{result.stderr}")
        sys.exit(1)


def run_cachegrind(binary_path, work_dir):
    """Run cachegrind on the compiled binary."""
    print(f"[2/6] Running Cachegrind (this may take a minute)...")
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
    print(f"[3/6] Analyzing cache behavior...")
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
    parser.add_argument('target', help='Source file, directory, Cachegrind annotated file, or perf c2c report')
    parser.add_argument('extra_files', nargs='*',
                        help='Additional files: source file(s), Cachegrind annotated file, or perf c2c report')
    parser.add_argument('--probe-cache', action='store_true',
                        help='Measure actual cache sizes using hardware probing')
    parser.add_argument('--threshold', type=float, default=0.01,
                        help='Minimum fraction of total LLC misses to flag a line (default: 0.01 = 1%%)')
    parser.add_argument('--element-size', type=int, default=None,
                        help='Override array element size in bytes (e.g. 8 for double, 4 for int)')
    parser.add_argument('--fs-hitm-threshold', type=float, default=0,
                        help='Minimum HITM%% (Local + Remote) for a false sharing '
                             'finding to be reported (default: 0, i.e. no filtering)')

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

    # Classify all positional arguments by content/type
    all_args = [args.target] + args.extra_files
    annotated_file = None   # Cachegrind report
    c2c_report_file = None  # perf c2c report
    source_files = []

    for f in all_args:
        if not os.path.exists(f):
            print(f"Error: {f} not found")
            sys.exit(1)
        if os.path.isdir(f):
            source_files.extend(find_source_files(f))
        elif is_cachegrind_report(f):
            if annotated_file:
                print("Error: more than one Cachegrind annotated file provided")
                sys.exit(1)
            annotated_file = f
        elif is_perf_c2c_report(f):
            if c2c_report_file:
                print("Error: more than one perf c2c report file provided")
                sys.exit(1)
            c2c_report_file = f
        elif f.endswith(('.c', '.cpp', '.cc', '.cxx', '.h')):
            source_files.append(f)
        else:
            # Unknown file — try treating as source
            source_files.append(f)

    # Manual mode: at least one report file was provided directly
    if annotated_file or c2c_report_file:
        if not source_files:
            print("Error: provide at least one source file alongside the report(s)")
            sys.exit(1)

        findings = []
        fs_findings = []

        if annotated_file:
            hot_lines = parse_annotated_output(annotated_file, threshold=args.threshold)
            analyses = analyze_files(source_files, hot_lines)
            findings = detect_patterns(analyses)

        if c2c_report_file:
            from source_analyzer import build_file_trees
            from false_sharing_detector import detect_false_sharing
            file_trees = build_file_trees(source_files)
            fs_findings = detect_false_sharing(c2c_report_file, source_files,
                                               file_trees,
                                               hitm_threshold=args.fs_hitm_threshold,
                                               binary_path=None)

        if not annotated_file and not c2c_report_file:
            # Only source files provided — fall through to auto mode
            pass
        else:
            all_findings = findings + fs_findings
            report(all_findings)
            if not all_findings:
                print(f"\n{GREEN}{BOLD}\u2713 No cache inefficiency patterns detected.{RESET}\n")
            return

    # Auto mode: only source files (or directory) provided — compile and profile
    if not source_files:
        print(f"Error: no source files found")
        sys.exit(1)

    # Handle directory input
    if len(source_files) == 0 or (len(all_args) == 1 and os.path.isdir(all_args[0])):
        target_dir = all_args[0]
        if find_makefile(target_dir):
            print("Build system detected (Makefile/CMake).")
            print("Cache Advisor cannot auto-compile this project.")
            print("Please compile manually with debug symbols and run in manual mode:")
            print()
            print(f"  cd {target_dir}")
            print(f"  make CFLAGS='-g -O1'")
            print(f"  valgrind --tool=cachegrind --cache-sim=yes ./<your_binary>")
            print(f"  cg_annotate cachegrind.out.<pid> > annotated.txt")
            print(f"  python3 main.py annotated.txt <source_file>")
            print()
            print("For false sharing analysis:")
            print(f"  gcc -g -O2 -pthread -o <binary> <source_files>")
            print(f"  perf c2c record -- ./<binary>")
            print(f"  perf c2c report --stdio -f > c2c_report.txt")
            print(f"  python3 main.py c2c_report.txt <source_file>")
            sys.exit(1)

        if not source_files:
            print(f"No .c or .cpp files found in {target_dir}")
            sys.exit(1)
        print(f"Found {len(source_files)} file(s): {source_files}")
        main_file = find_main_file(source_files)
        if not main_file:
            print("Could not find a file with main(). Please specify manually.")
            sys.exit(1)
        print(f"Main file: {main_file}")

    with tempfile.TemporaryDirectory() as work_dir:
        binary_path = os.path.join(work_dir, 'cache_advisor_bin')
        compile_files(source_files, binary_path)
        cg_file = run_cachegrind(binary_path, work_dir)
        annotated_file = annotate(cg_file, work_dir)

        hot_lines = parse_annotated_output(annotated_file, threshold=args.threshold)
        analyses = analyze_files(source_files, hot_lines)
        findings = detect_patterns(analyses)

        fs_findings = run_false_sharing_analysis(source_files, work_dir,
            hitm_threshold=args.fs_hitm_threshold, silent=True)

        all_findings = findings + fs_findings
        report(all_findings)

        if not all_findings:
            print(f"\n{GREEN}{BOLD}\u2713 No cache inefficiency patterns detected.{RESET}\n")


if __name__ == "__main__":
    main()