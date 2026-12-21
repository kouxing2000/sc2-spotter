"""The start window's last word when it cannot open (`copilot gui`). Started from the desktop
shortcut it has no console (uvw, pythonw: copilot/gui.py), so a failure there showed nothing at
all: now the error goes into runs/start-gui-error.log and into a Windows message box, in the
player's language, with the log's path.

Only the standard library and no Tk at module level: the box has to work when Tk, the config or
copilot.gui itself is what failed (ctypes MessageBoxW; not Windows: the log and the console).
Errors after the window is open are copilot/gui.py run_gui's (report: the window stays).
"""

from __future__ import annotations

import contextlib
import sys
import traceback
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

ERROR_LOG = Path(__file__).resolve().parents[1] / "runs" / "start-gui-error.log"
TITLE = "SC2 Spotter"
MB_ICONERROR = 0x10
MB_SETFOREGROUND = 0x10000
MB_TOPMOST = 0x40000  # above other windows: nothing else of the spotter is on screen
# When config/ui.<language>.yaml cannot be read either: English, the words of ui.en.yaml
FALLBACK = "The SC2 Spotter window could not open.\n\n{error}\n\n(details: {log})"


class StartFailed(Exception):
    """A failure the starter has put in words already (a config error that names the file and
    the key): the box shows `text` as it is, without the advice for an unexpected error, and
    `code` is the command's exit code."""

    def __init__(self, text: str, code: int) -> None:
        super().__init__(text)
        self.text = text
        self.code = code


def message_box(text: str, title: str = TITLE) -> bool:
    """A native error box, shown until it is closed; False when there is none (not Windows)."""
    try:
        import ctypes

        box = ctypes.windll.user32.MessageBoxW  # type: ignore[attr-defined]
    except (AttributeError, ImportError, OSError):
        return False
    box(None, text, title, MB_ICONERROR | MB_SETFOREGROUND | MB_TOPMOST)
    return True


def log_error(text: str) -> Path:
    """Add one error to ERROR_LOG with the time (kept: each start adds to it); its path."""
    log = ERROR_LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(f"---- {datetime.now():%Y-%m-%d %H:%M:%S}\n{text.rstrip()}\n")
    return log


def window_language(given: str | None) -> str:
    """The box's language, as the window would have chosen it: --lang, else the window's last
    one (runs/start-last.json), else Windows' display language (copilot/config.py
    auto_language); "en" when none of them can be read. Not the config's: it may be what
    failed."""
    if given in ("zh", "en"):
        return given
    try:
        from copilot import launcher

        last = launcher.load_last(launcher.LAST_PATH).get("language")
        if last in ("zh", "en"):
            return str(last)
    except Exception:
        pass
    try:
        from copilot.config import auto_language

        return auto_language()
    except Exception:
        return "en"


def failure_text(error: str, language: str, log: Path, unexpected: bool) -> str:
    """The box's words: the headline, the error, the log; for an unexpected error, what to do
    (preflight, else an issue with the log)."""
    try:
        from copilot.ui_text import ui_words

        words = ui_words(language)
        head = words("gui_start_failed")
        if unexpected:
            head += " " + words("gui_start_help")
        return head + "\n\n" + words("gui_error_details", error=error, log=log)
    except Exception:
        return FALLBACK.format(error=error, log=log)


def _say(text: str) -> None:
    """The words on the console too, when there is one (pythonw has none: print does nothing)."""
    try:
        print(text, file=sys.stderr, flush=True)
    except (UnicodeEncodeError, OSError, ValueError):  # a cp1252 console and Chinese words
        print(text.encode("ascii", "replace").decode("ascii"), file=sys.stderr, flush=True)


def guarded(
    start: Callable[[], int],
    language: str | None = None,
    box: Callable[[str], object] | None = None,
) -> int:
    """`start()` (open the window and run it until it is closed), its exit code. When it fails:
    the whole traceback into ERROR_LOG, the error in a message box (`box`, else message_box)
    and on the console, and exit code 1 (a StartFailed: its own)."""
    try:
        return start()
    except StartFailed as e:
        error, details, code, unexpected = e.text, e.text, e.code, False
    except Exception as e:
        error = f"{type(e).__name__}: {e}"
        details, code, unexpected = traceback.format_exc(), 1, True
    try:
        log = log_error(details)
    except OSError as e:  # the log cannot be written either: the box says so
        log = Path(f"{ERROR_LOG} (not written: {e})")
    text = failure_text(error, window_language(language), log, unexpected)
    _say(text)
    with contextlib.suppress(Exception):  # no box at all: the log and the console are all
        (box or message_box)(text)
    return code
