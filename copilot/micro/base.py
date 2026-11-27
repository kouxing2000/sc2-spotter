"""Behavior plug-in interface (section 6).

A behavior says when to trigger, what to do each step and when it is done. It never issues a
command and never touches leases: `find_triggers` returns requests that the LeaseManager
reviews, and `step` returns a `Command` that the pipeline sends through the CommandLedger.
"""

from __future__ import annotations

from typing import Protocol

from copilot.config import BehaviorConfig, RestoreMode
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.snapshot import Snapshot, UnitView

__all__ = ["Behavior", "BehaviorBase", "Command", "LeaseRequest"]


class Behavior(Protocol):
    id: str
    priority: int  # larger wins
    emergency: bool  # may skip the normal COOLDOWN (never HUMAN_COOLDOWN)
    max_duration_s: float
    min_human_quiet_ms: int
    restore: RestoreMode
    color: tuple[int, int, int]  # overlay
    label: str  # overlay, ASCII only (S4)

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]: ...

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None: ...

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool: ...


class BehaviorBase:
    """Copies the common settings from the behavior's config section."""

    id: str = ""
    macro: bool = False  # auto-macro behaviors: own lease cap, off/remind/auto mode
    structures: bool = False  # leases buildings (auto_worker), not units
    in_army_share: bool = True  # its leases count in rule 5's army share (kite: army_share)
    # one-step casts that keep the unit's order (LeaseRequest.cast; Terran's stim, auto_deploy).
    # Not `cast`: Zerg's casts count their casts in `self.cast` (zerg_casts.py)
    cast_lease: bool = False

    def __init__(self, cfg: BehaviorConfig) -> None:
        self.cfg = cfg
        self.priority = cfg.priority
        self.emergency = cfg.emergency
        self.max_duration_s = cfg.max_duration_s
        self.min_human_quiet_ms = cfg.min_human_quiet_ms
        self.restore: RestoreMode = cfg.restore
        self.color = cfg.color
        self.label = cfg.label

    def request(
        self,
        tag: int,
        reason: str = "",
        restore: RestoreMode | None = None,
        max_loops: int | None = None,
    ) -> LeaseRequest:
        """A lease request with this behavior's settings; `restore` and `max_loops` override
        them for one request (auto_repair: toggles keep, repairs go back to mining)."""
        return LeaseRequest(
            tag=tag,
            behavior=self.id,
            priority=self.priority,
            max_loops=self.cfg.max_loops if max_loops is None else max_loops,
            restore=self.restore if restore is None else restore,
            emergency=self.emergency,
            min_human_quiet_loops=self.cfg.min_human_quiet_loops,
            reason=reason,
            macro=self.macro,
            structure=self.structures,
            share=self.in_army_share,
            cast=self.cast_lease,
        )
