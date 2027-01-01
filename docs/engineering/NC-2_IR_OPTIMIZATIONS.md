# NC-2 — IR Optimizations & Benchmark Suite

**Status:** Implementation introduced on top of NC-0/NC-1.
**Depends on:** NC-0 IR, NC-1 binary packaging.

## Purpose

1. Add **conservative IR optimization passes** before C emission
2. Provide a **formal micro-benchmark harness** comparing interpreter vs compiled binary

## Passes (`src/zen/ir/optimize.py`)

| Pass | Behavior |
|------|----------|
| Constant folding | Fold pure literal unary/binary ops |
| Short-circuit fold | `false && x` → `false`; `true || x` → `true` when left is bool literal |
| Branch fold | `if (true/false)` / `while (false)` with literal conditions |
| Dead pure expr-stmt | Remove non-tail pure expression statements |

Semantics are preserved relative to the tree-walk interpreter for the NC-0 subset.
Division/modulo by zero is **not** folded (runtime error retained).

## Pipeline

```
parse → validate → semantic → lower → optimize (NC-2) → C emit → (optional) binary
```

`CompileResult.optimize_stats` reports rewrite counts.

## Benchmark harness

```bash
PYTHONPATH=src python benchmarks/run_compare.py
```

## Non-goals

- Global dataflow / SSA
- Inlining, loop-invariant code motion, strength reduction
- Claiming production optimizer parity with LLVM/GCC

## Next

- **NC-3:** native / LLVM backend under a separate Change Plan
