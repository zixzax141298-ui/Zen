# ZSS-06 — Array Grammar Version 0.2 (implementation contract)

Status: IMPLEMENTED ON DEVELOPMENT BRANCH (not merged, not released).
Authority: Owner-authorized engineering mandate ("ZEN ARRAY ENGINEERING").
Grammar v0.1 (`docs/03-language-specification.md`) is NOT modified. This document
is a new Grammar Version per ZSS-02 §9.

## 1. Syntax added

```
declaration   := ("let" | "const") IDENT [ ":" type ] [ "=" expression ]
                 (* a typed declaration requires an initializer; "const" always does *)
type          := "Array" "<" elem_type ">"          (* only Array<T> annotations in v0.2 *)
elem_type     := "Integer" | "Float" | "String" | "Boolean" | type
primary       := ... | "[" [ expression { "," expression } ] "]"   (* no trailing comma *)
postfix       := primary { "(" args ")" | "[" expression "]" }
```

`>>` in nested types lexes as two `GREATER` tokens and is accepted.

## 2. Semantics (decided)

- Arrays are homogeneous. Element types: Integer, Float, String, Boolean, Array.
- An annotation fixes the variable's static Array type for its lifetime.
- Untyped non-empty literals infer their type from the elements.
- Empty literal `[]` requires a type context (annotation, or assignment to an
  annotated/inferred Array variable). Otherwise: ZSS-S020.
- Assignment never changes an Array variable's type.
- Index read `a[i]`: `i` must be Integer; out-of-bounds and negative indexes are runtime errors (Owner confirmed).
- Nested index evaluation (read and write): left-to-right. Each index expression is evaluated and bounds-checked before the next one is evaluated.
- Failed program: `execute()` runs in a fresh interpreter, so a failed program has no effect outside its own run. The REPL wraps each input in a transaction: rollback on error, commit on success.

## 3. Static and runtime checking

- Static (semantic analyzer): diagnostics ZSS-S020..S024 where types are statically known.
- Array type keys (`Array<T>`) are validated, not sliced blindly: a malformed key
  is a semantic internal error (`ValueError`) or a `ZenRuntimeError` at runtime
  (fail closed).
- Runtime (interpreter): every element and every value flowing into a typed Array is
  checked against its element type. This covers dynamically typed values such as
  function results, which the analyzer cannot type (dynamic typing, Owner model).

## 4. Operations (Owner decisions applied)

Implemented (value semantics: no operation changes an Array object in place):

| Operation | Contract |
|---|---|
| `a[i] = x` (index write, nested allowed) | Root must be an identifier, not `const`. Index is Integer and in bounds. Value must match the element type. Replaces the root variable (copy-on-write). Journaled. |
| `length(a)` | Returns Integer. |
| `append(a, x)` | Returns a new Array with `x` at the end. `x` must match the element type. |
| `remove(a, i)` | Returns a new Array without element `i`. `i` must be an in-bounds Integer. |

`length`, `append`, `remove` are reserved names (ZSS-S025). Using one as a variable,
function, or parameter name is an error. A reserved name is never bound as a user
symbol; the initializer or function body is still analyzed so other diagnostics stay visible.
Negative indexes are runtime errors (Owner decision: keep).

## 4a. Still blocked (fail closed)

| Item | Status | Behavior |
|---|---|---|
| Iteration (for-each) | Deferred by Owner decision | No syntax |
| Array equality `==` | UNDECIDED | ZenRuntimeError |
| Constraint-based inference | UNDECIDED (D-5) | Not implemented |
| Memory budget / element limit | Deferred by Owner decision | No new limit. Measured gap reported. |
| Fuel Budget | Forbidden to enable (mandate) | `MAX_RUNTIME_STEPS = 50_000_000` unchanged |
| Fingerprint (ZIIF-01) of Array programs | Not in schema v1 | ASTFingerprintError |
| C/LLVM backend | Not authorized | LowerError for Array expressions, index writes, built-ins |

## 5. Diagnostics

| Code | Meaning |
|---|---|
| ZSS-S020 | Empty array literal without an Array type context |
| ZSS-S021 | Array element type mismatch |
| ZSS-S022 | Declaration or assignment type mismatch for an Array variable |
| ZSS-S023 | Indexing a statically known non-array |
| ZSS-S024 | Statically known non-Integer index |
| ZSS-S025 | Variable, function, or parameter uses a reserved built-in name. The message is English, states that the name is reserved, and includes the symbol |
| ZSS-S026 | Built-in argument type mismatch |
