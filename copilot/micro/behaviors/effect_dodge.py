"""effect_dodge: ground units step out of enemy damage effects (storm, bile, nuke, lurker spines).

Spec section 6:
  units    every own ground unit that is not a structure (constructing SCVs: rule 0)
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
"""

from __future__ import annotations

from collections.abc import Mapping

from copilot.config import EffectDodgeConfig, ThreatsConfig
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.base import BehaviorBase
from copilot.micro.geometry import away_from, safe_point
from copilot.snapshot import EffectView, Point, Snapshot, UnitView, distance

Zone = tuple[Point, float]  # (center, effect radius)
DISTANCE_SCALES = (1.0, 1.5, 2.0)


class EffectDodge(BehaviorBase):
    id = "effect_dodge"

    def __init__(self, cfg: EffectDodgeConfig, threats: ThreatsConfig) -> None:
        super().__init__(cfg)
        self.dodge = cfg
        self.radii: Mapping[str, float] = dict(threats.effects)

    # ------------------------------------------------------------ helpers

    def zones(self, snap: Snapshot) -> list[Zone]:
        out: list[Zone] = []
        for effect in snap.effects:
            if not self.dangerous(effect):
                continue
            radius = effect.radius if effect.radius > 0 else self.radii[effect.effect_id]
            out.extend((p, radius) for p in effect.positions)
        return out

    def dangerous(self, effect: EffectView) -> bool:
        return effect.is_enemy and effect.effect_id in self.radii

    @staticmethod
    def eligible(unit: UnitView) -> bool:
        return not unit.is_structure and not unit.is_flying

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

    def move_target(self, unit: UnitView, snap: Snapshot, zones: list[Zone]) -> Point | None:
        zone = self.in_danger(unit, zones)
        if zone is None:
            return None
        center, radius = zone
        needed = self.reach(unit, radius) + self.dodge.done_extra - distance(unit.position, center)
        dist = max(self.dodge.min_flee, needed + 0.25)
        away = away_from(unit.position, center, unit.facing)
        # Sideways (the +-90 end of the fan) needs a longer step to clear the same circle, and a
        # second zone can block the short one: try a few lengths before giving up.
        for scale in DISTANCE_SCALES:
            target = safe_point(
                unit.position,
                away,
                dist * scale,
                snap.terrain,
                accept=lambda p: self.clear_of(unit, p, zones),
            )
            if target is not None:
                return target
        return None

    # ------------------------------------------------------------ Behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        zones = self.zones(snap)
        if not zones:
            return []
        found: list[tuple[float, LeaseRequest]] = []
        for unit in snap.own.values():
            if not self.eligible(unit) or not snap.alive(unit.tag):
                continue
            zone = self.in_danger(unit, zones)
            if zone is None or self.move_target(unit, snap, zones) is None:
                continue
            depth = self.reach(unit, zone[1]) - distance(unit.position, zone[0])
            reason = f"effect at ({zone[0][0]:.1f}, {zone[0][1]:.1f}) depth {depth:.1f}"
            found.append((-depth, self.request(unit.tag, reason=reason)))
        found.sort(key=lambda item: item[0])  # deepest first: the lease cap goes to the most urgent
        return [request for _, request in found]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        target = self.move_target(unit, snap, self.zones(snap))
        return Command.move_to(target) if target is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return self.clear_of(unit, unit.position, self.zones(snap))
