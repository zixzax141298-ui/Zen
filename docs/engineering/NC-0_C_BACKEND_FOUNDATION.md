# NC-0 — C Backend Compiler Pipeline Foundation

**Status:** Implementation introduced; not a production native compiler.
**Baseline (implementation start):** `c1b32e5` (main, post PR #77).

## Purpose

Establish the first compiler pipeline for Zen:

1. Validated AST → intermediate representation (IR)
2. IR → C source (self-contained translation unit)
3. CLI command `zen compile`
4. Equivalence tests against the tree-walk interpreter for a supported subset
5. A comparative micro-benchmark harness

## Non-goals (explicit)

- Production-ready native compiler
- Self-hosting Zen compiler
- Full integer magnitude parity with the Python interpreter (C uses int64)
- LLVM / machine-code backend
- Closures beyond top-level functions
- Indirect / higher-order calls (NC-0: direct identifier callees only)

## Architecture

| Layer | Ownership |
|-------|-----------|
| AST | Canonical program structure (unchanged contract) |
| IR (`src/zen/ir`) | Compiler-facing structured form |
| C backend (`src/zen/codegen`) | Emit C + embedded prototype runtime |
| `zen.compiler` | Fail-closed pipeline orchestration |
| CLI `compile` | User-facing entry |

## Supported subset

- Literals: null, bool, int (int64 range), float, string
- Unary: `!`, `-`
- Binary: arithmetic, comparison, `==` / `!=`, `&&` / `||` (short-circuit)
- `let` / `const`, assignment
- `if` / `else` / else-if, `while`, blocks
- Top-level `fn` + `return` + direct calls

## Roadmap

- **NC-1:** Stronger IR, object file / binary packaging
- **NC-2:** Optimizing IR passes + formal benchmark suite
- **NC-3:** Native / LLVM backend path under a separate Change Plan
- **NC-4:** Production hardening only after evidence gates

## Claim discipline

Passing NC-0 tests proves only the exercised subset and host C toolchain
behavior. It does **not** authorize production or mass-deployment claims.
