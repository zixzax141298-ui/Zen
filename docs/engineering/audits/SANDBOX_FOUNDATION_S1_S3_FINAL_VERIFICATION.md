# ZEN Sandbox Foundation S1–S3 — Final Verification Report

**Status:** Final audit package prepared; PR verification pending the new S3 regression test
**Repository:** `zixzax141298-ui/Zen`
**Baseline branch:** `main`
**Baseline commit:** `b902dc2800d2fed921681786b8761604dd32c5fa`
**Previous implementation PR:** #61
**Proposed follow-up PR:** #62
**Audit scope:** Sandbox Foundation S1–S3 only

> This report uses S1–S3 to refer to the Owner-approved Sandbox Foundation workstream:
> S1 contract hardening, S2 runtime hardening, and S3 independent verification.
> These labels are not the same as the ZEAI-01 Change Plan's Stage 1/2/3.

## 1. Executive result

The merged Foundation implementation provides a fail-closed policy/contract/orchestration layer with extensive local and CI test coverage. The audit does **not** establish production sandbox isolation.

The current result is:

| Workstream | Result | Qualification |
|---|---|---|
| S1 — Contract hardening | PASS WITH LIMITATIONS | Request, policy, capability-shape, and result contracts are validated. Capability evidence is only checked as a non-empty string; its authenticity and integrity are not verified. |
| S2 — Runtime hardening | PASS WITH LIMITATIONS | Backend probing, required-control gating, execution error handling, streamed output enforcement, and fail-closed behavior are covered. No real OS backend exists. |
| S3 — Independent verification | BASELINE VERIFIED; FOLLOW-UP PENDING | The merged baseline passed local tests and the previous PR's CI matrix. This follow-up adds a call-order/cardinality regression test; its result must be confirmed by PR #62 CI. |

**Overall conclusion:** the policy/contract/orchestration Foundation can be treated as implemented and tested within this bounded scope, subject to the limitations below. The product-level requirement for OS-enforced sandbox isolation remains **NOT IMPLEMENTED / NOT VERIFIED**.

## 2. Exact baseline and evidence provenance

### 2.1 Baseline

- `main` was observed at `b902dc2800d2fed921681786b8761604dd32c5fa`.
- This is the merge commit for PR #61.
- Its second parent is implementation commit `2adf419da032c222f2895ed05694175de96b0864`.
- The detached audit worktree was created at this exact merge commit.

### 2.2 Local verification on the merged baseline

The repository Owner executed these checks in Termux from the detached worktree at the baseline commit:

```bash
python -m compileall -q src/zen/sandbox
PYTHONPATH=src python -m pytest -q tests/test_sandbox.py
PYTHONPATH=src python -m pytest -q
git diff --check
```

Observed results:

- Python compileall: exit 0.
- Sandbox suite: **70 passed, 54 subtests passed**.
- Full suite: **451 passed, 156 subtests passed**.
- `git diff --check`: clean.

These are Owner-executed local results, not a claim that this report independently reran the commands.

### 2.3 Previous remote CI evidence

GitHub Actions workflow run **#117**, run ID `46280828757`, was associated with PR #61 head commit `2adf419da032c222f2895ed05694175de96b0864`.

All five jobs completed successfully:

- Python 3.10
- Python 3.11
- Python 3.12
- Python 3.13
- Python 3.14

Each job completed the source/test compilation and test-suite steps successfully.

This CI evidence is for PR #61's head commit, not a new run for PR #62. PR #62 must receive its own CI result.

## 3. S1 — Contract hardening

### 3.1 Observed implementation

Relevant files:

- `src/zen/sandbox/contracts.py`
- `src/zen/sandbox/policy.py`
- `src/zen/sandbox/runtime.py`
- `tests/test_sandbox.py`

Verified contract areas include:

1. **Request contract**
   - `argv` must be a non-empty tuple of non-empty exact strings without NUL bytes.
   - `cwd` must be a `Path`.
   - Environment must be a mapping of valid exact string keys/values without NUL bytes.
   - Environment is copied into an immutable snapshot.
   - `stdin` must be exact `bytes`.

2. **Policy contract**
   - Workspace root is normalized through `expanduser().resolve()`.
   - Timeout must be finite and positive; booleans are rejected.
   - Resource and count limits must be positive exact integers; booleans are rejected.
   - Network-enabled policy is rejected.
   - Environment allowlist must be an exact `frozenset` of valid identifiers.
   - Workspace path containment resolves paths and rejects paths outside the workspace.

3. **Capability contract**
   - Required controls are process, filesystem, network, resource, and secret isolation.
   - Unknown controls and non-`frozenset` control collections are rejected.
   - Evidence must be an exact, non-empty string.

4. **Result contract**
   - Exit code must be an exact integer.
   - stdout/stderr must be exact bytes.
   - `timed_out` must be an exact boolean.
   - Runtime repeats critical type checks at the backend boundary.

### 3.2 S1 assessment

**PASS WITH LIMITATIONS** for the current contract-hardening scope.

Limitations:

- `CapabilityReport.evidence` is not a structured proof object. A non-empty string does not establish source, freshness, host identity, policy binding, authenticity, or integrity.
- `Path.resolve()` containment checks do not eliminate filesystem TOCTOU races between validation and later backend use.
- Declared CPU/memory/timeout limits are policy values until a real backend enforces them.

No claim of host-level isolation is made.

## 4. S2 — Runtime hardening

### 4.1 Observed implementation

`SandboxRuntime.run()` performs request validation before backend execution, then:

1. Rejects a missing backend.
2. Rejects shell-command strings; accepts argument vectors.
3. Validates argument count, per-item UTF-8 size, and total argument size.
4. Resolves and confines the working directory to the workspace.
5. Validates stdin type and size.
6. Builds a restricted environment: empty by default, explicit allowlist only, credential-like names blocked, and byte limits enforced.
7. Calls `backend.probe(policy)`.
8. Rejects invalid capability-report types, invalid control sets, invalid evidence values, and missing required controls before execution.
9. Calls `backend.execute(request, policy, output)`.
10. Converts ordinary backend exceptions into `SandboxExecutionError`; probe failures become `SandboxUnavailableError`.
11. Rejects output contract violations even if a backend catches and suppresses the collector exception.
12. Rejects invalid result objects and backend attempts to bypass streamed output by returning stdout/stderr directly.
13. Returns a runtime-owned `SandboxResult` built from the bounded collector.

The output collector has a persistent `violated` flag for both invalid chunk types and per-stream size overflow.

### 4.2 S2 assessment

**PASS WITH LIMITATIONS** for the orchestration/runtime-boundary scope.

The current policy defines `max_output_bytes` **per stream**. The existing test `test_streamed_output_exact_limit_is_accepted_per_stream` explicitly verifies that stdout and stderr may each reach that limit. The combined maximum can therefore be twice the per-stream value. This is documented behavior, not an aggregate-output cap.

The backend remains a trust boundary in the Python process; these checks are not a substitute for OS isolation against malicious native/backend code.

## 5. S3 — Independent verification

### 5.1 Existing coverage observed

`tests/test_sandbox.py` includes tests for:

- Request construction, immutable environment snapshots, invalid types, and NUL bytes.
- Policy values, network prohibition, workspace containment, symlinks, and invalid paths.
- Probe exceptions and fail-closed behavior.
- Missing backend and missing required capabilities.
- Invalid capability report types, controls, and evidence.
- Environment allowlisting, sensitive-variable rejection, and byte/count limits.
- Argument vector validation and size boundaries.
- stdin type and size boundaries.
- Streamed stdout/stderr limits and collector type validation.
- Backend attempts to bypass the streaming collector.
- Result validation and adversarial objects that bypass dataclass constructors.
- Backend-swallowed output-size and invalid-chunk violations.
- Direct `unittest.main()` placement at the end of the file.

### 5.2 Additional regression in this follow-up

This follow-up adds one focused regression test to establish that a successful run calls:

1. `probe()` exactly once;
2. `execute()` exactly once;
3. in that order.

This protects the orchestration call contract against accidental duplicate probes or executions.

**Status:** the added test is not yet verified until PR #62 CI runs.

### 5.3 S3 assessment

**BASELINE VERIFIED; FOLLOW-UP PENDING.**

The baseline test and CI results above are observed. The new regression test must pass in the new PR's CI before this follow-up can be considered fully verified.

No penetration test, real-host isolation test, or independent backend assurance review is claimed.

## 6. Explicit security limitations and exclusions

The following remain outside the verified capability of this Foundation:

| Area | Status |
|---|---|
| Reviewed gVisor `runsc` backend | NOT IMPLEMENTED |
| Firecracker/MicroVM backend | NOT IMPLEMENTED |
| Actual process isolation | NOT IMPLEMENTED / NOT TESTED |
| Actual filesystem isolation | NOT IMPLEMENTED / NOT TESTED |
| Actual network isolation | NOT IMPLEMENTED / NOT TESTED |
| OS-enforced CPU and memory limits | NOT IMPLEMENTED / NOT TESTED |
| OS-enforced secret isolation | NOT IMPLEMENTED / NOT TESTED |
| Independent integrity verification of capability evidence | NOT IMPLEMENTED |
| Filesystem TOCTOU-safe backend operations | NOT IMPLEMENTED |

The fake backend is test scaffolding. It proves selected policy and orchestration behavior only. It does not prove namespaces, seccomp, cgroups, mounts, network isolation, process containment, or gVisor behavior.

**Untrusted workloads must remain disabled.** No ordinary-host, `runc`, or unreviewed-backend fallback is permitted.

## 7. Acceptance matrix

| ID | Acceptance item | Evidence | Status |
|---|---|---|---|
| S1-01 | Request type and value validation | `SandboxRequest` and request tests | VERIFIED |
| S1-02 | Immutable environment snapshot | Request contract test | VERIFIED |
| S1-03 | Workspace and path policy checks | `SandboxPolicy` and path/symlink tests | VERIFIED WITH TOCTOU LIMITATION |
| S1-04 | Network disabled by policy | Policy test | VERIFIED |
| S1-05 | Required controls and result types validated | Capability/result tests and runtime checks | VERIFIED |
| S1-06 | Capability evidence authenticity/integrity | Evidence is only a non-empty string | NOT IMPLEMENTED |
| S2-01 | Missing backend fails closed | `test_missing_backend_fails_closed` | VERIFIED |
| S2-02 | Probe errors and missing controls fail closed before execute | Probe/capability tests | VERIFIED |
| S2-03 | Backend execution errors normalized | Execute failure test | VERIFIED |
| S2-04 | Bounded streaming output | Collector and output boundary tests | VERIFIED |
| S2-05 | Swallowed collector violations remain fatal | Two backend-swallowing regression tests | VERIFIED |
| S2-06 | Real OS isolation enforcement | No production backend | NOT IMPLEMENTED |
| S3-01 | Baseline sandbox and full-suite tests | Owner-executed local baseline results | VERIFIED |
| S3-02 | Previous PR CI matrix | Five Python-version jobs succeeded | VERIFIED FOR PR #61 HEAD |
| S3-03 | Probe/execute call order and cardinality | New regression test in this follow-up | PENDING PR #62 CI |
| S3-04 | Real-backend adversarial verification | No real backend exists | NOT TESTED |

## 8. Scope control

Included:

- Final verification report and acceptance matrix.
- One regression test for backend probe/execute call order and cardinality.

Excluded:

- Any production OS backend implementation.
- gVisor or Firecracker integration.
- Changes to language grammar, parser, AST, interpreter, or unrelated runtime limits.
- Dependency changes.
- Enabling untrusted workload execution.
- CI permission or workflow changes.
- Autonomous repair, release, or deployment.

## 9. Final disposition

The current Sandbox Foundation is a useful and testable fail-closed orchestration layer. The bounded S1/S2 contract and runtime work is supported by source inspection and test evidence. S3 has strong baseline evidence, with one additional regression awaiting PR #62 CI.

This report does **not** declare ZEAI Sandbox Isolation complete. The gVisor `runsc` backend and independent host-level enforcement evidence remain mandatory future gates. Firecracker/MicroVM remains a subsequent backend target according to the approved roadmap.

**Merge is not authorized by this report.** The Owner retains the separate decision to merge PR #62 after reviewing its final diff and CI.

## PR #62 Local Follow-up Verification

Owner-executed local verification after adding the S3 probe/execute call-order regression:

- `python -m compileall -q src/zen/sandbox`: PASS, exit code 0.
- `PYTHONPATH=src python -m pytest -q tests/test_sandbox.py`: 71 passed, 54 subtests.
- `PYTHONPATH=src python -m pytest -q`: 452 passed, 156 subtests, exit code 0.
- `git diff --check`: PASS.

These are local results, not GitHub Actions results. PR #62 CI must still verify the pushed commit before final CI acceptance. Merge remains subject to separate Owner approval.
