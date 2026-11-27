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
the problems: the game's error, trials not all run, the spec's `verdict`), compare (the on and
off means of each measure, by kind), the spec's own fields (`report`), value_rows (the spec's:
what, on, off, better "higher" or "lower"; scenarios/value.py reads them; a row needs both
sides), the trials.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from statistics import mean
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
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

    def __init__(self, spec: Spec) -> None:
        self.spec = spec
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

    async def on_start(self, bot: CopilotBot) -> None:
        spec = self.spec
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
        self.finished = True
        if self.spec.switch_at != "never":
            self.switch(bot, True)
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
        rows = [r for r in spec.value_rows(self) if r["on"] is not None and r["off"] is not None]
        return {
            "scenario": spec.name,
            "behavior": spec.behavior,
            "verdict": "PASS" if not problems else "FAIL: " + "; ".join(problems),
            "compare": self.compare(),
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
) -> int:
    """One game without realtime (`seed`), `rig` its scenario; scenario.json with the fixed
    fields (verdict, game_error, wall_s, details, value_rows), the report printed, the exit
    code. `arena`: played in the arena (scenarios/arena.py), the macro assists off but `keep`;
    None: the usual start. `after`: called with the game's outcome before the report (a count
    from the run's events)."""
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
    )
    if after is not None:
        after(outcome)
    results = rig.report(outcome.error)
    results.setdefault("scenario", name)
    results.setdefault("value_rows", [])
    results["game_error"] = outcome.error
    results["wall_s"] = outcome.wall_seconds
    results["details"] = str(outcome.run_dir / "scenario.json")
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[{name}] result")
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
