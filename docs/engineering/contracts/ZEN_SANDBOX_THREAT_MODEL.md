# ZEN Sandbox Threat Model

**Status:** Draft 0.2.1 — Design review baseline
**Contract set version:** 0.2.1-draft

This document belongs to the same contract set as Architecture, Execution
Contract, Failure Recovery, and Evidence Contract. Normative changes
increment the contract-set version.

## 1. Security objectives

Protect the host and other tenants from untrusted workloads; protect source,
output, credentials, templates, snapshots, and execution records; enforce
resource and network policy; prevent unauthorized management operations; and
make failures visible rather than silently weakening controls.

## 2. Assets

- Host kernel, VMM, Node Agent, Supervisor, and management interfaces.
- Tenant, project, API-key, and authorization records.
- Workload source, input, output, and temporary files.
- Runtime images, templates, dependencies, and snapshot artifacts.
- CPU, memory, process, storage, and network capacity.
- Job state, quota reservations, usage ledger, and evidence records.
- Signing keys, service credentials, and internal service identities.

## 3. Trust boundaries

- **TB1 — External to Edge:** SDKs, developers, and AI agents are untrusted.
- **TB2 — Edge to Control Plane:** authenticated requests still require
  authorization, validation, quotas, and bounded parsing.
- **TB3 — Control Plane to Node:** dispatch must be authenticated,
  tenant-bound, versioned, idempotent, and lease-bound.
- **TB4 — Host Management to Backend:** privileged host operations must use
  narrow interfaces and validated configuration.
- **TB5 — Backend to Guest:** guest code and guest services are untrusted
  relative to the host.
- **TB6 — Tenant Data to Storage/Evidence:** access, retention, integrity,
  and tenant scoping must be enforced independently.

Sharing a host or network does not establish mutual trust.

## 4. Threat actors

Malicious tenants or workload code; compromised SDKs or API credentials;
malicious or compromised dependencies and runtime images; attackers seeking
guest escape or cross-tenant access; compromised nodes; malicious insiders;
and operators making configuration or recovery mistakes.

## 5. Threats and required mitigations

| Threat | Required design response |
|---|---|
| Guest escape | Narrow VMM/backend boundary, patched components, host hardening, adversarial testing |
| Cross-tenant access | Tenant-bound authorization, isolated storage/network, negative cross-tenant tests |
| SSRF or metadata access | Deny-by-default egress, metadata protection, explicit destination policy |
| Resource exhaustion | Host-enforced CPU, memory, PID, disk, I/O and time limits; quotas |
| Secret leakage | No ambient secrets, scoped short-lived credentials, bounded logs |
| Supply-chain compromise | Immutable digests, provenance, scanning, controlled promotion and rollback |
| Snapshot contamination | No warm-pool reuse until sanitization and identity reset are verified |
| Replay or duplicate dispatch | Idempotency keys, operation IDs, leases, fencing, durable state |
| Command injection | Fixed executables, structured arguments, strict allowlists; no shell-built commands |
| Filesystem traversal or escape | Host-enforced root confinement; descriptor-relative resolution; reject unauthorized absolute paths, traversal, symlink and magic-link escapes; prevent TOCTOU races; fail closed if equivalent enforcement is unavailable |
| Evidence forgery | Trusted measurement sources, provenance, integrity protection, independent verification |
| Capability report forgery or replay | Authenticated reporting authority, report integrity, node/configuration binding, anti-replay sequence tied to boot epoch, freshness and expiry validation |
| Compromised capability collector | Collector identity and provenance, independently verified host identity, constrained collection authority, cross-checks for mandatory controls, explicit limitations |
| Stale or revoked capability report | Trusted time and maximum-age policy, revocation/invalidation checks at node selection, pre-dispatch, and host-side workload start; fail closed |
| Capability authority partition or host change | Bounded leases, local monotonic expiry, host-side revalidation, report invalidation on reboot or material configuration change, fencing and quarantine where stop cannot be proven |
| Host-control lease misuse | Separate authenticated lease, exact resource scope, operation allowlist and denylist, independent expiry/revocation, fencing, audit, and negative privilege-expansion tests |
| Workload/host-control authority coupling | Independent lease lifecycle; workload revocation does not implicitly revoke valid cleanup authority, and host-control authority never grants workload execution |
| Stale host-control owner or authority-store outage | Local monotonic expiry, no renewal during authority outage, current-generation validation, independent stop proof or external fencing, and quarantine |
| Billing manipulation | Separate reservation and measured usage; idempotent ledger events |
| Orphan workloads | Reconciliation, host inventory, lease expiry, verified termination |
| Control-plane denial of service | Request bounds, rate limits, quotas, backpressure and isolation of management capacity |

## 6. Security invariants

1. Untrusted code receives no ambient host credentials.
2. Workloads cannot access host management sockets or arbitrary host paths.
   Default mount view is free of host paths and device nodes; `/proc` and
   `/sys` (or equivalents) are absent unless explicitly granted; mounts are
   read-only unless listed in a writable-volume allowlist.
3. Network is denied unless an explicit policy permits it.
4. Host-side enforcement is required for host resource protection.
5. Mandatory controls must be checked before workload start.
6. Backend downgrade is explicit and authorized, never silent.
7. Node operations are authenticated, idempotent, and lease-bound.
8. Templates and runtime images are immutable by digest.
9. Evidence distinguishes requested, configured, enforced, tested, and attested.
10. Cleanup failure remains visible and resources are not falsely marked released.
11. Capability eligibility must be established from a fresh,
    attributable report bound to the exact node, boot epoch, backend, and
    enforcement configuration before workload start.
12. Scheduler validation does not replace independent host-side
    Supervisor validation immediately before boundary creation or start.
13. Expired, revoked, replayed, invalidated, contradictory, or unverifiable
    capability reports cannot authorize workload start or silent downgrade.
14. A compromised or unavailable Guest Agent or capability collector
    cannot independently establish host enforcement or promote evidence
    to E2, E3, or E4.
15. A partition or uncertain authority cannot extend capability validity,
    lease duration, or ownership; inability to prove safe termination
    requires quarantine before reassignment.
16. Filesystem access is confined to the effective policy's authorized root.
    Path resolution must prevent traversal, unauthorized absolute-path access,
    symlink and magic-link escape, and TOCTOU races. Guest-side validation
    alone is insufficient; inability to prove host-side confinement blocks
    workload start or requires termination and containment.

17. Host-control authority is a separate, narrowly scoped lease
    bound to the exact execution attempt, node, generation, policy, and
    owned resources. It cannot authorize workload execution or ownership
    transfer.
18. Workload lease expiry or revocation does not implicitly revoke a
    still-valid host-control lease for the same attempt. Host-control
    issuance, renewal, expiry, and revocation are independent.
19. Host-control expiry or authority-store outage cannot extend external
    privileged authority. Local safety termination remains available,
    but cannot fabricate cleanup or release evidence.
20. Stale host-control owners and privilege-expansion attempts are
    rejected, audited, and covered by negative acceptance tests.

## 7. Credential and supply-chain requirements

API keys must be stored as hashes where practical and scoped to tenant/project.
Guest tokens must be short-lived, sandbox-scoped, operation-scoped, and
revocable. Secrets must not be inherited by workloads by default.

Runtime images and templates require immutable identity, controlled build
inputs, provenance, vulnerability handling, and a promotion process. A
mutable tag is not sufficient identity for an execution record.

## 8. Residual risks

A compromised host kernel, hypervisor, or trusted management component may
invalidate isolation assumptions. Ordinary application logs cannot prove
host integrity. These risks require explicit trust assumptions and, where
needed, independent infrastructure controls or attestation.

## 9. Security acceptance gates

Before production: test guest escape boundaries, tenant isolation, network
denial, resource exhaustion, secrets isolation, process-tree termination
with independently sourced stop evidence, default mount confinement
(MNT-01–MNT-04), cleanup after crashes, replay resistance, image provenance,
and evidence integrity including mandatory integrity protection for
capability reports and release evidence. Record failures and untested areas
explicitly.

Review this threat model whenever a backend, trust boundary, credential path,
network feature, persistence mechanism, or snapshot feature changes.
