# Changelog

## [Unreleased] — Array (Grammar v0.2)

### Added
- Array types `Array<T>`, typed declarations `let x: Array<T> = ...`, array literals `[...]`, and index reads `a[i]`.
- New AST nodes `TypeNode`, `ArrayLiteralExpr`, `IndexExpr`; `VarDecl.type_annotation` (optional, default None).
- Semantic diagnostics ZSS-S020..S024 for statically known Array type errors.
- Runtime element and assignment type checks; out-of-bounds index is an error.
- Index write `a[i] = x` (value semantics, copy-on-write), built-ins `length`, `append`, `remove` (reserved names, ZSS-S025/S026).
- Specification: `docs/engineering/ZSS-06_ARRAY_GRAMMAR_V0_2.md`. Tests: `tests/test_array_v02*.py`.

### Fixed
- ZSS-S025 now has a single English diagnostic that states the name is reserved and includes the symbol; the duplicate Indonesian message path was removed. Reserved names are never bound as user functions, and reserved parameter names are reported.
- Array element-type keys fail closed on malformed input in both the semantic analyzer and the interpreter.
- Restored `src/zen/runtime/interpreter.py` and `src/zen/semantic/analyzer.py`, which had been overwritten by placeholder text in two earlier commits on this branch. Tests: `tests/test_reserved_names_and_keys.py`.

### Not changed
- Iteration and array equality are not implemented. Memory budget is deferred.
- Grammar v0.1 text, `MAX_RUNTIME_STEPS` (50,000,000), Fuel Budget, C/LLVM backend (Array programs fail closed), ZIIF-01 fingerprint schema v1 (Array programs fail closed).

## [Unreleased] — NC-1 self-contained binary backend

### Added
- `compile_source_to_binary` / `compile_file_to_binary` / `find_c_compiler` / `run_compiled_binary` in `zen.compiler`.
- CLI `zen compile --cc` and `--run` build and execute a standalone host binary via the NC-1 API.
- Regression tests: `tests/test_nc1_binary.py`.
- Design note: `docs/engineering/NC-1_SELF_CONTAINED_BACKEND.md`.

### Clarification
- NC-1 binaries do not require the Python interpreter at runtime. They still require a host C toolchain at **build** time. This is not a production native compiler claim.

All notable project changes are recorded here.
This file distinguishes implemented functionality from specified syntax
and planned work.

## [Unreleased] — NC-0 C backend compiler pipeline

### Added
- Intermediate representation (`src/zen/ir`) and AST→IR lowering for the NC-0 subset.
- C backend (`src/zen/codegen`) emitting a self-contained C translation unit with an embedded prototype runtime.
- Public compile API (`zen.compiler.compile_source` / `compile_file`) and CLI command `zen compile` (`--cc`, `--run`).
- Equivalence tests (`tests/test_c_backend.py`) comparing interpreter results with compiled binaries when a system C compiler is available.
- Comparative micro-benchmark harness (`benchmarks/`).
- Design note: `docs/engineering/NC-0_C_BACKEND_FOUNDATION.md`.

### Limitations
- NC-0 is **not** a production native compiler. Integer values in the C backend are limited to signed 64-bit range.
- Nested functions, indirect calls, and full interpreter integer magnitude are out of scope.
- Benchmark numbers are host-specific development measurements, not product claims.

## [Unreleased] — numeric fault containment

### Fixed
- Arithmetic that would produce a non-finite float, including oversized integer division and integer-to-float conversion, now raises `ZenRuntimeError` (`Float result must be finite`). Raw `OverflowError` does not escape. Division by zero and integer-size errors keep their existing messages.

### Documentation
- `docs/03-language-specification.md` §9 now matches the implemented parser, semantic analyzer, and interpreter. v0.1 remains an engineering prototype. This entry is not a production-readiness claim.
- `docs/engineering/ZSS_PUBLIC_API_CONTRACT.md` records the numeric fault rule. Maturity stays “not production-ready.”
