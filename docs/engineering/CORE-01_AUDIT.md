# CORE-01 — Interpreter Lifecycle and Failure Semantics: Audit and Test Matrix

**Status:** AUDIT COMPLETE — read-only findings plus verification tests. No production code was changed.
**Milestone:** CORE-01 (active, see `AI_RULES.yaml` `active_milestone`).
**Authority:** This document records evidence. It grants no implementation authority and does not change CORE-01's status.

## 1. Baseline

| Item | Value |
|---|---|
| Branch | `main` |
| Commit | `64e30af` (after PRs #93, #94, #99, #100 were merged) |
| Python (local) | 3.13.18, Linux |
| Working tree at audit start | clean |

## 2. Owner decisions under audit

| Decision | Value | Meaning |
|---|---|---|
| Interpreter lifecycle | `PERSISTENT` | Repeated `Interpreter.interpret()` calls on one instance preserve globals and session. |
| Direct Interpreter failure atomicity | `RETAIN` | State changes made before a runtime failure remain on that instance. |
| REPL failed submission | `ROLLBACK` | The REPL restores the submission's pre-execution state when it fails. |

## 3. How the behavior is implemented (OBSERVED in source)

- `Interpreter.__init__` creates one `MutationJournal` and one global `Environment` bound to it (`src/zen/runtime/interpreter.py`).
- `interpret()` does not recreate globals. It only resets `_runtime_steps` and `_call_depth` to 0 at the start of each call.
- The journal records changes to environment values and the constant flag only while a transaction is active. `begin_transaction`, `commit_transaction`, `rollback_transaction` are public methods; misuse raises `ZenRuntimeError`.
- `Interpreter` itself never begins a transaction. Only the REPL (`_ReplSession.execute_submission`, `src/zen/cli.py`) does: begin, interpret, `rollback` on any `BaseException`, otherwise `commit`.
- `execute()` builds a fresh interpreter per call, so a failed program has no effect outside its own run.
- Block and function execution restore `self.env` and `_call_depth` in `finally` blocks.

## 4. Verification matrix

Label key: OBSERVED = executed here and passed. All results are local, Python 3.13.

### 4.1 PERSISTENT

| # | Behavior | Test | Result |
|---|---|---|---|
| P1 | Variable survives across calls | `tests/test_runtime.py::test_interpreter_state_persists_across_interpret_calls` | OBSERVED pass |
| P2 | Function defined earlier is callable later | `tests/test_core01_lifecycle.py::test_persistent_function_defined_earlier_is_callable_later` | OBSERVED pass |
| P3 | Mutation persists across a successful second call | `tests/test_core01_lifecycle.py::test_persistent_state_survives_a_successful_second_call` | OBSERVED pass |
| P4 | Step counter resets per call | `tests/test_runtime.py::test_interpreter_resets_runtime_counter_after_failed_invocation` | OBSERVED pass |

### 4.2 RETAIN (direct Interpreter)

| # | Behavior | Test | Result |
|---|---|---|---|
| T1 | Reassignment before failure is kept | `tests/test_runtime.py::test_direct_interpreter_failure_retains_prior_mutations` | OBSERVED pass |
| T2 | New binding before failure is kept | `tests/test_core01_lifecycle.py::test_retain_keeps_new_binding_created_before_failure` | OBSERVED pass |
| T3 | New function before failure is kept | `tests/test_core01_lifecycle.py::test_retain_keeps_new_function_defined_before_failure` | OBSERVED pass |
| T4 | `env` restored after block failure | `tests/test_runtime.py::test_interpreter_restores_environment_after_block_failure` | OBSERVED pass |
| T5 | `env` and call depth restored after recursive failure | `tests/test_runtime.py::test_interpreter_restores_call_depth_after_recursive_failure` | OBSERVED pass |
| T6 | Interpreter usable after failure in a function | `tests/test_core01_lifecycle.py::test_retain_leaves_interpreter_usable_after_failure` | OBSERVED pass |

### 4.3 Transaction API misuse

| # | Behavior | Test | Result |
|---|---|---|---|
| X1 | Nested `begin` rejected and state recoverable | `tests/test_core01_lifecycle.py::test_nested_begin_transaction_is_rejected_and_state_is_recoverable` | OBSERVED pass |
| X2 | `commit` without transaction rejected | `tests/test_core01_lifecycle.py::test_commit_without_transaction_is_rejected` | OBSERVED pass |
| X3 | `rollback` without transaction rejected | `tests/test_core01_lifecycle.py::test_rollback_without_transaction_is_rejected` | OBSERVED pass |

### 4.4 ROLLBACK (REPL)

| # | Behavior | Test | Result |
|---|---|---|---|
| R1 | Reassignment rolled back after runtime error | `tests/test_cli.py::test_repl_rolls_back_global_state_after_runtime_error` | OBSERVED pass |
| R2 | New constant removed, including constant flag | `tests/test_cli.py::test_repl_rolls_back_new_constant_declaration` | OBSERVED pass |
| R3 | Closure mutation rolled back, identities preserved | `tests/test_cli.py::test_repl_rolls_back_mutations_through_existing_closure`, `::test_repl_rollback_preserves_closure_and_environment_identity` | OBSERVED pass |
| R4 | Repeated mutations rolled back | `tests/test_cli.py::test_repl_rolls_back_repeated_mutations` | OBSERVED pass |
| R5 | Rollback on `KeyboardInterrupt` | `tests/test_cli.py::test_repl_rolls_back_on_keyboard_interrupt` | OBSERVED pass |
| R6 | Successful closure mutations are committed | `tests/test_cli.py::test_repl_commits_successful_closure_mutations` | OBSERVED pass |
| R7 | New function in failed submission removed; name reusable | `tests/test_core01_lifecycle.py::test_repl_rolls_back_function_defined_in_failed_submission` | OBSERVED pass |
| R8 | Failed submission does not advance session source or statement count | `tests/test_core01_lifecycle.py::test_repl_failed_submission_does_not_advance_session` | OBSERVED pass |
| R9 | Semantic error leaves state intact, no open transaction | `tests/test_core01_lifecycle.py::test_repl_semantic_error_leaves_state_intact_and_no_open_transaction` | OBSERVED pass |
| R10 | Global mutated through a function is rolled back | `tests/test_core01_lifecycle.py::test_repl_rolls_back_global_mutated_through_function_before_failure` | OBSERVED pass |
| R11 | Typed array reassignment rolled back | `tests/test_array_v02_audit.py::test_rollback_restores_typed_array` | OBSERVED pass |

## 5. Findings

1. **No defect found.** Every probed behavior matched the three Owner decisions. (OBSERVED)
2. **Gaps found and closed (tests only):** items T2, T3, T6, X1-X3, R7-R10 had no direct test before this audit. They now do.
3. **Coverage already existed** for the core of each decision (P1, T1, T4, T5, R1-R6). This audit did not duplicate it.

## 6. Verification commands and results

Environment: Linux, Python 3.13.18, `PYTHONPATH=src`, local machine, not remote CI.

| Command | Exit | Result |
|---|---|---|
| `python3 -m compileall -q src tests` | 0 | no output |
| `python3 -m pytest -q -p no:cacheprovider` | 0 | 786 passed, 6 skipped, 184 subtests passed |
| `python3 -m pytest -q tests/test_runtime.py tests/test_cli.py tests/test_core01_lifecycle.py tests/test_array_v02_audit.py` | 0 | 119 passed |

Skips (pre-existing): 5 need `zsh`; 1 needs a real `runsc` host.

## 7. Known limitations and unverified claims

- **NOT_TESTED locally:** Python 3.10, 3.11, 3.12, 3.14 (pytest is only installed for 3.13). Remote CI covers them for the pull request.
- **NOT_TESTED:** thread safety. Nothing here claims `Interpreter` or the journal is safe for concurrent use.
- **NOT_TESTED:** the interactive `run_repl` input loop beyond the existing `tests/test_cli.py` cases; this audit exercised `_ReplSession` directly.
- **Scope of the journal (OBSERVED):** it records environment values and constant flags. State outside environments, such as `_runtime_steps`, is not journaled; it is reset on each `interpret()` call instead.
- **Performance (not measured):** the REPL re-validates the entire accumulated session source on every submission (`_validate_program(candidate_source)`). Cost growth over long sessions was **not measured**; it is recorded as an unknown, not a defect.
- A passing test proves only the behavior it exercises.

## 8. Remaining work (requires Owner decision; not started)

- Whether to measure REPL cost on long sessions and, if it matters, whether to change it. Changing it would be production implementation and needs separate explicit approval under CORE-01.
- Whether to promote CORE-01 from "read-only audit and test-matrix" to a next phase. This document does not authorize that.
