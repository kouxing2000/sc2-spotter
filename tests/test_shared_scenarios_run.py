"""The shared coach and macro scenarios in lean (afford, coach, coach_steps, group, hints, plan,
scout) play through scenarios/trials.py's run_scenario (docs/code-audit.md, 2026-11-27; moved
2026-11-30): the same game as before (not realtime, the same time limits and run folders, now
seed 1), scenario.json with the fixed fields, the exit code from the verdict and the game's
error, each scenario's own lines printed before the fixed fields. Without SC2: the game is a
fake that plays no step, so every check fails."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from copilot.config import load_config
from copilot.runner import GameOutcome
from scenarios import afford, coach, coach_steps, drain, gas_plan, group, hints, plan, scout, trials

FIXED = {"scenario", "verdict", "value_rows", "game_error", "wall_s", "details"}


def fake_games(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error: str | None = None
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def game(cfg: Any, **kw: Any) -> GameOutcome:
        run_dir = tmp_path / f"{kw['run_prefix']}-{len(calls)}"
        run_dir.mkdir()
        calls.append({**kw, "cfg": cfg, "run_dir": run_dir})
        return GameOutcome(run_dir, None, error, 0, 0.0, 1.5, summary={"ledger": {"refused": 0}})

    monkeypatch.setattr(trials, "run_copilot_game", game)
    return calls


CASES = [
    (afford, "afford", "scenario-afford-terran", int(afford.RACES["terran"].end_s + 15)),
    (coach, "coach", "scenario-coach", 90),
    (coach_steps, "coach_steps", "scenario-coach_steps", int(coach_steps.END_S + 30)),
    (group, "group", "scenario-group", 120),
    (hints, "hints", "scenario-hints-terran", int(hints.END_S + 15)),
    (plan, "plan", "scenario-plan", 60),
    (scout, "scout", "scenario-scout", 90),
]


@pytest.mark.parametrize(("module", "name", "prefix", "limit"), CASES)
def test_the_game_and_the_fixed_fields(
    module: Any,
    name: str,
    prefix: str,
    limit: int,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = fake_games(monkeypatch, tmp_path)
    assert module.run(load_config()) == 1  # nothing played: FAIL
    (call,) = calls
    assert (call["realtime"], call["random_seed"], call["game_time_limit"]) == (False, 1, limit)
    assert call["run_prefix"] == prefix
    assert call["cfg"].game.opponent.difficulty == "VeryEasy"
    results = json.loads((call["run_dir"] / "scenario.json").read_text(encoding="utf-8"))
    assert set(results) >= FIXED
    assert results["scenario"] == name and results["verdict"].startswith("FAIL")
    assert results["game_error"] is None
    assert results["details"] == str(call["run_dir"] / "scenario.json")
    out = capsys.readouterr().out
    assert f"[{name}] result" in out and f"  verdict: {results['verdict']}" in out


@pytest.mark.parametrize(
    ("module", "name", "race", "limit"),
    [
        (drain, "drain", "terran", drain.TIME_LIMIT_S),
        (gas_plan, "gas_plan", "zerg", int(gas_plan.END_S["zerg"]) + 20),
    ],
)
def test_the_per_race_games_take_the_summary_after_the_game(
    module: Any,
    name: str,
    race: str,
    limit: int,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """drain and gas_plan play a game per race (--race: one) and read the game's summary (the
    ledger) through run_scenario's `after`."""
    calls = fake_games(monkeypatch, tmp_path)
    assert module.run(load_config(), race=race) == 1
    (call,) = calls
    assert (call["random_seed"], call["game_time_limit"]) == (1, limit)
    assert call["run_prefix"] == f"scenario-{name}-{race}" and call["cfg"].game.race == race
    results = json.loads((call["run_dir"] / "scenario.json").read_text(encoding="utf-8"))
    assert set(results) >= FIXED and results["scenario"] == name
    assert results["ledger"] == {"refused": 0}  # GameOutcome's summary, as the fake gave it
    assert f"[{name}] {race}: FAIL" in capsys.readouterr().out


def test_group_plays_in_the_arena(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """As before run_scenario: arena(scenario) with arena()'s defaults."""
    calls = fake_games(monkeypatch, tmp_path)
    group.run(load_config())
    hooks = calls[0]["scenario"]
    assert type(hooks).__name__ == "Arena" and isinstance(hooks.inner, group.GroupScenario)
    assert calls[0]["cfg"].auto_group.enabled is True


def test_a_game_error_is_exit_1_and_never_a_pass(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = fake_games(monkeypatch, tmp_path, error="boom")
    assert plan.run(load_config()) == 1
    results = json.loads((calls[0]["run_dir"] / "scenario.json").read_text(encoding="utf-8"))
    assert results["game_error"] == "boom" and results["verdict"].startswith("FAIL")

    class Passing:
        """A rig that judges only what it saw (as these scenarios do): PASS despite the error."""

        finished = True

        async def on_start(self, bot: Any) -> None: ...

        async def on_step(self, bot: Any) -> None: ...

        def report(self, error: str | None) -> dict[str, Any]:
            return {"verdict": "PASS"}

    again = tmp_path / "again"
    again.mkdir()
    calls = fake_games(monkeypatch, again, error="boom")
    assert trials.run_scenario(load_config(), "x", Passing(), 30) == 1
    results = json.loads((calls[0]["run_dir"] / "scenario.json").read_text(encoding="utf-8"))
    assert results["verdict"] == "FAIL: the game ended with an error"
