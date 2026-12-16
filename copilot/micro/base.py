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

from copilot.config import BehaviorConfig, MacroBehaviorConfig, RestoreMode, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest, TagState
from copilot.snapshot import Snapshot, UnitView

if TYPE_CHECKING:
    from copilot.coach.messages import Messages
    from copilot.coach.rules import GasSoon
    from copilot.macro.base import NextStep
    from copilot.macro.danger import Danger

__all__ = ["Behavior", "BehaviorBase", "Command", "LeaseRequest", "ModedBehavior", "Services"]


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
    # what the build and its plan's next phase wait for: unit or upgrade -> plan | chrono |
    # build (Copilot._key_path, copilot/coach/key_path.py; auto_chrono, deviation 340)
    key_path: Callable[[Snapshot], Mapping[str, str]] | None = None
    assist_mode: Callable[[str], str] | None = None  # a macro behavior's mode (off/remind/auto)
    # the coach's numbers: the gas the build wants soon and what waits on gas (auto_gas,
    # deviation 163); supply a second the production takes, and could start now (169, 172)
    gas_soon: Callable[[Snapshot, float, float], GasSoon | None] | None = None
    gas_wait: Callable[[Snapshot], tuple[bool, str | None]] | None = None
    production_rate: Callable[[Snapshot], float] | None = None
    idle_burst: Callable[[Snapshot], float] | None = None
    behaviors: Mapping[str, Behavior] = field(default_factory=dict)  # every one built, by id
    # the lease manager as it is now (scout_run, 2026-12-07: is its unit still its own, or
    # another behavior's for a moment, or did the human take it back?)
    lease_of: Callable[[int], Lease | None] | None = None
    tag_state: Callable[[int, int], TagState] | None = None  # (tag, loop) -> its state
    messages: Messages | None = None  # the coach's words, in the game's language
    # the copilot's buildings lost lately and the enemies in reach (Copilot.danger,
    # copilot/macro/danger.py): auto_supply finishes an abandoned depot, auto_step one of its own
    # half-built buildings, only where it is safe (deviations 299, 303)
    danger: Callable[[], Danger] | None = None
    enabled: Callable[[str], bool] | None = None  # a behavior's switch now (Switches.enabled)
    # (behavior id, tag, snapshot) -> the copilot leaves that unit alone now, a worker he has
    # selected (LeaseManager.leaves; lease.leave_selected_workers, deviation 348): the macro
    # behaviors pick another worker
    leaves: Callable[[str, int, Snapshot], bool] | None = None

    def behavior(self, behavior_id: str) -> Behavior | None:
        """Another behavior of this game by its id; None when it was not built."""
        return self.behaviors.get(behavior_id)


class BehaviorBase:
    """Copies the common settings from the behavior's config section."""

    id: str = ""
    # its leases count against lease.macro_max_concurrent, not rule 5's army share (MacroBase;
    # the mode off/remind/auto is ModedBehavior's)
    macro: bool = False
    structures: bool = False  # leases buildings (auto_worker), not units
    in_army_share: bool = True  # its leases count in rule 5's army share (kite: army_share)
    # its leases are in rule 5's caps, max_concurrent and the army share (LeaseRequest.capped;
    # effect_dodge: its `capped`, false by default, deviation 298)
    in_lease_caps: bool = True
    # one-step casts that keep the unit's order (LeaseRequest.cast; Terran's stim, auto_deploy).
    # Not `cast`: a CastBehavior counts its casts in `self.cast` (copilot/micro/cast.py)
    cast_lease: bool = False
    # it may take a worker the human has selected (LeaseRequest.selected_ok; scout_run: the key
    # sends his selection, deviation 348)
    takes_selected: bool = False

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
        asked: bool = False,
    ) -> LeaseRequest:
        """A lease request with this behavior's settings; `restore` and `max_loops` override
        them for one request (auto_repair: toggles keep, repairs go back to mining); `asked`:
        the human asked for it just now (LeaseRequest.asked: the scout key)."""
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
            capped=self.in_lease_caps,
            cast=self.cast_lease,
            asked=asked,
            selected_ok=self.takes_selected,
        )


class ModedBehavior(BehaviorBase):
    """A behavior with a mode, off / remind / auto (deviation 36; from MacroBase, code audit
    2026-11-26): the switchboard starts it in `macro_cfg.mode`; on auto it takes leases; on
    remind `remind(snap)` gives a voice line's key instead (config/messages.zh.yaml), each key
    at most once per `remind_cooldown_s` (`reminder`); `say` counts the lines (`lines`, the
    summary). The macro behaviors (MacroBase) and the casts (copilot/micro/cast.py) are moded.
    Its lease flags (macro, in_army_share, cast_lease) are each subclass's own."""

    def __init__(self, cfg: MacroBehaviorConfig) -> None:
        super().__init__(cfg)
        self.macro_cfg = cfg
        self._last_reminder: dict[str, int] = {}
        self.lines = 0  # remind lines said through say() this game
        # the unit types it leases (`unit_types`, the older name, sets the same)
        self.lease_types: frozenset[str] = frozenset()

    @property
    def unit_types(self) -> frozenset[str]:
        """The types it leases (lease_types): the name the race files set."""
        return self.lease_types

    @unit_types.setter
    def unit_types(self, types: frozenset[str]) -> None:
        self.lease_types = types

    def leasable(self, snap: Snapshot) -> list[UnitView]:
        """Own units of the types it leases, alive and not under construction."""
        return [
            u
            for u in snap.own.values()
            if u.type_name in self.lease_types and snap.alive(u.tag) and not u.is_constructing
        ]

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

    def say(self, key: str, snap: Snapshot) -> str | None:
        """`reminder`, counted in `lines` when it is said."""
        line = self.reminder(key, snap)
        if line is not None:
            self.lines += 1
        return line

    def remind(self, snap: Snapshot) -> str | None:
        """On remind: a voice line's key now, or None (nothing by default)."""
        return None
