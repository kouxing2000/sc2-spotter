"""The window's and the menu's words in two languages (game.language; Steven, 2026-11-27: "我在想
我们这个将来可以支持中英文, 所以希望你能把中英文都能切换"): config/ui.zh.yaml and config/ui.en.yaml,
the same keys and {placeholders} (tests/test_languages.py), as the coach's message files.

`ui_words(language)("key", name=...)` is the text, filled in. A key that is not in the file is a
KeyError: a word added in code but not in the files fails at once (and in the parity test).
The menu (copilot/launcher.py) shows Chinese only on a console that can draw it
(`console_shows_chinese`), else English with a note; the window always can (Tk finds a font).
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from copilot.config import LANGUAGES, REPO_ROOT, safe_load

UI_DIR = REPO_ROOT / "config"
# console fonts that draw Chinese (the console's own font: conhost does not fall back to another)
CHINESE_FONTS = (
    *("simsun", "nsimsun", "新宋体", "宋体", "simhei", "黑体", "yahei", "雅黑", "dengxian", "等线"),
    *("kaiti", "fangsong", "mingliu", "sarasa", "cjk"),
)
# start.cmd sets it: the console window is the menu's own, so the menu may set its font
# (use_chinese_console_font). A console the user opened is never touched.
OWN_CONSOLE_ENV = "SC2_COPILOT_OWN_CONSOLE"
# 新宋体: on every Windows 10, the console's own font for Chinese (HKLM ...\Console\TrueTypeFont,
# code page 936); monospaced, and it has Latin letters too
CHINESE_CONSOLE_FONT = "NSimSun"
TRUETYPE_MODERN = 0x36  # FontFamily: TMPF_TRUETYPE | FF_MODERN, as the console's TrueType fonts


def ui_file(language: str) -> Path:
    if language not in LANGUAGES:
        raise ValueError(f"language must be one of {LANGUAGES}, got {language!r}")
    return UI_DIR / f"ui.{language}.yaml"


@dataclass(frozen=True)
class Words:
    language: str
    table: Mapping[str, str]

    def __call__(self, key: str, /, **fields: Any) -> str:
        """The text of `key` with its {placeholders} filled in (positional: a placeholder may be
        called key or name)."""
        text = self.table[key]
        return text.format(**fields) if fields else text

    def race(self, race: str) -> str:
        """terran -> "Terran" / "人族" (a race card, a section title)."""
        return self(f"race_{race}")

    def note(self, value: str) -> str:
        """The note beside a difficulty, a style or random (note_<value>), "" when none."""
        return self.table.get(f"note_{value}", "")


@cache
def ui_words(language: str = "en") -> Words:
    """The words of `language` (read once). English is the default of the helpers that print
    for themselves, as they did before there were two languages."""
    data = safe_load(ui_file(language).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError(f"{ui_file(language)}: a mapping of key to text")
    return Words(language, {str(k): v for k, v in data.items()})


def console_shows_chinese(out: Any = None) -> bool:
    """May a console print Chinese and show it? A console (not piped: cp1252 here) whose
    encoding has it, and on Windows a console font that draws it (Consolas, the default here,
    does not: boxes), or Windows Terminal, which finds another font."""
    out = out if out is not None else sys.stdout
    try:
        "自动采气".encode(out.encoding or "ascii")
    except (LookupError, UnicodeEncodeError):
        return False
    if not out.isatty():
        return False
    if sys.platform != "win32" or os.environ.get("WT_SESSION"):
        return True
    face = console_font()
    return face is not None and any(f in face.lower() for f in CHINESE_FONTS)


def use_chinese_console_font(out: Any = None) -> bool:
    """start.cmd's window (OWN_CONSOLE_ENV; 2026-11-30, getting ready to open-source: its menu
    came up in English, as Consolas draws no Chinese): switch the window's font to NSimSun at the
    same height, so the menu can be in Chinese. That window only, while it is open: the
    console's saved settings are not touched. Nothing when not asked to, not on Windows, in
    Windows Terminal, when piped, or when the font already draws Chinese. True when switched."""
    out = out if out is not None else sys.stdout
    if sys.platform != "win32" or not os.environ.get(OWN_CONSOLE_ENV):
        return False
    if os.environ.get("WT_SESSION") or not out.isatty() or console_shows_chinese(out):
        return False
    return set_console_font(CHINESE_CONSOLE_FONT)


def _console_font_info() -> tuple[Any, Any, Any] | None:
    """(kernel32, the console's output handle, its CONSOLE_FONT_INFOEX); None without one."""
    import ctypes
    from ctypes import wintypes

    class CONSOLE_FONT_INFOEX(ctypes.Structure):  # the Win32 name
        _fields_ = (
            ("cbSize", wintypes.ULONG),
            ("nFont", wintypes.DWORD),
            ("dwFontSize", wintypes._COORD),
            ("FontFamily", wintypes.UINT),
            ("FontWeight", wintypes.UINT),
            ("FaceName", wintypes.WCHAR * 32),
        )

    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        handle = kernel.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        info = CONSOLE_FONT_INFOEX()
        info.cbSize = ctypes.sizeof(CONSOLE_FONT_INFOEX)
        if not kernel.GetCurrentConsoleFontEx(handle, False, ctypes.byref(info)):
            return None
    except (AttributeError, OSError):
        return None
    return kernel, handle, info


def console_font() -> str | None:
    """The Windows console's font name (GetCurrentConsoleFontEx); None when there is none."""
    found = _console_font_info()
    return None if found is None else str(found[2].FaceName)


def set_console_font(face: str) -> bool:
    """This console window's font (SetCurrentConsoleFontEx), its height kept; True when the
    console has it afterwards."""
    import ctypes

    found = _console_font_info()
    if found is None:
        return False
    kernel, handle, info = found
    info.FaceName = face
    info.dwFontSize.X = 0  # the font's own width at that height
    info.FontFamily = TRUETYPE_MODERN
    info.FontWeight = 400
    try:
        if not kernel.SetCurrentConsoleFontEx(handle, False, ctypes.byref(info)):
            return False
    except (AttributeError, OSError):
        return False
    return (console_font() or "").lower() == face.lower()
