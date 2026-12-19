"""`copilot builds --check` (copilot/coach/build_check.py; Steven, 2026-12-18: can other developers
add a coach build, and is it easy to check? Deviation 372). Every file in builds/ passes it, so a
pull request with a broken build fails here; each check refuses a small broken build. And the
game check's verdict (scenarios/build_game.py) from what a game saw, without the game. No SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fakes import config, write_yaml

from copilot.coach import build_check
from copilot.coach.build_check import (
    Finding,
    all_files,
    check_file,
    check_files,
    check_library,
    unit_race,
    upgrade_race,
)
from copilot.coach.build_tracker import load_build
from copilot.coach.library import BUILDS_DIR, TEMPLATE, load_library
from copilot.coach.messages import load_messages
from scenarios.build_game import Seen, data_differences, game_config, verdict

# the first steps of each race, valid: a build's tests add the step they are about
OPENERS: dict[str, list[tuple[int, str]]] = {
    "terran": [(14, "SUPPLYDEPOT"), (16, "BARRACKS"), (16, "REFINERY")],
    "protoss": [(14, "PYLON"), (16, "GATEWAY"), (17, "ASSIMILATOR"), (19, "CYBERNETICSCORE")],
    "zerg": [(17, "HATCHERY"), (18, "EXTRACTOR"), (17, "SPAWNINGPOOL")],
}


def build_data(race: str, steps: list[tuple[Any, str]], **extra: Any) -> dict[str, Any]:
    rows = []
    for when, item in steps:
        row: dict[str, Any] = {"item": item, "say": "x"}
        row["time" if isinstance(when, str) else "supply"] = when
        rows.append(row)
    return {"race": race, "steps": rows, **extra}


def findings(
    tmp_path: Path, race: str, steps: list[tuple[Any, str]], **extra: Any
) -> list[Finding]:
    path = write_yaml(tmp_path, build_data(race, steps, **extra), name=f"{race}.yaml")
    return check_file(path).findings


def errors(found: list[Finding]) -> list[str]:
    return [f"{f.where}: {f.text}" for f in found if f.level == "error"]


def warnings(found: list[Finding]) -> list[str]:
    return [f"{f.where}: {f.text}" for f in found if f.level == "warning"]


# ---------------------------------------------------------------- every build


def test_every_build_file_passes_the_check() -> None:
    """CI runs this: a build file a pull request adds or changes that the check refuses fails
    here, with the check's own lines (copilot builds --check prints the same)."""
    files = all_files()
    assert files[0].name == TEMPLATE and len(files) >= 50
    reports = check_files(files, whole=True)
    lines = [f.line(r.path.name) for r in reports for f in r.errors]
    assert lines == []
    assert all(r.build is not None for r in reports)


def test_the_template_is_checked_and_never_played(tmp_path: Path) -> None:
    template = BUILDS_DIR / TEMPLATE
    assert check_file(template).findings == []
    assert "template" not in {b.key for b in load_library().builds}
    write_yaml(tmp_path, template.read_text(encoding="utf-8"), name=TEMPLATE)
    assert load_library(tmp_path).builds == [] and load_library(tmp_path).problems == []


# ---------------------------------------------------------------- tech order


@pytest.mark.parametrize(
    ("race", "steps", "where", "needs"),
    [
        ("protoss", [(30, "BLINKTECH")], "step 5 (BLINKTECH)", "TWILIGHTCOUNCIL first"),
        ("zerg", [(19, "ROACH")], "step 4 (ROACH)", "ROACHWARREN first"),
        ("terran", [(20, "MARAUDER")], "step 4 (MARAUDER)", "BARRACKSTECHLAB first"),
        ("terran", [(20, "STIMPACK")], "step 4 (STIMPACK)", "BARRACKSTECHLAB first"),
        ("zerg", [(20, "ROACHWARREN"), (30, "GLIALRECONSTITUTION")], "step 5", "LAIR first"),
        ("zerg", [(30, "HYDRALISKDEN")], "step 4 (HYDRALISKDEN)", "LAIR first"),
        ("terran", [(20, "STARPORT")], "step 4 (STARPORT)", "FACTORY first"),
        ("protoss", [(30, "COLOSSUS")], "step 5 (COLOSSUS)", "ROBOTICSFACILITY first"),
        ("terran", [(20, "GHOST")], "step 4 (GHOST)", "BARRACKSTECHLAB first"),
        # SC2 5.0.17's game data too (the game check, 2026-12-18): no difference for a cyclone
        ("terran", [(20, "FACTORY"), (24, "CYCLONE")], "step 5 (CYCLONE)", "FACTORYTECHLAB"),
    ],
)
def test_a_step_before_what_it_needs_is_an_error(
    tmp_path: Path, race: str, steps: list[tuple[int, str]], where: str, needs: str
) -> None:
    found = errors(findings(tmp_path, race, OPENERS[race] + steps))
    assert any(e.startswith(where) and needs in e for e in found), found
    assert "add a" in found[0]  # says what to do


def test_zerglings_need_a_pool(tmp_path: Path) -> None:
    assert errors(findings(tmp_path, "zerg", [(13, "ZERGLING")])) == [
        "step 1 (ZERGLING): needs SPAWNINGPOOL first (its tech requirement), and no step before "
        "it makes one: add a SPAWNINGPOOL step before step 1, or move this step after the one "
        "that makes it"
    ]


def test_an_upgrade_level_needs_the_one_before() -> None:
    assert (
        build_check.required_upgrade("PROTOSSGROUNDWEAPONSLEVEL2") == "PROTOSSGROUNDWEAPONSLEVEL1"
    )


def test_the_second_level_before_the_first_is_an_error(tmp_path: Path) -> None:
    steps = [*OPENERS["protoss"], (25, "FORGE"), (28, "TWILIGHTCOUNCIL")]
    found = errors(findings(tmp_path, "protoss", [*steps, (30, "PROTOSSGROUNDWEAPONSLEVEL2")]))
    assert found == [
        "step 7 (PROTOSSGROUNDWEAPONSLEVEL2): needs PROTOSSGROUNDWEAPONSLEVEL1 researched first, "
        "and no step before it researches it: add a PROTOSSGROUNDWEAPONSLEVEL1 step before step 7"
    ]
    ordered = [*steps, (29, "PROTOSSGROUNDWEAPONSLEVEL1"), (30, "PROTOSSGROUNDWEAPONSLEVEL2")]
    assert errors(findings(tmp_path, "protoss", ordered)) == []


@pytest.mark.parametrize(
    ("race", "steps"),
    [
        # what the game starts with: a command center for the orbital, a hatchery for a queen
        ("terran", [(19, "ORBITALCOMMAND"), (20, "MARINE")]),
        ("zerg", [(18, "QUEEN"), (19, "ZERGLING"), (20, "OVERLORDSPEED")]),
        # a lair is a hatchery, a hive a lair (burnysc2's tech alias)
        ("zerg", [(30, "LAIR"), (34, "INFESTATIONPIT"), (40, "HIVE"), (44, "ZERGLINGATTACKSPEED")]),
        # an add-on is made at its building
        ("terran", [(20, "FACTORY"), (22, "FACTORYTECHLAB"), (24, "SIEGETANK"), (26, "CYCLONE")]),
        # an archon: two templar merge (no row in burnysc2's tables)
        (
            "protoss",
            [(25, "TWILIGHTCOUNCIL"), (30, "TEMPLARARCHIVE"), (35, "HIGHTEMPLAR"), (36, "ARCHON")],
        ),
    ],
)
def test_what_the_game_starts_with_and_aliases_count(
    tmp_path: Path, race: str, steps: list[tuple[int, str]]
) -> None:
    assert findings(tmp_path, race, OPENERS[race] + steps) == []


def test_a_morph_from_the_army_mix_is_a_warning_and_from_nothing_an_error(tmp_path: Path) -> None:
    steps = [*OPENERS["zerg"], (20, "BANELINGNEST"), (24, "BANELING")]
    found = findings(tmp_path, "zerg", steps, army={"ZERGLING": 1})
    assert errors(found) == [] and "to morph from" in warnings(found)[0]
    assert "needs ZERGLING first" in errors(findings(tmp_path, "zerg", steps))[0]
    archon = errors(findings(tmp_path, "protoss", [*OPENERS["protoss"], (30, "ARCHON")]))
    assert "HIGHTEMPLAR or DARKTEMPLAR" in archon[0]


def test_no_supply_building_before_it_is_a_warning(tmp_path: Path) -> None:
    found = findings(tmp_path, "protoss", [(15, "GATEWAY")])
    assert errors(found) == []
    assert warnings(found) == [
        "step 1 (GATEWAY): needs a PYLON first and no step before it makes one: auto_supply "
        "places it when it is on auto; add a PYLON step before step 1 for the other modes"
    ]


# ---------------------------------------------------------------- race, forms, order


def test_races_come_from_burnysc2s_tables() -> None:
    assert [unit_race(n) for n in ("MARINE", "BARRACKSTECHLAB", "SIEGETANKSIEGED")] == [
        "terran"
    ] * 3
    assert [unit_race(n) for n in ("ARCHON", "WARPGATE", "MOTHERSHIP")] == ["protoss"] * 3
    assert [unit_race(n) for n in ("LURKERMP", "GREATERSPIRE", "OVERSEER")] == ["zerg"] * 3
    assert unit_race("MINERALFIELD") is None
    assert (upgrade_race("BLINKTECH"), upgrade_race("STIMPACK")) == ("protoss", "terran")
    assert upgrade_race("ZERGFLYERWEAPONSLEVEL2") == "zerg"


def test_another_races_names_are_errors(tmp_path: Path) -> None:
    plan = [
        {
            "posture": "defend",
            "say": "x",
            "squads": [{"name": "s", "units": {"STALKER": 2}, "target": "our_natural"}],
        }
    ]
    scout = [{"who": "overlord", "when": {"supply": 14}, "source": "ours"}]
    steps = [*OPENERS["terran"], (20, "ZEALOT"), (22, "BLINKTECH")]
    found = errors(
        findings(
            tmp_path,
            "terran",
            steps,
            army={"MARINE": 1, "ZERGLING": 1},
            armies={"air": {"VOIDRAY": 1}},
            plan=plan,
            scout=scout,
        )
    )
    assert "step 4 (ZEALOT): ZEALOT is a protoss name, not terran" in found[0]
    assert "step 5 (BLINKTECH): BLINKTECH is a protoss upgrade, not terran" in found[1]
    assert any(e.startswith("army: ZERGLING is a zerg name") for e in found)
    assert any(e.startswith("armies: air: VOIDRAY is a protoss name") for e in found)
    assert any(e.startswith("plan phase 1 (DEFEND) squad s: STALKER is a protoss") for e in found)
    assert any(e.startswith("scout 1: who: overlord is zerg's, not terran's") for e in found)


def test_a_form_nothing_makes_names_the_unit_to_use(tmp_path: Path) -> None:
    found = errors(
        findings(
            tmp_path,
            "protoss",
            [*OPENERS["protoss"], (22, "WARPGATE")],
            army={"STALKER": 1},
        )
    )
    assert found == [
        "step 5 (WARPGATE): nothing makes WARPGATE (a form of a unit): name GATEWAY instead"
    ]
    army = errors(findings(tmp_path, "terran", OPENERS["terran"], army={"SIEGETANKSIEGED": 1}))
    assert army[0] == "army: nothing makes SIEGETANKSIEGED: name SIEGETANK instead"


def test_supply_going_down_and_time_going_back_are_warnings(tmp_path: Path) -> None:
    steps = [(14, "SUPPLYDEPOT"), (16, "BARRACKS"), (15, "REFINERY"), ("2:00", "COMMANDCENTER")]
    found = warnings(findings(tmp_path, "terran", [*steps, ("1:45", "SUPPLYDEPOT")]))
    assert len(found) == 2
    assert found[0].startswith("step 3 (REFINERY): supply 15 is before step 2 (BARRACKS @16)")
    assert found[1].startswith("step 5 (SUPPLYDEPOT): time 1:45 is before step 4")
    over = errors(findings(tmp_path, "terran", [*OPENERS["terran"], (210, "MARINE")]))
    assert over == ["step 4 (MARINE): supply 210 is over 200"]


def test_a_drone_that_becomes_a_building_takes_its_supply(tmp_path: Path) -> None:
    """Zerg's 16 hatch, 18 gas, 17 pool (hgp, roach) and 12 pool, 11 gas (pool12): each drone
    that becomes a building is one supply less, not a step back; two less is."""
    assert findings(tmp_path, "zerg", OPENERS["zerg"]) == []
    assert findings(tmp_path, "zerg", [(12, "SPAWNINGPOOL"), (11, "EXTRACTOR")]) == []
    back = warnings(findings(tmp_path, "zerg", [(12, "SPAWNINGPOOL"), (10, "EXTRACTOR")]))
    assert back and back[0].startswith("step 2 (EXTRACTOR): supply 10 is before step 1")


def test_an_upgrade_twice_is_a_warning(tmp_path: Path) -> None:
    steps = [*OPENERS["terran"], (20, "BARRACKSTECHLAB"), (22, "STIMPACK"), (24, "STIMPACK")]
    assert warnings(findings(tmp_path, "terran", steps)) == [
        "step 6 (STIMPACK): STIMPACK is researched in an earlier step already; this step is done "
        "with it at once. Remove one of them"
    ]


# ---------------------------------------------------------------- the plan, the words, YAML


def test_a_plan_that_waits_for_what_nothing_makes_is_a_warning(tmp_path: Path) -> None:
    plan = [
        {
            "posture": "defend",
            "say": "x",
            "squads": [{"name": "main", "units": "rest", "target": "our_natural"}],
        },
        {
            "posture": "attack",
            "when": {"CHARGE": "done", "COLOSSUS": 2},
            "say": "x",
            "squads": [{"name": "air", "units": {"VOIDRAY": 2}, "target": "enemy_main"}],
        },
    ]
    found = warnings(findings(tmp_path, "protoss", OPENERS["protoss"], plan=plan))
    assert [w.split(":")[0] for w in found] == ["plan phase 2 (ATTACK)"] * 2 + [
        "plan phase 2 (ATTACK) squad air"
    ]
    assert "waits for CHARGE, which no step researches" in found[0]
    assert "waits for COLOSSUS, which no step and no army mix makes" in found[1]
    assert "takes VOIDRAY" in found[2]


def test_a_unit_without_words_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_marine(race: str, language: str) -> Any:
        messages = load_messages(race=race, language=language)
        names = {k: v for k, v in messages.unit_names.items() if k != "MARINE"}
        return replace(messages, unit_names=names)

    monkeypatch.setattr(build_check, "_messages", no_marine)
    found = errors(findings(tmp_path, "terran", OPENERS["terran"], army={"MARINE": 1}))
    assert found == [
        "plan/army: no zh words for MARINE: add them to unit_names (upgrade_names) in "
        "config/races/terran.zh.yaml",
        "plan/army: no en words for MARINE: add them to unit_names (upgrade_names) in "
        "config/races/terran.en.yaml",
    ]


def test_a_key_given_twice_and_yaml_that_does_not_parse(tmp_path: Path) -> None:
    twice = "race: terran\narmy: {MARINE: 1}\nsteps:\n  - {supply: 14, item: SUPPLYDEPOT, say: x}\n"
    path = write_yaml(tmp_path, twice + "army: {MARAUDER: 1}\n", name="twice.yaml")
    assert errors(check_file(path).findings)[0] == (
        "line 5: 'army' is given twice here; YAML keeps only the last"
    )
    broken = write_yaml(tmp_path, "race: terran\nsteps: [\n", name="broken.yaml")
    report = check_file(broken)
    assert not report.loads and "does not load: not valid YAML" in report.findings[0].text
    with pytest.raises(ValueError, match="not valid YAML"):  # one file does not stop a game
        load_build(broken)
    assert any("broken.yaml" in p for p in load_library(tmp_path).problems)


# ---------------------------------------------------------------- across files


def test_the_wrong_folder_a_key_twice_and_a_missing_default(tmp_path: Path) -> None:
    (tmp_path / "zerg").mkdir()
    (tmp_path / "terran").mkdir()
    write_yaml(tmp_path / "zerg", build_data("terran", OPENERS["terran"]), name="x.yaml")
    write_yaml(tmp_path / "terran", build_data("terran", OPENERS["terran"], key="k"), "a.yaml")
    write_yaml(tmp_path / "terran", build_data("terran", OPENERS["terran"], key="k"), "b.yaml")
    reports = check_files(all_files(tmp_path), folder=tmp_path)
    lines = [f.line(r.path.name) for r in reports for f in r.findings]
    assert lines[0].startswith("b.yaml: error: key 'k' is also ")
    assert lines[1] == "x.yaml: error: a terran build in builds/zerg/: move it to builds/terran/"
    defaults = check_library([], defaults=True)  # no build loads: every default is missing
    assert [r.path.name for r in defaults] == ["terran.yaml", "protoss.yaml", "zerg.yaml"]
    assert defaults[0].findings[0].where == "default_builds"


def test_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from copilot import main as cli

    assert cli.main(["builds", "--check"]) == 0
    out = capsys.readouterr().out
    assert "checked 50 file(s): 0 error(s)" in out or "error(s), 0 warning" in out
    assert cli.main(["builds", "--check", "3gateblink"]) == 0
    out = capsys.readouterr().out
    assert "3gateblink (protoss, vs terran)" in out and "C BLINKTECH" in out  # the timeline
    assert "builds/protoss/3gateblink.yaml  ok" in out
    steps = [*OPENERS["protoss"], (30, "BLINKTECH")]
    broken = write_yaml(tmp_path, build_data("protoss", steps), name="mine.yaml")
    assert cli.main(["builds", "--check", str(broken)]) == 1
    out = capsys.readouterr().out
    assert "mine.yaml: step 5 (BLINKTECH): error: needs TWILIGHTCOUNCIL first" in out
    assert cli.main(["builds", "--check", "nope"]) == 2
    assert cli.main(["builds", "3rax"]) == 2  # a key needs --check
    assert cli.main(["builds", "--check", "--game"]) == 2  # one build to play
    assert cli.main(["builds", "--check", "--game", str(broken)]) == 1  # no game: it has errors


# ---------------------------------------------------------------- the game check's verdict


def test_the_game_checks_verdict() -> None:
    build = load_build(BUILDS_DIR / TEMPLATE)
    steps = build.steps
    seen = Seen(
        started={i: (20.0 * i, 14 + 2 * i) for i in range(len(steps))},
        due={i: 20.0 * i for i in range(len(steps))},
        done=set(range(len(steps))),
        copilot={0, 5},
        end_t=300.0,
        end_supply=40,
        ended="every step done",
    )
    passed, lines = verdict(steps, seen)
    assert passed
    assert lines[0] == "PASS: 13/13 steps done (2 left to the copilot's auto_supply)"
    assert "   1      @14  SUPPLYDEPOT" in lines[3] and "the copilot's" in lines[3]
    assert "BARRACKS" in lines[4] and "0:20 @16" in lines[4] and lines[4].endswith("+0 supply")
    # a step given up, and the steps after it never due
    seen.done = set(range(6))
    seen.gave_up = {6: "2:10 BARRACKSREACTOR (not affordable)"}
    seen.due = {i: 20.0 * i for i in range(8)}
    seen.end_t, seen.end_supply, seen.ended = 230.0, 24, "the wall-clock limit"
    passed, lines = verdict(steps, seen)
    assert not passed
    assert lines[0] == "FAIL: 6/13 steps done; the first not done is step 7 BARRACKSREACTOR"
    assert lines[1] == (
        "  why: the player gave it up 60 s after it was due: 2:10 BARRACKSREACTOR (not affordable)"
    )
    rows = {int(line.split()[0]): line for line in lines if line.split()[0].isdigit()}
    assert rows[7].endswith("not done       given up")
    assert rows[8].endswith("not done       open")  # due, not done
    assert rows[9].endswith("not done       never due")
    seen.gave_up = {}
    seen.due = {i: 20.0 * i for i in range(6)}
    assert (
        "it never came due: the game ended at 3:50 with supply 24, the step is @22"
        in (verdict(steps, seen)[1][1])
    )
    # due long before the end: open; due in the last SETTLE_S: out of time
    seen.due = {i: 20.0 * i for i in range(8)}
    assert verdict(steps, seen)[1][1] == "  why: due at 2:00, still not done at the end"
    seen.end_t = 130.0
    assert verdict(steps, seen)[1][1] == (
        "  why: due at 2:00, 10 s before the game ended (out of time: not proven wrong)"
    )


def test_the_game_data_differences_the_check_prints(tmp_path: Path) -> None:
    """A cyclone that would need no tech lab is listed; the marauder's generic TECHLAB is its
    barracks' tech lab, as burnysc2 says: not listed."""
    from copilot.coach.facts import GameFacts

    data = build_data("terran", [*OPENERS["terran"], (20, "FACTORY")], army={"CYCLONE": 1})
    build = load_build(write_yaml(tmp_path, {**data, "armies": {"bio": {"MARAUDER": 1}}}))
    facts = GameFacts(
        requires={"CYCLONE": "FACTORY", "MARAUDER": "TECHLAB"}, attached={"CYCLONE": False}
    )
    assert data_differences(build, facts) == [
        "CYCLONE tech requirement: burnysc2 none, this SC2 FACTORY",
        "CYCLONE add-on: burnysc2 FACTORYTECHLAB, this SC2 none",
    ]
    assert data_differences(build, None) == []


def test_the_game_check_plays_one_game_alike() -> None:
    """The build's race and file, a 1v1 against a VeryEasy computer of its first vs race (or
    --vs) on Simple128, the coach's chat lines off."""
    build = load_build(BUILDS_DIR / "zerg" / "zvtroach.yaml")
    cfg = game_config(config(), build)
    assert (cfg.game.race, cfg.game.mode, cfg.game.map) == ("zerg", "1v1", "Simple128")
    assert (cfg.game.opponent.race, cfg.game.opponent.difficulty) == ("terran", "VeryEasy")
    assert cfg.coach.build == build.path
    assert cfg.coach.chat_next is False
    assert game_config(config(), build, vs="protoss").game.opponent.race == "protoss"
