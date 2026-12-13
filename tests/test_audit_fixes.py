"""Regression tests for PR #94 audit fixes (homogeneity, reserved names, const, edges)."""

import pytest

from zen import execute
from zen.parser import parse
from zen.runtime.interpreter import ArrayValue, HomogeneousViolation, ZenRuntimeError
from zen.semantic.analyzer import SemanticAnalyzer
from zen.semantic.diagnostics import SemanticError

BUILTINS = ["length", "append", "remove"]


def _codes(source):
    return [d.code for d in SemanticAnalyzer().analyze(parse(source))]


@pytest.mark.parametrize("name", BUILTINS)
def test_let_with_builtin_name_is_rejected(name):
    assert "ZSS-S025" in _codes(f"let {name} = 1")


@pytest.mark.parametrize("name", BUILTINS)
def test_fn_with_builtin_name_is_rejected(name):
    assert "ZSS-S025" in _codes(f"fn {name}() {{ return 1 }}")


def test_normal_name_is_accepted():
    assert execute("let panjang = 1\npanjang") == 1


def test_heterogeneous_construction_rejected():
    with pytest.raises(HomogeneousViolation):
        ArrayValue("Integer", [1, "dua"])


def test_homogeneous_construction_accepted():
    arr = ArrayValue("Integer", [1, 2, 3])
    assert arr.items == [1, 2, 3]


def test_bool_is_not_integer():
    with pytest.raises(HomogeneousViolation):
        ArrayValue("Integer", [True])


def test_homogeneity_violation_is_user_facing_runtime_error():
    assert issubclass(HomogeneousViolation, ZenRuntimeError)


def test_nested_array_type_key():
    inner = ArrayValue("Integer", [1])
    outer = ArrayValue("Array<Integer>", [inner])
    assert outer.key == "Array<Array<Integer>>"
    with pytest.raises(HomogeneousViolation):
        ArrayValue("Array<Integer>", [inner, 5])


def test_const_reassignment_rejected():
    with pytest.raises(SemanticError):
        execute("const a: Array<Integer> = [1]\na = [2]")


def test_const_index_write_rejected():
    with pytest.raises(SemanticError):
        execute("const a: Array<Integer> = [1]\na[0] = 9")


def test_empty_typed_array_is_valid():
    assert execute("let e: Array<Integer> = []\nlength(e)") == 0


def test_negative_index_on_nested_array_is_runtime_error():
    with pytest.raises(ZenRuntimeError):
        execute("let a: Array<Array<Integer>> = [[1]]\na[0][-1]")
