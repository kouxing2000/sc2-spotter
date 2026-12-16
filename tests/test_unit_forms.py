"""A unit's other forms (copilot/unit_forms.py; the main session, 2026-11-26: scouting knew no
observer once auto_deploy put it in surveillance mode): the tool, the deploy table agreeing with
it, and its users (scouting's lookers, support_safety's hidden enemies, the plan's counts, the
armies' values, power for a Protoss building). No SC2."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import (
    FORGE,
    FORGE_FACTS,
    GROUND,
    TOSS,
    afford_lines,
    building,
    coach_for,
    coach_snap,
    config,
    marine_enemy,
    money,
    safety,
    scout,
    snapshot,
    unit,
    write_build,
)
from fakes import afford_said as said
from fakes import scout_snap as snap
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.plan import Need, need_met
from copilot.micro.strength import Strength
from copilot.unit_forms import _aliases, base_form, expand, forms

DEPLOYED = {
    "SIEGETANKSIEGED": "SIEGETANK",
    "WIDOWMINEBURROWED": "WIDOWMINE",
    "LIBERATORAG": "LIBERATOR",
    "LURKERMPBURROWED": "LURKERMP",
    "SPINECRAWLERUPROOTED": "SPINECRAWLER",
    "SPORECRAWLERUPROOTED": "SPORECRAWLER",
    "OBSERVERSIEGEMODE": "OBSERVER",
    "OVERSEERSIEGEMODE": "OVERSEER",
    "WARPPRISMPHASING": "WARPPRISM",
    "SUPPLYDEPOTLOWERED": "SUPPLYDEPOT",
    "BARRACKSFLYING": "BARRACKS",
}


def test_each_form_maps_back_to_its_unit() -> None:
    """Every form that does not is named."""
    wrong = [
        form
        for form, base in sorted(DEPLOYED.items())
        if not (base_form(form) == base and base_form(base) == base)
        or not (form in forms(base) and forms(form)[0] == base)
    ]
    assert wrong == []


def test_every_name_is_burnysc2s_and_tech_alias_is_not_used() -> None:
    names = set(_aliases()) | set(_aliases().values())
    assert names <= set(UnitTypeId.__members__)
    # an orbital, a lair, a warp gate stay what they are (tech_alias would merge them)
    for name in ("ORBITALCOMMAND", "LAIR", "WARPGATE", "HIVE"):
        assert base_form(name) == name
    assert base_form("MARINE") == "MARINE" and forms("MARINE") == ("MARINE",)


def test_expand_a_base_name_has_every_form_a_form_only_itself() -> None:
    got = expand(["OBSERVER", "WIDOWMINEBURROWED", "GHOST"])
    assert {"OBSERVER", "OBSERVERSIEGEMODE", "GHOST", "GHOSTNOVA", "WIDOWMINEBURROWED"} == got
    assert "WIDOWMINE" not in got  # a walking mine is not hidden


def test_every_auto_deploy_row_is_two_forms_of_one_unit() -> None:
    """The table's key moves, its `deployed` does not: for a tank the base is the mobile one, for
    a crawler the rooted one (the game's alias: SPINECRAWLERUPROOTED is the form). Either way
    both are forms of one unit."""
    rows = config().macro.auto_deploy.units
    assert rows
    for mobile, row in rows.items():
        assert mobile != row.deployed and base_form(row.deployed) == base_form(mobile), mobile
    assert base_form("SPINECRAWLERUPROOTED") == "SPINECRAWLER"  # the rooted one is the unit


# ------------------------------------------------------------ the users


@pytest.mark.parametrize(
    ("race", "looker", "energy", "words"),
    [
        ("protoss", "OBSERVERSIEGEMODE", 0.0, "用观察者"),
        ("zerg", "OVERSEERSIEGEMODE", 50.0, "用变形虫"),
    ],
)
def test_a_deployed_looker_is_still_one(race: str, looker: str, energy: float, words: str) -> None:
    s = scout(race, raw=[])
    eye = unit(1, looker, (20.0, 20.0), energy=energy)
    assert s.step(snap(150.0, own=[eye])) == ("stale", f"很久没看对面了，{words}去看一眼")


def test_an_enemy_observer_in_surveillance_mode_is_hidden() -> None:
    """support_safety's detector job: a fight, and a hidden enemy near (hidden_types: OBSERVER)."""
    s = safety()
    ours = unit(30, "OBSERVER", pos=(46.0, 50.0), is_flying=True)
    for kind in ("OBSERVER", "OBSERVERSIEGEMODE"):
        enemies = [marine_enemy(900, (50.0, 50.0)), unit(901, kind, pos=(48.0, 52.0))]
        assert s.has_job(ours, snapshot([*GROUND, ours], enemies)), kind
    walking = [marine_enemy(900, (50.0, 50.0)), unit(902, "WIDOWMINE", pos=(48.0, 52.0))]
    assert not s.has_job(ours, snapshot([*GROUND, ours], walking))


def test_the_plans_counts_take_sieged_tanks() -> None:
    tanks = [unit(1, "SIEGETANKSIEGED"), unit(2, "SIEGETANK")]
    assert need_met(Need("unit", 2.0, "SIEGETANK"), snapshot(tanks))


def test_a_sieged_tank_is_worth_a_tank() -> None:
    s = Strength()
    s.value_of = {"SIEGETANK": 275.0}.get
    sieged = unit(1, "SIEGETANKSIEGED", health_max=175.0, ground_range=13.0)
    assert s.of(sieged) == 275.0


def test_an_overcharged_pylon_still_powers_a_forge(tmp_path: Path) -> None:
    coach = coach_for("protoss", write_build(tmp_path, "protoss", FORGE), facts=FORGE_FACTS)
    said(coach, money(coach_snap(TOSS, 1.0), 50))
    overcharged = [*TOSS, building(2, "PYLONOVERCHARGED")]
    assert afford_lines(coach, overcharged, 2.0, 300) == ["build_afford"]
