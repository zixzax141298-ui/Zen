# ZEN Sandbox Evidence Contract

**Status:** Draft 0.2.1 — Evidence semantics proposal
**Contract set version:** 0.2.1-draft

This document belongs to the same contract set as Architecture, Execution
Contract, Failure Recovery, and Threat Model. Normative changes increment
the contract-set version.

## 1. Core distinction

The following statements are not equivalent:

- **Requested:** a caller or policy requested a control.
- **Configured:** a component received configuration for that control.
- **Enforced:** the designated enforcement mechanism applied it.
- **Tested:** a defined test exercised the control and produced a result.
- **Verified:** evidence was checked against an explicit verification method.
- **Attested:** a suitable trust mechanism supports claims about the measuring
  environment.

A signed application receipt is not, by itself, hardware attestation.

## 2. Evidence levels

| Level | Meaning |
|---|---|
| E0 — Requested | Policy intent exists |
| E1 — Configured | Configuration was supplied |
| E2 — Enforced | Enforcement mechanism reports successful application |
| E3 — Tested | A documented test validates the behavior |
| E4 — Attested | A suitable external trust root supports the claim |

Higher levels require the lower-level context and provenance. Do not label
a control E2 or higher based only on the requested policy.

## 3. Evidence record

A record should include:

- Execution, tenant, project, attempt, and node identity.
- Policy schema version and policy digest.
- Backend name/version and host profile identity.
- Runtime image digest and template identity.
- Control being evaluated and required evidence level.
- Observed level and result.
- Measurement source and collection time.
- Verification method and version.
- Verifier identity and integrity metadata.
- Known limitations and missing evidence.
- Where capability eligibility is relevant, the capability report ID,
  report digest, schema version, sequence or generation, and boot-epoch
  context used during validation.
- Verified node and host identity, backend identity/version, and the
  relevant backend configuration fingerprint or immutable digest.
- Capability collector identity, collection method, provenance, and
  integrity-protection metadata.
- Capability observation time, trusted time basis, maximum permitted
  age, explicit report expiry, and the time of each eligibility check.
- Capability health, quarantine, revocation, and invalidation state
  as observed at the applicable validation boundary.

### 3.1 Capability report provenance and freshness

A capability report is a time-bounded statement about a particular
verified node and backend configuration. It is not interchangeable
with execution-specific evidence that a control was enforced or tested.

A capability validation record must preserve enough information to
reconstruct the exact report and validation decision, including:

- Report ID and cryptographic digest.
- Schema version and reporting-node sequence or generation.
- Boot ID or equivalent boot-epoch identity.
- Verified node and host identity.
- Backend identity, version, and enforcement configuration digest.
- Collector identity, collection method, and provenance.
- Observation time and trusted time basis.
- Maximum report age and explicit expiry.
- Validation time and validation boundary: node selection,
  pre-dispatch, or host-side workload start.
- Revocation, invalidation, health, and quarantine status.
- The mandatory controls and resource limits covered by the report.
- Verification method and version, including known limitations.

The sequence or generation must be interpreted together with its
reporting identity and boot epoch. A reboot or counter reset must not
make a previously superseded report valid again. The verification
procedure must reject replayed, stale, or unverifiable generations.

The trusted time policy must define the time source, maximum accepted
clock uncertainty, and maximum report age. Missing or uncertain time
must not extend report validity. The validation record must not claim
freshness beyond the report expiry or the applicable bounded execution
lease.

Revocation or invalidation observed at a validation boundary must be
retained as evidence. If the host cannot establish current validity
because of a partition or unavailable authority, the result is
UNKNOWN or FAIL according to the applicable control policy; it must
not be represented as PASS.

A signed capability report establishes neither successful enforcement
nor independent attestation by itself. It must not be promoted to E2,
E3, or E4 solely because its signature is valid. Each evidence level
must satisfy its own source, verification, and trust requirements.

Capability validation evidence must be associated with the execution
attempt and policy digest that consumed it. Evidence from another node,
boot epoch, backend configuration, or execution attempt must not be
substituted.

### 3.2 Resource release evidence

Every resource release claim must be represented by evidence attributable
to the exact resource and ownership record being released. Evidence for
one resource must never authorize release of another resource.

A resource release evidence record must include:

- Stable resource identity and resource type.
- Execution identity, execution attempt, node identity, and resource owner.
- Ownership record identity and generation applicable to the release.
- Stable, idempotent release operation identity.
- Host or backend observation source and its verified identity.
- Evidence collector identity, collection method, and method version.
- Observation time, trusted time basis, and relevant freshness information.
- Verification result, verification procedure, and integrity metadata.
- The ownership transition identity that consumes this evidence to establish
  the resource as `RELEASED`.

The verification result must distinguish:

- `ABSENT`: independent host/backend observation proves that the identified
  resource is no longer present within the relevant enforcement boundary.
- `SAFELY_RELEASED`: independent host/backend observation proves that the
  identified resource has been safely detached, deallocated, or returned
  according to its resource-specific release contract.
- `UNKNOWN`: available observations cannot establish either condition.

Only `ABSENT` or `SAFELY_RELEASED`, supported by valid and attributable
evidence for the exact resource, may satisfy the evidence precondition for
the `RELEASING` to `RELEASED` transition.

`UNKNOWN`, stale observations, contradictory observations, database state,
release requests, lease expiry, termination requests, or guest-reported
claims alone must never satisfy that precondition.

Evidence must be independently attributable to a trusted host or backend
observation source. A Guest Agent report alone is not proof of host-side
resource release.

When a resource set is used, every member must have an individually
identifiable release result and independently verifiable evidence. A
group-level success signal must not substitute for per-resource proof.

## 4. Control-specific evidence

| Control | Candidate evidence source |
|---|---|
| CPU | Host cgroup or VMM configuration plus measured behavior |
| Memory | Host-side memory limit and observed accounting |
| PID | Host-side PID controller and process inventory |
| Network | Host firewall configuration plus active denial/allow tests |
| Filesystem | Host-verified root directory identity, mount and namespace configuration, resolver implementation and required flags or equivalent fallback, plus positive and negative boundary tests |
| Timeout | Supervisor watchdog plus verified boundary termination |
| Cleanup | Host inventory showing resources released |
| Tenant isolation | Cross-tenant negative tests and access-control records |

A guest-reported value alone is not sufficient evidence for host enforcement.

Filesystem evidence must distinguish requested policy, configured root and
mount view, host-enforced path-resolution mechanism, and tested behavior.
The evidence record must identify the host-side observation source, collector
identity and method, backend and resolver version, relevant resolution flags
or equivalent fallback procedure, observation time, and integrity/provenance
information.

Positive and negative tests must cover FS-01 through FS-08. Test evidence must
include the test identifier, setup, expected and observed result, execution
and backend identity, and limitations. A configuration record alone does not
prove enforcement; a test result without attributable host-side configuration
and observation evidence does not establish the enforcement control.

## 5. Result vocabulary

Control result: `PASS`, `FAIL`, `PARTIAL`, `UNKNOWN`, `NOT_TESTED`,
`NOT_APPLICABLE`.

Overall evidence status: `COMPLETE`, `PARTIAL`, `INVALID`, `UNAVAILABLE`.

The overall status must reflect required controls. A missing mandatory control
cannot be hidden by successful unrelated controls.

## 6. Integrity and signatures

Integrity protection is mandatory for:

- Capability reports used for eligibility decisions
- Resource-release evidence used to mark ownership `RELEASED`
- Execution control evidence claimed at level E2 or higher

For these classes, define canonical serialization, hash algorithm, HMAC or
signature algorithm, key identifier, key rotation and revocation, timestamp
semantics, and verification procedure. Platform-managed keys are the minimum
trust profile for capability reports and release evidence. Tenant-visible or
externally verifiable profiles may be added without weakening the platform
baseline.

A valid signature or HMAC proves that a key authenticated particular content.
It does not prove the host was uncompromised, that a kernel control worked, or
that a workload was isolated. E4 requires a separately specified trust root and
verification chain.

Tampered, revoked-key, or integrity-missing records in a mandatory class MUST
be rejected or treated as `INVALID` / `UNAVAILABLE`. They MUST NOT authorize
eligibility, release, or a PASS claim.

## 7. Evidence lifecycle

Collect evidence at admission, policy compilation, resource reservation,
backend creation, enforcement setup, workload start, runtime measurement,
termination, and cleanup. Preserve partial evidence when a stage fails.
Evidence collection failure must not be converted into a success claim.

## 8. Usage and billing relationship

Keep reservation, measurement, and settlement distinct. Usage events should
have stable IDs and idempotent processing. Examples include reservation,
execution start, CPU measurement, memory measurement, storage measurement,
execution finish, and finalization.

Incomplete measurements remain explicitly incomplete. Do not infer exact
consumption from a reservation or charge twice because an event was retried.

## 9. Privacy and retention

Evidence should contain only the data needed to verify controls and account
for usage. Avoid embedding source code, secrets, or unrestricted output in
receipts. Define tenant access, retention, deletion, and audit access.

## 10. Acceptance criteria

Every mandatory control must identify its source, method, level, and failure
behavior. Tests must demonstrate that a missing or failed control lowers the
reported evidence status and blocks execution when required by policy.

Filesystem confinement is a mandatory control when required by the effective
policy. Missing, failed, stale, contradictory, or unverifiable filesystem
evidence blocks workload start. FS-01 through FS-09 and MNT-01 through MNT-04
remain `NOT_TESTED` until executed against the actual backend and host
enforcement implementation. Documentation or a declared capability alone must
never be reported as a passed enforcement test.

Mandatory stop evidence for cancellation or forced termination requires an
independently sourced observation that the execution boundary and required
descendant set are absent or confirmed stopped, at evidence level E2 or
higher. A termination request acknowledgement alone is insufficient.
