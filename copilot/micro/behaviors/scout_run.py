"""scout_run: one key sends units to scout (Steven, 2026-12-06/07: "派兵去探路能不能有一个更快捷、
更省事的方式？我又不想盯着那一个兵，又不想直接 A 过去，也不想右键过去。能不能我们自创一个什么方式，
设置某一个键，就能让这个兵去探路？"; "F9 is okay, make the key configurable, and cancel is just give
it a new command?"; after the route: "make this configurable in option page", home by default).
F9 alone also opens SC2's achievements panel, so the key became Ctrl+F9 ("加组合键 Ctrl+F9");
SC2 opened it for Ctrl+F9 too, so Ctrl+E (2026-12-08, "other combined key, like ctrl+e?";
deviation 217).

  the key      hotkeys.scout (Ctrl+E), or `!scout` alone in the chat: the own units selected go
               (raw `is_selected`: Snapshot.selected, there with auto_group's feature layer or
               without it). Any that can move: workers, zerglings, reapers, hellions, overlords,
               observers, oracles...; never a building, larva, an egg, something sieged or
               burrowed. At most max_units go, the fastest first. With units of a run among
               the selected, the key calls those back instead (they stop where they are) and
               sends nobody.
  the lease    through the lease manager as any behavior: the master switch, its own switch
               (!scoutrun on|off), priority 58 (above support_safety, low_hp_retreat and every
               macro behavior: no idle_worker or auto_supply takes the scouting worker; below
               the dodges, blink and auto_shade). Its first request is `asked`
               (LeaseRequest.asked: the key is his newest order, so his take-back cooldown and
               his last command do not hold it back). Not in the army share. A dodge may take
               the unit for a moment: the run goes on after. Any order of his to it, a group
               order too, takes it back for good: it carries out his order.
  the route    from the snapshot (the coach's rule for the map points, copilot/coach/plan.py
               read_map_points: a main's natural is the base nearest it): their natural, round
               their main (between the town hall and its minerals, then three points
               tour_radius out, where their tech stands), then their `bases` likely next bases
               (nearer their main than ours, nearest first). Where they started is not known
               (several possible starts): each possible start, nearest first, until a town hall
               shows at one (or all but one were seen empty); then the rest of the route.
               Ground units go to a pathable spot on the same level near each point (a point
               with none is left out); flyers straight there.
  several      the route's legs (the natural, the main, each base; or the possible starts) are
               cut in runs one after the other, as even as can be, each to the unit nearest its
               first target; more units than legs: the others take the whole route from its far
               end. A unit lost hands its legs to the one nearest them.
  safety       move commands only, never an attack. Shot (it lost life or shields): first
               flee_s straight away from the shooter (the nearest enemy that can reach it; none
               seen: back toward our start), then on without its targets within avoid_radius of
               the shooter; none left: what comes after the route. Below hp_share of its life +
               shields: home, whatever `after` says. Watching and shot: home. Standing still for
               stuck_s short of a target (a wall: as near as it gets): the next one.
  after        `after` (the start window's Assists tab): home (a worker gathers at our nearest
               town hall's minerals; anything else goes to our army, else our ramp), watch
               (stands watch_distance out of their natural toward us and says the army it sees
               come out), loop (round again; the spots it was shot at stay skipped).
  the report   what the scouts see within look_radius, said once it settles (settle_s) and at
               most every report_gap_s, only what changed since the last line: their bases, gas,
               buildings by kind, army ("探路：两个基地，两个气矿，三个兵营"). The coach's own
               scout report is quiet meanwhile (Coach.scout_quiet). Once every unit of the batch
               is done with its route (or went home hurt, or died on it): the whole of it,
               "探路完：..." (also the summary's line, `report()`); none when he took every one
               back first (he knows). A scout on watch says the army it sees as coming out
               ("对面出兵了：..."), once each.
"""  # noqa: RUF002 (his words and the lines, full-width)

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId

from copilot.coach.plan import TOWNHALLS
from copilot.coach.scout import CREEP, GAS, SUPPLY
from copilot.config import SCOUT_AFTER, ScoutRunConfig
from copilot.lease.manager import BURROWED_MOVERS, IMMOBILE
from copilot.lease.models import Command, Lease, LeaseRequest, TagState, takes_orders
from copilot.micro.base import BehaviorBase, Services
from copilot.micro.damage import DamageWatch, enemy_army, own_army
from copilot.micro.geometry import add, centroid, normalize, rotate, scale, sub
from copilot.races import canonical
from copilot.snapshot import (
    DEFENSE_WITHOUT_WEAPON,
    ObservedCommand,
    Point,
    Snapshot,
    Terrain,
    UnitView,
    distance,
)
from copilot.unit_forms import base_form

if TYPE_CHECKING:
    from copilot.coach.messages import Messages

HOME, WATCH, LOOP = SCOUT_AFTER  # what comes after the route (ScoutRunConfig.after)
ROUTE, STOP = "route", "stop"  # the run's other phases: on its route; called back (one halt)
# a worker's gather (rule 3: burnysc2 7.3.0); a MULE gathers on its own and is no worker here
GATHER = {w: AbilityId[f"HARVEST_GATHER_{w}"].value for w in ("SCV", "PROBE", "DRONE")}
BASE_SPOT = 6.0  # a base this close to a start location is that main, no natural (plan.py's)
FIELDS_NEAR = 12.0  # a main's mineral fields (plan.py's enemy_mineral_line)
LINE_IN = 4.5  # its mineral line: this far from the town hall toward the fields
REACH = 4  # a ground point: the nearest pathable cell at most this many cells off
LEVEL = 1.0  # ... on the same level as the main (terrain height)
FLEE_DISTANCE = 6.0  # shot: the point straight away it runs to first
SHOOTER_RADIUS = 15.0  # the shooter: the nearest enemy this close that can reach the scout
PENDING_S = 3.0  # the key's units not leased within this: forgotten (another behavior kept it)
RESUME_S = 15.0  # a run's lease gone this long (switched off, a long dodge): forgotten
MOVED = 1.0  # moved this far: not stuck
MAX_KINDS = 4  # kinds named in one line (buildings, army): the most first
GATHER_FROM = 10.0  # home: a mineral field this close to our town hall


@dataclass
class Leg:
    """A piece of the route: its key (natural, main, base@x,y, start@x,y) and its points."""

    key: str
    points: list[Point]


@dataclass(frozen=True)
class Facts:
    """What the scouts saw: their bases, gas buildings, other buildings and army by kind."""

    bases: int = 0
    gas: int = 0
    buildings: tuple[tuple[str, int], ...] = ()
    army: tuple[tuple[str, int], ...] = ()

    def __bool__(self) -> bool:
        return bool(self.bases or self.gas or self.buildings or self.army)


@dataclass
class Run:
    """One unit's scouting run."""

    tag: int
    type_name: str
    start_loop: int
    started: float  # game seconds
    flying: bool = False
    legs: list[Leg] = field(default_factory=list)
    plan: list[Leg] = field(default_factory=list)  # what it was given (loop: again)
    phase: str = ROUTE
    lap: int = 0
    leased: bool = False  # its lease was seen
    free_since: float | None = None  # no lease of its own since (game seconds)
    aim: Point | None = None  # the target `anchor` is for
    anchor: Point | None = None  # where it stood when it last moved (MOVED) toward `aim`
    moved_at: float = 0.0
    flee_to: Point | None = None
    flee_until: float = -1.0
    threats: list[Point] = field(default_factory=list)  # where it was shot at
    spot: Point | None = None  # home or watch: where it goes
    mineral: int | None = None  # home, a worker: the field it gathers at
    gather_sent: int | None = None  # the step its gather went
    halt_sent: int | None = None  # STOP: the step its halt went
    route_done: bool = False

    def target(self) -> Point | None:
        return self.legs[0].points[0] if self.legs and self.legs[0].points else None


# ---------------------------------------------------------------- the route (no state)


def natural_of(main: Point, expansions: Sequence[Point], starts: Sequence[Point]) -> Point | None:
    """The base nearest a main (not a start location: another main), as read_map_points."""
    spots = [e for e in expansions if all(distance(e, s) > BASE_SPOT for s in starts)]
    return min(spots, key=lambda e: distance(e, main)) if spots else None


def main_tour(main: Point, fields: Iterable[Point], radius: float) -> list[Point]:
    """Round a main: its mineral line (between the town hall and the fields), then three points
    `radius` out, to one side, behind (away from the minerals: their tech), the other side."""
    near = [f for f in fields if distance(f, main) < FIELDS_NEAR]
    toward = normalize(sub(centroid(near), main)) if near else None
    if toward is None:
        toward = (1.0, 0.0)
    points = [add(main, scale(toward, LINE_IN))] if near else []
    points += [add(main, scale(rotate(toward, d), radius)) for d in (90.0, 180.0, 270.0)]
    return points


def next_bases(
    main: Point,
    natural: Point | None,
    ours: Point | None,
    expansions: Sequence[Point],
    starts: Sequence[Point],
    count: int,
) -> list[Point]:
    """Their likely next bases: not a main, not their natural, nearer their main than ours;
    nearest their main first, `count` of them."""
    out = [
        e
        for e in expansions
        if all(distance(e, s) > BASE_SPOT for s in starts)
        and (natural is None or distance(e, natural) > BASE_SPOT)
        and (ours is None or distance(e, main) < distance(e, ours))
    ]
    return sorted(out, key=lambda e: distance(e, main))[:count]


def walk_order(points: Sequence[Point], start: Point) -> list[Point]:
    """The points in the order a walk from `start` takes them, the nearest next each time."""
    left, out, at = list(points), [], start
    while left:
        nxt = min(left, key=lambda p: distance(p, at))
        left.remove(nxt)
        out.append(nxt)
        at = nxt
    return out


def split_legs(legs: Sequence[Leg], scouts: Sequence[tuple[int, Point]]) -> dict[int, list[Leg]]:
    """The legs cut in runs one after the other, as even as can be (the first ones longer),
    each run to the scout nearest its first point; more scouts than legs: the others take
    every leg from the far end."""
    if not scouts:
        return {}
    if len(scouts) == 1 or not legs:
        return {tag: [_copy(leg) for leg in legs] for tag, _ in scouts}
    parts = min(len(scouts), len(legs))
    chunks, at = [], 0
    for i in range(parts):
        size = len(legs) // parts + (1 if i < len(legs) % parts else 0)
        chunks.append(list(legs[at : at + size]))
        at += size
    out: dict[int, list[Leg]] = {}
    free = list(scouts)
    for chunk in chunks:
        first = chunk[0].points[0] if chunk[0].points else free[0][1]
        tag, _ = min(free, key=lambda s: (distance(s[1], first), s[0]))
        free = [s for s in free if s[0] != tag]
        out[tag] = [_copy(leg) for leg in chunk]
    for tag, _ in free:
        out[tag] = [_copy(leg) for leg in reversed(legs)]
    return out


def _copy(leg: Leg) -> Leg:
    return Leg(leg.key, list(leg.points))


def ground_point(p: Point, terrain: Terrain, level: float | None = None) -> Point | None:
    """`p`, or the nearest pathable point at most REACH cells off (on `level` when given and the
    terrain knows heights); None: none."""
    height = getattr(terrain, "height", None)

    def fits(q: Point) -> bool:
        if not terrain.is_pathable(q):
            return False
        return level is None or height is None or abs(height(q) - level) <= LEVEL

    if fits(p):
        return p
    for r in range(1, REACH + 1):
        ring = [(p[0] + dx, p[1] + dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1)]
        ring = [q for q in ring if max(abs(q[0] - p[0]), abs(q[1] - p[1])) == r]
        for q in sorted(ring, key=lambda q: distance(q, p)):
            if fits(q):
                return q
    return None


def key_of(kind: str, p: Point) -> str:
    return f"{kind}@{p[0]:.0f},{p[1]:.0f}"


# ---------------------------------------------------------------- the behavior


class ScoutRun(BehaviorBase):
    id = "scout_run"
    in_army_share = False  # a scout is not the army's (a worker would find no room in it)
    # the key sends the units he has selected: a worker of them too, and on its whole run
    # (lease.leave_selected_workers leaves the others alone; deviation 348)
    takes_selected = True

    def __init__(self, cfg: ScoutRunConfig) -> None:
        super().__init__(cfg)
        self.scout_cfg = cfg
        self.after: str = cfg.after  # a scenario may change it between runs
        self.runs: dict[int, Run] = {}
        self.hits = DamageWatch()
        self.main: Point | None = None  # their main, once known
        self.empty_starts: set[Point] = set()  # possible starts seen with no town hall
        self.done_keys: set[str] = set()  # legs done by the last batch (natural, main...)
        self.seen_structures: dict[int, str] = {}  # what the scouts saw: tag -> type
        self.seen_army: dict[int, str] = {}  # tag -> kind
        self.leaving: set[int] = set()  # watch: army tags said coming out
        self._leaving_new: dict[int, str] = {}
        self._leaving_at = 0.0
        self._new_at: float | None = None  # something new seen, not said yet
        self._said = Facts()
        self._said_at: float | None = None
        self._final_due = False  # a batch's final line is still to come
        self._finished = False  # a unit of the batch is done with its route (or died on it)
        self._lines: list[tuple[str, str]] = []  # (rule, text) to say
        self.final: str | None = None  # the last final line (the summary's)
        self.said: list[tuple[float, str, str]] = []  # (game time, rule, text) said
        self.events: list[dict[str, Any]] = []  # what happened (scenarios read it)
        self.counts: Counter[str] = Counter()
        self._loop = -1
        self._names: dict[str, str] = {}
        self._kinds: dict[str, str] = {}
        self.lease_of: Callable[[int], Lease | None] | None = None
        self.tag_state: Callable[[int, int], TagState] | None = None
        self.messages: Messages | None = None

    def wire(self, services: Services) -> None:
        self.lease_of = services.lease_of
        self.tag_state = services.tag_state
        self.messages = services.messages
        if self.messages is not None:
            from copilot.coach.rules import all_unit_names

            self._names = all_unit_names(self.messages.language)

    # ------------------------------------------------------------ the key

    def can_scout(self, u: UnitView, snap: Snapshot) -> bool:
        """An own unit that can go: alive, moving, taking orders (never a building, larva, an
        egg, something sieged, a burrowed unit that cannot move, an SCV building)."""
        if not snap.alive(u.tag) or u.is_structure or u.type_name in IMMOBILE:
            return False
        if u.is_burrowed and u.type_name not in BURROWED_MOVERS:
            return False
        return not (u.is_constructing or u.warping) and takes_orders(u)

    def press(self, snap: Snapshot) -> list[str]:
        """The scout key (or !scout) now: the units selected go, or the ones scouting among
        them come back. Returns what to say."""
        picked = [snap.own[t] for t in sorted(snap.selected) if t in snap.own]
        back = [u for u in picked if u.tag in self.runs and self.runs[u.tag].phase != STOP]
        if back:
            for u in back:
                self._call_back(self.runs[u.tag], snap)
            self.counts["called_back"] += len(back)
            self._event("called_back", snap, tags=[u.tag for u in back])
            return [self._said_line("scout_run_back", snap, what=self._names_of(back))[1]]
        movers = [u for u in picked if self.can_scout(u, snap) and u.tag not in self.runs]
        if not movers:
            return [self._said_line("scout_run_none", snap)[1]]
        movers.sort(key=lambda u: (-u.speed, u.tag))
        movers = movers[: self.scout_cfg.max_units]
        self.done_keys = set()
        for u in movers:
            self.runs[u.tag] = Run(
                u.tag, u.type_name, snap.loop, snap.time, u.is_flying, free_since=snap.time
            )
        self._learn_main(snap)
        self._plan([self.runs[u.tag] for u in movers], snap)
        self.counts["sent"] += len(movers)
        self._final_due, self._finished = True, False
        self._event("sent", snap, tags=[u.tag for u in movers], after=self.after)
        return [self._said_line("scout_run_sent", snap, what=self._names_of(movers))[1]]

    def _call_back(self, run: Run, snap: Snapshot) -> None:
        """The key again: it stops (one halt through its lease), or is forgotten when it has
        no lease now."""
        lease = self.lease_of(run.tag) if self.lease_of is not None else None
        if lease is not None and lease.behavior == self.id:
            run.phase = STOP
        else:
            self._forget(run, "called_back", snap)

    # ------------------------------------------------------------ the lease

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._update(snap)
        out: list[LeaseRequest] = []
        for run in list(self.runs.values()):
            if run.phase == STOP:
                continue
            lease = self.lease_of(run.tag) if self.lease_of is not None else None
            if lease is not None:
                if lease.behavior == self.id:
                    run.leased, run.free_since = True, None
                continue  # another behavior has it for a moment (a dodge): wait
            state = self.tag_state(run.tag, snap.loop) if self.tag_state is not None else None
            if run.leased and state is TagState.HUMAN_COOLDOWN:
                self._forget(run, "taken_back", snap)  # taken back (signal B)
                continue
            if run.free_since is None:
                run.free_since = snap.time
            wait = RESUME_S if run.leased else PENDING_S
            if snap.time - run.free_since > wait:
                self._forget(run, "let_go" if run.leased else "not_leased", snap)
                continue
            out.append(self.request(run.tag, reason=f"scout {run.phase}", asked=not run.leased))
        return out

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """Any order of his to a scouting unit (a group order too) takes it back: the run ends
        (his order is carried out; a group a-move is the lease's restore, any other group order
        takes the lease back: deviation 355)."""
        run = self.runs.get(tag)
        if run is None or observed.game_loop < run.start_loop:
            return
        self.runs.pop(tag)
        self.counts["taken_back"] += 1
        self.events.append({"event": "taken_back", "loop": loop, "tag": tag})
        self._final_check()

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        run = self.runs.get(unit.tag)
        if run is None:
            return None
        run.leased, run.free_since = True, None
        if run.phase == STOP:
            if run.halt_sent is None:
                run.halt_sent = snap.step
                return Command.halt()
            return None
        if run.phase == HOME and run.mineral is not None:
            if run.gather_sent is None:
                run.gather_sent = snap.step
            gather = GATHER.get(unit.type_name)
            return Command(gather, target_tag=run.mineral) if gather is not None else None
        if run.phase == ROUTE and snap.time < run.flee_until and run.flee_to is not None:
            return Command.move_to(run.flee_to)
        target = run.spot if run.phase in (HOME, WATCH) else run.target()
        if target is None:
            return None
        if run.phase == WATCH and distance(unit.position, target) <= self.scout_cfg.seen_radius:
            return None  # there: it stands (no move again and again to the exact point)
        return Command.move_to(target)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        run = self.runs.get(lease.tag)
        if run is None:
            return True
        if run.phase == STOP and run.halt_sent is not None and snap.step > run.halt_sent:
            self.runs.pop(lease.tag, None)
            self._final_check()
            return True
        return False

    def reporting(self) -> bool:
        """A scout is out: its report is the one said (the coach's scout is quiet)."""
        return bool(self.runs)

    # ------------------------------------------------------------ each step

    def _update(self, snap: Snapshot) -> None:
        if snap.loop == self._loop:
            return
        self._loop = snap.loop
        units = [snap.own[t] for t in self.runs if t in snap.own]
        self.hits.observe(snap, units)
        if self.main is None and self._learn_main(snap):
            self._plan([r for r in self.runs.values() if r.phase == ROUTE], snap)
        self._look(snap, units)
        for run in list(self.runs.values()):
            unit = snap.own.get(run.tag)
            if unit is None or run.tag in snap.dead:
                self._lost(run, snap)
                continue
            self._progress(run, unit, snap)

    def _progress(self, run: Run, unit: UnitView, snap: Snapshot) -> None:
        if run.phase == STOP:
            return
        now = snap.time
        if run.phase in (ROUTE, WATCH) and self._hurt(unit):
            self.counts["hurt"] += 1
            self._go_home(run, unit, snap, "hurt")
            self._lines.append(self._said_line("scout_run_hurt", snap, unit=self._name(unit)))
            self._finished = True  # what it saw is said (the batch's final line)
            self._final_check(snap)
            return
        if run.phase in (ROUTE, WATCH) and self.hits.hit_since(run.tag, snap.loop):
            shooter = self._shooter(unit, snap)
            self.counts["shot"] += 1
            self._event("shot", snap, tag=run.tag, at=unit.position, shooter=shooter)
            if run.phase == WATCH:
                self._go_home(run, unit, snap, "shot")
                return
            self._dodge(run, unit, shooter, snap)
        if run.phase == ROUTE:
            if now >= run.flee_until and run.leased:
                self._advance(run, unit, snap)
            if run.target() is None and now >= run.flee_until:
                self._route_end(run, unit, snap)
        elif run.phase == HOME:
            if run.mineral is not None:
                if run.gather_sent is not None and snap.step > run.gather_sent:
                    self._forget(run, "home", snap)
            elif (
                run.spot is None or distance(unit.position, run.spot) <= self.scout_cfg.home_radius
            ):
                self._forget(run, "home", snap)
        elif run.phase == WATCH:
            self._watch_army(unit, snap)

    def _advance(self, run: Run, unit: UnitView, snap: Snapshot) -> None:
        """Its targets reached (seen_radius) or given up (it stood still for stuck_s: it is as
        near as it gets). Not "no closer": the way to their natural can first lead away from it
        (out of our main by the ramp: the first scenario's SCV gave their natural up there)."""
        c, now = self.scout_cfg, snap.time
        while (target := run.target()) is not None:
            if distance(unit.position, target) <= c.seen_radius:
                self._next(run, seen=True)
                continue
            if run.aim != target or run.anchor is None:
                run.aim, run.anchor, run.moved_at = target, unit.position, now
            elif distance(unit.position, run.anchor) > MOVED:
                run.anchor, run.moved_at = unit.position, now
            elif now - run.moved_at >= c.stuck_s:
                self.counts["stuck"] += 1
                self._event("stuck", snap, tag=run.tag, target=target)
                self._next(run, seen=False)
                continue
            return

    def _next(self, run: Run, seen: bool) -> None:
        leg = run.legs[0]
        leg.points.pop(0)
        if not leg.points:
            run.legs.pop(0)
            if run.lap == 0:
                self.done_keys.add(leg.key)
                self.events.append({"event": "leg", "key": leg.key, "tag": run.tag, "seen": seen})

    def _route_end(self, run: Run, unit: UnitView, snap: Snapshot) -> None:
        """Its route is done: the final line once the batch is, then `after`."""
        if not run.route_done:
            run.route_done, self._finished = True, True
            self._event("route_done", snap, tag=run.tag, after=self.after)
            self._final_check(snap)
        if self.after == LOOP:
            legs = self._lap(run, unit, snap)
            if legs:
                run.legs, run.lap = legs, run.lap + 1
                return
        if self.after == WATCH:
            spot = self._watch_spot(unit, snap)
            if spot is not None:
                run.phase, run.spot = WATCH, spot
                self._event("watch", snap, tag=run.tag, spot=spot)
                return
        self._go_home(run, unit, snap, "route")

    def _lap(self, run: Run, unit: UnitView, snap: Snapshot) -> list[Leg]:
        """loop: its own legs again (the whole route once their main is known and it had
        possible starts), without the spots it was shot at."""
        plan = run.plan
        if self.main is not None and (not plan or plan[0].key.startswith("start@")):
            plan = self._route(snap, unit.position, done=set())
        legs = self._fit([_copy(leg) for leg in plan], unit, snap)
        return self._without(legs, run.threats)

    def _go_home(self, run: Run, unit: UnitView, snap: Snapshot, why: str) -> None:
        """Home: a worker to gather at our nearest town hall's minerals; anything else to our
        army, else our ramp (or start)."""
        run.phase, run.legs, run.flee_until = HOME, [], -1.0
        run.mineral = self._mineral(unit, snap) if unit.type_name in GATHER else None
        if run.mineral is None:
            run.spot = self._rally(unit, snap)
        self._event("home", snap, tag=run.tag, why=why, mineral=run.mineral, spot=run.spot)

    def _mineral(self, unit: UnitView, snap: Snapshot) -> int | None:
        halls = [
            u
            for u in snap.own.values()
            if u.type_name in TOWNHALLS and u.build_progress >= 1.0 and snap.alive(u.tag)
        ]
        for hall in sorted(halls, key=lambda h: distance(h.position, unit.position)):
            near = [
                (distance(p, hall.position), tag)
                for tag, p in snap.mineral_fields.items()
                if distance(p, hall.position) <= GATHER_FROM
            ]
            seen = [x for x in near if x[1] not in snap.snapshot_minerals]
            if near:
                return min(seen or near)[1]
        return None

    def _rally(self, unit: UnitView, snap: Snapshot) -> Point | None:
        army = [u.position for u in own_army(snap) if u.tag not in self.runs]
        if army:
            return self._fit_point(centroid(army), unit, snap)
        base = snap.base
        if base is None:
            return None
        return base.ramp or base.start

    def _watch_spot(self, unit: UnitView, snap: Snapshot) -> Point | None:
        """watch_distance out of their natural (their main when it has none), toward our start
        (else where the scout is)."""
        if self.main is None:
            return None
        natural = natural_of(self.main, snap.expansions, self._starts(snap)) or self.main
        ours = snap.base.start if snap.base is not None else unit.position
        toward = normalize(sub(ours, natural))
        if toward is None:
            return None
        return self._fit_point(
            add(natural, scale(toward, self.scout_cfg.watch_distance)), unit, snap
        )

    def _hurt(self, unit: UnitView) -> bool:
        most = unit.health_max + unit.shield_max
        share = unit.hit_points / most if most > 0 else unit.health_percentage
        return share < self.scout_cfg.hp_share

    def _shooter(self, unit: UnitView, snap: Snapshot) -> Point | None:
        """The nearest enemy within SHOOTER_RADIUS that can reach the unit (its air range for a
        flyer; a bunker too); None: none seen."""

        def reaches(e: UnitView) -> bool:
            if e.type_name in DEFENSE_WITHOUT_WEAPON:
                return True
            return (e.air_range if unit.is_flying else e.ground_range) > 0

        near = [
            e
            for e in (*snap.enemies, *snap.enemy_defense, *snap.enemy_structures)
            if reaches(e) and distance(e.position, unit.position) <= SHOOTER_RADIUS
        ]
        if not near:
            return None
        return min(near, key=lambda e: distance(e.position, unit.position)).position

    def _dodge(self, run: Run, unit: UnitView, shooter: Point | None, snap: Snapshot) -> None:
        """Shot: away from the shooter first (none seen: back toward our start), then on without
        the targets near it."""
        here = unit.position
        where = shooter or here
        run.threats.append(where)
        if shooter is not None:
            away = normalize(sub(here, shooter))
        else:
            home = snap.base.start if snap.base is not None else None
            away = normalize(sub(home, here)) if home is not None else None
        if away is not None and self.scout_cfg.flee_s > 0:
            flee = self._fit_point(add(here, scale(away, FLEE_DISTANCE)), unit, snap)
            if flee is not None:
                run.flee_to, run.flee_until = flee, snap.time + self.scout_cfg.flee_s
        run.legs = self._without(run.legs, [where], run)
        run.aim = None

    def _without(
        self, legs: list[Leg], threats: Sequence[Point], run: Run | None = None
    ) -> list[Leg]:
        """The legs without their points near the threats; `run`: a leg left empty counts as
        done for it, skipped (its event)."""
        radius = self.scout_cfg.avoid_radius
        for leg in legs:
            leg.points = [p for p in leg.points if all(distance(p, t) > radius for t in threats)]
            if not leg.points and run is not None and run.lap == 0:
                self.done_keys.add(leg.key)
                self.events.append({"event": "leg", "key": leg.key, "tag": run.tag, "seen": False})
        return [leg for leg in legs if leg.points]

    def _lost(self, run: Run, snap: Snapshot) -> None:
        """It died: its legs go to the scout of the batch nearest them."""
        self.runs.pop(run.tag, None)
        self.counts["lost"] += 1
        self._finished = True  # what it saw is said
        self._event("lost", snap, tag=run.tag)
        self._lines.append(self._said_line("scout_run_lost", snap, unit=self._type_name(run)))
        left = [leg for leg in run.legs if leg.points]
        others = [r for r in self.runs.values() if r.phase == ROUTE and r.tag in snap.own]
        if left and others:
            first = left[0].points[0]
            heir = min(others, key=lambda r: distance(snap.own[r.tag].position, first))
            heir.legs += self._fit(left, snap.own[heir.tag], snap)
        self._final_check(snap)

    def _forget(self, run: Run, why: str, snap: Snapshot) -> None:
        if self.runs.pop(run.tag, None) is None:
            return
        self.counts[why] += 1
        self._event(why, snap, tag=run.tag)
        self._final_check(snap)

    # ------------------------------------------------------------ the route

    def _starts(self, snap: Snapshot) -> list[Point]:
        ours = [snap.base.start] if snap.base is not None else []
        return [*ours, *snap.enemy_starts]

    def _learn_main(self, snap: Snapshot) -> bool:
        """Their main: the only possible start, one with a town hall seen, or the last one not
        seen empty. True when it is known now and was not before."""
        if self.main is not None:
            return False
        starts = list(snap.enemy_starts)
        for s in starts:
            if any(distance(h, s) <= BASE_SPOT for h in snap.enemy_halls):
                self.main = s
            elif snap.sight.visible(s):
                self.empty_starts.add(s)
        if self.main is None:
            left = [s for s in starts if s not in self.empty_starts]
            if len(left) == 1:
                self.main = left[0]
        if self.main is not None:
            self.events.append({"event": "main", "loop": snap.loop, "at": self.main})
        return self.main is not None

    def _route(self, snap: Snapshot, origin: Point, done: set[str]) -> list[Leg]:
        """The legs, unfitted: with their main known, its natural, the main round, its next
        bases; else the possible starts not seen empty, nearest `origin` first."""
        main = self.main
        if main is None:
            starts = [s for s in snap.enemy_starts if s not in self.empty_starts]
            starts.sort(key=lambda s: distance(s, origin))
            return [Leg(key_of("start", s), [s]) for s in starts if key_of("start", s) not in done]
        c = self.scout_cfg
        every = self._starts(snap)
        natural = natural_of(main, snap.expansions, every)
        legs = []
        if natural is not None and "natural" not in done:
            legs.append(Leg("natural", [natural]))
        if "main" not in done:
            tour = main_tour(main, snap.mineral_fields.values(), c.tour_radius)
            legs.append(Leg("main", walk_order(tour, natural or origin)))
        ours = snap.base.start if snap.base is not None else None
        for b in next_bases(main, natural, ours, snap.expansions, every, c.bases):
            if key_of("base", b) not in done:
                legs.append(Leg(key_of("base", b), [b]))
        return legs

    def _plan(self, runs: Sequence[Run], snap: Snapshot) -> None:
        """The batch's route split among its runs (each fitted to its unit)."""
        scouts = [(r.tag, snap.own[r.tag].position) for r in runs if r.tag in snap.own]
        if not scouts:
            return
        origin = centroid([p for _, p in scouts])
        parts = split_legs(self._route(snap, origin, self.done_keys), scouts)
        for run in runs:
            unit = snap.own.get(run.tag)
            if unit is None:
                continue
            run.plan = [_copy(leg) for leg in parts.get(run.tag, [])]
            run.legs = self._without(self._fit(parts.get(run.tag, []), unit, snap), run.threats)
            run.aim = None
        self._event("plan", snap, legs={r.tag: [leg.key for leg in r.legs] for r in runs})

    def _fit(self, legs: list[Leg], unit: UnitView, snap: Snapshot) -> list[Leg]:
        out = []
        for leg in legs:
            on_main = leg.key == "main"
            points = [
                q for p in leg.points if (q := self._fit_point(p, unit, snap, on_main)) is not None
            ]
            if points:
                out.append(Leg(leg.key, points))
        return out

    def _fit_point(
        self, p: Point, unit: UnitView, snap: Snapshot, on_main: bool = False
    ) -> Point | None:
        """A flyer goes straight; a ground unit to a pathable point near (`on_main`: on their
        main's level, the round of their main; their natural may be as near their main, and
        down its ramp)."""
        if unit.is_flying:
            return p
        level = None
        height = getattr(snap.terrain, "height", None)
        if on_main and height is not None and self.main is not None:
            level = height(self.main)
        return ground_point(p, snap.terrain, level)

    # ------------------------------------------------------------ what they see

    def _kind(self, type_name: str) -> str:
        kind = self._kinds.get(type_name)
        if kind is None:
            kind = self._kinds[type_name] = canonical(base_form(type_name))
        return kind

    def _look(self, snap: Snapshot, units: Sequence[UnitView]) -> None:
        for tag in snap.dead:
            self.seen_structures.pop(tag, None)
            self.seen_army.pop(tag, None)
        if not units:
            return
        r = self.scout_cfg.look_radius
        spots = [u.position for u in units]
        # a scout on watch says the army it sees as coming out (_watch_army), not as seen
        roaming = [u.position for u in units if self.runs[u.tag].phase != WATCH]

        def near(e: UnitView, points: Sequence[Point]) -> bool:
            return any(distance(e.position, p) <= r + e.radius for p in points)

        for s in snap.enemy_structures:
            if s.type_name in CREEP or not near(s, spots):
                continue
            if self.seen_structures.get(s.tag) != s.type_name:
                self.seen_structures[s.tag] = s.type_name
                self._new_at = snap.time
        for e in enemy_army(snap):
            if e.tag not in self.seen_army and near(e, roaming):
                self.seen_army[e.tag] = self._kind(e.type_name)
                self._new_at = snap.time

    def facts(self) -> Facts:
        bases = gas = 0
        kinds: Counter[str] = Counter()
        for type_name in self.seen_structures.values():
            if type_name in TOWNHALLS or base_form(type_name) in TOWNHALLS:
                bases += 1
            elif type_name in GAS:
                gas += 1
            elif type_name not in SUPPLY:
                kinds[self._kind(type_name)] += 1
        army = Counter(self.seen_army.values())
        return Facts(bases, gas, _most(kinds), _most(army))

    def words(self, facts: Facts, since: Facts | None = None) -> list[str]:
        """What `facts` has that `since` did not ("两个基地", "三个兵营、一个工厂", "兵力：六个陆
        战队员"); all of it without `since`."""  # noqa: RUF002 (the lines, full-width)
        m = self.messages
        if m is None:
            return []
        parts: list[str] = []
        if facts.bases and (since is None or facts.bases != since.bases):
            parts.append(m.many(facts.bases, m.reminder("scout_run_base")))
        if facts.gas and (since is None or facts.gas != since.gas):
            parts.append(m.many(facts.gas, m.reminder("scout_gas")))
        before = dict(since.buildings) if since is not None else {}
        changed = [(k, n) for k, n in facts.buildings if before.get(k) != n][:MAX_KINDS]
        if changed:
            parts.append(m.joined([m.many(n, self._word(k)) for k, n in changed], pause=True))
        if facts.army and (since is None or facts.army != since.army):
            army = [m.many(n, self._word(k)) for k, n in facts.army[:MAX_KINDS]]
            parts.append(m.reminder("scout_run_army").format(what=m.joined(army, pause=True)))
        return parts

    def _watch_army(self, unit: UnitView, snap: Snapshot) -> None:
        r = self.scout_cfg.look_radius
        for e in enemy_army(snap):
            if e.tag in self.leaving or e.tag in self._leaving_new:
                continue
            if distance(e.position, unit.position) <= r + e.radius:
                self._leaving_new[e.tag] = self._kind(e.type_name)
                self._leaving_at = snap.time

    # ------------------------------------------------------------ the words

    def say_lines(self, snap: Snapshot) -> list[tuple[str, str]]:
        """The lines to say now: what happened (lost, hurt, the final), then what is new."""
        if self.messages is None:
            self._lines = []
            return []
        out, self._lines = self._lines, []
        c, now = self.scout_cfg, snap.time
        gap_ok = self._said_at is None or now - self._said_at >= c.report_gap_s
        if self._new_at is not None and now - self._new_at >= c.settle_s and gap_ok:
            self._new_at = None
            facts = self.facts()
            parts = self.words(facts, self._said)
            if parts:
                text = self.messages.joined(parts)
                out.append(self._said_line("scout_run_seen", snap, what=text))
                self._said, self._said_at = facts, now
        if self._leaving_new and now - self._leaving_at >= c.settle_s:
            kinds = _most(Counter(self._leaving_new.values()))[:MAX_KINDS]
            m = self.messages
            what = m.joined([m.many(n, self._word(k)) for k, n in kinds], pause=True)
            out.append(self._said_line("scout_run_leaving", snap, what=what))
            self.leaving |= set(self._leaving_new)
            self._leaving_new = {}
            self._event("leaving", snap, kinds=kinds)
        return out

    def _final_check(self, snap: Snapshot | None = None) -> None:
        """The batch's final line, once no scout of it is still on its first route; none when
        every one was taken or called back before it was done (he knows)."""
        if not self._final_due or any(
            r.phase == ROUTE and r.lap == 0 and not r.route_done for r in self.runs.values()
        ):
            return
        self._final_due = False
        if self.messages is None or not self._finished:
            return
        facts = self.facts()
        parts = self.words(facts)
        what = self.messages.joined(parts) if parts else self.messages.reminder("scout_run_nothing")
        self.final = self.messages.reminder("scout_run_done").format(what=what)
        self._lines.append(("scout_run_done", self.final))
        if snap is not None:
            self.said.append((round(snap.time, 1), "scout_run_done", self.final))
        self._said, self._new_at = facts, None

    def _said_line(self, rule: str, snap: Snapshot, **fields: str) -> tuple[str, str]:
        text = self._line(rule, **fields)
        self.said.append((round(snap.time, 1), rule, text))
        return (rule, text)

    def _line(self, key: str, **fields: str) -> str:
        if self.messages is None:
            return key
        return self.messages.reminder(key).format(**fields)

    def _word(self, type_name: str) -> str:
        return self._names.get(type_name) or type_name.title()

    def _name(self, unit: UnitView) -> str:
        return self._word(self._kind(unit.type_name))

    def _type_name(self, run: Run) -> str:
        return self._word(self._kind(run.type_name))

    def _names_of(self, units: Sequence[UnitView]) -> str:
        """ "一个工程车", "两只小狗" (counted by kind)."""
        if self.messages is None:
            return ",".join(u.type_name for u in units)
        kinds = _most(Counter(self._kind(u.type_name) for u in units))
        m = self.messages
        return m.joined([m.many(n, self._word(k)) for k, n in kinds], pause=True)

    def _event(self, event: str, snap: Snapshot, **fields: Any) -> None:
        self.events.append({"event": event, "loop": snap.loop, "t": round(snap.time, 1), **fields})

    # ------------------------------------------------------------ the summary

    def report(self) -> dict[str, Any]:
        out: dict[str, Any] = {k: self.counts.get(k, 0) for k in REPORTED}
        out["after"] = self.after
        if self.final:
            out["line"] = self.final
        return out


REPORTED = ("sent", "called_back", "taken_back", "lost", "shot", "hurt", "stuck", "home")


def _most(counts: Counter[str]) -> tuple[tuple[str, int], ...]:
    return tuple(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
