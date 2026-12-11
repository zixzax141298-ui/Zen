# F-01 Recovery Authority v2 — Acceptance Contract

## 1. Purpose and status

This crate is an executable research harness for evaluating state recovery
semantics. It is not a production runtime implementation.

The harness currently contains two separate reference models:

1. `RecoveryAuthority`: an integer-valued transaction and recovery model.
2. `GraphAuthority`: an object-graph model with Arrays, Records, roots,
   references, and reachability-based reclamation.

These models are not unified. Passing tests in one model does not establish
that the other model has the same API or semantics.

Production integration: **NOT ACTIVATED**.

## 2. Shared design principles

1. Mutation targets use logical identities, not raw memory addresses.
2. Mutations must pass through the corresponding authority API.
3. A transaction layer records the first before-image for each target.
4. Nested commit preserves the parent's earlier before-image.
5. A failed rollback retains unfinished snapshots.
6. A completed snapshot is removed and must not be replayed.
7. Pending recovery blocks ordinary state access until recovery completes.
8. The models are in-memory and single-threaded.

These principles describe the current harness models. They do not prove
enforcement in the ZEN runtime.

## 3. RecoveryAuthority model

### 3.1 State and transaction semantics

- State values are `i64`.
- A transaction layer stores the first before-image for each
  `MutationTarget`.
- Repeated writes to the same target in one layer do not replace its
  original before-image.
- Child commit merges a child's before-images into its parent only when
  the parent does not already contain that target.
- Child rollback restores the child savepoint.
- Dropping a `TransactionHandle` does not destroy the authority's journal.
- `recover_selected` restores only the requested targets and consumes
  their snapshots. A later write can capture a new before-image.

### 3.2 Rollback failure behavior

- Rollback marks the active layer as pending.
- Ordinary reads, writes, transaction creation, and commit are blocked
  while recovery is pending.
- A completed restoration removes its snapshot.
- A callback error leaves unfinished snapshots available for retry.
- Reentrant rollback while a rollback callback is executing is rejected
  with `RollbackInProgress`.
- If a callback panics, the running guard is cleared during unwinding.
  The pending transaction remains protected and can be retried after
  the panic is caught by the caller.
- `rollback_with` is a deterministic test and failure-injection surface;
  it is not a production recovery policy.

### 3.3 Explicit limitations

- Values are integers only.
- `ArrayElement` and `ObjectField` target variants are identity-bearing
  labels in this model; this model has no object heap.
- Selective recovery exists in this model only.
- Transaction IDs are in-memory identifiers.
- No persistent journal, process-crash recovery, or cross-process
  authority handoff is implemented.
- The model uses `Rc<RefCell<...>>` and is single-threaded.

## 4. GraphAuthority model

### 4.1 Object model

- `GraphValue` supports integer values and object references.
- `GraphObject` supports Arrays and Records.
- Arrays contain ordered `GraphValue` elements.
- Records contain named fields.
- Bindings act as external roots.
- Multiple roots may refer to the same object.
- Object references may form nested structures and cycles.
- Object IDs are logical IDs; they are not raw memory addresses.
- Garbage collection marks objects reachable from roots and removes
  unreachable objects, including unreachable cycles.

### 4.2 Mutation and transaction semantics

- Binding, Array element, and Record field mutations are journaled.
- The first before-image for each target in a layer is retained.
- Child commit merges before-images into the parent without replacing
  an earlier parent snapshot.
- Rollback restores snapshots in reverse target ordering.
- A snapshot is removed only after its restoration succeeds.
- A failed rollback leaves the layer pending.
- Ordinary graph reads and mutations, object creation, commit, and
  garbage collection are blocked while recovery is pending.
- Recovery availability is checked before binding-target validation.
  `set_field` accepts `&str`, avoiding caller-defined string conversion
  before the recovery gate.
- `depth` and `object_count` are metadata queries. They do not expose
  graph values; `object_count` can verify that provisional allocations
  remain present while rollback is pending.
- `rollback_with_failure_after` is a deterministic failure-injection
  surface for acceptance testing.
- Objects allocated inside a transaction are recorded by that layer.
  Child commit transfers allocation ownership to the parent layer.
  Child rollback removes only child allocations after restoring that
  child's before-images.
- Outermost rollback restores all before-images before deleting objects
  allocated by that transaction.
- Top-level commit preserves allocated objects. Unreachable committed
  objects are reclaimed only by a later garbage-collection pass.
- Object IDs are monotonic and are not reused after rollback deletion.

### 4.3 Explicit limitations

- `GraphAuthority` does not expose selective recovery.
- Allocation tracking is transaction-local and in-memory. It is not a
  persistent allocation journal and does not provide crash recovery.
- Graph rollback currently has no public callback equivalent to
  `RecoveryAuthority::rollback_with`.
- Panic injection during graph restoration has not been demonstrated.
- The graph model and integer model are not integrated.
- The model uses `Rc<RefCell<...>>` and is single-threaded.
- No persistent object store, process-crash recovery, or durable
  recovery authority is implemented.

## 5. Verified acceptance coverage

The v2 harness currently has:

### RecoveryAuthority

- First-write snapshot deduplication.
- Original-value restoration.
- New-binding removal.
- Nested commit and child savepoint rollback.
- Selective target recovery.
- Retry after deterministic rollback failure.
- Retry after callback panic.
- Reentrant rollback rejection.
- Pending-state access restrictions.
- Failure injection at every position in a three-target rollback.

### GraphAuthority

- Shared object identity through aliases.
- Nested Arrays and Record field mutation.
- Binding replacement identity restoration.
- Nested transaction commit and outer rollback.
- Missing references and wrong object kinds.
- Cyclic object retention and reclamation.
- Multiple external roots.
- Garbage-collection restrictions during transactions.
- Transactional object allocation, child allocation transfer, and
  allocation deletion after successful state restoration.
- Preservation of committed unrooted allocations until later GC.
- Monotonic object IDs after rollback deletion.
- Pending-state access restrictions and fail-closed error precedence.
- Allocation retention while rollback is incomplete.
- Retry after failure at every position in a three-target rollback.

The latest reported Termux results for this harness are:

| Test mode | RecoveryAuthority | GraphAuthority | Total |
|---|---:|---:|---:|
| Debug | 15 passed | 22 passed | 37 passed |
| Release | 15 passed | 22 passed | 37 passed |

These results are evidence for the tested source revision and cases only.
They are not proof of production correctness, complete semantic coverage,
or runtime enforcement.

## 6. Unproven requirements and next gates

The following remain open research requirements:

1. Unify or formally relate the integer and graph recovery semantics.
2. Define whether selective recovery must also apply to object graphs.
3. Expand transactional allocation tests to deeper nested transaction
   trees and additional failure boundaries.
4. Define recovery authority ownership, abandonment, and handoff.
5. Test graph restoration under panic and other unexpected interruption.
6. Test broader object graphs, including replacement, aliasing, nested
   mutation, and reclamation interactions.
7. Compare independent candidate architectures under the same contract.
8. Measure throughput, allocation behavior, peak memory, and reclamation.
9. Separate allocator metrics from process RSS measurements.
10. Establish runtime integration and enforcement evidence independently.

No candidate architecture or performance winner is established by this
harness.

## 7. Production boundary

This harness is research infrastructure only.

It does not activate F-01 in the ZEN interpreter, compiler, or runtime.
Production adoption requires, at minimum:

- a reviewed unified architecture;
- explicit mutation-gate integration;
- runtime-level identity and lifecycle guarantees;
- complete acceptance and adversarial testing;
- resource and performance measurements;
- independent review;
- explicit approval for production integration.

A policy, prototype, or passing test is not by itself evidence of
production enforcement.
