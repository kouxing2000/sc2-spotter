"""The start window's tests' helpers (copilot/gui.py): tests/test_gui.py, test_gui_pictures.py
and test_gui_assists_layout.py (test review, 2026-12-16: one file of 75 tests took 97 s on one
pytest-xdist worker, the whole run waited on it; split in three). The config and library they
read, the window built with the test's own folders and fakes (make_window), the games it plays
(FakeRun), and what their fixtures do: each file makes its own from these (one Tk for the
module, a Toplevel for each test, the guard on GameRun's real Popen), as no test file imports
another (tests/test_fakes.py)."""

from __future__ import annotations

import contextlib
import json
import subprocess
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fakes import config

from copilot import gui
from copilot.assists import catalog
from copilot.coach.library import load_library
from copilot.gui import Item, LauncherWindow
from copilot.runner import RUN_FOLDER_LINE
from copilot.screens import Monitor, Rect

CFG = config({"game": {"language": "en"}})  # these tests read the English words
LIBRARY = load_library()
ASSISTS = catalog(CFG)


def touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"map")
    return path


def melee_maps(tmp_path: Path) -> Path:
    """Maps/ with Simple64 and Flat32 in Melee (each file's `maps_dir` fixture)."""
    for name in ("Simple64", "Flat32"):
        touch(tmp_path / "Maps" / "Melee" / f"{name}.SC2Map")
    return tmp_path / "Maps"


def write_summary(run_dir: Path, **changes: Any) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    summary = {"result": "Victory", "race": "terran", "game_seconds": 300.4, "behaviors": {}}
    summary.update(changes)
    path = run_dir / "summary.json"
    path.write_text(json.dumps(summary), encoding="utf-8")
    return path


def a_picture(width: int = 60, height: int = 40) -> Any:
    from copilot.images import Picture

    return Picture(width, height, bytes([200, 30, 30, 255]) * (width * height))


# ---------------------------------------------------------------- what the fixtures do

GAME_COMMANDS = frozenset({"play", "scenario", "autotest", "simtest", "spike", "start"})


def guard_game_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """Each file's autouse `no_game_from_a_test`: GameRun's real Popen (its default argument,
    bound when the class was made) fails the test for a `copilot` command that would launch
    StarCraft II; `copilot builds` still runs for real (test_game_run_starts_a_real_child).
    conftest's guard cannot reach a child process, so this one stops it before it starts."""
    real = subprocess.Popen

    def guarded(command: Sequence[Any], *args: Any, **kwargs: Any) -> Any:
        words = {str(part) for part in command}
        if "copilot.main" in words and words & GAME_COMMANDS:
            pytest.fail(f"a test must not start a game: {' '.join(map(str, command))}")
        return real(command, *args, **kwargs)

    defaults = gui.GameRun.__init__.__defaults__ or ()
    patched = tuple(guarded if d is real else d for d in defaults)
    assert patched != defaults, "GameRun's default Popen not found: the guard needs a look"
    monkeypatch.setattr(gui.GameRun.__init__, "__defaults__", patched)


def shared_tk() -> Iterator[Any]:
    """Each file's module-scoped `tk_app`: one Tk for the module's window tests (starting and
    stopping a Tk for each one cost about 0.25 s a test); each test gets its own window on it
    (`root`). Skipped where Tk cannot start."""
    tk = pytest.importorskip("tkinter")
    try:
        app = tk.Tk()
    except tk.TclError as e:  # no display
        pytest.skip(f"Tk cannot start here: {e}")
    app.withdraw()
    yield app
    with contextlib.suppress(tk.TclError):
        app.destroy()


BUILT: list[LauncherWindow] = []  # the windows the running test built (make_window)


def fresh_root(tk_app: Any) -> Iterator[Any]:
    """Each file's `root`: a fresh withdrawn Toplevel on the shared Tk, for one test's
    window(s). Nothing of it is left for the next test: the after() jobs it started (the game
    poll) are cancelled, it is destroyed with its widgets and their callbacks, and its windows'
    variables lose their traces. The ttk styles belong to the shared Tk, but every
    LauncherWindow sets them all again (apply_theme) and no test changes one."""
    import tkinter as tk

    before = set(after_jobs(tk_app))
    top = tk.Toplevel(tk_app)
    top.withdraw()
    yield top
    for job in set(after_jobs(tk_app)) - before:
        tk_app.tk.call("after", "cancel", job)
    # the whole tree in one Tcl call (a few times faster than tkinter's widget by widget; no
    # error if the test closed it), then tkinter's side: each widget's callbacks
    tk_app.tk.call("destroy", str(top))
    with contextlib.suppress(tk.TclError):
        top.destroy()
    while BUILT:
        untrace(BUILT.pop())


def after_jobs(app: Any) -> tuple[str, ...]:
    return tuple(app.tk.splitlist(app.tk.call("after", "info")))


def untrace(window: LauncherWindow) -> None:
    """Take the traces off a window's variables (race, vs, the assists'...): their callbacks
    hold the window, which would otherwise outlive its test, images and all, in the shared Tk."""
    import tkinter as tk

    values = list(vars(window).values())
    values += [v for d in values if isinstance(d, dict) for v in d.values()]
    for var in values:
        if isinstance(var, tk.Variable):
            for mode, callback in var.trace_info():
                var.trace_remove(mode, callback)


# ---------------------------------------------------------------- the window

# Steven's monitors (2026-12-06, in the screen's own pixels): the laptop's 2880x1800 at 200%,
# primary, and a 2560x1440 one to its left; each with a taskbar 80 or 40 pixels tall
LAPTOP = Monitor("DISPLAY1", Rect(0, 0, 2880, 1800), Rect(0, 0, 2880, 1720), primary=True)
LEFT = Monitor("DISPLAY2", Rect(-2560, 0, 2560, 1440), Rect(-2560, 0, 2560, 1400), primary=False)
MONITORS = [LAPTOP, LEFT]


class FakeRun:
    """A game the test plays out: poll() codes and the lines each tick finds."""

    def __init__(self, log_path: Path, codes: list[int | None], lines: list[list[str]]) -> None:
        self.log_path, self.codes, self.lines = log_path, codes, lines
        self.run_dir: Path | None = None
        self.closed = False

    def poll(self) -> int | None:
        return self.codes.pop(0)

    def new_lines(self) -> list[str]:
        lines = self.lines.pop(0) if self.lines else []
        for line in lines:
            if line.startswith(RUN_FOLDER_LINE):
                self.run_dir = Path(line[len(RUN_FOLDER_LINE) :])
        return lines

    def close(self) -> None:
        self.closed = True


def no_game(argv: Sequence[str], log_path: Path) -> FakeRun:
    """The window's launcher in every test that does not bring its own: a game that is still
    running, never a real process (2026-11-25: a test pressed Start with the real one, and
    the `copilot play` child started a realtime StarCraft II game)."""
    return FakeRun(log_path, [None] * 1000, [])


def no_download(folder: Path) -> Any:
    """The window's official emblems in every test that does not bring its own: never the
    network (Blizzard's site)."""
    pytest.fail(f"a test must not download the official emblems into {folder}")


def make_window(root: Any, maps_dir: Path, tmp_path: Path, **kw: Any) -> LauncherWindow:
    """Never Steven's images/ or the installed game's icon: the test's own (none by default);
    never a real game: `no_game` unless the test passes its own start_game; never the network:
    `no_download` unless the test passes its own fetch_emblems; never Steven's Variables.txt:
    SC2's own display setting not found unless the test passes its own sc2_display, nor where
    SC2 keeps its window (sc2_screen); never this computer's monitors: MONITORS, his two
    (the widest SCREEN dropdown), unless the test passes its own."""
    cfg = kw.pop("cfg", CFG)
    options: dict[str, Any] = {
        "images_dir": tmp_path / "images",
        "cache_dir": tmp_path / "image-cache",
        "game_icon": lambda: None,
        "start_game": no_game,
        "fetch_emblems": no_download,
        "sc2_display": lambda: None,
        "monitors": lambda: MONITORS,
        "sc2_screen": lambda _found: None,
        "assists": ASSISTS if cfg is CFG else None,  # read once (the window reads its own)
        **kw,
    }
    window = LauncherWindow(
        root,
        cfg,
        LIBRARY,
        maps_dir=maps_dir,
        last_path=tmp_path / "last.json",
        log_path=tmp_path / "gui.log",
        **options,
    )
    BUILT.append(window)  # untraced when the test ends (fresh_root)
    return window


def switched(window: LauncherWindow, language: str) -> LauncherWindow:
    """The window built again in `language` (the language switch), untraced when the test
    ends as make_window's are."""
    window.language_var.set(language)
    other = window.switch_language()
    if other is not window:
        BUILT.append(other)
    return other


def pick(box: Any, entries: list[Item], value: str) -> None:
    box.current(next(i for i, e in enumerate(entries) if e.value == value))


def label_texts(widget: Any) -> list[str]:
    """Every label's and button's text under `widget`."""
    out = []
    for child in widget.winfo_children():
        with contextlib.suppress(Exception):
            text = str(child.cget("text"))
            if text:
                out.append(text)
        out += label_texts(child)
    return out
