"""Runtime tests — OQ-07 evaluation contract."""

from __future__ import annotations

import pytest

from zen.parser import parse
from zen.runtime import RuntimeError, interpret
from zen.semantic import SemanticAnalyzer, SemanticError


def _run(src: str):
    """Fail-closed-ish helper: analyze strict then interpret."""
    prog = parse(src)
    SemanticAnalyzer().analyze_strict(prog)
    return interpret(prog)


def test_literal_and_arithmetic():
    assert _run("1 + 2 * 3") == 7
    assert _run("(1 + 2) * 3") == 9


def test_variables():
    assert _run("let x = 10\nx") == 10


def test_assignment():
    assert _run("let x = 1\nx = 5\nx") == 5


def test_function_call():
    src = "fn add(a, b) {\n  return a + b\n}\nadd(2, 3)"
    assert _run(src) == 5


def test_function_value_can_be_aliased_and_called():
    src = (
        "fn original() { return 42 }\n"
        "let alias = original\n"
        "alias()"
    )
    assert _run(src) == 42


def test_function_value_can_be_passed_as_argument():
    src = (
        "fn answer() { return 7 }\n"
        "fn invoke(callback) { return callback() }\n"
        "invoke(answer)"
    )
    assert _run(src) == 7


def test_function_value_can_be_returned_and_chained():
    src = (
        "fn answer() { return 9 }\n"
        "fn make() { return answer }\n"
        "make()()"
    )
    assert _run(src) == 9


def test_dynamic_non_callable_is_rejected_by_runtime():
    with pytest.raises(RuntimeError, match="Can only call functions"):
        _run("let value = 1\nvalue()")


def test_function_alias_arity_is_checked_by_runtime():
    src = (
        "fn needs_one(value) { return value }\n"
        "let alias = needs_one\n"
        "alias()"
    )
    with pytest.raises(RuntimeError, match="Expected 1 arguments but got 0"):
        _run(src)


def test_if_else():
    src = "let x = 0\nif (true) {\n  x = 1\n} else {\n  x = 2\n}\nx"
    assert _run(src) == 1


def test_while():
    src = (
        "let i = 0\nlet sum = 0\n"
        "while (i < 5) {\n  sum = sum + i\n  i = i + 1\n}\nsum"
    )
    assert _run(src) == 10


def test_div_by_zero():
    with pytest.raises(RuntimeError, match="Division by zero"):
        _run("1 / 0")


def test_short_circuit_and():
    src = (
        "let called = false\n"
        "fn f() { called = true\n return true }\n"
        "false && f()\n"
        "called"
    )
    assert _run(src) is False


def test_short_circuit_or():
    src = (
        "let called = false\n"
        "fn f() { called = true\n return false }\n"
        "true || f()\n"
        "called"
    )
    assert _run(src) is False


def test_non_boolean_if_condition():
    with pytest.raises(RuntimeError, match="Boolean"):
        _run("if (1) { 0 }")


def test_bool_not_numeric():
    with pytest.raises(RuntimeError, match="number"):
        _run("true + 1")


def test_cross_type_equality():
    assert _run("1 == true") is False
    assert _run("1 != true") is True
    assert _run("1 == 1") is True


def test_const_assign_caught_by_semantic():
    """Const reassignment is a semantic error on the fail-closed path."""
    with pytest.raises(SemanticError, match="constant"):
        _run("const x = 1\nx = 2")


def test_const_assign_runtime_defense():
    """If semantic is bypassed, runtime still rejects const assign."""
    with pytest.raises(RuntimeError, match="constant"):
        interpret(parse("const x = 1\nx = 2"))


def test_string_addition_rejected():
    with pytest.raises(RuntimeError, match="numbers"):
        _run('"a" + "b"')


def test_return_signal_not_leaked():
    with pytest.raises(RuntimeError, match="return"):
        interpret(parse("return 1"))


def test_function_equality_rejected():
    src = "fn f() { return 1 }\nfn g() { return 2 }\nf == g"
    with pytest.raises(RuntimeError, match="primitive"):
        _run(src)


def test_primitive_equality_matrix():
    assert _run("1 == 1") is True
    assert _run("1 == 2") is False
    assert _run("true == false") is False
    assert _run('"a" == "a"') is True
    assert _run("1 != 2") is True


def test_runtime_step_limit_exact_boundary(monkeypatch):
    from zen.runtime import interpreter as interpreter_module

    monkeypatch.setattr(interpreter_module, "MAX_RUNTIME_STEPS", 2)
    assert interpret(parse("1")) == 1


def test_runtime_step_limit_exceeded(monkeypatch):
    from zen.runtime import interpreter as interpreter_module

    monkeypatch.setattr(interpreter_module, "MAX_RUNTIME_STEPS", 1)
    with pytest.raises(RuntimeError, match="Runtime step limit exceeded"):
        interpret(parse("1"))


def test_infinite_loop_stops_at_runtime_limit(monkeypatch):
    from zen.runtime import interpreter as interpreter_module

    monkeypatch.setattr(interpreter_module, "MAX_RUNTIME_STEPS", 40)
    source = "let i = 0\nwhile (true) { i = i + 1 }"
    with pytest.raises(RuntimeError, match="Runtime step limit exceeded"):
        interpret(parse(source))


def test_function_call_depth_limit(monkeypatch):
    from zen.runtime import interpreter as interpreter_module

    monkeypatch.setattr(interpreter_module, "MAX_CALL_DEPTH", 3)
    source = "fn recurse() { recurse() }\nrecurse()"
    with pytest.raises(RuntimeError, match="Maximum function call depth exceeded"):
        interpret(parse(source))
# CORE-01 regression coverage: interpreter lifecycle and failure semantics.

def test_interpreter_state_persists_across_interpret_calls():
    from zen.runtime.interpreter import Interpreter

    interpreter = Interpreter()
    interpreter.interpret(parse("let persistent_value = 41"))

    assert interpreter.interpret(parse("persistent_value + 1")) == 42


def test_direct_interpreter_failure_retains_prior_mutations():
    from zen.runtime.interpreter import Interpreter

    interpreter = Interpreter()
    interpreter.interpret(parse("let counter = 1"))

    with pytest.raises(RuntimeError, match="Division by zero"):
        interpreter.interpret(parse("counter = 2\n1 / 0"))

    assert interpreter.interpret(parse("counter")) == 2


def test_interpreter_restores_environment_after_block_failure():
    from zen.runtime.interpreter import Interpreter

    interpreter = Interpreter()

    with pytest.raises(RuntimeError, match="Division by zero"):
        interpreter.interpret(parse("if (true) {\n  1 / 0\n}"))

    assert interpreter.env is interpreter.globals


def test_interpreter_restores_call_depth_after_recursive_failure(monkeypatch):
    from zen.runtime import interpreter as interpreter_module
    from zen.runtime.interpreter import Interpreter

    monkeypatch.setattr(interpreter_module, "MAX_CALL_DEPTH", 2)

    interpreter = Interpreter()

    with pytest.raises(
        RuntimeError,
        match="Maximum function call depth exceeded",
    ):
        interpreter.interpret(
            parse("fn recurse() { recurse() }\nrecurse()")
        )

    assert interpreter._call_depth == 0
    assert interpreter.env is interpreter.globals


def test_interpreter_resets_runtime_counter_after_failed_invocation(
    monkeypatch,
):
    from zen.runtime import interpreter as interpreter_module
    from zen.runtime.interpreter import Interpreter

    monkeypatch.setattr(interpreter_module, "MAX_RUNTIME_STEPS", 2)

    interpreter = Interpreter()

    with pytest.raises(RuntimeError, match="Runtime step limit exceeded"):
        interpreter.interpret(parse("1 + 2"))

    monkeypatch.setattr(interpreter_module, "MAX_RUNTIME_STEPS", 100)

    assert interpreter.interpret(parse("42")) == 42
    assert interpreter._runtime_steps == 2

# CORE-03A: integer resource safety.

def test_integer_size_limit_allows_exact_boundary(monkeypatch):
    from zen.runtime import interpreter as interpreter_module

    monkeypatch.setattr(interpreter_module, "MAX_INTEGER_BITS", 8)
    assert _run("127 + 1") == 128


def test_integer_size_limit_rejects_oversized_literal(monkeypatch):
    from zen.runtime import interpreter as interpreter_module

    monkeypatch.setattr(interpreter_module, "MAX_INTEGER_BITS", 8)

    with pytest.raises(RuntimeError, match="Integer size limit exceeded"):
        _run("256")


def test_integer_size_limit_rejects_addition_growth(monkeypatch):
    from zen.runtime import interpreter as interpreter_module

    monkeypatch.setattr(interpreter_module, "MAX_INTEGER_BITS", 8)

    with pytest.raises(RuntimeError, match="Integer size limit exceeded"):
        _run("255 + 1")


def test_integer_size_limit_preflights_multiplication_growth(monkeypatch):
    from zen.runtime import interpreter as interpreter_module
    from zen.runtime.interpreter import Interpreter

    monkeypatch.setattr(interpreter_module, "MAX_INTEGER_BITS", 8)

    interpreter = Interpreter()
    interpreter.globals.define("large", 128)
    interpreter.globals.define("factor", 2)

    with pytest.raises(RuntimeError, match="Integer size limit exceeded"):
        interpreter.interpret(parse("large * factor"))


def test_integer_size_limit_checks_ambiguous_multiplication_result(monkeypatch):
    from zen.runtime import interpreter as interpreter_module

    monkeypatch.setattr(interpreter_module, "MAX_INTEGER_BITS", 8)

    # Operand bit lengths do not prove overflow before multiplication.
    # The resulting 465 requires 9 bits and must be rejected.
    with pytest.raises(RuntimeError, match="Integer size limit exceeded"):
        _run("15 * 31")


def test_integer_size_limit_allows_multiplication_at_boundary(monkeypatch):
    from zen.runtime import interpreter as interpreter_module

    monkeypatch.setattr(interpreter_module, "MAX_INTEGER_BITS", 8)
    assert _run("15 * 16") == 240


def test_integer_size_limit_checks_persistent_global_values(monkeypatch):
    from zen.runtime import interpreter as interpreter_module
    from zen.runtime.interpreter import Interpreter

    monkeypatch.setattr(interpreter_module, "MAX_INTEGER_BITS", 8)

    interpreter = Interpreter()
    interpreter.globals.define("oversized", 256)

    with pytest.raises(RuntimeError, match="Integer size limit exceeded"):
        interpreter.interpret(parse("oversized"))


def test_integer_size_failure_does_not_apply_assignment(monkeypatch):
    from zen.runtime import interpreter as interpreter_module
    from zen.runtime.interpreter import Interpreter

    monkeypatch.setattr(interpreter_module, "MAX_INTEGER_BITS", 8)

    interpreter = Interpreter()
    interpreter.interpret(parse("let value = 1"))

    with pytest.raises(RuntimeError, match="Integer size limit exceeded"):
        interpreter.interpret(parse("value = 256"))

    # CORE-01 direct failure semantics remain RETAIN.
    assert interpreter.interpret(parse("value")) == 1


def test_integer_size_limit_does_not_affect_float_arithmetic(monkeypatch):
    from zen.runtime import interpreter as interpreter_module

    monkeypatch.setattr(interpreter_module, "MAX_INTEGER_BITS", 8)
    assert _run("1.5 * 2.0") == 3.0


def test_exact_division_stays_finite():
    assert _run("4 / 2") == 2.0
    assert _run("10 * 1.0") == 10.0


def test_oversized_integer_division_does_not_leak_overflow():
    literal = "1" + ("0" * 400)
    with pytest.raises(RuntimeError, match="Float result must be finite") as caught:
        _run(f"{literal} / 1")
    assert type(caught.value).__name__ == "ZenRuntimeError"
    assert not isinstance(caught.value, OverflowError)


def test_oversized_integer_times_float_does_not_leak_overflow():
    literal = "1" + ("0" * 309)
    with pytest.raises(RuntimeError, match="Float result must be finite") as caught:
        _run(f"{literal} * 1.0")
    assert type(caught.value).__name__ == "ZenRuntimeError"


def test_float_growth_rejects_non_finite_result():
    source = (
        "let x = 1.0\n"
        "let i = 0\n"
        "while (i < 400) {\n"
        "  x = x * 10.0\n"
        "  i = i + 1\n"
        "}\n"
        "x"
    )
    with pytest.raises(RuntimeError, match="Float result must be finite"):
        _run(source)


def test_execute_rejects_non_finite_division():
    from zen import execute

    literal = "1" + ("0" * 400)
    with pytest.raises(RuntimeError, match="Float result must be finite") as caught:
        execute(f"{literal} / 1")
    assert type(caught.value).__name__ == "ZenRuntimeError"


# Function semantics regression coverage: closures and lexical scope.

def test_closure_captures_and_mutates_outer_variable():
    src = """
fn make_counter() {
    let count = 0
    fn increment() {
        count = count + 1
        return count
    }
    return increment
}

let counter = make_counter()
counter()
counter()
counter()
"""
    assert _run(src) == 3


def test_function_uses_lexical_scope_not_caller_scope():
    src = """
let value = 10

fn read_value() {
    return value
}

fn caller() {
    let value = 20
    return read_value()
}

caller()
"""
    assert _run(src) == 10


def test_nested_closure_captures_outer_variable():
    src = """
fn outer() {
    let captured = 30

    fn middle() {
        fn inner() {
            return captured
        }
        return inner
    }

    return middle()()
}

outer()
"""
    assert _run(src) == 30
