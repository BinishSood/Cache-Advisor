import os
import subprocess

from source_analyzer import build_file_trees
from false_sharing_detector import detect_false_sharing
from false_sharing_reporter import report_false_sharing


def looks_multithreaded(source_files):
    """
    Heuristic: scan source files for threading indicators.
    """
    indicators = ('pthread_create', '#include <pthread.h>',
                   'std::thread', '#include <thread>',
                   '#pragma omp', 'omp.h')
    for filepath in source_files:
        try:
            with open(filepath, 'r') as f:
                content = f.read()
        except Exception:
            continue
        if any(ind in content for ind in indicators):
            return True
    return False


def compile_with_pthread(source_files, binary_path):
    """Compile sources with -pthread for false sharing analysis."""
    print("[4/6] Compiling with -pthread (false sharing)...")
    has_cpp = any(f.endswith(('.cpp', '.cc', '.cxx')) for f in source_files)
    compiler = 'g++' if has_cpp else 'gcc'
    cmd = [compiler, '-g', '-O2', '-pthread', '-no-pie', '-o', binary_path] + source_files
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Compilation failed:\n{result.stderr}")
        return False
    return True


def get_max_sample_rate(default=25000, safety_margin=0.9):
    """
    Read the kernel's max perf sample rate from
    /proc/sys/kernel/perf_event_max_sample_rate, and apply a safety
    margin to avoid triggering perf's "Maximum frequency rate exceeded"
    throttling warning (the kernel can lower the cap slightly at
    runtime if interrupts take too long).
    """
    try:
        with open('/proc/sys/kernel/perf_event_max_sample_rate') as f:
            max_rate = int(f.read().strip())
        return int(max_rate * safety_margin)
    except (FileNotFoundError, ValueError, PermissionError):
        return default


def run_perf_c2c(binary_path, work_dir, sample_freq=None):
    """
    Run perf c2c record + report. Returns path to the report file,
    or None on failure.
    """
    print("[5/6] Recording cache-to-cache events with perf c2c...")

    if sample_freq is None:
        sample_freq = get_max_sample_rate()

    perf_data = os.path.join(work_dir, 'perf.data')

    record_result = subprocess.run(
        ['perf', 'c2c', 'record', '-F', str(sample_freq), '-o', perf_data, '--', binary_path],
        capture_output=True, text=True
    )

    if not os.path.exists(perf_data) or os.path.getsize(perf_data) == 0:
        stderr = record_result.stderr or ''
        print()
        print("False sharing analysis skipped: perf c2c could not record data.")
        if 'No supported events found' in stderr or 'mem-loads' in stderr:
            # PMU events unavailable — permissions or hardware
            try:
                with open('/proc/sys/kernel/perf_event_paranoid') as f:
                    paranoid = int(f.read().strip())
            except Exception:
                paranoid = None

            if paranoid is not None and paranoid > -1:
                print("Cause: hardware performance counters are restricted.")
                print(f"       perf_event_paranoid is {paranoid} (needs -1).")
                print("Fix:   sudo sysctl kernel.perf_event_paranoid=-1")
                print("       To persist across reboots:")
                print("       echo 'kernel.perf_event_paranoid=-1' | sudo tee -a /etc/sysctl.conf")
            else:
                print("Cause: perf c2c mem-load/store events are not supported on this hardware.")
                print("       This requires Intel PEBS (Haswell+) or AMD IBS (Zen 4+).")
                print("       ARM, older x86, and most VMs do not support perf c2c.")
        elif 'perf' not in stderr.lower() and not record_result.stderr:
            print("Cause: perf may not be installed.")
            print("Fix:   sudo apt install linux-tools-common linux-tools-$(uname -r)")
        else:
            print("Cause: unknown. perf stderr output:")
            if stderr:
                print(stderr[:500])
        print()
        return None

    print("[6/6] Analyzing cache line sharing...")
    report_file = os.path.join(work_dir, 'c2c_report.txt')
    report_result = subprocess.run(
        ['perf', 'c2c', 'report', '--stdio', '--show-all', '-i', perf_data, '-f'],
        capture_output=True, text=True
    )

    if report_result.returncode != 0 or not report_result.stdout.strip():
        print()
        print("False sharing analysis skipped: perf c2c report failed.")
        if report_result.stderr.strip():
            print("perf stderr:", report_result.stderr.strip()[:300])
        return None

    with open(report_file, 'w') as f:
        f.write(report_result.stdout)

    return report_file


def run_false_sharing_analysis(source_files, work_dir, hitm_threshold=0, silent=False):
    """
    Full false sharing pipeline: compile, profile, detect, report.

    source_files: list of source file paths
    work_dir: temp directory for binary/perf data
    hitm_threshold: minimum HITM%% (Local + Remote) for a finding to be
                    reported; 0 means no filtering
    silent: if True, suppress the findings report (caller will handle output)

    Returns list of findings (also prints them via the reporter unless silent).
    """
    if not looks_multithreaded(source_files):
        print()
        print("No threading APIs detected (pthread/std::thread/OpenMP) —")
        print("skipping false sharing analysis.")
        return []

    binary_path = os.path.join(work_dir, 'cache_advisor_fs_bin')

    if not compile_with_pthread(source_files, binary_path):
        return []

    report_file = run_perf_c2c(binary_path, work_dir)
    if report_file is None:
        return []

    file_trees = build_file_trees(source_files)
    findings = detect_false_sharing(report_file, source_files, file_trees, hitm_threshold=hitm_threshold, binary_path=binary_path)

    if not silent:
        if findings:
            report_false_sharing(findings)
        else:
            print()
            print("  No false sharing detected.")
            print()

    return findings