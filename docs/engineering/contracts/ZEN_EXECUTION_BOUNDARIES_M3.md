# ZEN Execution Boundaries M3 — Workspace, Network, Secrets and Evidence

Status: implementation proposal in PR; not production approval or security proof.

## Scope

This change introduces four independently testable contracts:

1. Persistent workspace storage under a service-owned host root.
2. Deny-by-default network policy with an explicit host-side enforcement adapter.
3. Versioned secret references and sandbox-scoped delivery through a reviewed adapter.
4. Append-only, hash-chained execution evidence records.

The change does not add API authentication, API keys, public SDKs, payment handling,
or production deployment.

## Persistent Workspace

- Workspace identifiers are validated and map to one directory below a configured root.
- Workspace root and workspace directories use restrictive permissions.
- Paths must be relative, traversal-free, and must not resolve through symlinks.
- File reads and writes enforce a configurable per-file size bound.
- Writes use a temporary file, fsync, and atomic replacement.
- Recursive deletion is deliberately not provided. Cleanup requires a separate
  adapter that can prove process and mount ownership.

The host root must be service-owned and not writable by workload identities.
The current implementation uses path-based checks and is not a complete
openat2/descriptor-relative defense against concurrent path replacement.
Production mounting must be performed by a host-side adapter with independent
mount and ownership verification.

## Network Policy

- Empty allowlist means deny all.
- Only exact TCP destinations and ports are represented.
- Wildcards and non-public IP destinations are rejected.
- The policy digest is deterministic.
- A backend must apply the policy and independently read back enforcement.
- Missing, mismatched, or unverified evidence fails closed.

No firewall, DNS proxy, namespace, or gVisor network adapter is implemented here.
A policy object is intent, not network isolation proof. DNS pinning, rebinding,
redirects, IPv6, metadata endpoints, UDP, inbound access, and egress filtering
must be addressed by the future host-side adapter and negative tests.

## Secrets

- Secrets are addressed by immutable/versioned references.
- Access is bound to principal, sandbox, reference allowlist, operation, and TTL.
- Secret material is retrieved only after authorization.
- Delivery requires a host-side adapter and a matching verified receipt.
- Secret material is not returned to the caller or added to environment variables.
- Audit metadata contains identifiers and evidence IDs, never secret values.

No production SecretProvider, encrypted store, rotation workflow, or guest delivery
adapter is implemented. Python cannot guarantee zeroization of immutable byte
objects. The adapter must provide a sandbox-scoped channel, short-lived access,
revocation, and independent evidence before any production secret is exposed.

## Audit Trail and Execution Evidence

- Each event has a monotonic sequence, UUID, timestamp, actor, execution ID,
  attributes, previous hash, and SHA-256 hash.
- Writers use an advisory file lock and fsync each record.
- Verification detects record mutation, reordering, and malformed history.
- Sensitive attribute names are rejected.

The hash chain is tamper-evident only relative to a trusted checkpoint. It does
not authenticate the writer or protect against a privileged host rewriting the
entire file. Production requires signed checkpoints or remote append-only
anchoring, access control, retention, rotation, and independent verification.

## Required acceptance gates

- Workspace: traversal, symlink, size, permissions, persistence, concurrent
  mutation, crash-safe write, and cleanup ownership tests.
- Network: deny-all default, allowlist matching, DNS rebinding, private/metadata
  address denial, IPv4/IPv6, redirect, protocol/port mismatch, and independent
  host-side readback.
- Secrets: unauthorized principal/sandbox/reference, expiry, revocation,
  provider failure, delivery failure, receipt mismatch, rotation, and log
  redaction tests.
- Evidence: concurrency, corruption, truncation, duplicate keys, sequence
  gaps, append failure, checkpoint verification, and secret-redaction tests.

CI success is necessary but not sufficient. Production claims remain blocked until
the relevant host adapters are implemented and independently tested on the target
runtime. Unimplemented enforcement is UNKNOWN, never PROVEN.
