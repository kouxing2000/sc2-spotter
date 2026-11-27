"""How much a unit adds to a fight, for every race (auto_join's weighing, deviation 109; the
coach's plan compares the armies with it too, deviation 178).

A unit counts (`counts`) when it can shoot ground (a sieged tank, a burrowed lurker; not a
burrowed roach: no weapon while burrowed) or is a support unit (`support_types`: medivac, high
templar, infestor, a burrowed mine...); a worker only when it was sent to attack (our own:
enemy orders are not seen); never a structure (enemy defenses are counted apart) or
`uncounted_types` (an interceptor: its carrier's cost has it). How much (`of`): minerals + gas
from the game data (GameFacts.values; a unit that costs nothing `free_value`, a type the data
lacks `unknown_value`) times what is left of its health and shields.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoJoinConfig
from copilot.snapshot import UnitView
from copilot.unit_forms import base_form, expand

ATTACKS = frozenset({AbilityId.ATTACK.value, AbilityId.ATTACK_ATTACK.value})  # a worker sent in


class Strength:
    def __init__(
        self,
        support: Iterable[str] = (),
        uncounted: Iterable[str] = ("INTERCEPTOR",),
        unknown_value: float = 50.0,
        free_value: float = 10.0,
    ) -> None:
        self.support = expand(support)  # a base name: every form of it (copilot/unit_forms.py)
        self.uncounted = expand(uncounted)
        self.unknown_value = unknown_value
        self.free_value = free_value
        # the pipeline: a unit type's minerals + gas (GameFacts.values); None in tests
        self.value_of: Callable[[str], float | None] | None = None

    @classmethod
    def of_config(cls, cfg: AutoJoinConfig) -> Strength:
        """auto_join's settings (behaviors.auto_join: support_types, uncounted_types...)."""
        return cls(cfg.support_types, cfg.uncounted_types, cfg.unknown_value, cfg.free_value)

    def of(self, unit: UnitView) -> float:
        value = self.value_of(unit.type_name) if self.value_of is not None else None
        if (
            value is None
            and self.value_of is not None
            and base_form(unit.type_name) != unit.type_name
        ):
            value = self.value_of(base_form(unit.type_name))  # a sieged tank: a tank's cost
        if value is None:
            value = self.unknown_value
        elif value <= 0:
            value = self.free_value
        full = unit.health_max + unit.shield_max
        if full <= 0:
            return value * max(unit.health_percentage, 0.0)
        left = unit.health_percentage * unit.health_max + min(unit.shield, unit.shield_max)
        return value * max(left / full, 0.0)

    def counts(self, unit: UnitView, non_army: frozenset[str]) -> bool:
        if unit.is_structure or unit.type_name in self.uncounted:
            return False
        if unit.type_name in non_army:
            order = unit.order
            return order is not None and order.ability_id in ATTACKS
        return unit.ground_range > 0 or unit.type_name in self.support

    def total(self, units: Iterable[UnitView], non_army: frozenset[str]) -> float:
        """The strength of the units that count."""
        return sum(self.of(u) for u in units if self.counts(u, non_army))
