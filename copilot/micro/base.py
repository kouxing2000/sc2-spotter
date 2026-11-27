"""Behavior plug-in interface (section 6).

A behavior says when to trigger, what to do each step and when it is done. It never issues a
command and never touches leases: `find_triggers` returns requests that the LeaseManager
reviews, and `step` returns a `Command` that the pipeline sends through the CommandLedger.

What a behavior needs from outside itself (the game data, the build's step, another behavior)
it takes in `wire(services)`, which the pipeline calls once for each behavior it has built
(`Services`; code audit 2026-11-26: no more setting attributes found by name). The optional
hooks the pipeline calls during a step are in copilot/micro/hooks.py.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from copilot.config import BehaviorConfig, RestoreMode
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.snapshot import Snapshot, UnitView

if TYPE_CHECKING:
    from copilot.coach.rules import GasSoon
    from copilot.macro.base import NextStep

__all__ = ["Behavior", "BehaviorBase", "Command", "LeaseRequest", "Services"]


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


@dataclass(frozen=True)
class Services:
    """What the pipeline offers each behavior it builds (BehaviorBase.wire): a behavior takes
    what it needs. Each is a call, made when the behavior asks, so it reads the state then: the
    game data comes after the behaviors are built (the bot reads it in on_start:
    Copilot.set_facts), and the build's step and the switches change during the game. None:
    not offered (a behavior wired in a test), as if never wired."""

    # the game data (Copilot.facts, read when called)
    value_of: Callable[[str], float | None] | None = None  # a unit type's minerals + gas
    cost_of: Callable[[str], tuple[int, int] | None] | None = None  # (minerals, gas)
    build_time: Callable[[str], float | None] | None = None  # game seconds
    # the build's current step with its cost (Copilot._build_step)
    build_step: Callable[[], NextStep | None] | None = None
    assist_mode: Callable[[str], str] | None = None  # a macro behavior's mode (off/remind/auto)
    # the coach's numbers: the gas the build wants soon and what waits on gas (auto_gas,
    # deviation 163); supply a second the production takes, and could start now (169, 172)
    gas_soon: Callable[[Snapshot, float, float], GasSoon | None] | None = None
    gas_wait: Callable[[Snapshot], tuple[bool, str | None]] | None = None
    production_rate: Callable[[Snapshot], float] | None = None
    idle_burst: Callable[[Snapshot], float] | None = None
    behaviors: Mapping[str, Behavior] = field(default_factory=dict)  # every one built, by id

    def behavior(self, behavior_id: str) -> Behavior | None:
        """Another behavior of this game by its id; None when it was not built."""
        return self.behaviors.get(behavior_id)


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

    def wire(self, services: Services) -> None:
        """Take what this behavior needs from the pipeline (once, after every behavior of the
        game is built). Nothing by default."""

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
