"""Build steps (Steven, 2026-11-23, before going to sleep): a missed step is said twice at most,
several of one building are said with how many, a step whose building is missing says to build
that first, and every build in builds/ is checked step by step. No SC2: snapshots by hand."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest
from fakes import unit
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

from copilot.coach.build_tracker import BuildOrder, load_build
from copilot.coach.facts import GameFacts
from copilot.coach.library import load_library
from copilot.coach.messages import load_messages
from copilot.coach.requirements import first_missing, needs, static_needs
from copilot.coach.rules import Coach, Reminder
from copilot.config import load_config, with_overrides
from copilot.races import get_race
from copilot.snapshot import Snapshot, UnitView

CFG = load_config()
BUILD_LINES = ("build_next", "build_behind", "build_prereq")


def prereq(race: str, building: str, item: str) -> str:
    """build_prereq's words: build `building` first, `item` needs it (the message files)."""
    words = load_messages(race=race)
    return words.reminder("build_prereq").format(building=words.unit_name(building), item=item)


def snap(
    own: Iterable[UnitView],
    t: float,
    supply: float = 12,
    upgrades: Iterable[str] = (),
) -> Snapshot:
    return Snapshot(
        loop=round(t * 22.4),
        step=round(t * 11.2),
        time=t,
        own={u.tag: u for u in own},
        supply_used=supply,
        supply_cap=200,
        upgrades=frozenset(upgrades),
    )


def building(tag: int, name: str, progress: float = 1.0) -> UnitView:
    return unit(tag, name, is_structure=True, build_progress=progress)


def write_build(tmp_path: Path, race: str, steps: str) -> BuildOrder:
    path = tmp_path / "test_build.yaml"
    path.write_text(f"name: test\nrace: {race}\nsteps:\n{steps}", encoding="utf-8")
    return load_build(path)


def coach_for(
    race: str,
    build: BuildOrder,
    changes: dict[str, Any] | None = None,
    facts: GameFacts | None = None,
    cls: type[Coach] = Coach,
) -> Coach:
    """`cls`: the race's own coach (ProtossCoach) where a test needs it; the shared one else."""
    cfg = with_overrides(CFG, {"game": {"race": race}, **({"coach": changes} if changes else {})})
    played = cfg.for_race()
    messages = load_messages(race=race)
    return cls(played.coach, messages, get_race(race), played.race, facts or GameFacts(), build)


def lines(coach: Coach, s: Snapshot) -> list[Reminder]:
    return [r for r in coach.step(s, "auto", "auto") if r.rule in BUILD_LINES]


def run_for(
    coach: Coach, own: list[UnitView], seconds: float, start: float = 0.0, **kw: Any
) -> list[Reminder]:
    out = []
    t = start
    while t < start + seconds:
        out += lines(coach, snap(own, t, **kw))
        t += 0.5
    return out


# ---------------------------------------------------------------- requirements (rule 3)


def test_requirements_come_from_burnysc2s_tables() -> None:
    assert static_needs("BLINKTECH").makers == ("TWILIGHTCOUNCIL",)
    assert static_needs("CHARGE").makers == ("TWILIGHTCOUNCIL",)
    assert static_needs("STIMPACK").makers == ("BARRACKSTECHLAB",)
    assert static_needs("PROTOSSGROUNDWEAPONSLEVEL1").makers == ("FORGE",)
    assert static_needs("PROTOSSGROUNDWEAPONSLEVEL2").building == "TWILIGHTCOUNCIL"
    assert static_needs("TERRANINFANTRYWEAPONSLEVEL2").building == "ARMORY"
    assert static_needs("ZERGMISSILEWEAPONSLEVEL2").building == "LAIR"
    assert static_needs("ZERGLINGMOVEMENTSPEED").makers == ("SPAWNINGPOOL",)
    stalker = static_needs("STALKER")
    assert stalker.makers == ("GATEWAY", "WARPGATE") and stalker.building == "CYBERNETICSCORE"
    assert static_needs("MARAUDER").addon == "BARRACKSTECHLAB"
    council = type(stalker)(building="CYBERNETICSCORE", by=("PROBE",))
    assert static_needs("TWILIGHTCOUNCIL") == council
    # who makes it when that is a worker or larva: never missing, but one must be there
    assert static_needs("BARRACKS").by == ("SCV",) and static_needs("HATCHERY").by == ("DRONE",)
    assert static_needs("ZERGLING").by == ("LARVA",) and not static_needs("STALKER").by
    assert static_needs("BARRACKSTECHLAB").makers == ("BARRACKS",)
    assert (
        static_needs("ZERGLING").building == "SPAWNINGPOOL" and not static_needs("ZERGLING").makers
    )
    for item in ("STIMPACK", "BLINKTECH", "ZERGLINGMOVEMENTSPEED"):  # every name is burnysc2's
        assert item in UpgradeId.__members__
        assert set(static_needs(item).names()) <= set(UnitTypeId.__members__)


def test_the_games_data_wins_for_units() -> None:
    """burnysc2's table says a cyclone needs a tech lab; SC2 5.0.17's own data is read at the
    start (UnitTypeData.require_attached / tech_requirement)."""
    assert static_needs("CYCLONE").addon == "FACTORYTECHLAB"
    facts = GameFacts(attached={"CYCLONE": False}, requires={"CYCLONE": None})
    assert needs("CYCLONE", facts).addon is None
    facts = GameFacts(requires={"STALKER": "CYBERNETICSCORE"}, attached={"STALKER": False})
    assert needs("STALKER", facts).building == "CYBERNETICSCORE"


def test_the_deepest_missing_building_comes_first() -> None:
    def present(have: set[str]):
        return lambda name: name in have

    assert first_missing("BLINKTECH", present({"NEXUS", "GATEWAY"})) == "CYBERNETICSCORE"
    assert first_missing("BLINKTECH", present({"CYBERNETICSCORE"})) == "TWILIGHTCOUNCIL"
    assert first_missing("BLINKTECH", present({"TWILIGHTCOUNCIL"})) is None
    assert first_missing("STIMPACK", present({"BARRACKS"})) == "BARRACKSTECHLAB"
    assert first_missing("STIMPACK", present({"SUPPLYDEPOT"})) == "BARRACKS"
    assert first_missing("STIMPACK", present(set())) == "SUPPLYDEPOT"  # a barracks needs one
    plus2 = "PROTOSSGROUNDWEAPONSLEVEL2"
    assert first_missing(plus2, present({"FORGE", "CYBERNETICSCORE"})) == "TWILIGHTCOUNCIL"
    assert first_missing(plus2, present({"FORGE"})) == "PYLON"  # twilight < core < gate < pylon


# ---------------------------------------------------------------- a missed step: two lines


def test_a_missed_step_is_said_twice_and_then_only_shown(tmp_path: Path) -> None:
    build = write_build(tmp_path, "terran", "  - { supply: 12, item: BARRACKS, say: 兵营 }\n")
    coach = coach_for("terran", build)
    said = run_for(coach, [building(100, "COMMANDCENTER"), building(101, "SUPPLYDEPOT")], 180)
    assert [r.rule for r in said] == ["build_next", "build_behind"]
    terran = load_messages(race="terran")
    expected = [terran.build_line("build_next", "兵营"), terran.build_line("build_behind", "兵营")]
    assert [r.text for r in said] == expected
    assert coach.next_line is not None and coach.next_line.endswith("BEHIND")
    more = coach_for("terran", build, {"build_behind": {"max_repeats": 2}})
    said = run_for(more, [building(100, "COMMANDCENTER"), building(101, "SUPPLYDEPOT")], 180)
    assert [r.rule for r in said] == ["build_next", "build_behind", "build_behind"]


# ---------------------------------------------------------------- several of one building


def test_two_of_one_building_at_one_supply_are_said_as_two(tmp_path: Path) -> None:
    build = write_build(
        tmp_path,
        "protoss",
        "  - { supply: 12, item: GATEWAY, say: 传送门, label: Gateway }\n"
        "  - { supply: 12, item: GATEWAY, say: 第二个传送门, label: Gateway }\n"
        "  - { supply: 13, item: CYBERNETICSCORE, say: 控制核心 }\n",
    )
    coach = coach_for("protoss", build)
    own = [building(100, "NEXUS"), building(101, "PYLON")]
    said = run_for(coach, own, 2)
    protoss = load_messages(race="protoss")
    two = protoss.many(2, protoss.unit_name("GATEWAY"))
    assert [r.text for r in said] == [protoss.build_line("build_next", two)]
    assert coach.next_line is not None and coach.next_line.startswith("Next: Gateway x2")
    own.append(building(102, "GATEWAY"))
    assert run_for(coach, own, 2, start=2) == []  # the second was said with the first
    assert coach.next_line == "Next: Gateway [B G] @12"
    own.append(building(103, "GATEWAY", progress=0.2))  # on the way counts
    said = run_for(coach, own, 2, start=4, supply=13)
    core = protoss.unit_name("CYBERNETICSCORE")
    assert [r.text for r in said] == [protoss.build_line("build_next", core)]


def test_the_builds_own_words_win_when_they_say_how_many(tmp_path: Path) -> None:
    build = write_build(
        tmp_path,
        "zerg",
        "".join(
            f"  - {{ supply: 12, item: ROACH, say: {s} }}\n" for s in ["四只蟑螂", *["蟑螂"] * 3]
        ),
    )
    coach = coach_for("zerg", build)
    own = [building(100, "HATCHERY"), building(101, "SPAWNINGPOOL"), building(102, "ROACHWARREN")]
    zerg = load_messages(race="zerg")
    four = zerg.build_line("build_next", "四只蟑螂")  # the build's own words
    assert [r.text for r in run_for(coach, own, 2)] == [four]
    own += [unit(200, "ROACH"), unit(201, "ROACH")]
    said = run_for(coach, own, 40, start=2)  # two of four: the rest is said once, behind
    two = zerg.many(2, zerg.unit_name("ROACH"))
    assert [r.text for r in said] == [zerg.build_line("build_behind", two)]


# ---------------------------------------------------------------- a missing building


def test_blink_without_a_twilight_council_says_to_build_it_first(tmp_path: Path) -> None:
    build = write_build(tmp_path, "protoss", "  - { supply: 12, item: BLINKTECH, say: 闪烁 }\n")
    coach = coach_for("protoss", build)
    own = [building(100, "NEXUS"), building(101, "PYLON"), building(102, "GATEWAY")]
    said = run_for(coach, own, 2)
    assert ("build_prereq", prereq("protoss", "CYBERNETICSCORE", "闪烁")) in [
        (r.rule, r.text) for r in said
    ]
    assert coach.next_line is not None and "NEED Cybernetics Core" in coach.next_line
    own.append(building(103, "CYBERNETICSCORE"))
    said = run_for(coach, own, 20, start=2)
    assert [(r.rule, r.text) for r in said if r.rule == "build_prereq"] == [
        ("build_prereq", prereq("protoss", "TWILIGHTCOUNCIL", "闪烁"))
    ]
    assert [r for r in run_for(coach, own, 120, start=22) if r.rule == "build_prereq"] == []
    assert coach.next_line is not None and "NEED Twilight Council" in coach.next_line
    own.append(building(104, "TWILIGHTCOUNCIL", progress=0.1))  # on the way: nothing missing
    run_for(coach, own, 1, start=142)
    assert coach.next_line is not None and "NEED" not in coach.next_line


@pytest.mark.parametrize(
    ("race", "item", "say", "own", "words"),
    [
        (
            "terran",
            "STIMPACK",
            "兴奋剂",
            ["COMMANDCENTER", "SUPPLYDEPOT", "BARRACKS"],
            "兵营科技挂件",
        ),
        (
            "terran",
            "MARAUDER",
            "掠夺者",
            ["COMMANDCENTER", "SUPPLYDEPOT", "BARRACKS"],
            "兵营科技挂件",
        ),
        ("protoss", "STALKER", "追猎者", ["NEXUS", "PYLON", "GATEWAY"], "控制核心"),
        (
            "protoss",
            "PROTOSSGROUNDWEAPONSLEVEL2",
            "地面攻击二级",
            ["NEXUS", "PYLON", "FORGE", "CYBERNETICSCORE"],
            "暮光议会",
        ),
        ("zerg", "ZERGLINGMOVEMENTSPEED", "跳虫速度", ["HATCHERY"], "血池"),
        ("zerg", "ROACH", "蟑螂", ["HATCHERY", "SPAWNINGPOOL"], "蟑螂巢"),
        (
            "zerg",
            "ZERGMISSILEWEAPONSLEVEL2",
            "远程攻击二级",
            ["HATCHERY", "SPAWNINGPOOL", "EVOLUTIONCHAMBER"],
            "巢穴",
        ),
    ],
)
def test_each_race_names_the_missing_building(
    tmp_path: Path, race: str, item: str, say: str, own: list[str], words: str
) -> None:
    build = write_build(tmp_path, race, f"  - {{ supply: 12, item: {item}, say: {say} }}\n")
    units = [building(100 + i, name) for i, name in enumerate(own)]
    said = [r.text for r in run_for(coach_for(race, build), units, 2) if r.rule == "build_prereq"]
    template = load_messages(race=race).reminder("build_prereq")
    assert said == [template.format(building=words, item=say)]


def test_a_hive_is_a_lair_and_a_warp_gate_a_gateway(tmp_path: Path) -> None:
    build = write_build(
        tmp_path, "zerg", "  - { supply: 12, item: ZERGMISSILEWEAPONSLEVEL2, say: 远程二 }\n"
    )
    own = [building(100, "HIVE"), building(101, "SPAWNINGPOOL"), building(102, "EVOLUTIONCHAMBER")]
    assert [r for r in run_for(coach_for("zerg", build), own, 2) if r.rule == "build_prereq"] == []
    build = write_build(tmp_path, "protoss", "  - { supply: 12, item: STALKER, say: 追猎者 }\n")
    own = [building(100, "NEXUS"), building(101, "WARPGATE"), building(102, "CYBERNETICSCORE")]
    assert [
        r for r in run_for(coach_for("protoss", build), own, 2) if r.rule == "build_prereq"
    ] == []


def test_the_game_facts_read_the_prerequisites_too() -> None:
    build = load_library().find("3gateblink", "protoss")
    assert build is not None
    wanted = coach_for("protoss", build).wanted_units()
    assert {"TWILIGHTCOUNCIL", "CYBERNETICSCORE", "GATEWAY", "WARPGATE"} <= wanted


# ---------------------------------------------------------------- every build, step by step

START = {  # and the supply building auto_supply makes (its steps are skipped on auto)
    "terran": ["COMMANDCENTER", "SUPPLYDEPOT", *["SCV"] * 12],
    "protoss": ["NEXUS", "PYLON", *["PROBE"] * 12],
    "zerg": ["HATCHERY", "OVERLORD", *["DRONE"] * 12, *["LARVA"] * 3],
}
MORPHS = {  # the item turns one of these into itself (the count of the old type stays)
    "ORBITALCOMMAND": "COMMANDCENTER",
    "PLANETARYFORTRESS": "COMMANDCENTER",
    "LAIR": "HATCHERY",
    "HIVE": "LAIR",
}
BUILDS = sorted(load_library().builds, key=lambda b: (b.race, b.key))


@pytest.mark.parametrize("build", BUILDS, ids=[f"{b.race}-{b.key}" for b in BUILDS])
def test_every_build_is_said_step_by_step(build: BuildOrder) -> None:
    """A player who does every step as soon as it is said: the coach says each step once, in
    order, at its supply or time, with its words (or "两个X" for several at once), never a
    missing building (every build makes what a step needs before it) and never "behind"."""
    race = get_race(build.race)
    coach = coach_for(build.race, build)
    messages = coach.messages
    own: dict[int, UnitView] = {}
    for name in START[build.race]:
        tag = 1000 + len(own)
        structure = name in race.townhalls or name == race.supply_item != "OVERLORD"
        own[tag] = building(tag, name) if structure else unit(tag, name)
    upgrades: set[str] = set()
    expected = []
    steps = [s for s in build.steps if s.item != race.supply_item]  # auto_supply's on auto
    i = 0
    while i < len(steps):
        run = [steps[i]]
        while (
            i + len(run) < len(steps)
            and steps[i + len(run)].item == steps[i].item
            and (steps[i + len(run)].supply, steps[i + len(run)].time_s)
            == (steps[i].supply, steps[i].time_s)
            and build.steps.index(steps[i + len(run)]) == build.steps.index(run[-1]) + 1
        ):
            run.append(steps[i + len(run)])
        expected.append(messages.build_line("build_next", coach.words(run)))
        i += len(run)
    said: list[Reminder] = []
    t, supply = 0.0, 12.0
    for _ in range(400):
        s = snap(own.values(), t, supply, upgrades)
        said += lines(coach, s)
        status = coach.status
        if status is None or status.current is None:
            break
        step = status.current
        if step.index in coach._announced:  # said: the player does it (the whole run)
            for done in coach.same_run(step):
                if done.kind == "upgrade":
                    upgrades.add(done.item)
                    continue
                old = MORPHS.get(done.item)
                tag = next((k for k, u in own.items() if u.type_name == old), None) if old else None
                if tag is None:
                    tag = 2000 + len(own)
                own[tag] = building(tag, done.item) if old else unit(tag, done.item)
        if step.supply is not None:
            supply = max(supply, float(step.supply))
        else:
            t = max(t, float(step.time_s or 0.0))
        t += 0.5
    assert coach.status is not None and coach.status.current is None, "not finished"
    assert [r.rule for r in said if r.rule != "build_next"] == []
    assert [r.text for r in said] == expected


def test_the_supply_building_is_left_to_auto_supply_on_auto(tmp_path: Path) -> None:
    """A gateway at 15 before the first pylon is down: auto_supply is about to place it."""
    build = write_build(tmp_path, "protoss", "  - { supply: 12, item: GATEWAY, say: 传送门 }\n")
    own = [building(100, "NEXUS")]
    coach = coach_for("protoss", build)
    assert [r for r in run_for(coach, own, 2) if r.rule == "build_prereq"] == []
    coach = coach_for("protoss", build)
    said = [
        r.text for r in coach.step(snap(own, 0.0), "remind", "auto") if r.rule == "build_prereq"
    ]
    assert said == [prereq("protoss", "PYLON", "传送门")]  # auto_supply only reminds


COUNT_WORDS = {"两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


@pytest.mark.parametrize("build", BUILDS, ids=[f"{b.race}-{b.key}" for b in BUILDS])
def test_a_step_that_says_how_many_has_that_many_steps(build: BuildOrder) -> None:
    """ "四只蟑螂" is four ROACH steps at that supply, so the coach waits for four (the audit
    2026-11-23 found eight steps that said a count and counted one). "第三个" is not a count."""
    import re

    messages = load_messages(race=build.race)
    for step in build.steps:
        m = re.search(r"(?<!第)([两三四五六七八九十])(只|个)(.*)$", step.say)
        if m is None:
            continue
        after = m.group(3)
        if after and not after.startswith(messages.unit_name(step.item)):
            continue  # a count of something else: "出两个恶火" on a reactor step
        run = 1
        for s in build.steps[step.index + 1 :]:
            if s.item != step.item or (s.supply, s.time_s) != (step.supply, step.time_s):
                break
            run += 1
        assert run == COUNT_WORDS[m.group(1)], (step.index + 1, step.say, run)
