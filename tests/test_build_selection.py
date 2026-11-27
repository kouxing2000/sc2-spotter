"""Choosing builds (Steven, 2026-11-22: "how to select different 战术"): the library by key, the
matchup default, `copilot builds`, `play --build`, and !build / !army in game."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import Game, config, unit, write_yaml

from copilot.coach.build_tracker import load_build
from copilot.coach.library import Library, choose_build, default_key, load_library
from copilot.coach.messages import load_messages
from copilot.control.chat import ControlAction, parse_chat
from copilot.snapshot import OrderView

CFG = config()
DEFAULTS = CFG.default_builds()
ONE_STEP = {"race": "terran", "steps": [{"supply": 14, "item": "BARRACKS", "say": "x"}]}


# ---------------------------------------------------------------- the library


def said(line: str, **fields: str) -> str:
    """A reminder line from config/messages.zh.yaml, filled in."""
    return load_messages().reminder(line).format(**fields)


def test_the_example_builds_load_with_their_keys() -> None:
    library = load_library()
    assert library.problems == []
    # the examples stay; researched builds sit beside them (2026-11-23)
    assert {"111", "211", "3rax"} <= set(library.keys("terran"))
    assert library.find("3RAX", "terran") is not None  # case does not matter
    tvz_only = Library(builds=[b for b in library.builds if b.key == "3rax"])
    assert tvz_only.find("3rax", "zerg") is None  # a key is looked up within the race
    tvz = library.find("3rax", "terran")
    assert tvz is not None and tvz.vs == ("zerg",) and tvz.description.isascii()
    two = library.find("211", "terran")
    assert two is not None and [n for n, _ in two.armies] == ["bio", "mech"]


def test_a_broken_or_duplicate_file_is_reported_not_fatal(tmp_path: Path) -> None:
    write_yaml(tmp_path, name="a.yaml", data={**ONE_STEP, "key": "same"})
    write_yaml(tmp_path, name="b.yaml", data={**ONE_STEP, "key": "same"})
    write_yaml(tmp_path, name="c.yaml", data={"race": "terran", "steps": []})
    library = load_library(tmp_path)
    assert [b.key for b in library.builds] == ["same"]
    assert len(library.problems) == 2
    assert "also used by a.yaml" in library.problems[0] and "c.yaml" in library.problems[1]


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"key": "兵营"}, "ASCII"),
        ({"key": "two words"}, "one word"),
        ({"vs": ["orc"]}, "vs must list"),
        ({"tactic": 1}, "unknown keys"),  # (plan is a key now: deviation 178)
        ({"plan": 1}, "plan must be a non-empty list"),
        ({"armies": {"bio": {"MARINEE": 1}}}, "not a UnitTypeId"),
        ({"description": "生化"}, "ASCII"),
    ],
)
def test_build_metadata_is_checked(tmp_path: Path, extra: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        load_build(write_yaml(tmp_path, name="b.yaml", data={**ONE_STEP, **extra}))


def test_key_defaults_to_the_file_name_and_vs_to_all(tmp_path: Path) -> None:
    build = load_build(write_yaml(tmp_path, name="My_Build.yaml", data=ONE_STEP))
    assert build.key == "my_build" and build.vs == ("terran", "protoss", "zerg", "random")


# ---------------------------------------------------------------- choosing for play


def test_choose_by_key_path_none_and_the_matchup_default() -> None:
    by_key = choose_build("3rax", "terran", "protoss", DEFAULTS)
    assert by_key is not None and by_key.key == "3rax"  # an explicit choice wins
    by_path = choose_build("builds/terran/211.yaml", "terran", "zerg", DEFAULTS)
    assert by_path is not None and by_path.key == "211"
    assert choose_build("none", "terran", "zerg", DEFAULTS) is None
    picks = {opp: choose_build(None, "terran", opp, DEFAULTS) for opp in ("zerg", "protoss")}
    terran = DEFAULTS["terran"]
    assert {opp: b.key for opp, b in picks.items() if b} == {
        "zerg": terran["zerg"],
        "protoss": terran["protoss"],
    }
    fallback = choose_build(None, "terran", "orc", DEFAULTS)
    assert fallback is not None and fallback.key == "211"  # random: the fallback
    # a race without defaults: an explicit empty table, not the real protoss.yaml
    assert choose_build(None, "protoss", "zerg", {"protoss": {}}) is None
    assert choose_build(None, "protoss", "zerg", {}) is None


def test_a_team_mode_default_comes_first_and_1v1_is_unchanged() -> None:
    """Steven 2026-11-25: "when 2 v 2, and small map, should avoid create new base".
    default_builds may name a build for a team mode beside the opponent races; that mode looks
    there first, every other game as before."""
    defaults = {
        "protoss": {"zerg": "chargearchon", "random": "robo", "2v2": "onebase"},
        "terran": {"zerg": "3rax", "random": "211"},  # no 2v2 entry
    }

    def key(choice: str | None, race: str, vs: str, *mode: str) -> str | None:
        build = choose_build(choice, race, vs, defaults, *mode)
        return build.key if build else None

    assert key(None, "protoss", "zerg", "2v2") == "onebase"
    assert key(None, "protoss", "terran", "2v2") == "onebase"  # whatever the first opponent is
    assert key(None, "protoss", "zerg") == key(None, "protoss", "zerg", "1v1") == "chargearchon"
    assert key(None, "protoss", "terran", "1v1") == "robo"  # random's, as before
    assert key(None, "protoss", "zerg", "3v3") == "chargearchon"  # no 3v3 entry: by race
    # a race without a 2v2 entry: its opponent race's, then random's, as in 1v1
    assert key(None, "terran", "zerg", "2v2") == "3rax"
    assert key(None, "terran", "protoss", "2v2") == "211"
    # an explicit choice still wins; none is none
    assert key("3gatestalker", "protoss", "zerg", "2v2") == "3gatestalker"
    assert key("none", "protoss", "zerg", "2v2") is None
    assert default_key(defaults, "protoss", "zerg", "2v2") == "onebase"
    assert default_key({"protoss": {"1v1": "robo"}}, "protoss", "zerg", "1v1") is None


def test_default_builds_take_team_modes_and_no_other_keys(tmp_path: Path) -> None:
    from pydantic import ValidationError

    from copilot.config import load_config

    good = "races:\n  protoss: { default_builds: { 2v2: onebase, 3v3: onebase } }\n"
    cfg = load_config(write_yaml(tmp_path, good))
    assert cfg.default_builds()["protoss"]["2v2"] == "onebase"
    for bad in ("1v1", "5v5"):  # 1v1 is the races' own table
        text = f"races:\n  protoss: {{ default_builds: {{ {bad}: onebase }} }}\n"
        with pytest.raises(ValidationError, match="team modes"):
            load_config(write_yaml(tmp_path, text))


def test_play_in_2v2_follows_the_races_2v2_default(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from copilot import main as cli
    from copilot import runner

    seen: list[object] = []
    monkeypatch.setattr(
        runner, "run_copilot_game", lambda cfg, **kw: seen.append(cfg.coach.build) or _done()
    )
    team = ["--mode", "2v2", "--ally", "terran:Medium", "--vs", "zerg,protoss"]
    assert cli.main(["play", "--race", "protoss", *team]) == 0
    assert cli.main(["play", "--race", "protoss", "--vs", "zerg"]) == 0  # 1v1: as before
    assert cli.main(["play", "--race", "terran", *team]) == 0  # terran has its own now
    names = [Path(str(p)).stem for p in seen]
    assert names == [
        DEFAULTS["protoss"]["2v2"],
        DEFAULTS["protoss"]["zerg"],
        DEFAULTS["terran"]["2v2"],
    ]  # a race without a 2v2 entry: see the test above
    assert "; the 2v2 default" in capsys.readouterr().out


def _done() -> object:
    return type("Outcome", (), {"error": None})()


def test_an_unknown_key_says_which_exist() -> None:
    # the keys it lists: any of them (a new build must not break this)
    with pytest.raises(ValueError, match=r"key 'nope' \(there are: [^)]*3rax"):
        choose_build("nope", "terran", "zerg", DEFAULTS)
    with pytest.raises(ValueError, match=r"config/races/terran\.yaml default_builds"):
        choose_build(None, "terran", "zerg", {"terran": {"zerg": "gone"}})


def test_cli_lists_builds_and_play_picks_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from copilot import main as cli
    from copilot import runner

    assert cli.main(["builds"]) == 0
    out = capsys.readouterr().out
    tvz, tvp = DEFAULTS["terran"]["zerg"], DEFAULTS["terran"]["protoss"]
    assert "3rax" in out and "111" in out and f"vs zerg: {tvz}" in out
    seen: list[object] = []

    def fake_game(cfg: Any, **kw: object) -> object:
        seen.append(cfg.coach.build)
        return type("Outcome", (), {"error": None})()

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    assert cli.main(["play", "--vs", "zerg"]) == 0
    assert cli.main(["play", "--vs", "protoss"]) == 0
    assert cli.main(["play", "--build", "211", "--vs", "zerg"]) == 0
    assert cli.main(["play", "--build", "none"]) == 0
    names = [Path(str(p)).name if p else None for p in seen]
    assert names == [f"{tvz}.yaml", f"{tvp}.yaml", "211.yaml", None]
    assert f"[copilot] build: {tvz}" in capsys.readouterr().out


# ---------------------------------------------------------------- in game


def test_chat_words() -> None:
    assert parse_chat("!build 3rax") == ControlAction("build", target="3rax", text="!build 3rax")
    assert parse_chat("!army mech") == ControlAction("army", target="mech", text="!army mech")
    assert parse_chat("!build").kind == "unknown"  # type: ignore[union-attr]


def game_with(build: str | None) -> Game:
    game = Game(config({"coach": {"build": build}}))
    game.add(unit(100, "COMMANDCENTER", is_structure=True, orders=(OrderView(524),)))
    game.supply = (12, 15)
    game.tick()
    return game


def test_build_list_switch_unknown_and_off() -> None:
    game = game_with("211")
    game.chat = ["!build list"]
    game.tick()
    keys = sorted(load_library().keys("terran"))  # the examples and the researched builds
    assert game.speaker.lines[-1] == (said("build_list", keys="，".join(keys)), True)
    assert game.copilot.coach.make_line == "Builds: " + " | ".join(keys) + "   (!build KEY)"
    game.chat = ["!build 3rax"]
    game.tick()
    assert game.copilot.coach.build is not None and game.copilot.coach.build.key == "3rax"
    assert game.speaker.lines[-1][0].startswith("开局换成：")
    assert game.telemetry.of("build_switch")[-1]["key"] == "3rax"
    game.chat = ["!build nope"]
    game.tick()
    assert game.speaker.lines[-1] == (said("build_unknown", key="nope"), True)
    assert game.copilot.coach.build.key == "3rax"  # unchanged
    game.chat = ["!build off"]
    game.tick()
    assert game.copilot.coach.build is None
    assert game.speaker.lines[-1] == (said("build_off"), True)


def test_a_build_switched_to_mid_game_counts_what_is_built() -> None:
    game = game_with("211")  # the first snapshot: 1 CC, nothing else
    game.add(
        unit(200, "SUPPLYDEPOT", is_structure=True),
        unit(201, "BARRACKS", is_structure=True),
        unit(202, "REFINERY", is_structure=True),
    )
    game.supply = (18, 23)
    game.loop += 600
    game.chat = ["!build 3rax"]
    game.tick()
    game.loop += 30
    game.tick()
    status = game.copilot.coach.status
    assert status is not None and status.current is not None
    assert status.current.item == "REAPER"  # depot, barracks, refinery already there
    done = [e["item"] for e in game.telemetry.of("build_step")]
    assert {"SUPPLYDEPOT", "BARRACKS", "REFINERY"} <= set(done)


def test_army_list_switch_and_unknown() -> None:
    game = game_with("211")
    game.chat = ["!army mech"]
    game.tick()
    assert game.copilot.coach.army["SIEGETANK"] == 4.0 and "MARINE" not in game.copilot.coach.army
    assert game.speaker.lines[-1] == (said("army_set", name="mech"), True)
    game.chat = ["!army list"]
    game.tick()
    assert game.speaker.lines[-1] == (said("army_list", names="bio，mech"), True)
    game.chat = ["!army air"]
    game.tick()
    assert game.speaker.lines[-1] == (said("army_unknown", name="air"), True)
    game.chat = ["!build 3rax"]  # a new build: its own army again
    game.tick()
    assert game.copilot.coach.army == {"MARINE": 12.0, "MARAUDER": 3.0, "MEDIVAC": 2.0}
