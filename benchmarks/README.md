# Zen benchmarks (NC-0)

This directory holds **comparative micro-benchmarks** between the tree-walk
interpreter and the NC-0 C backend.

## Status

- **NC-0 only.** These measurements are not production performance claims.
- Integer magnitude in the C backend is limited to signed 64-bit values.
- Results depend on the host C compiler and CPU; record the exact command and
  host when citing numbers.

## How to run

```bash
PYTHONPATH=src python benchmarks/run_compare.py
```

Requires a system C compiler (`cc`, `gcc`, or `clang`).

## Honest interpretation

A faster C binary on a micro-benchmark does **not** mean Zen has a production
native compiler. It means the NC-0 pipeline can emit and run C for a supported
subset. Native compiler milestones (NC-1+) will expand IR, backends, and the
benchmark suite under separate Change Plans.
