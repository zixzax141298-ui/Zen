# ZEN Documentation Index

**Repository:** `zixzax141298-ui/Zen`  
**Indexed baseline:** `a3d3dbd907eec33fead884a1a7aa209ff3d0fd54`  
**Index status:** Navigation aid; it does not supersede Owner-approved governance, contracts, or implementation.

This index describes the documentation paths present in the indexed repository tree. Individual engineering documents may describe older commits, proposals, or historical states. Always check each document's own baseline, status, scope, and evidence before treating it as current.

## Start here

| Need | Start with |
|---|---|
| Project identity, installation, CLI, API overview | [Root README](../README.md) |
| Current release/change history | [CHANGELOG](../CHANGELOG.md) |
| Installation instructions | [Installation guide](02-installation.md) |
| Language behavior | [Language specification](03-language-specification.md) |
| Repository and engineering governance | [AGENTS.md](../AGENTS.md), [AI_RULES.yaml](../AI_RULES.yaml), [RULES.md](../RULES.md) |
| Security requirements | [SECURITY.md](../SECURITY.md) |
| Engineering document map and baseline caveats | [Repository Documentation Blueprint](engineering/REPOSITORY_DOCUMENTATION_BLUEPRINT.md) |

## Governance and authority

Root governance files are authoritative within their Owner-approved scope. The following documents supplement them and do not create a higher authority:

- [Governance document guide](engineering/governance/README.md)
- [Owner authority and change control](engineering/governance/OWNER_AUTHORITY_AND_CHANGE_CONTROL.md)
- [Owner report standard](engineering/governance/OWNER_REPORT_STANDARD.md)
- [PR lifecycle and self-review](engineering/governance/PR_LIFECYCLE_AND_SELF_REVIEW.md)
- [Workspace and change hygiene](engineering/governance/WORKSPACE_AND_CHANGE_HYGIENE.md)

## Language, syntax, and public contracts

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

## Architecture, engineering plans, and audits

- [Architecture boundaries](architecture/boundaries.md)
- [CORE-01 audit](engineering/CORE-01_AUDIT.md)
- [ZEAI architecture](engineering/ZEAI-01_ARCHITECTURE.md)
- [ZEAI baseline audit](engineering/ZEAI-01_BASELINE_AUDIT.md)
- [ZEAI change plan](engineering/ZEAI-01_CHANGE_PLAN.md)
- [ZEAI threat model](engineering/ZEAI-01_THREAT_MODEL.md)
- [ZEAI defense in depth](engineering/ZEAI_DEFENSE_IN_DEPTH.md)
- [ZEAI sandbox isolation](engineering/ZEAI_SANDBOX_ISOLATION.md)
- [ZB-07 change plan](engineering/ZB-07_CHANGE_PLAN.md)
- [ZB-07 evidence ledger](engineering/ZB-07_EVIDENCE.md)
- [ZB-07 gap analysis](engineering/ZB-07_GAP_ANALYSIS.md)
- [ZB-07 requirement audit](engineering/ZB-07_REQUIREMENT_AUDIT.md)
- [ZB-07 verification matrix](engineering/ZB-07_VERIFICATION_MATRIX.md)
- [ZIIF-01 change plan](engineering/ZIIF-01_CHANGE_PLAN.md)
- [ZIIF-01 evidence](engineering/ZIIF-01_EVIDENCE.md)
- [CORE-01 audit](engineering/CORE-01_AUDIT.md)
- [NC-0 C backend foundation](engineering/NC-0_C_BACKEND_FOUNDATION.md)
- [NC-1 self-contained backend](engineering/NC-1_SELF_CONTAINED_BACKEND.md)
- [NC-2 IR optimizations](engineering/NC-2_IR_OPTIMIZATIONS.md)

## Sandbox architecture, contracts, and verification

- [ZEN sandbox architecture](engineering/contracts/ZEN_SANDBOX_ARCHITECTURE.md)
- [ZEN sandbox execution contract](engineering/contracts/ZEN_SANDBOX_EXECUTION_CONTRACT.md)
- [ZEN sandbox evidence contract](engineering/contracts/ZEN_SANDBOX_EVIDENCE_CONTRACT.md)
- [ZEN sandbox threat model](engineering/contracts/ZEN_SANDBOX_THREAT_MODEL.md)
- [ZEN sandbox failure recovery](engineering/contracts/ZEN_SANDBOX_FAILURE_RECOVERY.md)
- [gVisor five-control enforcement matrix](engineering/audits/GVISOR_FIVE_CONTROL_ENFORCEMENT_MATRIX.md)
- [gVisor host compatibility and backend design](engineering/audits/GVISOR_HOST_COMPATIBILITY_AND_BACKEND_DESIGN.md)
- [Sandbox foundation S1–S3 final verification](engineering/audits/SANDBOX_FOUNDATION_S1_S3_FINAL_VERIFICATION.md)
- [Sandbox workload execution contract](sandbox/PR1-WORKLOAD-EXECUTION-CONTRACT.md)
- [Trusted artifact runtime staging](sandbox/PR2-TRUSTED-ARTIFACT-RUNTIME-STAGING.md)

## Component capability audits

- [M1 lexer capability audit](engineering/audits/M1_LEXER_CAPABILITY_AUDIT.md)
- [M2 parser capability audit](engineering/audits/M2_PARSER_CAPABILITY_AUDIT.md)
- [M3 AST and ZASI capability audit](engineering/audits/M3_AST_ZASI_CAPABILITY_AUDIT.md)
- [M4 semantic analyzer capability audit](engineering/audits/M4_SEMANTIC_ANALYZER_CAPABILITY_AUDIT.md)
- [M5 interpreter capability audit](engineering/audits/M5_INTERPRETER_CAPABILITY_AUDIT.md)

## Proposals and pull-request records

- [Array equality proposal](engineering/proposals/ARRAY_EQUALITY_PROPOSAL.md)
- [PR #62 description](engineering/pull-requests/PR_62_DESCRIPTION.md)
- [PR A body](engineering/contracts/PR_A_BODY.md)

## User interface and design

- [Dashboard design overview](design/dashboard/README.md)
- [Dashboard design prototype](design/dashboard/index.html)

## Maintenance and evidence rules

1. Treat this file as a navigation index, not a status authority.
2. Before relying on an engineering document, inspect its **status**, **baseline commit/ref**, **scope**, and **evidence** sections.
3. Use `OBSERVED`, `DERIVED`, `ASSUMED`, `UNKNOWN`, and `NOT_TESTED` accurately. A source file or test existing does not mean the behavior has passed verification.
4. Keep proposals, specifications, implementation records, and verification evidence distinct.
5. Update this index when documentation paths are added, moved, or retired. Do not silently delete historical engineering records.
6. Do not infer production readiness, sandbox isolation, host configuration, or deployment state from documentation alone.

See [Repository Documentation Blueprint](engineering/REPOSITORY_DOCUMENTATION_BLUEPRINT.md) for the baseline inventory, known documentation drift, and maintenance recommendations.
