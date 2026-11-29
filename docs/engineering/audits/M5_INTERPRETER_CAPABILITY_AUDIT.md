# M5 — Interpreter Capability Audit

**Project:** ZEN Programming Language
**Milestone:** M5 — Interpreter Capability Audit
**Audit mode:** Read-only static GitHub source inspection
**Status:** Preliminary — no test suite, benchmark, or adversarial runtime experiment was executed for this report
**Audit baseline:** `45d93c175458fe3ea3e90d2fb6e865932a02e7db`
**Repository:** `zixzax141298-ui/Zen`
**Audit date:** 2026-11-29

---

## 1. Scope and evidence method

Inspected the following files at the stated `main` baseline:

- `src/zen/runtime/interpreter.py`
- `src/zen/runtime/__init__.py`
- `src/zen/__init__.py`
- `src/zen/ast/nodes.py`
- `src/zen/limits.py`
- `src/zen/cli.py`
- `tests/test_runtime.py`
- `tests/test_cli.py`
- `docs/03-language-specification.md`

Evidence labels:

- **OBSERVED** — directly visible in inspected source or tests.
- **DERIVED** — reasoned implication of observed source structure.
- **ASSUMED** — interpretation requiring an explicit contract decision.
- **UNKNOWN** — requires further evidence.
- **NOT_TESTED** — no runtime experiment was executed for this audit.

This report is a static source audit. The test inventory describes tests present in the repository; it does not claim those tests were executed during this audit. Potential risks are not declared production defects solely from static inspection.

## 2. Executive assessment

**OBSERVED:** ZEN has a tree-walk Interpreter that evaluates the canonical AST directly. It implements variable and constant declarations, assignment, lexical environment lookup, function declarations and calls, closures, blocks, conditionals, loops, returns, unary and binary operators, short-circuit Boolean operations, and primitive equality.

**OBSERVED:** The `Interpreter` object owns a persistent global `Environment`. Its `interpret()` method resets per-invocation runtime-step and call-depth counters, then executes the supplied program statements in order. Global bindings therefore persist across repeated calls on the same Interpreter instance.

**OBSERVED:** Block execution temporarily replaces the current environment and restores it in a `finally` clause. Function calls create a parameter environment whose parent is the function's captured closure; call depth is decremented in a `finally` clause.

**OBSERVED:** Runtime guardrails include a step budget, maximum function-call depth, and integer bit-length checks. The current constants are 50,000,000 runtime steps, 64 nested function calls, and 65,536 integer bits.

**DERIVED:** The Interpreter is a substantive v0.1 execution foundation, not merely an expression calculator: it supports lexical environments, user functions, closures, control flow, and stateful repeated execution.

**IMPORTANT BOUNDARY:** The Interpreter is not itself an OS sandbox. The inspected implementation evaluates Zen AST nodes in the Python process and does not provide filesystem, network, or shell primitives in the language constructs inspected here. This must not be confused with a proof of process isolation or sandbox security.

## 3. OBSERVED implementation capabilities

### 3.1 Interpreter lifecycle and execution model

- `Interpreter.__init__()` creates `globals = Environment()`, sets `env` to that global environment, and initializes `_runtime_steps` and `_call_depth`.
- `interpret(program)` resets `_runtime_steps` and `_call_depth` at the beginning of each invocation.
- Program statements execute sequentially; the result of the last executed statement is returned.
- Global environment contents are not reset by `interpret()`.
- The public module-level `interpret(program)` creates a fresh Interpreter for that call and normalizes a top-level `ReturnSignal` into `ZenRuntimeError`.

**DERIVED:** The class API and convenience function have intentionally different lifecycle characteristics: reusing an `Interpreter` preserves bindings, while calling the convenience function starts with a fresh global environment.

**UNKNOWN:** Whether the persistent-instance contract is documented consistently for every public API consumer beyond the existing regression tests.

### 3.2 Environment and lexical scope

- `Environment` stores values in a dictionary and constants in a set.
- `define()` writes into the current environment.
- `get()` searches the current environment and then parent environments.
- `assign()` searches the same parent chain, updates the first matching binding, and rejects assignment when the binding name is in that environment's constants set.
- A block creates a child environment.
- Function declarations store a `ZenFunction` containing the declaration and the current environment as its closure.
- Function calls create an environment parented to the captured closure and define parameters there.

**DERIVED:** The parent-chain model supports lexical lookup and closures over the environment in which a function is declared. A closure retains access to that environment after the block that created it has returned.

**NOT_TESTED:** Stress behavior and lookup cost for deeply nested environments and large numbers of bindings.

### 3.3 Statement execution

The inspected `_execute()` dispatches:

- `VarDecl`: evaluates an initializer if present and defines a binding; an uninitialized mutable declaration receives `None`.
- `FunctionDecl`: creates a `ZenFunction` and defines it in the current environment.
- `ExpressionStmt`: evaluates and returns its expression result.
- `BlockStmt`: executes using a child environment.
- `IfStmt`: requires an exact Boolean condition and executes one branch.
- `WhileStmt`: repeatedly evaluates an exact Boolean condition and executes the body while true.
- `ReturnStmt`: evaluates its optional value and raises the internal `ReturnSignal`.

`_execute_block()` saves the previous environment and restores it in `finally`, including when execution raises an exception.

**OBSERVED:** Non-Boolean `if` and `while` conditions raise `ZenRuntimeError`. The implementation uses exact Boolean checks rather than Python truthiness.

**UNKNOWN:** The behavior of direct Interpreter use with malformed or structurally invalid AST nodes that bypass the canonical parse/validate/semantic pipeline.

### 3.4 Expression evaluation and operators

The inspected `_evaluate()` supports:

- Literals and identifier lookup.
- Identifier assignment.
- Grouping.
- Unary Boolean negation (`!`) and numeric negation (`-`).
- Numeric `+`, `-`, `*`, `/`, and `%`.
- Numeric comparisons `<`, `<=`, `>`, and `>=`.
- Boolean short-circuit `&&` and `||`.
- Primitive equality and inequality.
- Function calls.

**OBSERVED:** `_is_number()` accepts exact `int` and `float` values, excluding `bool`. `_is_bool()` accepts exact `bool`. This avoids treating Python Booleans as integers.

**OBSERVED:** `&&` and `||` evaluate the right operand only when needed and require Boolean operands.

**OBSERVED:** Equality is restricted to primitive values (`int`, `float`, `bool`, `str`, and `None`). Values of different primitive types compare unequal; function equality raises a runtime error.

**OBSERVED:** String concatenation is not implemented by `+`; `+` accepts numeric operands only.

**UNKNOWN:** Whether all edge cases of mixed integer/float arithmetic, non-finite arithmetic results, and very large integer division are handled as intended. Static inspection shows integer-size checks around many integer-producing operations, but division returns a Python floating-point result and no explicit post-division finite-value check was observed.

### 3.5 Function calls, closures, and return flow

- `ZenFunction` stores a `FunctionDecl` and its closure environment.
- Arity is the number of declared parameters.
- `_evaluate(CallExpr)` evaluates the callee and arguments, checks that the callee is a `ZenFunction`, checks exact arity, and invokes `_call()`.
- `_call()` checks `MAX_CALL_DEPTH`, increments the depth, creates a parameter environment parented to the closure, executes the function body, catches `ReturnSignal`, and decrements depth in `finally`.
- A function that reaches the end of its body without `return` returns `None`.

**DERIVED:** The `finally` guard makes call-depth restoration robust against exceptions raised while executing the function body.

**OBSERVED:** The module-level `interpret()` catches `ReturnSignal` escaping the top-level program and converts it to a language runtime error. `Interpreter.interpret()` itself does not contain that top-level conversion.

**CONTRACT QUESTION:** `Interpreter` is exported as a public API. Direct callers that bypass semantic analysis and invoke `Interpreter.interpret()` on a program containing top-level `return` may observe the internal `ReturnSignal` rather than the normalized language runtime error. The intended precondition and error contract for direct Interpreter use should be explicit and tested.

### 3.6 Resource guardrails

The inspected limits module defines:

| Resource | Current limit |
|---|---:|
| Runtime steps per `interpret()` invocation | 50,000,000 |
| Nested function-call depth | 64 |
| Integer magnitude | 65,536 bits |
| AST structural depth | 256 |
| AST nodes per program | 1,000,000 |

The Interpreter calls `_tick()` for statement execution and expression evaluation. Integer values are checked when literals and identifiers are evaluated, before assignment is applied, and around several integer arithmetic operations. Multiplication includes a bit-length preflight and a result check.

**DERIVED:** The step counter bounds the number of interpreter statement/expression dispatches per invocation; it is not a direct wall-clock, memory, or total-process resource limit.

**OBSERVED:** The runtime-step and call-depth counters are reset on each `interpret()` invocation, while global values persist on a reused Interpreter.

**CONTRACT QUESTION:** The intended resource-budget scope is per program submission/invocation, not cumulative over the lifetime of a persistent REPL Interpreter. This appears consistent with the implementation but should remain an explicit policy decision.

## 4. OBSERVED test inventory

`tests/test_runtime.py` contains **36 test functions** at the audited baseline. The visible coverage includes:

- Literal evaluation and arithmetic precedence.
- Variables, assignment, function calls, `if`/`else`, and `while`.
- Division by zero and non-Boolean conditions.
- Short-circuit `&&` and `||`.
- Numeric type restrictions and primitive equality.
- Semantic rejection and runtime defense for constant assignment.
- Top-level return normalization through the module-level helper.
- Runtime-step boundary, exceeded-step, and infinite-loop limits.
- Function-call depth limit.
- Interpreter state persistence across calls.
- Direct Interpreter failure retaining earlier mutations.
- Environment restoration after block failure.
- Call-depth restoration after recursive failure.
- Runtime counter reset after failed invocation.
- Integer-size boundaries, overflow rejection, multiplication preflight, persistent global value checks, assignment failure behavior, and float arithmetic.

`tests/test_cli.py` also contains coverage for file execution, CLI validation, timeout behavior, REPL persistence, multiline functions, invalid-submission recovery, statement non-reexecution, runtime-error rollback, and reset behavior.

**LIMITATION:** These are static test inventories. No test file or complete suite was executed specifically for this M5 audit.

## 5. DERIVED capability assessment (L1–L4)

This is an internal ZEN evaluation framework, not an industry certification.

| Level | Preliminary assessment | Evidence and limitation |
|---|---|---|
| **L1 — Functional** | Substantial baseline | Core expressions, statements, lexical environments, functions, closures, control flow, and stateful Interpreter use are implemented; focused tests are present. |
| **L2 — Robust** | Partial / UNKNOWN | Runtime and recursion guardrails, environment restoration, and failure-regression tests exist. Direct API misuse, malformed AST behavior, numeric extremes, and broader adversarial cases remain unverified. |
| **L3 — Optimized** | UNKNOWN | No performance, allocation, memory, or dispatch benchmark was run. |
| **L4 — Verifiable** | Partial | Focused runtime and CLI tests exist, including boundary and regression tests. This audit did not independently execute them or add differential/property-based evidence. |

## 6. Potential risks and contract questions

These are review targets, not confirmed production defects.

### 6.1 Public API and top-level return normalization

**OBSERVED:** The module-level `interpret()` catches an escaping `ReturnSignal`; `Interpreter.interpret()` does not.

**DERIVED:** The normalized runtime-error behavior depends on which public entry point a caller uses. The high-level `zen.execute()` path uses the module-level helper after AST validation and semantic analysis, while the CLI run path directly constructs `Interpreter` after frontend validation.

**NOT_TESTED:** Direct `Interpreter.interpret()` behavior for top-level return and subsequent reuse after that exception.

### 6.2 Numeric edge cases

**OBSERVED:** Integer-size guards cover literals, identifier reads, assignment values, and several integer arithmetic results. Division returns a float.

**UNKNOWN:** Whether huge integer division can raise a raw Python `OverflowError` during conversion, and whether floating-point overflow to infinity is accepted or should become a `ZenRuntimeError`.

**NOT_TESTED:** Very large integer division, extreme mixed numeric operations, and non-finite intermediate results.

### 6.3 Runtime error location consistency

**OBSERVED:** Some errors include source line information (for example, Boolean condition and selected unary-operator failures). Other operator failures such as division by zero, modulo by zero, and some operand-type errors are raised without an explicit line argument in the inspected code.

**DERIVED:** Runtime diagnostics may not provide equally precise source locations across all error categories.

**NOT_TESTED:** A complete diagnostic-location matrix through the public API and CLI.

### 6.4 Direct Interpreter preconditions

**OBSERVED:** The high-level `execute()` path parses, validates the AST, performs strict semantic analysis, then calls the module-level interpreter helper. The CLI similarly validates and analyzes before execution, then uses `Interpreter().interpret(program)`.

**DERIVED:** Intended production paths apply frontend checks before execution. The public `Interpreter` class itself does not perform parsing, AST validation, or semantic analysis.

**UNKNOWN:** Whether the public class contract clearly communicates that callers must provide a valid, semantically analyzed Program.

### 6.5 Evaluation order for calls

**OBSERVED:** `_evaluate(CallExpr)` evaluates the callee and then evaluates all arguments before checking whether the callee is a `ZenFunction` and before checking arity.

**DERIVED:** In direct Interpreter execution that bypasses semantic analysis, argument expressions may have side effects before a non-callable or arity error is raised. The ordinary validated CLI path may reject some of these cases earlier.

**CONTRACT QUESTION:** Specify the intended evaluation-order and side-effect behavior for invalid calls, then test the same contract through direct and high-level APIs.

### 6.6 Per-invocation resource budget

**OBSERVED:** Runtime steps and call depth reset at each `interpret()` call, while Interpreter global state persists.

**DERIVED:** Repeated submissions on a persistent Interpreter receive a fresh step budget each time. This does not bound cumulative work over an indefinitely long REPL session.

**CONTRACT QUESTION:** Confirm whether per-submission limits are sufficient for the intended interactive model, or whether a separate session-level budget is ever required. No change is proposed by this audit.

### 6.7 Interpreter versus OS sandbox

**OBSERVED:** The inspected interpreter implements in-process AST evaluation. The separate sandbox runtime source describes fail-closed behavior when no reviewed OS isolation backend is configured.

**DERIVED:** Language-level runtime checks (step count, call depth, integer size) do not establish OS-level isolation. Do not describe the tree-walk Interpreter as a secure OS sandbox.

## 7. UNKNOWN / NOT_TESTED evidence gaps

- No independent execution of `tests/test_runtime.py`, `tests/test_cli.py`, or the full suite.
- No differential comparison against a reference interpreter.
- No property-based or fuzz testing of expression evaluation and environment behavior.
- No stress test of maximum valid AST depth and node count through the public API.
- No benchmark for environment lookup, recursive calls, or large programs.
- No allocation or memory profile.
- No direct-API test matrix for malformed/unvalidated AST values.
- No systematic numeric-extreme test for large integer division and non-finite float results.
- No complete source-location diagnostic matrix.
- No test establishing the public `Interpreter.interpret()` top-level return contract.
- No long-session REPL resource-budget experiment.

## 8. Recommended verification experiments

1. **Lifecycle matrix:** repeated `interpret()` calls; persistent globals; fresh module-level `interpret()` calls; failed invocation followed by reuse.
2. **Environment matrix:** nested block shadowing, assignment to outer bindings, closure over local variables, closure mutation, and function declarations inside blocks.
3. **Control-flow matrix:** nested `if`/`else`, `else if`, zero-iteration and multi-iteration loops, returns inside nested blocks, and return propagation through nested calls.
4. **Operator matrix:** every unary/binary operator across valid and invalid operand types, including Boolean-versus-integer boundaries.
5. **Call matrix:** exact arity, too few/many arguments, non-callable callee, chained calls, argument side effects, recursion, and closure calls.
6. **Failure-state matrix:** division/modulo by zero, integer-size error, step-limit error, call-depth error, and unexpected Python exception; inspect environment, globals, and counters afterward.
7. **Numeric extremes:** integer values near the bit ceiling, huge integer division, mixed integer/float operations, and floating-point non-finite results.
8. **Diagnostics:** verify line information and error normalization for every runtime error category through `execute()`, module-level `interpret()`, direct `Interpreter`, and CLI.
9. **Resource tests:** maximum AST depth, long loops, nested calls, and repeated REPL submissions; record both per-invocation and session-level behavior.
10. **Performance:** benchmark increasing AST size, environment depth, symbol count, function-call count, and loop iterations; record time and memory.

Each experiment should record exact input, expected result, actual result, Python version, repository SHA, and reproducible command. Reduce failures to minimal cases before classifying them as confirmed defects.

## 9. Scope and authorization boundary

This report is an audit artifact only. It does not authorize source-code, architecture, runtime-policy, language-contract, specification, or governance changes; automatic remediation; commit, push, PR creation, or merge.

Any implementation or contract change requires a separate evidence-backed Change Plan and explicit Owner approval. Approval to create a report PR, if requested later, is separate from approval to merge it.

## 10. M5 preliminary conclusion

**OBSERVED:** ZEN's Interpreter implements a tree-walk execution engine with lexical environments, closures, functions, control flow, expression evaluation, short-circuit Boolean logic, primitive equality, and explicit runtime guardrails. Its lifecycle supports persistent state when an Interpreter instance is reused.

**DERIVED:** The current implementation is a meaningful v0.1 interpreter foundation. Its strongest demonstrated design features in source are explicit environment ownership, closure capture, exception-safe restoration of block environment and call depth, and bounded per-invocation execution.

**UNKNOWN / NOT_TESTED:** Numeric extremes, direct Interpreter API error normalization, invalid-call evaluation order, runtime diagnostic location consistency, long-session resource behavior, performance, and adversarial robustness remain unverified.

The next step is independent, reproducible experiments—not immediate production changes. This M5 audit remains preliminary until those experiments are executed and their actual results recorded.
