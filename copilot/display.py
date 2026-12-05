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
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from copilot.config import DISPLAY_MODES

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


def read_display_number(path: Path | None) -> int | None:
    """`displaymode=` in SC2's Variables.txt: 0, 1 or 2 (the last such line, any case); None when
    there is no file, it cannot be read, it has no such line, or the value is something else."""
    if path is None:
        return None
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:  # missing, a folder, no permission
        return None
    value: str | None = None
    for line in text.splitlines():
        key, equals, rest = line.partition("=")
        if equals and key.strip().lower() == KEY:
            value = rest.strip()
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
