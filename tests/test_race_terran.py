"""Terran's own files (deviation 71): copilot/races/terran.py, config/races/terran.yaml and
terran.zh.yaml, builds/terran/. The values are the ones that were in the shared config before
the move; the behaviors' own tests (test_macro.py, test_coach.py) run as Terran."""

from __future__ import annotations

from pathlib import Path

from fakes import Game, config
from sc2.ids.ability_id import AbilityId

from copilot.coach.library import load_library
from copilot.races import get_race

TERRAN = get_race("terran")
CFG = config()


def test_the_facts_moved_from_the_config() -> None:
    assert TERRAN.worker == "SCV"
    assert (
        TERRAN.townhalls
        == TERRAN.worker_trainers
        == {
            "COMMANDCENTER",
            "ORBITALCOMMAND",
            "PLANETARYFORTRESS",
        }
    )
    assert TERRAN.gas_buildings == {"REFINERY", "REFINERYRICH"}
    assert TERRAN.gather_id == AbilityId.HARVEST_GATHER_SCV.value
    assert TERRAN.mining_ids == {
        AbilityId.HARVEST_GATHER_SCV.value,
        AbilityId.HARVEST_RETURN_SCV.value,
    }
    assert (TERRAN.supply_item, TERRAN.supply_build_id, TERRAN.supply_footprint) == (
        "SUPPLYDEPOT",
        AbilityId.TERRANBUILD_SUPPLYDEPOT.value,
        2.0,
    )
    assert TERRAN.supply_providers == {"SUPPLYDEPOT"}  # no townhalls (71 s CC)
    assert TERRAN.same_as("SUPPLYDEPOT") == {"SUPPLYDEPOT", "SUPPLYDEPOTLOWERED"}
    assert TERRAN.aliases["COMMANDCENTER"][0] == "ORBITALCOMMAND"
    assert TERRAN.escorts and TERRAN.coach is None and dict(TERRAN.chat_words) == {}


def test_terran_macro_behaviors() -> None:
    built = Game().copilot.behaviors
    assert {"idle_worker", "auto_supply", "auto_repair", "auto_worker"} <= set(built)
    modes = Game().copilot.switches.modes()  # the order !status says them in, as before
    assert modes == [
        ("idle_worker", "auto"),
        ("auto_repair", "auto"),
        ("auto_supply", "auto"),
        ("auto_worker", "auto"),
        ("auto_gas", "auto"),  # shared (copilot/macro/auto_gas.py)
    ]


def test_terran_settings() -> None:
    terran = CFG.races["terran"]
    assert CFG.race is terran  # Terran is the default race
    assert terran.default_builds == {  # researched builds (2026-11-23); 211 stays for random
        "zerg": "hellbanshee",
        "protoss": "tvpstd",
        "terran": "tvtstd",
        "random": "211",
    }
    assert terran.suggest["BARRACKS"] == ["MARINE"]
    assert terran.casters == {"ORBITALCOMMAND": 50.0}
    assert terran.hotkeys["SUPPLYDEPOT"] == "B S" and terran.labels["SIEGETANK"] == "Siege Tank"
    assert terran.behaviors == {} and terran.macro == {}  # the shared defaults are Terran's
    played = CFG.for_race()
    assert played.behaviors == CFG.behaviors and played.macro == CFG.macro
    assert played.autotest.min_acquires["auto_worker"] == 4  # Terran's autotest leases


def test_terran_builds_live_in_their_folder() -> None:
    library = load_library()
    terran = {b.key: Path(b.path).parent.name for b in library.for_race("terran")}
    assert {"111", "211", "3rax"} <= set(terran) and set(terran.values()) == {"terran"}
    for build in library.for_race("terran"):  # every build, example or researched
        assert build.army and build.description.isascii()
        assert all(step.label.isascii() for step in build.steps)
