"""A scenario's trials of one behavior, on and off, and the game that plays them (the code audit,
docs/code-audit.md, the first batch, 2026-11-26: Steven, "做一次源代码的 audit, 确保我们有一个
比较好的代码结构 做对应的重构"). One rig and one wrapper for every on/off comparison, where each
race had its own loop and its own wrapper (protoss_casts' CastRig and run_spec, zerg_fight's
FightScenario and run_fight, the Terran rig's plan and run_scenario, and the loops of storm,
lowhp, kite, banelings and join). The Terran scenarios ran on it first (batch 1); the shared
micro scenarios storm, lowhp, blink, kite, join and kite_amove moved in batch 2, then march and
support_safety (the last on CastRig, which went with them).

It is CastRig's shape: a spec says what a trial does (setup, act, measure, verdict) and the plan
(`alternating`: on, off, on, off...); the rig runs the trials one after another at the same spot,
so what differs is the behavior. On top, what the Terran scenarios needed: a start before the
first trial (`begin`), a settle that waits for the units (`ready`), a run that ends early
(`done`), a trial given up (`abort`), the end (`finish`), and a look at every step (`observe`).

A trial, as the rig runs it:

  gap     after `begin` said True, and after each trial. `gap_style` "same" (the Terran
          scenarios'): `cleanup_s`, then the next trial is set up in that step; none left: the
          spec's `finish`, then the game is left, the step after the last cleanup. "next"
          (CastRig's and the shared micro scenarios' own loops): the first trial is set up in
          begin's step; after a trial, the next one the step after `cleanup_s` has passed, and
          with none left the spec's `finish` and the end in the step it passed in
  setup   the behavior's switch for the trial (`switch_at` "setup": now, so the settle has it
          too; "run": off now and the trial's at the run, so the setup is the same both ways;
          "never": the rig leaves it alone, join's auto_join), the units so far noted (`known`,
          `enemy_known`), the spec's `setup` (spawn, orders)
  settle  every step `act(t=-1)`, then, once `settle_s` passed and `ready()`, the spec's
          `start()` and the run. With settle_s 0, ready() is asked in the setup step too: a
          trial with nothing to wait for runs from its setup's step (its times count from there)
  run     every step `act(t)` (t: seconds since the run began), then the end: `done()`, or
          `duration_s` passed (None: done() alone). At the end `measure()` (the trial's numbers:
          `compare` and the value rows read them), the behavior's leases in the trial, then
          `cleanup()` (the spec's; by default every unit made since the setup dies, buildings
          stay)
  abort   `rig.abort(trial)` from setup or act: cleanup at once, the trial not measured, on with
          the next (a setup that did not come out: a mine that would not burrow)

A step does one phase's work; the next phase starts the next step, but for the gap (the next
setup in the same step) and a settle of 0 (above). `observe()` runs first in every step.

Only what is tested is on, one way for every scenario (`quiet`, at the rig's start): every macro
assist's mode off but the behavior and the spec's `keep`, the coach off, auto_group off (unless
the spec's `group_off` is False: the shared micro scenarios always ran with it on), the spec's
`micro_off` switched off. The behavior's own switch is the rig's, trial by trial. In the
arena (the spec's `arena`, scenarios/arena.py) the rig starts once the field is clear; the arena
already switched the macro assists and the coach off at the game's start. auto_group's feature
layer is part of the game's setup (`feature_layer`: the synthetic human's F2 needs it).

The report (`run_scenario` adds the rest): scenario, behavior, verdict ("PASS", or "FAIL: " and
the problems: the game's error, trials not all run, the spec's `verdict`, with `no_refusals` the
game's refusals config/refusals.yaml does not expect), compare (the on and
off means of each measure, by kind), the spec's own fields (`report`), value_rows (the spec's:
what, on, off, better "higher" or "lower"; scenarios/value.py reads them; a row needs both
sides), the trials.

Several specs in one game (`run_together`, `Together`; test 8 of the code audit, Steven
2026-11-27: "每次游戏启动其实挺浪费时间, 也浪费资源 ... 可以一个里面包含多个相关的"). A part
is one spec, as `copilot scenario NAME` makes it; the parts play one after another in the same
game, each with its own rig, report and value rows, as if alone:
  - one game for all: the race, micro_only and auto_group's feature layer must be the same
    (`check_together`); the parts' config overrides are merged (a conflict is an error); the
    seed is the parts' own when they agree, else 1. A part that needs the game's usual start
    (`needs_start`: bases and workers) can only be the first
  - before each part: the switches as they were when the first part began (the macro modes,
    the micro switches, the coach, auto_group); in the arena (`arena` set) the field cleared
    first if a part without the arena came before (the arena's Clearing), the map shown or
    not as its `keep_map` says, the camera at its `look_at`
  - after each part: everything made since it began dies, ours and theirs, structures too, but
    the keepers (our depots, the enemy's town hall at its start); then the whole map is shown
    for a step and what is new there dies too (kite's stalkers that walked out of sight attacked
    lowhp's marines in the next part); the next begins once those are gone (at most BETWEEN_S)
  - SC2's debug cheats are game-wide: control_enemy, tech_tree and upgrade are turned on once
    (a second call would turn the first two off and take upgrade a level up); show_map is
    followed (a toggle). A part that ran with a cheat an earlier part turned on and did not ask
    for itself fails (order the parts: those without upgrades first)
  - a part that raises, or runs past its own game_limit_s, fails; the next one still runs
  - the report: scenario.json with `parts` (each part's report, as alone, with its own wall_s
    and game_s), the verdict (PASS when every part passed), and each part's report in
    parts/<name>/scenario.json too (scenarios/suite.py points the part's row there, so
    scenarios/value.py reads it as a run of its own)
"""

from __future__ import annotations

import copy
import time
import traceback
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import asdict, dataclass, field
from statistics import mean
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.telemetry.refusals import unexpected
from scenarios.arena import ENEMY_START_TYPES, KEEPER, Clearing
from scenarios.arena import arena as arena_hooks
from scenarios.common import Rig, acquires, find_pathable, plan
from scenarios.suite import EXIT_NOT_JUDGED
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.position import Point2
    from sc2.unit import Unit

    from copilot.bot import CopilotBot, ScenarioHooks
    from copilot.runner import GameOutcome

SETTLE_S = 1.0
CLEANUP_S = 1.0


@dataclass
class Trial:
    """One trial; a spec's own numbers go in a subclass (`Spec.trial_type`) or in `measures`."""

    index: int
    on: bool
    kind: str = ""  # the spec's name for a variant (stim: "fight" or "losing")
    start: float = 0.0  # game time of the setup
    own: list[int] = field(default_factory=list)
    enemies: list[int] = field(default_factory=list)
    acquires: int = 0  # the behavior's leases in the trial
    measures: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    aborted: bool = False


@dataclass(frozen=True)
class ArenaSetup:
    """The trials in the arena (scenarios/arena.py's arena(); its options)."""

    keep_map: bool = False  # the map stays shown after the clear
    look_at: Point2 | None = None  # the camera after the clear (None: the map's middle)


Plan = list[tuple[bool, str]]


def alternating(trials: int, compare: bool, kind: str = "", most: int | None = None) -> Plan:
    """On, off, on, off... with --compare (else on only), `trials` a side, at most `most`."""
    n = trials if most is None else max(1, min(trials, most))
    return [(on, kind) for on in plan(n, compare, n)]


def versus(race: str | None) -> dict[str, Any]:
    """The game of every trial scenario: `race` (None: the configured one) against a VeryEasy
    Zerg (its units are the rig's, under debug_control_enemy)."""
    game: dict[str, Any] = {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}}
    if race is not None:
        game["race"] = race
    return {"game": game}


def quiet(
    bot: CopilotBot,
    keep: Iterable[str] = (),
    micro_off: Iterable[str] = (),
    group_off: bool = True,
) -> None:
    """Only what is tested is on: every macro mode off but `keep`, the coach off, auto_group off
    (`group_off`), `micro_off` switched off (the arena's way, which does the first two at its
    start)."""
    kept = set(keep)
    switches = bot.copilot.switches
    for behavior_id, _ in switches.modes():
        if behavior_id not in kept:
            switches.set_mode(behavior_id, "off")
    for behavior_id in micro_off:
        if behavior_id in bot.copilot.behaviors:
            bot.copilot.queue_switch(behavior_id, False)
    bot.copilot.coach.enabled = False
    if group_off:
        bot.copilot.auto_group.enabled = False  # its feature layer, if on, is the human's F2


class Spec:
    """What a trial scenario does; every hook has a default. Set `name`, `behavior` and `plan`
    (in __init__); the rest as needed."""

    name: str = ""
    behavior: str = ""
    race: str | None = "protoss"  # None: the configured one
    plan: Plan
    trial_type: ClassVar[type[Trial]] = Trial
    settle_s: float = SETTLE_S
    cleanup_s: float = CLEANUP_S
    duration_s: float | None = None  # the run's length; None: until done()
    switch_at: Literal["setup", "run", "never"] = "run"
    gap_style: Literal["same", "next"] = "same"
    keep: tuple[str, ...] = ()  # macro modes left on beside the behavior
    micro_off: tuple[str, ...] = ()
    group_off: bool = True  # quiet() turns auto_group off
    seed: int | None = 1  # the game's random seed (None: SC2's own)
    micro_only: bool = False  # the copilot runs only its micro (bot.py)
    arena: ArenaSetup | None = ArenaSetup()  # None: the usual start (bases, workers)
    feature_layer: bool | None = None  # auto_group's feature layer (None: as configured)
    overrides: dict[str, Any] | None = None  # the game's config changes (with_overrides)
    needs_start: bool = False  # the usual start's bases and workers: first of a Together
    # The game's refusals of the copilot's commands while the spec ran fail it, but those
    # config/refusals.yaml expects (as `copilot suite` judges a whole game; deviation 362: a
    # restore the game refused, NotSupported, had passed `copilot scenario`)
    no_refusals: bool = False

    def game_limit_s(self) -> int:
        """The game's limit (game seconds); a spec whose run has no duration sets its own."""
        run = self.duration_s if self.duration_s is not None else 30.0
        return int(30 + (self.settle_s + run + self.cleanup_s + 2.0) * len(self.plan))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        """Once, as the rig starts (on the clear field in the arena)."""

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        """Every step until True: the first trial's gap begins then."""
        return True

    def observe(self, rig: TrialRig, bot: CopilotBot) -> None:
        """First in every step, whatever the phase."""

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None: ...

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        """The settle may end (t: game time)."""
        return True

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        """The run begins (after the switch at "run")."""

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        """Every settle step (t -1) and run step (t: seconds since the run began)."""

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        """The run ends early (t: seconds since it began)."""
        return False

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        return {}

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await rig.kill_new(bot)

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        """After the last trial, before the game is left."""

    def verdict(self, rig: TrialRig) -> list[str]:
        """The problems (none: PASS)."""
        return []

    def report(self, rig: TrialRig) -> dict[str, Any]:
        """The spec's own fields in the report."""
        return {}

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return []


class TrialRig:
    """Runs a spec's trials (the module docstring)."""

    def __init__(self, spec: Spec, leave: bool = True) -> None:
        self.spec = spec
        self.leave = leave  # the game is left after the last trial (False: a Together's part)
        self.trials: list[Trial] = []
        self.phase = "begin"
        self.since = 0.0  # game time the phase began
        self.center: Point2 | None = None  # the map's middle, pathable
        self.human: SyntheticHuman | None = None
        self.known: set[int] = set()  # our units at the trial's setup
        self.enemy_known: set[int] = set()
        self.finished = False
        self.micro_only = spec.micro_only  # read by bot.py (through the arena)
        self._baseline = 0
        self._abort = False
        self._gap_passed = False  # gap_style "next": cleanup_s passed, the setup is next step
        # the game's refusals ("behavior/Result") from the rig's start to its finish (no_refusals)
        self.refused: dict[str, int] = {}
        self._refused_before: dict[str, int] = {}

    async def on_start(self, bot: CopilotBot) -> None:
        spec = self.spec
        if spec.no_refusals:
            self._refused_before = dict(bot.copilot.ledger.stats.refused_by_game)
        self.human = SyntheticHuman(bot)
        await bot.client.debug_control_enemy()
        self.center = find_pathable(bot, bot.game_info.map_center)
        keep = (spec.behavior, *spec.keep)
        quiet(bot, keep=keep, micro_off=spec.micro_off, group_off=spec.group_off)
        await spec.on_start(self, bot)
        bot.telemetry.emit("scenario_start", scenario=spec.name, trials=len(spec.plan))

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        spec, t = self.spec, bot.time
        spec.observe(self, bot)
        if self.phase == "begin":
            if await spec.begin(self, bot):
                self.phase, self.since = "gap", t
                if spec.gap_style == "next":  # the first trial in begin's step
                    await self._gap(bot, t)
            return
        if self.phase == "gap":
            await self._gap(bot, t)
            return
        trial = self.trials[-1]
        if self.phase == "settle":
            await spec.act(self, bot, trial, -1.0)
            if await self._aborted(bot, trial, t):
                return
            if t - self.since >= spec.settle_s and spec.ready(self, bot, trial, t):
                await self._run(bot, trial, t)
            return
        if self.phase == "run":
            elapsed = t - self.since
            await spec.act(self, bot, trial, elapsed)
            if await self._aborted(bot, trial, t):
                return
            limit = spec.duration_s
            if spec.done(self, bot, trial, elapsed) or (limit is not None and elapsed >= limit):
                await self._end(bot, trial, t)

    # ------------------------------------------------------------ the phases

    async def _gap(self, bot: CopilotBot, t: float) -> None:
        spec = self.spec
        left = len(self.trials) < len(spec.plan)
        passed = t - self.since >= spec.cleanup_s
        if spec.gap_style == "same":
            if not left:
                await self._finish(bot)
            elif passed:
                await self._setup(bot, t)
            return
        if not left and (passed or not self.trials):  # "next"; an empty plan ends at once
            await self._finish(bot)
        elif not self.trials or self._gap_passed:
            await self._setup(bot, t)
        elif passed:
            self._gap_passed = True

    async def _setup(self, bot: CopilotBot, t: float) -> None:
        spec = self.spec
        self._gap_passed = False
        on, kind = spec.plan[len(self.trials)]
        trial = spec.trial_type(index=len(self.trials), on=on, kind=kind, start=round(t, 2))
        self.trials.append(trial)
        if spec.switch_at != "never":
            self.switch(bot, on if spec.switch_at == "setup" else False)
        self.known = {u.tag for u in bot.all_own_units}
        self.enemy_known = {u.tag for u in bot.all_enemy_units}
        self._baseline = acquires(bot, spec.behavior)
        await spec.setup(self, bot, trial)
        state = "ON" if on else "off"
        print(f"[{spec.name}] trial {trial.index + 1}/{len(spec.plan)} {state} {kind}", flush=True)
        self.phase, self.since = "settle", t
        if await self._aborted(bot, trial, t):
            return
        if spec.settle_s <= 0 and spec.ready(self, bot, trial, t):
            await self._run(bot, trial, t)

    async def _run(self, bot: CopilotBot, trial: Trial, t: float) -> None:
        if self.spec.switch_at == "run":
            self.switch(bot, trial.on)
        await self.spec.start(self, bot, trial)
        self.phase, self.since = "run", t

    async def _end(self, bot: CopilotBot, trial: Trial, t: float) -> None:
        spec = self.spec
        trial.measures = spec.measure(self, bot, trial)
        trial.acquires = acquires(bot, spec.behavior) - self._baseline
        fields = asdict(trial)
        fields["trial_kind"] = fields.pop("kind")  # the event's own kind is "trial"
        bot.telemetry.emit("trial", **fields)
        print(f"[{spec.name}]   {trial.measures} leases {trial.acquires}", flush=True)
        await spec.cleanup(self, bot, trial)
        self.phase, self.since = "gap", t

    def abort(self, trial: Trial, note: str = "") -> None:
        """Give the trial up (from setup or act): cleanup, not measured, on with the next."""
        trial.aborted = True
        if note:
            trial.notes.append(note)
        self._abort = True

    async def _aborted(self, bot: CopilotBot, trial: Trial, t: float) -> bool:
        if not self._abort:
            return False
        self._abort = False
        print(f"[{self.spec.name}]   given up: {trial.notes}", flush=True)
        await self.spec.cleanup(self, bot, trial)
        self.phase, self.since = "gap", t
        return True

    async def _finish(self, bot: CopilotBot) -> None:
        await self.spec.finish(self, bot)
        if self.spec.no_refusals:
            before = self._refused_before
            self.refused = {
                k: n - before.get(k, 0)
                for k, n in sorted(bot.copilot.ledger.stats.refused_by_game.items())
                if n > before.get(k, 0)
            }
        self.finished = True
        if self.spec.switch_at != "never":
            self.switch(bot, True)
        if self.leave:
            await bot.client.leave()

    # ------------------------------------------------------------ for the specs

    def switch(self, bot: CopilotBot, on: bool) -> None:
        """The behavior under test on or off: its mode (macro) or its switch (micro)."""
        behavior = self.spec.behavior
        if bot.copilot.switches.has_mode(behavior):
            bot.copilot.switches.set_mode(behavior, "auto" if on else "off")
        else:
            bot.copilot.queue_switch(behavior, on)

    def own_new(self, bot: CopilotBot, kind: UnitTypeId) -> list[Unit]:
        """Our units of a type made since the trial's setup."""
        return [u for u in bot.units(kind) if u.tag not in self.known]

    def enemy_new(self, bot: CopilotBot, kind: UnitTypeId) -> list[Unit]:
        """The enemy's units of a type made since the trial's setup."""
        return [u for u in bot.enemy_units(kind) if u.tag not in self.enemy_known]

    async def kill_new(self, bot: CopilotBot) -> None:
        """Every unit made since the trial's setup, ours and theirs, dies (buildings stay)."""
        left = {u.tag for u in bot.all_own_units if u.tag not in self.known}
        left |= {u.tag for u in bot.all_enemy_units if u.tag not in self.enemy_known}
        left = {tag for tag in left if not _structure(bot, tag)}
        if left:
            await bot.client.debug_kill_unit(left)

    def of(self, on: bool | None = None, kind: str | None = None) -> list[Trial]:
        """The trials that ran (not given up), on or off, of a kind (None: any)."""
        return [
            t
            for t in self.trials
            if not t.aborted and (on is None or t.on == on) and (kind is None or t.kind == kind)
        ]

    def side(self, key: str, on: bool, kind: str | None = None) -> float | None:
        """The mean of a measure over the on (or off) trials of a kind."""
        rows = [t.measures[key] for t in self.of(on, kind) if key in t.measures]
        return round(mean(rows), 2) if rows else None

    def row(
        self,
        what: str,
        key: str,
        better: str,
        kind: str | None = None,
        scenario: str | None = None,
    ) -> dict[str, Any]:
        """A value row of a measure: what, on, off, better ("higher" or "lower"); `scenario`:
        the report's label for it (a matchup; None: the scenario's name)."""
        row = {
            "what": what,
            "on": self.side(key, True, kind),
            "off": self.side(key, False, kind),
            "better": better,
        }
        if scenario is not None:
            row["scenario"] = scenario
        return row

    def compare(self) -> dict[str, Any]:
        done = [t for t in self.trials if t.measures]
        keys = sorted({k for t in done for k in t.measures})
        return {
            kind or "all": {
                k: {"on": self.side(k, True, kind), "off": self.side(k, False, kind)} for k in keys
            }
            for kind in sorted({t.kind for t in done})
        }

    def report(self, error: str | None) -> dict[str, Any]:
        spec = self.spec
        problems = []
        if error:
            problems.append(f"game error: {error}")
        if not self.finished:
            problems.append(f"the trials did not finish ({len(self.trials)} of {len(spec.plan)})")
        problems += spec.verdict(self)
        bad = unexpected({"refused_by_game": self.refused}, f"scenario-{spec.name}")
        if bad:
            problems.append(f"the game refused {bad}")
        rows = [r for r in spec.value_rows(self) if r["on"] is not None and r["off"] is not None]
        return {
            "scenario": spec.name,
            "behavior": spec.behavior,
            "verdict": "PASS" if not problems else "FAIL: " + "; ".join(problems),
            "compare": self.compare(),
            **({"refused_by_game": self.refused} if self.refused else {}),
            **spec.report(self),
            "value_rows": rows,
            "trials": [asdict(t) for t in self.trials],
        }


def _structure(bot: CopilotBot, tag: int) -> bool:
    unit = bot.all_units.find_by_tag(tag)
    return unit is not None and unit.is_structure


def failed(checks: dict[str, bool]) -> list[str]:
    """The names of the checks that failed (a spec's verdict from its checks)."""
    return [name for name, ok in checks.items() if not ok]


# ------------------------------------------------------------ the game


def exit_code(verdict: str | None, error: str | None) -> int:
    """0 PASS; EXIT_NOT_JUDGED for RAN (ran, judged nothing); 1 a game error or anything else."""
    if error:
        return 1
    if verdict == "PASS":
        return 0
    if (verdict or "").startswith("RAN"):
        return EXIT_NOT_JUDGED
    return 1


def run_scenario(
    cfg: Config,
    name: str,
    rig: Rig,
    game_limit_s: int,
    overrides: dict[str, Any] | None = None,
    *,
    arena: ArenaSetup | None = None,
    keep: Iterable[str] = (),
    after: Callable[[GameOutcome], None] | None = None,
    run_prefix: str | None = None,
    seed: int | None = 1,
    show: Callable[[dict[str, Any]], Iterable[str]] | None = None,
    print_summary: bool = True,
) -> int:
    """One game without realtime (`seed`), `rig` its scenario; scenario.json with the fixed
    fields (verdict, game_error, wall_s, details, value_rows), the report printed, the exit
    code. `arena`: played in the arena (scenarios/arena.py), the macro assists off but `keep`;
    None: the usual start. `after`: called with the game's outcome before the report (a count
    from the run's events). `show`: the report's lines to print (what was said, when), in place
    of every field; the fixed fields follow them. A game error is never a PASS."""
    played = with_overrides(cfg, overrides or {})
    hooks: ScenarioHooks = rig
    if arena is not None:
        hooks = arena_hooks(rig, keep=keep, look_at=arena.look_at, keep_map=arena.keep_map)
    outcome = run_copilot_game(
        played,
        realtime=False,
        run_prefix=run_prefix or f"scenario-{name}",
        scenario=hooks,
        game_time_limit=game_limit_s,
        random_seed=seed,
        print_summary=print_summary,
    )
    if after is not None:
        after(outcome)
    results = rig.report(outcome.error)
    if outcome.error and results.get("verdict") == "PASS":
        results["verdict"] = "FAIL: the game ended with an error"
    results.setdefault("scenario", name)
    results.setdefault("value_rows", [])
    results["game_error"] = outcome.error
    results["wall_s"] = outcome.wall_seconds
    results["details"] = str(outcome.run_dir / "scenario.json")
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[{name}] result")
    if show is not None:
        for line in show(results):
            print(f"  {line}")
        for key in ("verdict", "game_error", "wall_s", "details"):
            print(f"  {key}: {results[key]}")
    else:
        for key, value in results.items():
            if key not in ("scenario", "trials"):
                print(f"  {key}: {value}")
    for trial in results.get("trials", []):
        print(f"  trial: {trial}")
    print(flush=True)
    return exit_code(results.get("verdict"), outcome.error)


def run_trials(
    cfg: Config,
    spec: Spec,
    overrides: dict[str, Any] | None = None,
    game_limit_s: int | None = None,
    run_prefix: str | None = None,
) -> int:
    """A spec's trials in one game: its race against a VeryEasy Zerg, in the arena unless the
    spec says otherwise, auto_group's feature layer as the spec says, its seed."""
    changes: dict[str, Any] = versus(spec.race)
    if spec.feature_layer is not None:
        changes["auto_group"] = {"enabled": spec.feature_layer}
    changes.update(spec.overrides or {})
    changes.update(overrides or {})
    limit = game_limit_s if game_limit_s is not None else spec.game_limit_s()
    rig = TrialRig(spec)
    keep = (spec.behavior, *spec.keep)
    return run_scenario(
        cfg,
        spec.name,
        rig,
        limit,
        changes,
        arena=spec.arena,
        keep=keep,
        run_prefix=run_prefix,
        seed=spec.seed,
    )


# ------------------------------------------------------------ several specs in one game

BETWEEN_S = 1.0  # at most, after a part, for its units to be gone before the next begins
# SC2's debug cheats turned on once a game (a second call turns control_enemy, tech_tree and
# fast_build off again, and takes upgrade to the next level). fast_build since the test review
# (2026-12-16): carrier_kite, air_focus and armed_first each turn it on for full hangars; in one
# game air_focus turned it off again, its carriers came short and it failed once in three
ONCE = ("debug_control_enemy", "debug_tech_tree", "debug_upgrade", "debug_fast_build")
SwitchState = tuple[dict[str, Any], dict[str, bool], bool, bool]


@dataclass
class Part:
    """One spec of a Together: `name` the suite item's (storm, m-storm), `command` its words."""

    name: str
    command: str
    spec: Spec


@dataclass(frozen=True)
class GameSetup:
    """What the parts of a Together share (check_together)."""

    race: str | None  # None: the configured one
    micro_only: bool
    feature_layer: bool
    overrides: dict[str, Any]
    seed: int | None
    game_limit_s: int


def merge(into: dict[str, Any], more: dict[str, Any], path: str = "") -> list[str]:
    """`more` merged into `into` (nested dicts, in place); the keys set to two values."""
    clashes = []
    for key, value in more.items():
        where = f"{path}{key}"
        if isinstance(value, dict) and isinstance(into.get(key), dict):
            clashes += merge(into[key], value, where + ".")
        elif key in into and into[key] != value:
            clashes.append(where)
        else:
            into[key] = copy.deepcopy(value)
    return clashes


def check_together(cfg: Config, parts: list[Part]) -> GameSetup:
    """The game the parts share; ValueError with every problem if they cannot share one."""
    if not parts:
        raise ValueError("no parts")
    problems = []
    names = [p.name for p in parts]
    twice = sorted({n for n in names if names.count(n) > 1})
    if twice:
        problems.append(f"parts named twice: {twice}")

    def race(spec: Spec) -> str:
        return spec.race or cfg.game.race

    def layer(spec: Spec) -> bool:
        return cfg.auto_group.enabled if spec.feature_layer is None else spec.feature_layer

    first = parts[0]
    for p in parts[1:]:
        for what, mine, theirs in (
            ("race", race(p.spec), race(first.spec)),
            ("micro_only", p.spec.micro_only, first.spec.micro_only),
            ("feature_layer", layer(p.spec), layer(first.spec)),
        ):
            if mine != theirs:
                problems.append(f"{p.name}: {what} {mine!r}, {first.name}: {theirs!r}")
        if p.spec.needs_start:
            problems.append(f"{p.name} needs the game's usual start: it can only be the first")
    overrides: dict[str, Any] = {}
    for p in parts:
        clashes = merge(overrides, p.spec.overrides or {})
        if clashes:
            problems.append(f"{p.name}: its overrides {clashes} differ from an earlier part's")
    macro = overrides.get("macro") or {}
    for p in parts:
        for kept in (p.spec.behavior, *p.spec.keep):
            if (macro.get(kept) or {}).get("mode") == "off":
                problems.append(f"{p.name} keeps {kept}; another part's overrides turn it off")
    if problems:
        raise ValueError("; ".join(problems))
    seeds = {p.spec.seed for p in parts}
    return GameSetup(
        race=next((p.spec.race for p in parts if p.spec.race), None),
        micro_only=first.spec.micro_only,
        feature_layer=layer(first.spec),
        overrides=overrides,
        seed=seeds.pop() if len(seeds) == 1 else 1,
        game_limit_s=sum(p.spec.game_limit_s() for p in parts),
    )


def switch_state(bot: CopilotBot) -> SwitchState:
    """The macro modes, the micro switches, the coach and auto_group, as they are."""
    copilot = bot.copilot
    return (
        dict(copilot.switches.modes()),
        dict(copilot.switches.items()),
        bool(copilot.coach.enabled),
        bool(copilot.auto_group.enabled),
    )


def restore_switches(bot: CopilotBot, state: SwitchState, touched: Iterable[str] = ()) -> None:
    """The switches back to `state`: the modes at once; a micro switch that differs, or that the
    last part queued (`touched`: it may still be in the queue), queued back."""
    modes, micro, coach, group = state
    switches = bot.copilot.switches
    for behavior_id, mode in modes.items():
        switches.set_mode(behavior_id, mode)
    now, again = dict(switches.items()), set(touched)
    for behavior_id, on in micro.items():
        if now.get(behavior_id) != on or behavior_id in again:
            bot.copilot.queue_switch(behavior_id, on)
    bot.copilot.coach.enabled = coach
    bot.copilot.auto_group.enabled = group


def with_problems(verdict: str, problems: list[str]) -> str:
    if not problems:
        return verdict
    rest = [] if verdict == "PASS" else [verdict.removeprefix("FAIL: ")]
    return "FAIL: " + "; ".join(problems + rest)


class Together:
    """Parts played one after another in one game (the module docstring's last section)."""

    def __init__(self, name: str, parts: list[Part]) -> None:
        self.name = name
        self.parts = parts
        first = parts[0].spec
        self.micro_only = first.micro_only  # read by bot.py (through the arena)
        self.field_clear = first.arena is not None  # the arena cleared it before on_start
        self.shown = bool(first.arena and first.arena.keep_map)  # debug_show_map's state
        self.cheats: set[str] = set()  # ONCE's turned on so far
        self.results: list[dict[str, Any]] = []
        self.index = -1
        self.phase = "between"  # part, sweep, between, clearing
        self.rig: TrialRig | None = None
        self.finished = False
        self._state: SwitchState | None = None
        self._touched: set[str] = set()
        self._known: set[int] = set()
        self._doomed: set[int] = set()
        self._before: set[str] = set()  # the cheats on as the part began
        self._asked: set[str] = set()  # the cheats the part asked for
        self._since = 0.0
        self._wall = 0.0
        self._clearing: Clearing | None = None

    @property
    def part(self) -> Part:
        return self.parts[self.index]

    async def on_start(self, bot: CopilotBot) -> None:
        self._wrap(bot.client)
        self._state = switch_state(bot)
        self._see(bot)
        await self._next(bot)

    def _see(self, bot: CopilotBot) -> None:
        """Every unit seen so far: a part kills only what is new since it began (the enemy's
        town hall, out of sight in the fog as a part begins, is not)."""
        self._known |= {u.tag for u in (*bot.all_own_units, *bot.all_enemy_units)}

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        if self.phase in ("between", "clearing"):  # a part's own units are new, until killed
            self._see(bot)
        if self.phase == "part":
            await self._play(bot)
        elif self.phase == "sweep":  # the whole map in sight: what the part left out of it
            await self._kill_new(bot)
            self.phase, self._since = "between", bot.time
        elif self.phase == "clearing":
            assert self._clearing is not None
            arena = self.part.spec.arena
            if await self._clearing.step(bot, arena.look_at if arena else None):
                self.field_clear = True
                await self._begin(bot)
        else:
            alive = {u.tag for u in (*bot.all_own_units, *bot.all_enemy_units)}
            if not alive & self._doomed or bot.time - self._since >= BETWEEN_S:
                await self._next(bot)

    def close(self, error: str | None) -> list[dict[str, Any]]:
        """Every part's report once the game is over: the one playing when it ended fails with
        the game's error (or its end); those not reached are not run."""
        out = list(self.results)
        if self.rig is not None and self.phase == "part":
            report = self.rig.report(error or "the game ended during this part")
            out.append(self._fields(report, error, None))
        for part in self.parts[len(out) :]:
            out.append(
                {
                    "scenario": part.spec.name,
                    "part": part.name,
                    "command": part.command,
                    "verdict": "FAIL: not run (the game ended before it)",
                    "game_error": error,
                    "value_rows": [],
                    "trials": [],
                }
            )
        return out

    # ------------------------------------------------------------ a part

    async def _next(self, bot: CopilotBot) -> None:
        self.index += 1
        if self.index >= len(self.parts):
            self.finished = True
            await bot.client.leave()
            return
        assert self._state is not None
        restore_switches(bot, self._state, self._touched)
        spec = self.part.spec
        if spec.arena is not None and not self.field_clear:
            # a part without the arena came before: the field as the arena leaves it
            await self._show(bot, False)  # Clearing.start shows it (a toggle)
            quiet(bot, keep=(spec.behavior, *spec.keep), group_off=False)  # as Arena's start
            self._clearing = Clearing(keep_map=spec.arena.keep_map)
            await self._clearing.start(bot)
            self.phase = "clearing"
            return
        await self._begin(bot)

    async def _begin(self, bot: CopilotBot) -> None:
        part, spec = self.part, self.part.spec
        if spec.arena is not None:
            await self._show(bot, spec.arena.keep_map)
            if self.index > 0:  # the arena moved it for the first
                await bot.client.move_camera(spec.arena.look_at or bot.game_info.map_center)
        else:
            await self._show(bot, False)  # as at a game's start: its own Clearing shows it
            self.field_clear = False  # what it leaves is its own: the next arena part clears
        self._see(bot)
        self._before, self._asked = set(self.cheats), set()
        self._since, self._wall = bot.time, time.monotonic()
        self.rig = TrialRig(spec, leave=False)
        self.phase = "part"
        n = len(self.parts)
        print(f"[together] {self.name} {self.index + 1}/{n}: {part.name} ({part.command})")
        bot.telemetry.emit("together_part", group=self.name, part=part.name, index=self.index)
        try:
            await self.rig.on_start(bot)
        except Exception as e:  # the part's own error: it fails, the next one plays
            await self._end(bot, self._error(e))

    async def _play(self, bot: CopilotBot) -> None:
        rig = self.rig
        assert rig is not None
        try:
            await rig.on_step(bot)
        except Exception as e:  # the part's own error: it fails, the next one plays
            await self._end(bot, self._error(e))
            return
        limit = self.part.spec.game_limit_s()
        if rig.finished:
            await self._end(bot, None)
        elif bot.time - self._since > limit:
            await self._end(bot, None, f"past its game limit ({limit} s)")

    async def _end(self, bot: CopilotBot, error: str | None, problem: str | None = None) -> None:
        part, rig = self.part, self.rig
        assert rig is not None
        report = rig.report(error)
        problems = [problem] if problem else []
        leaked = sorted(self._before - self._asked - {"debug_control_enemy"})
        if leaked:
            problems.append(f"ran with {', '.join(leaked)} on from an earlier part (put it first)")
        report["verdict"] = with_problems(report["verdict"], problems)
        report = self._fields(report, error, round(bot.time - self._since, 2))
        self.results.append(report)
        print(f"[together] {self.name}: {part.name} {report['verdict']} ({report['wall_s']} s)")
        self._doomed = set()
        await self._kill_new(bot)
        await self._show(bot, True)  # the next step sees what walked out of sight: the sweep
        self._touched = {part.spec.behavior, *part.spec.micro_off}
        self.rig = None
        self.phase, self._since = "sweep", bot.time

    async def _kill_new(self, bot: CopilotBot) -> None:
        """Every unit not seen before the part began dies, ours and theirs, but the keepers."""
        units = (*bot.all_own_units, *bot.all_enemy_units)
        doomed = {u.tag for u in units if u.tag not in self._known and not _keeper(bot, u)}
        doomed -= self._doomed
        if doomed:
            await bot.client.debug_kill_unit(doomed)
        self._doomed |= doomed

    def _fields(
        self, report: dict[str, Any], error: str | None, game_s: float | None
    ) -> dict[str, Any]:
        part = self.part
        report.update(
            part=part.name,
            command=part.command,
            game_error=error,
            game_s=game_s,
            wall_s=round(time.monotonic() - self._wall, 1),
        )
        return report

    @staticmethod
    def _error(e: Exception) -> str:
        print(traceback.format_exc(), flush=True)
        return f"{type(e).__name__}: {e}"

    # ------------------------------------------------------------ the cheats

    def _wrap(self, client: Any) -> None:
        """ONCE's calls turn their cheat on once a game; debug_show_map's toggle is followed."""
        for name in ONCE:
            setattr(client, name, self._once(name, getattr(client, name)))
        show = client.debug_show_map

        async def toggle() -> None:
            self.shown = not self.shown
            await show()

        client.debug_show_map = toggle

    def _once(
        self, name: str, call: Callable[[], Awaitable[None]]
    ) -> Callable[[], Awaitable[None]]:
        async def once() -> None:
            self._asked.add(name)
            if name not in self.cheats:
                self.cheats.add(name)
                await call()

        return once

    async def _show(self, bot: CopilotBot, on: bool) -> None:
        if self.shown != on:
            await bot.client.debug_show_map()


def _keeper(bot: CopilotBot, unit: Unit) -> bool:
    """The arena's keepers, which stay (a side with no structure left loses): our depot, the
    enemy's town hall at its start."""
    if unit.type_id == KEEPER:
        return True
    starts = bot.enemy_start_locations
    return bool(unit.type_id in ENEMY_START_TYPES and starts and unit.distance_to(starts[0]) < 3)


def run_together(cfg: Config, name: str, parts: list[Part]) -> int:
    """The parts in one game (the module docstring's last section): scenario.json with each
    part's report (`parts`) and parts/<name>/scenario.json, the exit code (PASS: every part
    passed)."""
    setup = check_together(cfg, parts)
    changes: dict[str, Any] = versus(setup.race)
    changes["auto_group"] = {"enabled": setup.feature_layer}
    clashes = merge(changes, setup.overrides)
    if clashes:
        raise ValueError(f"the parts' overrides set {clashes}, which the game's setup sets")
    together = Together(name, parts)
    hooks: ScenarioHooks = together
    first = parts[0].spec.arena
    if first is not None:
        keep = sorted({k for p in parts for k in (p.spec.behavior, *p.spec.keep)})
        hooks = arena_hooks(together, keep=keep, look_at=first.look_at, keep_map=first.keep_map)
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix=f"scenario-together-{name}",
        scenario=hooks,
        game_time_limit=setup.game_limit_s,
        random_seed=setup.seed,
    )
    reports = together.close(outcome.error)
    for report in reports:
        folder = outcome.run_dir / "parts" / str(report["part"])
        folder.mkdir(parents=True, exist_ok=True)
        report["details"] = str(folder / "scenario.json")
        write_json(folder / "scenario.json", {**report, "group": name})
    failing = [r["part"] for r in reports if not str(r["verdict"]).startswith(("PASS", "RAN"))]
    unjudged = [r["part"] for r in reports if str(r["verdict"]).startswith("RAN")]
    if failing or outcome.error:
        verdict = "FAIL: " + ", ".join(failing or ["the game"])
    elif unjudged:
        verdict = "RAN: judged nothing: " + ", ".join(unjudged)
    else:
        verdict = "PASS"
    results = {
        "scenario": "together",
        "group": name,
        "verdict": verdict,
        "game_error": outcome.error,
        "wall_s": outcome.wall_seconds,
        "details": str(outcome.run_dir / "scenario.json"),
        "parts": reports,
        "value_rows": [],  # each part's are in its own (parts/<name>/scenario.json)
    }
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[together] {name}: {verdict} ({outcome.wall_seconds:.1f} s)")
    for report in reports:
        print(f"  {report['part']}: {report['verdict']}; wall {report.get('wall_s')} s, "
              f"game {report.get('game_s')} s")  # fmt: skip
        for key in ("compare", "value_rows"):
            if report.get(key):
                print(f"    {key}: {report[key]}")
    print(flush=True)
    return exit_code(verdict, outcome.error)
