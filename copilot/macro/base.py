"""Shared parts of the auto-macro behaviors (Steven, 2026-11-22; docs/progress.md deviation 36).

A macro behavior is a Behavior (find_triggers / step / done, through leases and the ledger) with
three differences:
  - its leases are `macro`: they count against `lease.macro_max_concurrent`, not rule 5's army
    share (SCVs are not army, so the share would block every SCV lease)
  - its mode is off / remind / auto: in auto it acts; in remind `remind(snap)` returns the key of
    a voice line (config/messages.zh.yaml), at most once per `remind_cooldown_s`
  - its restore is usually "keep": at the end the unit carries on (mining, building)
The race's names (its worker, townhalls, supply building) come from its RaceProfile
(copilot/races/<race>.py), given to every macro behavior.
"""

from __future__ import annotations

from copilot.config import MacroBehaviorConfig, seconds_to_loops
from copilot.micro.base import BehaviorBase
from copilot.races.base import RaceProfile
from copilot.snapshot import Point, Snapshot, UnitView, distance


class MacroBase(BehaviorBase):
    macro = True

    def __init__(self, cfg: MacroBehaviorConfig, race: RaceProfile) -> None:
        super().__init__(cfg)
        self.macro_cfg = cfg
        self.race = race
        self.unit_types = frozenset({race.worker})
        self._last_reminder: dict[str, int] = {}

    def workers(self, snap: Snapshot) -> list[UnitView]:
        return [
            u
            for u in snap.own.values()
            if u.type_name in self.unit_types and snap.alive(u.tag) and not u.is_constructing
        ]

    def townhalls(self, snap: Snapshot) -> list[UnitView]:
        """Finished bases of the race (workers mine at them)."""
        halls = self.race.townhalls
        return [u for u in snap.own.values() if u.type_name in halls and u.build_progress >= 1.0]

    def reminder(self, key: str, snap: Snapshot, cooldown_s: float | None = None) -> str | None:
        """`key` if this reminder has not been given within its cooldown, else None."""
        cooldown = seconds_to_loops(
            self.macro_cfg.remind_cooldown_s if cooldown_s is None else cooldown_s
        )
        last = self._last_reminder.get(key)
        if last is not None and snap.loop - last < cooldown:
            return None
        self._last_reminder[key] = snap.loop
        return key

    def remind(self, snap: Snapshot) -> str | None:
        return None


WORKERS = frozenset({"SCV", "MULE", "PROBE", "DRONE"})


def mech_army(snap: Snapshot) -> list[UnitView]:
    """Own mechanical army units: tanks, hellions, thors... (not structures, not workers)."""
    return [
        u
        for u in snap.own.values()
        if u.is_mechanical and not u.is_structure and u.type_name not in WORKERS
    ]


def nearest(units: list[UnitView], p: Point) -> UnitView | None:
    return min(units, key=lambda u: distance(u.position, p)) if units else None
