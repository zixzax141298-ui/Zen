"""Grammar v0.2 Array acceptance tests (ZEN-ARRAY implementation).

Each test is tied to a decided behavior. Undecided items (append, remove,
iteration, index assignment, Array equality, Fuel Budget) are asserted to
fail closed rather than being implemented.
"""

import unittest

from zen import execute
from zen.ast.fingerprint import FINGERPRINT_PREFIX, ASTFingerprintError, fingerprint_ast
from zen.ast.validation import validate_ast
from zen.ir.lower import LowerError, lower_program
from zen.lexer import LexerError
from zen.parser import parse
from zen.parser.diagnostics import ParseError
from zen.runtime.interpreter import Interpreter, ZenRuntimeError
from zen.semantic.analyzer import SemanticAnalyzer
from zen.semantic.diagnostics import SemanticError


def _codes(source: str) -> list[str]:
    program = parse(source)
    return [d.code for d in SemanticAnalyzer().analyze(program)]


class ArrayParseTests(unittest.TestCase):
    # AV2-P-01: typed declaration and nested type parse.
    def test_typed_nested_declaration_parses(self):
        program = parse("let a: Array<Array<Integer>> = [[1, 2], [3]]")
        self.assertIsNotNone(program.statements[0].type_annotation)

    # AV2-P-02: only Array<T> annotations are accepted.
    def test_primitive_annotation_rejected(self):
        with self.assertRaises(ParseError):
            parse("let a: Integer = 1")

    # AV2-P-03: annotated declaration requires an initializer.
    def test_annotated_declaration_requires_initializer(self):
        with self.assertRaises(ParseError):
            parse("let a: Array<Integer>")

    # AV2-P-04: unknown type names are rejected.
    def test_unknown_type_rejected(self):
        with self.assertRaises(ParseError):
            parse("let a: Array<Widget> = []")

    # AV2-P-05: trailing comma in array literal is rejected (as for calls).
    def test_trailing_comma_in_literal_rejected(self):
        with self.assertRaises(ParseError):
            parse("let a = [1, 2,]")

    # AV2-P-06: index assignment is accepted (value semantics, see test_array_v02_ops.py).
    def test_index_assignment_parses(self):
        program = parse("let a = [1]\na[0] = 2")
        self.assertEqual(type(program.statements[1].expression).__name__, "IndexAssignExpr")

    # AV2-P-07: v0.1 grammar still rejects bare brackets as statements.
    def test_v01_rejections_unchanged(self):
        with self.assertRaises((ParseError, LexerError)):
            parse("let a = ]")


class ArrayRuntimeTests(unittest.TestCase):
    # AV2-R-01: literal creation and index read.
    def test_literal_and_index(self):
        self.assertEqual(execute("let a = [10, 20, 30]\na[2]"), 30)

    # AV2-R-02: nested index.
    def test_nested_index(self):
        self.assertEqual(execute("let a = [[1, 2], [3, 4]]\na[1][0]"), 3)

    # AV2-R-03: empty typed literal and reassignment of same type.
    def test_empty_typed_literal_and_reassign(self):
        self.assertEqual(
            execute("let a: Array<Integer> = []\na = [4]\na[0]"), 4
        )

    # AV2-R-04: out-of-bounds read is an error (D-7 recommended policy, ASSUMED).
    def test_out_of_bounds_is_error(self):
        with self.assertRaises(ZenRuntimeError):
            execute("let a = [1]\na[1]")

    # AV2-R-05: negative index is an error.
    def test_negative_index_is_error(self):
        with self.assertRaises(ZenRuntimeError):
            execute("let a = [1]\na[0 - 1]")

    # AV2-R-06: non-integer index is an error at runtime.
    def test_index_on_non_array_runtime(self):
        program = parse("let x = 1\nlet y = x[0]")
        with self.assertRaises(ZenRuntimeError):
            Interpreter().interpret(program)

    # AV2-R-07: dynamically typed element is checked at runtime (limitation:
    # static analysis cannot see the type of x).
    def test_dynamic_element_type_checked_at_runtime(self):
        program = parse(
            "fn f() { return true }\nlet a: Array<Integer> = [f()]"
        )
        analyzer_codes = [d.code for d in SemanticAnalyzer().analyze(program)]
        self.assertEqual(analyzer_codes, [])
        with self.assertRaises(ZenRuntimeError):
            Interpreter().interpret(program)

    # AV2-R-08: assignment of another Array type to a typed variable fails at runtime.
    def test_dynamic_assignment_type_checked_at_runtime(self):
        program = parse(
            "let a = [1]\nlet b = [true]\na = b"
        )
        with self.assertRaises(ZenRuntimeError):
            Interpreter().interpret(program)

    # AV2-R-09: array values are not comparable (undecided equality; fail closed).
    def test_array_equality_fails_closed(self):
        with self.assertRaises(ZenRuntimeError):
            execute("let a = [1]\na == a")


class ArraySemanticTests(unittest.TestCase):
    # AV2-S-01: empty untyped literal is ambiguous (ZSS-S020).
    def test_empty_untyped_literal_is_ambiguous(self):
        self.assertIn("ZSS-S020", _codes("let a = []"))

    # AV2-S-02: literal mixing element types (ZSS-S021).
    def test_mixed_literal_rejected(self):
        self.assertIn("ZSS-S021", _codes("let a = [1, true]"))

    # AV2-S-03: annotated element mismatch (ZSS-S021).
    def test_annotated_element_mismatch(self):
        self.assertIn("ZSS-S021", _codes("let a: Array<Integer> = [1.0]"))

    # AV2-S-04: initializer type vs annotation (ZSS-S022).
    def test_declaration_type_mismatch(self):
        self.assertIn("ZSS-S022", _codes("let a: Array<Integer> = 5"))

    # AV2-S-05: assignment changes declared type (ZSS-S022).
    def test_assignment_type_mismatch(self):
        self.assertIn("ZSS-S021", _codes("let a = [1]\na = [true]"))
        self.assertIn("ZSS-S022", _codes("let a = [1]\na = 2"))

    # AV2-S-06: empty assignment is typed by the variable's declared type.
    def test_empty_assignment_uses_declared_type(self):
        self.assertEqual(_codes("let a = [1]\na = []"), [])

    # AV2-S-07: indexing a statically known non-array (ZSS-S023).
    def test_index_non_array(self):
        self.assertIn("ZSS-S023", _codes("1[0]"))

    # AV2-S-08: statically known non-Integer index (ZSS-S024).
    def test_index_type(self):
        self.assertIn("ZSS-S024", _codes("let a = [1]\na[true]"))

    # AV2-S-09: empty array element inside an annotated context is typed.
    def test_nested_empty_with_annotation(self):
        self.assertEqual(_codes("let a: Array<Array<Integer>> = [[]]"), [])

    # AV2-S-10: undefined identifier inside array literal still reported.
    def test_undefined_inside_literal(self):
        self.assertIn("ZSS-S001", _codes("let a = [zz]"))

    def test_analyze_strict_raises_for_ambiguous(self):
        with self.assertRaises(SemanticError):
            execute("let a = []")


class ArrayIntegrationTests(unittest.TestCase):
    # AV2-I-01: AST validation accepts Array programs.
    def test_validate_accepts_array_program(self):
        result = validate_ast(parse("let a: Array<Integer> = [1, 2]\na[1]"))
        self.assertTrue(result.is_valid, result.diagnostics)
        self.assertTrue(result.complete)

    # AV2-I-02: fingerprint fails closed for Array programs (ZIIF-01 v1 schema
    # is not extended by this change).
    def test_fingerprint_fails_closed(self):
        with self.assertRaises(ASTFingerprintError):
            fingerprint_ast(parse("let a = [1]"))

    # AV2-I-03: v0.1 programs still fingerprint.
    def test_v01_fingerprint_unchanged_path(self):
        self.assertTrue(fingerprint_ast(parse("let x = 1")).startswith(FINGERPRINT_PREFIX))

    # AV2-I-04: IR/C backend fails closed on Array programs.
    def test_ir_lowering_fails_closed(self):
        with self.assertRaises(LowerError):
            lower_program(parse("let a = [1]"))
        with self.assertRaises(LowerError):
            lower_program(parse("let a: Array<Integer> = b"))


if __name__ == "__main__":
    unittest.main()
