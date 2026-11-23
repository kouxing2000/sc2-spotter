"""Shared test setup: no test touches the real machine-wide game lock (copilot/game_lock.py) in
the user's home; a game running in another worktree must not make tests fail, and tests must
not block it."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def private_game_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    import copilot.game_lock as game_lock

    path = tmp_path / "sc2-copilot-game.lock"
    monkeypatch.setattr(game_lock, "LOCK_PATH", path)
    return path
