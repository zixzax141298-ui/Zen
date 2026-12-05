"""Minimal intermediate representation for Zen NC-0.

IR is a compiler-facing structured form lowered from a validated AST.
It is intentionally simpler than the AST and does not carry source-identity
contracts. Spans are optional diagnostics only.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class IrNode:
    """Base IR node."""


@dataclass(frozen=True, slots=True)
class IrModule(IrNode):
    """A compilation unit: top-level functions plus the main body statements."""

    functions: tuple["IrFunction", ...]
    body: tuple["IrStmt", ...]


@dataclass(frozen=True, slots=True)
class IrFunction(IrNode):
    name: str
    parameters: tuple[str, ...]
    body: tuple["IrStmt", ...]


# ----- statements -----


@dataclass(frozen=True, slots=True)
class IrStmt(IrNode):
    pass


@dataclass(frozen=True, slots=True)
class IrVarDecl(IrStmt):
    name: str
    initializer: "IrExpr | None"
    is_const: bool


@dataclass(frozen=True, slots=True)
class IrExprStmt(IrStmt):
    expression: "IrExpr"


@dataclass(frozen=True, slots=True)
class IrBlock(IrStmt):
    statements: tuple[IrStmt, ...]


@dataclass(frozen=True, slots=True)
class IrIf(IrStmt):
    condition: "IrExpr"
    then_branch: IrBlock
    else_branch: IrBlock | None


@dataclass(frozen=True, slots=True)
class IrWhile(IrStmt):
    condition: "IrExpr"
    body: IrBlock


@dataclass(frozen=True, slots=True)
class IrReturn(IrStmt):
    value: "IrExpr | None"


# ----- expressions -----


@dataclass(frozen=True, slots=True)
class IrExpr(IrNode):
    pass


@dataclass(frozen=True, slots=True)
class IrLiteral(IrExpr):
    value: Any  # None | bool | int | float | str


@dataclass(frozen=True, slots=True)
class IrName(IrExpr):
    name: str


@dataclass(frozen=True, slots=True)
class IrUnary(IrExpr):
    operator: str
    operand: IrExpr


@dataclass(frozen=True, slots=True)
class IrBinary(IrExpr):
    left: IrExpr
    operator: str
    right: IrExpr


@dataclass(frozen=True, slots=True)
class IrAssign(IrExpr):
    name: str
    value: IrExpr


@dataclass(frozen=True, slots=True)
class IrCall(IrExpr):
    callee: str  # NC-0: only direct identifier calls
    arguments: tuple[IrExpr, ...]
