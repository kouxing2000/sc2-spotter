"""zerg_home: a fight at our own hatchery (Steven, 2026-12-08: "我的虫族女王离得很近都不主动参加
战斗", "附近兵自动加入附近战斗……女王应该也属于其中一种兵种啊"; docs/progress.md deviations
220-223, 231). auto_join takes the idle queens into a fight at home, defends there also when its
weighing says losing (nobody held back, no "too many enemies" notice), and auto_creep sends no
queen to place a tumor while the fight lasts. Queens go by the game's creep (Steven 2026-12-08/
09: "她和敌人都在菌毯上"; deviation 231): an enemy just off creep is not chased; a queen beyond
12 from the hatchery (the old rule's limit) joins against an enemy on a tumor's creep. Plays Zerg
on Simple64, unattended, not realtime, seed 1; well under a minute of wall time.

The field: scenarios/arena.py's Clearing with `our_home` (our hatchery at our start and its
creep stay, every other unit dies), the map shown. Only auto_join (micro) and auto_creep (macro)
are on: MICRO_OFF but auto_join, unseen_fire off, every other macro mode off, the coach off.
Before the trials our hatchery's creep is measured (how far it reaches from H: `creep` in the
report).

Each trial at our hatchery H; u is the way from H to the enemy's spot (ENEMY_GAP from H toward
the map's middle, on H's level):
  setup   auto_creep's mode off (no tumor trip before the trial's own start), H's life full;
          ours spawned (even, losing, quiet): 2 queens FRONT_AHEAD along u and FRONT_SIDE to
          either side, 2 roaches ROACH_AHEAD along u, 1 queen BACK_DISTANCE behind H (a creep
          queen: QueenRoles makes the one nearest H the inject queen); edge and spread: below
  settle  every queen's energy 0.5, until the game shows it (below LOW_ENERGY)
  start   auto_creep's mode back on (nothing to do yet: no energy; not spread); the enemy at its
          spot (the opponent's units, under debug_control_enemy), attack-moving H every step
  run     even, losing, quiet: the step the enemy is first seen, every queen's energy ENERGY
          (a tumor's 25 and more): from then on auto_creep would send a creep queen to a tumor
          but for the fight
Kinds:
  even    EVEN_LINGS zerglings (150 against our 550: a queen is 175 in the game data): auto_join
          takes at least 2 queens, no tumor trip. The queens auto_join sent walk back to where
          they stood once the lings are gone (noted, not checked: a queen that fought where she
          stood has no walk back)
  losing  LOSING_ROACHES roaches (1200 against our 550, below hold_below 0.7): at least 2 of
          ours still joined, auto_join's "sent into losing fights at home" counted, nobody held
          back, no notice; no tumor trip, and auto_creep counted the back queen it held
          (gave_way): she stands beyond join_radius of the fight and safe_distance of the enemy
  edge    the hatchery's creep alone (before spread's tumor): one enemy roach EDGE_OUT beyond
          the creep's edge (on H's level, within EDGE_MAX of H: inside home_types_radius, so only
          the creep keeps her), on hold position; an overlord of ours over it (the fight: an
          enemy within fight_range of ours); one queen on creep EDGE_QUEEN from it (beyond her
          own reach, within join_radius and weigh_radius: the weighing is not losing): auto_join
          does not send her (counted: off_creep), she stays where she stood, on creep
  quiet   no enemy: auto_creep sends a creep queen to a tumor (the control: they could go)
  spread  w: the way from H along which H's level reaches farthest. In the settle a queen of
          ours (the synthetic human's order, as you would) places a creep tumor TUMOR_IN inside
          the hatchery's creep along w; once its creep covers both spots below (at most
          CREEP_WAIT_S; how long it took is reported) she dies and the trial's queen spawns
          SPREAD_QUEEN from H (beyond the 12 that was the rule), SPREAD_GAP from the enemy's
          spot (within fight_range, beyond her reach); SPREAD_LINGS zerglings at SPREAD_ENEMY
          from H along w (beyond the hatchery's creep, on the tumor's, within home_types_radius),
          attack-moving H: auto_join sends her. auto_creep stays off in this run: its walk home
          (beyond home_distance + home_slack, 8, of a hatchery) would take her first
PASS: every trial ok (an aborted trial fails: its spots or its tumor did not come out).
auto_join is on in every trial (switch_at "never"): no on/off, no value rows. A spec of
scenarios/trials.py's rig; first in config/suites.yaml's z-arena group (`needs_start`: our town
hall at our start).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from copilot.micro.behaviors.auto_join import LOSING, AutoJoin
from copilot.races.zerg_creep import AutoCreep
from scenarios.arena import Clearing
from scenarios.common import player, set_mode
from scenarios.trials import Spec, Trial, TrialRig, run_trials
from scenarios.zerg_common import MICRO_OFF

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

QUEEN, ROACH, LING = UnitTypeId.QUEEN, UnitTypeId.ROACH, UnitTypeId.ZERGLING
OVERLORD = UnitTypeId.OVERLORD
KINDS = ("even", "losing", "edge", "quiet", "spread")
EVEN_LINGS, LOSING_ROACHES = 6, 12
OWN_ROACHES = 2
ENEMY_GAP = 11.0  # from H: within auto_join's home_radius (16), on H's creep
FRONT_AHEAD, FRONT_SIDE = 4.0, 3.0  # the 2 front queens: about 7.6 from the enemy (fight_range 8)
ROACH_AHEAD = 4.5
BACK_DISTANCE = 7.0  # the back queen: behind H, on its creep (best)
BACK_DISTANCES = (5.5, 6.0, 6.5, 7.0, 7.5, 8.0, 8.5)  # tried
BACK_FROM_ENEMY = 15.0  # ... at least this far from the enemy's spot (beyond join_radius 12)
KEEP_OFF = 0.75  # a queen's spot: this far beyond minerals, geysers, our keeper depot
# deviation 231: the edge and spread trials
WAYS = range(0, 360, 15)  # the ways from H looked at (degrees off u)
CREEP_STEP = 0.5  # a walk out from H, looking for creep's edge...
OUTSIDE_H = 4.0  # ...from here (a hatchery's radius is 2.75)
MOST = 25.0  # ...to here at most
EDGE_OUT = 1.5  # the edge enemy beyond the creep's edge
EDGE_MAX = 19.0  # ...at most this far from H (within home_types_radius: not the cap's doing)
EDGE_QUEEN = (9.0, 9.5, 8.5)  # the edge queen from it: within weigh_radius 10, beyond her reach
EDGE_S = 3.0  # edge: after the enemy was first seen
STAY = 1.5  # the edge queen ends this close to where she stood
SPREAD_ENEMY = 19.0  # from H along w: within home_types_radius (20)
SPREAD_QUEEN = 13.0  # from H: beyond the 12 that was the rule
SPREAD_GAP = (7.3, 7.9)  # her distance to the enemy's spot: within fight_range 8, beyond reach
SPREAD_LINGS = 2
SPREAD_S = 3.0  # spread: after the enemy was first seen
TUMOR_IN = (2.0, 2.5, 3.0, 3.5, 4.0)  # the tumor: this far inside the hatchery's creep along w
TUMOR_KEEP_OFF = 2.0  # ...this far beyond minerals, geysers, structures
TUMOR_QUEEN_GAP = 1.5  # the queen that places it spawns this far from it, toward H
TUMOR_ENERGY = 50.0
ORDER_WAIT_S = 5.0  # at most, for the tumor queen and her energy
CREEP_WAIT_S = 60.0  # at most, for the tumor's creep at the spread spots
ENERGY = 50.0
LOW_ENERGY = 10.0  # the settle: every queen below this (set to 0.5) before the start
ENERGY_ID, LIFE_ID = 1, 2  # debug_set_unit_value
SETTLE_S = 1.0
RUN_S = 12.0  # at most
AFTER_S = 3.0  # even: after the lings are gone (the queens' walk back)
LOSING_S = 5.0  # losing: after the enemy was first seen
CLEANUP_S = 1.0
SPAWN_RADIUS = 4.0  # a group's units are the new ones this close to its spot
CREEP_KEYS = ("queen_sent", "spare_sent", "gave_way", "fight_walks")
JOIN_KEYS = ("home", "queens", "back", "held", "off_creep")
SINGLE = ("edge", "spread")  # one queen, no roaches of ours


@dataclass
class HomeTrial(Trial):
    queens: list[int] = field(default_factory=list)  # the front ones first, the back one last
    back: int | None = None  # the queen behind H
    roaches: list[int] = field(default_factory=list)
    joined: list[int] = field(default_factory=list)  # ours auto_join leased in the run
    held: list[int] = field(default_factory=list)  # ours a losing fight kept out (none at home)
    odds: list[str] = field(default_factory=list)  # auto_join's weighing, as it went
    creep: dict[str, int] = field(default_factory=dict)  # auto_creep's counts in the run
    join: dict[str, int] = field(default_factory=dict)  # auto_join's counts in the run
    noticed: bool = False  # auto_join wanted its "too many enemies" notice in the run
    seen_at: float | None = None  # run seconds: the enemy first seen
    gone_at: float | None = None  # ... and all of it dead
    # edge and spread: the queen where she stood at the start, from H, on creep; the end
    queen_at: list[float] = field(default_factory=list)
    queen_from_hall: float | None = None
    queen_on_creep: bool | None = None
    queen_end: list[float] = field(default_factory=list)
    queen_end_on_creep: bool | None = None
    enemy_on_creep: bool | None = None  # the enemy's spot when first seen
    # spread's settle: tumor_queen, tumor_order, spreading, queen, "" (the usual settle)
    stage: str = ""
    stage_at: float = 0.0
    tumor_queen: int | None = None
    tumor_creep_s: float | None = None  # the tumor's order to its creep at both spots
    checks: dict[str, bool] = field(default_factory=dict)
    ok: bool = False


def _turned(u: tuple[float, float], degrees: float) -> tuple[float, float]:
    a = math.radians(degrees)
    return (u[0] * math.cos(a) - u[1] * math.sin(a), u[0] * math.sin(a) + u[1] * math.cos(a))


def _p(p: Point2) -> list[float]:
    return [round(p.x, 1), round(p.y, 1)]


class HomeSpec(Spec):
    """The scenario on scenarios/trials.py's rig (the module docstring)."""

    name = "zerg_home"
    behavior = "auto_join"
    race = "zerg"
    trial_type = HomeTrial
    switch_at = "never"
    settle_s = SETTLE_S  # and ready(): every queen's energy at 0
    cleanup_s = CLEANUP_S
    duration_s = RUN_S
    keep = ("auto_creep",)
    micro_off = (*(b for b in MICRO_OFF if b != "auto_join"), "unseen_fire")
    arena = None  # the spec's own Clearing: our hatchery and its creep stay
    needs_start = True  # our town hall at our start: first in a group

    def __init__(self, trials: int = 1) -> None:
        self.plan = [(True, kind) for _ in range(trials) for kind in KINDS]
        self.field = Clearing(keep_map=True, our_home=True)
        self.hall: int | None = None
        self.home = self.enemy_spot = self.roach_spot = self.back_spot = Point2((0.0, 0.0))
        self.front: tuple[Point2, Point2] = (self.home, self.home)
        self.level = 0.0
        self.u: tuple[float, float] = (1.0, 0.0)  # H toward the enemy's spot
        self.tumor = self.spread_queen = self.spread_enemy = self.home
        self.edge_enemy = self.edge_queen = self.home
        self.creep_facts: dict[str, Any] = {}
        self.notes: list[str] = []
        self._creep0: dict[str, int] = {}
        self._join0: dict[str, int] = {}
        self._noticed0: int | None = None
        self._charged = False  # the queens' energy given in this run

    def game_limit_s(self) -> int:
        """The rig's, and the wait for spread's tumor."""
        spreads = sum(1 for _, kind in self.plan if kind == "spread")
        return super().game_limit_s() + spreads * int(2 * ORDER_WAIT_S + CREEP_WAIT_S)

    # ------------------------------------------------------------ the field

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        await self.field.start(bot)

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        if not await self.field.step(bot, camera=bot.start_location):
            return False
        if self.field.note:
            self.notes.append(self.field.note)
        self._places(bot)
        return True

    def _fits(self, bot: CopilotBot, p: Point2) -> bool:
        return bool(
            bot.in_map_bounds(p)
            and bot.in_pathing_grid(p)
            and bot.get_terrain_height(p) == self.level
        )

    def _at(self, u: tuple[float, float], d: float, origin: Point2 | None = None) -> Point2:
        o = origin if origin is not None else self.home
        return Point2((o.x + u[0] * d, o.y + u[1] * d))

    def _reach(self, bot: CopilotBot, v: tuple[float, float], most: float = MOST) -> float:
        """How far from H along v the creep goes on H's level: the first spot off creep, or
        not on the level (a cliff, a mineral), from just outside H."""
        r = OUTSIDE_H
        while r < most:
            p = self._at(v, r)
            if not self._fits(bot, p) or not bot.has_creep(p):
                return r
            r += CREEP_STEP
        return most

    def _level(self, bot: CopilotBot, v: tuple[float, float]) -> float:
        """How far from H along v the ground stays on H's level (pathable)."""
        r = OUTSIDE_H
        while r < MOST and self._fits(bot, self._at(v, r)):
            r += CREEP_STEP
        return r

    @staticmethod
    def _blockers(bot: CopilotBot, but: int | None = None) -> list[Unit]:
        found = [*bot.mineral_field, *bot.vespene_geyser, *bot.structures]
        return [b for b in found if b.tag != but]

    def _places(self, bot: CopilotBot) -> None:
        """Our hatchery, the enemy's spot (ENEMY_GAP toward the middle on H's level, turned
        if need be), the front spots along that way and the back queen's spot behind H; H's
        creep measured."""
        start = bot.start_location
        halls = [s for s in bot.townhalls if s.distance_to(start) < 3]
        if not halls:
            raise RuntimeError("no hatchery of ours at our start after the clear")
        hall = halls[0]
        self.hall, h = hall.tag, hall.position
        self.home = h
        self.level = bot.get_terrain_height(h)
        middle = bot.game_info.map_center
        norm = h.distance_to(middle) or 1.0
        toward = ((middle.x - h.x) / norm, (middle.y - h.y) / norm)
        way = next(
            (
                (_turned(toward, turn), d)
                for d in (ENEMY_GAP, ENEMY_GAP - 1, ENEMY_GAP - 2, ENEMY_GAP - 3)
                for turn in (0, 20, -20, 40, -40)
                if self._fits(bot, self._at(_turned(toward, turn), d))
            ),
            None,
        )
        if way is None:
            raise RuntimeError(f"no spot on our main's level {ENEMY_GAP:.0f} toward the middle")
        u, gap = way
        self.u = u
        if gap != ENEMY_GAP:
            self.notes.append(f"the enemy's spot {gap:.0f} from our hatchery, not {ENEMY_GAP:.0f}")
        self.enemy_spot = self._at(u, gap)
        across = (-u[1], u[0])

        def front(side: float) -> Point2:
            return Point2(
                (
                    h.x + u[0] * FRONT_AHEAD + across[0] * side,
                    h.y + u[1] * FRONT_AHEAD + across[1] * side,
                )
            )

        self.front = (front(FRONT_SIDE), front(-FRONT_SIDE))
        self.roach_spot = self._at(u, ROACH_AHEAD)
        blockers = self._blockers(bot, hall.tag)
        why: dict[str, int] = {"ground": 0, "creep": 0, "blocked": 0, "near the enemy": 0}
        spots: list[tuple[float, float, Point2]] = []
        for turn in range(90, 271, 10):  # behind H: 90 to 270 degrees off the enemy's way
            for d in BACK_DISTANCES:
                p = self._at(_turned(u, turn), d)
                gap_back = p.distance_to(self.enemy_spot)
                if not self._fits(bot, p):
                    why["ground"] += 1
                elif not bot.has_creep(p):
                    why["creep"] += 1
                elif any(b.distance_to(p) < b.radius + KEEP_OFF for b in blockers):
                    why["blocked"] += 1
                elif gap_back < BACK_FROM_ENEMY:
                    why["near the enemy"] += 1
                else:
                    spots.append((-gap_back, abs(d - BACK_DISTANCE), p))
        if not spots:
            raise RuntimeError(f"no spot behind our hatchery for the back queen: {why}")
        back = min(spots)[2]  # the farthest from the enemy
        self.back_spot = back
        self._measure_creep(bot)
        print(
            f"[zerg_home] hatchery at {_p(h)}, enemy spot {_p(self.enemy_spot)} ({gap:.0f} away), "
            f"front {_p(self.front[0])} {_p(self.front[1])}, roaches {_p(self.roach_spot)}, "
            f"back queen {_p(back)} ({back.distance_to(self.enemy_spot):.1f} from the enemy); "
            f"H's creep {self.creep_facts}",
            flush=True,
        )

    def _measure_creep(self, bot: CopilotBot) -> None:
        """How far H's creep reaches before any tumor (the report's creep): the farthest creep
        cell within MOST of H; along the ways from H, where the creep ends (on H's level) and
        where the level ends."""
        import numpy as np

        grid = bot.state.creep.data_numpy  # [y, x]
        h, r = self.home, int(MOST)
        x0, y0 = max(int(h.x) - r, 0), max(int(h.y) - r, 0)
        window = grid[y0 : int(h.y) + r + 1, x0 : int(h.x) + r + 1]
        ys, xs = np.nonzero(window)
        far = np.hypot(xs + x0 + 0.5 - h.x, ys + y0 + 0.5 - h.y)
        far = far[far <= MOST]
        ways = {
            a: (self._reach(bot, _turned(self.u, a)), self._level(bot, _turned(self.u, a)))
            for a in WAYS
        }
        open_ways = [c for c, level in ways.values() if level > c]  # creep ends before a cliff
        self.creep_facts.update(
            {
                "hall_creep_max": round(float(far.max()), 1) if len(far) else None,
                "hall_creep_open_ways": [min(open_ways), max(open_ways)] if open_ways else None,
                "ways": {a: list(v) for a, v in ways.items()},
            }
        )

    # ------------------------------------------------------------ edge and spread spots

    def _edge_places(self, bot: CopilotBot) -> bool:
        """A way from H where the creep ends on H's level within EDGE_MAX: the enemy EDGE_OUT
        beyond the edge, off creep; its queen EDGE_QUEEN from it, on creep (as the creep is
        now: a spread trial's tumor before may have covered the last one's)."""
        for a in WAYS:
            v = _turned(self.u, a)
            edge = self._reach(bot, v, EDGE_MAX)
            enemy = self._at(v, edge + EDGE_OUT)
            if edge >= EDGE_MAX or enemy.distance_to(self.home) > EDGE_MAX:
                continue
            if not self._fits(bot, self._at(v, edge)) or not self._fits(bot, enemy):
                continue  # a cliff, not creep's edge
            if bot.has_creep(enemy):
                continue
            queen = self._edge_queen(bot, enemy)
            if queen is None:
                continue
            self.edge_enemy, self.edge_queen = enemy, queen
            self.creep_facts["edge"] = {"way": a, "creep_ends": edge}
            return True
        return False

    def _edge_queen(self, bot: CopilotBot, enemy: Point2) -> Point2 | None:
        """On creep, on H's level, EDGE_QUEEN from the enemy (toward H first), 5 to 18 from
        H, not on a building or a mineral."""
        blockers = self._blockers(bot)
        d0 = enemy.distance_to(self.home) or 1.0
        to_h = ((self.home.x - enemy.x) / d0, (self.home.y - enemy.y) / d0)
        for d in EDGE_QUEEN:
            for turn in (0, 15, -15, 30, -30, 45, -45, 60, -60, 75, -75, 90, -90):
                p = self._at(_turned(to_h, turn), d, enemy)
                if not (5.0 <= p.distance_to(self.home) <= 18.0):
                    continue
                if not self._fits(bot, p) or not bot.has_creep(p):
                    continue
                if any(b.distance_to(p) < b.radius + KEEP_OFF for b in blockers):
                    continue
                return p
        return None

    def _spread_places(self, bot: CopilotBot) -> bool:
        """w: the way from H on whose level SPREAD_ENEMY fits and is off creep (the farthest
        level first); the tumor TUMOR_IN inside the creep's end along w (placeable, clear of
        buildings and minerals); the enemy SPREAD_ENEMY along w; the queen SPREAD_QUEEN from H
        and SPREAD_GAP from the enemy, on H's level."""
        ways = []
        for a in WAYS:
            w = _turned(self.u, a)
            level = self._level(bot, w)
            if level > SPREAD_ENEMY + 1.0:
                ways.append((-level, a, w))
        blockers = self._blockers(bot)
        for _, a, w in sorted(ways):
            enemy = self._at(w, SPREAD_ENEMY)
            if bot.has_creep(enemy):
                continue  # on creep already: not the tumor's
            creep = self._reach(bot, w)
            tumor = next(
                (
                    p
                    for inside in TUMOR_IN
                    for p in [self._at(w, creep - inside)]
                    if bot.has_creep(p)
                    and bot.in_placement_grid(p)
                    and self._fits(bot, p)
                    and not any(b.distance_to(p) < b.radius + TUMOR_KEEP_OFF for b in blockers)
                ),
                None,
            )
            if tumor is None:
                continue
            queen = self._spread_queen(bot, w, enemy)
            if queen is None:
                continue
            self.tumor, self.spread_enemy, self.spread_queen = tumor, enemy, queen
            self.creep_facts["spread"] = {"way": a, "hall_creep_ends": creep}
            return True
        return False

    def _spread_queen(
        self, bot: CopilotBot, w: tuple[float, float], enemy: Point2
    ) -> Point2 | None:
        """SPREAD_QUEEN from H, turned off w until SPREAD_GAP from the enemy, on H's level."""
        low, high = SPREAD_GAP
        for turn in range(0, 61, 2):
            for side in (turn, -turn):
                p = self._at(_turned(w, side), SPREAD_QUEEN)
                if low <= p.distance_to(enemy) <= high and self._fits(bot, p):
                    return p
        return None

    # ------------------------------------------------------------ the counts

    @staticmethod
    def _join(bot: CopilotBot) -> AutoJoin:
        join = bot.copilot.behaviors["auto_join"]
        assert isinstance(join, AutoJoin)
        return join

    @staticmethod
    def _creep(bot: CopilotBot) -> dict[str, int]:
        creep = bot.copilot.behaviors["auto_creep"]
        assert isinstance(creep, AutoCreep)
        report = creep.report()
        return {key: int(report.get(key, 0)) for key in CREEP_KEYS}

    def _join_stats(self, bot: CopilotBot) -> dict[str, int]:
        stats = self._join(bot).stats
        return {key: int(stats.get(key, 0)) for key in JOIN_KEYS}

    # ------------------------------------------------------------ a trial

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, HomeTrial)
        set_mode(bot, "auto_creep", False)
        self._charged = False
        hall = bot.structures.find_by_tag(self.hall) if self.hall is not None else None
        if hall is not None and hall.health < hall.health_max:
            await bot.client.debug_set_unit_value([hall.tag], LIFE_ID, hall.health_max)
        me = player(bot.player_id)
        if trial.kind == "edge":
            if not self._edge_places(bot):
                rig.abort(trial, "no creep edge on our main's level")
                return
            units = [(QUEEN, 1, self.edge_queen, me), (OVERLORD, 1, self.edge_enemy, me)]
            print(
                f"[zerg_home] edge: enemy {_p(self.edge_enemy)} "
                f"({self.edge_enemy.distance_to(self.home):.1f} from H), queen "
                f"{_p(self.edge_queen)} ({self.edge_queen.distance_to(self.edge_enemy):.1f} "
                f"from it); {self.creep_facts.get('edge')}",
                flush=True,
            )
        elif trial.kind == "spread":
            if not self._spread_places(bot):
                rig.abort(trial, "no way from our hatchery for the tumor and the spread spots")
                return
            trial.stage, trial.stage_at = "tumor_queen", bot.time
            units = [(QUEEN, 1, self.tumor.towards(self.home, TUMOR_QUEEN_GAP), me)]
            print(
                f"[zerg_home] spread: tumor {_p(self.tumor)} "
                f"({self.tumor.distance_to(self.home):.1f} from H), queen "
                f"{_p(self.spread_queen)} ({self.spread_queen.distance_to(self.home):.1f} from "
                f"H, {self.spread_queen.distance_to(self.spread_enemy):.1f} from the enemy), "
                f"enemy {_p(self.spread_enemy)}; {self.creep_facts.get('spread')}",
                flush=True,
            )
        else:
            units = [
                (QUEEN, 1, self.front[0], me),
                (QUEEN, 1, self.front[1], me),
                (QUEEN, 1, self.back_spot, me),
                (ROACH, OWN_ROACHES, self.roach_spot, me),
            ]
        await bot.client.debug_create_unit(units)

    def _new(self, rig: TrialRig, bot: CopilotBot, kind: UnitTypeId) -> list[Unit]:
        return [u for u in bot.units(kind) if u.tag not in rig.known]

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, HomeTrial)
        if t < 0:
            await self._settle(rig, bot, trial)
        else:
            await self._run(rig, bot, trial, t)

    async def _tumor(self, rig: TrialRig, bot: CopilotBot, trial: HomeTrial) -> None:
        """spread's settle (module docstring): the tumor, its creep, then the trial's queen."""
        waited = bot.time - trial.stage_at
        if trial.stage == "tumor_queen":
            queens = self._new(rig, bot, QUEEN)
            if not queens:
                if waited >= ORDER_WAIT_S:
                    rig.abort(trial, "no queen for the tumor")
                return
            trial.tumor_queen = queens[0].tag
            await bot.client.debug_set_unit_value([queens[0].tag], ENERGY_ID, TUMOR_ENERGY)
            trial.stage, trial.stage_at = "tumor_order", bot.time
        elif trial.stage == "tumor_order":
            caster = bot.units.find_by_tag(trial.tumor_queen) if trial.tumor_queen else None
            if caster is None or caster.energy < 25:
                if waited >= ORDER_WAIT_S:
                    rig.abort(trial, "the tumor queen without energy")
                return
            assert rig.human is not None
            await rig.human.order([caster.tag], AbilityId.BUILD_CREEPTUMOR_QUEEN, self.tumor)
            trial.stage, trial.stage_at = "spreading", bot.time
        elif trial.stage == "spreading":
            covered = bot.has_creep(self.spread_queen) and bot.has_creep(self.spread_enemy)
            if not covered:
                if waited >= CREEP_WAIT_S:
                    rig.abort(trial, f"no creep at the spread spots {CREEP_WAIT_S:.0f} s on")
                return
            trial.tumor_creep_s = round(waited, 1)
            if trial.tumor_queen is not None:
                await bot.client.debug_kill_unit([trial.tumor_queen])
            me = player(bot.player_id)
            await bot.client.debug_create_unit([(QUEEN, 1, self.spread_queen, me)])
            trial.stage = "queen"
        else:  # "queen": the usual settle from the next step, the tumor queen left out
            trial.stage = ""

    async def _settle(self, rig: TrialRig, bot: CopilotBot, trial: HomeTrial) -> None:
        if trial.stage:
            await self._tumor(rig, bot, trial)
            return
        if trial.queens:
            return
        queens = [q for q in self._new(rig, bot, QUEEN) if q.tag != trial.tumor_queen]
        roaches = self._new(rig, bot, ROACH)
        single = trial.kind in SINGLE
        if len(queens) < (1 if single else 3) or len(roaches) < (0 if single else OWN_ROACHES):
            return
        if single:
            queen = queens[0]
            trial.queens = [queen.tag]
            trial.queen_at = _p(queen.position)
            trial.queen_from_hall = round(queen.distance_to(self.home), 1)
            trial.queen_on_creep = bool(bot.has_creep(queen.position))
        else:
            back = min(queens, key=lambda q: q.distance_to(self.back_spot))
            trial.back = back.tag
            trial.queens = [*sorted(q.tag for q in queens if q.tag != back.tag), back.tag]
            trial.roaches = sorted(r.tag for r in roaches)
        trial.own = sorted([*trial.queens, *trial.roaches])
        # 0.5: the game ignores a debug value of exactly 0 (scenarios/lowhp.py)
        await bot.client.debug_set_unit_value(trial.queens, ENERGY_ID, 0.5)

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, HomeTrial)
        if not trial.queens:
            return False
        queens = [q for q in bot.units(QUEEN) if q.tag in set(trial.queens)]
        # below a tumor's 25 (auto_creep has nothing to send at the start); the energy grows
        low = all(q.energy < LOW_ENERGY for q in queens)
        return len(queens) == len(trial.queens) and low

    def _enemy(self, kind: str) -> tuple[UnitTypeId, int, Point2]:
        """The kind's enemy: what, how many, where."""
        if kind == "even":
            return LING, EVEN_LINGS, self.enemy_spot
        if kind == "losing":
            return ROACH, LOSING_ROACHES, self.enemy_spot
        if kind == "edge":
            return ROACH, 1, self.edge_enemy
        return LING, SPREAD_LINGS, self.spread_enemy

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        # spread: auto_creep stays off. Its walk home (home_distance + home_slack, 8) would take
        # a creep queen waiting for energy 13 from H at once (run 2026-12-09: fight_walks 1,
        # auto_join never saw her idle); the trial is auto_join's
        set_mode(bot, "auto_creep", trial.kind != "spread")
        self._creep0 = self._creep(bot)
        self._join0 = self._join_stats(bot)
        self._noticed0 = self._join(bot)._noticed_at
        if trial.kind != "quiet":
            kind, many, spot = self._enemy(trial.kind)
            await bot.client.debug_create_unit([(kind, many, spot, player(3 - bot.player_id))])

    async def _run(self, rig: TrialRig, bot: CopilotBot, trial: HomeTrial, t: float) -> None:
        if trial.kind != "quiet" and not trial.enemies:
            kind, _, spot = self._enemy(trial.kind)
            foes = [
                e
                for e in bot.enemy_units(kind)
                if e.tag not in rig.enemy_known and e.distance_to(spot) <= SPAWN_RADIUS
            ]
            if not foes:
                return
            trial.enemies = sorted(e.tag for e in foes)
            trial.seen_at = round(t, 2)
            trial.enemy_on_creep = any(bot.has_creep(e.position) for e in foes)
            if trial.kind == "edge":
                for e in foes:
                    e(AbilityId.HOLDPOSITION_HOLD)  # the opponent's, under debug_control_enemy
        if not self._charged and trial.kind not in SINGLE:
            # the queens' energy: auto_creep would go now, but for the fight
            self._charged = True
            await bot.client.debug_set_unit_value(trial.queens, ENERGY_ID, ENERGY)
        theirs = set(trial.enemies)
        alive = [e for e in bot.enemy_units if e.tag in theirs]
        if trial.kind != "edge":
            for e in alive:
                e.attack(self.home)  # the opponent's unit, under debug_control_enemy
        if trial.enemies and not alive and trial.gone_at is None:
            trial.gone_at = round(t, 2)
        ours = set(trial.own)
        leased = {
            tag
            for tag, lease in bot.copilot.manager.leases.items()
            if lease.behavior == "auto_join" and tag in ours
        }
        trial.joined = sorted(set(trial.joined) | leased)
        join = self._join(bot)
        trial.held = sorted(set(trial.held) | (join.held_tags & ours))
        for odds in join.odds if trial.enemies else ():  # the last fight's wait forget_s
            line = f"{odds.state} {odds.ours:.0f} vs {odds.theirs:.0f}" + (
                " at home" if odds.home else ""
            )
            if not trial.odds or trial.odds[-1] != line:
                trial.odds.append(line)
        now = self._creep(bot)
        trial.creep = {key: now[key] - self._creep0.get(key, 0) for key in CREEP_KEYS}

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, HomeTrial)
        if trial.kind == "quiet":
            return trial.creep.get("queen_sent", 0) >= 1
        if trial.kind == "even":
            return trial.gone_at is not None and t - trial.gone_at >= AFTER_S
        wait = {"losing": LOSING_S, "edge": EDGE_S, "spread": SPREAD_S}[trial.kind]
        return trial.seen_at is not None and t - trial.seen_at >= wait

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, HomeTrial)
        now = self._join_stats(bot)
        trial.join = {key: now[key] - self._join0.get(key, 0) for key in JOIN_KEYS}
        trial.noticed = self._join(bot)._noticed_at != self._noticed0
        creep, joined = trial.creep, set(trial.joined)
        queens_joined = len(joined & set(trial.queens))
        tumors = creep.get("queen_sent", 0) + creep.get("spare_sent", 0)
        if trial.kind in SINGLE:
            checks = self._single_checks(bot, trial)
        else:
            checks = {"units": len(trial.queens) == 3 and len(trial.roaches) == OWN_ROACHES}
        if trial.kind == "quiet":
            checks["tumor_sent"] = tumors >= 1
        else:
            checks["enemy_seen"] = bool(trial.enemies)
            checks["no_tumor_trip"] = tumors == 0
        if trial.kind == "even":
            checks["queens_joined"] = queens_joined >= 2
        if trial.kind == "losing":
            checks["joined"] = len(joined) >= 2
            checks["losing_at_home"] = any(
                line.startswith(LOSING) and line.endswith("at home") for line in trial.odds
            )
            checks["sent_at_home"] = trial.join.get("home", 0) >= 1
            checks["none_held"] = not trial.held
            checks["no_notice"] = not trial.noticed
            checks["gave_way"] = creep.get("gave_way", 0) >= 1
        trial.checks = checks
        trial.ok = all(checks.values())
        where = ""
        if trial.kind in SINGLE:
            where = (
                f"; the queen at {trial.queen_at} ({trial.queen_from_hall} from H, creep "
                f"{trial.queen_on_creep}) ended at {trial.queen_end} (creep "
                f"{trial.queen_end_on_creep}); the enemy on creep {trial.enemy_on_creep}"
            )
        if trial.kind == "spread":
            where += f"; the tumor's creep at both spots {trial.tumor_creep_s} s after its order"
        print(
            f"[zerg_home] {trial.kind}: joined {len(joined)} of ours ({queens_joined}/"
            f"{len(trial.queens)} queens, {len(joined & set(trial.roaches))}/"
            f"{len(trial.roaches)} roaches), back queen "
            f"{'joined' if trial.back in joined else 'stayed'}; held {len(trial.held)}, "
            f"notice {trial.noticed}; auto_join {trial.join}; auto_creep {creep}; odds "
            f"{', '.join(trial.odds) or 'none'}{where}; {'ok' if trial.ok else 'NOT OK'} "
            f"{[k for k, v in checks.items() if not v] or ''}",
            flush=True,
        )
        return {
            "joined": float(len(joined)),
            "queens_joined": float(queens_joined),
            "tumors_sent": float(tumors),
            "gave_way": float(creep.get("gave_way", 0)),
            "walked_back": float(trial.join.get("back", 0)),
            "home_sent": float(trial.join.get("home", 0)),
            "off_creep": float(trial.join.get("off_creep", 0)),
        }

    def _single_checks(self, bot: CopilotBot, trial: HomeTrial) -> dict[str, bool]:
        """edge and spread (deviation 231): where the queen stood and ended, and whether
        auto_join sent her."""
        queen = bot.units.find_by_tag(trial.queens[0]) if trial.queens else None
        if queen is not None:
            trial.queen_end = _p(queen.position)
            trial.queen_end_on_creep = bool(bot.has_creep(queen.position))
        joined = bool(trial.queens) and trial.queens[0] in set(trial.joined)
        checks = {"units": len(trial.queens) == 1, "queen_on_creep": bool(trial.queen_on_creep)}
        if trial.kind == "edge":
            stayed = False
            if queen is not None and trial.queen_at:
                stayed = queen.distance_to(Point2(tuple(trial.queen_at))) <= STAY
            checks["enemy_off_creep"] = trial.enemy_on_creep is False
            checks["fight_seen"] = bool(trial.odds)
            checks["not_sent"] = not joined
            checks["counted_off_creep"] = trial.join.get("off_creep", 0) >= 1
            checks["stayed_on_creep"] = stayed and bool(trial.queen_end_on_creep)
        else:
            checks["beyond_12"] = (trial.queen_from_hall or 0.0) > 12.0
            checks["enemy_on_creep"] = bool(trial.enemy_on_creep)
            checks["sent"] = joined and trial.join.get("queens", 0) >= 1
        return checks

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        set_mode(bot, "auto_creep", True)

    # ------------------------------------------------------------ the verdict

    def verdict(self, rig: TrialRig) -> list[str]:
        failed = [
            f"{t.kind} aborted: {'; '.join(t.notes)}"
            if t.aborted
            else f"{t.kind} {[k for k, v in t.checks.items() if not v]}"
            for t in rig.trials
            if isinstance(t, HomeTrial) and (t.aborted or not t.ok)
        ]
        return [f"trials: {'; '.join(failed)}"] if failed else []

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {
            "notes": list(self.notes),
            "spots": {
                "hatchery": _p(self.home),
                "enemy": _p(self.enemy_spot),
                "front": [_p(p) for p in self.front],
                "roaches": _p(self.roach_spot),
                "back_queen": _p(self.back_spot),
                "tumor": _p(self.tumor),
                "spread_queen": _p(self.spread_queen),
                "spread_enemy": _p(self.spread_enemy),
                "edge_enemy": _p(self.edge_enemy),
                "edge_queen": _p(self.edge_queen),
            },
            "creep": dict(self.creep_facts),
        }


def spec(cfg: Config, *, trials: int = 1, **_: object) -> HomeSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return HomeSpec(max(1, trials))


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials))
