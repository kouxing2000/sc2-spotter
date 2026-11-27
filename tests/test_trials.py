"""scenarios/trials.py, the rig of every on/off scenario (the code audit, 2026-11-26), without a
game: a stand-in bot steps it through the phases (setup, settle, run, gap), the switch, an early
end, a trial given up, the report, the value rows and the exit code; quiet() turns all but the
tested off."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from sc2.position import Point2

from copilot.bot import CopilotBot
from scenarios.suite import EXIT_NOT_JUDGED
from scenarios.trials import (
    Spec,
    Trial,
    TrialRig,
    alternating,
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
