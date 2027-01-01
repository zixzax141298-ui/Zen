# F-01 Transaction Lifecycle Contract

Status: contract for a future integration. The research API below is what the local uncommitted harness does. Production does not implement this contract.

## F-LIFE-01 Two lifecycles exist

- Category: contract
- Severity: Blocker
- OBSERVED:
  - Production: `MutationJournal.begin` fails if `_entries` is already `Some`. One open transaction. `commit` and `rollback` clear it. No handle. No nesting. No pending flag. REPL uses this once per submission (`cli.py` `execute_submission`).
  - Research `UnifiedAuthority`: `begin` pushes a layer and returns `TransactionHandle`. Nesting is allowed. `commit` merges the innermost layer into its parent, or drops the only layer. `rollback` restores that innermost layer. Handles are not passed back in.
- DERIVED: Pointing the REPL at `UnifiedAuthority::begin` without an adapter would change nesting and handle rules.
- ASSUMED: REPL semantics stay single-level until a language change says otherwise
- UNKNOWN: whether nested transactions will become a language feature
- NOT_TESTED: no test nests production `begin_transaction`
- Evidence: `interpreter.py` `MutationJournal.begin`; `unified.rs` `begin`, `commit`, `rollback`; `cli.py` 490–500
- Recommendation: integration must keep a single open REPL transaction unless a separate language decision allows nesting.
- Acceptance criteria: REPL tests in `tests/test_cli.py` still pass, including rollback of repeated assigns, new consts, and closure identity.

## States

Research authority, from source:

| State | How entered | Mutations | `commit` | `rollback` |
|---|---|---|---|---|
| Idle | start, or last layer popped | updates return `NoActiveTransaction`; creates may still allocate | `NoActiveTransaction` | `NoActiveTransaction` |
| Active | `begin`, or child popped/committed onto a parent | journaled if accepted | merges or finishes innermost | enters pending, then pops on success |
| RollbackPending | `rollback_impl` sets the flag before the first restore | `RollbackPending` | `RollbackPending` | continues remaining entries |

Production authority:

| State | Mutations | End |
|---|---|---|
| Idle (`_entries is None`) | writes happen and are not recorded | `commit` and `rollback` error |
| Active | every `define` / `assign` appends a record | `commit` drops records; `rollback` drops the list, then applies it |

There is no production pending state.

## F-LIFE-02 Handle ownership

- Category: API
- Severity: High
- OBSERVED: `TransactionHandle` is a `u64` layer id. It is `Clone` and not `Copy`. Dropping it does not commit or roll back (`unified.rs` comment and no `Drop` impl). `current_transaction_id` reports the innermost id only. `commit` and `rollback` ignore any handle the caller still holds.
- DERIVED: The handle is a correlation value, not a capability. After the layer is popped, the old id is stale but still callable only in the sense that later calls do not look at it. A parent handle cannot target the parent while a child is open. A handle from authority A is not bound to A.
- ASSUMED: none
- UNKNOWN: whether layer ids must be unique across authorities
- NOT_TESTED: stale handle, parent handle, foreign handle
- Evidence: `unified.rs` `TransactionHandle`, `begin`, `commit`, `current_transaction_id`
- Recommendation: the integrated signature, when authorized, should be:
  - `begin() -> Handle` where `Handle` stores authority identity and layer id
  - `commit(handle)`, `rollback(handle)`, and mutations take the handle
  - reject `StaleHandle` if the id is not the innermost open layer
  - reject `ForeignHandle` if the authority identity differs
  - do not roll back in `Drop` (panic-during-drop hazard). Explicit end stays mandatory
- Acceptance criteria: tests for stale, parent-while-child-open, foreign authority, and drop-does-not-end.

## Nested research rules already implemented

These describe local `unified.rs`, not production.

1. Child `commit` copies child before-images into the parent with `or_insert`. The parent's earlier image stays.
2. Allocation ids move to the parent through `merge_sorted_unique_allocations`.
3. The parent layer object is replaced only after the merged candidate is built.
4. Child `rollback` restores child before-images, then deletes only that layer's allocation ids.
5. Parent state is left in place by child rollback.
6. Top-level `commit` keeps objects and discards the journal.
7. Top-level `rollback` restores before-images, then deletes that layer's allocations.

## Selective recovery

`recover_selected(targets)`:

- requires an active layer and no pending rollback
- ignores targets that are not in the current layer journal
- deduplicates with `BTreeSet` and counts unique hits once
- does not remove journal entries
- restores from the recorded before-image, which is the first write in that layer, not the latest write
- publishes heap changes only after a trial heap succeeds

A later write to a recovered target does not replace the original before-image (`or_insert`). Full rollback still returns to layer start.

`RecoveryAuthority::recover_selected` removes the snapshot. That difference is deliberate. Do not change `RecoveryAuthority` to match.

## Failure injection and retry

With `test-hooks`, `rollback_with_failure_after(n)` returns `InjectedFailure` after `n` successful restores. Those entries are already removed. The flag stays set. Allocations are deleted only when `before` is empty. A later `rollback` restores what remains.

Without `test-hooks`, the method is not compiled. There is no production equivalent.

## F-LIFE-03 Production rollback is not retryable

- Category: failure
- Severity: High
- OBSERVED: `rollback` moves `_entries` to a local and sets the field to `None` before the loop. The REPL catches `BaseException`, calls `rollback_transaction`, and re-raises.
- DERIVED: If restore itself raised, the journal would already be gone. A second rollback would report that no transaction is active.
- ASSUMED: restore of a Python value assignment does not raise in current tests
- UNKNOWN: whether a custom value's assignment could raise
- NOT_TESTED: rollback that fails on the second of several entries
- Evidence: `interpreter.py` lines 79–97; `cli.py` 494–498
- Recommendation: do not claim REPL retry semantics. Any integration that wants retry must keep the journal until success, as `rollback_impl` does.
- Acceptance criteria: a forced failure on entry N leaves entries N..end restorable, and completed entries are not applied twice.

## Out of scope for this contract

- Process crash and power loss
- Threads
- Using the handle as a sandbox capability
- Implementing the signature change in this review
