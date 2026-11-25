"""Shared test setup.

- No test touches the real machine-wide game lock (copilot/game_lock.py) in the user's home: a
  game running in another worktree must not make tests fail, and tests must not block it.
- No test starts SC2 (2026-11-23: a stale test in the Zerg worktree launched a real game from
  pytest, and with the lock redirected here it bypassed the machine-wide lock). burnysc2's
  `run_game` and `SC2Process` fail the test at once; `pytest.fail` is not an Exception, so the
  runner's `except Exception` cannot swallow it. Tests that need the runner use fakes; real
  games are `copilot scenario` / `copilot autotest`.
- `@pytest.mark.slow`: a test that starts a real process (about a second each). They run by
  default; `pytest -m "not slow"` leaves them out.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

NO_SC2 = "pytest must not launch SC2; use copilot autotest / copilot scenario, or fake the runner"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "slow: starts a real process; runs by default")


@pytest.fixture(autouse=True)
def private_game_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import copilot.game_lock as game_lock

    path = tmp_path / "sc2-copilot-game.lock"
    monkeypatch.setattr(game_lock, "LOCK_PATH", path)
    return path


@pytest.fixture(autouse=True)
def no_sc2(monkeypatch: pytest.MonkeyPatch) -> None:
    import sc2.main
    import sc2.sc2process

    def refuse(*_: Any, **__: Any) -> Any:
        pytest.fail(NO_SC2)

    monkeypatch.setattr(sc2.main, "run_game", refuse)
    monkeypatch.setattr(sc2.sc2process.SC2Process, "__init__", refuse)
