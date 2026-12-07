"""Which screen StarCraft II opens on (copilot/screens.py, copilot/display.py; Steven,
2026-12-06: "要支持选择哪个屏幕吗？", "现在就加"). Windows' monitor list read through a fake
user32 (and the real one only looked at), game.screen's values and how a remembered monitor is
found again, the arguments for each display mode, Variables.txt's window place (read, never
written), the config key and the commands. The arguments reaching burnysc2's SC2Process:
tests/test_display.py; the start window's choice: tests/test_gui.py and tests/test_launcher.py.
No SC2 starts here."""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import ctypes
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import config
from pydantic import ValidationError

from copilot import display, runner, screens
from copilot import main as cli
from copilot.display import NO_MONITORS, resolve_screen, sc2_monitor, sc2_window, screen_for_game
from copilot.screens import (
    MONITORINFOEXW,
    PRIMARY,
    SC2,
    Monitor,
    Rect,
    find,
    is_value,
    monitors,
    normalize,
    window_arguments,
)

# Steven's two (2026-12-06, the screen's own pixels): the laptop's 2880x1800 at 200%, primary,
# and a 2560x1440 one to its left
LAPTOP = Monitor("DISPLAY1", Rect(0, 0, 2880, 1800), Rect(0, 0, 2880, 1720), primary=True)
LEFT = Monitor("DISPLAY2", Rect(-2560, 0, 2560, 1440), Rect(-2560, 0, 2560, 1400), primary=False)
STEVENS = [LAPTOP, LEFT]


# ---------------------------------------------------------------- Windows' monitor list


class FakeUser32:
    """EnumDisplayMonitors, GetMonitorInfoW and SetThreadDpiAwarenessContext as Windows answers
    them: each monitor is (device, bounds, work area, flags), the rectangles left, top, right,
    bottom. `calls`: the DPI contexts set, in order."""

    def __init__(
        self,
        answers: list[tuple[str, tuple[int, ...], tuple[int, ...], int]],
        enum_result: int = 1,
        info_result: int = 1,
        contexts: dict[int, int] | None = None,
    ) -> None:
        self.answers = answers
        self.enum_result, self.info_result = enum_result, info_result
        self.contexts = contexts if contexts is not None else {-4: 17}  # v2 works: 17 before
        self.calls: list[int] = []
        self.enumerated_in: list[int] = []  # the context set while enumerating

    def SetThreadDpiAwarenessContext(self, context: int) -> int:
        self.calls.append(context)
        return self.contexts.get(context, 0)

    def EnumDisplayMonitors(self, hdc: Any, clip: Any, callback: Any, data: int) -> int:
        self.enumerated_in.append(self.calls[-1] if self.calls else 0)
        for handle in range(len(self.answers)):
            callback(handle + 1, None, None, data)  # a real ctypes callback, called as Windows
        return self.enum_result

    def GetMonitorInfoW(self, handle: int, info: Any) -> int:
        device, bounds, work, flags = self.answers[handle - 1]
        filled = info.contents
        assert isinstance(filled, MONITORINFOEXW)
        assert filled.cbSize == ctypes.sizeof(MONITORINFOEXW)  # as Windows wants it
        for name, (left, top, right, bottom) in (("rcMonitor", bounds), ("rcWork", work)):
            rect = getattr(filled, name)
            rect.left, rect.top, rect.right, rect.bottom = left, top, right, bottom
        filled.dwFlags = flags
        filled.szDevice = device
        return self.info_result


STEVENS_ANSWER = [  # what his Windows answers, per-monitor DPI aware, the external one first
    ("\\\\.\\DISPLAY2", (-2560, 0, 0, 1440), (-2560, 0, 0, 1400), 0),
    ("\\\\.\\DISPLAY1", (0, 0, 2880, 1800), (0, 0, 2880, 1720), 1),
]


def test_the_monitors_from_windows_answer() -> None:
    """Device names without \\\\.\\, bounds and work area as left, top, width, height, the
    primary flag; the primary first, then from the left."""
    user32 = FakeUser32(STEVENS_ANSWER)
    assert monitors(user32) == STEVENS
    third = ("\\\\.\\DISPLAY3", (2880, 0, 4800, 1080), (2880, 0, 4800, 1040), 0)
    assert [m.device for m in monitors(FakeUser32([*STEVENS_ANSWER, third]))] == [
        "DISPLAY1",
        "DISPLAY2",
        "DISPLAY3",
    ]


def test_the_list_is_read_per_monitor_dpi_aware_and_set_back() -> None:
    """In the screen's own pixels: the thread per-monitor aware (v2, else v1) while Windows
    answers, then its own context again; an older Windows without either: the list anyway."""
    user32 = FakeUser32(STEVENS_ANSWER)
    monitors(user32)
    assert user32.calls == [-4, 17] and user32.enumerated_in == [-4]
    v1 = FakeUser32(STEVENS_ANSWER, contexts={-3: 9})  # Windows 10 1607: no v2
    assert monitors(v1) == STEVENS and v1.calls == [-4, -3, 9]
    neither = FakeUser32(STEVENS_ANSWER, contexts={})
    assert monitors(neither) == STEVENS and neither.calls == [-4, -3]  # nothing to set back
    fake = FakeUser32(STEVENS_ANSWER)  # a Windows before 1607: no SetThreadDpiAwarenessContext
    older = SimpleNamespace(
        EnumDisplayMonitors=fake.EnumDisplayMonitors, GetMonitorInfoW=fake.GetMonitorInfoW
    )
    assert monitors(older) == STEVENS


def test_a_failed_call_is_no_monitors(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows says no, a monitor's information cannot be read, the call raises, or this is not
    Windows: [] (only sc2 can be chosen). The thread's DPI context is set back either way."""
    refused = FakeUser32(STEVENS_ANSWER, enum_result=0)
    assert monitors(refused) == [] and refused.calls == [-4, 17]
    assert monitors(FakeUser32(STEVENS_ANSWER, info_result=0)) == []

    class Broken(FakeUser32):
        def EnumDisplayMonitors(self, *_: Any) -> int:
            raise OSError("no")

    broken = Broken(STEVENS_ANSWER)
    assert monitors(broken) == [] and broken.calls == [-4, 17]
    assert monitors(SimpleNamespace()) == []  # no such functions
    monkeypatch.setattr(screens.sys, "platform", "darwin")
    assert monitors() == []


def test_the_real_list_on_windows() -> None:
    """This computer's own (CI's runner has one virtual screen): looked at, nothing assumed but
    that each is a real rectangle with its work area inside, and one at most is primary."""
    found = monitors()
    if screens.sys.platform != "win32":
        assert found == []
        return
    for m in found:
        assert m.bounds.width > 0 and m.bounds.height > 0 and m.device.startswith("DISPLAY")
        assert m.bounds.contains(m.work.left, m.work.top)
        assert m.work.right <= m.bounds.right and m.work.bottom <= m.bounds.bottom
    assert sum(m.primary for m in found) <= 1


# ---------------------------------------------------------------- the values


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("sc2", SC2),
        ("SC2", SC2),
        (" Primary ", PRIMARY),
        ("DISPLAY2", "DISPLAY2"),
        ("display2", "DISPLAY2"),
        ("\\\\.\\DISPLAY2", "DISPLAY2"),  # as Windows writes it
        ("DISPLAY02", "DISPLAY2"),
        ("DISPLAY2@-2560,0,2560x1440", "DISPLAY2@-2560,0,2560x1440"),
        ("\\\\.\\display2@-2560,0,2560X1440", "DISPLAY2@-2560,0,2560x1440"),
    ],
)
def test_the_values_as_they_are_kept(given: str, kept: str) -> None:
    assert normalize(given) == kept and is_value(given)


@pytest.mark.parametrize(
    "wrong",
    [
        "",
        "DISPLAY",
        "DISPLAYx",
        "2",
        "left",
        "monitor 2",
        "DISPLAY2@-2560,0",
        "DISPLAY2@-2560,0,2560",
        "DISPLAY2@0,0,0x1440",
        "DISPLAY2@0,0,2560x0",
        "DISPLAY2 @0,0,1x1",
        "primary2",
    ],
)
def test_a_wrong_value_is_refused(wrong: str) -> None:
    with pytest.raises(ValueError, match="screen"):
        normalize(wrong)
    assert not is_value(wrong)


def test_is_value_takes_only_strings() -> None:
    assert not is_value(None) and not is_value(2) and not is_value(["sc2"])


def test_each_monitor_has_a_value_that_finds_it_again() -> None:
    assert [m.value for m in STEVENS] == ["primary", "DISPLAY2@-2560,0,2560x1440"]
    for m in STEVENS:
        assert normalize(m.value) == m.value and find(m.value, STEVENS) == m


def test_a_remembered_monitor_is_found_again() -> None:
    """The device at its place; else a monitor at that place (Windows numbered it again); else
    the device wherever it is now (its resolution changed); else gone (None). sc2: None."""
    remembered = LEFT.value
    assert find(remembered, STEVENS) == LEFT
    renumbered = Monitor("DISPLAY3", LEFT.bounds, LEFT.work, primary=False)
    elsewhere = Monitor("DISPLAY2", Rect(2880, 0, 1920, 1080), Rect(2880, 0, 1920, 1040), False)
    assert find(remembered, [LAPTOP, renumbered, elsewhere]) == renumbered  # its place first
    smaller = Monitor("DISPLAY2", Rect(-1920, 0, 1920, 1080), Rect(-1920, 0, 1920, 1040), False)
    assert find(remembered, [LAPTOP, smaller]) == smaller  # its resolution changed
    assert find(remembered, [LAPTOP]) is None  # unplugged
    assert find(remembered, []) is None
    assert find("DISPLAY2", [LAPTOP, smaller]) == smaller  # a device wherever it is
    assert find("display1", STEVENS) == LAPTOP
    assert find(PRIMARY, [LEFT, LAPTOP]) == LAPTOP and find(PRIMARY, [LEFT]) is None
    assert find(SC2, STEVENS) is None


def test_the_side_of_the_main_screen() -> None:
    def at(left: int, top: int) -> Monitor:
        return Monitor("DISPLAY9", Rect(left, top, 1920, 1080), Rect(left, top, 1920, 1040), False)

    assert LEFT.side(LAPTOP) == "left"
    assert at(2880, 0).side(LAPTOP) == "right"
    assert at(0, -1080).side(LAPTOP) == "above"
    assert at(500, 1800).side(LAPTOP) == "below"
    assert at(100, 100).side(LAPTOP) is None  # overlapping (a mirrored one)
    assert LAPTOP.side(LAPTOP) is None and LEFT.side(None) is None


def test_the_arguments_for_each_display_mode() -> None:
    """Windowed: the work area (less the taskbar); fullscreen and borderless: the whole screen
    (待核实: that SC2 picks the screen by them)."""
    assert window_arguments(LEFT, "windowed") == {
        "-windowx": "-2560",
        "-windowy": "0",
        "-windowwidth": "2560",
        "-windowheight": "1400",
    }
    whole = {"-windowx": "0", "-windowy": "0", "-windowwidth": "2880", "-windowheight": "1800"}
    assert window_arguments(LAPTOP, "fullscreen") == whole
    assert window_arguments(LAPTOP, "borderless") == whole


# ---------------------------------------------------------------- where SC2 keeps its window


def variables(tmp_path: Path, text: str) -> Path:
    """A Variables.txt of the test's own (never the user's Documents)."""
    path = tmp_path / "StarCraft II" / "Variables.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


STEVENS_WINDOW = "windowheight=1413\nwindowwidth=2514\nwindowx=-2560\nwindowy=0\ndisplaymode=1\n"


def test_sc2s_window_and_its_monitor(tmp_path: Path) -> None:
    """The centre of SC2's saved window (its corner without a size); the monitor it is on.
    Read, never written."""
    path = variables(tmp_path, STEVENS_WINDOW)
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    assert sc2_window(path) == (-2560 + 1257, 706)
    assert sc2_monitor(STEVENS, path) == LEFT
    assert sc2_monitor([LAPTOP], path) is None  # on no monitor there is now
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before
    corner = variables(tmp_path, "WindowX=0\nwindowy=0\n")
    assert sc2_window(corner) == (0, 0) and sc2_monitor(STEVENS, corner) == LAPTOP
    for text in ("windowx=0\n", "windowx=a\nwindowy=0\n", "displaymode=1\n", ""):
        assert sc2_window(variables(tmp_path, text)) is None, text
    assert sc2_window(tmp_path / "none.txt") is None and sc2_monitor(STEVENS, tmp_path) is None


# ---------------------------------------------------------------- one game's screen


def test_the_screen_a_game_gets(tmp_path: Path) -> None:
    """sc2: nothing sent (and which screen that is); a monitor: its arguments; a monitor that is
    gone, or no monitor list: sc2 again, the reason in the console line."""
    path = variables(tmp_path, STEVENS_WINDOW)
    own = resolve_screen(SC2, "borderless", STEVENS, path)
    assert (own.monitor, dict(own.arguments)) == (None, {})
    assert own.describe() == (
        "sc2, SC2's own window position, nothing sent (Variables.txt's windowx/windowy: DISPLAY2)"
    )
    unknown = resolve_screen(SC2, "windowed", STEVENS, tmp_path / "none.txt")
    assert unknown.describe().endswith("nothing sent (where SC2 keeps it)")
    left = resolve_screen(LEFT.value, "windowed", STEVENS, path)
    assert left.monitor == LEFT and dict(left.arguments) == window_arguments(LEFT, "windowed")
    assert left.describe() == (
        "DISPLAY2 2560x1440 at -2560,0 (chosen, its work area): "
        "-windowx -2560 -windowy 0 -windowwidth 2560 -windowheight 1400"
    )
    main = resolve_screen("PRIMARY", "fullscreen", STEVENS, path)
    assert main.choice == PRIMARY and main.monitor == LAPTOP
    assert main.describe() == (
        "DISPLAY1 2880x1800 at 0,0 (primary, the whole screen): "
        "-windowx 0 -windowy 0 -windowwidth 2880 -windowheight 1800"
    )
    gone = resolve_screen(LEFT.value, "windowed", [LAPTOP], path)
    assert (gone.monitor, dict(gone.arguments)) == (None, {})
    assert "DISPLAY2@-2560,0,2560x1440 is not connected now" in gone.describe()
    nothing = resolve_screen(PRIMARY, "windowed", [], path)
    assert nothing.monitor is None and NO_MONITORS in nothing.describe()
    with pytest.raises(ValueError, match="screen"):
        resolve_screen("left", "windowed", STEVENS, path)


def test_an_unattended_game_sends_nothing(tmp_path: Path) -> None:
    """Whatever game.screen says: a game nobody plays opens where SC2 keeps its window, as
    before; the monitors are not even looked at."""
    for value in (SC2, PRIMARY, LEFT.value):
        cfg = config({"game": {"screen": value}})
        unattended = screen_for_game(cfg, False, "windowed", found=None)
        assert (unattended.monitor, dict(unattended.arguments)) == (None, {})
        played = screen_for_game(cfg, True, "windowed", STEVENS, tmp_path / "none.txt")
        assert played == resolve_screen(value, "windowed", STEVENS, tmp_path / "none.txt")


def test_the_monitors_are_listed_when_not_given(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(screens, "monitors", lambda: [LAPTOP])
    assert resolve_screen(PRIMARY, "windowed", path=tmp_path / "none.txt").monitor == LAPTOP


# ---------------------------------------------------------------- the config and the commands


def test_the_config_key() -> None:
    from copilot.config import load_config

    assert load_config().game.screen == SC2  # default.yaml: where SC2 keeps its window
    assert config({"game": {"screen": "display2"}}).game.screen == "DISPLAY2"
    assert config({"game": {"screen": "Primary"}}).game.screen == PRIMARY
    with pytest.raises(ValidationError, match="screen"):
        config({"game": {"screen": "left"}})


def played_config(monkeypatch: pytest.MonkeyPatch, argv: list[str]) -> Any:
    seen: list[Any] = []

    def fake_game(cfg: Any, **kw: Any) -> Any:
        seen.append(cfg)
        return SimpleNamespace(error=None)

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    assert cli.main(argv) == 0
    return seen[-1]


def test_play_screen_reaches_the_config(monkeypatch: pytest.MonkeyPatch) -> None:
    assert played_config(monkeypatch, ["play"]).game.screen == SC2
    for given, kept in (("primary", PRIMARY), ("\\\\.\\display2@-2560,0,2560x1440", LEFT.value)):
        assert played_config(monkeypatch, ["play", "--screen", given]).game.screen == kept
    both = played_config(monkeypatch, ["play", "--display", "borderless", "--screen", "DISPLAY2"])
    assert (both.game.display_mode, both.game.screen) == ("borderless", "DISPLAY2")


def test_a_wrong_screen_on_the_command_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(runner, "run_copilot_game", lambda *a, **k: pytest.fail("started"))
    with pytest.raises(SystemExit) as exc:
        cli.main(["play", "--screen", "left"])
    assert exc.value.code == 2 and "--screen" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["autotest", "simtest"])
def test_unattended_commands_take_no_screen(
    command: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Rejected where --display is: a game nobody plays has no screen of anyone's to take."""
    monkeypatch.setattr(runner, "run_copilot_game", lambda *a, **k: pytest.fail("started"))
    with pytest.raises(SystemExit) as exc:
        cli.main([command, "--screen", "primary"])
    assert exc.value.code == 2 and "--screen" in capsys.readouterr().err


def test_the_sandbox_and_the_drill_take_screen(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A person's scenarios follow --screen (else game.screen); a sandbox with --waves is a
    trial run: where SC2 keeps its window unless --screen says otherwise."""
    import scenarios.banelings as banelings
    import scenarios.sandbox as sandbox

    seen: list[tuple[str, str]] = []

    def fake_run(cfg: Any, **_: Any) -> int:
        seen.append((cfg.game.display_mode, cfg.game.screen))
        return 0

    monkeypatch.setattr(sandbox, "run", fake_run)
    monkeypatch.setattr(banelings, "run", fake_run)
    own = tmp_path / "screen.yaml"  # a --config of the test's own: game.screen primary
    own.write_text("game:\n  screen: primary\n", encoding="utf-8")
    primary = ["--config", str(own)]
    for argv in (
        ["scenario", "sandbox", "--screen", "primary"],
        ["scenario", "sandbox", *primary],
        ["scenario", "sandbox", "--waves", "2", *primary],
        ["scenario", "sandbox", "--waves", "2", "--screen", "DISPLAY2"],
        ["scenario", "sandbox", "--waves", "2", "--display", "fullscreen", *primary],
        ["scenario", "banelings", "--drill", "--screen", "DISPLAY2"],
    ):
        assert cli.main(argv) == 0, argv
    assert seen == [
        ("sc2", PRIMARY),
        ("sc2", PRIMARY),
        ("windowed", SC2),
        ("windowed", "DISPLAY2"),
        ("fullscreen", SC2),
        ("sc2", "DISPLAY2"),
    ]


def test_copilot_screens_lists_them(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Each monitor's value for --screen, its place and work area, its side; sc2 last, with the
    screen SC2's window is on. No monitors: says only sc2 can be chosen. ASCII only."""
    monkeypatch.setattr(screens, "monitors", lambda: STEVENS)
    monkeypatch.setattr(display, "variables_path", lambda: variables(tmp_path, STEVENS_WINDOW))
    assert cli.main(["screens"]) == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[1].split() == [
        "primary",
        "DISPLAY1",
        "2880x1800",
        "at",
        "0,0,",
        "work",
        "area",
        "2880x1720",
        "at",
        "0,0;",
        "primary",
    ]
    assert lines[2].startswith("  DISPLAY2@-2560,0,2560x1440  DISPLAY2 2560x1440 at -2560,0")
    assert lines[2].endswith("left of the primary")
    assert lines[3].split()[0] == "sc2" and lines[3].endswith("now on DISPLAY2")
    assert out.isascii()
    monkeypatch.setattr(screens, "monitors", lambda: [])
    assert cli.main(["screens"]) == 0
    assert "only --screen sc2" in capsys.readouterr().out
