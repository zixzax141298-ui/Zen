# Changelog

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
