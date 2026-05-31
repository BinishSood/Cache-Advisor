# Cache Advisor

A static analysis tool that automatically detects cache-unfriendly patterns in C and C++ programs and suggests concrete fixes — including generating optimized tiled code.

Built on top of Valgrind's Cachegrind profiler and tree-sitter's C/C++ parsers.

---

## The problem it solves

Valgrind's Cachegrind tells you *where* cache misses happen. It does not tell you *why*, or *what to fix*. That gap — between "line 47 has 50,000 LLC misses" and "swap your loop order" — is what Cache Advisor fills.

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

Detected for multidimensional arrays in both C and C++.

---

### 2. Pointer Chasing
Linked list and tree traversal follows pointers to non-contiguous memory locations, causing a cache miss on every node access.

```c
while (node != NULL) {
    sum += node->value;
    node = node->next;   // jumps to random memory location
}
```

Detected across nested loops. Each independent pointer chain is reported separately.

---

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

---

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

---

## Installation

**Requirements:** Linux (x86-64 or ARM64), Python 3.10+, GCC or G++, Valgrind.

1. Clone the repository:
```bash
git clone https://github.com/BinishSood/cache-advisor.git
cd cache-advisor
```

2. Install system dependencies:
```bash
sudo apt install valgrind gcc g++
```

3. Install Python dependencies:
```bash
pip3 install tree-sitter tree-sitter-c tree-sitter-cpp --break-system-packages
```

---

## Usage

Run Cache Advisor from anywhere — point it at your source file or project directory.

### Auto mode — just point it at your source file

```bash
python3 /path/to/cache_advisor/main.py your_program.c
python3 /path/to/cache_advisor/main.py your_program.cpp
```

Cache Advisor compiles your program, runs Cachegrind, and analyzes the results automatically.

### Directory mode — multi-file projects

```bash
python3 /path/to/cache_advisor/main.py src/
```

Finds all `.c` and `.cpp` files, detects which has `main()`, compiles them together, and analyzes.

### Manual mode — if you already have Cachegrind output

```bash
gcc -g -O1 -o program your_program.c
valgrind --tool=cachegrind --cache-sim=yes ./program
cg_annotate cachegrind.out.<pid> > annotated.txt

python3 /path/to/cache_advisor/main.py annotated.txt your_program.c
```

---

## Options

| Flag | Description |
|---|---|
| `--probe-cache` | Measure actual L1/L2/L3 cache sizes using hardware timing. More accurate block size calculation for loop tiling. |
| `--threshold 0.05` | Only flag lines responsible for more than 5% of total LLC misses. Default is 1%. Increase to reduce noise on programs with many hotspots. |
| `--element-size 8` | Override array element size in bytes. Useful when the tool cannot detect the type (e.g. typedefs, templated types). **This is a global override — it applies to all arrays on all hot lines, not to a specific array.** |

---

## Example output

```
============================================================
  CACHE ADVISOR — 2 issue(s) found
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

  Note: Multiple arrays accessed on this line.
  Fixing one array's access pattern may affect
  others. Review all accesses together before
  applying the fix.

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
                for (int ii = i; ii < i + BLOCK && ii < N; ii++)
                    for (int jj = j; jj < j + BLOCK && jj < N; jj++)
                        for (int kk = k; kk < k + BLOCK && kk < N; kk++)
                            C[ii][jj] += A[ii][kk] * B[jj][kk];

============================================================
```

---

## How it works

```
your_program.c
      │
      ▼
  [Cachegrind]
      │
      │  "line 11 has 134M LLC misses"
      ▼
  [cachegrind_parser.py]
      │
      │  [{file, line, d1mr, dlmr}, ...]
      ▼
  [source_analyzer.py]          ← tree-sitter parses C/C++ AST
      │
      │  [{loop_vars, indices, pointer_chases, struct_info, loop_nest}, ...]
      ▼
  [pattern_detector.py]
      │
      │  [{pattern, file, line, fix_details}, ...]
      ▼
  [reporter.py]
      │
      ▼
  Human-readable output with color, fix suggestions, and generated code
```

**Cachegrind** identifies where misses happen. **tree-sitter** parses the source code into an AST. **pattern_detector** applies rules to find known bad patterns. **reporter** formats the findings and reports corrected code.

---

## Cache probe

The `--probe-cache` flag compiles and runs a hardware timing probe ([cache_probe/cache_probe.cpp](cache_probe/cache_probe.cpp)) that measures your actual L1, L2, and L3 cache sizes by observing access latency spikes at increasing array sizes. This uses the pointer chasing technique — a well-known method for cache characterization.

On systems where sysfs does not expose cache info (VMs, some containers), this gives accurate hardware measurements for better tiling block size calculation.

---

## Assumptions and limitations

- **Loop bounds**: if bounds are variable (e.g. `N`), the tool resolves them from `#define` and `const int` declarations. Computed bounds are not supported.

- **Element type detection**: uses tree-sitter's AST to resolve array element types from declarations. Falls back to regex for cases the AST cannot resolve. Uses the largest detected type across all arrays for a conservative block size. Templated types such as `std::vector<std::vector<int>>` cannot be resolved — the tool warns and defaults to 4 bytes (int). Use `--element-size` to override.

- **`--element-size` is global**: the override applies to every array on every hot line, not to a specific array. If your program mixes arrays of different element sizes, the override may produce inaccurate block sizes for some of them.

- **Struct size**: calculated by summing known primitive field sizes. Bitfields and compiler padding (e.g. alignment padding inserted between fields) are not accounted for — the estimated size may differ from `sizeof`. Typedefs and nested structs may also produce approximate sizes. The tool warns when this happens.

- **Loop tiling threshold**: the working set estimate uses the number of loops as the dimension count, which may overestimate for arrays with fewer dimensions than loops (e.g. a 2D array inside a 3-loop nest). Tiling may be suggested when it isn't strictly necessary, but the generated tiled code is always valid.

- **Pointer chasing in recursive functions**: not detected. The tool only analyzes pointer updates within loop bodies. Traversal implemented via recursion (e.g. tree walks, recursive list processing) produces no finding.

- **Cache line size**: detected from `/sys/devices/system/cpu/cpu0/cache/index0/coherency_line_size`. Defaults to 64 bytes.

- **L1 cache size**: detected from sysfs or `getconf`, with `--probe-cache` as the most accurate option. Defaults to 32KB.

- **Compiler optimization**: compiles with `-O1`. Higher optimization levels may hide patterns by reordering memory accesses.

- **Dynamic patterns only**: only code paths actually executed during the Cachegrind run are analyzed.

- **False sharing**: not detected. Detecting false sharing in multithreaded code requires inter-thread analysis beyond the scope of this tool.

---

## Project structure

```
cache_advisor/
├── main.py                # entry point and pipeline orchestration
├── cachegrind_parser.py   # parses cg_annotate output, extracts hot lines
├── source_analyzer.py     # tree-sitter AST analysis of hot lines
├── pattern_detector.py    # applies detection rules, produces findings
├── reporter.py            # formats and prints findings with color
├── loop_tiler.py          # block size calculation and tiled code generation
├── cache_probe/
│   └── cache_probe.cpp    # hardware cache size measurement via pointer chasing
```

---

## Languages supported

| Language | Loop Order | Pointer Chasing | Struct Stride | Loop Tiling |
|---|---|---|---|---|
| C | ✅ | ✅ | ✅ | ✅ |
| C++ | ✅ | ✅ | ✅ | ✅ |

C++ `std::vector<T>` subscript access is detected correctly. Nested `vector<vector<T>>` is detected but note that its rows are non-contiguous in memory — a flat `vector<T>` with manual indexing is always preferable for performance.

---

## License

MIT License.