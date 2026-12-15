# ZEN Sandbox Failure Recovery

**Status:** Draft 0.1 — Recovery and reconciliation proposal

## 1. Desired state versus observed state

The durable Control Plane record describes desired execution state. The host
inventory describes observed resources. They can diverge after crashes,
partitions, retries, and partial cleanup.

The system must reconcile these views. A database state transition alone
does not prove that a VM, process, cgroup, network slot, or storage resource
was actually created or destroyed.

## 2. Delivery and idempotency

Assume dispatch is at-least-once. Node operations must tolerate duplicate
delivery and use stable execution IDs, attempt IDs, and operation IDs.
Persist intent before dispatch, preferably through a transactional outbox or
database-backed queue.

Retries must not create duplicate active workloads or duplicate usage
settlement.

## 3. Lease and fencing

A lease must bind execution, attempt, tenant, project, node, permitted
operations, expiry, sequence, and policy digest. Expiry limits authority;
fencing prevents an old owner from continuing after reassignment.

A heartbeat alone is not a lease contract. Network partition must not permit
two nodes to believe they own the same execution.

## 4. Independent state dimensions

Track execution state, resource ownership, and evidence state independently.
For example, execution may be `FAILED` while resources remain `ACTIVE` and
evidence is `PARTIAL`.

Do not release quota or report termination until the applicable resource
release conditions are satisfied.

## 5. Failure scenarios

| Failure | Required response |
|---|---|
| Control Plane crash | Recover durable state and resume idempotent dispatch |
| Database unavailable | Stop unsafe admission/state transitions; preserve node safety |
| Duplicate dispatch | Return or continue the same attempt without duplicate resources |
| Node Agent crash | Detect lease loss; reconcile host inventory |
| Host unreachable | Mark state uncertain; fence ownership and quarantine as needed |
| VMM crash | Record failure, inspect remaining host resources, clean up |
| Guest Agent hang | Use host-side control path; do not depend on guest cooperation |
| Workload ignores termination | Force-stop the execution boundary and verify |
| Network partition | Prevent dual ownership through lease fencing |
| Disk full | Fail closed; preserve enough state for recovery and cleanup |
| Snapshot corruption | Reject snapshot; do not silently boot from an unverified artifact |
| Cleanup failure | Keep cleanup pending; quarantine node/resources where necessary |
| Evidence collector failure | Mark evidence partial/unavailable; do not fabricate results |

## 6. Cleanup protocol

1. Persist `TERMINATING` intent.
2. Revoke guest and management tokens.
3. Reject new operations for the execution.
4. Stop the complete workload boundary.
5. Apply bounded graceful termination, then forced termination if required.
6. Verify the process/VM boundary is no longer active.
7. Remove network allocations, cgroups, temporary storage, and other resources.
8. Reconcile observed host inventory with durable records.
9. Mark resources `RELEASED` only after verification.
10. Preserve cleanup failures and evidence gaps for operator action.

Cleanup must be idempotent and safe to retry.

## 7. Reconciliation controller

Compare durable records with host inventory and classify at least:

- Active and correctly owned.
- Expected resource missing.
- Orphan resource with no valid durable owner.
- Partially created execution.
- Marked released but still present on host.
- Paused execution with invalid or incompatible snapshot.

Reconciliation actions must be authorized, auditable, and fenced. Ambiguous
ownership should lead to quarantine rather than unsafe adoption or deletion.

## 8. Node health and quarantine

A node should stop receiving new work when mandatory controls fail, host
inventory becomes unreliable, cleanup cannot be verified, or backend
compatibility changes unexpectedly. Re-admission requires a documented
health and capability verification process.

## 9. Warm pools and snapshots

Warm pools remain disabled until sanitization is proven for memory, filesystem,
network identity, credentials, entropy, and all tenant-specific state.
If cleanliness cannot be verified, destroy the candidate.

Snapshots remain disabled until integrity, compatibility, identity reset,
rollback, and corruption handling have explicit contracts and tests.

## 10. Usage and evidence under failure

Use stable event IDs and idempotent ledger processing. Preserve partial
measurements and distinguish reserved capacity from actual consumption.
Never settle duplicate usage because of a retry. Record evidence gaps when
the host or collector becomes unavailable.

## 11. Recovery acceptance tests

Test crashes at every lifecycle boundary, duplicate dispatch, stale leases,
network partitions, VMM and guest-agent failure, disk exhaustion, cleanup
retries, orphan detection, and evidence/usage collector outages. Verify that
no failure path silently weakens isolation or falsely reports resources
released.

## 12. Open decisions

Finalize lease duration, fencing authority, node quarantine thresholds,
reconciliation cadence, operator workflows, retention, and settlement rules
after failure-injection testing.
