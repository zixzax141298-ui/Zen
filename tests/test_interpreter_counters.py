"""Regression: runtime counters exist from construction (PR #94 hardening)."""

from zen import parse
from zen.runtime.interpreter import Interpreter


def test_counters_initialized_in_constructor() -> None:
    interp = Interpreter()
    assert interp._runtime_steps == 0
    assert interp._call_depth == 0


def test_tick_works_before_interpret() -> None:
    interp = Interpreter()
    interp._tick(1)
    assert interp._runtime_steps == 1


def test_interpret_still_resets_counters() -> None:
    interp = Interpreter()
    interp._tick(1)
    interp._tick(1)
    interp._call_depth = 5
    interp.interpret(parse(""))
    assert interp._runtime_steps == 0
    assert interp._call_depth == 0
