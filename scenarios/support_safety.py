"""support_safety: medivacs in the enemy's reach with nothing to do get out of fire (Steven,
2026-11-26; copilot/micro/behaviors/support_safety.py). The rig: scenarios/trials.py (refactor
batch 2, 2026-11-27; it was protoss_casts' CastRig, its loop kept: gap_style "next", the order
in the run's first step), played as Terran in the arena (`--race`: another race, the same
units), the copilot's micro only.

Each trial: MARINES marines hold position at the map center with MEDIVACS medivacs; ENEMY enemy
marines hold position GAP east of it. The synthetic human sends the medivacs FLY_TO east, past
the enemy (as medivacs fly ahead of an attack-move): on the way they come into the marines'
reach, ours not. Nobody is hurt, so the medivacs have nothing to heal. An idle unit without a
weapon backs off by itself when it is shot (SC2's own: the first run's medivacs did); one with
an order keeps going, and that is Steven's case.
After DURATION_S: the medivacs lost, their damage, the seconds one was in reach of an enemy
marine (its air range, edge to edge), how far the farthest ended from our marines.
--compare: support_safety on and off alternating; march is off for the game, and the micro
behaviors that would move the units (common.OTHER_MICRO); auto_group stays as configured, as on
the old rig. Checks: with it on the medivacs take clearly less damage and are out of reach
sooner, and they end near our marines (they follow them, not fly back in). value_rows: the
medivacs' damage and their seconds in reach (lower), the rows scenarios/value.py read from
`compare` before.
"""

from __future__ import annotations

from math import dist
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import OTHER_MICRO, find_pathable, life, offset, spawn
from scenarios.trials import Plan, Spec, Trial, TrialRig, alternating, run_trials

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

MARINES = 6
MEDIVACS = 2
ENEMY = 5
FLY_TO = 12.0
MOVE = AbilityId.MOVE_MOVE
HOLD = AbilityId.HOLDPOSITION_HOLD
GAP = 9.0
DURATION_S = 8.0
HOLD_AGAIN_S = 1.0
MARINE_AIR_RANGE = 5.0  # the marine's range against air (game data; the reach measure)


class SafetySpec(Spec):
    name = "support_safety"
    behavior = "support_safety"
    race = "terran"
    micro_only = True  # the arena: the copilot runs only its micro
    micro_off = (*OTHER_MICRO, "march")
    group_off = False  # auto_group as configured (the old rig left it)
    gap_style = "next"  # the old rig's loop
    duration_s = DURATION_S

    def __init__(self, plan: Plan, race: str = "terran") -> None:
        self.plan = plan
        self.race = race  # the race played; the same units (a shared micro behavior)
        self.start_life: dict[int, float] = {}
        self.in_reach: dict[int, float] = {}
        self.last_t: dict[int, float] = {}
        self.held_at = -10.0

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        await spawn(bot, UnitTypeId.MARINE, rig.center, MARINES)
        await spawn(bot, UnitTypeId.MEDIVAC, offset(rig.center, -1.0), MEDIVACS)
        enemy_at = find_pathable(bot, offset(rig.center, GAP))
        await spawn(bot, UnitTypeId.MARINE, enemy_at, ENEMY, own=False)

    def medivacs(self, bot: CopilotBot, trial: Trial) -> list:  # type: ignore[type-arg]
        return [u for u in bot.units(UnitTypeId.MEDIVAC) if u.tag in set(trial.own)]

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await self.act(rig, bot, trial, 0.0)  # the order in the run's first step (the old rig's)

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert rig.human is not None
        if not trial.own:
            marines = rig.own_new(bot, UnitTypeId.MARINE)
            meds = rig.own_new(bot, UnitTypeId.MEDIVAC)
            theirs = rig.enemy_new(bot, UnitTypeId.MARINE)
            if len(marines) == MARINES and len(meds) == MEDIVACS and len(theirs) == ENEMY:
                trial.own = [u.tag for u in [*marines, *meds]]
                trial.enemies = [u.tag for u in theirs]
                await rig.human.order([u.tag for u in marines], HOLD)
            return
        if bot.time - self.held_at >= HOLD_AGAIN_S:
            self.held_at = bot.time
            for e in bot.enemy_units(UnitTypeId.MARINE):
                if e.tag in set(trial.enemies):
                    e.hold_position()  # the opponent's unit, under debug_control_enemy
        if t < 0:
            return
        meds = self.medivacs(bot, trial)
        if trial.index not in self.start_life:
            self.start_life[trial.index] = life(meds)
            assert rig.center is not None
            await rig.human.order([m.tag for m in meds], MOVE, offset(rig.center, FLY_TO))
        dt = bot.time - self.last_t.get(trial.index, bot.time)
        self.last_t[trial.index] = bot.time
        enemies = [u for u in bot.enemy_units(UnitTypeId.MARINE) if u.tag in set(trial.enemies)]
        reached = any(
            m.distance_to(e) - m.radius - e.radius <= MARINE_AIR_RANGE
            for m in meds
            for e in enemies
        )
        if reached:
            self.in_reach[trial.index] = self.in_reach.get(trial.index, 0.0) + dt

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert rig.center is not None
        meds = self.medivacs(bot, trial)
        marines = [u for u in bot.units(UnitTypeId.MARINE) if u.tag in set(trial.own)]
        start = self.start_life.get(trial.index, life(meds))
        near = (
            min(dist((m.position.x, m.position.y), (u.position.x, u.position.y)) for u in marines)
            for m in meds
        )
        return {
            "medivacs_lost": float(MEDIVACS - len(meds)),
            "medivac_damage": round(start - life(meds), 1),
            "in_reach_s": round(self.in_reach.get(trial.index, 0.0), 1),
            "from_marines": round(max(near, default=0.0), 1) if marines else 0.0,
        }

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        on, off = rig.side("medivac_damage", True), rig.side("medivac_damage", False)
        if off is not None and (on is None or on >= off * 0.7):
            problems.append(f"medivac damage {on} with it on vs {off} off: no safer")
        a, b = rig.side("in_reach_s", True), rig.side("in_reach_s", False)
        if a is not None and b is not None and a >= b:
            problems.append(f"in reach {a} s with it on vs {b} s off")
        for t in rig.trials:
            if t.on and t.measures and t.measures["from_marines"] > 8.0:
                problems.append(f"trial {t.index + 1}: a medivac ended away from the marines")
        return problems

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [
            rig.row("medivac damage", "medivac_damage", "lower"),
            rig.row("s medivacs in reach", "in_reach_s", "lower"),
        ]


def run(
    cfg: Config,
    *,
    trials: int = 1,
    compare: bool = False,
    race: str | None = None,
    **_: object,
) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, compare=compare, race=race))


def spec(
    cfg: Config,
    *,
    trials: int = 1,
    compare: bool = False,
    race: str | None = None,
    **_: object,
) -> SafetySpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return SafetySpec(alternating(trials, compare), race or "terran")
