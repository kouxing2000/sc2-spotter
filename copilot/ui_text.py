"""The start window's words in two languages (game.language; Steven, 2026-11-27: "我在想
我们这个将来可以支持中英文, 所以希望你能把中英文都能切换"): config/ui.zh.yaml and config/ui.en.yaml,
the same keys and {placeholders} (tests/test_languages.py), as the coach's message files.

`ui_words(language)("key", name=...)` is the text, filled in. A key that is not in the file is a
KeyError: a word added in code but not in the files fails at once (and in the parity test).
The window always shows Chinese (Tk finds a font).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from copilot.config import LANGUAGES, REPO_ROOT, safe_load

UI_DIR = REPO_ROOT / "config"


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


CHINESE = 0x04  # the primary language id of every Chinese LANGID (zh-CN, zh-TW, zh-HK...)


def system_language(langid: Callable[[], int] | None = None) -> str | None:
    """The window's language when nothing was chosen yet (no --lang, no runs/start-last.json):
    Windows' display language, "zh" for any Chinese, else "en" (open-source release, 2026-12-03:
    a first start opened in Chinese for everyone). `langid`: GetUserDefaultUILanguage (tests
    pass their own). Not Windows, or the call fails: None (the config's language)."""
    if langid is None:
        try:
            import ctypes

            langid = ctypes.windll.kernel32.GetUserDefaultUILanguage  # type: ignore[attr-defined]
        except (AttributeError, ImportError, OSError):
            return None
    try:
        lid = int(langid())
    except (OSError, TypeError, ValueError):
        return None
    return "zh" if lid & 0x3FF == CHINESE else "en"


@cache
def ui_words(language: str = "en") -> Words:
    """The words of `language` (read once). English is the default of the helpers that print
    for themselves, as they did before there were two languages."""
    data = safe_load(ui_file(language).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
        raise ValueError(f"{ui_file(language)}: a mapping of key to text")
    return Words(language, {str(k): v for k, v in data.items()})
