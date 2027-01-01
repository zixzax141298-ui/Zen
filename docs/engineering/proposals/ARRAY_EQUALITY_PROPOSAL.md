# Proposal: Array Equality (`==` and `!=`)

**Status:** PROPOSAL — not approved, not implemented. Owner decisions D1–D4 are requested in section 8.
**Authority:** This document grants no implementation authority. No production code is changed by it.
**Baseline:** `main` @ `64e30af` (after PRs #93, #94, #99, #100). Local measurements on Linux, Python 3.13.18.
**Related:** `docs/engineering/ZSS-06_ARRAY_GRAMMAR_V0_2.md` section 4a (array equality is UNDECIDED), OD-DS-002, OD-DS-003, OD-RES-004 in `docs/engineering/contracts/RFC_LANGUAGE_FOUNDATION_CONTRACTS.md`.

## 1. Problem and success criteria

Array values have value semantics (OD-ARR-005, CLOSED), but two arrays with the same contents cannot be compared. `[1] == [1]` fails at runtime. A program that wants to check "did this array change" or "are these two results the same" has no direct way to do it.

Success criteria, if the Owner approves an option:
- The behavior is specified without ambiguity and matches the existing scalar equality rules.
- Equality cannot be used to bypass `MAX_RUNTIME_STEPS`.
- Existing scalar equality behavior is unchanged.
- Backends that fail closed on Array programs (C, LLVM, ZIIF v1) keep failing closed.

## 2. Current behavior (OBSERVED)

| Expression | Result today |
|---|---|
| `1 == 1` | `True` |
| `1 == 1.0` | `False` (no numeric coercion) |
| `true == 1` | `False` |
| `1 == "a"` | `False` (different types are unequal, not an error) |
| `[1] == [1]`, `[1] != [1]` | `ZenRuntimeError: Equality is only defined for primitive values` |
| `a == b` where both hold `[1, 2]` | same `ZenRuntimeError` |
| `[1] == ["a"]`, `[[1]] == [[1]]`, `[1] == 1`, typed empty `e == e` | same `ZenRuntimeError` |

Source of the rule: `src/zen/runtime/interpreter.py`, "OQ-07: same-type primitive equality only; no function/object equality."

**Finding F1 (OBSERVED):** the rejection happens at **runtime**, not during semantic analysis. The analyzer accepts `[1] == [1]` and the failure appears only when that line executes. A rarely executed branch hides the error until production.

## 3. Constraints

- OD-ARR-005 (CLOSED): value semantics. Assignment copies; aliasing is unobservable. This makes identity equality meaningless for arrays.
- OQ-07: scalar equality is same-type only; mixed types compare unequal.
- No new language syntax is needed: `==` and `!=` already exist.
- Functions remain non-comparable. This proposal does not change that.

## 4. Measured findings

**F2 — A native comparison would be wrong (OBSERVED).** In Python, `True == 1` is `True`, so `[True] == [1]` is `True`. Delegating array equality to Python's own `==` would silently break the existing rule that `true == 1` is `False`. Any implementation must compare element types explicitly.

**F3 — Unmetered comparison bypasses the step budget (OBSERVED, local).**

| Measurement | Value |
|---|---|
| Interpreter speed, plain loop | 0.61 µs per step |
| Largest literal array (`MAX_DIRECT_CHILDREN`) | 262,144 elements |
| Type-checked element-wise comparison of two 262,144-element arrays (Python prototype, not production code) | 14.9 ms |
| Equivalent in interpreter steps | about 24,400 steps for one comparison |
| Step budget (`MAX_RUNTIME_STEPS`) | 50,000,000 |

If one `==` counts as one step, the budget stops bounding run time. At one comparison per four steps, the worst case is about 52 hours. (DERIVED from the measurements above; not executed end to end.) Charging one step per element compared restores the bound.

**F4 — Nesting depth cannot grow at runtime (OBSERVED + DERIVED).** Assigning a deeper array to a typed variable fails (`a = [a]` is a semantic error; `a = wrap(a)` in a loop is a `ZenRuntimeError`). Nesting depth is therefore bounded by program structure (`MAX_AST_DEPTH` 256) plus `MAX_CALL_DEPTH` 64. A recursive comparison should stay below Python's default recursion limit, but this is DERIVED and must be covered by a test (section 7).

**F5 — Arrays grow slowly (OBSERVED).** Building an array with `append` in a loop is quadratic: 8,000 elements took 3.4 s and 20,000 elements took 18.8 s. Large arrays therefore come mainly from literals, which is what makes F3 reachable.

## 5. Options

| | Option | Semantics | Pros | Cons |
|---|---|---|---|---|
| A | Keep as is | Runtime error | No work | Late failure (F1). Gap stays open. |
| B | Reject statically | New semantic diagnostic at analysis time; no new behavior | Small, safe, no resource impact. Fixes F1. | Programs still cannot compare arrays. |
| C | Structural equality | Equal if same length and every element is equal by the existing scalar rule, recursively for nested arrays | Matches value semantics. Consistent with scalars. | Needs per-element step charging (F3). More code and tests. |
| D | Identity equality | Equal only if the same object | Cheap | Not observable under value semantics (OD-ARR-005). Rejected. |

### Option C details (the recommended direction)

- Element comparison reuses the scalar rule: same type and same value; `true` is not `1`; `1` is not `1.0` (F2).
- Different array types (for example `Array<Integer>` against `Array<String>`) and array against non-array compare **unequal** (`False`, `!=` is `True`). This mirrors scalar behavior (`1 == "a"` is `False`). The alternative is a semantic error; see D2.
- `!=` is the negation of `==`.
- Cost: one runtime step is charged per element compared, including elements of nested arrays. A comparison that exceeds the budget fails with the existing "Runtime step limit exceeded" error. No limit constant changes.
- Empty array literals keep needing a type context (ZSS-S020), so `[] == []` remains an error. Typed empty arrays compare equal to each other.

## 6. Recommendation

Choose **Option C**, decided together with D2 and D3 below. If the Owner prefers not to touch resource accounting yet, choose **Option B** now; it fixes the late-failure problem (F1) with no semantic or resource change, and C can follow later.

## 7. Implementation and test plan (only after Owner approval)

**Files (Option C):**
- `src/zen/runtime/interpreter.py`: equality helper extended for arrays with per-element step charging.
- `src/zen/semantic/analyzer.py`: static type of `==`/`!=` on arrays (no new diagnostic needed for option C1).
- `docs/engineering/ZSS-06_ARRAY_GRAMMAR_V0_2.md`, `CHANGELOG.md`, and the contract RFC (record the decision).
- Tests: a new `tests/test_array_equality.py`.

**Explicitly excluded:** grammar changes, new limit constants, C/LLVM/ZIIF backends, function equality, iteration, memory budget.

**Tests to write first:**
1. Equal and unequal arrays: same contents, one differing element, different lengths, first and last position.
2. Nested arrays: equal and unequal at depth 2 and at the maximum structural depth (covers F4).
3. `[true] == [1]` and `[1] == [1.0]` are unequal (covers F2).
4. Different array types and array against scalar return `False` (option C1).
5. `!=` is always the negation of `==`.
6. Value semantics: a copy equals its source; mutation of one does not make them equal.
7. Step charging: with `MAX_RUNTIME_STEPS` lowered through `monkeypatch`, comparing large arrays raises "Runtime step limit exceeded" (covers F3).
8. Regression: all existing scalar equality tests unchanged.
9. Regression: Array programs are still rejected by the C, LLVM and ZIIF v1 paths.

## 8. Decisions requested from the Owner

| ID | Question | Recommendation |
|---|---|---|
| D1 | Which option: A, B, C or D? | C (or B if resource accounting should stay untouched) |
| D2 | For different array types or array against non-array: `False`, or a semantic error? | `False`, consistent with `1 == "a"` |
| D3 | Charge one step per element compared? (touches resource accounting, so it needs explicit approval) | Yes, with no change to any limit constant |
| D4 | Record the outcome under OD-DS-002 limited to arrays, and note the OD-RES-004 relationship? | Yes |

## 9. Unknowns and limits of this document

- The 14.9 ms and 52-hour figures come from a Python prototype and the step-speed measurement on one machine. They are estimates of order of magnitude, not benchmarks of a real implementation. (NOT_TESTED against a production implementation.)
- Behavior on Python 3.10–3.12 and 3.14 is NOT_TESTED locally.
- The effect on the C, LLVM and ZIIF paths is assumed unchanged because they reject Array programs today; test 9 would verify this.
