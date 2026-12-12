# PR-A Body — Language Foundation Contracts

## Summary

This PR adds **documentation-only** language foundation contracts for Zen:

- Array contracts
- Indexing
- Bounds checking
- String behavior
- Data structures
- Mutability and const semantics
- Runtime errors
- Resource limits
- Acceptance test specification

**No changes** under `src/**`, `tests/**`, dependencies, or production runtime.

## Files

| Path | Purpose |
|---|---|
| `docs/engineering/contracts/RFC_LANGUAGE_FOUNDATION_CONTRACTS.md` | Contract RFC with ESTABLISHED / PROPOSED / OPEN DECISION markers |
| `docs/engineering/contracts/ACCEPTANCE_TEST_INVENTORY.md` | 70 unique acceptance test IDs with traceability |
| `docs/engineering/contracts/PR_A_BODY.md` | This PR description source |

## Base

- Branch: `feat/language-foundation-contracts`
- Target: `main`
- Base SHA: `89c63a74a6346985bb20e54d33fefb735c719734`

## Design discipline

- Existing v0.1 behavior (strings, const, limits, errors) is recorded as **ESTABLISHED** from current `main` sources.
- Arrays are **not** in v0.1; all array/index language features are **OPEN DECISION**.
- No final decisions were invented for Owner-undecided items.
- Opening this PR is **not** contract approval and **not** authorization to implement.

## Acceptance test counts

| Metric | Count |
|---|---:|
| Total unique test IDs | 70 |
| ESTABLISHED-REF (current language) | 34 |
| BLOCKED on OPEN DECISION | 36 |

## OPEN DECISIONS (high level)

See RFC for full tables. Categories:

- OD-ARR-001 … OD-ARR-010 (arrays)
- OD-IDX-001 … OD-IDX-007 (indexing)
- OD-BND-001 … OD-BND-004 (bounds)
- OD-STR-001 … OD-STR-007 (string extensions)
- OD-DS-001 … OD-DS-006 (composites)
- OD-MUT-001 … OD-MUT-004 (composite mutability)
- OD-ERR-001 … OD-ERR-005 (error taxonomy extensions)
- OD-RES-001 … OD-RES-005 (composite resource limits)

## Verification performed for this PR

| Check | Result |
|---|---|
| Scope limited to docs under `docs/engineering/contracts/` | PASS (by construction) |
| No `src/**` or `tests/**` edits | PASS |
| Test IDs unique | PASS (70 unique AT-* IDs) |
| OPEN DECISION items not silently decided | PASS |
| Implementation PASS claims | None asserted |
| `git diff --check` | NOT_TESTED in this agent environment for local git; files authored via GitHub API without tab/whitespace corruption intended |

## PR-B dependency

PR-B (`feat/language-foundation-implementation`) **must not** implement OPEN DECISIONS and **must not** treat this PR as approval.

Until Owner closes required OPEN DECISIONS, PR-B is expected to remain **BLOCKED** for array/index/composite work.

## Merge authorization

**None.** Do not merge without explicit Owner instruction.

---

*Rules First. Evidence Always.*
