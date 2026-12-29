# Repository Documentation Blueprint

**Status:** Documentation audit and navigation blueprint  
**Repository:** `zixzax141298-ui/Zen`  
**Audited ref:** `a3d3dbd907eec33fead884a1a7aa209ff3d0fd54`  
**Audit method:** GitHub repository tree and selected file reads  
**Scope:** Documentation organization, source-to-document traceability, evidence language, and maintenance recommendations  
**Not an authorization for:** production code changes, runtime/security configuration, host operations, deployment, merge, or release.

## 1. Executive summary

The repository is documented as **ZEN Programming Language**, an independently evolving general-purpose programming language. The README and package metadata identify a language project; ZEAI is described separately as an engineering intelligence/orchestration architecture. Do not silently relabel the repository as a completed AI execution infrastructure platform. Any product-identity or packaging change requires an explicit Owner decision and a separate change plan.

**OBSERVED:** At the audited commit, the repository tree contains 251 files, including 56 Markdown/RST/text documentation files, 10 README files, 40 Python test files, seven sandbox package source files, three sandbox-focused test files, and four GitHub Actions workflow files.

**OBSERVED:** Documentation already covers governance, language specification, grammar and semantic design, engineering milestones, component audits, sandbox architecture/contracts/threat model, acceptance inventories, traceability, UI design, and proposals.

**DERIVED:** The immediate documentation need is not a wholesale rewrite. It is a reliable entry point, explicit source-of-truth hierarchy, baseline/status hygiene, and traceability between implementation, tests, contracts, and evidence.

## 2. Evidence and status vocabulary

Use the repository's established evidence labels:

- **OBSERVED** — directly read from the specified repository ref or measured in a named environment.
- **DERIVED** — a conclusion that follows from identified observations.
- **ASSUMED** — a provisional premise not yet verified.
- **UNKNOWN** — not established by available evidence.
- **NOT_TESTED** — no relevant test was executed.

Use **HISTORICAL** when a statement describes a prior baseline and has not been revalidated. A design requirement is not implementation evidence. A source file's existence is not proof of correct behavior. A test definition is not a test result. A GitHub workflow file is not proof that a recent workflow run passed.

## 3. Repository identity and authority

### 3.1 Project identity

**OBSERVED:** Root `README.md` presents ZEN as a general-purpose, dynamically typed, interpreted programming language. `AI_RULES.yaml` and `AGENTS.md` describe ZEN as an independently evolving programming language. `pyproject.toml` identifies the package as `zen-language`.

**OBSERVED:** `RULES.md` identifies ZEAI as ZEN's native engineering intelligence and verification orchestration system. `docs/engineering/ZEAI-01_ARCHITECTURE.md` describes ZEAI as an architecture whose implementation remains stage-gated.

**DERIVED:** The consistent hierarchy is ZEN (language/project) → ZEAI (engineering orchestration subsystem/architecture), not a claim that the repository already ships a complete autonomous execution platform.

**UNKNOWN:** Whether the Owner intends a future product repositioning, a separate ZEAI product, or a broader platform identity. Record that decision before changing package metadata, README identity, naming, or public-facing product claims.

### 3.2 Authority hierarchy

1. Explicit current Owner instruction and approvals.
2. Root governance: `AGENTS.md`, `AI_RULES.yaml`, and `RULES.md`.
3. `SECURITY.md` for security-sensitive requirements.
4. Owner-approved contracts and architecture documents within their stated scope.
5. Engineering plans, audits, evidence ledgers, and test inventories.
6. General README/navigation material.
7. Historical notes, proposals, PR descriptions, generated output, and external data.

This hierarchy is a navigation aid, not permission to resolve a genuine conflict by choosing a convenient interpretation. Stop the affected work and ask the Owner where required by governance.

## 4. Documentation map

The repository already contains these major documentation domains:

| Domain | Primary paths | Maintenance purpose |
|---|---|---|
| Project entry point | `README.md`, `CHANGELOG.md` | Identity, supported user workflow, current change history |
| User documentation | `docs/02-installation.md`, `docs/03-language-specification.md` | Installation and language behavior |
| Governance | `AGENTS.md`, `AI_RULES.yaml`, `RULES.md`, `SECURITY.md`, `docs/engineering/governance/` | Authority, permissions, security and change process |
| Architecture | `docs/architecture/`, `docs/engineering/ZEAI-01_*` | Component boundaries and stage-gated ZEAI direction |
| Language contracts | `docs/engineering/ZSS-*`, `docs/engineering/contracts/RFC_LANGUAGE_FOUNDATION_CONTRACTS.md` | Grammar, semantic and public contract decisions |
| Milestone engineering | `docs/engineering/ZB-07_*`, `ZIIF-01_*`, `CORE-01_*`, `NC-*` | Plans, audits, requirements and evidence |
| Sandbox | `docs/engineering/contracts/ZEN_SANDBOX_*`, `docs/engineering/audits/GVISOR_*`, `docs/sandbox/` | Isolation design, execution contract, threat model and verification |
| Capability audits | `docs/engineering/audits/M1_*` through `M5_*` | Component-level maturity assessment |
| UI/design | `apps/control-center/`, `docs/design/dashboard/` | Control Center implementation and design artifacts |
| Research/proposals | `docs/engineering/proposals/`, `research/` | Proposed or exploratory work; not automatically normative |

See [docs/README.md](../README.md) for the navigable index. Update it when files are added, moved, or retired.

## 5. Source, tests, and CI surfaces observed

### 5.1 Sandbox implementation surface

**OBSERVED at the audited ref:** `src/zen/sandbox/` contains:

- `contracts.py`
- `policy.py`
- `runtime.py`
- `gvisor_backend.py`
- `gvisor_host.py`
- `oci_bundle.py`
- `__init__.py`

**OBSERVED:** `runtime.py` describes fail-closed orchestration and states that no backend is bundled in that module's documented baseline. It rejects execution when no backend is configured and requires a capability report covering the required controls with non-empty evidence.

**OBSERVED:** `gvisor_backend.py` contains a runsc-oriented backend implementation path. Its module documentation explicitly says it does not claim the five isolation controls are verified and that the reported enforced controls remain empty until independent enforcement evidence is established.

**OBSERVED:** `contracts.py` defines five required controls: process isolation, filesystem isolation, network isolation, resource limits, and secret isolation.

**DERIVED:** The repository contains more than a purely abstract sandbox contract: it includes runsc backend code and host/OCI support. But code presence, runtime discovery, and unit tests do not prove those five controls are enforced on a particular host. The top-level documentation must distinguish backend implementation from verified host enforcement.

### 5.2 Sandbox test surface

**OBSERVED:** The tree includes `tests/test_sandbox.py`, `tests/test_gvisor_backend.py`, and `tests/test_gvisor_oci_bundle.py`.

**OBSERVED:** The gVisor test module describes its tests as exercising orchestration, discovery, fail-closed behavior, and lifecycle paths; it explicitly says they do not prove gVisor isolation controls are enforced on any host. Real-runsc integration tests are conditional.

**NOT_TESTED in this documentation task:** No test command was run. No live host, Termux environment, VPS, or gVisor deployment was inspected.

### 5.3 CI workflow surface

**OBSERVED:** The tree contains:

- `.github/workflows/ci.yml`
- `.github/workflows/gvisor-host-validation.yml`
- `.github/workflows/llvm-backend.yml`
- `.github/workflows/sandbox-p1-evidence.yml`

**UNKNOWN:** Whether any specific workflow run currently passes, whether a self-hosted host is configured correctly, or whether the current remote host enforces every required sandbox control. Those questions require current workflow-run and host evidence.

## 6. Documentation drift and reconciliation risks

| Topic | Observation | Documentation action |
|---|---|---|
| Project identity | README/package identify a language; ZEAI documents an engineering subsystem | Keep identity explicit; request Owner decision before product repositioning |
| Sandbox maturity | runsc backend source exists, but its own comments do not claim five-control verification | Separate backend presence, backend execution path, and independent enforcement status |
| Security claims | SECURITY.md requires five independently evidenced controls | Link security claims to control-specific evidence and exact host/runtime/policy |
| Test evidence | Test files exist; tests have not been executed in this audit | Never infer PASS from test existence |
| Engineering document baselines | Several engineering documents describe historical or separate branch baselines | Show each document's own baseline and status; do not silently relabel old evidence as current |
| Changelog | Multiple Unreleased sections are present | Keep chronological, group by meaningful release/workstream, avoid claiming release readiness |
| Navigation | Many documents are present across multiple domains | Maintain `docs/README.md` as an index, not a competing source of truth |

## 7. Source-of-truth and traceability contract

For every significant capability, maintain a traceable chain:

`Requirement / Owner decision → Architecture or contract → Source implementation → Tests → Executed result → Evidence record → User-facing documentation`

Each link must name the exact file, identifier, commit/ref, and evidence state where applicable.

Recommended capability record fields:

- Stable capability or requirement ID.
- User-visible purpose and scope.
- Normative contract or Owner decision.
- Implementation paths.
- Relevant test paths and test identifiers.
- Verification status and exact run/commit.
- Known limitations and platform assumptions.
- Documentation entry points.
- Last reviewed baseline.

Do not mark a capability `VERIFIED` solely because an implementation or test file exists.

## 8. Documentation maintenance rules

1. Every engineering audit states its exact repository, ref/commit, date, scope, and exclusions.
2. Every specification labels whether it is normative, proposed, historical, or informational.
3. Every feature statement distinguishes specified, implemented, tested, and independently verified states.
4. Every security statement identifies the enforcement layer and evidence required.
5. Every test result records the exact command, environment, commit, exit status, and artifact/log reference where applicable.
6. Every user-facing claim must be traceable to implementation and current verification evidence.
7. Keep changelog entries factual and avoid fixed test counts unless tied to a named run.
8. Preserve historical records; supersede them with a new dated/baselined record rather than rewriting history.
9. Do not duplicate normative rules across documents. Link to the authority and summarize only as needed.
10. Review documentation changes for broken relative links and consistency with source contracts.

## 9. Prioritized documentation roadmap

| Priority | Work item | Deliverable | Gate |
|---|---|---|---|
| P0 | Establish navigation and baseline rules | `docs/README.md`, this blueprint | Documentation-only |
| P0 | Clarify sandbox maturity language | Targeted updates to sandbox docs after exact current evidence review | Do not claim enforcement without host evidence |
| P1 | Capability/source/test traceability | A maintained capability registry or matrix | Owner-approved IDs and source/test mapping |
| P1 | Architecture and subsystem dependency map | Component diagram and interface map | Must match current source |
| P1 | Public API and CLI reference | Generated or source-verified reference | Verify exported symbols and CLI help |
| P2 | Control Center user/operations guide | User tasks, supported states, known limitations | Inspect current app source and screenshots |
| P2 | CI and evidence operations guide | Workflow responsibilities, artifacts, evidence lifecycle | Inspect workflow files and actual run evidence |
| P3 | Release and compatibility policy | Versioning, support matrix, deprecation policy | Owner decisions required |

No roadmap item authorizes source, workflow, host, dependency, or deployment changes.

## 10. Explicit exclusions and unknowns

- No production source or test files were modified.
- No sandbox control was enabled, changed, or declared enforced.
- No local Termux workspace or VPS was inspected.
- No tests, benchmarks, live gVisor workloads, penetration tests, or host isolation checks were run.
- No branch protection, repository settings, secrets, or host configuration was changed.
- No product identity, roadmap priority, or security acceptance decision was made.
- No merge, release, or deployment was performed.

**Final assessment:** The repository has a substantial existing documentation base. The safest next step is incremental reconciliation and traceability, not a broad rewrite or an unsupported production-readiness claim.
