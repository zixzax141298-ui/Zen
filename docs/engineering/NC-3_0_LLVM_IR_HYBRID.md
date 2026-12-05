# NC-3.0 — Hybrid LLVM IR Emission

**Status:** Experimental slice under `NC-3_LLVM_BACKEND_CHANGE_PLAN.md`.
**Depends on:** NC-0 C emission, host `clang`.

## What it is

```
Zen source → IR → optimize → C source → clang -emit-llvm -S → LLVM IR text
```

Public API: `compile_source_to_llvm_ir` / `compile_file_to_llvm_ir`.

## What it is not

- Not hand-written LLVM codegen from Zen IR
- Not an in-tree SSA / LLVM optimizer product
- Not a production native compiler
- Not a performance claim relative to CPython or rustc

## Why hybrid

Matching a dynamic `ZValue` ABI in pure LLVM IR is deferred to NC-3.1+.
NC-3.0 prioritizes **inspectable LLVM IR artifacts** and a testable gate
without inventing a second runtime.

## Verification

```bash
PYTHONPATH=src python -m pytest -q tests/test_llvm_backend.py
```
