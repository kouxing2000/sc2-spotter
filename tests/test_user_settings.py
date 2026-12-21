"""The player's own settings, config/user.yaml (copilot/config.py load_config `user`): merged
over the defaults like a --config file, with --config on top; read by the commands a player
runs (play, gui and the games the window starts, keytest, builds, runs), not by the test
commands; a problem in it names the file and the key. The test run reads no one's settings
(tests/conftest.py empties SC2_COPILOT_USER_CONFIG): each test here gives its own file.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from copilot import gui
from copilot import main as cli
from copilot.config import (
    REPO_ROOT,
    USER_CONFIG,
    USER_CONFIG_ENV,
    SettingsFileError,
    load_config,
    user_config_path,
)

EXAMPLE = REPO_ROOT / "config" / "user.example.yaml"


def settings(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "user.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_settings_file_is_merged_over_the_defaults(tmp_path: Path) -> None:
    user = settings(tmp_path, "game:\n  language: en\nhotkeys:\n  master: f13\n")
    cfg = load_config(user=user)
    assert (cfg.game.language, cfg.hotkeys.master) == ("en", "f13")
    default = load_config()
    assert cfg.hotkeys.mute == default.hotkeys.mute == "mouse4"  # the rest: the defaults
    assert cfg.game.race == default.game.race
    assert load_config(user=tmp_path / "none.yaml") == default  # no file: the defaults


def test_config_goes_on_top_of_the_settings_file(tmp_path: Path) -> None:
    user = settings(tmp_path, "game:\n  language: en\n  race: zerg\n")
    override = tmp_path / "over.yaml"
    override.write_text("game:\n  language: zh\n", encoding="utf-8")
    cfg = load_config(override, user=user)
    assert (cfg.game.language, cfg.game.race) == ("zh", "zerg")


def test_a_problem_names_the_file_and_each_key(tmp_path: Path) -> None:
    user = settings(tmp_path, "game:\n  language: english\n  race: orc\nhotkeys:\n  mastr: f13\n")
    with pytest.raises(SettingsFileError) as caught:
        load_config(user=user)
    text = str(caught.value)
    assert text.startswith(f"{user}: settings the spotter cannot use:")
    assert "  game.language: auto, zh or en, not 'english'" in text
    assert "  game.race: " in text and "orc" in text
    assert "  hotkeys.mastr: no such setting (a typo? every setting is in config/default.yaml)" in (
        text
    )
    assert text.endswith(f"Change or remove these in {user}.")
    assert "pydantic" not in text and "errors.pydantic.dev" not in text
    # a check across sections (a model validator) keeps its own words, the key first
    both = settings(tmp_path, "hotkeys:\n  master: f13\n  mute: f13\n")
    with pytest.raises(SettingsFileError, match="hotkeys: two actions share one hotkey"):
        load_config(user=both)


def test_a_file_in_the_repo_is_named_as_the_player_finds_it(tmp_path: Path) -> None:
    from copilot.config import shown_path

    assert shown_path(USER_CONFIG) == "config/user.yaml"
    assert shown_path(tmp_path / "user.yaml") == str(tmp_path / "user.yaml")


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("game:\n  language: en\n hotkeys: [\n", "the file cannot be read (line "),
        ("- game\n- hotkeys\n", "the file must be settings"),
    ],
)
def test_a_file_that_is_not_settings_is_said_in_words(tmp_path: Path, text: str, said: str) -> None:
    user = settings(tmp_path, text)
    with pytest.raises(SettingsFileError, match=re.escape(f"{user}: {said}")):
        load_config(user=user)


def test_which_file_is_the_players(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(USER_CONFIG_ENV)
    assert user_config_path() == USER_CONFIG == REPO_ROOT / "config" / "user.yaml"
    monkeypatch.setenv(USER_CONFIG_ENV, str(tmp_path / "mine.yaml"))
    assert user_config_path() == tmp_path / "mine.yaml"
    monkeypatch.setenv(USER_CONFIG_ENV, "")  # a test run's: none
    assert user_config_path() is None


def test_the_player_commands_read_it_and_the_tests_do_not(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    user = settings(tmp_path, "hotkeys:\n  master: f13\n")
    monkeypatch.setenv(USER_CONFIG_ENV, str(user))
    parser = cli.build_parser()
    for command in (["play"], ["gui"], ["keytest"], ["builds"], ["runs"]):
        assert cli.user_settings(parser.parse_args(command)) == user, command
    for command in (
        ["autotest", "--fast"],
        ["simtest"],
        ["scenario", "coach"],
        ["builds", "--check", "211", "--game"],
        ["suite", "lean"],
        ["spike"],
    ):
        assert cli.user_settings(parser.parse_args(command)) is None, command
    assert cli._load_unchecked(parser.parse_args(["play"])).hotkeys.master == "f13"
    assert cli._load_unchecked(parser.parse_args(["autotest", "--fast"])).hotkeys.master == (
        "mouse5"
    )


def test_the_window_and_its_games_take_it(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The window's config has the settings (copilot gui), and so does each game it starts:
    a `copilot play` command (the window's argv), which reads them itself."""
    user = settings(tmp_path, "game:\n  language: en\n")
    monkeypatch.setenv(USER_CONFIG_ENV, str(user))
    seen: list[Any] = []
    monkeypatch.setattr(gui, "run_gui", lambda cfg, **_: seen.append(cfg) or 0)
    assert cli.main(["gui"]) == 0 and seen[0].game.language == "en"
    play = cli.build_parser().parse_args(["play", "--race", "zerg"])
    assert cli._load_unchecked(play).game.language == "en"


def test_a_problem_stops_play_with_the_file_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    user = settings(tmp_path, "game:\n  language: english\n")
    monkeypatch.setenv(USER_CONFIG_ENV, str(user))
    args = cli.build_parser().parse_args(["play"])
    with pytest.raises(SystemExit) as stopped:
        cli._load(args)
    assert stopped.value.code == cli.EXIT_CONFIG_ERROR
    err = capsys.readouterr().err
    assert f"{user}: settings the spotter cannot use" in err and "game.language" in err
    assert cli.main(["runs", "prune", "--dry-run"]) == cli.EXIT_CONFIG_ERROR
    assert "game.language" in capsys.readouterr().err


def uncommented(text: str) -> str:
    """The example's settings with their # taken away (the lines a player uncomments)."""
    setting = re.compile(r"^# ([a-z_]+:.*|  [a-z_]+: .*)$")
    return "\n".join(m.group(1) for line in text.splitlines() if (m := setting.match(line)))


def test_the_example_loads_once_uncommented(tmp_path: Path) -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    assert "Copy-Item config\\user.example.yaml config\\user.yaml" in text
    assert load_config(user=EXAMPLE) == load_config()  # all comments: changes nothing
    cfg = load_config(user=settings(tmp_path, uncommented(text)))
    assert cfg.game.language == "en" and cfg.game.display_mode == "borderless"
    assert (cfg.hotkeys.master, cfg.hotkeys.mute) == ("f13", "f14")


def test_the_settings_file_is_not_in_git() -> None:
    ignored = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "config/user.yaml" in ignored
