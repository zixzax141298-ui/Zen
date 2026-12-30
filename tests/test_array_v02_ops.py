"""Array operations: index write, length, append, remove (value semantics).

Decisions applied (Owner answers): value semantics for index write and append;
built-in functions length/append/remove with no iteration syntax; negative
indexes remain runtime errors; memory budget deferred (not tested here).
"""

import unittest

from zen import execute
from zen.ast.fingerprint import ASTFingerprintError, fingerprint_ast
from zen.ast.validation import validate_ast
from zen.ir.lower import LowerError, lower_program
from zen.parser import parse
from zen.parser.diagnostics import ParseError
from zen.runtime.interpreter import Interpreter, ZenRuntimeError
from zen.semantic.analyzer import SemanticAnalyzer
from zen.semantic.diagnostics import SemanticError


def _codes(source):
    return [d.code for d in SemanticAnalyzer().analyze(parse(source))]


class IndexWriteTests(unittest.TestCase):
    def test_write_and_read_back(self):
        self.assertEqual(execute("let a = [1, 2]\na[0] = 9\na[0]"), 9)

    def test_nested_write(self):
        self.assertEqual(execute("let a = [[1], [2]]\na[1][0] = 7\na[1][0]"), 7)

    def test_value_semantics_alias_unchanged(self):
        self.assertEqual(execute("let a = [1, 2]\nlet b = a\nb[0] = 9\na[0]"), 1)

    def test_write_element_type_checked_statically(self):
        self.assertIn("ZSS-S022", _codes("let a = [1]\na[0] = true"))

    def test_write_element_type_checked_at_runtime(self):
        with self.assertRaisesRegex(ZenRuntimeError, "does not match"):
            execute("fn f() { return true }\nlet a = [1]\na[0] = f()")

    def test_write_out_of_bounds_is_error(self):
        with self.assertRaisesRegex(ZenRuntimeError, "out of bounds"):
            execute("let a = [1]\na[1] = 2")

    def test_write_negative_index_is_error(self):
        with self.assertRaisesRegex(ZenRuntimeError, "out of bounds"):
            execute("let a = [1]\na[0 - 1] = 2")

    def test_write_bool_index_rejected(self):
        with self.assertRaises(SemanticError):
            execute("let a = [1]\na[true] = 2")

    def test_write_to_const_rejected(self):
        self.assertIn("ZSS-S004", _codes("const a = [1]\na[0] = 2"))

    def test_write_to_undefined_root_rejected(self):
        self.assertIn("ZSS-S001", _codes("zz[0] = 2"))

    def test_write_to_non_identifier_root_rejected_by_parser(self):
        from zen.parser.diagnostics import ParseError

        with self.assertRaises(ParseError):
            parse("1[0] = 2")

    def test_write_to_non_array_variable(self):
        self.assertIn("ZSS-S022", _codes("let n = [1]\nn = 5"))
        with self.assertRaisesRegex(ZenRuntimeError, "non-array"):
            execute("fn f() { return 1 }\nlet x = f()\nx[0] = 2")

    def test_empty_typed_element_write(self):
        self.assertEqual(
            execute("let a: Array<Array<Integer>> = [[1]]\na[0] = []\nlength(a[0])"),
            0,
        )

    def test_failed_write_has_no_partial_effect(self):
        interp = Interpreter()
        interp.interpret(parse("let a = [1]"))
        with self.assertRaises(ZenRuntimeError):
            interp.interpret(parse("fn f() { return true }\na[0] = f()"))
        self.assertEqual(interp.globals.values["a"].items, (1,))

    def test_rollback_restores_array_after_write(self):
        interp = Interpreter()
        interp.interpret(parse("let a = [1, 2]"))
        interp._mutation_journal.begin()
        interp.interpret(parse("a[0] = 9"))
        interp._mutation_journal.rollback()
        self.assertEqual(interp.globals.values["a"].items, (1, 2))


class BuiltinTests(unittest.TestCase):
    def test_length(self):
        self.assertEqual(execute("let a = [4, 5, 6]\nlength(a)"), 3)
        self.assertEqual(execute("let a: Array<Integer> = []\nlength(a)"), 0)

    def test_append_returns_new_array(self):
        self.assertEqual(
            execute("let a = [1]\nlet b = append(a, 2)\nlength(a) + length(b)"), 3
        )

    def test_append_empty_literal_with_context(self):
        self.assertEqual(
            execute(
                "let a: Array<Array<Integer>> = []\nlet b = append(a, [])\nlength(b)"
            ),
            1,
        )

    def test_append_type_mismatch_static(self):
        self.assertIn("ZSS-S026", _codes("let a = [1]\nlet b = append(a, true)"))

    def test_append_type_mismatch_runtime(self):
        with self.assertRaisesRegex(ZenRuntimeError, "does not match"):
            execute("fn f() { return true }\nlet a = [1]\nlet b = append(a, f())")

    def test_remove_returns_new_array(self):
        self.assertEqual(execute("let a = [1, 2, 3]\nlet b = remove(a, 0)\nb[0]"), 2)
        self.assertEqual(
            execute("let a = [1, 2, 3]\nlet b = remove(a, 0)\nlength(a)"), 3
        )

    def test_remove_out_of_bounds(self):
        with self.assertRaisesRegex(ZenRuntimeError, "out of bounds"):
            execute("let a = [1]\nremove(a, 1)")

    def test_remove_bool_index_rejected(self):
        self.assertIn("ZSS-S024", _codes("let a = [1]\nremove(a, true)"))

    def test_length_of_non_array_static(self):
        self.assertIn("ZSS-S026", _codes("length(1)"))

    def test_builtin_arity(self):
        self.assertIn("ZSS-S006", _codes("let a = [1]\nlength(a, a)"))

    def test_builtin_names_reserved(self):
        self.assertIn("ZSS-S025", _codes("let length = 1"))
        self.assertIn("ZSS-S025", _codes("fn append() { return 1 }"))

    def test_builtin_not_assignable(self):
        self.assertIn("ZSS-S004", _codes("length = 1"))

    def test_builtin_as_value_rejected_by_lowering(self):
        with self.assertRaises(LowerError):
            lower_program(parse("let f = length"))


class OutOfScopeTests(unittest.TestCase):
    """Operations still blocked: no iteration syntax, no array equality."""

    def test_iteration_syntax_rejected(self):
        with self.assertRaises(ParseError):
            parse("for x in [1] { x }")

    def test_array_equality_fails_closed(self):
        with self.assertRaises(ZenRuntimeError):
            execute("let a = [1]\na == a")


class IntegrationTests(unittest.TestCase):
    def test_validation_accepts_index_write(self):
        result = validate_ast(parse("let a = [1]\na[0] = 2"))
        self.assertTrue(result.is_valid, result.diagnostics)

    def test_fingerprint_fails_closed_for_index_write(self):
        with self.assertRaises(ASTFingerprintError):
            fingerprint_ast(parse("let a = [1]\na[0] = 2"))

    def test_lowering_fails_closed_for_index_write(self):
        with self.assertRaises(LowerError):
            lower_program(parse("let a = [1]\na[0] = 2"))

    def test_lowering_fails_closed_for_builtin_call(self):
        with self.assertRaises(LowerError):
            lower_program(parse("let a = [1]\nlength(a)"))


if __name__ == "__main__":
    unittest.main()
