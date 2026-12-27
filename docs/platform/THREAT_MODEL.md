# Platform threat model (DRAFT)

Extends `docs/engineering/contracts/ZEN_SANDBOX_THREAT_MODEL.md`. A listed
mitigation is a requirement until a test shows it, and tests on one process do
not show protection against a compromised host.

Trust boundaries: caller to Gateway; Gateway to Policy; control plane to worker;
worker to workload.

| Threat | Mitigation | Residual |
|---|---|---|
| Stolen API key | hashed storage, expiry, revocation, rotation, scopes | valid until revoked; no anomaly detection |
| Key or tenant enumeration | uniform errors; other tenants' ids return not found | timing of lookup not measured |
| Cross-tenant access | tenant id taken only from the principal | in-memory store has no database isolation |
| Privilege through request fields | strict schema, privileged field rejection | |
| Gateway bypasses policy | runtime adapter verifies MAC, subject, request digest, expiry, ceilings | same-process key access |
| Replayed or swapped decision | bound to request digest and execution subject, short expiry | |
| Duplicate submission | idempotency claim is atomic with admission | state lost on restart |
| Resource exhaustion | size bounds, ceilings, tenant quota | no rate limit at an edge; no PID or disk limit (G-05, G-07) |
| Forged worker capability | freshness, required controls, backend probe at run time | worker authentication not implemented |
| Host fallback | adapter calls only `SandboxRuntime`; no subprocess in platform code | |
| Secret leak to workload | no environment passed | |
| Secret leak to logs | evidence stores ids and digests only | |
| Evidence tampering | hash chain with MAC | tail truncation; key holder can rewrite |
| SSRF, metadata access, DNS rebinding | egress denied | applies again when egress is designed |
| Workload survives | stop proof required, else state stays unresolved | relies on the backend's observation |
