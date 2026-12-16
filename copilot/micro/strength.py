"""How much a unit adds to a fight, for every race (auto_join's weighing, deviation 109; the
coach's plan compares the armies with it too, deviation 178).

A unit counts (`counts`) when it can shoot ground (a sieged tank, a burrowed lurker; not a
burrowed roach: no weapon while burrowed; a type the game data gives no weapon at all by its
ground range in `threats.weapon_ranges`: a carrier, a void ray, deviation 300) or is a support
unit (`support_types`: medivac, high templar, infestor, a burrowed mine...); a worker only when
it was sent to attack (our own:
enemy orders are not seen); never a structure (enemy defenses are counted apart) or
`uncounted_types` (an interceptor: its carrier's cost has it). How much (`of`): minerals + gas
from the game data (GameFacts.values; a unit that costs nothing `free_value`, a type the data
lacks `unknown_value`) times what is left of its health and shields.

Two ways to weigh our side (deviation 230: one implementation for auto_join and the plan):
  going out  our army (`army`): what counts, but not `home_types` (queens) even when sent to
             attack, and no building: they do not go along (the plan's attack, hold, early and
             fall back)
  at home    a fight at our base (`defends`, `defenses`, `defense`): the army there, and
             `home_types` units that can shoot ground wherever they are, and, with
             `count_defenses`, our finished defenses that can shoot the fight's enemies:
             ground_range for a ground enemy, air_range for a flying one (a spine, a spore
             against air, a cannon, a planetary fortress), a bunker when loaded (its cargo
             counted as CARGO_SLOT: the units inside are not in the observation). auto_join's
             weighing (deviation 222) and the plan's home warnings (deviation 230)
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoJoinConfig
from copilot.snapshot import DEFENSE_WITHOUT_WEAPON, Snapshot, UnitView
from copilot.unit_forms import base_form, expand

ATTACKS = frozenset({AbilityId.ATTACK.value, AbilityId.ATTACK_ATTACK.value})  # a worker sent in
CARGO_SLOT = "MARINE"  # a loaded bunker's cargo: each slot counts as one of these


class Strength:
    def __init__(
        self,
        support: Iterable[str] = (),
        uncounted: Iterable[str] = ("INTERCEPTOR",),
        unknown_value: float = 50.0,
        free_value: float = 10.0,
        home_types: Iterable[str] = ("QUEEN",),
        count_defenses: bool = True,
        ranges: Mapping[str, Sequence[float]] | None = None,
    ) -> None:
        self.support = expand(support)  # a base name: every form of it (copilot/unit_forms.py)
        # threats.weapon_ranges' ground range, for a type the game data gives no weapon (a
        # carrier's interceptors, a void ray's beam: copilot/micro/air.py; deviation 300)
        self.ranges = {name: float(r[0]) for name, r in (ranges or {}).items()}
        self.air_ranges = {name: float(r[1]) for name, r in (ranges or {}).items() if len(r) > 1}
        self.uncounted = expand(uncounted)
        self.unknown_value = unknown_value
        self.free_value = free_value
        self.home_types = frozenset(home_types)  # not army: they defend, they do not go out
        self.count_defenses = count_defenses
        # the pipeline: a unit type's minerals + gas (GameFacts.values); None in tests
        self.value_of: Callable[[str], float | None] | None = None

    @classmethod
    def of_config(cls, cfg: AutoJoinConfig, threats: object | None = None) -> Strength:
        """auto_join's settings (behaviors.auto_join: support_types, uncounted_types,
        home_types, count_defenses...) and `threats.weapon_ranges` (ThreatsConfig)."""
        return cls(
            cfg.support_types,
            cfg.uncounted_types,
            cfg.unknown_value,
            cfg.free_value,
            cfg.home_types,
            cfg.count_defenses,
            getattr(threats, "weapon_ranges", None),
        )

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
        return self.shoots_ground(unit) or unit.type_name in self.support

    def shoots_ground(self, unit: UnitView) -> bool:
        """A ground weapon in the game data, or, for a type with no weapon there at all,
        a ground range in `ranges` (a carrier, a void ray)."""
        if unit.ground_range > 0:
            return True
        return unit.air_range <= 0 and self.ranges.get(unit.type_name, 0.0) > 0

    def shoots_air(self, unit: UnitView) -> bool:
        """An air weapon in the game data, or, for a type with no weapon there at all, an air
        range in `ranges` (a carrier, a void ray)."""
        if unit.air_range > 0:
            return True
        return unit.ground_range <= 0 and self.air_ranges.get(unit.type_name, 0.0) > 0

    def against_air(self, unit: UnitView) -> bool:
        """One that adds to a fight against an army all in the air (deviation 304): it can
        shoot air (a marine, a stalker, a hydralisk, a queen), or a support unit
        (`support_types`: a medivac healing marines, a raven). Not a zealot, a zergling, a
        tank, a roach, a worker."""
        return self.shoots_air(unit) or unit.type_name in self.support

    def total(self, units: Iterable[UnitView], non_army: frozenset[str]) -> float:
        """The strength of the units that count."""
        return sum(self.of(u) for u in units if self.counts(u, non_army))

    # ------------------------------------------------------------ going out

    def army(self, unit: UnitView, non_army: frozenset[str]) -> bool:
        """One of our army going out: counts, but no home_types unit (a queen auto_join sent
        into a fight at home is on an attack order: she still does not go out)."""
        return unit.type_name not in self.home_types and self.counts(unit, non_army)

    def army_total(self, units: Iterable[UnitView], non_army: frozenset[str]) -> float:
        return sum(self.of(u) for u in units if self.army(u, non_army))

    def all_air(self, units: Iterable[UnitView], non_army: frozenset[str]) -> bool:
        """Our army going out is all flying (and there is one): carriers, void rays, BCs,
        with medivacs or not."""
        army = [u for u in units if self.army(u, non_army)]
        return bool(army) and all(u.is_flying for u in army)

    # ------------------------------------------------------------ at home

    def defends(self, unit: UnitView, non_army: frozenset[str]) -> bool:
        """One of ours that adds to a fight at our base: as counts(), and home_types units that
        can shoot ground, busy or not (deviation 222)."""
        if unit.type_name in self.home_types and not unit.is_structure and unit.ground_range > 0:
            return True
        return self.counts(unit, non_army)

    def defenses(self, snap: Snapshot) -> list[UnitView]:
        """Our finished structures that shoot (or a loaded bunker); none without
        count_defenses."""
        if not self.count_defenses:
            return []
        return [
            u
            for u in snap.own.values()
            if u.is_structure
            and u.build_progress >= 1.0
            and snap.alive(u.tag)
            and (u.ground_range > 0 or u.air_range > 0 or self.loaded_bunker(u))
        ]

    @staticmethod
    def loaded_bunker(u: UnitView) -> bool:
        return u.type_name in DEFENSE_WITHOUT_WEAPON and u.cargo > 0

    def defense(self, unit: UnitView, enemies: Iterable[UnitView]) -> float:
        """What one of our defenses adds against these enemies: nothing when it can shoot none
        of them (a spore against roaches); a loaded bunker its cargo too (CARGO_SLOT)."""
        if self.loaded_bunker(unit):
            slot = self.value_of(CARGO_SLOT) if self.value_of is not None else None
            per = slot if slot is not None and slot > 0 else self.unknown_value
            return self.of(unit) + unit.cargo * per
        them = list(enemies)
        ground = unit.ground_range > 0 and any(not e.is_flying for e in them)
        air = unit.air_range > 0 and any(e.is_flying for e in them)
        return self.of(unit) if ground or air else 0.0
