# Acceptance Test Inventory — Language Foundation Contracts

**Status:** SPECIFICATION ONLY  
**Companion:** `RFC_LANGUAGE_FOUNDATION_CONTRACTS.md`  
**Base SHA:** `89c63a74a6346985bb20e54d33fefb735c719734`

This inventory defines acceptance tests for language-foundation contracts.
It does **not** claim any test has PASSED. Implementation evidence belongs to future PRs.

**Counting rule:** Each `AT-*` row is one acceptance test. Total unique IDs are counted at the end.

**States:**

- `SPEC` — specified; not yet implemented as automated test on main
- `BLOCKED` — depends on one or more OPEN DECISIONS
- `ESTABLISHED-REF` — behavior already present on main; regression coverage expected to exist or be added without new language features

---

## 1. String behavior

| Test ID | Title | Contract refs | State | Depends on |
|---|---|---|---|---|
| AT-STR-001 | Double-quoted string literal evaluates to string value | S-STR-001 | ESTABLISHED-REF | — |
| AT-STR-002 | Single-quoted string literal evaluates to string value | S-STR-001 | ESTABLISHED-REF | — |
| AT-STR-003 | Escape `\n` produces newline character | S-STR-002 | ESTABLISHED-REF | — |
| AT-STR-004 | Escape `\t` produces tab character | S-STR-002 | ESTABLISHED-REF | — |
| AT-STR-005 | Escape `\\` produces backslash | S-STR-002 | ESTABLISHED-REF | — |
| AT-STR-006 | Unknown escape is lexical error | S-STR-003 | ESTABLISHED-REF | — |
| AT-STR-007 | Physical newline inside string is lexical error | S-STR-004 | ESTABLISHED-REF | — |
| AT-STR-008 | Decoded string at max length accepted | S-STR-005 | ESTABLISHED-REF | — |
| AT-STR-009 | Decoded string over max length is lexical error | S-STR-005 | ESTABLISHED-REF | — |
| AT-STR-010 | `==` on two equal strings is true | S-STR-006 | ESTABLISHED-REF | — |
| AT-STR-011 | `==` on string and number is false | S-STR-007 | ESTABLISHED-REF | — |
| AT-STR-012 | `+` on two strings is runtime error | S-STR-008 | ESTABLISHED-REF | — |
| AT-STR-013 | String concatenation feature | OD-STR-001 | BLOCKED | OD-STR-001 |
| AT-STR-014 | String indexing feature | OD-STR-002, OD-STR-003 | BLOCKED | OD-STR-002, OD-STR-003 |
| AT-STR-015 | String ordering operators | OD-STR-005 | BLOCKED | OD-STR-005 |

**String subtotal:** 15 tests (12 ESTABLISHED-REF, 3 BLOCKED)

---

## 2. Mutability and const

| Test ID | Title | Contract refs | State | Depends on |
|---|---|---|---|---|
| AT-MUT-001 | `let x = 1` then `x = 2` succeeds | S-MUT-001 | ESTABLISHED-REF | — |
| AT-MUT-002 | `const x = 1` then `x = 2` is error | S-MUT-002, S-MUT-004 | ESTABLISHED-REF | — |
| AT-MUT-003 | `const` without initializer is syntax/semantic error | S-MUT-002 | ESTABLISHED-REF | — |
| AT-MUT-004 | `let` without initializer binds null/uninitialized per current rules | S-MUT-001 | ESTABLISHED-REF | — |
| AT-MUT-005 | Assignment to undefined name is error | S-MUT-005 | ESTABLISHED-REF | — |
| AT-MUT-006 | Nested scope shadowing of `let` works | S-MUT-006 | ESTABLISHED-REF | — |
| AT-MUT-007 | Duplicate `let` in same scope is error | S-MUT-007 | ESTABLISHED-REF | — |
| AT-MUT-008 | Indexed assignment `a[i] = v` | OD-MUT-003 | BLOCKED | OD-MUT-003, OD-ARR-*, OD-IDX-* |
| AT-MUT-009 | Deep const for composites | OD-MUT-001, OD-MUT-002 | BLOCKED | OD-MUT-001, OD-MUT-002 |

**Mutability subtotal:** 9 tests (7 ESTABLISHED-REF, 2 BLOCKED)

---

## 3. Runtime errors (non-array)

| Test ID | Title | Contract refs | State | Depends on |
|---|---|---|---|---|
| AT-ERR-001 | Division by zero raises ZenRuntimeError | S-ERR-003 | ESTABLISHED-REF | — |
| AT-ERR-002 | Modulo by zero raises ZenRuntimeError | S-ERR-004 | ESTABLISHED-REF | — |
| AT-ERR-003 | Non-bool `if` condition raises error | S-ERR-009 | ESTABLISHED-REF | — |
| AT-ERR-004 | Non-bool `while` condition raises error | S-ERR-009 | ESTABLISHED-REF | — |
| AT-ERR-005 | Calling non-function raises error | S-ERR-009 | ESTABLISHED-REF | — |
| AT-ERR-006 | Wrong arity raises error | S-ERR-009 | ESTABLISHED-REF | — |
| AT-ERR-007 | Call depth limit raises error | S-ERR-007 | ESTABLISHED-REF | — |
| AT-ERR-008 | Runtime step limit raises error | S-ERR-008 | ESTABLISHED-REF | — |
| AT-ERR-009 | Integer bit limit raises error | S-ERR-006 | ESTABLISHED-REF | — |
| AT-ERR-010 | `return` at top level raises error | S-ERR-010 | ESTABLISHED-REF | — |
| AT-ERR-011 | Stable machine-readable error codes | OD-ERR-001 | BLOCKED | OD-ERR-001 |

**Runtime error subtotal:** 11 tests (10 ESTABLISHED-REF, 1 BLOCKED)

---

## 4. Resource limits

| Test ID | Title | Contract refs | State | Depends on |
|---|---|---|---|---|
| AT-RES-001 | Source over character limit is lexical error | §10.1 | ESTABLISHED-REF | — |
| AT-RES-002 | Identifier over 256 chars is lexical error | §10.1 | ESTABLISHED-REF | — |
| AT-RES-003 | AST node limit enforced | §10.1 | ESTABLISHED-REF | — |
| AT-RES-004 | Parser depth limit enforced | §10.1 | ESTABLISHED-REF | — |
| AT-RES-005 | Limits never silently truncate | §10.1 | ESTABLISHED-REF | — |
| AT-RES-006 | Max array length enforced | OD-RES-001 | BLOCKED | OD-RES-001, OD-ARR-* |
| AT-RES-007 | Max heap array storage enforced | OD-RES-002 | BLOCKED | OD-RES-002, OD-ARR-* |
| AT-RES-008 | Runtime-built string size limit | OD-RES-003 | BLOCKED | OD-RES-003 |

**Resource limit subtotal:** 8 tests (5 ESTABLISHED-REF, 3 BLOCKED)

---

## 5. Arrays (all blocked until Owner decisions)

| Test ID | Title | Contract refs | State | Depends on |
|---|---|---|---|---|
| AT-ARR-001 | Empty array literal parses and evaluates | OD-ARR-002, OD-ARR-007 | BLOCKED | OD-ARR-001, OD-ARR-002, OD-ARR-007 |
| AT-ARR-002 | Array literal with N elements | OD-ARR-002 | BLOCKED | OD-ARR-001, OD-ARR-002 |
| AT-ARR-003 | Nested array literal | OD-ARR-006 | BLOCKED | OD-ARR-001, OD-ARR-006 |
| AT-ARR-004 | Trailing comma policy | OD-ARR-008 | BLOCKED | OD-ARR-008 |
| AT-ARR-005 | Array length operation | proposed length op | BLOCKED | OD-ARR-001 |
| AT-ARR-006 | Heterogeneous elements policy | OD-ARR-003 | BLOCKED | OD-ARR-003 |
| AT-ARR-007 | Value vs reference assignment semantics | OD-ARR-005 | BLOCKED | OD-ARR-005 |
| AT-ARR-008 | Growable vs fixed length | OD-ARR-004 | BLOCKED | OD-ARR-004 |
| AT-ARR-009 | Max length rejection | OD-ARR-009, OD-RES-001 | BLOCKED | OD-ARR-009, OD-RES-001 |
| AT-ARR-010 | Array equality rules | OD-DS-003 | BLOCKED | OD-DS-003, OD-ARR-005 |

**Array subtotal:** 10 tests (0 runnable; 10 BLOCKED)

---

## 6. Indexing and bounds checking (blocked)

| Test ID | Title | Contract refs | State | Depends on |
|---|---|---|---|---|
| AT-IDX-001 | Read `a[0]` on non-empty array | OD-IDX-001 | BLOCKED | OD-ARR-*, OD-IDX-001 |
| AT-IDX-002 | Read last valid index | OD-IDX-001 | BLOCKED | OD-ARR-*, OD-IDX-* |
| AT-IDX-003 | Index equal to length is out-of-bounds error | bounds invariant | BLOCKED | OD-BND-*, OD-ARR-* |
| AT-IDX-004 | Negative index policy | OD-IDX-004 | BLOCKED | OD-IDX-004 |
| AT-IDX-005 | Non-integer index policy | OD-IDX-002, OD-IDX-003 | BLOCKED | OD-IDX-002, OD-IDX-003 |
| AT-IDX-006 | Index on non-array value is error | OD-IDX-001 | BLOCKED | OD-IDX-001 |
| AT-IDX-007 | Write `a[i] = v` when authorized | OD-MUT-003 | BLOCKED | OD-MUT-003, OD-ARR-* |
| AT-IDX-008 | Bounds checks cannot be disabled | OD-BND-003 | BLOCKED | OD-BND-003 |
| AT-IDX-009 | Out-of-bounds error is ZenRuntimeError | §9.3 | BLOCKED | OD-ARR-*, OD-BND-* |
| AT-IDX-010 | Out-of-bounds includes location when required | OD-BND-002 | BLOCKED | OD-BND-002 |
| AT-IDX-011 | String indexing policy | OD-IDX-005, OD-STR-002 | BLOCKED | OD-IDX-005, OD-STR-002 |
| AT-IDX-012 | Slice syntax policy | OD-IDX-007 | BLOCKED | OD-IDX-007 |

**Indexing/bounds subtotal:** 12 tests (12 BLOCKED)

---

## 7. Data structures (non-array composites)

| Test ID | Title | Contract refs | State | Depends on |
|---|---|---|---|---|
| AT-DS-001 | Map/object literal feature | OD-DS-002 | BLOCKED | OD-DS-002 |
| AT-DS-002 | Composite structural equality | OD-DS-003 | BLOCKED | OD-DS-003 |
| AT-DS-003 | Identity vs equality operators | OD-DS-004 | BLOCKED | OD-DS-004 |
| AT-DS-004 | Copy-on-assign vs shared reference | OD-DS-005 | BLOCKED | OD-DS-005 |
| AT-DS-005 | Cycle handling | OD-DS-006 | BLOCKED | OD-DS-006 |

**Data structure subtotal:** 5 tests (5 BLOCKED)

---

## 8. Counts (actual)

| Category | Total | ESTABLISHED-REF | BLOCKED | SPEC (other) |
|---|---:|---:|---:|---:|
| Strings | 15 | 12 | 3 | 0 |
| Mutability | 9 | 7 | 2 | 0 |
| Runtime errors | 11 | 10 | 1 | 0 |
| Resource limits | 8 | 5 | 3 | 0 |
| Arrays | 10 | 0 | 10 | 0 |
| Indexing/bounds | 12 | 0 | 12 | 0 |
| Data structures | 5 | 0 | 5 | 0 |
| **Grand total** | **70** | **34** | **36** | **0** |

Unique test IDs: **70**.

No test ID is reused across categories.

---

## 9. Traceability to RFC sections

| RFC section | Test ID prefix |
|---|---|
| §3 Arrays | AT-ARR-* |
| §4 Indexing | AT-IDX-* |
| §5 Bounds | AT-IDX-003, AT-IDX-008–010 |
| §6 Strings | AT-STR-* |
| §7 Data structures | AT-DS-* |
| §8 Mutability | AT-MUT-* |
| §9 Runtime errors | AT-ERR-* |
| §10 Resource limits | AT-RES-* |

---

## 10. Evidence rule

Implementation PRs must record, for each claimed test:

1. Command executed
2. Exit code
3. Passed / failed / skipped counts
4. Mapping to Test ID

**No PASS claim without that evidence.**

---

*Rules First. Evidence Always.*
