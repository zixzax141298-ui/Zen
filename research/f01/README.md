# F-01 — State Recovery Research

Status: preserved research prototype and v2 acceptance harness.

Production integration: **NOT ACTIVATED**.

## Research objectives

- State lifecycle control.
- Selective state recovery.
- Verifiable state transitions.
- Ownership and storage lifetime experiments.
- Nested transaction and rollback behavior.
- Object graph identity, aliasing, and reclamation research.

## Directory structure

- `rust/`: preserved independent Rust prototype, experiment binaries,
  and adversarial/public API tests.
- `python/`: Python reference implementations and parity experiments.
- `python/history/`: preserved earlier reference implementation.
- `evidence/`: recorded experiment output logs.
- `v2-harness/`: acceptance harness containing `RecoveryAuthority`,
  `GraphAuthority`, and `UnifiedAuthority`.
- `readiness/`: production-integration review. Integration is not activated.

`RecoveryAuthority` and `GraphAuthority` remain separate implementations.
`UnifiedAuthority` is a third research model: one transaction lifecycle and
one before-image journal for bindings and the object graph. It does not wrap
the other two authorities, and it is not wired into the interpreter or the
C backend.

## Historical prototype baseline

Source baseline:

`69790dc06777cfc347957638c79691a8e50cb96c`

Previously reported Termux test results for the preserved Rust prototype:

- Library unit tests: 38 passed.
- Adversarial tests: 7 passed.
- Public API tests: 4 passed.
- Total: 49 passed, 0 failed.

These are historical prototype results, not v2 harness results.

## v2 harness — latest reported results

The latest reported Termux test run for `v2-harness`:

| Test mode | RecoveryAuthority | GraphAuthority | Total |
|---|---:|---:|---:|
| Debug | 15 passed | 22 passed | 37 passed |
| Release | 15 passed | 22 passed | 37 passed |

The run also verified fail-closed error precedence for invalid binding
targets, the `set_field(&str)` recovery-gate boundary, and retention of
transaction allocations while rollback is incomplete. Formatting checks
and `git diff --check` passed.

These results apply to the tested harness revision and cases. They do not
establish production readiness or complete correctness.

See `v2-harness/CONTRACT.md` for model semantics, verified coverage,
limitations, and remaining acceptance gates.

## Production boundary

This research directory does not activate F-01 in the ZEN interpreter,
compiler, or production runtime.

Production adoption requires separate architecture review, runtime
integration, acceptance tests, security and resource evidence, and
explicit approval.

A research result is not production enforcement evidence.
