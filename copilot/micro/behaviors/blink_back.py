"""blink_back: a stalker with no shields and low health blinks away from the enemy.

Spec section 6:
  units    stalkers (`units`), with Blink researched (`upgrade` in the snapshot's upgrades)
  trigger  shield < `shield_below` (1.0: counts as 0), health_percentage < `hp_threshold` (0.5),
           blink off cooldown
  step     one EFFECT_BLINK_STALKER `distance` (8) away from the nearest enemy
  done     the step after the command went out
  default  priority 80, at most 0.3 s, restore "idle"

Blink cooldown is tracked locally per unit (`cooldown_s`, unverified) instead of asking the game
for available abilities every step (section 6: that query is slow). "Away" needs an enemy within
`enemy_range`; with none in sight there is no direction to blink in, so no request.
"""

from __future__ import annotations

from sc2.ids.ability_id import AbilityId

from copilot.config import BlinkBackConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.base import BehaviorBase
from copilot.micro.geometry import away_from, safe_point
from copilot.snapshot import Point, Snapshot, UnitView, distance

EFFECT_BLINK_STALKER = AbilityId.EFFECT_BLINK_STALKER.value


class BlinkBack(BehaviorBase):
    id = "blink_back"

    def __init__(self, cfg: BlinkBackConfig) -> None:
        super().__init__(cfg)
        self.blink = cfg
        self.unit_types = frozenset(cfg.units)
        self.cooldown_loops = seconds_to_loops(cfg.cooldown_s)
        self.ready_at: dict[int, int] = {}  # tag -> loop blink is available again

    def ready(self, unit: UnitView, snap: Snapshot) -> bool:
        return self.blink.upgrade in snap.upgrades and self.ready_at.get(unit.tag, -1) <= snap.loop

    def target(self, unit: UnitView, snap: Snapshot) -> Point | None:
        close = [
            e for e in snap.enemies if distance(e.position, unit.position) <= self.blink.enemy_range
        ]
        if not close:
            return None
        enemy = min(close, key=lambda e: distance(e.position, unit.position))
        return safe_point(
            unit.position,
            away_from(unit.position, enemy.position, unit.facing),
            self.blink.distance,
            snap.terrain,
        )

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        found: list[LeaseRequest] = []
        for unit in snap.own.values():
            if unit.type_name not in self.unit_types or not snap.alive(unit.tag):
                continue
            if (
                unit.shield >= self.blink.shield_below
                or unit.health_percentage >= self.blink.hp_threshold
            ):
                continue
            if not self.ready(unit, snap) or self.target(unit, snap) is None:
                continue
            reason = f"hp {unit.health_percentage:.2f}, no shields"
            found.append(self.request(unit.tag, reason=reason))
        return found

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None  # one blink per lease
        target = self.target(unit, snap)
        if target is None:
            return None
        self.ready_at[unit.tag] = snap.loop + self.cooldown_loops
        return Command(EFFECT_BLINK_STALKER, target_point=target)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step
