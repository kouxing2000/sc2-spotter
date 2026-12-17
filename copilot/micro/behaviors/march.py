"""march: an army you attack-move far goes together (Steven, 2026-11-26: "当我把一大堆部队 A 过去
的时候，能不能让他们保持阵型？不要有些跑得快的，比如辅助的飞机就直接飞过去在那瞎被别人打。").

When  your attack-move (ATTACK on a point; not a right-click move: you may be running) to at
      least `min_units` (6) own army units, `min_distance` (20) or more from their center, and
      the group mixed: support units in it, some at least `fast_ratio` (1.15) faster than its
      core, or front-liners with other ground fighters (Front, below). Each such order starts a
      march with those units and its point.
Core  the group's ground fighters of the slowest kind (speed within `fast_ratio` of the slowest:
      the game data's movement_speed, rule 3); with none on the ground, its slowest kind. The
      front: the farthest of the core along the march (start to point).
Pace  a fighter may lead the front by `lead` (3); a support unit (`support_types`: medivac,
      warp prism, observer, overseer, raven, a transport overlord) keeps `support_behind` (2)
      behind it. One that gets `slack` (1) past its line is leased and moved to its place on
      the line, again whenever the line has moved `repath` (2.5) on; it stays leased while the
      march goes on.
Ends  an enemy that fights (or a defense) within `engage_radius` (12) of the core (the front's
      units: not of the fast ones held ahead of it, which would free them 12 early to run on
      ahead; the march scenario's first run): every lease ends and the micro behaviors take
      over (a cast, deploy's siege or the stim, at once: it waits out no cooldown, deviation
      202); the front within `arrive_radius` (6)
      of the point; your next command to a unit (the lease is yours again, rule 4); or
      max_duration_s. A lease ends with restore "prior": your attack-move to your point.

Front (`front_first`; Steven, 2026-12-04: "让 Copilot 每次自动把那些重甲的放在前面") with
      front-liners (`front_types`, on the ground: marauder, hellbat, thor, zealot, immortal,
      archon, roach, ultralisk) and other ground fighters in it, a group is mixed (marines and
      marauders are as fast) and the others' line is `front_gap` (2) behind the farthest
      front-liner (never past the front + lead). One `slack` past it is leased and waits where
      it stands (stop, not hold position: the front line, walking, pushes it aside) until the
      line has come up to it, then follows on the line as the paced do. Not a walk back to the
      line: the line moves on at the front line's pace, so a unit walking back meets it half
      way and then follows it, at the same place at the same time as one that stood still, but
      through the front line coming the other way (the jam). Front-liners keep `lead` (charging
      zealots too); support units, flying fighters and deployed units as before. With no
      front-liner or no other ground fighter in the march, it is as before.

Hurt (`hurt_back`; Steven, 2026-12-17: "如果有血少的单位和血多的单位在A过去的时候，永远倾向于
      把血少的放后面"; deviation 356) a fighter (not a support unit) whose life and shields are
      below `hurt_ratio` (0.5) of the most it can have is hurt, until they are back at
      `healed_ratio` (0.6). With hurt and healthy fighters in it, a group is mixed (8 carriers, 3
      of them hurt) and a hurt one's line is at most `hurt_behind` (3) behind the healthy
      fighters' front: of its layer (a flyer behind the healthy flyers, a ground unit behind the
      healthy ground units; none there: the healthy ones' front). One `slack` past it waits where
      it stands and follows once the line has come by, as front_first's others: never a walk
      back through the army. The core's front is then its healthy units' (a hurt one waiting
      must not hold the front, and the fast held to it, back); a hurt front-liner is no front
      line. When the whole core is hurt it sets the pace and is not held (the healthy, faster,
      walk ahead of it anyway, up to `lead`; held behind them as well, it and they would wait
      for each other). All hurt or none: as before. The fight is not march's: once the march
      ends low_hp_retreat and the rest take the hurt as ever.

Units  own army units: a support unit, or one with a weapon. The game data gives a void ray and
      a carrier none (copilot/micro/air.py): `threats.weapon_ranges` arms them, here and for the
      enemy that ends a march (deviation 356: march had never paced Steven's carriers and void
      rays, 0 of his 107 attack-moves to 6 or more of them on 2026-12-17).

Deployed  a unit of `deployed_types` (sieged tank, burrowed mine, liberator in defender mode,
      burrowed lurker, phasing prism, observer or overseer in its fixed mode) or burrowed is
      not of the march while so: not counted for `min_units`, not of its core or its front,
      never paced (deploy's: deploy beats march, 2026-11-26). Undeployed it is of the march
      again (a tank is of its core). So is a unit auto_deploy says it has (`deploy_holds`:
      AutoDeploy.holding, the Terran session's; the pipeline wires it when auto_deploy is
      there): undeploying for your order, walking to its place. A lease march holds on one
      ends then with restore keep (deploy's cast rode on it: no attack-move back over it).
      auto_deploy's casts (priority 38) are above march's 20.

Deviation (rule 9, docs/progress.md): this behavior acts because of the order you just gave,
the opposite of min_human_quiet_ms (0 here) and keep_through_group_order. What it keeps: it only
sets the pace, never the destination: every unit gets your own attack-move back.
Leases are outside rule 5's army share (as kite's): pacing a fast unit must not keep the rest
of the micro from the army. priority 20, the lowest: any other behavior takes the unit first.
`!march on|off`.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from sc2.ids.ability_id import AbilityId

from copilot.config import MarchConfig, ThreatsConfig
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.air import Air
from copilot.micro.base import BehaviorBase, Services
from copilot.micro.behaviors.auto_deploy import AutoDeploy
from copilot.snapshot import WORKERS, ObservedCommand, Point, Snapshot, UnitView, distance

ATTACKS = frozenset(
    a.value for a in (AbilityId.ATTACK_ATTACK, AbilityId.ATTACK, AbilityId.SCAN_MOVE)
)


@dataclass
class March:
    key: tuple[int, int]  # (game loop, ability) of your order: one march per order
    tags: set[int]
    start: Point
    target: Point
    direction: Point
    loop: int
    over: bool = False
    sent: dict[int, Point] = field(default_factory=dict)  # leased unit -> its last line point
    waiting: set[int] = field(default_factory=set)  # stopped for the front line to pass
    # this step's Pace (state() is asked by done, find_triggers and each leased unit's step)
    cached: tuple[Snapshot, Pace | None] | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class Pace:
    """A march this step: its units alive, the core's front, the front-liners' front when
    the others keep behind it (front_first; None: not this march, or not now), and the hurt
    units held behind the healthy ones, each with its line (the docstring's Hurt)."""

    units: list[UnitView]
    front: float
    first: float | None = None
    behind: Mapping[int, float] = field(default_factory=dict)


def _unit(v: Point) -> Point | None:
    n = math.hypot(v[0], v[1])
    return (v[0] / n, v[1] / n) if n > 1e-9 else None


def along(p: Point, m: March) -> float:
    return (p[0] - m.start[0]) * m.direction[0] + (p[1] - m.start[1]) * m.direction[1]


class Marcher(BehaviorBase):
    id = "march"

    def __init__(self, cfg: MarchConfig, threats: ThreatsConfig | None = None) -> None:
        super().__init__(cfg)
        self.march = cfg
        self.in_army_share = False
        self.air = Air.of_config(threats)  # a void ray's, a carrier's weapon (the data has none)
        self.support = frozenset(cfg.support_types)
        self.deployed_types = frozenset(cfg.deployed_types)
        self.front_types = frozenset(cfg.front_types)
        self.front_first = cfg.front_first  # the scenario march_front turns it off a trial
        self.hurt_back = cfg.hurt_back  # the scenario march_hurt turns it off a trial
        self._hurt: set[int] = set()  # units hurt now (the hysteresis: hurt until healed_ratio)
        # (tag, loop) -> auto_deploy has it (AutoDeploy.holding; wire())
        self.deploy_holds: Callable[[int, int], bool] | None = None
        self.marches: list[March] = []
        self._pending: list[tuple[ObservedCommand, int]] = []  # your orders seen this step
        self._seen: set[tuple[int, int]] = set()
        self.started = 0  # marches this game (the summary's report)
        self.paced: set[int] = set()  # units paced this game
        self.let_pass: set[int] = set()  # units that waited for the front line this game
        self.hurt_held: set[int] = set()  # hurt units held behind the healthy this game

    def wire(self, services: Services) -> None:
        """auto_deploy's units are left to it (deploy beats march, 2026-11-26)."""
        deploy = services.behavior("auto_deploy")
        if isinstance(deploy, AutoDeploy):
            self.deploy_holds = deploy.holding

    # ------------------------------------------------------------ your orders

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """Every order of yours: an attack-move may start a march; any order ends the march's
        hold on that unit (the lease is yours again anyway)."""
        key = (observed.game_loop, observed.ability_id)
        for m in self.marches:
            if tag in m.tags and m.key != key:
                m.tags.discard(tag)
        if key in self._seen:
            return
        self._seen.add(key)
        if observed.ability_id in ATTACKS and observed.target_point is not None:
            self._pending.append((observed, loop))

    def _start(self, snap: Snapshot) -> None:
        c = self.march
        for observed, loop in self._pending:
            army = [
                snap.own[t]
                for t in observed.unit_tags
                if t in snap.own and self.army_unit(snap.own[t], snap)
            ]
            mobile = [u for u in army if not self.deployed(u, snap.loop)]  # the rest: later
            if len(mobile) < c.min_units or observed.target_point is None:
                continue
            start = (
                sum(u.position[0] for u in mobile) / len(mobile),
                sum(u.position[1] for u in mobile) / len(mobile),
            )
            target = observed.target_point
            if distance(start, target) < c.min_distance:
                continue
            direction = _unit((target[0] - start[0], target[1] - start[1]))
            if direction is None or not self.mixed(mobile):
                continue
            key = (observed.game_loop, observed.ability_id)
            self.marches.append(March(key, {u.tag for u in army}, start, target, direction, loop))
            self.started += 1
        self._pending = []
        self._seen = {k for k in self._seen if snap.loop - k[0] < 200}

    # ------------------------------------------------------------ the group

    def army_unit(self, u: UnitView, snap: Snapshot) -> bool:
        if u.type_name in self.support:
            return not u.is_structure
        if u.is_structure or u.type_name in snap.non_army or u.type_name in WORKERS:
            return False
        return self.air.armed(u)  # a void ray, a carrier: by threats.weapon_ranges

    def deployed(self, u: UnitView, loop: int) -> bool:
        """Sieged, burrowed, phasing, a fixed mode, or auto_deploy has it: deploy's, not of
        the march while so."""
        if u.is_burrowed or u.type_name in self.deployed_types:
            return True
        return self.deploy_holds is not None and self.deploy_holds(u.tag, loop)

    def core(self, units: list[UnitView]) -> list[UnitView]:
        """The ground fighters of the slowest kind; none on the ground: the slowest kind."""
        ground = [u for u in units if not u.is_flying and u.type_name not in self.support]
        pool = ground or [u for u in units if u.type_name not in self.support] or units
        slowest = min((u.speed for u in pool if u.speed > 0), default=0.0)
        if slowest <= 0:
            return pool
        return [u for u in pool if u.speed <= slowest * self.march.fast_ratio]

    def front_liner(self, u: UnitView) -> bool:
        return u.type_name in self.front_types and not u.is_flying

    def behind_front(self, u: UnitView) -> bool:
        """A ground fighter not of the front line: it walks behind it (front_first)."""
        name = u.type_name
        return not u.is_flying and name not in self.support and name not in self.front_types

    def front_and_rest(self, units: list[UnitView]) -> bool:
        """front_first's group: front-liners and other ground fighters."""
        return (
            self.front_first
            and any(self.front_liner(u) for u in units)
            and any(self.behind_front(u) for u in units)
        )

    def mixed(self, units: list[UnitView]) -> bool:
        if any(u.type_name in self.support for u in units) or self.front_and_rest(units):
            return True
        if self.hurt_tags(units):  # hurt and healthy: the hurt go behind
            return True
        core = {u.tag for u in self.core(units)}
        return any(u.tag not in core for u in units)

    # ------------------------------------------------------------ the hurt (deviation 356)

    def hurt(self, u: UnitView) -> bool:
        """Life and shields below hurt_ratio of the most it can have; once hurt, until they are
        back at healed_ratio (the hull's share alone when the maximum is unknown)."""
        most = u.health_max + u.shield_max
        share = u.hit_points / most if most > 0 else u.health_percentage
        if share < self.march.hurt_ratio or (
            u.tag in self._hurt and share < self.march.healed_ratio
        ):
            self._hurt.add(u.tag)
            return True
        self._hurt.discard(u.tag)
        return False

    def hurt_tags(self, units: list[UnitView]) -> set[int]:
        """The hurt fighters (not support units) of a group with healthy fighters too; all hurt
        or none: none (as before)."""
        if not self.hurt_back:
            return set()
        fighters = [u for u in units if u.type_name not in self.support]
        hurt = {u.tag for u in fighters if self.hurt(u)}
        return hurt if len(hurt) < len(fighters) else set()

    def held_behind(
        self, units: list[UnitView], core: list[UnitView], hurt: set[int], m: March
    ) -> dict[int, float]:
        """Each hurt unit held behind the healthy: its line, hurt_behind behind the healthy
        fighters' front of its layer (none there: of all). A core all hurt sets the pace: not
        held (the docstring's Hurt)."""
        if not hurt:
            return {}
        healthy = [u for u in units if u.tag not in hurt and u.type_name not in self.support]
        fronts: dict[bool, float] = {}
        for u in healthy:
            a = along(u.position, m)
            fronts[u.is_flying] = max(a, fronts.get(u.is_flying, a))
        anywhere = max(fronts.values())
        pace_setters = set() if any(u.tag not in hurt for u in core) else {u.tag for u in core}
        gap = self.march.hurt_behind
        return {
            u.tag: fronts.get(u.is_flying, anywhere) - gap
            for u in units
            if u.tag in hurt and u.tag not in pace_setters
        }

    # ------------------------------------------------------------ the lines

    def paced_line(self, u: UnitView, pace: Pace) -> float:
        """Its line without the hurt rule."""
        if u.type_name in self.support:
            return pace.front - self.march.support_behind
        most = pace.front + self.march.lead
        if pace.first is not None and self.behind_front(u):
            return min(most, pace.first - self.march.front_gap)
        return most

    def line(self, u: UnitView, pace: Pace) -> float:
        """How far along the march this unit may be."""
        line = self.paced_line(u, pace)
        behind = pace.behind.get(u.tag)
        return line if behind is None else min(line, behind)

    def waits(self, u: UnitView, pace: Pace) -> bool:
        """Past its line, it waits for the line to come by (front_first's others; a hurt unit
        held behind the healthy)."""
        return (pace.first is not None and self.behind_front(u)) or u.tag in pace.behind

    def held_hurt(self, u: UnitView, pace: Pace) -> bool:
        """The hurt rule is what holds it (its line is behind the paced one)."""
        behind = pace.behind.get(u.tag)
        return behind is not None and behind < self.paced_line(u, pace)

    def place(self, u: UnitView, m: March, allowed: float) -> Point:
        """Its place on the line: back along the march from where it is."""
        back = along(u.position, m) - allowed
        return (u.position[0] - m.direction[0] * back, u.position[1] - m.direction[1] * back)

    def state(self, m: March, snap: Snapshot) -> Pace | None:
        """The march's units alive and its fronts, or None when it is over (once a step)."""
        if m.cached is not None and m.cached[0] is snap:
            return m.cached[1]
        pace = self._state(m, snap)
        m.cached = (snap, pace)
        return pace

    def _state(self, m: March, snap: Snapshot) -> Pace | None:
        c = self.march
        units = [
            snap.own[t]
            for t in m.tags
            if t in snap.own and snap.alive(t) and not self.deployed(snap.own[t], snap.loop)
        ]
        if len(units) < 2 or snap.loop - m.loop > self.cfg.max_loops:
            return None
        foes = [e for e in snap.enemies if self.air.armed(e)]  # their void rays, carriers too
        foes += list(snap.enemy_defense)
        r = c.engage_radius
        core = self.core(units)
        if any(distance(e.position, u.position) <= r for e in foes for u in core):
            return None  # a fight at the front: everyone free, the micro takes over
        hurt = self.hurt_tags(units)
        pacing = [u for u in core if u.tag not in hurt] or core  # the hurt set no front
        front = max(along(u.position, m) for u in pacing)
        if along(m.target, m) - front <= c.arrive_radius:
            return None
        first = None
        if self.front_and_rest(units):
            liners = [
                along(u.position, m) for u in units if self.front_liner(u) and u.tag not in hurt
            ]
            first = max(liners) if liners else None  # hurt front-liners are no front line
        return Pace(units, front, first, self.held_behind(units, core, hurt, m))

    # ------------------------------------------------------------ Behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._start(snap)
        out = []
        for m in self.marches:
            pace = None if m.over else self.state(m, snap)
            if pace is None:
                m.over = True
                continue
            for u in pace.units:
                if u.tag in m.sent:
                    continue
                ahead = along(u.position, m) - self.line(u, pace)
                if ahead > self.march.slack:
                    why = f"{ahead:.1f} past its line"
                    why += ", hurt: behind the healthy" if self.held_hurt(u, pace) else ""
                    out.append(self.request(u.tag, reason=why))
        self.marches = [m for m in self.marches if not m.over or m.sent]
        if self._hurt:
            self._hurt.intersection_update(snap.own)  # the dead and gone
        return out

    def _march_of(self, tag: int) -> March | None:
        return next((m for m in self.marches if tag in m.tags), None)

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        m = self._march_of(unit.tag)
        if m is None or m.over:
            return None
        pace = self.state(m, snap)
        if pace is None:
            m.over = True
            return None
        ahead = along(unit.position, m) - self.line(unit, pace)
        hurt = self.held_hurt(unit, pace)
        if hurt:
            self.hurt_held.add(unit.tag)
        if self.waits(unit, pace):  # the line walks past it (the docstring's Front, Hurt)
            if unit.tag in m.waiting and ahead > 0:
                return None  # not passed yet
            if unit.tag not in m.waiting and ahead > self.march.slack:
                m.waiting.add(unit.tag)
                m.sent[unit.tag] = unit.position
                self.paced.add(unit.tag)
                if not hurt:
                    self.let_pass.add(unit.tag)
                return Command.halt()
        passed = unit.tag in m.waiting  # the line came by: on with it at once
        m.waiting.discard(unit.tag)
        spot = self.place(unit, m, self.line(unit, pace))  # ahead: back to it; behind: up
        last = m.sent.get(unit.tag)
        if not passed and last is not None and distance(last, spot) < self.march.repath:
            return None
        m.sent[unit.tag] = spot
        self.paced.add(unit.tag)
        return Command.move_to(spot)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        m = self._march_of(unit.tag)
        if self.deployed(unit, snap.loop):
            lease.restore = "keep"  # deploy has it now: your attack-move is not sent over it
            if m is not None:
                m.sent.pop(unit.tag, None)
                m.waiting.discard(unit.tag)
            return True
        finished = m is None or m.over or self.state(m, snap) is None
        if finished and m is not None:
            m.over = True
            m.sent.pop(unit.tag, None)
            m.waiting.discard(unit.tag)
        return finished

    def report(self) -> dict[str, int | str]:
        """The summary's line (Copilot.reports)."""
        line = f"march: {self.started} attack-moves paced, {len(self.paced)} units held back"
        notes = []
        if self.let_pass:
            notes.append(f"{len(self.let_pass)} let the front line pass")
        if self.hurt_held:
            notes.append(f"{len(self.hurt_held)} hurt kept behind the healthy")
        if notes:
            line += f" ({', '.join(notes)})"
        return {
            "marches": self.started,
            "paced": len(self.paced),
            "let_pass": len(self.let_pass),
            "hurt_held": len(self.hurt_held),
            "line": line,
        }
