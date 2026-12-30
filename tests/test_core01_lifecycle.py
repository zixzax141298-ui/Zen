"""CORE-01 verification: Interpreter lifecycle and failure semantics.

Owner decisions under test (AI_RULES.yaml, active_milestone CORE-01):
  * Interpreter lifecycle:               PERSISTENT
  * Direct Interpreter failure atomicity: RETAIN
  * REPL failed submission:               ROLLBACK

These tests only observe behavior. They do not change production code and they
complement the existing coverage in tests/test_runtime.py and tests/test_cli.py
(see docs/engineering/CORE-01_AUDIT.md for the full matrix).
"""

from __future__ import annotations

import pytest

from zen import parse
from zen.cli import _CLIDiagnosticError, _ReplSession
from zen.runtime.interpreter import Interpreter, ZenRuntimeError


def _run(interpreter: Interpreter, source: str):
    return interpreter.interpret(parse(source))


# ---------------------------------------------------------------- PERSISTENT


def test_persistent_function_defined_earlier_is_callable_later():
    interp = Interpreter()
    _run(interp, "fn double(n) { return n * 2 }")
    assert _run(interp, "double(21)") == 42


def test_persistent_state_survives_a_successful_second_call():
    interp = Interpreter()
    _run(interp, "let total = 1")
    _run(interp, "total = total + 1")
    assert _run(interp, "total") == 2


# -------------------------------------------------------------------- RETAIN


def test_retain_keeps_new_binding_created_before_failure():
    interp = Interpreter()
    with pytest.raises(ZenRuntimeError, match="Division by zero"):
        _run(interp, "let created_before_failure = 7\n1 / 0")
    assert _run(interp, "created_before_failure") == 7


def test_retain_keeps_new_function_defined_before_failure():
    interp = Interpreter()
    with pytest.raises(ZenRuntimeError, match="Division by zero"):
        _run(interp, "fn kept() { return 5 }\n1 / 0")
    assert _run(interp, "kept()") == 5


def test_retain_leaves_interpreter_usable_after_failure():
    interp = Interpreter()
    with pytest.raises(ZenRuntimeError):
        _run(interp, "fn boom() { return [1][9] }\nboom()")
    assert interp.env is interp.globals
    assert interp._call_depth == 0
    assert _run(interp, "1 + 1") == 2


# ------------------------------------------------- transaction API misuse


def test_nested_begin_transaction_is_rejected_and_state_is_recoverable():
    interp = Interpreter()
    interp.begin_transaction()
    with pytest.raises(ZenRuntimeError, match="already active"):
        interp.begin_transaction()
    interp.rollback_transaction()
    interp.begin_transaction()  # must be possible again
    interp.commit_transaction()


def test_commit_without_transaction_is_rejected():
    with pytest.raises(ZenRuntimeError, match="No mutation transaction"):
        Interpreter().commit_transaction()


def test_rollback_without_transaction_is_rejected():
    with pytest.raises(ZenRuntimeError, match="No mutation transaction"):
        Interpreter().rollback_transaction()


# ------------------------------------------------------------------ ROLLBACK


def test_repl_rolls_back_function_defined_in_failed_submission():
    repl = _ReplSession()
    with pytest.raises(ZenRuntimeError, match="Division by zero"):
        repl.execute_submission("fn temp() { return 1 }\n1 / 0")
    assert "temp" not in repl.interpreter.globals.values
    # the name is free again: redefining it must not be a duplicate
    repl.execute_submission("fn temp() { return 2 }")
    assert repl.execute_submission("temp()") == 2


def test_repl_failed_submission_does_not_advance_session():
    repl = _ReplSession()
    repl.execute_submission("let a = 1")
    source_before = repl.source
    count_before = repl.statement_count
    with pytest.raises(ZenRuntimeError):
        repl.execute_submission("a = 2\n[1][9]")
    assert repl.source == source_before
    assert repl.statement_count == count_before
    assert repl.execute_submission("a") == 1


def test_repl_semantic_error_leaves_state_intact_and_no_open_transaction():
    repl = _ReplSession()
    repl.execute_submission("let a = 1")
    with pytest.raises(
        _CLIDiagnosticError,
        match="Undefined identifier",
    ):
        repl.execute_submission("let b = undefined_name")
    assert repl.execute_submission("a") == 1
    # a later submission must be able to begin its own transaction
    assert repl.execute_submission("a + 1") == 2


def test_repl_rolls_back_global_mutated_through_function_before_failure():
    repl = _ReplSession()
    repl.execute_submission("let n = 0")
    repl.execute_submission("fn bump() { n = n + 1\n return n }")
    with pytest.raises(ZenRuntimeError):
        repl.execute_submission("bump()\nbump()\n[1][9]")
    assert repl.execute_submission("n") == 0
