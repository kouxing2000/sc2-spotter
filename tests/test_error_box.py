"""copilot/error_box.py: a start window that cannot open says why, in a message box (a fake one
here: the real one waits for a click) and in runs/start-gui-error.log (a file under tmp_path).
Nothing here opens a window or starts SC2."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from copilot import error_box
from copilot import main as cli
from copilot.config import LANGUAGE_ENV
from copilot.ui_text import ui_words


@pytest.fixture
def boxes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """The boxes shown; the error log under tmp_path; no remembered window language."""
    shown: list[str] = []
    monkeypatch.setattr(error_box, "message_box", shown.append)
    monkeypatch.setattr(error_box, "ERROR_LOG", tmp_path / "runs" / "start-gui-error.log")
    monkeypatch.setattr("copilot.launcher.LAST_PATH", tmp_path / "runs" / "start-last.json")
    return shown


def broken() -> int:
    raise RuntimeError("no display name and no $DISPLAY environment variable")


def test_a_window_that_fails_to_open_says_why(
    boxes: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert error_box.guarded(broken, language="en") == 1
    en = ui_words("en")
    assert len(boxes) == 1
    text = boxes[0]
    assert text.startswith(en("gui_start_failed") + " " + en("gui_start_help"))
    assert "RuntimeError: no display name" in text and str(error_box.ERROR_LOG) in text
    assert "uv run copilot preflight" in text and "/issues" in text
    log = error_box.ERROR_LOG.read_text(encoding="utf-8")
    assert log.startswith("---- ") and "Traceback (most recent call last)" in log
    assert "in broken" in log  # the whole traceback is in the log, not in the box
    assert "Traceback" not in text
    assert text in capsys.readouterr().err  # and on the console, when there is one


def test_the_box_speaks_the_players_language(
    boxes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """--lang, else the window's last language, else Windows' (here the test run's pin)."""
    error_box.guarded(broken, language="zh")
    assert boxes[-1].startswith(ui_words("zh")("gui_start_failed"))
    monkeypatch.setenv(LANGUAGE_ENV, "en")
    assert error_box.window_language(None) == "en"
    from copilot.launcher import LAST_PATH

    LAST_PATH.parent.mkdir(parents=True, exist_ok=True)
    LAST_PATH.write_text('{"language": "zh"}', encoding="utf-8")
    assert error_box.window_language(None) == "zh" and error_box.window_language("en") == "en"


def test_a_config_error_is_shown_as_it_is(boxes: list[str]) -> None:
    """A StartFailed (the config's words name the file and the key): no advice, no traceback,
    its own exit code."""

    def bad_config() -> int:
        raise error_box.StartFailed("config error:\nconfig/user.yaml: ...", 2)

    assert error_box.guarded(bad_config, language="en") == 2
    assert ui_words("en")("gui_start_help") not in boxes[0]
    assert "config error:\nconfig/user.yaml: ..." in boxes[0]


def test_without_its_words_or_a_box_it_still_says_it(
    boxes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The words files cannot be read: the English fallback; no box (not Windows): the log."""

    def unreadable(language: str) -> None:
        raise OSError("config/ui.en.yaml")

    monkeypatch.setattr("copilot.ui_text.ui_words", unreadable)
    assert error_box.guarded(broken, language="en") == 1
    assert boxes[0].startswith("The SC2 Spotter window could not open.")

    def no_box(text: str) -> bool:
        raise OSError("no user32")

    assert error_box.guarded(broken, box=no_box) == 1
    assert error_box.ERROR_LOG.read_text(encoding="utf-8").count("---- ") == 2


def test_a_window_that_runs_returns_its_code(boxes: list[str]) -> None:
    assert error_box.guarded(lambda: 0) == 0 and boxes == []
    assert not error_box.ERROR_LOG.exists()


def test_copilot_gui_runs_the_window_inside_the_guard(
    boxes: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`copilot gui`: copilot.gui failing to import (no Tk, say), or the window failing as it
    is made, is a box, not a silent exit."""
    from copilot import gui

    def no_window(*args: object, **kwargs: object) -> int:
        raise RuntimeError("Tcl wasn't installed properly")

    monkeypatch.setattr(gui, "run_gui", no_window)
    assert cli.main(["gui", "--lang", "en"]) == 1
    assert "Tcl wasn't installed properly" in boxes[0]
    monkeypatch.setitem(sys.modules, "copilot.gui", None)  # `from copilot import gui` fails
    monkeypatch.delattr("copilot.gui", raising=False)
    assert cli.main(["gui", "--lang", "en"]) == 1
    assert "import of copilot.gui halted" in boxes[1]


def test_the_real_box_is_a_windows_message_box(monkeypatch: pytest.MonkeyPatch) -> None:
    """MessageBoxW with an error icon, in front; not called for real (it waits for a click)."""
    import ctypes

    calls: list[tuple[object, ...]] = []

    class User32:
        def MessageBoxW(self, *args: object) -> int:  # the Windows name
            calls.append(args)
            return 1

    monkeypatch.setattr(ctypes, "windll", type("WinDLL", (), {"user32": User32()})(), raising=False)
    assert error_box.message_box("text") is True
    owner, text, title, flags = calls[0]
    assert (owner, text, title) == (None, "text", "SC2 Spotter")
    assert isinstance(flags, int) and flags & error_box.MB_ICONERROR
    monkeypatch.delattr(ctypes, "windll")
    assert error_box.message_box("text") is False
