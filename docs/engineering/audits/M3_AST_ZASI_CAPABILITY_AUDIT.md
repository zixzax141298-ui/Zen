# M3 — AST + ZASI Capability Audit

**Project:** ZEN Programming Language
**Milestone:** M3 — AST + ZASI Capability Audit
**Audit mode:** Read-only static GitHub source inspection
**Status:** Preliminary — runtime experiments and independent test execution remain pending
**Audit baseline:** `8affabdb180c47d62a9a3f96940771c5c99e206b`
**Repository:** `zixzax141298-ui/Zen`
**Audit date:** 2026-11-29

---

## 1. Scope and evidence method

This report reviews the AST and ZASI implementation at the stated baseline:

- `src/zen/ast/nodes.py`
- `src/zen/ast/source_identity.py`
- `src/zen/ast/source_location.py`
- `src/zen/ast/source_span.py`
- `src/zen/ast/traversal.py`
- `src/zen/ast/validation.py`
- `src/zen/ast/fingerprint.py`
- `src/zen/ast/legacy.py`
- `src/zen/limits.py`
- AST-focused tests under `tests/test_ast*.py`

Evidence labels:

- **OBSERVED** — directly visible in the inspected source or test files.
- **DERIVED** — reasoned implication of observed source structure.
- **UNKNOWN** — requires further evidence.
- **NOT_TESTED** — no runtime experiment was executed as part of this audit.

This is a static source audit. Test names and assertions were inspected, but the test suite was not executed independently for this report. No production defect is declared solely from static inspection.

## 2. Executive assessment

**OBSERVED:** ZEN has a substantial typed AST model consisting of 15 canonical node types. The nodes are immutable dataclasses, validate field types during construction, normalize bounded child collections to tuples, and enforce local child-span containment and ordering.

**OBSERVED:** Source identity and source coordinates are represented separately. `SourceIdentifier` is an explicit opaque token; `SourceSpan` represents 1-based, half-open coordinates; `SourceLocation` pairs the two.

**OBSERVED:** `validate_ast()` performs iterative structural validation with explicit enter/exit frames. It checks canonical node types, source identity consistency, spans, child relationships, cycles, reused node objects, source order, function metadata, and multiple resource dimensions.

**OBSERVED:** `fingerprint_ast()` validates before encoding and uses a closed, versioned schema with SHA-256. Its structural encoding is iterative and deliberately excludes source identity and source coordinates after validation.

**DERIVED:** The implementation provides a strong functional and verifiability foundation for canonical AST handling. The remaining audit focus should be on adversarial validation behavior, public API contracts, resource consumption for programmatically constructed AST values, and the precise meaning of structural fingerprints.

**UNKNOWN:** Whether these properties hold under the full supported runtime matrix, extreme adversarial inputs, and long-running real workloads. Static inspection does not establish performance, memory ceilings, or compatibility guarantees.

No confirmed production defect is declared by this static review alone.

## 3. OBSERVED implementation capabilities

### 3.1 Canonical node model

**OBSERVED:**

- The canonical model includes `Program`, `VarDecl`, `FunctionDecl`, `BlockStmt`, `IfStmt`, `WhileStmt`, `ReturnStmt`, `ExpressionStmt`, `LiteralExpr`, `IdentifierExpr`, `UnaryExpr`, `BinaryExpr`, `GroupingExpr`, `AssignExpr`, and `CallExpr`.
- `Node` is a frozen, slotted dataclass with a required `SourceSpan` and optional `SourceIdentifier` for staged legacy compatibility.
- Concrete nodes use frozen, slotted dataclasses and validate required child types and primitive field types in `__post_init__`.
- Program and block statement collections, function parameters, and call arguments are normalized or required to be tuples.
- `_tuple_of()` bounds iterable materialization and stops when the first excess item is encountered.
- Child collection size is bounded by `MAX_DIRECT_CHILDREN`; call construction reserves one direct-child slot for the callee.
- Literal values are restricted to exact `None`, `bool`, `int`, `float`, and `str` types; non-finite floats are rejected.
- Assignment targets must be `IdentifierExpr`.
- Function metadata (`name_span` and `parameter_spans`) remains optional at construction for legacy compatibility, while canonical validation requires it.

**DERIVED:** Constructor-level checks reduce the number of malformed trees that can be created through normal constructors. They do not eliminate the need for `validate_ast()`, because objects can be corrupted through mechanisms such as `object.__setattr__`, deserialization, or noncanonical construction paths.

### 3.2 Source identity and source coordinates

**OBSERVED:**

- `SourceIdentifier.new()` explicitly allocates a UUID4-backed identifier.
- `SourceIdentifier.parse()` validates token representation only; its documentation explicitly says that parsing does not prove registry membership, authenticity, or historical continuity.
- `SourceSpan` uses 1-based line and column coordinates and half-open ranges: start inclusive, end exclusive.
- `SourceSpan` rejects non-integer, non-positive, and reversed coordinates.
- `SourceLocation` pairs a `SourceIdentifier` with a `SourceSpan`.
- A node's `location` property returns `None` when source identity is absent.

**DERIVED:** Source identity is a logical compilation-unit label, not a cryptographic proof of origin or a trusted provenance registry. Consumers must not interpret a syntactically valid identifier as proof that source content is authentic.

### 3.3 Traversal

**OBSERVED:**

- `iter_child_nodes()` yields direct AST children in deterministic field/source order.
- It excludes `None` optional fields and rejects non-Node values encountered in child fields.
- Traversal behavior is explicitly mapped for each canonical node shape.

**DERIVED:** The explicit traversal map is predictable and reviewable, but it creates a maintenance obligation: any new canonical node type or child field must be added consistently to traversal, validation, fingerprint schemas, and tests.

### 3.4 ZASI structural validation

**OBSERVED:**

- `validate_ast()` requires a `Program` root and returns an `ASTValidationResult`.
- The result reports validity, diagnostics, nodes visited, maximum depth, expression count, statement count, parameter count, and whether validation completed.
- Validation uses an explicit stack with enter/exit frames instead of recursive Python calls.
- Separate `active` and `seen` identity sets distinguish a cycle (`AST_NODE_CYCLE`) from a reused node (`AST_NODE_REUSED`).
- Canonical validation checks exact supported node types, source identity presence/type/consistency, span validity, child type and collection shape, source containment/order, and required function metadata.
- Diagnostics carry stable codes, component identity (`ZASI`), and source locations when a valid location can be recovered.
- Function name, parameter, and body spans are checked for containment, count agreement, ordering, and non-overlap.
- The validator tracks total nodes, structural depth, expression nodes, statement nodes, direct children, and aggregate function parameter count.
- `ASTValidationLimits` can tighten but cannot loosen the configured hard ceilings.
- Validation reports incomplete traversal separately from validity.

**OBSERVED:** The configured hard limits in `src/zen/limits.py` include:

| Resource | Configured ceiling |
|---|---:|
| Total AST nodes | 1,000,000 |
| AST structural depth | 256 |
| Direct children per collection/node | 262,144 |
| Expression nodes | 262,144 |
| Statement nodes | 262,144 |
| Function parameters across a validated program | 262,144 |

**DERIVED:** The separate `is_valid` and `complete` fields are important. A consumer should require both a valid result and complete validation before treating the AST as accepted. The fingerprint implementation follows this rule.

### 3.5 Structural fingerprint

**OBSERVED:**

- Fingerprint format is versioned with prefix `zen-ast-sha256-v1:`.
- The implementation uses SHA-256, a domain-separation byte string, and a version byte.
- `_NODE_SCHEMAS` is a closed mapping for all 15 canonical node types; field order and tags are explicitly part of version 1.
- Values have type-specific encodings, including distinct boolean/integer encodings, explicit `None`, length-prefixed strings and blobs, and binary floating-point encoding.
- Arbitrary-size integers are encoded from magnitude bytes rather than decimal string conversion.
- The encoder uses an explicit operation stack and does not recursively walk nested AST nodes.
- `fingerprint_ast()` calls `validate_ast()` first and refuses invalid or incomplete results.
- Source identity and source coordinates are validated but excluded from structural fingerprint content.

**DERIVED:** The fingerprint represents the encoded canonical AST structure and values under schema version 1. It is not, by itself, proof that source text was executed, that a build artifact corresponds to a source file, or that a fingerprint is tied to an authenticated external identity.

### 3.6 Legacy adapter

**OBSERVED:** `legacy.py` contains an adapter that clones legacy AST structures, applies an explicitly supplied source identifier, validates the adapted result, and refuses cycles, reused nodes, and overwriting existing identity.

**UNKNOWN:** The complete compatibility envelope for all historical AST shapes and downstream callers has not been established by this static audit.

## 4. OBSERVED test inventory

The inspected AST-focused test files include:

| Test file | Main areas visible from test names and assertions |
|---|---|
| `tests/test_ast.py` | Source spans, immutable nodes, constructor type checks, literal restrictions |
| `tests/test_ast_construction_limits.py` | Bounded iterable consumption and constructor collection limits |
| `tests/test_ast_identity_fingerprint.py` | Determinism, versioned encoding, node schemas, identity/span exclusion, invalid-tree rejection |
| `tests/test_ast_legacy.py` | Legacy cloning, identity assignment, compatibility, cycle/reuse rejection |
| `tests/test_ast_limits.py` | Parser context and AST construction limit boundaries |
| `tests/test_ast_source_identity.py` | Identifier representation and source-location separation |
| `tests/test_ast_traversal.py` | Deterministic child traversal and invalid child handling |
| `tests/test_ast_validation.py` | Child spans/order, node graph integrity, node counting and depth |
| `tests/test_ast_validation_contract.py` | Validation diagnostics, source identity, function metadata, resource limits, iterative deep validation |
| `tests/test_ast_validation_performance.py` | A wide-program validation measurement |

**OBSERVED:** The test source includes explicit below/exact/above boundary cases for several resource dimensions, tests for cycles and reused nodes, malformed metadata, source-order corruption, and a deep validation case.

**NOT_TESTED:** This audit did not execute these tests, inspect actual CI results for this baseline, or independently measure the performance test.

## 5. DERIVED capability assessment (L1–L4)

This L1–L4 model is an internal ZEN evaluation framework, not an industry standard.

| Dimension | Preliminary assessment | Evidence limitation |
|---|---|---|
| L1 Functional | Strong implementation coverage: typed nodes, source metadata, traversal, structural validation, legacy adaptation, and versioned fingerprinting are present. | Static source inspection only; independent execution pending. |
| L2 Robust | Multiple defensive checks, bounded construction, iterative validation, graph-integrity checks, and configurable hard-capped limits are implemented. | Adversarial execution, memory profiling, and supported-runtime testing pending. |
| L3 Optimized | Iterative traversal and bounded iterable materialization avoid several recursion and unbounded-consumption patterns. | No independent benchmark, allocation profile, or comparative performance data. |
| L4 Verifiable | Stable diagnostic codes, deterministic traversal, explicit validation accounting, test cases, and versioned fingerprint schema provide inspectable evidence surfaces. | No independent reproducibility, cross-version fingerprint, or fuzz campaign executed. |

## 6. Potential risks and contract questions

These are audit questions, not confirmed defects.

### 6.1 Fingerprint meaning and compatibility

**OBSERVED:** Version 1 excludes source identity and source spans, but includes node types, declared structural fields, and literal values.

**DERIVED:** Two structurally identical ASTs from different source files can intentionally produce the same fingerprint. This is appropriate for structural identity but insufficient if a future consumer expects source provenance or execution attestation.

**UNKNOWN:** What compatibility policy governs changes to `_NODE_SCHEMAS`, encoding tags, or field order in future fingerprint versions? The implementation makes these version-1 details explicit, but the full migration and persistence contract needs verification.

### 6.2 Direct programmatic AST values and resource policy

**OBSERVED:** The AST node constructor restricts literal types and finite floats. The validator bounds node counts, structural depth, child collections, expression/statement nodes, and parameter count. The fingerprint encoder length-prefixes strings and integers.

**DERIVED:** The inspected AST limits do not visibly define a dedicated maximum string length or integer bit length for arbitrary ASTs constructed directly through the Python API. Lexer limits constrain source-derived values, but direct API construction is a separate input boundary.

**UNKNOWN:** Whether direct AST construction is a supported public trust boundary, and if so, what size policy should apply to literal strings and integers before validation/fingerprinting.

### 6.3 Diagnostic completeness and malformed object behavior

**OBSERVED:** The validator attempts to recover valid source locations and can emit diagnostics without a location when metadata is malformed. It records incomplete validation separately.

**DERIVED:** Callers must handle diagnostics with absent source locations and must not equate `complete=False` with a successful validation, even if a partial traversal found no error diagnostic.

**UNKNOWN:** Whether every public caller consistently checks both `is_valid` and `complete`, rather than only the convenience `valid` property.

### 6.4 Parallel schema maintenance

**OBSERVED:** Canonical node knowledge is represented in several explicit places: node constructors, traversal, validation's known-node set and child mapping, and fingerprint schema.

**DERIVED:** Adding a node or child field requires coordinated updates. A partial update could lead to disagreement between construction, traversal, validation, and fingerprint behavior.

**UNKNOWN:** Whether a single automated consistency test fully detects all schema drift across these layers.

### 6.5 Validation performance and memory

**OBSERVED:** The validator maintains an explicit traversal stack, `active` and `seen` sets, and a diagnostics list. It can stop when configured limits are exceeded. A performance test file exists.

**DERIVED:** Iterative traversal avoids Python recursion for validation, but still requires memory proportional to visited nodes, graph identity sets, pending stack entries, and diagnostics. Iterative does not mean constant-memory.

**UNKNOWN:** Peak memory, throughput, worst-case diagnostic volume, and behavior on hostile object graphs have not been measured here.

### 6.6 Legacy migration boundary

**OBSERVED:** Canonical validation requires source identity and function metadata; the legacy adapter has a separate validation path that permits staged identity migration.

**DERIVED:** The distinction is deliberate and should remain explicit. Legacy-compatible objects should not silently be treated as canonical validated ASTs.

**UNKNOWN:** Whether every public consumer clearly distinguishes legacy-adapted, canonical-validated, and merely constructed ASTs.

## 7. UNKNOWN / NOT_TESTED evidence gaps

1. **NOT_TESTED:** No AST-focused tests or full test suite were executed independently during this audit.
2. **NOT_TESTED:** No property-based or fuzz testing of corrupted node fields, arbitrary object graphs, or malformed source spans.
3. **NOT_TESTED:** No peak-memory profiling near node, depth, child, parameter, or literal-size boundaries.
4. **NOT_TESTED:** No independent benchmark of validation and fingerprint throughput on wide and deep trees.
5. **NOT_TESTED:** No cross-process or cross-Python-version fingerprint reproducibility experiment.
6. **UNKNOWN:** The intended resource contract for direct programmatic AST literal values.
7. **UNKNOWN:** The complete external compatibility contract for fingerprint version changes.
8. **UNKNOWN:** Whether every production caller requires both `is_valid` and `complete`.
9. **UNKNOWN:** Whether schema consistency is comprehensively guarded when new AST node types are introduced.
10. **UNKNOWN:** Whether all legacy AST shapes and migration paths remain compatible with current consumers.

## 8. Recommended verification experiments

| Experiment | Method | Success criterion |
|---|---|---|
| Focused regression baseline | Run all `tests/test_ast*.py` on the audit baseline. | All AST tests pass; exact command, environment, and result recorded. |
| Full integration baseline | Run the complete repository test suite. | No regressions; failures categorized and reproducible. |
| Graph-integrity mutation tests | Generate cycles, shared child references, malformed child fields, and unsupported subclasses. | Each invalid graph is rejected with stable diagnostic codes; no crash or infinite traversal. |
| Source metadata property tests | Generate valid/invalid spans, mixed identities, overlapping siblings, and malformed function metadata. | Valid cases pass; invalid cases fail with correct source and related locations. |
| Resource boundary matrix | Exercise below, exact, and above limits for nodes, depth, expressions, statements, direct children, and parameters. | Exact boundaries behave consistently; over-limit inputs are rejected and incomplete status is accurate. |
| Direct literal-size policy | Construct large strings and integers through the public AST API and fingerprint them under controlled memory/time limits. | Owner-approved size policy is explicit; processing remains bounded or rejects inputs predictably. |
| Fingerprint reproducibility | Fingerprint equivalent structures across fresh processes and supported Python versions. | Same version/schema produces identical fingerprints; source identity/span changes alone do not change the result. |
| Fingerprint schema mutation | Change one structural field/value at a time in isolated test fixtures. | Structural changes alter the fingerprint; invalid/incomplete trees are refused. |
| Wide/deep performance | Measure validation and fingerprint time and peak memory across controlled tree shapes. | Results are repeatable and remain within an Owner-approved resource budget. |
| Schema consistency | Add a test that compares canonical node types and child/field coverage across traversal, validation, and fingerprint declarations. | Missing or inconsistent schema registration fails deterministically. |
| Legacy migration matrix | Exercise historical node shapes, explicit identity assignment, cycles, reused nodes, and preexisting identity. | Supported legacy cases adapt predictably; unsupported cases fail without mutating the original tree. |

## 9. Scope and authorization boundary

This report is an M3 audit artifact only.

It does not authorize:

- AST or ZASI source-code changes;
- architecture changes;
- governance or specification edits;
- changes to resource limits or fingerprint format;
- commits, pushes, merges, releases, or deployment.

Any implementation or documentation change requires a separate Owner-approved Change Plan. A pull request containing this report is report-only and does not imply approval to implement findings.

## 10. M3 preliminary conclusion

**OBSERVED:** ZEN has a mature-looking canonical AST foundation: immutable typed nodes, explicit source identity and spans, deterministic traversal, iterative ZASI validation, bounded structural accounting, a legacy adapter, and a versioned structural fingerprint.

**DERIVED:** The most valuable next verification work is not to assume missing capability, but to independently exercise the existing contracts: graph integrity, metadata correctness, hard-limit boundaries, direct API literal-size policy, schema consistency, and fingerprint reproducibility.

**UNKNOWN:** Whether the implementation meets all intended robustness, performance, compatibility, and resource guarantees under real and adversarial workloads.

**NOT_TESTED:** This report is based on static GitHub source inspection. No runtime tests, fuzzing, memory profiling, or independent benchmark was executed for this report.

No confirmed production defect is declared by this report. Any implementation change requires a separate Owner-approved Change Plan. This report itself does not authorize source-code, architecture, or governance changes.
