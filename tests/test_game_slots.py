"""Two game slots on the machine (copilot/game_lock.py; Steven, 2026-11-24: "同时跑两局"):
unattended tests share them, a person's game and a realtime autotest take all of them, and an
older copy of game_lock.py (slot 1 only) keeps working beside the new one. conftest.py points
LOCK_PATH (slot 1) at a temporary file; slot 2 is next to it."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import pytest

import copilot.game_lock as gl


def slots() -> tuple[Path, Path]:
    one, two = gl.slot_paths(2)
    return one, two


def old_record(path: Path, owner: str) -> None:
    """A lock file as an older game_lock.py writes it (no "exclusive" field, no pid_started),
    held by a running process (this one: a pid that is gone is stale at once)."""
    record = {"owner": owner, "pid": os.getpid(), "since": "2026-11-24 01:00:00", "token": "old"}
    path.write_text(json.dumps(record), encoding="utf-8")


def test_slot_one_is_the_old_file_and_slot_two_is_next_to_it(private_game_lock: Path) -> None:
    one, two = slots()
    assert one == private_game_lock and two.name == private_game_lock.name + ".2"
    assert gl.slot_paths(1) == [private_game_lock]


def test_two_tests_run_at_once_and_a_third_waits() -> None:
    one, two = slots()
    a, taken_a = gl.acquire_slots([one, two], exclusive=False, label="session A: autotest")
    b, taken_b = gl.acquire_slots([one, two], exclusive=False, label="session B: scenario")
    assert taken_a == [one] and taken_b == [two]  # slot 1 first
    with pytest.raises(gl.GameLockHeld, match=r"session A.*session B"):
        gl.acquire_slots([one, two], exclusive=False, label="session C")
    assert gl.release(a, one) and gl.release(b, two)


def test_a_person_s_game_takes_both_and_nothing_runs_next_to_it() -> None:
    one, two = slots()
    with gl.game_lock(exclusive=True, label="me: copilot play") as record:
        assert gl.read_lock(one)["token"] == record["token"]
        assert gl.read_lock(two)["token"] == record["token"]
        assert gl.read_lock(one)["exclusive"] is True
        with pytest.raises(gl.GameLockHeld, match="me: copilot play"):
            gl.acquire_slots([one, two], exclusive=False, label="a test")
    assert not one.exists() and not two.exists()


def test_an_exclusive_run_waits_for_a_test_and_leaves_nothing_behind() -> None:
    one, two = slots()
    test, _ = gl.acquire_slots([one, two], exclusive=False, label="a test")  # slot 1
    with pytest.raises(gl.GameLockHeld, match="a test"):
        gl.acquire_slots([one, two], exclusive=True, label="play")
    assert not two.exists()  # it took nothing
    gl.release(test, one)
    other, _ = gl.acquire_slots([two], exclusive=False, label="a test in slot 2")
    with pytest.raises(gl.GameLockHeld, match="slot 2"):
        gl.acquire_slots([one, two], exclusive=True, label="play")
    assert not one.exists()  # slot 1 given back when slot 2 was busy
    gl.release(other, two)


def test_older_code_in_slot_one_and_a_new_test_in_slot_two() -> None:
    """An older game_lock.py only knows slot 1: its test there leaves slot 2 to us; its play
    there (no exclusive field: guessed from the command) keeps us out."""
    one, two = slots()
    old_record(one, "stoic-chebyshev: copilot.exe scenario protoss_build")
    record, taken = gl.acquire_slots([one, two], exclusive=False, label="new test")
    assert taken == [two]
    gl.release(record, two)
    old_record(one, "kind-davinci: main.py play --race random")
    with pytest.raises(gl.GameLockHeld, match="play"):
        gl.acquire_slots([one, two], exclusive=False, label="new test")
    assert not two.exists()
    one.unlink()
    # and the other way round: a new test in slot 2 never blocks the older code's slot 1
    record, taken = gl.acquire_slots([two], exclusive=False, label="new test")
    assert gl.acquire(one, label="older code")["owner"] == "older code"


def test_a_stale_slot_is_taken_over() -> None:
    one, two = slots()
    old_record(one, "crashed: autotest")
    old = time.time() - gl.STALE_S - 60
    os.utime(one, (old, old))
    record, taken = gl.acquire_slots([one, two], exclusive=False, label="me")
    assert taken == [one] and gl.read_lock(one)["token"] == record["token"]
    gl.release(record, one)


def test_one_slot_is_the_old_behaviour() -> None:
    with gl.game_lock(exclusive=False, slots=1, label="first"), pytest.raises(gl.GameLockHeld):
        gl.acquire_slots(gl.slot_paths(1), exclusive=False, label="second")


def test_nested_game_lock_reuses_the_outer_one() -> None:
    one, two = slots()
    with gl.game_lock(exclusive=False, label="scenario gas") as outer:
        with gl.game_lock(exclusive=True) as inner:  # each game's own call
            assert inner is outer
        assert gl.read_lock(one)["token"] == outer["token"] and not two.exists()


@pytest.mark.parametrize(
    ("argv", "exclusive"),
    [
        (["play"], True),
        (["autotest"], True),  # realtime: it measures step time
        (["autotest", "--fast"], False),
        (["scenario", "gas"], False),
        (["scenario", "sandbox"], True),
        (["scenario", "banelings", "--drill"], True),
    ],
)
def test_which_commands_take_the_whole_machine(argv: list[str], exclusive: bool) -> None:
    from copilot.main import exclusive_run

    args = argparse.Namespace(
        command=argv[0],
        fast="--fast" in argv,
        name=argv[1] if argv[0] == "scenario" else None,
        drill="--drill" in argv,
    )
    assert exclusive_run(args) is exclusive


def test_the_runner_runs_a_person_s_or_realtime_game_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from contextlib import contextmanager

    from copilot import runner

    seen: list[tuple[bool, int | None]] = []

    @contextmanager
    def fake_lock(exclusive: bool = True, slots: int | None = None, **_: object):  # type: ignore[no-untyped-def]
        seen.append((exclusive, slots))
        yield {}

    monkeypatch.setattr(runner, "game_lock", fake_lock)
    monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
    monkeypatch.setattr(runner, "_run_locked", lambda *a, **k: None)
    from fakes import config

    cfg = config()
    runner.run_copilot_game(cfg, realtime=False)
    runner.run_copilot_game(cfg, realtime=True)
    runner.run_copilot_game(cfg, realtime=False, interactive=True)
    assert seen == [(False, 2), (True, 2), (True, 2)]
    assert cfg.limits.game_slots == 2
