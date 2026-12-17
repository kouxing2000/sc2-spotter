"""march_hurt: march's hurt rule, on and off (Steven, 2026-12-17: "如果有血少的单位和血多的单位
在A过去的时候，永远倾向于把血少的放后面"; copilot/micro/behaviors/march.py, the docstring's Hurt;
deviation 356). On scenarios/trials.py, played in the arena, the copilot's micro only, as `march`
and `march_front` (so it shares t-micro's game).

Each trial: HEALTHY stalkers stand WEST of the map center and HURT stalkers AHEAD in front of
them (toward the enemy; `ahead_of`: WEST + AHEAD itself is not pathable on the arena's map, the
first run's hurt stood 1 cell ahead), set by debug to HURT_LIFE of their 80 life and no shields
(0.5: a 0 is not set, as lowhp found; life and shields 30 of 160: hurt, below 0.5; shields
count, as for Protoss in a game); ENEMY roaches hold position EAST of it, an own observer over
them (vision: they are seen and held; the march ends 12 from them as in a game). The synthetic
human attack-moves the 8 stalkers at the roaches (one order, about 27 cells). march is on in
every trial; the trial's on/off is `hurt_back` (the rig leaves march's switch alone: switch_at
"never"). Off, the 8 stalkers are one kind, none hurt in march's eyes: no march, the hurt walk
in front as they stood.

Along the march (start: their center at the order; toward the roaches), twice:
  mid  the healthy ones' front MID cells on from where it started (the walk)
  contact  the first of ours within CONTACT of a roach (a stalker's range 6 and the radii)
  hurt_ahead   the hurt stalkers not at least BEHIND behind the healthy ones' front
  gap          the healthy front minus the hurt ones' front (cells; < 0: a hurt one leads)
and at contact:
  walk_s       the order to contact (s): what the waiting costs
  not_amoving  the stalkers without an attack order then (march's promise: it only sets the
               pace, every unit gets your attack-move back; the march ended at 12)
  held         the hurt stalkers march held behind the healthy (Marcher.hurt_held)
and at the order (the setup): start_gap (the gap then: < 0, the hurt ahead), hurt_share (the
most life + shields of a hurt one, of 160), distance (their center to the point), marched (the
marches march started).
Checks (one trial a side: on, then off, in one game): on, no hurt stalker ahead at mid and at
contact, the gap at least GAP_MIN both times; off, the hurt ahead (else the setup tested
nothing); on, the walk at most MORE_S longer than off; on, every stalker attack-moving at
contact; on, some hurt stalker held; contact in every trial; in every trial the hurt ahead at
the order and below SHARE_MAX.
First run that passed (2026-12-17, seed 1, alone, 19.8 s wall): on, the hurt 3.96 ahead at the
order, all 3 held, 4.39 behind the healthy front mid-walk and 4.67 at contact; off, 3.95 and
4.33 ahead; the walk 4.91 s on, 3.66 s off (contact from the healthy then, 4 cells back).
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

from statistics import mean
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from copilot.micro.behaviors.march import ATTACKS, Marcher
from scenarios.common import LIFE, OTHER_MICRO, SHIELDS, find_pathable, offset, spawn
from scenarios.trials import Plan, Spec, Trial, TrialRig, alternating, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

HEALTHY = 5
HURT = 3
ENEMY = 2
WEST = -18.0
EAST = 14.0
AHEAD = 4.0  # the hurt this far in front of the healthy
HURT_LIFE = 30.0  # of a stalker's 80 life (no shields): 30 of 160, hurt (march's hurt_ratio 0.5)
SHARE_MAX = 0.5  # the hurt set below this (march's default hurt_ratio), else nothing is tested
MID = 12.0  # the healthy front this far on: the walk's sample
CONTACT = 7.5  # a stalker's range 6 + about the radii: it would fire now
LIMIT_S = 25.0  # the walk of ~30 cells at 4.13 is ~8 s
HOLD_AGAIN_S = 1.0
# behind: at least this far behind the healthy front (march holds a hurt one 3 behind it, slack
# 1 past that before it is held again: 2 at the least)
BEHIND = 1.0
GAP_MIN = 1.0
# the walk at most this much longer on: the healthy are not slowed (the hurt wait); contact comes
# from the healthy then, AHEAD (4) cells behind where the hurt stood: about 1 s at 4.13
MORE_S = 2.0
ATTACK = AbilityId.ATTACK_ATTACK
KIND = UnitTypeId.STALKER
FOE = UnitTypeId.ROACH


class MarchHurtSpec(Spec):
    name = "march_hurt"
    behavior = "march"
    race = "terran"
    micro_only = True  # the arena: the copilot runs only its micro
    micro_off = (*OTHER_MICRO, "support_safety")
    group_off = False  # as march: it shares t-micro's game
    gap_style = "next"
    switch_at = "never"  # march on throughout; the trial's on/off is hurt_back
    duration_s = LIMIT_S

    def __init__(self, plan: Plan, race: str = "terran") -> None:
        self.plan = plan
        self.race = race  # the race played; the same units
        self.hurt: dict[int, set[int]] = {}  # trial -> the hurt stalkers
        self.hurt_spot: dict[int, Point2] = {}  # trial -> where the hurt stand
        self.set_life: set[int] = set()  # trials whose hurt were set
        self.order_t: dict[int, float] = {}
        self.start_at: dict[int, tuple[float, float]] = {}
        self.direction: dict[int, tuple[float, float]] = {}
        self.healthy_start: dict[int, float] = {}  # the healthy front at the order
        self.at_order: dict[int, dict[str, float]] = {}  # the setup as ordered (its checks)
        self.marches_before: dict[int, int] = {}  # Marcher.started at the order
        self.mid: dict[int, dict[str, float]] = {}
        self.contact: dict[int, dict[str, float]] = {}
        self.held_at = -10.0
        self.hurt_back = True  # the config's, put back at the end

    def marcher(self, bot: CopilotBot) -> Marcher:
        march = bot.copilot.behaviors["march"]
        assert isinstance(march, Marcher)
        return march

    def spot(self, bot: CopilotBot, rig: TrialRig, dx: float) -> Point2:
        assert rig.center is not None
        return find_pathable(bot, offset(rig.center, dx))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        bot.copilot.queue_switch("march", True)  # a part before may have left it off
        self.hurt_back = self.marcher(bot).hurt_back

    def ahead_of(self, bot: CopilotBot, back: Point2, target: Point2) -> Point2:
        """A pathable point AHEAD from `back` toward `target`, a little to the side if need be
        (the first run's WEST + AHEAD was not pathable: find_pathable put it 1 from WEST)."""
        dx, dy = target.x - back.x, target.y - back.y
        n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        ux, uy = dx / n, dy / n
        for extra in (0.0, 1.0, 2.0):
            for side in (0.0, 1.5, -1.5, 3.0, -3.0):
                a = AHEAD + extra
                p = Point2((back.x + ux * a - uy * side, back.y + uy * a + ux * side))
                if bot.in_map_bounds(p) and bot.in_pathing_grid(p):
                    return p
        return find_pathable(bot, Point2((back.x + ux * AHEAD, back.y + uy * AHEAD)))

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        self.marcher(bot).hurt_back = trial.on
        back, target = self.spot(bot, rig, WEST), self.spot(bot, rig, EAST)
        self.hurt_spot[trial.index] = self.ahead_of(bot, back, target)
        await spawn(bot, KIND, back, HEALTHY)
        await spawn(bot, KIND, self.hurt_spot[trial.index], HURT)
        await spawn(bot, FOE, self.spot(bot, rig, EAST), ENEMY, own=False)
        # vision there (as march): the roaches are seen and held; not in the order
        await spawn(bot, UnitTypeId.OBSERVER, self.spot(bot, rig, EAST + 2.0), 1)

    def mine(self, bot: CopilotBot, trial: Trial) -> list[Unit]:
        tags = set(trial.own)
        return [u for u in bot.units(KIND) if u.tag in tags]

    def split(self, bot: CopilotBot, trial: Trial) -> tuple[list[Unit], list[Unit]]:
        """(the healthy, the hurt) of the trial's stalkers alive."""
        hurt = self.hurt.get(trial.index, set())
        units = self.mine(bot, trial)
        return [u for u in units if u.tag not in hurt], [u for u in units if u.tag in hurt]

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if bot.time - self.held_at >= HOLD_AGAIN_S:
            self.held_at = bot.time
            for e in bot.enemy_units(FOE):
                if e.tag in set(trial.enemies):
                    e.hold_position()  # the opponent's unit, under debug_control_enemy
        if t < 0:
            await self._prepare(rig, bot, trial)
            return
        if trial.index in self.contact:
            return
        healthy, hurt = self.split(bot, trial)
        if not healthy or not hurt:
            return
        front = max(self.along(trial, u) for u in healthy)
        if trial.index not in self.mid and front - self.healthy_start[trial.index] >= MID:
            self.mid[trial.index] = self.behind(trial, healthy, hurt)
        foes = [e for e in bot.enemy_units(FOE) if e.tag in set(trial.enemies)]
        if not foes or min(u.distance_to(e) for u in healthy + hurt for e in foes) > CONTACT:
            return
        held = self.marcher(bot).hurt_held & self.hurt.get(trial.index, set())
        self.contact[trial.index] = {
            **self.behind(trial, healthy, hurt),
            "walk_s": round(bot.time - self.order_t[trial.index], 2),
            "not_amoving": float(sum(not _attacking(u) for u in healthy + hurt)),
            "held": float(len(held)),
        }

    async def _prepare(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        """The settle: the trial's units once all there, then the hurt set by debug."""
        if not trial.own:
            ours = rig.own_new(bot, KIND)
            theirs = rig.enemy_new(bot, FOE)
            if len(ours) == HEALTHY + HURT and len(theirs) == ENEMY:
                trial.own = [u.tag for u in ours]
                trial.enemies = [u.tag for u in theirs]
                ahead = self.hurt_spot[trial.index]
                nearest = sorted(ours, key=lambda u: u.distance_to(ahead))
                self.hurt[trial.index] = {u.tag for u in nearest[:HURT]}
            return
        if trial.index not in self.set_life:
            self.set_life.add(trial.index)
            tags = sorted(self.hurt[trial.index])
            await bot.client.debug_set_unit_value(tags, LIFE, HURT_LIFE)
            await bot.client.debug_set_unit_value(tags, SHIELDS, 0.5)  # 0: not set (lowhp)

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        """The hurt show their life set (the debug lands a step later)."""
        if trial.index not in self.set_life:
            return False
        _, hurt = self.split(bot, trial)
        return len(hurt) == HURT and all(u.health <= HURT_LIFE + 1.0 for u in hurt)

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.human is not None
        units = self.mine(bot, trial)
        start = (mean(u.position.x for u in units), mean(u.position.y for u in units))
        target = self.spot(bot, rig, EAST)
        dx, dy = target.x - start[0], target.y - start[1]
        n = max((dx * dx + dy * dy) ** 0.5, 1e-6)
        self.start_at[trial.index], self.direction[trial.index] = start, (dx / n, dy / n)
        healthy, hurt = self.split(bot, trial)
        self.healthy_start[trial.index] = max(self.along(trial, u) for u in healthy)
        shares = [(u.health + u.shield) / (u.health_max + u.shield_max) for u in hurt]
        self.at_order[trial.index] = {
            "start_gap": self.behind(trial, healthy, hurt)["gap"],  # < 0: the hurt ahead
            "hurt_share": round(max(shares), 2),
            "distance": round(n, 1),
        }
        self.marches_before[trial.index] = self.marcher(bot).started
        self.order_t[trial.index] = bot.time
        await rig.human.order(trial.own, ATTACK, target)

    def along(self, trial: Trial, u: Unit) -> float:
        (sx, sy), (dx, dy) = self.start_at[trial.index], self.direction[trial.index]
        return float((u.position.x - sx) * dx + (u.position.y - sy) * dy)

    def behind(self, trial: Trial, healthy: list[Unit], hurt: list[Unit]) -> dict[str, float]:
        front = max(self.along(trial, u) for u in healthy)
        hurt_along = [self.along(trial, u) for u in hurt]
        return {
            "hurt_ahead": float(sum(a > front - BEHIND for a in hurt_along)),
            "gap": round(front - max(hurt_along), 2),
        }

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return trial.index in self.contact

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        got = self.contact.get(trial.index)
        if got is None:
            trial.notes.append(f"no contact in {LIMIT_S} s")
            return {}
        mid = self.mid.get(trial.index, {})
        marched = self.marcher(bot).started - self.marches_before.get(trial.index, 0)
        return {
            **got,
            **{f"mid_{k}": v for k, v in mid.items()},
            **self.at_order.get(trial.index, {}),
            "marched": float(marched),
        }

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        self.marcher(bot).hurt_back = self.hurt_back

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        missing = [t.index + 1 for t in rig.of() if "walk_s" not in t.measures]
        if missing:
            problems.append(f"no contact in trials {missing}")
        for t in rig.of():
            gap, share = t.measures.get("start_gap"), t.measures.get("hurt_share")
            if gap is not None and gap >= 0:
                problems.append(f"trial {t.index + 1}: the hurt not ahead at the order ({gap})")
            if share is not None and share >= SHARE_MAX:
                problems.append(f"trial {t.index + 1}: the hurt at {share} of their most")
        for when, prefix in (("mid-walk", "mid_"), ("at contact", "")):
            ahead = rig.side(f"{prefix}hurt_ahead", True)
            gap = rig.side(f"{prefix}gap", True)
            if ahead is None or gap is None:
                problems.append(f"no {when} sample with it on")
                continue
            if ahead > 0:
                problems.append(f"{ahead} hurt stalkers not behind the healthy {when}")
            if gap < GAP_MIN:
                problems.append(f"the hurt {gap} behind the healthy front {when} (< {GAP_MIN})")
        off = rig.side("hurt_ahead", False)
        if off is not None and off < 1:
            problems.append("off, no hurt stalker ahead: the setup tested nothing")
        walk_on, walk_off = rig.side("walk_s", True), rig.side("walk_s", False)
        if walk_on is not None and walk_off is not None and walk_on > walk_off + MORE_S:
            problems.append(f"the walk {walk_on} s on vs {walk_off} s off (> {MORE_S} s more)")
        stray = rig.side("not_amoving", True)
        if stray is not None and stray > 0:
            problems.append(f"{stray} stalkers not attack-moving at contact with it on")
        held = rig.side("held", True)
        if held is not None and held < 1:
            problems.append("no hurt stalker held with it on")
        return problems

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [
            rig.row(
                f"hurt stalkers not behind the healthy at contact (of {HURT})",
                "hurt_ahead",
                "lower",
            ),
            rig.row("the hurt behind the healthy front at contact (cells)", "gap", "higher"),
            rig.row("s from the order to contact", "walk_s", "lower"),
        ]


def _attacking(u: Unit) -> bool:
    return any(o.ability_id in ATTACKS for o in u._proto.orders)


def run(cfg: Config, *, trials: int = 1, race: str | None = None, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, race=race))


def spec(cfg: Config, *, trials: int = 1, race: str | None = None, **_: object) -> MarchHurtSpec:
    """On and off (hurt_back) every time: the check compares them (also a part of a group:
    scenarios/together.py)."""
    return MarchHurtSpec(alternating(trials, True), race or "terran")
