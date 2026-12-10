# F-01 — State Recovery Research

Status: preserved research prototype.
Production integration: NOT ACTIVATED.

## Research objectives

- State lifecycle control.
- Selective state recovery.
- Verifiable state transitions.
- Ownership and storage lifetime experiments.
- Nested transaction and rollback behavior.

## Directory structure

- rust/: independent Rust prototype, library, experiment binaries,
  and adversarial/public API tests.
- python/: Python reference implementations and parity experiments.
- python/history/: preserved earlier reference implementation.
- evidence/: experiment output logs.

## Recorded Rust test result

Source baseline:
69790dc06777cfc347957638c79691a8e50cb96c

Previously reported Termux test results:

- Library unit tests: 38 passed.
- Adversarial tests: 7 passed.
- Public API tests: 4 passed.
- Total: 49 passed, 0 failed.

The integration branch reruns the Rust test suite. Its actual
result must be recorded separately from the historical result.

## Production boundary

This research directory does not activate F-01 in the ZEN
interpreter, compiler, or production runtime.

Production adoption requires separate architecture review,
runtime integration, acceptance tests, and explicit approval.

A research result is not production enforcement evidence.
