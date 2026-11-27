"""zerg_group, zerg_larva, zerg_money and zerg_tell play through scenarios/trials.py's
run_scenario (refactor batch 2): the same game as before (Zerg against a VeryEasy Zerg, not
realtime, the same time limits, now seed 1), scenario.json with the fixed fields, the exit
code from the verdict and the game's error. Without SC2: the game is a fake that plays no step,
so every check fails."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from copilot.config import load_config
from copilot.runner import GameOutcome
from scenarios import trials, zerg_group, zerg_larva, zerg_money, zerg_tell

FIXED = {"scenario", "verdict", "value_rows", "game_error", "wall_s", "details"}


def fake_games(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error: str | None = None
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def game(cfg: Any, **kw: Any) -> GameOutcome:
        run_dir = tmp_path / f"{kw['run_prefix']}-{len(calls)}"
        run_dir.mkdir()
        calls.append({**kw, "cfg": cfg, "run_dir": run_dir})
        return GameOutcome(run_dir, None, error, 0, 0.0, 1.5)

    monkeypatch.setattr(trials, "run_copilot_game", game)
    return calls


@pytest.mark.parametrize(
    ("module", "name", "limit"),
    [
        (zerg_group, "zerg_group", 30),
        (zerg_larva, "zerg_larva", 200),
        (zerg_money, "zerg_money", 90),
        (zerg_tell, "zerg_tell", int(zerg_tell.END_S) + 30),
    ],
)
def test_the_game_and_the_fixed_fields(
    module: Any, name: str, limit: int, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = fake_games(monkeypatch, tmp_path)
    assert module.run(load_config()) == 1  # nothing played: FAIL
    (call,) = calls
    assert (call["realtime"], call["random_seed"], call["game_time_limit"]) == (False, 1, limit)
    assert call["run_prefix"] == f"scenario-{name}"
    played = call["cfg"]
    assert (played.game.race, played.game.opponent.race) == ("zerg", "zerg")
    assert played.game.opponent.difficulty == "VeryEasy"
    results = json.loads((call["run_dir"] / "scenario.json").read_text(encoding="utf-8"))
    assert set(results) >= FIXED
    assert (results["scenario"], results["verdict"], results["game_error"]) == (name, "FAIL", None)
    assert results["details"] == str(call["run_dir"] / "scenario.json")


def test_a_game_error_is_a_fail_and_exit_1(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls = fake_games(monkeypatch, tmp_path, error="boom")
    assert zerg_money.run(load_config()) == 1
    results = json.loads((calls[0]["run_dir"] / "scenario.json").read_text(encoding="utf-8"))
    assert (results["verdict"], results["game_error"]) == ("FAIL", "boom")


def test_zerg_larva_compare_plays_the_second_game_with_early_overlords_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = fake_games(monkeypatch, tmp_path)
    assert zerg_larva.run(load_config(), compare=True) == 1
    assert [c["run_prefix"] for c in calls] == ["scenario-zerg_larva", "scenario-zerg_larva-off"]
    early = [c["cfg"].races["zerg"].early_overlords.enabled for c in calls]
    assert early == [True, False]
    # a game error in the first: no second game
    errors = tmp_path / "errors"
    errors.mkdir()
    calls = fake_games(monkeypatch, errors, error="boom")
    assert zerg_larva.run(load_config(), compare=True) == 1 and len(calls) == 1
