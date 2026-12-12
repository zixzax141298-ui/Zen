# F-01 Recovery Authority v2 — Acceptance Contract

## 1. Purpose, scope, and status

This crate is an executable research harness for evaluating state
recovery semantics. It is not a production runtime implementation.

The harness contains three reference models:

1. `RecoveryAuthority`: an integer-valued transaction and recovery model.
2. `GraphAuthority`: an object-graph model with Arrays, Records, roots,
   references, and reachability-based reclamation.
3. `UnifiedAuthority`: one transaction lifecycle and one before-image
   journal over bindings and the object graph. It does not wrap the other
   two authorities.

`RecoveryAuthority` and `GraphAuthority` remain separate. Passing tests in
one of those models does not establish that the other has identical APIs,
invariants, or semantics. `UnifiedAuthority` is specified in section 11.

Production integration: **NOT ACTIVATED**.

All evidence in this contract applies only to the tested harness source
revision and its stated test environment. It does not establish enforcement
inside the ZEN interpreter, compiler, or runtime.

## 2. Shared design principles

1. Mutation targets use logical identities, not raw memory addresses.
2. Mutations pass through the corresponding authority API.
3. A transaction layer records the first before-image for each target.
4. Nested commit preserves the parent's earlier before-image.
5. A failed rollback retains unfinished snapshots.
6. A completed snapshot is removed and is not replayed as unfinished work.
7. Pending recovery blocks ordinary state access until recovery completes.
8. The current models are in-memory and single-threaded.
9. Policy, API shape, and passing tests do not independently prove runtime
   enforcement.

These principles describe the harness models only.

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
- Transaction identifiers are in-memory identifiers.

### 3.2 Rollback failure and callback behavior

- Rollback marks the active layer as pending.
- Ordinary reads, writes, transaction creation, and commit are blocked
  while recovery is pending.
- A completed restoration removes its snapshot.
- A callback error leaves unfinished snapshots available for retry.
- Reentrant rollback while a rollback callback is executing is rejected
  with `RollbackInProgress`.
- If a callback panics and unwinding reaches the caller, the running guard
  is cleared during unwinding. The pending transaction remains protected
  and can be retried after the panic is caught by the caller.
- `rollback_with` is a public callback-based failure-injection surface in
  this prototype. Acceptance tests use it, but it is not a production
  recovery policy and is not restricted to test builds.

### 3.3 Explicit limitations

- Values are integers only.
- `ArrayElement` and `ObjectField` target variants are identity-bearing
  labels in this model; this model has no object heap.
- Selective recovery exists in this model only.
- No persistent journal, process-crash recovery, power-loss recovery,
  or cross-process authority handoff is implemented.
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
- `rollback_with_failure_after` and `GraphError::InjectedFailure` are
  available only with the opt-in `test-hooks` Cargo feature. They are absent
  from normal builds and are not part of the default public API.
- Integration tests that exercise deterministic rollback failure are gated
  by `test-hooks`; run the full acceptance suite with
  `cargo test --manifest-path research/f01/v2-harness/Cargo.toml --features test-hooks`.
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
- Graph rollback has no public callback equivalent to
  `RecoveryAuthority::rollback_with`.
- The graph model and integer model are not integrated with each other.
  `UnifiedAuthority` is a separate third model; see section 11.
- The model uses `Rc<RefCell<...>>` and is single-threaded.
- No persistent object store, process-crash recovery, power-loss recovery,
  or durable recovery authority is implemented.

## 5. Recovery guarantees and panic-safety evidence

### 5.1 Recovery levels

The word recovery is not a single universal guarantee. This contract
distinguishes the following levels:

| Level | Meaning | Current evidence |
|---|---|---|
| Normal rollback | Restore state to the transaction before-image | Tested |
| Controlled failure retry | Resume after deterministic rollback failure | Tested |
| Panic retry | Retry after selected injected panic and unwinding | Tested at six selected points |
| Process-crash recovery | Restore state after process termination and restart | Not implemented or tested |
| Power-loss recovery | Restore durable state after power loss | Not implemented or tested |

### 5.2 GraphAuthority panic injection

The current test suite injects panic at these six selected points:

Rollback:
1. After the active layer is marked pending.
2. After a snapshot has been restored but before its journal entry
   is removed.
3. After an allocated object is removed but before its allocation
   journal entry is consumed.

Commit:
4. After snapshot merge into a staged candidate.
5. After allocation merge into a staged candidate.
6. After the staged parent is installed but before the child layer
   is removed.

The tests use `catch_unwind` and verify retry behavior for these scenarios.

Observed properties include:

- Pending rollback remains protected after the first injected panic.
- Reapplying the same before-image can be retried in the tested case.
- Object removal can be retried while its allocation journal entry remains.
- A panic before staged parent installation does not expose a partially
  merged live parent in the tested cases.
- A retry after parent installation does not duplicate child allocations
  in the tested case.

These are selected in-process unwinding tests. They do not establish
complete panic safety for every instruction, every possible panic source,
or every state transition.

### 5.3 Panic and allocation boundaries

Rust's panic strategy matters to the interpretation of these tests:

- `panic=unwind` permits stack unwinding for supported Rust panics.
- `panic=abort` terminates the process without recoverable unwinding.
- `catch_unwind` does not catch aborting panics and is not a general
  exception-handling mechanism.
- The Rust GlobalAlloc contract prohibits allocator implementations
  from unwinding. Allocation failure behavior must not be assumed to
  behave like an ordinary recoverable panic.

Consequently, the six injected panic tests do not prove recovery from
OOM, abort, process termination, foreign exceptions, hardware failure,
or arbitrary memory corruption.

## 6. Verified acceptance coverage

### 6.1 Contract suite

The contract suite contains 15 tests covering:

- First-write snapshot deduplication.
- Original-value restoration and new-binding removal.
- Nested commit and child savepoint rollback.
- Selective target recovery.
- Retry after deterministic rollback failure.
- Retry after callback panic.
- Reentrant rollback rejection.
- Pending-state access restrictions.
- Failure injection at every position in a three-target rollback.
- Transaction authority survival after transaction handle drop.

### 6.2 Object graph suite

The object graph suite contains 22 tests covering:

- Shared object identity through aliases.
- Nested Arrays and Record field mutation.
- Binding replacement identity restoration.
- Nested transaction commit and outer rollback.
- Missing references and wrong object kinds.
- Cyclic object retention and reclamation.
- Multiple external roots.
- Garbage-collection restrictions during transactions.
- Transactional object allocation and child allocation transfer.
- Allocation deletion after successful state restoration.
- Preservation of committed unrooted allocations until later GC.
- Monotonic object IDs after rollback deletion.
- Pending-state access restrictions and fail-closed error precedence.
- Allocation retention while rollback is incomplete.
- Retry after failure at every position in a three-target rollback.

### 6.3 Internal unit suite

The internal unit suite in `src/graph.rs` contains 30 tests:

- 5 allocation-merge invariant tests:
  sorted ordering, empty inputs, append, partial overlap, and
  retry idempotence.
- 3 selected GraphAuthority commit-panic tests:
  panic during snapshot merge, panic during allocation merge,
  and retry after parent installation.
- 9 interrupted-commit state and interleaving tests:
  reads and child mutation, child rollback, nested transaction
  creation and commit, GC rejection, and interleavings with
  subsequent transactions and retries.
- 3 selected GraphAuthority rollback-panic tests:
  panic after pending state is set, after snapshot restoration,
  and after object removal.
- 2 bounded state-machine oracle tests:
  6,561 short sequences over the integer-target model and
  50,625 short operation sequences over the graph model.
- 8 allocation, garbage-collection, and dynamic-identity oracle
  tests, including allocation rollback, nested allocation transfer,
  invalid-reference handling, cycle collection, object-ID monotonicity,
  interrupted-commit allocation interleaving, and deterministic
  dynamic object-identity traces.

The dynamic identity exploration executes 64 deterministic seeds
with 128 operations per seed (8,192 operations total), comparing
the implementation with the snapshot oracle after each operation.
These seeded traces are not exhaustive exploration of all possible
states or interleavings. The snapshot oracle is a separate test model,
not an independent production implementation.

### 6.4 Assessment suite

The assessment suite contains 12 tests covering:

- Recovery first-write behavior and high write counts.
- High target cardinality.
- Deep nested commit and preservation of outer before-images.
- Selective recovery followed by full rollback.
- Retry across deterministic failure positions.
- Graph nested allocation transfer and outer rollback.
- Large Array mutation and rollback.
- Reachability chains and collection.
- Retry after graph rollback failure.
- Recovery and graph timing assessments.
- Commit merge baseline-versus-staged benchmark.

### 6.5 Cross-authority identity suite

The cross-authority integration suite contains 2 tests:

- Object IDs are unique across independently created GraphAuthority instances.
- Foreign object references are rejected without partial mutation.

These tests cover the tested in-process authority boundary. They do not
establish cross-process identity, serialization safety, or capability
security against arbitrary forged identifiers.

### 6.6 Graph interleaving suite

The graph interleaving integration suite contains 6 deterministic tests:

- Aliases preserve object identity across unbind and rollback.
- Nested commit preserves outer alias and field before-images.
- Reachable cycles survive garbage collection; unreachable cycles are reclaimed.
- Array, record, and reference mutations roll back consistently.
- Independent authorities can interleave transactions without object-ID collision.
- Garbage collection is rejected while a transaction is active.

These tests cover the listed interleavings and scenarios. They do not
establish exhaustive interleaving coverage or concurrent thread safety.

### 6.7 Standalone graph state-machine suite

The standalone graph state-machine integration suite contains 1 test:

- Bounded graph operation sequences are compared against the snapshot
  oracle.

This suite complements the internal graph state-machine tests. Its passing
result does not prove exhaustive state-space exploration.

### 6.8 Latest verified test results

Termux test output for the local worktree:

- Branch: `research/f01-architecture-a-z`
- Base HEAD: `2cb476eb0321f93fea7e27e9b7760ef7524503f6`
- The tested worktree contained uncommitted research changes.
- The tested source tree therefore includes changes not represented by
  the base HEAD alone.
- No commit or push is implied by these test results.

| Test suite | Debug | Release |
|---|---:|---:|
| Internal unit tests | 30 passed | 30 passed |
| Contract | 15 passed | 15 passed |
| Cross-authority identity | 2 passed | 2 passed |
| Graph interleaving | 6 passed | 6 passed |
| Standalone graph state machine | 1 passed | 1 passed |
| Object graph | 22 passed | 22 passed |
| V2 assessment | 12 passed | 12 passed |
| **Total (default)** | **83 passed** | **83 passed** |
| **Total (`test-hooks`)** | **88 passed** | **88 passed** |

The default build runs 83 tests in Debug and 83 in Release. The opt-in `test-hooks` acceptance build runs all 88 tests in each profile: 176 full acceptance executions. Across both configurations and both profiles, the matrix contains 342 test executions.

No failed or ignored tests were reported.

Additional checks:

- `cargo fmt --manifest-path research/f01/v2-harness/Cargo.toml -- --check`:
  passed.
- `git diff --check`: passed.

Source fingerprint recorded when this contract was updated:

`d54637ad51f85165dd143047d2d5084fb9d6e37f1f8406e83fd71d64d847e654`

The fingerprint covers the harness Cargo.toml and all Rust source
files under src/ and tests/. Its canonical calculation is SHA-256 over
the files sorted by relative POSIX path. For each file, the byte sequence
is: relative path, NUL byte, file contents, NUL byte. The fingerprint
identifies this source set at documentation-update time; it is not a
substitute for a test-run artifact captured at execution time.

These results are evidence for the tested worktree and cases only. They
are not proof of production correctness, exhaustive state-space coverage,
cross-process recovery, or runtime enforcement.

## 7. Commit merge benchmark evidence

### 7.1 Method

The assessment compares two implementations:

- Baseline: consumes owned parent and child layers and moves child entries
  into the parent.
- Staged: borrows the original layers, clones the child and parent inside
  the timed region, merges into a candidate, and returns the candidate.

The benchmark fixture construction is outside the timed region.
Snapshot cases use 50% key overlap. Allocation cases use disjoint,
monotonically increasing IDs. Each case uses seven samples and reports
median, minimum, and maximum elapsed microseconds. Inputs and complete
merge results pass through `black_box` inside the timed region; result
destruction occurs after the elapsed time is captured.

The benchmark is a local harness measurement on the Termux environment.
It is not a cross-language comparison, a portable hardware result,
or a production workload measurement.

The two strategies have different ownership and safety semantics.
The result must be interpreted as a move-based baseline versus
clone-before-install staging, not as a perfectly equivalent comparison
of two implementations with identical guarantees.

### 7.2 Snapshot merge results

Median elapsed time in microseconds:

| Count | Debug baseline | Debug staged | Release baseline | Release staged |
|---:|---:|---:|---:|---:|
| 100 | 142 | 236 | 54 | 133 |
| 1,000 | 1,900 | 2,716 | 318 | 579 |
| 10,000 | 23,753 | 33,007 | 3,335 | 7,731 |
| 50,000 | 145,028 | 189,819 | 20,745 | 45,183 |

Derived staged-over-baseline median time:

| Count | Debug overhead | Release overhead |
|---:|---:|---:|
| 100 | +66.2% | +146.3% |
| 1,000 | +42.9% | +82.1% |
| 10,000 | +39.0% | +131.8% |
| 50,000 | +30.9% | +117.8% |

The staged strategy is slower in all measured snapshot cases.
This is consistent with the additional cloning and candidate construction.
The measurements do not establish that staged commit is the wrong design:
the staged strategy is intended to protect live parent state during
a potentially interrupted merge.

### 7.3 Allocation merge results

Median elapsed time in microseconds:

| Count per layer | Debug baseline | Debug staged | Release baseline | Release staged |
|---:|---:|---:|---:|---:|
| 100 | 0 | 0 | 0 | 0 |
| 500 | 0 | 1 | 0 | 0 |
| 1,000 | 1 | 2 | 0 | 1 |
| 2,000 | 1 | 3 | 1 | 3 |

These durations are too small for reliable conclusions with the current
measurement approach. Microsecond conversion truncates sub-microsecond
durations, and the observed range is affected by timer resolution and noise.

### 7.4 Benchmark limitations and next measurement requirements

The current benchmark has these limitations:

1. Seven samples are insufficient for strong performance conclusions.
2. There is no explicit, separately reported warm-up phase.
3. Allocation merge durations are near the measurement resolution.
4. Baseline and staged implementations have different ownership semantics.
5. No process RSS or peak resident memory measurement is included.
6. No controlled cross-language comparison is included.
7. The measurements represent one local Termux environment.
8. Allocator instrumentation must be interpreted under compiler
   optimization rules; source-level allocation expressions do not
   guarantee corresponding allocator calls.

Further performance assessment should consider:

- Explicit warm-up.
- Batched iterations for very short operations.
- More samples and distribution reporting.
- Equivalent semantic workloads and clearly stated ownership behavior.
- Separate allocator counters and process RSS measurements.
- Reclamation latency and memory retained after commit and rollback.
- Debug and optimized builds reported separately.

For snapshot merge, the move-based baseline has lower median elapsed
time in all measured Debug and Release cases. The staged strategy incurs
additional cost, consistent with cloning and candidate construction.

This result establishes a performance advantage for the baseline under
the measured snapshot workloads only. It does not establish an overall
architectural winner because the strategies have different ownership
semantics and safety guarantees.

For allocation merge, the measurements remain too close to the timer's
resolution to establish a reliable performance advantage.

No overall architectural winner is established by this benchmark.

## 8. Unproven requirements and next gates

The following remain open research requirements:

1. Unify or formally relate the integer and graph recovery semantics.
   The research harness now contains `UnifiedAuthority` (section 11).
   That does not integrate F-01 into the ZEN interpreter or runtime.
2. Decide whether selective recovery must also apply to object graphs.
3. Expand transactional allocation tests to deeper nested transaction
   trees and additional failure boundaries.
4. Define recovery authority ownership, abandonment, and handoff.
5. Expand panic injection beyond the six selected points and examine
   additional interruption boundaries.
6. Test broader object graphs, including replacement, aliasing, nested
   mutation, and reclamation interactions.
7. Compare independent candidate architectures under the same contract.
8. Improve throughput, allocation, peak-memory, and reclamation
   measurements.
9. Separate allocator instrumentation from process RSS measurements.
10. Establish persistent journal and process-crash recovery semantics
    if durable recovery becomes a requirement.
11. Establish concurrency semantics if multi-threaded recovery becomes
    a requirement.
12. Establish runtime integration and enforcement evidence independently.

These requirements are not implicitly completed by the current passing
tests or benchmark results.

## 9. Production boundary

This harness is research infrastructure only.

It does not activate F-01 in the ZEN interpreter, compiler, or runtime.

Production adoption requires, at minimum:

- A reviewed and justified architecture.
- Explicit mutation-gate integration.
- Runtime-level identity and lifecycle guarantees.
- Defined ownership, abandonment, and recovery authority behavior.
- Complete acceptance and adversarial testing for the chosen scope.
- Resource, memory, and performance measurements.
- Independent technical review.
- Explicit approval for production integration.

A policy, prototype, passing test, or local benchmark is not by itself
evidence of production enforcement.

## 10. Technical references

The following primary technical references inform the limitations
and measurement methodology in this contract. They do not prove
the correctness of this harness.

- Rust Reference — Panic and unwinding:
  https://doc.rust-lang.org/reference/panic.html
- Rust standard library — `catch_unwind`:
  https://doc.rust-lang.org/std/panic/fn.catch_unwind.html
- Rustonomicon — Exception Safety:
  https://doc.rust-lang.org/nomicon/exception-safety.html
- Rust standard library — `Rc`:
  https://doc.rust-lang.org/std/rc/index.html
- Rust standard library — `GlobalAlloc`:
  https://doc.rust-lang.org/std/alloc/trait.GlobalAlloc.html
- Criterion 0.8.2 — Benchmark phases:
  https://docs.rs/criterion/latest/criterion/struct.Criterion.html
- SQLite — Atomic Commit:
  https://www.sqlite.org/atomiccommit.html

References checked for this revision: 2026-12-11.

## 11. UnifiedAuthority

`UnifiedAuthority` is a research model in `src/unified.rs`. It is not a
facade over `RecoveryAuthority` and `GraphAuthority`. Those two models are
unchanged.

### 11.1 Authority

- Bindings, arrays, records, and allocations share one layer stack.
- One before-image journal records the first value of each mutated target
  in the current layer.
- Repeated writes do not replace that before-image.
- Child commit merges child before-images only when the parent does not
  already have that target. Parent earliest images win.
- Child commit transfers allocation ownership to the parent.
- The merge is staged: the live parent layer is replaced only after the
  candidate parent is complete.
- A top-level commit discards the layer and keeps objects.
- Rollback restores journal entries in reverse target order, then deletes
  objects allocated by that layer.
- Object IDs come from a `UnifiedAuthority` counter. They are monotonic
  across unified instances and are not reused after rollback. This counter
  is not the `GraphAuthority` counter.
- Dropping `TransactionHandle` does not commit or roll back.
- `depth`, `object_count`, and `journal_len` stay available during pending
  rollback. Value reads and mutations do not.

### 11.2 Selective recovery

- `recover_selected` restores only current-layer targets that are present
  in the journal.
- Unknown targets are ignored. Repeated targets count once.
- Absent bindings and absent record fields are represented by an empty
  before-image and are removed on restore.
- Removed record fields are restored from their before-image.
- Objects allocated in the transaction stay allocated. Full rollback still
  deletes them.
- Journal entries are not consumed. A later full rollback can still restore
  the transaction-start state, including after further writes.
- This differs from `RecoveryAuthority::recover_selected`, which consumes
  snapshots.
- Every selected restore is validated before the live binding map and heap
  are replaced. A validation error leaves both unchanged.
- `remove_field` journals a field removal. Removing an absent field is
  `MissingField` and does not write the journal.

### 11.3 Failure and retry

- With the `test-hooks` feature, `rollback_with_failure_after` returns
  `InjectedFailure` after the requested number of successful restores.
- Restored entries are removed. Unrestored entries stay.
- The layer stays pending, so ordinary reads, writes, begin, commit,
  allocation, selective recovery, and garbage collection are rejected.
- Allocations are deleted only after the journal is empty.
- A later `rollback` restores the remaining entries and then deletes
  layer allocations.
- This is in-process failure injection. It is not process-crash or
  power-loss recovery.
- Unified rollback has no public callback and no panic-injection matrix.

### 11.4 Garbage collection

- Collection is rejected while a transaction is active
  (`TransactionActive`) and while rollback is pending
  (`RollbackPending`).
- Roots are bindings that hold object references.
- Unreachable cycles are collected. Reachable cycles are kept.
- Objects still owned by an open transaction are not collected, because
  collection cannot run during that transaction.

### 11.5 Independent snapshot oracle

`tests/unified_snapshot_oracle.rs` contains a separate oracle.

- It does not read `UnifiedAuthority` journal fields.
- It does not call `GraphAuthority` rollback.
- `begin` stores a full logical snapshot.
- Full rollback replaces live state with that snapshot. Objects allocated
  after the snapshot disappear.
- Selective recovery copies one target from the layer snapshot, or from
  the initial image of an object created inside the layer. It does not
  drop that snapshot.
- Nested commit keeps the parent snapshot and unions touched targets.
  Creation images move to the parent only when the parent does not already
  have that object.
- Comparison remaps authority object IDs onto oracle IDs. Numeric IDs are
  not required to match.
- The failure/retry test compares the state after retry with one oracle
  rollback. The oracle does not model the interrupted rollback itself.

### 11.6 Limitations

- In memory and single threaded.
- No persistent journal, process-crash recovery, or power-loss recovery.
- No multithreaded or distributed transactions.
- Garbage collection during an active transaction is rejected rather than
  defined as a snapshot-safe collector.
- Production ZEN Core integration is not activated.
