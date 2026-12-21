# Traceability Matrix — Language Foundation Contracts

**PR:** #93  
**Branch:** `feat/language-foundation-contracts`

Format: **Contract → Decision → Acceptance Test → Implementation Status → Evidence**

---

## Status keys

- **Impl:** ESTABLISHED surface / NOT_IMPLEMENTED / BLOCKED
- **Evidence:** NOT_TESTED (this PR is docs-only)

---

## Strings

| Contract | Decision | Tests | Impl | Evidence |
|---|---|---|---|---|
| S-STR-001 | — | AT-STR-001, AT-STR-002 | ESTABLISHED surface | NOT_TESTED |
| S-STR-002 | — | AT-STR-003, AT-STR-004, AT-STR-005 | ESTABLISHED surface | NOT_TESTED |
| S-STR-003 | — | AT-STR-006 | ESTABLISHED surface | NOT_TESTED |
| S-STR-004 | — | AT-STR-007 | ESTABLISHED surface | NOT_TESTED |
| S-STR-005 | — | AT-STR-008, AT-STR-009 | ESTABLISHED surface | NOT_TESTED |
| S-STR-006 | — | AT-STR-010 | ESTABLISHED surface | NOT_TESTED |
| S-STR-007 | — | AT-STR-011 | ESTABLISHED surface | NOT_TESTED |
| S-STR-008 | — | AT-STR-012 | ESTABLISHED surface | NOT_TESTED |
| S-STR-009 | — | (covered indirectly by absence of mutation API tests) | ESTABLISHED surface | NOT_TESTED |
| Concatenation | OD-STR-001 | AT-STR-013 | BLOCKED | NOT_TESTED |
| String index | OD-STR-002, OD-STR-003, OD-IDX-005 | AT-STR-014, AT-IDX-011 | BLOCKED | NOT_TESTED |
| String order | OD-STR-005 | AT-STR-015 | BLOCKED feature / current `<` on strings errors | NOT_TESTED |
| Unicode model | OD-STR-003 | AT-STR-014, AT-IDX-011 | BLOCKED | NOT_TESTED |
| Runtime string size | OD-STR-007, OD-RES-003 | AT-RES-008 | BLOCKED | NOT_TESTED |

---

## Mutability / const

| Contract | Decision | Tests | Impl | Evidence |
|---|---|---|---|---|
| S-MUT-001 | — | AT-MUT-001, AT-MUT-004 | ESTABLISHED surface | NOT_TESTED |
| S-MUT-002..004 | — | AT-MUT-002, AT-MUT-003 | ESTABLISHED surface | NOT_TESTED |
| S-MUT-005 | — | AT-MUT-005 | ESTABLISHED surface | NOT_TESTED |
| S-MUT-006 | — | AT-MUT-006 | ESTABLISHED surface | NOT_TESTED |
| S-MUT-007 | — | AT-MUT-007 | ESTABLISHED surface | NOT_TESTED |
| Indexed assign | OD-MUT-003 | AT-MUT-008, AT-IDX-007 | BLOCKED | NOT_TESTED |
| Deep const | OD-MUT-001, OD-MUT-002 | AT-MUT-009 | BLOCKED | NOT_TESTED |

---

## Runtime errors

| Contract | Decision | Tests | Impl | Evidence |
|---|---|---|---|---|
| S-ERR-003 | — | AT-ERR-001 | ESTABLISHED surface | NOT_TESTED |
| S-ERR-004 | — | AT-ERR-002 | ESTABLISHED surface | NOT_TESTED |
| S-ERR-009 | — | AT-ERR-003..006 | ESTABLISHED surface | NOT_TESTED |
| S-ERR-007 | — | AT-ERR-007 | ESTABLISHED surface | NOT_TESTED |
| S-ERR-008 | — | AT-ERR-008 | ESTABLISHED surface | NOT_TESTED |
| S-ERR-006 | — | AT-ERR-009 | ESTABLISHED surface | NOT_TESTED |
| S-ERR-010 | — | AT-ERR-010 | ESTABLISHED surface | NOT_TESTED |
| Error codes | OD-ERR-001 | AT-ERR-011 | BLOCKED | NOT_TESTED |

---

## Resource limits

| Contract | Decision | Tests | Impl | Evidence |
|---|---|---|---|---|
| Source limit | — | AT-RES-001 | ESTABLISHED surface | NOT_TESTED |
| Identifier limit | — | AT-RES-002 | ESTABLISHED surface | NOT_TESTED |
| AST/parser limits | — | AT-RES-003, AT-RES-004 | ESTABLISHED surface | NOT_TESTED |
| No truncation | — | AT-RES-005 | ESTABLISHED surface | NOT_TESTED |
| Array length max | OD-RES-001, OD-ARR-009 | AT-RES-006, AT-ARR-009 | BLOCKED | NOT_TESTED |
| Aggregate array storage | OD-RES-002 | AT-RES-007 | BLOCKED | NOT_TESTED |
| Runtime string size | OD-RES-003 | AT-RES-008 | BLOCKED | NOT_TESTED |

---

## Arrays / indexing / composites

| Contract | Decision | Tests | Impl | Evidence |
|---|---|---|---|---|
| S-ARR-000 (no arrays in v0.1) | — | AT-ARR-* (current syntax reject path) | ESTABLISHED absence | NOT_TESTED |
| Introduce arrays | OD-ARR-001 | AT-ARR-001..010 | BLOCKED | NOT_TESTED |
| Literal form | OD-ARR-002 | AT-ARR-001, AT-ARR-002 | BLOCKED | NOT_TESTED |
| Nested arrays | OD-ARR-006 | AT-ARR-003 | BLOCKED | NOT_TESTED |
| Empty arrays | OD-ARR-007 | AT-ARR-001 | BLOCKED | NOT_TESTED |
| Trailing comma | OD-ARR-008 | AT-ARR-004 | BLOCKED | NOT_TESTED |
| Heterogeneous | OD-ARR-003 (CLOSED: homogeneous) | AT-ARR-006 | IMPLEMENTED in PR #94 (unmerged) | OBSERVED (local, PR #94 branch): `ArraySemanticTests.test_mixed_literal_rejected` in `tests/test_array_v02.py`, `test_array_rejects_heterogeneous_construction` and `test_array_rejects_bool_in_int` in `tests/test_audit_fixes.py`. Remote CI: NOT_TESTED |
| Value/reference | OD-ARR-005 (CLOSED: value semantics) | AT-ARR-007, AT-ARR-010, AT-DS-004 | IMPLEMENTED in PR #94 (unmerged) | OBSERVED (local, PR #94 branch): `IndexWriteTests.test_value_semantics_alias_unchanged` in `tests/test_array_v02_ops.py`. Remote CI: NOT_TESTED |
| Growable | OD-ARR-004 | AT-ARR-008 | BLOCKED | NOT_TESTED |
| S-IDX-000 (no index syntax) | — | AT-IDX-* current syntax reject | ESTABLISHED absence | NOT_TESTED |
| Index form | OD-IDX-001 | AT-IDX-001..007 | BLOCKED | NOT_TESTED |
| Negative index | OD-IDX-004 | AT-IDX-004 | BLOCKED | NOT_TESTED |
| Index type | OD-IDX-002, OD-IDX-003 | AT-IDX-005 | BLOCKED | NOT_TESTED |
| Bounds messages/location | OD-BND-001, OD-BND-002 | AT-IDX-009, AT-IDX-010 | BLOCKED | NOT_TESTED |
| Non-disableable checks | OD-BND-003 | AT-IDX-008 | BLOCKED | NOT_TESTED |
| Maps/objects | OD-DS-001 | AT-DS-001 | BLOCKED | NOT_TESTED |
| Composite equality | OD-DS-002 | AT-DS-002, AT-ARR-010 | BLOCKED | NOT_TESTED |
| Identity op | OD-DS-003 | AT-DS-003 | BLOCKED | NOT_TESTED |
| Cycles | OD-DS-005 | AT-DS-005 | BLOCKED | NOT_TESTED |

---

## Coverage statement

- Every ESTABLISHED string/mut/error/limit contract above has at least one acceptance test ID.
- Every OPEN DECISION that gates a feature has at least one BLOCKED test ID, or is a pure policy decision referenced from dependent tests.
- No test claims PASS in this PR.
- Implementation status for new array/index/composite features remains **BLOCKED** until Owner decisions close.

---

*Rules First. Evidence Always.*
