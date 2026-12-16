"""The coach's lost-building rule (Steven, 2026-12-15: "如果发现是一个关键建筑会影响我们出兵什么的,
那我们需要 Copilot 提醒我们去把它 rebuild 出来呀"; copilot/coach/rules_lost.py, deviation 304):
a key building lost, none of its kind left or being built, is said once, again every repeat_s
while still missing, at most max_repeats more times; never a town hall, supply, gas, static
defense or an add-on; every race. No SC2."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import building, coach_for, unit, worker, write_build
from fakes import coach_snap as snap
from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach import rules_lost
from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach
from copilot.coach.scout import DEFENSE
from copilot.races import get_race
from copilot.snapshot import OrderView, UnitView

LATE = {
    "terran": "  - { supply: 190, item: ENGINEERINGBAY, say: 工程站, label: Engineering Bay }\n",
    "protoss": "  - { supply: 190, item: FORGE, say: 锻炉, label: Forge }\n",
    "zerg": "  - { supply: 190, item: EVOLUTIONCHAMBER, say: 进化腔, label: Evolution Chamber }\n",
}
HOME = {
    "terran": [building(1, "COMMANDCENTER"), worker(90, "SCV"), building(5, "SUPPLYDEPOT")],
    "protoss": [building(1, "NEXUS"), worker(90, "PROBE"), building(5, "PYLON")],
    "zerg": [building(1, "HATCHERY"), worker(90, "DRONE"), unit(5, "OVERLORD")],
}
RAX_FACTS = GameFacts(creation={"BARRACKS": AbilityId.TERRANBUILD_BARRACKS.value})


def coach(
    tmp_path: Path,
    race: str = "terran",
    army: str = "",
    steps: str | None = None,
    facts: GameFacts | None = None,
    **changes: Any,
) -> Coach:
    text = (steps if steps is not None else LATE[race]) + army
    rule = {"building_lost": changes} if changes else None
    return coach_for(race, write_build(tmp_path, race, text), rule, facts)


def lost_lines(c: Coach, own: list[UnitView], start: float, end: float) -> list[tuple[float, str]]:
    out = []
    t = start
    while t <= end + 1e-9:
        said = c.step(snap(own, t), "auto", "auto")
        out += [(t, r.text) for r in said if r.rule == "building_lost"]
        t += 0.5
    return out


# ------------------------------------------------------------ the line, its repeats, its end


def test_the_last_barracks_lost_is_said_once_then_every_repeat_s_at_most_twice_more(
    tmp_path: Path,
) -> None:
    c = coach(tmp_path)
    home, rax = HOME["terran"], [building(2, "BARRACKS"), building(3, "BARRACKS")]
    assert lost_lines(c, home + rax, 1.0, 5.0) == []
    assert lost_lines(c, home + rax[:1], 5.5, 12.0) == []  # one barracks remains
    said = lost_lines(c, home, 12.5, 200.0)
    cfg = c.cfg.building_lost
    assert [t for t, _ in said] == [12.5, 12.5 + cfg.repeat_s, 12.5 + 2 * cfg.repeat_s]
    assert {text for _, text in said} == {"兵营没了，补一个"}  # production: no unit named
    assert cfg.max_repeats == 2 and cfg.repeat_s == 45.0  # Steven's brief: 45 s, 2 more


def test_the_line_has_the_hotkeys_and_the_screen_says_rebuild(tmp_path: Path) -> None:
    c = coach(tmp_path)
    home = HOME["terran"]
    lost_lines(c, [*home, building(2, "BARRACKS")], 1.0, 3.0)
    lines = [r for r in c.step(snap(home, 3.5), "auto", "auto") if r.rule == "building_lost"]
    assert [(r.text, r.keys) for r in lines] == [("兵营没了，补一个", c.hotkeys.get("BARRACKS"))]
    assert c.make_line == f"Rebuild: Barracks [{c.hotkeys['BARRACKS']}] (lost)"


def test_it_stops_once_one_is_being_built_or_a_worker_goes_to_build_one(tmp_path: Path) -> None:
    c = coach(tmp_path, facts=RAX_FACTS)
    home = HOME["terran"]
    lost_lines(c, [*home, building(2, "BARRACKS")], 1.0, 3.0)
    assert len(lost_lines(c, home, 3.5, 10.0)) == 1
    placed = [*home, building(4, "BARRACKS", progress=0.1)]
    assert lost_lines(c, placed, 10.5, 150.0) == []  # being built: the loss is over
    assert not c._lost_kinds
    c2 = coach(tmp_path, facts=RAX_FACTS)
    lost_lines(c2, [*home, building(2, "BARRACKS")], 1.0, 3.0)
    sent = unit(91, "SCV", orders=(OrderView(AbilityId.TERRANBUILD_BARRACKS.value),))
    assert lost_lines(c2, [*home, sent], 3.5, 150.0) == []  # an SCV on its way: not said


def test_lost_again_after_it_was_back_is_said_from_the_start(tmp_path: Path) -> None:
    c = coach(tmp_path)
    home = HOME["terran"]
    lost_lines(c, [*home, building(2, "BARRACKS")], 1.0, 3.0)
    assert len(lost_lines(c, home, 3.5, 10.0)) == 1
    lost_lines(c, [*home, building(4, "BARRACKS")], 10.5, 20.0)  # rebuilt
    assert [t for t, _ in lost_lines(c, home, 20.5, 25.0)] == [20.5]


def test_one_killed_while_it_was_being_built_was_never_had(tmp_path: Path) -> None:
    c = coach(tmp_path)
    home = HOME["terran"]
    lost_lines(c, [*home, building(2, "BARRACKS", progress=0.4)], 1.0, 3.0)
    assert lost_lines(c, home, 3.5, 60.0) == []


def test_switched_off_it_says_nothing(tmp_path: Path) -> None:
    c = coach(tmp_path, enabled=False)
    lost_lines(c, [*HOME["terran"], building(2, "BARRACKS")], 1.0, 3.0)
    assert lost_lines(c, HOME["terran"], 3.5, 60.0) == []


# ------------------------------------------------------------ what is key


@pytest.mark.parametrize(
    "lost",
    [
        "SUPPLYDEPOT",  # supply
        "REFINERY",  # gas
        "BUNKER",  # static defense
        "MISSILETURRET",
        "BARRACKSTECHLAB",  # an add-on
        "COMMANDCENTER",  # a town hall: expanding has its own rules
        "ORBITALCOMMAND",
    ],
)
def test_never_key_buildings_are_not_said(tmp_path: Path, lost: str) -> None:
    c = coach(tmp_path)
    keep = [building(1, "COMMANDCENTER"), worker(90, "SCV"), building(2, "BARRACKS")]
    if lost == "COMMANDCENTER":
        keep = keep[1:]
    lost_lines(c, [*keep, building(7, lost)], 1.0, 3.0)
    assert lost_lines(c, keep, 3.5, 60.0) == []


def test_a_building_nothing_needs_is_not_said_and_one_something_needs_is(tmp_path: Path) -> None:
    """An engineering bay with no upgrade step left and no turret made: not key. A forge with
    a cannon made (the cannon needs it): key."""
    c = coach(tmp_path, steps="  - { supply: 12, item: SUPPLYDEPOT, say: 补给站 }\n")
    home = HOME["terran"]
    lost_lines(c, [*home, building(2, "ENGINEERINGBAY")], 1.0, 3.0)
    assert lost_lines(c, home, 3.5, 60.0) == []
    p = coach(tmp_path, "protoss", steps="  - { supply: 12, item: PYLON, say: 水晶塔 }\n")
    toss = [*HOME["protoss"], building(3, "PHOTONCANNON")]
    lost_lines(p, [*toss, building(2, "FORGE")], 1.0, 3.0)
    assert [text for _, text in lost_lines(p, toss, 3.5, 5.0)] == ["锻炉没了，补一个"]


def test_a_tech_requirement_of_the_builds_steps_to_do_is_key(tmp_path: Path) -> None:
    """A factory with a starport still to build (Terran's factory is production anyway: an
    armory with +2 to research, the armory's only use here)."""
    steps = (
        "  - { supply: 12, item: SUPPLYDEPOT, say: 补给站 }\n"
        "  - { supply: 190, item: TERRANINFANTRYWEAPONSLEVEL2, say: 二攻 }\n"
    )
    c = coach(tmp_path, steps=steps)
    home = [*HOME["terran"], building(2, "ENGINEERINGBAY")]
    lost_lines(c, [*home, building(3, "ARMORY")], 1.0, 3.0)
    assert [text for _, text in lost_lines(c, home, 3.5, 5.0)] == ["军械库没了，补一个"]


# ------------------------------------------------------------ the unit it stops, every race


def test_protoss_a_lost_cybernetics_core_names_the_stalkers_of_the_army(tmp_path: Path) -> None:
    c = coach(tmp_path, "protoss", army="army:\n  STALKER: 1\n")
    home = [*HOME["protoss"], building(2, "GATEWAY")]
    lost_lines(c, [*home, building(3, "CYBERNETICSCORE")], 1.0, 3.0)
    said = lost_lines(c, home, 3.5, 5.0)
    assert [text for _, text in said] == ["控制核心没了，追猎者出不来，补一个"]
    assert c.make_line == "Rebuild: Cybernetics Core [B Y] (lost, Stalker needs it)"


def test_without_an_army_mix_the_units_we_have_are_named(tmp_path: Path) -> None:
    c = coach(tmp_path, "protoss")
    home = [*HOME["protoss"], building(2, "GATEWAY"), unit(20, "STALKER"), unit(21, "ZEALOT")]
    lost_lines(c, [*home, building(3, "CYBERNETICSCORE")], 1.0, 3.0)
    assert [text for _, text in lost_lines(c, home, 3.5, 5.0)] == [
        "控制核心没了，追猎者出不来，补一个"
    ]


def test_blink_is_not_stopped_by_a_lost_core_while_the_twilight_council_stands(
    tmp_path: Path,
) -> None:
    c = coach(tmp_path, "protoss")
    present = {"GATEWAY", "TWILIGHTCOUNCIL", "NEXUS", "PYLON"}
    assert not rules_lost.stops(c, "BLINKTECH", "CYBERNETICSCORE", present.__contains__)
    assert rules_lost.stops(c, "STALKER", "CYBERNETICSCORE", present.__contains__)
    assert rules_lost.stops(c, "BLINKTECH", "TWILIGHTCOUNCIL", {"GATEWAY"}.__contains__)


def test_zerg_a_lost_spawning_pool_names_the_zerglings(tmp_path: Path) -> None:
    c = coach(tmp_path, "zerg", army="army:\n  ZERGLING: 1\n")
    home = HOME["zerg"]
    lost_lines(c, [*home, building(3, "SPAWNINGPOOL")], 1.0, 3.0)
    assert [text for _, text in lost_lines(c, home, 3.5, 5.0)] == ["血池没了，跳虫出不来，补一个"]


def test_zerg_queens_we_have_make_the_pool_key_without_a_build(tmp_path: Path) -> None:
    c = coach(tmp_path, "zerg", steps="  - { supply: 12, item: OVERLORD, say: 领主 }\n")
    home = [*HOME["zerg"], unit(30, "QUEEN")]
    lost_lines(c, [*home, building(3, "SPAWNINGPOOL")], 1.0, 3.0)
    assert [text for _, text in lost_lines(c, home, 3.5, 5.0)] == ["血池没了，女王出不来，补一个"]


# ------------------------------------------------------------ its forms are the same kind


@pytest.mark.parametrize(
    ("race", "before", "after"),
    [
        ("terran", "BARRACKS", "BARRACKSFLYING"),  # lifted
        ("protoss", "GATEWAY", "WARPGATE"),  # the research done
        ("zerg", "SPIRE", "GREATERSPIRE"),  # morphed
    ],
)
def test_a_building_in_another_form_is_not_lost(
    tmp_path: Path, race: str, before: str, after: str
) -> None:
    c = coach(tmp_path, race)
    home = HOME[race]
    lost_lines(c, [*home, building(2, before)], 1.0, 3.0)
    assert lost_lines(c, [*home, building(2, after)], 3.5, 60.0) == []
    assert c._had_kinds >= {rules_lost.kind(c, before)} and not c._lost_kinds


def test_a_lifted_barracks_counts_whatever_its_structure_flag_says(tmp_path: Path) -> None:
    c = coach(tmp_path)
    home = HOME["terran"]
    lost_lines(c, [*home, building(2, "BARRACKS")], 1.0, 3.0)
    assert lost_lines(c, [*home, unit(2, "BARRACKSFLYING", is_flying=True)], 3.5, 60.0) == []


# ------------------------------------------------------------ quiet for the build's own line


def test_quiet_while_the_builds_near_step_is_that_building_or_needs_it(tmp_path: Path) -> None:
    """The build's next step a second barracks (build_next says it); then blink (needs the
    twilight council: build_prereq says "先造暮光议会")."""
    steps = "  - { supply: 12, item: BARRACKS, say: 兵营 }\n" * 2
    c = coach(tmp_path, steps=steps)
    home = HOME["terran"]
    lost_lines(c, [*home, building(2, "BARRACKS")], 1.0, 3.0)
    assert lost_lines(c, home, 3.5, 60.0) == []
    p = coach(tmp_path, "protoss", steps="  - { supply: 12, item: BLINKTECH, say: 闪烁 }\n")
    toss = [*HOME["protoss"], building(2, "GATEWAY"), building(3, "CYBERNETICSCORE")]
    lost_lines(p, [*toss, building(4, "TWILIGHTCOUNCIL")], 1.0, 3.0)
    said = [r for r in p.step(snap(toss, 3.5), "auto", "auto")]
    assert "building_lost" not in [r.rule for r in said]
    assert "build_prereq" in [r.rule for r in said]


# ------------------------------------------------------------ names and ids (rule 3)


def test_the_addon_names_are_burnysc2s() -> None:
    assert set(UnitTypeId.__members__) >= rules_lost.ADDONS


@pytest.mark.parametrize("race", ["terran", "protoss", "zerg"])
def test_every_building_that_can_be_key_has_words_in_both_languages(race: str) -> None:
    """What the worker builds, but the kinds never key: each one the line may name."""
    profile = get_race(race)
    built = {u.name for u in TRAIN_INFO[UnitTypeId[profile.worker]]}
    never = (
        profile.townhalls
        | profile.gas_buildings
        | profile.supply_providers
        | DEFENSE
        | rules_lost.ADDONS
    )
    for language in ("zh", "en"):
        words = load_messages(race=race, language=language)
        missing = sorted(b for b in built - never if not words.known_name(b))
        assert not missing, (race, language, missing)
