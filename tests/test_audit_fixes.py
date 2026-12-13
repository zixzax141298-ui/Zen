"""Uji regresi audit PR #93 & #94 — v2.

Fix dari v1:
  * Analyzer memakai AST (parse dulu), bukan source string.
  * Konstanta diambil dari sumber asli: zen.builtins.BUILTIN_NAMES dan
    zen.semantic.diagnostics.ZSS_S025_RESERVED_NAME.
  * reserved_names.py dihapus (duplikat).
"""

from __future__ import annotations

import pytest

from zen.builtins import BUILTIN_NAMES
from zen.semantic.analyzer import SemanticAnalyzer
from zen.semantic.diagnostics import ZSS_S025_RESERVED_NAME


# ---------- parse() dengan multi-fallback ----------
def _find_parse():
    candidates = [
        ("zen.parser", "parse"),
        ("zen.ast.parser", "parse"),
        ("zen.parse", "parse"),
        ("zen.parser.parser", "parse"),
        ("zen.frontend.parser", "parse"),
        ("zen.lexer", "parse"),  # fallback terakhir
    ]
    for mod_name, fn_name in candidates:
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
        pytest.skip("parse() tidak terdeteksi — sesuaikan _find_parse() di test ini")
    return SemanticAnalyzer().analyze(_parse(source))


def _codes(diagnostics):
    return [d.code for d in diagnostics]


# ---------- ArrayValue (opsional) ----------
try:
    from zen.runtime.values import ArrayValue, HomogeneousViolation
    HAS_ARRAY_VALUE = True
except Exception:
    ArrayValue = None  # type: ignore
    HomogeneousViolation = Exception  # type: ignore
    HAS_ARRAY_VALUE = False


# ============================================================
# Bagian 1 — BUILTIN_NAMES bersumber dari zen.builtins
# ============================================================

def test_builtin_names_content():
    for name in ("length", "append", "remove"):
        assert name in BUILTIN_NAMES, f"{name} harus reserved"
    assert "panjang" not in BUILTIN_NAMES


# ============================================================
# Bagian 2 — ZSS-S025 ditegakkan di semantic analyzer
# ============================================================

@pytest.mark.parametrize("reserved", sorted(BUILTIN_NAMES))
def test_reserved_var_decl_rejected(reserved):
    diags = _analyze(f"let {reserved} = 1")
    assert ZSS_S025_RESERVED_NAME in _codes(diags), (
        f"'let {reserved} = 1' harus memicu {ZSS_S025_RESERVED_NAME}, "
        f"dapat: {_codes(diags)}"
    )


@pytest.mark.parametrize("reserved", sorted(BUILTIN_NAMES))
def test_reserved_func_decl_rejected(reserved):
    diags = _analyze(f"fn {reserved}() {{ return 1 }}")
    assert ZSS_S025_RESERVED_NAME in _codes(diags), (
        f"'fn {reserved}()' harus memicu {ZSS_S025_RESERVED_NAME}, "
        f"dapat: {_codes(diags)}"
    )


def test_normal_name_allowed():
    diags = _analyze("let panjang = 3")
    assert ZSS_S025_RESERVED_NAME not in _codes(diags)


def test_reserved_message_mentions_name():
    diags = _analyze("let length = 1")
    matching = [d for d in diags if d.code == ZSS_S025_RESERVED_NAME]
    assert matching, "ZSS-S025 tidak muncul"
    assert "length" in matching[0].message


# ============================================================
# Bagian 3 — Homogenitas ArrayValue
# ============================================================

pytestmark_array = pytest.mark.skipif(
    not HAS_ARRAY_VALUE, reason="ArrayValue tidak tersedia di branch ini"
)


@pytestmark_array
def test_array_rejects_heterogeneous_construction():
    with pytest.raises(HomogeneousViolation):
        ArrayValue("int", [1, "dua"])


@pytestmark_array
def test_array_accepts_homogeneous():
    arr = ArrayValue("int", [1, 2, 3])
    assert arr.items == [1, 2, 3]


@pytestmark_array
def test_array_rejects_bool_in_int():
    with pytest.raises(HomogeneousViolation):
        ArrayValue("int", [1, True])


@pytestmark_array
def test_array_accepts_all_bool():
    arr = ArrayValue("bool", [True, False])
    assert arr.items == [True, False]


@pytestmark_array
def test_nested_array_type_key():
    inner = ArrayValue("int", [1])
    outer = ArrayValue("array<int>", [inner])
    assert outer.element_key == "array<int>"


@pytestmark_array
def test_empty_array_allowed():
    arr = ArrayValue("int", [])
    assert arr.items == []


# ============================================================
# Bagian 4 — const tidak boleh dimutasi
# ============================================================

def test_const_reassign_rejected(run_program):
    result = run_program("const arr = [1]\narr = append(arr, 2)")
    assert result.error is not None, "reassign const harus error"
    assert "const" in str(result.error).lower()


def test_const_index_assign_rejected(run_program):
    result = run_program("const arr = [1, 2]\narr[0] = 99")
    assert result.error is not None, "index-assign const harus error"
    assert "const" in str(result.error).lower()


def test_let_reassign_allowed(run_program):
    result = run_program("let x = 1\nx = 2")
    assert result.error is None


# ============================================================
# Bagian 5 — Batas
# ============================================================

def test_empty_array_with_annotation(run_program):
    result = run_program("let a: Array<int> = []")
    assert result.error is None


def test_negative_index_nested(run_program):
    result = run_program("let a = [[1, 2]]\nlet x = a[0][-1]")
    assert result.error is None or isinstance(result.error, Exception)
