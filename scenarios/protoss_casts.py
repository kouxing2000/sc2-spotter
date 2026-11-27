"""The Protoss cast comparisons (the first batch of casts, 2026-11-26: protoss_shield --compare,
protoss_feedback, protoss_beam, protoss_shade) on the shared trial rig, scenarios/trials.py (the
code audit's second batch, 2026-11-27). One game as Protoss on Simple64, unattended, without
realtime, in the shared arena (scenarios/arena.py: no bases, no workers, the fight in the map's
middle). With --compare the trials alternate the behavior on (auto) and off, at the same spot
with the same units, so what differs is the cast:

  each trial  spawn the spec's units (debug), give them their energy, the synthetic human's
              first orders (hold position), then the behavior's mode for the trial (on: auto,
              off: off; only from the run, so the setup is the same both ways), what a player
              does (a beam on, a shade), run `duration_s`, measure, remove what is left
  rule 3      once a game, the units are asked what they can cast now (get_available_abilities):
              the ability the behavior sends must be there (`abilities` in the report)

CastSpec is what the four share: the other micro behaviors off (OFF_BEHAVIORS: auto_join would
send the army at the enemy, kite would move it), and the other casts' modes off with every macro
mode but the one under test (the rig's `quiet`): one behavior measured. The casts are Protoss's
macro behaviors (its RaceProfile), which micro_only does not build, so a cast spec cannot set it.
Test rig only: it orders the opponent's units (under debug_control_enemy), never ours (the
synthetic human does, as the human would).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from scenarios.common import ENERGY, vitality
from scenarios.trials import Plan, Spec, TrialRig

if TYPE_CHECKING:
    from sc2.position import Point2
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

CASTS = ("auto_shield", "auto_feedback", "auto_beam", "auto_shade")
SETTLE_S = 1.0
CLEANUP_S = 1.0
OFF_BEHAVIORS = ("auto_join", "kite", "low_hp_retreat", "blink_back", "unseen_fire")
HOLD = AbilityId.HOLDPOSITION_HOLD


class CastSpec(Spec):
    """A Protoss cast's trials (the module docstring); a subclass sets name, behavior,
    duration_s and the hooks."""

    race = "protoss"
    micro_off = OFF_BEHAVIORS

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.abilities: dict[str, list[str]] = {}  # unit type -> what it can cast (rule 3)

    @staticmethod
    def own_new(rig: TrialRig, bot: CopilotBot, kind: UnitTypeId) -> list[Unit]:
        """Our units of a type made since the trial's setup."""
        return [u for u in bot.units(kind) if u.tag not in rig.known]

    @staticmethod
    def enemy_new(rig: TrialRig, bot: CopilotBot, kind: UnitTypeId) -> list[Unit]:
        return [u for u in bot.enemy_units(kind) if u.tag not in rig.enemy_known]

    async def ask_abilities(self, bot: CopilotBot, units: list[Unit]) -> None:
        """Rule 3: what these units can cast now, once a type (the report's `abilities`)."""
        units = [u for u in units if u.type_id.name not in self.abilities]
        if not units:
            return
        found = await bot.get_available_abilities(units)
        for u, abilities in zip(units, found, strict=False):
            self.abilities[u.type_id.name] = sorted(a.name for a in abilities)

    @staticmethod
    async def set_energy(bot: CopilotBot, tags: list[int], value: float) -> None:
        if tags:
            await bot.client.debug_set_unit_value(tags, ENERGY, value)

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {"abilities": self.abilities}


def life(units: list[Unit]) -> float:
    return sum(vitality(u) for u in units)


def offset(p: Point2, dx: float, dy: float = 0.0) -> Point2:
    from sc2.position import Point2

    return Point2((p.x + dx, p.y + dy))
