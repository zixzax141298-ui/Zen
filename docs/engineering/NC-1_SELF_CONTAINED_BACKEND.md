# NC-1 — Self-Contained Backend

**Status:** Implementation introduced on top of NC-0.
**Depends on:** NC-0 IR + C emission.

## Purpose

Turn NC-0 C emission into a **first-class binary packaging path**:

1. Public API: `compile_source_to_binary` / `compile_file_to_binary`
2. Host C toolchain discovery (`find_c_compiler`)
3. Standalone binary execution helper (`run_compiled_binary`)
4. CLI `zen compile --cc` / `--run` using the same API
5. Regression tests that execute binaries without the Python interpreter

## What “self-contained” means here

- The **generated binary** does not embed or call CPython at runtime.
- Build still uses a **host C compiler** (`cc` / `gcc` / `clang`) on the build machine.
- This is **not** a Zen-native machine-code backend and not a production compiler.

## Non-goals

- LLVM / custom codegen to machine code
- Cross-compilation matrix as a product claim
- Full integer magnitude parity with the interpreter
- Self-hosting

## Verification

```bash
PYTHONPATH=src python -m compileall -q src/zen
PYTHONPATH=src python -m pytest -q tests/test_c_backend.py tests/test_nc1_binary.py
PYTHONPATH=src python -m pytest -q
```

## Next

- **NC-2:** optimizing IR passes + formal benchmark suite
- **NC-3:** native / LLVM backend under a separate Change Plan
