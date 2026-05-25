# Cache Advisor

A tool that automatically detects cache-unfriendly patterns in C code and suggests fixes.

## What it does

Cache Advisor runs your C program through Valgrind's Cachegrind profiler, identifies lines with high cache miss counts, and analyzes the code structure to detect known inefficiency patterns.

## Detected patterns

**1. Loop Order Mismatch**
Detects 2D/3D array accesses where the loop order causes column-major traversal of a row-major array — one of the most common causes of cache misses in C.

**2. Pointer Chasing**
Detects linked list or tree traversal where each iteration follows a pointer to a potentially non-contiguous memory location.

**3. Large Struct Field Access**
Detects loops that access a single field of a large struct array, causing the entire struct to be loaded into cache despite only a small fraction being used.

## Requirements

- Linux (or WSL)
- Python 3.10+
- Valgrind
- GCC
- tree-sitter and tree-sitter-c Python packages

## Installation

```bash
sudo apt install valgrind gcc
pip3 install tree-sitter tree-sitter-c --break-system-packages
```

## Usage

### Auto mode (recommended)

```bash
python3 main.py your_program.c
```

This compiles your program, runs Cachegrind, and analyzes the output automatically.

### Manual mode

```bash
gcc -g -O1 -o program your_program.c
valgrind --tool=cachegrind --cache-sim=yes ./program
cg_annotate cachegrind.out.<pid> > annotated.txt
python3 main.py annotated.txt your_program.c
```

## Example output

```
============================================================
  CACHE ADVISOR - 1 issue(s) found
============================================================

[Issue 1] Loop Order Mismatch
  File  : matrix.c
  Line  : 13
  Code  : arr[i][j]
  Stats : 63,499 last-level cache misses

  Problem:
    'i' is the inner loop variable but appears
    in the leftmost index of 'arr[i][j]'.
    In C, 2D arrays are stored row-major, so the leftmost
    index should change slowest (outer loop).

  Fix:
    Change 'arr[i][j]' to 'arr[j][i]'
    or swap your loop order so 'i' is innermost.
```

## Project structure

```
cache_advisor/
├── main.py               # entry point
├── cachegrind_parser.py  # parses cg_annotate output
├── source_analyzer.py    # extracts code structure with tree-sitter
├── pattern_detector.py   # detects known bad patterns
├── reporter.py           # formats and prints findings
└── test/
    ├── matrix.c          # loop order mismatch test
    ├── linked_list.c     # pointer chasing test
    ├── matmul.c          # matrix multiplication test
    ├── struct_access.c   # large struct field access test
    └── edge_cases.c      # edge case tests
```

## Limitations

- Only analyzes C source files
- Requires the program to actually execute the buggy code path
- Cache simulation is approximate (Valgrind uses a simplified cache model)
- Multi-file projects require passing the specific hot source file