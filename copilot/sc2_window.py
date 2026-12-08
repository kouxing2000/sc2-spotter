"""Move StarCraft II's window onto the chosen screen once it shows (Steven, 2026-12-07;
deviation 215).

game.screen (copilot/screens.py) sends SC2 -windowx -windowy -windowwidth -windowheight. Steven's
test: borderless on DISPLAY2 (the left 2560x1440 at -2560,0; the primary DISPLAY1 is 2880x1800 at
200%), and SC2 opened on the primary screen all the same (runs/20261207-214448). SC2 ignores the
place in borderless, likely in fullscreen too; windowed is untested. He chose: once SC2's window
shows, the copilot moves it.

  which window  the visible top-level window without an owner of the process burnysc2 started
                (its PID: compat.on_launch hands over the Popen), the largest if several,
                not minimized
  where         screens.window_area: the monitor's work area in a windowed game, its whole
                screen in borderless and fullscreen. A maximized window (IsZoomed) is restored,
                moved and maximized again (Windows maximizes it on the monitor it is on now).
                SC2 keeps a windowed window's proportions: SetWindowPos to 1440x1720 gave
                1440x1202 (the windowed test below), so only the place is sure, not the size
  when          a daemon thread (rule 5: nothing waits in on_step) looks every POLL_S for the
                window, at most game.screen_wait_s (20 s) from SC2's start, then lets SC2 place
                it first: its place unchanged SETTLE_S (at most SETTLE_MAX_S). On the chosen
                monitor then (MonitorFromWindow): not moved. Else it is moved. Either way it is
                watched until the game has started (the bot's first step) and AFTER_START_S
                more, at least WATCH_S, at most LONGEST_S from SC2's start: on another monitor
                again (SC2 placing its window again as the game starts), it is moved again,
                MOVES moves in all at most. The windowed test: the window appeared 4.9 s after
                SC2 started, the game 17 s, and SC2 did not move its window at the game's start
  the line      one console line, so in copilot.log too: `[copilot] screen: moved SC2 from
                DISPLAY1 to DISPLAY2 ...`, `SC2 already on DISPLAY2 ..., not moved`, `SC2's
                window not found ...`, `SC2 did not stay on DISPLAY2 ...`
  pixels        the thread is per-monitor DPI aware (screens.per_monitor_thread, as the monitor
                list): the window's rect and the monitors are in the screens' own pixels, as
                SC2 (per-monitor aware itself) and `copilot screens` see them

Only a person's game with a monitor chosen (play, the sandbox, the drill: the runner's
interactive games; game.screen_move true); unattended games get no monitor
(display.screen_for_game) and so no thread. It is the Win32 window API on a window of our own
child process: not simulated input, not reading SC2's memory. Exclusive fullscreen may not move
this way (its display mode stays on one output): 待核实, Steven checks it (docs/manual-test.md);
the line says where SC2's window ended up.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from copilot import screens
from copilot.screens import Monitor, Rect

if TYPE_CHECKING:
    from copilot.config import Config
    from copilot.display import Screen

POLL_S = 0.25  # how often the window is looked at
SETTLE_S = 1.0  # its place unchanged this long: SC2 has placed it
SETTLE_MAX_S = 5.0  # ...or this long after it showed
WATCH_S = 8.0  # watched at least this long after the first look (or a move)
AFTER_START_S = 3.0  # ...and until this long after the game started
LONGEST_S = 120.0  # never longer than this from SC2's start (a game that never starts)
MOVES = 3  # moves at most
MIN_SIDE = 100  # smaller windows are not the game's (a minimized one is 160x28)

# user32
GW_OWNER = 4
SW_MAXIMIZE, SW_RESTORE = 3, 9
SWP_NOZORDER, SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x0004, 0x0010, 0x0200
MONITOR_DEFAULTTONEAREST = 2


@dataclass(frozen=True)
class Window:
    """One top-level window: its handle, rect (the screens' own pixels), maximized and
    minimized, and its class name (the log line)."""

    handle: int
    rect: Rect
    maximized: bool = False
    minimized: bool = False
    kind: str = ""


class WindowApi(Protocol):
    """What the mover asks Windows (Win32Windows; a test's fake)."""

    def windows(self, pid: int) -> list[Window]: ...

    def monitor_of(self, handle: int) -> Monitor | None: ...

    def put(self, window: Window, rect: Rect) -> str | None:
        """Put `window` at `rect`; None when done, else what failed."""
        ...


@dataclass(frozen=True)
class Timing:
    wait_s: float = 20.0  # game.screen_wait_s
    poll_s: float = POLL_S
    settle_s: float = SETTLE_S
    settle_max_s: float = SETTLE_MAX_S
    watch_s: float = WATCH_S
    after_start_s: float = AFTER_START_S
    longest_s: float = LONGEST_S
    moves: int = MOVES


def main_window(found: Sequence[Window]) -> Window | None:
    """The game's window among a process's: the largest that is not minimized and not tiny."""
    shown = [
        w
        for w in found
        if not w.minimized and w.rect.width >= MIN_SIDE and w.rect.height >= MIN_SIDE
    ]
    return max(shown, key=lambda w: w.rect.width * w.rect.height, default=None)


def same_monitor(found: Monitor | None, chosen: Monitor) -> bool:
    return found is not None and found.device == chosen.device and found.bounds == chosen.bounds


def place_window(
    api: WindowApi,
    pid: int,
    chosen: Monitor,
    mode: str,
    alive: Callable[[], bool] = lambda: True,
    timing: Timing = Timing(),
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    started: Callable[[], bool] = lambda: True,
) -> str:
    """Find SC2's window (process `pid`) and move it onto `chosen` for the display `mode`
    (module docstring); the line saying what was done. `alive`: SC2 still runs; `started`:
    the game has started (the bot's first step)."""
    area = screens.window_area(chosen, mode)
    part = "its work area" if mode == screens.WINDOWED else "the screen"
    where = f"{chosen.device} ({mode}: {part} {area})"
    start = clock()
    first_seen: float | None = None
    stable_since = start
    last_rect: Rect | None = None
    looked = False  # the first look (after SC2 placed its window) was taken
    there_at_first = False
    moves = 0
    watch_until = 0.0
    started_at: float | None = None
    came_from: Monitor | None = None

    def watched(now: float) -> bool:
        """Watched long enough: WATCH_S after the last look or move, and the game started
        AFTER_START_S ago; LONGEST_S at most."""
        nonlocal started_at
        if started_at is None and started():
            started_at = now
        if now - start >= timing.longest_s:
            return True
        if now < watch_until or started_at is None:
            return False
        return now - started_at >= timing.after_start_s

    def outcome(window: Window | None) -> str:
        shown = "its window gone" if window is None else f"window {window.rect}"
        if window is not None and window.maximized:
            shown += ", maximized"
        if not moves:
            return f"SC2 already on {chosen.device} ({mode}; {shown}), not moved"
        came = f" from {came_from.device}" if came_from is not None else ""
        again = f", {moves} moves (SC2 put it back)" if moves > 1 else ""
        first = " (it was there at first; SC2 moved it as the game started)"
        return f"moved SC2{came} to {where}{again}{first if there_at_first else ''}; now {shown}"

    while True:
        now = clock()
        if not alive():
            if looked:
                return f"{outcome(None)}; SC2 ended {now - start:.1f} s after it started"
            return f"SC2 ended before its window showed; not moved to {chosen.device}"
        window = main_window(api.windows(pid))
        if window is None:
            if not looked and now - start >= timing.wait_s:
                return (
                    f"SC2's window not found in {timing.wait_s:.0f} s; not moved to "
                    f"{chosen.device} (it opens where SC2 puts it)"
                )
            if looked and watched(now):
                return outcome(None)
            sleep(timing.poll_s)
            continue
        if first_seen is None:
            first_seen = now
        if window.rect != last_rect:
            last_rect, stable_since = window.rect, now
        on = api.monitor_of(window.handle)
        if not looked:
            settling = now - stable_since < timing.settle_s
            if settling and now - first_seen < timing.settle_max_s:
                sleep(timing.poll_s)
                continue
            looked, there_at_first = True, same_monitor(on, chosen)
            watch_until = now + timing.watch_s
        if same_monitor(on, chosen):
            if watched(now):
                return outcome(window)
            sleep(timing.poll_s)
            continue
        if moves >= timing.moves:
            now_on = on.device if on is not None else "no monitor"
            return (
                f"SC2 did not stay on {chosen.device}: on {now_on} after {moves} moves "
                f"(window {window.rect}; {mode})"
            )
        if came_from is None:
            came_from = on
        failed = api.put(window, area)
        moves += 1
        if failed is not None:
            return f"SC2's window not moved to {where}: {failed}"
        watch_until = clock() + timing.watch_s
        sleep(timing.poll_s)


# ---------------------------------------------------------------- Windows


class Win32Windows:
    """WindowApi on Windows' user32 (call from the mover's thread: per_monitor_thread first)."""

    def __init__(self) -> None:
        from ctypes import wintypes

        self.wintypes = wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hwnd, rect_p = wintypes.HWND, ctypes.POINTER(wintypes.RECT)
        self.enum_proc = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
            wintypes.BOOL, hwnd, wintypes.LPARAM
        )
        signatures: dict[str, tuple[list[Any], Any]] = {
            "EnumWindows": ([self.enum_proc, wintypes.LPARAM], wintypes.BOOL),
            "GetWindowThreadProcessId": ([hwnd, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
            "IsWindowVisible": ([hwnd], wintypes.BOOL),
            "GetWindow": ([hwnd, wintypes.UINT], hwnd),
            "GetWindowRect": ([hwnd, rect_p], wintypes.BOOL),
            "IsZoomed": ([hwnd], wintypes.BOOL),
            "IsIconic": ([hwnd], wintypes.BOOL),
            "GetClassNameW": ([hwnd, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int),
            "SetWindowPos": ([hwnd, hwnd, *[ctypes.c_int] * 4, wintypes.UINT], wintypes.BOOL),
            "ShowWindow": ([hwnd, ctypes.c_int], wintypes.BOOL),
            "MonitorFromWindow": ([hwnd, wintypes.DWORD], ctypes.c_void_p),
            "GetMonitorInfoW": (
                [ctypes.c_void_p, ctypes.POINTER(screens.MONITORINFOEXW)],
                wintypes.BOOL,
            ),
        }
        for name, (arguments, result) in signatures.items():
            function = getattr(user32, name)
            function.argtypes, function.restype = arguments, result
        self.user32 = user32

    def window(self, handle: int) -> Window | None:
        user32 = self.user32
        rect = self.wintypes.RECT()
        if not user32.GetWindowRect(handle, ctypes.byref(rect)):
            return None
        name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(handle, name, 256)
        return Window(
            handle=handle,
            rect=Rect(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top),
            maximized=bool(user32.IsZoomed(handle)),
            minimized=bool(user32.IsIconic(handle)),
            kind=name.value,
        )

    def windows(self, pid: int) -> list[Window]:
        user32, handles = self.user32, []

        def each(handle: Any, _data: Any) -> bool:
            owner = self.wintypes.DWORD()
            user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
            mine = owner.value == pid and user32.IsWindowVisible(handle)
            if mine and not user32.GetWindow(handle, GW_OWNER):  # top-level, not a dialog's
                handles.append(handle)
            return True

        user32.EnumWindows(self.enum_proc(each), 0)
        found = (self.window(h) for h in handles)
        return [w for w in found if w is not None]

    def monitor_of(self, handle: int) -> Monitor | None:
        monitor = self.user32.MonitorFromWindow(handle, MONITOR_DEFAULTTONEAREST)
        if not monitor:
            return None
        info = screens.MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(screens.MONITORINFOEXW)
        if not self.user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        return screens.monitor_from(info)

    def put(self, window: Window, rect: Rect) -> str | None:
        user32 = self.user32
        if window.maximized:  # maximized again below, on the monitor it is on then
            user32.ShowWindow(window.handle, SW_RESTORE)
        flags = SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOOWNERZORDER
        done = user32.SetWindowPos(
            window.handle, None, rect.left, rect.top, rect.width, rect.height, flags
        )
        error = ctypes.get_last_error() if not done else 0
        if window.maximized:
            user32.ShowWindow(window.handle, SW_MAXIMIZE)
        return None if done else f"SetWindowPos failed (error {error})"


# ---------------------------------------------------------------- the thread


@dataclass
class WindowMover:
    """Started with SC2's process (compat.on_launch): moves its window onto `monitor` in a
    daemon thread and prints the line. `started`: the game has started (the runner: the bot
    has stepped; read from the thread, an int). `api`: Win32Windows (a test's fake)."""

    monitor: Monitor
    mode: str
    timing: Timing = Timing()
    started: Callable[[], bool] = lambda: True
    api: Callable[[], WindowApi] = Win32Windows
    out: Callable[[str], None] = field(default=lambda line: print(line, flush=True))
    lines: list[str] = field(default_factory=list)

    def start(self, process: Any) -> threading.Thread:
        poll = getattr(process, "poll", None)

        def alive() -> bool:
            return not callable(poll) or poll() is None

        thread = threading.Thread(
            target=self.run, args=(int(process.pid), alive), name="sc2-window", daemon=True
        )
        thread.start()
        return thread

    def run(self, pid: int, alive: Callable[[], bool] = lambda: True) -> str:
        try:
            per_monitor()
            api, timing = self.api(), self.timing
            line = place_window(
                api, pid, self.monitor, self.mode, alive, timing, started=self.started
            )
        except Exception as e:  # never the game's: said, and SC2 stays where it is
            line = f"SC2's window not moved to {self.monitor.device}: {type(e).__name__}: {e}"
        line = f"[copilot] screen: {line}"
        self.lines.append(line)
        self.out(line)
        return line


def per_monitor() -> None:
    """This thread per-monitor DPI aware (left so: the thread is the mover's own)."""
    if sys.platform == "win32":
        screens.per_monitor_thread(screens.user32_dll())


def for_game(
    cfg: Config, screen: Screen, mode: str, started: Callable[[], bool] = lambda: True
) -> WindowMover | None:
    """The mover for a person's game on a chosen monitor (`screen`: display.screen_for_game,
    `mode` the display mode it resolved to; `started`: the game has started); None for sc2, a
    monitor that is gone, an unattended game (no monitor), game.screen_move false, or not
    Windows."""
    if screen.monitor is None or not cfg.game.screen_move or sys.platform != "win32":
        return None
    timing = Timing(wait_s=cfg.game.screen_wait_s)
    return WindowMover(screen.monitor, mode, timing, started=started)
