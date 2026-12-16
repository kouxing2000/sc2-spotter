"""How StarCraft II opens (copilot/display.py; Steven, 2026-12-04: every game opened windowed,
whatever his own setting). game.display_mode and --display, SC2's own Variables.txt read (never
written), the -displayMode argument reaching burnysc2's SC2Process (faked: no SC2 starts here),
and unattended games always windowed. Which screen (2026-12-06): the window arguments for a
chosen monitor in each mode reaching SC2Process, and none in unattended games (the monitors and
the values: tests/test_screens.py). The start window's choice: tests/test_gui.py and
tests/test_launcher.py."""

from __future__ import annotations

import inspect
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import config, fake_play_games
from pydantic import ValidationError

from copilot import compat, display, runner, screens
from copilot import main as cli
from copilot.config import DISPLAY_MODES
from copilot.display import (
    BORDERLESS,
    FULLSCREEN,
    NUMBERS,
    SC2,
    WINDOWED,
    for_game,
    read_display_number,
    resolve,
    sc2_setting,
)


def variables(tmp_path: Path, text: str, encoding: str = "utf-8") -> Path:
    """A Variables.txt of the test's own (never the user's Documents)."""
    path = tmp_path / "StarCraft II" / "Variables.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)
    return path


# ---------------------------------------------------------------- SC2's own setting


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("displaymode=1\nwindowx=-2560\n", 1),  # Steven's (with his second monitor's x)
        ("width=1680\ndisplaymode=0\n", 0),
        ("displaymode=2\r\nheight=1050\r\n", 2),  # Windows line ends
        ("DisplayMode = 2\n", 2),  # any case, spaces around
        ("displaymode=1\ndisplaymode=2\n", 2),  # the last one
        ("windowwidth=2514\n", None),  # no such line
        ("displaymode=3\n", None),  # not 0, 1 or 2
        ("displaymode=-1\n", None),
        ("displaymode=fullscreen\n", None),
        ("displaymode=\n", None),
        ("displaymode=1.0\n", None),
        ("", None),
    ],
)
def test_the_number_in_variables_txt(tmp_path: Path, text: str, number: int | None) -> None:
    assert read_display_number(variables(tmp_path, text)) == number


def test_a_missing_or_unreadable_variables_txt_is_none(tmp_path: Path) -> None:
    assert read_display_number(None) is None
    assert read_display_number(tmp_path / "StarCraft II" / "Variables.txt") is None  # missing
    folder = tmp_path / "folder"
    folder.mkdir()
    assert read_display_number(folder) is None  # a folder: OSError, not a crash
    bom = variables(tmp_path, "displaymode=2\n", encoding="utf-8-sig")
    assert read_display_number(bom) == 2  # a byte-order mark before the first key
    odd = variables(tmp_path, "")
    odd.write_bytes(b"\xff\xfe\x00junk\ndisplaymode=1\n")  # not UTF-8: still read
    assert read_display_number(odd) == 1


def test_the_file_is_only_read(tmp_path: Path) -> None:
    """CLAUDE.md: SC2's files are not changed. Resolving leaves the file as it was."""
    path = variables(tmp_path, "displaymode=1\nwindowx=-2560\n")
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    resolve(SC2, path)
    sc2_setting(path)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    source = inspect.getsource(display)
    assert "write_text" not in source and "write_bytes" not in source and '"w"' not in source


# ---------------------------------------------------------------- the mode a game opens in


def test_each_mode_and_its_number(tmp_path: Path) -> None:
    """The three chosen ones by NUMBERS (待核实: 1 borderless, 2 fullscreen); sc2: SC2's own
    number, whatever it means; not found: windowed."""
    assert NUMBERS == {WINDOWED: 0, BORDERLESS: 1, FULLSCREEN: 2}
    for mode in (WINDOWED, FULLSCREEN, BORDERLESS):
        chosen = resolve(mode, tmp_path / "none.txt")
        assert (chosen.mode, chosen.number, chosen.why) == (mode, NUMBERS[mode], "chosen")
    for number, mode in ((0, WINDOWED), (1, BORDERLESS), (2, FULLSCREEN)):
        own = resolve(SC2, variables(tmp_path, f"displaymode={number}\n"))
        assert (own.mode, own.number) == (mode, number)
        assert f"displaymode={number} in " in own.why
    missing = resolve(SC2, tmp_path / "gone" / "Variables.txt")
    assert (missing.mode, missing.number) == (WINDOWED, 0)
    assert "not found" in missing.describe() and "-displayMode 0" in missing.describe()
    with pytest.raises(ValueError, match="display mode"):
        resolve("full", None)


def test_unattended_games_are_always_windowed(tmp_path: Path) -> None:
    """Whatever the config says: a game nobody plays must not take over the screen."""
    path = variables(tmp_path, "displaymode=2\n")
    for mode in DISPLAY_MODES:
        cfg = config({"game": {"display_mode": mode}})
        unattended = for_game(cfg, interactive=False, path=path)
        assert (unattended.mode, unattended.number) == (WINDOWED, 0)
        played = for_game(cfg, interactive=True, path=path)
        assert played == resolve(mode, path)


def test_documents_is_the_known_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows' Documents known folder (it may be moved, or on OneDrive), else ~/Documents;
    not Windows: none, so SC2's own setting is not found and the game is windowed."""
    if display.sys.platform == "win32":
        found = display.documents_folder()
        assert found is not None and found.is_absolute()
        assert display.variables_path() == found / "StarCraft II" / "Variables.txt"
        monkeypatch.setattr(display, "_known_documents", lambda: None)  # the call failed
        assert display.documents_folder() == Path.home() / "Documents"
    monkeypatch.setattr(display.sys, "platform", "darwin")
    assert display.documents_folder() is None and display.variables_path() is None
    assert display._known_documents() is None
    elsewhere = resolve(SC2)
    assert (elsewhere.mode, elsewhere.number) == (WINDOWED, 0) and "not Windows" in elsewhere.why
    assert sc2_setting() is None


# ---------------------------------------------------------------- the config and the commands


def test_the_config_key_and_its_values() -> None:
    for mode in DISPLAY_MODES:
        assert config({"game": {"display_mode": mode}}).game.display_mode == mode
    with pytest.raises(ValidationError, match="display_mode"):
        config({"game": {"display_mode": "full"}})


def played_config(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> Any:
    seen: list[Any] = []

    def fake_game(cfg: Any, **kw: Any) -> Any:
        seen.append(cfg)
        return SimpleNamespace(error=None)

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    assert cli.main(argv) == 0
    return seen[-1]


def test_play_display_reaches_the_config(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without --display, default.yaml's: follow SC2's own setting. autotest and simtest take
    no --display (a game nobody plays: tests/test_command_line.py's option table)."""
    assert played_config(monkeypatch, ["play"]).game.display_mode == SC2
    for mode in DISPLAY_MODES:
        cfg = played_config(monkeypatch, ["play", "--display", mode])
        assert cfg.game.display_mode == mode


def test_the_sandbox_and_the_drill_take_display(monkeypatch: pytest.MonkeyPatch) -> None:
    """A person's scenarios follow --display (else game.display_mode); a sandbox with --waves
    is a trial run, maybe with nobody there: windowed unless --display says otherwise."""
    import scenarios.banelings as banelings
    import scenarios.sandbox as sandbox

    seen: list[str] = []

    def fake_run(cfg: Any, **_: Any) -> int:
        seen.append(cfg.game.display_mode)
        return 0

    monkeypatch.setattr(sandbox, "run", fake_run)
    monkeypatch.setattr(banelings, "run", fake_run)
    for argv in (
        ["scenario", "sandbox"],
        ["scenario", "sandbox", "--display", "fullscreen"],
        ["scenario", "sandbox", "--waves", "2"],
        ["scenario", "sandbox", "--waves", "2", "--display", "borderless"],
        ["scenario", "banelings", "--drill", "--display", "borderless"],
    ):
        assert cli.main(argv) == 0, argv
    assert seen == [SC2, FULLSCREEN, WINDOWED, BORDERLESS, BORDERLESS]


# ---------------------------------------------------------------- the argument reaching SC2


def burnysc2_init(
    self: Any, host: Any = None, port: Any = None, fullscreen: bool = False, **_: Any
) -> None:
    """What burnysc2 7.3's SC2Process.__init__ does with the display (and nothing else: no
    port, no temp folder)."""
    self._arguments = {"-displayMode": str(int(fullscreen))}


def test_the_wrapper_sets_the_argument_while_the_game_starts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from sc2.sc2process import SC2Process

    monkeypatch.setattr(SC2Process, "__init__", burnysc2_init)
    with compat.display_mode(2):
        assert SC2Process(fullscreen=False)._arguments == {"-displayMode": "2"}
    assert SC2Process.__init__ is burnysc2_init  # put back after the game
    with compat.display_mode(0):  # windowed: burnysc2's own start, nothing wrapped
        assert SC2Process.__init__ is burnysc2_init
        assert SC2Process()._arguments == {"-displayMode": "0"}
    with pytest.raises(RuntimeError), compat.display_mode(1):
        raise RuntimeError("the game failed")
    assert SC2Process.__init__ is burnysc2_init  # put back after an error too

    def no_arguments(self: Any, *_: Any, **__: Any) -> None:
        pass

    monkeypatch.setattr(SC2Process, "__init__", no_arguments)
    with compat.display_mode(2):
        SC2Process()  # a burnysc2 without _arguments: said, not a crash
    assert "-displayMode 2 not set" in capsys.readouterr().out


def test_burnysc2_still_builds_the_argument_where_the_wrapper_expects() -> None:
    """compat.display_mode relies on these lines of burnysc2 7.3: a burnysc2 update that
    changes them fails here, not silently in Steven's game."""
    import sc2.sc2process

    process = inspect.getsource(sc2.sc2process.SC2Process)
    assert 'self._arguments: dict[str, str] = {"-displayMode": str(int(fullscreen))}' in process
    assert "for arg, value in self._arguments.items():" in process  # _launch: all of them
    # the runner starts SC2 itself (deviation 347), as burnysc2's _host_game did
    host = inspect.getsource(runner.Session.host)
    assert "async with SC2Process(" in host and "fullscreen=players[0].fullscreen" in host


@pytest.fixture
def fake_burnysc2(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[dict[str, str]]:
    """The runner's play_games faked as Session.host starts SC2: an SC2Process for the first
    player (its __init__ burnysc2's display part only). The arguments each game started with."""
    from sc2.sc2process import SC2Process

    started: list[dict[str, str]] = []

    def fake_run_game(map_settings: Any, players: list[Any], **_: Any) -> None:
        process = SC2Process(fullscreen=players[0].fullscreen)
        started.append(dict(process._arguments))

    monkeypatch.setattr(SC2Process, "__init__", burnysc2_init)
    fake_play_games(monkeypatch, fake_run_game)
    monkeypatch.setattr(screens, "monitors", lambda: MONITORS)  # never this computer's
    monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr("sc2.maps.get", lambda name: name)
    return started


def test_the_runner_hands_sc2_the_display_mode(
    fake_burnysc2: list[dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A person's game (play, the sandbox, the drill: `interactive`) opens as chosen, and the
    console says so; the same config in an unattended game: -displayMode 0, nothing said. Each
    mode's number: test_each_mode_and_its_number; unattended whatever the mode:
    test_unattended_games_are_always_windowed."""
    monkeypatch.setattr(display, "variables_path", lambda: variables(tmp_path, "displaymode=1\n"))
    cfg = config({"game": {"display_mode": FULLSCREEN}})
    runner.run_copilot_game(cfg, realtime=False, interactive=True, print_summary=False)
    assert fake_burnysc2[-1] == {"-displayMode": "2"}
    assert "[copilot] display: " in capsys.readouterr().out
    runner.run_copilot_game(cfg, realtime=False, print_summary=False)
    assert fake_burnysc2[-1] == {"-displayMode": "0"}
    assert "[copilot] display:" not in capsys.readouterr().out
    cfg = config({"game": {"display_mode": SC2}})
    runner.run_copilot_game(cfg, realtime=False, interactive=True, print_summary=False)
    assert fake_burnysc2[-1] == {"-displayMode": "1"}
    said = capsys.readouterr().out
    assert "[copilot] display: borderless (-displayMode 1; SC2's own setting, displaymode=1" in said


# ---------------------------------------------------------------- which screen (2026-12-06)

# Steven's two (the screen's own pixels): the laptop's, primary, and one to its left
LAPTOP = screens.Monitor(
    "DISPLAY1", screens.Rect(0, 0, 2880, 1800), screens.Rect(0, 0, 2880, 1720), primary=True
)
LEFT = screens.Monitor(
    "DISPLAY2", screens.Rect(-2560, 0, 2560, 1440), screens.Rect(-2560, 0, 2560, 1400), False
)
MONITORS = [LAPTOP, LEFT]
LEFT_WORK = {"-windowx": "-2560", "-windowy": "0", "-windowwidth": "2560", "-windowheight": "1400"}
LEFT_WHOLE = {**LEFT_WORK, "-windowheight": "1440"}
LAPTOP_WHOLE = {"-windowx": "0", "-windowy": "0", "-windowwidth": "2880", "-windowheight": "1800"}


def test_the_wrapper_adds_a_monitors_window_arguments(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The one wrapper of SC2Process.__init__ sets the window arguments beside -displayMode;
    windowed on a chosen monitor is wrapped too; windowed where SC2 keeps it is not."""
    from sc2.sc2process import SC2Process

    monkeypatch.setattr(SC2Process, "__init__", burnysc2_init)
    with compat.display_mode(0, LEFT_WORK):
        assert SC2Process.__init__ is not burnysc2_init
        assert SC2Process()._arguments == {"-displayMode": "0", **LEFT_WORK}
    assert SC2Process.__init__ is burnysc2_init
    with compat.display_mode(0, {}):
        assert SC2Process.__init__ is burnysc2_init
    with compat.display_mode(2, LAPTOP_WHOLE):  # burnysc2 adds none when fullscreen: we do
        assert SC2Process(fullscreen=True)._arguments == {"-displayMode": "2", **LAPTOP_WHOLE}
    assert SC2Process.__init__ is burnysc2_init

    def no_arguments(self: Any, *_: Any, **__: Any) -> None:
        pass

    monkeypatch.setattr(SC2Process, "__init__", no_arguments)
    with compat.display_mode(0, LEFT_WORK):
        SC2Process()
    assert "-displayMode 0 -windowx -2560 -windowy 0" in capsys.readouterr().out


def test_the_runner_hands_sc2_the_screen(
    fake_burnysc2: list[dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A person's game: the chosen monitor's work area when windowed, its whole screen in
    fullscreen and borderless (SC2's own display setting: as it resolves), nothing for sc2 or a
    monitor that is gone; the console line says the screen and the arguments. The same config
    in an unattended game: -displayMode 0 alone, nothing said, the monitors not looked at.
    Each mode's arguments and each way a monitor is found: tests/test_screens.py
    (test_the_arguments_for_each_display_mode, test_the_screen_a_game_gets,
    test_a_remembered_monitor_is_found_again)."""
    own = "displaymode=1\nwindowx=0\nwindowy=0\nwindowwidth=2514\nwindowheight=1413\n"
    monkeypatch.setattr(display, "variables_path", lambda: variables(tmp_path, own))
    looked: list[int] = []

    def listed() -> list[screens.Monitor]:
        looked.append(1)
        return MONITORS

    monkeypatch.setattr(screens, "monitors", listed)

    def said(mode: str, screen: str | None, expected: dict[str, str]) -> str:
        game = (
            {"display_mode": mode} if screen is None else {"display_mode": mode, "screen": screen}
        )
        runner.run_copilot_game(
            config({"game": game}), realtime=False, interactive=True, print_summary=False
        )
        assert fake_burnysc2[-1] == expected, (mode, screen)
        out = capsys.readouterr().out
        return next(s for s in out.splitlines() if s.startswith("[copilot] display: "))

    line = said(WINDOWED, LEFT.value, {"-displayMode": "0", **LEFT_WORK})
    assert line == (
        "[copilot] display: windowed (-displayMode 0; chosen); screen: DISPLAY2 2560x1440 at "
        "-2560,0 (chosen, its work area): -windowx -2560 -windowy 0 -windowwidth 2560 "
        "-windowheight 1400"
    )
    line = said(SC2, LEFT.value, {"-displayMode": "1", **LEFT_WHOLE})  # SC2's own: displaymode=1
    assert "; screen: " in line and all(f"{k} {v}" in line for k, v in LEFT_WHOLE.items())
    assert "; screen: sc2" in said(FULLSCREEN, "sc2", {"-displayMode": "2"})
    gone = said(WINDOWED, "DISPLAY7", {"-displayMode": "0"})  # where SC2 keeps its window
    assert "screen: sc2, SC2's own window position, nothing sent (DISPLAY7 is not connected" in gone
    plain = said(WINDOWED, None, {"-displayMode": "0"})
    assert "nothing sent (Variables.txt's windowx/windowy: DISPLAY1)" in plain
    del looked[:]
    cfg = config({"game": {"display_mode": FULLSCREEN, "screen": LEFT.value}})
    runner.run_copilot_game(cfg, realtime=False, print_summary=False)  # unattended
    assert fake_burnysc2[-1] == {"-displayMode": "0"}
    assert "[copilot] display:" not in capsys.readouterr().out and looked == []


def test_the_runner_moves_sc2s_window_only_for_a_chosen_monitor(
    fake_burnysc2: list[dict[str, str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Deviation 215: a person's game on a chosen monitor hands the process SC2Process._launch
    started to the window mover (copilot/sc2_window.py; its thread faked here), with the
    monitor and the display mode as resolved; sc2 and unattended games: none. A monitor that
    is gone and game.screen_move false: sc2_window.for_game (tests/test_sc2_window.py)."""
    import sys

    from sc2.sc2process import SC2Process

    from copilot import sc2_window

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(display, "variables_path", lambda: variables(tmp_path, "displaymode=1\n"))
    process = SimpleNamespace(pid=4242)
    monkeypatch.setattr(SC2Process, "_launch", lambda self: process)

    def fake_run_game(map_settings: Any, players: list[Any], **_: Any) -> None:
        started = SC2Process(fullscreen=players[0].fullscreen)
        assert started._launch() is process  # as burnysc2's __aenter__ does

    fake_play_games(monkeypatch, fake_run_game)
    handed: list[tuple[Any, str, str]] = []

    def start(self: sc2_window.WindowMover, launched: Any) -> None:
        handed.append((launched, self.monitor.device, self.mode))

    monkeypatch.setattr(sc2_window.WindowMover, "start", start)
    left = LEFT.value
    cases: list[tuple[dict[str, Any], bool, list[tuple[Any, str, str]]]] = [
        ({"display_mode": WINDOWED, "screen": "primary"}, True, [(process, "DISPLAY1", WINDOWED)]),
        ({"display_mode": SC2, "screen": "DISPLAY2"}, True, [(process, "DISPLAY2", BORDERLESS)]),
        ({"display_mode": BORDERLESS, "screen": "sc2"}, True, []),
        ({"display_mode": BORDERLESS, "screen": left}, False, []),  # unattended
    ]
    for game, interactive, expected in cases:
        del handed[:]
        cfg = config({"game": game})
        runner.run_copilot_game(cfg, realtime=False, interactive=interactive, print_summary=False)
        assert handed == expected, game
    assert SC2Process._launch(None) is process  # type: ignore[arg-type]  (put back after)
