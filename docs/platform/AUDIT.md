# Phase 1 — Architecture audit

Labels: OBSERVED (inspected or run), DERIVED, ASSUMED, UNKNOWN, NOT_TESTED.
Baseline: `main` `1208e64`, audited 2026-12-28.

## Summary

OBSERVED: the repository is a language implementation plus a sandbox
foundation. It has no control plane, API, identity, tenancy, persistence,
scheduler, evidence store, SDK or billing code.

OBSERVED: the gVisor backend declares no enforced controls and refuses to
execute. DERIVED: the platform cannot run untrusted workloads today, and no
platform layer can change that by itself.

## Component inventory

| Component | Path | Lines | Responsibility | State |
|---|---|---|---|---|
| Language core | `src/zen/` (`ast`, `parser`, `semantic`, `ir`, `codegen`, `runtime`, `cli_*`) | about 8,900 | Compile and interpret ZEN | implemented; out of scope here |
| Sandbox contracts | `zen/sandbox/contracts.py` | | Request, capability, result, backend protocol | implemented |
| Sandbox policy | `zen/sandbox/policy.py` | | Immutable workload limits; network prohibited | implemented |
| Sandbox runtime | `zen/sandbox/runtime.py` | | Validate, probe, delegate, require stop proof | implemented |
| gVisor backend, host probe, OCI bundle | `zen/sandbox/gvisor_*.py`, `oci_bundle.py` | | `runsc` lifecycle | implemented, execution gated off |
| Control Center | `apps/control-center*` | about 1,700 incl. backups | Static demo | no backend |
| Native | `native/`, `llvm-backend` | about 1,200 (`native/`) | Compiler backend | out of scope |

## Dependency map (observed imports)

```mermaid
graph LR
  runtime[sandbox.runtime] --> contracts[sandbox.contracts]
  runtime --> policy[sandbox.policy]
  backend[sandbox.gvisor_backend] --> contracts
  backend --> policy
  backend --> probe[sandbox.gvisor_host]
  backend --> bundle[sandbox.oci_bundle]
  lang[zen language core] -. does not import .-> runtime
```

Third-party runtime dependencies: none (`pyproject.toml`).

## Tests

OBSERVED (local, `PYTHONPATH=src python -m pytest -q`): 814 passed, 12 skipped.
OBSERVED (CI on PR #109 head `18e9a04`): Python 3.10–3.14, LLVM/Rust and "Real
runsc validation" succeeded. The real-`runsc` tests use a test-only executable
mount; they do not show that the production bundle can execute a workload.
UNKNOWN: line or branch coverage (no coverage tool available).

## Gaps and risks

| ID | Finding | Label | Severity |
|---|---|---|---|
| G-01 | No identity, tenancy, authentication or authorization | OBSERVED | blocker |
| G-02 | No policy decision component; `SandboxPolicy` is only limits built by the caller | OBSERVED | blocker |
| G-03 | No admission, idempotency, quota or durable state | OBSERVED | blocker |
| G-04 | The production OCI bundle cannot execute anything: `/workspace` is `noexec`, rootfs has no binaries, host paths are rejected. No approved runtime image exists | DERIVED from code and CI | blocker |
| G-05 | No PID limit: the OCI config sets a PID namespace but no `linux.resources.pids` | OBSERVED | high |
| G-06 | CPU limit is `RLIMIT_CPU` per process, not an aggregate budget | OBSERVED (code comment) | high |
| G-07 | No disk quota for the workspace | OBSERVED | high |
| G-08 | Evidence lines are unsigned and not bound to a commit, tenant or execution | OBSERVED | high |
| G-09 | No cancellation entry point in the backend protocol | OBSERVED | high |
| G-10 | `runsc`, signing key and test tool versions are not all pinned (S-05) | OBSERVED earlier audit | medium |
| G-11 | No independent security review of the backend | UNKNOWN | blocker for production |

## Duplicate responsibilities and compatibility

OBSERVED: no duplicated responsibility inside the sandbox package. Risk for new
work: a platform "policy" or "request" type could duplicate `SandboxPolicy` and
`SandboxRequest`. Rule: platform types describe *authorization*; sandbox types
describe *enforcement*; one adapter converts between them.

New work is additive. No existing public interface needs to change.
