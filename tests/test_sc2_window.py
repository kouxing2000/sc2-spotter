"""StarCraft II's window moved onto the chosen screen once it shows (copilot/sc2_window.py;
Steven, 2026-12-07: borderless on DISPLAY2 opened on the primary screen; deviation 215). The
mover's loop against a fake Windows with a fake clock: no window of this machine is looked at
or moved, except the read-only checks of Windows' own answers at the end."""

from __future__ import annotations

import ctypes
import inspect
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

import pytest
from fakes import config

from copilot import compat, sc2_window, screens
from copilot.display import BORDERLESS, FULLSCREEN, WINDOWED, Screen
from copilot.sc2_window import Timing, Window, WindowMover, main_window, place_window
from copilot.screens import Monitor, Rect

# Steven's two (the screens' own pixels): the laptop's, primary, and one to its left
LAPTOP = Monitor("DISPLAY1", Rect(0, 0, 2880, 1800), Rect(0, 0, 2880, 1720), primary=True)
LEFT = Monitor("DISPLAY2", Rect(-2560, 0, 2560, 1440), Rect(-2560, 0, 2560, 1400), primary=False)
# SC2's window as the autotest's: maximized on the laptop's screen
ON_LAPTOP = Window(1, Rect(-13, -13, 2906, 1746), maximized=True, kind="StarCraft II")
SC2_PID = 4242


class Clock:
    """Fake time: `sleep` moves it on."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept = 0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        self.slept += 1


@dataclass
class FakeWindows:
    """Windows as the mover sees it: `script(now)` gives SC2's windows at that time (before any
    move); a move puts the window at its rect, on the monitor that rect is on, unless `back`
    says SC2 puts it back (each move: True = back where it was)."""

    clock: Clock
    script: Callable[[float], list[Window]]
    back: list[bool] = field(default_factory=list)
    moved: list[tuple[Window, Rect]] = field(default_factory=list)
    fail: str | None = None
    pids: list[int] = field(default_factory=list)
    placed: Window | None = None

    def windows(self, pid: int) -> list[Window]:
        self.pids.append(pid)
        found = self.script(self.clock.now)
        if self.placed is not None and found:
            return [self.placed]
        return found

    def monitor_of(self, handle: int) -> Monitor | None:
        found = self.windows(SC2_PID)
        window = next((w for w in found if w.handle == handle), None)
        if window is None:
            return None
        x, y = window.rect.left + window.rect.width // 2, window.rect.top + window.rect.height // 2
        return next((m for m in (LAPTOP, LEFT) if m.bounds.contains(x, y)), LAPTOP)

    def put(self, window: Window, rect: Rect) -> str | None:
        self.moved.append((window, rect))
        if self.fail is not None:
            return self.fail
        goes_back = self.back.pop(0) if self.back else False
        if not goes_back:
            maximized = window.maximized
            self.placed = replace(window, rect=maximized_on(rect) if maximized else rect)
        return None


def maximized_on(area: Rect) -> Rect:
    """A maximized window's rect: its frame (13 px here, as at 200%) outside the work area."""
    return Rect(area.left - 13, area.top - 13, area.width + 26, area.height + 26)


def run(
    windows: Callable[[float], list[Window]],
    chosen: Monitor = LEFT,
    mode: str = BORDERLESS,
    alive: Callable[[], bool] = lambda: True,
    started_at: float = 0.0,
    **fake: Any,
) -> tuple[str, FakeWindows, Clock]:
    """The mover against FakeWindows; the game starts at `started_at` (fake seconds)."""
    clock = Clock()
    api = FakeWindows(clock, windows, **fake)
    line = place_window(
        api,
        SC2_PID,
        chosen,
        mode,
        alive,
        Timing(),
        clock,
        clock.sleep,
        started=lambda: clock.now >= started_at,
    )
    return line, api, clock


def shown_after(seconds: float, window: Window = ON_LAPTOP) -> Callable[[float], list[Window]]:
    return lambda now: [window] if now >= seconds else []


# ---------------------------------------------------------------- the loop


def test_borderless_on_the_primary_is_moved_to_the_whole_chosen_screen() -> None:
    """Steven's game (runs/20261207-214448): borderless, DISPLAY2 chosen, SC2 on DISPLAY1."""
    borderless = Window(7, Rect(0, 0, 2880, 1800), kind="StarCraft II")
    line, api, clock = run(shown_after(2.0, borderless))
    assert [rect for _, rect in api.moved] == [LEFT.bounds]
    assert api.moved[0][0].handle == 7 and set(api.pids) == {SC2_PID}
    assert line == (
        "moved SC2 from DISPLAY1 to DISPLAY2 (borderless: the screen -2560,0,2560x1440); "
        "now window -2560,0,2560x1440"
    )
    # found at 2 s, settled 1 s, watched 8 s after the move: done, no thread left waiting
    assert 11.0 <= clock.now <= 11.6


def test_windowed_goes_to_the_work_area_and_stays_maximized() -> None:
    line, api, _ = run(shown_after(1.0), mode=WINDOWED)
    [(window, rect)] = api.moved
    assert window.maximized and rect == LEFT.work  # restored, moved, maximized again
    assert "to DISPLAY2 (windowed: its work area -2560,0,2560x1400)" in line
    assert line.endswith("now window -2573,-13,2586x1426, maximized")


def test_fullscreen_goes_to_the_whole_screen_too() -> None:
    line, api, _ = run(shown_after(1.0), mode=FULLSCREEN)
    assert [rect for _, rect in api.moved] == [LEFT.bounds] and "(fullscreen: the screen" in line


def test_already_on_the_chosen_monitor_nothing_is_done() -> None:
    line, api, clock = run(shown_after(1.5), chosen=LAPTOP, mode=WINDOWED)
    assert api.moved == []
    assert line == (
        "SC2 already on DISPLAY1 (windowed; window -13,-13,2906x1746, maximized), not moved"
    )
    assert 10.5 <= clock.now <= 10.75  # found at 1.5 s, settled 1 s, watched 8 s


def test_it_watches_until_the_game_has_started() -> None:
    """SC2 may place its window again as the game starts (17 s after SC2 did in the windowed
    test): watched until AFTER_START_S after the bot's first step."""
    line, api, clock = run(shown_after(2.0), started_at=15.0)
    assert len(api.moved) == 1 and line.startswith("moved SC2 from DISPLAY1 to DISPLAY2")
    assert 18.0 <= clock.now <= 18.25  # moved at 3 s; the game started at 15 s, 3 s more

    def placed_again(now: float) -> list[Window]:
        """On the chosen screen at first; at 12 s SC2 puts it on the laptop's (game start)."""
        if now < 1.0:
            return []
        if now < 12.0:
            return [Window(1, LEFT.bounds, kind="StarCraft II")]
        return [Window(1, LAPTOP.bounds, kind="StarCraft II")]

    line, api, clock = run(placed_again, started_at=14.0)
    assert [rect for _, rect in api.moved] == [LEFT.bounds]
    assert line == (
        "moved SC2 from DISPLAY1 to DISPLAY2 (borderless: the screen -2560,0,2560x1440) "
        "(it was there at first; SC2 moved it as the game started); now window "
        "-2560,0,2560x1440"
    )
    assert 20.0 <= clock.now <= 20.25  # moved at 12 s, watched 8 s


def test_a_game_that_never_starts_is_watched_at_most_longest_s() -> None:
    line, api, clock = run(shown_after(1.0), started_at=10_000.0)
    assert len(api.moved) == 1 and line.startswith("moved SC2 from DISPLAY1 to DISPLAY2")
    assert 120.0 <= clock.now <= 120.25


def test_not_found_it_gives_up_after_the_wait() -> None:
    line, api, clock = run(lambda _now: [])
    assert api.moved == []
    assert line == (
        "SC2's window not found in 20 s; not moved to DISPLAY2 (it opens where SC2 puts it)"
    )
    assert 20.0 <= clock.now <= 20.5 and clock.slept == 80  # every 0.25 s, then no more


def test_it_waits_for_sc2_to_place_its_window_first() -> None:
    """SC2 sizes its window after it shows: no move until its place is unchanged 1 s."""

    def growing(now: float) -> list[Window]:
        if now < 1.0:
            return []
        if now < 3.0:  # still moving: a new place every poll
            return [replace(ON_LAPTOP, rect=Rect(int(now * 100), 0, 1000, 800))]
        return [ON_LAPTOP]

    seen: list[float] = []
    clock = Clock()
    api = FakeWindows(clock, growing)
    real_put = api.put

    def put(window: Window, rect: Rect) -> str | None:
        seen.append(clock.now)
        return real_put(window, rect)

    api.put = put  # type: ignore[method-assign]
    place_window(api, SC2_PID, LEFT, BORDERLESS, lambda: True, Timing(), clock, clock.sleep)
    assert seen == [4.0]  # the place it kept from 3.0 s, 1 s later

    restless = Clock()  # it never keeps a place: moved SETTLE_MAX_S after it showed
    jumpy = FakeWindows(
        restless, lambda now: [replace(ON_LAPTOP, rect=Rect(int(now * 100), 0, 1000, 800))]
    )
    place_window(jumpy, SC2_PID, LEFT, BORDERLESS, lambda: True, Timing(), restless, restless.sleep)
    assert len(jumpy.moved) == 1


def test_put_back_by_sc2_it_is_moved_again_then_left() -> None:
    line, api, _ = run(shown_after(1.0), back=[True])
    assert len(api.moved) == 2
    assert "moved SC2 from DISPLAY1 to DISPLAY2" in line and ", 2 moves (SC2 put it back)" in line
    line, api, _ = run(shown_after(1.0), back=[True, True, True, True])
    assert len(api.moved) == 3  # MOVES at most
    assert line == (
        "SC2 did not stay on DISPLAY2: on DISPLAY1 after 3 moves "
        "(window -13,-13,2906x1746; borderless)"
    )


def test_sc2_ending_or_a_failed_move_is_said() -> None:
    line, api, _ = run(lambda _now: [], alive=lambda: False)
    assert line == "SC2 ended before its window showed; not moved to DISPLAY2" and not api.moved
    line, api, _ = run(shown_after(1.0), fail="SetWindowPos failed (error 5)")
    assert line == (
        "SC2's window not moved to DISPLAY2 (borderless: the screen -2560,0,2560x1440): "
        "SetWindowPos failed (error 5)"
    )
    assert len(api.moved) == 1


def test_the_games_window_among_a_process_windows() -> None:
    tiny = Window(2, Rect(0, 0, 40, 40))
    minimized = Window(3, Rect(-32000, -32000, 3000, 2000), minimized=True)
    small = Window(4, Rect(0, 0, 800, 600))
    assert main_window([tiny, minimized, small, ON_LAPTOP]) == ON_LAPTOP
    assert main_window([tiny, minimized]) is None and main_window([]) is None


# ---------------------------------------------------------------- the thread


def test_the_mover_runs_in_its_own_thread_and_says_one_line() -> None:
    clock = Clock()
    api = FakeWindows(clock, shown_after(0.0), back=[])
    said: list[str] = []
    timing = Timing(poll_s=0.0, settle_s=0.0, watch_s=0.0, after_start_s=0.0)
    mover = WindowMover(LEFT, BORDERLESS, timing, api=lambda: api, out=said.append)

    @dataclass
    class Process:
        pid: int
        polls: int = 0

        def poll(self) -> int | None:
            self.polls += 1
            return None

    process = Process(SC2_PID)
    thread = mover.start(process)
    assert thread.daemon and thread.name == "sc2-window"
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert set(api.pids) == {SC2_PID} and process.polls > 0
    assert said == mover.lines and len(said) == 1
    assert said[0].startswith("[copilot] screen: moved SC2 from DISPLAY1 to DISPLAY2")


def test_an_error_in_the_mover_is_said_not_raised() -> None:
    def broken() -> Any:
        raise OSError("no user32")

    said: list[str] = []
    mover = WindowMover(LEFT, WINDOWED, api=broken, out=said.append)
    assert (
        mover.run(SC2_PID)
        == "[copilot] screen: SC2's window not moved to DISPLAY2: OSError: no user32"
    )
    assert said == [mover.lines[0]]


def test_only_a_chosen_monitor_gets_a_mover(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    cfg = config({"game": {"screen_wait_s": 12.5}})
    chosen = Screen("DISPLAY2", LEFT, screens.window_arguments(LEFT, BORDERLESS), "chosen")
    mover = sc2_window.for_game(cfg, chosen, BORDERLESS)
    assert mover is not None and mover.monitor == LEFT and mover.mode == BORDERLESS
    assert mover.timing.wait_s == 12.5
    own = Screen("sc2", None, {}, "where SC2 keeps it")  # sc2, a monitor gone, unattended
    assert sc2_window.for_game(cfg, own, BORDERLESS) is None
    off = config({"game": {"screen_move": False}})
    assert sc2_window.for_game(off, chosen, BORDERLESS) is None
    monkeypatch.setattr(sys, "platform", "darwin")
    assert sc2_window.for_game(cfg, chosen, BORDERLESS) is None


def test_the_config_keys() -> None:
    game = config().game
    assert game.screen_move is True and game.screen_wait_s == 20.0
    with pytest.raises(ValueError, match="screen_wait_s"):
        config({"game": {"screen_wait_s": 0}})


# ---------------------------------------------------------------- burnysc2's launch


def test_on_launch_hands_over_the_process_while_the_game_starts(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from sc2.sc2process import SC2Process

    process = object()

    def burnysc2_launch(self: Any) -> Any:
        return process

    monkeypatch.setattr(SC2Process, "_launch", burnysc2_launch)
    got: list[Any] = []
    with compat.on_launch(got.append):
        assert SC2Process._launch is not burnysc2_launch
        assert SC2Process._launch(object()) is process  # type: ignore[arg-type]
    assert got == [process] and SC2Process._launch is burnysc2_launch
    with compat.on_launch(None):  # no monitor chosen: nothing wrapped
        assert SC2Process._launch is burnysc2_launch

    def broken(_process: Any) -> None:
        raise RuntimeError("no thread")

    with compat.on_launch(broken):
        assert SC2Process._launch(object()) is process  # type: ignore[arg-type]
    assert "[copilot] screen: RuntimeError: no thread" in capsys.readouterr().out
    with pytest.raises(KeyError), compat.on_launch(got.append):
        raise KeyError("the game failed")
    assert SC2Process._launch is burnysc2_launch  # put back after an error too


def test_burnysc2_still_launches_where_the_wrapper_expects() -> None:
    """compat.on_launch relies on these lines of burnysc2 7.3: a burnysc2 update that changes
    them fails here, not silently in Steven's game."""
    import sc2.sc2process

    source = inspect.getsource(sc2.sc2process.SC2Process)
    assert "self._process = self._launch()" in source
    assert "return subprocess.Popen(" in inspect.getsource(sc2.sc2process.SC2Process._launch)


# ---------------------------------------------------------------- Windows' own answers


class FakeUser32:
    """user32 for Win32Windows: windows by handle (pid, visible, owner, rect, zoomed), and the
    calls made."""

    def __init__(self, windows: dict[int, tuple[int, bool, int, Rect, bool]]) -> None:
        self.table = windows
        self.calls: list[tuple[Any, ...]] = []

    def EnumWindows(self, proc: Any, data: Any) -> int:
        for handle in self.table:
            proc(handle, data)
        return 1

    def GetWindowThreadProcessId(self, handle: int, owner: Any) -> int:
        owner._obj.value = self.table[handle][0]
        return 1

    def IsWindowVisible(self, handle: int) -> bool:
        return self.table[handle][1]

    def GetWindow(self, handle: int, _which: int) -> int:
        return self.table[handle][2]

    def GetWindowRect(self, handle: int, rect: Any) -> int:
        r = self.table[handle][3]
        target = rect._obj
        target.left, target.top, target.right, target.bottom = r.left, r.top, r.right, r.bottom
        return 1

    def IsZoomed(self, handle: int) -> bool:
        return self.table[handle][4]

    def IsIconic(self, _handle: int) -> bool:
        return False

    def GetClassNameW(self, _handle: int, buffer: Any, _size: int) -> int:
        buffer.value = "StarCraft II"
        return 12

    def ShowWindow(self, handle: int, how: int) -> int:
        self.calls.append(("ShowWindow", handle, how))
        return 1

    def SetWindowPos(self, *arguments: Any) -> int:
        self.calls.append(("SetWindowPos", *arguments))
        return 1


@pytest.mark.skipif(sys.platform != "win32", reason="ctypes.wintypes and user32: Windows")
def test_the_window_lookup_and_the_move_calls() -> None:
    """By PID: visible, top-level (no owner) windows only. A maximized one is restored, moved
    and maximized again; the coordinates as given (the thread is per-monitor aware)."""
    windows = sc2_window.Win32Windows()
    fake = FakeUser32(
        {
            10: (SC2_PID, True, 0, ON_LAPTOP.rect, True),  # the game's
            11: (SC2_PID, False, 0, Rect(0, 0, 500, 500), False),  # hidden
            12: (SC2_PID, True, 10, Rect(0, 0, 500, 500), False),  # a dialog it owns
            13: (99, True, 0, Rect(0, 0, 500, 500), False),  # another process's
        }
    )
    windows.user32 = fake
    found = windows.windows(SC2_PID)
    assert found == [Window(10, ON_LAPTOP.rect, maximized=True, kind="StarCraft II")]
    assert windows.put(found[0], LEFT.work) is None
    flags = sc2_window.SWP_NOZORDER | sc2_window.SWP_NOACTIVATE | sc2_window.SWP_NOOWNERZORDER
    assert fake.calls == [
        ("ShowWindow", 10, sc2_window.SW_RESTORE),
        ("SetWindowPos", 10, None, -2560, 0, 2560, 1400, flags),
        ("ShowWindow", 10, sc2_window.SW_MAXIMIZE),
    ]
    fake.calls.clear()
    windows.put(replace(found[0], maximized=False), LEFT.bounds)
    assert fake.calls == [("SetWindowPos", 10, None, -2560, 0, 2560, 1440, flags)]


@pytest.mark.skipif(sys.platform != "win32", reason="user32: Windows")
def test_windows_real_answers_read_only() -> None:
    """This machine's user32, only asked: this test process has no window, and the monitor of
    the desktop window is one of the monitors listed (per-monitor pixels)."""
    import threading

    answers: dict[str, Any] = {}

    def ask() -> None:  # in a thread of its own: its DPI awareness is set and left so
        sc2_window.per_monitor()
        windows = sc2_window.Win32Windows()
        answers["mine"] = windows.windows(os.getpid())
        desktop = ctypes.WinDLL("user32").GetDesktopWindow()
        answers["desktop"] = windows.monitor_of(desktop)
        answers["monitors"] = screens.monitors()

    thread = threading.Thread(target=ask)
    thread.start()
    thread.join(timeout=10)
    assert answers["mine"] == []
    assert answers["desktop"] is None or answers["desktop"] in answers["monitors"]
