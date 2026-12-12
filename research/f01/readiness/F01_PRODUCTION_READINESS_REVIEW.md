# F-01 Production Integration Readiness Review

Status: **NOT_READY**

This document is a review. It does not integrate `UnifiedAuthority` into ZEN Core.

## Evidence boundary

| Source | State observed in this review |
|---|---|
| Remote `research/f01-architecture-a-z` | `94c1741d176ea4c3b63330e9e17ebdaed5776b81` |
| Local HEAD | same commit |
| Local worktree | uncommitted unified implementation and harness docs |
| This review | source inspection only. The 110-test / 103-test figures were **not** re-run |

`git cat-file -e HEAD:research/f01/v2-harness/src/unified.rs` fails. The file exists only on disk. GitHub at that branch does not contain it.

Prior session, not re-executed here, reported:

- `cargo test --features test-hooks`: 110 passed, 0 failed, 0 ignored
- `cargo test` without that feature: 103 passed, 0 failed, 0 ignored
- `cargo fmt --check` and `git diff --check` passed

Those numbers are local-worktree evidence from an earlier session. They are not remote evidence and they are not evidence produced by this review.

Committed [research/f01/README.md](../README.md) still says the v2 models are not a unified recovery runtime. The uncommitted [CONTRACT.md](../v2-harness/CONTRACT.md) section 11 describes `UnifiedAuthority`. Those documents disagree.

## What production actually is

ZEN Core execution state is the Python tree-walk interpreter:

- [src/zen/runtime/interpreter.py](../../../src/zen/runtime/interpreter.py): `Environment`, `MutationJournal`, `Interpreter`
- [src/zen/cli.py](../../../src/zen/cli.py): `_ReplSession.execute_submission` begins one transaction per submission
- [src/zen/ast/nodes.py](../../../src/zen/ast/nodes.py): statements and expressions only. No array, record, or object-graph syntax
- [src/zen/codegen/c_runtime.py](../../../src/zen/codegen/c_runtime.py): a second environment (`z_define`, `z_assign`) with no journal
- [src/zen/limits.py](../../../src/zen/limits.py): step, call-depth, and integer-size limits
- [src/zen/sandbox/](../../../src/zen/sandbox): process/OCI isolation, not an object-graph authority

There is no production `Storage` type, no production object heap, and no production garbage collector for language values.

## Findings

### F-REV-01 Unified implementation is not in the checkpoint

- Category: evidence
- Severity: Blocker
- OBSERVED: HEAD and `origin/research/f01-architecture-a-z` are `94c1741`. `unified.rs` is untracked. `src/lib.rs` and `CONTRACT.md` are modified and uncommitted. Backups `lib.rs.pre-f01-unified` and `CONTRACT.md.pre-f01-unified` are untracked.
- DERIVED: A review of GitHub at the required checkpoint cannot see `UnifiedAuthority`.
- ASSUMED: none
- UNKNOWN: whether the owner will commit this worktree
- NOT_TESTED: this review did not re-run the harness
- Evidence: `git rev-parse HEAD`, `git ls-remote`, `git status --short`
- Recommendation: do not treat the research result as repository evidence until it is committed on an agreed branch. Do not commit from this review.
- Acceptance criteria: the reviewed sources are identified by commit id, or the review explicitly labels them as uncommitted and reproduces the tests after commit.

### F-REV-02 Production mutation authority is not UnifiedAuthority

- Category: integration
- Severity: Blocker
- OBSERVED: `Interpreter.__init__` constructs `MutationJournal` and passes it to `Environment`. `begin_transaction` rejects a second begin. `commit` discards the entry list. `rollback` sets `_entries = None` before applying restores. `define` and `assign` write `env.values` directly. `GraphValue`, arrays, and records do not exist in the interpreter.
- DERIVED: Replacing the interpreter journal with the Rust authority is an adapter project, not a rename.
- ASSUMED: none
- UNKNOWN: none about the current code
- NOT_TESTED: interpreter tests were not re-run in this review. Existing REPL tests live in `tests/test_cli.py` and were read, not executed.
- Evidence: `interpreter.py` lines 45–98, 107–152, 249–264; `cli.py` lines 490–500
- Recommendation: keep the Python journal until a separately authorized adapter exists.
- Acceptance criteria: production `Environment.define` / `assign` call one gate whose rollback restores name, value, and const bit, with tests at the interpreter boundary.

### F-REV-03 Value model and const bit do not match

- Category: contract
- Severity: Blocker
- OBSERVED: Interpreter values are Python `Any` (`int`, `float`, `bool`, `str`, `None`, `ZenFunction`). The journal stores `(env, name, existed, previous_value, was_constant)`. `GraphValue` is only `Integer(i64)` or `Object(ObjectId)`. Unified bindings have no const flag.
- DERIVED: `UnifiedAuthority` cannot store a closure or a const binding without a value-model change.
- ASSUMED: none
- UNKNOWN: the future language value set
- NOT_TESTED: no cross-language value parity test exists
- Evidence: `interpreter.py` `MutationJournal.record`, `ZenFunction`; `graph.rs` `GraphValue`
- Recommendation: extend the research value model, under a new authorization, before any interpreter swap. Do not silently drop const or functions.
- Acceptance criteria: every interpreter value kind used by `tests/test_cli.py` rollback cases has an explicit unified representation and a passing adapter test.

### F-REV-04 Second execution path has no journal

- Category: enforcement
- Severity: Blocker
- OBSERVED: `C_RUNTIME_SOURCE` defines `z_define` and `z_assign` on a C `ZEnv`. There is no transaction list and no rollback.
- DERIVED: An interpreter-only gate does not cover the C backend.
- ASSUMED: the C backend remains a supported execution path
- UNKNOWN: whether NC-0 is in the first integration slice
- NOT_TESTED: no F-01 test runs the C runtime
- Evidence: `src/zen/codegen/c_runtime.py` `z_define`, `z_assign`
- Recommendation: either exclude the C backend from the first F-01 claim, or give it the same gate. State which one in the integration approval.
- Acceptance criteria: the integration statement names every execution path that is in scope, and each in-scope path has a mutation test.

### F-REV-05 TransactionHandle does not authorize

- Category: lifecycle
- Severity: High
- OBSERVED: `begin` returns `TransactionHandle { id }`. `commit`, `rollback`, `bind`, `recover_selected`, and `collect_garbage` do not take a handle. Layer choice is "innermost" or "no layer".
- DERIVED: A stale, parent, or foreign handle cannot be rejected because it is never checked. Two authorities can both issue layer id `1`.
- ASSUMED: none
- UNKNOWN: whether implicit innermost is an accepted research contract or an unfinished API
- NOT_TESTED: no test passes a stale or foreign handle
- Evidence: `unified.rs` `begin`, `commit`, `rollback`, `bind`
- Recommendation: contract in `F01_TRANSACTION_LIFECYCLE_CONTRACT.md`. Do not describe the handle as an authorization token.
- Acceptance criteria: mutating and ending APIs take a handle and reject stale, non-current, and foreign ids, with tests.

### F-REV-06 Object graph is research-only

- Category: scope
- Severity: High
- OBSERVED: AST node types stop at declarations, control flow, and primitive expressions. No array or record production API exists.
- DERIVED: Array, record, allocation, and GC obligations have no production mutation site yet.
- ASSUMED: none
- UNKNOWN: when the language will grow an object graph
- NOT_TESTED: not applicable
- Evidence: `src/zen/ast/nodes.py` class list
- Recommendation: first production slice, if any, is binding lifecycle only. Do not pretend heap GC is integrated.
- Acceptance criteria: integration scope lists binding operations separately from heap operations, and heap operations stay research-only until syntax and runtime values exist.

### F-REV-07 Execution control is a different mechanism

- Category: security
- Severity: Medium
- OBSERVED: `MAX_RUNTIME_STEPS`, `MAX_CALL_DEPTH`, and `MAX_INTEGER_BITS` live in the interpreter. Sandbox code under `src/zen/sandbox/` enforces process/OCI policy. Neither calls `UnifiedAuthority`.
- DERIVED: F-01 does not enforce, and is not enforced by, step limits or gVisor.
- ASSUMED: none
- UNKNOWN: whether a future gate should count authority calls as runtime steps
- NOT_TESTED: no test connects the harness to `limits.py` or the sandbox
- Evidence: `limits.py`; `interpreter.py` `_tick`; sandbox package
- Recommendation: label step limits and sandbox isolation as separate controls. Do not cite them as F-01 enforcement.
- Acceptance criteria: threat claims name the component that enforces each control.

### F-REV-08 Selective recovery journal retention matches the local source

- Category: contract
- Severity: Info
- OBSERVED: `recover_selected` reads `layer.before` and does not call `remove`. It writes a trial copy of bindings and objects, then swaps those maps. `rollback_impl` removes a before-image only after `restore_one` returns `Ok`. Top-level `commit` drops the layer. Child `commit` merges with `or_insert`.
- DERIVED: Ordinary selective recovery does not discard the journal. Full rollback can still replay it. This is the opposite of `RecoveryAuthority::recover_selected`, which removes entries.
- ASSUMED: retaining the journal remains the product decision
- UNKNOWN: none about the current function
- NOT_TESTED: this review did not execute the tests. A second, separate `recover_selected` call is not a distinct case in the test names inspected; dedup inside one call is.
- Evidence: `unified.rs` `recover_selected`, `rollback_impl`, `commit`; `lib.rs` `RecoveryAuthority::recover_selected`; uncommitted `CONTRACT.md` section 11.2
- Recommendation: keep the behavior. Document the `RecoveryAuthority` difference wherever both are mentioned. Do not change `RecoveryAuthority`.
- Acceptance criteria: a committed contract states non-consumption, and a test calls selective recovery twice then full rollback.

### F-REV-09 README and local contract disagree

- Category: documentation
- Severity: Medium
- OBSERVED: committed `research/f01/README.md` says the two v2 models are not a unified runtime. Uncommitted `CONTRACT.md` section 11 describes `UnifiedAuthority`.
- DERIVED: a reader of HEAD and a reader of the worktree will reach different conclusions.
- ASSUMED: none
- UNKNOWN: none
- NOT_TESTED: not a behavior test
- Evidence: both files
- Recommendation: when a commit is authorized, update the research README in the same commit as the contract. This review does not edit them.
- Acceptance criteria: one committed document states the relationship among the three harness models.

## Policy, configuration, enforcement, evidence

| Claim | Class | This review |
|---|---|---|
| Unified journal semantics | research implementation | local source only |
| 110 tests passed | prior report | not re-run; not on remote |
| REPL rollback | production enforcement for one submission | source plus existing tests read, not executed here |
| C backend recovery | absent | source |
| Sandbox isolation | separate enforcement | source |
| Crash durability | absent | contract text and missing code |
| Production F-01 | not activated | `research/f01/README.md` and absence of a core adapter |

## Review result

Integration is **NOT_READY**. The research model can be reviewed. It must not be wired into `Interpreter` or the C runtime under the current evidence.
