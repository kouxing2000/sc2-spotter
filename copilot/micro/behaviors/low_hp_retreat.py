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

Flying units (Steven, 2026-12-10; deviation 241), with `air`: own flying army units with a
weapon (copilot/micro/air.py: the game data's ranges, `threats.weapon_ranges` for a void ray or
a carrier; not `air_skip`, a sieged liberator), the same life rule. What threatens one is the
enemy's anti-air: units with an air range, and turrets, spores, cannons, bunkers.
  trigger  low life and an anti-air within its air range, or our range against it, + 1
  step     a straight flight (no pathing) behind the own army's centroid (the army: ground and
           air), else to the nearest finished town hall of ours, if that line stays inside the
           playable area and enters no anti-air's range + `air_margin` it is not in now, nor
           gets closer to one it is in; else `air_step` straight away from the nearest anti-air
           (the fan of safe_point's angles, the same test). No medivac: it heals no flyer
  done     every anti-air beyond its air range + 2
A flyer that fires on a MOVE (a battlecruiser, a phoenix: scenario air_moving) keeps shooting
on the way back by itself.

Ranges are edge to edge (center distance minus both radii), as SC2 measures weapon range.
"""

from __future__ import annotations

from copilot.config import LowHpRetreatConfig, ThreatsConfig
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.air import Air
from copilot.micro.base import BehaviorBase
from copilot.micro.geometry import (
    add,
    away_from,
    centroid,
    edge,
    normalize,
    safe_point,
    scale,
    sub,
)
from copilot.micro.home import HALLS
from copilot.snapshot import Point, Snapshot, UnitView, distance

MEDIVAC = "MEDIVAC"
FALLBACK_STEP = 3.0  # no army and no medivac: step straight away from the enemy this far


class LowHpRetreat(BehaviorBase):
    id = "low_hp_retreat"

    def __init__(self, cfg: LowHpRetreatConfig, threats: ThreatsConfig | None = None) -> None:
        super().__init__(cfg)
        self.retreat = cfg
        # this step's (medivacs, ground army, the whole army: flyers back behind it)
        self._own: tuple[Snapshot, list[UnitView], list[UnitView], list[UnitView]] | None = None
        self.air = Air.of_config(threats)
        self.air_skip = frozenset(cfg.air_skip)

    def eligible(self, unit: UnitView, snap: Snapshot) -> bool:
        if unit.is_structure or unit.type_name in snap.non_army:
            return False
        if unit.is_flying:
            return self.retreat.air and unit.type_name not in self.air_skip and self.air.armed(unit)
        return unit.ground_range >= self.retreat.min_range

    def threats_to(self, unit: UnitView, snap: Snapshot) -> list[UnitView]:
        """What can shoot this unit: enemies with a ground range (a ground unit, as before),
        the enemy's anti-air (a flyer)."""
        return self.air.anti_air(snap) if unit.is_flying else self.threats(snap)

    @staticmethod
    def threats(snap: Snapshot) -> list[UnitView]:
        return [e for e in snap.enemies if e.ground_range > 0]

    def pressed(self, unit: UnitView, snap: Snapshot) -> UnitView | None:
        """The nearest enemy within own range + trigger_extra (a flyer: the nearest anti-air
        within its air range or ours against it + trigger_extra), or None."""
        extra = self.retreat.trigger_extra
        if unit.is_flying:
            close = [
                a
                for a in self.air.anti_air(snap)
                if edge(unit, a) <= max(self.air.air(a), self.air.against(unit, a)) + extra
            ]
        else:
            reach = unit.ground_range + extra
            close = [e for e in self.threats(snap) if edge(unit, e) <= reach]
        return min(close, key=lambda e: edge(unit, e)) if close else None

    def safe(self, unit: UnitView, snap: Snapshot) -> bool:
        clear = self.retreat.clear_extra
        if unit.is_flying:
            return all(edge(unit, a) > self.air.air(a) + clear for a in self.air.anti_air(snap))
        return all(edge(unit, e) > e.ground_range + clear for e in self.threats(snap))

    def _army(self, snap: Snapshot) -> tuple[list[UnitView], list[UnitView], list[UnitView]]:
        """(medivacs, ground army units, every army unit) of this step, once per step (was once
        per hurt unit)."""
        if self._own is not None and self._own[0] is snap:
            return self._own[1], self._own[2], self._own[3]
        mobile = [u for u in snap.own.values() if not u.is_structure]
        medivacs = [u for u in mobile if u.type_name == MEDIVAC]
        every = [u for u in mobile if u.type_name not in snap.non_army]
        army = [u for u in every if not u.is_flying]
        self._own = (snap, medivacs, army, every)
        return medivacs, army, every

    def move_target(self, unit: UnitView, snap: Snapshot, enemy: UnitView) -> Point | None:
        if unit.is_flying:
            return self.flight_target(unit, snap, enemy)
        medivacs, ground, _ = self._army(snap)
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

    def flight_target(self, unit: UnitView, snap: Snapshot, enemy: UnitView) -> Point | None:
        """Where a hurt flyer goes: behind the army, else home, on a clear line; else a step
        straight away from the anti-air (the module docstring)."""
        c = self.retreat
        _, _, every = self._army(snap)
        spots: list[Point] = []
        army = [u.position for u in every if u.tag != unit.tag and snap.alive(u.tag)]
        if army:
            center = centroid(army)
            back = normalize(sub(center, enemy.position)) or away_from(
                unit.position, enemy.position, unit.facing
            )
            spots.append(add(center, scale(back, c.behind_distance)))
        halls = [
            u.position
            for u in snap.own.values()
            if u.type_name in HALLS and u.build_progress >= 1.0 and snap.alive(u.tag)
        ]
        if halls:
            spots.append(min(halls, key=lambda p: distance(p, unit.position)))
        for spot in spots:
            if distance(spot, unit.position) > 1.0 and self.air.clear(
                unit, spot, snap, c.air_margin
            ):
                return spot
        away = away_from(unit.position, enemy.position, unit.facing)
        return self.air.fly_point(unit, away, c.air_step, snap, c.air_margin)

    @staticmethod
    def life(unit: UnitView) -> float:
        """What it has left, the hull and its shields, as a share of its hull's maximum (the
        hull's share alone when the maximum is unknown: tests' stand-ins)."""
        if unit.health_max <= 0:
            return unit.health_percentage
        return unit.hit_points / unit.health_max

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
        threats = self.threats_to(unit, snap)
        if not threats:
            return None
        enemy = min(threats, key=lambda e: edge(unit, e))
        target = self.move_target(unit, snap, enemy)
        return Command.move_to(target) if target is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return self.safe(unit, snap)
