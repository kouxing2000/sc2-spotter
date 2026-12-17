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

Steven, 2026-11-24 ("Yes, those three"), two more jobs:
  spare  an inject queen (idle, free as above) with `inject_min_energy` (50: 25 stays for the
         next inject) puts a tumor on her own hatchery's creep, the spot nearest a goal within
         `inject_reach` (8.5) of the hatchery, while its inject (QUEENSPAWNLARVATIMER) has at
         least `inject_margin_s` (8 s) of `inject_s` (29 s, unverified) left; an inject the
         copilot did not see start counts as none. Then she walks back to her hatchery.
  home   a creep queen waiting for energy (or with no spot) walks back to `home_distance` (4)
         from the nearest finished hatchery, on her side of it, when she is further than
         home_distance + `home_slack` (8) and within HOME_MAX of one; an inject queen after her
         spare tumor, to her own. A MOVE, never an attack: no fighting (but see give_way).

Give way (Steven, 2026-12-08, `give_way`; deviation 223): while a fight is at our base
(copilot/micro/home.py, auto_join's test: a fighting enemy within behaviors.auto_join.home_radius
of a finished hatchery), no queen is sent to place a tumor, neither a creep queen's nor an inject
queen's spare one (the walk home still goes), and a queen walking home attack-moves
(ATTACK_ATTACK, as auto_join's joins) instead of moving: one that set off with a MOVE before the
fight is sent the attack-move once. A tumor's spread goes on (no queen in it). remind mode says
nothing then. A trip already under way when the fight starts is left to finish.

Lanes (Steven, 2026-11-25: "did we try to balance them between bases?"; Z32): each of the
first `creep_queens` (auto_queens') creep queens has her own goal and her own home base, so they
work different fronts instead of bunching at one base: a goal and a home no other lane has
first, then the home nearest her goal, then the shortest walk for her. Her tumor's spot is the
one nearest her goal, and she waits at her own base (home_distance from it; she is walked there
from anywhere within HOME_MAX of a hatchery). A lane is kept while its goal is not on creep and
its home stands; then she gets a new one the same way (a new base takes a goal away: that lane
moves). With fewer goals than lanes, lanes share a goal and get different homes; with no goal
left, a home only. A creep queen beyond creep_queens (yours, or a spare) has no lane: she works
toward any goal and waits at the nearest hatchery, as before.

How: a queen's lease sends BUILD_CREEPTUMOR_QUEEN at the spot (or MOVE home) once; done when a
tumor stands there (or she is home), or her order was shown and is gone, or it never showed
within ORDER_SETTLE_S, or the game refused it (that spot is then never chosen again:
REFUSED_KEEP_OFF). Your group a-move with the walking queen keeps the lease and her command is
sent again (as auto_inject). A tumor's lease sends BUILD_CREEPTUMOR_TUMOR once and is done on
the next step; the tumor is spent then (one spread each), unless the game refused it (then
tried again later).

remind mode: "可以铺军毯" (reminders.creep_ready) while a creep queen is idle with the energy.
Summary (`report`): tumors the creep queens and the inject queens placed, the spreads sent, the
walks home, tumors on the map, and the creep's share of the map's placeable ground (sampled
every `sample_every_s` by `bot_query`).

Names (rule 3, burnysc2 7.3.0): BUILD_CREEPTUMOR_QUEEN 1694 (QUEEN), BUILD_CREEPTUMOR_TUMOR 1733
(CREEPTUMORBURROWED), BUILD_CREEPTUMOR 3691 (their general id), CREEPTUMOR, CREEPTUMORQUEEN,
CREEPTUMORBURROWED. The game's numbers (tumor range 10, its cooldown, 25 energy) are unverified.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Protocol, cast

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import LOOPS_PER_SECOND, seconds_to_loops
from copilot.lease.models import ATTACK_ATTACK, Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase
from copilot.micro.home import HomeFights
from copilot.races.base import RaceProfile
from copilot.races.zerg_macro import INJECT, INJECT_BUFF, ORDER_SETTLE_S, QUEEN, QueenRoles
from copilot.races.zerg_settings import AutoCreepConfig
from copilot.snapshot import GridCreep, ObservedCommand, Point, Snapshot, UnitView, distance
from copilot.teams import ally_buildings, ally_halls, enemy_start_points, nearest, point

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
VISIBLE = 2  # the game's visibility grid: 0 hidden, 1 fogged (explored), 2 in vision now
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


@dataclass(frozen=True)
class Geography:
    """Your start, the enemy's, the bases' spots, the ramps; in a team game (Z33) every
    enemy start (`enemies`, the ally's left out: copilot.teams) and the allies' townhalls, read
    again while the game goes (an ally's base may be seen after the first step)."""

    start: Point
    enemy: Point | None = None  # 1v1: the enemy's start (team games: `enemies`)
    expansions: tuple[Point, ...] = ()
    ramps: tuple[Point, ...] = ()  # each ramp's top and bottom center
    enemies: tuple[Point, ...] = ()  # every start an enemy may have (none: `enemy`)
    allies: tuple[Point, ...] = ()  # the allies' townhalls

    def enemy_starts(self) -> tuple[Point, ...]:
        if self.enemies:
            return self.enemies
        return (self.enemy,) if self.enemy is not None else ()

    def nearest_enemy(self, p: Point) -> Point | None:
        return nearest(p, self.enemy_starts())


def geography(bot: BotAI) -> Geography:
    """From burnysc2 (read once; a map it cannot read fully gives what it can). The team
    part (enemies, allies) is read again by `with_team`."""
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
    geo = Geography(start, (enemy.x, enemy.y) if enemy else None, expansions, tuple(ramps))
    return with_team(geo, bot)


def with_team(geo: Geography, bot: BotAI) -> Geography:
    """The enemy starts and the allies' townhalls now (copilot.teams, Z33). In a 1v1 the one
    enemy start, no allies."""
    allied = ally_halls(bot)
    starts = [point(s) for s in bot.enemy_start_locations]
    enemies = tuple(enemy_start_points(starts, allied))
    first = nearest(geo.start, enemies)
    return replace(geo, enemy=first if first is not None else geo.enemy, enemies=enemies,
                   allies=tuple(allied))  # fmt: skip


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

    def to_goal(self, p: Point, goals: list[Point] | None = None) -> float:
        targets = self.goals if goals is None else goals
        return min((distance(p, g) for g in targets), default=FAR)

    def enemy_near(self, p: Point) -> bool:
        safe = self.cfg.safe_distance
        return any(distance(p, e) < safe for e in self.enemies)

    def within_front(self, p: Point) -> bool:
        enemy = self.geo.nearest_enemy(p)  # team games: the nearest enemy start (Z33)
        if enemy is None:
            return True
        mine, theirs = distance(p, self.geo.start), distance(p, enemy)
        return mine + theirs <= 0 or mine / (mine + theirs) <= self.cfg.front + 1e-9

    def best(
        self,
        source: Point,
        reach: float,
        rings: tuple[float, ...],
        progress: bool,
        goals: list[Point] | None = None,
    ) -> Point | None:
        """The spot nearest a goal on the rings around `source`; None when there is none (or,
        with `progress`, none at least PROGRESS nearer a goal than `source`). `goals`: a lane's
        own (Z32), else every goal."""
        c = self.cfg
        targets = self.goals if goals is None else goals
        if not targets:
            return None
        # a tumor (progress) casts where it stands: its spot must be in vision (r3-zerg-hgp,
        # 2026-11-25: refused CantSeeBuildLocation, a spot up a cliff); a queen walks to hers
        seen = getattr(self.grid, "visible", None) if progress else None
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
                if seen and not seen(p):
                    continue  # a tumor's spread out of vision: CantSeeBuildLocation (Z34)
                if any(distance(p, b) < keep for b, keep in blockers):
                    continue
                if any(distance(p, t) < c.min_gap for t in tumors):
                    continue
                if any(distance(p, e) < c.safe_distance for e in enemies):
                    continue
                if not self.within_front(p):
                    continue
                score = (self.to_goal(p, targets), -r, p)
                if found is None or score < found:
                    found = score
        if found is None:
            return None
        if progress and found[0] > self.to_goal(source, targets) - PROGRESS:
            return None
        return found[2]


MOVE = AbilityId.MOVE_MOVE.value
WALKS = frozenset({MOVE, ATTACK_ATTACK})  # the walk home: a move, or an attack-move (give_way)
INJECT_RINGS = (0.0, 1.0, 2.0)  # inject_reach minus these: her own hatchery's creep
HOME_NEAR = 2.0  # a queen this close to her home spot is there
TEAM_S = 5.0  # the allies' bases and the enemy starts are read again this often (Z33)
HOME_MAX = 25.0  # a queen further than this from every hatchery is somewhere on purpose
# a spot the game refused a queen's tumor at (CantFindPlacementLocation: zerg_queens
# 2026-11-24, the same spot three times) is not chosen again, nor this close to it
REFUSED_KEEP_OFF = 1.5


@dataclass(frozen=True)
class Lane:
    """A creep queen's own goal (None: no goal left) and home base (Z32)."""

    goal: Point | None
    home: int  # hatchery tag


@dataclass(frozen=True)
class Job:
    """What a queen or tumor is asked to do in this look: a tumor toward a goal ("tumor"), an
    inject queen's spare tumor ("spare", `hall` is hers), the walk home ("home") or a tumor's
    spread ("spread")."""

    kind: str
    spot: Point
    hall: int | None = None


class AutoCreep(MacroBase):
    id = "auto_creep"
    structures = True  # it leases tumors (buildings) as well as queens

    def __init__(
        self, cfg: AutoCreepConfig, race: RaceProfile, roles: QueenRoles, home: HomeFights
    ) -> None:
        """`home`: auto_join's fights at our base (copilot/micro/home.py; give_way)."""
        super().__init__(cfg, race)
        self.creep_cfg = cfg
        self.roles = roles
        self.home_fights = home
        self._fight_at: tuple[int, bool] = (-1, False)  # (loop, a fight at home then)
        self._gave_way_to: set[int] = set()  # queens held from a tumor in this fight
        self.gave_way = 0  # queens held from a tumor by a fight at home (once a fight each)
        self.fight_walks = 0  # walks home sent as an attack-move (a fight at home)
        self.unit_types = frozenset({QUEEN, BURROWED})
        # from the bot (bot_query); tests set them
        self.grid: CreepMap | None = None
        self.geo: Geography | None = None
        self.ready_tumors: set[int] = set()
        self.spent: set[int] = set()  # tumors that have spread (or were left)
        self._first_seen: dict[int, int] = {}  # tumor tag -> loop first seen unable to spread
        self._fails: dict[int, int] = {}  # tumor tag -> looks without a spot
        self._retry_at: dict[int, int] = {}  # tumor tag -> loop it may be looked at again
        self._jobs: dict[int, Job] = {}  # source tag -> its job (this look)
        self._sent_kind: dict[int, str] = {}  # queen tag -> the job of her last command
        self._spare_home: dict[int, int] = {}  # inject queen -> her hatchery, after a spare tumor
        self._buff_on_at: dict[int, int] = {}  # hatchery -> loop its inject came on (seen)
        self._buff_off: set[int] = set()  # hatcheries seen without an inject
        self._order_seen: set[int] = set()  # queens whose order the game has shown
        self._human: dict[int, int] = {}  # unit tag -> loop of your last command (not a tumor)
        self.refused_spots: list[Point] = []  # the game refused a queen's tumor there
        self.lanes: dict[int, Lane] = {}  # creep queen -> her goal and home (Z32)
        self.ally_buildings: list[tuple[Point, float]] = []  # an ally's: kept off (Z33)
        self._next_team = 0
        self.lane_changes = 0  # a queen's lane given up for another (the summary)
        self.extras = 0  # creep queens beyond creep_queens, without a lane (the last look)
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
        self.spare_sent = 0
        self.spare_placed = 0
        self.home_trips = 0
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
        halls += list(geo.allies)  # an ally's base is taken (Z33)
        enemies = geo.enemy_starts()
        bases = [
            e
            for e in geo.expansions
            if all(distance(e, h) > 3.0 for h in halls)
            and all(distance(e, geo.start) < distance(e, x) for x in enemies)
        ]
        bases.sort(key=lambda e: distance(e, geo.start))
        out = bases[: c.next_bases]
        if c.front > 0:  # a front toward each enemy start (team games: lanes split them)
            out += [lerp(geo.start, x, c.front) for x in enemies]
        return [g for g in out if not grid.creep(g)]

    def spots(self, snap: Snapshot) -> Spots | None:
        geo, grid, c = self.geo, self.grid, self.creep_cfg
        if geo is None or grid is None:
            return None
        blockers: list[tuple[Point, float]] = [(e, c.keep_off_base) for e in geo.expansions]
        blockers += [(m, c.keep_off_minerals) for m in snap.mineral_fields.values()]
        blockers += [(r, c.keep_off_ramp) for r in geo.ramps]
        blockers += [(p, REFUSED_KEEP_OFF) for p in self.refused_spots]
        tumors = []
        for u in snap.own.values():
            if u.type_name in TUMORS:
                tumors.append(u.position)
            elif u.is_structure:
                blockers.append((u.position, u.radius + c.keep_off_structure))
        blockers += [(at, r + c.keep_off_structure) for at, r in self.ally_buildings]  # Z33
        enemies = [e.position for e in snap.enemies]  # an ally's units are not here (Z33)
        return Spots(c, geo, grid, self.goals(snap, geo, grid), blockers, tumors, enemies)

    def free_queens(self, snap: Snapshot, tags: list[int]) -> list[UnitView]:
        """Of these queens, the idle ones you have not commanded within human_hold_s."""
        self._human = {t: at for t, at in self._human.items() if snap.loop - at <= self.hold_loops}
        out = []
        for tag in tags:
            q = snap.own.get(tag)
            if q is not None and q.is_idle and snap.alive(tag) and tag not in self._human:
                out.append(q)
        return out

    def creep_queens(self, snap: Snapshot) -> list[UnitView]:
        """Free creep queens with a tumor's energy."""
        roles = self.roles.update(snap)
        need = self.creep_cfg.min_energy
        return [q for q in self.free_queens(snap, roles.creep) if q.energy >= need]

    def home_spot(
        self, queen: UnitView, snap: Snapshot, hall: UnitView | None, lane: bool = False
    ) -> Point | None:
        """Where the queen waits: home_distance from `hall` (else the nearest finished
        hatchery) on her side; None when she is near enough, or further than HOME_MAX. With
        `lane` (her own base, Z32): HOME_MAX from the nearest hatchery, her base at any
        distance."""
        c = self.creep_cfg
        if not c.home:
            return None
        halls = [hall] if hall is not None else self.townhalls(snap)
        if not halls:
            return None
        home = min(halls, key=lambda h: distance(h.position, queen.position))
        d = distance(home.position, queen.position)
        if lane:
            near = min(
                (distance(h.position, queen.position) for h in self.townhalls(snap)), default=FAR
            )
            if d <= c.home_distance + c.home_slack or near > HOME_MAX:
                return None
        elif d <= c.home_distance + c.home_slack or d > HOME_MAX:
            return None
        hx, hy = home.position
        qx, qy = queen.position
        share = c.home_distance / d
        return (hx + (qx - hx) * share, hy + (qy - hy) * share)

    def assign_lanes(self, snap: Snapshot, roles: QueenRoles, goals: list[Point]) -> None:
        """Each of the first creep_queens creep queens: her goal and home (module docstring,
        Z32). Kept while the goal is not reached and the home stands."""
        halls = {h.tag: h for h in self.townhalls(snap)}
        creep = [t for t in roles.creep if t in snap.own]
        cap = roles.creep_queens if roles.creep_queens is not None else len(creep)
        kept: dict[int, Lane] = {}
        for tag, lane in self.lanes.items():
            if tag not in creep or lane.home not in halls:
                continue
            if (lane.goal is None and goals) or (lane.goal is not None and lane.goal not in goals):
                continue  # reached (on creep), or a goal for a lane without one
            kept[tag] = lane
        free = [t for t in creep if t not in kept]
        targets: list[Point | None] = list(goals) if goals else [None]
        while len(kept) < cap and free and halls:
            goal_claims = {g: sum(1 for x in kept.values() if x.goal == g) for g in targets}
            home_claims = {h: sum(1 for x in kept.values() if x.home == h) for h in halls}
            # spread first (a goal, then a home nobody has), then her base near her goal,
            # then the shortest walk for her
            _, _, _, _, tag, goal, home = min(
                (
                    goal_claims[g],
                    home_claims[h],
                    distance(halls[h].position, g) if g is not None else 0.0,
                    distance(snap.own[t].position, halls[h].position),
                    t,
                    g,
                    h,
                )
                for t in free
                for g in targets
                for h in halls
            )
            old = self.lanes.get(tag)
            if old is not None and old != Lane(goal, home):
                self.lane_changes += 1
            kept[tag] = Lane(goal, home)
            free.remove(tag)
        self.lanes = kept
        self.extras = len(free)

    def inject_left_s(self, hall: UnitView, snap: Snapshot) -> float:
        """Seconds left of the hatchery's inject; -1 when it has none, or one that came on
        before the copilot saw it start."""
        at = self._buff_on_at.get(hall.tag)
        if at is None:
            return -1.0
        return self.creep_cfg.inject_s - (snap.loop - at) / LOOPS_PER_SECOND

    def _track_buffs(self, snap: Snapshot) -> None:
        for h in self.townhalls(snap):
            if INJECT_BUFF not in h.buffs:
                self._buff_off.add(h.tag)
                self._buff_on_at.pop(h.tag, None)
            elif h.tag in self._buff_off:
                self._buff_off.discard(h.tag)
                self._buff_on_at[h.tag] = snap.loop

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._wanted_loop = snap.loop
        self._track_buffs(snap)
        if snap.loop < self._next_plan:
            return []
        spots = self.spots(snap)
        if spots is None:
            return []
        self._next_plan = snap.loop + self.plan_loops
        self._jobs = {}
        c = self.creep_cfg
        roles = self.roles.update(snap)
        looks = 0
        out: list[LeaseRequest] = []

        def ask(unit: UnitView, job: Job) -> None:
            self._jobs[unit.tag] = job
            if job.kind != "home":
                spots.tumors.append(job.spot)
            out.append(self.request(unit.tag, reason=f"{job.kind} at {job.spot}"))

        self.assign_lanes(snap, roles, spots.goals)
        fight = self.fight_at_home(snap)
        if not fight:
            self._gave_way_to = set()
        for q in self.free_queens(snap, roles.creep):  # a tumor, else home
            lane = self.lanes.get(q.tag)  # her own goal and base (Z32); none: as before
            goals = None if lane is None else ([lane.goal] if lane.goal is not None else [])
            wants = (
                q.energy >= c.min_energy
                and not spots.enemy_near(q.position)
                and looks < MAX_SOURCES
            )
            if wants and fight:  # a fight at home: no tumor trip, the walk home still
                self._give_way(q.tag)
            elif wants:
                looks += 1
                spot = spots.best(q.position, c.queen_reach, QUEEN_RINGS, False, goals)
                if spot is not None:
                    ask(q, Job("tumor", spot))
                    continue
            base = snap.own.get(lane.home) if lane is not None else None
            home = self.home_spot(q, snap, base, lane=base is not None)
            if home is not None:
                ask(q, Job("home", home, base.tag if base is not None else None))
        if c.inject_queens:
            inject = {q: h for h, q in roles.inject.items()}
            for q in self.free_queens(snap, sorted(inject)):
                hall = snap.own.get(inject[q.tag])
                if hall is None:
                    continue
                if q.tag in self._spare_home:  # after her spare tumor: back to her hatchery
                    home = self.home_spot(q, snap, hall)
                    if home is not None:
                        ask(q, Job("home", home, hall.tag))
                        continue
                    del self._spare_home[q.tag]
                if (
                    q.energy >= c.inject_min_energy
                    and self.inject_left_s(hall, snap) >= c.inject_margin_s
                    and not spots.enemy_near(q.position)
                    and looks < MAX_SOURCES
                ):
                    if fight:  # her spare tumor waits too (give_way)
                        self._give_way(q.tag)
                        continue
                    looks += 1
                    spot = spots.best(hall.position, c.inject_reach, INJECT_RINGS, False)
                    if spot is not None:
                        ask(q, Job("spare", spot, hall.tag))
        if c.tumors:
            for tag in sorted(self.ready_tumors - self.spent):
                t = snap.own.get(tag)
                if t is None or t.type_name != BURROWED or looks >= MAX_SOURCES:
                    continue
                if snap.loop < self._retry_at.get(tag, -1):
                    continue
                looks += 1
                spot = spots.best(t.position, c.tumor_reach, TUMOR_RINGS, True)
                if spot is None:
                    self._failed(tag, snap.loop)
                else:
                    ask(t, Job("spread", spot))
        return out

    def fight_at_home(self, snap: Snapshot) -> bool:
        """give_way on and a fight at our base now (copilot/micro/home.py), once a loop."""
        if not self.creep_cfg.give_way:
            return False
        if self._fight_at[0] != snap.loop:
            self._fight_at = (snap.loop, self.home_fights.any(snap))
        return self._fight_at[1]

    def _give_way(self, tag: int) -> None:
        if tag not in self._gave_way_to:
            self._gave_way_to.add(tag)
            self.gave_way += 1

    def _failed(self, tag: int, loop: int) -> None:
        self._fails[tag] = self._fails.get(tag, 0) + 1
        if self._fails[tag] >= MAX_FAILS:
            self.spent.add(tag)
            self.ready_tumors.discard(tag)
        else:
            self._retry_at[tag] = loop + seconds_to_loops(RETRY_S)

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        issued = lease.last_issued
        job = self._jobs.get(unit.tag)
        if unit.type_name == BURROWED:
            if issued is not None or job is None:
                return None
            self.spent.add(unit.tag)
            self.ready_tumors.discard(unit.tag)
            self.spreads += 1
            return Command(TUMOR_SPREAD, target_point=job.spot)
        if issued is not None:
            if lease.following_group_order():
                return self.reassert(unit, lease)
            walk = issued.command
            if (
                walk.ability_id == MOVE
                and walk.target_point is not None
                and self.fight_at_home(snap)
            ):  # walking home as a fight starts at our base: fight on the way (give_way)
                self.fight_walks += 1
                return Command.attack_move_to(walk.target_point)
            return None
        if job is None:
            return None
        self._order_seen.discard(unit.tag)
        self._sent_kind[unit.tag] = job.kind
        if job.kind == "home":
            self.home_trips += 1
            if self.fight_at_home(snap):
                self.fight_walks += 1
                return Command.attack_move_to(job.spot)
            return Command(MOVE, target_point=job.spot)
        if job.kind == "spare":
            self.spare_sent += 1
            if job.hall is not None:
                self._spare_home[unit.tag] = job.hall
        else:
            self.queen_sent += 1
        return Command(TUMOR_BY_QUEEN, target_point=job.spot)

    def reassert(self, unit: UnitView, lease: Lease) -> Command | None:
        """Your group a-move with the walking queen kept the lease: send her command again."""
        issued = lease.last_issued
        if issued is None or issued.command.target_point is None:
            return None
        self._order_seen.discard(unit.tag)
        return issued.command

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        if unit.type_name == BURROWED:
            if issued is None:
                return unit.tag not in self._jobs
            if snap.step <= issued.step:
                return False
            if any(e.unit_tag == unit.tag and e.ability_id == TUMOR_SPREAD for e in snap.errors):
                self.spent.discard(unit.tag)  # refused (not ready after all): later
                self.spreads -= 1
                self._failed(unit.tag, snap.loop)
            return True
        if issued is None:
            return unit.tag not in self._jobs
        command, spot = issued.command, issued.command.target_point
        if command.ability_id == TUMOR_BY_QUEEN and any(
            e.unit_tag == unit.tag and e.ability_id == TUMOR_BY_QUEEN for e in snap.errors
        ):
            if spot is not None:
                self.refused_spots.append(spot)  # not there again
            self._order_seen.discard(unit.tag)
            return True
        if command.ability_id in WALKS:  # home (an attack-move in a fight at home)
            if spot is not None and distance(unit.position, spot) <= HOME_NEAR:
                return True
        elif spot is not None and any(
            u.type_name in TUMORS and distance(u.position, spot) <= PLACED_NEAR
            for u in snap.own.values()
        ):
            if self._sent_kind.get(unit.tag) == "spare":
                self.spare_placed += 1
            else:
                self.queen_placed += 1
            self._order_seen.discard(unit.tag)
            return True
        if lease.following_group_order():
            return False  # step() sends it again
        if any(o.ability_id == command.ability_id for o in unit.orders):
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
            self._spare_home.pop(tag, None)  # you moved her: no walk back

    def remind(self, snap: Snapshot) -> str | None:
        self._wanted_loop = snap.loop
        if self.fight_at_home(snap):  # no "可以铺军毯" during a fight at our base (give_way)
            return None
        return self.reminder("creep_ready", snap) if self.creep_queens(snap) else None

    # ------------------------------------------------------------ the bot (read-only)

    async def bot_query(self, bot: BotAI) -> None:
        """Once per step, after the pipeline (copilot/bot.py): the creep and placement grids,
        the map's bases and ramps (once), which tumors can spread (one query every
        check_every_s, only while auto_creep runs: on auto or remind), and the summary's
        samples. Never a command."""
        loop = bot.state.game_loop
        visibility = getattr(getattr(bot.state, "visibility", None), "data_numpy", None)
        grid = GridCreep(
            bot.state.creep.data_numpy, bot.game_info.placement_grid.data_numpy, visibility
        )
        self.grid = grid
        if self.geo is None:
            self.geo = geography(bot)
            self._placeable_cells = grid.placeable_cells()
        if loop >= self._next_team:  # the allies and the enemy starts (Z33), every TEAM_S
            self._next_team = loop + seconds_to_loops(TEAM_S)
            self.geo = with_team(self.geo, bot)
            self.ally_buildings = ally_buildings(bot)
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
            {
                "t": round(loop / LOOPS_PER_SECOND),
                "creep_pct": share,
                "tumors": tumors,
                "spreads": self.spreads,
            }
        )

    def lane_goals(self) -> int:
        return len({x.goal for x in self.lanes.values() if x.goal is not None})

    def lane_homes(self) -> int:
        return len({x.home for x in self.lanes.values()})

    def report(self) -> dict[str, Any]:
        """The post-game summary's line and numbers (copilot.pipeline: behaviors' `report`)."""
        share = "n/a" if self.creep_share is None else f"{self.creep_share:.1f}%"
        return {
            "line": (
                f"tumors: creep queens placed {self.queen_placed} (sent {self.queen_sent}), "
                f"inject queens' spare {self.spare_placed} (sent {self.spare_sent}), "
                f"{self.spreads} spread from tumors, {self.home_trips} walks home; "
                f"{self.tumors_now} on the map at the last sample (most {self.tumors_most}); "
                f"creep {share} of the placeable ground; lanes {len(self.lanes)} (goals "
                f"{self.lane_goals()}, homes {self.lane_homes()}), {self.lane_changes} changed, "
                f"{self.extras} creep queens beyond creep_queens (no lane: any goal, the "
                f"nearest hatchery); a fight at home held {self.gave_way} queens' tumors, "
                f"{self.fight_walks} walks home as an attack-move"
            ),
            "gave_way": self.gave_way,
            "fight_walks": self.fight_walks,
            "queen_sent": self.queen_sent,
            "queen_placed": self.queen_placed,
            "spare_sent": self.spare_sent,
            "spare_placed": self.spare_placed,
            "home_trips": self.home_trips,
            "refused_spots": len(self.refused_spots),
            "spreads": self.spreads,
            "tumors": self.tumors_now,
            "tumors_most": self.tumors_most,
            "creep_pct": self.creep_share,
            "lanes": {str(t): [x.goal, x.home] for t, x in sorted(self.lanes.items())},
            "lane_goals": self.lane_goals(),
            "lane_homes": self.lane_homes(),
            "lane_changes": self.lane_changes,
            "extras": self.extras,
            "samples": self.samples,
        }


def _tumor_ids() -> set[UnitTypeId]:
    return {UnitTypeId[n] for n in TUMORS}
