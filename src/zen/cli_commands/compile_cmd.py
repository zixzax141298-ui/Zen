"""CLI registration for `zen compile` (NC-0 C backend)."""

from __future__ import annotations

from zen.cli_core import Command, CommandRegistry

from .operations import CLIOperations


def register(registry: CommandRegistry, operations: CLIOperations) -> None:
    def compile_handler(context, args) -> int:
        return operations.compile_file(
            args.file,
            output_path=getattr(args, "output", None),
            output=context.stdout,
            error=context.stderr,
            invoke_cc=bool(getattr(args, "cc", False) or getattr(args, "run", False)),
            run_binary=bool(getattr(args, "run", False)),
        )

    registry.register(Command("compile", compile_handler))
