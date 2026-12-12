# F-01 Runtime Mutation Gate Design

Status: design only. Not implemented in ZEN Core.

The gate is the single function boundary that may change runtime state. Code outside that boundary must not write bindings, array slots, record fields, or the object heap.

## F-GATE-01 Production writes that exist today

- Category: enforcement gap
- Severity: Blocker
- OBSERVED:
  - `Environment.define` writes `self.values` and maybe `self.constants` after `journal.record`.
  - `Environment.assign` writes `env.values` after the const check and `journal.record`.
  - `record` returns immediately when `_entries is None`, and the write still happens.
  - `Environment.values` and `Environment.constants` are public dataclass fields. `tests/test_cli.py` reads `globals.values` directly.
  - C `z_define` and `z_assign` write `ZEnv` with no journal.
- DERIVED: A transaction is optional. Direct field writes skip `record`. The C backend is a second mutator.
- ASSUMED: public field reads in tests are intentional observation, not a second supported write API
- UNKNOWN: every external caller that assigns `env.values` outside `src/zen` and `tests`
- NOT_TESTED: no bypass test inserts into `env.values` during an active journal and then rolls back
- Evidence: `src/zen/runtime/interpreter.py` `record`, `define`, `assign`; `src/zen/codegen/c_runtime.py` `z_define`, `z_assign`; `tests/test_cli.py` around the closure identity test
- Recommendation: before integration, make mutation methods the only writers. Keep the fields private to the interpreter module. Do not do that change in this review.
- Acceptance criteria: a test that writes storage without the gate fails, and a test that uses the gate rolls back.

## F-GATE-02 Harness operations that already go through one journal

- Category: research gate
- Severity: Info
- OBSERVED: `bind`, `unbind`, `set_array_element`, `set_field`, and `remove_field` call `ensure_available`, validate, `capture`, then mutate. `capture` inserts the before-image with `or_insert` and returns `NoActiveTransaction` if there is no layer. `create_array` validates references before `allocate_id`. `create_record` and `create_array` do not require a layer. If a layer exists, the new id is pushed to `allocations`.
- DERIVED: Binding and field updates are journaled. Allocation outside a transaction is intentional and not rolled back later. There is no public `&mut GraphObject` in the harness API. `logical_state` returns clones.
- ASSUMED: none
- UNKNOWN: none about these functions
- NOT_TESTED: this review did not execute the harness
- Evidence: `research/f01/v2-harness/src/unified.rs` `capture`, `bind`, `create_array`, `create_record`
- Recommendation: preserve this split when designing the production adapter. Do not journal a create that the contract says happens outside a transaction, and do not allow an unjournaled field write.
- Acceptance criteria: adapter tests cover in-transaction update, out-of-transaction create, and rejected update with no heap change.

## Check order

For a journaled update the research code does, in order:

1. `ensure_available` — any `rollback_pending` layer returns `RollbackPending` before target validation. This matches the graph contract note that recovery state wins over invalid-target checks. `set_field` copies the field name only after that check.
2. Target and value validation (`InvalidTarget`, `MissingObject`, `WrongObjectKind`, `MissingBinding`, `MissingField`, bounds).
3. `capture` of the first before-image. Failure here means no live write.
4. Live write.

`recover_selected` validates every selected entry, applies restores on a cloned heap, and publishes the clone only after the loop succeeds. A validation error leaves `bindings` and `objects` as they were. The journal is not edited.

Production `assign` checks const-ness before `record`. Production `rollback` drops the journal pointer before walking entries, so an error during restore cannot retry from the journal. That is not the research pending protocol.

## Operations the future gate must own

In scope only if that subsystem is in the integration slice.

| Operation | Today | Gate requirement |
|---|---|---|
| Define binding | `Environment.define` | journal name, previous existence, value, const bit; reject when rollback is pending |
| Assign binding | `Environment.assign` | same, and reject const assignment with no journal entry and no write |
| Delete binding | no interpreter API; harness `unbind` | journal the previous value |
| Const flag | `env.constants` | restored by rollback; not represented in `UnifiedAuthority` yet |
| Array element | harness only | `set_array_element` |
| Record field set / remove | harness only | `set_field`, `remove_field` |
| Allocate array or record | harness only | id from the one heap allocator; track id if a transaction is open |
| GC | harness only | call only through the authority |
| C `z_define` / `z_assign` | unjournaled | in scope only if the C backend is in the slice |
| REPL submission | `begin` / `commit` / `rollback` around `interpret` | one gate, still single-level until nesting is specified |
| Script `interpret()` | no begin | state that this path is non-transactional, or begin a transaction. Do not leave it implicit |

## F-GATE-03 Re-entrancy

- Category: failure
- Severity: Medium
- OBSERVED: Unified rollback holds `RefCell` for the whole `rollback_impl` and does not invoke a callback. `RecoveryAuthority::rollback_with` does invoke a callback and returns `RollbackInProgress` if rollback re-enters. Production rollback does not take a callback.
- DERIVED: Unified code cannot host a user callback that mutates the same authority during rollback without a borrow panic. That panic is not a typed `UnifiedError`.
- ASSUMED: none
- UNKNOWN: whether an integration callback is required
- NOT_TESTED: no unified re-entrancy test
- Evidence: `unified.rs` `rollback_impl`; `lib.rs` `rollback_with` and `RollbackInProgress`
- Recommendation: if the production gate needs a hook, define it as a typed error and test it. Do not rely on `RefCell` panic as the contract.
- Acceptance criteria: either no callback exists in the integrated API, or a test shows re-entrant mutation returns a typed error and does not change state.

## F-GATE-04 Rollback pending

- Category: lifecycle
- Severity: High
- OBSERVED: `ensure_available` rejects reads and mutations, `begin`, `commit`, `create_*`, `recover_selected`, `collect_garbage`, and `contains_object` while any layer is pending. `rollback` does not use that check, so retry can run. `depth`, `object_count`, and `journal_len` stay callable.
- DERIVED: pending is enforced on the research value APIs listed above. It is not a process-wide lock.
- ASSUMED: none
- UNKNOWN: none
- NOT_TESTED: not re-run here. The test name `rollback_failure_preserves_pending_journal_and_retry_completes` exists locally and is `test-hooks` only.
- Evidence: `unified.rs` `ensure_available`, `rollback_impl`
- Recommendation: the production gate needs an equivalent pending state before it claims retry. The current Python journal cannot retry.
- Acceptance criteria: after an injected failure, define/assign/begin/commit return a pending error and the next rollback finishes at the pre-transaction state.

## What this design does not claim

- It does not close the C backend.
- It does not make `env.values` private. That would be a production change.
- It does not add crash durability.
- It does not authorize implementation.
