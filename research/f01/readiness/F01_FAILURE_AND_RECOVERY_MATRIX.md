# F-01 Failure and Recovery Matrix

No concurrency claim. No crash-durability claim. No power-loss claim.

Panic injection on `UnifiedAuthority` is an integration blocker for any claim of Graph-equivalent panic safety. It is not evidence that the research `Result` path is untested. This review did not re-run tests.

## Matrix

| Class | Production interpreter | UnifiedAuthority (local, uncommitted) | GraphAuthority (HEAD) | Evidence in this review | Integration status |
|---|---|---|---|---|---|
| Recoverable API error | `ZenRuntimeError` | `UnifiedError` | `GraphError` | source | not unified |
| Reject before write | const assign checks before `record`; other errors vary | validate and `capture` before live write; selective uses a trial heap | validate then `capture` | source | required for the gate |
| Injected rollback failure | none | `rollback_with_failure_after`, `test-hooks` only | same pattern, `test-hooks` only | source | not in production |
| Pending + retry | journal cleared before restore; no retry API | pending flag, completed entries removed, retry is `rollback` | same pattern | source | blocker if retry is claimed |
| Panic during rollback | not injected | no injection points | six points in `graph.rs` tests: after pending, after snapshot restore, after object removal, and three commit points | source of the enums and test module names; tests not executed here | blocker for panic-safety parity |
| Panic during commit | not injected | staged parent replace, but no injected panic test | `CommitPanicPoint` three sites | source | blocker for panic-safety parity |
| Process crash | not implemented | not implemented | not implemented | no journal on disk | out of scope; must not be claimed |
| Power loss | not implemented | not implemented | not implemented | same | out of scope; must not be claimed |
| Partial cleanup | possible if restore raises after the list is dropped | restore removes the entry only after `Ok`; allocations wait until the journal is empty; selective publish is one swap | snapshot removed after restore; objects removed after journal empty | source | production is weaker |
| REPL `BaseException` | rollback then re-raise, including `KeyboardInterrupt` | no REPL | no REPL | `cli.py`, `tests/test_cli.py` names | keep until adapter exists |

## F-FAIL-01 Panic matrix gap

- Category: panic
- Severity: Blocker for a parity claim; not a reason to invent durability
- OBSERVED: `graph.rs` defines `RollbackPanicPoint::{AfterPendingSet, AfterSnapshotRestore, AfterObjectRemoval}` and `CommitPanicPoint::{AfterSnapshotMerge, AfterAllocationMerge, AfterParentInstallBeforeChildPop}` under `cfg(test)`. `unified.rs` has the staged commit and the remove-after-success rollback order, and has no `panic_if_requested` hook.
- DERIVED: copying the control flow is not the same as the six `catch_unwind` tests. An integration that says "unified is as panic-safe as graph" would be false.
- ASSUMED: none
- UNKNOWN: whether every unified path would survive those six injections. That is exactly what is not tested.
- NOT_TESTED: unified panic injection
- Evidence: `graph.rs` panic enums and `panic_safety_tests` / `commit_panic_safety_tests`; `unified.rs` `commit`, `rollback_impl`
- Recommendation: either add those tests under a separate authorization before integration, or write the integration guarantee as "typed `InjectedFailure` retry only; panic safety not claimed". Do not add the hooks in this review.
- Acceptance criteria: the chosen sentence is in the integration approval, and if the strong sentence is chosen, the six tests exist on `UnifiedAuthority` and pass.

## F-FAIL-02 Injected failure is not a panic and not a crash

- Category: scope
- Severity: High if over-claimed
- OBSERVED: `InjectedFailure` is compiled only with `test-hooks`. It returns `Err` on the calling thread. The process stays up. No file is fsynced.
- DERIVED: the local test `rollback_failure_preserves_pending_journal_and_retry_completes` can speak only to that injected `Err`, and only if it was run. This review did not run it.
- ASSUMED: the previous session's pass report is honest for that worktree. It is still not remote evidence.
- UNKNOWN: behavior under `panic=abort`
- NOT_TESTED: abort, kill -9, power loss, disk full
- Evidence: `unified.rs` cfg on `InjectedFailure`; `CONTRACT.md` section 5 at HEAD already separates these levels for the older models
- Recommendation: keep the five-level table. Do not add a sixth claim.
- Acceptance criteria: release notes do not use "durable" or "crash safe" for F-01.

## F-FAIL-03 Production rollback window

- Category: partial cleanup
- Severity: High
- OBSERVED: `MutationJournal.rollback` sets `_entries = None` and then walks a local list in reverse. Each step writes `env.values` and updates `env.constants`.
- DERIVED: there is no pending state to retry. A failure in the loop loses the rest of the list.
- ASSUMED: current value types do not raise on store
- UNKNOWN: a future object type whose restoration raises
- NOT_TESTED: injected failure in the Python loop
- Evidence: `interpreter.py` 79–97
- Recommendation: a port must adopt the research order: mark pending, restore, drop that entry, and only then delete resources the journal still needed.
- Acceptance criteria: the Python loop is not described as retryable unless the code changes and a test fails on the middle entry.

## F-FAIL-04 What is already shown only by earlier local runs

- Category: evidence
- Severity: Medium
- OBSERVED: this review did not execute `cargo test`. The previous session reported 110 passes with `test-hooks` and 103 without. Seven tests are feature-gated rather than `#[ignore]`.
- DERIVED: failure/retry for unified is in the feature-gated pair, so the default 103 does not include `rollback_failure_preserves_pending_journal_and_retry_completes`.
- ASSUMED: those commands were the ones recorded in the previous turn
- UNKNOWN: whether the worktree still compiles after any later edit. This review did not edit Rust sources. A later dirty tree could differ.
- NOT_TESTED: the suite, in this review
- Evidence: previous session transcript; current `git status` still shows the same untracked harness files
- Recommendation: re-run the focused failure test only after the sources are committed or after a code change. Do not re-run the full 110 as a substitute for the panic gap.
- Acceptance criteria: a recorded log tied to a commit id.

## Recovery levels that must stay distinct

| Level | Claim allowed today |
|---|---|
| Normal rollback of research layers | only as a property of local source, plus a prior uncommitted test report |
| Injected `Err` retry | prior uncommitted `test-hooks` report; not re-run |
| Panic retry | GraphAuthority source has tests; UnifiedAuthority does not |
| Process crash | no |
| Power loss | no |
| Multi-threaded recovery | no; `Rc<RefCell<_>>` and a process-local atomic |
