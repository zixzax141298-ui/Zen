# F-01 Object Identity Contract

Status: design contract. No allocator change is authorized in production or in `GraphAuthority`.

## Decision

Objects that can reference each other in one ZEN object graph must be allocated by one authority for that graph.

Unrelated ids must not be forced into that counter. Today those unrelated ids include AST nodes, source fingerprints, sandbox handles, and C `fn_id` values.

## F-ID-01 Two research counters, zero production heap ids

- Category: identity
- Severity: Blocker for a shared heap; not a production defect today
- OBSERVED:
  - `unified.rs` has `static NEXT_OBJECT_ID: AtomicU64` and `allocate_id`.
  - `graph.rs` has a different `static NEXT_OBJECT_ID`.
  - Both are `u64`. Both start at 0 and publish `previous + 1`, so the first id is 1.
  - Overflow of `checked_add` returns `IdExhausted` (unified) or `ObjectIdExhausted` (graph). There is no wrap.
  - Rollback deletes objects and does not decrease the counter.
  - The interpreter has no object id. `ZenFunction` identity is Python object identity. The C runtime uses `fn_id: int` as a dispatch index, not a heap id.
  - `MutationTarget::Binding` carries a caller-chosen `storage_id: u64` plus a name. The authority does not allocate `storage_id`.
- DERIVED: Unified instances share one counter and do not reuse ids. Graph instances share a different counter. The same numeric value can exist in both. A `GraphValue::Object(n)` passed across authorities is not a capability check; unified `validate_value` only asks whether `n` is present in that authority's map.
- ASSUMED: the language will have at most one mutable object graph per runtime instance
- UNKNOWN: whether multiple isolated heaps inside one process are a product requirement
- NOT_TESTED: this review did not run cross-authority tests. `tests/cross_authority_identity.rs` exists for `GraphAuthority` at HEAD. No committed test compares Graph ids with Unified ids, because Unified is uncommitted.
- Evidence: `unified.rs` `allocate_id`; `graph.rs` lines 7–10 and `allocate_id`; `graph.rs` `GraphValue`; `c_runtime.py` `ZValue.fn_id`
- Recommendation:
  - Owner of heap ids for a future runtime graph: the single integrated authority, not `GraphAuthority` and not a free `AtomicU64` in the interpreter.
  - Callers obtain ids only from `create_array` and `create_record` (or their future equivalents). No public counter bump.
  - Leave `GraphAuthority`'s static counter unchanged until that type is retired.
  - Do not put AST, sandbox, or native function slots on the heap counter.
  - Represent the id as a newtype owned by the authority module so a raw `u64` from another subsystem is a type error at the API boundary.
  - `storage_id` stays a binding-table namespace, allocated when a store is created, from a different counter.
- Acceptance criteria:
  - one allocator test shows two creates in one authority get distinct ids
  - rollback then create does not return a rolled-back id
  - exhaustion returns the typed error and does not allocate
  - an id from a different newtype does not compile into `GraphValue::Object`
  - `GraphAuthority` tests still pass without linking the two atomics

## Who may share a space

| Entity | Shares the heap id space? | Reason |
|---|---|---|
| Array and record objects in one authority | Yes | They are stored in one `objects` map and may point at each other |
| Bindings | No | Key is `(storage_id, name)`, value may *contain* an object id |
| Objects in another `UnifiedAuthority` | No, unless a future isolation design says one process-wide heap | Current unified counter is already process-wide across unified instances, which is stronger than per-instance and is a research choice |
| `GraphAuthority` objects | No | Separate static. Required for compatibility until retirement |
| `ZenFunction` / closure env | No | Python identity. Not in `GraphValue` |
| C `fn_id` | No | Code dispatch index |
| AST / fingerprint / sandbox | No | Not language heap |

## F-ID-02 Process-wide unified counter is stronger than per-graph

- Category: identity
- Severity: Medium
- OBSERVED: one `AtomicU64` serves every `UnifiedAuthority` in the process. `GraphAuthority` documents the same pattern for its own static.
- DERIVED: two unified heaps cannot collide with each other. They can collide numerically with graph heaps. Tests that run in parallel still see monotonic ids, not stable small ids. The oracle comparison remaps ids for that reason (`tests/unified_snapshot_oracle.rs` `to_oracle`).
- ASSUMED: process-wide uniqueness inside one authority type is acceptable for research
- UNKNOWN: whether production wants one heap per `Interpreter` instead of one per process
- NOT_TESTED: not re-run here
- Evidence: both `static NEXT_OBJECT_ID` definitions; oracle `Pair.to_oracle`
- Recommendation: production ownership should be one allocator per runtime instance, not a process global, unless a later review shows a need for cross-interpreter identity. Do not implement that move now. Do not "fix" it by sharing the graph static.
- Acceptance criteria: the integration design names the owner (`Interpreter` instance or process) before any allocator patch.

## F-ID-03 Rollback must not recycle ids

- Category: lifetime
- Severity: Info for the harness; required invariant for integration
- OBSERVED: `allocate_id` only increments. `rollback_impl` `objects.remove`s allocation ids after before-images are restored. The atomic is untouched.
- DERIVED: a rolled-back id stays unused. That matches the local contract text.
- ASSUMED: none
- UNKNOWN: none in this function
- NOT_TESTED: not re-run. Local test names `allocation_ownership_transfers_and_ids_are_not_reused` and `deleted_object_id_is_not_reused_after_rollback` (graph) exist.
- Evidence: `unified.rs` `allocate_id`, `rollback_impl`
- Recommendation: keep the counter monotonic in any future port. Add the assertion on the adapter, not by editing `GraphAuthority`.
- Acceptance criteria: after rollback, `create_*` returns an id that was not deleted by that rollback.

## Overflow

`checked_add` failure is `UnifiedError::IdExhausted`. The live heap is unchanged because the id is requested before `objects.insert` in `create_array` / `create_record`, and a failed `allocate_id` returns before insert. `create_array` also validates references first, so a bad reference does not consume an id.

Layer ids use `next_layer_id` per authority, also `checked_add`, also `IdExhausted`. They are not object ids.

## Compatibility

Do not merge the two atomics. Do not reset either counter. Do not reuse ids after rollback. Do not treat `storage_id` as an object id.
