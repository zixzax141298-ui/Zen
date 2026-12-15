# ZEN Sandbox Execution Contract

**Status:** Draft 0.1 — Language-neutral contract proposal

## 1. Contract principle

A caller requests an execution capability. The server authenticates the
caller, authorizes the tenant/project, validates the request, computes an
effective policy, reserves capacity, and dispatches work. Caller-supplied
fields never grant themselves additional privilege.

## 2. Illustrative request

```json
{
  "runtime": "python",
  "runtime_version": "3.12",
  "source": "print(1 + 1)",
  "limits": {
    "timeout_seconds": 10
  }
}
```

This is illustrative, not a finalized public schema. The server selects the
runtime image, immutable digest, backend, resource ceilings, filesystem
configuration, network policy, and retention rules.

## 3. Caller-controlled versus server-controlled fields

The caller may select only documented workload inputs and permitted
capabilities. The server controls runtime image/digest, backend, CPU and
memory ceilings, PID and disk limits, mounts, host paths, privileges, network
policy, secret injection, and retention.

Unknown privileged fields must be rejected, not ignored.

## 4. Validation and admission

Before accepting work, the service must:

- Authenticate the API key or token.
- Authorize tenant, project, and requested operation.
- Validate schema, source size, runtime allowlist, and parameter bounds.
- Check quota and atomically reserve required capacity.
- Enforce idempotency for retried create requests.
- Resolve an immutable template/runtime digest.
- Compile and persist the effective policy.
- Reject unsupported backend requirements rather than silently downgrading.

The service must distinguish rejected requests from accepted jobs.

## 5. Effective policy

The effective policy is immutable for one execution attempt and includes:
schema version, tenant and execution identity, runtime and image digest,
backend requirement, CPU, memory, PID, storage, I/O, timeout, output bounds,
filesystem permissions, network rules, secret policy, retention, mandatory
controls, and verification criteria.

A policy digest identifies the policy content. It does not prove that the
policy was enforced.

## 6. Internal job envelope

The internal message should carry versioned fields for job ID, execution ID,
tenant ID, project ID, attempt number, policy digest, runtime image digest,
backend requirement, lease identity, and a protected workload reference.
Messages must be authenticated and safe to retry.

## 7. Independent state dimensions

Execution, resource ownership, and evidence are separate state machines.

**Execution:**

`REQUESTED -> VALIDATING -> RESERVED -> CREATING -> RESTORING -> INITIALIZING -> VERIFYING -> READY -> RUNNING`

Terminal outcomes: `SUCCEEDED`, `FAILED`, `TIMED_OUT`, `CANCELLED`.

**Resource ownership:**

`UNALLOCATED -> RESERVED -> ALLOCATED -> ACTIVE -> RELEASING -> RELEASED`

**Evidence:**

`NOT_STARTED -> COLLECTING -> VALIDATING -> COMPLETE | PARTIAL | INVALID`

A failed execution may still own an active VM or network allocation. It must not
be reported as fully terminated until cleanup is verified.

## 8. Cancellation and timeout

Cancellation stops new operations, revokes guest management authority, and
terminates the complete execution boundary, including descendants. The system
may allow a bounded grace period before forced termination. It must then
verify that the boundary stopped and release associated resources.

If termination cannot be confirmed, report an unconfirmed or cleanup-pending
state. Never report successful cancellation based only on a request being
accepted.

## 9. Result contract

A result may include execution ID, terminal status, exit code, bounded
stdout/stderr, timestamps, duration, runtime identity, backend identity,
policy digest, measured resource usage, and evidence status.

Measurements must identify their source and limitations. Missing measurements
must be marked unavailable or partial, never fabricated.

## 10. Error vocabulary

Proposed stable error codes:

- `INVALID_REQUEST`
- `UNAUTHORIZED`
- `FORBIDDEN`
- `QUOTA_EXCEEDED`
- `UNSUPPORTED_RUNTIME`
- `NO_COMPATIBLE_BACKEND`
- `RUNTIME_UNAVAILABLE`
- `POLICY_ENFORCEMENT_FAILED`
- `EXECUTION_TIMEOUT`
- `EXECUTION_FAILED`
- `CANCELLATION_UNCONFIRMED`
- `CLEANUP_PENDING`
- `INTERNAL_ERROR`

Errors should distinguish admission, provisioning, execution, and cleanup
failures without exposing sensitive host internals.

## 11. Adapter requirements

A runtime adapter describes supported runtime identity and workload format.
A backend adapter describes host prerequisites, supported controls,
configuration semantics, evidence sources, and known limitations. Adapters
must fail closed when a mandatory control cannot be applied.

## 12. Open decisions

Finalize public endpoints, schemas, idempotency scope, retry semantics, lease
duration/fencing, runtime versions, resource limits, quotas, retention, and
backend compatibility only after feasibility tests and contract review.
Illustrative limits are not production defaults.
