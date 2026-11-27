"""baneling_split: small units step away from an incoming baneling and from each other.

Spec section 6:
  units    configured types by the race played (`units.<race>`; spec: MARINE, MARAUDER;
           Steven 2026-11-26, every race where it applies: zerglings, zealots and adepts...,
           and the workers), ground, not burrowed
  trigger  an enemy baneling (types in `threats.banelings`) within `trigger_range` and approaching
  step     move away from the nearest baneling, plus a repulsion from nearby own ground units
  done     no baneling within `clear_range`
  default  priority 90, at most 1.2 s, restore "prior"

"Approaching": the baneling got closer since the previous observation by at least
`approach_min_closing`; on its first sighting (no previous position), it faces the unit within
60 degrees. Distances are center to center. When no move target is pathable in any fan
direction, the unit is not requested (section 6: give up).

A worker's lease is not in rule 5's army share: workers are not army (army_count leaves them
out), so the share would never let one step away.
"""

from __future__ import annotations

import math
from dataclasses import replace

from copilot.config import BanelingSplitConfig, ThreatsConfig
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.base import BehaviorBase
from copilot.micro.geometry import add, angle_between, away_from, repulsion, safe_point, scale, sub
from copilot.snapshot import NON_ARMY_TYPES, Point, Snapshot, UnitView, distance

FIRST_SIGHTING_FACING_DEGREES = 60.0


class BanelingSplit(BehaviorBase):
    id = "baneling_split"

    def __init__(self, cfg: BanelingSplitConfig, threats: ThreatsConfig, race: str) -> None:
        super().__init__(cfg)
        self.split = cfg
        self.unit_types = cfg.units_for(race)
        self.threat_types = frozenset(threats.banelings)

    # ------------------------------------------------------------ helpers

    def banelings(self, snap: Snapshot) -> list[UnitView]:
        return [e for e in snap.enemies if e.type_name in self.threat_types and not e.is_burrowed]

    def eligible(self, unit: UnitView) -> bool:
        return (
            unit.type_name in self.unit_types
            and not unit.is_structure
            and not unit.is_flying
            and not unit.is_burrowed
        )

    def approaching(self, baneling: UnitView, unit: UnitView, snap: Snapshot) -> bool:
        now = distance(baneling.position, unit.position)
        before = snap.enemy_prev.get(baneling.tag)
        if before is not None:
            return distance(before, unit.position) - now >= self.split.approach_min_closing
        facing = (math.cos(baneling.facing), math.sin(baneling.facing))
        to_unit = sub(unit.position, baneling.position)
        return angle_between(facing, to_unit) <= FIRST_SIGHTING_FACING_DEGREES

    def move_target(
        self, unit: UnitView, snap: Snapshot, banelings: list[UnitView]
    ) -> Point | None:
        nearest = min(banelings, key=lambda b: distance(b.position, unit.position))
        away = away_from(unit.position, nearest.position, unit.facing)
        neighbors = [
            u.position
            for u in snap.own.values()
            if u.tag != unit.tag and not u.is_structure and not u.is_flying
        ]
        push = repulsion(unit.position, neighbors, self.split.split_radius)
        direction = add(away, scale(push, self.split.split_weight))
        if math.hypot(*direction) < 1e-6:
            direction = away
        return safe_point(unit.position, direction, self.split.flee_distance, snap.terrain)

    # ------------------------------------------------------------ Behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        banelings = self.banelings(snap)
        if not banelings:
            return []
        found: list[tuple[float, LeaseRequest]] = []
        for unit in snap.own.values():
            if not self.eligible(unit) or not snap.alive(unit.tag):
                continue
            close = [
                (distance(b.position, unit.position), b.tag)
                for b in banelings
                if distance(b.position, unit.position) <= self.split.trigger_range
                and self.approaching(b, unit, snap)
            ]
            if not close:
                continue
            d, bane_tag = min(close)
            if self.move_target(unit, snap, banelings) is None:
                continue
            request = self.request(unit.tag, reason=f"baneling {bane_tag} at {d:.1f}")
            if unit.type_name in NON_ARMY_TYPES:  # a worker: not in the army share
                request = replace(request, share=False)
            found.append((d, request))
        found.sort(key=lambda item: item[0])  # closest first: the lease cap goes to the most urgent
        return [request for _, request in found]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        near = [
            b
            for b in self.banelings(snap)
            if distance(b.position, unit.position) <= self.split.clear_range
        ]
        if not near:
            return None
        target = self.move_target(unit, snap, near)
        return Command.move_to(target) if target is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return all(
            distance(b.position, unit.position) > self.split.clear_range
            for b in self.banelings(snap)
        )
