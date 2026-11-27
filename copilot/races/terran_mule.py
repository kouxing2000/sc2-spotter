"""auto_mule: an orbital command calls down a MULE when it has the energy (Steven, 2026-11-26:
"交给会话做第一批吧", the first Terran batch of skills the copilot casts; deviation 180).

Mode off / remind / auto, default auto; `!mule off|remind|auto`. Through a lease and the ledger,
a cast on the shared CastBehavior (InstantCast, copilot/races/terran_cast.py; refactor batch 2,
2026-11-27), on a macro lease as when it was a MacroBase behavior:

Caster: a finished orbital command with at least `energy` (50) energy, not one that cast within
`pending_s` (the energy drops a step later), and not when the MULE would spend a scan that has
to be kept: once the enemy showed a cloaked or burrowed unit (a burrowed roach: burrow tech),
or one of `cloak_types` (dark templar, banshee, lurker, widow mine, ghost, observer...; a unit
in any of its forms: a base name stands for each, copilot/unit_forms.py, so an observer in
surveillance mode counts, OBSERVERSIEGEMODE), or from `reserve_after_s` (5:30) on,
the orbitals together keep `scan_reserve` (50) energy, so a MULE is called only from energy
above that (the richest orbital first).
Target: a mineral field at one of our finished bases, the field with the most minerals left at
the base that needs workers most (its mineral workers below its ideal first), then the base with
the most minerals left; never a field below `min_field_minerals` (400: a MULE mines about 225,
unverified) nor one out of sight (a snapshot has no contents). No field: no MULE.

The lease is on the orbital (`structures`); one CALLDOWNMULE_CALLDOWNMULE on the field, done the
next step, restore "keep" (an orbital training an SCV keeps training: the call-down uses energy,
not the queue). priority 15, below auto_worker (25), as Protoss's chrono. An orbital you ordered
within `min_human_quiet_ms` (3 s) is left alone: maybe you called the MULE yourself.
remind: "可以扔矿骡" (reminders.mule_ready, config/races/terran.zh.yaml) while an orbital could
cast. The coach's energy_ready says nothing for the orbital any more (config/races/terran.yaml
`casters: {}`): the orbital's energy is auto_mule's, as a nexus's is auto_chrono's.
It spends energy, not minerals: nothing to hold in the shared Budget.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import MacroBehaviorConfig, seconds_to_loops
from copilot.lease.models import Command
from copilot.races.base import RaceProfile
from copilot.races.terran_cast import InstantCast
from copilot.snapshot import Snapshot, UnitView, distance, hidden
from copilot.unit_forms import expand

CALLDOWN_MULE = AbilityId.CALLDOWNMULE_CALLDOWNMULE.value
ORBITAL = UnitTypeId.ORBITALCOMMAND.name
FIELD_REACH = 10.0  # a mineral field this close to a townhall is that base's
# enemy units that are or make cloaked or burrowed attackers: keep a scan's energy. Each in
# every form (expand: LURKERMP is a burrowed one too, WIDOWMINE a burrowed mine, OBSERVER one in
# surveillance mode, GHOST GHOSTNOVA)
DEFAULT_CLOAK_TYPES = [
    "DARKTEMPLAR",
    "BANSHEE",
    "LURKERMP",
    "LURKERMPEGG",
    "WIDOWMINE",
    "GHOST",
    "OBSERVER",
]


class AutoMuleConfig(MacroBehaviorConfig):
    """config/races/terran.yaml `auto_mule:` (copilot.races.terran.TerranConfig)."""

    priority: int = 15  # below auto_worker (25): an orbital about to train is left to it
    max_duration_s: float = 0.5  # one call-down, done the next step
    min_human_quiet_ms: int = 3000
    color: tuple[int, int, int] = (255, 190, 90)
    label: str = "AI-mule"
    remind_cooldown_s: float = Field(default=20.0, ge=0.0)
    energy: float = Field(default=50.0, gt=0.0)  # one MULE (unverified: the game data has none)
    pending_s: float = Field(default=1.0, ge=0.0)  # just cast, before the energy drops
    scan_reserve: float = Field(default=50.0, ge=0.0)  # one scan kept, once it may be needed
    reserve_after_s: float = Field(default=330.0, ge=0.0)  # 5:30: cloak tech comes about then
    cloak_types: list[str] = Field(default_factory=lambda: list(DEFAULT_CLOAK_TYPES))
    min_field_minerals: int = Field(default=400, ge=0)  # a MULE mines about 225 (unverified)


class AutoMule(InstantCast):
    id = "auto_mule"
    structures = True  # it leases orbital commands

    def __init__(self, cfg: AutoMuleConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.mule = cfg
        self.unit_types = frozenset({ORBITAL})
        self.halls = race.townhalls  # the bases whose fields a MULE mines
        self.cloak_types = expand(cfg.cloak_types)  # each in every form
        self.pending_loops = seconds_to_loops(cfg.pending_s)
        self._called: dict[int, int] = {}  # orbital tag -> loop it called a MULE
        self.cloak_seen = False  # the enemy showed cloak (kept for the game)

    @property
    def calls(self) -> int:
        """MULEs called this game (the summary's report): the casts sent."""
        return self.cast

    # ------------------------------------------------------------ when and where

    def keep_for_scan(self, snap: Snapshot) -> float:
        """Energy the orbitals keep for a scan now (0 until it may be needed)."""
        if not self.cloak_seen:
            self.cloak_seen = any(
                hidden(e) or e.type_name in self.cloak_types for e in snap.enemies
            )
        if self.cloak_seen or snap.time >= self.mule.reserve_after_s:
            return self.mule.scan_reserve
        return 0.0

    def orbitals(self, snap: Snapshot) -> list[UnitView]:
        return [
            u
            for u in snap.own.values()
            if u.type_name == ORBITAL and u.build_progress >= 1.0 and snap.alive(u.tag)
        ]

    def casters(self, snap: Snapshot) -> list[UnitView]:
        """The orbitals that call a MULE this step, the richest first."""
        self._called = {
            t: at for t, at in self._called.items() if snap.loop - at < self.pending_loops
        }
        orbitals = self.orbitals(snap)
        spare = sum(u.energy for u in orbitals) - self.keep_for_scan(snap)
        out = []
        for u in sorted(orbitals, key=lambda o: (-o.energy, o.tag)):
            if u.tag in self._called or u.energy < self.mule.energy:
                continue
            if spare < self.mule.energy:
                break
            spare -= self.mule.energy
            out.append(u)
        return out

    def townhalls(self, snap: Snapshot) -> list[UnitView]:
        """Finished bases (MacroBase's, before the move)."""
        return [
            u for u in snap.own.values() if u.type_name in self.halls and u.build_progress >= 1.0
        ]

    def field(self, snap: Snapshot) -> int | None:
        """The mineral field for a MULE (module docstring), or None."""
        best: tuple[tuple[int, int, int], int] | None = None
        for hall in self.townhalls(snap):
            fields = [
                (tag, snap.mineral_left[tag])
                for tag, p in snap.mineral_fields.items()
                if distance(p, hall.position) <= FIELD_REACH and tag in snap.mineral_left
            ]
            good = [(tag, left) for tag, left in fields if left >= self.mule.min_field_minerals]
            if not good:
                continue
            short = 1 if hall.assigned_harvesters < hall.ideal_harvesters else 0
            base_left = sum(left for _, left in fields)
            tag, left = max(good, key=lambda pair: (pair[1], -pair[0]))
            key = (short, base_left, left)
            if best is None or key > best[0]:
                best = (key, tag)
        return best[1] if best is not None else None

    # ------------------------------------------------------------ the cast

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        casters = self.casters(snap)
        target = self.field(snap) if casters else None
        if target is None:
            return {}
        return {u.tag: Command(CALLDOWN_MULE, target_tag=target) for u in casters}

    def why(self, tag: int, command: Command, snap: Snapshot) -> str:
        return f"MULE at {snap.own[tag].energy:.0f} energy"

    def sent(self, unit: UnitView, command: Command, snap: Snapshot) -> None:
        self._called[unit.tag] = snap.loop

    def report(self) -> dict[str, Any]:
        """The summary's line (Copilot.reports)."""
        return {"calls": self.calls, "line": f"MULEs called: {self.calls}"}

    def remind(self, snap: Snapshot) -> str | None:
        if not self.casters(snap) or self.field(snap) is None:
            return None
        return self.reminder("mule_ready", snap)
