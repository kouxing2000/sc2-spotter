"""Game data the coach needs, read once at the start of a game (rule 3: game values from the
API's game data, not typed in).

  creation: UnitTypeId name -> the exact ability that makes it (an SCV's build order, a
            barracks' train order, a CC's orbital morph), for "is one on the way?": the game
            data's creation ability when the game has it available, else the available
            ability named MorphTo<unit> (`made_by`; SC2 5.0.17's baneling, deviation 167)
  research: UpgradeId name -> the exact ability that researches it
  costs:    UnitTypeId name -> (minerals, vespene), for "can the cheapest unit be afforded?";
            UpgradeId names too (auto_gas: the gas the build wants soon)
  times:    UnitTypeId name -> game seconds to build or train it (auto_gas: army gas a second)
  supply:   UnitTypeId name -> the supply it takes (food_required; auto_supply's production
            rate, deviation 169)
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
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI
    from sc2.ids.unit_typeid import UnitTypeId

# burnysc2's calculate_cost prices these itself, before it looks at the creation ability
PRICED_BY_BURNYSC2 = frozenset({"REACTOR", "TECHLAB", "ARCHON", "BANELING"})


def unit_cost(bot: Any, type_id: UnitTypeId) -> tuple[int, int]:
    """(minerals, gas): burnysc2's calculate_cost, without the error line it logs for a type no
    ability makes. That is 0, 0 there too: the MULE, the interceptor, the Raven's drones and the
    campaign's machines (every Mechanical type is in GameFacts for auto_repair; 20 lines at the
    start of every game in SC2 5.0.17, read as a bug by anyone who sees the log, 2026-11-30).
    A type the game data does not have: 0, 0."""
    data = bot.game_data.units.get(type_id.value)
    if data is None:
        return (0, 0)
    if type_id.name not in PRICED_BY_BURNYSC2 and data.creation_ability is None:
        return (0, 0)
    cost = bot.calculate_cost(type_id)
    return (int(cost.minerals), int(cost.vespene))


# An ability that morphs one unit into another, by its name in SC2's data: "MorphTo" + the unit's
# game-data name (MorphToBaneling, MorphToRavager, MorphToLurker, MorphToOverseer...)
MORPH_PREFIX = "MorphTo"


def made_by(game_data: Any, type_id: int) -> int | None:
    """The raw id of the ability that makes this unit type in this SC2 (rule 3: the game
    data). Its creation ability when that is available; else the available ability named
    MORPH_PREFIX + the unit's name; else the creation ability as listed (None: none).

    SC2 5.0.17 (the Zerg session's scenarios baneling_morph and zerg_morphs, Z26/Z27): the
    BANELING's creation ability is still 80 MorphZerglingToBaneling, not available, and SC2
    answers NotSupported to it; the zergling's morph is 4124 MorphToBaneling (burnysc2 calls
    4124 MOTHERSHIPCLOAK_ORACLECLOAKFIELD, and its own MORPHTOBANELING_BANELING 4121 is an
    observer's morph in this build). The cocoon keeps the zergling's tag and carries 4124, so
    that is the order the coach counts as a baneling on the way. Every other Zerg morph's
    creation ability is right (ravager 2330, lurker 2332, overseer 1448, brood lord 1372, lair
    1216, hive 1218)."""
    data = game_data.units.get(type_id)
    if data is None:
        return None
    made = data.creation_ability
    if made is not None and made._proto.available:
        return int(made._proto.ability_id)
    wanted = MORPH_PREFIX + str(data.name)
    named = sorted(
        raw
        for raw, a in game_data.abilities.items()
        if a._proto.available and a._proto.link_name == wanted
    )
    if named:
        return int(named[0])
    return int(made._proto.ability_id) if made is not None else None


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
    supply: Mapping[str, float] = field(default_factory=dict)
    # every unit type (ours and the enemy's) -> minerals + gas, the game data's cost of one:
    # auto_join weighs a fight with it (Steven 2026-11-25: "if there are too many enemies,
    # then avoid battle"). A zergling is 25; a morph (baneling, archon) its whole cost.
    values: Mapping[str, float] = field(default_factory=dict)


def unit_values(bot: BotAI) -> dict[str, float]:
    """UnitTypeId name -> minerals + gas from the game data, for every type burnysc2 knows.
    The raw proto's numbers: burnysc2's calculate_cost logs an error for each type it has no
    creation ability for."""
    from sc2.ids.unit_typeid import UnitTypeId

    known = UnitTypeId._value2member_map_
    out: dict[str, float] = {}
    for type_value, data in bot.game_data.units.items():
        member = known.get(type_value)
        if member is None:
            continue
        p = data._proto
        out[member.name] = float(p.mineral_cost + p.vespene_cost)  # type: ignore[attr-defined]
    return out


def read_game_facts(bot: BotAI, units: Iterable[str], upgrades: Iterable[str]) -> GameFacts:
    """Look the names up in `bot.game_data`; a name the data has no ability for is left out."""
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.ids.upgrade_id import UpgradeId

    creation: dict[str, int] = {}
    costs: dict[str, tuple[int, int]] = {}
    times: dict[str, float] = {}
    requires: dict[str, str | None] = {}
    attached: dict[str, bool] = {}
    supply: dict[str, float] = {}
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
        supply[name] = float(data._proto.food_required)
        ability = made_by(bot.game_data, type_id.value)
        if ability is not None:
            creation[name] = ability
        costs[name] = unit_cost(bot, type_id)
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
            research_time = getattr(upgrade.cost, "time", None)
            if research_time:  # game loops: the plan's countdown to an upgrade (deviation 178)
                times[name] = research_time / 22.4
    return GameFacts(
        creation=creation,
        research=research,
        costs=costs,
        requires=requires,
        attached=attached,
        times=times,
        supply=supply,
    )
