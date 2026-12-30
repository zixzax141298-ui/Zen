"""Deterministic fixtures using the official public Zen API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest

from zen import (
    LexerError,
    ParseError,
    SemanticError,
    execute,
)
from zen import RuntimeError as ZenRuntimeError


@dataclass
class RunResult:
    value: Any = None
    error: Exception | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


@pytest.fixture
def run_program():
    def _run(src: str) -> RunResult:
        try:
            return RunResult(value=execute(src))
        except (
            TypeError,
            LexerError,
            ParseError,
            ValueError,
            SemanticError,
            ZenRuntimeError,
        ) as exc:
            return RunResult(error=exc)

    return _run
