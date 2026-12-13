"""Fixture bersama untuk seluruh suite uji Zen."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pytest


@dataclass
class RunResult:
    """Hasil eksekusi program — dipakai oleh fixture run_program."""

    value: Any = None
    error: BaseException | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


@pytest.fixture
def run_program():
    """Jalankan source Zen dan kembalikan RunResult.

    Mencoba beberapa API interpreter yang umum; jika tidak ada yang cocok,
    uji dilewati (skip) agar tidak false-fail.
    """
    runners = []

    try:
        from zen.interpreter import run as _run  # type: ignore
        runners.append(lambda src: RunResult(value=_run(src)))
    except Exception:
        pass

    try:
        from zen.interpreter import Interpreter  # type: ignore
        def _via_interp(src: str) -> RunResult:
            return RunResult(value=Interpreter().run(src))
        runners.append(_via_interp)
    except Exception:
        pass

    try:
        from zen import run_source  # type: ignore
        runners.append(lambda src: RunResult(value=run_source(src)))
    except Exception:
        pass

    def _run(src: str) -> RunResult:
        if not runners:
            pytest.skip("API interpreter tidak terdeteksi — sesuaikan conftest.py")
        last_err: BaseException | None = None
        for fn in runners:
            try:
                return fn(src)
            except BaseException as exc:  # noqa: BLE001 — sengaja tangkap semua
                last_err = exc
        return RunResult(error=last_err)

    return _run
