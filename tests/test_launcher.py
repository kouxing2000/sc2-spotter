"""The choices of a game (copilot/launcher.py) that the start window (copilot/gui.py) offers:
the installed maps (by base map, deviation 352), the builds offered, the remembered choices,
team lineups (what the side cards' + and x do) and the `copilot play` command they make. The
console menu (`copilot start`) is gone (Steven, 2026-11-30: "we don't need command start
option"); the window's own tests: tests/test_gui.py. No SC2."""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest
from fakes import config
from sc2.data import AIBuild, Difficulty

from copilot import launcher
from copilot import main as cli
from copilot.coach.library import load_library
from copilot.launcher import (
    DEFAULT_ALLY,
    DEFAULT_BUILD,
    DEFAULT_OPPONENT,
    LINEUPS,
    MAX_OURS,
    NO_BUILD,
    NO_MAP,
    OURS_FULL,
    Choices,
    MapEntry,
    Slot,
    Step,
    available_modes,
    build_options,
    command_line,
    initial_choices,
    installed_maps,
    is_teammate_version,
    is_test_map,
    lineup_step,
    load_last,
    map_atlas,
    map_base,
    map_defaults,
    maps_for_mode,
    save_last,
    swapped_build,
)
from copilot.preflight import find_map
from copilot.ui_text import system_language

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
    """Rule 3: the window's and the help's names are the installed burnysc2's enum members."""
    assert tuple(Difficulty.__members__) == launcher.DIFFICULTIES
    assert tuple(AIBuild.__members__) == launcher.AI_BUILDS
    assert launcher.DIFFICULTIES[:3] == ("VeryEasy", "Easy", "Medium")
    assert set(launcher.AI_BUILDS) == {"RandomBuild", "Rush", "Timing", "Power", "Macro", "Air"}
    for name in launcher.DIFFICULTIES:
        assert name in cli.DIFFICULTY_HELP
    for name in launcher.AI_BUILDS:
        assert name in cli.AI_BUILD_HELP


# ---------------------------------------------------------------- the builds offered


def test_random_race_offers_only_the_matchups_build_or_none() -> None:
    defaults = CFG.default_builds()
    values = [o.value for o in build_options("random", "zerg", LIBRARY, defaults)]
    assert values == [DEFAULT_BUILD, NO_BUILD]


def test_a_team_modes_own_default_is_named_in_the_list() -> None:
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


# ---------------------------------------------------------------- the first start's language


@pytest.mark.parametrize(
    ("langid", "language"),
    [
        (0x0804, "zh"),  # zh-CN
        (0x0404, "zh"),  # zh-TW
        (0x0C04, "zh"),  # zh-HK
        (0x0409, "en"),  # en-US
        (0x0411, "en"),  # ja-JP: not Chinese, English
    ],
)
def test_the_system_language_is_windows_display_language(langid: int, language: str) -> None:
    assert system_language(lambda: langid) == language


def test_the_system_language_is_unknown_when_windows_cannot_say() -> None:
    def broken() -> int:
        raise OSError("no kernel32")

    assert system_language(broken) is None


def test_a_first_start_opens_in_windows_language(
    maps_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing remembered and no --lang: Windows' display language (2026-12-03, before the
    open-source release: a first start opened in Chinese for everyone). A remembered language
    and --lang still win."""
    maps = installed_maps(maps_dir)
    monkeypatch.setattr(launcher, "system_language", lambda: "en")
    assert initial_choices(CFG, maps, LIBRARY, {}).language == "en"
    assert initial_choices(CFG, maps, LIBRARY, {"language": "zh"}).language == "zh"
    assert initial_choices(CFG, maps, LIBRARY, {}, language="zh").language == "zh"
    monkeypatch.setattr(launcher, "system_language", lambda: "zh")
    assert initial_choices(CFG, maps, LIBRARY, {}).language == "zh"
    assert initial_choices(CFG, maps, LIBRARY, {"language": "en"}).language == "en"
    monkeypatch.setattr(launcher, "system_language", lambda: None)  # cannot tell: the config's
    assert initial_choices(CFG, maps, LIBRARY, {}).language == CFG.game.language


# ---------------------------------------------------------------- remembered choices


def test_the_configs_choices_and_what_is_remembered(maps_dir: Path, tmp_path: Path) -> None:
    """Nothing remembered: the config's choices; the matchup's build plays without --build, the
    language always goes on. runs/start-last.json keeps them, and they come back."""
    first = initial_choices(CFG, installed_maps(maps_dir), LIBRARY, {})
    argv = first.play_argv()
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
        "--display",
        "sc2",  # SC2's own setting (game.display_mode), always on as the language is
        "--screen",
        "sc2",  # where SC2 keeps its window (game.screen), the same
        "--lang",
        "en",
    ]
    assert command_line(argv).startswith("uv run copilot play --race terran")
    last = tmp_path / "runs" / "start-last.json"
    save_last(first, last)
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
        "language": "en",  # the coach's and the window's (the config's here)
        "display": "sc2",  # how SC2 opens (the config's here)
        "screen": "sc2",  # on which monitor (the config's here)
        "teammate": False,  # a 2v2's ally is the Computer (deviation 346)
    }
    assert initial_choices(CFG, installed_maps(maps_dir), LIBRARY, load_last(last)) == first


def test_a_last_game_that_cannot_be_played_falls_back(maps_dir: Path, tmp_path: Path) -> None:
    """Its map was removed: the config's map, the rest kept; its build is not one of the
    race's: the matchup's build."""
    last = tmp_path / "last.json"
    maps = installed_maps(maps_dir)
    save_last(Choices("terran", "zerg", "Easy", "Rush", "GoneLE", "3rax"), last)
    first = initial_choices(CFG, maps, LIBRARY, load_last(last))
    assert (first.map, first.difficulty, first.build) == ("Simple64", "Easy", "3rax")
    save_last(Choices("protoss", "zerg", "Easy", "Rush", "Simple64", "3rax"), last)
    assert initial_choices(CFG, maps, LIBRARY, load_last(last)).build == DEFAULT_BUILD


def test_an_unreadable_last_file_is_ignored(tmp_path: Path) -> None:
    path = tmp_path / "last.json"
    assert load_last(path) == {}
    path.write_text("{not json", encoding="utf-8")
    assert load_last(path) == {}
    path.write_text("[1, 2]", encoding="utf-8")
    assert load_last(path) == {}


def test_the_windows_own_settings_outlive_a_game(tmp_path: Path) -> None:
    """The race cards' EMBLEMS (and the language) are kept at once; a game saved afterwards
    keeps the emblems as they were, its own choices replaced; an old file has none."""
    from copilot.launcher import DRAWN, EMBLEMS, remember, remember_language

    path = tmp_path / "runs" / "start-last.json"
    save_last(Choices("protoss", "terran", "Hard", "Air", "Simple64", language="en"), path)
    assert EMBLEMS not in load_last(path)  # from before the switch: the window's default
    remember(EMBLEMS, DRAWN, path)
    remember_language("zh", path)
    saved = load_last(path)
    assert (saved[EMBLEMS], saved["language"], saved["race"]) == (DRAWN, "zh", "protoss")
    save_last(Choices("zerg", "zerg", "Easy", "Rush", "Simple64", language="en"), path)
    saved = load_last(path)
    assert (saved[EMBLEMS], saved["language"], saved["race"]) == (DRAWN, "en", "zerg")
    path.write_text("{not json", encoding="utf-8")  # unreadable: written anew
    remember(EMBLEMS, DRAWN, path)
    assert json.loads(path.read_text(encoding="utf-8")) == {EMBLEMS: DRAWN}


def test_no_maps_installed_keeps_the_configs_map() -> None:
    assert initial_choices(CFG, [], LIBRARY, {}).map == "Simple64"


def test_the_command_line_quotes_paths_with_spaces() -> None:
    path = Path("C:/my configs/x.yaml")
    argv = Choices("terran", "zerg", "Medium", "RandomBuild", "Simple64").play_argv(path)
    assert command_line(argv).startswith("uv run copilot play --race terran --vs zerg")
    assert command_line(argv).endswith(f'--map Simple64 --config "{path}"')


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


def test_a_remembered_f9_scout_key_is_dropped() -> None:
    """F9 alone is no scout key any more (deviation 214), nor Ctrl+F9 (SC2 opens its panel for
    it too; deviation 217): a remembered scout_key=f9 or ctrl+f9 is left out, so the game
    starts on the default, ctrl+e; f13 and off are still kept."""
    from copilot.assists import catalog

    assists = catalog(CFG)
    for gone in ("f9", "ctrl+f9"):
        last = {"assists": {"scout_key": gone, "auto_gas": "off"}}
        assert launcher.remembered_assists(last, assists) == (("auto_gas", "off"),)
    for kept in ("f13", "off", "ctrl+e"):
        last = {"assists": {"scout_key": kept}}
        assert launcher.remembered_assists(last, assists) == (("scout_key", kept),)


# ---------------------------------------------------------------- team games (2026-11-25)


def team_maps(maps_dir: Path, monkeypatch: pytest.MonkeyPatch, starts: int = 4) -> None:
    """Maps/Teams with a 2v2 map (and a 3v3 one that has too few start locations); the start
    locations come from `starts`, not the (empty) files."""
    touch(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    touch(maps_dir / "Teams" / "Flat64_3v3.SC2Map")
    touch(maps_dir / "Teams" / "Flat64_1v3.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: starts)


def test_each_mode_has_its_maps(maps_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    team_maps(maps_dir, monkeypatch)
    maps = installed_maps(maps_dir)
    one = [m.name for m in maps_for_mode(maps, "1v1")]
    assert one == ["Simple64", "Loose", "Empty128", "Flat32"]  # no team map in a 1v1
    assert [m.name for m in maps_for_mode(maps, "2v2")] == ["Flat64_2v2"]
    assert maps_for_mode(maps, "3v3") == []  # 4 start locations: 3v3 needs 6
    assert [m.name for m in maps_for_mode(maps, "1v3")] == ["Flat64_1v3"]  # deviation 302
    assert available_modes(maps) == {
        "1v1": True,
        "1v2": False,  # a 1v3 map is not a 1v2 one: its script makes players 2-4 allies
        "1v3": True,
        "2v2": True,
        "2v3": False,  # deviation 330: an eight-start map (no _2v3 map here)
        "2v4": False,
        "3v3": False,
        "4v4": False,
    }
    six = maps_for_mode(maps, "3v3", starts=lambda entry: 6)
    assert [m.name for m in six] == ["Flat64_3v3"]
    loose = MapEntry("Flat64_2v2", "Melee")  # a _2v2 name outside Maps/Teams: a 1v1 map
    assert maps_for_mode([loose], "1v1") == [loose] and maps_for_mode([loose], "2v2") == []
    assert available_modes([]) == {
        "1v1": True,
        "1v2": False,
        "1v3": False,
        "2v2": False,
        "2v3": False,
        "2v4": False,
        "3v3": False,
        "4v4": False,
    }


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
    alone = Choices(  # deviation 302: you alone, the allies remembered but not used
        "protoss",
        "zerg",
        "Harder",
        "Power",
        "Flat64_1v3",
        "masscarrier",
        mode="1v3",
        allies=(Slot("terran", "Hard", "Macro"), DEFAULT_ALLY, DEFAULT_ALLY),
        more_opponents=(Slot("terran", "Hard", "Air"), Slot("protoss", "Easy", "Macro")),
    )
    assert alone.team_allies() == ()
    assert alone.play_argv() == [
        "play",
        "--mode",
        "1v3",
        "--race",
        "protoss",
        "--vs",
        "zerg:Harder:Power,terran:Hard:Air,protoss:Easy:Macro",
        "--map",
        "Flat64_1v3",
        "--build",
        "masscarrier",
    ]
    assert alone.describe().startswith(
        "1v3: protoss alone vs zerg Harder (Power), terran Hard (Air), protoss Easy (Macro) "
        "on Flat64_1v3"
    )
    two = replace(alone, mode="1v2", map="Flat64_1v2")
    assert two.play_argv()[two.play_argv().index("--vs") + 1] == "zerg:Harder:Power,terran:Hard:Air"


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
    assert first.play_argv()[:5] == ["play", "--race", "zerg", "--vs", "protoss"]


def test_a_remembered_2v2_is_kept_with_its_map(
    maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 2v2 with its team players comes back as it was, on the mode's map."""
    team_maps(maps_dir, monkeypatch)
    last = tmp_path / "last.json"
    two = Choices(
        "terran",
        "zerg",
        "Hard",
        "Rush",
        "Flat64_2v2",
        mode="2v2",
        allies=(Slot("protoss", "Harder", "Macro"), DEFAULT_ALLY, DEFAULT_ALLY),
        more_opponents=(Slot("random", "Easy", "Air"), DEFAULT_OPPONENT, DEFAULT_OPPONENT),
    )
    save_last(two, last)
    saved = json.loads(last.read_text(encoding="utf-8"))
    assert saved["mode"] == "2v2" and saved["allies"][0] == asdict(two.allies[0])
    again = initial_choices(CFG, installed_maps(maps_dir), LIBRARY, load_last(last))
    assert again.play_argv()[:9] == [
        "play", "--mode", "2v2", "--race", "terran", "--ally", "protoss:Harder:Macro",
        "--vs", "zerg:Hard:Rush,random:Easy:Air",
    ]  # fmt: skip


def test_without_a_team_map_a_remembered_2v2_is_a_1v1(maps_dir: Path, tmp_path: Path) -> None:
    last = tmp_path / "last.json"
    save_last(Choices("terran", "zerg", "Hard", "Rush", "Flat64_2v2", mode="2v2"), last)
    first = initial_choices(CFG, installed_maps(maps_dir), LIBRARY, load_last(last))
    assert first.mode == "1v1" and first.map == "Simple64"


# ---------------------------------------------------------------- the side cards' lineups (352)

# Steven's installed maps (2026-12-16), by name: each base map's plain version (a 1v1) and its
# team versions in Maps/Teams
INSTALLED = [
    MapEntry("Simple64", "Melee"),
    MapEntry("Flat64", "Melee"),
    MapEntry("FearandFaithLE", "Ladder2026-2v2"),
    MapEntry("Slowdive", "Ladder2026-4v4"),
    *(MapEntry(f"FearandFaithLE_{m}", "Teams") for m in ("1v2", "1v3", "2v2", "2v2_teammate")),
    *(MapEntry(f"Flat64_{m}", "Teams") for m in ("1v2", "1v3", "2v2", "2v2_teammate")),
    MapEntry("Flat96_1v2", "Teams"),
    MapEntry("Slowdive_2v3", "Teams"),
    MapEntry("Slowdive_2v4", "Teams"),
]
DEFAULTS = map_defaults(CFG)  # game.team_maps and game.map


def atlas_of(maps: list[MapEntry] = INSTALLED) -> launcher.Atlas:
    return map_atlas(maps, starts=lambda entry: 8)


def test_the_lineups_the_window_makes() -> None:
    """Our side two at most for now (Steven, 2026-12-16: no 3v3 or 4v4), the enemies as many
    as TEAM_SIDES has with that side: three alone, four with a teammate."""
    assert MAX_OURS == 2
    assert LINEUPS == ("1v1", "1v2", "1v3", "2v2", "2v3", "2v4")
    assert DEFAULTS["1v1"] == "Simple64" and DEFAULTS["2v4"] == "Slowdive_2v4"


def test_a_file_is_a_version_of_its_base_map() -> None:
    assert map_base(MapEntry("FearandFaithLE_2v2_teammate", "Teams")) == "FearandFaithLE"
    assert map_base(MapEntry("Slowdive_2v4", "Teams")) == "Slowdive"
    assert map_base(MapEntry("FearandFaithLE", "Ladder2026-2v2")) == "FearandFaithLE"
    assert map_base(MapEntry("Flat64_2v2", "Melee")) == "Flat64_2v2"  # not in Teams: its own
    assert is_teammate_version(MapEntry("Flat64_2v2_teammate", "Teams"))
    assert not is_teammate_version(MapEntry("Flat64_2v2", "Teams"))
    assert not is_teammate_version(MapEntry("my_teammate", "Melee"))
    # a teammate version is no 1v1 map (before deviation 352 the window listed them)
    ones = [m.name for m in maps_for_mode(INSTALLED, "1v1")]
    assert ones == ["Simple64", "Flat64", "FearandFaithLE", "Slowdive"]


def test_the_maps_by_base_map() -> None:
    """One group a base map with the lineups it has; each lineup's list only the base maps
    that have it (a 2v2 with the teammate: those with a teammate version); the file of a
    lineup is what --map names."""
    atlas = atlas_of()
    fear = atlas.groups["FearandFaithLE"]
    assert fear.lineups() == ("1v1", "1v2", "1v3", "2v2")
    assert fear.file("2v2").name == "FearandFaithLE_2v2"  # type: ignore[union-attr]
    assert fear.file("2v2", teammate=True).name == "FearandFaithLE_2v2_teammate"  # type: ignore[union-attr]
    assert fear.file("2v3") is None
    assert atlas.groups["Slowdive"].lineups() == ("1v1", "2v3", "2v4")
    assert "Flat96" not in atlas.groups  # open ground, not one you can hold alone (deviation 315)
    assert [g.base for g in atlas.for_lineup("2v4")] == ["Slowdive"]
    assert [g.base for g in atlas.for_lineup("2v2", True)] == ["FearandFaithLE", "Flat64"]
    without = [m for m in INSTALLED if m.name != "Flat64_2v2_teammate"]
    assert [g.base for g in atlas_of(without).for_lineup("2v2", True)] == ["FearandFaithLE"]
    assert atlas.group_of("Flat64_2v2_teammate") is atlas.groups["Flat64"]
    assert atlas.group_of("Nowhere") is None and atlas.group_of(None) is None
    assert not atlas.playable("3v3") and atlas.playable("2v3")
    # the nearest map for a lineup: the chosen one, else the lineup's default, else its first
    assert atlas.nearest("2v2", False, "Flat64", DEFAULTS.get("2v2")).base == "Flat64"  # type: ignore[union-attr]
    assert atlas.nearest("2v3", False, "Flat64", DEFAULTS.get("2v3")).base == "Slowdive"  # type: ignore[union-attr]
    assert atlas.nearest("1v2", False, "Simple64", None).base == "FearandFaithLE"  # type: ignore[union-attr]
    assert atlas.nearest("3v3", False, None, None) is None


def test_plus_and_x_follow_the_maps() -> None:
    """What each + and x does (lineup_step): the lineup it makes, why it cannot, the map it
    moves to."""
    atlas = atlas_of()

    def step(mode: str, base: str, ours: int, theirs: int, mate: bool = False) -> Step:
        return lineup_step(atlas, mode, mate, base, ours, theirs, DEFAULTS)

    assert step("1v1", "FearandFaithLE", 0, 1) == Step("1v2")  # the map has it: stays
    assert step("1v1", "Simple64", 0, 1) == Step("1v2", switch_to="FearandFaithLE")
    assert step("1v1", "Simple64", 1, 0) == Step("2v2", switch_to="Flat64", both=True)
    assert step("1v3", "FearandFaithLE", 0, 1) == Step("1v4", NO_MAP)
    assert step("1v3", "FearandFaithLE", 1, 0) == Step("2v3", switch_to="Slowdive")
    assert step("2v2", "Flat64", 1, 0) == Step("3v3", OURS_FULL)
    assert step("2v2", "Flat64", 0, -1) == Step("2v1", NO_MAP)
    # Flat64 is open ground: not a 1v2 map (deviation 315), so the ally's x moves the map
    assert step("2v2", "Flat64", -1, 0) == Step("1v2", switch_to="FearandFaithLE")
    assert step("2v2", "FearandFaithLE", -1, 0) == Step("1v2")
    assert step("2v4", "Slowdive", 0, 1) == Step("2v5", NO_MAP)
    # no 1v4 (a lineup of none): the ally's x takes an enemy with it, as the tip says
    assert step("2v4", "Slowdive", -1, 0) == Step("1v3", switch_to="FearandFaithLE", both=True)
    assert step("2v4", "Slowdive", 0, -1) == Step("2v3")
    assert step("2v3", "Slowdive", 0, -1, mate=True) == Step("2v2", switch_to="Flat64")
    # no 1v2 map: the ally's x takes an enemy with it (else a 2v2 could not get back)
    plain = [m for m in INSTALLED if "1v2" not in m.name]
    assert lineup_step(atlas_of(plain), "2v2", False, "Flat64", -1, 0, DEFAULTS) == Step(
        "1v1", both=True
    )  # Flat64 has its 1v1: the map stays
    assert not Step("2v5", NO_MAP).allowed and Step("2v2").allowed


def test_a_saved_choice_opens_on_the_new_rows(tmp_path: Path) -> None:
    """runs/start-last.json keeps its keys (mode is the lineup): Steven's 2v4 opens as it
    was; a file without a mode is a 1v1; a 3v3 (no rows for it) a 1v1; a 2v2 with the teammate
    plays its map's teammate version, and one saved with that file plays the plain one with
    the Computer."""
    maps, last = INSTALLED, tmp_path / "last.json"
    atlas = atlas_of()

    def opened(saved: dict[str, object]) -> Choices:
        last.write_text(json.dumps(saved), encoding="utf-8")
        return initial_choices(CFG, maps, LIBRARY, load_last(last), atlas=atlas)

    steven = {
        "race": "terran", "vs": "zerg", "difficulty": "Hard", "ai_build": "Macro",
        "map": "Slowdive_2v4", "mode": "2v4", "teammate": False,
        "allies": [{"race": "protoss", "difficulty": "Medium", "ai_build": "Macro"}],
        "more_opponents": [{"race": "protoss", "difficulty": "Hard", "ai_build": "Macro"}] * 3,
    }  # fmt: skip
    first = opened(steven)
    assert (first.mode, first.map, first.allies[0].race) == ("2v4", "Slowdive_2v4", "protoss")
    assert first.play_argv()[:3] == ["play", "--mode", "2v4"]
    assert opened({"race": "zerg", "map": "Flat64"}).mode == "1v1"
    three = opened({**steven, "mode": "3v3", "map": "Slowdive"})
    assert (three.mode, three.map) == ("1v1", "Slowdive")  # its base map's 1v1
    mate = opened({**steven, "mode": "2v2", "map": "Flat64_2v2", "teammate": True})
    assert (mate.mode, mate.map, mate.teammate) == ("2v2", "Flat64_2v2_teammate", True)
    computer = opened({**steven, "mode": "2v2", "map": "Flat64_2v2_teammate"})
    assert (computer.map, computer.teammate) == ("Flat64_2v2", False)
    other = opened({**steven, "mode": "2v3", "map": "FearandFaithLE_2v2"})
    assert other.map == "Slowdive_2v3"  # the base map has no 2v3: the lineup's default


def test_the_command_for_each_lineup() -> None:
    """The window's game in every lineup it makes: the same `copilot play` as ever."""
    allies = (Slot("protoss", "Medium", "Macro"), DEFAULT_ALLY, DEFAULT_ALLY)
    more = (Slot("random", "Easy", "Air"), Slot("terran", "Hard", "Macro"), DEFAULT_OPPONENT)
    base = Choices("terran", "zerg", "Hard", "Rush", "Simple64", allies=allies)
    games = {
        "1v1": base,
        "1v2": replace(base, mode="1v2", map="FearandFaithLE_1v2", more_opponents=more),
        "1v3": replace(base, mode="1v3", map="FearandFaithLE_1v3", more_opponents=more),
        "2v2": replace(base, mode="2v2", map="Flat64_2v2", more_opponents=more),
        "2v2+": replace(
            base, mode="2v2", map="Flat64_2v2_teammate", more_opponents=more, teammate=True
        ),
        "2v3": replace(base, mode="2v3", map="Slowdive_2v3", more_opponents=more),
        "2v4": replace(base, mode="2v4", map="Slowdive_2v4", more_opponents=more),
    }
    argv = {name: " ".join(game.play_argv()) for name, game in games.items()}
    assert argv == {
        "1v1": "play --race terran --vs zerg --difficulty Hard --ai-build Rush --map Simple64",
        "1v2": "play --mode 1v2 --race terran --vs zerg:Hard:Rush,random:Easy:Air "
        "--map FearandFaithLE_1v2",
        "1v3": "play --mode 1v3 --race terran --vs zerg:Hard:Rush,random:Easy:Air,"
        "terran:Hard:Macro --map FearandFaithLE_1v3",
        "2v2": "play --mode 2v2 --race terran --ally protoss:Medium:Macro "
        "--vs zerg:Hard:Rush,random:Easy:Air --map Flat64_2v2",
        "2v2+": "play --mode 2v2 --race terran --teammate --ally protoss "
        "--vs zerg:Hard:Rush,random:Easy:Air --map Flat64_2v2_teammate",
        "2v3": "play --mode 2v3 --race terran --ally protoss --vs zerg:Hard:Rush,"
        "random:Easy:Air,terran:Hard:Macro --map Slowdive_2v3",
        "2v4": "play --mode 2v4 --race terran --ally protoss --vs zerg:Hard:Rush,"
        "random:Easy:Air,terran:Hard:Macro,random:Medium:RandomBuild --map Slowdive_2v4",
    }
    # main.py takes a teammate version's name as it is (copilot.teams.teammate_map)
    from copilot.teams import teammate_map

    assert teammate_map("Flat64_2v2_teammate") == teammate_map("Flat64_2v2")


# ---------------------------------------------------------------- how SC2 opens (2026-12-04)


def test_the_display_is_the_last_ones_else_the_configs(maps_dir: Path, tmp_path: Path) -> None:
    """A first start: the config's (game.display_mode); then the last game's, on the play
    command as --display (before --lang); a saved value that is not a mode: the config's."""
    maps = installed_maps(maps_dir)
    assert initial_choices(CFG, maps, LIBRARY, {}).display == "sc2"  # default.yaml's
    windowed = config({"game": {"language": "en", "display_mode": "windowed"}})
    first = initial_choices(windowed, maps, LIBRARY, {})
    assert first.display == "windowed"
    last = tmp_path / "runs" / "start-last.json"
    save_last(replace(first, display="fullscreen"), last)
    assert json.loads(last.read_text(encoding="utf-8"))["display"] == "fullscreen"
    again = initial_choices(windowed, maps, LIBRARY, load_last(last))
    assert again.display == "fullscreen"
    argv = again.play_argv()
    assert argv[argv.index("--display") : argv.index("--screen")] == ["--display", "fullscreen"]
    for odd in ("Fullscreen", "2", "", "borderless window"):
        assert initial_choices(windowed, maps, LIBRARY, {"display": odd}).display == "windowed"
    old = json.loads(last.read_text(encoding="utf-8"))
    del old["display"]  # a file from before the choice
    last.write_text(json.dumps(old), encoding="utf-8")
    assert initial_choices(windowed, maps, LIBRARY, load_last(last)).display == "windowed"
    plain = Choices("terran", "zerg", "Medium", "RandomBuild", "Simple64")  # none chosen
    assert "--display" not in plain.play_argv()  # the game takes the config's


# ---------------------------------------------------------------- which screen (2026-12-06)


def test_the_screen_is_the_last_ones_else_the_configs(maps_dir: Path, tmp_path: Path) -> None:
    """A first start: game.screen; then the last game's, written as game.screen keeps it, on
    the play command as --screen (after --display, before --lang); a saved value that is no
    screen value: the config's. Which monitor it is now, the window works out (test_gui.py)."""
    maps = installed_maps(maps_dir)
    assert initial_choices(CFG, maps, LIBRARY, {}).screen == "sc2"  # default.yaml's
    primary = config({"game": {"language": "en", "screen": "primary"}})
    first = initial_choices(primary, maps, LIBRARY, {})
    assert first.screen == "primary"
    last = tmp_path / "runs" / "start-last.json"
    left = "DISPLAY2@-2560,0,2560x1440"
    save_last(replace(first, display="borderless", screen=left), last)
    assert json.loads(last.read_text(encoding="utf-8"))["screen"] == left
    again = initial_choices(primary, maps, LIBRARY, load_last(last))
    assert again.screen == left
    argv = again.play_argv()
    at = argv.index("--screen")
    assert argv[at - 2 : at + 3] == ["--display", "borderless", "--screen", left, "--lang"]
    assert initial_choices(primary, maps, LIBRARY, {"screen": "\\\\.\\display2"}).screen == (
        "DISPLAY2"  # as game.screen keeps it
    )
    for odd in ("left", "", "DISPLAY2@0,0", "2"):
        assert initial_choices(primary, maps, LIBRARY, {"screen": odd}).screen == "primary"
    old = json.loads(last.read_text(encoding="utf-8"))
    del old["screen"]  # a file from before the choice
    last.write_text(json.dumps(old), encoding="utf-8")
    assert initial_choices(primary, maps, LIBRARY, load_last(last)).screen == "primary"
    plain = Choices("terran", "zerg", "Medium", "RandomBuild", "Simple64")  # none chosen
    assert "--screen" not in plain.play_argv()  # the game takes the config's
