"""`copilot start` (copilot/launcher.py): the menu with injected answers, the remembered
choices, the installed maps, and the `copilot play` it starts. No SC2: the game is faked."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fakes import config
from sc2.data import AIBuild, Difficulty

from copilot import launcher, runner
from copilot import main as cli
from copilot.coach.library import load_library
from copilot.launcher import (
    DEFAULT_BUILD,
    NO_BUILD,
    Choices,
    MapEntry,
    build_options,
    command_line,
    installed_maps,
    is_test_map,
    load_last,
    run_launcher,
    save_last,
    too_deep,
)
from copilot.preflight import find_map

CFG = config()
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
    ]  # the config's defaults; the matchup's build: no --build
    assert said[-1] == "Same as:  " + command_line(argv)
    assert json.loads(last.read_text(encoding="utf-8")) == {
        "race": "terran",
        "vs": "zerg",
        "difficulty": "Medium",
        "ai_build": "RandomBuild",
        "map": "Simple64",
        "build": DEFAULT_BUILD,
        "assists": {},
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


def test_build_options_put_the_matchups_first() -> None:
    defaults = CFG.default_builds()
    options = build_options("terran", "zerg", LIBRARY, defaults)
    values = [o.value for o in options]
    assert values[0] == DEFAULT_BUILD and defaults["terran"]["zerg"] in options[0].note
    assert values[-1] == NO_BUILD
    # meant for zerg first (vs zerg, or vs any like 211), then the other terran builds, marked;
    # read from the library, so adding builds (2026-11-23: 18 researched ones) keeps this true
    terran = LIBRARY.for_race("terran")
    meant = {b.key for b in terran if "zerg" in b.vs}
    assert {"3rax", "211"} <= meant
    n = len(meant)
    assert set(values[1 : 1 + n]) == meant
    assert set(values[1 + n : -1]) == {b.key for b in terran} - meant
    assert all("(for vs " in o.note for o in options[1 + n : -1])
    assert any("(for vs protoss)" in o.note for o in options if o.value == "111")
    vs_random = build_options("zerg", "random", LIBRARY, defaults)
    assert defaults["zerg"]["random"] in vs_random[0].note  # zerg's random fallback
    configured = build_options("terran", "zerg", LIBRARY, {}, configured="my.yaml")
    assert configured[0].note == "your config's: my.yaml"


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

    def menu(cfg: Any, config: Path | None = None) -> list[str] | None:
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

    monkeypatch.setattr(launcher, "run_launcher", lambda cfg, config=None: None)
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
