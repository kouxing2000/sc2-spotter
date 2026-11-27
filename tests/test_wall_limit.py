"""No single test longer than 3 minutes (Steven, 2026-11-23; copilot/wall_limit.py): one
autotest game or one scenario command. No SC2: the clock and burnysc2's run_game are faked."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import config

from copilot import runner, wall_limit
from copilot.autotest import fit_minutes
from copilot.bot import CopilotBot

CFG = config()


class Clock:
    """time.monotonic for wall_limit, moved by hand."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    """Only wall_limit's clock: its `time` becomes a stand-in with this monotonic, so the rest
    of the process (asyncio's loop, the other modules) keeps the real one."""
    c = Clock()
    monkeypatch.setattr(wall_limit, "time", SimpleNamespace(monotonic=c))
    return c


def test_the_limit_holds_for_its_block_and_the_earlier_deadline_wins(clock: Clock) -> None:
    assert not wall_limit.over() and wall_limit.remaining_s() is None
    with wall_limit.wall_limit(180, "scenario gas"):
        assert wall_limit.remaining_s() == 180
        clock.now += 100
        with wall_limit.wall_limit(180, "an inner one"):  # later deadline: the outer one stays
            assert wall_limit.remaining_s() == 80
            assert "scenario gas" in wall_limit.over_text()
        clock.now += 81
        assert wall_limit.over()
        assert "180 s" in wall_limit.over_text() and "3 min" in wall_limit.over_text()
    assert not wall_limit.over()  # restored after the block
    with wall_limit.wall_limit(0, "no limit"):
        clock.now += 10_000
        assert not wall_limit.over()


class FakeClient:
    def __init__(self) -> None:
        self.left = 0
        self.in_game = True  # burnysc2's: False once the game is left
        # burnysc2's debug draws: the overlay drew last step
        self._debug_draw_last_frame = True
        self._debug_texts: list[Any] = ["text"]
        self._debug_lines: list[Any] = []
        self._debug_boxes: list[Any] = []
        self._debug_spheres: list[Any] = []

    async def leave(self) -> None:
        self.left += 1
        self.in_game = False


def bot_with_client(interactive: bool = False) -> tuple[CopilotBot, FakeClient]:
    bot = CopilotBot(CFG, interactive=interactive)
    client = FakeClient()
    bot.client = client  # type: ignore[assignment]
    bot.state = SimpleNamespace(game_loop=4000)  # type: ignore[assignment]
    return bot, client


def test_the_bot_leaves_the_game_once_the_limit_has_passed(clock: Clock) -> None:
    bot, client = bot_with_client()
    with wall_limit.wall_limit(180, "autotest game 1"):
        clock.now += 181
        asyncio.run(bot.on_step(1))
        asyncio.run(bot.on_step(2))  # left once; the remaining steps do nothing
    assert client.left == 1 and bot.wall_capped
    assert not client._debug_draw_last_frame and not client._debug_texts  # nothing to clear


def test_a_person_playing_has_no_limit(clock: Clock) -> None:
    """Past the limit, an interactive bot's step goes on as usual (here into its scenario hook,
    which stops the test), and it never leaves the game."""

    class Reached(Exception):
        pass

    class Hook:
        async def on_step(self, bot: CopilotBot) -> None:
            raise Reached

    bot, client = bot_with_client(interactive=True)
    bot.scenario = Hook()  # type: ignore[assignment]
    with wall_limit.wall_limit(180, "play"):
        clock.now += 10_000
        with pytest.raises(Reached):
            asyncio.run(bot.on_step(1))
    assert client.left == 0 and not bot.wall_capped


def fake_sc2(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, played: list[Any]) -> None:
    import sc2.main

    def fake_run_game(map_settings: Any, players: list[Any], **_: Any) -> None:
        played.append(players[0].ai)
        if getattr(fake_run_game, "cap", False):
            players[0].ai.wall_capped = True  # as if on_step had left at the limit

    monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(sc2.main, "run_game", fake_run_game)
    monkeypatch.setattr("sc2.maps.get", lambda name: name)
    fake_sc2.run_game = fake_run_game  # type: ignore[attr-defined]


def test_the_runner_reports_over_the_limit_and_starts_no_game_after_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, clock: Clock
) -> None:
    played: list[Any] = []
    fake_sc2(monkeypatch, tmp_path, played)
    with wall_limit.wall_limit(180, "scenario gas"):
        fake_sc2.run_game.cap = True  # type: ignore[attr-defined]
        outcome = runner.run_copilot_game(CFG, realtime=False, print_summary=False)
        assert outcome.error is not None and "wall-clock limit" in outcome.error
        assert outcome.summary["error"] == outcome.error
        clock.now += 181
        later = runner.run_copilot_game(CFG, realtime=False, print_summary=False)
    assert len(played) == 1  # the second game was never started
    assert later.error is not None and "scenario gas" in later.error and later.steps == 0
    assert (later.run_dir / "summary.json").is_file()
    fake_sc2.run_game.cap = False  # type: ignore[attr-defined]
    with wall_limit.wall_limit(180, "play"):
        clock.now += 10_000
        interactive = runner.run_copilot_game(
            CFG, realtime=False, print_summary=False, interactive=True
        )
    assert interactive.error is None and len(played) == 2  # a person's game: no limit


def test_realtime_autotest_minutes_are_cut_to_fit(capsys: pytest.CaptureFixture[str]) -> None:
    assert fit_minutes(CFG, None, realtime=False) is None  # 36 s a game: nothing to cut
    assert fit_minutes(CFG, None, realtime=True) == 3.3  # (240 - 40) / 60, whole tenths
    assert "playing 3.3 min" in capsys.readouterr().out
    assert fit_minutes(CFG, 2.0, realtime=True) == 2.0  # already fits
    protoss = config({"game": {"race": "protoss"}})  # its own 3.0 minutes: they fit now
    assert fit_minutes(protoss, None, realtime=True) is None
    assert fit_minutes(config({"limits": {"max_wall_s": 180}}), None, realtime=True) == 2.3
    unlimited = config({"limits": {"max_wall_s": 0}})
    assert fit_minutes(unlimited, None, realtime=True) is None


def test_a_scenario_command_runs_under_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    import sys
    import types

    import copilot.main as cli
    from scenarios import SCENARIOS

    seen: list[float | None] = []

    def fake_run(cfg: Any, **_: Any) -> int:
        seen.append(wall_limit.remaining_s())
        return 0

    module = types.ModuleType("fake_scenario_for_wall_limit")
    module.run = fake_run  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setitem(SCENARIOS, "gas", (module.__name__, "a fake"))
    monkeypatch.setattr(cli, "_with_game_lock", lambda command, args: command(args))
    assert cli.main(["scenario", "gas"]) == 0
    # <= 240 (the limit) within float rounding: Windows' monotonic clock ticks every ~15 ms, so
    # with no tick between the deadline and the read, (start + 240) - start is 240.0000000000x
    assert seen and seen[0] is not None and 239 < seen[0] <= 240 + 1e-6
    assert wall_limit.remaining_s() is None  # over when the command returns


def test_each_autotest_game_gets_its_own_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import copilot.autotest as autotest

    limits: list[float | None] = []

    def fake_game(cfg: Any, **kw: Any) -> Any:
        limits.append(wall_limit.remaining_s())
        run_dir = tmp_path / f"game{len(limits)}"
        run_dir.mkdir()
        summary = {"error": None, "result": "Defeat", "game_seconds": 300.0}
        return SimpleNamespace(summary=summary, run_dir=run_dir, error=None)

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path)
    autotest.run_autotest(CFG, games=2, realtime=False, folder=tmp_path / "autotest")
    assert len(limits) == 2 and all(x is not None and 239 < x <= 240 + 1e-6 for x in limits)


def test_a_scenario_that_leaves_ends_the_step(clock: Clock) -> None:
    """scenario zerg_macro, 2026-11-25: its hook left the game at its end and the copilot's
    half of the step went on (auto_creep's query: "A game has not been started yet"). The
    step stops once the scenario has left; a hook that stays goes on into the copilot's step
    (here the snapshot builder, which stops the test)."""

    class Built(Exception):
        pass

    class Leaves:
        async def on_step(self, bot: CopilotBot) -> None:
            await bot.client.leave()

    class Stays:
        async def on_step(self, bot: CopilotBot) -> None:
            return None

    def take(*_: Any) -> Any:
        raise Built

    for hook, goes_on in ((Leaves(), False), (Stays(), True)):
        bot, client = bot_with_client()
        bot.scenario = hook  # type: ignore[assignment]
        bot._builder = SimpleNamespace(take=take)  # type: ignore[assignment]
        with wall_limit.wall_limit(180, "scenario"):
            if goes_on:
                with pytest.raises(Built):
                    asyncio.run(bot.on_step(1))
            else:
                asyncio.run(bot.on_step(1))  # no Built: the copilot's step did not run
        assert client.left == (0 if goes_on else 1)
        # after leaving, burnysc2's _after_step must not ask the game to clear the overlay
        # (zerg_cocontrol: "Not in a game"); staying, the overlay is left as it is
        assert client._debug_draw_last_frame == goes_on
