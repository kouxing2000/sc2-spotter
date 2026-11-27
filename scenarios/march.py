"""march: an attack-move across the map, the fast and the support units kept with the core
(Steven, 2026-11-26; copilot/micro/behaviors/march.py). The rig: scenarios/trials.py (refactor
batch 2, 2026-11-27; it was protoss_casts' CastRig, its loop kept: gap_style "next", the order
in the run's first step), played as Terran in the arena (`--race`: another race, the same
units), the copilot's micro only.

Each trial: THORS thors (the slow core), HELLIONS hellions and MEDIVACS medivacs stand WEST of
the map center; ENEMY enemy stalkers (they beat hellions alone and shoot medivacs) hold position
EAST of it (an own observer over them: vision, so they are
seen and held). The synthetic human attack-moves all of ours at them (one order, as a player
would). After DURATION_S: what we lost (marines, hellions,
medivacs), the enemy killed, the medivacs' damage, and the seconds a hellion or a medivac was
more than AHEAD in front of the thors' front (the march's own lead is 3). (Marines first: the
hellions beat the enemy marines alone, and a medivac is barely faster than a marine.)
--compare: march on and off alternating; support_safety is off for the game (one behavior
measured), and the micro behaviors that would move the units (common.OTHER_MICRO); auto_group
stays as configured, as on the old rig. Checks: with it on, the fast and support units spend
clearly less time ahead, and we lose no more. value_rows: the time ahead, the hellions lost
and the medivacs' damage (lower), the rows scenarios/value.py read from `compare` before.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import OTHER_MICRO, find_pathable, life, offset, spawn
from scenarios.trials import Plan, Spec, Trial, TrialRig, alternating, run_trials

if TYPE_CHECKING:
    from sc2.position import Point2

    from copilot.bot import CopilotBot

THORS = 3
HELLIONS = 4
MEDIVACS = 2
ENEMY = 6
WEST = -18.0
EAST = 14.0
DURATION_S = 20.0
AHEAD = 5.0
HOLD_AGAIN_S = 1.0
ATTACK = AbilityId.ATTACK_ATTACK
CORE = UnitTypeId.THOR
FOE = UnitTypeId.STALKER
KINDS = (CORE, UnitTypeId.HELLION, UnitTypeId.MEDIVAC)


class MarchSpec(Spec):
    name = "march"
    behavior = "march"
    race = "terran"
    micro_only = True  # the arena: the copilot runs only its micro
    micro_off = (*OTHER_MICRO, "support_safety")
    group_off = False  # auto_group as configured (the old rig left it)
    gap_style = "next"  # the old rig's loop
    duration_s = DURATION_S

    def __init__(self, plan: Plan, race: str = "terran") -> None:
        self.plan = plan
        self.race = race  # the race played; the same units (a shared micro behavior)
        self.ordered: set[int] = set()
        self.ahead: dict[int, float] = {}  # trial -> seconds a fast or support unit led
        self.last_t: dict[int, float] = {}
        self.held_at = -10.0
        self.med_life: dict[int, float] = {}

    def spot(self, bot: CopilotBot, rig: TrialRig, dx: float) -> Point2:
        assert rig.center is not None
        return find_pathable(bot, offset(rig.center, dx))

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        west = self.spot(bot, rig, WEST)
        await spawn(bot, CORE, west, THORS)
        await spawn(bot, UnitTypeId.HELLION, west, HELLIONS)
        await spawn(bot, UnitTypeId.MEDIVAC, west, MEDIVACS)
        await spawn(bot, FOE, self.spot(bot, rig, EAST), ENEMY, own=False)
        # vision there (32 from ours): the enemy is seen and held (the opponent's AI moves
        # unseen units away); an observer is not in the march (only the units ordered are)
        await spawn(bot, UnitTypeId.OBSERVER, self.spot(bot, rig, EAST + 2.0), 1)

    def mine(self, bot: CopilotBot, trial: Trial, kind: UnitTypeId) -> list:  # type: ignore[type-arg]
        return [u for u in bot.units(kind) if u.tag in set(trial.own)]

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await self.act(rig, bot, trial, 0.0)  # the order in the run's first step (the old rig's)

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert rig.human is not None
        if not trial.own:
            ours = [u for kind in KINDS for u in rig.own_new(bot, kind)]
            theirs = rig.enemy_new(bot, FOE)
            if len(ours) == THORS + HELLIONS + MEDIVACS and len(theirs) == ENEMY:
                trial.own = [u.tag for u in ours]
                trial.enemies = [u.tag for u in theirs]
            return
        if bot.time - self.held_at >= HOLD_AGAIN_S:
            self.held_at = bot.time
            for e in bot.enemy_units(FOE):
                if e.tag in set(trial.enemies):
                    e.hold_position()  # the opponent's unit, under debug_control_enemy
        if t < 0:
            return
        if trial.index not in self.ordered:
            self.ordered.add(trial.index)
            self.med_life[trial.index] = life(self.mine(bot, trial, UnitTypeId.MEDIVAC))
            await rig.human.order(trial.own, ATTACK, self.spot(bot, rig, EAST))
            return
        marines = self.mine(bot, trial, CORE)
        quick = self.mine(bot, trial, UnitTypeId.HELLION) + self.mine(
            bot, trial, UnitTypeId.MEDIVAC
        )
        dt = bot.time - self.last_t.get(trial.index, bot.time)
        self.last_t[trial.index] = bot.time
        if marines and quick:
            front = max(u.position.x for u in marines)
            if any(u.position.x - front > AHEAD for u in quick):
                self.ahead[trial.index] = self.ahead.get(trial.index, 0.0) + dt

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        alive = {kind: len(self.mine(bot, trial, kind)) for kind in KINDS}
        enemies = [u for u in bot.enemy_units(FOE) if u.tag in set(trial.enemies)]
        start = self.med_life.get(trial.index, 0.0)
        return {
            "thors_lost": float(THORS - alive[CORE]),
            "hellions_lost": float(HELLIONS - alive[UnitTypeId.HELLION]),
            "medivacs_lost": float(MEDIVACS - alive[UnitTypeId.MEDIVAC]),
            "medivac_damage": round(start - life(self.mine(bot, trial, UnitTypeId.MEDIVAC)), 1),
            "enemy_killed": float(ENEMY - len(enemies)),
            "ahead_s": round(self.ahead.get(trial.index, 0.0), 1),
        }

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        on, off = rig.side("ahead_s", True), rig.side("ahead_s", False)
        if off is not None and (on is None or on >= off * 0.7):
            problems.append(f"ahead {on} s with it on vs {off} s off: not kept together")
        for key in ("hellions_lost", "medivacs_lost"):
            a, b = rig.side(key, True), rig.side(key, False)
            if a is not None and b is not None and a > b + 0.5:
                problems.append(f"{key} {a} with it on vs {b} off")
        on_trials = [t for t in rig.trials if t.on and t.measures]
        if on_trials and not any(t.acquires for t in on_trials):
            problems.append("march never held a unit")
        return problems

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [
            rig.row("s fast/support units ahead", "ahead_s", "lower"),
            rig.row(f"hellions lost (of {HELLIONS})", "hellions_lost", "lower"),
            rig.row("medivac damage", "medivac_damage", "lower"),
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
) -> MarchSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return MarchSpec(alternating(trials, compare), race or "terran")
