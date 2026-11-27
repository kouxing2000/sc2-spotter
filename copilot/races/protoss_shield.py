"""auto_shield: a sentry turns on Guardian Shield when the army around it is being shot by
ranged units (Steven approved it 2026-11-24; docs/races/protoss.md P16, deviation 102).

Guardian Shield (GUARDIANSHIELD_GUARDIANSHIELD, no target, 75 sentry energy, unverified)
lowers ranged damage to own units within its radius (4.5, unverified) for a while; they carry
the GUARDIANSHIELD buff. A sentry casts when all of these hold:
  - it is finished, alive, has `energy`, and did not cast within `pending_s`;
  - at least `min_covered` (2, the sentry counts) own army units are within `radius` of it,
    and none of them carries the buff yet, and no sentry that cast within `pending_s` is
    within `radius`: one shield per spot, never two sentries for the same units;
  - at least `min_ranged` (2) enemy army units with a ground weapon range of `ranged_from`
    (2) or more (marines, hydras, stalkers, roaches...; zerglings, zealots and banelings are
    melee) are within their range + `reach_margin` (1.5) of an own army unit within
    `hit_reach` (6.5) of the sentry;
  - one of those units lost life or shields within `hit_window_s` (1.5): the army is being shot
    (protoss_combat.DamageWatch). `hit_reach` is wider than the shield: the army moves with
    the sentry, and stalkers ahead of it are shot first (protoss_shield, the first game: with
    4.5 the shield came 4 s after the marines opened fire). Or, before the first hit, at least
    `in_range` (3; 0: off) of them are within their own weapon range of those units, no
    margin: they shoot next (Steven, 2026-11-26: "或者敌方远程部队进了射程").
Of several sentries the one covering the most units casts first; another casts this step only
if it is farther than `radius` from every one chosen (another fight).

The cast is instant and keeps the sentry's own order (the scenario checks it), so the lease is
one step, restore keep, and min_human_quiet_ms is short (0.5 s: a sentry you just ordered,
maybe to cast the shield yourself, is left alone). priority 45: above auto_join (40), below
low_hp_retreat (50), blink and the dodges. remind: "开守护者护盾". !shield (or !guardian)
off|remind|auto.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import MacroBehaviorConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase
from copilot.races.base import RaceProfile
from copilot.races.protoss_combat import DamageWatch, enemy_army, near, own_army
from copilot.snapshot import Point, Snapshot, UnitView, distance

GUARDIAN = AbilityId.GUARDIANSHIELD_GUARDIANSHIELD.value
SHIELDED = BuffId.GUARDIANSHIELD.name
SENTRY = UnitTypeId.SENTRY.name


class AutoShieldConfig(MacroBehaviorConfig):
    """config/races/protoss.yaml `auto_shield:` (copilot.races.protoss.ProtossConfig)."""

    priority: int = 45  # above auto_join (40), below low_hp_retreat (50)
    max_duration_s: float = 0.3  # one cast, done the next step
    min_human_quiet_ms: int = 500
    color: tuple[int, int, int] = (120, 230, 170)
    label: str = "AI-shield"
    remind_cooldown_s: float = Field(default=10.0, ge=0.0)
    energy: float = Field(default=75.0, gt=0.0)  # one Guardian Shield, unverified
    radius: float = Field(default=4.5, gt=0.0)  # the shield's radius, unverified
    min_covered: int = Field(default=2, ge=1)  # own army under it, the sentry counts
    min_ranged: int = Field(default=2, ge=1)
    ranged_from: float = Field(default=2.0, ge=0.0)  # weapon range from this is ranged
    reach_margin: float = Field(default=1.5, ge=0.0)
    hit_window_s: float = Field(default=1.5, gt=0.0)
    pending_s: float = Field(default=1.0, ge=0.0)  # just cast, before the buff shows
    hit_reach: float = Field(default=6.5, gt=0.0)  # own army shot this close: the army is shot
    in_range: int = Field(default=3, ge=0)  # this many in their own range: cast before a hit


class AutoShield(MacroBase):
    id = "auto_shield"

    def __init__(self, cfg: AutoShieldConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.shield = cfg
        self.unit_types = frozenset({SENTRY})
        self.watch = DamageWatch()
        self.hit_loops = seconds_to_loops(cfg.hit_window_s)
        self.pending_loops = seconds_to_loops(cfg.pending_s)
        self._sent: dict[int, tuple[int, Point]] = {}  # sentry tag -> (loop, where it cast)
        self.casts = 0  # Guardian Shields sent this game (the summary's report)

    def ranged_threat(self, enemies: list[UnitView], covered: list[UnitView]) -> int:
        """Ranged enemies that can shoot a unit the shield would cover."""
        count = 0
        for e in enemies:
            if e.ground_range < self.shield.ranged_from:
                continue
            reach = e.ground_range + self.shield.reach_margin + e.radius
            if any(distance(e.position, c.position) <= reach + c.radius for c in covered):
                count += 1
        return count

    def in_their_range(self, enemies: list[UnitView], covered: list[UnitView]) -> int:
        """Ranged enemies with a covered unit inside their own weapon range (no margin)."""
        count = 0
        for e in enemies:
            if e.ground_range < self.shield.ranged_from:
                continue
            reach = e.ground_range + e.radius
            if any(distance(e.position, c.position) <= reach + c.radius for c in covered):
                count += 1
        return count

    def choose(self, snap: Snapshot) -> list[UnitView]:
        """The sentries to cast now, one per spot."""
        self.watch.observe(snap)
        self._sent = {
            t: (at, p) for t, (at, p) in self._sent.items() if snap.loop - at < self.pending_loops
        }
        s = self.shield
        army = own_army(snap)
        enemies = enemy_army(snap)
        if not enemies:
            return []
        since = snap.loop - self.hit_loops
        spots = [p for _, p in self._sent.values()]
        ranked = []
        for u in army:
            if u.type_name != SENTRY or u.energy < s.energy or u.tag in self._sent:
                continue
            covered = near(army, u.position, s.radius)
            if len(covered) < s.min_covered or any(SHIELDED in c.buffs for c in covered):
                continue
            around = near(army, u.position, s.hit_reach)
            if self.ranged_threat(enemies, around) < s.min_ranged:
                continue
            shot = self.watch.any_hit((c.tag for c in around), since)
            coming = s.in_range > 0 and self.in_their_range(enemies, around) >= s.in_range
            if not (shot or coming):
                continue
            ranked.append((len(covered), u))
        ranked.sort(key=lambda pair: (-pair[0], pair[1].tag))
        chosen: list[UnitView] = []
        for _, u in ranked:
            if any(distance(u.position, p) <= s.radius for p in spots):
                continue  # this spot is shielded already, or will be
            chosen.append(u)
            spots.append(u.position)
        return chosen

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        return [self.request(u.tag, reason="army shot by ranged units") for u in self.choose(snap)]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        self._sent[unit.tag] = (snap.loop, unit.position)
        self.casts += 1
        return Command(GUARDIAN)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def report(self) -> dict[str, Any]:
        """The summary's line (Copilot.reports)."""
        return {"casts": self.casts, "line": f"guardian shield: {self.casts} cast"}

    def remind(self, snap: Snapshot) -> str | None:
        if not self.choose(snap):
            return None
        return self.reminder("guardian_shield", snap)
