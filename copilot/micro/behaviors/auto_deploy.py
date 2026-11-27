"""auto_deploy: units that fight deployed (sieged, burrowed) deploy once they stop, undeploy for
your order to go somewhere, go there, and deploy again, each kind at its own place (Steven,
2026-11-26; deviation 183). Shared by every race; the units are a table in config/default.yaml
(`macro.auto_deploy.units`: Terran's siege tank and widow mine; Zerg and Protoss add theirs).

  Steven: "有些兵种(比如寡妇雷和坦克), 默认都让它们埋地或者架起。但是如果我让它们往一个地方 A, 系统
  能自动帮我把它们收起来、移动, 然后再重新放下去吗? 我不想每次都手动收放", "其他有些类似的兵种也都
  可以照做" and "当然要根据兵种的不同情况, 选择不同的埋设位置。比如说, 寡妇雷稍微靠前埋一点, 坦克
  可能往后架一点。"

Mode off / remind / auto, default auto; `!deploy off|remind|auto`. Every step, for each unit of a
kind in the table (finished, alive), in this order:

  your order    you order a deployed unit (A-move, move, right-click, patrol) to a point, or a
                unit, more than `far` (3) away: it undeploys and then gets your order again, the
                same target (within order_wait_s, 6). Not for an attack on an enemy within its
                reach (focus fire). SC2 drops a move to a sieged tank without an echo (scenario
                terran_siege, 2026-11-26), so a deployed unit you had selected when you gave an
                order to others counts as ordered too (raw `is_selected`)
  on the way    a mobile unit under an attack order (or idle, holding; a plain move only with
                `on_move`), with an enemy within `reach` + `engage_margin` and beyond
                `too_close`: it deploys where it is. Not before it walked `far` from where your
                order started it (no unsiege-siege on the spot). Under your order to a far
                point, it goes on resume_quiet_s (5) after the last enemy within reach +
                quiet_margin left: undeploy, then the same order
  stopped       mobile with no order (or hold, stop) for settle_s (2), or arrive_s (1) where
                your order to two or more units took it: it deploys. After such an order it first
                walks to its place (below), at most max_adjust (6) from where it stopped
  yours         you deploy or undeploy it yourself (E, ...): nothing automatic for respect_s
                (10), until your next order to it
No second command to a unit within pending_s (1) of the last: the game shows it a step later.

Its place (the row's `place`), against the army your order went to (its units but those of the
table: the bio), facing the nearest visible enemy within enemy_radius (15) of it, else the way
your order went:
  ahead       `offset` before the army's front (a widow mine: 4)
  behind      `offset` behind the army's rear (a siege tank: 3.5)
  with_army   where it stands along that line
  here        where it stopped (no walk)
Side by side, `spacing` apart (mines 3, more than their splash; tanks 2.5), in the order they
stand. An order to one unit alone: you are placing it, it deploys where it stops.

Steven's rule kept (deviation 183): it only deploys, undeploys and walks the last cells. It never
picks another destination than yours. Leases are casts (LeaseRequest.cast, deviation 180): one
command, done the next step, restore "keep", in no lease cap; macro leases, so a sieged tank (an
immobile unit for micro) may be leased. priority 38, below every micro behavior (auto_join 40,
kite 45...): a unit one of them holds is left to it. A unit you ordered by itself within
`min_human_quiet_ms` (2 s) is not deployed (the lease rule), but your order is carried out at once.
remind: "deploy_now" when one would deploy, "undeploy_now" when your order needs an undeploy.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoDeployConfig, DeployUnitConfig, seconds_to_loops
from copilot.lease.models import (
    ATTACK_ATTACK,
    HOLDPOSITION_HOLD,
    MOVE_MOVE,
    STOP_STOP,
    Command,
    Lease,
    LeaseRequest,
)
from copilot.macro.base import WORKERS, MacroBase
from copilot.micro.geometry import add, normalize, path_clear, scale, sub
from copilot.races.base import RaceProfile
from copilot.snapshot import ObservedCommand, Point, Snapshot, UnitView, distance

SMART = AbilityId.SMART.value
# your orders that send a unit somewhere: a right-click, a move, an attack (a-move), a patrol,
# with the generic ids SC2 may show instead of the exact ones
ATTACKS = frozenset({ATTACK_ATTACK, AbilityId.ATTACK.value, AbilityId.SCAN_MOVE.value})
MOVES = frozenset({SMART, MOVE_MOVE, AbilityId.MOVE.value, AbilityId.PATROL_PATROL.value})
GOES = ATTACKS | MOVES
STOPPED = frozenset({HOLDPOSITION_HOLD, STOP_STOP})

# why a command is planned (find_triggers' reason; step reads it)
YOUR_UNDEPLOY = "undeploy: your order"
QUIET_UNDEPLOY = "undeploy: quiet, go on"
YOUR_ORDER = "your order"
GO_ON = "go on: your order"
ENGAGE = "deploy: enemy in reach"
STOPPED_DEPLOY = "deploy: stopped"
TO_PLACE = "to its place"
CARRY_OUT = frozenset({YOUR_UNDEPLOY, YOUR_ORDER})  # your own order: no quiet time for it


def ability_ids(name: str) -> frozenset[int]:
    """The exact ability and its generic one when burnysc2 has it (BURROWDOWN_WIDOWMINE and
    BURROWDOWN): your command may show either."""
    ids = {AbilityId[name].value}
    generic = name.split("_")[0]
    if generic != name and generic in AbilityId.__members__:
        ids.add(AbilityId[generic].value)
    return frozenset(ids)


@dataclass(frozen=True)
class Kind:
    """One row of the table, with its ability ids."""

    mobile: str
    deployed: str
    deploy: int
    undeploy: int
    yours: frozenset[int]  # your deploy or undeploy of it (exact and generic ids)
    row: DeployUnitConfig

    @classmethod
    def of(cls, mobile: str, row: DeployUnitConfig) -> Kind:
        deploy, undeploy = AbilityId[row.deploy].value, AbilityId[row.undeploy].value
        yours = ability_ids(row.deploy) | ability_ids(row.undeploy)
        return cls(mobile, row.deployed, deploy, undeploy, yours, row)


@dataclass
class Order:
    """An order to give a unit (yours, carried out once it is mobile)."""

    ability_id: int
    target_point: Point | None = None
    target_tag: int | None = None

    def command(self) -> Command:
        return Command(self.ability_id, target_point=self.target_point, target_tag=self.target_tag)


@dataclass(frozen=True)
class Frame:
    """The line a kind is placed on: from `mid` (the army's middle), `facing` forward, and the
    distance along it (None: where each unit stopped)."""

    mid: Point
    facing: Point
    base: float | None

    def spot(self, position: Point, across: float) -> Point:
        side = (-self.facing[1], self.facing[0])
        along = dot(sub(position, self.mid), self.facing) if self.base is None else self.base
        return add(self.mid, add(scale(self.facing, along), scale(side, across)))


@dataclass
class March:
    """Your order to two or more units: where to and with whom. A kind's line is drawn once,
    when its first unit stopped; each unit's place on it once that unit stopped."""

    loop: int
    tags: frozenset[int]
    start: Point  # their middle when you gave it
    target: Point
    frames: dict[str, Frame] = field(default_factory=dict)  # kind (mobile name) -> its line
    across: dict[int, float] = field(default_factory=dict)  # tag -> its side-by-side slot


@dataclass
class Track:
    """What auto_deploy remembers of one unit."""

    yours: Order | None = None  # your order, to give once it is mobile again
    yours_loop: int = 0
    march: March | None = None  # your last order to it with others
    walk_from: Point | None = None  # where your order set it off (no deploy on the way before far)
    interrupted: Order | None = None  # deployed on the way: the order to go on with
    last_enemy: int = 0  # loop an enemy was last in reach (while interrupted)
    resuming: bool = False  # undeployed to go on with `interrupted`
    still_since: int | None = None  # loop it was first seen stopped
    adjusted: bool = False  # it walked to its place (once a stop)
    respect_until: int = -1  # you deployed or undeployed it: nothing automatic till then


def middle(points: Iterable[Point]) -> Point | None:
    pts = list(points)
    if not pts:
        return None
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1]


class AutoDeploy(MacroBase):
    id = "auto_deploy"
    cast = True  # one-step commands in no lease cap (deviation 180)

    def __init__(self, cfg: AutoDeployConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.deploy_cfg = cfg
        self.kinds: dict[str, Kind] = {}
        for mobile, row in cfg.units.items():
            kind = Kind.of(mobile, row)
            self.kinds[mobile] = kind
            self.kinds[row.deployed] = kind
        self.unit_types = frozenset(self.kinds)
        self.settle_loops = seconds_to_loops(cfg.settle_s)
        self.arrive_loops = seconds_to_loops(cfg.arrive_s)
        self.order_loops = seconds_to_loops(cfg.order_wait_s)
        self.respect_loops = seconds_to_loops(cfg.respect_s)
        self.resume_loops = seconds_to_loops(cfg.resume_quiet_s)
        self.pending_loops = seconds_to_loops(cfg.pending_s)
        self.march_loops = seconds_to_loops(cfg.march_s)
        self.tracks: dict[int, Track] = {}
        self._sent: dict[int, int] = {}  # tag -> loop of our last command
        self._heard: list[tuple[int, ObservedCommand]] = []  # your orders this step
        self._heard_loop = -1
        self._plan: dict[int, tuple[Command, str]] = {}
        self.stats = {
            "deploys": 0,  # stopped (and placed)
            "placed": 0,  # walked the last cells to its place
            "engaged": 0,  # deployed on the way
            "your_orders": 0,  # undeployed for your order
            "carried": 0,  # your order given again, once mobile
            "by_selection": 0,  # deployed units of your order seen by the selection only
            "resumed": 0,  # deployed on the way, then on again
            "yours": 0,  # you deployed or undeployed one yourself
        }

    # ------------------------------------------------------------ what is near

    def threats(self, snap: Snapshot) -> tuple[list[UnitView], list[UnitView]]:
        """Visible enemy army units and ground defense, ground and air (not cloaked ones)."""
        skip = snap.enemy_non_army
        army = [
            e
            for e in snap.enemies
            if e.type_name not in WORKERS and e.type_name not in skip and not e.cloaked
        ]
        ground = [e for e in army if not e.is_flying]
        ground += [d for d in snap.enemy_defense if d.ground_range > 0]
        return ground, [e for e in army if e.is_flying]

    def gap(
        self, u: UnitView, kind: Kind, threats: tuple[list[UnitView], list[UnitView]]
    ) -> float | None:
        """The nearest enemy it fights, edge to edge."""
        ground, air = threats
        near = [*ground, *air] if kind.row.air else ground
        gaps = [distance(e.position, u.position) - e.radius - u.radius for e in near]
        return min(gaps, default=None)

    def units(self, snap: Snapshot) -> list[UnitView]:
        return [
            u
            for u in snap.own.values()
            if u.type_name in self.kinds and u.build_progress >= 1.0 and snap.alive(u.tag)
        ]

    # ------------------------------------------------------------ you

    def note_human_command(self, tag: int, observed: Any, loop: int) -> None:
        """Your commands this step; plan() reads them with the snapshot."""
        if loop != self._heard_loop:
            self._heard_loop, self._heard = loop, []
        self._heard.append((tag, observed))

    def _hear(self, snap: Snapshot, units: list[UnitView]) -> None:
        """This step's orders of yours, each with its units: those in it, and the deployed ones
        you had selected (the game left them out)."""
        heard = self._heard if self._heard_loop == snap.loop else []
        self._heard, self._heard_loop = [], -1
        orders: dict[int, tuple[ObservedCommand, set[int]]] = {}
        for tag, observed in heard:
            orders.setdefault(id(observed), (observed, set()))[1].add(tag)
        deployed = {u.tag for u in units if u.type_name == self.kinds[u.type_name].deployed}
        for observed, tags in orders.values():
            if observed.ability_id in GOES:
                extra = (deployed & snap.selected) - set(observed.unit_tags)
                self.stats["by_selection"] += len(extra)
                tags |= extra
            self._order(observed, tags, snap)

    def _order(self, observed: ObservedCommand, tags: set[int], snap: Snapshot) -> None:
        loop = snap.loop
        alive = [snap.own[t] for t in sorted(tags) if snap.alive(t)]
        target = observed.target_point
        if target is None and observed.target_tag is not None:
            target = snap.positions.get(observed.target_tag)
        goes = observed.ability_id in GOES and target is not None
        march = None
        if goes and target is not None and len(alive) >= 2:
            start = middle(u.position for u in alive)
            assert start is not None
            march = March(loop, frozenset(u.tag for u in alive), start, target)
        for u in alive:
            kind = self.kinds.get(u.type_name)
            if kind is None:
                continue
            if observed.ability_id in kind.yours:  # your own deploy or undeploy
                self.tracks[u.tag] = Track(respect_until=loop + self.respect_loops)
                self.stats["yours"] += 1
                continue
            t = Track()  # anything else of yours: what it did for you before is over
            self.tracks[u.tag] = t
            if not goes or target is None:
                continue  # stop, hold, another ability: it deploys once stopped
            t.march = march
            if u.type_name == kind.mobile and not self._doing(u, kind):
                t.walk_from = u.position  # it goes there by itself
            elif distance(target, u.position) > self.deploy_cfg.far and not self._focus(
                u, kind, observed, snap
            ):
                t.yours = Order(observed.ability_id, observed.target_point, observed.target_tag)
                t.yours_loop = loop
            else:
                t.march = None  # it stays: nothing to place

    def _focus(self, u: UnitView, kind: Kind, observed: ObservedCommand, snap: Snapshot) -> bool:
        """An attack (or right-click) on an enemy within its reach: focus fire, it stays."""
        target = observed.target_tag
        if target is None or target in snap.own or target not in snap.positions:
            return False
        return distance(snap.positions[target], u.position) <= kind.row.reach + 1.0

    # ------------------------------------------------------------ plan

    def plan(self, snap: Snapshot) -> dict[int, tuple[Command, str]]:
        """The command for each unit this step, and why."""
        cfg = self.deploy_cfg
        units = self.units(snap)
        self.tracks = {t: k for t, k in self.tracks.items() if snap.alive(t)}
        self._sent = {t: at for t, at in self._sent.items() if snap.loop - at < self.pending_loops}
        self._hear(snap, units)
        threats = self.threats(snap)
        out: dict[int, tuple[Command, str]] = {}
        for u in units:
            tag, kind = u.tag, self.kinds[u.type_name]
            t = self.tracks.setdefault(tag, Track())
            if t.yours is not None and snap.loop - t.yours_loop > self.order_loops:
                t.yours = None  # not carried out in time (remind mode, a lease refused)
            if tag in self._sent or self._doing(u, kind):
                continue
            auto = snap.loop >= t.respect_until  # yours (you deployed it): nothing automatic
            gap = self.gap(u, kind, threats)
            if u.type_name == kind.deployed:
                if t.yours is not None:
                    out[tag] = (Command(kind.undeploy), YOUR_UNDEPLOY)
                elif t.interrupted is not None and auto:
                    if gap is not None and gap <= kind.row.reach + cfg.quiet_margin:
                        t.last_enemy = snap.loop
                    elif snap.loop - t.last_enemy >= self.resume_loops:
                        out[tag] = (Command(kind.undeploy), QUIET_UNDEPLOY)
                continue
            if t.yours is not None:
                out[tag] = (t.yours.command(), YOUR_ORDER)
                continue
            if t.resuming and t.interrupted is not None:
                out[tag] = (t.interrupted.command(), GO_ON)
                continue
            if not auto:
                t.still_since = None
                continue
            close = gap is not None and kind.row.too_close > 0 and gap <= kind.row.too_close
            if self._engage(u, kind, t, gap, close):
                out[tag] = (self._deploy(kind, u.position), ENGAGE)
                continue
            order = u.order
            if order is not None and order.ability_id not in STOPPED:
                t.still_since = None
                continue
            if t.still_since is None:
                t.still_since = snap.loop
            if t.march is not None and snap.loop - t.march.loop > self.march_loops:
                t.march = None  # long ago: something else took it since (auto_join...)
            wait = self.settle_loops
            if t.march is not None and not self._army_moving(t.march, snap):
                wait = self.arrive_loops  # where your order took it, the army there too
            if snap.loop - t.still_since < wait or close:
                continue
            spot = None if t.adjusted else self.place(u, kind, t, snap)
            walk = spot is not None and distance(spot, u.position) > cfg.spot_tolerance
            if walk and spot is not None and not kind.row.at_spot:
                out[tag] = (Command.move_to(spot), TO_PLACE)
                continue
            out[tag] = (self._deploy(kind, spot or u.position), STOPPED_DEPLOY)
        return out

    def _engage(self, u: UnitView, kind: Kind, t: Track, gap: float | None, close: bool) -> bool:
        """An enemy came within its reach on the way (or while it stands): deploy there."""
        if gap is None or close or gap > kind.row.reach + kind.row.engage_margin:
            return False
        if t.walk_from is not None and distance(u.position, t.walk_from) < self.deploy_cfg.far:
            return False  # it just set off under your order: not back down on the spot
        order = u.order
        if order is None or order.ability_id in STOPPED or order.ability_id in ATTACKS:
            return True
        return order.ability_id in MOVES and (kind.row.on_move or t.adjusted)

    @staticmethod
    def _doing(u: UnitView, kind: Kind) -> bool:
        """Deploying or undeploying now."""
        return any(o.ability_id in (kind.deploy, kind.undeploy) for o in u.orders)

    @staticmethod
    def _deploy(kind: Kind, spot: Point) -> Command:
        if kind.row.at_spot:
            return Command(kind.deploy, target_point=(float(spot[0]), float(spot[1])))
        return Command(kind.deploy)

    # ------------------------------------------------------------ its place

    def place(self, u: UnitView, kind: Kind, t: Track, snap: Snapshot) -> Point | None:
        """Its place after your order to a group, at most max_adjust from where it stopped
        (None: deploy where it is)."""
        march = t.march
        if march is None or kind.row.place == "here":
            return None
        if kind.mobile not in march.frames:
            self._line(march, kind, snap)
        frame = march.frames.get(kind.mobile)
        across = march.across.get(u.tag)
        if frame is None or across is None:
            return None
        spot = frame.spot(u.position, across)
        return self._reachable(u.position, spot, self.deploy_cfg.max_adjust, snap)

    def _line(self, march: March, kind: Kind, snap: Snapshot) -> None:
        """A kind's line and its units' slots on it, side by side in the order they stand."""
        row = kind.row
        group = [snap.own[tag] for tag in march.tags if snap.alive(tag)]
        mates = [g for g in group if g.type_name == kind.mobile]
        army = [g for g in group if g.type_name not in self.kinds and not g.is_flying]
        mid = middle(g.position for g in (army or mates))
        if mid is None or not mates:
            return
        facing = self._facing(march, mid, snap)
        side = (-facing[1], facing[0])
        along = {g.tag: dot(sub(g.position, mid), facing) for g in group}
        across = {g.tag: dot(sub(g.position, mid), side) for g in group}
        base: float | None = None
        if army and row.place == "ahead":
            base = max(along[g.tag] for g in army) + row.offset
        elif army and row.place == "behind":
            base = min(along[g.tag] for g in army) - row.offset
        march.frames[kind.mobile] = Frame(mid, facing, base)
        line = army or mates
        center = sum(across[g.tag] for g in line) / len(line)
        mates.sort(key=lambda g: (across[g.tag], g.tag))
        n = len(mates)
        for i, g in enumerate(mates):
            slot = center + (i - (n - 1) / 2) * row.spacing
            march.across[g.tag] = slot if row.spacing > 0 else across[g.tag]

    def _army_moving(self, march: March, snap: Snapshot) -> bool:
        """The army your order went to is still on its way (its ground units but the table's)."""
        for tag in march.tags:
            g = snap.own.get(tag)
            if g is None or g.type_name in self.kinds or g.is_flying or not snap.alive(tag):
                continue
            if g.order is not None and g.order.ability_id in GOES:
                return True
        return False

    def _facing(self, march: March, mid: Point, snap: Snapshot) -> Point:
        """Toward the nearest visible enemy army unit within enemy_radius, else the way your
        order went."""
        ground, air = self.threats(snap)
        near = [
            e for e in (*ground, *air) if distance(e.position, mid) <= self.deploy_cfg.enemy_radius
        ]
        if near:
            nearest = min(near, key=lambda e: distance(e.position, mid))
            way = normalize(sub(nearest.position, mid))
            if way is not None:
                return way
        for a, b in ((march.start, march.target), (mid, march.target)):
            way = normalize(sub(b, a))
            if way is not None:
                return way
        return (1.0, 0.0)

    @staticmethod
    def _reachable(start: Point, spot: Point, most: float, snap: Snapshot) -> Point | None:
        """The spot, at most `most` from start, on open ground: shortened toward start if
        needed; None when nothing near it is."""
        way = sub(spot, start)
        length = distance(spot, start)
        if length > most > 0:
            spot = add(start, scale(way, most / length))
        terrain = snap.terrain
        for k in (1.0, 0.66, 0.33):
            p = add(start, scale(sub(spot, start), k))
            if terrain.is_pathable(p) and path_clear(start, p, terrain):
                return p
        return None

    # ------------------------------------------------------------ Behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._plan = self.plan(snap)
        asks = []
        for tag, (_, why) in self._plan.items():
            ask = self.request(tag, reason=why)
            if why in CARRY_OUT:  # your own order, carried out: no quiet time for it
                ask = replace(ask, min_human_quiet_loops=0)
            asks.append(ask)
        return asks

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        planned = self._plan.pop(unit.tag, None)
        if planned is None:
            return None
        command, why = planned
        tag = unit.tag
        t = self.tracks.setdefault(tag, Track())
        self._sent[tag] = snap.loop
        if why == ENGAGE:
            order = unit.order  # your far order: gone on with once it is quiet
            if order is not None and order.ability_id in GOES and self._far(unit, order, snap):
                t.interrupted = Order(order.ability_id, order.target_point, order.target_tag)
            else:
                t.interrupted = None
            t.last_enemy, t.walk_from, t.still_since = snap.loop, None, None
            self.stats["engaged"] += 1
        elif why == STOPPED_DEPLOY:
            self.tracks[tag] = Track()  # deployed where it belongs: nothing pending
            self.stats["deploys"] += 1
        elif why == YOUR_UNDEPLOY:
            self.stats["your_orders"] += 1
        elif why == QUIET_UNDEPLOY:
            t.resuming = True
            self.stats["resumed"] += 1
        elif why == YOUR_ORDER:
            t.yours, t.walk_from, t.still_since = None, unit.position, None
            self.stats["carried"] += 1
        elif why == GO_ON:
            t.interrupted, t.resuming = None, False
            t.walk_from, t.still_since = unit.position, None
        elif why == TO_PLACE:
            t.adjusted, t.still_since = True, None
            self.stats["placed"] += 1
        return command

    def _far(self, unit: UnitView, order: Any, snap: Snapshot) -> bool:
        target = order.target_point
        if target is None and order.target_tag is not None:
            target = snap.positions.get(order.target_tag)
        return target is not None and distance(target, unit.position) > self.deploy_cfg.far

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def report(self) -> dict[str, Any]:
        """The summary's line (Copilot.reports)."""
        s = self.stats
        return {
            **s,
            "line": f"deploy: {s['deploys']} deployed ({s['placed']} placed), "
            f"{s['engaged']} on the way, {s['your_orders']} undeployed for your order",
        }

    def remind(self, snap: Snapshot) -> str | None:
        whys = {why for _, why in self.plan(snap).values()}
        if YOUR_UNDEPLOY in whys:
            return self.reminder("undeploy_now", snap)
        if whys & {ENGAGE, STOPPED_DEPLOY}:
            return self.reminder("deploy_now", snap)
        return None
