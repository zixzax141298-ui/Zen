"""Regression: nested index writes evaluate and check left-to-right, like reads."""

from zen import parse
from zen.runtime.interpreter import Interpreter, ZenRuntimeError

PRE = (
    "let log = [0]\n"
    "fn g() { log[0] = log[0] + 1 \n return 0 }\n"
    "let a = [[1, 2], [3, 4]]\n"
)


def _run(tail: str) -> tuple[Interpreter, str | None]:
    interp = Interpreter()
    try:
        interp.interpret(parse(PRE + tail))
        return interp, None
    except ZenRuntimeError as exc:
        return interp, str(exc)


def test_write_outer_out_of_bounds_skips_inner_index_expression() -> None:
    interp, err = _run("a[5][g()] = 7")
    assert err is not None and "out of bounds" in err
    assert interp.globals.get("log").items[0] == 0


def test_read_outer_out_of_bounds_skips_inner_index_expression() -> None:
    interp, err = _run("let x = a[5][g()]")
    assert err is not None and "out of bounds" in err
    assert interp.globals.get("log").items[0] == 0


def test_write_valid_nested_still_works() -> None:
    interp, err = _run("a[1][g() + 1] = 9")
    assert err is None
    assert interp.globals.get("a").items[1].items[1] == 9
