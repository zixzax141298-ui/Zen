# BYOC Worker Registry Foundation

**Status:** Implemented prototype foundation; not a production worker service.  
**Scope:** Worker enrollment, worker credential authentication, heartbeat, capability-claim storage, tenant-scoped candidate discovery, and revocation.  
**Baseline:** This change is additive to the platform package and does not modify the sandbox runtime or its enforcement limits.

## 1. Purpose

BYOC-First means customers provide and pay for their compute infrastructure while ZEN provides the platform control plane and sandbox technology. A customer host is connected through a ZEN Worker. The worker is a distinct security principal; a customer API key is not a worker credential.

This change implements only the first process-local registry foundation. It does not implement the worker daemon, network protocol, installer, durable storage, scheduler dispatch, remote execution, billing, or production deployment.

## 2. Responsibilities and trust boundaries

- Customer API credentials authenticate customer/API operations.
- A separately issued worker credential authenticates one enrolled worker.
- Worker credentials are returned once; only a keyed digest is retained.
- Worker identifiers are tenant-scoped.
- Worker reports are treated as claims supplied by an authenticated worker.
- A worker claim does not prove host enforcement, host integrity, or attestation.
- Every scheduling candidate has `assurance_status=UNKNOWN` and `requires_host_probe=True`.
- The runtime/supervisor must independently validate mandatory controls on the host immediately before creating or starting a workload boundary.

## 3. State and lifecycle

Initial process-local lifecycle:

`ENROLLED → HEARTBEAT/REPORTING → REVOKED`

- Enrollment issues a unique worker credential with a bounded lifetime.
- Heartbeat and capability report receipt times are assigned by the control-plane process.
- Reports must be fresh, include the requested runtime/version, cover requested resource capacity, and claim all requested controls before a worker can be returned as a provisional candidate.
- Revocation blocks further worker operations and increments a generation value for future fencing integration.
- A stale, expired, revoked, missing, or insufficient report produces no candidate.

The registry does not create an execution lease. Generation is an identity/revocation counter only; durable fencing and lease enforcement remain unimplemented.

## 4. Security properties implemented in this slice

- Tenant-scoped worker lookup.
- Uniform worker authentication failure.
- HMAC-SHA256 credential digest with a caller-supplied pepper.
- Constant-time digest comparison.
- Bounded credential lifetime.
- Server-side report receipt timestamps; worker-supplied timestamps are not accepted.
- Strict resource and capability input validation.
- Revocation and generation increment.
- No automatic promotion of worker-reported controls to verified enforcement.

## 5. Known limitations

- Registry and credentials are process-local and lost on restart.
- The pepper is injected by the caller; production key custody/rotation is not implemented.
- No HTTP/gRPC/WebSocket transport, mutual TLS, certificate identity, or network listener exists.
- No worker installer, systemd unit, package, update channel, or host bootstrap exists.
- No durable leases, fencing at the host, reconciliation, or crash recovery exists.
- Capability reports are authenticated worker claims, not independent evidence. A compromised worker can lie.
- No runtime dispatch or sandbox execution occurs through this registry.
- No resource accounting, metering, billing, or subscription behavior is implemented.
- No customer host is contacted or modified by this change.

## 6. Acceptance criteria

- [x] Worker credential is generated once and stored only as a keyed digest.
- [x] Worker operations reject malformed, expired, or revoked credentials.
- [x] Worker identity and candidate lookup are tenant-scoped.
- [x] Reports use server receipt time and strict input validation.
- [x] Stale or insufficient reports are not eligible.
- [x] Candidate assurance remains UNKNOWN and requires a host-side probe.
- [x] Revocation blocks worker operations and advances generation.
- [ ] Durable registry and credential storage.
- [ ] Authenticated remote worker transport.
- [ ] Host-side lease/fencing enforcement.
- [ ] Worker-to-runtime integration and real-runsc BYOC execution.
- [ ] Independent capability verification and evidence provenance.
- [ ] Customer installation, upgrade, and recovery workflows.
- [ ] Billing and operational acceptance.

The checked items describe implemented code paths and authored unit-test cases only. They do not mean the tests have passed or that production readiness has been established.

## 7. Verification

Focused command:

```bash
PYTHONPATH=src python -m pytest -q tests/platform/test_workers.py
```

**Execution status for this PR:** `NOT_TESTED` in the available environment. No GitHub Actions run was visible for the PR head when this record was prepared. Run the focused module and platform regression suite before treating the tests as passing.

A passing unit test validates the in-process registry behavior only. It does not establish network security, host enforcement, cross-host isolation, or production readiness.
