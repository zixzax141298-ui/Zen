# RFC: Language Foundation Contracts

**Status:** DRAFT — awaiting Owner review  
**PR:** #93  
**Branch:** `feat/language-foundation-contracts`  
**Base:** `main` @ `89c63a74a6346985bb20e54d33fefb735c719734`  
**Scope:** Contract specification only. No production runtime, parser, or test implementation in this PR.

**Principle:** Rules First. Evidence Always. Show Strength. Fix Weakness. Prove Capability.

---

## 0. Status vocabulary

| Label | Meaning |
|---|---|
| **ESTABLISHED** | Normative behavior of current Zen language surface on `main`, backed by language specification and/or observable public behavior. |
| **PROPOSED** | Design recommendation for Owner consideration. Not normative. Must not be implemented as if approved. |
| **OPEN DECISION** | Requires explicit Owner decision before implementation. Final decision remains OPEN until Owner records approval. |
| **NOT_IMPLEMENTED** | Feature or behavior is absent from the language/runtime on current `main`. |
| **NOT_TESTED** | Specified or claimed behavior has no recorded automated evidence in this PR. |
| **OBSERVED (host)** | Detail of the current Python-hosted implementation. Informative only; **not** a permanent Zen language requirement. |

**Rule:** Python `str`, Python object identity, CPython exception types, and other host internals may be cited as OBSERVED (host). They must not be treated as permanent Zen language contracts.

Opening or updating this PR is **not** contract approval and **not** implementation authorization.

---

## 1. Purpose

This RFC defines language-foundation contracts for:

1. Arrays (including nested arrays, empty arrays)
2. Indexing (including negative indexing, index type)
3. Bounds checking
4. String representation, indexing, Unicode, concatenation
5. Composite data structures
6. Mutability and const semantics
7. Value vs reference semantics and array equality
8. Resource limits
9. Deterministic runtime errors
10. Acceptance-test boundaries and traceability

---

## 2. Baseline (OBSERVED on main)

| Fact | Class | Source |
|---|---|---|
| Arrays and objects are not part of v0.1 language surface | ESTABLISHED / NOT_IMPLEMENTED | `docs/03-language-specification.md` §9 |
| `[` `]` tokens are lexical only; no array or index syntax in grammar | ESTABLISHED | Spec §4 Punctuation, §5.4 primary |
| String literals: `'` / `"`; escapes `\\ \" \' \n \r \t`; no physical newlines | ESTABLISHED | Spec §4 Strings |
| Decoded string max 1,048,576 characters (lexer) | ESTABLISHED | Spec §4 Resource limits |
| `const` requires initializer; reassignment rejected | ESTABLISHED | Spec §3, §6 |
| `let` may omit initializer | ESTABLISHED | Spec §5.3 |
| Equality is same-type primitives only | ESTABLISHED | Runtime public behavior on main |
| Binary `+` requires numbers; does not concatenate strings | ESTABLISHED | Runtime public behavior on main |
| Runtime failures surface as language runtime errors; first error stops program | ESTABLISHED | Spec §7 |
| Numeric/AST/parser/runtime resource ceilings exist | ESTABLISHED | Spec §4, §5.8; `src/zen/limits.py` |
| No array AST nodes on main | NOT_IMPLEMENTED | `src/zen/ast/nodes.py` |
| Current host stores string values using Python `str` | OBSERVED (host) | interpreter implementation |

---

## 3. Array contracts

### 3.1 ESTABLISHED

| ID | Contract |
|---|---|
| S-ARR-000 | Arrays are **not** part of the v0.1 language surface. A program that requires array literal or index syntax is outside current grammar. |

### 3.2 NOT_IMPLEMENTED

- Array literals
- Array values at runtime
- Nested arrays
- Empty arrays as values
- Array length operations
- Array element mutation

### 3.3 OPEN DECISIONS — arrays

Primary gate for introducing arrays: **OD-ARR-001**. Other OD-ARR-* refine shape after introduction is approved.

#### OD-ARR-001 — Introduce arrays in a post-v0.1 revision?

1. **Question:** Should Zen gain array values as a language feature in a future revision?
2. **Alternatives:** (A) Yes, arrays in next language revision. (B) No arrays; use only scalars/functions. (C) Defer indefinitely.
3. **Pros/cons:** A enables data processing, needs full semantic design. B keeps surface small, limits expressiveness. C avoids premature design but blocks dependent work.
4. **Lexer/parser/AST:** A requires grammar use of `[` `]`, new AST nodes. B/C leave tokens lexical-only.
5. **Semantic/runtime:** A needs representation, bounds, mutation rules. B/C none.
6. **Memory/performance:** A adds heap structures and limits. B/C no change.
7. **Compatibility:** A is additive if carefully versioned; must not silently change v0.1 programs that already reject `[` as syntax.
8. **Technical recommendation:** Prefer (A) only with complete OD-ARR/OD-IDX/OD-BND package approved together.
9. **Owner final decision:** **OPEN**

#### OD-ARR-002 — Literal syntax vs constructor-only

1. **Question:** How are arrays written in source?
2. **Alternatives:** (A) Literal `[a, b]`. (B) Constructor call only. (C) Both.
3. **Pros/cons:** A readable, consumes `[` `]`. B reuses call syntax, less ergonomic. C flexible, more surface.
4. **Lexer/parser/AST:** A/C need primary production and AST list node. B may need std/builtin only.
5. **Semantic/runtime:** All need runtime array value type once approved.
6. **Memory/performance:** Similar if same representation.
7. **Compatibility:** Additive.
8. **Recommendation:** (A) if arrays approved, for readability.
9. **Owner final decision:** **OPEN** (depends OD-ARR-001)

#### OD-ARR-003 — Homogeneous vs heterogeneous elements

1. **Question:** May one array hold mixed dynamic types?
2. **Alternatives:** (A) Heterogeneous (any Zen value). (B) Homogeneous by first element. (C) Optional type annotation later.
3. **Pros/cons:** A matches dynamic typing. B catches bugs earlier, harder dynamically. C future-facing.
4. **AST:** Little difference. **Runtime:** A simpler store; B needs checks on write.
5. **Semantic/runtime:** B adds write-time type checks.
6. **Memory/performance:** B may cost per write.
7. **Compatibility:** A is natural for dynamic Zen.
8. **Recommendation:** (A) for v1 arrays if approved.
9. **Owner final decision:** **OPEN**

#### OD-ARR-004 — Fixed-length vs growable

1. **Question:** Can array length change after creation?
2. **Alternatives:** (A) Fixed length. (B) Growable (push/pop). (C) Fixed by default, explicit grow API.
3. **Pros/cons:** A simpler bounds story. B more useful, more mutation/resource rules. C compromise.
4. **AST:** Methods/ops for B/C. **Runtime:** B needs resizable storage.
5. **Semantic/runtime:** Mutation and const interaction denser for B.
6. **Memory/performance:** B needs amortization and limits.
7. **Compatibility:** Additive.
8. **Recommendation:** Start (A); add growth in a later decision if needed.
9. **Owner final decision:** **OPEN**

#### OD-ARR-005 — Value vs reference semantics

1. **Question:** Does assignment copy array contents or share identity?
2. **Alternatives:** (A) Reference semantics (share). (B) Value copy on assign. (C) Copy-on-write.
3. **Pros/cons:** A familiar, aliasing hazards. B safer, costlier. C complex.
4. **AST:** None directly. **Runtime:** Core representation choice.
5. **Semantic/runtime:** Defines equality, mutation visibility, const depth.
6. **Memory/performance:** B/C higher copy cost; A lower.
7. **Compatibility:** Must be stable once shipped.
8. **Recommendation:** Decide explicitly before any array PR; lean (A) with clear docs if dynamic language style preferred.
9. **Owner final decision:** **OPEN**

#### OD-ARR-006 — Nested arrays and depth limits

1. **Question:** Are nested arrays allowed, and what depth ceiling applies?
2. **Alternatives:** (A) Allow nesting with explicit max depth. (B) Forbid nesting. (C) Allow unbounded nesting (rejected for safety).
3. **Pros/cons:** A expressive with guardrails. B simpler. C unsafe.
4. **AST:** Nested list nodes; depth vs MAX_AST_DEPTH.
5. **Runtime:** Recursive structures; cycle policy if references exist.
6. **Memory/performance:** Depth limits essential.
7. **Compatibility:** Additive.
8. **Recommendation:** (A) with finite depth tied to resource policy.
9. **Owner final decision:** **OPEN**

#### OD-ARR-007 — Empty array literal

1. **Question:** Is `[]` valid?
2. **Alternatives:** (A) Yes. (B) No; require at least one element or constructor.
3. **Pros/cons:** A standard. B unusual.
4. **Parser:** Empty element list production.
5. **Runtime:** Length-zero value.
6. **Memory:** Minimal.
7. **Compatibility:** Additive.
8. **Recommendation:** (A) if literals approved.
9. **Owner final decision:** **OPEN**

#### OD-ARR-008 — Trailing commas in array literals

1. **Question:** Is `[1, 2,]` valid?
2. **Alternatives:** (A) Allow. (B) Reject.
3. **Pros/cons:** A ergonomic for diffs. B stricter, matches current call-arg rule (no trailing commas in v0.1 calls).
4. **Parser:** Optional trailing comma.
5. **Runtime:** None.
6. **Memory:** None.
7. **Compatibility:** Prefer consistency with existing comma lists unless Owner opts in.
8. **Recommendation:** (B) initially for consistency with v0.1 argument lists, or (A) if Owner prioritizes ergonomics.
9. **Owner final decision:** **OPEN**

#### OD-ARR-009 — Maximum array length (elements)

1. **Question:** What is max elements per array?
2. **Alternatives:** (A) Fixed constant (e.g. aligned with MAX_DIRECT_CHILDREN). (B) Configurable. (C) Only total-heap limit.
3. **Pros/cons:** A simple enforcement. B flexible ops burden. C harder per-operation checks.
4. **AST:** Literal length at parse may also bind.
5. **Runtime:** Enforce on create/grow.
6. **Memory:** Directly bounds memory.
7. **Compatibility:** Should not silently raise later without version note.
8. **Recommendation:** (A) explicit named constant.
9. **Owner final decision:** **OPEN**

#### OD-ARR-010 — Maximum total array storage

1. **Question:** Is there a process-wide ceiling on aggregate array storage?
2. **Alternatives:** (A) Yes, separate from per-array length. (B) No, only per-array. (C) Unified heap budget for all composites.
3. **Pros/cons:** A defense in depth. B simpler. C cleaner accounting, harder.
4. **Runtime:** Global counters.
5. **Memory/performance:** Accounting cost.
6. **Compatibility:** Policy choice.
7. **Recommendation:** (A) or (C) before production workloads; not required for first prototype if per-array limit is tight.
8. **Owner final decision:** **OPEN**
9. *(Parser impact minimal.)*

### 3.4 PROPOSED defaults (non-normative)

If Owner approves arrays, candidate defaults for discussion only:

- Zero-based indexing
- Bounds check on every index read/write
- Out-of-bounds → deterministic runtime error (no wrap, no UB)
- Explicit length operation (name TBD)

---

## 4. Indexing contracts

### 4.1 ESTABLISHED

| ID | Contract |
|---|---|
| S-IDX-000 | No indexing syntax is valid in v0.1. `expr[index]` is outside the formal grammar (syntax error path). |

### 4.2 NOT_IMPLEMENTED

Index expressions, negative indexing, slices, string indexing.

### 4.3 OPEN DECISIONS — indexing

#### OD-IDX-001 — Index expression form

1. **Question:** What surface syntax reads an element?
2. **Alternatives:** (A) `a[i]` only. (B) Method/function only. (C) Both.
3. **Pros/cons:** A conventional. B avoids bracket grammar change. C largest surface.
4. **Lexer/parser/AST:** A needs postfix index node.
5. **Runtime:** Element load.
6. **Memory:** Negligible beyond array.
7. **Compatibility:** Additive.
8. **Recommendation:** (A) if arrays approved.
9. **Owner final decision:** **OPEN**

#### OD-IDX-002 — Allowed index types

1. **Question:** Which runtime types are valid indices?
2. **Alternatives:** (A) Integers only. (B) Integers and floats with exact integer values. (C) Any number coerced.
3. **Pros/cons:** A clear. B/C coercion hazards.
4. **Runtime:** Type checks before bounds.
5. **Recommendation:** (A).
6. **Owner final decision:** **OPEN**
7. *(Parser: index is expression; type is runtime/semantic.)*

#### OD-IDX-003 — Float indices

1. **Question:** If a float appears as index, error or coerce?
2. **Alternatives:** (A) Always error. (B) Coerce when exact integer. (C) Truncate (rejected for safety).
3. **Pros/cons:** A safest. B convenience with edge cases. C dangerous.
4. **Runtime:** Check before access.
5. **Recommendation:** (A).
6. **Owner final decision:** **OPEN**

#### OD-IDX-004 — Negative indices

1. **Question:** Are negative indices errors or end-relative?
2. **Alternatives:** (A) Always error. (B) Python-style end-relative. (C) Allow only `-1` for last.
3. **Pros/cons:** A simplest bounds story. B ergonomic, easy to misuse. C special case complexity.
4. **Runtime:** Bounds formula changes for B/C.
5. **Compatibility:** Must be explicit in docs.
6. **Recommendation:** (A) for first array revision.
7. **Owner final decision:** **OPEN**

#### OD-IDX-005 — String indexability

1. **Question:** Can strings be indexed?
2. **Alternatives:** (A) No. (B) Yes, by code point. (C) Yes, by UTF-8 byte. (D) Yes, by grapheme cluster.
3. **Pros/cons:** A keeps strings scalar. B common in dynamic languages. C/D subtle Unicode pitfalls.
4. **Runtime/Unicode:** B/C/D need a Unicode model (see OD-STR-003).
5. **Recommendation:** (A) until Unicode model is decided; then reconsider.
6. **Owner final decision:** **OPEN**

#### OD-IDX-006 — Multi-dimensional indexing syntax

1. **Question:** `a[i][j]` only, or `a[i, j]`?
2. **Alternatives:** (A) Chained single index only. (B) Multi-index sugar. (C) Neither until nested arrays exist.
3. **Recommendation:** (A) or (C); avoid (B) initially.
4. **Owner final decision:** **OPEN**

#### OD-IDX-007 — Slice syntax

1. **Question:** Are slices (`a[i:j]`) part of language?
2. **Alternatives:** (A) No for first revision. (B) Yes with full rules.
3. **Recommendation:** (A).
4. **Owner final decision:** **OPEN**

### 4.4 PROPOSED safety invariant (candidate)

Any approved indexing operation **must** bounds-check before access. Unchecked indexing is forbidden.

---

## 5. Bounds checking contracts

### 5.1 ESTABLISHED patterns (non-array)

Zen rejects invalid operations with explicit language runtime errors rather than silent failure (undefined variable, const assign, arity, division by zero, resource ceilings, etc.).

### 5.2 OPEN DECISIONS — bounds

#### OD-BND-001 — Out-of-bounds message content

1. **Question:** Must messages include index and length?
2. **Alternatives:** (A) Require both. (B) Generic message only. (C) Optional detail.
3. **Recommendation:** (A) for debuggability.
4. **Owner final decision:** **OPEN**

#### OD-BND-002 — Source location on bounds errors

1. **Question:** Must bounds errors always carry source location?
2. **Alternatives:** (A) Always. (B) Best-effort. (C) Message only.
3. **Recommendation:** (A).
4. **Owner final decision:** **OPEN**

#### OD-BND-003 — Can bounds checks be disabled?

1. **Question:** Debug/release switch to skip checks?
2. **Alternatives:** (A) Never disableable. (B) Opt-out flag. (C) Build-mode dependent.
3. **Pros/cons:** A preserves safety contract. B/C performance with UB risk — incompatible with “Controlled to execute”.
4. **Recommendation:** (A).
5. **Owner final decision:** **OPEN**

#### OD-BND-004 — Ordering vs resource-limit failures

1. **Question:** If both bounds and resource limits could apply, which is reported?
2. **Alternatives:** (A) Document deterministic priority. (B) Unspecified.
3. **Recommendation:** (A).
4. **Owner final decision:** **OPEN**

### 5.3 PROPOSED invariant (candidate, not approved)

```
For index operation on sequence S with length N and index i:
  if i is not a valid index per approved index rules, raise deterministic runtime error
  else perform the access
```

No wrap-around. No truncation. No undefined behavior.

---

## 6. String behavior contracts

### 6.1 ESTABLISHED (language-level)

| ID | Contract |
|---|---|
| S-STR-001 | String literals use `'` or `"`. |
| S-STR-002 | Supported escapes: `\\`, `\"`, `\'`, `\n`, `\r`, `\t` only. |
| S-STR-003 | Unknown escapes are lexical errors. |
| S-STR-004 | Physical newlines inside string literals are rejected. |
| S-STR-005 | Lexer-decoded string value length ≤ 1,048,576 characters. |
| S-STR-006 | For `==` / `!=`, two string values compare equal when both are strings and contents are equal. |
| S-STR-007 | `==` across different dynamic types is false (does not error solely for type mismatch). |
| S-STR-008 | Binary `+` does not concatenate strings; non-number operands are runtime errors. |
| S-STR-009 | String values behave as immutable data for v0.1 operations (no in-place string mutation API). |

**OBSERVED (host):** Current implementation stores string values using Python `str`. That host choice is not a permanent Zen requirement.

### 6.2 NOT_IMPLEMENTED

String concatenation operator/API, string indexing, interpolation, string ordering operators, Unicode segmentation policy beyond literal decode.

### 6.3 OPEN DECISIONS — strings

#### OD-STR-001 — Concatenation

1. **Question:** How do programs concatenate strings?
2. **Alternatives:** (A) Overload `+`. (B) Separate operator. (C) Builtin function. (D) None yet.
3. **Pros/cons:** A familiar but conflicts with current numeric `+`. B/C explicit. D status quo.
4. **Runtime:** Allocation and size limits (OD-RES-003).
5. **Recommendation:** (C) or (B) to avoid overloading numeric `+`; or (D) until needed.
6. **Owner final decision:** **OPEN**

#### OD-STR-002 — String indexing / iteration

1. **Question:** Index or iterate characters?
2. **Depends:** OD-IDX-005, OD-STR-003.
3. **Recommendation:** Defer until Unicode model exists.
4. **Owner final decision:** **OPEN**

#### OD-STR-003 — Unicode model

1. **Question:** What is a string element unit?
2. **Alternatives:** (A) Unicode scalar values / code points. (B) UTF-8 bytes. (C) Grapheme clusters. (D) Unspecified opaque sequence.
3. **Pros/cons:** A usual for languages. B storage-oriented. C user-perceived but complex. D blocks indexing.
4. **Impact:** Indexing, length, slicing, limits counting.
5. **Recommendation:** (A) if indexing is ever approved; document encoding of source files separately.
6. **Owner final decision:** **OPEN**

#### OD-STR-004 — Interpolation / formatting

1. **Alternatives:** (A) None. (B) Format function. (C) Interpolated string syntax.
2. **Recommendation:** (A) or (B) before syntax sugar.
3. **Owner final decision:** **OPEN**

#### OD-STR-005 — Ordering operators on strings

1. **Alternatives:** (A) Disallow `<` `<=` `>` `>=` on strings. (B) Lexicographic by code point. (C) Locale-sensitive (rejected for determinism).
2. **Recommendation:** (A) until Unicode model solid; then (B) if needed.
3. **Owner final decision:** **OPEN**

#### OD-STR-006 — Methods vs free functions

1. **Alternatives:** (A) No methods yet. (B) Methods on string values. (C) Free functions only.
2. **Recommendation:** (A)/(C) consistent with current lack of method syntax.
3. **Owner final decision:** **OPEN**

#### OD-STR-007 — Max size of runtime-built strings

1. **Question:** Ceiling for strings not produced solely as lexer literals?
2. **Alternatives:** (A) Same as lexer decode limit. (B) Separate higher/lower limit. (C) Only total heap budget.
3. **Recommendation:** (A) unless Owner sets (B).
4. **Owner final decision:** **OPEN**

---

## 7. Data structure contracts

### 7.1 ESTABLISHED runtime value kinds (language-level)

| Kind | Status |
|---|---|
| `null` | ESTABLISHED |
| `bool` | ESTABLISHED |
| `int` | ESTABLISHED (with bit-length resource policy) |
| `float` | ESTABLISHED (must remain finite) |
| `str` | ESTABLISHED (immutable data behavior for v0.1) |
| Function values | ESTABLISHED (first-class) |
| Arrays | NOT_IMPLEMENTED |
| Maps / objects / records | NOT_IMPLEMENTED |

### 7.2 OPEN DECISIONS — composites

**Dedup note:** Introduction of **arrays** is gated only by **OD-ARR-001**. Former overlapping “introduce arrays?” wording under data-structures is removed to avoid duplicate authority.

#### OD-DS-001 — Introduce maps/objects/records?

1. **Question:** Should Zen gain map/object/record composites (not arrays)?
2. **Alternatives:** (A) Yes maps. (B) Yes records with fixed fields. (C) No composites beyond future arrays. (D) Defer.
3. **Pros/cons:** A/B enable structured data; large design space. C/D keep surface small.
4. **Lexer/parser/AST:** New literal syntax decisions required if A/B.
5. **Runtime:** New value kinds, lookup, mutation.
6. **Memory:** Heap and limits.
7. **Compatibility:** Additive if versioned.
8. **Recommendation:** Defer until array package (if any) stabilizes, unless Owner prioritizes maps first.
9. **Owner final decision:** **OPEN**

#### OD-DS-002 — Structural equality for composites

1. **Depends:** OD-ARR-001 / OD-DS-001 and OD-ARR-005.
2. **Alternatives:** (A) Structural deep equality. (B) Identity only. (C) No `==` on composites (error).
3. **Recommendation:** Decide with representation semantics; (C) is safest interim.
4. **Owner final decision:** **OPEN**

#### OD-DS-003 — Identity vs equality operators

1. **Question:** Is there a separate identity operator?
2. **Alternatives:** (A) Only `==`. (B) Add identity operator. (C) Expose no identity.
3. **Recommendation:** (C)/(A) until composites exist.
4. **Owner final decision:** **OPEN**

#### OD-DS-004 — Copy vs share on assignment

1. **Note:** For arrays, primary decision is **OD-ARR-005**. This ID covers non-array composites.
2. **Owner final decision:** **OPEN**

#### OD-DS-005 — Cycle handling

1. **Question:** If references allow cycles, how do equality/serialization behave?
2. **Alternatives:** (A) Forbid cycles. (B) Allow; equality errors on cycles. (C) Allow with cycle-aware equality.
3. **Recommendation:** (A) or (B) for first revision.
4. **Owner final decision:** **OPEN**

---

## 8. Mutability and const semantics

### 8.1 ESTABLISHED

| ID | Contract |
|---|---|
| S-MUT-001 | `let` binds a reassignable name. |
| S-MUT-002 | `const` requires initializer and creates a non-reassignable binding. |
| S-MUT-003 | Semantic analysis rejects assignment to `const`. |
| S-MUT-004 | Runtime rejects assignment to `const`. |
| S-MUT-005 | Assignment target is a bare identifier only (no indexed assignment in v0.1). |
| S-MUT-006 | Nested scopes may shadow. |
| S-MUT-007 | Duplicate declarations in the same scope are rejected. |

### 8.2 OPEN DECISIONS — mutability

#### OD-MUT-001 — Deep vs shallow const for composites

1. **Question:** Does `const a = <composite>` freeze only the binding or also contents?
2. **Alternatives:** (A) Binding-only. (B) Deep immutable. (C) Transitively readonly views.
3. **Recommendation:** Decide with OD-ARR-005; document clearly.
4. **Owner final decision:** **OPEN**

#### OD-MUT-002 — Const arrays element mutability

1. **Depends:** OD-ARR-001, OD-MUT-001.
2. **Owner final decision:** **OPEN**

#### OD-MUT-003 — Indexed assignment `a[i] = v`

1. **Depends:** OD-ARR-001, OD-IDX-001, OD-ARR-004.
2. **Alternatives:** (A) Allow when array mutable. (B) Forbid; use replace APIs. (C) Defer.
3. **Recommendation:** (A) if mutable arrays exist; else (C).
4. **Owner final decision:** **OPEN**

#### OD-MUT-004 — Shared mutation visibility

1. **Depends:** OD-ARR-005 / OD-DS-004.
2. **Owner final decision:** **OPEN**

---

## 9. Runtime error contracts

### 9.1 ESTABLISHED

| ID | Contract |
|---|---|
| S-ERR-001 | User-visible runtime failures are language runtime errors (not raw host exception leakage as the program contract). |
| S-ERR-002 | First error stops the current program (strict). |
| S-ERR-003 | Division by zero → runtime error. |
| S-ERR-004 | Modulo by zero → runtime error. |
| S-ERR-005 | Non-finite float results → runtime error. |
| S-ERR-006 | Integer beyond configured bit limit → runtime error. |
| S-ERR-007 | Call depth beyond limit → runtime error. |
| S-ERR-008 | Runtime step budget exceeded → runtime error. |
| S-ERR-009 | Operator/condition type mismatches → runtime error where specified. |
| S-ERR-010 | `return` outside function → runtime error. |

### 9.2 OPEN DECISIONS — errors

#### OD-ERR-001 — Stable error codes / taxonomy

1. **Alternatives:** (A) Message strings only. (B) Stable machine codes. (C) Hierarchical categories.
2. **Recommendation:** (B) or (C) before large standard library.
3. **Owner final decision:** **OPEN**

#### OD-ERR-002 — Mandatory source locations on all runtime errors

1. **Recommendation:** Prefer yes for user-facing errors.
2. **Owner final decision:** **OPEN**

#### OD-ERR-003 — try/catch recovery feature

1. **Recommendation:** Absent remains status quo unless Owner prioritizes.
2. **Owner final decision:** **OPEN** (feature NOT_IMPLEMENTED today)

#### OD-ERR-004 — Localization of messages

1. **Recommendation:** English deterministic messages first.
2. **Owner final decision:** **OPEN**

#### OD-ERR-005 — Freeze exact message text for compatibility

1. **Recommendation:** Freeze codes (if any) before freezing full English text.
2. **Owner final decision:** **OPEN**

### 9.3 PROPOSED for future bounds errors

Out-of-bounds and invalid-index errors must be deterministic language runtime errors and must not rely on undefined host behavior.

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
| MAX_AST_NODES | 1,000,000 | AST/Parser |
| MAX_AST_DEPTH | 256 | AST |
| MAX_PARSER_DEPTH | 256 | Parser |
| MAX_DIRECT_CHILDREN | 262,144 | AST |
| MAX_EXPRESSION_NODES | 262,144 | AST |
| MAX_STATEMENT_NODES | 262,144 | AST |
| MAX_INTEGER_BITS | 65,536 | Runtime policy |
| MAX_RUNTIME_STEPS | 50,000,000 | Runtime |
| MAX_CALL_DEPTH | 64 | Runtime |

Exceeding a limit is an error; values are never silently truncated.

### 10.2 OPEN DECISIONS — composite limits

#### OD-RES-001 — Max elements per array — **OPEN** (depends OD-ARR-001)
#### OD-RES-002 — Max aggregate array storage — **OPEN**
#### OD-RES-003 — Max runtime-built string size — **OPEN** (related OD-STR-007)
#### OD-RES-004 — Whether array construction charges runtime steps per element — **OPEN**
#### OD-RES-005 — CLI-configurable vs fixed constants — **OPEN**

Each follows the same analysis template: alternatives fixed vs configurable vs absent; impact on runtime accounting; recommendation to keep fixed named constants for first revision. **Owner final decision: OPEN** for all five.

---

## 11. Decision registry (deduplicated)

| Primary ID | Topic | Notes |
|---|---|---|
| OD-ARR-001 | Introduce arrays | Sole gate for arrays |
| OD-ARR-002 … 010 | Array shape details | Depend OD-ARR-001 |
| OD-IDX-001 … 007 | Indexing | Mostly depend arrays/strings |
| OD-BND-001 … 004 | Bounds policy | |
| OD-STR-001 … 007 | String extensions | |
| OD-DS-001 | Maps/objects/records | **Not** arrays |
| OD-DS-002 … 005 | Composite equality/identity/cycles | |
| OD-MUT-001 … 004 | Composite mutability | |
| OD-ERR-001 … 005 | Error taxonomy / recovery | |
| OD-RES-001 … 005 | Composite/resource policy | |

**Removed duplicate authority:** “Introduce arrays?” under data-structures now references **OD-ARR-001** only (no second primary ID).

**Open Decision count (primary IDs):** 10 + 7 + 4 + 7 + 5 + 4 + 5 + 5 = **47**

---

## 12. Implementation authorization gate

| Work item | Allowed after |
|---|---|
| Parser/AST for arrays | Owner closes OD-ARR-* and OD-IDX-* needed for syntax |
| Runtime array representation | Same + relevant OD-MUT/OD-DS |
| Bounds checking implementation | OD-BND-* resolved or explicit Owner acceptance of proposed invariant |
| String concatenation / indexing | Relevant OD-STR-* / OD-IDX-005 resolved |
| New resource limits | OD-RES-* resolved |
| Changing ESTABLISHED string/const/error behavior | Explicit Owner change authorization |

**PR-B must not implement OPEN DECISIONS.**

---

## 13. Traceability

See `ACCEPTANCE_TEST_INVENTORY.md` §Traceability matrix and counts.

Companion files:

- `ACCEPTANCE_TEST_INVENTORY.md`
- `PR_A_BODY.md`
- `TRACEABILITY_MATRIX.md`

---

## 14. Non-goals

- No merge authorization
- No production runtime change in this PR
- No silent amendment of `docs/03-language-specification.md` normative text beyond this contracts package
- No claim that arrays exist in Zen `main` today. Array v0.2 is implemented only on the unmerged PR #94 branch; see "Open Decision Closure Status" below

---

*Small steps. Clear purpose. Evidence before claims.*

---

## Open Decision Closure Status (PR #94)

The following closures record Owner answers already captured during the Array v0.2
implementation in PR #94 (Owner comment on PR #94). They take effect for `main`
only when PR #94 is merged. Implementation status is **IMPLEMENTED on the PR #94 branch,
not merged**; remote CI for that branch is NOT_TESTED in this document.

| OD | Status | Decision | Consequence |
|---|---|---|---|
| OD-ARR-003 | CLOSED | Homogeneous. All elements must share one type. | `ArrayValue` rejects elements of a different type at construction (`HomogeneousViolation`, a subclass of `ZenRuntimeError`). Heterogeneous literals are rejected. The initial RFC recommendation (heterogeneous) was not adopted. |
| OD-ARR-005 | CLOSED | Value semantics. Assignment and parameter passing copy the contents. | `append` and `remove` return a new array. Index write uses copy-on-write and only replaces the root variable. Aliases are unaffected by mutation. |
| OD-ARR-001, 002, 004, 006 – 010 | OPEN (formal record) | Awaiting a recorded Owner decision in this RFC. | See the note below. |
| OD-IDX-*, OD-BND-*, OD-MUT-*, OD-DS-*, OD-RES-* | OPEN | Awaiting Owner decision. | No change. |

**Note on recorded versus implemented behavior.** `docs/engineering/ZSS-06_ARRAY_GRAMMAR_V0_2.md`
(PR #94) already describes behavior that touches OD-ARR-001, 002, 004, 006, 007 and 008
(array introduction, literal syntax, `append`/`remove` returning new arrays, nested
arrays, empty literal requiring a type context, no trailing comma). This RFC does
**not** close those decisions, because no Owner decision for them is recorded here.
The Owner should either record them as CLOSED in a follow-up edit or confirm they
remain OPEN; until then the table above is the authoritative status.

`const` mutability: reassignment of a `const` variable and index write on a `const`
variable are rejected by the analyzer (`Cannot assign to constant`). The built-ins
`length`, `append` and `remove` are reserved names and cannot be declared as a variable,
function, or parameter (`ZSS-S025`).
