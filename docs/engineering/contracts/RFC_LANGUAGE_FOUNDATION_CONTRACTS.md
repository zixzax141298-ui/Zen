# RFC: Language Foundation Contracts

**Status:** DRAFT — awaiting Owner review  
**Branch:** `feat/language-foundation-contracts`  
**Base:** `main` @ `89c63a74a6346985bb20e54d33fefb735c719734`  
**Scope:** Contract specification only. No production runtime, parser, or test implementation in this PR.

**Principle:** Rules First. Evidence Always. Show Strength. Fix Weakness. Prove Capability.

---

## 1. Purpose

This RFC defines language-foundation contracts for Zen covering:

1. Array contracts
2. Indexing
3. Bounds checking
4. String behavior
5. Data structures
6. Mutability and const semantics
7. Runtime errors
8. Resource limits
9. Acceptance-test specification boundaries

It separates:

- **ESTABLISHED** — behavior already specified and implemented on current `main`
- **PROPOSED** — candidate rules for Owner decision
- **OPEN DECISION** — must not be implemented until Owner decides

This document does **not** authorize implementation. Opening this PR is not contract approval.

---

## 2. Baseline (OBSERVED on main)

| Fact | Evidence class | Source |
|---|---|---|
| Arrays and objects are **not** part of v0.1 | OBSERVED | `docs/03-language-specification.md` §9 |
| `[` `]` tokens are lexical only; no array/index syntax | OBSERVED | Spec §4 Punctuation |
| Strings: single/double quotes; escapes `\\ \" \' \n \r \t`; no physical newlines | OBSERVED | Spec §4 Strings |
| Decoded string max 1,048,576 characters | OBSERVED | Spec §4 Resource limits |
| `const` requires initializer; assignment to const rejected | OBSERVED | Spec §3, §6; `interpreter.py` Environment.assign |
| `let` may omit initializer | OBSERVED | Spec §5.3 |
| Equality only for same-type primitives (`int`, `float`, `bool`, `str`, `null`) | OBSERVED | `interpreter.py` `_primitive_equal` |
| `+` does **not** concatenate strings | OBSERVED | `interpreter.py` binary `+` requires numbers |
| Runtime errors are `ZenRuntimeError`; first error stops program | OBSERVED | Spec §7; `interpreter.py` |
| Resource limits: AST nodes/depth, parser depth, runtime steps, call depth, integer bits | OBSERVED | `src/zen/limits.py`; Spec §5.8 |
| No array AST nodes on main | OBSERVED | `src/zen/ast/nodes.py` |

---

## 3. Array contracts

### 3.1 Status

Arrays are **out of v0.1 language surface**. Any array language feature is a future language version decision.

### 3.2 OPEN DECISIONS (arrays)

| ID | Decision | Notes |
|---|---|---|
| OD-ARR-001 | Whether arrays are introduced in a post-v0.1 language revision | Required before syntax work |
| OD-ARR-002 | Literal syntax (e.g. `[a, b]`) vs constructor-only | Affects grammar and lexer use of `[` `]` |
| OD-ARR-003 | Homogeneous vs heterogeneous element types | Dynamic language; still needs runtime rules |
| OD-ARR-004 | Fixed-length vs growable arrays | Affects mutation and resource accounting |
| OD-ARR-005 | Value semantics vs reference semantics | Affects assignment, equality, sharing |
| OD-ARR-006 | Nested arrays allowed? Depth limits? | Interacts with MAX_AST_DEPTH / runtime limits |
| OD-ARR-007 | Empty array literal allowed? | |
| OD-ARR-008 | Trailing commas in array literals? | |
| OD-ARR-009 | Maximum array length (elements) | Must be finite and enforced |
| OD-ARR-010 | Maximum total array storage (bytes or elements across heap) | |

### 3.3 PROPOSED defaults (not approved)

If Owner later approves arrays, candidate defaults for discussion only:

- Zero-based indexing
- Bounds checks on every read/write index operation
- Out-of-bounds → deterministic runtime error (no silent wrap, no undefined behavior)
- Array length query as a first-class operation (name TBD)

These remain **non-normative** until Owner approval.

---

## 4. Indexing contracts

### 4.1 ESTABLISHED

- No indexing syntax is valid in v0.1 programs.
- A program using `expr[index]` form is a **syntax error** under current grammar.

### 4.2 OPEN DECISIONS (indexing)

| ID | Decision |
|---|---|
| OD-IDX-001 | Index expression form (`a[i]` only, or also method form) |
| OD-IDX-002 | Allowed index types (integers only? non-negative only?) |
| OD-IDX-003 | Whether float indices are rejected at runtime or coerced |
| OD-IDX-004 | Whether negative indices are errors or mean end-relative access |
| OD-IDX-005 | Whether strings are indexable (code-point vs byte vs grapheme) |
| OD-IDX-006 | Multi-dimensional indexing syntax |
| OD-IDX-007 | Slice syntax |

### 4.3 PROPOSED safety invariant (candidate)

Any approved indexing operation **must** perform bounds checking before access. Unchecked indexing is forbidden.

---

## 5. Bounds checking contracts

### 5.1 ESTABLISHED patterns (non-array)

Zen already rejects invalid access with explicit errors rather than silent failure:

- Undefined variable → `ZenRuntimeError`
- Const assignment → `ZenRuntimeError`
- Call arity mismatch → `ZenRuntimeError`
- Non-callable call → `ZenRuntimeError`
- Division/modulo by zero → `ZenRuntimeError`
- Runtime step / call-depth / integer-bit limits → `ZenRuntimeError`

### 5.2 OPEN DECISIONS (bounds)

| ID | Decision |
|---|---|
| OD-BND-001 | Error message format for out-of-bounds (include index and length?) |
| OD-BND-002 | Whether bounds errors include source line always |
| OD-BND-003 | Whether bounds checks are disableable (debug vs release) — **default proposal: never disableable** |
| OD-BND-004 | Interaction of bounds checks with resource-limit failures |

### 5.3 PROPOSED invariant (candidate, not approved)

```
For any index operation on a bounded sequence S with length N and index i:
  if i is not an integer in [0, N), raise deterministic runtime error
  else perform the access
```

No wrap-around. No truncation. No undefined behavior.

---

## 6. String behavior contracts

### 6.1 ESTABLISHED (normative for current main)

| Rule | Contract |
|---|---|
| S-STR-001 | String literals use `'` or `"` |
| S-STR-002 | Supported escapes: `\\`, `\"`, `\'`, `\n`, `\r`, `\t` only |
| S-STR-003 | Unknown escapes are lexical errors |
| S-STR-004 | Physical newlines inside string literals are rejected |
| S-STR-005 | Decoded string value ≤ 1,048,576 characters |
| S-STR-006 | Strings are primitive values for equality (`==` / `!=`) when both sides are `str` |
| S-STR-007 | Different types never compare equal under `==` |
| S-STR-008 | Operator `+` does **not** concatenate strings; operands must be numbers |
| S-STR-009 | String values are immutable Python `str` instances at runtime today |

### 6.2 OPEN DECISIONS (strings)

| ID | Decision |
|---|---|
| OD-STR-001 | String concatenation operator or function |
| OD-STR-002 | String indexing / iteration |
| OD-STR-003 | Unicode model: code points vs UTF-8 bytes vs grapheme clusters |
| OD-STR-004 | Interpolation / formatting |
| OD-STR-005 | Comparison operators `<` `<=` `>` `>=` on strings |
| OD-STR-006 | Methods vs free functions for string operations |
| OD-STR-007 | Maximum string size beyond lexer decode limit for runtime-built strings |

---

## 7. Data structure contracts

### 7.1 ESTABLISHED runtime values

| Kind | Status |
|---|---|
| `null` | Supported |
| `bool` | Supported |
| `int` | Supported with bit-length limit |
| `float` | Supported; must remain finite |
| `str` | Supported as immutable primitive |
| Function values (`ZenFunction`) | Supported; first-class |
| Arrays | Not present |
| Maps / objects | Not present |

### 7.2 OPEN DECISIONS (data structures)

| ID | Decision |
|---|---|
| OD-DS-001 | Introduce arrays? (links OD-ARR-*) |
| OD-DS-002 | Introduce maps/objects/records? |
| OD-DS-003 | Structural equality for composite values |
| OD-DS-004 | Identity (`is`) vs equality (`==`) |
| OD-DS-005 | Copy vs share on assignment for composites |
| OD-DS-006 | Cycle handling if composites can nest |

---

## 8. Mutability and const semantics

### 8.1 ESTABLISHED

| Rule | Contract |
|---|---|
| S-MUT-001 | `let name` or `let name = expr` binds a mutable variable |
| S-MUT-002 | `const name = expr` binds an immutable binding (initializer required) |
| S-MUT-003 | Semantic analysis rejects assignment to `const` |
| S-MUT-004 | Runtime independently rejects assignment to `const` (`Cannot assign to constant '…'`) |
| S-MUT-005 | Assignment target is a bare identifier only (no indexed assignment) |
| S-MUT-006 | Shadowing in nested scopes is allowed |
| S-MUT-007 | Duplicate declarations in the same scope are rejected |

### 8.2 OPEN DECISIONS (mutability)

| ID | Decision |
|---|---|
| OD-MUT-001 | Deep vs shallow const for future composite values |
| OD-MUT-002 | Whether `const` array means fixed binding only or also immutable elements |
| OD-MUT-003 | Indexed assignment form (`a[i] = v`) authorization |
| OD-MUT-004 | Mutation of shared composite values visible through multiple bindings |

---

## 9. Runtime error contracts

### 9.1 ESTABLISHED

| Rule | Contract |
|---|---|
| S-ERR-001 | User-visible runtime failures use `ZenRuntimeError` (not raw Python exceptions) |
| S-ERR-002 | First error stops the current program (strict) |
| S-ERR-003 | Division by zero → error |
| S-ERR-004 | Modulo by zero → error |
| S-ERR-005 | Non-finite float results → error |
| S-ERR-006 | Integer bit-length beyond `MAX_INTEGER_BITS` → error |
| S-ERR-007 | Call depth beyond `MAX_CALL_DEPTH` → error |
| S-ERR-008 | Runtime steps beyond `MAX_RUNTIME_STEPS` → error |
| S-ERR-009 | Type mismatches for operators/conditions produce explicit errors |
| S-ERR-010 | `return` outside function → error |

### 9.2 OPEN DECISIONS (errors)

| ID | Decision |
|---|---|
| OD-ERR-001 | Stable error codes / machine-readable error taxonomy |
| OD-ERR-002 | Whether all runtime errors must carry source location |
| OD-ERR-003 | Recovery / try-catch language feature (currently absent) |
| OD-ERR-004 | Error message localization |
| OD-ERR-005 | Exact message text freeze for compatibility |

### 9.3 PROPOSED invariant for future bounds errors

Out-of-bounds and invalid-index errors must be `ZenRuntimeError` (or a documented subclass), deterministic, and must not leak host exceptions.

---

## 10. Resource limit contracts

### 10.1 ESTABLISHED limits

| Limit | Value | Layer |
|---|---:|---|
| Source text | 2,097,152 code points | Lexer |
| Identifier length | 256 | Lexer |
| Decoded string | 1,048,576 | Lexer |
| Comment body | 1,048,576 | Lexer |
| Non-EOF tokens | 262,144 | Lexer |
| Integer literal digits | 1,024 | Lexer |
| Float literal digits | 1,024 (excl. `.`) | Lexer |
| `MAX_AST_NODES` | 1,000,000 | AST/Parser |
| `MAX_AST_DEPTH` | 256 | AST |
| `MAX_PARSER_DEPTH` | 256 | Parser |
| `MAX_DIRECT_CHILDREN` | 262,144 | AST |
| `MAX_EXPRESSION_NODES` | 262,144 | AST |
| `MAX_STATEMENT_NODES` | 262,144 | AST |
| `MAX_INTEGER_BITS` | 65,536 | Runtime |
| `MAX_RUNTIME_STEPS` | 50,000,000 | Runtime |
| `MAX_CALL_DEPTH` | 64 | Runtime |

Exceeding a limit is an error; input/values are never silently truncated.

### 10.2 OPEN DECISIONS (resource limits for composites)

| ID | Decision |
|---|---|
| OD-RES-001 | Max elements per array |
| OD-RES-002 | Max total heap elements / bytes for arrays |
| OD-RES-003 | Max string size for runtime-constructed strings |
| OD-RES-004 | Whether array construction counts toward `MAX_RUNTIME_STEPS` per element |
| OD-RES-005 | Configurable limits via CLI vs fixed constants |

---

## 11. Acceptance-test specification boundary

Acceptance tests for this foundation area are specified in:

`docs/engineering/contracts/ACCEPTANCE_TEST_INVENTORY.md`

Rules for this PR:

- Test IDs are unique and stable.
- Tests are **specification only**; no claim of PASS without recorded evidence on an implementation branch.
- Implementation PRs must map each implemented behavior to test IDs.
- Tests that depend on OPEN DECISIONS remain **BLOCKED** until decisions land.

---

## 12. Implementation authorization gate

| Work item | Allowed after |
|---|---|
| Parser/AST for arrays | Owner closes OD-ARR-* and OD-IDX-* needed for syntax |
| Runtime array representation | Same + OD-DS-* / OD-MUT-* for semantics |
| Bounds checking implementation | OD-BND-* resolved or explicit Owner acceptance of proposed invariant |
| String concatenation / indexing | OD-STR-* resolved |
| New resource limits | OD-RES-* resolved |
| Changing established string/`const`/error behavior | Explicit Owner change authorization |

**PR-B must not implement OPEN DECISIONS.**

---

## 13. Traceability summary

| Area | Established rules | Open decisions |
|---|---:|---:|
| Arrays | 0 | 10 |
| Indexing | 1 (absent in v0.1) | 7 |
| Bounds | pattern established | 4 |
| Strings | 9 | 7 |
| Data structures | 6 kinds documented | 6 |
| Mutability/const | 7 | 4 |
| Runtime errors | 10 | 5 |
| Resource limits | 16 numeric limits | 5 |

---

## 14. Non-goals of this RFC

- No merge authorization
- No production runtime change
- No silent amendment of `docs/03-language-specification.md`
- No claim that arrays exist in Zen today

---

*Small steps. Clear purpose. Evidence before claims.*
