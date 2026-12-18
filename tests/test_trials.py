"""scenarios/trials.py, the rig of every on/off scenario (the code audit, 2026-11-26), without a
game: a stand-in bot steps it through the phases (setup, settle, run, gap), the switch, an early
end, a trial given up, the report, the value rows and the exit code; quiet() turns all but the
tested off. Together (test 8, 2026-11-27): several specs in one game, each with its own report,
the switches back between them, what a part made killed after it, the cheats once, a part that
raises, a game that ends early; check_together's reasons."""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import pytest
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.bot import CopilotBot
from scenarios.suite import EXIT_NOT_JUDGED
from scenarios.trials import (
    ArenaSetup,
    Part,
    Spec,
    Together,
    Trial,
    TrialRig,
    alternating,
    check_together,
    exit_code,
    failed,
    quiet,
)

STEP = 0.25  # game seconds a step


class Switches:
    def __init__(self, modes: dict[str, str]) -> None:
        self._modes = dict(modes)

    def has_mode(self, behavior_id: str) -> bool:
        return behavior_id in self._modes

    def set_mode(self, behavior_id: str, mode: str) -> None:
        self._modes[behavior_id] = mode

    def modes(self) -> list[tuple[str, str]]:
        return list(self._modes.items())


class Client:
    def __init__(self) -> None:
        self.killed: list[set[int]] = []
        self.left = False

    async def debug_control_enemy(self) -> None: ...

    async def debug_kill_unit(self, tags: Any) -> None:
        self.killed.append(set(tags))

    async def leave(self) -> None:
        self.left = True


def fake_bot(modes: dict[str, str] | None = None) -> Any:
    queued: list[tuple[str, bool]] = []
    copilot = SimpleNamespace(
        switches=Switches(modes or {"auto_x": "off", "auto_supply": "auto", "idle_worker": "auto"}),
        behaviors={"kite": object(), "auto_join": object()},
        queue_switch=lambda behavior, on: queued.append((behavior, on)),
        queued=queued,
        coach=SimpleNamespace(enabled=True),
        auto_group=SimpleNamespace(enabled=True),
        stats=SimpleNamespace(acquires={"auto_x": 0}),
    )
    return SimpleNamespace(
        time=0.0,
        scenario=object(),  # the synthetic human runs only in a scenario
        interactive=False,
        client=Client(),
        game_info=SimpleNamespace(map_center=Point2((32.0, 32.0))),
        in_pathing_grid=lambda p: True,
        copilot=copilot,
        telemetry=SimpleNamespace(emit=lambda *a, **k: None),
        all_own_units=[],
        all_enemy_units=[],
        all_units=SimpleNamespace(find_by_tag=lambda tag: None),
    )


def play(rig: TrialRig, bot: Any, steps: int = 200) -> list[str]:
    """Steps the rig until it finishes; the phase at each step."""

    async def go() -> list[str]:
        await rig.on_start(bot)
        phases = []
        for _ in range(steps):
            if rig.finished:
                break
            await rig.on_step(bot)
            phases.append(rig.phase)
            bot.time = round(bot.time + STEP, 2)
        return phases

    return asyncio.run(go())


@dataclass
class MyTrial(Trial):
    mode_in_settle: str = ""
    mode_in_run: str = ""
    run_from: float | None = None


class Recorder(Spec):
    """Each trial: setup, a settle of settle_s, a run of 1 s (or done() at 0.5 s for "short");
    "broken" is given up in its setup."""

    name = "recorder"
    behavior = "auto_x"
    trial_type = MyTrial
    settle_s = 0.5
    cleanup_s = 0.5
    duration_s = 1.0

    def __init__(self, plan: list[tuple[bool, str]], switch_at: str = "run") -> None:
        self.plan = plan
        self.switch_at = switch_at  # type: ignore[assignment]
        self.calls: list[tuple[str, int, float]] = []
        self.finished_at: float | None = None

    def _mode(self, bot: Any) -> str:
        return dict(bot.copilot.switches.modes())["auto_x"]

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        self.calls.append(("setup", trial.index, bot.time))
        if trial.kind == "broken":
            rig.abort(trial, "would not set up")

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, MyTrial)
        trial.run_from = bot.time
        self.calls.append(("start", trial.index, bot.time))

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, MyTrial)
        if t < 0:
            trial.mode_in_settle = self._mode(bot)
        else:
            trial.mode_in_run = self._mode(bot)

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return trial.kind == "short" and t >= 0.5

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        self.calls.append(("measure", trial.index, bot.time))
        return {"score": 10.0 if trial.on else 4.0}

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        self.calls.append(("cleanup", trial.index, bot.time))

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        self.finished_at = bot.time

    def verdict(self, rig: TrialRig) -> list[str]:
        return failed({"on_scores_more": (rig.side("score", True) or 0) > 5})

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [rig.row("score", "score", "higher"), rig.row("missing", "nothing", "higher")]


def test_no_refusals_fails_on_the_games_unexpected_refusals_while_it_ran() -> None:
    """Deviation 362: a restore the game refused (NotSupported) passed `copilot scenario`. With
    `no_refusals` a refusal while the spec ran fails it, but one config/refusals.yaml expects
    (blink_back's Cooldown) and one from before it began."""

    class Refused(Recorder):
        no_refusals = True

        def __init__(self, during: dict[str, int]) -> None:
            super().__init__([(True, "")])
            self.during = during

        async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
            bot.copilot.ledger.stats.refused_by_game.update(self.during)

    for during, verdict in (
        ({"air_focus/NotSupported": 1}, "FAIL: the game refused {'air_focus/NotSupported': 1}"),
        ({"blink_back/Cooldown": 2}, "PASS"),
    ):
        spec, bot = Refused(during), fake_bot()
        before = {"air_focus/NotSupported": 3}  # an earlier part's
        bot.copilot.ledger = SimpleNamespace(stats=SimpleNamespace(refused_by_game=Counter(before)))
        rig = TrialRig(spec)
        play(rig, bot)
        assert rig.refused == during
        report = rig.report(None)
        assert report["verdict"] == verdict and report["refused_by_game"] == during


def test_alternating_on_and_off_at_most_most() -> None:
    assert alternating(2, True, "fight") == [(True, "fight"), (False, "fight")] * 2
    assert alternating(5, True, most=3) == [(True, ""), (False, "")] * 3
    assert alternating(2, False) == [(True, ""), (True, "")]


def test_trials_run_setup_settle_run_gap_and_the_report() -> None:
    spec = Recorder([(True, ""), (False, "")])
    rig, bot = TrialRig(spec), fake_bot()
    play(rig, bot)
    assert rig.finished and bot.client.left
    first, second = rig.trials
    assert isinstance(first, MyTrial) and isinstance(second, MyTrial)
    # a gap (0.5 s) after begin, the settle (0.5 s), the run 1 s, a gap, the next setup
    assert spec.calls[:4] == [
        ("setup", 0, 0.5),
        ("start", 0, 1.0),
        ("measure", 0, 2.0),
        ("cleanup", 0, 2.0),
    ]
    assert spec.calls[4] == ("setup", 1, 2.5)
    # switch_at "run": off in every settle, the trial's at the run
    assert (first.mode_in_settle, first.mode_in_run) == ("off", "auto")
    assert (second.mode_in_settle, second.mode_in_run) == ("off", "off")
    assert first.measures == {"score": 10.0} and second.measures == {"score": 4.0}
    report = rig.report(None)
    assert report["verdict"] == "PASS"
    assert report["compare"] == {"all": {"score": {"on": 10.0, "off": 4.0}}}
    # a row needs both sides: "missing" has no measure
    assert report["value_rows"] == [{"what": "score", "on": 10.0, "off": 4.0, "better": "higher"}]
    assert [t["index"] for t in report["trials"]] == [0, 1]


def test_switch_at_setup_and_no_settle_run_from_the_setup_step() -> None:
    spec = Recorder([(True, "")], switch_at="setup")
    spec.settle_s = 0.0
    rig, bot = TrialRig(spec), fake_bot()
    play(rig, bot)
    (trial,) = rig.trials
    assert isinstance(trial, MyTrial)
    assert trial.run_from == trial.start == 0.5  # ready at once: the run from the setup's step
    assert trial.mode_in_run == "auto" and trial.mode_in_settle == ""  # no settle step


class OldLoop(Recorder):
    """The shared micro scenarios' own loops: the first trial in begin's step, the next one the
    step after cleanup_s passed, the end in the step it passed in; the switch never touched."""

    gap_style = "next"


def test_gap_style_next_as_the_old_loops_ran() -> None:
    spec = OldLoop([(True, ""), (False, "")])
    spec.switch_at = "never"
    rig, bot = TrialRig(spec), fake_bot()
    play(rig, bot)
    setups = [c for c in spec.calls if c[0] == "setup"]
    cleanups = [c for c in spec.calls if c[0] == "cleanup"]
    assert setups[0] == ("setup", 0, 0.0)  # begin's step
    # the run from 0.5 (settle 0.5) to 1.5 (1 s); the gap's 0.5 s passed at 2.0: setup at 2.25
    assert cleanups[0] == ("cleanup", 0, 1.5) and setups[1] == ("setup", 1, 2.25)
    # the last trial's gap passed: the end in that step
    assert spec.finished_at == cleanups[1][2] + 0.5
    # "never": the rig left auto_x's mode as it was in every trial and at the end
    first, second = rig.trials
    assert isinstance(first, MyTrial) and isinstance(second, MyTrial)
    assert {first.mode_in_run, second.mode_in_run} == {"off"}
    assert dict(bot.copilot.switches.modes())["auto_x"] == "off"


def test_an_empty_plan_ends_at_once() -> None:
    spec = OldLoop([])
    rig, bot = TrialRig(spec), fake_bot()
    phases = play(rig, bot)
    assert rig.finished and bot.client.left and len(phases) == 1
    assert "did not finish" not in rig.report(None)["verdict"]


def test_an_early_end_and_a_trial_given_up() -> None:
    spec = Recorder([(True, "broken"), (True, "short"), (False, "")])
    rig, bot = TrialRig(spec), fake_bot()
    play(rig, bot)
    broken, short, off = rig.trials
    assert broken.aborted and broken.notes == ["would not set up"] and not broken.measures
    assert ("cleanup", 0, broken.start) in spec.calls  # given up: cleaned up at once
    assert ("measure", 1, short.start + 0.5 + 0.5) in spec.calls  # settle 0.5, done at 0.5
    assert rig.of(True) == [short] and rig.of(False) == [off]
    assert rig.report(None)["verdict"] == "PASS"


def test_the_verdict_names_what_failed() -> None:
    spec = Recorder([(False, "")])
    rig, bot = TrialRig(spec), fake_bot()
    play(rig, bot)
    assert rig.report(None)["verdict"] == "FAIL: on_scores_more"
    unfinished = TrialRig(Recorder([(True, "")]))
    asyncio.run(unfinished.on_start(fake_bot()))
    verdict = unfinished.report("SC2 crashed")["verdict"]
    assert verdict.startswith("FAIL: game error: SC2 crashed; the trials did not finish (0 of 1)")


def test_quiet_leaves_on_only_what_is_tested() -> None:
    bot = fake_bot()
    quiet(bot, keep=("auto_x", "idle_worker"), micro_off=("kite", "not_built"))
    assert dict(bot.copilot.switches.modes()) == {
        "auto_x": "off",  # kept as it was (the rig switches it trial by trial)
        "auto_supply": "off",
        "idle_worker": "auto",
    }
    assert bot.copilot.queued == [("kite", False)]  # a behavior not built is skipped
    assert not bot.copilot.coach.enabled and not bot.copilot.auto_group.enabled


def test_exit_codes() -> None:
    assert exit_code("PASS", None) == 0
    assert exit_code("PASS", "crashed") == 1
    assert exit_code("FAIL: x", None) == 1
    assert exit_code("RAN (no control group)", None) == EXIT_NOT_JUDGED
    assert exit_code(None, None) == 1


# ------------------------------------------------------------ several specs in one game


class Board(Switches):
    """The macro modes and the micro switches (a queued switch applies at once here)."""

    def __init__(self, modes: dict[str, str], micro: dict[str, bool]) -> None:
        super().__init__(modes)
        self.micro = dict(micro)

    def items(self) -> list[tuple[str, bool]]:
        return list(self.micro.items())


class GameClient(Client):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []
        self.leaves = 0

    async def debug_control_enemy(self) -> None:
        self.calls.append("control_enemy")

    async def debug_tech_tree(self) -> None:
        self.calls.append("tech_tree")

    async def debug_upgrade(self) -> None:
        self.calls.append("upgrade")

    async def debug_fast_build(self) -> None:
        self.calls.append("fast_build")

    async def debug_show_map(self) -> None:
        self.calls.append("show_map")
        self.bot.all_enemy_units.extend(self.hidden)  # in sight from the next step
        self.hidden = []

    async def move_camera(self, _: Any) -> None:
        self.calls.append("camera")

    async def leave(self) -> None:
        self.leaves += 1


def game_bot() -> Any:
    bot = fake_bot()
    board = Board({"auto_x": "off", "auto_y": "off", "idle_worker": "auto"}, {"kite": True})

    def queue(behavior: str, on: bool) -> None:
        bot.copilot.queued.append((behavior, on))
        board.micro[behavior] = on

    bot.copilot.switches, bot.copilot.queue_switch = board, queue
    bot.copilot.stats.acquires["auto_y"] = 0
    bot.client = GameClient()
    bot.client.bot, bot.client.hidden = bot, []
    units: dict[int, Any] = {}
    bot.units_by_tag = units
    bot.all_units = SimpleNamespace(find_by_tag=units.get)
    bot.enemy_start_locations = [Point2((50.0, 50.0))]
    return bot


def spawn(bot: Any, tag: int, kind: str = "MARINE", structure: bool = False) -> None:
    unit = SimpleNamespace(tag=tag, type_id=kind, is_structure=structure)
    bot.units_by_tag[tag] = unit
    bot.all_own_units.append(unit)


class Part2(Recorder):
    """A second spec: its own behavior; keeps idle_worker; asks for cheats as told; may break;
    makes a marine and a bunker in its first trial."""

    name = "part2"
    behavior = "auto_y"
    keep = ("idle_worker",)

    def __init__(self, cheats: tuple[str, ...] = (), broken: bool = False) -> None:
        super().__init__([(True, "")])
        self.cheats = cheats
        self.broken = broken
        self.idle_worker = ""

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        for cheat in self.cheats:
            await getattr(bot.client, f"debug_{cheat}")()

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        if self.broken:
            raise RuntimeError("no units to spawn")
        self.idle_worker = dict(bot.copilot.switches.modes())["idle_worker"]
        spawn(bot, 100)
        spawn(bot, 101, "BUNKER", structure=True)
        # the enemy's town hall, out of sight (fog) until now: it is not the part's, it stays
        hall = SimpleNamespace(tag=200, type_id=UnitTypeId.HATCHERY, distance_to=lambda p: 0.0)
        bot.all_enemy_units.append(hall)

    def _mode(self, bot: Any) -> str:
        return dict(bot.copilot.switches.modes())["auto_y"]

    def verdict(self, rig: TrialRig) -> list[str]:
        return []


class Upgraded(Recorder):
    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        await bot.client.debug_tech_tree()
        await bot.client.debug_upgrade()
        await bot.client.debug_fast_build()


def play_together(together: Together, bot: Any, steps: int = 400) -> None:
    async def go() -> None:
        await together.on_start(bot)
        for _ in range(steps):
            if together.finished:
                break
            await together.on_step(bot)
            bot.time = round(bot.time + STEP, 2)

    asyncio.run(go())


def test_parts_play_one_after_another_each_with_its_own_report() -> None:
    bot = game_bot()
    spawn(bot, 1, "SUPPLYDEPOT", structure=True)  # the arena's keeper: it stays
    first, second = Recorder([(True, ""), (False, "")]), Part2()
    together = Together("g", [Part("one", "scenario one", first), Part("two", "x", second)])
    play_together(together, bot)
    assert together.finished and bot.client.leaves == 1  # the game is left once, at the end
    one, two = together.close(None)
    assert (one["part"], one["scenario"], one["verdict"]) == ("one", "recorder", "PASS")
    assert (two["part"], two["command"], two["verdict"]) == ("two", "x", "PASS")
    assert len(one["trials"]) == 2 and one["value_rows"] and one["game_s"] > 0
    assert "wall_s" in two and two["game_error"] is None
    # the switches as at the first part's start, then the part's own quiet(): idle_worker kept
    assert second.idle_worker == "auto"
    # what part two made dies after it (its bunker too), the keeper does not
    assert {100, 101} in bot.client.killed
    assert not any(1 in k or 200 in k for k in bot.client.killed)
    assert bot.client.calls.count("control_enemy") == 1  # each rig asks, once is enough


def test_a_cheat_is_turned_on_once_and_a_part_after_it_must_ask_for_it() -> None:
    bot = game_bot()
    parts = [
        Part("up", "x", Upgraded([(True, "")])),
        Part("asks", "x", Part2(cheats=("tech_tree", "upgrade", "fast_build"))),
        Part("unasked", "x", Recorder([(True, "")])),
    ]
    together = Together("g", parts)
    play_together(together, bot)
    reports = {r["part"]: r["verdict"] for r in together.close(None)}
    assert [bot.client.calls.count(c) for c in ("upgrade", "tech_tree", "fast_build")] == [1, 1, 1]
    assert reports["up"] == "PASS" and reports["asks"] == "PASS"
    leaked = "debug_fast_build, debug_tech_tree, debug_upgrade"
    assert reports["unasked"].startswith(f"FAIL: ran with {leaked} on")


def test_a_part_that_raises_fails_and_the_next_still_plays() -> None:
    bot = game_bot()
    parts = [Part("broken", "x", Part2(broken=True)), Part("fine", "x", Recorder([(True, "")]))]
    together = Together("g", parts)
    play_together(together, bot)
    broken, fine = together.close(None)
    assert broken["verdict"].startswith("FAIL: game error: RuntimeError: no units to spawn")
    assert fine["verdict"] == "PASS"


class MapSpy(Recorder):
    """Notes whether the map is shown as its trial is set up (show_map is a toggle)."""

    def __init__(self, keep_map: bool, hide: bool = False) -> None:
        super().__init__([(True, "")])
        self.arena = ArenaSetup(keep_map=keep_map)
        self.hide = hide
        self.shown: bool | None = None
        self.stalker_killed = False  # before this part set up

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        self.shown = bot.client.calls.count("show_map") % 2 == 1
        self.stalker_killed = any(300 in k for k in bot.client.killed)
        if self.hide:  # an enemy that walks out of sight: the sweep kills it
            bot.client.hidden.append(SimpleNamespace(tag=300, type_id="STALKER"))


def test_the_map_follows_each_parts_arena_and_the_sweep_kills_what_was_out_of_sight() -> None:
    bot = game_bot()
    fog, shown, fog2 = MapSpy(False, hide=True), MapSpy(True), MapSpy(False)
    parts = [Part("fog", "x", fog), Part("shown", "x", shown), Part("fog2", "x", fog2)]
    play_together(Together("g", parts), bot)
    assert (fog.shown, shown.shown, fog2.shown) == (False, True, False)
    assert shown.stalker_killed  # seen once the map was shown after `fog`, killed before `shown`


def test_a_game_that_ends_early_fails_the_part_playing_and_those_after() -> None:
    bot = game_bot()
    parts = [Part("a", "x", Recorder([(True, "")])), Part("b", "x", Recorder([(True, "")]))]
    parts.append(Part("c", "x", Recorder([(True, "")])))
    together = Together("g", parts)
    play_together(together, bot, steps=16)  # into b
    a, b, c = together.close("SC2 crashed")
    assert a["verdict"] == "PASS"
    assert b["verdict"].startswith("FAIL: game error: SC2 crashed")
    assert c["verdict"] == "FAIL: not run (the game ended before it)"


def test_check_together_says_why_specs_cannot_share_a_game() -> None:
    from copilot.config import load_config

    cfg = load_config()
    zerg, start, kite, keeper = Recorder([]), Recorder([]), Recorder([]), Part2()
    zerg.race = "zerg"
    start.needs_start = True
    kite.overrides = {"macro": {"idle_worker": {"mode": "off"}}}
    other = Recorder([])
    other.overrides = {"macro": {"idle_worker": {"mode": "auto"}}}
    first = Part("first", "x", Recorder([]))
    with pytest.raises(ValueError) as e:
        check_together(cfg, [first, Part("z", "x", zerg), Part("s", "x", start)])
    assert "z: race 'zerg', first: 'protoss'" in str(e.value) and "s needs" in str(e.value)
    with pytest.raises(ValueError, match="overrides"):
        check_together(cfg, [Part("k", "x", kite), Part("o", "x", other)])
    with pytest.raises(ValueError, match="keeps idle_worker"):
        check_together(cfg, [Part("k", "x", kite), Part("p", "x", keeper)])
    setup = check_together(cfg, [Part("s", "x", start), first, Part("k", "x", kite)])
    assert setup.overrides == kite.overrides and setup.seed == 1 and setup.race == "protoss"
