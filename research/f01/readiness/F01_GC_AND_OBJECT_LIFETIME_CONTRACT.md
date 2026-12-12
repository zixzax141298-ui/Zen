# F-01 GC and Object Lifetime Contract

Status: current rule stands. GC during an active transaction stays rejected. This review does not enable it.

## Decision

`collect_garbage` must fail while any transaction layer exists, and while rollback is pending. A collector that does not treat journal and allocation obligations as roots can delete an object required to roll back.

Production has no language-value garbage collector. This contract applies to the research heap and to any future port.

## F-GC-01 Unified collection rules

- Category: lifetime
- Severity: High if violated; the current code matches the decision
- OBSERVED: `collect_garbage` calls `ensure_available` first, then returns `TransactionActive` if `layers` is non-empty. Pending therefore surfaces as `RollbackPending`, not as `TransactionActive`. Roots are binding values that are `GraphValue::Object`. The walk pushes array elements and record fields and uses a `BTreeSet` so cycles terminate. If a referenced id is missing, `reachable_ids` returns `MissingObject` and `retain` does not run. Unreachable objects, including cycles not reachable from bindings, are removed. Allocation ids are not extra roots.
- DERIVED: During a transaction the collector never runs, so it cannot drop a journal-referenced object. After the last commit, unrooted objects can be collected, and the journal is already gone, so that is consistent. After a rollback, layer allocations are removed by rollback itself, not by GC.
- ASSUMED: none
- UNKNOWN: whether a missing-object error during mark can happen without an earlier invariant break
- NOT_TESTED: not re-run. Local names include `gc_preserves_reachable_cycles_and_rejects_active_transaction` and graph tests for cycles and "GC rejected while a transaction is active".
- Evidence: `unified.rs` `collect_garbage`, `reachable_ids`; `graph.rs` `collect_garbage` (same reject-if-layers rule, no pending-before-active distinction because that function only checks pending inside `ensure_available` too)
- Recommendation: keep the reject. Do not add a production `gc()` that walks `Environment` until the rules below are implemented and tested.
- Acceptance criteria: with a non-empty layer, `collect_garbage` returns `TransactionActive` and `object_count` is unchanged. With pending rollback, it returns `RollbackPending`. A rooted cycle survives. An unrooted cycle does not.

## F-GC-02 GraphAuthority has the same active-transaction ban

- Category: compatibility
- Severity: Info
- OBSERVED: `GraphAuthority::collect_garbage` returns `TransactionActive` when `layers` is non-empty, after `ensure_available`.
- DERIVED: enabling GC during transactions in only one authority would split the research contract.
- ASSUMED: none
- UNKNOWN: none
- NOT_TESTED: not re-run
- Evidence: `graph.rs` `collect_garbage`
- Recommendation: do not change `GraphAuthority` in order to experiment with in-transaction GC.
- Acceptance criteria: graph GC tests still reject an active transaction.

## F-GC-03 Why allocation ids are not GC roots, and why that is safe only while GC is banned

- Category: lifetime
- Severity: High for any future in-transaction collector
- OBSERVED: objects created inside a layer are recorded in `layer.allocations` and inserted in `objects`. Nothing requires a binding to point at them. Rollback deletes those ids only after every before-image in the layer has been restored.
- DERIVED: an in-transaction collector that used only bindings as roots would free unreferenced allocations that rollback still needs to delete, and could also free an object that a before-image still names. Restoring that before-image would then fail `validate_value` with `MissingObject` or would write a dangling id.
- ASSUMED: before-images can hold `GraphValue::Object` of an object allocated in an outer layer. Same-layer before-images should not name an object allocated in that same layer, because the first write records the previous value. That reasoning was not re-proved by execution in this review.
- UNKNOWN: whether every nested interleaving preserves the "before-image does not name a same-layer allocation" property
- NOT_TESTED: no proof search over all nestings was run here
- Evidence: `unified.rs` `rollback_impl` allocation loop; `create_array` / `create_record` allocation push
- Recommendation: do not open in-transaction GC on the strength of that reasoning.
- Acceptance criteria: see the gate below. Until it passes, `TransactionActive` remains the behavior.

## Gate before GC may run during a transaction

All of the following are required. None are implemented.

1. Roots include every object id stored in any layer's before-image, including nested parents.
2. Roots include every id in any layer's `allocations` vector, even if no binding points at it.
3. The transitive closure of those roots is kept.
4. Collection does not run while `rollback_pending` is set.
5. The collector and a mutation cannot interleave. The research type is single-threaded and `RefCell`-based. A future threaded runtime needs a real mutual exclusion story, which does not exist.
6. An independent oracle run shows: mutate, collect, rollback equals mutate, rollback with no collect, including nested commit and selective recovery.
7. A missing reference during mark fails closed and does not `retain` a partial set. The current function already fails closed when it is allowed to run. Keep that.

Until those pass, the implementation rule is: `collect_garbage` returns an error and does not remove objects.

## F-GC-04 Production lifetime is different

- Category: scope
- Severity: Info
- OBSERVED: interpreter values are ordinary Python objects. Closures keep an `Environment` alive. The REPL test `test_repl_rollback_preserves_closure_and_environment_identity` expects the same function object and the same closure environment after a failed submission, with `count == 0`. There is no mark-sweep of Zen values. The C runtime `malloc`s environments and strings and this review found no matching `free` policy in the embedded snippet that implements transactions.
- DERIVED: porting `collect_garbage` into the interpreter now would not attach to any heap the language has.
- ASSUMED: none
- UNKNOWN: C runtime leak behavior was not measured
- NOT_TESTED: not run
- Evidence: `interpreter.py` `ZenFunction`; `tests/test_cli.py` closure test; `c_runtime.py` `malloc` / `z_strdup`
- Recommendation: do not add a Zen GC in production as part of F-01 until objects exist. C memory is a separate defect track if one is opened.
- Acceptance criteria: production integration notes say "no language GC" until an object model exists.

## Alias, nesting, cycles

The research walker treats aliases as multiple bindings holding the same id. Nested objects are followed. Cycles end because of the set. Those properties are in `reachable_ids`. They are not properties of the production interpreter, which has no object graph.
