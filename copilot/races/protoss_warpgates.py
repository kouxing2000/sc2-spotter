"""How many warp gates can warp in now: counted from the warp-ins the game shows.

A warp gate never has a train order, so the Snapshot cannot tell a ready warp gate from one on
cooldown. SC2 5.0.17 does not show it anywhere else either (probe 2026-11-23, docs/races/
protoss.md P2): `get_available_abilities` lists WARPGATETRAIN_ZEALOT all through the cooldown
(warp-ins in it were refused with NotEnoughCharges), the gate has no order, buff or weapon
cooldown, and a warp-in command is not echoed in the observation's actions, so it cannot be
tied to a gate either.

What the game does show: a warped-in unit appears at once, warping (build_progress < 1), while
a unit a gateway trains appears finished. Each new warping unit of `cooldowns` is one warp-in,
and it keeps one warp gate busy for that unit's cooldown (from config/races/protoss.yaml
`warpgate_cooldowns`, unverified but the zealot's 20 s). So, every step:

    ready = powered finished warp gates - warp-ins still cooling down (at least 0)

and which gates are the ready ones is not known: the coach calls the `ready` lowest-tag gates
idle (stable from step to step), auto_chrono boosts warp gates only while every powered one is
cooling (then any of them is right). The Snapshot has no build_progress for units (1.0), so
the owners read the bot through the race hook `bot_query` (copilot/bot.py: once per step,
after the pipeline, outside its timing). Read-only; no request is sent (rule 4, rule 5).
Known limits: a Chrono Boosted gate cools down faster than counted, and a warp-in that was
cancelled still counts until its cooldown ends.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import seconds_to_loops

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI

WARPGATE = UnitTypeId.WARPGATE.name
DEFAULT_COOLDOWN_S = 20.0  # a warp-in of a type without a cooldown in the config
# Warp gate cooldown after a warp-in, seconds (LotV): the zealot's measured (2026-11-23: refused
# until 18.9 s, taken at 21.1 s after the warp-in, read every 0.5-3 s); the rest unverified.
DEFAULT_COOLDOWNS = {
    "ZEALOT": 20.0,
    "ADEPT": 20.0,
    "STALKER": 23.0,
    "SENTRY": 23.0,
    "HIGHTEMPLAR": 32.0,
    "DARKTEMPLAR": 32.0,
}
# Protoss buildings that work without a pylon's power (and need none to be placed); a power
# field to warp into (ProtossCoach._race_can_make)
NO_POWER_NEEDED = frozenset(
    {"NEXUS", "PYLON", "PYLONOVERCHARGED", "ASSIMILATOR", "ASSIMILATORRICH"}
)
POWER_FIELDS = frozenset({"PYLON", "WARPPRISMPHASING"})


def unpowered(bot: BotAI, names: Iterable[str]) -> set[int]:
    """Finished own buildings of these types that need power and have none (their pylon died):
    they make nothing, so auto_chrono does not boost them and the coach does not call them idle
    (docs/races/protoss.md P9). Read-only: the bot's own units, no request. The Snapshot has no
    power, so the owners read it here, through their `bot_query` (one step behind)."""
    wanted = set(names) - NO_POWER_NEEDED
    if not wanted:
        return set()
    return {s.tag for s in bot.structures.ready if s.type_id.name in wanted and not s.is_powered}


class WarpTracker:
    def __init__(self, cooldowns: Mapping[str, float]) -> None:
        self.cooldown_loops = {name: seconds_to_loops(s) for name, s in cooldowns.items()}
        self.default_loops = seconds_to_loops(DEFAULT_COOLDOWN_S)
        self.gates: list[int] = []  # finished, powered warp gates, by tag
        self.cooling: list[int] = []  # end loops of the warp-ins still cooling down
        self.warp_ins = 0  # counted this game (telemetry, tests)
        self._warping: set[int] = set()  # warping units already counted
        self._loop = -1

    def types(self) -> frozenset[str]:
        return frozenset(self.cooldown_loops)

    def observe(self, loop: int, gates: Iterable[int], warping: Iterable[tuple[int, str]]) -> None:
        """One step: the powered finished warp gates and the own units warping in now."""
        if loop == self._loop:
            return
        self._loop = loop
        self.gates = sorted(gates)
        now = {tag: name for tag, name in warping if name in self.cooldown_loops}
        for tag in now.keys() - self._warping:
            self.cooling.append(loop + self.cooldown_loops.get(now[tag], self.default_loops))
            self.warp_ins += 1
        self._warping = set(now)
        self.cooling = [end for end in self.cooling if end > loop]

    def ready_count(self) -> int:
        return max(0, len(self.gates) - len(self.cooling))

    def is_ready(self, tag: int) -> bool:
        """One of the `ready_count` lowest-tag powered gates."""
        return tag in self.gates[: self.ready_count()]

    def all_cooling(self) -> bool:
        """Every powered warp gate is on cooldown (so any of them is)."""
        return bool(self.gates) and self.ready_count() == 0

    async def query(self, bot: BotAI) -> None:
        """Read the bot's own units (no request); returns at once without warp gates."""
        gates = [g.tag for g in bot.structures(UnitTypeId.WARPGATE).ready if g.is_powered]
        if not gates and not self.cooling:
            self.gates = []
            return
        names = self.types()
        warping = [
            (u.tag, u.type_id.name)
            for u in bot.units
            if u.build_progress < 1.0 and u.type_id.name in names
        ]
        self.observe(bot.state.game_loop, gates, warping)
