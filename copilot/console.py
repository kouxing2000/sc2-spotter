"""QuickEdit off in the console window a copilot command runs in (2026-12-18; deviation 367).

`copilot play` started from a .cmd in a console window of its own froze before SC2 started: a
click in the window had put the console into QuickEdit's Select mode (its title became "Select
SC2 Copilot 2v4"). While a selection is up Windows holds every write to that console, so the
copilot's first print waited, and the command with it: CPU flat for minutes, no run folder. A
click during a game would hold the game the same way (its prints and log lines).

  what      the console of stdin (GetStdHandle(STD_INPUT_HANDLE)): GetConsoleMode, then
            SetConsoleMode with ENABLE_QUICK_EDIT_MODE cleared and ENABLE_EXTENDED_FLAGS set
            (without that flag Windows ignores the QuickEdit bit). A click then selects nothing;
            text can still be copied with the window menu's Edit, Mark
  restored  when the command ends (main's `with`: also after Ctrl+C or an error): the mode as it
            was, with ENABLE_EXTENDED_FLAGS. Only when it was changed: QuickEdit already off (the
            window's own setting, or another copilot command in the same window turned it off)
            is not touched and not put back, so the command that turned it off puts it back
  when      copilot/main.py's main() run as a command, every command, first thing: about 0.25 s
            after copilot.exe starts, before the config's imports (about 1.5 s) and any print.
            game.quick_edit_off false: put back as soon as the command's config has been read
  not       other platforms; stdin not a console (a pipe, a file or NUL: GetConsoleMode fails),
            so not the start window's games (stdin DEVNULL, CREATE_NO_WINDOW: no window to click;
            the window itself runs under pythonw, no console) nor a suite's items (stdin
            DEVNULL); tests calling main(argv); a call that fails. Nothing here raises.
  not fixed a selection already up when main() starts (a click while uv starts and Python
            loads): clearing the bit then returns, but the selection stays and so do the held
            writes (checked with the window menu's Mark); Esc or Enter in the window ends it
"""

from __future__ import annotations

import contextlib
import ctypes
import sys
from collections.abc import Iterator
from typing import Any

STD_INPUT_HANDLE = -10
ENABLE_QUICK_EDIT_MODE = 0x0040
ENABLE_EXTENDED_FLAGS = 0x0080


class QuickEdit:
    """QuickEdit as turned off in one console; `restore` puts the console's mode back, once.
    `changed` false: nothing was changed and there is nothing to put back."""

    def __init__(self, kernel32: Any = None, handle: Any = None, original: int | None = None):
        self._kernel32 = kernel32
        self._handle = handle
        self._original = original

    @property
    def changed(self) -> bool:
        return self._original is not None

    def restore(self) -> None:
        if self._original is None:
            return
        original, self._original = self._original, None
        # the console gone, or anything else: the command ends as it would have
        with contextlib.suppress(Exception):
            self._kernel32.SetConsoleMode(self._handle, original | ENABLE_EXTENDED_FLAGS)


def turn_off(kernel32: Any = None, platform: str | None = None) -> QuickEdit:
    """QuickEdit off in the console of stdin. `kernel32`: Windows' (None) or a test's fake. Not
    Windows, no console, QuickEdit already off or a call failing: nothing changed."""
    if (platform or sys.platform) != "win32":
        return QuickEdit()
    try:
        api = kernel32 if kernel32 is not None else _kernel32()
        handle = api.GetStdHandle(STD_INPUT_HANDLE)
        if not handle:
            return QuickEdit()
        mode = ctypes.c_uint32()
        if not api.GetConsoleMode(handle, ctypes.pointer(mode)):  # not a console
            return QuickEdit()
        original = int(mode.value)
        if not original & ENABLE_QUICK_EDIT_MODE:
            return QuickEdit()
        off = (original & ~ENABLE_QUICK_EDIT_MODE) | ENABLE_EXTENDED_FLAGS
        if not api.SetConsoleMode(handle, off):
            return QuickEdit()
        return QuickEdit(api, handle, original)
    except Exception:  # no kernel32, a changed API: the command runs as before
        return QuickEdit()


@contextlib.contextmanager
def quick_edit_off(kernel32: Any = None, platform: str | None = None) -> Iterator[QuickEdit]:
    """QuickEdit off for the block, put back after it (turn_off, QuickEdit.restore)."""
    quick_edit = turn_off(kernel32, platform)
    try:
        yield quick_edit
    finally:
        quick_edit.restore()


def _kernel32() -> Any:
    """Windows' kernel32 with the three functions typed (a WinDLL of its own: the types set
    here are not shared with other modules' kernel32)."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetStdHandle.argtypes = (ctypes.c_uint32,)  # DWORD: -10 is 0xFFFFFFF6
    kernel32.GetStdHandle.restype = ctypes.c_void_p  # HANDLE: None when there is none
    kernel32.GetConsoleMode.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32))
    kernel32.GetConsoleMode.restype = ctypes.c_int  # BOOL
    kernel32.SetConsoleMode.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
    kernel32.SetConsoleMode.restype = ctypes.c_int
    return kernel32
