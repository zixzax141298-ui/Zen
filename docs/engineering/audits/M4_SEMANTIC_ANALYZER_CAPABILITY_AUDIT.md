# M4 --- Semantic Analyzer Capability Audit

**Project:** ZEN Programming Language\
**Milestone:** M4 --- Semantic Analyzer Capability Audit\
**Audit mode:** Read-only static GitHub source inspection\
**Status:** Preliminary --- runtime experiments and independent test
execution remain pending\
**Audit baseline:** `7d1537df97734b50a9290f154c94dcb5747dd69d`\
**Repository:** `zixzax141298-ui/Zen`\
**Audit date:** 2026-11-29

------------------------------------------------------------------------

## 1. Scope and evidence method

Inspected files at the stated baseline:

-   `src/zen/semantic/analyzer.py`
-   `src/zen/semantic/scope.py`
-   `src/zen/semantic/diagnostics.py`
-   `src/zen/semantic/__init__.py`
-   `src/zen/ast/validation.py`
-   `src/zen/limits.py`
-   `src/zen/cli.py`
-   `tests/test_semantic.py`
-   `docs/03-language-specification.md`

Evidence labels:

-   **OBSERVED** --- directly visible in inspected source or tests.
-   **DERIVED** --- reasoned implication of observed source structure.
-   **ASSUMED** --- interpretation requiring an explicit contract
    decision.
-   **UNKNOWN** --- requires further evidence.
-   **NOT_TESTED** --- no runtime experiment was executed.

This is a static source audit. Test names and assertions were
inventoried, but tests, benchmarks, fuzzers, and adversarial experiments
were not executed independently. Potential risks are not declared
production defects solely from static inspection.

## 2. Executive assessment

**OBSERVED:** ZEN has a semantic-analysis implementation organized
around lexical scopes, symbols, definite-assignment tracking, and
structured diagnostics. It covers eight stable error categories:
undefined identifiers, duplicate declarations, uninitialized reads,
assignment to constants/functions, non-callable expressions, function
arity mismatch, duplicate parameters, and return outside a function.

**OBSERVED:** The analyzer distinguishes variables, constants,
functions, and parameters. Scope resolution walks parent scopes; blocks
create child scopes; function analysis creates a function boundary and
parameter scope.

**OBSERVED:** Definite assignment is tracked by `Symbol` object
identity. For an `if` with an `else`, the analyzer intersects
initialized-symbol sets from both branches. Without an `else`, it
restores the pre-branch state. Assignments inside a `while` body are not
propagated after the loop.

**OBSERVED:** The CLI frontend runs parsing, AST validation, and strict
semantic analysis in sequence before execution.

**DERIVED:** The implementation provides a useful L1 functional
foundation for name resolution and selected control-flow-sensitive
checks. It is narrower than a full type checker or whole-program
control-flow analyzer.

**IMPORTANT CONTRACT DISTINCTION:** The language specification describes
ZEN as dynamically typed. The absence of static operator/type inference
is therefore not automatically a defect. The semantic/runtime boundary
for callable values and dynamic operations still needs a precise
contract.

## 3. OBSERVED implementation capabilities

### 3.1 Scope and symbol resolution

-   `Scope` stores symbols in a dictionary keyed by name.
-   `define()` rejects a name already present in the same scope.
-   `resolve_local()` checks only the current scope; `resolve()` walks
    the parent chain.
-   `in_function()` detects whether the current scope is inside a
    function.
-   `SymbolKind` distinguishes `VARIABLE`, `CONSTANT`, `FUNCTION`, and
    `PARAMETER`.
-   Blocks create child scopes. Function declarations create a function
    scope whose parent is the enclosing scope.
-   A non-duplicate function symbol is defined in the enclosing scope
    before its body is analyzed, supporting self-reference during
    analysis.
-   Duplicate declarations are checked in the current scope; nested
    shadowing is permitted.

**DERIVED:** This is a conventional lexical parent-chain design. Lookup
cost grows with nesting depth; no performance measurement was performed.

### 3.2 Definite assignment

-   Initialized declarations and assignments to mutable variables mark
    the corresponding symbol initialized.
-   Reads of declared variables absent from the analyzer's
    initialized-symbol set produce `ZSS-S003`.
-   State is keyed by `id(Symbol)`, not the variable name, so shadowed
    declarations are distinguished.
-   For an `if` with both branches, post-branch state is the
    intersection of branch results.
-   For an `if` without `else`, the pre-branch state is restored.
-   The pre-loop state is restored after a `while`, avoiding the
    assumption that the loop executes.
-   Function analysis saves and restores the enclosing initialization
    state.

**DERIVED:** The branch intersection is conservative for ordinary
conditional execution. The loop rule is conservative. This is limited
definite-assignment analysis, not a complete path-sensitive control-flow
analysis.

### 3.3 Semantic rules and diagnostics

The diagnostic catalog defines eight stable codes:

| Code | Meaning |
|---|---|
| `ZSS-S001` | Undefined identifier |
| `ZSS-S002` | Duplicate declaration |
| `ZSS-S003` | Read before initialization |
| `ZSS-S004` | Assignment to constant or function |
| `ZSS-S005` | Expression is not accepted as callable |
| `ZSS-S006` | Function arity mismatch |
| `ZSS-S007` | Duplicate function parameter |
| `ZSS-S008` | Return outside a function |

Additional observations:

-   Diagnostics carry code, message, severity, optional symbol, source
    span, related span, and source identity.
-   Semantic diagnostics are immutable, slotted dataclasses.
-   `as_diagnostic()` adapts semantic diagnostics to the shared AST
    diagnostic representation.
-   Analyzer output is sorted by source line, column, and diagnostic
    code.
-   `analyze()` returns a list; `analyze_strict()` raises
    `SemanticError` for the first ERROR diagnostic in the sorted result.
-   The analyzer emits ERROR diagnostics; WARNING exists in the severity
    enum, but no warning-producing rule was observed.

### 3.4 Dynamic typing boundary and callable contract

**OBSERVED:**

-   The language specification identifies ZEN v0.1 as dynamically typed.
-   The analyzer traverses unary and binary expressions to inspect
    referenced identifiers, but does not infer expression types or
    reject operators based on operand types.
-   It does not perform return-type or condition-type checking.
-   An identifier callee must resolve to a `FUNCTION` symbol; known
    function arity is checked exactly.
-   A non-identifier callee expression is analyzed and then receives
    `ZSS-S005` with "Only declared functions are callable".

**CONTRACT QUESTION:** The grammar permits call suffixes after primary
expressions and prior call results. The analyzer's non-identifier-callee
rule is narrower than that grammar shape. Clarify whether v0.1
intentionally supports only direct calls to declared function names, or
whether callable values and chained calls should be accepted.

### 3.5 Lifecycle and CLI integration

-   Each `SemanticAnalyzer.analyze()` call clears diagnostics, creates a
    new root scope, resets initialization state, and captures the
    program source identity.
-   The convenience `analyze(program)` function creates a fresh
    analyzer.
-   The CLI parses source, calls `validate_ast()`, then calls
    `SemanticAnalyzer().analyze_strict(program)`.
-   A semantic error is normalized into the CLI diagnostic path and
    prevents execution.
-   The semantic package documentation says analysis expects a
    structurally validated AST and does not mutate the canonical AST.

**DERIVED:** The main CLI path respects parse → AST validation →
semantic analysis. The public analyzer API does not call
`validate_ast()` itself; direct callers are expected to satisfy the
documented precondition.

## 4. OBSERVED test inventory

`tests/test_semantic.py` contains **18 test functions** covering
undefined names, same-scope duplicates, shadowing,
uninitialized/initialized reads, constant reassignment, non-callable
identifiers, arity mismatch, duplicate parameters, return context,
simple `if` definite-assignment joins, empty programs, shadowed
uninitialized variables, duplicate metadata, source identity, related
spans, and severity.

**LIMITATION:** This is a static inventory of one semantic-specific test
file. It does not establish that integration tests or the full test
suite pass. No tests were executed for this report.

## 5. DERIVED capability assessment (L1--L4)

This is an internal ZEN evaluation framework, not an industry
certification.

  -----------------------------------------------------------------------
  Level                   Preliminary assessment  Evidence and limitation
  ----------------------- ----------------------- -----------------------
  L1 --- Functional       Substantial baseline    Core scope/name,
                                                  declaration,
                                                  initialization, call,
                                                  and return-context
                                                  rules exist; 18 focused
                                                  tests are present.

  L2 --- Robust           Partial / UNKNOWN       Structured diagnostics
                                                  and conservative branch
                                                  handling exist.
                                                  Adversarial ASTs, deep
                                                  nesting, and exception
                                                  recovery were not
                                                  executed.

  L3 --- Optimized        UNKNOWN                 No benchmark,
                                                  allocation, or memory
                                                  profile was run.

  L4 --- Verifiable       Partial                 Stable codes, source
                                                  locations,
                                                  deterministic sorting,
                                                  and focused tests
                                                  exist. Independent
                                                  execution and property
                                                  testing remain
                                                  outstanding.
  -----------------------------------------------------------------------

## 6. Potential risks and contract questions

These are review targets, not confirmed defects.

### 6.1 Recursive traversal and input preconditions

**OBSERVED:** Statement and expression analysis recursively calls
`_statement()`, `_expression()`, `_block()`, `_if_stmt()`, and
`_function_decl()`. No semantic-analyzer-specific depth counter or
iterative traversal was observed.

**OBSERVED:** The CLI validates the AST before semantic analysis, and
AST validation has a configured structural depth ceiling. The public
`analyze()` API does not enforce that validation step itself.

**DERIVED:** Deep or malformed ASTs passed directly to the public
analyzer may exercise recursion paths outside the CLI's validated-input
path. The documented precondition may be sufficient for intended
callers, but its enforcement and failure behavior need tests.

**NOT_TESTED:** Maximum safe nested block, expression, function, and
else-if depth for direct analyzer calls.

### 6.2 Definite-assignment boundaries

The implementation handles simple `if` joins and conservatively handles
`while`, but does not expose a general control-flow graph or path-state
model.

**UNKNOWN:** Whether all intended combinations of nested conditionals,
shadowing, assignments in conditions, nested functions, and returns
behave correctly.

### 6.3 Two initialization representations

**OBSERVED:** `Symbol` has an `initialized` field, while
read-before-initialization checks use a separate set of Symbol object
identities. The inspected analyzer writes the field when constructing
symbols but does not use that field for the read check.

**DERIVED:** This creates two representations of initialization state.
Their intended relationship should be documented or simplified in a
separately authorized change. No behavior defect is established by this
observation alone.

### 6.4 Exception-safe scope restoration

**OBSERVED:** `_block()` and `_function_decl()` restore scope and
initialization-state references on their normal path, without a visible
`try/finally` guard.

**DERIVED:** An unexpected exception during nested analysis may leave
the analyzer instance at an intermediate scope until the next
`analyze()` call resets it. Same-call recovery is not established.

**NOT_TESTED:** Injected-exception behavior and analyzer reuse after an
unexpected internal exception.

### 6.5 Specification drift

**OBSERVED:** `docs/03-language-specification.md` still says exact
semantic rules must be specified before semantic analysis is implemented
and lists semantic analysis as planned. The source tree contains an
implementation and the CLI invokes it.

**DERIVED:** The specification's implementation-status and
semantic-contract sections are stale relative to the inspected code.
This is documentation drift, not evidence that the implementation is
incorrect.

**AUTHORIZATION NOTE:** This audit does not modify the specification or
governance documents.

### 6.6 Diagnostic completeness

**UNKNOWN:** Whether every error category has consistent primary/related
spans and source identity for parser-generated and programmatically
constructed ASTs. Only selected metadata cases are covered by the
inspected tests.

## 7. UNKNOWN / NOT_TESTED evidence gaps

-   No independent execution of `tests/test_semantic.py` or the full
    suite.
-   No property-based or fuzz testing of nested scopes and control-flow
    combinations.
-   No stress test of deep expressions, nested blocks, or long else-if
    chains.
-   No benchmark for parent-chain scope resolution or large symbol
    tables.
-   No memory/allocation profile for large programs.
-   No systematic direct-API tests with malformed or unvalidated AST
    values.
-   No injected-exception test for analyzer state restoration.
-   No explicit contract test for chained calls or non-identifier
    callable expressions.
-   No independent confirmation across the supported Python version
    matrix.

## 8. Recommended verification experiments

1.  **Scope matrix:** same-scope duplicates, nested shadowing, lookup
    after block exit, function-local shadowing, and recursive function
    references.
2.  **Definite-assignment matrix:** assignments in both/one/no branches,
    nested if/else-if, loop-only assignment, assignment in conditions,
    and shadowed symbols.
3.  **Function matrix:** duplicate declarations, duplicate parameters,
    recursion, nested functions, exact arity, and return-context
    boundaries.
4.  **Callable contract matrix:** direct identifier calls, grouped
    identifiers, call results called again, and non-function identifiers
    as callees; compare with the intended language contract.
5.  **Depth and robustness:** deeply nested valid ASTs within and beyond
    AST validation limits; test validated CLI path and direct analyzer
    precondition separately.
6.  **Exception recovery:** inject a controlled exception during nested
    analysis and inspect analyzer reuse/state reset.
7.  **Diagnostics:** verify stable codes, deterministic ordering, source
    identity, primary spans, and related spans for every category.
8.  **Performance:** measure scope lookup and analysis time/memory
    against increasing scope depth, symbol count, and AST size.
9.  **Integration:** execute semantic-focused CLI tests and the complete
    supported Python test matrix after any separately approved changes.

Each experiment should record exact input, expected result, actual
result, environment, and reproducible command. Reduce any failure to a
minimal case before declaring a confirmed defect.

## 9. Scope and authorization boundary

This report is an audit artifact only. It does not authorize
source-code, architecture, semantic-rule, specification, or governance
changes; automatic remediation; or merge to `main`.

Any implementation or contract change requires a separate
evidence-backed Change Plan and explicit Owner approval. Merge approval
remains separate from PR creation.

## 10. M4 preliminary conclusion

**OBSERVED:** ZEN's semantic analyzer implements lexical scope/name
resolution, selected declaration and assignment rules, symbol-identity
definite assignment, function-context checks, structured diagnostics,
and CLI integration after AST validation.

**DERIVED:** Its strongest current capability is a focused semantic
validation layer for existing v0.1 constructs. It should not be
described as a full static type checker or complete control-flow
analyzer.

**UNKNOWN / NOT_TESTED:** Robustness under adversarial nesting, direct
API misuse, full semantic edge-case coverage, and performance remain
unverified.

The next step is evidence gathering through the verification experiments
above---not immediate production changes. This M4 audit remains
preliminary until those experiments are independently executed and
recorded.
