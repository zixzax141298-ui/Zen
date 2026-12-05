from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable


def _unsupported_compile(*_args, **_kwargs) -> int:
    """Placeholder when compile_file was not injected (should not run in production CLI)."""
    raise RuntimeError("compile_file operation was not configured")


@dataclass(frozen=True, slots=True)
class CLIOperations:
    """Application operations supplied by the CLI entrypoint."""

    run_file: Callable[..., int]
    dump_ast: Callable[..., int]
    dump_tokens: Callable[..., int]
    fingerprint_file: Callable[..., int]
    format_source: Callable[..., int]
    print_docs: Callable[..., int]
    run_repl: Callable[..., int]
    print_environment: Callable[..., int]
    print_version: Callable[..., int]
    print_doctor: Callable[..., int]
    generate_completion: Callable[..., int]
    install_completion: Callable[..., int]
    uninstall_completion: Callable[..., int]
    compile_file: Callable[..., int] = field(default=_unsupported_compile)
