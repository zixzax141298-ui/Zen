"""Emit C source from NC-0 IR."""

from __future__ import annotations

from zen.codegen.c_runtime import C_RUNTIME_SOURCE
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


class CodegenError(ValueError):
    """Raised when IR cannot be lowered to C under NC-0 rules."""


def _c_ident(name: str) -> str:
    out = []
    for ch in name:
        if ch.isalnum() or ch == "_":
            out.append(ch)
        else:
            out.append(f"_{ord(ch):x}_")
    return "".join(out) or "anon"


def _escape_c_string(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )


def _emit_function(fn: IrFunction) -> str:
    params = ", ".join(f"ZValue p_{i}" for i in range(len(fn.parameters)))
    if not params:
        params = "void"
    lines = [
        f"static ZValue fn_{_c_ident(fn.name)}({params}) {{",
        "  z_tick();",
        '  if (z_call_depth >= Z_MAX_DEPTH) z_panic("Maximum function call depth exceeded");',
        "  z_call_depth++;",
        "  ZEnv *parent = z_env;",
        "  z_env = z_push_env(parent);",
    ]
    for i, name in enumerate(fn.parameters):
        lines.append(
            f'  z_define(z_env, "{_escape_c_string(name)}", p_{i}, 0);'
        )
    lines.append("  ZValue __result = z_null();")
    for stmt in fn.body:
        lines.extend(_emit_stmt(stmt, indent=2, in_function=True))
    lines.append("  z_env = parent;")
    lines.append("  z_call_depth--;")
    lines.append("  return __result;")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _emit_main(module: IrModule) -> str:
    lines = [
        "int main(void) {",
        "  z_steps = 0;",
        "  z_call_depth = 0;",
        "  z_env = z_push_env(NULL);",
        "  if (setjmp(z_err_jmp) != 0) {",
        '    fprintf(stderr, "zen: %s\\n", z_err_msg);',
        "    return 1;",
        "  }",
        "  ZValue __result = z_null();",
        "  int __have_result = 0;",
    ]
    for i, fn in enumerate(module.functions):
        lines.append(
            f'  z_define(z_env, "{_escape_c_string(fn.name)}", z_fn({i}), 0);'
        )
    for stmt in module.body:
        lines.extend(_emit_stmt(stmt, indent=2, in_function=False))
    lines.append("  if (__have_result) z_print_value(__result);")
    lines.append("  return 0;")
    lines.append("}")
    return "\n".join(lines) + "\n"


def _emit_stmt(stmt: IrStmt, *, indent: int, in_function: bool) -> list:
    pad = " " * indent
    if isinstance(stmt, IrVarDecl):
        if stmt.initializer is None:
            init = "z_null()"
        else:
            init = _emit_expr(stmt.initializer)
        return [
            f"{pad}z_tick();",
            (f'{pad}z_define(z_env, "{_escape_c_string(stmt.name)}", {init}, '
             f"{1 if stmt.is_const else 0});"),
        ]
    if isinstance(stmt, IrExprStmt):
        lines = [
            f"{pad}z_tick();",
            f"{pad}__result = {_emit_expr(stmt.expression)};",
        ]
        if not in_function:
            lines.append(f"{pad}__have_result = 1;")
        return lines
    if isinstance(stmt, IrBlock):
        lines = [
            f"{pad}{{",
            f"{pad}  ZEnv *_blk_parent = z_env;",
            f"{pad}  z_env = z_push_env(_blk_parent);",
        ]
        for s in stmt.statements:
            lines.extend(_emit_stmt(s, indent=indent + 2, in_function=in_function))
        lines.append(f"{pad}  z_env = _blk_parent;")
        lines.append(f"{pad}}}")
        return lines
    if isinstance(stmt, IrIf):
        lines = [
            f"{pad}z_tick();",
            f"{pad}{{",
            f"{pad}  ZValue __cond = {_emit_expr(stmt.condition)};",
            f'{pad}  if (__cond.type != ZV_BOOL) z_panic("if condition must be a Boolean");',
            f"{pad}  if (__cond.as.b) {{",
            f"{pad}    ZEnv *_blk_parent = z_env;",
            f"{pad}    z_env = z_push_env(_blk_parent);",
        ]
        for s in stmt.then_branch.statements:
            lines.extend(_emit_stmt(s, indent=indent + 4, in_function=in_function))
        lines.append(f"{pad}    z_env = _blk_parent;")
        lines.append(f"{pad}  }}")
        if stmt.else_branch is not None:
            lines.append(f"{pad}  else {{")
            lines.append(f"{pad}    ZEnv *_blk_parent = z_env;")
            lines.append(f"{pad}    z_env = z_push_env(_blk_parent);")
            for s in stmt.else_branch.statements:
                lines.extend(
                    _emit_stmt(s, indent=indent + 4, in_function=in_function)
                )
            lines.append(f"{pad}    z_env = _blk_parent;")
            lines.append(f"{pad}  }}")
        lines.append(f"{pad}}}")
        return lines
    if isinstance(stmt, IrWhile):
        lines = [
            f"{pad}z_tick();",
            f"{pad}while (1) {{",
            f"{pad}  z_tick();",
            f"{pad}  ZValue __cond = {_emit_expr(stmt.condition)};",
            f'{pad}  if (__cond.type != ZV_BOOL) z_panic("while condition must be a Boolean");',
            f"{pad}  if (!__cond.as.b) break;",
            f"{pad}  ZEnv *_blk_parent = z_env;",
            f"{pad}  z_env = z_push_env(_blk_parent);",
        ]
        for s in stmt.body.statements:
            lines.extend(_emit_stmt(s, indent=indent + 2, in_function=in_function))
        lines.append(f"{pad}  z_env = _blk_parent;")
        lines.append(f"{pad}}}")
        return lines
    if isinstance(stmt, IrReturn):
        if not in_function:
            raise CodegenError("'return' used outside of a function")
        if stmt.value is None:
            val = "z_null()"
        else:
            val = _emit_expr(stmt.value)
        return [
            f"{pad}z_tick();",
            f"{pad}{{ ZValue __rv = {val}; z_env = parent; z_call_depth--; return __rv; }}",
        ]
    raise CodegenError(f"unsupported IR statement: {type(stmt).__name__}")


def _emit_expr(expr: IrExpr) -> str:
    if isinstance(expr, IrLiteral):
        v = expr.value
        if v is None:
            return "z_null()"
        if type(v) is bool:
            return f"z_bool({1 if v else 0})"
        if type(v) is int:
            if v < -(1 << 63) or v > (1 << 63) - 1:
                raise CodegenError(
                    "integer literal exceeds NC-0 C backend int64 range"
                )
            return f"z_int({v}LL)"
        if type(v) is float:
            return f"z_float({v!r})"
        if type(v) is str:
            return f'z_str("{_escape_c_string(v)}")'
        raise CodegenError(f"unsupported literal type: {type(v).__name__}")
    if isinstance(expr, IrName):
        return f'z_get(z_env, "{_escape_c_string(expr.name)}")'
    if isinstance(expr, IrUnary):
        return (
            f'z_unary("{_escape_c_string(expr.operator)}", '
            f"{_emit_expr(expr.operand)})"
        )
    if isinstance(expr, IrBinary):
        op = expr.operator
        if op == "&&":
            return (
                "({ ZValue __l = "
                + _emit_expr(expr.left)
                + "; "
                + "(__l.type != ZV_BOOL) ? (z_panic(\"Operands of '&&' must be Boolean\"), z_bool(0)) "
                + ": (!__l.as.b ? z_bool(0) : ({ ZValue __r = "
                + _emit_expr(expr.right)
                + "; "
                + "(__r.type != ZV_BOOL) ? (z_panic(\"Operands of '&&' must be Boolean\"), z_bool(0)) : __r; })); })"
            )
        if op == "||":
            return (
                "({ ZValue __l = "
                + _emit_expr(expr.left)
                + "; "
                + "(__l.type != ZV_BOOL) ? (z_panic(\"Operands of '||' must be Boolean\"), z_bool(0)) "
                + ": (__l.as.b ? z_bool(1) : ({ ZValue __r = "
                + _emit_expr(expr.right)
                + "; "
                + "(__r.type != ZV_BOOL) ? (z_panic(\"Operands of '||' must be Boolean\"), z_bool(0)) : __r; })); })"
            )
        return (
            f'z_binary("{_escape_c_string(op)}", '
            f"{_emit_expr(expr.left)}, {_emit_expr(expr.right)})"
        )
    if isinstance(expr, IrAssign):
        name = _escape_c_string(expr.name)
        return (
            "({ ZValue __v = "
            + _emit_expr(expr.value)
            + '; z_assign(z_env, "'
            + name
            + '", __v); __v; })'
        )
    if isinstance(expr, IrCall):
        return _emit_call(expr.callee, list(expr.arguments))
    raise CodegenError(f"unsupported IR expression: {type(expr).__name__}")


def _emit_call(name: str, args: list) -> str:
    arg_evals = []
    for i, a in enumerate(args):
        arg_evals.append(f"ZValue __a{i} = {_emit_expr(a)};")
    args_c = ", ".join(f"__a{i}" for i in range(len(args)))
    return (
        "({ "
        + " ".join(arg_evals)
        + f' ZValue __fn = z_get(z_env, "{_escape_c_string(name)}"); '
        + 'if (__fn.type != ZV_FN) z_panic("Can only call functions"); '
        + f"__zen_dispatch(__fn.as.fn_id, {len(args)}"
        + (f", {args_c}" if args_c else "")
        + "); })"
    )


def _emit_full(module: IrModule) -> str:
    parts = [
        "/* Generated by zen compile (NC-0 C backend). */\n",
        C_RUNTIME_SOURCE,
        "\n/* ---- generated program ---- */\n",
        "#include <stdarg.h>\n",
    ]
    for fn in module.functions:
        params = ", ".join(f"ZValue p_{i}" for i in range(len(fn.parameters)))
        if not params:
            params = "void"
        parts.append(f"static ZValue fn_{_c_ident(fn.name)}({params});\n")
    parts.append("\nstatic ZValue __zen_dispatch(int fn_id, int argc, ...);\n\n")
    for fn in module.functions:
        parts.append(_emit_function(fn))
        parts.append("\n")
    parts.append("static ZValue __zen_dispatch(int fn_id, int argc, ...) {\n")
    parts.append("  va_list ap;\n  va_start(ap, argc);\n")
    parts.append("  ZValue args[16];\n")
    parts.append('  if (argc > 16) { va_end(ap); z_panic("too many arguments"); }\n')
    parts.append("  for (int i = 0; i < argc; i++) args[i] = va_arg(ap, ZValue);\n")
    parts.append("  va_end(ap);\n")
    parts.append("  switch (fn_id) {\n")
    for i, fn in enumerate(module.functions):
        n = len(fn.parameters)
        parts.append(f"    case {i}:\n")
        parts.append(
            f'      if (argc != {n}) z_panic("Expected {n} arguments but got mismatched count");\n'
        )
        call_args = ", ".join(f"args[{j}]" for j in range(n))
        if n == 0:
            parts.append(f"      return fn_{_c_ident(fn.name)}();\n")
        else:
            parts.append(f"      return fn_{_c_ident(fn.name)}({call_args});\n")
    parts.append('    default: z_panic("Can only call functions"); return z_null();\n')
    parts.append("  }\n}\n\n")
    parts.append(_emit_main(module))
    return "".join(parts)


def generate_c(module: IrModule) -> str:
    """Return a self-contained C translation unit for *module*."""
    if not isinstance(module, IrModule):
        raise TypeError("generate_c expects an IrModule")
    return _emit_full(module)
