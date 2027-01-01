# M1 --- Lexer Capability Audit

**Project:** ZEN Programming Language\
**Milestone:** M1 --- Lexer Audit\
**Audit type:** Read-only source and test inspection\
**Status:** Preliminary audit report; execution-based verification
remains pending\
**Date:** 2026-11-29

## 1. Scope and baseline

This audit inspects the Lexer implementation, its declared language
rules, and the existing lexer test module. No production source, test,
grammar, or configuration files were modified as part of the audit.

-   Repository: `zixzax141298-ui/Zen`
-   Base branch: `main`
-   Baseline commit: `b9d81b14ebfd6c37b483e6d6c7b2224c18a79eff`
-   Lexer source: `src/zen/lexer.py`
-   Lexer tests: `tests/test_lexer.py`
-   Language specification: `docs/03-language-specification.md`

### Evidence limitations

The repository files were inspected through GitHub. The test module was
statically enumerated and reviewed, but no test command, benchmark,
memory measurement, fuzzing session, or CI run was executed during this
audit.

Therefore, this report does not claim that tests pass or that the Lexer
is defect-free.

## 2. Executive assessment

The current Lexer implementation has a substantial functional surface
and explicit resource ceilings. Its source structure appears aligned
with the lexical rules in the v0.1.0 language specification for the
areas inspected.

The existing tests cover ordinary token recognition, malformed input,
source locations, newline variants, token immutability, repeat
invocation, and several resource-limit boundaries.

The strongest remaining evidence gaps are performance and memory
characterization, systematic fuzz/property testing, and a clearer
statement of the public Token construction contract.

No confirmed production defect is asserted by this static inspection.
This is not a clean bill of health: execution-based and adversarial
verification remain outstanding.

## 3. OBSERVED --- implemented capabilities

### 3.1 Token model and recognition

The Lexer defines token categories for:

-   EOF and logical newlines.
-   Identifiers and keywords.
-   Integer, float, and string literals.
-   Arithmetic, assignment, comparison, and logical operators.
-   Parentheses, braces, brackets, comma, colon, and semicolon.

Keyword, single-character token, and two-character operator mappings are
explicit lookup tables.

Identifiers are ASCII-based: an initial ASCII letter or underscore,
followed by ASCII letters, digits, or underscores. The implementation
rejects a single `&` or `|` and reports that the doubled operator is
required.

### 3.2 Strings and numbers

The implementation supports single- and double-quoted strings and the
specified escapes for newline, carriage return, tab, backslash, and
quote characters. Unknown escapes and physical newlines inside strings
are rejected.

Integer and decimal-float scanning is explicit. Numeric suffixes are
rejected. Integer and float digit limits are enforced, and non-finite
float values are rejected.

### 3.3 Comments and line endings

The implementation recognizes line comments (`//`) and block comments
(`/* ... */`). Block comments are non-nesting in accordance with the
inspected specification. Newlines inside block comments are emitted as
NEWLINE tokens.

LF, CRLF, and CR are each treated as one logical newline. Original
source characters are retained in newline token lexemes. Columns advance
by Python string characters; a tab advances one column.

### 3.4 Diagnostics and repeated calls

Lexer errors carry a message, line, and column. The implementation
stores the first lexical error and re-raises an equivalent error on a
later `tokenize()` call instead of resuming and returning a truncated
token stream.

After successful tokenization, repeated calls return copies of the token
list. This prevents callers from mutating the cached list through a
returned result.

### 3.5 Resource ceilings
The implementation declares the following limits:

| Resource | Limit |
|---|---:|
| Source | 2,097,152 Python Unicode code points |
| Identifier | 256 characters |
| Decoded string value | 1,048,576 characters |
| Single comment body | 1,048,576 source characters |
| Non-EOF tokens | 262,144 |
| Integer literal | 1,024 digits |
| Float literal | 1,024 digits, excluding the decimal point |

The implementation checks source length in the constructor, applies
identifier/string/comment limits during scanning, and applies the token
ceiling when adding non-EOF tokens. EOF is appended separately and is
not included in the token ceiling.

The block-comment counter explicitly counts CRLF as two source code
points while line accounting treats it as one logical newline.

## 4. OBSERVED --- existing test inventory

Static enumeration of `tests/test_lexer.py` found **66 test methods**
across the lexer, token-safety, and resource-safety test classes.

The test inventory includes:

-   Empty input, keywords, identifiers, numbers, strings, operators, and
    punctuation.
-   Line and block comments.
-   Invalid characters, invalid escapes, unterminated strings/comments,
    and numeric suffixes.
-   LF, CRLF, CR, mixed newline styles, EOF locations, and diagnostic
    locations.
-   Token immutability and constructor type checks.
-   Repeat tokenization and returned-list isolation.
-   Source, identifier, string, comment, and token-limit boundaries.
-   Failure retry behavior and newline tokens emitted from block
    comments.

**Execution status:** NOT_TESTED in this audit session. The count above
is a static count of test methods, not a test result.

## 5. DERIVED --- capability assessment
The following is a qualitative assessment based on source and test
inspection only. It is not a maturity certification.

| Dimension | Current assessment | Evidence limitation |
|---|---|---|
| L1 Functional | Broad lexical functionality is implemented and mapped to the v0.1.0 rules inspected. | Runtime execution of the test suite was not performed. |
| L2 Robust | Explicit limits, source locations, and failed-scan latching are present. | Adversarial and property-based execution remains outstanding. |
| L3 Optimized | UNKNOWN. | No benchmark, allocation profile, or peak-memory measurement was performed. |
| L4 Verifiable | Token locations, deterministic lookup tables, repeat-call behavior, and focused tests support inspectability. | No independent fuzzing, differential test, or reproducibility run was performed. |

## 6. Potential contract questions and risks

These are review questions, not confirmed defects.

### 6.1 Token type-to-literal relationship

`Token.__post_init__` validates that the token type is a TokenType, the
lexeme is a string, and the literal is one of the permitted primitive
types (or None), with finite floats only. It does not enforce a
token-specific relationship between `TokenType` and `literal`.

For example, the constructor's general validation does not itself prove
that an INTEGER token carries an integer literal or that a STRING token
carries a string literal.

The current tests also intentionally exercise broad primitive literal
acceptance using an IDENTIFIER token. The intended public construction
contract should therefore be clarified before treating this as a defect
or changing it.

### 6.2 Partial internal token state after failure

A failed scan can leave already-emitted tokens in the Lexer's `tokens`
attribute. The public `tokenize()` method raises and latches the error,
so it does not return that partial stream as a successful result.
Whether direct inspection of the `tokens` attribute is supported public
behavior should be clarified.

### 6.3 Resource ceilings are not memory guarantees

The source and token limits bound important dimensions of work, but they
do not by themselves establish a measured peak-memory ceiling. The
caller has already allocated the source string before constructing the
Lexer. Token objects, lexeme slices, decoded string values, and the
retained source can also contribute to memory use.

### 6.4 Performance and scaling are unknown

The implementation scans the complete in-memory source and accumulates
the complete token list. No evidence currently establishes throughput,
worst-case scaling, or memory behavior near configured limits.

## 7. UNKNOWN / NOT_TESTED --- evidence gaps

The following work is recommended before assigning stronger maturity
claims:

1.  Run the existing lexer test module and full test suite on the
    declared supported Python versions.
2.  Add or execute property-based tests for token stream invariants
    across generated source strings.
3.  Fuzz malformed delimiters, escape sequences, Unicode/control
    characters, mixed newlines, and numeric boundaries.
4.  Characterize peak memory and runtime near source, string, comment,
    and token ceilings.
5.  Test repeated and adversarial delimiter patterns, including long
    unterminated strings and comments.
6.  Clarify and test the intended public Token constructor contract.
7.  Clarify whether direct access to the Lexer's internal token
    accumulator is supported.
8.  Verify the non-nesting block-comment behavior with an explicit
    regression test if it is not already covered elsewhere.

No result is claimed for these unexecuted experiments.

## 8. Recommended verification experiments
| Experiment | Method | Success criterion |
|---|---|---|
| Existing regression suite | Run `python -m pytest -q tests/test_lexer.py` | Exact command and result recorded; all failures investigated. |
| Full integration suite | Run `python -m pytest -q` | Lexer integration introduces no unexplained regressions. |
| Token invariants | Generate valid/invalid inputs and inspect token spans, ordering, and EOF count. | Invariants hold or failures are reproducible and classified. |
| Newline matrix | Exercise LF, CRLF, CR across code, strings, and comments. | Logical line and column behavior matches specification. |
| Resource boundaries | Test at and above each configured ceiling. | Exact boundary behavior and error locations match specification. |
| Fuzzing | Bounded deterministic fuzz/property test campaign. | No crashes, hangs, silent truncation, or inconsistent repeat results. |
| Performance and memory | Measure representative and near-limit inputs. | Measurements are recorded with environment and input sizes; no unsubstantiated optimization claim. |

These are proposed experiments. They are not authorization to change
production code, tests, language rules, or resource ceilings.

## 9. Scope and authorization boundary

This audit report is intended as the only proposed repository addition
in the M1 PR.

Excluded:

-   Changes to `src/zen/lexer.py` or any other production source.
-   Changes to existing tests.
-   Changes to grammar, token contracts, public APIs, or resource
    limits.
-   Changes to governance documents.
-   Dependency additions.
-   Merge to `main`.

Any implementation response to findings requires a separate, explicit
Owner-approved Change Plan.

## 10. M1 preliminary conclusion

**M1 static inspection: completed for the source and test files listed
above.**

**M1 execution verification: pending.**

The Lexer has a broad implemented feature set and explicit resource
controls. Its practical robustness, performance ceiling, memory profile,
and behavior under generated adversarial inputs remain to be established
through reproducible execution-based experiments.

The next evidence-producing action is to run the existing tests and
conduct the bounded experiments in Section 8. No implementation change
is recommended solely from this static inspection.
