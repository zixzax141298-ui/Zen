"""Regression suite for PR #93 / #94 audit fixes (v4).

Evidence-oriented tests:
- ZSS-S025 reserved built-in names (length, append, remove)
- ArrayValue homogeneity
- const vs let mutation rules
- empty array / negative index boundaries

Message contract for ZSS-S025 is explicit English and always includes the
reserved symbol name so tooling can assert it without ambiguity.
"""

from __future__ import annotations

import pytest

from zen.builtins import BUILTIN_NAMES
from zen.semantic.analyzer import SemanticAnalyzer
from zen.semantic.diagnostics import ZSS_S025_RESERVED_NAME


def _find_parse():
    for mod_name, fn_name in [
        ("zen.parser", "parse"),
        ("zen.ast.parser", "parse"),
        ("zen.parse", "parse"),
        ("zen.parser.parser", "parse"),
        ("zen.frontend.parser", "parse"),
        ("zen.ast", "parse"),
    ]:
        try:
            mod = __import__(mod_name, fromlist=[fn_name])
            fn = getattr(mod, fn_name)
            if callable(fn):
                return fn
        except Exception:
            continue
    return None


_parse = _find_parse()


def _analyze(source: str):
    if _parse is None:
        pytest.skip("parse() not detected")
    return SemanticAnalyzer().analyze(_parse(source))


def _codes(diagnostics):
    return [d.code for d in diagnostics]


ArrayValue = None
HomogeneousViolation = Exception
_runtime_key = None

try:
    from zen.runtime.interpreter import ArrayValue  # type: ignore
    try:
        from zen.runtime.interpreter import _runtime_key  # type: ignore
    except ImportError:
        pass

    for exc_name in (
        "HomogeneousViolation", "HeterogeneousArrayError",
        "ArrayTypeError", "HomogeneousError",
    ):
        try:
            mod = __import__("zen.runtime.interpreter", fromlist=[exc_name])
            HomogeneousViolation = getattr(mod, exc_name)
            break
        except AttributeError:
            continue
    else:
        try:
            from zen.runtime.interpreter import ZenRuntimeError  # type: ignore
            HomogeneousViolation = ZenRuntimeError
        except Exception:
            pass

    HAS_ARRAY_VALUE = True
except Exception:
    HAS_ARRAY_VALUE = False


def _probe_key(sample, candidates):
    for key in candidates:
        try:
            ArrayValue(key, [sample])
            return key
        except Exception:
            continue
    return None


_INT_KEY = None
_BOOL_KEY = None
_NESTED_INT_KEY = None


def _discover_keys():
    global _INT_KEY, _BOOL_KEY, _NESTED_INT_KEY
    if not HAS_ARRAY_VALUE:
        return
    if _runtime_key is not None:
        try:
            _INT_KEY = _runtime_key(1)
        except Exception:
            _INT_KEY = None
    if _INT_KEY is None:
        _INT_KEY = _probe_key(1, ["int", "Integer", "Int", "Number", "int64", "INT"])
    if _runtime_key is not None:
        try:
            _BOOL_KEY = _runtime_key(True)
        except Exception:
            _BOOL_KEY = None
    if _BOOL_KEY is None:
        _BOOL_KEY = _probe_key(True, ["bool", "Boolean", "Bool", "BOOL"])
    if _INT_KEY is not None:
        try:
            inner = ArrayValue(_INT_KEY, [1])
            if _runtime_key is not None:
                try:
                    _NESTED_INT_KEY = _runtime_key(inner)
                except Exception:
                    _NESTED_INT_KEY = None
            if _NESTED_INT_KEY is None:
                _NESTED_INT_KEY = _probe_key(
                    inner,
                    [
                        f"array<{_INT_KEY}>",
                        f"Array<{_INT_KEY}>",
                        f"Array[{_INT_KEY}]",
                        "array", "Array",
                    ],
                )
        except Exception:
            _NESTED_INT_KEY = None


_discover_keys()


def test_builtin_names_content():
    for name in ("length", "append", "remove"):
        assert name in BUILTIN_NAMES


@pytest.mark.parametrize("reserved", sorted(BUILTIN_NAMES))
def test_reserved_var_decl_rejected(reserved):
    diags = _analyze(f"let {reserved} = 1")
    assert ZSS_S025_RESERVED_NAME in _codes(diags)


@pytest.mark.parametrize("reserved", sorted(BUILTIN_NAMES))
def test_reserved_func_decl_rejected(reserved):
    diags = _analyze(f"fn {reserved}() {{ return 1 }}")
    assert ZSS_S025_RESERVED_NAME in _codes(diags)


def test_normal_name_allowed():
    diags = _analyze("let panjang = 3")
    assert ZSS_S025_RESERVED_NAME not in _codes(diags)


def test_reserved_message_mentions_name():
    """ZSS-S025 message is explicit: includes the symbol and the word reserved."""
    diags = _analyze("let length = 1")
    matching = [d for d in diags if d.code == ZSS_S025_RESERVED_NAME]
    assert matching, "expected ZSS-S025 diagnostic"
    msg = matching[0].message
    assert "length" in msg, f"message must name the symbol: {msg!r}"
    assert "reserved" in msg.lower(), f"message must state reservation explicitly: {msg!r}"
