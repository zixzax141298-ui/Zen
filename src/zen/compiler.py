"""High-level compile pipeline for Zen (NC-0 / NC-1 / NC-2).

Pipeline: source → parse → AST validate → semantic analyze → IR lower
          → optimize (NC-2) → C emit → (NC-1) host C toolchain → standalone binary.

The produced binary does not embed or call the Python interpreter at runtime.
"""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from zen.ast.validation import validate_ast
from zen.codegen import CodegenError, generate_c
from zen.ir import LowerError, lower_program
from zen.ir.optimize import OptimizeStats, optimize_module
from zen.parser import ParseError, parse
from zen.semantic import SemanticAnalyzer, SemanticError


class CompileError(Exception):
    """Fail-closed compile failure with a stable message."""

    def __init__(self, message: str, *, phase: str) -> None:
        self.phase = phase
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class CompileResult:
    """Artifacts produced by a successful C emission."""

    c_source: str
    ir_function_count: int
    ir_body_stmt_count: int
    optimize_stats: OptimizeStats | None = None


@dataclass(frozen=True, slots=True)
class BinaryCompileResult:
    """Artifacts produced by a successful NC-1 binary build."""

    c_source: str
    binary_path: Path
    c_compiler: str
    ir_function_count: int
    ir_body_stmt_count: int


def find_c_compiler(preferred: str | None = None) -> str:
    """Locate a host C compiler suitable for NC-1 binary builds.

    Raises CompileError(phase="cc") when none is available.
    """
    candidates: list[str] = []
    if preferred:
        candidates.append(preferred)
    candidates.extend(["cc", "gcc", "clang"])
    for name in candidates:
        path = shutil.which(name)
        if path:
            return path
    raise CompileError(
        "no C compiler found (tried: " + ", ".join(candidates) + ")",
        phase="cc",
    )


def compile_source(source: str) -> CompileResult:
    """Compile Zen source to a self-contained C translation unit."""
    if not isinstance(source, str):
        raise TypeError("source must be a string")

    try:
        program = parse(source)
    except ParseError as exc:
        raise CompileError(str(exc), phase="parse") from exc

    result = validate_ast(program)
    if not result.is_valid:
        msgs = "; ".join(d.message for d in result.diagnostics)
        raise CompileError(f"Invalid AST: {msgs}", phase="ast")

    try:
        SemanticAnalyzer().analyze_strict(program)
    except SemanticError as exc:
        raise CompileError(str(exc), phase="semantic") from exc

    try:
        module = lower_program(program)
    except LowerError as exc:
        raise CompileError(str(exc), phase="ir") from exc

    module, opt_stats = optimize_module(module)

    try:
        c_source = generate_c(module)
    except CodegenError as exc:
        raise CompileError(str(exc), phase="codegen") from exc

    return CompileResult(
        c_source=c_source,
        ir_function_count=len(module.functions),
        ir_body_stmt_count=len(module.body),
        optimize_stats=opt_stats,
    )


def compile_file(path: Path | str) -> CompileResult:
    """Read a ``.zen`` file and compile it to C."""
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
    return compile_source(source)


def _write_c_and_invoke_cc(
    c_source: str,
    *,
    binary_path: Path,
    c_compiler: str,
    extra_cflags: Sequence[str] = (),
    timeout: float = 60.0,
) -> None:
    """Write C source next to the binary path and invoke the host compiler."""
    c_path = binary_path.with_suffix(".c")
    try:
        c_path.write_text(c_source, encoding="utf-8")
    except OSError as exc:
        raise CompileError(f"cannot write {c_path}: {exc}", phase="io") from exc

    cmd = [
        c_compiler,
        "-O2",
        "-std=gnu11",
        str(c_path),
        "-o",
        str(binary_path),
        "-lm",
        *list(extra_cflags),
    ]
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise CompileError("C compiler timed out", phase="cc") from exc
    except OSError as exc:
        raise CompileError(f"C compiler failed to start: {exc}", phase="cc") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "cc failed").strip()
        raise CompileError(f"C compile failed: {detail}", phase="cc")


def compile_source_to_binary(
    source: str,
    binary_path: Path | str,
    *,
    c_compiler: str | None = None,
    extra_cflags: Sequence[str] = (),
) -> BinaryCompileResult:
    """Compile Zen source to a standalone host binary (NC-1).

    The binary does not require the Python interpreter at runtime.
    """
    result = compile_source(source)
    cc = find_c_compiler(c_compiler)
    out = Path(binary_path)
    _write_c_and_invoke_cc(
        result.c_source,
        binary_path=out,
        c_compiler=cc,
        extra_cflags=extra_cflags,
    )
    return BinaryCompileResult(
        c_source=result.c_source,
        binary_path=out,
        c_compiler=cc,
        ir_function_count=result.ir_function_count,
        ir_body_stmt_count=result.ir_body_stmt_count,
    )


def compile_file_to_binary(
    path: Path | str,
    binary_path: Path | str | None = None,
    *,
    c_compiler: str | None = None,
    extra_cflags: Sequence[str] = (),
) -> BinaryCompileResult:
    """Compile a ``.zen`` file to a standalone host binary (NC-1)."""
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

    out = Path(binary_path) if binary_path is not None else p.with_suffix("")
    return compile_source_to_binary(
        source,
        out,
        c_compiler=c_compiler,
        extra_cflags=extra_cflags,
    )


def run_compiled_binary(
    binary_path: Path | str,
    *,
    timeout: float = 30.0,
) -> subprocess.CompletedProcess[str]:
    """Execute a binary produced by NC-1 and return the completed process."""
    path = Path(binary_path)
    try:
        return subprocess.run(
            [str(path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise CompileError("compiled binary timed out", phase="run") from exc
    except OSError as exc:
        raise CompileError(f"cannot execute {path}: {exc}", phase="run") from exc
