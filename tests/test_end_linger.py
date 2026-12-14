"""A game you play stays open game.end_linger_s after SC2's result, so the game's own end screen
stays up (Steven 2026-12-13, deviation 255; copilot/bot.py on_end): burnysc2 saves the replay,
leaves and quits SC2 right after on_end. No SC2: burnysc2's run_game is faked to end the game as
it does (SC2's result on the client, then on_end), and asyncio.sleep is recorded."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import config
from sc2.data import Result

from copilot import bot as bot_module
from copilot import runner
from copilot.bot import CopilotBot

WINDOWED = {"display_mode": "windowed"}  # never the machine's own SC2 settings


@pytest.fixture
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    out: list[float] = []

    async def sleep(seconds: float) -> None:
        out.append(seconds)

    monkeypatch.setattr(bot_module.asyncio, "sleep", sleep)
    return out


def end(bot: CopilotBot, results: dict[int, Result] | None, result: Result) -> None:
    """The end of a game as burnysc2 has it: SC2's result for each player on the client (none
    when burnysc2 ends the game on a step's error), then on_end."""
    bot.client = SimpleNamespace(_game_result=results)  # type: ignore[assignment]
    bot.state = SimpleNamespace(game_loop=4000)  # type: ignore[assignment]
    asyncio.run(bot.on_end(result))


def test_a_person_s_game_stays_open_after_the_result(slept: list[float]) -> None:
    bot = CopilotBot(config({"game": WINDOWED}), interactive=True)
    end(bot, {1: Result.Victory}, Result.Victory)
    assert slept == [5.0] and bot.result == Result.Victory


def test_no_wait_unattended_on_an_error_or_when_off(slept: list[float]) -> None:
    """Unattended (autotest, scenario, simtest, suite: not `interactive`), a game burnysc2
    ended on a step's error (it calls on_end with Defeat, SC2 gave no result), game.end_linger_s
    0, or a test left at the wall limit: leave at once."""
    capped = CopilotBot(config({"game": WINDOWED}), interactive=True)
    capped.wall_capped = True
    cases = {
        "unattended": (CopilotBot(config({"game": WINDOWED})), {1: Result.Victory}),
        "error": (CopilotBot(config({"game": WINDOWED}), interactive=True), None),
        "off": (
            CopilotBot(config({"game": {**WINDOWED, "end_linger_s": 0}}), interactive=True),
            {1: Result.Defeat},
        ),
        "wall limit": (capped, {1: Result.Victory}),
    }
    for name, (bot, results) in cases.items():
        end(bot, results, Result.Defeat)
        assert slept == [], name


def test_play_waits_and_the_tests_do_not(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, slept: list[float]
) -> None:
    """Through the runner, as `copilot play`, the sandbox and the drill start a game
    (interactive) and as the autotest, the scenarios, simtest and the suites do (not)."""
    import sc2.main

    def fake_run_game(map_settings: Any, players: list[Any], **_: Any) -> None:
        end(players[0].ai, {1: Result.Victory}, Result.Victory)

    monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(sc2.main, "run_game", fake_run_game)
    monkeypatch.setattr("sc2.maps.get", lambda name: name)
    cfg = config({"game": WINDOWED})
    played = runner.run_copilot_game(cfg, realtime=True, interactive=True, print_summary=False)
    assert played.result == "Victory" and slept == [5.0]
    unattended = runner.run_copilot_game(cfg, realtime=False, print_summary=False)
    assert unattended.result == "Victory" and slept == [5.0]
