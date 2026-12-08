"""Which screen (monitor) StarCraft II opens on for a game a person plays (Steven, 2026-12-06:
"要支持选择哪个屏幕吗？", then "现在就加").

  game.screen    sc2 (the default): SC2's own saved window position; nothing is passed, as before.
                 Or a monitor (VALUE, below). `copilot play --screen VALUE` (and the sandbox, the
                 drill), the start window's SCREEN dropdown (remembered in runs/start-last.json);
                 `copilot screens` lists this computer's monitors with their values.
  the arguments  SC2's command line, put there by copilot/compat.py display_mode (burnysc2 adds
                 them only for a windowed first player given a resolution and a placement, which
                 the copilot never gives): -windowx -windowy -windowwidth -windowheight, the
                 chosen monitor's work area (less the taskbar) for a windowed game, its whole
                 bounds for fullscreen and borderless (window_arguments). Steven's test
                 (2026-12-07): borderless on DISPLAY2 opened on the primary screen anyway, so
                 once SC2's window shows the copilot moves it there (copilot/sc2_window.py,
                 deviation 215); the arguments are still sent (harmless).

The values (VALUE; any case, and Windows' own `\\\\.\\` before DISPLAY may be written):

  sc2                         SC2's own position (Variables.txt's windowx, windowy)
  primary                     the primary monitor, whichever it is when the game starts (the
                              start window's main screen)
  DISPLAYn                    Windows' display device n (\\\\.\\DISPLAY2), whatever its place
  DISPLAYn@LEFT,TOP,WxH       that device as it was when chosen (the start window's other
                              screens): the device at that place; else a monitor at that place
                              (Windows numbered it again: a restart, a monitor plugged in
                              elsewhere); else the device wherever it is now (its resolution or
                              place changed). None of them: the monitor is gone, and the game
                              falls back to sc2, the console saying so (copilot/display.py).

The monitor list (`monitors`): Windows' EnumDisplayMonitors and GetMonitorInfoW through ctypes:
device name, bounds, work area, primary; the primary first, then from left to right. In pixels
of the screen itself: the enumeration runs with the thread's DPI awareness set to per-monitor
(v2, else v1; SetThreadDpiAwarenessContext, Windows 10 1607+) and set back after, whatever the
process's own (the start window is system aware, `copilot play` unaware). On Steven's machine a
DPI-unaware process sees his 2880x1800 laptop screen at 200% as 1440x900, a system-aware one sees
the external screen at -5120; SC2 calls SetProcessDpiAwareness and keeps windowx=-2560 and
windowwidth=2514 for its window on the external screen, the screen's own pixels. Not Windows, or
the call fails: no monitors, and only sc2 can be chosen.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import ctypes
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

SC2 = "sc2"
PRIMARY = "primary"
# DISPLAYn, optionally with its bounds when chosen; Windows' \\.\ prefix allowed
VALUE = re.compile(
    r"(?:\\\\\.\\)?DISPLAY(\d+)(?:@(-?\d+),(-?\d+),(\d+)x(\d+))?", flags=re.IGNORECASE
)
DEVICE_PREFIX = "\\\\.\\"  # \\.\ before DISPLAYn in Windows' device names
MONITORINFOF_PRIMARY = 1
# DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, then _PER_MONITOR_AWARE (Windows 10 1607 has no v2)
PER_MONITOR_CONTEXTS = (-4, -3)
# SC2's command line for a chosen monitor (copilot/compat.py display_mode)
WINDOW_ARGUMENTS = ("-windowx", "-windowy", "-windowwidth", "-windowheight")
WINDOWED = "windowed"  # copilot.config's DISPLAY_MODES[1] (not imported: config imports this)
SIDES = ("left", "right", "above", "below")


@dataclass(frozen=True)
class Rect:
    """A rectangle on the desktop, in the screen's own pixels: left, top, width, height."""

    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom

    def size(self, times: str = "x") -> str:
        return f"{self.width}{times}{self.height}"

    def __str__(self) -> str:  # the VALUE form: LEFT,TOP,WxH
        return f"{self.left},{self.top},{self.size()}"


@dataclass(frozen=True)
class Monitor:
    """One monitor: Windows' device name without \\\\.\\ (DISPLAY2), its bounds and work area
    (less the taskbar), and whether it is the primary one."""

    device: str
    bounds: Rect
    work: Rect
    primary: bool

    @property
    def value(self) -> str:
        """What game.screen and --screen say for it: primary, or DISPLAYn@LEFT,TOP,WxH."""
        return PRIMARY if self.primary else f"{self.device}@{self.bounds}"

    def side(self, primary: Monitor | None) -> str | None:
        """Where it is next to the primary monitor (SIDES); None: it is the primary, there is
        none, or they overlap (a mirrored one)."""
        if primary is None or self.primary:
            return None
        main, own = primary.bounds, self.bounds
        if own.right <= main.left:
            return "left"
        if own.left >= main.right:
            return "right"
        if own.bottom <= main.top:
            return "above"
        if own.top >= main.bottom:
            return "below"
        return None

    def describe(self) -> str:
        return f"{self.device} {self.bounds.size()} at {self.bounds.left},{self.bounds.top}"


# ---------------------------------------------------------------- the values


def normalize(value: str) -> str:
    """`value` as the copilot keeps it: sc2, primary, DISPLAYn or DISPLAYn@LEFT,TOP,WxH (upper
    case, no \\\\.\\). ValueError when it is none of them (the config check, --screen)."""
    text = value.strip()
    if text.lower() in (SC2, PRIMARY):
        return text.lower()
    match = VALUE.fullmatch(text)
    if match is None:
        raise ValueError(
            f"screen must be sc2, primary, DISPLAYn or DISPLAYn@LEFT,TOP,WIDTHxHEIGHT "
            f"(copilot screens lists them), got {value!r}"
        )
    device = f"DISPLAY{int(match.group(1))}"
    if match.group(2) is None:
        return device
    bounds = Rect(*(int(match.group(i)) for i in range(2, 6)))
    if bounds.width <= 0 or bounds.height <= 0:
        raise ValueError(f"screen {value!r}: its width and height must be more than 0")
    return f"{device}@{bounds}"


def is_value(value: Any) -> bool:
    """A string normalize accepts (a remembered choice read from a file)."""
    if not isinstance(value, str):
        return False
    try:
        normalize(value)
    except ValueError:
        return False
    return True


def find(value: str, monitors: Sequence[Monitor]) -> Monitor | None:
    """The monitor `value` names among `monitors`; None for sc2, or when it is gone (module
    docstring: the device at its place, else the place, else the device)."""
    choice = normalize(value)
    if choice == SC2:
        return None
    if choice == PRIMARY:
        return next((m for m in monitors if m.primary), None)
    device, _, place = choice.partition("@")
    named = [m for m in monitors if m.device == device]
    if place:
        exact = [m for m in named if str(m.bounds) == place]
        there = [m for m in monitors if str(m.bounds) == place]
        named = exact or there or named
    return named[0] if named else None


def window_area(monitor: Monitor, mode: str) -> Rect:
    """Where SC2's window goes on `monitor`: its work area (less the taskbar) in a windowed
    game, its whole bounds in fullscreen and borderless (`mode`: the resolved display mode)."""
    return monitor.work if mode == WINDOWED else monitor.bounds


def window_arguments(monitor: Monitor, mode: str) -> dict[str, str]:
    """SC2's -windowx -windowy -windowwidth -windowheight for `monitor`: its work area in a
    windowed game (`mode`, the resolved display mode), its whole bounds in fullscreen and
    borderless (window_area). Borderless ignores them (Steven's test, 2026-12-07): the window
    is moved there after it shows (copilot/sc2_window.py)."""
    area = window_area(monitor, mode)
    values = (area.left, area.top, area.width, area.height)
    return {name: str(n) for name, n in zip(WINDOW_ARGUMENTS, values, strict=True)}


# ---------------------------------------------------------------- Windows' monitor list


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


class MONITORINFOEXW(ctypes.Structure):
    """GetMonitorInfoW's MONITORINFOEXW: the bounds, the work area, MONITORINFOF_PRIMARY, and the
    device name (\\\\.\\DISPLAY2)."""

    _fields_ = [
        ("cbSize", ctypes.c_ulong),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", ctypes.c_ulong),
        ("szDevice", ctypes.c_wchar * 32),
    ]


def _rect(r: _RECT) -> Rect:
    return Rect(int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top))


def monitor_from(info: MONITORINFOEXW) -> Monitor:
    """One monitor from GetMonitorInfoW's answer."""
    device = str(info.szDevice)
    if device.startswith(DEVICE_PREFIX):
        device = device[len(DEVICE_PREFIX) :]
    return Monitor(
        device=device.upper(),
        bounds=_rect(info.rcMonitor),
        work=_rect(info.rcWork),
        primary=bool(info.dwFlags & MONITORINFOF_PRIMARY),
    )


def user32_dll() -> Any:
    """user32 with the argument types the enumeration needs (its own WinDLL: ctypes.windll's
    shared one is left as it is)."""
    user32 = ctypes.WinDLL("user32")
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFOEXW)]
    user32.GetMonitorInfoW.restype = ctypes.c_int
    user32.EnumDisplayMonitors.restype = ctypes.c_int
    with_context = getattr(user32, "SetThreadDpiAwarenessContext", None)
    if with_context is not None:
        with_context.argtypes = [ctypes.c_void_p]
        with_context.restype = ctypes.c_void_p
    return user32


def _callback_type() -> Any:
    """MONITORENUMPROC: BOOL (HMONITOR, HDC, LPRECT, LPARAM), stdcall on Windows."""
    function_type = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    return function_type(
        ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t
    )


def monitors(user32: Any = None) -> list[Monitor]:
    """This computer's monitors (module docstring), the primary first, then from left to right;
    [] when not Windows or the call fails. `user32`: Windows' (default), or a test's fake."""
    if user32 is None:
        if sys.platform != "win32":
            return []
        try:
            user32 = user32_dll()
        except (AttributeError, OSError):
            return []
    try:
        found = _enumerate(user32)
    except (AttributeError, OSError, TypeError, ValueError, ctypes.ArgumentError):
        return []
    return sorted(found, key=lambda m: (not m.primary, m.bounds.left, m.bounds.top))


def _enumerate(user32: Any) -> list[Monitor]:
    found: list[Monitor] = []
    failed: list[int] = []

    def each(handle: Any, _hdc: Any, _rect: Any, _data: Any) -> int:
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(handle, ctypes.pointer(info)):
            found.append(monitor_from(info))
        else:
            failed.append(1)
        return 1  # go on

    callback = _callback_type()(each)
    before = per_monitor_thread(user32)
    try:
        if not user32.EnumDisplayMonitors(None, None, callback, 0) or failed:
            return []
    finally:
        if before:
            user32.SetThreadDpiAwarenessContext(before)
    return found


def per_monitor_thread(user32: Any) -> Any:
    """The calling thread made per-monitor DPI aware (the enumeration here; the thread that
    moves SC2's window, copilot/sc2_window.py); the context it had (to set back), None when it
    could not be set (older Windows: the process's own pixels)."""
    set_context = getattr(user32, "SetThreadDpiAwarenessContext", None)
    if set_context is None:
        return None
    for context in PER_MONITOR_CONTEXTS:
        before = set_context(context)
        if before:
            return before
    return None
