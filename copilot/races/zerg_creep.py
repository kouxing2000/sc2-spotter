"""auto_creep: creep queens put creep tumors, and each tumor spreads once (Steven, 2026-11-23,
wants queens "负责去铺军毯": for creep). Mode off / remind / auto, default auto; `!creep`.

Who: the creep queens (QueenRoles, copilot/races/zerg_macro.py: every queen that is not a
hatchery's inject queen; auto_queens makes `creep_queens` of them), idle, with `min_energy`
(25), not commanded by you within `human_hold_s` (20 s; a tumor or an inject order of yours
does not count) and no enemy within `safe_distance`. And the burrowed tumors
(CREEPTUMORBURROWED) the game says can spread now (`bot_query`: BUILD_CREEPTUMOR_TUMOR among
their available abilities, asked every `check_every_s` while auto_creep runs).

Where (`Spots`): toward the goals, the `next_bases` nearest bases nobody of yours has taken
(nearer to your start than to the enemy's) and the front, the point `front` (45 %) of the way
from your start to the enemy's start; a goal that is on creep already is reached. A spot is on
creep and on placeable ground, the nearest to a goal among points on rings around the queen
(up to `queen_reach`) or the tumor (up to `tumor_reach`), and never: within `keep_off_base` of
a base's spot (a tumor stops a hatchery being placed there), `keep_off_minerals` of a mineral
field, `keep_off_ramp` of a ramp's top or bottom, `keep_off_structure` beyond a building's
radius, `min_gap` of another tumor or spot, `safe_distance` of an enemy, or further than
`front` of the way to the enemy. A tumor's spot must bring the creep at least PROGRESS nearer
a goal; a tumor that finds none is tried again every RETRY_S, MAX_FAILS times, then left.
When every goal is reached, nothing is placed (the energy stays for injects and transfusions).

How: a queen's lease sends BUILD_CREEPTUMOR_QUEEN at the spot once; done when a tumor stands
there, or her order was shown and is gone, or it never showed within ORDER_SETTLE_S. Your group
order to the walking queen keeps the lease and the tumor is sent again (as auto_inject). A
tumor's lease sends BUILD_CREEPTUMOR_TUMOR once and is done on the next step; the tumor is
spent then (one spread each), unless the game refused it (then tried again later).

remind mode: "可以铺军毯" (reminders.creep_ready) while a creep queen is idle with the energy.
Summary (`report`): tumors the queens placed and the spreads sent, tumors on the map, and the
creep's share of the map's placeable ground (sampled every `sample_every_s` by `bot_query`).

Names (rule 3, burnysc2 7.3.0): BUILD_CREEPTUMOR_QUEEN 1694 (QUEEN), BUILD_CREEPTUMOR_TUMOR 1733
(CREEPTUMORBURROWED), BUILD_CREEPTUMOR 3691 (their general id), CREEPTUMOR, CREEPTUMORQUEEN,
CREEPTUMORBURROWED. The game's numbers (tumor range 10, its cooldown, 25 energy) are unverified.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, cast

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase
from copilot.races.base import RaceProfile
from copilot.races.zerg_macro import INJECT, ORDER_SETTLE_S, QUEEN, QueenRoles
from copilot.races.zerg_settings import AutoCreepConfig
from copilot.snapshot import ObservedCommand, Point, Snapshot, UnitView, distance

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI
    from sc2.position import Point2

TUMOR_BY_QUEEN = AbilityId.BUILD_CREEPTUMOR_QUEEN.value
TUMOR_SPREAD = AbilityId.BUILD_CREEPTUMOR_TUMOR.value
TUMOR_ANY = AbilityId.BUILD_CREEPTUMOR.value  # the general id
TUMOR_ABILITIES = frozenset({TUMOR_BY_QUEEN, TUMOR_SPREAD, TUMOR_ANY})
BURROWED = UnitTypeId.CREEPTUMORBURROWED.name
TUMORS = frozenset({UnitTypeId.CREEPTUMOR.name, UnitTypeId.CREEPTUMORQUEEN.name, BURROWED})
ANGLES = 16
QUEEN_RINGS = (0.0, 2.0, 4.0, 6.0, 8.0)  # queen_reach minus these
TUMOR_RINGS = (0.0, 1.5, 3.0, 4.5)  # tumor_reach minus these
MAX_SOURCES = 4  # queens and tumors looked at in one look
PLACED_NEAR = 1.5  # a tumor this close to the queen's spot: hers is down
PROGRESS = 1.0  # a tumor's spot brings the creep at least this much nearer a goal
RETRY_S = 5.0  # a tumor with no spot is looked at again after this...
MAX_FAILS = 4  # ...this many times, then left
FAR = 1e9


class CreepMap(Protocol):
    def creep(self, p: Point) -> bool: ...

    def placeable(self, p: Point) -> bool: ...


class GridCreep:
    """The game's creep and placement grids as the bot saw them at its last step (burnysc2's
    PixelMap `data_numpy`: arrays indexed [y, x], nonzero = set). Cell (x, y) is [x, x+1)."""

    def __init__(self, creep: Any, placement: Any) -> None:
        self._creep = creep
        self._placement = placement

    @staticmethod
    def _at(grid: Any, p: Point) -> bool:
        x, y = math.floor(p[0]), math.floor(p[1])
        height, width = grid.shape
        return 0 <= x < width and 0 <= y < height and bool(grid[y, x])

    def creep(self, p: Point) -> bool:
        return self._at(self._creep, p)

    def placeable(self, p: Point) -> bool:
        return self._at(self._placement, p)

    def creep_cells(self) -> int:
        return int(self._creep.sum())

    def placeable_cells(self) -> int:
        return int(self._placement.sum())


@dataclass(frozen=True)
class Geography:
    """What does not change in a game: your start, the enemy's, the bases' spots, the ramps."""

    start: Point
    enemy: Point | None = None
    expansions: tuple[Point, ...] = ()
    ramps: tuple[Point, ...] = ()  # each ramp's top and bottom center


def geography(bot: BotAI) -> Geography:
    """From burnysc2 (read once; a map it cannot read fully gives what it can)."""
    start = (bot.start_location.x, bot.start_location.y)
    enemy = bot.enemy_start_locations[0] if bot.enemy_start_locations else None
    expansions: tuple[Point, ...] = ()
    try:
        spots = cast("list[Point2]", bot.expansion_locations_list)
        expansions = tuple((float(e.x), float(e.y)) for e in spots)
    except Exception:  # burnysc2 finds no bases on some maps
        expansions = ()
    ramps: list[Point] = []
    for ramp in bot.game_info.map_ramps or ():
        try:
            for side in (ramp.top_center, ramp.bottom_center):
                ramps.append((float(side.x), float(side.y)))
        except Exception:  # a ramp without an upper or lower side
            continue
    return Geography(start, (enemy.x, enemy.y) if enemy else None, expansions, tuple(ramps))


def lerp(a: Point, b: Point, share: float) -> Point:
    return (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)


@dataclass
class Spots:
    """One look's rules for a spot (module docstring)."""

    cfg: AutoCreepConfig
    geo: Geography
    grid: CreepMap
    goals: list[Point]
    blockers: list[tuple[Point, float]] = field(default_factory=list)  # (center, keep-off)
    tumors: list[Point] = field(default_factory=list)  # tumors and spots of this look
    enemies: list[Point] = field(default_factory=list)

    def to_goal(self, p: Point) -> float:
        return min((distance(p, g) for g in self.goals), default=FAR)

    def enemy_near(self, p: Point) -> bool:
        safe = self.cfg.safe_distance
        return any(distance(p, e) < safe for e in self.enemies)

    def within_front(self, p: Point) -> bool:
        if self.geo.enemy is None:
            return True
        mine, theirs = distance(p, self.geo.start), distance(p, self.geo.enemy)
        return mine + theirs <= 0 or mine / (mine + theirs) <= self.cfg.front + 1e-9

    def best(
        self, source: Point, reach: float, rings: tuple[float, ...], progress: bool
    ) -> Point | None:
        """The spot nearest a goal on the rings around `source`; None when there is none (or,
        with `progress`, none at least PROGRESS nearer a goal than `source`)."""
        c = self.cfg
        if not self.goals:
            return None
        span = reach + 1.0
        blockers = [(b, r) for b, r in self.blockers if distance(source, b) <= span + r]
        tumors = [t for t in self.tumors if distance(source, t) <= span + c.min_gap]
        enemies = [e for e in self.enemies if distance(source, e) <= span + c.safe_distance]
        found: tuple[float, float, Point] | None = None
        for drop in rings:
            r = reach - drop
            if r < 1.0:
                continue
            for k in range(ANGLES):
                a = 2 * math.pi * k / ANGLES
                p = (
                    math.floor(source[0] + r * math.cos(a)) + 0.5,
                    math.floor(source[1] + r * math.sin(a)) + 0.5,
                )
                if not (self.grid.creep(p) and self.grid.placeable(p)):
                    continue
                if any(distance(p, b) < keep for b, keep in blockers):
                    continue
                if any(distance(p, t) < c.min_gap for t in tumors):
                    continue
                if any(distance(p, e) < c.safe_distance for e in enemies):
                    continue
                if not self.within_front(p):
                    continue
                score = (self.to_goal(p), -r, p)
                if found is None or score < found:
                    found = score
        if found is None:
            return None
        if progress and found[0] > self.to_goal(source) - PROGRESS:
            return None
        return found[2]


class AutoCreep(MacroBase):
    id = "auto_creep"
    structures = True  # it leases tumors (buildings) as well as queens

    def __init__(self, cfg: AutoCreepConfig, race: RaceProfile, roles: QueenRoles) -> None:
        super().__init__(cfg, race)
        self.creep_cfg = cfg
        self.roles = roles
        self.unit_types = frozenset({QUEEN, BURROWED})
        # from the bot (bot_query); tests set them
        self.grid: CreepMap | None = None
        self.geo: Geography | None = None
        self.ready_tumors: set[int] = set()
        self.spent: set[int] = set()  # tumors that have spread (or were left)
        self._first_seen: dict[int, int] = {}  # tumor tag -> loop first seen unable to spread
        self._fails: dict[int, int] = {}  # tumor tag -> looks without a spot
        self._retry_at: dict[int, int] = {}  # tumor tag -> loop it may be looked at again
        self._plan: dict[int, Point] = {}  # source tag -> its spot (this look)
        self._order_seen: set[int] = set()  # queens whose tumor order the game has shown
        self._human: dict[int, int] = {}  # unit tag -> loop of your last command (not a tumor)
        self.hold_loops = seconds_to_loops(cfg.human_hold_s)
        self.plan_loops = seconds_to_loops(cfg.plan_every_s)
        self.check_loops = seconds_to_loops(cfg.check_every_s)
        self._next_plan = -1
        self._next_check = -1
        self._next_sample = 0
        self._wanted_loop = -(10**9)  # the last loop it ran (find_triggers or remind)
        # the summary
        self.queen_sent = 0
        self.queen_placed = 0
        self.spreads = 0
        self.tumors_now = 0
        self.tumors_most = 0
        self.creep_share: float | None = None
        self.samples: list[dict[str, Any]] = []
        self._placeable_cells = 0

    # ------------------------------------------------------------ spots

    def goals(self, snap: Snapshot, geo: Geography, grid: CreepMap) -> list[Point]:
        c = self.creep_cfg
        halls = [u.position for u in snap.own.values() if u.type_name in self.race.townhalls]
        bases = [
            e
            for e in geo.expansions
            if all(distance(e, h) > 3.0 for h in halls)
            and (geo.enemy is None or distance(e, geo.start) < distance(e, geo.enemy))
        ]
        bases.sort(key=lambda e: distance(e, geo.start))
        out = bases[: c.next_bases]
        if geo.enemy is not None and c.front > 0:
            out.append(lerp(geo.start, geo.enemy, c.front))
        return [g for g in out if not grid.creep(g)]

    def spots(self, snap: Snapshot) -> Spots | None:
        geo, grid, c = self.geo, self.grid, self.creep_cfg
        if geo is None or grid is None:
            return None
        blockers: list[tuple[Point, float]] = [(e, c.keep_off_base) for e in geo.expansions]
        blockers += [(m, c.keep_off_minerals) for m in snap.mineral_fields.values()]
        blockers += [(r, c.keep_off_ramp) for r in geo.ramps]
        tumors = []
        for u in snap.own.values():
            if u.type_name in TUMORS:
                tumors.append(u.position)
            elif u.is_structure:
                blockers.append((u.position, u.radius + c.keep_off_structure))
        enemies = [e.position for e in snap.enemies]
        return Spots(c, geo, grid, self.goals(snap, geo, grid), blockers, tumors, enemies)

    def creep_queens(self, snap: Snapshot) -> list[UnitView]:
        """Idle creep queens with the energy that you have not commanded within human_hold_s."""
        roles = self.roles.update(snap)
        self._human = {t: at for t, at in self._human.items() if snap.loop - at <= self.hold_loops}
        out = []
        for tag in roles.creep:
            q = snap.own.get(tag)
            if q is None or not q.is_idle or q.energy < self.creep_cfg.min_energy:
                continue
            if tag not in self._human:
                out.append(q)
        return out

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._wanted_loop = snap.loop
        if snap.loop < self._next_plan:
            return []
        spots = self.spots(snap)
        if spots is None:
            return []
        self._next_plan = snap.loop + self.plan_loops
        self._plan = {}
        c = self.creep_cfg
        sources: list[tuple[UnitView, float, tuple[float, ...], bool]] = [
            (q, c.queen_reach, QUEEN_RINGS, False)
            for q in self.creep_queens(snap)
            if not spots.enemy_near(q.position)
        ]
        if c.tumors:
            for tag in sorted(self.ready_tumors - self.spent):
                t = snap.own.get(tag)
                if (
                    t is not None
                    and t.type_name == BURROWED
                    and snap.loop >= self._retry_at.get(tag, -1)
                ):
                    sources.append((t, c.tumor_reach, TUMOR_RINGS, True))
        out = []
        for unit, reach, rings, progress in sources[:MAX_SOURCES]:
            spot = spots.best(unit.position, reach, rings, progress)
            if spot is None:
                if unit.type_name == BURROWED:
                    self._failed(unit.tag, snap.loop)
                continue
            spots.tumors.append(spot)
            self._plan[unit.tag] = spot
            to_goal = spots.to_goal(spot)
            out.append(self.request(unit.tag, reason=f"tumor at {spot}, {to_goal:.0f} from a goal"))
        return out

    def _failed(self, tag: int, loop: int) -> None:
        self._fails[tag] = self._fails.get(tag, 0) + 1
        if self._fails[tag] >= MAX_FAILS:
            self.spent.add(tag)
            self.ready_tumors.discard(tag)
        else:
            self._retry_at[tag] = loop + seconds_to_loops(RETRY_S)

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        issued = lease.last_issued
        if unit.type_name == BURROWED:
            spot = self._plan.get(unit.tag)
            if issued is not None or spot is None:
                return None
            self.spent.add(unit.tag)
            self.ready_tumors.discard(unit.tag)
            self.spreads += 1
            return Command(TUMOR_SPREAD, target_point=spot)
        if issued is not None:
            return self.reassert(unit, lease) if lease.following_group_order() else None
        spot = self._plan.get(unit.tag)
        if spot is None:
            return None
        self._order_seen.discard(unit.tag)
        self.queen_sent += 1
        return Command(TUMOR_BY_QUEEN, target_point=spot)

    def reassert(self, unit: UnitView, lease: Lease) -> Command | None:
        """Your group order to the walking queen kept the lease: send the tumor again."""
        issued = lease.last_issued
        if issued is None or issued.command.target_point is None:
            return None
        self._order_seen.discard(unit.tag)
        return issued.command

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        if unit.type_name == BURROWED:
            if issued is None:
                return unit.tag not in self._plan
            if snap.step <= issued.step:
                return False
            if any(e.unit_tag == unit.tag and e.ability_id == TUMOR_SPREAD for e in snap.errors):
                self.spent.discard(unit.tag)  # refused (not ready after all): later
                self.spreads -= 1
                self._failed(unit.tag, snap.loop)
            return True
        if issued is None:
            return unit.tag not in self._plan
        spot = issued.command.target_point
        if spot is not None and any(
            u.type_name in TUMORS and distance(u.position, spot) <= PLACED_NEAR
            for u in snap.own.values()
        ):
            self.queen_placed += 1
            self._order_seen.discard(unit.tag)
            return True
        if lease.following_group_order():
            return False  # step() sends the tumor again
        if any(o.ability_id == TUMOR_BY_QUEEN for o in unit.orders):
            self._order_seen.add(unit.tag)
            return False
        if unit.tag in self._order_seen:
            self._order_seen.discard(unit.tag)
            return True
        return snap.loop - issued.loop >= seconds_to_loops(ORDER_SETTLE_S)

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """A tumor you spread is spent; a queen you ordered (not to a tumor or an inject) is
        yours for human_hold_s."""
        if observed.ability_id in TUMOR_ABILITIES:
            self.spent.add(tag)
            self.ready_tumors.discard(tag)
        elif observed.ability_id != INJECT:
            self._human[tag] = loop

    def remind(self, snap: Snapshot) -> str | None:
        self._wanted_loop = snap.loop
        return self.reminder("creep_ready", snap) if self.creep_queens(snap) else None

    # ------------------------------------------------------------ the bot (read-only)

    async def bot_query(self, bot: BotAI) -> None:
        """Once per step, after the pipeline (copilot/bot.py): the creep and placement grids,
        the map's bases and ramps (once), which tumors can spread (one query every
        check_every_s, only while auto_creep runs: on auto or remind), and the summary's
        samples. Never a command."""
        loop = bot.state.game_loop
        grid = GridCreep(bot.state.creep.data_numpy, bot.game_info.placement_grid.data_numpy)
        self.grid = grid
        if self.geo is None:
            self.geo = geography(bot)
            self._placeable_cells = grid.placeable_cells()
        if loop >= self._next_sample:
            self._next_sample = loop + seconds_to_loops(self.creep_cfg.sample_every_s)
            self.sample(loop, grid, len(bot.structures.of_type(_tumor_ids())))
        if loop - self._wanted_loop > 2 * self.check_loops or loop < self._next_check:
            return
        self._next_check = loop + self.check_loops
        tumors = [
            t for t in bot.structures(UnitTypeId.CREEPTUMORBURROWED) if t.tag not in self.spent
        ]
        if not tumors:
            self.ready_tumors = set()
            return
        abilities = await bot.get_available_abilities(tumors)
        self.ready_tumors = self.able(
            loop,
            [
                (t.tag, AbilityId.BUILD_CREEPTUMOR_TUMOR in a)
                for t, a in zip(tumors, abilities, strict=False)
            ],
        )

    def able(self, loop: int, tumors: list[tuple[int, bool]]) -> set[int]:
        """The tumors (tag, can spread now) that may spread; one unable for spent_after_s
        since first seen so is spent (it spread before, yours or unseen)."""
        spent_after = seconds_to_loops(self.creep_cfg.spent_after_s)
        ready = set()
        for tag, can in tumors:
            if can:
                ready.add(tag)
                continue
            first = self._first_seen.setdefault(tag, loop)
            if loop - first > spent_after:
                self.spent.add(tag)
        return ready - self.spent

    def sample(self, loop: int, grid: GridCreep, tumors: int) -> None:
        cells = grid.creep_cells()
        share = round(100.0 * cells / self._placeable_cells, 1) if self._placeable_cells else None
        self.creep_share = share
        self.tumors_now = tumors
        self.tumors_most = max(self.tumors_most, tumors)
        self.samples.append(
            {"t": round(loop / 22.4), "creep_pct": share, "tumors": tumors, "spreads": self.spreads}
        )

    def report(self) -> dict[str, Any]:
        """The post-game summary's line and numbers (copilot.pipeline: behaviors' `report`)."""
        share = "n/a" if self.creep_share is None else f"{self.creep_share:.1f}%"
        return {
            "line": (
                f"tumors: queens placed {self.queen_placed} (sent {self.queen_sent}), "
                f"{self.spreads} spread from tumors; {self.tumors_now} on the map at the last "
                f"sample (most {self.tumors_most}); creep {share} of the placeable ground"
            ),
            "queen_sent": self.queen_sent,
            "queen_placed": self.queen_placed,
            "spreads": self.spreads,
            "tumors": self.tumors_now,
            "tumors_most": self.tumors_most,
            "creep_pct": self.creep_share,
            "samples": self.samples,
        }


def _tumor_ids() -> set[UnitTypeId]:
    return {UnitTypeId[n] for n in TUMORS}
