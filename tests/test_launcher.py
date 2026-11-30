"""`copilot start` (copilot/launcher.py): the menu with injected answers, the remembered
choices, the installed maps, and the `copilot play` it starts. No SC2: the game is faked."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest
from fakes import config
from sc2.data import AIBuild, Difficulty

from copilot import launcher, runner
from copilot import main as cli
from copilot.coach.library import load_library
from copilot.launcher import (
    DEFAULT_ALLY,
    DEFAULT_BUILD,
    DEFAULT_OPPONENT,
    NO_BUILD,
    Choices,
    MapEntry,
    Slot,
    available_modes,
    build_options,
    command_line,
    initial_choices,
    installed_maps,
    is_test_map,
    load_last,
    maps_for_mode,
    run_launcher,
    save_last,
    swapped_build,
    too_deep,
)
from copilot.preflight import find_map

CFG = config({"game": {"language": "en"}})  # these tests read the English words
LIBRARY = load_library()


def touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"map")
    return path


@pytest.fixture
def maps_dir(tmp_path: Path) -> Path:
    """Maps/ as installed here: Melee/ with a few maps, plus one map directly in Maps/."""
    folder = tmp_path / "Maps"
    for name in ("Simple64", "Flat32", "Empty128"):
        touch(folder / "Melee" / f"{name}.SC2Map")
    touch(folder / "Loose.SC2Map")
    return folder


class Answers:
    """Typed answers in order; a prompt after the last one is the end of input (EOFError)."""

    def __init__(self, *answers: str) -> None:
        self._answers: Iterator[str] = iter(answers)
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        try:
            return next(self._answers)
        except StopIteration:
            raise EOFError from None


def launch(
    maps_dir: Path, last: Path, *answers: str, cfg: Any = CFG
) -> tuple[list[str] | None, Answers, list[str]]:
    ask, said = Answers(*answers), list[str]()
    argv = run_launcher(
        cfg, ask=ask, say=said.append, maps_dir=maps_dir, last_path=last, library=LIBRARY
    )
    return argv, ask, said


# ---------------------------------------------------------------- the installed maps


def test_maps_are_listed_at_the_two_depths_maps_get_searches(maps_dir: Path) -> None:
    touch(maps_dir / "Ladder2019Season3" / "Packed" / "TooDeepLE.SC2Map")  # 3 deep: never found
    touch(maps_dir / "Ladder" / "Simple64.SC2Map")  # the same name again: the first one counts
    (maps_dir / "Melee" / "notes.txt").write_text("x", encoding="utf-8")
    maps = installed_maps(maps_dir)
    assert maps == [
        MapEntry("Simple64", "Ladder"),
        MapEntry("Loose", ""),
        MapEntry("Empty128", "Melee"),
        MapEntry("Flat32", "Melee"),
    ]
    for m in maps:  # the file preflight (and so --map) finds for each listed name
        found = find_map(maps_dir, m.name)
        assert found is not None and (found.parent.name if m.folder else "") == m.folder
    assert [p.name for p in too_deep(maps_dir)] == ["TooDeepLE.SC2Map"]
    assert installed_maps(maps_dir / "missing") == [] and installed_maps(None) == []


def test_the_real_maps_come_first_the_test_maps_last(tmp_path: Path) -> None:
    """Simple64, Simple96, Simple128 (numbers as numbers), then other real maps, then the
    Melee pack's test maps (Flat, Empty), whatever the folder order."""
    names = ["Flat32", "Simple128", "Empty128", "Simple64", "AbyssalReefLE", "Flat128", "Simple96"]
    for name in names:
        touch(tmp_path / "Maps" / "Melee" / f"{name}.SC2Map")
    order = [m.name for m in installed_maps(tmp_path / "Maps")]
    assert order == [
        "Simple64",
        "Simple96",
        "Simple128",
        "AbyssalReefLE",
        "Empty128",
        "Flat32",
        "Flat128",
    ]
    assert [n for n in order if is_test_map(n)] == ["Empty128", "Flat32", "Flat128"]
    assert not is_test_map("Flatland") and not is_test_map("MyFlat32")


def test_difficulty_and_style_names_are_burnysc2s() -> None:
    """Rule 3: the menu's and the help's names are the installed burnysc2's enum members."""
    assert tuple(Difficulty.__members__) == launcher.DIFFICULTIES
    assert tuple(AIBuild.__members__) == launcher.AI_BUILDS
    assert launcher.DIFFICULTIES[:3] == ("VeryEasy", "Easy", "Medium")
    assert set(launcher.AI_BUILDS) == {"RandomBuild", "Rush", "Timing", "Power", "Macro", "Air"}
    for name in launcher.DIFFICULTIES:
        assert name in cli.DIFFICULTY_HELP
    for name in launcher.AI_BUILDS:
        assert name in cli.AI_BUILD_HELP


# ---------------------------------------------------------------- the questions


def test_enter_takes_each_default(maps_dir: Path, tmp_path: Path) -> None:
    last = tmp_path / "runs" / "start-last.json"
    argv, ask, said = launch(maps_dir, last, "", "", "", "", "", "", "")
    assert len(ask.prompts) == 7  # race, computer race, difficulty, style, map, build, assists
    assert argv == [
        "play",
        "--race",
        "terran",
        "--vs",
        "zerg",
        "--difficulty",
        "Medium",
        "--ai-build",
        "RandomBuild",
        "--map",
        "Simple64",
        "--lang",
        "en",
    ]  # the config's defaults; the matchup's build: no --build; the language always
    assert said[-1] == "Same as:  " + command_line(argv)
    assert json.loads(last.read_text(encoding="utf-8")) == {
        "race": "terran",
        "vs": "zerg",
        "difficulty": "Medium",
        "ai_build": "RandomBuild",
        "map": "Simple64",
        "build": DEFAULT_BUILD,
        "assists": {},
        "mode": "1v1",  # and the team players, remembered for a team game
        "allies": [asdict(DEFAULT_ALLY)] * 3,
        "more_opponents": [asdict(DEFAULT_OPPONENT)] * 3,
        "language": "en",  # the coach's and the menu's (the config's here)
    }


def test_numbers_and_names_pick(maps_dir: Path, tmp_path: Path) -> None:
    # protoss (2), computer zerg (by name), Hard (by name, any case), Rush (2), Flat32, stargate
    argv, _, _ = launch(
        maps_dir, tmp_path / "last.json", "2", "zerg", "hard", "2", "Flat32", "2", ""
    )
    assert argv is not None
    assert argv[argv.index("--race") + 1] == "protoss"
    assert argv[argv.index("--difficulty") + 1] == "Hard"
    assert argv[argv.index("--ai-build") + 1] == "Rush"
    assert argv[argv.index("--map") + 1] == "Flat32"
    # answer 2 is the first build meant for protoss vs zerg (from the library, not a fixed key)
    second = build_options("protoss", "zerg", LIBRARY, CFG.default_builds())[1].value
    assert argv[argv.index("--build") + 1] == second
    picked = LIBRARY.find(second, "protoss")
    assert picked is not None and "zerg" in picked.vs


def test_a_wrong_answer_is_asked_again(maps_dir: Path, tmp_path: Path) -> None:
    answers = ("9", "orc", "3", "", "", "", "", "", "")
    argv, ask, said = launch(maps_dir, tmp_path / "last.json", *answers)
    assert argv is not None and argv[argv.index("--race") + 1] == "zerg"
    assert sum("is not in the list" in line for line in said) == 2
    assert len(ask.prompts) == 9


@pytest.mark.parametrize("answers", [("", "", "q"), ("",)])  # q, or the end of input (Ctrl+Z)
def test_quitting_starts_nothing(answers: tuple[str, ...], maps_dir: Path, tmp_path: Path) -> None:
    last = tmp_path / "last.json"
    argv, _, said = launch(maps_dir, last, *answers)
    assert argv is None and said[-1].strip() == "No game started."
    assert not last.exists()


def test_random_race_offers_only_the_matchups_build_or_none() -> None:
    defaults = CFG.default_builds()
    values = [o.value for o in build_options("random", "zerg", LIBRARY, defaults)]
    assert values == [DEFAULT_BUILD, NO_BUILD]


def test_a_team_modes_own_default_is_named_in_the_menu() -> None:
    """In 2v2 the "default" entry names the build a 2v2 game will follow (Steven, 2026-11-25:
    "when 2 v 2, and small map, should avoid create new base")."""
    defaults = {"protoss": {"zerg": "chargearchon", "2v2": "onebase"}, "terran": {"zerg": "3rax"}}
    team = build_options("protoss", "zerg", LIBRARY, defaults, mode="2v2")[0]
    assert team.value == DEFAULT_BUILD and team.note.startswith("the 2v2 default: onebase,")
    solo = build_options("protoss", "zerg", LIBRARY, defaults)[0]
    assert solo.note.startswith("the matchup's: chargearchon,")
    no_entry = build_options("terran", "zerg", LIBRARY, defaults, mode="2v2")[0]
    assert no_entry.note.startswith("the matchup's: 3rax,")


def test_build_options_put_the_matchups_first() -> None:
    defaults = CFG.default_builds()
    options = build_options("terran", "zerg", LIBRARY, defaults)
    values = [o.value for o in options]
    assert values[0] == DEFAULT_BUILD and defaults["terran"]["zerg"] in options[0].note
    assert values[-1] == NO_BUILD
    # a 1v1: only the builds meant for zerg (vs zerg, or vs any like 211; Steven, 2026-11-27);
    # read from the library, so adding builds (2026-11-23: 18 researched ones) keeps this true
    terran = LIBRARY.for_race("terran")
    meant = {b.key for b in terran if "zerg" in b.vs}
    assert {"3rax", "211"} <= meant and "111" not in meant  # 111 is vs protoss
    assert sorted(values[1:-1]) == sorted(meant)
    vs_random = build_options("zerg", "random", LIBRARY, defaults)
    assert defaults["zerg"]["random"] in vs_random[0].note  # zerg's random fallback
    configured = build_options("terran", "zerg", LIBRARY, {}, configured="my.yaml")
    assert configured[0].note == "your config's: my.yaml"


@pytest.mark.parametrize("race", ["terran", "protoss", "zerg"])
@pytest.mark.parametrize("vs", ["terran", "protoss", "zerg", "random"])
def test_a_1v1_lists_only_the_builds_meant_for_the_opponent(race: str, vs: str) -> None:
    """Steven, 2026-11-27: each build's `vs:` says which opponents it is for; a 1v1 lists
    those (a random opponent: the builds marked for random), after the matchup's build and
    before none. Every race the same way, from the files."""
    values = [o.value for o in build_options(race, vs, LIBRARY, CFG.default_builds())]
    assert values[0] == DEFAULT_BUILD and values[-1] == NO_BUILD
    mine = LIBRARY.for_race(race)
    assert sorted(values[1:-1]) == sorted(b.key for b in mine if vs in b.vs)
    assert values[1:-1], f"{race} has no build for vs {vs}"
    assert len(values) - 2 < len(mine)  # something was left out


def test_some_builds_per_matchup() -> None:
    """The files' own examples: hellbanshee is vs zerg, robo vs terran and random, roach vs
    protoss and random."""

    def keys(race: str, vs: str) -> list[str]:
        return [o.value for o in build_options(race, vs, LIBRARY, CFG.default_builds())]

    assert "hellbanshee" in keys("terran", "zerg")
    assert "hellbanshee" not in keys("terran", "protoss")
    assert "robo" in keys("protoss", "terran") and "robo" in keys("protoss", "random")
    assert "robo" not in keys("protoss", "zerg")
    assert "roach" in keys("zerg", "protoss") and "zvzmuta" not in keys("zerg", "protoss")
    assert "211" in keys("terran", "random") and "3rax" not in keys("terran", "random")


def test_a_team_game_lists_every_build() -> None:
    """2v2 is not filtered (Steven asked for 1v1): the builds meant for the first opponent
    first, then the others with whom they are for."""
    options = build_options("terran", "zerg", LIBRARY, CFG.default_builds(), mode="2v2")
    values = [o.value for o in options]
    terran = LIBRARY.for_race("terran")
    meant = [b.key for b in terran if "zerg" in b.vs]
    assert sorted(values[1:-1]) == sorted(b.key for b in terran)
    assert sorted(values[1 : 1 + len(meant)]) == sorted(meant)
    assert all("(for vs " in o.note for o in options[1 + len(meant) : -1])
    assert any("(for vs protoss)" in o.note for o in options if o.value == "111")


def test_a_build_that_is_not_listed_any_more_says_why() -> None:
    offered = [o.value for o in build_options("terran", "protoss", LIBRARY, {})]
    assert swapped_build("hellbanshee", offered, "terran", "protoss") == (
        "Build hellbanshee is not one for terran vs protoss: the matchup's build instead."
    )
    assert swapped_build("211", offered, "terran", "protoss") is None  # still listed
    for nothing in (DEFAULT_BUILD, NO_BUILD, None, 3):
        assert swapped_build(nothing, offered, "terran", "protoss") is None


def test_the_menu_says_why_the_last_games_build_gave_way(maps_dir: Path, tmp_path: Path) -> None:
    """The last game was terran vs zerg with hellbanshee; vs protoss it is not offered: the
    matchup's build is the default, and the menu says why."""
    last = tmp_path / "last.json"
    save_last(Choices("terran", "zerg", "Easy", "Rush", "Flat32", "hellbanshee"), last)
    argv, _, said = launch(maps_dir, last, "c", "", "protoss", "", "", "", "", "")
    assert argv is not None and "--build" not in argv  # the matchup's build
    note = "Build hellbanshee is not one for terran vs protoss: the matchup's build instead."
    assert any(note in line for line in said)
    kept, _, said = launch(maps_dir, last, "c", "", "zerg", "", "", "", "hellbanshee", "")
    assert kept is not None and kept[kept.index("--build") + 1] == "hellbanshee"
    assert not any("is not one for" in line for line in said)


# ---------------------------------------------------------------- remembered choices


def test_one_enter_plays_the_last_game_again(maps_dir: Path, tmp_path: Path) -> None:
    last = tmp_path / "last.json"
    first, _, _ = launch(maps_dir, last, "3", "1", "VeryHard", "Macro", "Empty128", "none", "")
    again, ask, said = launch(maps_dir, last, "")
    assert again == first and len(ask.prompts) == 1
    assert any(line.startswith("Last game: zerg vs terran VeryHard (Macro)") for line in said)
    assert first is not None and first[-2:] == ["--build", "none"]


def test_choose_again_starts_from_the_last_choices(maps_dir: Path, tmp_path: Path) -> None:
    last = tmp_path / "last.json"
    save_last(Choices("zerg", "protoss", "Hard", "Air", "Flat32", "roach"), last)
    argv, ask, said = launch(maps_dir, last, "c", "", "", "", "", "", "", "")
    assert len(ask.prompts) == 8
    assert argv is not None and argv[argv.index("--build") + 1] == "roach"
    assert "[Enter = 3 zerg]" in ask.prompts[1]
    assert any(" *" in line and "Flat32" in line for line in said)  # the default is marked


def test_a_last_game_that_cannot_be_played_asks(maps_dir: Path, tmp_path: Path) -> None:
    """Its map was removed, and its build is not one of the new race's: the defaults fall back
    and every question is asked."""
    last = tmp_path / "last.json"
    save_last(Choices("terran", "zerg", "Easy", "Rush", "GoneLE", "3rax"), last)
    argv, ask, _ = launch(maps_dir, last, "", "", "", "", "", "", "")
    assert len(ask.prompts) == 7 and argv is not None
    assert argv[argv.index("--map") + 1] == "Simple64"  # the config's map
    assert argv[argv.index("--difficulty") + 1] == "Easy"  # kept
    save_last(Choices("terran", "zerg", "Easy", "Rush", "Simple64", "3rax"), last)
    argv, ask, _ = launch(maps_dir, last, "c", "2", "", "", "", "", "", "")  # now protoss
    assert argv is not None and "--build" not in argv  # 3rax is terran's: back to the matchup's


def test_an_unreadable_last_file_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "last.json"
    assert load_last(path) == {}
    path.write_text("{not json", encoding="utf-8")
    assert load_last(path) == {}
    path.write_text("[1, 2]", encoding="utf-8")
    assert load_last(path) == {}


def test_no_maps_installed_keeps_the_configs_map(tmp_path: Path) -> None:
    argv, ask, said = launch(tmp_path / "Maps", tmp_path / "last.json", "", "", "", "", "", "")
    assert argv is not None and argv[argv.index("--map") + 1] == "Simple64"
    assert len(ask.prompts) == 6  # no map question
    assert any("No maps found" in line for line in said)


def test_the_command_line_quotes_paths_with_spaces() -> None:
    path = Path("C:/my configs/x.yaml")
    argv = Choices("terran", "zerg", "Medium", "RandomBuild", "Simple64").play_argv(path)
    assert command_line(argv).startswith("uv run copilot play --race terran --vs zerg")
    assert command_line(argv).endswith(f'--map Simple64 --config "{path}"')


# ---------------------------------------------------------------- copilot start -> play


def test_copilot_start_plays_what_was_chosen(
    maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[Any] = []
    real = launcher.run_launcher

    def menu(cfg: Any, config: Path | None = None, language: str | None = None) -> list[str] | None:
        ask = Answers("random", "protoss", "Harder", "Timing", "Flat32", "none", "")
        last = tmp_path / "last.json"
        return real(cfg, config, ask=ask, say=lambda _: None, maps_dir=maps_dir, last_path=last)

    def fake_game(cfg: Any, **kw: Any) -> Any:
        seen.append(cfg)
        return type("Outcome", (), {"error": None})()

    monkeypatch.setattr(launcher, "run_launcher", menu)
    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    assert cli.main(["start"]) == 0
    (cfg,) = seen
    assert cfg.game.race == "random" and cfg.game.map == "Flat32"
    assert cfg.game.opponent.race == "protoss" and cfg.game.opponent.difficulty == "Harder"
    assert cfg.game.opponent.ai_build == "Timing" and cfg.coach.build == "none"


def test_copilot_start_quit_plays_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    def never(*_: Any, **__: Any) -> Any:
        raise AssertionError("no game may start")

    monkeypatch.setattr(launcher, "run_launcher", lambda cfg, config=None, language=None: None)
    monkeypatch.setattr(runner, "run_copilot_game", never)
    assert cli.main(["start"]) == 0


# ---------------------------------------------------------------- the assists


def test_the_assists_are_changed_kept_and_reset(maps_dir: Path, tmp_path: Path) -> None:
    from copilot.assists import catalog

    last = tmp_path / "last.json"
    terran = [a.id for a in catalog(CFG).for_race("terran")]
    join = str(terran.index("auto_join") + 1)
    answers = ("", "", "", "", "", "", "c", "gas maybe", "99 off", "gas off", f"{join} off", "", "")
    argv, ask, said = launch(maps_dir, last, *answers)
    assert argv is not None and argv[-4:] == [
        "--assist",
        "auto_join=off",
        "--assist",
        "auto_gas=off",
    ]
    assert any("auto_gas takes off | remind | auto" in line for line in said)
    assert any("'99' is not in the list" in line for line in said)
    assert any(line.startswith(" *") and "auto_gas" in line and " off " in line for line in said)
    assert any("Assists: auto_join off, auto_gas off" in line for line in said)
    assert json.loads(last.read_text(encoding="utf-8"))["assists"] == {
        "auto_gas": "off",
        "auto_join": "off",
    }
    again, ask, said = launch(maps_dir, last, "")  # one Enter: the same game, the same assists
    assert again == argv and len(ask.prompts) == 1
    assert any("assists: auto_join off, auto_gas off" in line for line in said)
    reset, _, _ = launch(maps_dir, last, "c", "", "", "", "", "", "", "d", "")
    assert reset is not None and "--assist" not in reset
    assert json.loads(last.read_text(encoding="utf-8"))["assists"] == {}


def test_the_group_numbers_in_the_menu(maps_dir: Path, tmp_path: Path) -> None:
    """auto_group's numbers (Steven, 2026-11-29): rows like the switches, "0-8" their values,
    a note that 9 is the copilot's; a group another number has is refused (and says which);
    kept in runs/start-last.json and played as --assist army_group=3."""
    last = tmp_path / "last.json"
    answers = (
        *("", "", "", "", "", "", "c"),
        "army_group 9",  # the copilot's
        "army_group 1",  # exclude_group's
        "exclude_group none",
        "army_group 1",  # free now
        "buildings_group 1",  # army_group's now
        "",
        "",
    )
    argv, _, said = launch(maps_dir, last, *answers)
    assert argv is not None and argv[-4:] == [
        "--assist",
        "army_group=1",
        "--assist",
        "exclude_group=none",
    ]
    row = next(line for line in said if "army_group" in line and "0-8" in line)
    assert row.split()[1:4] == ["army_group", "2", "0-8"]  # before the change
    assert any("exclude_group" in line and "0-8|none" in line for line in said)
    assert any("9 is the copilot's" in line for line in said)
    assert any("army_group takes 0-8" in line for line in said)
    assert any("exclude_group is group 1 already" in line for line in said)
    assert any("army_group is group 1 already" in line for line in said)
    saved = json.loads(last.read_text(encoding="utf-8"))["assists"]
    assert saved == {"army_group": "1", "exclude_group": "none"}
    again, ask, _ = launch(maps_dir, last, "")  # one Enter: the same game, the same groups
    assert again == argv and len(ask.prompts) == 1


def test_remembered_group_numbers_that_clash_are_dropped(tmp_path: Path) -> None:
    """A last game's numbers that share a group with the config's (the config changed
    since): all three back to the config's; its switches are kept."""
    from copilot.assists import catalog

    assists = catalog(CFG)
    last = {"assists": {"army_group": "4", "auto_gas": "off"}}  # buildings_group is 4
    assert launcher.remembered_assists(last, assists) == (("auto_gas", "off"),)
    last = {"assists": {"army_group": "4", "buildings_group": "5", "exclude_group": "none"}}
    assert dict(launcher.remembered_assists(last, assists)) == last["assists"]
    path = tmp_path / "last.json"  # and as start-last.json keeps them
    path.write_text(json.dumps(last), encoding="utf-8")
    assert launcher.load_last(path)["assists"] == last["assists"]


def test_the_menu_shows_each_assists_chat_word_and_name(
    maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each row: its chat word (!stim) and, on a console that can show it, its Chinese name
    (deviation 190); piped (cp1252) the menu stays ASCII. The coach's rules are rows too."""
    from copilot.assists import catalog

    assists = catalog(CFG, "zh").by_id()  # the Chinese names
    stim = launcher.assist_row(assists["auto_stim"], "terran", "auto", 17, 16, names=True)
    assert stim.split() == [
        "17",
        "auto_stim",
        "auto",
        "off|remind|auto",
        "!stim",
        "自动兴奋剂",
        "(terran",
        "only)",
    ]
    plan = launcher.assist_row(assists["plan"], "terran", "off", 30, 16, names=False)
    assert plan.split() == ["*30", "plan", "off", "off|on", "!plan"] and plan.isascii()
    answers = ("", "", "", "", "", "", "c", "", "")
    _, _, said = launch(maps_dir, tmp_path / "last.json", *answers)
    rows = [line for line in said if "off|on" in line or "off|remind|auto" in line]
    assert all(line.isascii() for line in rows)  # pytest's stdout is not a console
    assert any("!afford" in line and "build_afford" in line for line in rows)
    assert any("production_more" in line for line in rows)  # a Terran game: it has it
    # Chinese, on a console that shows it: the menu and the names (the config's language)
    monkeypatch.setattr(launcher, "console_shows_chinese", lambda: True)
    _, _, said = launch(maps_dir, tmp_path / "again.json", *answers, cfg=config())
    assert any("!gasmore" in line and "再造气矿" in line for line in said)
    assert any(line.startswith("选 1-") for line in said) is False  # prompts go to ask
    assert "教练的开局（terran 打 zerg）：" in said


# ---------------------------------------------------------------- team games (2026-11-25)


def team_maps(maps_dir: Path, monkeypatch: pytest.MonkeyPatch, starts: int = 4) -> None:
    """Maps/Teams with a 2v2 map (and a 3v3 one that has too few start locations); the start
    locations come from `starts`, not the (empty) files."""
    touch(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    touch(maps_dir / "Teams" / "Flat64_3v3.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: starts)


def test_each_mode_has_its_maps(maps_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    team_maps(maps_dir, monkeypatch)
    maps = installed_maps(maps_dir)
    one = [m.name for m in maps_for_mode(maps, "1v1")]
    assert one == ["Simple64", "Loose", "Empty128", "Flat32"]  # no team map in a 1v1
    assert [m.name for m in maps_for_mode(maps, "2v2")] == ["Flat64_2v2"]
    assert maps_for_mode(maps, "3v3") == []  # 4 start locations: 3v3 needs 6
    assert available_modes(maps) == {"1v1": True, "2v2": True, "3v3": False, "4v4": False}
    six = maps_for_mode(maps, "3v3", starts=lambda entry: 6)
    assert [m.name for m in six] == ["Flat64_3v3"]
    loose = MapEntry("Flat64_2v2", "Melee")  # a _2v2 name outside Maps/Teams: a 1v1 map
    assert maps_for_mode([loose], "1v1") == [loose] and maps_for_mode([loose], "2v2") == []
    assert available_modes([]) == {"1v1": True, "2v2": False, "3v3": False, "4v4": False}


def test_the_command_in_every_mode() -> None:
    one = Choices("terran", "zerg", "Hard", "Rush", "Simple64")
    assert one.play_argv()[:3] == ["play", "--race", "terran"] and "--mode" not in one.play_argv()
    two = Choices(
        "terran",
        "zerg",
        "Hard",
        "Rush",
        "Flat64_2v2",
        "3rax",
        mode="2v2",
        allies=(Slot("protoss", "Medium", "Macro"), DEFAULT_ALLY, DEFAULT_ALLY),
        more_opponents=(Slot("random", "Easy", "Air"), DEFAULT_OPPONENT, DEFAULT_OPPONENT),
    )
    assert two.play_argv() == [
        "play",
        "--mode",
        "2v2",
        "--race",
        "terran",
        "--ally",
        "protoss:Medium:Macro",
        "--vs",
        "zerg:Hard:Rush,random:Easy:Air",  # the first opponent first
        "--map",
        "Flat64_2v2",
        "--build",
        "3rax",
    ]
    assert two.describe().startswith(
        "2v2: terran with protoss Medium (Macro) vs zerg Hard (Rush), random Easy (Air) "
        "on Flat64_2v2"
    )
    three = Choices("zerg", "terran", "Medium", "Macro", "X_3v3", mode="3v3")
    argv = three.play_argv()
    assert argv[argv.index("--ally") + 1] == ",".join([DEFAULT_ALLY.spec()] * 2)
    assert argv[argv.index("--vs") + 1].count(",") == 2  # three opponents


def test_an_old_saved_file_is_a_1v1(
    maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file from before team games (no mode, no team players) plays its 1v1 again."""
    team_maps(maps_dir, monkeypatch)
    last = tmp_path / "last.json"
    old = {"race": "zerg", "vs": "protoss", "difficulty": "Hard", "ai_build": "Air"}
    last.write_text(json.dumps({**old, "map": "Flat32", "build": "default"}), encoding="utf-8")
    first = initial_choices(CFG, installed_maps(maps_dir), LIBRARY, load_last(last))
    assert first.mode == "1v1" and first.map == "Flat32" and first.allies[0] == DEFAULT_ALLY
    argv, ask, _ = launch(maps_dir, last, "")  # the quick replay is still offered
    assert ask.prompts[0].startswith("Enter = play it again") and argv is not None
    assert argv[:5] == ["play", "--race", "zerg", "--vs", "protoss"]


def test_a_2v2_from_the_menu_and_again(
    maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a team map the mode comes first (3v3 without its map: not offered); each computer
    player's three questions; only the mode's maps; all remembered for the next time."""
    team_maps(maps_dir, monkeypatch)
    last = tmp_path / "last.json"
    answers = [
        "2v2",  # mode
        "terran",  # your race
        "protoss", "Harder", "Macro",  # your ally
        "zerg", "Hard", "Rush",  # opponent 1 (the build's matchup)
        "random", "Easy", "Air",  # opponent 2
        "",  # map: the 2v2 one
        "",  # build: the matchup's
        "",  # assists
    ]  # fmt: skip
    argv, ask, said = launch(maps_dir, last, *answers)
    assert argv is not None
    assert argv[:9] == [
        "play", "--mode", "2v2", "--race", "terran", "--ally", "protoss:Harder:Macro",
        "--vs", "zerg:Hard:Rush,random:Easy:Air",
    ]  # fmt: skip
    assert argv[argv.index("--map") + 1] == "Flat64_2v2"
    assert any("3v3, 4v4: no team map yet" in line for line in said)
    assert any("start locations are random" in line for line in said)
    assert any("Flat64_2v2" in line for line in said) and not any(
        line.strip().startswith("2  Simple64") for line in said
    )
    saved = json.loads(last.read_text(encoding="utf-8"))
    assert saved["mode"] == "2v2" and saved["allies"][0] == asdict(
        Slot("protoss", "Harder", "Macro")
    )
    again, ask, _ = launch(maps_dir, last, "")  # one Enter: the same 2v2
    assert again == argv and ask.prompts[0].startswith("Enter = play it again")


def test_without_a_team_map_the_menu_is_as_before(
    maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No team map: no mode question, and a remembered 2v2 falls back to a 1v1."""
    last = tmp_path / "last.json"
    save_last(Choices("terran", "zerg", "Hard", "Rush", "Flat64_2v2", mode="2v2"), last)
    first = initial_choices(CFG, installed_maps(maps_dir), LIBRARY, load_last(last))
    assert first.mode == "1v1" and first.map == "Simple64"
    _, ask, _ = launch(maps_dir, last, *[""] * 8)
    assert not any("Mode" in prompt for prompt in ask.prompts)


def test_a_team_mode_names_its_own_default_build() -> None:
    """default_builds: {2v2: KEY} (config/races/<race>.yaml) is the 2v2 default; without one,
    the matchup's against the first opponent, as in a 1v1."""
    defaults = {"terran": {"zerg": "3rax", "random": "211", "2v2": "2v2rax"}}
    two = build_options("terran", "zerg", LIBRARY, defaults, mode="2v2")[0]
    assert two.value == DEFAULT_BUILD and two.note.startswith("the 2v2 default: 2v2rax, ")
    one = build_options("terran", "zerg", LIBRARY, defaults)[0]
    assert one.note.startswith("the matchup's: 3rax, ")
    plain = {"terran": {"zerg": "3rax"}}
    fallback = build_options("terran", "zerg", LIBRARY, plain, mode="2v2")[0]
    assert fallback.note.startswith("the matchup's: 3rax, ")


# ---------------------------------------------------------------- two languages (2026-11-27)


def launch_in(
    maps_dir: Path, last: Path, shows: bool, *answers: str, language: str | None = None
) -> tuple[list[str] | None, Answers, list[str]]:
    """The menu with the default config (zh) on a console that can (or cannot) show Chinese."""
    ask, said = Answers(*answers), list[str]()
    argv = run_launcher(
        config(),
        ask=ask,
        say=said.append,
        maps_dir=maps_dir,
        last_path=last,
        library=LIBRARY,
        language=language,
        shows_chinese=lambda: shows,
    )
    return argv, ask, said


def test_the_menu_in_chinese(maps_dir: Path, tmp_path: Path) -> None:
    last = tmp_path / "last.json"
    argv, ask, said = launch_in(maps_dir, last, True, "", "", "", "", "", "", "")
    assert said[0].startswith("SC2 Copilot：和电脑打一局")
    assert ask.prompts[0] == "选 1-4 或输入名字 [回车 = 1 terran]："
    assert "你的种族：" in said and "教练的开局（terran 打 zerg）：" in said
    assert any("早期全力进攻" in line for line in said)  # the notes
    assert any("人族打虫族" in line for line in said)  # the builds' Chinese descriptions
    assert argv is not None and argv[argv.index("--lang") + 1] == "zh"
    assert said[-1].startswith("等于命令：uv run copilot play")
    assert json.loads(last.read_text(encoding="utf-8"))["language"] == "zh"


def test_a_console_without_chinese_shows_the_menu_in_english(
    maps_dir: Path, tmp_path: Path
) -> None:
    """Chinese chosen, the console cannot show it (Consolas; piped): the menu in English with
    a note, the game still in Chinese."""
    argv, ask, said = launch_in(maps_dir, tmp_path / "last.json", False, *[""] * 7)
    assert said[0].startswith("SC2 Copilot: a game against the computer")
    assert any(line.startswith("(The menu is in English") for line in said)
    assert ask.prompts[0].startswith("Choose 1-4")
    assert all(line.isascii() for line in said)
    assert argv is not None and argv[argv.index("--lang") + 1] == "zh"


def test_start_lang_chooses_the_language(maps_dir: Path, tmp_path: Path) -> None:
    last = tmp_path / "last.json"
    argv, _, said = launch_in(maps_dir, last, True, *[""] * 7, language="en")
    assert said[0].startswith("SC2 Copilot: a game against the computer")
    assert argv is not None and argv[argv.index("--lang") + 1] == "en"
    again, ask, said = launch_in(maps_dir, last, True, "")  # remembered: one Enter
    assert again == argv and ask.prompts == ["Enter = play it again, c = choose again, q = quit: "]


def test_console_shows_chinese() -> None:
    import io

    from copilot import ui_text

    class Console(io.StringIO):
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

    assert not ui_text.console_shows_chinese(io.StringIO())  # piped
    piped = type("Piped", (Console,), {"isatty": lambda self: False})()
    assert not ui_text.console_shows_chinese(piped)
    cp1252 = type("Old", (Console,), {"encoding": "cp1252"})()
    assert not ui_text.console_shows_chinese(cp1252)
    with pytest.MonkeyPatch.context() as m:
        m.setattr(ui_text.sys, "platform", "win32")
        m.delenv("WT_SESSION", raising=False)
        m.setattr(ui_text, "console_font", lambda: "Consolas")
        assert not ui_text.console_shows_chinese(Console())
        m.setattr(ui_text, "console_font", lambda: "NSimSun")
        assert ui_text.console_shows_chinese(Console())
        m.setattr(ui_text, "console_font", lambda: None)
        m.setenv("WT_SESSION", "1")  # Windows Terminal finds a font itself
        assert ui_text.console_shows_chinese(Console())


def test_start_cmd_s_window_gets_a_chinese_font(monkeypatch: pytest.MonkeyPatch) -> None:
    """start.cmd (2026-11-30) sets SC2_COPILOT_OWN_CONSOLE: its window's Consolas becomes
    NSimSun, so the menu is Chinese; a console the user opened, Windows Terminal, a pipe or a
    font that already draws Chinese is left as it is. The real switch: start.cmd, by hand."""
    import io

    from copilot import ui_text

    class Console(io.StringIO):
        encoding = "utf-8"

        def isatty(self) -> bool:
            return True

    font = ["Consolas"]
    switched: list[str] = []

    def set_font(face: str) -> bool:
        switched.append(face)
        font[0] = face
        return True

    monkeypatch.setattr(ui_text.sys, "platform", "win32")
    monkeypatch.delenv("WT_SESSION", raising=False)
    monkeypatch.delenv(ui_text.OWN_CONSOLE_ENV, raising=False)
    monkeypatch.setattr(ui_text, "console_font", lambda: font[0])
    monkeypatch.setattr(ui_text, "set_console_font", set_font)
    assert not ui_text.use_chinese_console_font(Console())  # not start.cmd's window
    monkeypatch.setenv(ui_text.OWN_CONSOLE_ENV, "1")
    assert not ui_text.use_chinese_console_font(io.StringIO())  # piped
    monkeypatch.setenv("WT_SESSION", "1")
    assert not ui_text.use_chinese_console_font(Console())  # Windows Terminal
    monkeypatch.delenv("WT_SESSION")
    assert switched == [] and not ui_text.console_shows_chinese(Console())
    assert ui_text.use_chinese_console_font(Console())
    assert switched == ["NSimSun"] and ui_text.console_shows_chinese(Console())
    assert not ui_text.use_chinese_console_font(Console())  # it has one now
    assert switched == ["NSimSun"]
    monkeypatch.setattr(ui_text.sys, "platform", "linux")
    font[0] = "Consolas"
    assert not ui_text.use_chinese_console_font(Console())


def test_start_cmd_marks_its_window_as_the_menu_s_own() -> None:
    text = (launcher.REPO_ROOT / "start.cmd").read_bytes()
    assert b'set "SC2_COPILOT_OWN_CONSOLE=1"' in text
    assert text.index(b"SC2_COPILOT_OWN_CONSOLE") < text.index(b'"%UV%" run copilot start')
    assert b"\r\n" in text and b"\n" not in text.replace(b"\r\n", b"")  # cmd.exe needs CRLF
