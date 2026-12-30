# ZEN AI Execution Platform — design set

Status: **DRAFT for Owner review.** A contract is not evidence of implementation.
Baseline: \`main\` at \`1208e64f35c51c52d4982844dfbc07b7e28150fa\`.

| Document | Content |
|---|---|
| [AUDIT.md](AUDIT.md) | Phase 1: inventory, dependencies, tests, gaps |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Component ownership, contracts, failure behavior |
| [THREAT_MODEL.md](THREAT_MODEL.md) | Platform threats, on top of the sandbox threat model |
| [ROADMAP.md](ROADMAP.md) | Milestones, acceptance criteria, verification matrix |
| [BYOC worker registry foundation](../engineering/BYOC_WORKER_REGISTRY_FOUNDATION.md) | Initial worker identity, heartbeat, capability-claim registry, and explicit implementation limits |
| [Prepaid billing ledger foundation](../engineering/ZEN_PREPAID_BILLING_LEDGER.md) | Tenant-scoped prepaid credits, reservations, settlement, idempotency, and explicit trust/persistence limits |

The sandbox contract set (\`docs/engineering/contracts/ZEN_SANDBOX_*.md\`,
0.2.1-draft) stays authoritative for execution semantics. These documents add
the platform layers around it and do not replace or restate it.

## Governance points for the Owner

1. \`AGENTS.md\` and \`RULES.md\` identify ZEN as a programming language and set
   the direction to Core-First. An execution platform is a new direction. The
   Owner requested it (assignment of 2026-12-28); the governance files are not
   changed here. Decide whether they should record it.
2. \`ZEN_SANDBOX_ARCHITECTURE.md\` states that ZEN Sandbox is independent of the
   ZEN language. The platform code therefore lives in its own top-level package
   (\`src/zen_platform\`) and the language package does not import it.
