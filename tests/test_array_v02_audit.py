"""Adversarial audit tests for the Array v0.2 hardening pass.

Each test records an expected behavior derived from the Array contract
(docs/engineering/ZSS-06_ARRAY_GRAMMAR_V0_2.md). Tests were written before the
matching fix where a defect was reproduced.
"""

import unittest
from unittest import mock

from zen import execute
from zen.parser import parse
from zen.runtime import interpreter as interp_module
from zen.runtime.interpreter import Interpreter, ZenRuntimeError
from zen.semantic.diagnostics import SemanticError


def _run(source: str):
    return Interpreter().interpret(parse(source))


class IndexBoundsTests(unittest.TestCase):
    # AUD-B-01: first and last valid indexes succeed (boundary inclusive).
    def test_first_and_last_index_valid(self):
        self.assertEqual(execute("let a = [7, 8, 9]\na[0]"), 7)
        self.assertEqual(execute("let a = [7, 8, 9]\na[2]"), 9)

    # AUD-B-02: index == length is out of bounds.
    def test_index_equal_to_length_is_error(self):
        with self.assertRaisesRegex(ZenRuntimeError, "out of bounds"):
            execute("let a = [7, 8, 9]\na[3]")

    # AUD-B-03: negative index is rejected (ASSUMED policy, Owner confirmation pending).
    def test_negative_index_is_error(self):
        with self.assertRaisesRegex(ZenRuntimeError, "out of bounds"):
            execute("let a = [7]\na[0 - 1]")

    # AUD-B-04: indexing an empty array always fails.
    def test_empty_array_index_is_error(self):
        with self.assertRaisesRegex(ZenRuntimeError, "out of bounds"):
            execute("let a: Array<Integer> = []\na[0]")

    # AUD-B-05: out-of-bounds read does not mutate the array or the variable.
    def test_failed_index_read_has_no_side_effects(self):
        interp = Interpreter()
        interp.interpret(parse("let a = [1]\nlet n = 0"))
        with self.assertRaises(ZenRuntimeError):
            interp.interpret(parse("n = a[5]"))
        self.assertEqual(interp.globals.values["n"], 0)
        self.assertEqual(interp.globals.values["a"].items, (1,))


class DynamicIndexTypeTests(unittest.TestCase):
    # AUD-D-01: a dynamic Boolean index is rejected at runtime (bool is not Integer).
    def test_dynamic_bool_index_rejected(self):
        with self.assertRaisesRegex(ZenRuntimeError, "must be an Integer"):
            execute("fn f() { return true }\nlet a = [1]\na[f()]")

    # AUD-D-02: a dynamic Float index is rejected at runtime.
    def test_dynamic_float_index_rejected(self):
        with self.assertRaisesRegex(ZenRuntimeError, "must be an Integer"):
            execute("fn f() { return 0.0 }\nlet a = [1]\na[f()]")

    # AUD-D-03: a dynamic array used as index is rejected at runtime.
    def test_dynamic_array_index_rejected(self):
        with self.assertRaisesRegex(ZenRuntimeError, "must be an Integer"):
            execute("fn f() { return [0] }\nlet a = [1]\na[f()]")

    # AUD-D-04: a dynamic string index is rejected at runtime.
    def test_dynamic_string_index_rejected(self):
        with self.assertRaisesRegex(ZenRuntimeError, "must be an Integer"):
            execute('fn f() { return "0" }\nlet a = [1]\na[f()]')

    # AUD-D-05: indexing a dynamic null or Integer is rejected.
    def test_index_on_non_array_values_rejected(self):
        with self.assertRaisesRegex(ZenRuntimeError, "non-array"):
            execute("fn f() { return 1 }\nf()[0]")
        with self.assertRaisesRegex(ZenRuntimeError, "non-array"):
            execute("let x = null\nx[0]")

    # AUD-D-06: static Boolean index is rejected before runtime.
    def test_static_bool_index_rejected_statically(self):
        with self.assertRaises(SemanticError):
            execute("let a = [1]\na[true]")


class RollbackTests(unittest.TestCase):
    # AUD-M-01: rollback restores a typed Array variable and removes new bindings.
    def test_rollback_restores_typed_array(self):
        interp = Interpreter()
        interp.interpret(parse("let a: Array<Integer> = [1]\nlet n = 7"))
        interp._mutation_journal.begin()
        interp.interpret(parse("a = [2, 3]\nlet b = [true]\na = []\nn = 9"))
        interp._mutation_journal.rollback()
        self.assertEqual(interp.globals.values["a"].items, (1,))
        self.assertEqual(interp.globals.values["a"].element_key, "Integer")
        self.assertEqual(interp.globals.values["n"], 7)
        self.assertNotIn("b", interp.globals.values)

    # AUD-M-02: rollback after a runtime error restores the pre-transaction array.
    def test_rollback_after_runtime_error(self):
        interp = Interpreter()
        interp.interpret(parse("let a: Array<Integer> = [1]"))
        interp._mutation_journal.begin()
        with self.assertRaises(ZenRuntimeError):
            interp.interpret(parse("a = [4]\nlet q = a[9]"))
        interp._mutation_journal.rollback()
        self.assertEqual(interp.globals.values["a"].items, (1,))

    # AUD-M-03: a rejected typed assignment never mutates the variable (no partial write).
    def test_rejected_assignment_leaves_variable_unchanged(self):
        interp = Interpreter()
        interp.interpret(parse("let a = [1]"))
        with self.assertRaises(ZenRuntimeError):
            interp.interpret(parse("fn f() { return [true] }\na = f()"))
        self.assertEqual(interp.globals.values["a"].items, (1,))


class NewlineSeparationTests(unittest.TestCase):
    # AUD-N-01: a bracketed literal on the next line is not an index of the previous line.
    def test_new_line_array_literal_is_not_index(self):
        self.assertEqual(execute("let a = [1]\n[2]\na[0]"), 1)


class DiagnosticQualityTests(unittest.TestCase):
    # AUD-Q-01: null assigned to an Array variable reports a type mismatch, not an element message.
    def test_null_assignment_message(self):
        with self.assertRaisesRegex(
            ZenRuntimeError, "null does not match Array<Integer>"
        ):
            execute("fn f() { return null }\nlet a = [1]\na = f()")

    # AUD-Q-02: null in a typed declaration reports a type mismatch.
    def test_null_typed_declaration_message(self):
        with self.assertRaisesRegex(
            ZenRuntimeError, "null does not match Array<Integer>"
        ):
            execute("fn f() { return null }\nlet a: Array<Integer> = f()")

    # AUD-Q-03: null as an element still reports the element-type message.
    def test_null_element_message(self):
        with self.assertRaisesRegex(ZenRuntimeError, "must be Integer"):
            execute("fn f() { return null }\nlet a = [f()]")


class StepLimitTests(unittest.TestCase):
    # AUD-R-01: the step limit still stops an Array-building recursion.
    def test_array_recursion_stops_at_step_limit(self):
        with (
            mock.patch.object(interp_module, "MAX_RUNTIME_STEPS", 500),
            self.assertRaisesRegex(ZenRuntimeError, "step limit"),
        ):
            execute(
                "fn f(n) {\n"
                "if (n == 0) { return 1 }\n"
                "return [f(n - 1), f(n - 1)]\n"
                "}\n"
                "let r = f(12)\n"
                "r"
            )


if __name__ == "__main__":
    unittest.main()
