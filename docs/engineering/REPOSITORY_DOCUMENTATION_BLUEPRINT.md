# Repository Documentation Blueprint

**Status:** Documentation audit and navigation blueprint; non-normative  
**Repository:** `zixzax141298-ui/Zen`  
**Historical audited commit:** `a3d3dbd907eec33fead884a1a7aa209ff3d0fd54`  
**PR #115 base commit:** `7320fd7335d9e8c07e0b026ff18e0f737d234f66`  
**Revalidation date:** 2026-12-30  
**Audit method:** GitHub repository-tree inspection and selected-file reads; commit comparison; targeted current-base re-reads; Markdown relative-link resolution against GitHub  
**Scope:** Documentation navigation, authority mapping, product terminology, documentation baselines, source-to-test traceability, evidence labels, and maintenance responsibilities  
**Exclusions:** No local Termux or VPS inspection; no runtime/host tests; no security certification; no production, workflow, dependency, policy, deployment, release, or merge change.

## 1. Executive summary

The repository has an established identity and an expanding strategic direction. Documentation must preserve both without presenting future platform goals as completed capability:

- **ZEN Programming Language** remains the existing repository, package, and implementation identity. The root README and `pyproject.toml` identify the language project; the package remains `zen-language`.
- **ZEAI** is ZEN's engineering intelligence and verification-orchestration architecture. It is not interchangeable with the language identity or a claim that an autonomous system is complete.
- **ZEN as an AI Execution Infrastructure Platform** is the Owner-approved strategic direction. This direction extends the product scope; it does not silently rename the existing language, package, or public API.
- **AI Execution Trust** is the intended assurance standard for that platform direction. It is a strategic assurance objective, not a currently certified, fully implemented, or independently proven standard.

**OBSERVED at the PR base:** The repository contains platform documentation under `docs/platform/`, platform source surfaces under `src/zen_platform/`, platform tests under `tests/platform/`, and runtime-image Rust source/tests. Their presence establishes implementation artifacts, not end-to-end platform readiness.

**DERIVED:** The documentation system should connect the language, ZEAI, platform architecture, sandbox execution, Control Center, and evidence without duplicating their normative contracts. `docs/README.md` is the navigation index; this blueprint is its maintenance and responsibility guide.

## 2. Baselines and repository-history reconciliation

### 2.1 Exact baselines

| Item | Exact ref | Meaning |
|---|---|---|
| Historical documentation audit | `a3d3dbd907eec33fead884a1a7aa209ff3d0fd54` | The tree and selected files used for the original inventory and observations |
| PR #115 base | `7320fd7335d9e8c07e0b026ff18e0f737d234f66` | The exact `main` commit from which the documentation PR branch was created |
| Earlier PR #115 branch revision | `f70cf1fe1b1d9021bd8321d878b68c8b8b3ff0a1` | `HISTORICAL`: an intermediate commit of this branch, not its current head. Read the current head from the PR itself |

**OBSERVED:** GitHub's commit comparison reports that the PR base and historical audit commit have diverged: 22 commits are on the PR-base side and 2 commits are on the historical-audit side of their common ancestor `75aab9ada46980cd03b406db358416dd77443357`. Therefore the historical audit is not a current inventory of the PR base.

**OBSERVED at the PR base:** In addition to the historical language and sandbox surfaces, the repository now contains `docs/platform/`, `src/zen_platform/`, `tests/platform/`, `rust/zen-runtime-image/`, `tests/test_gvisor_real_runsc.py`, and `.github/workflows/runtime-image.yml`. The current gVisor backend and tests also contain later cleanup/stop-verification work absent from the old snapshot.

**Inventory rule:** The old snapshot's numeric file/test/workflow counts are intentionally not repeated as current counts. A complete per-file inventory was not performed at the PR base, so no current total is asserted here.

### 2.2 Historical audit method and inspected files

The original audit at `a3d3dbd907eec33fead884a1a7aa209ff3d0fd54` used the GitHub repository tree plus selected file reads. The following files were individually inspected for that audit:

- `AGENTS.md`
- `AI_RULES.yaml`
- `RULES.md`
- `SECURITY.md`
- `README.md`
- `pyproject.toml`
- `.github/workflows/ci.yml`
- `src/zen/sandbox/contracts.py`
- `src/zen/sandbox/gvisor_backend.py`
- `src/zen/sandbox/runtime.py`
- `docs/engineering/ZB-07_EVIDENCE.md`
- `docs/engineering/ZB-07_CHANGE_PLAN.md`

The original tree listing exposed paths, but the contents of files outside this explicit list were not individually inspected. The historical file-count observations were limited to that tree snapshot and are not current inventory facts.

### 2.3 Additional files inspected for this PR-base revalidation

The following files were re-read at `main` / PR base or the corresponding PR branch as part of this documentation and gVisor review:

- Governance: `AGENTS.md`, `AI_RULES.yaml`, `RULES.md`, `SECURITY.md`, `docs/engineering/governance/README.md`, `docs/engineering/governance/OWNER_AUTHORITY_AND_CHANGE_CONTROL.md`.
- Product/platform: `README.md`, `docs/platform/README.md`, `docs/platform/ARCHITECTURE.md`, `docs/platform/AUDIT.md`, `docs/platform/ROADMAP.md`, `docs/platform/THREAT_MODEL.md`, `docs/engineering/ZEAI-01_ARCHITECTURE.md`.
- Contracts/evidence: `docs/engineering/contracts/ZEN_SANDBOX_EXECUTION_CONTRACT.md`, `docs/engineering/contracts/ZEN_SANDBOX_EVIDENCE_CONTRACT.md`, `docs/engineering/audits/GVISOR_FIVE_CONTROL_ENFORCEMENT_MATRIX.md`, `docs/engineering/ZB-07_EVIDENCE.md`, `docs/engineering/ZB-07_CHANGE_PLAN.md`, `docs/engineering/ZIIF-01_EVIDENCE.md`, `docs/engineering/ZSS_PUBLIC_API_CONTRACT.md`.
- Source/tests/configuration: `src/zen/sandbox/contracts.py`, `src/zen/sandbox/gvisor_backend.py`, `src/zen/sandbox/runtime.py`, `tests/test_gvisor_backend.py`, `pyproject.toml`, `.github/workflows/ci.yml`, `apps/control-center/index.html`, `docs/design/dashboard/README.md`, `docs/design/dashboard/index.html`.

**Not individually inspected:** Other files outside the lists above, every test module, every workflow implementation, every platform source/test module, every UI asset, and all host/runtime configuration. No complete documentation registry was extracted automatically.

## 3. Audit limitations and evidence discipline

- No tests or syntax-compilation command were run as part of the original documentation audit.
- No local Termux workspace, VPS, production host, or deployed service was inspected.
- No live `runsc` workload, namespace, mount, cgroup, process-tree, network, filesystem, or secret-isolation test was performed in this documentation audit.
- No security certification, platform acceptance, or independent host-enforcement proof is claimed.
- A GitHub workflow definition is not a workflow result; a workflow result is evidence only for the exact commit, job, environment, and checks it actually ran.
- A source file or test file existing does not establish that its behavior is correct or proven.

## 4. Product identity and strategy

### 4.1 Preserve the identity layers

| Identity | Meaning | Documentation treatment |
|---|---|---|
| ZEN Programming Language | Existing repository and implementation identity | Preserve root README, package name, language API, and public language identity |
| ZEAI | Engineering intelligence, verification, and orchestration architecture | Describe as an architecture/subsystem; stage-gate implementation claims |
| ZEN AI Execution Infrastructure Platform | Owner-approved strategic direction | Describe as the platform direction around the existing project; do not imply end-to-end completion |
| AI Execution Trust | Intended assurance standard for the platform | Treat as PLANNED / strategic until requirements, controls, evidence, and independent acceptance are defined and met |
| AI Execution Trust Platform | Owner-stated positioning for the platform with that assurance goal | Use as positioning, never as a certification claim |

The Owner states three architectural directions. They are a way to group documentation, not evidence that a subsystem of that name exists:

| Direction | Scope | Current documentation entry point | Status |
|---|---|---|---|
| ZEN Intelligence | Engineering intelligence and verification orchestration | `ZEAI-01_ARCHITECTURE.md` | `SPECIFIED` in part |
| ZEN Execution | Isolated workload execution | Sandbox contracts and `src/zen/sandbox/` | `IMPLEMENTED` in part; enforcement `UNKNOWN` |
| ZEN Governance | Authority, policy, evidence, and change control | Root governance files and `docs/engineering/governance/` | `SPECIFIED` |

### 4.2 Current platform-document status

**OBSERVED:** `docs/platform/README.md` labels its document set DRAFT for Owner review and records a historical baseline of `1208e64f35c51c52d4982844dfbc07b7e28150fa`. Its `AUDIT.md` also records that historical baseline. These documents must be read as baseline-bound drafts, not as a current complete inventory.

**OBSERVED at the PR base:** Some platform source and test artifacts now exist, including identity, policy, gateway, and platform test modules. The PR-base commit comparison also identifies runtime-image implementation and tests.

**UNKNOWN / NOT_TESTED:** End-to-end authentication, authorization, durable admission, orchestration, scheduling, runtime image execution, evidence integrity, billing, operational readiness, and AI Execution Trust acceptance are not established by this documentation audit. Do not copy older platform-audit statements forward as current facts without rechecking their exact baseline.

## 5. Documentation authority and source-of-truth hierarchy

1. Explicit current Owner instruction and approval.
2. Root governance: `AGENTS.md`, `AI_RULES.yaml`, and `RULES.md`.
3. `SECURITY.md` for security requirements and security-boundary decisions.
4. Owner-approved contracts and architecture documents within their stated scope.
5. Source implementation and tests for what code does; test results for what was actually exercised.
6. Evidence ledgers and exact CI/host records for verification outcomes.
7. Engineering plans, audits, roadmaps, and proposals within their stated baselines.
8. Root README and `docs/README.md` as user-facing summaries/navigation, not normative authority.

A genuine conflict must be surfaced to the Owner. This blueprint does not create authority, amend security contracts, or replace the root governance hierarchy.

## 6. Documentation responsibility map

The roles below describe responsibility boundaries, not named assignees. No individual document owner roster was established by this audit.

| Domain | Canonical documents / artifacts | Responsibility |
|---|---|---|
| Product and strategy | `README.md`, `docs/platform/README.md`, `docs/platform/ARCHITECTURE.md`, `docs/platform/ROADMAP.md` | Owner approves identity, strategy, scope, and public claims |
| Architecture and engineering | `docs/architecture/`, `docs/engineering/ZEAI-01_*`, `docs/platform/ARCHITECTURE.md`, milestone plans | Architecture maintainer keeps component boundaries and dependency maps aligned with source |
| Runtime and execution | `docs/engineering/contracts/ZEN_SANDBOX_*.md`, `docs/sandbox/`, `src/zen/sandbox/`, relevant tests | Runtime maintainer owns implementation mapping; security reviewer checks contract fidelity |
| API and developer experience | `docs/02-installation.md`, `docs/03-language-specification.md`, `docs/engineering/ZSS_PUBLIC_API_CONTRACT.md`, root README | Language/API maintainer keeps examples and exported API aligned with implementation |
| Security and governance | `AGENTS.md`, `AI_RULES.yaml`, `RULES.md`, `SECURITY.md`, `docs/engineering/governance/` | Owner is final authority; security reviewer maintains evidence and flags boundary changes |
| Evidence and observability | `docs/engineering/*EVIDENCE*.md`, `docs/engineering/audits/`, CI artifacts and run records | Verification/evidence owner binds every result to commit, command, environment, and artifact |
| ZEN Control Center | `apps/control-center/`, `docs/design/dashboard/` | UI maintainer documents actual interface behavior; no backend capability is inferred from a static demo |
| Commercial and operations | `docs/platform/ROADMAP.md` and future Owner-approved operational records | Owner/product-operations role owns pricing, billing, support, SLA, deployment, and runbooks; these are not yet documented as a complete canonical set |

## 7. Documentation registry and navigation model

`docs/README.md` is the canonical navigation index for these eight domains:

1. Product and strategy.
2. Architecture and engineering.
3. Runtime and execution.
4. API and developer experience.
5. Security and governance.
6. Evidence and observability.
7. ZEN Control Center.
8. Commercial and operations.

The registry is deliberately implemented as an index plus this responsibility blueprint rather than a second catalogue of duplicated summaries. Each domain points to existing canonical documents. Do not create empty placeholder documents to make a domain appear complete.

### 7.1 Status vocabulary

Use implementation status and verification status as separate dimensions:

| Status | Meaning |
|---|---|
| `SPECIFIED` | A contract or design describes the behavior; implementation is not implied |
| `IMPLEMENTED` | Relevant source code exists; correctness and enforcement are not implied |
| `PLANNED` | Approved or proposed future work not yet implemented |
| `PROVEN` | The exact stated property has sufficient, current, independently reviewable evidence for its scope |
| `FAILED` | The stated test/control/acceptance condition failed |
| `UNKNOWN` | Available evidence is insufficient or conflicting |
| `NOT_TESTED` | No relevant test or verification was executed |

Use the repository's evidence labels alongside those statuses: `OBSERVED`, `DERIVED`, `ASSUMED`, `UNKNOWN`, `NOT_TESTED`, and `HISTORICAL`. These are evidence descriptors, not interchangeable implementation statuses.

Rules:
- `IMPLEMENTED` never implies `PROVEN`.
- A passing unit/mock test proves only the behavior it actually exercises.
- `UNKNOWN` is never `PROVEN`.
- A failed or missing verification result must not be described as success.
- A status is always scoped to a named requirement, commit, environment, and evidence record.

### 7.2 Change history

Maintain a short revision record in this blueprint when its scope changes. Preserve the original audit commit and the PR-base revalidation as separate historical facts. Do not overwrite older evidence to make it appear that it was collected on a newer commit.

### 7.3 Coverage of the documentation direction

This table records what was found by file name and keyword search, plus a read of the platform drafts. It is not a full content audit, and "partial" does not mean accepted or verified.

| Topic | Coverage | Existing source | Dependency or next step |
|---|---|---|---|
| Product requirements | Gap | Platform roadmap holds milestones only | Owner-approved requirements with stable IDs |
| System architecture | Partial (draft) | `docs/platform/ARCHITECTURE.md` | Owner review; refresh its baseline |
| Runtime architecture | Partial | `ZEN_SANDBOX_ARCHITECTURE.md`, `docs/sandbox/` | Runtime image decision (OD-P2) |
| Security and threat model | Partial (drafts) | `SECURITY.md`, sandbox and platform threat models | Independent review |
| API contract | Partial | `ZSS_PUBLIC_API_CONTRACT.md` covers the language API only | Platform HTTP API contract (OD-P3) |
| Python and TypeScript SDK | Gap, `PLANNED` | Roadmap M9 | Platform API contract first |
| MCP and A2A | Gap, `PLANNED` | Roadmap M10 | M9 |
| Dashboard / Control Center | Partial (static demo) | `docs/design/dashboard/` | Backend contract before an operator guide |
| Data model | Gap | Contract fields in the platform architecture draft | Durable store decision (OD-P1) |
| Billing and usage metering | Partial (draft contract) | Platform architecture "Billing events", roadmap M11 | OD-P6 |
| Feature acceptance matrix | Gap (platform-wide) | Roadmap verification matrix covers early milestones | Capability and requirement registry |
| Runtime assurance | Partial | Sandbox evidence contract, five-control enforcement matrix | Host evidence |
| Operations and SRE | Gap | None identified | Deployment model (OD-P3) |
| Observability | Gap | Evidence contract is not an operational observability design | Deployment model |
| Incident response | Gap | None identified; `SECURITY.md` covers reporting and exposure handling | Named operating roles |
| Release and change management | Partial | Governance guides, `CHANGELOG.md` | Release procedure |

Fill a gap when its dependency is decided. Do not add empty placeholder files.

## 8. Source, tests, contracts, and evidence traceability

For every significant capability, maintain this chain:

`Owner decision / requirement → normative contract → architecture → source implementation → tests → executed result → evidence record → user-facing documentation`

A traceability entry should identify:
- Stable requirement or capability ID.
- Owner decision and normative contract section.
- Source path and relevant symbol/interface.
- Test path and test identifier.
- Exact tested commit, command, environment, exit status, and CI run/job or host evidence.
- Status (`SPECIFIED`, `IMPLEMENTED`, `PLANNED`) and verification result (`PROVEN`, `FAILED`, `UNKNOWN`, `NOT_TESTED`).
- Known limitations, platform assumptions, evidence freshness, and documentation entry point.

### 8.1 Example: gVisor cleanup / CP-2

- **Normative sources:** `SECURITY.md`, the Owner-approved sandbox execution and evidence contracts, and the applicable gVisor enforcement/audit documents.
- **Implementation:** `src/zen/sandbox/gvisor_backend.py`, particularly `CleanupReport`, `_verify_stopped()`, and `_cleanup()`.
- **Tests:** `tests/test_gvisor_backend.py` and the separately scoped `tests/test_gvisor_real_runsc.py`.
- **Required semantics:** distinguish termination request from independent stop verification; query runtime state; accept only the exact documented not-found response for the expected container; delete only when safe; preserve state when stop/deletion cannot be verified; record all cleanup outcomes.
- **Evidence rule:** mock/unit tests verify orchestration branches only. Real-runsc tests do not automatically prove host isolation. Host-level evidence must be separately bound to the exact runtime, host, policy, and commit.

## 9. Repository surfaces and documentation drift observed at PR base

### 9.1 Language and developer experience

**OBSERVED:** Root README and `pyproject.toml` retain the ZEN language identity and package `zen-language`. The ZSS public API contract describes the current Python-facing language API as an engineering prototype, not a production-ready service.

### 9.2 Platform and ZEAI

**OBSERVED:** Platform docs are drafts. Source and test files exist for some platform components, but the presence of gateway, identity, or policy code does not prove complete platform workflows, deployment, billing, or operational readiness.

**DERIVED:** The index should link both language documentation and platform drafts while clearly distinguishing their maturity and authority.

### 9.3 Sandbox and gVisor

**OBSERVED:** The sandbox contract defines process, filesystem, network, resource, and secret isolation dimensions. `SECURITY.md` states that gVisor `runsc` is the approved Linux isolation target and that missing or unverifiable controls must fail closed.

**OBSERVED at the PR base:** `main` contains independent stop verification through `runsc state`, including the exact expected-container not-found condition. At this base, however, the backend does not independently verify container absence after `runsc delete`; a successful delete exit code is not itself proof of deletion.

**PR #116 candidate snapshot (not yet merged):** At head `2ce28ae9a32bacc912941ae0e59dc25ce0e71be5`, the backend adds `CleanupReport.delete_verification_attempted`, `delete_verified`, `delete_verification_error`, `stop_verification_result`, aggregate `cleanup_error`, and `cleanup_status`. Its `_verify_absent()` polls `runsc state` after delete and accepts only the exact not-found response for the expected container. `delete_succeeded` records the command result; `delete_verified` records the independent absence observation. State-directory removal requires either a verified already-absent container or a verified stopped container followed by verified absence. These additions are **IMPLEMENTED on the PR #116 branch only**, not on the PR base until that PR is merged.

**Traceability:** The candidate implementation is in `src/zen/sandbox/gvisor_backend.py`; its failure-path coverage is in `tests/test_gvisor_backend.py`, including tests for successful command without verified absence, non-exact not-found output, repeated cleanup, and evidence serialization. PR #116 does not depend on PR #115 for runtime behavior; this is a one-way documentation note, not a merge dependency.

**UNKNOWN / NOT_TESTED by this documentation audit:** No actual host-level five-control enforcement proof is established by this blueprint. A successful real-runsc smoke/integration workflow is scoped evidence for the tested runner and workload, not proof of all five isolation controls on a VPS or production host.

### 9.4 Control Center

**OBSERVED:** `apps/control-center/index.html` and `docs/design/dashboard/` provide UI/design artifacts. The inspected artifact is a static/demo interface; a connected production backend, live telemetry, or operational control path is not established by its existence.

### 9.5 Commercial and operations

**OBSERVED:** The platform roadmap describes metering/billing as later work. The inspected documentation set does not establish current prices, invoicing/settlement, SLAs, support operations, or a production deployment/runbook model.

**UNKNOWN:** Commercial and operational readiness. Do not fill this gap with invented commitments or placeholder manuals.

## 10. Documentation maintenance workflow

For each documentation change:

1. Record repository, branch, exact base/head commit, date, and scope.
2. Identify the normative source documents and the responsible role.
3. Check whether the target document is current, draft, proposed, or historical.
4. Update the navigation index only when paths or canonical entry points change.
5. Resolve every relative Markdown link against the intended branch.
6. Check for duplicate index entries and conflicting terminology.
7. Bind implementation claims to source and tests; bind verification claims to executed evidence.
8. Review the complete diff for accidental source/config/dependency changes.
9. Record exact CI results separately from local or host tests.
10. Preserve historical baselines and disclose unresolved gaps.

Do not duplicate normative requirements in the index. Link to the source of truth and summarize only the minimum needed for navigation.

## 11. Explicit limitations and non-claims

- No production source, tests, runtime configuration, or security policy was changed by this documentation blueprint.
- No isolation control is declared enabled or independently enforced by this document.
- No tests, benchmarks, real-runsc workload, penetration test, or host isolation check was run as part of the historical documentation audit.
- No Termux or VPS validation is claimed.
- No product identity, package name, public API, or Owner-approved security contract was changed.
- No pricing, billing, SLA, deployment, or commercial readiness claim is made.
- No merge, release, or deployment was performed.

**Assessment:** The repository's documentation can support the Owner-approved platform direction while preserving ZEN's current language identity and ZEAI's distinct role. The next improvements should be incremental, baseline-bound, and traceable—not a broad rewrite or an unsupported readiness claim.
