# NC-3 Change Plan — LLVM / Native Backend Path

## 1. Document Status

| Field | Value |
|-------|--------|
| Milestone | NC-3 |
| Plan version | 1.0 |
| Plan status | DRAFT — owner may approve scope |
| Implementation status | NC-3.0 slice may land under this plan only |
| Priority | Compiler experiment (after NC-0…NC-2) |

Approval of this plan authorizes only the stated phases. It does **not**
authorize marketing language such as “production native compiler”, “Rust-class
performance”, or “LLVM-quality SSA optimizer”.

## 2. Baseline

- Depends on: NC-0 IR + C backend, NC-1 binary packaging, NC-2 IR opts
- Branch context: experimental compiler pipeline (e.g. `feat/nc0-c-backend-compiler-pipeline`)
- Host tools: system `clang` preferred; `llvmlite` / `llc` **not** required for NC-3.0

## 3. Objective

Provide an **experimental LLVM IR emission path** for the same NC-0 language
subset already supported by the C backend, so that:

1. IR → LLVM bitcode/text can be inspected and tested
2. A host binary can be produced via `clang` without claiming a self-contained
   production codegen stack
3. Future work (true SSA, mem2reg, custom LLVM passes) has a documented gate

## 4. Phased scope

### NC-3.0 — LLVM IR text + hybrid link (this slice)

**In scope**

- Emit LLVM IR **text** (`.ll`) for program structure via `clang -emit-llvm` on NC-0 C emission
- Public API: `compile_source_to_llvm_ir`, `compile_file_to_llvm_ir`
- Equivalence/metadata tests when `clang` is available
- Design note + honest limitations

**Out of scope (NC-3.0)**

- Hand-written LLVM codegen from Zen IR
- In-tree LLVM optimizer / custom passes / SSA product
- Full integer magnitude / GC / objects / closures
- Self-hosting Zen compiler
- Performance product claims

### NC-3.1 — Runtime in LLVM IR (future)

Move runtime helpers into pure LLVM IR or bitcode; reduce C dependency.

### NC-3.2 — Tooling integration (future)

Optional `llvmlite` or stable bitcode pipeline; opt pipeline gates under new plan.

### NC-3.3 — Production readiness (future, separate governance)

Only after explicit product requirements, threat model, and verification matrix.

## 5. Acceptance criteria (NC-3.0)

1. `compile_source_to_llvm_ir("1+2*3")` returns IR text containing `define`
2. When `clang` exists, hybrid path remains consistent with C pipeline metadata
3. Full existing pytest suite remains green (no weakened tests)
4. Docs state hybrid path + non-production status

## 6. Non-goals (explicit)

- SSA / optimizer kelas LLVM as a product feature
- Production performance claims
- Replacing the C backend in NC-3.0

## 7. Verification

```bash
PYTHONPATH=src python -m compileall -q src/zen
PYTHONPATH=src python -m pytest -q tests/test_llvm_backend.py tests/test_c_backend.py
PYTHONPATH=src python -m pytest -q
```

## 8. Stop conditions

Stop and re-plan if:

- CI lacks `clang` and tests cannot skip cleanly without weakening other suites
- Scope pressure toward “production native” without new requirements
