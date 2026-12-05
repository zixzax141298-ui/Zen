# Zen benchmarks

Comparative micro-benchmarks between the tree-walk interpreter and the
compiled C backend (NC-0/NC-1 pipeline with NC-2 IR opts).

## Status

- Development measurement only — **not** a production performance claim.
- Integer magnitude in the C backend is limited to signed 64-bit values.
- Always record host OS, CPU, C compiler version, and git commit when citing numbers.

## How to run

```bash
PYTHONPATH=src python benchmarks/run_compare.py
```

Requires a system C compiler (`cc`, `gcc`, or `clang`) for the binary column.

## Suite (NC-2)

| Name | Intent |
|------|--------|
| `arith_dense` | Straight-line arithmetic |
| `loop_sum_1k` / `loop_sum_5k` | Tight while-loops |
| `call_loop` | Direct calls inside a loop |
| `branch_chain` | Constant branches (IR opts may fold) |

## Honest interpretation

A higher interpreter/binary ratio on one machine does **not** mean Zen has a
production native compiler. It only shows the current experimental pipeline
on that host.
