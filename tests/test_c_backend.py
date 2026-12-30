"""NC-0 C backend: IR lowering, C emit, and optional equivalence vs interpreter."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from zen.compiler import CompileError, compile_source
from zen.ir import lower_program
from zen.parser import parse
from zen.runtime import interpret
from zen.semantic import SemanticAnalyzer


def _pipeline(src: str):
    prog = parse(src)
    SemanticAnalyzer().analyze_strict(prog)
    return prog


def test_compile_arithmetic_emits_c():
    result = compile_source("1 + 2 * 3")
    assert "int main" in result.c_source
    assert result.ir_body_stmt_count >= 1


def test_compile_rejects_bad_syntax():
    with pytest.raises(CompileError) as exc:
        compile_source("fn (")
    assert exc.value.phase in {"parse", "semantic", "ast"}


def test_lower_function_and_call():
    prog = _pipeline("fn add(a, b) {\n  return a + b\n}\nadd(2, 3)")
    module = lower_program(prog)
    assert len(module.functions) == 1
    assert module.functions[0].name == "add"
    assert len(module.body) == 1


def test_compile_const_reassign_is_semantic_error():
    with pytest.raises(CompileError) as exc:
        compile_source("const x = 1\nx = 2")
    assert exc.value.phase == "semantic"


@pytest.mark.parametrize(
    "src,expected",
    [
        ("1 + 2 * 3", "7"),
        ("(1 + 2) * 3", "9"),
        ("let x = 10\nx", "10"),
        ("let x = 1\nx = 5\nx", "5"),
        ("fn add(a, b) {\n  return a + b\n}\nadd(2, 3)", "5"),
        (
            "let x = 0\nif (true) {\n  x = 1\n} else {\n  x = 2\n}\nx",
            "1",
        ),
        (
            "let i = 0\nlet sum = 0\nwhile (i < 5) {\n  sum = sum + i\n  i = i + 1\n}\nsum",
            "10",
        ),
        ("1 == 1", "True"),
        ("1 == 2", "False"),
        ("true == false", "False"),
        ('"a" == "a"', "True"),
        ("1 != 2", "True"),
        ("!false", "True"),
        ("-3 + 1", "-2"),
    ],
)
def test_interpreter_baseline(src, expected):
    prog = _pipeline(src)
    value = interpret(prog)
    rendered = value if isinstance(value, str) else repr(value)
    assert rendered == expected


cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


@pytest.mark.skipif(cc is None, reason="no system C compiler available")
@pytest.mark.parametrize(
    "src,expected",
    [
        ("1 + 2 * 3", "7"),
        ("(1 + 2) * 3", "9"),
        ("let x = 10\nx", "10"),
        ("let x = 1\nx = 5\nx", "5"),
        ("fn add(a, b) {\n  return a + b\n}\nadd(2, 3)", "5"),
        (
            "let x = 0\nif (true) {\n  x = 1\n} else {\n  x = 2\n}\nx",
            "1",
        ),
        (
            "let i = 0\nlet sum = 0\nwhile (i < 5) {\n  sum = sum + i\n  i = i + 1\n}\nsum",
            "10",
        ),
        ("1 == 1", "True"),
        ("1 == 2", "False"),
        ("!false", "True"),
        ("-3 + 1", "-2"),
    ],
)
def test_compiled_binary_matches_interpreter(src, expected):
    result = compile_source(src)
    with tempfile.TemporaryDirectory() as tmp:
        c_path = Path(tmp) / "prog.c"
        bin_path = Path(tmp) / "prog"
        c_path.write_text(result.c_source, encoding="utf-8")
        proc = subprocess.run(
            [cc, "-O2", "-std=gnu11", str(c_path), "-o", str(bin_path), "-lm"],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        run = subprocess.run(
            [str(bin_path)],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        assert run.returncode == 0, run.stderr
        assert run.stdout.strip() == expected
