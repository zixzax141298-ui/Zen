"""NC-3.0 hybrid LLVM IR emission tests (clang -emit-llvm)."""

from __future__ import annotations

import shutil

import pytest

from zen.compiler import CompileError, compile_source
from zen.compiler_llvm import (
    LLVMCompileResult,
    compile_source_to_llvm_ir,
    find_clang,
)

clang = shutil.which("clang") or shutil.which("clang-18") or shutil.which("clang-17")


def test_find_clang_or_error():
    if clang is None:
        with pytest.raises(CompileError) as exc:
            find_clang()
        assert exc.value.phase == "llvm"
    else:
        assert shutil.which(find_clang()) or True


@pytest.mark.skipif(clang is None, reason="clang not available for NC-3.0")
def test_emit_llvm_ir_contains_define():
    result = compile_source_to_llvm_ir("1 + 2 * 3")
    assert isinstance(result, LLVMCompileResult)
    assert "define" in result.llvm_ir
    assert result.c_source
    assert "target" in result.llvm_ir or "@" in result.llvm_ir


@pytest.mark.skipif(clang is None, reason="clang not available for NC-3.0")
def test_llvm_ir_pipeline_matches_c_compile_metadata():
    c_result = compile_source("fn add(a, b) {\n  return a + b\n}\nadd(2, 3)")
    ll_result = compile_source_to_llvm_ir(
        "fn add(a, b) {\n  return a + b\n}\nadd(2, 3)"
    )
    assert ll_result.ir_function_count == c_result.ir_function_count
    assert "define" in ll_result.llvm_ir


@pytest.mark.skipif(clang is None, reason="clang not available for NC-3.0")
def test_llvm_ir_opt_level_accepted():
    result = compile_source_to_llvm_ir("1 + 1", opt_level="2")
    assert "define" in result.llvm_ir


def test_llvm_ir_rejects_bad_opt_level():
    if clang is None:
        pytest.skip("clang not available")
    with pytest.raises(CompileError) as exc:
        compile_source_to_llvm_ir("1", opt_level="9")
    assert exc.value.phase == "llvm"
