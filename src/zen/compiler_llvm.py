"""NC-3.0 hybrid LLVM IR emission (clang -emit-llvm on C backend output).

Pipeline: Zen source → IR → optimize → C → clang -emit-llvm -S → LLVM IR text.
This is not hand-written LLVM codegen and not a production native compiler claim.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from zen.compiler import CompileError, compile_source


@dataclass(frozen=True, slots=True)
class LLVMCompileResult:
    """LLVM IR text produced via clang -emit-llvm from NC-0 C emission (NC-3.0)."""

    llvm_ir: str
    c_source: str
    clang_path: str
    ir_function_count: int
    ir_body_stmt_count: int


def find_clang(preferred: str | None = None) -> str:
    """Locate clang for NC-3.0 LLVM IR emission."""
    candidates: list[str] = []
    if preferred:
        candidates.append(preferred)
    candidates.extend(["clang", "clang-18", "clang-17", "clang-16"])
    for name in candidates:
        path = shutil.which(name)
        if path:
            return path
    raise CompileError(
        "clang not found (required for NC-3.0 LLVM IR emission)",
        phase="llvm",
    )


def compile_source_to_llvm_ir(
    source: str,
    *,
    clang_path: str | None = None,
    opt_level: str = "0",
    timeout: float = 60.0,
) -> LLVMCompileResult:
    """Emit LLVM IR text for Zen *source* (NC-3.0 hybrid path)."""
    if opt_level not in {"0", "1", "2", "3", "s", "z"}:
        raise CompileError(f"unsupported opt_level: {opt_level!r}", phase="llvm")

    result = compile_source(source)
    clang = find_clang(clang_path)

    with tempfile.TemporaryDirectory() as tmp:
        c_path = Path(tmp) / "prog.c"
        ll_path = Path(tmp) / "prog.ll"
        c_path.write_text(result.c_source, encoding="utf-8")
        cmd = [
            clang,
            f"-O{opt_level}",
            "-std=gnu11",
            "-emit-llvm",
            "-S",
            str(c_path),
            "-o",
            str(ll_path),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise CompileError("clang -emit-llvm timed out", phase="llvm") from exc
        except OSError as exc:
            raise CompileError(f"clang failed to start: {exc}", phase="llvm") from exc

        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "clang failed").strip()
            raise CompileError(f"clang -emit-llvm failed: {detail}", phase="llvm")

        try:
            llvm_ir = ll_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise CompileError(f"cannot read LLVM IR: {exc}", phase="llvm") from exc

    return LLVMCompileResult(
        llvm_ir=llvm_ir,
        c_source=result.c_source,
        clang_path=clang,
        ir_function_count=result.ir_function_count,
        ir_body_stmt_count=result.ir_body_stmt_count,
    )


def compile_file_to_llvm_ir(
    path: Path | str,
    *,
    clang_path: str | None = None,
    opt_level: str = "0",
) -> LLVMCompileResult:
    """Read a ``.zen`` file and emit LLVM IR (NC-3.0 hybrid path)."""
    p = Path(path)
    if p.suffix.lower() != ".zen":
        raise CompileError(
            "source files must use the .zen extension",
            phase="io",
        )
    try:
        source = p.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise CompileError(f"cannot read {p}: {exc}", phase="io") from exc
    return compile_source_to_llvm_ir(
        source, clang_path=clang_path, opt_level=opt_level
    )
