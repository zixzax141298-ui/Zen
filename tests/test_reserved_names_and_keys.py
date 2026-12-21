"""Regression tests for the ZSS-S025 contract and fail-closed array type keys.

Covers the behavior introduced after the placeholder-corruption incident on
the array v0.2 branch: single English reserved-name diagnostic, reserved names
never bound as user functions, and malformed array keys rejected instead of
being silently sliced.
"""

from __future__ import annotations

import pytest

from zen.builtins import BUILTIN_NAMES
from zen.parser import parse
from zen.runtime.interpreter import ZenRuntimeError, _element_key_of
from zen.semantic.analyzer import SemanticAnalyzer, _element_key
from zen.semantic.diagnostics import ZSS_S025_RESERVED_NAME

MALFORMED_KEYS = ["", "Array", "Array<", "Array<>", "Int", "List<Int>", "Array<Int"]


def _diags(source: str):
    return SemanticAnalyzer().analyze(parse(source))


@pytest.mark.parametrize("name", sorted(BUILTIN_NAMES))
def test_reserved_message_is_english_and_names_symbol(name):
    found = [d for d in _diags(f"let {name} = 1") if d.code == ZSS_S025_RESERVED_NAME]
    assert len(found) == 1, "reserved name must be reported exactly once"
    assert name in found[0].message
    assert "reserved" in found[0].message.lower()
    assert "adalah" not in found[0].message


@pytest.mark.parametrize("name", sorted(BUILTIN_NAMES))
def test_reserved_function_name_reported_once_and_not_rebound(name):
    diags = _diags(f"fn {name}(x) {{ return x }}")
    codes = [d.code for d in diags]
    assert codes.count(ZSS_S025_RESERVED_NAME) == 1
    assert not any(d.code != ZSS_S025_RESERVED_NAME for d in diags), diags


@pytest.mark.parametrize("name", sorted(BUILTIN_NAMES))
def test_reserved_parameter_name_reported(name):
    codes = [d.code for d in _diags(f"fn f({name}) {{ return 1 }}")]
    assert codes.count(ZSS_S025_RESERVED_NAME) == 1


def test_reserved_function_body_still_analyzed():
    diags = _diags("fn length() { return undefined_name }")
    assert ZSS_S025_RESERVED_NAME in [d.code for d in diags]
    assert len(diags) >= 2, "body diagnostics must not be hidden by ZSS-S025"


def test_reserved_var_initializer_still_analyzed():
    diags = _diags("let length = undefined_name")
    assert ZSS_S025_RESERVED_NAME in [d.code for d in diags]
    assert len(diags) >= 2, "initializer diagnostics must not be hidden"


def test_normal_names_unaffected():
    assert _diags("let total = 1\nfn double(x) { return x * 2 }") == []


def test_element_key_wellformed():
    assert _element_key("Array<Int>") == "Int"
    assert _element_key("Array<Array<Int>>") == "Array<Int>"
    assert _element_key_of("Array<String>") == "String"
    assert _element_key_of("Array<Array<Int>>") == "Array<Int>"


@pytest.mark.parametrize("key", MALFORMED_KEYS)
def test_semantic_element_key_fails_closed(key):
    with pytest.raises(ValueError):
        _element_key(key)


@pytest.mark.parametrize("key", MALFORMED_KEYS)
def test_runtime_element_key_fails_closed(key):
    with pytest.raises(ZenRuntimeError):
        _element_key_of(key)
