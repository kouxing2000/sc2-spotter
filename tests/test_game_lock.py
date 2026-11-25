"""The machine-wide game lock (copilot/game_lock.py): one SC2 game at a time across worktrees.
conftest.py points LOCK_PATH at a temporary file for every test."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

import copilot.game_lock as gl


def test_take_hold_and_give_back(private_game_lock: Path) -> None:
    with gl.game_lock(label="session A") as record:
        held = gl.read_lock(private_game_lock)
        assert held is not None and held["owner"] == "session A"
        assert held["token"] == record["token"] and held["pid"] == os.getpid()
        assert "since" in held
    assert not private_game_lock.exists()


def test_a_held_lock_fails_at_once_with_who_holds_it(
    private_game_lock: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = gl.acquire(private_game_lock, label="session B: copilot autotest")

    def no_waiting(_: float) -> None:
        pytest.fail("acquiring a held lock waited")

    monkeypatch.setattr(gl.time, "sleep", no_waiting)  # structural, not a wall-clock bound
    with pytest.raises(gl.GameLockHeld, match="session B: copilot autotest"), gl.game_lock():
        pass
    monkeypatch.undo()
    assert gl.read_lock(private_game_lock)["token"] == other["token"]  # untouched


def test_a_stale_lock_is_taken_over(private_game_lock: Path) -> None:
    gl.acquire(private_game_lock, label="crashed session")
    old = time.time() - gl.STALE_S - 5
    os.utime(private_game_lock, (old, old))
    with gl.game_lock(label="me") as record:
        assert gl.read_lock(private_game_lock)["token"] == record["token"]


def test_only_our_own_lock_is_removed(private_game_lock: Path) -> None:
    mine = gl.acquire(private_game_lock, label="me")
    private_game_lock.unlink()  # declared stale and taken over meanwhile
    theirs = gl.acquire(private_game_lock, label="them")
    assert not gl.release(mine, private_game_lock)
    assert gl.read_lock(private_game_lock)["token"] == theirs["token"]


def test_nested_use_in_one_process_reuses_the_lock(private_game_lock: Path) -> None:
    """`scenario banelings --compare`: the command holds it, each game's lock reuses it."""
    with gl.game_lock(label="command") as outer:
        with gl.game_lock(label="one game") as inner:
            assert inner is outer
        assert private_game_lock.exists()  # still held for the next game
    assert not private_game_lock.exists()


def fresh_within(path: Path, seconds: float = 5.0) -> bool:
    """Poll (not a fixed sleep: the heartbeat thread may be slow to run on a busy machine)."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if time.time() - path.stat().st_mtime < 5:
            return True
        time.sleep(0.02)
    return False


def test_the_owner_keeps_it_fresh(private_game_lock: Path) -> None:
    with gl.game_lock(heartbeat_s=0.05):
        old = time.time() - 100
        os.utime(private_game_lock, (old, old))
        assert fresh_within(private_game_lock)  # a long game is not stale


def test_a_heartbeat_survives_a_bad_read(
    private_game_lock: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test audit (2026-11-25): read_lock gives {} on an OSError (an antivirus or an indexer
    had the file open); the heartbeat used to stop for good on it. It tries again next beat."""
    record = gl.acquire(private_game_lock, label="me")
    bad = {"n": 1}
    real = gl.read_lock

    def flaky(path: Path) -> dict[str, object] | None:
        if bad["n"]:
            bad["n"] -= 1
            return {}  # the bad read
        return real(path)

    monkeypatch.setattr(gl, "read_lock", flaky)
    assert gl.beat_once([private_game_lock], record["token"]) == [private_game_lock]  # {}
    assert bad["n"] == 0
    assert gl.beat_once([private_game_lock], record["token"]) == [private_game_lock]  # ours
    monkeypatch.setattr(gl.os, "utime", lambda *a: (_ for _ in ()).throw(OSError("busy")))
    assert gl.beat_once([private_game_lock], record["token"]) == [private_game_lock]
    monkeypatch.undo()
    theirs = dict(record, token="someone else")
    private_game_lock.write_text(json.dumps(theirs), encoding="utf-8")
    assert gl.beat_once([private_game_lock], record["token"]) == []  # taken over: stop
    private_game_lock.unlink()
    assert gl.beat_once([private_game_lock], record["token"]) == []  # removed: stop


def test_the_real_lock_lives_in_the_users_home(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()  # conftest's private path off, only to read the real one (not taken)
    assert Path.home() / ".sc2-copilot-game.lock" == gl.LOCK_PATH  # C:\Users\flash\...


def test_play_and_scenario_are_refused_while_another_game_runs(
    private_game_lock: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from copilot import main as cli
    from copilot import runner

    def never(*_: object, **__: object) -> object:
        raise AssertionError("SC2 must not start")

    monkeypatch.setattr(runner, "run_copilot_game", never)
    gl.acquire(private_game_lock, label="other worktree: copilot scenario macro")
    assert cli.main(["play"]) == gl.EXIT_BUSY
    assert "other worktree: copilot scenario macro" in capsys.readouterr().err
    assert cli.main(["scenario", "macro"]) == gl.EXIT_BUSY
