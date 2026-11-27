"""Small checks the test audit (docs/test-audit.md, 2026-11-25) found missing: same-second run
folders, auto_shield's done, the perf event, and an action error burnysc2 has no name for."""

from __future__ import annotations

from datetime import datetime, tzinfo
from pathlib import Path
from types import SimpleNamespace

import pytest
from fakes import Game, config, snapshot, unit

from copilot.lease.models import Command, IssuedCommand, Lease, OrderSnapshot
from copilot.races import get_race
from copilot.races.protoss import ProtossConfig
from copilot.races.protoss_shield import GUARDIAN, AutoShield
from copilot.snapshot import ObservedError, _error_view


class Frozen(datetime):
    """datetime with the clock stopped: every call lands in the same second."""

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> Frozen:
        return cls(2026, 11, 25, 9, 30, 0)


def test_run_folders_in_the_same_second_get_a_number(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from copilot import autotest, runner

    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(runner, "datetime", Frozen)
    monkeypatch.setattr(autotest, "datetime", Frozen)
    runs = [runner.new_run_dir("scenario-storm") for _ in range(3)]
    assert [p.name for p in runs] == [
        "scenario-storm-20261125-093000",
        "scenario-storm-20261125-093000-2",
        "scenario-storm-20261125-093000-3",
    ]
    assert runner.new_run_dir().name == "20261125-093000"  # play: no prefix
    folders = [autotest.new_folder() for _ in range(2)]
    assert [p.relative_to(tmp_path).as_posix() for p in folders] == [
        "autotest/20261125-093000",
        "autotest/20261125-093000-2",
    ]
    assert all(p.is_dir() for p in (*runs, *folders))


def test_auto_shield_is_done_the_step_after_its_cast() -> None:
    settings = config({"game": {"race": "protoss"}}).for_race().races["protoss"]
    assert isinstance(settings, ProtossConfig)
    shield = AutoShield(settings.auto_shield, get_race("protoss"))
    sentry = unit(10, "SENTRY", energy=75.0)
    lease = Lease(10, shield.id, 45, 100, 7, OrderSnapshot(None), "keep")
    now = snapshot([sentry], loop=100, step=10)
    shield._commands = {10: Command(GUARDIAN)}  # find_triggers chose it this step
    assert not shield.done(sentry, lease, now)  # nothing cast yet
    command = shield.step(sentry, lease, now)
    assert command is not None and command.ability_id == GUARDIAN
    lease.last_issued = IssuedCommand(10, command, now.loop, now.step)
    assert not shield.done(sentry, lease, now)  # the step it was sent
    assert shield.step(sentry, lease, now) is None  # one cast a lease
    assert shield.done(sentry, lease, snapshot([sentry], loop=102, step=11))


def test_a_perf_event_every_perf_every_steps() -> None:
    game = Game(config({"telemetry": {"perf_every_steps": 3}}))
    for loop, ms in enumerate((1.0, 3.0, 2.0, 5.0, 4.0), start=100):
        game.copilot.record_step_ms(ms, loop)
    (perf,) = game.telemetry.of("perf")
    assert perf["loop"] == 102
    assert perf["on_step_ms"] == {"n": 3, "p50": 2.0, "p95": 3.0, "max": 3.0}
    game.copilot.record_step_ms(6.0, 105)  # the next window of 3 is full
    assert [e["on_step_ms"]["max"] for e in game.telemetry.of("perf")] == [3.0, 6.0]


def test_an_action_error_burnysc2_has_no_name_for_keeps_its_number() -> None:
    from sc2.data import ActionResult

    assert 999 not in {r.value for r in ActionResult}
    known = SimpleNamespace(unit_tag=5, ability_id=16, result=ActionResult.NotEnoughEnergy.value)
    assert _error_view(known) == ObservedError(5, 16, "NotEnoughEnergy")
    newer = SimpleNamespace(unit_tag=5, ability_id=16, result=999)  # a newer game's
    assert _error_view(newer) == ObservedError(5, 16, "999")
