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


def console_font() -> str | None:
    """The Windows console's font name (GetCurrentConsoleFontEx); None when there is none."""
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
    return str(info.FaceName)
