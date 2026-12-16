"""auto_chrono's key path (deviation 340; Steven, 2026-12-15: "对开关分清楚是提醒还是自动帮忙加速，
这种关键路径上的东西都可以用来加速"): copilot/coach/key_path.py (what the build and its plan wait
for), the `chrono: true` build steps, and copilot/races/protoss_chrono.py's order, remind line
and screen label. tests/test_race_protoss.py has the rest of auto_chrono.
"""  # noqa: RUF002 (his words, with their full-width commas)

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fakes import Game, config, snapshot, unit, write_yaml
from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import load_build
from copilot.coach.key_path import BOOSTABLE, key_items, made_by, order_items
from copilot.coach.library import load_library
from copilot.coach.messages import load_messages
from copilot.coach.plan import parse_plan
from copilot.lease.models import Lease, OrderSnapshot
from copilot.races import get_race
from copilot.races.protoss_chrono import CHRONO, AutoChrono
from copilot.snapshot import OrderView, UnitView

PROTOSS = get_race("protoss")
SETTINGS = config({"game": {"race": "protoss"}}).races["protoss"]
MSG = load_messages(race="protoss")
TRAIN_CARRIER = AbilityId.STARGATETRAIN_CARRIER.value
TRAIN_PROBE = AbilityId.NEXUSTRAIN_PROBE.value
RESEARCH_WARPGATE = AbilityId.RESEARCH_WARPGATE.value
RESEARCH_AIR1 = AbilityId.CYBERNETICSCORERESEARCH_PROTOSSAIRWEAPONSLEVEL1.value
RESEARCH_GROUND1 = AbilityId.FORGERESEARCH_PROTOSSGROUNDWEAPONSLEVEL1.value
RESEARCH_BLINK = AbilityId.RESEARCH_BLINK.value
# masscarrier's attack: eight carriers and +1 air weapons
ATTACK = parse_plan(
    [
        {"posture": "defend", "say": "守", "squads": [{"name": "main", "target": "our_main"}]},
        {
            "posture": "attack",
            "when": {"CARRIER": 8, "PROTOSSAIRWEAPONSLEVEL1": "done"},
            "say": "打",
            "squads": [{"name": "main", "target": "enemy_third"}],
        },
    ],
    "test",
)


def building(tag: int, type_name: str, *orders: int, **kw: Any) -> UnitView:
    return unit(tag, type_name, is_structure=True, orders=[OrderView(a) for a in orders], **kw)


def nexus(tag: int = 100, energy: float = 50.0) -> UnitView:
    return building(tag, "NEXUS", TRAIN_PROBE, energy=energy, pos=(30.0, 30.0))


def carriers(n: int, first: int = 500) -> list[UnitView]:
    return [unit(first + i, "CARRIER", is_flying=True) for i in range(n)]


def chrono(key: dict[str, str] | None = None, **changes: Any) -> AutoChrono:
    """auto_chrono with a key path of its own (the pipeline's Services.key_path in a game)."""
    c = AutoChrono(SETTINGS.auto_chrono.model_copy(update=changes), PROTOSS)
    if key is not None:
        c.key_path = lambda _snap: key
    return c


def build_file(tmp_path: Path, steps: list[dict[str, Any]], race: str = "protoss") -> Path:
    return write_yaml(
        tmp_path,
        {"name": "t", "race": race, "steps": steps},
        name="t.yaml",
    )


# ---------------------------------------------------------------- the build's and plan's items


def test_order_items_and_makers_are_burnysc2s() -> None:
    """Rule 3: the train and research abilities an order shows, from the installed burnysc2."""
    items = order_items()
    assert items[TRAIN_CARRIER] == "CARRIER"
    assert items[RESEARCH_WARPGATE] == "WARPGATERESEARCH"
    assert items[RESEARCH_AIR1] == "PROTOSSAIRWEAPONSLEVEL1"
    assert items[AbilityId.WARPGATETRAIN_STALKER.value] == "STALKER"  # a warp-in's
    assert made_by("CARRIER") == {"STARGATE"}
    assert made_by("BLINKTECH") == {"TWILIGHTCOUNCIL"}
    assert made_by("PYLON") == {"PROBE"} and not made_by("PYLON") & BOOSTABLE


def test_the_plans_next_phase_waits_for_its_units_and_upgrades() -> None:
    """masscarrier: the attack waits for eight carriers and +1; once both hold, neither is the
    plan's. Only the next phase counts: the first one's needs (none here) are met."""
    _defend, attack = ATTACK
    five = snapshot(carriers(5))
    assert key_items(None, attack, five) == {"CARRIER": "plan", "PROTOSSAIRWEAPONSLEVEL1": "plan"}
    assert key_items(None, attack, snapshot(carriers(8))) == {"PROTOSSAIRWEAPONSLEVEL1": "plan"}
    done = snapshot(carriers(8), upgrades=["PROTOSSAIRWEAPONSLEVEL1"])
    assert key_items(None, attack, done) == {}
    assert key_items(None, None, five) == {}  # the plan's last phase: nothing next
    unfinished = [replace(c, build_progress=0.5) for c in carriers(8)]
    assert key_items(None, attack, snapshot(unfinished))["CARRIER"] == "plan"


def test_build_steps_on_the_key_path_until_finished(tmp_path: Path) -> None:
    """A step's item is on the key path until as many are finished as the step counts (a
    carrier being made counts as the step done for the tracker, not here); upgrades until
    researched; a marked step (chrono: true) says so and comes first."""
    path = build_file(
        tmp_path,
        [
            {"supply": 14, "item": "PYLON", "say": "水晶塔"},
            {"supply": 23, "item": "WARPGATERESEARCH", "say": "折跃门科技"},
            {"supply": 54, "item": "CARRIER", "say": "航母", "chrono": True},
            {"supply": 66, "item": "CARRIER", "say": "第二个航母"},
            {"supply": 80, "item": "WARPPRISM", "say": "棱镜"},
        ],
    )
    build = load_build(path)
    assert [s.chrono for s in build.steps] == [False, False, True, False, False]
    items = key_items(build, None, snapshot([]))
    assert items == {
        "CARRIER": "chrono",
        "PYLON": "build",  # no building makes it: auto_chrono never matches it to an order
        "WARPGATERESEARCH": "build",
        "WARPPRISM": "build",
    }
    one = key_items(build, None, snapshot(carriers(1), upgrades=["WARPGATERESEARCH"]))
    assert one["CARRIER"] == "build" and "WARPGATERESEARCH" not in one  # the second, unmarked
    assert "CARRIER" not in key_items(build, None, snapshot(carriers(2)))
    phasing = unit(600, "WARPPRISMPHASING")  # another form of the unit counts
    assert "WARPPRISM" not in key_items(build, None, snapshot([phasing]))
    plan = key_items(build, ATTACK[1], snapshot(carriers(2)))
    assert plan["CARRIER"] == "plan"  # the plan's first: eight


def test_chrono_true_is_checked_where_the_build_loads(tmp_path: Path) -> None:
    good = {"supply": 23, "item": "BLINKTECH", "say": "闪烁", "chrono": True}
    assert load_build(build_file(tmp_path, [good])).steps[0].chrono
    bad = [
        ({**good, "chrono": 1}, "protoss", "true or false"),
        ({**good, "chrono": "yes"}, "protoss", "true or false"),
        ({**good, "item": "PYLON"}, "protoss", "needs a unit or an upgrade"),
        ({**good, "item": "NEXUS"}, "protoss", "needs a unit or an upgrade"),
        ({**good, "item": "STIMPACK"}, "terran", "Protoss builds"),
    ]
    for step, race, words in bad:
        with pytest.raises(ValueError, match=words):
            load_build(build_file(tmp_path, [step], race))


def test_every_marked_step_in_the_shipped_builds() -> None:
    """The researched builds mark what their source chrono boosts (the source's "(Chrono
    Boost)" lines): masscarrier's adept, void ray, four carriers and +2 air; a build without a
    source marks nothing."""
    builds = {b.key: b for b in load_library().for_race("protoss")}
    marked = {key: [s.item for s in b.steps if s.chrono] for key, b in builds.items()}
    assert marked["masscarrier"] == [
        "ADEPT",
        "VOIDRAY",
        "CARRIER",
        "CARRIER",
        "CARRIER",
        "CARRIER",
        "PROTOSSAIRWEAPONSLEVEL2",
    ]
    assert marked["sentryblink"] == ["BLINKTECH"]
    for example in ("stargate", "robo", "blink", "onebase", "3gatestalker"):
        assert marked[example] == []
    for b in builds.values():
        for s in b.steps:
            assert not s.chrono or made_by(s.item) & BOOSTABLE


# ---------------------------------------------------------------- auto_chrono's order


def test_the_key_path_beats_the_fixed_order() -> None:
    """A forge researching ground weapons is first in `targets`' order, a stargate making a
    carrier the build waits for is on the key path: the stargate first. Off: the forge."""
    forge = building(300, "FORGE", RESEARCH_GROUND1)
    stargate = building(301, "STARGATE", TRAIN_CARRIER)
    own = [nexus(), forge, stargate]
    keyed = chrono({"CARRIER": "build"})
    assert [u.tag for u in keyed.targets(snapshot(own))] == [301, 300, 100]
    keyed.find_triggers(snapshot(own, loop=200))
    assert keyed._plan == {100: 301}
    off = chrono({"CARRIER": "build"}, key_path=False)
    assert [u.tag for u in off.targets(snapshot(own))] == [300, 301, 100]  # targets' order
    assert [u.tag for u in chrono().targets(snapshot(own))] == [300, 301, 100]  # nothing wired


def test_plan_and_marked_steps_before_other_steps_then_the_latest_to_finish() -> None:
    """Tiers: the plan's and the marked steps' items, then the build's other steps; within a
    tier the item that finishes latest (progress read in bot_query, times from the game data)."""
    core = building(300, "CYBERNETICSCORE", RESEARCH_AIR1)
    gate_a = building(301, "STARGATE", TRAIN_CARRIER)
    gate_b = building(302, "STARGATE", TRAIN_CARRIER)
    twilight = building(303, "TWILIGHTCOUNCIL", RESEARCH_BLINK)
    own = [nexus(), core, gate_a, gate_b, twilight]
    key = {"PROTOSSAIRWEAPONSLEVEL1": "plan", "CARRIER": "plan", "BLINKTECH": "build"}
    c = chrono(key)
    times = {"PROTOSSAIRWEAPONSLEVEL1": 129.0, "CARRIER": 64.0, "BLINKTECH": 121.0}
    c.build_time = times.get
    c.progress = {300: 0.8, 301: 0.1, 302: 0.5, 303: 0.0}  # +1 done in 26 s, carriers 58 and 32
    order = [u.tag for u in c.targets(snapshot(own))]
    assert order == [301, 302, 300, 303, 100]  # blink takes longest, but only the build waits
    c.progress[300] = 0.2  # +1 done in 103 s: the plan's latest
    assert [u.tag for u in c.targets(snapshot(own))][:3] == [300, 301, 302]
    marked = chrono({"BLINKTECH": "chrono", "CARRIER": "build"})
    assert [u.tag for u in marked.targets(snapshot([twilight, gate_a]))] == [303, 301]


def test_nothing_off_the_path_while_a_key_building_waits() -> None:
    """One nexus with energy: the key-path building, never the forge first. Two: the key
    building, then the next (the forge), one each; a third nexus finds nothing more."""
    forge = building(300, "FORGE", RESEARCH_GROUND1)
    stargate = building(301, "STARGATE", TRAIN_CARRIER)
    c = chrono({"CARRIER": "build"})
    rich, poor = nexus(100, energy=120.0), nexus(101, energy=60.0)
    c.find_triggers(snapshot([rich, poor, forge, stargate], loop=200))
    assert c._plan == {100: 301, 101: 300}
    alone = chrono({"CARRIER": "build"})
    alone.find_triggers(snapshot([poor, forge, stargate], loop=200))
    assert alone._plan == {101: 301}


def test_auto_casts_and_labels_the_target_with_what_for() -> None:
    stargate = building(301, "STARGATE", TRAIN_CARRIER)
    c = chrono({"CARRIER": "plan"})
    own = [nexus(), stargate]
    c.find_triggers(snapshot(own, loop=200))
    lease = Lease(100, "auto_chrono", 15, 100, 11, OrderSnapshot(None), "keep")
    command = c.step(own[0], lease, snapshot(own, loop=200))
    assert command is not None and command.ability_id == CHRONO and command.target_tag == 301
    assert c.labels(snapshot(own, loop=201)) == [(301, "AI-chrono: Carrier")]
    boosted = replace(stargate, buffs=frozenset({"CHRONOBOOSTENERGYCOST"}))
    assert c.labels(snapshot([own[0], boosted], loop=900)) == [(301, "AI-chrono: Carrier")]
    assert c.labels(snapshot(own, loop=900)) == []  # the boost is over
    report = c.report()
    assert report["cast"] == 1 and report["key_path"] == {"plan": 1}
    assert report["targets"] == {"STARGATE": 1}
    assert report["line"] == "auto_chrono: 1 casts, 1 on the key path (plan 1); 0 remind lines"


# ---------------------------------------------------------------- remind and off


def test_remind_names_the_building_and_what_for() -> None:
    core = building(300, "CYBERNETICSCORE", RESEARCH_AIR1)
    c = chrono({"PROTOSSAIRWEAPONSLEVEL1": "plan"}, mode="remind")
    assert c.remind(snapshot([nexus(), core], loop=100)) == "chrono_target"
    assert c.words == "星空加速控制核心：空中攻击一级"
    assert c.screen == "Chrono: Cybernetics Core (Air Weapons 1)"
    assert c.remind(snapshot([nexus(), core], loop=120)) is None  # remind_cooldown_s
    stargate = building(301, "STARGATE", TRAIN_CARRIER)
    later = chrono({"CARRIER": "build"})
    later.remind(snapshot([nexus(), stargate], loop=100))
    assert later.words == "星空加速星门：航母" and later.report()["lines"] == 1
    english = chrono({"CARRIER": "build"})
    english.messages = load_messages(race="protoss", language="en")
    english.remind(snapshot([nexus(), stargate], loop=100))
    assert english.words == "Chrono Boost the Stargate: Carrier"
    gate = building(302, "WARPGATE")  # cooling down: makes nothing an order shows
    cooling = chrono()
    cooling.warps.observe(100, [302], [(50, "ZEALOT")])
    cooling.remind(snapshot([nexus(), gate], loop=100))  # the nexus first (its probe)
    assert cooling.words == "星空加速星灵枢纽：探机"
    assert MSG.reminder("chrono_building").format(building="折跃门") == "星空加速折跃门"


def test_remind_in_a_game_says_the_line_and_off_says_nothing() -> None:
    game = Game(config({"game": {"race": "protoss"}, "coach": {"build": "masscarrier"}}))
    game.add(nexus())
    game.add(building(301, "STARGATE", TRAIN_CARRIER))
    game.chat = ["!chrono remind"]
    game.tick()
    for _ in range(3):
        _, sent = game.tick()
        assert not [c for _, c in sent if c.ability_id == CHRONO]
    assert ("星空加速星门：航母", False) in game.speaker.lines  # masscarrier's carrier step
    heard = len(game.speaker.lines)
    game.chat = ["!chrono off"]
    for _ in range(3):
        _, sent = game.tick()
        assert not [c for _, c in sent if c.ability_id == CHRONO]
    assert [line for line, _ in game.speaker.lines[heard:]] == ["星空加速：关"]


def test_the_pipeline_gives_the_build_and_its_plan() -> None:
    """Services.key_path: the coach's build (masscarrier) and its plan's next phase."""
    game = Game(config({"game": {"race": "protoss"}, "coach": {"build": "masscarrier"}}))
    chrono_now = game.copilot.behaviors["auto_chrono"]
    assert isinstance(chrono_now, AutoChrono) and chrono_now.key_path is not None
    items = chrono_now.key_items(snapshot([], loop=5))
    assert items["CARRIER"] == "chrono" and items["WARPGATERESEARCH"] == "build"
    assert items["PROTOSSAIRWEAPONSLEVEL2"] == "chrono"
    plan = game.copilot.coach.plan
    assert plan is not None
    plan.at = 1  # the third is up: the attack (eight carriers, +1 air) is next
    items = chrono_now.key_items(snapshot([], loop=6))
    assert items["CARRIER"] == "plan" and items["PROTOSSAIRWEAPONSLEVEL1"] == "plan"


def test_the_switch_reads_plainly() -> None:
    """!status and the start window name it without "auto", so its mode reads plainly:
    "星空加速提醒", "Chrono boost remind"."""
    assert MSG.name("auto_chrono") == "星空加速"
    assert load_messages(race="protoss", language="en").name("auto_chrono") == "Chrono boost"
    assert MSG.mode_changed("auto_chrono", "remind") == "星空加速：提醒"
