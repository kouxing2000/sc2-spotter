"""A cast a lease: the shared base of the casts (code audit, 2026-11-26; Zerg's OneCast,
copilot/races/zerg_casts.py, promoted).

A cast behavior is a ModedBehavior (off / remind / auto). Each step:
  - `choose(snap)` says which units cast what now (unit tag -> its Command);
  - `find_triggers` asks a lease for each (the reason from `why`);
  - `step` sends the command once (the lease's first step; `sent` for its own bookkeeping),
    and the unit is `waiting` until the lease is done;
  - `done` once the cast is out (`landed`, when the behavior can tell), or the unit no longer
    carries the cast's order (`cast_id`: it is done, or it failed), from the second step after
    the command; or never sent. Done the step after the command, the lease's restore (prior)
    gave the unit its old order back before a cast with a cast time was out: an attacking
    queen's transfusion was dropped without a word from the game (scenario zerg_casts: life
    72 -> 60).
  - `report()` gives the summary its line: casts sent and remind lines said.

The lease's flags stay each cast's own (they differ, and making them one is Steven's call):
Protoss's are macro leases (macro, MacroBase), Zerg's are neither macro nor in rule 5's army
share, Terran's stim is a `cast_lease`. A cast behavior sets them as class attributes.

`cast_range` and `costs_of` read the game data in a cast's `bot_query`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.facts import unit_cost
from copilot.config import MacroBehaviorConfig
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.base import ModedBehavior
from copilot.races.base import RaceProfile
from copilot.snapshot import Snapshot, UnitView

__all__ = ["CastBehavior", "Sent", "cast_range", "costs_of"]


@dataclass(frozen=True)
class Sent:
    """A cast sent and not done yet: when, and the caster's energy then."""

    loop: int
    energy: float


class CastBehavior(ModedBehavior):
    cast_id = 0  # the cast's ability (its order while the unit is casting)

    def __init__(self, cfg: MacroBehaviorConfig, race: RaceProfile | None = None) -> None:
        super().__init__(cfg)
        self.race = race
        self._commands: dict[int, Command] = {}  # tag -> this step's cast
        self._read = False  # the game data read (bot_query), once
        self.cast = 0  # casts sent this game (the summary)
        self.waiting: dict[int, Sent] = {}  # caster -> its cast, sent and not done yet

    # ------------------------------------------------------------ what to cast

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        """Unit tag -> the cast it makes now (none by default)."""
        return {}

    def why(self, tag: int, command: Command, snap: Snapshot) -> str:
        """The lease's reason for this cast."""
        target = command.target_tag if command.target_tag is not None else command.target_point
        return f"{self.id}: {command.ability_id} at {target}"

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._commands = dict(self.choose(snap))
        return [
            self.request(tag, reason=self.why(tag, command, snap))
            for tag, command in self._commands.items()
        ]

    # ------------------------------------------------------------ the lease

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        command = self._commands.pop(unit.tag, None)
        if command is not None:
            self.cast += 1
            self.waiting[unit.tag] = Sent(snap.loop, unit.energy)
            self.sent(unit, command, snap)
        return command

    def sent(self, unit: UnitView, command: Command, snap: Snapshot) -> None:
        """A cast went out (the behavior's own bookkeeping)."""

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        finished = self._done(unit, lease, snap)
        if finished:
            self.waiting.pop(unit.tag, None)
        return finished

    def _done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        if issued is None:
            return unit.tag not in self._commands
        if snap.step <= issued.step:
            return False
        if self.landed(unit, snap):
            return True
        casting = any(o.ability_id == self.cast_id for o in unit.orders)
        return not casting and snap.step > issued.step + 1

    def landed(self, unit: UnitView, snap: Snapshot) -> bool:
        """The cast is out (a behavior that can tell); False: wait for the order to go."""
        return False

    # ------------------------------------------------------------ the summary

    def report(self) -> dict[str, Any]:
        return {
            "line": f"{self.id}: {self.cast} casts; {self.lines} remind lines",
            "cast": self.cast,
            "lines": self.lines,
        }


def costs_of(bot: Any, names: set[str], into: dict[str, int]) -> None:
    """Minerals + gas of each type (the game data's), once (an unknown type: 0)."""
    for name in names - set(into):
        try:
            into[name] = sum(unit_cost(bot, UnitTypeId[name]))  # no ability makes it: 0, quietly
        except Exception:  # a type burnysc2 cannot price
            into[name] = 0


def cast_range(bot: Any, ability: int) -> float | None:
    """The game data's cast range of an ability (None: none there)."""
    try:
        data = bot.game_data.abilities.get(ability)
    except Exception:
        return None
    value = float(data._proto.cast_range) if data is not None else 0.0
    return value if value > 0 else None
