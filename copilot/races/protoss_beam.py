"""auto_beam: an oracle's Pulsar Beam goes off when it has had nothing to shoot for a while, to
save its energy (Steven, 2026-11-26, the first batch of Protoss casts; turning it on stays
yours).

Pulsar Beam on (BEHAVIOR_PULSARBEAMON, 25 energy, then it drains energy while on: unverified)
shows as the ORACLEWEAPON buff on the oracle; off is BEHAVIOR_PULSARBEAMOFF (no target, instant).
An oracle with the buff turns it off when no enemy on the ground (a unit or a structure: the beam
hits ground only) has been within `reach` of it for `idle_s`. `reach` is the beam's range (4,
unverified) plus room for the oracle to fly at a target the player is going for (9 in all).
A beam that was just turned on gets `idle_s` too (you may be flying it in).
The lease is one step, restore keep: the toggle keeps the oracle's order. priority 35.
remind: "先知光束可以关了". !beam (or !oracle) off|remind|auto.

On the shared CastBehavior (copilot/micro/cast.py; refactor batch 2, 2026-11-27): `choose`
says who casts what, and the base sends each cast once, counts it and gives the summary its
line. A macro lease as before (`macro`, a class attribute).
"""

from __future__ import annotations

from pydantic import Field
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import MacroBehaviorConfig, seconds_to_loops
from copilot.lease.models import Command
from copilot.micro.cast import CastBehavior
from copilot.races.base import RaceProfile
from copilot.snapshot import Snapshot, UnitView, distance

BEAM_OFF = AbilityId.BEHAVIOR_PULSARBEAMOFF.value
BEAM_ON = BuffId.ORACLEWEAPON.name
ORACLE = UnitTypeId.ORACLE.name


class AutoBeamConfig(MacroBehaviorConfig):
    """config/races/protoss.yaml `auto_beam:` (copilot.races.protoss.ProtossConfig)."""

    priority: int = 35
    max_duration_s: float = 0.3  # one toggle, done the next step
    min_human_quiet_ms: int = 2000  # an oracle you just ordered (maybe the beam on) is left alone
    color: tuple[int, int, int] = (200, 160, 255)
    label: str = "AI-beam"
    remind_cooldown_s: float = Field(default=15.0, ge=0.0)
    reach: float = Field(default=9.0, gt=0.0)  # the beam's range (4, unverified) and some flying
    idle_s: float = Field(default=4.0, ge=0.0)  # nothing in reach this long: off


class AutoBeam(CastBehavior):
    id = "auto_beam"
    macro = True  # a macro lease, as before (copilot/micro/cast.py)
    cast_id = BEAM_OFF

    def __init__(self, cfg: AutoBeamConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.beam = cfg
        self.unit_types = frozenset({ORACLE})
        self.idle_loops = seconds_to_loops(cfg.idle_s)
        self._quiet_since: dict[int, int] = {}  # oracle with the beam on -> loop nothing near

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        """The oracles to turn the beam off now."""
        ground = [e.position for e in snap.enemies if not e.is_flying]
        on = [
            u
            for u in snap.own.values()
            if u.type_name == ORACLE and BEAM_ON in u.buffs and snap.alive(u.tag)
        ]
        since: dict[int, int] = {}
        out = []
        for u in on:
            if any(distance(u.position, p) <= self.beam.reach for p in ground):
                continue  # a target near: the beam is working
            since[u.tag] = self._quiet_since.get(u.tag, snap.loop)
            if snap.loop - since[u.tag] >= self.idle_loops:
                out.append(u)
        self._quiet_since = since
        return {u.tag: Command(BEAM_OFF) for u in out}

    def why(self, tag: int, command: Command, snap: Snapshot) -> str:
        return f"beam on, nothing within {self.beam.reach:.0f}"

    def sent(self, unit: UnitView, command: Command, snap: Snapshot) -> None:
        self._quiet_since.pop(unit.tag, None)

    def landed(self, unit: UnitView, snap: Snapshot) -> bool:
        """A toggle that keeps the oracle's order: done the step after."""
        return True

    def remind(self, snap: Snapshot) -> str | None:
        if not self.choose(snap):
            return None
        return self.reminder("beam_idle", snap)
