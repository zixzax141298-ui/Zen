# ZEN Documentation Index

**Repository:** `zixzax141298-ui/Zen`  
**Index role:** Navigation only. It does not supersede Owner-approved governance, contracts, implementation, or evidence.

Use each document's own status, baseline, scope, and evidence before treating it as current. A link means the referenced artifact exists; it does not mean the feature is complete or verified.

## Start here

| Need | Start with |
|---|---|
| Existing repository identity, language, CLI, and Python API | [Root README](../README.md) |
| Documentation structure, ownership, status, and baseline rules | [Repository Documentation Blueprint](engineering/REPOSITORY_DOCUMENTATION_BLUEPRINT.md) |
| Historical and current change record | [CHANGELOG](../CHANGELOG.md) |

## 1. Product and strategy

- [ZEN Programming Language — current repository identity](../README.md)
- [ZEAI architecture — engineering intelligence and orchestration direction](engineering/ZEAI-01_ARCHITECTURE.md)
- [ZEN AI Execution Platform document set](platform/README.md)
- [Platform architecture (draft)](platform/ARCHITECTURE.md)

The platform direction extends the product strategy; it does not silently replace the existing ZEN language/package identity. The platform documents are drafts and must be read with their stated baselines and limitations.

## 2. Architecture and engineering

- [Architecture boundaries](architecture/boundaries.md)
- [Platform architecture (draft)](platform/ARCHITECTURE.md)
- [ZEAI architecture](engineering/ZEAI-01_ARCHITECTURE.md)
- [ZEAI baseline audit](engineering/ZEAI-01_BASELINE_AUDIT.md)
- [ZEAI change plan](engineering/ZEAI-01_CHANGE_PLAN.md)
- [ZEAI threat model](engineering/ZEAI-01_THREAT_MODEL.md)
- [ZEAI defense in depth](engineering/ZEAI_DEFENSE_IN_DEPTH.md)
- [ZEAI sandbox isolation](engineering/ZEAI_SANDBOX_ISOLATION.md)
- [CORE-01 audit](engineering/CORE-01_AUDIT.md)
- [ZB-07 change plan](engineering/ZB-07_CHANGE_PLAN.md)
- [ZB-07 gap analysis](engineering/ZB-07_GAP_ANALYSIS.md)
- [ZB-07 requirement audit](engineering/ZB-07_REQUIREMENT_AUDIT.md)
- [ZB-07 verification matrix](engineering/ZB-07_VERIFICATION_MATRIX.md)
- [ZIIF-01 change plan](engineering/ZIIF-01_CHANGE_PLAN.md)
- [NC-0 C backend foundation](engineering/NC-0_C_BACKEND_FOUNDATION.md)
- [NC-1 self-contained backend](engineering/NC-1_SELF_CONTAINED_BACKEND.md)
- [NC-2 IR optimizations](engineering/NC-2_IR_OPTIMIZATIONS.md)

## 3. Runtime and execution

- [ZEN sandbox architecture contract](engineering/contracts/ZEN_SANDBOX_ARCHITECTURE.md)
- [ZEN sandbox execution contract](engineering/contracts/ZEN_SANDBOX_EXECUTION_CONTRACT.md)
- [ZEN sandbox failure recovery contract](engineering/contracts/ZEN_SANDBOX_FAILURE_RECOVERY.md)
- [Sandbox workload execution contract](sandbox/PR1-WORKLOAD-EXECUTION-CONTRACT.md)
- [Trusted artifact runtime staging](sandbox/PR2-TRUSTED-ARTIFACT-RUNTIME-STAGING.md)
- [Sandbox runtime implementation](../src/zen/sandbox/runtime.py)
- [gVisor backend implementation](../src/zen/sandbox/gvisor_backend.py)
- [Sandbox runtime contracts](../src/zen/sandbox/contracts.py)
- [Sandbox orchestration tests](../tests/test_sandbox.py)
- [gVisor backend tests](../tests/test_gvisor_backend.py)
- [gVisor real-runsc integration tests](../tests/test_gvisor_real_runsc.py)

## 4. API and developer experience

- [Installation guide](02-installation.md)
- [Language specification](03-language-specification.md)
- [ZSS-01 grammar baseline](engineering/ZSS-01_GRAMMAR_BASELINE.md)
- [ZSS-02 governance, rule lifecycle, and compatibility](engineering/ZSS-02_GOVERNANCE_RULE_LIFECYCLE_COMPATIBILITY.md)
- [ZSS-03 grammar conformance design](engineering/ZSS-03_GRAMMAR_CONFORMANCE_DESIGN.md)
- [ZSS-04 semantic boundary](engineering/ZSS-04_SEMANTIC_BOUNDARY.md)
- [ZSS-05 design specification](engineering/ZSS-05_ZSS_DESIGN_SPECIFICATION.md)
- [ZSS-06 Array grammar v0.2](engineering/ZSS-06_ARRAY_GRAMMAR_V0_2.md)
- [ZSS document status](engineering/ZSS_DOCUMENT_STATUS.md)
- [ZSS open-question verification evidence](engineering/ZSS_OQ_VERIFICATION_EVIDENCE.md)
- [ZSS public API contract](engineering/ZSS_PUBLIC_API_CONTRACT.md)
- [Language foundation contracts RFC](engineering/contracts/RFC_LANGUAGE_FOUNDATION_CONTRACTS.md)
- [Language foundation acceptance-test inventory](engineering/contracts/ACCEPTANCE_TEST_INVENTORY.md)
- [Language foundation traceability matrix](engineering/contracts/TRACEABILITY_MATRIX.md)
- [Contract package version](engineering/contracts/VERSION)

## 5. Security and governance

Root governance is authoritative within its Owner-approved scope. The documents below supplement, and do not override, the root governance or security contracts.

- [Agent governance](../AGENTS.md)
- [AI engineering rules](../AI_RULES.yaml)
- [Engineering rules](../RULES.md)
- [Security policy and requirements](../SECURITY.md)
- [Governance document guide](engineering/governance/README.md)
- [Owner authority and change control](engineering/governance/OWNER_AUTHORITY_AND_CHANGE_CONTROL.md)
- [Owner report standard](engineering/governance/OWNER_REPORT_STANDARD.md)
- [PR lifecycle and self-review](engineering/governance/PR_LIFECYCLE_AND_SELF_REVIEW.md)
- [Workspace and change hygiene](engineering/governance/WORKSPACE_AND_CHANGE_HYGIENE.md)
- [ZEN sandbox threat model](engineering/contracts/ZEN_SANDBOX_THREAT_MODEL.md)
- [gVisor five-control enforcement matrix](engineering/audits/GVISOR_FIVE_CONTROL_ENFORCEMENT_MATRIX.md)
- [gVisor host compatibility and backend design](engineering/audits/GVISOR_HOST_COMPATIBILITY_AND_BACKEND_DESIGN.md)

## 6. Evidence and observability

- [ZEN sandbox evidence contract](engineering/contracts/ZEN_SANDBOX_EVIDENCE_CONTRACT.md)
- [ZB-07 evidence ledger](engineering/ZB-07_EVIDENCE.md)
- [ZIIF-01 evidence ledger](engineering/ZIIF-01_EVIDENCE.md)
- [gVisor five-control enforcement matrix](engineering/audits/GVISOR_FIVE_CONTROL_ENFORCEMENT_MATRIX.md)
- [Sandbox foundation S1–S3 final verification](engineering/audits/SANDBOX_FOUNDATION_S1_S3_FINAL_VERIFICATION.md)
- [Platform architecture audit](platform/AUDIT.md)
- [M1 lexer capability audit](engineering/audits/M1_LEXER_CAPABILITY_AUDIT.md)
- [M2 parser capability audit](engineering/audits/M2_PARSER_CAPABILITY_AUDIT.md)
- [M3 AST and ZASI capability audit](engineering/audits/M3_AST_ZASI_CAPABILITY_AUDIT.md)
- [M4 semantic analyzer capability audit](engineering/audits/M4_SEMANTIC_ANALYZER_CAPABILITY_AUDIT.md)
- [M5 interpreter capability audit](engineering/audits/M5_INTERPRETER_CAPABILITY_AUDIT.md)
- [CI workflow](../.github/workflows/ci.yml)
- [gVisor host validation workflow](../.github/workflows/gvisor-host-validation.yml)
- [Runtime image workflow](../.github/workflows/runtime-image.yml)

Evidence records must identify the exact commit, environment, command, outcome, and limitations. A workflow definition or test file is not a test result.

## 7. ZEN Control Center

- [Control Center source/demo](../apps/control-center/index.html)
- [Dashboard design overview](design/dashboard/README.md)
- [Dashboard design prototype](design/dashboard/index.html)

The inspected Control Center artifact is a static/demo interface. Do not infer a connected backend, live operational telemetry, or production control capability from the UI alone. A dedicated operator guide was not identified in the inspected documentation set.

## 8. Commercial and operations

- [Platform roadmap, including proposed metering and billing work](platform/ROADMAP.md)

**Documentation gap:** No canonical pricing, invoicing/settlement, SLA/support, deployment runbook, or commercial operations manual was identified in the inspected documentation set. The roadmap's future billing milestone is not evidence that billing or commercial operations are implemented. Do not create placeholder documents merely to fill this section.

## Additional engineering records

- [Array equality proposal](engineering/proposals/ARRAY_EQUALITY_PROPOSAL.md)
- [PR #62 description](engineering/pull-requests/PR_62_DESCRIPTION.md)
- [PR A body](engineering/contracts/PR_A_BODY.md)

## Index maintenance

1. Keep this file as a navigation index, not a competing source of truth.
2. Before relying on an engineering document, inspect its **status**, **baseline commit/ref**, **scope**, and **evidence**.
3. Keep each canonical document listed once; remove or update links when paths move or retire.
4. Distinguish specified, implemented, planned, and independently verified behavior.
5. Preserve historical records and label stale baselines; do not silently rewrite their evidence.
6. Do not infer production readiness, sandbox isolation, host configuration, deployment state, or commercial capability from documentation alone.
