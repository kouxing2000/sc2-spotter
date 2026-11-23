"""tests/conftest.py's guard: no test can start SC2, whichever way it gets there (2026-11-23: a
stale test launched a real game from pytest and, with the lock redirected, bypassed the
machine-wide lock). Each way fails the test loudly, even through the runner's except."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import NO_SC2
from fakes import config

FAILED = pytest.fail.Exception  # not an Exception: `except Exception` cannot swallow it


def no_preflight(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Get as far as starting SC2: the map check passes, run folders go to tmp."""
    from copilot import runner

    monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")


def test_the_runner_cannot_start_a_game(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from copilot.runner import run_copilot_game

    no_preflight(monkeypatch, tmp_path)
    with pytest.raises(FAILED, match="pytest must not launch SC2"):
        run_copilot_game(config(), realtime=False, print_summary=False)


def test_the_cli_cannot_start_a_game(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """What happened in the Zerg worktree: `autotest --race ...` reached the runner."""
    from copilot import main as cli

    no_preflight(monkeypatch, tmp_path)
    with pytest.raises(FAILED, match="pytest must not launch SC2"):
        cli.main(["autotest", "--fast", "--minutes", "1"])


def test_burnysc2_itself_cannot_start_sc2() -> None:
    """The spikes bind run_game at import; they still go through SC2Process."""
    import sc2.main
    from sc2.sc2process import SC2Process

    with pytest.raises(FAILED, match=NO_SC2):
        SC2Process()
    with pytest.raises(FAILED, match=NO_SC2):
        sc2.main.run_game(None, [])  # type: ignore[arg-type]
