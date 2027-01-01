# Acceptance Test Inventory — Language Foundation Contracts

**Status:** SPECIFICATION ONLY  
**PR:** #93  
**Companion RFC:** `RFC_LANGUAGE_FOUNDATION_CONTRACTS.md`  
**Base SHA:** `89c63a74a6346985bb20e54d33fefb735c719734`

This inventory defines acceptance tests. It does **not** claim PASS.

## Field legend

| Field | Meaning |
|---|---|
| **ID** | Unique stable test id |
| **Category** | POSITIVE / NEGATIVE / BOUNDARY |
| **Input** | Exact source program or description of input |
| **Expected** | Expected value, accept, or error behavior |
| **Error** | Error category if failure expected; else `none` |
| **Contract** | Contract / decision refs |
| **Depends** | OPEN DECISION dependencies |
| **Impl** | ESTABLISHED on main / NOT_IMPLEMENTED / BLOCKED |
| **Evidence** | NOT_TESTED in this PR unless noted |

**Rule:** BLOCKED tests must not invent expected successful language behavior for undecided features. Their Expected field records the blocked condition.

---

## 1. Strings

### AT-STR-001
- **Category:** POSITIVE
- **Input:**
```zen
"hello"
```
- **Expected:** Runtime value is the string whose contents are `hello`
- **Error:** none
- **Contract:** S-STR-001
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR (docs-only)

### AT-STR-002
- **Category:** POSITIVE
- **Input:**
```zen
'hello'
```
- **Expected:** Runtime value is the string `hello`
- **Error:** none
- **Contract:** S-STR-001
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-003
- **Category:** POSITIVE
- **Input:**
```zen
"a\nb"
```
- **Expected:** String of length 3 with middle character newline
- **Error:** none
- **Contract:** S-STR-002
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-004
- **Category:** POSITIVE
- **Input:**
```zen
"a\tb"
```
- **Expected:** String with middle character tab
- **Error:** none
- **Contract:** S-STR-002
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-005
- **Category:** POSITIVE
- **Input:**
```zen
"a\\b"
```
- **Expected:** String with middle character backslash
- **Error:** none
- **Contract:** S-STR-002
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-006
- **Category:** NEGATIVE
- **Input:** source containing `"\q"` as a string literal
- **Expected:** Lexical error; program does not run
- **Error:** lexical / unknown escape
- **Contract:** S-STR-003
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-007
- **Category:** NEGATIVE
- **Input:** a string literal that contains a physical newline between quotes
- **Expected:** Lexical error; program does not run
- **Error:** lexical / unterminated or illegal newline in string
- **Contract:** S-STR-004
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-008
- **Category:** BOUNDARY
- **Input:** double-quoted string whose decoded value length is exactly 1,048,576 characters
- **Expected:** Accepted by lexer as a string value
- **Error:** none
- **Contract:** S-STR-005
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-009
- **Category:** BOUNDARY
- **Input:** double-quoted string whose decoded value length is 1,048,577 characters
- **Expected:** Lexical error; not silently truncated
- **Error:** lexical / resource limit
- **Contract:** S-STR-005
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-010
- **Category:** POSITIVE
- **Input:**
```zen
"ab" == "ab"
```
- **Expected:** Boolean `true`
- **Error:** none
- **Contract:** S-STR-006
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-011
- **Category:** POSITIVE
- **Input:**
```zen
"1" == 1
```
- **Expected:** Boolean `false` (different types; not an error solely for mismatch)
- **Error:** none
- **Contract:** S-STR-007
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-012
- **Category:** NEGATIVE
- **Input:**
```zen
"a" + "b"
```
- **Expected:** Runtime error; no concatenation result
- **Error:** runtime / operand type for `+`
- **Contract:** S-STR-008
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-STR-013
- **Category:** POSITIVE
- **Input:** *(concatenation program — syntax TBD)*
- **Expected:** BLOCKED — no approved concatenation feature
- **Error:** n/a until OD-STR-001 decided
- **Contract:** OD-STR-001
- **Depends:** OD-STR-001
- **Impl:** BLOCKED
- **Evidence:** NOT_TESTED

### AT-STR-014
- **Category:** POSITIVE
- **Input:** *(string index program — syntax TBD)*
- **Expected:** BLOCKED — string indexing not approved
- **Error:** n/a until OD-STR-002, OD-STR-003, OD-IDX-005 decided
- **Contract:** OD-STR-002, OD-STR-003, OD-IDX-005
- **Depends:** OD-STR-002, OD-STR-003, OD-IDX-005
- **Impl:** BLOCKED
- **Evidence:** NOT_TESTED

### AT-STR-015
- **Category:** POSITIVE
- **Input:**
```zen
"a" < "b"
```
- **Expected:** BLOCKED as acceptance of string ordering — today runtime rejects non-number operands for `<` (ESTABLISHED numeric-only comparison). Future string ordering requires OD-STR-005.
- **Error:** Under current ESTABLISHED rules: runtime type error for `<` on strings. Future behavior OPEN.
- **Contract:** OD-STR-005; current numeric comparison ESTABLISHED
- **Depends:** OD-STR-005 for any change
- **Impl:** BLOCKED for string-ordering feature; current rejection is ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

**Strings:** 15 tests

---

## 2. Mutability and const

### AT-MUT-001
- **Category:** POSITIVE
- **Input:**
```zen
let x = 1
x = 2
x
```
- **Expected:** `2`
- **Error:** none
- **Contract:** S-MUT-001
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-MUT-002
- **Category:** NEGATIVE
- **Input:**
```zen
const x = 1
x = 2
```
- **Expected:** Error on assignment to const (semantic and/or runtime enforcement)
- **Error:** semantic and/or runtime / const assignment
- **Contract:** S-MUT-002, S-MUT-003, S-MUT-004
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-MUT-003
- **Category:** NEGATIVE
- **Input:**
```zen
const x
```
- **Expected:** Error — const requires initializer
- **Error:** syntax or semantic
- **Contract:** S-MUT-002
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-MUT-004
- **Category:** POSITIVE
- **Input:**
```zen
let x
x
```
- **Expected:** Binding exists; value is `null` under current initializer-omission rules
- **Error:** none
- **Contract:** S-MUT-001
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-MUT-005
- **Category:** NEGATIVE
- **Input:**
```zen
x = 1
```
- **Expected:** Runtime error — undefined variable
- **Error:** runtime / undefined variable
- **Contract:** S-MUT-005 related assignment rules
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-MUT-006
- **Category:** POSITIVE
- **Input:**
```zen
let x = 1
{
  let x = 2
  x
}
```
- **Expected:** Inner expression yields `2` (shadowing)
- **Error:** none
- **Contract:** S-MUT-006
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-MUT-007
- **Category:** NEGATIVE
- **Input:**
```zen
let x = 1
let x = 2
```
- **Expected:** Error — duplicate declaration in same scope
- **Error:** semantic / duplicate declaration
- **Contract:** S-MUT-007
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-MUT-008
- **Category:** POSITIVE
- **Input:** *(indexed assignment program — syntax TBD)*
- **Expected:** BLOCKED pending OD-MUT-003 and array/index decisions
- **Error:** n/a
- **Contract:** OD-MUT-003
- **Depends:** OD-MUT-003, OD-ARR-001, OD-IDX-001
- **Impl:** BLOCKED
- **Evidence:** NOT_TESTED

### AT-MUT-009
- **Category:** POSITIVE
- **Input:** *(deep const composite program — TBD)*
- **Expected:** BLOCKED pending OD-MUT-001, OD-MUT-002
- **Error:** n/a
- **Contract:** OD-MUT-001, OD-MUT-002
- **Depends:** OD-MUT-001, OD-MUT-002, OD-ARR-001
- **Impl:** BLOCKED
- **Evidence:** NOT_TESTED

**Mutability:** 9 tests

---

## 3. Runtime errors (non-array)

### AT-ERR-001
- **Category:** NEGATIVE
- **Input:**
```zen
1 / 0
```
- **Expected:** Runtime error
- **Error:** runtime / division by zero
- **Contract:** S-ERR-003
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-ERR-002
- **Category:** NEGATIVE
- **Input:**
```zen
1 % 0
```
- **Expected:** Runtime error
- **Error:** runtime / modulo by zero
- **Contract:** S-ERR-004
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-ERR-003
- **Category:** NEGATIVE
- **Input:**
```zen
if (1) { 2 }
```
- **Expected:** Runtime error — condition must be Boolean
- **Error:** runtime / type
- **Contract:** S-ERR-009
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-ERR-004
- **Category:** NEGATIVE
- **Input:**
```zen
while (1) { 2 }
```
- **Expected:** Runtime error — condition must be Boolean
- **Error:** runtime / type
- **Contract:** S-ERR-009
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-ERR-005
- **Category:** NEGATIVE
- **Input:**
```zen
1()
```
- **Expected:** Runtime error — only functions are callable
- **Error:** runtime / call target
- **Contract:** S-ERR-009
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-ERR-006
- **Category:** NEGATIVE
- **Input:**
```zen
fn f(a) { return a }
f(1, 2)
```
- **Expected:** Runtime error — arity mismatch
- **Error:** runtime / arity
- **Contract:** S-ERR-009
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-ERR-007
- **Category:** BOUNDARY
- **Input:** program that recurses deeper than `MAX_CALL_DEPTH` (64)
- **Expected:** Runtime error — maximum call depth exceeded
- **Error:** runtime / resource limit
- **Contract:** S-ERR-007
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-ERR-008
- **Category:** BOUNDARY
- **Input:** program that exceeds `MAX_RUNTIME_STEPS`
- **Expected:** Runtime error — runtime step limit exceeded
- **Error:** runtime / resource limit
- **Contract:** S-ERR-008
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-ERR-009
- **Category:** BOUNDARY
- **Input:** computation producing an integer whose magnitude exceeds `MAX_INTEGER_BITS`
- **Expected:** Runtime error — integer size limit
- **Error:** runtime / resource limit
- **Contract:** S-ERR-006
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-ERR-010
- **Category:** NEGATIVE
- **Input:**
```zen
return 1
```
- **Expected:** Runtime error — return outside function
- **Error:** runtime / control
- **Contract:** S-ERR-010
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-ERR-011
- **Category:** POSITIVE
- **Input:** any runtime failure under a future stable error-code scheme
- **Expected:** BLOCKED — OD-ERR-001 not decided; no requirement to assert machine codes today
- **Error:** n/a
- **Contract:** OD-ERR-001
- **Depends:** OD-ERR-001
- **Impl:** BLOCKED
- **Evidence:** NOT_TESTED

**Runtime errors:** 11 tests

---

## 4. Resource limits

### AT-RES-001
- **Category:** BOUNDARY
- **Input:** source text longer than 2,097,152 code points
- **Expected:** Lexical/resource error; not truncated
- **Error:** lexical / resource limit
- **Contract:** §10.1 source limit
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-RES-002
- **Category:** BOUNDARY
- **Input:** identifier with 257 characters
- **Expected:** Lexical error
- **Error:** lexical / resource limit
- **Contract:** §10.1 identifier limit
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-RES-003
- **Category:** BOUNDARY
- **Input:** program whose AST would exceed `MAX_AST_NODES`
- **Expected:** Parser/AST resource error
- **Error:** parser / resource limit
- **Contract:** §10.1 MAX_AST_NODES
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-RES-004
- **Category:** BOUNDARY
- **Input:** nesting that exceeds `MAX_PARSER_DEPTH`
- **Expected:** Parser resource error
- **Error:** parser / resource limit
- **Contract:** §10.1 MAX_PARSER_DEPTH
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-RES-005
- **Category:** NEGATIVE
- **Input:** any limit-exceeding input from AT-RES-001…004 class
- **Expected:** Error path; observable behavior is failure, never silent truncation
- **Error:** resource limit category as applicable
- **Contract:** §10.1 no silent truncation
- **Depends:** —
- **Impl:** ESTABLISHED surface
- **Evidence:** NOT_TESTED in this PR

### AT-RES-006
- **Category:** BOUNDARY
- **Input:** array longer than approved max length
- **Expected:** BLOCKED pending OD-RES-001 / OD-ARR-009 / OD-ARR-001
- **Error:** n/a
- **Contract:** OD-RES-001, OD-ARR-009
- **Depends:** OD-RES-001, OD-ARR-001, OD-ARR-009
- **Impl:** BLOCKED
- **Evidence:** NOT_TESTED

### AT-RES-007
- **Category:** BOUNDARY
- **Input:** workload exceeding aggregate array storage policy
- **Expected:** BLOCKED pending OD-RES-002
- **Error:** n/a
- **Contract:** OD-RES-002
- **Depends:** OD-RES-002, OD-ARR-001
- **Impl:** BLOCKED
- **Evidence:** NOT_TESTED

### AT-RES-008
- **Category:** BOUNDARY
- **Input:** runtime-built string over approved size
- **Expected:** BLOCKED pending OD-RES-003 / OD-STR-007
- **Error:** n/a
- **Contract:** OD-RES-003, OD-STR-007
- **Depends:** OD-RES-003, OD-STR-007
- **Impl:** BLOCKED
- **Evidence:** NOT_TESTED

**Resource limits:** 8 tests

---

## 5. Arrays (all BLOCKED)

### AT-ARR-001 … AT-ARR-010
Each entry shares:
- **Impl:** BLOCKED
- **Evidence:** NOT_TESTED
- **Expected:** No normative success result until listed decisions close

| ID | Category | Illustrative input (non-normative) | Depends |
|---|---|---|---|
| AT-ARR-001 | POSITIVE | `[]` if literals approved | OD-ARR-001, OD-ARR-002, OD-ARR-007 |
| AT-ARR-002 | POSITIVE | `[1, 2, 3]` | OD-ARR-001, OD-ARR-002 |
| AT-ARR-003 | POSITIVE | `[[1], [2]]` | OD-ARR-001, OD-ARR-006 |
| AT-ARR-004 | POSITIVE/NEGATIVE | `[1, 2,]` trailing comma policy | OD-ARR-008 |
| AT-ARR-005 | POSITIVE | length operation form TBD | OD-ARR-001 |
| AT-ARR-006 | POSITIVE | `[1, "a"]` heterogeneous policy | OD-ARR-003 |
| AT-ARR-007 | POSITIVE | assignment alias/copy program TBD | OD-ARR-005 |
| AT-ARR-008 | POSITIVE | grow/shrink operations TBD | OD-ARR-004 |
| AT-ARR-009 | BOUNDARY | length at max+1 | OD-ARR-009, OD-RES-001 |
| AT-ARR-010 | POSITIVE | equality of two arrays TBD | OD-DS-002, OD-ARR-005 |

**Error:** n/a until decisions exist; under current ESTABLISHED grammar, bracket index/literal forms are syntax errors (S-ARR-000 / S-IDX-000).

**Arrays:** 10 tests

---

## 6. Indexing and bounds (all feature-BLOCKED)

| ID | Category | Illustrative input | Depends | Notes |
|---|---|---|---|---|
| AT-IDX-001 | POSITIVE | `a[0]` after array exists | OD-ARR-*, OD-IDX-001 | BLOCKED |
| AT-IDX-002 | POSITIVE | last valid index | OD-ARR-*, OD-IDX-* | BLOCKED |
| AT-IDX-003 | NEGATIVE | index == length | OD-BND-*, OD-ARR-* | BLOCKED feature; invariant proposed only |
| AT-IDX-004 | NEGATIVE/POSITIVE | `a[-1]` policy | OD-IDX-004 | BLOCKED |
| AT-IDX-005 | NEGATIVE | `a[1.5]` policy | OD-IDX-002, OD-IDX-003 | BLOCKED |
| AT-IDX-006 | NEGATIVE | `1[0]` | OD-IDX-001 | BLOCKED feature |
| AT-IDX-007 | POSITIVE | `a[i] = v` | OD-MUT-003 | BLOCKED |
| AT-IDX-008 | NEGATIVE | attempt to disable checks | OD-BND-003 | BLOCKED |
| AT-IDX-009 | NEGATIVE | OOB → language runtime error | OD-BND-*, §9.3 | BLOCKED |
| AT-IDX-010 | NEGATIVE | OOB includes location | OD-BND-002 | BLOCKED |
| AT-IDX-011 | POSITIVE | string index | OD-IDX-005, OD-STR-002 | BLOCKED |
| AT-IDX-012 | POSITIVE | slice syntax | OD-IDX-007 | BLOCKED |

Under **current** ESTABLISHED grammar, programs like `a[0]` are syntax errors (S-IDX-000). That current rejection is ESTABLISHED; accepting indexing is BLOCKED.

**Indexing/bounds:** 12 tests

---

## 7. Data structures (non-array)

| ID | Category | Input | Depends | Impl |
|---|---|---|---|---|
| AT-DS-001 | POSITIVE | map/object literal TBD | OD-DS-001 | BLOCKED |
| AT-DS-002 | POSITIVE | composite `==` TBD | OD-DS-002 | BLOCKED |
| AT-DS-003 | POSITIVE | identity operator TBD | OD-DS-003 | BLOCKED |
| AT-DS-004 | POSITIVE | copy vs share program TBD | OD-DS-004 / OD-ARR-005 | BLOCKED |
| AT-DS-005 | POSITIVE/NEGATIVE | cyclic structure TBD | OD-DS-005 | BLOCKED |

**Data structures:** 5 tests

---

## 8. Counts (actual unique IDs)

| Category | Total | Runnable ESTABLISHED surface | BLOCKED feature |
|---|---:|---:|---:|
| Strings | 15 | 12 (+ AT-STR-015 hybrid note) | 3 feature-blocked |
| Mutability | 9 | 7 | 2 |
| Runtime errors | 11 | 10 | 1 |
| Resource limits | 8 | 5 | 3 |
| Arrays | 10 | 0 | 10 |
| Indexing/bounds | 12 | 0 (feature) | 12 |
| Data structures | 5 | 0 | 5 |
| **Grand total** | **70** | **34 ESTABLISHED-surface specs** | **36 BLOCKED** |

Unique IDs: **70**. No duplicate IDs.

All Evidence fields in this PR: **NOT_TESTED** (documentation-only PR; no test runner execution claimed).

---

## 9. Evidence rule

Implementation PRs must record for each claimed test:

1. Command
2. Exit code
3. passed/failed/skipped
4. Test ID mapping

**No PASS without that evidence.**

---

*Rules First. Evidence Always.*
