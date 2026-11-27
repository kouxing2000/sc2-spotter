"""low_hp_retreat: a hurt ranged unit backs off behind its army (or to a medivac).

Spec section 6:
  units    own ground ranged units: ground_range >= `min_range` (4, from game data)
  trigger  its life is low and an enemy within own range + 1. Low: what it has left, the hull
           and its shields (Protoss), below `hp_threshold` (0.35) of its hull's maximum
           (2026-11-26, deviation 191: a stalker at 30% hull with 80 shields, 104 of 160, backed
           off as if nearly dead; blink_back reads shields too). Without shields (Terran, Zerg,
           or shields gone) it is the hull alone, as before: health_percentage < hp_threshold
  step     move behind the own army centroid (away from the enemy), or to the nearest medivac
  done     every enemy that can hit ground is beyond its range + 2
  default  priority 50, at most 2.0 s, restore "idle" (do not send it back to die)

Ranges are edge to edge (center distance minus both radii), as SC2 measures weapon range.
"""

from __future__ import annotations

from copilot.config import LowHpRetreatConfig
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.base import BehaviorBase
from copilot.micro.geometry import add, away_from, normalize, safe_point, scale, sub
from copilot.snapshot import Point, Snapshot, UnitView, distance

MEDIVAC = "MEDIVAC"
FALLBACK_STEP = 3.0  # no army and no medivac: step straight away from the enemy this far


def edge_distance(a: UnitView, b: UnitView) -> float:
    return max(0.0, distance(a.position, b.position) - a.radius - b.radius)


def centroid(points: list[Point]) -> Point:
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


class LowHpRetreat(BehaviorBase):
    id = "low_hp_retreat"

    def __init__(self, cfg: LowHpRetreatConfig) -> None:
        super().__init__(cfg)
        self.retreat = cfg
        self._own: tuple[Snapshot, list[UnitView], list[UnitView]] | None = None

    def eligible(self, unit: UnitView, snap: Snapshot) -> bool:
        return (
            not unit.is_structure
            and not unit.is_flying
            and unit.type_name not in snap.non_army
            and unit.ground_range >= self.retreat.min_range
        )

    @staticmethod
    def threats(snap: Snapshot) -> list[UnitView]:
        return [e for e in snap.enemies if e.ground_range > 0]

    def pressed(self, unit: UnitView, snap: Snapshot) -> UnitView | None:
        """The nearest enemy within own range + trigger_extra, or None."""
        reach = unit.ground_range + self.retreat.trigger_extra
        close = [e for e in self.threats(snap) if edge_distance(unit, e) <= reach]
        return min(close, key=lambda e: edge_distance(unit, e)) if close else None

    def safe(self, unit: UnitView, snap: Snapshot) -> bool:
        return all(
            edge_distance(unit, e) > e.ground_range + self.retreat.clear_extra
            for e in self.threats(snap)
        )

    def _army(self, snap: Snapshot) -> tuple[list[UnitView], list[UnitView]]:
        """(medivacs, ground army units) of this step, once per step (was once per hurt unit)."""
        if self._own is not None and self._own[0] is snap:
            return self._own[1], self._own[2]
        mobile = [u for u in snap.own.values() if not u.is_structure]
        medivacs = [u for u in mobile if u.type_name == MEDIVAC]
        army = [u for u in mobile if not u.is_flying and u.type_name not in snap.non_army]
        self._own = (snap, medivacs, army)
        return medivacs, army

    def move_target(self, unit: UnitView, snap: Snapshot, enemy: UnitView) -> Point | None:
        medivacs, ground = self._army(snap)
        if self.retreat.prefer_medivac:
            medivacs = [u for u in medivacs if u.tag != unit.tag]
            if medivacs:
                return min(medivacs, key=lambda m: distance(m.position, unit.position)).position
        army = [u.position for u in ground if u.tag != unit.tag]
        if army:
            center = centroid(army)
            back = normalize(sub(center, enemy.position)) or away_from(
                unit.position, enemy.position, unit.facing
            )
            target = add(center, scale(back, self.retreat.behind_distance))
            if snap.terrain.is_pathable(target) and distance(target, unit.position) > 1.0:
                return target
        return safe_point(
            unit.position,
            away_from(unit.position, enemy.position, unit.facing),
            FALLBACK_STEP,
            snap.terrain,
        )

    @staticmethod
    def life(unit: UnitView) -> float:
        """What it has left, the hull and its shields, as a share of its hull's maximum (the
        hull's share alone when the maximum is unknown: tests' stand-ins)."""
        if unit.health_max <= 0:
            return unit.health_percentage
        return (unit.health_percentage * unit.health_max + unit.shield) / unit.health_max

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        found: list[tuple[float, LeaseRequest]] = []
        for unit in snap.own.values():
            if not self.eligible(unit, snap) or not snap.alive(unit.tag):
                continue
            life = self.life(unit)
            if life >= self.retreat.hp_threshold:
                continue
            enemy = self.pressed(unit, snap)
            if enemy is None or self.move_target(unit, snap, enemy) is None:
                continue
            reason = f"hp {unit.health_percentage:.2f}"
            reason += f" + shields {unit.shield:.0f}" if unit.shield_max > 0 else ""
            found.append(
                (life, self.request(unit.tag, reason=f"{reason}, {enemy.type_name} in range"))
            )
        found.sort(key=lambda item: item[0])  # lowest life first
        return [request for _, request in found]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        threats = self.threats(snap)
        if not threats:
            return None
        enemy = min(threats, key=lambda e: edge_distance(unit, e))
        target = self.move_target(unit, snap, enemy)
        return Command.move_to(target) if target is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return self.safe(unit, snap)
