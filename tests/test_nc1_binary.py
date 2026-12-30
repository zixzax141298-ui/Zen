"""NC-1: self-contained binary packaging API and regression checks."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from zen.compiler import (
    BinaryCompileResult,
    CompileError,
    compile_file_to_binary,
    compile_source_to_binary,
    find_c_compiler,
    run_compiled_binary,
)

cc = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


def test_find_c_compiler_or_error():
    if cc is None:
        with pytest.raises(CompileError) as exc:
            find_c_compiler()
        assert exc.value.phase == "cc"
    else:
        found = find_c_compiler()
        assert Path(found).exists()


@pytest.mark.skipif(cc is None, reason="no system C compiler available")
def test_compile_source_to_binary_runs(tmp_path: Path):
    binary = tmp_path / "arith"
    result = compile_source_to_binary("1 + 2 * 3", binary)
    assert isinstance(result, BinaryCompileResult)
    assert result.binary_path == binary
    assert binary.exists()
    completed = run_compiled_binary(binary)
    assert completed.returncode == 0
    assert completed.stdout.strip() == "7"


@pytest.mark.skipif(cc is None, reason="no system C compiler available")
def test_compile_file_to_binary(tmp_path: Path):
    src = tmp_path / "prog.zen"
    src.write_text(
        "fn add(a, b) {\n  return a + b\n}\nadd(10, 32)\n",
        encoding="utf-8",
    )
    binary = tmp_path / "prog"
    result = compile_file_to_binary(src, binary)
    assert result.binary_path.exists()
    completed = run_compiled_binary(binary)
    assert completed.returncode == 0
    assert completed.stdout.strip() == "42"


@pytest.mark.skipif(cc is None, reason="no system C compiler available")
@pytest.mark.parametrize(
    "src,expected",
    [
        ("let x = 1\nx = x + 4\nx", "5"),
        (
            (
                "let i = 0\nlet sum = 0\n"
                "while (i < 5) {\n  sum = sum + i\n  i = i + 1\n}\nsum"
            ),
            "10",
        ),
        ("!false", "True"),
    ],
)
def test_binary_matches_expected(tmp_path: Path, src: str, expected: str):
    binary = tmp_path / "out"
    compile_source_to_binary(src, binary)
    completed = run_compiled_binary(binary)
    assert completed.returncode == 0
    assert completed.stdout.strip() == expected


def test_compile_file_to_binary_rejects_non_zen(tmp_path: Path):
    bad = tmp_path / "x.txt"
    bad.write_text("1", encoding="utf-8")
    with pytest.raises(CompileError) as exc:
        compile_file_to_binary(bad, tmp_path / "out")
    assert exc.value.phase == "io"
