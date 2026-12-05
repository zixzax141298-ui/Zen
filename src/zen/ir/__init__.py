"""Zen intermediate representation (NC-0 / NC-2)."""

from zen.ir.lower import LowerError, lower_program
from zen.ir.optimize import OptimizeStats, optimize_module
from zen.ir.nodes import (
    IrAssign,
    IrBinary,
    IrBlock,
    IrCall,
    IrExpr,
    IrExprStmt,
    IrFunction,
    IrIf,
    IrLiteral,
    IrModule,
    IrName,
    IrReturn,
    IrStmt,
    IrUnary,
    IrVarDecl,
    IrWhile,
)

__all__ = [
    "IrAssign",
    "IrBinary",
    "IrBlock",
    "IrCall",
    "IrExpr",
    "IrExprStmt",
    "IrFunction",
    "IrIf",
    "IrLiteral",
    "IrModule",
    "IrName",
    "IrReturn",
    "IrStmt",
    "IrUnary",
    "IrVarDecl",
    "IrWhile",
    "LowerError",
    "OptimizeStats",
    "lower_program",
    "optimize_module",
]
