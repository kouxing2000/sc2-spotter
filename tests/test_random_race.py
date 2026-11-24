"""`--race random` and `--ai-build`: what reaches burnysc2's Bot / Computer, the placeholder copilot
until SC2 gives a race, the race taken at on_start, and autotest's thresholds for that race.
No SC2: burnysc2's run_game is replaced by a fake that records its players."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import config
from sc2.data import AIBuild, Difficulty, Race

from copilot import main as cli
from copilot import runner
from copilot.autotest import GameReport, Probe, race_limits, run_autotest
from copilot.bot import CopilotBot
from copilot.config import with_overrides
from copilot.macro.base import MacroBase
from copilot.races import assigned, get_race, random_build
from copilot.telemetry.log import MemoryTelemetry

RANDOM_CFG = config({"game": {"race": "random"}})


def fake_play(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    seen: list[Any] = []

    def fake_game(cfg: Any, **kw: Any) -> Any:
        seen.append(cfg)
        return SimpleNamespace(error=None)

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    return seen


# ---------------------------------------------------------------- the config and the CLI


def test_ai_build_is_checked_and_reaches_the_config(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert config().game.opponent.ai_build == "RandomBuild"  # config/default.yaml
    seen = fake_play(monkeypatch)
    assert cli.main(["play", "--ai-build", "Rush", "--vs", "protoss"]) == 0
    assert seen[-1].game.opponent.ai_build == "Rush"
    with pytest.raises(SystemExit) as exc:
        cli.main(["play", "--ai-build", "Cheese"])
    assert exc.value.code == cli.EXIT_CONFIG_ERROR
    assert "unknown ai_build 'Cheese'" in capsys.readouterr().err


def test_play_random_keeps_the_build_choice_for_later(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = fake_play(monkeypatch)
    assert cli.main(["play", "--race", "random"]) == 0
    assert seen[-1].game.race == "random" and seen[-1].coach.build is None  # the matchup's
    assert "race: random; build: the matchup's" in capsys.readouterr().out
    assert cli.main(["play", "--race", "random", "--build", "none"]) == 0
    assert seen[-1].coach.build == "none"


@pytest.mark.parametrize("build", ["3rax", "builds/terran/211.yaml"])
def test_play_random_refuses_one_races_build(
    build: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen = fake_play(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        cli.main(["play", "--race", "random", "--build", build])
    assert exc.value.code == cli.EXIT_CONFIG_ERROR and not seen
    assert "is one race's" in capsys.readouterr().err


def test_play_random_needs_every_race(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import copilot.races.zerg as zerg

    seen = fake_play(monkeypatch)
    monkeypatch.setattr(zerg, "PROFILE", None)  # SC2 could give zerg
    with pytest.raises(SystemExit) as exc:
        cli.main(["play", "--race", "random"])
    assert exc.value.code == cli.EXIT_CONFIG_ERROR and not seen
    assert "zerg is not supported yet" in capsys.readouterr().err


def test_play_random_checks_every_races_build_before_sc2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A race SC2 may give whose matchup build is broken stops the command (exit 2), not the
    game at on_start."""
    override = tmp_path / "broken.yaml"
    override.write_text("races:\n  zerg:\n    default_builds: { zerg: nope }\n", encoding="utf-8")
    seen = fake_play(monkeypatch)
    with pytest.raises(SystemExit) as exc:
        cli.main(["play", "--race", "random", "--config", str(override)])
    assert exc.value.code == cli.EXIT_CONFIG_ERROR and not seen
    assert "no zerg build 'nope'" in capsys.readouterr().err
    cli.main(["play", "--race", "terran", "--config", str(override)])  # not zerg: plays
    assert len(seen) == 1


def test_random_build_and_assigned() -> None:
    assert random_build(None) is None and random_build("none") == "none"
    with pytest.raises(ValueError, match="is one race's"):
        random_build("pool")
    defaults = RANDOM_CFG.default_builds()  # the matchup defaults, from the config
    zerg = assigned(RANDOM_CFG, "zerg")  # vs zerg (the default opponent): zerg's ZvZ build
    assert zerg.game.race == "zerg"
    zvz = defaults["zerg"]["zerg"]
    assert zerg.coach.build is not None and Path(zerg.coach.build).name == f"{zvz}.yaml"
    protoss = assigned(
        with_overrides(RANDOM_CFG, {"game": {"opponent": {"race": "terran"}}}), "protoss"
    )
    pvt = defaults["protoss"]["terran"]
    assert protoss.coach.build is not None and Path(protoss.coach.build).name == f"{pvt}.yaml"
    none = assigned(with_overrides(RANDOM_CFG, {"coach": {"build": "none"}}), "terran")
    assert none.game.race == "terran" and none.coach.build is None
    with pytest.raises(ValueError, match="not 'random'"):
        assigned(config(), "zerg")


# ---------------------------------------------------------------- the bot


def test_until_sc2_gives_a_race_the_copilot_plays_nothing() -> None:
    bot = CopilotBot(RANDOM_CFG)
    assert bot.requested_race == "random" and bot.copilot.race is None
    assert not [b for b in bot.copilot.behaviors.values() if isinstance(b, MacroBase)]
    assert sorted(bot._ready) == ["protoss", "terran", "zerg"]  # made before SC2 starts
    assert CopilotBot(config())._ready == {}  # a fixed race makes only its own
    bot.close()


@pytest.mark.parametrize("race", [Race.Terran, Race.Protoss, Race.Zerg])
def test_the_bot_takes_the_race_sc2_gave(race: Race, capsys: pytest.CaptureFixture[str]) -> None:
    telemetry = MemoryTelemetry()
    bot = CopilotBot(RANDOM_CFG, telemetry)
    name = race.name.lower()
    ready = bot._ready[name][1]
    bot.race = race  # burnysc2 sets it from game_info before on_start
    bot.take_assigned_race()
    assert bot.copilot is ready and bot._ready == {}  # picked, not made now
    assert bot.cfg.game.race == name and bot.copilot.cfg.game.race == name
    assert bot.copilot.race is get_race(name)
    assert {b.id for b in bot.copilot.behaviors.values() if isinstance(b, MacroBase)}
    assert bot._builder.non_army == bot.copilot.non_army  # this race's never-army units
    (event,) = telemetry.of("race_assigned")
    build = bot.copilot.coach.build_summary()
    assert build is not None and event == {
        "kind": "race_assigned",
        "requested": "random",
        "race": name,
        "build": build["key"],
    }
    assert f"SC2 gave you {name}; build: {build['key']}" in capsys.readouterr().out
    bot.close()


def test_the_bot_refuses_a_race_it_cannot_play() -> None:
    bot = CopilotBot(RANDOM_CFG)
    bot.race = Race.Random
    with pytest.raises(RuntimeError, match="SC2 gave the copilot race"):
        bot.take_assigned_race()


def test_on_start_takes_the_race_before_anything_else() -> None:
    class First(Exception):
        pass

    def first() -> None:
        raise First

    bot = CopilotBot(RANDOM_CFG)
    bot.take_assigned_race = first  # type: ignore[method-assign]
    with pytest.raises(First):  # before game_step, the coach's facts or the scenario's on_start
        asyncio.run(bot.on_start())
    fixed = CopilotBot(config())
    fixed.take_assigned_race = first  # type: ignore[method-assign]
    with pytest.raises(Exception) as other:  # a fixed race never calls it (no game here)
        asyncio.run(fixed.on_start())
    assert not isinstance(other.value, First)


# ---------------------------------------------------------------- what reaches burnysc2


def test_the_runner_hands_burnysc2_random_and_the_ai_build(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import sc2.main

    players: list[Any] = []

    def fake_run_game(map_settings: Any, game_players: list[Any], **_: Any) -> None:
        players.extend(game_players)  # no SC2: the game "ends" before it starts

    monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(sc2.main, "run_game", fake_run_game)
    monkeypatch.setattr("sc2.maps.get", lambda name: name)
    cfg = with_overrides(RANDOM_CFG, {"game": {"opponent": {"race": "protoss", "ai_build": "Air"}}})
    outcome = runner.run_copilot_game(cfg, realtime=False, print_summary=False)
    bot, computer = players
    assert bot.race == Race.Random and isinstance(bot.ai, CopilotBot)
    assert computer.race == Race.Protoss and computer.difficulty == Difficulty.Medium
    assert computer.ai_build == AIBuild.Air
    assert outcome.summary["race"] == "random"  # SC2 never gave one: the game did not start


# ---------------------------------------------------------------- autotest


def test_autotest_takes_the_given_races_thresholds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The probe switches to the given race's limits at on_start (protoss: 3 minutes and an
    auto_chrono lease); the game's time limit fits the longest race's game (5 minutes)."""
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    calls: list[dict[str, Any]] = []

    def fake_game(cfg: Any, **kw: Any) -> Any:
        calls.append(kw)
        bot = SimpleNamespace(
            requested_race="random",
            cfg=assigned(cfg, "protoss"),
            telemetry=SimpleNamespace(emit=lambda *a, **k: None),
        )
        asyncio.run(kw["scenario"].on_start(bot))
        kw["scenario"].workers_at = {2.0: 16}
        summary = {
            "race": "protoss",
            "race_requested": "random",
            "result": "Tie",
            "game_seconds": 180.0,
            "on_step_ms": {"p95": 2.0},
            "behaviors": {"auto_worker": {"acquires": 4}, "auto_supply": {"acquires": 1}},
        }
        return SimpleNamespace(summary=summary, run_dir=tmp_path / "runs" / "g")

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    (report,) = run_autotest(RANDOM_CFG, games=1, realtime=False)
    assert calls[0]["game_time_limit"] == 5 * 60 + 60
    probe = calls[0]["scenario"]
    assert probe.minutes == 3.0 and probe.limits == race_limits(assigned(RANDOM_CFG, "protoss"))
    assert report.failures == ["auto_chrono took 0 leases < 1"]  # protoss's own threshold
    assert report.values["skipped_minutes"] == [4.0]  # the shared 4-minute checkpoint
    assert " | random: protoss" in report.line()


def test_a_probe_for_a_fixed_race_keeps_its_limits() -> None:
    limits = race_limits(config({"game": {"race": "zerg"}}), minutes=2.0)
    probe = Probe(limits.minutes, (), minutes_override=2.0)
    probe.use_limits(limits)
    assert probe.minutes == 2.0 and probe.spawn == {"SPAWNINGPOOL": 1, "QUEEN": 1, "OVERLORD": 1}
    bot = SimpleNamespace(
        requested_race="zerg", telemetry=SimpleNamespace(emit=lambda *a, **k: None)
    )
    probe.spawn = {}  # nothing to create on this fake bot
    asyncio.run(probe.on_start(bot))  # type: ignore[arg-type]
    assert probe.limits is limits


def test_autotest_cli_passes_random_and_the_ai_build(monkeypatch: pytest.MonkeyPatch) -> None:
    from copilot import autotest

    seen: list[Any] = []

    def fake_autotest(cfg: Any, **_: Any) -> list[GameReport]:
        seen.append(cfg)
        return []

    monkeypatch.setattr(autotest, "run_autotest", fake_autotest)
    assert cli.main(["autotest", "--race", "random", "--vs", "zerg", "--ai-build", "Rush"]) == 0
    (cfg,) = seen
    assert cfg.game.race == "random" and cfg.game.opponent.ai_build == "Rush"
