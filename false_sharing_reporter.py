RED     = '\033[91m'
YELLOW  = '\033[93m'
GREEN   = '\033[92m'
CYAN    = '\033[96m'
MAGENTA = '\033[95m'
BOLD    = '\033[1m'
DIM     = '\033[2m'
RESET   = '\033[0m'


def report_false_sharing(findings):
    if not findings:
        print("  No false sharing detected.\n")
        return

    print(f"\n{BOLD}{'='*60}{RESET}")
    print(f"{RED}{BOLD}  CACHE ADVISOR — {len(findings)} false sharing issue(s) found{RESET}")
    print(f"{BOLD}{'='*60}{RESET}\n")

    for i, finding in enumerate(findings, 1):
        _report_finding(finding, i)


def _report_finding(finding, index):
    fields     = finding['fields']
    struct_var = finding['struct_var']
    distance   = finding['distance']
    kind       = finding.get('kind', 'struct')

    print(f"{RED}{BOLD}[Issue {index}] False Sharing Detected{RESET}")

    if kind == 'vars':
        _report_global_vars(fields)
        return

    if kind == 'mixed':
        _report_mixed(fields)
        return

    # ── Struct / class finding ────────────────────────────────────────────
    keyword = 'Class' if kind == 'class' else 'Struct'
    print(f"  {YELLOW}{BOLD}{keyword}{RESET} : {CYAN}'{struct_var}'{RESET}")
    print()
    print(f"  {MAGENTA}{BOLD}Problem:{RESET}")
    for f in fields:
        hitm = f'  {RED}({f["hitm_pct"]:.1f}% HITM){RESET}' if f['hitm_pct'] > 0 else ''
        print(f"  {YELLOW}{BOLD}  File{RESET}  : {f['file']}")
        print(f"  {YELLOW}{BOLD}  Line{RESET}  : {f['line']}")
        print(f"  {YELLOW}{BOLD}  Field{RESET} : {CYAN}'{struct_var}.{f['name']}'{RESET}"
              f" written by {CYAN}'{f['function']}'{RESET}{hitm}")
        print()

    if len(fields) == 2:
        field_list = (f"{CYAN}'{struct_var}.{fields[0]['name']}'{RESET}"
                      f" and {CYAN}'{struct_var}.{fields[1]['name']}'{RESET}")
        print(f"    {field_list} together span {YELLOW}{distance} bytes{RESET} of the cache line")
    else:
        names = ', '.join(f"{CYAN}'{struct_var}.{f['name']}'{RESET}" for f in fields[:-1])
        field_list = f"{names} and {CYAN}'{struct_var}.{fields[-1]['name']}'{RESET}"
        print(f"    {field_list} span {YELLOW}{distance} bytes{RESET} of the cache line")
    print(f"    and share the same 64-byte cache line.")
    print(f"    When one thread writes to any of these fields, the CPU must invalidate")
    print(f"    the other threads' cached copies of the entire line.")
    print()

    kw = 'class' if kind == 'class' else 'struct'
    print(f"  {GREEN}{BOLD}Fix:{RESET}")
    print(f"    Add {CYAN}alignas(64){RESET} to each contended field in {CYAN}'{struct_var}'{RESET}")
    print(f"    so each field lands on its own cache line.")
    print(f"    Or give each thread its own dedicated {kw} instance.")
    print()
    print(f"{DIM}{'='*60}{RESET}\n")


def _report_global_vars(fields):
    print()
    print(f"  {MAGENTA}{BOLD}Problem:{RESET}")
    for f in fields:
        hitm = f'  {RED}({f["hitm_pct"]:.1f}% HITM){RESET}' if f['hitm_pct'] > 0 else ''
        print(f"  {YELLOW}{BOLD}  File{RESET}  : {f['file']}")
        print(f"  {YELLOW}{BOLD}  Line{RESET}  : {f['line']}")
        print(f"  {YELLOW}{BOLD}  Var{RESET}   : {CYAN}'{f['name']}'{RESET}"
              f" written by {CYAN}'{f['function']}'{RESET}{hitm}")
        print()

    if len(fields) == 2:
        names_str = (f"{CYAN}'{fields[0]['name']}'{RESET}"
                     f" and {CYAN}'{fields[1]['name']}'{RESET}")
    else:
        joined = ', '.join(f"{CYAN}'{f['name']}'{RESET}" for f in fields[:-1])
        names_str = f"{joined} and {CYAN}'{fields[-1]['name']}'{RESET}"

    print(f"    {names_str} are global variables sharing the same 64-byte cache line.")
    print(f"    When one thread writes to any of these, the CPU must invalidate")
    print(f"    the other threads' cached copies of the entire line.")
    print()
    print(f"  {GREEN}{BOLD}Fix:{RESET}")
    print(f"    Add {CYAN}alignas(64){RESET} to each of these global variables")
    print(f"    so each lands on its own cache line.")
    print(f"    Or give each thread its own copy of the data.")
    print()
    print(f"{DIM}{'='*60}{RESET}\n")


def _report_mixed(fields):
    print()
    print(f"  {MAGENTA}{BOLD}Problem:{RESET}")
    for f in fields:
        hitm = f'  {RED}({f["hitm_pct"]:.1f}% HITM){RESET}' if f['hitm_pct'] > 0 else ''
        label = 'Var  ' if f.get('is_var') else 'Field'
        print(f"  {YELLOW}{BOLD}  File{RESET}  : {f['file']}")
        print(f"  {YELLOW}{BOLD}  Line{RESET}  : {f['line']}")
        print(f"  {YELLOW}{BOLD}  {label}{RESET} : {CYAN}'{f['name']}'{RESET}"
              f" written by {CYAN}'{f['function']}'{RESET}{hitm}")
        print()

    print(f"    These global variables and struct fields share the same 64-byte cache line.")
    print(f"    When one thread writes to any of them, the CPU must invalidate")
    print(f"    the other threads' cached copies of the entire line.")
    print()
    print(f"  {GREEN}{BOLD}Fix:{RESET}")
    print(f"    Add {CYAN}alignas(64){RESET} to each of the global variables listed above,")
    print(f"    and add {CYAN}alignas(64){RESET} to each of the struct fields listed above.")
    print(f"    Or give each thread its own dedicated copy of the data.")
    print()
    print(f"{DIM}{'='*60}{RESET}\n")


def _report_degraded(fields, struct_var, kind):
    kw = 'class' if kind == 'class' else 'struct'

    print(f"  {MAGENTA}{BOLD}Problem:{RESET}")
    for f in fields:
        hitm = f'  {RED}({f["hitm_pct"]:.1f}% HITM){RESET}' if f['hitm_pct'] > 0 else ''
        print(f"  {YELLOW}{BOLD}  File{RESET}  : {f['file']}")
        print(f"  {YELLOW}{BOLD}  Line{RESET}  : {f['line']}")
        print(f"  {YELLOW}{BOLD}  Field{RESET} : {CYAN}'{struct_var}.{f['name']}'{RESET}"
              f" written by {CYAN}'{f['function']}'{RESET}{hitm}")
        print()

    cl_offs = [f['offset'] for f in fields if f.get('offset') is not None]
    if len(cl_offs) >= 2:
        distance = max(cl_offs) - min(cl_offs)
        print(f"    These fields span {YELLOW}{distance} bytes{RESET} of the cache line")
        print(f"    (measured by perf c2c — exact struct offsets unavailable).")
    else:
        print(f"    These fields were observed sharing a cache line.")
        print(f"    Exact byte offsets could not be determined ({kw} definition")
        print(f"    not found or contains unrecognized field types).")
    print()
    print(f"  {GREEN}{BOLD}Fix:{RESET}")
    print(f"    Add {CYAN}alignas(64){RESET} to each contended field in {CYAN}'{struct_var}'{RESET}.")
    print(f"    Or give each thread its own dedicated {kw} instance.")
    print(f"{DIM}{'='*60}{RESET}\n")