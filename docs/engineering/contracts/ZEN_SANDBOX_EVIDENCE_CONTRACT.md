# ZEN Sandbox Evidence Contract

**Status:** Draft 0.1 — Evidence semantics proposal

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

## 4. Control-specific evidence

| Control | Candidate evidence source |
|---|---|
| CPU | Host cgroup or VMM configuration plus measured behavior |
| Memory | Host-side memory limit and observed accounting |
| PID | Host-side PID controller and process inventory |
| Network | Host firewall configuration plus active denial/allow tests |
| Filesystem | Mount and namespace configuration plus boundary tests |
| Timeout | Supervisor watchdog plus verified boundary termination |
| Cleanup | Host inventory showing resources released |
| Tenant isolation | Cross-tenant negative tests and access-control records |

A guest-reported value alone is not sufficient evidence for host enforcement.

## 5. Result vocabulary

Control result: `PASS`, `FAIL`, `PARTIAL`, `UNKNOWN`, `NOT_TESTED`,
`NOT_APPLICABLE`.

Overall evidence status: `COMPLETE`, `PARTIAL`, `INVALID`, `UNAVAILABLE`.

The overall status must reflect required controls. A missing mandatory control
cannot be hidden by successful unrelated controls.

## 6. Integrity and signatures

If receipts are signed, define canonical serialization, hash algorithm,
signature algorithm, key identifier, key rotation and revocation, timestamp
semantics, and verification procedure.

A valid signature proves that a key signed particular content. It does not
prove the host was uncompromised, that a kernel control worked, or that a
workload was isolated. E4 requires a separately specified trust root and
verification chain.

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
