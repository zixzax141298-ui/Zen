## Summary

Finalizes and independently audits the ZEN Sandbox Foundation S1–S3 workstream against the exact `main` baseline `b902dc2800d2fed921681786b8761604dd32c5fa`.

This PR adds:
- A commit-specific S1–S3 verification report and acceptance matrix.
- A regression test proving `probe()` is called exactly once before `execute()`, and `execute()` is called exactly once.

## Scope

- S1: request, policy, capability-report, and result contract hardening.
- S2: backend trust boundary, fail-closed behavior, exception normalization, and bounded streamed output.
- S3: regression, adversarial, boundary, and CI evidence.

No production runtime code changes are proposed in this follow-up.

## Baseline evidence (PR #61 merge commit)

Owner-executed Termux verification at `b902dc2800d2fed921681786b8761604dd32c5fa`:
- `python -m compileall -q src/zen/sandbox` — passed.
- `PYTHONPATH=src python -m pytest -q tests/test_sandbox.py` — 70 passed, 54 subtests.
- `PYTHONPATH=src python -m pytest -q` — 451 passed, 156 subtests.
- `git diff --check` — clean.

Previous GitHub Actions run #117 for PR #61 head `2adf419da032c222f2895ed05694175de96b0864`: all five Python 3.10–3.14 jobs succeeded.

The new regression test requires this PR's own CI run; no result is claimed before it completes.

## Known limitations

- No reviewed gVisor `runsc` or Firecracker/MicroVM backend is implemented.
- FakeBackend tests do not prove OS process, filesystem, network, resource, or secret isolation.
- Capability evidence is currently only checked as a non-empty string; provenance and integrity are not verified.
- Path resolution checks do not eliminate TOCTOU races.
- `max_output_bytes` is per stream, so combined stdout+stderr may be up to twice the configured value.

Untrusted workloads remain disabled. No host, `runc`, or unreviewed-backend fallback is permitted.

## Merge

This PR requests review only. Merge remains subject to the Owner's separate approval.

## Local follow-up verification

After adding the S3 probe/execute call-order regression, local verification passed:

- Sandbox suite: 71 passed, 54 subtests.
- Full suite: 452 passed, 156 subtests.
- Sandbox compileall: passed.
- `git diff --check`: clean.

These results are local; GitHub Actions for PR #62 remains the separate CI verification gate.
