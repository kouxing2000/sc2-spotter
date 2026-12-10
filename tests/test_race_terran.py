"""Terran's own files (deviation 71): copilot/races/terran.py, config/races/terran.yaml and
terran.zh.yaml, builds/terran/. The values are the ones that were in the shared config before
the move; the behaviors' own tests (test_macro.py, test_coach.py) run as Terran."""

from __future__ import annotations

from fakes import Game, config
from sc2.ids.ability_id import AbilityId

from copilot.micro.registry import build_behaviors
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
    assert TERRAN.escorts and TERRAN.coach is None
    assert dict(TERRAN.chat_words) == {
        "mule": "auto_mule",
        "scan": "auto_scan",
        "stim": "auto_stim",
        "yamato": "auto_yamato",  # 2026-12-10
        "siege": "auto_deploy",  # the shared auto_deploy took over auto_siege (183)
        "tank": "auto_deploy",
    }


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
        ("auto_cancel", "auto"),  # shared (copilot/macro/auto_cancel.py)
        ("auto_deploy", "auto"),  # shared (copilot/micro/behaviors/auto_deploy.py)
        ("auto_step", "off"),  # shared, off by default (copilot/macro/auto_step.py)
        # Terran's skills (copilot/races/terran_*.py), highest priority first
        ("auto_stim", "auto"),
        ("auto_yamato", "auto"),  # 47 as stim, after it
        ("auto_scan", "auto"),
        ("auto_mule", "auto"),
    ]


def test_terran_settings() -> None:
    """Rules, not the shipped values (test_races checks that the builds and lines exist)."""
    terran = CFG.races["terran"]
    assert CFG.race is terran  # Terran is the default race
    assert set(terran.default_builds) == {"zerg", "protoss", "terran", "random", "2v2"}
    assert "MARINE" in terran.suggest["BARRACKS"]
    assert terran.casters == {}  # the orbital's energy is auto_mule's and auto_scan's
    assert "SUPPLYDEPOT" in terran.hotkeys and terran.labels["SIEGETANK"].isascii()
    assert terran.behaviors == {} and terran.macro == {}  # the shared defaults are Terran's
    played = CFG.for_race()
    assert played.behaviors == CFG.behaviors and played.macro == CFG.macro
    built = build_behaviors(played, TERRAN)
    minimums = played.autotest.min_acquires  # Terran's autotest leases: its own behaviors
    assert minimums and set(minimums) <= set(built) and min(minimums.values()) >= 1


def test_every_terran_build_has_a_plan() -> None:
    """Steven, 2026-11-26: "我发现我们的 Copilot 不会根据我们的战术告诉我们什么时候该去进攻" and
    "是龟缩防守还是主动骚扰?": every Terran build says, phase by phase, defend, harass or attack
    (the format: builds/protoss/README.md). A deploying unit is not counted in `when`: the plan
    counts one unit type, and auto_deploy keeps tanks, mines and liberators in their other form
    (SIEGETANKSIEGED...), so such a phase would never come."""
    from copilot.coach.library import load_library

    table = config().macro.auto_deploy.units
    deployables = set(table) | {row.deployed for row in table.values()}
    assert {"SIEGETANK", "WIDOWMINE", "LIBERATOR"} <= deployables
    builds = load_library().for_race("terran")
    assert len(builds) >= 10
    defaults = set(config().races["terran"].default_builds.values())
    for build in builds:
        assert build.plan, f"{build.key}: no plan"
        assert build.plan[0].posture == "defend" and not build.plan[0].when, build.key
        assert {p.posture for p in build.plan} & {"harass", "attack"}, build.key
        for phase in build.plan:
            counted = {need.item for need in phase.when if need.kind == "unit"}
            assert not counted & deployables, f"{build.key}: {counted & deployables} in when"
    assert defaults <= {b.key for b in builds}  # every matchup's default and 2v2rax have one


def test_every_terran_build_says_when_to_scout() -> None:
    """Steven, 2026-11-26: "我觉得我们的Copilot也可以提醒一下去做侦查之类的" (deviation 186; the
    format: builds/protoss/README.md). Every Terran build has scouting steps (an SCV, the reaper,
    a scan or a unit), each naming where its timing comes from: the build's source or ours."""
    from copilot.coach.library import load_library

    for build in load_library().for_race("terran"):
        assert build.scout, f"{build.key}: no scouting"
        assert {s.who for s in build.scout} <= {"worker", "reaper", "scan", "unit"}, build.key
        assert all(s.source and s.look and s.when for s in build.scout), build.key
        assert build.scout[0].who in ("worker", "reaper"), build.key  # first an early look
