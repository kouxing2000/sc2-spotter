"""effect_dodge: own units step out of enemy damage effects (storm, bile, nuke, lurker spines).

Spec section 6:
  units    every own unit that is not a structure (constructing SCVs: rule 0); flyers below
  trigger  within an enemy danger effect's radius + unit radius + `margin` (0.5)
  step     move away from the nearest danger position to a point outside every danger zone
  done     outside every danger zone by `done_extra` beyond the trigger edge
  default  priority 100, emergency (may skip the normal cooldown), at most 1.5 s, restore "prior",
           min_human_quiet_ms 0

Danger effects and their fallback radii are `threats.effects` (EffectId names, checked at load).
The radius the observation reports wins whenever it is not 0 (rule 3: game data first). An
effect with several positions (lurker spines) is a danger zone at every position.

"done" sits `done_extra` further out than the trigger edge, so a unit that just made it out is not
released at the edge and walked back in by its restored order in the same instant.

Flying units (Steven 2026-12-14, "我们的大和怎么不会躲火蟑螂的攻击呢?", "三个都改"; deviation
296), with `air`: every own flyer but `air_skip` (a sieged liberator cannot move, a carrier's
interceptors are the carrier's) dodges the effects that hit air, `threats.air_effects` (storm,
bile, nuke; not lurker spines, which hit ground only). Its way out is a straight flight, no
pathing: the same fan of angles and lengths, a point inside the playable area whose flight
enters no enemy anti-air's range + `air_margin` that it is not in already
(copilot/micro/air.py); when every such point is blocked, any flight inside the playable area
(the effect's damage is certain, the anti-air's a risk).

Never a unit whose first order is a channelled cast (CHANNELS: a Battlecruiser's Yamato or
Tactical Jump), though the lease manager lets an emergency through those (deviation 247): an
order during a Yamato is only queued behind it (scenario terran_yamato), and a jump is the
player's own way out. Other casts in progress (a raven's, a phoenix's beam, a viper's consume)
are interrupted like any order and given back by the restore ("prior").

In no lease cap (Steven 2026-12-15, "两个都修"; deviation 298): with `capped: false`, the
default, its leases are in neither of rule 5's caps (lease.max_concurrent, max_fraction) and
counted in neither (LeaseRequest.capped), so every unit in an effect steps out at once (with a
battlecruiser and a viking under two biles the army share let one out, and the other was hit)
and no other behavior's lease waits on a dodge. true: in both, as before.

A free spot (`free_spot`, deviation 298): a ground unit's way out ends on no other own ground unit
that stands (idle, held, firing at a unit: no point it moves to) within the two radii; when every
such point is taken, any point as before. With every unit of a held clump dodging at once, the
outer ones were out first and held on the circle every target lies on, and a target on one of
them stopped the last one short, inside the storm, where it died (scenario storm, 2026-12-15).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from copilot.config import EffectDodgeConfig, ThreatsConfig
from copilot.lease.models import CHANNELS, Command, Lease, LeaseRequest
from copilot.micro.air import Air
from copilot.micro.base import BehaviorBase
from copilot.micro.geometry import FAN_DEGREES, add, away_from, rotate, safe_point, scale
from copilot.snapshot import EffectView, Point, Snapshot, UnitView, distance

Zone = tuple[Point, float]  # (center, effect radius)
DISTANCE_SCALES = (1.0, 1.5, 2.0)


class EffectDodge(BehaviorBase):
    id = "effect_dodge"

    def __init__(self, cfg: EffectDodgeConfig, threats: ThreatsConfig) -> None:
        super().__init__(cfg)
        self.dodge = cfg
        self.in_lease_caps = cfg.capped  # false: in no lease cap (the module docstring)
        self.radii: Mapping[str, float] = dict(threats.effects)
        self.air_effects = frozenset(threats.air_effects)
        self.air_skip = frozenset(cfg.air_skip)
        self.air = Air.of_config(threats)  # the enemy's anti-air, a flight's checks

    # ------------------------------------------------------------ helpers

    def zones(self, snap: Snapshot, flying: bool = False) -> list[Zone]:
        """The danger zones for a ground unit, or (`flying`) for a flyer: the air effects only."""
        out: list[Zone] = []
        for effect in snap.effects:
            if not self.dangerous(effect) or (flying and effect.effect_id not in self.air_effects):
                continue
            radius = effect.radius if effect.radius > 0 else self.radii[effect.effect_id]
            out.extend((p, radius) for p in effect.positions)
        return out

    def dangerous(self, effect: EffectView) -> bool:
        return effect.is_enemy and effect.effect_id in self.radii

    def eligible(self, unit: UnitView) -> bool:
        if unit.is_structure:
            return False
        order = unit.order  # a Yamato, a Tactical Jump: left alone (the module docstring)
        if order is not None and order.ability_id in CHANNELS:
            return False
        if unit.is_flying:
            return self.dodge.air and unit.type_name not in self.air_skip
        return True

    def reach(self, unit: UnitView, radius: float) -> float:
        """Distance from a zone center inside which the unit is in danger."""
        return radius + unit.radius + self.dodge.margin

    def in_danger(self, unit: UnitView, zones: list[Zone]) -> Zone | None:
        """The zone the unit is deepest inside, or None."""
        worst: tuple[float, Zone] | None = None
        for center, radius in zones:
            depth = self.reach(unit, radius) - distance(unit.position, center)
            if depth > 0 and (worst is None or depth > worst[0]):
                worst = (depth, (center, radius))
        return worst[1] if worst else None

    def clear_of(self, unit: UnitView, p: Point, zones: list[Zone]) -> bool:
        return all(
            distance(p, center) >= self.reach(unit, radius) + self.dodge.done_extra
            for center, radius in zones
        )

    def standing(self, snap: Snapshot) -> list[UnitView]:
        """Own ground units that stand where they are: idle, held, or firing at a unit (an order
        with no point to go to). A dodge's spot on one of them stops it short (`free_spot`)."""
        if not self.dodge.free_spot:
            return []
        return [
            u
            for u in snap.own.values()
            if not u.is_flying
            and not u.is_structure
            and (u.order is None or u.order.target_point is None)
        ]

    def move_target(
        self,
        unit: UnitView,
        snap: Snapshot,
        zones: list[Zone],
        standing: list[UnitView] | None = None,
    ) -> Point | None:
        """Its way out (the module docstring). `standing`: the units whose spots are taken; None:
        self.standing(snap); [] (find_triggers): any spot, as whether there is a way out at all
        is the same answer either way."""
        zone = self.in_danger(unit, zones)
        if zone is None:
            return None
        center, radius = zone
        needed = self.reach(unit, radius) + self.dodge.done_extra - distance(unit.position, center)
        dist = max(self.dodge.min_flee, needed + 0.25)
        away = away_from(unit.position, center, unit.facing)

        def accept(p: Point) -> bool:
            return self.clear_of(unit, p, zones)

        if unit.is_flying:
            return self.flight(unit, away, dist, snap, accept)
        around = dist * DISTANCE_SCALES[-1] + 2 * unit.radius + 1.0  # the farthest spot + a body
        nearby = [
            u
            for u in (self.standing(snap) if standing is None else standing)
            if u.tag != unit.tag and distance(u.position, unit.position) <= around
        ]

        def free(p: Point) -> bool:
            return accept(p) and all(
                distance(p, u.position) >= u.radius + unit.radius for u in nearby
            )

        # Sideways (the +-90 end of the fan) needs a longer step to clear the same circle, and a
        # second zone can block the short one: try a few lengths before giving up. A free spot
        # first, then any (the module docstring).
        for check in (free, accept) if nearby else (accept,):
            for factor in DISTANCE_SCALES:
                target = safe_point(unit.position, away, dist * factor, snap.terrain, accept=check)
                if target is not None:
                    return target
        return None

    def flight(
        self,
        unit: UnitView,
        away: Point,
        dist: float,
        snap: Snapshot,
        accept: Callable[[Point], bool],
    ) -> Point | None:
        """A flyer's way out: the fan of angles at each length, a straight flight inside the
        playable area that enters no anti-air's range + air_margin it is not in already; else
        any flight inside the playable area (the module docstring)."""
        margin = self.dodge.air_margin
        fresh = [
            a
            for a in self.air.anti_air(snap)
            if distance(a.position, unit.position) > self.air.reach(a, unit, margin)
        ]
        for avoid in (fresh, []):
            for factor in DISTANCE_SCALES:
                for degrees in FAN_DEGREES:
                    p = add(unit.position, scale(rotate(away, degrees), dist * factor))
                    if self.air.clear(unit, p, snap, margin, avoid) and accept(p):
                        return p
        return None

    # ------------------------------------------------------------ Behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        ground = self.zones(snap)
        if not ground:
            return []
        air = self.zones(snap, flying=True) if self.dodge.air else []
        found: list[tuple[float, LeaseRequest]] = []
        for unit in snap.own.values():
            if not self.eligible(unit) or not snap.alive(unit.tag):
                continue
            zones = air if unit.is_flying else ground
            zone = self.in_danger(unit, zones)
            # whether it has a way out at all: a free spot or not, the same answer (no `standing`)
            if zone is None or self.move_target(unit, snap, zones, standing=[]) is None:
                continue
            depth = self.reach(unit, zone[1]) - distance(unit.position, zone[0])
            reason = f"effect at ({zone[0][0]:.1f}, {zone[0][1]:.1f}) depth {depth:.1f}"
            found.append((-depth, self.request(unit.tag, reason=reason)))
        # deepest first: with `capped`, the lease caps' room goes to the most urgent
        found.sort(key=lambda item: item[0])
        return [request for _, request in found]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        target = self.move_target(unit, snap, self.zones(snap, unit.is_flying))
        return Command.move_to(target) if target is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return self.clear_of(unit, unit.position, self.zones(snap, unit.is_flying))
