"""Game data the coach needs, read once at the start of a game (rule 3: game values from the
API's game data, not typed in).

  creation: UnitTypeId name -> the exact ability that makes it (an SCV's build order, a
            barracks' train order, a CC's orbital morph), for "is one on the way?"
  research: UpgradeId name -> the exact ability that researches it
  costs:    UnitTypeId name -> (minerals, vespene), for "can the cheapest unit be afforded?";
            UpgradeId names too (auto_gas: the gas the build wants soon)
  times:    UnitTypeId name -> game seconds to build or train it (auto_gas: army gas a second)
  requires: UnitTypeId name -> the building it requires (tech_requirement; None: none), and
  attached: UnitTypeId name -> needs an add-on on its maker (require_attached): what a build
            step needs first (copilot/coach/requirements.py)

Plain dicts, so the rules run in unit tests without SC2 (tests build a GameFacts by hand).

`train_table`: which units a production building trains, with burnysc2's TRAIN_INFO (the
ability, whether it needs a tech lab, a required building); static, no game needed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI


@dataclass(frozen=True)
class Trainable:
    ability: int  # the exact train ability
    techlab: bool  # needs a tech lab on the building
    requires: str | None  # a building that must exist (ARMORY for thors), UnitTypeId name


def train_table(structures: Iterable[str]) -> dict[str, dict[str, Trainable]]:
    from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
    from sc2.ids.ability_id import AbilityId
    from sc2.ids.unit_typeid import UnitTypeId

    table: dict[str, dict[str, Trainable]] = {}
    for name in structures:
        trains = TRAIN_INFO.get(UnitTypeId[name], {})
        rows: dict[str, Trainable] = {}
        for unit, info in trains.items():
            ability = cast(AbilityId, info["ability"])
            required = cast(UnitTypeId | None, info.get("required_building"))
            rows[unit.name] = Trainable(
                ability.value,
                bool(info.get("requires_techlab", False)),
                required.name if required is not None else None,
            )
        table[name] = rows
    return table


@dataclass(frozen=True)
class GameFacts:
    creation: Mapping[str, int] = field(default_factory=dict)
    research: Mapping[str, int] = field(default_factory=dict)
    costs: Mapping[str, tuple[int, int]] = field(default_factory=dict)
    requires: Mapping[str, str | None] = field(default_factory=dict)
    attached: Mapping[str, bool] = field(default_factory=dict)
    times: Mapping[str, float] = field(default_factory=dict)


def read_game_facts(bot: BotAI, units: Iterable[str], upgrades: Iterable[str]) -> GameFacts:
    """Look the names up in `bot.game_data`; a name the data has no ability for is left out."""
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.ids.upgrade_id import UpgradeId

    creation: dict[str, int] = {}
    costs: dict[str, tuple[int, int]] = {}
    times: dict[str, float] = {}
    requires: dict[str, str | None] = {}
    attached: dict[str, bool] = {}
    known = UnitTypeId._value2member_map_
    for name in sorted(set(units)):
        type_id = UnitTypeId[name]
        data = bot.game_data.units.get(type_id.value)
        if data is None:
            continue
        need = data._proto.tech_requirement
        member = known.get(need) if need else None
        requires[name] = member.name if member is not None else None  # type: ignore[attr-defined]
        attached[name] = bool(data._proto.require_attached)
        ability = data.creation_ability
        if ability is not None:
            creation[name] = ability.exact_id.value
        cost = bot.calculate_cost(type_id)
        costs[name] = (cost.minerals, cost.vespene)
        if data.cost.time:  # game loops (22.4 a game second at faster)
            times[name] = data.cost.time / 22.4
    research: dict[str, int] = {}
    for name in sorted(set(upgrades)):
        upgrade = bot.game_data.upgrades.get(UpgradeId[name].value)
        if upgrade is not None and upgrade.research_ability is not None:
            research[name] = upgrade.research_ability.exact_id.value
        if upgrade is not None:
            cost = bot.calculate_cost(UpgradeId[name])
            costs[name] = (cost.minerals, cost.vespene)
    return GameFacts(
        creation=creation,
        research=research,
        costs=costs,
        requires=requires,
        attached=attached,
        times=times,
    )
