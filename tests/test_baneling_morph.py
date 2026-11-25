"""The zergling's baneling morph from the game data (scenarios/zerg_common.py `baneling_morph`,
Z26). Found in 5.0.17 by the scenario baneling_morph (since replaced by zerg_morphs' BANELING
row, which checks it in a game): the BANELING's creation ability is 80
(MorphZerglingToBaneling), not available, and SC2 answers NotSupported to it; burnysc2's
MORPHTOBANELING_BANELING (4121) is an observer's morph in that build; the zergling's listed
ability 4124 (MorphToBaneling) makes the baneling."""

from __future__ import annotations

from types import SimpleNamespace as NS
from typing import Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from scenarios.sim_races import creation_id
from scenarios.zerg_common import baneling_morph


def ability(link: str, available: bool = True) -> Any:
    return NS(_proto=NS(link_name=link, available=available))


def bot(abilities: dict[int, Any], creation_available: bool = False) -> Any:
    made = NS(
        exact_id=AbilityId.MORPHZERGLINGTOBANELING_BANELING,
        _proto=NS(available=creation_available),
    )
    units = {UnitTypeId.BANELING.value: NS(creation_ability=made)}
    return NS(game_data=NS(abilities=dict(abilities), units=units))


SC2_5_0_17 = {
    80: ability("MorphZerglingToBaneling", available=False),
    4121: ability("ObserverMorphtoObserverSiege"),
    4124: ability("MorphToBaneling"),
}


def test_the_morph_by_its_name_not_the_creation_ability_or_burnysc2s_id() -> None:
    assert baneling_morph(bot(SC2_5_0_17)).value == 4124


def test_the_name_must_be_available() -> None:
    abilities = {**SC2_5_0_17, 4124: ability("MorphToBaneling", available=False)}
    assert baneling_morph(bot(abilities)) == AbilityId.MORPHTOBANELING_BANELING  # 4121


def test_an_available_creation_ability_without_the_name() -> None:
    abilities = {80: ability("MorphZerglingToBaneling")}
    morph = baneling_morph(bot(abilities, creation_available=True))
    assert morph == AbilityId.MORPHZERGLINGTOBANELING_BANELING


def test_burnysc2s_table_last() -> None:
    assert baneling_morph(bot({})) == AbilityId.MORPHTOBANELING_BANELING


def test_once_a_game() -> None:
    game = bot(SC2_5_0_17)
    assert baneling_morph(game).value == 4124
    game.game_data.abilities.clear()  # the same game data: the cached answer
    assert baneling_morph(game).value == 4124
    assert baneling_morph(bot({})).value == 4121  # another game's data: looked up again


def test_the_simulated_player_sends_and_counts_it() -> None:
    """sim_races: the order it sends and the one `pending` counts on a cocoon (it carries
    the morph's order while it morphs)."""
    assert creation_id(bot(SC2_5_0_17), UnitTypeId.BANELING) == 4124
