# PR-A Body — Language Foundation Contracts (Remediation)

## Summary

Documentation-only language foundation contracts for Zen, remediated after ZENTY audit of PR #93.

**No** `src/**`, `tests/**`, dependency, or production runtime changes.

## Files

| Path | Purpose |
|---|---|
| `docs/engineering/contracts/RFC_LANGUAGE_FOUNDATION_CONTRACTS.md` | Contracts + full Open Decision analysis |
| `docs/engineering/contracts/ACCEPTANCE_TEST_INVENTORY.md` | 70 tests with POSITIVE/NEGATIVE/BOUNDARY, exact inputs, expected results |
| `docs/engineering/contracts/TRACEABILITY_MATRIX.md` | Contract → Decision → Test → Impl → Evidence |
| `docs/engineering/contracts/PR_A_BODY.md` | This description |

## Base

- Branch: `feat/language-foundation-contracts`
- Target: `main`
- Base SHA: `89c63a74a6346985bb20e54d33fefb735c719734`

## Remediation highlights

1. Acceptance tests now self-contained (input + expected + error category).
2. Each Open Decision has question, alternatives, tradeoffs, layer impacts, technical recommendation; **final decision remains OPEN**.
3. Status vocabulary: ESTABLISHED / PROPOSED / OPEN DECISION / NOT_IMPLEMENTED / NOT_TESTED / OBSERVED (host).
4. Python host details are OBSERVED only — not permanent Zen requirements.
5. Dedup: array introduction gated solely by **OD-ARR-001**; OD-DS-001 is maps/objects only.
6. Traceability matrix added.

## Counts

| Metric | Count |
|---|---:|
| Unique acceptance test IDs | 70 |
| ESTABLISHED-surface specs | 34 |
| BLOCKED feature specs | 36 |
| Primary Open Decision IDs | 47 |

## Merge authorization

**None.**

---

*Rules First. Evidence Always.*
