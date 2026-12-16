"""auto_deploy: units that fight deployed (sieged, burrowed) deploy once they stop, undeploy for
your order to go somewhere, go there, and deploy again, each kind at its own place (Steven,
2026-11-26; deviation 185). Shared by every race; the units are a table in config/default.yaml
(`macro.auto_deploy.units`: Terran's siege tank, widow mine and liberator; Zerg and Protoss
add theirs). A row with `auto: false` is left to you: the liberator by default (Steven,
2026-12-14, "拿掉解放者"; deviation 297).

  Steven: "有些兵种(比如寡妇雷和坦克), 默认都让它们埋地或者架起。但是如果我让它们往一个地方 A, 系统
  能自动帮我把它们收起来、移动, 然后再重新放下去吗? 我不想每次都手动收放", "其他有些类似的兵种也都
  可以照做" and "当然要根据兵种的不同情况, 选择不同的埋设位置。比如说, 寡妇雷稍微靠前埋一点, 坦克
  可能往后架一点。", and of the liberator: "人族好像也有一个飞机, 也有类似的特性".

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
                `too_close`: it deploys where it is. After an undeploy for your order, not
                before it walked `far` (no unsiege-siege on the spot). Under your order to a far
                point, it goes on resume_quiet_s (5) after the last enemy within reach + the
                larger of quiet_margin and engage_margin left: undeploy, then that order (yours,
                never the unit's current one: an attack the game picked)
  stopped       mobile with no order (or hold, stop) for settle_s (2), or arrive_s (1) where
                your order to two or more units took it: it deploys. After such an order it first
                walks to its place (below), at most max_adjust (6) from where it stopped; once
                more if that walk stopped short (MAX_WALKS: the army in its way), then it deploys
  yours        you deploy or undeploy it yourself (E, ...): nothing automatic for respect_s
                (10), until your next order to it
  air           a row with keep_for_air (the liberator: 9): enemy air that close, it stays
                mobile (its ground mode cannot shoot air), neither on the way nor stopped
  safe first    a row with wait_safe (the observer, the overseer: 2026-11-26, "挨打时先躲, 部署
                等它安全"): while an enemy has it within its range + reach_margin or it was
                just hit (`unsafe`: SupportSafety.exposed, the pipeline wires it) it does not
                deploy, neither on the way nor stopped. support_safety (55, above auto_deploy)
                takes it out of fire, and turns a deployed one mobile again first
A row with no `reach` (no weapon: the observer's surveillance, the overseer's oversight) never
deploys on the way: only once stopped. Your order undeploys it and is carried out, as above.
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

A row with `at_spot` deploys at a point (the liberator's circle): its place is that point, at
most cast_range + max_adjust away (it flies in range itself), not a walk. Alone (no order to a
group) the point is `offset` before it, toward the nearest enemy within enemy_radius, else away
from our main base; with a group and no army in it, `offset` before where it stopped. On the
way, the point is the nearest enemy ground unit in reach (its circle covers them).

Zerg's rows (Steven, 2026-11-26: "你 A 或移动它们时, 拔起、走过去, 到了在菌毯上扎下"):
  lurker      burrows at the army's front (`ahead`), and on the way like a tank
  crawlers    a spine or spore crawler (`engage: false`: never on the way) roots where it stops,
              `on_creep`: at the nearest free spot with creep under its whole footprint
              (`footprint` x `footprint` cells, placeable, no building on them), at most
              max_adjust from where it stopped. None there: it stays uprooted, says "no_creep"
              once (a notice), and roots once creep comes (a tumor); it is never sent anywhere
              else (your destination stays yours). The creep is the game's grid, read in
              bot_query one step late; before it is read, the root goes where the crawler stands.

Other behaviors read `holding(tag, loop)` (common logic's march, 2026-11-26: deploy goes first):
True while auto_deploy has the unit (deployed, deploying, undeploying for your order, walking to
its place, going on after a deploy on the way); not while it walks under your order. And
`deployed_types`: the deployed forms (never part of a group on the move).

Steven's rule kept (deviation 185): it only deploys, undeploys and walks the last cells. It never
picks another destination than yours. Leases are casts (LeaseRequest.cast, deviation 182): one
command, done the next step, restore "keep", in no lease cap; macro leases, so a sieged tank (an
immobile unit for micro) may be leased. priority 38, below every micro behavior (auto_join 40,
kite 45...): a unit one of them holds is left to it. A unit you ordered by itself within
`min_human_quiet_ms` (2 s) is not deployed (the lease rule), but your order is carried out at once.
remind: "deploy_now" when one would deploy, "undeploy_now" when your order needs an undeploy.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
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
from copilot.micro.base import Services
from copilot.micro.behaviors.support_safety import SupportSafety
from copilot.micro.geometry import add, gap, normalize, path_clear, scale, sub
from copilot.races.base import RaceProfile
from copilot.snapshot import GridCreep, ObservedCommand, Point, Snapshot, UnitView, distance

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
# holding(): a plan older than this says nothing (2 s: a realtime step can skip a few loops)
HELD_STALE_LOOPS = 45
# a plan after more pipeline steps than this without one starts afresh (it was off)
MISSED_STEPS = 2
# bot_query reads the creep grid while a crawler (an on_creep row) was seen this recently
GROUND_WANTED_LOOPS = 45
NO_CREEP = "no_creep"  # the notice: a crawler stopped where it cannot root
# walks to its place a stop: a second when the first stopped short (scenario zerg_deploy: the
# zerglings in a lurker's way to the front), then it deploys where it is
MAX_WALKS = 2
NO_CREEP_COOLDOWN_S = 15.0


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
    yours: frozenset[int]  # your deploy or undeploy of it (exact, generic and `also` ids)
    busy: frozenset[int]  # orders it has while deploying or undeploying
    row: DeployUnitConfig

    @classmethod
    def of(cls, mobile: str, row: DeployUnitConfig) -> Kind:
        deploy, undeploy = AbilityId[row.deploy].value, AbilityId[row.undeploy].value
        yours = ability_ids(row.deploy) | ability_ids(row.undeploy)
        also = frozenset(AbilityId[name].value for name in row.also)
        busy = frozenset({deploy, undeploy}) | also
        return cls(mobile, row.deployed, deploy, undeploy, yours | also, busy, row)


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
    ahead: float = 0.0  # base None: this much before where each stopped (a liberator's circle)

    def spot(self, position: Point, across: float) -> Point:
        side = (-self.facing[1], self.facing[0])
        own = dot(sub(position, self.mid), self.facing) + self.ahead
        along = own if self.base is None else self.base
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
    go: Order | None = None  # your order to a point it follows (gone on with after a deploy)
    march: March | None = None  # your last order to it with others
    walk_from: Point | None = None  # where your order set it off (no deploy on the way before far)
    interrupted: Order | None = None  # deployed on the way: the order to go on with
    last_enemy: int = 0  # loop an enemy was last in reach (while interrupted)
    resuming: bool = False  # undeployed to go on with `interrupted`
    still_since: int | None = None  # loop it was first seen stopped
    adjusted: bool = False  # it walked to its place (once a stop)
    walks: int = 0  # how often: a second walk when the first stopped short (MAX_WALKS)
    # your attack given as a move (no weapon: a widow mine): it still deploys on the way
    attack_move: bool = False
    respect_until: int = -1  # you deployed or undeployed it: nothing automatic till then
    no_creep: bool = False  # stopped where it cannot root (said once, until its next stop)


def middle(points: Iterable[Point]) -> Point | None:
    pts = list(points)
    if not pts:
        return None
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def dot(a: Point, b: Point) -> float:
    return a[0] * b[0] + a[1] * b[1]


def footprint_half(s: UnitView) -> float:
    """Half the side of a building's square, from its radius, rounded up to a half cell (a
    little larger than the footprint: a root next to it is never on it)."""
    return max(0.5, math.ceil(s.radius * 2.0) / 2.0)


def footprint_on_creep(ground: GridCreep, center: Point, size: int) -> bool:
    """Every cell of a size x size footprint at `center` has creep and is placeable."""
    x0, y0 = center[0] - size / 2, center[1] - size / 2
    for i in range(size):
        for j in range(size):
            cell = (x0 + i + 0.5, y0 + j + 0.5)
            if not (ground.creep(cell) and ground.placeable(cell)):
                return False
    return True


class AutoDeploy(MacroBase):
    id = "auto_deploy"
    cast_lease = True  # one-step commands in no lease cap (deviation 182)

    def __init__(self, cfg: AutoDeployConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.deploy_cfg = cfg
        self.kinds: dict[str, Kind] = {}
        for mobile, row in cfg.units.items():
            if not row.auto:  # all yours (the liberator by default, deviation 297)
                continue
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
        self.zones: dict[int, Point] = {}  # tag -> the point of its last deploy (at_spot)
        self._held: set[int] = set()  # holding(): the units it has, at its last plan
        self._held_loop = -(10**9)
        self._plan_step: int | None = None  # the pipeline step of its last plan
        # (unit, snapshot) -> in danger: a wait_safe row does not deploy (SupportSafety.exposed;
        # wire())
        self.unsafe: Callable[[UnitView, Snapshot], bool] | None = None
        # the game's creep and placement grids (bot_query; tests set it), for on_creep rows
        self.ground: GridCreep | None = None
        self._creep_rows = any(row.on_creep for row in cfg.units.values())
        self._ground_wanted = -(10**9)  # loop a unit of an on_creep row was last seen
        self._no_creep_new = False  # a unit stopped where it cannot root, not said yet
        self.stats = {
            "deploys": 0,  # stopped (and placed)
            "placed": 0,  # walked the last cells to its place
            "engaged": 0,  # deployed on the way
            "your_orders": 0,  # undeployed for your order
            "carried": 0,  # your order given again, once mobile
            "by_selection": 0,  # deployed units of your order seen by the selection only
            "resumed": 0,  # deployed on the way, then on again
            "yours": 0,  # you deployed or undeployed one yourself
            "no_creep": 0,  # stopped where no creep spot was near (an on_creep row)
        }

    def wire(self, services: Services) -> None:
        """An observer (a wait_safe row) in danger is support_safety's, which takes it out
        of fire first ("挨打时先躲, 部署等它安全", 2026-11-26)."""
        super().wire(services)
        safety = services.behavior("support_safety")
        if isinstance(safety, SupportSafety):
            self.unsafe = safety.exposed

    # ------------------------------------------------------------ for other behaviors

    @property
    def deployed_types(self) -> frozenset[str]:
        """The deployed forms of its table (sieged, burrowed): never part of a moving group."""
        return frozenset(kind.deployed for kind in self.kinds.values())

    def holding(self, tag: int, loop: int) -> bool:
        """auto_deploy has this unit now (its last plan, at most HELD_STALE_LOOPS old; mode
        off: never): deployed or deploying, undeploying for your order or about to give it, walking
        to its place, going on after a deploy on the way. Not while it walks under your order: a
        behavior that paces a group (march) may take it then, below auto_deploy's priority."""
        return loop - self._held_loop <= HELD_STALE_LOOPS and tag in self._held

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
        gaps = [gap(e.position, e.radius, u.position, u.radius) for e in near]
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
                before = self.tracks.get(u.tag)
                t = Track(respect_until=loop + self.respect_loops)
                if before is not None and before.yours is not None and before.yours_loop == loop:
                    t.yours, t.yours_loop = before.yours, before.yours_loop  # this step's order
                    t.march, t.go = before.march, before.go
                self.tracks[u.tag] = t
                self.stats["yours"] += 1
                continue
            t = Track()  # anything else of yours: what it did for you before is over
            self.tracks[u.tag] = t
            if not goes or target is None:
                continue  # stop, hold, another ability: it deploys once stopped
            t.march = march
            t.attack_move = observed.ability_id in ATTACKS  # a mine's may show as a move
            # deploying just now (our command a step ago may not show yet): as if deployed
            changing = self._doing(u, kind) or u.tag in self._sent
            point = observed.target_point is not None
            if u.type_name == kind.mobile and not changing:
                # it goes there by itself. No walk_from: only after an undeploy does it walk
                # `far` before deploying on the way again (a fight right here: deploy)
                t.go = Order(observed.ability_id, observed.target_point, None) if point else None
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
        if self._plan_step is not None and snap.step - self._plan_step > MISSED_STEPS:
            # steps without a plan (the copilot or auto_deploy was off): you may have moved,
            # sieged or unsieged them meanwhile, so nothing from before is carried on
            self.tracks, self._sent = {}, {}
        self._plan_step = snap.step
        self.tracks = {t: k for t, k in self.tracks.items() if snap.alive(t)}
        self._sent = {t: at for t, at in self._sent.items() if snap.loop - at < self.pending_loops}
        self._hear(snap, units)
        threats = self.threats(snap)
        out: dict[int, tuple[Command, str]] = {}
        held: set[int] = set()
        taken: list[tuple[Point, float]] = []  # root spots planned this step (on_creep)
        for u in units:
            tag, kind = u.tag, self.kinds[u.type_name]
            t = self.tracks.setdefault(tag, Track())
            if kind.row.on_creep:
                self._ground_wanted = snap.loop  # bot_query reads the creep grid
            if t.yours is not None and snap.loop - t.yours_loop > self.order_loops:
                t.yours = None  # not carried out in time (remind mode, a lease refused)
            if (
                u.type_name == kind.deployed
                or self._doing(u, kind)
                or t.yours is not None
                or t.resuming
                or t.adjusted
                or tag in self._sent
            ):
                held.add(tag)
            if tag in self._sent or self._doing(u, kind):
                continue
            auto = snap.loop >= t.respect_until  # yours (you deployed it): nothing automatic
            gap = self.gap(u, kind, threats)
            if u.type_name == kind.deployed:
                if t.yours is not None:
                    out[tag] = (Command(kind.undeploy), YOUR_UNDEPLOY)
                elif t.interrupted is not None and auto:
                    margin = max(cfg.quiet_margin, kind.row.engage_margin)  # no flip-flop
                    if gap is not None and gap <= kind.row.reach + margin:
                        t.last_enemy = snap.loop
                    elif snap.loop - t.last_enemy >= self.resume_loops:
                        out[tag] = (Command(kind.undeploy), QUIET_UNDEPLOY)
                continue
            if t.yours is not None:
                out[tag] = (self._again(u, t.yours, t), YOUR_ORDER)
                continue
            if t.resuming and t.interrupted is not None:
                out[tag] = (self._again(u, t.interrupted, t), GO_ON)
                continue
            if not auto or self._air_near(u, kind, threats) or self._in_danger(u, kind, snap):
                # yours; or enemy air near a unit that stays mobile for it; or it gets away
                # first (support_safety), and its wait starts once it is safe
                t.still_since = None
                continue
            close = gap is not None and kind.row.too_close > 0 and gap <= kind.row.too_close
            if self._engage(u, kind, t, gap, close):
                out[tag] = (self._deploy(kind, self._engage_spot(u, kind, threats)), ENGAGE)
                held.add(tag)
                continue
            order = u.order
            if order is not None and order.ability_id not in STOPPED:
                t.still_since, t.no_creep = None, False
                continue
            if t.still_since is None:
                t.still_since = snap.loop
            if t.march is not None and snap.loop - t.march.loop > self.march_loops:
                t.march = None  # long ago: something else took it since (auto_join...)
            wait = self.settle_loops
            if t.march is not None:  # where your order took it: the army there too, or 2 x
                moving = self._army_moving(t.march, snap)
                wait = self.settle_loops * 2 if moving else self.arrive_loops
            if snap.loop - t.still_since < wait or close:
                continue
            spot = None if t.walks >= MAX_WALKS else self.place(u, kind, t, snap, threats)
            walk = spot is not None and distance(spot, u.position) > cfg.spot_tolerance
            if walk and spot is not None and not kind.row.at_spot:
                out[tag] = (Command.move_to(spot), TO_PLACE)
                held.add(tag)
                continue
            point = spot or u.position
            if kind.row.on_creep:
                root = self.creep_spot(u, kind, point, snap, taken)
                if root is None:  # no creep near: it stays as it is, said once
                    if not t.no_creep:
                        t.no_creep, self._no_creep_new = True, True
                        self.stats["no_creep"] += 1
                    continue
                point = root
            out[tag] = (self._deploy(kind, point), STOPPED_DEPLOY)
            held.add(tag)
        self._held, self._held_loop = held, snap.loop
        return out

    def _in_danger(self, u: UnitView, kind: Kind, snap: Snapshot) -> bool:
        """A wait_safe row in danger (support_safety's): it does not deploy now."""
        return kind.row.wait_safe and self.unsafe is not None and self.unsafe(u, snap)

    def creep_spot(
        self,
        u: UnitView,
        kind: Kind,
        near: Point,
        snap: Snapshot,
        taken: list[tuple[Point, float]] | None = None,
    ) -> Point | None:
        """An on_creep row's root: the spot nearest `near` with creep and placeable ground under
        every cell of its footprint and no building on it (ours, the enemy's, a root planned this
        step: `taken`, which it adds to), at most max_adjust from the unit. No grid read yet:
        `near` (the game answers if it is not)."""
        ground = self.ground
        if ground is None:
            return near
        size = kind.row.footprint
        half = size / 2
        most = self.deploy_cfg.max_adjust
        blocked = [
            (s.position, footprint_half(s))
            for s in snap.own.values()
            if s.is_structure and s.tag != u.tag
        ]
        blocked += [(s.position, footprint_half(s)) for s in snap.enemy_structures]
        blocked += taken or []
        off = 0.0 if size % 2 == 0 else 0.5  # an even side: its center on a grid point
        cx = math.floor(near[0] - off + 0.5) + off
        cy = math.floor(near[1] - off + 0.5) + off
        r = math.ceil(most) + 1
        spots = [(cx + dx, cy + dy) for dx in range(-r, r + 1) for dy in range(-r, r + 1)]
        spots.sort(key=lambda p: (distance(p, near), p))
        for p in spots:
            if distance(p, u.position) > most or not footprint_on_creep(ground, p, size):
                continue
            if any(abs(p[0] - b[0]) < half + h and abs(p[1] - b[1]) < half + h for b, h in blocked):
                continue
            if taken is not None:
                taken.append((p, half))
            return p
        return None

    def _air_near(
        self, u: UnitView, kind: Kind, threats: tuple[list[UnitView], list[UnitView]]
    ) -> bool:
        """Enemy air within the row's keep_for_air: it stays mobile (a liberator)."""
        most = kind.row.keep_for_air
        return most > 0 and any(distance(e.position, u.position) <= most for e in threats[1])

    def _engage_spot(
        self, u: UnitView, kind: Kind, threats: tuple[list[UnitView], list[UnitView]]
    ) -> Point:
        """Where it deploys on the way: where it is; at_spot, on the nearest ground enemy."""
        if not kind.row.at_spot or not threats[0]:
            return u.position
        return min(threats[0], key=lambda e: distance(e.position, u.position)).position

    def _engage(self, u: UnitView, kind: Kind, t: Track, gap: float | None, close: bool) -> bool:
        """An enemy came within its reach on the way (or while it stands): deploy there. Not
        a row with no reach (no weapon: an observer deploys once stopped only), nor one that
        deploys only where it stops (engage false: a crawler roots where you take it)."""
        if kind.row.reach <= 0 or not kind.row.engage:
            return False
        if gap is None or close or gap > kind.row.reach + kind.row.engage_margin:
            return False
        if t.walk_from is not None and distance(u.position, t.walk_from) < self.deploy_cfg.far:
            return False  # it just set off under your order: not back down on the spot
        order = u.order
        if order is None or order.ability_id in STOPPED or order.ability_id in ATTACKS:
            return True
        return order.ability_id in MOVES and (kind.row.on_move or t.adjusted or t.attack_move)

    @staticmethod
    def _again(u: UnitView, order: Order, t: Track) -> Command:
        """Your order once more; an attack to a unit with no weapon (a mobile widow mine)
        as a move to the same place: SC2 refuses an attack to it alone, NotSupported
        (scenario terran_deploy 2026-11-26, as the lease restore does: deviation 108), while
        your group's attack-move just moves it."""
        command = order.command()
        if command.ability_id in ATTACKS and u.weapon_cooldown < 0:
            t.attack_move = True
            return replace(command, ability_id=MOVE_MOVE)
        return command

    @staticmethod
    def _doing(u: UnitView, kind: Kind) -> bool:
        """Deploying or undeploying now."""
        return any(o.ability_id in kind.busy for o in u.orders)

    @staticmethod
    def _deploy(kind: Kind, spot: Point) -> Command:
        if kind.row.at_spot:
            return Command(kind.deploy, target_point=(float(spot[0]), float(spot[1])))
        return Command(kind.deploy)

    # ------------------------------------------------------------ its place

    def place(
        self,
        u: UnitView,
        kind: Kind,
        t: Track,
        snap: Snapshot,
        threats: tuple[list[UnitView], list[UnitView]] = ([], []),
    ) -> Point | None:
        """Its place after your order to a group, at most max_adjust from where it stopped
        (None: deploy where it is). An at_spot row alone: `offset` before it, toward the enemy."""
        march = t.march
        if kind.row.place == "here":
            return None
        if march is None:
            if not kind.row.at_spot:
                return None
            facing = self._alone_facing(u, snap, threats)
            return self._reachable(u, add(u.position, scale(facing, kind.row.offset)), kind, snap)
        if kind.mobile not in march.frames:
            self._line(march, kind, snap)
        frame = march.frames.get(kind.mobile)
        across = march.across.get(u.tag)
        if frame is None or across is None:
            return None
        return self._reachable(u, frame.spot(u.position, across), kind, snap)

    def _alone_facing(
        self, u: UnitView, snap: Snapshot, threats: tuple[list[UnitView], list[UnitView]]
    ) -> Point:
        """Toward the nearest enemy within enemy_radius, else away from our main base, else
        the way it faces."""
        near = [
            e
            for e in (*threats[0], *threats[1])
            if distance(e.position, u.position) <= self.deploy_cfg.enemy_radius
        ]
        if near:
            nearest = min(near, key=lambda e: distance(e.position, u.position))
            way = normalize(sub(nearest.position, u.position))
            if way is not None:
                return way
        if snap.base is not None:
            way = normalize(sub(u.position, snap.base.start))
            if way is not None:
                return way
        return (math.cos(u.facing), math.sin(u.facing))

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
        ahead = row.offset if row.at_spot and base is None else 0.0
        march.frames[kind.mobile] = Frame(mid, facing, base, ahead)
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

    def _reachable(self, u: UnitView, spot: Point, kind: Kind, snap: Snapshot) -> Point | None:
        """The spot, at most max_adjust from it (at_spot: + cast_range), on open ground
        (walking: all the way; a flier: no way needed, a point to deploy at: the point only),
        shortened toward it if needed; None when nothing near it is."""
        start = u.position
        most = self.deploy_cfg.max_adjust + (kind.row.cast_range if kind.row.at_spot else 0.0)
        length = distance(spot, start)
        if length > most:
            spot = add(start, scale(sub(spot, start), most / length)) if most > 0 else start
        terrain = snap.terrain
        for k in (1.0, 0.66, 0.33):
            p = add(start, scale(sub(spot, start), k))
            if kind.row.at_spot:
                ok = terrain.is_pathable(p)
            elif u.is_flying:
                ok = True
            else:
                ok = terrain.is_pathable(p) and path_clear(start, p, terrain)
            if ok:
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
            unit = snap.own.get(tag)
            if unit is not None and unit.is_structure:  # a crawler, rooted or not (the game's)
                ask = replace(ask, structure=True)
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
        if why in (ENGAGE, STOPPED_DEPLOY) and command.target_point is not None:
            self.zones[tag] = command.target_point
        if why == ENGAGE:
            # your order to a far point, gone on with once it is quiet (never the unit's own
            # order: an attack the game picked, or one on a unit that may die meanwhile)
            go = t.go
            far = go is not None and go.target_point is not None
            if go is not None and go.target_point is not None:
                far = distance(go.target_point, unit.position) > self.deploy_cfg.far
            t.interrupted = go if far else None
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
            point = t.yours is not None and t.yours.target_point is not None
            t.go = t.yours if point else None
            t.yours, t.walk_from, t.still_since = None, unit.position, None
            self.stats["carried"] += 1
        elif why == GO_ON:
            t.interrupted, t.resuming = None, False
            t.walk_from, t.still_since = unit.position, None
        elif why == TO_PLACE:
            t.adjusted, t.walks, t.still_since = True, t.walks + 1, None
            self.stats["placed"] += 1
        return command

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    async def bot_query(self, bot: Any) -> None:
        """The game's creep and placement grids for an on_creep row's root, read while one of
        its units was seen within GROUND_WANTED_LOOPS (copilot/bot.py: after the pipeline, once
        a step). Never a command."""
        wanted = self._ground_wanted  # against its last plan's loop: nothing asked of the bot
        if not self._creep_rows or wanted < 0 or self._held_loop - wanted > GROUND_WANTED_LOOPS:
            return
        self.ground = GridCreep(bot.state.creep.data_numpy, bot.game_info.placement_grid.data_numpy)

    def notice(self, snap: Snapshot) -> str | None:
        """A crawler stopped where no creep spot is near (on_creep): said once a stop, through
        the coach's queue (copilot/pipeline.py _notices), at most every NO_CREEP_COOLDOWN_S."""
        if not self._no_creep_new:
            return None
        self._no_creep_new = False
        return self.reminder(NO_CREEP, snap, NO_CREEP_COOLDOWN_S)

    def report(self) -> dict[str, Any]:
        """The summary's line (Copilot.reports)."""
        s = self.stats
        creep = f", {s['no_creep']} stopped off creep" if s["no_creep"] else ""
        return {
            **s,
            "line": f"deploy: {s['deploys']} deployed ({s['placed']} placed), "
            f"{s['engaged']} on the way, {s['your_orders']} undeployed for your order{creep}",
        }

    def remind(self, snap: Snapshot) -> str | None:
        whys = {why for _, why in self.plan(snap).values()}
        if YOUR_UNDEPLOY in whys:
            return self.reminder("undeploy_now", snap)
        if whys & {ENGAGE, STOPPED_DEPLOY, TO_PLACE}:  # TO_PLACE: never stepped in remind
            return self.reminder("deploy_now", snap)
        return None
