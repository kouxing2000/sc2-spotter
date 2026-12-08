"""How StarCraft II opens for a game a person plays (Steven, 2026-12-04: "我们现在启动游戏的时候，
每次都是窗口模式。能不能记住我以前的模式，或者是在启动菜单里让用户重新选一下？").

burnysc2 starts SC2 with `-displayMode 0` (windowed) unless the first player is `fullscreen`
(then 1). The copilot never set it, so every game opened windowed, whatever the player's own
setting. Now:

  game.display_mode   sc2 (the default) | windowed | fullscreen | borderless (DISPLAY_MODES);
                      `copilot play --display MODE` (and the sandbox, the drill), the start
                      window's DISPLAY dropdown (remembered in runs/start-last.json)
  sc2                 the number in SC2's own settings file: `displaymode=` in
                      <Documents>\\StarCraft II\\Variables.txt, the user's Documents known folder
                      (it may be moved, or on OneDrive). Read, never written (CLAUDE.md: SC2's
                      files are not changed). No file, unreadable, no such line, or a value
                      that is not 0, 1 or 2: windowed. Not Windows: windowed.
  the number          `-displayMode N` on SC2's command line (copilot/compat.py display_mode:
                      burnysc2's `fullscreen` bool cannot say 2)

Only a person's game opens that way: the runner's `interactive` games (play, the sandbox, the
banelings drill). Unattended games (autotest, scenario, simtest, suite, spike) stay windowed
whatever the config says: they run while Steven uses the computer. A sandbox with --waves (a
trial run) is windowed too unless --display is given (copilot/main.py).

SC2's numbers, 待核实 (no Blizzard document lists them): 0 is windowed (burnysc2, the API
guides, forum posts all agree). For 1 and 2 forum posts say 1 = "Windowed (Fullscreen)"
(borderless) and 2 = Fullscreen; burnysc2 calls 1 "fullscreen" (its bool, which cannot tell
the two apart). Steven's Variables.txt says displaymode=1. The `sc2` mode passes SC2's own
number through, so it opens as he last played whatever the numbers mean; the other three use
NUMBERS. docs/manual-test.md asks him to check each one.

Which screen (2026-12-06; the monitors and the values: copilot/screens.py): game.screen,
resolved here for the display mode the game got (resolve_screen; `copilot play --screen VALUE`,
the start window's SCREEN dropdown). sc2 (the default) sends nothing: SC2 opens where it keeps
its window (Variables.txt's windowx, windowy, read only; sc2_monitor says which monitor that
is). A monitor sends -windowx -windowy -windowwidth -windowheight (copilot/compat.py), and once
SC2's window shows it is moved onto that monitor (copilot/sc2_window.py; SC2 ignores the
arguments in borderless, deviation 215). A monitor that is gone: sc2, and the console line says
so. Unattended games: sc2, whatever the config says
(screen_for_game), as the display; a sandbox with --waves too unless --screen is given.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from copilot import screens
from copilot.config import DISPLAY_MODES
from copilot.screens import Monitor

if TYPE_CHECKING:
    from copilot.config import Config

SC2, WINDOWED, FULLSCREEN, BORDERLESS = DISPLAY_MODES
# SC2's -displayMode argument and Variables.txt's displaymode for each mode (待核实, above)
NUMBERS = {WINDOWED: 0, BORDERLESS: 1, FULLSCREEN: 2}
NAMES = {number: mode for mode, number in NUMBERS.items()}
VARIABLES = Path("StarCraft II") / "Variables.txt"  # under the user's Documents
KEY = "displaymode"
# FOLDERID_Documents: the Documents known folder (SHGetKnownFolderPath)
DOCUMENTS_ID = "FDD39AD0-238F-46AF-ADB4-6C85480369C7"


@dataclass(frozen=True)
class Display:
    """How one game's SC2 opens: `mode` (windowed | fullscreen | borderless), `number` (its
    -displayMode) and why (the console line)."""

    mode: str
    number: int
    why: str

    def describe(self) -> str:
        return f"{self.mode} (-displayMode {self.number}; {self.why})"


def documents_folder() -> Path | None:
    """The user's Documents: Windows' known folder (moved or on OneDrive, it is still found),
    else ~/Documents when that call fails. None when not Windows (SC2's file is elsewhere on
    macOS; the copilot plays on Windows)."""
    if sys.platform != "win32":
        return None
    return _known_documents() or Path.home() / "Documents"


def _known_documents() -> Path | None:
    """SHGetKnownFolderPath(FOLDERID_Documents); None when it fails."""
    if sys.platform != "win32":
        return None
    import ctypes
    import uuid

    try:
        shell32 = ctypes.WinDLL("shell32")
        ole32 = ctypes.WinDLL("ole32")
        folder_id = (ctypes.c_ubyte * 16).from_buffer_copy(uuid.UUID(DOCUMENTS_ID).bytes_le)
        found = ctypes.c_void_p()
        result = shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(found))
    except (AttributeError, OSError, ValueError):
        return None
    try:
        if result != 0 or not found.value:
            return None
        return Path(ctypes.wstring_at(found.value))
    finally:
        if found.value:
            ole32.CoTaskMemFree(found)


def variables_path() -> Path | None:
    """<Documents>\\StarCraft II\\Variables.txt (it may not exist); None when not Windows."""
    documents = documents_folder()
    return documents / VARIABLES if documents is not None else None


def read_variables(path: Path | None) -> dict[str, str]:
    """SC2's Variables.txt: each `key=value` line, the key in lower case, the last one of a key;
    {} when there is no file or it cannot be read."""
    if path is None:
        return {}
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:  # missing, a folder, no permission
        return {}
    found: dict[str, str] = {}
    for line in text.splitlines():
        key, equals, rest = line.partition("=")
        if equals:
            found[key.strip().lower()] = rest.strip()
    return found


def read_display_number(path: Path | None) -> int | None:
    """`displaymode=` in SC2's Variables.txt: 0, 1 or 2 (the last such line, any case); None when
    there is no file, it cannot be read, it has no such line, or the value is something else."""
    value = read_variables(path).get(KEY)
    if value is None or not value.isdigit():
        return None
    number = int(value)
    return number if number in NAMES else None


def sc2_setting(path: Path | None = None) -> str | None:
    """The mode SC2's own setting is now (windowed | fullscreen | borderless), None when it
    cannot be read. `path`: Variables.txt (default: the user's)."""
    number = read_display_number(path if path is not None else variables_path())
    return NAMES[number] if number is not None else None


def resolve(choice: str, path: Path | None = None) -> Display:
    """The game's display for `choice` (game.display_mode); `sc2`: as Variables.txt at `path`
    says (default: the user's), windowed when it cannot be read."""
    if choice not in DISPLAY_MODES:
        raise ValueError(f"display mode must be one of {DISPLAY_MODES}, got {choice!r}")
    if choice != SC2:
        return Display(choice, NUMBERS[choice], "chosen")
    where = path if path is not None else variables_path()
    number = read_display_number(where)
    if number is None:
        found = "not Windows" if where is None else f"no displaymode 0-2 in {where}"
        return Display(WINDOWED, NUMBERS[WINDOWED], f"SC2's own setting not found ({found})")
    return Display(NAMES[number], number, f"SC2's own setting, displaymode={number} in {where}")


def for_game(cfg: Config, interactive: bool, path: Path | None = None) -> Display:
    """A person's game (`interactive`): game.display_mode, resolved. Any other game: windowed,
    whatever the config says (nobody is watching it; it must not take over the screen)."""
    if not interactive:
        return Display(WINDOWED, NUMBERS[WINDOWED], "an unattended game: always windowed")
    return resolve(cfg.game.display_mode, path)


# ---------------------------------------------------------------- the screen (2026-12-06)

# SC2's own saved window in Variables.txt (read only, as displaymode)
WINDOW_KEYS = ("windowx", "windowy", "windowwidth", "windowheight")
SIDE_NAMES = {
    "left": "left of the primary",
    "right": "right of the primary",
    "above": "above the primary",
    "below": "below the primary",
}
NO_MONITORS = "no monitor list (not Windows, or Windows did not answer)"


@dataclass(frozen=True)
class Screen:
    """Where one game's SC2 opens (copilot/screens.py): `choice` (game.screen), the `monitor`
    it names (None: SC2's own window position, nothing sent), the `arguments` for SC2's command
    line, and why (the console line)."""

    choice: str
    monitor: Monitor | None
    arguments: Mapping[str, str]
    why: str

    def describe(self) -> str:
        if self.monitor is None:
            return f"{screens.SC2}, SC2's own window position, nothing sent ({self.why})"
        sent = " ".join(f"{name} {value}" for name, value in self.arguments.items())
        return f"{self.monitor.describe()} ({self.why}): {sent}"


def _whole(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def sc2_window(path: Path | None = None) -> tuple[int, int] | None:
    """Where SC2's own saved window is (Variables.txt's windowx, windowy, windowwidth,
    windowheight): its centre, else its corner when the size is missing; None without windowx
    and windowy. `path`: Variables.txt (default: the user's)."""
    found = read_variables(path if path is not None else variables_path())
    x, y, width, height = (_whole(found.get(key)) for key in WINDOW_KEYS)
    if x is None or y is None:
        return None
    if width is not None and height is not None and width > 0 and height > 0:
        return x + width // 2, y + height // 2
    return x, y


def sc2_monitor(found: Sequence[Monitor], path: Path | None = None) -> Monitor | None:
    """The monitor SC2's own saved window is on (its centre inside it); None when that is not
    known or on none of `found`."""
    where = sc2_window(path)
    if where is None:
        return None
    return next((m for m in found if m.bounds.contains(*where)), None)


def resolve_screen(
    choice: str, mode: str, found: Sequence[Monitor] | None = None, path: Path | None = None
) -> Screen:
    """The game's screen for `choice` (game.screen) in the display `mode` it resolved to
    (windowed | fullscreen | borderless). `found`: the monitors (default: Windows' list now);
    `path`: Variables.txt (default: the user's). sc2, or a monitor that is gone: nothing sent,
    and why says which."""
    value = screens.normalize(choice)
    shown = list(found) if found is not None else screens.monitors()
    if value == screens.SC2:
        own = sc2_monitor(shown, path)
        where = f"Variables.txt's windowx/windowy: {own.device}" if own else "where SC2 keeps it"
        return Screen(value, None, {}, where)
    monitor = screens.find(value, shown)
    if monitor is None:
        gone = f"{value} is not connected now" if shown else NO_MONITORS
        return Screen(value, None, {}, gone)
    area = "its work area" if mode == WINDOWED else "the whole screen"
    chosen = screens.PRIMARY if value == screens.PRIMARY else "chosen"
    return Screen(value, monitor, screens.window_arguments(monitor, mode), f"{chosen}, {area}")


def screen_for_game(
    cfg: Config,
    interactive: bool,
    mode: str,
    found: Sequence[Monitor] | None = None,
    path: Path | None = None,
) -> Screen:
    """A person's game (`interactive`): game.screen, resolved for the display `mode`. Any other
    game: SC2's own position, nothing sent, whatever the config says (as before 2026-12-06)."""
    if not interactive:
        return Screen(screens.SC2, None, {}, "an unattended game")
    return resolve_screen(cfg.game.screen, mode, found, path)


def screen_lines(found: Sequence[Monitor] | None = None, path: Path | None = None) -> list[str]:
    """`copilot screens`: each monitor with its value for --screen and game.screen, and the
    screen SC2's own window position is on (ASCII: the console may be cp1252)."""
    shown = list(found) if found is not None else screens.monitors()
    if not shown:
        return [f"{NO_MONITORS}: only --screen sc2 (SC2's own window position) can be chosen"]
    primary = next((m for m in shown if m.primary), None)
    width = max(len(screens.SC2), *(len(m.value) for m in shown))
    lines = ["Monitors, in the screen's own pixels (--screen VALUE, or game.screen: VALUE):"]
    for m in shown:
        side = m.side(primary)
        where = "primary" if m.primary else SIDE_NAMES[side] if side else "not primary"
        work = f"{m.work.size()} at {m.work.left},{m.work.top}"
        lines.append(f"  {m.value:<{width}}  {m.describe()}, work area {work}; {where}")
    own = sc2_monitor(shown, path)
    now = f"; now on {own.device}" if own else ""
    lines.append(f"  {screens.SC2:<{width}}  SC2's own window position, the default{now}")
    lines.append("DISPLAYn names a device wherever it is (docs/usage.md, --screen).")
    return lines
