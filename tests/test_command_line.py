"""The command line after its clean-up: shared options from parent parsers, one `func` per
command, `resolve_build`, one EXIT_CONFIG_ERROR; and the runner's GameRequest and burnysc2's
private parts in copilot/compat.py. Nothing here starts SC2."""

from __future__ import annotations

import argparse
import asyncio
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import config, write_yaml

from copilot import compat, exit_codes, runner
from copilot import main as cli
from copilot.build_choice import require_race, resolve_build
from copilot.config import with_overrides
from copilot.launcher import DEFAULT_ALLY, DEFAULT_OPPONENT, Choices, Slot

REPO = Path(cli.__file__).resolve().parents[1]

# Every command's options as they were before the parser was cleaned up (captured from it):
# the same flags, none lost, none added by a shared parent where it was not before.
OPTIONS = {
    # --teammate: the 2v2 teammate
    "autotest": "--ai-build --ally --assist --build --config --difficulty --fast --games --lang "
    "--map --minutes --mode --race --seed --teammate --vs",
    # --check, --timeline, --game: a build file checked, and played
    "builds": "--check --config --game --seed --timeline --vs targets",
    "docs": "--check",  # the README's feature tables
    "gui": "--config --lang --shortcut",
    "images": "",
    "images download": "--overwrite --yes",  # the official race emblems
    "integrate": "--apply --base --changed --keep --only --suite branches",
    "keytest": "--config --seconds",
    "maps": "",
    "maps get-melee": "--accept-license --lang",  # the Melee map pack, after its license
    "maps make-team": "--teammate map teams",
    "maps survey": "--again maps",  # the ground for you alone
    # --display: how SC2 opens, only where a person plays; --screen: on which monitor, where
    # --display is
    "play": "--ai-build --ally --assist --build --config --difficulty --display --lang --map "
    "--mode --race --screen --teammate --vs",
    "preflight": "--verbose",  # the details for developers too
    "runs": "--dry-run --kind --last action",  # prune [--dry-run]: old replays
    "scenario": "--assist --compare --config --display --drill --effect --gap --lang --matchup "
    "--race --realtime --screen --trials --waves name",
    "screens": "",  # the monitors and their --screen values
    "simtest": "--ai-build --ally --assist --build --config --difficulty --lang --long --map "
    "--minutes --mode --profile --race --seed --strict --teammate --vs",
    "spike": "id",
    "suite": "--changed --dry-run --only name",
}


def commands(parser: argparse.ArgumentParser, prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, sub in action.choices.items():
                full = f"{prefix} {name}".strip()
                out[full] = sub
                out.update(commands(sub, full))
    return out


def options(parser: argparse.ArgumentParser) -> str:
    flags = [
        flag
        for a in parser._actions
        if not isinstance(a, (argparse._HelpAction, argparse._SubParsersAction))
        for flag in (a.option_strings or [a.dest])
    ]
    return " ".join(sorted(flags))


def test_every_command_keeps_its_options() -> None:
    parsed = commands(cli.build_parser())
    assert {name: options(p) for name, p in parsed.items()} == OPTIONS
    for name, p in parsed.items():
        leaf = not any(isinstance(a, argparse._SubParsersAction) for a in p._actions)
        assert not leaf or callable(p.get_default("func")), f"{name}: no func"


def test_the_shared_options_are_written_once() -> None:
    """--config was defined 8 times, the lineup's options 3 times, --assist 4 times."""
    source = (REPO / "copilot" / "main.py").read_text(encoding="utf-8")
    flags = ("--config", "--mode", "--ally", "--difficulty", "--ai-build", "--map", "--assist")
    for flag in (*flags, "--display", "--screen"):
        assert len(re.findall(rf'add_argument\(\s*"{flag}"', source)) == 1, flag


# ---------------------------------------------------------------- the window's and menu's commands


def played(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> Any:
    """The config `copilot play` would start a game with (the runner faked)."""
    seen: list[Any] = []

    def fake_game(cfg: Any, **kw: Any) -> Any:
        seen.append((cfg, kw))
        return SimpleNamespace(error=None)

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    assert cli.main(argv) == 0
    ((cfg, kw),) = seen
    # !restart plays it again on the same SC2
    assert kw == {"realtime": True, "interactive": True, "restartable": True}
    return cfg


def test_the_window_and_menu_commands_play_what_was_chosen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The start window (copilot/gui.py) builds `copilot play ...` with
    Choices.play_argv: each kind of choice reaches the game's config."""
    one = played(monkeypatch, Choices("terran", "zerg", "Hard", "Rush", "Simple64").play_argv())
    assert (one.game.race, one.game.mode, one.game.map) == ("terran", "1v1", "Simple64")
    assert (one.game.opponent.race, one.game.opponent.difficulty) == ("zerg", "Hard")
    assert one.game.opponent.ai_build == "Rush" and one.coach.build  # the matchup's build

    folder = tmp_path / "my configs"  # a path with a space, as the window passes it
    folder.mkdir()
    extra = write_yaml(folder, "game:\n  save_replays: false\n")
    chosen = Choices(
        "protoss", "terran", "Medium", "Macro", "Flat32", "none", (("auto_gas", "off"),)
    )
    two = played(monkeypatch, chosen.play_argv(extra))
    assert two.game.race == "protoss" and two.coach.build is None  # --build none
    assert two.macro.by_id()["auto_gas"].mode == "off" and not two.game.save_replays

    rand = played(
        monkeypatch, Choices("random", "protoss", "Harder", "Timing", "Flat32").play_argv()
    )
    assert rand.game.race == "random" and rand.game.opponent.ai_build == "Timing"

    team = Choices(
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
    game = played(monkeypatch, team.play_argv()).game
    assert (game.mode, game.map) == ("2v2", "Flat64_2v2")
    assert [a.race for a in game.allies] == ["protoss"]
    assert [(o.race, o.difficulty, o.ai_build) for o in game.opponents] == [
        ("zerg", "Hard", "Rush"),
        ("random", "Easy", "Air"),
    ]


# ---------------------------------------------------------------- one build check, one exit code


def test_resolve_build_is_the_one_check_of_a_build_for_the_race(tmp_path: Path) -> None:
    cfg = config()  # terran vs zerg
    assert resolve_build(cfg, None) is not None  # the matchup's
    assert resolve_build(cfg, None, matchup_default=False) is None
    assert resolve_build(cfg, "none") is None
    picked = resolve_build(cfg, "211")
    assert picked is not None and picked.key == "211"
    zerg = tmp_path / "zerg.yaml"
    steps = "race: zerg\nsteps:\n  - { supply: 13, item: OVERLORD, say: x }\n"
    zerg.write_text(steps, encoding="utf-8")
    with pytest.raises(ValueError, match="is for zerg, you play terran"):
        resolve_build(cfg, str(zerg))
    as_zerg = with_overrides(cfg, {"game": {"race": "zerg"}})
    zerg_build = resolve_build(as_zerg, str(zerg), matchup_default=False)
    assert require_race(zerg_build, "zerg") is zerg_build and require_race(None, "terran") is None
    with pytest.raises(ValueError, match="is for zerg, you play protoss"):
        require_race(zerg_build, "protoss")


def test_exit_config_error_is_defined_once() -> None:
    assert cli.EXIT_CONFIG_ERROR is runner.EXIT_CONFIG_ERROR is exit_codes.EXIT_CONFIG_ERROR == 2
    defined = [
        f"{p.relative_to(REPO).as_posix()}"
        for folder in ("copilot", "scenarios", "spikes")
        for p in sorted((REPO / folder).rglob("*.py"))
        if re.search(r"^EXIT_CONFIG_ERROR\s*=", p.read_text(encoding="utf-8"), re.M)
    ]
    assert defined == ["copilot/exit_codes.py"]


# ---------------------------------------------------------------- the runner and burnysc2


def test_the_runner_hands_its_game_on_as_one_request(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[runner.GameRequest] = []
    monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
    monkeypatch.setattr(runner, "_run_locked", seen.append)
    cfg = config()
    hooks = SimpleNamespace()
    runner.run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-x",
        scenario=hooks,  # type: ignore[arg-type]
        game_time_limit=60,
        print_summary=False,
        random_seed=7,
    )
    assert seen == [
        runner.GameRequest(
            cfg,
            False,
            run_prefix="scenario-x",
            scenario=hooks,  # type: ignore[arg-type]
            game_time_limit=60,
            print_summary=False,
            interactive=False,
            random_seed=7,
        )
    ]


def test_burnysc2_s_private_parts_are_reached_through_compat() -> None:
    """Only copilot/compat.py touches Client._debug_*, _game_result and _execute."""
    private = re.compile(r"\._(debug_\w+|game_result|execute)\b")
    hits = [
        f"{p.relative_to(REPO).as_posix()}"
        for p in sorted((REPO / "copilot").rglob("*.py"))
        if p.name != "compat.py" and private.search(p.read_text(encoding="utf-8"))
    ]
    assert hits == []
    client = SimpleNamespace(
        _debug_draw_last_frame=True,
        _debug_texts=[1],
        _debug_lines=[2],
        _debug_boxes=[3],
        _debug_spheres=[4],
        _game_result={1: "Victory", 2: "Defeat"},
    )
    compat.clear_debug_draws(client)
    assert not client._debug_draw_last_frame and not client._debug_texts + client._debug_spheres
    assert compat.game_results(client) == {1: "Victory", 2: "Defeat"}
    assert compat.game_results(None) == {} == compat.game_results(SimpleNamespace())
    sent: list[dict[str, Any]] = []

    async def execute(**request: Any) -> str:
        sent.append(request)
        return "response"

    answer = asyncio.run(compat.raw_request(SimpleNamespace(_execute=execute), action="a"))
    assert answer == "response" and sent == [{"action": "a"}]


def test_the_help_is_for_players() -> None:
    """`copilot --help`: the players' commands, first the start window; the developer commands
    in a list of their own at the end, each one still a command with its own options."""
    parser = cli.build_parser()
    text = parser.format_help()
    head, developers = text.split("for developers (CONTRIBUTING.md)")
    assert head.startswith("usage: copilot [-h] COMMAND ...")
    assert "Start with: uv run copilot gui" in head and "config/user.yaml" in head
    listed = re.findall(r"^    ([a-z]+)  ", head, flags=re.M)
    assert listed[: len(cli.PLAYER_COMMANDS)] == list(cli.PLAYER_COMMANDS)
    assert not set(listed) & set(cli.DEVELOPER_COMMANDS)
    assert set(listed) | set(cli.DEVELOPER_COMMANDS) == set(commands(parser)) - {
        name for name in commands(parser) if " " in name
    }
    assert re.findall(r"^  ([a-z]+) +\S", developers, flags=re.M) == list(cli.DEVELOPER_COMMANDS)
    needs = {"suite": ["lean"], "integrate": ["a-branch"]}  # their required arguments
    for name in cli.DEVELOPER_COMMANDS:
        assert parser.parse_args([name, *needs.get(name, [])]).command == name
