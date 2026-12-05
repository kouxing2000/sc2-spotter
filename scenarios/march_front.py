"""march_front: march's front line, on and off (Steven, 2026-12-04: "有时候机枪兵和光头在一起，
光头没有放在机枪兵的前面 ... 让 Copilot 每次自动把那些重甲的放在前面"; copilot/micro/behaviors/
march.py, the docstring's Front). On scenarios/trials.py, played in the arena, the copilot's
micro only, as `march` (so it shares t-micro's game).

Each trial: OTHERS marines stand AHEAD in front of FRONT marauders and a medivac (the marines
rallied first), WEST of the map center; ENEMY roaches hold position EAST of it, an own observer
over them (vision: they are seen and held; the march ends 12 from them as in a game). The
synthetic human attack-moves the marines, marauders and medivac at the roaches (one order,
about 30 cells). march is on in every trial; the trial's on/off is `front_first` (the rig
leaves march's switch alone: switch_at "never"). `--race protoss`: stalkers ahead of zealots
and a warp prism (the stalkers are faster: off, lead alone holds them).

At first contact (the first of ours within CONTACT of a roach: a marauder's range and the two
radii), along the march (start: their center at the order; toward the roaches):
  front_ahead  how many of the FRONT front-liners are ahead of the others' mean
  lead         the front-liners' mean minus the others' mean (cells)
  walk_s       the order to contact (s): how much the waiting costs
  not_amoving  the ground units without an attack order then (march's promise: it only sets
               the pace, every unit gets your attack-move back; the march ended at 12)
  waited       the units that waited for the front line (Marcher.let_pass)
Checks (one trial a side: on, then off, in one game): on, at least FRONT_MIN of FRONT ahead and
more than off; on, the walk at most MORE_S longer than off; on, every ground unit attack-moving
at contact; on, some unit waited (else nothing was tested); contact in every trial.
First runs (2026-12-04, seed 1): Terran 4 of 4 ahead on, 0 off, the walk +0.54 s (alone) and
+0.36 s (in t-micro's game); Protoss 4 of 4 and 0, +0.89 s.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

from dataclasses import dataclass
from statistics import mean
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from copilot.micro.behaviors.march import ATTACKS, Marcher
from scenarios.common import OTHER_MICRO, find_pathable, offset, spawn
from scenarios.trials import Plan, Spec, Trial, TrialRig, alternating, run_trials

if TYPE_CHECKING:
    from sc2.position import Point2
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

FRONT = 4  # front-liners (marauders)
OTHERS = 8  # the others (marines)
ENEMY = 2
WEST = -18.0
EAST = 14.0
AHEAD = 4.0  # the others this far in front of the front-liners
CONTACT = 7.0  # a marauder's range 6 + about the radii: it would fire now
LIMIT_S = 25.0  # the walk of ~25 cells at 3.15 is ~8 s
HOLD_AGAIN_S = 1.0
# on: the line keeps every marine 1+ behind the farthest marauder (gap 2 - slack 1), and the
# marauders' own ball is ~2 cells deep: one at its back may be level with the marines' mean
FRONT_MIN = 3.0
# the walk at most this much longer on: about the time the front line takes to cover the others'
# head start and the gap (AHEAD + front_gap = 6 cells at 3.15: 1.9 s); more is a jam
MORE_S = 2.0
ATTACK = AbilityId.ATTACK_ATTACK
FOE = UnitTypeId.ROACH


@dataclass(frozen=True)
class Army:
    front: UnitTypeId
    other: UnitTypeId
    support: UnitTypeId
    others: int  # how many of `other`


ARMIES = {
    "terran": Army(UnitTypeId.MARAUDER, UnitTypeId.MARINE, UnitTypeId.MEDIVAC, OTHERS),
    "protoss": Army(UnitTypeId.ZEALOT, UnitTypeId.STALKER, UnitTypeId.WARPPRISM, 6),
}


class MarchFrontSpec(Spec):
    name = "march_front"
    behavior = "march"
    race = "terran"
    micro_only = True  # the arena: the copilot runs only its micro
    micro_off = (*OTHER_MICRO, "support_safety")
    group_off = False  # as march: it shares t-micro's game
    gap_style = "next"
    switch_at = "never"  # march on throughout; the trial's on/off is front_first
    duration_s = LIMIT_S

    def __init__(self, plan: Plan, race: str = "terran") -> None:
        self.plan = plan
        self.race = race
        self.army = ARMIES.get(race, ARMIES["terran"])
        self.order_t: dict[int, float] = {}
        self.start_at: dict[int, tuple[float, float]] = {}
        self.direction: dict[int, tuple[float, float]] = {}
        self.contact: dict[int, dict[str, float]] = {}
        self.held_at = -10.0
        self.front_first = True  # the config's, put back at the end

    def marcher(self, bot: CopilotBot) -> Marcher:
        march = bot.copilot.behaviors["march"]
        assert isinstance(march, Marcher)
        return march

    def spot(self, bot: CopilotBot, rig: TrialRig, dx: float) -> Point2:
        assert rig.center is not None
        return find_pathable(bot, offset(rig.center, dx))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        bot.copilot.queue_switch("march", True)  # a part before may have left it off
        self.front_first = self.marcher(bot).front_first

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        self.marcher(bot).front_first = trial.on
        west, a = self.spot(bot, rig, WEST), self.army
        await spawn(bot, a.other, self.spot(bot, rig, WEST + AHEAD), a.others)
        await spawn(bot, a.front, west, FRONT)
        await spawn(bot, a.support, self.spot(bot, rig, WEST - 1.5), 1)
        await spawn(bot, FOE, self.spot(bot, rig, EAST), ENEMY, own=False)
        # vision there (as march): the roaches are seen and held; not in the order
        await spawn(bot, UnitTypeId.OBSERVER, self.spot(bot, rig, EAST + 2.0), 1)

    def mine(self, bot: CopilotBot, trial: Trial, kind: UnitTypeId) -> list[Unit]:
        tags = set(trial.own)
        return [u for u in bot.units(kind) if u.tag in tags]

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        if not trial.own:
            a = self.army
            ours = [u for k in (a.other, a.front, a.support) for u in rig.own_new(bot, k)]
            theirs = rig.enemy_new(bot, FOE)
            if len(ours) == a.others + FRONT + 1 and len(theirs) == ENEMY:
                trial.own = [u.tag for u in ours]
                trial.enemies = [u.tag for u in theirs]
        return bool(trial.own)

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.human is not None
        units = [u for u in bot.units if u.tag in set(trial.own)]
        start = (mean(u.position.x for u in units), mean(u.position.y for u in units))
        target = self.spot(bot, rig, EAST)
        dx, dy = target.x - start[0], target.y - start[1]
        n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        self.start_at[trial.index], self.direction[trial.index] = start, (dx / n, dy / n)
        self.order_t[trial.index] = bot.time
        await rig.human.order(trial.own, ATTACK, target)

    def along(self, trial: Trial, u: Unit) -> float:
        (sx, sy), (dx, dy) = self.start_at[trial.index], self.direction[trial.index]
        return float((u.position.x - sx) * dx + (u.position.y - sy) * dy)

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if bot.time - self.held_at >= HOLD_AGAIN_S:
            self.held_at = bot.time
            for e in bot.enemy_units(FOE):
                if e.tag in set(trial.enemies):
                    e.hold_position()  # the opponent's unit, under debug_control_enemy
        if t < 0 or trial.index in self.contact:
            return
        a = self.army
        front, others = self.mine(bot, trial, a.front), self.mine(bot, trial, a.other)
        foes = [e for e in bot.enemy_units(FOE) if e.tag in set(trial.enemies)]
        if not front or not others or not foes:
            return
        if min(u.distance_to(e) for u in front + others for e in foes) > CONTACT:
            return
        mean_other = mean(self.along(trial, u) for u in others)
        mean_front = mean(self.along(trial, u) for u in front)
        waited = self.marcher(bot).let_pass & set(trial.own)
        self.contact[trial.index] = {
            "front_ahead": float(sum(self.along(trial, u) > mean_other for u in front)),
            "lead": round(mean_front - mean_other, 2),
            "walk_s": round(bot.time - self.order_t[trial.index], 2),
            "not_amoving": float(sum(not _attacking(u) for u in front + others)),
            "waited": float(len(waited)),
        }

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return trial.index in self.contact

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        got = self.contact.get(trial.index)
        if got is None:
            trial.notes.append(f"no contact in {LIMIT_S} s")
            return {}
        return dict(got)

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        self.marcher(bot).front_first = self.front_first

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        missing = [t.index + 1 for t in rig.of() if "walk_s" not in t.measures]
        if missing:
            problems.append(f"no contact in trials {missing}")
        on, off = rig.side("front_ahead", True), rig.side("front_ahead", False)
        if on is None or on < FRONT_MIN:
            problems.append(f"{on} of {FRONT} front-liners ahead with it on (< {FRONT_MIN})")
        elif off is not None and on <= off:
            problems.append(f"front-liners ahead {on} on, {off} off: no better")
        walk_on, walk_off = rig.side("walk_s", True), rig.side("walk_s", False)
        if walk_on is not None and walk_off is not None and walk_on > walk_off + MORE_S:
            problems.append(f"the walk {walk_on} s on vs {walk_off} s off (> {MORE_S} s more)")
        stray = rig.side("not_amoving", True)
        if stray is not None and stray > 0:
            problems.append(f"{stray} ground units not attack-moving at contact with it on")
        waited = rig.side("waited", True)
        if waited is not None and waited < 1:
            problems.append("no unit waited for the front line with it on")
        return problems

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [
            rig.row(f"front-liners ahead of the others (of {FRONT})", "front_ahead", "higher"),
            rig.row("s from the order to contact", "walk_s", "lower"),
        ]


def _attacking(u: Unit) -> bool:
    return any(o.ability_id in ATTACKS for o in u._proto.orders)


def run(cfg: Config, *, trials: int = 1, race: str | None = None, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, race=race))


def spec(cfg: Config, *, trials: int = 1, race: str | None = None, **_: object) -> MarchFrontSpec:
    """On and off (front_first) every time: the check compares them (also a part of a group:
    scenarios/together.py)."""
    return MarchFrontSpec(alternating(trials, True), race or "terran")
