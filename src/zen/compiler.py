"""High-level compile pipeline for Zen NC-0.

Pipeline: source → parse → AST validate → semantic analyze → IR lower → C emit.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from zen.ast.validation import validate_ast
from zen.codegen import CodegenError, generate_c
from zen.ir import LowerError, lower_program
from zen.parser import ParseError, parse
from zen.semantic import SemanticAnalyzer, SemanticError


class CompileError(Exception):
    """Fail-closed compile failure with a stable message."""

    def __init__(self, message: str, *, phase: str) -> None:
        self.phase = phase
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class CompileResult:
    """Artifacts produced by a successful NC-0 compile."""

    c_source: str
    ir_function_count: int
    ir_body_stmt_count: int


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

    try:
        c_source = generate_c(module)
    except CodegenError as exc:
        raise CompileError(str(exc), phase="codegen") from exc

    return CompileResult(
        c_source=c_source,
        ir_function_count=len(module.functions),
        ir_body_stmt_count=len(module.body),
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
