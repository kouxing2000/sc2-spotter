"""The coach's game facts (copilot/coach/facts.py): which ability makes a unit in this SC2
(deviation 167). SC2 5.0.17's baneling: the game data's creation ability 80
(MorphZerglingToBaneling) is not available; the zergling's MorphToBaneling is 4124, and the
cocoon carries it. Fake game data, no SC2."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fakes import coach_for, snapshot, unit, write_build
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.facts import GameFacts, made_by, read_game_facts, unit_cost
from copilot.snapshot import OrderView

MORPH_TO_BANELING = 4124  # SC2 5.0.17 (scenario baneling_morph, Z26)
OLD_BANELING = 80  # MorphZerglingToBaneling: listed, not available
OBSERVER_MORPH = 4121  # burnysc2's MORPHTOBANELING_BANELING: an observer's morph in 5.0.17
MORPH_TO_RAVAGER = 2330


def ability(raw: int, link: str, available: bool = True) -> Any:
    proto = SimpleNamespace(ability_id=raw, link_name=link, available=available)
    return SimpleNamespace(_proto=proto)


def unit_data(name: str, made: Any) -> Any:
    return SimpleNamespace(
        name=name,
        creation_ability=made,
        _proto=SimpleNamespace(tech_requirement=0, require_attached=False, food_required=0.5),
        cost=SimpleNamespace(time=0),
    )


def game_data(available_morph: bool = True) -> Any:
    abilities = {
        OLD_BANELING: ability(OLD_BANELING, "MorphZerglingToBaneling", available=False),
        OBSERVER_MORPH: ability(OBSERVER_MORPH, "ObserverMorphtoObserverSiege"),
        MORPH_TO_BANELING: ability(MORPH_TO_BANELING, "MorphToBaneling", available_morph),
        MORPH_TO_RAVAGER: ability(MORPH_TO_RAVAGER, "MorphToRavager"),
    }
    units = {
        UnitTypeId.BANELING.value: unit_data("Baneling", abilities[OLD_BANELING]),
        UnitTypeId.RAVAGER.value: unit_data("Ravager", abilities[MORPH_TO_RAVAGER]),
        UnitTypeId.LARVA.value: unit_data("Larva", None),
    }
    return SimpleNamespace(units=units, abilities=abilities, upgrades={})


def test_the_baneling_is_made_by_the_available_morph_not_the_listed_one() -> None:
    data = game_data()
    assert made_by(data, UnitTypeId.BANELING.value) == MORPH_TO_BANELING
    assert made_by(data, UnitTypeId.RAVAGER.value) == MORPH_TO_RAVAGER  # available: as listed
    assert made_by(data, UnitTypeId.LARVA.value) is None  # made by nothing
    assert made_by(data, UnitTypeId.MARINE.value) is None  # not in the data
    # no available MorphToBaneling (another build): the creation ability as listed
    assert made_by(game_data(available_morph=False), UnitTypeId.BANELING.value) == OLD_BANELING


def test_the_game_facts_carry_4124_for_the_baneling() -> None:
    cost = SimpleNamespace(minerals=25, vespene=25)
    bot = SimpleNamespace(game_data=game_data(), calculate_cost=lambda _: cost)
    facts = read_game_facts(bot, ["BANELING", "RAVAGER"], [])  # type: ignore[arg-type]
    assert facts.creation == {"BANELING": MORPH_TO_BANELING, "RAVAGER": MORPH_TO_RAVAGER}
    assert facts.costs["BANELING"] == (25, 25)


def test_unit_values_are_minerals_and_gas_of_every_known_type_for_auto_join() -> None:
    """auto_join weighs fights with them (deviation 109): the raw proto's costs, a type
    burnysc2 does not know left out; the pipeline hands them to auto_join."""
    from fakes import Game

    from copilot.coach.facts import unit_values
    from copilot.micro.behaviors.auto_join import AutoJoin

    def priced(minerals: int, gas: int) -> Any:
        return SimpleNamespace(_proto=SimpleNamespace(mineral_cost=minerals, vespene_cost=gas))

    units = {
        UnitTypeId.ZERGLING.value: priced(25, 0),
        UnitTypeId.BANELING.value: priced(50, 25),
        999_999: priced(1, 1),  # unknown to burnysc2
    }
    values = unit_values(SimpleNamespace(game_data=SimpleNamespace(units=units)))  # type: ignore[arg-type]
    assert values == {"ZERGLING": 25.0, "BANELING": 75.0}
    game = Game()
    game.copilot.set_facts(GameFacts(values=values))
    join = game.copilot.behaviors["auto_join"]
    assert isinstance(join, AutoJoin) and join.value_of is not None
    assert join.value_of("BANELING") == 75.0 and join.value_of("MARINE") is None


def cocoon(tag: int) -> Any:
    """A zergling morphing: BANELINGCOCOON, the same tag, carrying the morph's order."""
    return unit(tag, "BANELINGCOCOON", orders=(OrderView(MORPH_TO_BANELING),))


def test_a_baneling_cocoon_is_a_baneling_on_the_way_for_the_build_and_the_army(
    tmp_path: Path,
) -> None:
    build = write_build(
        tmp_path, "zerg", "  - { time: '0:10', item: BANELING, say: 毒爆虫, label: Baneling }\n"
    )
    facts = GameFacts(creation={"BANELING": MORPH_TO_BANELING})
    coach = coach_for("zerg", build, facts=facts)
    coach.army = {"ZERGLING": 1.0, "BANELING": 1.0}
    tracker = coach.tracker
    assert tracker is not None
    snap = snapshot([cocoon(1), cocoon(2), unit(3, "BANELING"), unit(4, "ZERGLING")])
    assert tracker.have("BANELING", snap) == 3
    assert coach.army_count("BANELING", snap) == 3
    assert coach.army_count("ZERGLING", snap) == 1
    # with the listed id (80) the cocoons were not counted: only the hatched one
    old = coach_for("zerg", build, facts=GameFacts(creation={"BANELING": OLD_BANELING}))
    assert old.tracker is not None and old.tracker.have("BANELING", snap) == 1
    assert old.army_count("BANELING", snap) == 1


def test_a_type_no_ability_makes_is_free_without_asking_burnysc2() -> None:
    """burnysc2's calculate_cost logs an error for each (every Mechanical type is in the facts:
    20 lines at every game's start, the MULE, BYPASSARMORDRONE...) and gives 0, 0; unit_cost
    gives 0, 0 without asking. The four it prices itself, and every other type, it is asked."""
    asked: list[UnitTypeId] = []

    def calculate_cost(type_id: UnitTypeId) -> Any:
        asked.append(type_id)
        return SimpleNamespace(minerals=25, vespene=25)

    units = {
        UnitTypeId.MULE.value: unit_data("MULE", None),
        UnitTypeId.BANELING.value: unit_data("Baneling", None),  # priced by burnysc2 itself
        UnitTypeId.RAVAGER.value: unit_data("Ravager", object()),
    }
    bot = SimpleNamespace(game_data=SimpleNamespace(units=units), calculate_cost=calculate_cost)
    assert unit_cost(bot, UnitTypeId.MULE) == (0, 0)
    assert unit_cost(bot, UnitTypeId.MARINE) == (0, 0)  # not in the game data
    assert unit_cost(bot, UnitTypeId.BANELING) == (25, 25)
    assert unit_cost(bot, UnitTypeId.RAVAGER) == (25, 25)
    assert asked == [UnitTypeId.BANELING, UnitTypeId.RAVAGER]
