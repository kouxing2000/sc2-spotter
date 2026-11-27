"""What the shared code needs to know about a race: `RaceProfile` (docs/progress.md, "Per-race
files"). Each race has one, `PROFILE` in copilot/races/<race>.py; the shared code only reads it
through `copilot.races.get_race`.

  facts      the game's names: the worker, how it mines, the townhalls, the gas buildings, the
             supply building and the order that makes it, aliases (UnitTypeId / AbilityId names,
             checked against the installed burnysc2 by `problems` and tests/test_races.py)
  macro      the race's auto-macro behaviors, built from the config (`macro`)
  coach      a Coach subclass when the race needs different rules (`coach`); None: the shared one

What may be tuned lives apart, in config/races/<race>.yaml (copilot.config.RaceConfig, or the
race's subclass `SETTINGS`): default builds, hotkeys, labels, suggestions, casters, and
overrides of the shared behaviors / macro defaults.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

if TYPE_CHECKING:
    from copilot.config import Config
    from copilot.micro.base import Behavior


class RaceNotSupported(ValueError):
    """The race has no PROFILE yet (or is "random"): fail before the game starts."""


@dataclass(frozen=True)
class RaceProfile:
    name: str
    worker: str  # UnitTypeId: SCV
    gather: str  # AbilityId: send a worker to a mineral field
    mining: tuple[str, ...]  # AbilityId: the orders of a mining worker (gather, return)
    townhalls: frozenset[str]  # bases workers mine at (finished and landed)
    worker_trainers: frozenset[str]  # structures that train `worker` (auto_worker, worker_idle)
    gas_buildings: frozenset[str]
    supply_item: str  # UnitTypeId auto_supply makes, and the build step it takes over
    supply_build: str  # AbilityId: the order that makes `supply_item`
    supply_providers: frozenset[str]  # supply_soon: one being made is "on the way" (no townhalls)
    supply_footprint: float  # the bot's placement: side of supply_item's square (0: not placed)
    # idle_worker: a builder that goes idle right after one of these orders goes back to mining
    # at once (Steven, G3 game: "the scv after build the supply should go back immediately")
    quick_return_after: frozenset[str]
    # count these as the same build item / army unit (a lowered depot is a depot)
    aliases: Mapping[str, tuple[str, ...]]
    # idle_worker leaves an idle worker near own mechanical army alone (Terran: repair duty)
    escorts: bool
    # Units of this race that are never army, beyond the shared workers / larva / eggs
    # (snapshot.NON_ARMY_TYPES): not counted for rule 5's army share, not put in auto_group's
    # group, never joined to a fight or retreated (Zerg: overlords, queens...). Terran: MULE...
    non_army: frozenset[str]
    # Does the worker stay with a building until it is done? Terran: the SCV builds it all
    # along, so auto_supply's lease ends once it is constructing (restore keep). False (a
    # probe places a pylon and is free): the lease ends once the order is taken (the building
    # stands unfinished at the spot, or the worker no longer has the build order), restore
    # prior: back to mining.
    builder_stays: bool
    # (cfg, profile) -> the race's moded behaviors (ModedBehavior: MacroBase, or a cast,
    # copilot/micro/cast.py), each with its mode off / remind / auto
    macro: Callable[[Config, RaceProfile], list[Behavior]]
    # `!word off|remind|auto` for race-only macro behaviors: word -> behavior id
    chat_words: Mapping[str, str] = field(default_factory=dict)
    # A Coach subclass (same constructor) for rules the race does differently; None: Coach
    coach: Callable[..., Any] | None = None

    # ------------------------------------------------------------ ability ids

    @cached_property  # read every step by the macro behaviors
    def gather_id(self) -> int:
        return AbilityId[self.gather].value

    @cached_property  # read every step by the macro behaviors
    def mining_ids(self) -> frozenset[int]:
        return frozenset(AbilityId[a].value for a in self.mining)

    @cached_property  # read every step by the macro behaviors
    def supply_build_id(self) -> int:
        return AbilityId[self.supply_build].value

    @cached_property  # read every step by the macro behaviors
    def quick_return_ids(self) -> frozenset[int]:
        return frozenset(AbilityId[a].value for a in self.quick_return_after)

    def same_as(self, type_name: str) -> frozenset[str]:
        """The type and its aliases (SUPPLYDEPOT: SUPPLYDEPOT, SUPPLYDEPOTLOWERED)."""
        return frozenset({type_name, *self.aliases.get(type_name, ())})

    def canonical(self, type_name: str) -> str:
        """The type it counts as (`aliases`: a WARPGATE is a GATEWAY, a HIVE a HATCHERY): the
        first type whose aliases name it; itself when none does."""
        for base, names in self.aliases.items():
            if type_name in names:
                return base
        return type_name

    # ------------------------------------------------------------ checks (rule 3)

    def problems(self) -> list[str]:
        """Names that are not in the installed burnysc2; empty when every one is."""
        units = {
            self.worker,
            self.supply_item,
            *self.townhalls,
            *self.worker_trainers,
            *self.gas_buildings,
            *self.supply_providers,
            *self.non_army,
            *self.aliases,
            *(a for names in self.aliases.values() for a in names),
        }
        abilities = {self.gather, self.supply_build, *self.mining, *self.quick_return_after}
        bad = [f"not a UnitTypeId: {n}" for n in sorted(units - set(UnitTypeId.__members__))]
        bad += [f"not an AbilityId: {n}" for n in sorted(abilities - set(AbilityId.__members__))]
        return [f"{self.name}: {b}" for b in bad]
