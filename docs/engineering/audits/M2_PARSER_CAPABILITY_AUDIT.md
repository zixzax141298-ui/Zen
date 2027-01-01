# M2 — Parser Capability Audit

**Project:** ZEN Programming Language
**Milestone:** M2 — Parser Capability Audit
**Audit mode:** Read-only, static GitHub source inspection
**Status:** Preliminary — runtime experiments not yet executed
**Audit baseline:** `44e5813fae01aa7118c5190a82e0e9d31f99d9ea`
**Audit date:** 2026-11-29

---

## 1. Scope and evidence method

This audit examines the parser implementation and its directly relevant contracts:

- `src/zen/parser/parser.py`
- `src/zen/parser/context.py`
- `src/zen/parser/diagnostics.py`
- `src/zen/limits.py`
- `src/zen/ast/nodes.py`
- `src/zen/ast/validation.py`
- `tests/test_parser_v01.py`
- `tests/test_parser_depth.py`
- `docs/03-language-specification.md`

The inspection was performed against GitHub content at the baseline commit above. This is a static source review. No test suite, benchmark, fuzzing campaign, or runtime experiment was executed as part of this audit.

Evidence labels:

- **OBSERVED** — directly visible in the inspected source or test files.
- **DERIVED** — reasoned implication of observed source structure.
- **UNKNOWN** — requires further evidence.
- **NOT_TESTED** — no runtime experiment was executed.

## 2. Executive assessment

**OBSERVED:** ZEN has an implemented recursive-descent parser that constructs canonical AST nodes. The implementation contains dedicated parsing functions for declarations, control flow, blocks, assignment, precedence levels, unary expressions, calls, and primary expressions. It attaches source spans and source identity to constructed nodes.

**OBSERVED:** Parser context tracks parser nesting depth and total AST node count. The parser has explicit handling for unary, grouping, assignment, and block nesting, and a top-level `RecursionError` conversion to `ParseError`.

**DERIVED:** The parser has a meaningful functional foundation, but its resource-control strategy is not yet demonstrated to cover every recursive grammar path. Nested calls in argument expressions and recursive `else if` parsing deserve direct verification.

**OBSERVED:** The current parser test inventory contains 10 test functions in `test_parser_v01.py` and 4 in `test_parser_depth.py`, for 14 parser-specific test functions identified by static inspection. This is a function count, not a count of assertions or executed test cases.

**UNKNOWN:** Runtime robustness, performance, memory behavior, and complete conformance to the formal grammar remain unverified by this audit.

No confirmed production defect is declared by this static review alone.

## 3. OBSERVED implementation capabilities

### 3.1 Parser architecture

`src/zen/parser/parser.py` implements a recursive-descent parser.

Observed parsing stages include:

- Program and statement boundaries.
- Variable declarations (`let`, `const`).
- Function declarations and parameter lists.
- `if`, `else`, `else if`, and `while`.
- `return`.
- Blocks.
- Assignment.
- Logical OR and AND.
- Equality and comparison.
- Addition/subtraction and multiplication/division/modulo.
- Unary expressions.
- Function calls and chained calls.
- Literals, identifiers, and grouping.

The precedence functions use loops for repeated binary operators, consistent with left-associative parsing at those levels. Assignment recurses on its right-hand side, consistent with right-associative assignment.

The public `parse()` function validates that source is a string, creates a `SourceIdentifier` when one is not supplied, tokenizes through `Lexer`, and invokes the parser.

### 3.2 AST construction and source identity

**OBSERVED:**

- Parser output is the canonical `Program` AST.
- AST nodes are constructed with source spans and `source_id`.
- The parser tracks AST node creation through `ParseContext.track_node()`.
- `Program`, declarations, blocks, control-flow statements, and expression nodes are constructed directly.
- Existing parser tests call `validate_ast()` for selected programs and assert valid AST results.

**UNKNOWN:** Full parser-output conformance to all AST structural invariants has not been established by the small parser-specific test inventory or by this static review.

### 3.3 Diagnostics

`ParseError` is an immutable exception data class with:

- A non-empty message.
- Positive line and column values.
- Optional `SourceSpan`.
- Optional `SourceIdentifier`.
- Conversion to the shared `Diagnostic` representation.

Ordinary syntax errors created by `_error_at_current()` use the current token's line, column, span, and parser source identity.

### 3.4 Parser resource accounting

`ParseContext` is immutable and validates non-negative depth and node counts. It enforces:

- `MAX_PARSER_DEPTH` when entering a tracked nested parser context.
- `MAX_AST_NODES` when tracking a newly constructed AST node.

The parser explicitly enters tracked depth for:

- Recursive assignment right-hand sides.
- Unary operands.
- Grouped expressions.
- Blocks.

### 3.5 Existing parser test inventory

Static inventory:

| Test file | Test functions |
|---|---:|
| `tests/test_parser_v01.py` | 10 |
| `tests/test_parser_depth.py` | 4 |
| **Total** | **14** |

The v0.1 tests cover empty programs, declarations, const initializer requirement, right-associative assignment, operator precedence, a function and if/else example, trailing argument comma rejection, invalid assignment target, statement separator requirement, and chained calls.

The depth tests cover deep unary input, deep grouping, moderate grouping, and shallow unary input.

These counts describe source inventory only. They do not establish that tests pass on the audited baseline.

## 4. DERIVED capability assessment

The following L1–L4 framework is an internal evaluation framework for this audit, not an industry standard.

| Dimension | Preliminary assessment | Evidence limitation |
|---|---|---|
| L1 Functional | Broad v0.1 grammar constructs are implemented in dedicated recursive-descent routines. | Full grammar conformance has not been independently executed. |
| L2 Robust | Explicit parser-depth and AST-node accounting exist; syntax errors carry source locations. | Not all recursive paths visibly enter the depth tracker; adversarial tests not run. |
| L3 Optimized | UNKNOWN. | No throughput, allocation, or memory benchmark. |
| L4 Verifiable | AST source identity/spans, structured diagnostics, and focused parser tests exist. | No fuzzing, property testing, differential testing, or independent full-suite run. |

## 5. Potential risks and contract questions

### 5.1 Recursive paths not visibly covered by parser-depth accounting

**OBSERVED:** `_push_depth()` is used in assignment, unary, grouping, and block parsing.

**OBSERVED:** `_finish_call()` parses each argument by calling `_expression()` but does not visibly enter a new `ParseContext` depth before parsing nested argument expressions.

**OBSERVED:** `_if_statement()` recursively invokes itself for an `else if` branch. That recursive transition does not visibly call `_push_depth()`.

**DERIVED:** Deeply nested calls such as `f(f(f(1)))` and long `else if` chains may consume Python call stack without corresponding increments to `MAX_PARSER_DEPTH`.

**NOT_TESTED:** Whether these inputs reach Python's recursion limit on the audited runtime, and at what input depth.

This is a high-priority experiment, not yet a confirmed runtime defect.

### 5.2 Broad `RecursionError` conversion

**OBSERVED:** The public `parse()` function catches `RecursionError` around `parse_program()` and converts it to `ParseError` with line 1, column 1, `span=None`, and the current `source_id`.

**DERIVED:** A recursion failure from any internal parser operation within that boundary can be reported as a generic nesting-depth error, even if it did not originate from a tracked grammar nesting transition.

**DERIVED:** The resulting diagnostic has no `SourceSpan`; `ParseError.as_diagnostic()` therefore cannot construct a `SourceLocation` for this fallback error.

**UNKNOWN:** Whether this broad conversion is intentional as a last-resort safety boundary or masks internal implementation failures.

### 5.3 AST resource-limit enforcement boundaries

`src/zen/limits.py` defines:

- `MAX_AST_NODES`
- `MAX_AST_DEPTH`
- `MAX_PARSER_DEPTH`
- `MAX_DIRECT_CHILDREN`
- `MAX_EXPRESSION_NODES`
- `MAX_STATEMENT_NODES`

**OBSERVED:** `ParseContext` directly enforces `MAX_AST_NODES` and `MAX_PARSER_DEPTH`.

**OBSERVED:** AST node collection construction uses `MAX_DIRECT_CHILDREN` in `src/zen/ast/nodes.py`. AST validation defines additional structural limits.

**UNKNOWN:** Whether all AST depth, expression-node, statement-node, and collection-limit violations originating from source text are converted into source-located parser diagnostics as required by the specification.

**DERIVED:** The boundary between parser-owned source diagnostics and AST-constructor/validator exceptions needs an explicit contract and tests.

### 5.4 Grammar and implementation documentation drift

**OBSERVED:** The inspected parser source contains a working implementation.

**OBSERVED:** `docs/03-language-specification.md` still contains statements in sections 5.5 and 9 that say the parser is not implemented or that parser resource enforcement is not implemented.

**DERIVED:** The specification's implementation-status statements are stale relative to the inspected source baseline. The formal grammar itself remains useful as a comparison target, but status claims should not be treated as current implementation evidence.

This audit does not authorize changing the specification.

### 5.5 Test breadth

**OBSERVED:** Fourteen parser-specific test functions are present in the two inspected test files.

**UNKNOWN:** Coverage from other test modules, integration tests, or CI may exercise additional parser behavior; this audit has not exhaustively searched or executed all such tests.

**DERIVED:** The focused tests do not visibly cover the recursive paths identified above, nor do they establish comprehensive source-span correctness, all newline/semicolon edge cases, or parser resource-limit boundary behavior.

## 6. UNKNOWN / NOT_TESTED evidence gaps

The following remain unverified:

- Full parser test execution on baseline `44e5813`.
- Full repository test execution on that baseline.
- Nested call depth just below and above the intended limit.
- Long `else if` chains near and beyond the intended limit.
- Nested function declarations and blocks at depth boundaries.
- AST node-count boundary behavior from source input.
- Direct-child collection boundaries for statements, parameters, and call arguments.
- AST structural depth and expression/statement node ceilings from parser-generated input.
- Exact line/column/span behavior for syntax errors at EOF, after newlines, and in nested constructs.
- Newline and semicolon behavior across all parenthesized contexts.
- Grammar-to-parser conformance for every production.
- Parser throughput, memory use, and scaling on large valid and invalid inputs.
- Deterministic behavior and error quality under fuzzed malformed token streams.

## 7. Recommended verification experiments

| Experiment | Method | Success criterion |
|---|---|---|
| Baseline tests | Run both parser test modules, then full pytest suite. | Record exact pass/fail counts and environment. |
| Nested calls | Generate `f(` nesting in call arguments around the configured depth. | Controlled, correctly located parser diagnostic; no raw `RecursionError`. |
| `else if` chain | Generate long valid and invalid `else if` chains. | Depth behavior follows documented limit and remains controlled. |
| Block nesting | Generate nested blocks/functions around parser-depth boundary. | Boundary is deterministic and error location identifies the offending construct. |
| AST node ceiling | Generate source with increasing declarations/expressions. | Limit is enforced before uncontrolled allocation and reported as a parser diagnostic. |
| Collection ceilings | Generate parameter, argument, and statement collections around their limits. | No unexpected raw `ValueError` or memory exhaustion; documented diagnostic contract holds. |
| Source-span matrix | Test malformed syntax at start, middle, EOF, and after LF/CRLF/CR. | Line, column, span, and source identity match source coordinates. |
| Grammar matrix | Build one valid/invalid sample for every EBNF production and restriction. | Parser acceptance/rejection matches the formal grammar. |
| Property/fuzz testing | Generate bounded token/source sequences with reproducible seeds. | No uncaught implementation exceptions; failures are reproducible and classified. |
| Performance profile | Benchmark representative small, medium, and large sources. | Publish input sizes, runtime, peak memory, and repeatability details. |

## 8. Preliminary conclusion

**OBSERVED:** ZEN has a substantive recursive-descent parser implementation and a canonical AST construction path. It includes source-aware syntax diagnostics and explicit accounting for selected parser nesting and AST node count.

**DERIVED:** The most important M2 verification target is completeness of resource accounting across every recursive grammar path, especially nested calls and recursive `else if` chains. The broad `RecursionError` fallback and AST limit-to-diagnostic boundary also deserve focused tests.

**UNKNOWN:** Whether the parser currently meets all intended robustness, resource, and diagnostic contracts.

**NOT_TESTED:** No runtime tests, fuzzing, benchmarks, or independent full-suite validation were executed during this static GitHub audit.

No confirmed production defect is declared by this report. Any implementation change requires a separate Owner-approved Change Plan. This report itself is an audit artifact and does not authorize source-code, architecture, or governance changes.
