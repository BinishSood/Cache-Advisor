# Cache Advisor

A profile-guided static analysis tool that automatically detects cache inefficiency patterns in C and C++ programs — and suggests concrete fixes, including generating optimized tiled code and flagging false sharing in multithreaded code.

Built on top of Valgrind's Cachegrind profiler, Linux `perf c2c`, and tree-sitter's C/C++ parsers.

---

## The problem it solves

Valgrind's Cachegrind tells you *where* cache misses happen. It does not tell you *why*, or *what to fix*. That gap — between "line 47 has 50,000 LLC misses" and "swap your loop order" — is what Cache Advisor fills.

For multithreaded programs, `perf c2c` identifies cache lines that different threads are fighting over — but it does not tell you which variables or struct fields are involved, or how to fix it. Cache Advisor connects the profiler output to your source code via AST analysis and produces a concrete fix.

---

## What it detects

### 1. Loop Order Mismatch
C and C++ store 2D arrays in row-major order. Accessing them column-major causes a cache miss on every single access.

```c
// BAD — 'i' is the inner loop variable but appears in the leftmost index
for (int j = 0; j < N; j++)
    for (int i = 0; i < N; i++)
        sum += arr[i][j];   // cache miss on every access

// GOOD
for (int i = 0; i < N; i++)
    for (int j = 0; j < N; j++)
        sum += arr[i][j];   // sequential access, cache friendly
```

### 2. Pointer Chasing
Linked list and tree traversal follows pointers to non-contiguous memory locations, causing a cache miss on every node access.

```c
while (node != NULL) {
    sum += node->value;
    node = node->next;   // jumps to random memory location
}
```

### 3. Large Struct Field Access
When only one field of a large struct is accessed in a loop, the entire struct is loaded into cache — wasting most of it.

```c
typedef struct {
    int id;
    char padding[256];   // large field
    int value;           // only this is accessed
} Item;

for (int i = 0; i < N; i++)
    sum += items[i].value;   // loads 264 bytes, uses 4
```

### 4. Loop Tiling
Even with correct loop order, large working sets exceed L1 cache capacity. Loop tiling divides the iteration space into blocks that fit in cache.

Cache Advisor calculates the optimal block size for your hardware and generates the complete tiled code:

```c
/* Tiled version - block size: 32 */
#define BLOCK 32

for (int i = 0; i < N; i += BLOCK)
    for (int j = 0; j < N; j += BLOCK)
        for (int ii = i; ii < i + BLOCK && ii < N; ii++)
            for (int jj = j; jj < j + BLOCK && jj < N; jj++)
                C[ii][jj] = A[ii][jj] + B[ii][jj];
```

### 5. False Sharing (multithreaded programs)
When two threads write to different variables or struct fields that happen to share a 64-byte cache line, every write by one thread invalidates the other thread's cached copy of the entire line — even though the threads are touching logically independent data.

```c
struct counters {
    volatile long hits;    // thread 1 writes this
    volatile long misses;  // thread 2 writes this
} stats;
// hits and misses are 8 bytes apart — same cache line
// every write by either thread forces the other to re-fetch
```

Cache Advisor detects this using `perf c2c`, maps the contended cache line back to your source via AST analysis, and reports the fix: add `alignas(64)` to each contended field or variable so it lands on its own cache line. This is a hardware-guaranteed fix — a `alignas(64)` variable can never share a cache line with anything else, so there's no need to re-verify after applying it.

Findings are reported in three categories, and more than one can fire for the same physical cache line if warranted:
- **vars** — two or more plain global variables sharing a cache line
- **struct** — two or more fields of the same struct/class sharing a cache line
- **mixed** — a global variable and a struct field sharing a cache line, where the struct field's own struct doesn't already have its own dedicated finding

Supports C structs and C++ classes, plain global variables, and `std::atomic<T>` variables (`++`, `fetch_add`, `fetch_sub`, `store`, `exchange`, `compare_exchange_weak/strong`, and similar). Works on programs using pthreads, `std::thread`, or OpenMP.

---

## Installation

**For Cachegrind analysis (patterns 1–4):** Linux or any OS supported by Valgrind, Python 3.10+, GCC or G++, Valgrind. Works in VMs and containers.

**For false sharing detection as well as Cachegrind analysis (patterns 1–5):** Linux x86-64 with Intel Haswell+ or AMD Zen 4+, `perf` installed, hardware PMU access, Valgrind, Python 3.10+, GCC or G++, `binutils` (for `addr2line`). Does not work on ARM. Works on KVM VMs with PMU passthrough enabled; generally does not work on VirtualBox or Apple Silicon VMs.

### 1. Clone the repository

```bash
git clone https://github.com/BinishSood/cache-advisor.git
cd cache-advisor
```

### 2. Install system dependencies

For Cachegrind analysis only:
```bash
sudo apt install valgrind gcc g++
```

For false sharing detection, also install `perf` and `binutils`:
```bash
sudo apt install linux-tools-common linux-tools-$(uname -r) binutils
```

Note: `linux-tools-$(uname -r)` installs the perf build that matches your running kernel. If your kernel updates, re-run this command. `binutils` provides `addr2line`, used as a fallback when a `perf` version omits embedded line numbers from its report.

### 3. Install Python dependencies

```bash
pip3 install tree-sitter tree-sitter-c tree-sitter-cpp --break-system-packages
```

### 4. Allow perf access (required for false sharing detection)

By default, Linux restricts access to hardware performance counters. To enable `perf c2c`:

```bash
sudo sysctl kernel.perf_event_paranoid=-1
```

To persist this across reboots:

```bash
echo 'kernel.perf_event_paranoid=-1' | sudo tee -a /etc/sysctl.conf
```

This setting is only required for false sharing detection. Cachegrind-based analysis (patterns 1–4) works without it.

---

## Usage

### Auto mode

```bash
python3 main.py your_program.c
python3 main.py your_program.cpp
```

Cache Advisor compiles your program, runs Cachegrind, runs `perf c2c` (if the code is multithreaded), and reports all findings in a single unified report.

### Multi-file projects

```bash
python3 main.py main.c worker.c structs.h
```

or, as a directory:

```bash
python3 main.py src/
```

Directory mode finds all `.c`/`.cpp`/`.cc`/`.cxx` files recursively, confirms a file with `main()` exists, compiles everything together, and analyzes. Both forms compile and link all matched files into a single binary — listing files explicitly and pointing at a directory containing the same files are functionally equivalent, aside from directory mode's extra Makefile/`main()` sanity checks.

### Manual mode

For projects with complex build systems where auto-compile doesn't apply, you can supply pre-built profiler output directly. Cache Advisor automatically detects the file type by content.

**Cachegrind only (patterns 1–4):**
```bash
gcc -g -O1 -o program your_program.c
valgrind --tool=cachegrind --cache-sim=yes ./program
cg_annotate cachegrind.out.<pid> > annotated.txt

python3 main.py annotated.txt your_program.c
```

**perf c2c only (pattern 5 — false sharing):**
```bash
gcc -g -O2 -pthread -no-pie -o program your_program.c
perf c2c record -- ./program
perf c2c report --stdio -f > c2c_report.txt

python3 main.py c2c_report.txt your_program.c
```

`-no-pie` is required: PIE/ASLR randomizes the binary's load address on every run, so the runtime addresses `perf` records won't match the binary's static addresses, which breaks `addr2line` resolution. Auto mode already compiles with `-no-pie` for you; only manual mode needs it added explicitly. Note that manual mode cannot use the `addr2line` fallback at all (no compiled binary path is available to it), so `perf` versions that omit line numbers from their report will have those specific rows dropped in manual mode even though they'd resolve correctly in auto mode.

**Both together:**
```bash
python3 main.py annotated.txt c2c_report.txt your_program.c
```

Cache Advisor figures out which file is which from the content — no flags needed. Multiple source files are also supported:

```bash
python3 main.py annotated.txt c2c_report.txt src/main.c src/worker.c include/structs.h
```

---

## Options

| Flag | Description |
|---|---|
| `--threshold 0.05` | Only flag lines responsible for more than 5% of total LLC misses. Default is 1%. Increase to reduce noise on programs with many hotspots. |
| `--element-size 8` | Override array element size in bytes. Useful when the tool cannot detect the type (e.g. typedefs, templated types). Applies globally to all arrays. |
| `--probe-cache` | Measure actual L1/L2/L3 cache sizes using hardware timing. More accurate block size for loop tiling. |
| `--fs-hitm-threshold 10` | For false sharing: only report findings where at least one field has ≥10% HITM. Useful to filter low-confidence findings on noisy runs. |

---

## Example output

```
[1/6] Compiling 1 file(s)...
[2/6] Running Cachegrind (this may take a minute)...
[3/6] Analyzing cache behavior...
[4/6] Compiling with -pthread (false sharing)...
[5/6] Recording cache-to-cache events with perf c2c...
[6/6] Analyzing cache line sharing...

============================================================
  CACHE ADVISOR — 3 issue(s) found
============================================================

[Issue 1] Loop Order Mismatch
  File  : matmul.c
  Line  : 11
  Code  : B[k][j]
  Stats : 134,574,078 last-level cache misses

  Problem:
    'k' is the inner loop variable but appears
    in the leftmost index of 'B[k][j]'.
    In C/C++, 2D arrays are stored row-major, so the leftmost
    index should change slowest (outer loop).

  Fix:
    Change 'B[k][j]' to 'B[j][k]'
    or swap your loop order so 'k' is innermost.

============================================================

[Issue 2] Loop Tiling Required
  File  : matmul.c
  Line  : 11
  Code  : C[i][j]
  Stats : 134,574,078 last-level cache misses

  Problem:
    The working set of this loop nest exceeds L1 cache
    (32KB). Even with correct loop order,
    data is evicted before being reused, causing cache misses.

  Fix — Apply loop tiling with block size 32:

    /* Tiled version - block size: 32 */
    #define BLOCK 32

    for (int i = 0; i < N; i += BLOCK)
      for (int j = 0; j < N; j += BLOCK)
        for (int k = 0; k < N; k += BLOCK)
          for (int ii = i; ii < i+BLOCK && ii < N; ii++)
            for (int jj = j; jj < j+BLOCK && jj < N; jj++)
              for (int kk = k; kk < k+BLOCK && kk < N; kk++)
                C[ii][jj] += A[ii][kk] * B[jj][kk];

============================================================

[Issue 3] False Sharing Detected
  Struct : 'stats'

  Problem:
    File  : server.c
    Line  : 42
    Field : 'stats.hits' written by 'handle_request'  (75.0% HITM)

    File  : server.c
    Line  : 47
    Field : 'stats.misses' written by 'handle_error'  (25.0% HITM)

    'stats.hits' and 'stats.misses' together span 16 bytes of the cache line
    and share the same 64-byte cache line.
    When one thread writes to any of these fields, the CPU must invalidate
    the other threads' cached copies of the entire line.

  Fix:
    Add alignas(64) to each contended field in 'stats'
    so each field lands on its own cache line.
    Or give each thread its own dedicated struct instance.

============================================================
```

---

## How it works

### Cachegrind pipeline (patterns 1–4)

```
your_program.c
      │
      ▼
  [gcc/g++ -g -O1]                ← auto mode only
      │
      ▼
  [Cachegrind]
      │  "line 11 has 134M LLC misses"
      ▼
  [cachegrind_parser.py]
      │  [{file, line, d1mr, dlmr}, ...]
      ▼
  [source_analyzer.py]            ← tree-sitter parses C/C++ AST
      │  [{loop_vars, indices, pointer_chases, struct_info, loop_nest}, ...]
      ▼
  [pattern_detector.py]
      │  [{pattern, file, line, fix_details}, ...]
      ▼
  [reporter.py]                   ← unified report
```

### False sharing pipeline (pattern 5)

```
your_program.c
      │
      ▼
  [gcc/g++ -g -O2 -pthread -no-pie]
      │
      ▼
  [perf c2c record]
      │  hardware HITM samples → perf.data
      ▼
  [perf c2c report --stdio]
      │  "file:line has X% HITM on cache line 0x..."
      │  (falls back to addr2line when perf omits line numbers)
      ▼
  [perf_c2c_parser.py]
      │  [{cacheline, cl_offset, file, line, function, hitm_pct}, ...]
      ▼
  [source_analyzer.py]            ← same AST engine as above
      │  "line N writes to struct_var.field_name" or "...to global var_name"
      │  falls back to scanning the named function's body when the
      │  reported file is a library header (inlined std::atomic calls)
      ▼
  [false_sharing_detector.py]
      │  groups by cache line, validates globals, deduplicates
      │  overlapping/duplicate samples, classifies into
      │  vars / struct / mixed
      ▼
  [false_sharing_reporter.py]
      │  formats finding with fix suggestion
      ▼
  [reporter.py]                   ← unified report with all findings
```

Both pipelines run automatically. If the source is not multithreaded, the false sharing pipeline is skipped. If `perf c2c` is not supported on the hardware, it is skipped with an explanation and Cachegrind analysis still completes normally.

---

## Cache probe

The `--probe-cache` flag compiles and runs a hardware timing probe ([cache_probe/cache_probe.cpp](cache_probe/cache_probe.cpp)) that measures your actual L1, L2, and L3 cache sizes by observing access latency spikes at increasing array sizes. This uses the pointer chasing technique — a well-known method for cache characterization.

On systems where sysfs does not expose cache info (VMs, some containers), this gives accurate hardware measurements for better tiling block size calculation.

---

## False sharing detection — requirements and limitations

### Hardware requirements
`perf c2c` relies on Intel PEBS (Precise Event Based Sampling):
- **Intel**: Haswell (2013) and later
- **AMD**: Zen 4 and later (via IBS)
- **ARM**: not supported
- **VMs**: KVM with PMU passthrough enabled typically works. VirtualBox and Apple Silicon VMs (UTM/QEMU) generally do not. Cloud VMs vary — bare-metal instances typically work, shared instances typically do not.

If `perf c2c` is not supported on your hardware or VM, Cache Advisor detects this automatically, prints an explanation, and skips false sharing analysis — Cachegrind-based analysis still runs and reports fully.

### What it can detect
- Structs and C++ classes with fields written by different threads on the same cache line, reported with the field span correctly recomputed even when perf scatters the same contention across multiple sample addresses
- Both `struct Foo { ... } var;` (inline) and separately declared structs/classes
- Pointer-to-struct patterns (`struct Foo *p; p->field++`)
- Array-of-structs patterns (`arr[i].field++`) — finding is always hardware-confirmed by perf
- Structs defined in header files (when the header is passed alongside the source file)
- Plain global variables written by different threads on the same cache line, distinguished from same-named local variables and loop counters even when those happen to live elsewhere in the same file
- `static` local variables — these have static storage duration just like true globals and are recognized as genuine false-sharing candidates, even though their name is only visible inside the function that declares them
- `std::atomic<T>` variables, including when GCC inlines the atomic operation into a libstdc++ header (e.g. `atomic_base.h`) — the tool recovers the real call site by scanning the reported function's body in your source, rather than dropping the finding
- A mix of global variables and struct fields contending on the same cache line
- Structs with unrecognized field types (e.g. typedefs) — byte distance computed from perf's cache-line offset data rather than AST analysis; fix suggestion still generated

### What it cannot detect
- False sharing between adjacent array indices (`counters[0]` vs `counters[1]`) — requires runtime knowledge of which thread accesses which index
- Chained pointer dereferences (`p->q->field`) — write target detection handles one level of indirection only
- `std::atomic` methods with non-standard names or wrapped in abstractions

### Known tradeoff: same function name across multiple files
If two different source files each define a function with the same name (e.g. two files both have a file-local `static void worker()`), and a contention event needs to be recovered via the function-name fallback (the inlined-`std::atomic` case above), the tool attributes the event to the first matching file it finds. This is a deliberate best-effort choice: the alternative — dropping the row whenever a name collision exists — was tried and rejected, because it silently lost real, hardware-confirmed findings whenever a collision happened to occur on a cache line that genuinely mattered. The tradeoff is that in this specific, fairly narrow scenario, the variable name attributed to a finding could occasionally be the wrong file's, even though the underlying contention is real.

### Sampling variance
`perf c2c` is sampling-based, and can report the same physical contention scattered across multiple sample addresses, or as overlapping-but-not-identical subsets of a struct's fields, across different runs or even within one run. The tool merges these automatically — duplicate and overlapping findings for the same struct or cache line are combined into a single comprehensive finding rather than reported separately. On programs with very low contention (few total HITM events), results can still vary between runs at the margins. Running the tool multiple times and checking for consistent findings is recommended for low-confidence cases. Use `--fs-hitm-threshold` to filter these out.

### Platform note
Struct field alignment and padding are governed by the platform ABI — this tool assumes the System V AMD64 ABI (Linux/macOS x86-64), which is also what `alignas(64)` fix suggestions are computed against. Behavior on other ABIs (e.g. Windows LLP64) is not validated.

---

## Assumptions and limitations

### Cachegrind analysis
- **Loop bounds**: if bounds are variable (e.g. `N`), the tool resolves them from `#define` and `const int` declarations. Computed or runtime bounds are not supported.
- **Element type detection**: uses the AST to resolve array element types. Falls back to regex. Templated types such as `std::vector<std::vector<int>>` cannot be resolved — defaults to 4 bytes (int). Use `--element-size` to override.
- **`--element-size` is global**: applies to every array on every hot line, not to a specific array.
- **Struct size**: calculated by summing known primitive field sizes. Compiler padding and bitfields are not accounted for — the estimated size may differ from `sizeof`. The tool warns when this happens.
- **1D flat arrays with computed indices**: patterns like `arr[i*N+j]` are not detected as loop order mismatches — only `arr[i][j]` style 2D array indexing is analyzed.
- **Pointer chasing in recursive functions**: not detected. Only loop-body pointer updates are analyzed.
- **Dynamic patterns only**: only code paths actually executed during the Cachegrind run are analyzed.
- **Compiler optimization**: compiles with `-O1`. Higher optimization levels may hide patterns.

### False sharing analysis
- **Array-of-structs**: when two threads write to fields of adjacent array elements (e.g. `arr[0].a` and `arr[1].b`), the finding is always hardware-confirmed by perf. The reported byte distance reflects intra-struct field offsets, which may differ from the actual across-element distance.
- **Multi-file projects**: struct definitions in header files are found only if the header is explicitly passed to the tool alongside the source file. See also the function-name-collision tradeoff noted above for multi-file projects specifically.
- **Fixes are hardware-guaranteed**: `alignas(64)` is a compiler- and hardware-enforced guarantee, not a heuristic — once applied, the fixed field or variable cannot share a cache line with anything else, so there's no need to re-run the tool to verify the fix worked.

---

## Project structure

```
cache_advisor/
├── main.py                      # argument parsing, mode detection, top-level orchestration
├── cachegrind_parser.py         # parses cg_annotate output, extracts hot lines
├── source_analyzer.py           # tree-sitter AST analysis (shared by both pipelines)
├── pattern_detector.py          # Cachegrind pattern detection rules
├── reporter.py                  # unified report formatting and output
├── loop_tiler.py                # block size calculation and tiled code generation
├── perf_c2c_parser.py           # parses perf c2c report --stdio output
├── false_sharing_detector.py    # false sharing detection logic
├── false_sharing_reporter.py    # false sharing finding formatting
├── false_sharing_pipeline.py    # perf c2c sub-pipeline orchestration
├── cache_probe/
│   └── cache_probe.cpp          # hardware cache size measurement
```

---

## Languages supported

| Language | Loop Order | Pointer Chasing | Struct Stride | Loop Tiling | False Sharing |
|---|---|---|---|---|---|
| C | ✅ | ✅ | ✅ | ✅ | ✅ |
| C++ | ✅ | ✅ | ✅ | ✅ | ✅ (structs, classes, atomics) |

C++ `std::vector<T>` subscript access is detected correctly. Nested `vector<vector<T>>` is detected but note that its rows are non-contiguous in memory — a flat `vector<T>` with manual indexing is always preferable for performance.

---

## License

MIT License.