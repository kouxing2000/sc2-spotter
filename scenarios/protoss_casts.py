"""The Protoss cast comparisons (the first batch of casts, 2026-11-26: protoss_shield --compare,
protoss_feedback, protoss_beam, protoss_shade) on the shared trial rig, scenarios/trials.py (the
code audit's second batch, 2026-11-27). One game as Protoss on Simple64, unattended, without
realtime, in the shared arena (scenarios/arena.py: no bases, no workers, the fight in the map's
middle). With --compare the trials alternate the behavior on (auto) and off, at the same spot
with the same units, so what differs is the cast:

  each trial  spawn the spec's units (debug), give them their energy, the synthetic human's
              first orders (hold position), then the behavior's mode for the trial (on: auto,
              off: off; only from the run, so the setup is the same both ways), what a player
              does (a beam on, a shade), run `duration_s`, measure, remove what is left
  rule 3      once a game, the units are asked what they can cast now (get_available_abilities):
              the ability the behavior sends must be there (`abilities` in the report)

CastSpec is what the four share: the other micro behaviors off (OFF_BEHAVIORS: auto_join would
send the army at the enemy, kite would move it), and the other casts' modes off with every macro
mode but the one under test (the rig's `quiet`): one behavior measured. The casts are Protoss's
macro behaviors (its RaceProfile), which micro_only does not build, so a cast spec cannot set it.
Test rig only: it orders the opponent's units (under debug_control_enemy), never ours (the
synthetic human does, as the human would).

CastRig and run_spec at the end are the old rig, kept only for the shared micro scenarios still
on it (scenarios/march.py, support_safety.py: the Terran session's part of the second batch moves
them to trials.py); they go then.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from statistics import mean
from typing import TYPE_CHECKING, Any, Protocol

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import ENERGY, acquires, find_pathable, vitality
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import ArenaSetup, Plan, Spec, TrialRig, run_scenario, versus

if TYPE_CHECKING:
    from sc2.position import Point2
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

CASTS = ("auto_shield", "auto_feedback", "auto_beam", "auto_shade")
SETTLE_S = 1.0
CLEANUP_S = 1.0
OFF_BEHAVIORS = ("auto_join", "kite", "low_hp_retreat", "blink_back", "unseen_fire")
HOLD = AbilityId.HOLDPOSITION_HOLD


class CastSpec(Spec):
    """A Protoss cast's trials (the module docstring); a subclass sets name, behavior,
    duration_s and the hooks."""

    race = "protoss"
    micro_off = OFF_BEHAVIORS

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.abilities: dict[str, list[str]] = {}  # unit type -> what it can cast (rule 3)

    @staticmethod
    def own_new(rig: TrialRig, bot: CopilotBot, kind: UnitTypeId) -> list[Unit]:
        """Our units of a type made since the trial's setup."""
        return [u for u in bot.units(kind) if u.tag not in rig.known]

    @staticmethod
    def enemy_new(rig: TrialRig, bot: CopilotBot, kind: UnitTypeId) -> list[Unit]:
        return [u for u in bot.enemy_units(kind) if u.tag not in rig.enemy_known]

    async def ask_abilities(self, bot: CopilotBot, units: list[Unit]) -> None:
        """Rule 3: what these units can cast now, once a type (the report's `abilities`)."""
        units = [u for u in units if u.type_id.name not in self.abilities]
        if not units:
            return
        found = await bot.get_available_abilities(units)
        for u, abilities in zip(units, found, strict=False):
            self.abilities[u.type_id.name] = sorted(a.name for a in abilities)

    @staticmethod
    async def set_energy(bot: CopilotBot, tags: list[int], value: float) -> None:
        if tags:
            await bot.client.debug_set_unit_value(tags, ENERGY, value)

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {"abilities": self.abilities}


def life(units: list[Unit]) -> float:
    return sum(vitality(u) for u in units)


def offset(p: Point2, dx: float, dy: float = 0.0) -> Point2:
    from sc2.position import Point2

    return Point2((p.x + dx, p.y + dy))


def alternating(trials: int, compare: bool, kind: str = "") -> list[tuple[bool, str]]:
    """The old rig's plan (scenarios/trials.py's alternating is the same with `most` None)."""
    return [(True, kind), (False, kind)] * trials if compare else [(True, kind)] * trials


# ------------------------------------------------------------ the old rig (march, support_safety)
# The shared micro behaviors march and support_safety still use it (scenarios/march.py,
# support_safety.py): a spec may play another race (`race`) and turn more off (`also_off`); a
# micro behavior is switched on and off, a macro one gets its mode. A spec of a shared micro
# behavior sets `micro_only`: the copilot then runs only its micro.


@dataclass
class Trial:
    index: int
    on: bool
    kind: str = ""  # the spec's name for a variant (shade: "danger" or "safe")
    start: float = 0.0
    own: list[int] = field(default_factory=list)
    enemies: list[int] = field(default_factory=list)
    acquires: int = 0  # the behavior's leases in the trial
    measures: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class OldSpec(Protocol):
    name: str
    behavior: str
    duration_s: float
    plan: list[tuple[bool, str]]  # (on, kind) per trial

    async def setup(self, rig: CastRig, bot: CopilotBot, trial: Trial) -> None: ...

    async def act(self, rig: CastRig, bot: CopilotBot, trial: Trial, t: float) -> None: ...

    def measure(self, rig: CastRig, bot: CopilotBot, trial: Trial) -> dict[str, float]: ...

    def verdict(self, rig: CastRig) -> list[str]: ...


class CastRig:
    def __init__(self, spec: OldSpec) -> None:
        self.spec = spec
        self.trials: list[Trial] = []
        self.phase = "start"
        self.since = 0.0
        self.center: Point2 | None = None
        self.human: SyntheticHuman | None = None
        self.known: set[int] = set()
        self.enemy_known: set[int] = set()
        self.abilities: dict[str, list[str]] = {}  # unit type -> what it can cast (rule 3)
        self.finished = False
        self._baseline = 0
        # a shared micro behavior's spec: only the micro runs (the arena's games, bot.py)
        self.micro_only = bool(getattr(spec, "micro_only", False))

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        await bot.client.debug_control_enemy()
        self.center = find_pathable(bot, bot.game_info.map_center)
        for behavior in (*OFF_BEHAVIORS, *getattr(self.spec, "also_off", ())):
            if behavior in bot.copilot.behaviors:
                bot.copilot.queue_switch(behavior, False)
        for cast in CASTS:
            if bot.copilot.switches.has_mode(cast):
                bot.copilot.switches.set_mode(cast, "off")
        bot.telemetry.emit("scenario_start", scenario=self.spec.name, trials=len(self.spec.plan))

    def own_new(self, bot: CopilotBot, kind: UnitTypeId) -> list[Unit]:
        return [u for u in bot.units(kind) if u.tag not in self.known]

    def enemy_new(self, bot: CopilotBot, kind: UnitTypeId) -> list[Unit]:
        return [u for u in bot.enemy_units(kind) if u.tag not in self.enemy_known]

    async def ask_abilities(self, bot: CopilotBot, units: list[Unit]) -> None:
        """Rule 3: what these units can cast now, once a type (the report's `abilities`)."""
        units = [u for u in units if u.type_id.name not in self.abilities]
        if not units:
            return
        found = await bot.get_available_abilities(units)
        for u, abilities in zip(units, found, strict=False):
            self.abilities[u.type_id.name] = sorted(a.name for a in abilities)

    async def set_energy(self, bot: CopilotBot, tags: list[int], value: float) -> None:
        if tags:
            await bot.client.debug_set_unit_value(tags, ENERGY, value)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        spec = self.spec
        if self.phase in ("start", "next"):
            on, kind = spec.plan[len(self.trials)]
            trial = Trial(index=len(self.trials), on=on, kind=kind, start=t)
            self.trials.append(trial)
            self.switch(bot, False)  # the trial's from the run
            self.known = {u.tag for u in bot.all_own_units}
            self.enemy_known = {u.tag for u in bot.all_enemy_units}
            self._baseline = acquires(bot, spec.behavior)
            await spec.setup(self, bot, trial)
            state = "ON" if on else "off"
            print(
                f"[{spec.name}] trial {trial.index + 1}/{len(spec.plan)} {state} {kind}", flush=True
            )
            self.phase, self.since = "settle", t
            return
        trial = self.trials[-1]
        if self.phase == "settle":
            if t - self.since >= SETTLE_S:
                self.phase, self.since = "run", t
                self.switch(bot, trial.on)
            await spec.act(self, bot, trial, t - self.since if self.phase == "run" else -1.0)
            return
        if self.phase == "run":
            await spec.act(self, bot, trial, t - self.since)
            if t - self.since >= spec.duration_s:
                trial.measures = spec.measure(self, bot, trial)
                trial.acquires = acquires(bot, spec.behavior) - self._baseline
                bot.telemetry.emit("trial", **asdict(trial))
                print(f"[{spec.name}]   {trial.measures} leases {trial.acquires}", flush=True)
                leftovers = {u.tag for u in bot.all_own_units if u.tag not in self.known}
                leftovers |= {u.tag for u in bot.all_enemy_units if u.tag not in self.enemy_known}
                leftovers = {tag for tag in leftovers if not self._structure(bot, tag)}
                if leftovers:
                    await bot.client.debug_kill_unit(leftovers)
                self.phase, self.since = "cleanup", t
            return
        if self.phase == "cleanup" and t - self.since >= CLEANUP_S:
            if len(self.trials) < len(spec.plan):
                self.phase = "next"
            else:
                self.finished = True
                self.switch(bot, True)
                await bot.client.leave()

    def switch(self, bot: CopilotBot, on: bool) -> None:
        """The behavior under test on or off: its mode (macro) or its switch (micro)."""
        behavior = self.spec.behavior
        if bot.copilot.switches.has_mode(behavior):
            bot.copilot.switches.set_mode(behavior, "auto" if on else "off")
        else:
            bot.copilot.queue_switch(behavior, on)

    @staticmethod
    def _structure(bot: CopilotBot, tag: int) -> bool:
        unit = bot.all_units.find_by_tag(tag)
        return unit is not None and unit.is_structure

    def side(self, key: str, on: bool, kind: str | None = None) -> float | None:
        rows = [
            t.measures[key]
            for t in self.trials
            if t.on == on and key in t.measures and (kind is None or t.kind == kind)
        ]
        return round(mean(rows), 2) if rows else None

    def report(self, error: str | None) -> dict[str, Any]:
        spec = self.spec
        done = [t for t in self.trials if t.measures]
        keys = sorted({k for t in done for k in t.measures})
        kinds = sorted({t.kind for t in done})
        compare: dict[str, Any] = {}
        for kind in kinds:
            compare[kind or "all"] = {
                k: {"on": self.side(k, True, kind), "off": self.side(k, False, kind)} for k in keys
            }
        problems = []
        if error:
            problems.append(f"game error: {error}")
        if len(done) < len(spec.plan):
            problems.append(f"{len(done)} of {len(spec.plan)} trials finished")
        problems += spec.verdict(self)
        return {
            "scenario": spec.name,
            "behavior": spec.behavior,
            "compare": compare,
            "abilities": self.abilities,
            "verdict": "PASS" if not problems else "FAIL: " + "; ".join(problems),
            "trials": [asdict(t) for t in self.trials],
        }


def run_spec(cfg: Config, spec: OldSpec, per_trial_s: float) -> int:
    rig = CastRig(spec)
    limit = int(30 + (SETTLE_S + spec.duration_s + CLEANUP_S + per_trial_s) * len(spec.plan))
    changes = versus(getattr(spec, "race", "protoss"))
    keep = (spec.behavior,)
    return run_scenario(cfg, spec.name, rig, limit, changes, arena=ArenaSetup(), keep=keep)
