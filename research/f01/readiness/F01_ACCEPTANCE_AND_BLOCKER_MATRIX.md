# F-01 Acceptance and Blocker Matrix

Review status: **NOT_READY**

This review did not re-run the harness. "Prior local report" means the earlier session on this uncommitted worktree, not a GitHub check.

## Acceptance of the review questions

| Criterion | Evidence | Status |
|---|---|---|
| Integration surface mapped | `F01_PRODUCTION_READINESS_REVIEW.md`, migration map | Met as a map. Integration itself is not done |
| Mutation gate contract | `F01_RUNTIME_MUTATION_GATE_DESIGN.md` | Contract written. Not enforced in production |
| Handle and lifecycle contract | `F01_TRANSACTION_LIFECYCLE_CONTRACT.md` | Contract written. Handle is not checked in code |
| Object-id ownership | `F01_OBJECT_IDENTITY_CONTRACT.md` | Specified for a future heap. Two research counters remain |
| GC lifetime rule | `F01_GC_AND_OBJECT_LIFETIME_CONTRACT.md` | Reject during transaction. Consistent in both research collectors |
| Selective recovery | `unified.rs` `recover_selected` does not remove journal entries; `CONTRACT.md` section 11.2 local; `RecoveryAuthority` still consumes | Consistent with the decision. Not on remote HEAD |
| Failure and panic boundaries | `F01_FAILURE_AND_RECOVERY_MATRIX.md` | Described. Panic parity absent |
| No durability or concurrency claim | this set of documents | Met |
| Blockers listed | table below | Met |
| Migration and rollback plan | `F01_PRODUCTION_MIGRATION_MAP.md` | Written. Not executed |

The review questions are answered. Production integration is **NOT_READY** because the blockers below are open. That is not a PASS for integration.

## Blockers

| ID | Severity | Blocker | Why integration stops |
|---|---|---|---|
| B-UNCOMMITTED | Blocker | Unified sources are not in `94c1741` or on the remote branch | GitHub cannot reproduce the implementation |
| B-VALUE | Blocker | `GraphValue` has no function, str, float, bool, null, or const bit | Cannot replace `Environment` |
| B-GATE | Blocker | `env.values` is public; C `z_define` / `z_assign` ignore the journal; `record` no-ops when idle | Mutations bypass one authority |
| B-HANDLE | High | `TransactionHandle` is not checked by commit, rollback, or mutate | Stale and foreign handles are not rejected |
| B-PANIC | Blocker for a panic-parity claim | No unified equivalent of the six graph panic points | Do not claim Graph panic safety |
| B-RETRY-PROD | High | Python rollback discards the list before applying it | Production cannot retry a partial rollback |
| B-GC-SCOPE | High | No production object heap | GC integration has no target |
| B-DOC | Medium | Committed README disagrees with uncommitted `CONTRACT.md` | Reviewers of HEAD get the old story |

## Risks that are not extra blockers

| ID | Severity | Risk |
|---|---|---|
| R-NEST | Medium | Wiring REPL `begin` to nested `UnifiedAuthority::begin` changes a single-level API |
| R-ID | Medium | Process-global unified ids versus a future per-interpreter heap |
| R-SELECT | Low | Two selective-recovery rules in one crate confuse later ports. Both are documented. Do not "fix" `RecoveryAuthority` |
| R-CREATE | Low | `create_*` outside a transaction is not rolled back. Callers must know that |
| R-BORROW | Medium | Re-entrancy during rollback is a `RefCell` panic, not a typed error |

## Test matrix

| Area | Existing evidence | Missing | Re-run only if | Required before integration | Required before a production release |
|---|---|---|---|---|---|
| Unified regression, 12 names | prior local report, not this review | second `recover_selected` call then rollback | Rust sources change | re-run once on the commit that publishes the files | same, on the release commit |
| Oracle 10 sequences | prior local report | none of the required 10 names were absent locally | Rust sources change | same | same |
| Older v2 suites | prior local report, 110 with `test-hooks` | — | harness change | one `test-hooks` run on that commit | release run |
| Graph panic six points | source and test names at HEAD; not executed here | unified copies of those tests | if panic parity is claimed | the six tests, or a written waiver | same |
| Stale / foreign handle | none | tests | when handle checks are added | yes, before the API is called from the REPL | yes |
| Mutation bypass `env.values` | none | a test that direct write survives rollback | when the field is closed | yes | yes |
| C backend journal | none | out of slice unless included | if C is in scope | tests or a written exclusion | same |
| REPL rollback | `tests/test_cli.py` names, not executed here | adapter parity | interpreter change | the existing CLI tests must pass | same |
| GC during transaction | research reject path in source | snapshot-safe collector tests | if someone proposes enabling it | the GC gate in the lifetime contract | same |
| Selective then full rollback | local test names | explicit double selective call | harness change | add one test when next authorized to edit the harness | keep it |
| Error atomicity of selective recovery | trial-heap in source | a forced failure between validates | if `restore_one` can fail after a passing validate | fault injection optional | not a release claim |
| Crash / power loss | none | not in scope | — | do not require | do not claim |
| Threads | none | not in scope | — | do not require | do not claim |

Do not add duplicate copies of the 12 regression tests or the 10 oracle sequences.

## F-ACC-01 Release bar

- Category: acceptance
- Severity: Blocker
- OBSERVED: no production call site imports the harness.
- DERIVED: there is nothing to release as F-01 in ZEN Core.
- ASSUMED: none
- UNKNOWN: release vehicle
- NOT_TESTED: production suite not run
- Evidence: import graph of `src/zen/runtime/interpreter.py`
- Recommendation: a production release may ship without F-01. It must not say F-01 is active.
- Acceptance criteria: release notes omit F-01 enforcement until B-UNCOMMITTED, B-VALUE, B-GATE, and the chosen panic sentence are closed by later work.

## Finding index

| ID | Document | Severity |
|---|---|---|
| F-REV-01 .. F-REV-09 | readiness review | Blocker to Info |
| F-GATE-01 .. F-GATE-04 | mutation gate | Blocker to Info |
| F-LIFE-01 .. F-LIFE-03 | lifecycle | Blocker to High |
| F-ID-01 .. F-ID-03 | object identity | Blocker to Info |
| F-GC-01 .. F-GC-04 | GC | High to Info |
| F-FAIL-01 .. F-FAIL-04 | failure matrix | Blocker to Medium |
| F-MIG-01 .. F-MIG-02 | migration | Blocker |
| F-ACC-01 | this file | Blocker |
