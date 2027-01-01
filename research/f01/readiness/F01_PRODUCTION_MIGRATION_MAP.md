# F-01 Production Migration Map

No step below is authorized by this review. Do not delete `RecoveryAuthority` or `GraphAuthority`. Do not patch `src/zen`. Do not commit.

## F-MIG-01 There is no adapter in tree

- Category: migration
- Severity: Blocker
- OBSERVED: production calls `MutationJournal` inside `Environment`. The harness types are a Rust crate `f01-v2-harness` that the Python package does not import. No PyO3 or FFI module was found under `src/zen`.
- DERIVED: "switch the import" is not a real migration step.
- ASSUMED: none
- UNKNOWN: whether a future port is a Rust interpreter or a Python port of the journal
- NOT_TESTED: not applicable
- Evidence: `src/zen/runtime/interpreter.py` imports; crate `research/f01/v2-harness/Cargo.toml` name `f01-v2-harness`
- Recommendation: choose a port language in a later approval. Until then, leave both sides untouched.
- Acceptance criteria: the approval names the process boundary before code moves.

## Map

| Current API | Location | Future owner | Contract change | Adapter needed | Risk |
|---|---|---|---|---|---|
| `MutationJournal.begin/commit/rollback` | `interpreter.py` | one runtime authority | nesting and pending differ | yes | REPL behavior change if nested begin is exposed |
| `Environment.define` | `interpreter.py` | gate `bind` or define | must keep const bit and "did not exist" | yes | const loss is a blocker |
| `Environment.assign` | `interpreter.py` | gate | must reject const with no write | yes | direct `values` write bypass |
| `Environment.get` | `interpreter.py` | read API | pending must not look like "undefined" | yes | research reads return `RollbackPending` rather than a value |
| REPL `execute_submission` | `cli.py` | caller of begin/commit/rollback | stays single-level | thin | `BaseException` path |
| `interpret()` with no transaction | `interpreter.py` | explicit non-transactional or explicit begin | today writes are unjournaled | decision, not a silent default | scripts would change if begin is added |
| `z_define` / `z_assign` | `c_runtime.py` | out of first slice, or a C journal | no recovery today | separate project | false sense of coverage |
| `RecoveryAuthority` | harness `lib.rs` | keep | selective recovery consumes entries | do not wrap it inside `UnifiedAuthority` | two selective semantics |
| `GraphAuthority` | harness `graph.rs` | keep until heap language exists | own id counter | do not merge atomics | id confusion if heaps are mixed |
| `UnifiedAuthority` | uncommitted `unified.rs` | research until commit and value-model work | journal retained on selective recovery | not a drop-in | value model is `i64` or object id |
| `collect_garbage` | harness only | still rejected during transactions | no production GC | none until objects exist | collecting journal obligations |
| `TransactionHandle` | harness | capability-checked handle | today it is unchecked | API change before integration | stale and foreign handles |
| AST | `ast/nodes.py` | unchanged in the binding-only slice | no array or record syntax | none | heap APIs have nothing to call |
| Sandbox / step limits | `sandbox`, `limits.py` | unchanged | not an F-01 mechanism | none | false security claim |

## Order, only after separate approvals

0. Freeze this review. No production edit.
1. Commit the research harness on a branch the owner names. Update `research/f01/README.md` in that same commit so it matches `CONTRACT.md`. This review does not perform that commit.
2. Extend the research value model for `bool`, `float`, `str`, `None`, function/closure, and const. Prove it with oracle parity. Still not production.
3. Add handle checks and, if the strong panic claim is wanted, the six panic tests. Still not production.
4. Binding-only adapter test in research: replay the REPL rollback scenarios against the authority without importing it from `src/zen`.
5. Only with an integration approval: interpreter gate behind a default-off switch. C backend excluded in writing. `GraphAuthority` and `RecoveryAuthority` still compiled.
6. Turn the switch on for the REPL only after `tests/test_cli.py` rollback cases pass against the gate.
7. Object syntax, one heap allocator, and GC stay later. GC during transactions stays off until `F01_GC_AND_OBJECT_LIFETIME_CONTRACT.md` gate passes.

## Rollback plan

- Research steps: `git revert` the research commit, or leave it unmerged. The pre-change backups `lib.rs.pre-f01-unified` and `CONTRACT.md.pre-f01-unified` stay. Do not delete them.
- Production steps, if a later change lands behind a switch: set the switch off. The Python `MutationJournal` remains the implementation on that path. There is no disk format to migrate.
- Do not delete the old journal class in the same change that adds the switch.
- If a commit must be reverted, revert code and contract together so README and `CONTRACT.md` do not diverge again.

## F-MIG-02 What must not happen in the first production patch

- Category: safety
- Severity: Blocker
- OBSERVED: old and new selective-recovery rules differ; old and new id counters differ; production values do not fit `GraphValue`.
- DERIVED: a patch that deletes `MutationJournal` or points `Environment` at `GraphValue` directly would drop consts, functions, and the REPL tests' expectations.
- ASSUMED: none
- UNKNOWN: none
- NOT_TESTED: not applicable
- Evidence: value types in `interpreter.py` and `graph.rs`
- Recommendation: forbid that patch in review.
- Acceptance criteria: the first production diff, when one exists, does not delete `MutationJournal`, `RecoveryAuthority`, or `GraphAuthority`.

## Compatibility summary

`UnifiedAuthority` does not replace the other two types inside the harness. A future runtime may *stop calling* the Python journal after an adapter passes. That is a call-site change, not a deletion, and it is not this review.
