"""`copilot gui` (copilot/gui.py): the dropdowns' entries, the game process and its output, what
the window says when a game ends, the desktop shortcut, and the window itself (built withdrawn,
each test's in its own Toplevel on one Tk for the module; skipped where Tk cannot start). No SC2:
games are fakes; the one real child is `copilot builds`."""

from __future__ import annotations

import contextlib
import json
import struct
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fakes import config

from copilot import gui
from copilot import main as cli
from copilot.assists import catalog
from copilot.coach.library import load_library
from copilot.config import REPO_ROOT
from copilot.gui import GameRun, Item, LauncherWindow, outcome_of
from copilot.launcher import DEFAULT_BUILD, NO_BUILD, Choices, MapEntry, command_line, load_last
from copilot.runner import RUN_FOLDER_LINE
from copilot.screens import Monitor, Rect

CFG = config({"game": {"language": "en"}})  # these tests read the English words
LIBRARY = load_library()
ASSISTS = catalog(CFG)


def touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"map")
    return path


@pytest.fixture
def maps_dir(tmp_path: Path) -> Path:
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


# ---------------------------------------------------------------- the dropdowns' entries


def test_entries_show_the_value_and_its_note() -> None:
    difficulties = gui.named(("Medium", "CheatVision"))
    assert difficulties == [
        Item("Medium", "Medium"),
        Item("CheatVision", "CheatVision  -  cheats: sees the whole map"),
    ]
    maps = gui.map_items([MapEntry("Simple64", "Melee"), MapEntry("Loose", "")], "x")
    assert [m.text for m in maps] == ["Simple64   (Maps/Melee)", "Loose"]
    assert gui.map_items([], "Simple64")[0].value == "Simple64"  # nothing installed


def test_build_entries_follow_the_matchup() -> None:
    builds = gui.build_items("terran", "zerg", LIBRARY, CFG)
    key = CFG.default_builds()["terran"]["zerg"]
    assert builds[0].value == DEFAULT_BUILD and key in builds[0].text
    assert builds[-1].value == NO_BUILD
    # a 1v1: the builds meant for zerg (Steven, 2026-11-27)
    meant = {b.key for b in LIBRARY.for_race("terran") if "zerg" in b.vs}
    assert {b.value for b in builds[1:-1]} == meant
    for build in builds[1:-1]:  # each with its name, its one-line description under it
        found = LIBRARY.find(build.value, "terran")
        assert found is not None
        assert build.text == f"{build.value}  -  {found.title('en')}"
        assert build.note == found.description
    assert [b.value for b in gui.build_items("random", "zerg", LIBRARY, CFG)] == [
        DEFAULT_BUILD,
        NO_BUILD,
    ]


# ---------------------------------------------------------------- the game process


def test_the_game_gets_a_console_python(tmp_path: Path) -> None:
    """Started from pythonw (no console), the game runs on python.exe beside it (a hidden
    console the voice's PowerShell inherits)."""
    scripts = tmp_path / "Scripts"
    touch(scripts / "pythonw.exe")
    assert gui.console_python(str(scripts / "pythonw.exe")) == scripts / "pythonw.exe"
    touch(scripts / "python.exe")
    assert gui.console_python(str(scripts / "pythonw.exe")) == scripts / "python.exe"
    assert gui.console_python(str(scripts / "python.exe")) == scripts / "python.exe"


class FakeProcess:
    def __init__(self) -> None:
        self.code: int | None = None

    def poll(self) -> int | None:
        return self.code


def test_game_run_reads_its_output_as_it_comes(tmp_path: Path) -> None:
    calls: list[tuple[list[str], dict[str, Any]]] = []
    process = FakeProcess()

    def popen(command: list[str], **kw: Any) -> FakeProcess:
        calls.append((command, kw))
        return process

    log = tmp_path / "runs" / "start-gui.log"
    run = GameRun(["play", "--race", "random"], log, popen=popen, python=Path("py.exe"))
    (command, kw) = calls[0]
    assert command == ["py.exe", "-m", "copilot.main", "play", "--race", "random"]
    assert kw["cwd"] == str(REPO_ROOT) and kw["stderr"] == subprocess.STDOUT
    assert kw["creationflags"] == gui.NO_WINDOW and kw["stdin"] == subprocess.DEVNULL
    assert kw["env"]["PYTHONIOENCODING"] == "utf-8" and kw["env"]["PYTHONUNBUFFERED"] == "1"
    out = kw["stdout"]  # the game writes into the log file
    out.write(b"\x1b[32m2026-11-23 INFO\x1b[0m | Creating new game\r\n")
    out.write(f"{RUN_FOLDER_LINE}{tmp_path / 'runs' / 'r1'}\n".encode())
    out.write("[copilot] random race: SC2 gave you zerg; 中文\nhalf a li".encode())
    out.flush()
    assert run.poll() is None
    assert run.new_lines() == [
        "2026-11-23 INFO | Creating new game",
        f"{RUN_FOLDER_LINE}{tmp_path / 'runs' / 'r1'}",
        "[copilot] random race: SC2 gave you zerg; 中文",
    ]
    assert run.run_dir == tmp_path / "runs" / "r1"
    out.write(b"ne")
    out.flush()
    process.code = 0
    assert run.poll() == 0
    assert run.new_lines() == ["half a line"]  # the last line, without its newline
    run.close()


@pytest.mark.slow
def test_game_run_starts_a_real_child(tmp_path: Path) -> None:
    """The real Popen path (hidden console, output to the log) with a harmless command."""
    run = GameRun(["builds"], tmp_path / "gui.log", python=Path(sys.executable))
    try:
        run.process.wait(timeout=120)
        assert run.poll() is not None
        text = "\n".join(run.new_lines())
    finally:
        run.close()
    assert "use: copilot play --build KEY" in text


# ---------------------------------------------------------------- when the game ends


def test_the_result_and_summary_of_a_game(tmp_path: Path) -> None:
    run_dir = tmp_path / "r1"
    path = write_summary(run_dir, race="zerg", race_requested="random")
    outcome = outcome_of(0, run_dir)
    assert outcome.headline == "Victory as zerg (random), game time 5:00"
    assert outcome.summary_path == path and "Copilot post-game summary" in outcome.details
    # the SC2 window closed mid-game (seen 2026-11-23 from the window): said plainly
    write_summary(run_dir, result=None, error="ClientConnectionResetError: Cannot write to x")
    assert outcome_of(1, run_dir).headline == (
        "No result: StarCraft II was closed. You played terran, game time 5:00"
    )
    write_summary(run_dir, result=None, error="KeyError: 'x'")
    assert outcome_of(1, run_dir).headline == (
        "No result as terran, game time 5:00; error: KeyError: 'x'"
    )


def test_burnysc2_lines_are_shortened_for_the_window() -> None:
    line = "2026-11-23 20:28:29.677 -08:00 | INFO     | sc2.controller:create_game:52 - Players: x"
    assert gui.tidy(line) == "20:28:29 sc2: Players: x"
    warning = "2026-11-23 20:28:29.677 -08:00 | WARNING  | sc2.main:_play_game:225 - late"
    assert gui.tidy(warning) == "20:28:29 sc2 WARNING: late"
    assert gui.tidy("[copilot] run folder: x") == "[copilot] run folder: x"


@pytest.mark.parametrize(
    ("code", "words"),
    [(2, "config error"), (3, "preflight NOT READY"), (4, "Another game"), (7, "exit code 7")],
)
def test_a_game_that_did_not_start(code: int, words: str, tmp_path: Path) -> None:
    outcome = outcome_of(code, None)
    assert words in outcome.headline and outcome.summary_path is None
    assert outcome_of(code, tmp_path / "no-summary").summary_path is None


# ---------------------------------------------------------------- the desktop shortcut


def test_the_shortcut_runs_the_window_without_a_console(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    uvw = touch(tmp_path / "bin" / "uvw.exe")
    monkeypatch.setattr(gui, "uvw_path", lambda: uvw)
    seen: list[dict[str, Any]] = []

    def run(command: list[str], **kw: Any) -> Any:
        seen.append({"command": command, **kw})
        return subprocess.CompletedProcess(command, 0, stdout=f"{tmp_path / 'x.lnk'}\n")

    own = own_pictures(tmp_path)  # never Steven's images/ or runs/
    assert gui.make_shortcut(tmp_path, run=run, **own) == tmp_path / "x.lnk"
    env = seen[0]["env"]
    assert env["LNK_TARGET"] == str(uvw) and env["LNK_DIR"] == str(tmp_path)
    assert env["LNK_ARGS"] == f'run --directory "{REPO_ROOT}" pythonw -m copilot.main gui'
    assert env["LNK_WORKDIR"] == str(REPO_ROOT) and env["LNK_NAME"] == "SC2 Copilot.lnk"
    monkeypatch.setattr(gui, "uvw_path", lambda: None)
    with pytest.raises(FileNotFoundError, match=r"uvw\.exe"):
        gui.make_shortcut(tmp_path, run=run, **own)


def own_pictures(tmp_path: Path) -> dict[str, Path]:
    """The shortcut's images/, cache and .ico in the test's folder."""
    return {
        "images_dir": tmp_path / "images",
        "cache_dir": tmp_path / "image-cache",
        "ico": tmp_path / "runs" / "copilot-icon.ico",
    }


def test_the_shortcut_icon_is_icon_png_else_the_game(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The .ico itself is checked entry by entry in tests/test_images.py."""
    from copilot import preflight
    from copilot.images import ICO_SIZES, read_png

    uvw = touch(tmp_path / "bin" / "uvw.exe")
    game = touch(tmp_path / "sc2" / "StarCraft II.exe")
    monkeypatch.setattr(preflight, "current_layout", lambda: preflight.WINDOWS)
    monkeypatch.setenv("SC2PATH", str(game.parent))
    own = own_pictures(tmp_path)
    ico, png = own["ico"], own["images_dir"] / "icon.png"

    def icon() -> str:
        return gui.shortcut_settings(uvw, **own)["LNK_ICON"]

    assert icon() == f"{game},0" and not ico.exists()  # no icon.png: as before
    png.parent.mkdir()
    png.write_bytes(a_picture(300, 120).png())
    assert icon() == f"{ico},0"
    data = ico.read_bytes()
    assert struct.unpack("<HHH", data[:6]) == (0, 1, len(ICO_SIZES))
    (offset,) = struct.unpack("<I", data[18:22])  # the first entry: 256 x 256 (size bytes 0)
    assert data[6:8] == b"\x00\x00" and read_png(data[offset:]).width == 256
    png.write_bytes(b"not a png")  # unreadable: the game's icon again
    assert icon() == f"{game},0"
    png.write_bytes(a_picture().png())
    own["ico"] = touch(tmp_path / "a-file") / "copilot-icon.ico"  # its folder is a file
    assert icon() == f"{game},0"  # the .ico cannot be written: the game's icon
    game.unlink()
    assert icon() == str(uvw)  # no game either: uv's


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="Windows shortcuts")
def test_a_real_shortcut_in_a_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    uvw = touch(tmp_path / "bin" / "uvw.exe")
    monkeypatch.setattr(gui, "uvw_path", lambda: uvw)
    own = own_pictures(tmp_path)
    own["images_dir"].mkdir()
    (own["images_dir"] / "icon.png").write_bytes(a_picture(90, 60).png())
    link = gui.make_shortcut(tmp_path, **own)
    assert link == tmp_path / "SC2 Copilot.lnk" and link.is_file()
    read = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{link}'); "
            "$s.TargetPath; $s.Arguments; $s.IconLocation",
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()
    assert read == [
        str(uvw),
        f'run --directory "{REPO_ROOT}" pythonw -m copilot.main gui',
        f"{own['ico']},0",
    ]
    assert own["ico"].is_file()


# ---------------------------------------------------------------- the CLI


def test_copilot_gui_opens_the_window(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    seen: list[Any] = []

    def run_gui(cfg: Any, config: Path | None = None, language: str | None = None) -> int:
        seen.append((cfg, config))
        return 0

    monkeypatch.setattr(gui, "run_gui", run_gui)
    assert cli.main(["gui"]) == 0
    assert seen[0][0].game.race == "terran" and seen[0][1] is None
    errors: list[str] = []
    monkeypatch.setattr(gui, "show_error", errors.append)
    bad = tmp_path / "bad.yaml"
    bad.write_text("game: { race: orc }\n", encoding="utf-8")
    assert cli.main(["gui", "--config", str(bad)]) == cli.EXIT_CONFIG_ERROR
    assert "unknown race 'orc'" in errors[0] and len(seen) == 1  # a message box, no window
    monkeypatch.setattr(gui, "make_shortcut", lambda: tmp_path / "SC2 Copilot.lnk")
    assert cli.main(["gui", "--shortcut"]) == 0 and len(seen) == 1


# ---------------------------------------------------------------- the window


GAME_COMMANDS = frozenset({"play", "scenario", "autotest", "simtest", "spike", "start"})


@pytest.fixture(autouse=True)
def no_game_from_a_test(monkeypatch: pytest.MonkeyPatch) -> None:
    """GameRun's real Popen (its default argument, bound when the class was made) fails the
    test for a `copilot` command that would launch StarCraft II; `copilot builds` still runs
    for real (test_game_run_starts_a_real_child). conftest's guard cannot reach a child
    process, so this one stops it before it starts."""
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


@pytest.fixture(scope="module")
def tk_app() -> Iterator[Any]:
    """One Tk for the module's window tests: starting and stopping a Tk for each one cost about
    0.25 s a test. Each test gets its own window on it (`root`)."""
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
# Steven's monitors (2026-12-06, in the screen's own pixels): the laptop's 2880x1800 at 200%,
# primary, and a 2560x1440 one to its left; each with a taskbar 80 or 40 pixels tall
LAPTOP = Monitor("DISPLAY1", Rect(0, 0, 2880, 1800), Rect(0, 0, 2880, 1720), primary=True)
LEFT = Monitor("DISPLAY2", Rect(-2560, 0, 2560, 1440), Rect(-2560, 0, 2560, 1400), primary=False)
MONITORS = [LAPTOP, LEFT]


@pytest.fixture
def root(tk_app: Any) -> Iterator[Any]:
    """A fresh withdrawn Toplevel on the shared Tk, for one test's window(s). Nothing of it is
    left for the next test: the after() jobs it started (the game poll) are cancelled, it is
    destroyed with its widgets and their callbacks, and its windows' variables lose their
    traces. The ttk styles belong to the shared Tk, but every LauncherWindow sets them all
    again (apply_theme) and no test changes one."""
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
    BUILT.append(window)  # untraced when the test ends (the `root` fixture)
    return window


def pick(box: Any, entries: list[Item], value: str) -> None:
    box.current(next(i for i, e in enumerate(entries) if e.value == value))


def test_the_window_starts_on_the_defaults(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    window = make_window(root, maps_dir, tmp_path)
    root.update_idletasks()
    default = Choices(
        "terran",
        "zerg",
        "Medium",
        "RandomBuild",
        "Simple64",
        language="en",
        display="sc2",
        screen="sc2",
    )
    assert window.choices() == default
    assert window.command.get() == command_line(window.argv())
    assert window.command.get().startswith("uv run copilot play --race terran --vs zerg")
    assert [e.value for e in window.map_entries] == ["Simple64", "Flat32"]  # real maps first
    assert window.map_entries[1].text.startswith("Flat32 (test)")
    assert not window.start_button.instate(["disabled"])


def test_the_window_remembers_the_last_game(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    from copilot.launcher import save_last

    last = Choices(
        "protoss",
        "terran",
        "Hard",
        "Air",
        "Flat32",
        NO_BUILD,
        language="en",
        display="fullscreen",
        screen=LEFT.value,  # his screen on the left (MONITORS)
    )
    save_last(last, tmp_path / "last.json")
    window = make_window(root, maps_dir, tmp_path)
    assert window.choices() == last  # a plain map name, saved before the "(test)" labels
    assert window.map_entries[window.map.current()].value == "Flat32"


def test_a_build_not_for_the_new_opponent_gives_way(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """Steven, 2026-11-27: a 1v1 lists only the builds meant for the opponent. hellbanshee is
    vs zerg: changing the computer to protoss picks the matchup's build and the status line
    says why; back to zerg, the line clears."""
    window = make_window(root, maps_dir, tmp_path)
    window.race.set("terran")
    window.vs.set("zerg")
    window.build.current(next(i for i, e in enumerate(window.builds) if e.value == "hellbanshee"))
    window.vs.set("protoss")  # its trace runs refresh_builds, as the radio button does
    assert "hellbanshee" not in [e.value for e in window.builds]
    assert window.choices().build == DEFAULT_BUILD
    note = "Build hellbanshee is not one for terran vs protoss: the matchup's build instead."
    assert window.status.get() == note
    window.refresh_builds()  # again, the same matchup: the line stays
    assert window.status.get() == note
    window.vs.set("zerg")
    assert window.status.get() == ""


def test_the_last_games_build_that_gave_way_is_said(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """start-last.json from before the filter: a vs-zerg build played vs protoss."""
    from copilot.launcher import save_last

    last = Choices("terran", "protoss", "Hard", "Air", "Flat32", "hellbanshee")
    save_last(last, tmp_path / "last.json")
    window = make_window(root, maps_dir, tmp_path)
    assert window.choices().build == DEFAULT_BUILD
    assert window.status.get().startswith("Build hellbanshee is not one for terran vs protoss")


def test_the_build_list_follows_the_races(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    window = make_window(root, maps_dir, tmp_path)
    key = window.builds[1].value  # a terran build
    window.build.current(1)
    window.vs.set("protoss")
    window.refresh_builds()  # what the radio button runs
    assert window.choices().build == key  # still one of terran's
    assert window.build_note.cget("text")  # its description under the dropdown
    window.race.set("random")
    window.refresh_builds()
    assert [e.value for e in window.builds] == [DEFAULT_BUILD, NO_BUILD]
    assert window.choices().build == DEFAULT_BUILD
    window.build.current(1)
    window.refresh_command()
    assert window.argv()[-2:] == ["--build", "none"] and "--build none" in window.command.get()


def test_start_runs_the_game_and_shows_its_result(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    run_dir = tmp_path / "runs" / "r1"
    started: list[list[str]] = []
    runs: list[FakeRun] = []
    opened: list[Path] = []

    def start_game(argv: list[str], log_path: Path) -> FakeRun:
        started.append(list(argv))
        run = FakeRun(
            log_path,
            codes=[None, 0],
            lines=[
                [f"{RUN_FOLDER_LINE}{run_dir}", "[copilot] random race: SC2 gave you zerg"],
                ["after the game", "Copilot post-game summary", "  no leases this game"],
            ],
        )
        runs.append(run)
        return run

    window = make_window(root, maps_dir, tmp_path, start_game=start_game, open_path=opened.append)
    window.race.set("random")
    window.refresh_builds()
    pick(window.difficulty, window.difficulties, "Hard")
    pick(window.style, window.styles, "Rush")
    pick(window.map, window.map_entries, "Flat32")
    window.refresh_command()
    window.start()
    assert started == [window.argv()]
    assert started[0][:6] == ["play", "--race", "random", "--vs", "zerg", "--difficulty"]
    assert "Rush" in started[0] and "Flat32" in started[0]
    assert load_last(tmp_path / "last.json")["race"] == "random"  # remembered at Start
    assert window.start_button.instate(["disabled"]) and window.difficulty.instate(["disabled"])
    window.start()  # a second press while it runs starts nothing
    assert len(started) == 1

    window.tick()
    assert window.status.get() == "[copilot] random race: SC2 gave you zerg"
    assert window.running is not None and window.outcome is None
    write_summary(run_dir, race="zerg", race_requested="random", result="Defeat")
    window.tick()
    assert window.running is None and runs[0].closed
    assert window.headline.get() == "Defeat as zerg (random), game time 5:00"
    text = window.log_text()
    assert "SC2 gave you zerg" in text and "after the game" in text
    assert text.count("Copilot post-game summary") == 1  # printed by the game: not added again
    assert not window.start_button.instate(["disabled"])
    assert window.difficulty.instate(["readonly"]) and not window.difficulty.instate(["disabled"])
    window.open_summary()
    window.open_folder()
    assert opened == [run_dir / "summary.json", run_dir]


def test_a_game_that_could_not_start(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    def busy(argv: list[str], log_path: Path) -> FakeRun:
        return FakeRun(log_path, codes=[4], lines=[["[copilot] another game holds the lock"]])

    window = make_window(root, maps_dir, tmp_path, start_game=busy)
    window.start()
    window.tick()
    assert "Another game is running" in window.headline.get()
    assert window.summary_button.instate(["disabled"]) and window.running is None

    def broken(argv: list[str], log_path: Path) -> FakeRun:
        raise OSError("no python.exe")

    window = make_window(root, maps_dir, tmp_path, start_game=broken)
    window.start()
    assert window.headline.get() == "Could not start the game: no python.exe"
    assert not window.start_button.instate(["disabled"])


def test_closing_while_a_game_runs_asks_first(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tkinter import messagebox

    answers = [False, True]
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **k: answers.pop(0))
    window = make_window(root, maps_dir, tmp_path, start_game=lambda a, p: FakeRun(p, [None], [[]]))
    window.start()
    window.close()  # "Cancel": the window stays
    assert root.winfo_exists()
    window.close()  # "OK": it closes; the game would keep running
    assert not root.winfo_exists()


# ---------------------------------------------------------------- the look ("a bit fancy")


def selected(window: LauncherWindow, key: str) -> list[str]:
    return [card.race for card in window.cards[key] if card.selected]


def test_race_cards_pick_the_race(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    window = make_window(root, maps_dir, tmp_path, start_game=lambda a, p: FakeRun(p, [None], [[]]))
    assert selected(window, "race") == ["terran"] and selected(window, "vs") == ["zerg"]
    window.cards["race"][3].click()  # what a mouse click on the Random card runs
    assert window.race.get() == "random" and selected(window, "race") == ["random"]
    assert [e.value for e in window.builds] == [DEFAULT_BUILD, NO_BUILD]  # followed the click
    window.pick_race(window.vs, "protoss")
    assert window.argv()[3:5] == ["--vs", "protoss"] and selected(window, "vs") == ["protoss"]
    window.start()  # while a game runs the cards do nothing
    assert not window.cards["race"][0].enabled
    window.pick_race(window.race, "terran")
    assert window.race.get() == "random"


def test_the_map_preview_shows_the_chosen_map(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from copilot.map_preview import Preview

    read: list[Path | None] = []

    def fake_preview(path: Path) -> Preview | None:
        read.append(path)
        if path.stem == "Flat32":
            return Preview(2, 2, bytes(range(12)), 4)
        return None  # Simple64 here is not a real map file

    monkeypatch.setattr(gui, "read_preview", fake_preview)
    window = make_window(root, maps_dir, tmp_path)
    assert window.map_title.cget("text") == "Simple64"
    assert "start locations: unknown" in str(window.map_note.cget("text"))
    assert window.preview.find_withtag("all") and not images(window)  # "no preview"
    pick(window.map, window.map_entries, "Flat32")
    window.refresh_command()
    assert window.map_title.cget("text") == "Flat32" and len(images(window)) == 1
    assert "Maps/Melee" in str(window.map_note.cget("text"))
    assert "4 start locations" in str(window.map_note.cget("text"))
    pick(window.map, window.map_entries, "Simple64")
    window.refresh_command()
    pick(window.map, window.map_entries, "Flat32")
    window.refresh_command()
    assert [p.stem for p in read if p is not None] == ["Simple64", "Flat32"]  # each read once


def test_a_blank_preview_is_explained(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A test map's one-color minimap: its start locations drawn on, a line saying why it is
    blank; with no start locations, the box says so."""
    from copilot.map_preview import MARK_FILL, Preview

    navy = bytes((6, 12, 36)) * 16
    given = {"Flat32": Preview(4, 4, navy, 2, ((1.0, 1.0), (3.0, 3.0)))}
    monkeypatch.setattr(gui, "read_preview", lambda path: given.get(path.stem))
    window = make_window(root, maps_dir, tmp_path)
    pick(window.map, window.map_entries, "Flat32")
    window.refresh_command()
    note = str(window.map_note.cget("text"))
    assert "test map: no terrain in its minimap; start locations marked" in note
    assert "2 start locations" in note and note.isascii()
    (item,) = images(window)
    image = window.preview.itemcget(item, "image")
    size = window.preview_size
    at = round(1.0 / 4 * size), round(1.0 / 4 * size)  # the first start, scaled to the box
    assert tuple(window.root.tk.call(image, "get", *at)) == MARK_FILL
    given["Simple64"] = Preview(4, 4, navy, 0)  # blank, nothing placed (Empty128)
    window.previews.clear()
    pick(window.map, window.map_entries, "Simple64")
    window.refresh_command()
    texts = [
        window.preview.itemcget(i, "text")
        for i in window.preview.find_all()
        if window.preview.type(i) == "text"
    ]
    assert texts == ["no start locations"]
    assert "no start locations" in str(window.map_note.cget("text"))


def images(window: LauncherWindow) -> list[Any]:
    canvas = window.preview
    return [i for i in canvas.find_all() if canvas.type(i) == "image"]


def test_the_difficulty_meter_follows_the_level(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    window = make_window(root, maps_dir, tmp_path)
    assert window.meter.level == 2  # Medium
    pick(window.difficulty, window.difficulties, "CheatInsane")
    window.refresh_command()
    assert window.meter.level == 9


def test_colors_mix() -> None:
    from copilot.gui_theme import mix

    assert mix("#000000", "#ffffff", 0.5) == "#808080"
    assert mix("#102030", "#102030", 0.7) == "#102030"


# ---------------------------------------------------------------- official pictures (images/)


def a_picture(width: int = 60, height: int = 40) -> Any:
    from copilot.images import Picture

    return Picture(width, height, bytes([200, 30, 30, 255]) * (width * height))


def test_a_race_picture_replaces_the_drawn_emblem(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    folder = tmp_path / "images"
    folder.mkdir()
    (folder / "protoss.png").write_bytes(a_picture().png())
    (folder / "zerg.png").write_bytes(b"not a png")  # skipped: the emblem stays
    window = make_window(root, maps_dir, tmp_path)
    assert set(window.race_pictures) == {"protoss"}
    card = window.cards["race"][1]
    assert card.race == "protoss" and card.pictures is not None
    canvas = card.canvas

    def shown() -> list[str]:
        return [canvas.itemcget(i, "image") for i in canvas.find_all() if canvas.type(i) == "image"]

    normal, faded = card.pictures
    assert shown() == [str(normal)]
    assert normal.width() <= int(gui.RaceCard.PICTURE[0] * window.unit)
    window.set_inputs(False)  # a game runs: the picture fades with the card
    assert shown() == [str(faded)]
    assert window.cards["race"][2].pictures is None  # zerg: drawn


# the race cards' EMBLEMS switch (Steven, 2026-12-03: "种族卡片上的图案一键切换")


def race_pictures(tmp_path: Path, *races: str) -> Path:
    folder = tmp_path / "images"
    folder.mkdir(exist_ok=True)
    for race in races:
        (folder / f"{race}.png").write_bytes(a_picture().png())
    return folder


def card_shows(card: Any) -> str:
    """What a race card shows: "picture" (an image on its canvas) or "drawn" (the emblem's
    shapes, no image)."""
    kinds = [card.canvas.type(i) for i in card.canvas.find_all()]
    if "image" in kinds:
        return "picture"
    assert {"polygon", "line", "oval"} & set(kinds), kinds  # the emblem is there
    return "drawn"


def every_card(window: LauncherWindow) -> dict[str, list[str]]:
    return {key: [card_shows(c) for c in cards] for key, cards in window.cards.items()}


def test_one_click_switches_every_race_card(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """Pictures by default when there are any; a click on drawn puts the emblems on every card
    (yours and the computer's) at once, a click on pictures brings them back; a race with no
    picture stays drawn either way. Each click is kept in start-last.json at once."""
    race_pictures(tmp_path, "terran", "protoss")
    window = make_window(root, maps_dir, tmp_path)
    buttons = window.emblems_buttons
    assert window.emblems.get() == "pictures" and window.emblems_hint is None
    assert not any(b.instate(["disabled"]) for b in buttons.values())
    with_pictures = ["picture", "picture", "drawn", "drawn"]  # terran protoss zerg random
    assert every_card(window) == {"race": with_pictures, "vs": with_pictures}
    buttons["drawn"].invoke()  # what a click on it runs
    assert every_card(window) == {"race": ["drawn"] * 4, "vs": ["drawn"] * 4}
    assert load_last(tmp_path / "last.json")["emblems"] == "drawn"
    terran = window.cards["race"][0]
    terran._hover(True)  # redrawn under the mouse: still drawn
    assert card_shows(terran) == "drawn"
    window.pick_race(window.race, "protoss")  # another race: the cards stay drawn
    assert every_card(window)["race"] == ["drawn"] * 4
    buttons["pictures"].invoke()
    assert every_card(window) == {"race": with_pictures, "vs": with_pictures}
    assert load_last(tmp_path / "last.json")["emblems"] == "pictures"
    window.start()  # a game runs: the switch still works, the pictures fade with the cards
    assert not buttons["drawn"].instate(["disabled"])
    buttons["drawn"].invoke()
    assert every_card(window)["race"] == ["drawn"] * 4
    buttons["pictures"].invoke()
    assert terran.pictures is not None
    image = next(i for i in terran.canvas.find_all() if terran.canvas.type(i) == "image")
    assert terran.canvas.itemcget(image, "image") == str(terran.pictures[1])  # faded


def test_the_emblems_choice_is_remembered(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """Saved: opens drawn; a game started keeps it; the language switch carries it. An old
    start-last.json without it, or a value it does not know: the pictures."""
    from copilot.launcher import save_last

    race_pictures(tmp_path, "zerg")
    last = tmp_path / "last.json"
    save_last(Choices("terran", "zerg", "Hard", "Air", "Simple64", language="en"), last)
    assert make_window(root, maps_dir, tmp_path).emblems.get() == "pictures"  # an old file
    first = make_window(root, maps_dir, tmp_path)
    first.emblems_buttons["drawn"].invoke()
    window = make_window(root, maps_dir, tmp_path)  # opened again
    assert window.emblems.get() == "drawn"
    assert every_card(window)["vs"] == ["drawn"] * 4
    window.start()  # the game's choices saved: the emblems stay
    assert load_last(last)["emblems"] == "drawn"
    window.finish(0)
    window.language_var.set("zh")
    chinese = window.switch_language()
    BUILT.append(chinese)
    assert chinese.emblems.get() == "drawn" and every_card(chinese)["vs"] == ["drawn"] * 4
    last.write_text(json.dumps({"emblems": "sparkly"}), encoding="utf-8")
    assert make_window(root, maps_dir, tmp_path).emblems.get() == "pictures"


def test_no_race_picture_greys_the_switch_and_points_to_the_folder(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """images/ without a race picture (icon.png and a map's do not count): the switch greyed
    on drawn, a click on it does nothing; a small line names the four files, and a click on
    it opens the folder in Explorer (made first when it is not there)."""
    opened: list[Path] = []
    monkeypatch.setattr(gui.os, "startfile", opened.append, raising=False)
    monkeypatch.setattr(gui.subprocess, "Popen", lambda *a, **k: pytest.fail("not Notepad"))
    images_dir = tmp_path / "images"
    assert not images_dir.exists()
    window = make_window(root, maps_dir, tmp_path)
    buttons = window.emblems_buttons
    assert window.emblems.get() == "drawn"
    assert all(b.instate(["disabled"]) for b in buttons.values())
    buttons["pictures"].invoke()  # greyed: nothing
    assert window.emblems.get() == "drawn" and not (tmp_path / "last.json").exists()
    assert every_card(window) == {"race": ["drawn"] * 4, "vs": ["drawn"] * 4}
    hint = window.emblems_hint
    assert hint is not None and str(hint.cget("cursor")) == "hand2"
    text = str(hint.cget("text"))
    assert all(f"{race}.png" in text for race in ("terran", "protoss", "zerg", "random"))
    assert "images\\" in text
    hint.event_generate("<Button-1>")  # a click on it
    assert opened == [images_dir] and images_dir.is_dir()
    window.set_inputs(False)  # a game ran: still greyed after it
    window.set_inputs(True)
    assert all(b.instate(["disabled"]) for b in buttons.values())
    (images_dir / "icon.png").write_bytes(a_picture().png())  # not a race's
    assert make_window(root, maps_dir, tmp_path).emblems_hint is not None
    race_pictures(tmp_path, "random")
    window = make_window(root, maps_dir, tmp_path)  # reopened with one: no hint, switch on
    assert window.emblems_hint is None and window.emblems.get() == "pictures"
    assert every_card(window)["race"] == ["drawn", "drawn", "drawn", "picture"]


def test_the_emblems_switch_in_both_languages(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    english, chinese = ["EMBLEMS", "drawn", "pictures"], ["图案", "画的", "图片"]
    for cfg, words in ((CFG, english), (config(), chinese)):
        window = make_window(root, maps_dir, tmp_path, cfg=cfg)
        assert label_texts(window.emblems_buttons["drawn"].master) == words
        hint = str(window.emblems_hint.cget("text"))
        assert "terran.png" in hint and "images\\" in hint
        assert hint.isascii() == (cfg is CFG)  # the English has no Chinese in it


# the official emblems (Steven, 2026-12-04: "one button to let user agree to download and use
# it, we don't hardcode"): copilot/official_emblems.py, never the network here


OFFER = "Download the official emblems from Blizzard's site"


class StubDownload:
    """The window's fetch_emblems: writes the official races' pictures (made up) into the
    folder, or raises `error`; notes the folder and the thread it ran on."""

    def __init__(self, error: BaseException | None = None) -> None:
        self.error = error
        self.calls: list[tuple[Path, str]] = []

    def __call__(self, folder: Path) -> Any:
        import threading

        from copilot.official_emblems import Downloaded

        self.calls.append((folder, threading.current_thread().name))
        if self.error is not None:
            raise self.error
        done = Downloaded()
        for race in ("terran", "protoss", "zerg"):
            path = folder / f"{race}.png"
            if path.exists():
                done.kept.append(path)
                continue
            folder.mkdir(parents=True, exist_ok=True)
            path.write_bytes(a_picture(64, 64).png())
            done.written.append(path)
        return done


def answer_dialog(monkeypatch: pytest.MonkeyPatch, answer: bool) -> list[Path]:
    """ask_to_download answered without a person: the folders it was shown."""
    asked: list[Path] = []

    def ask(root: Any, words: Any, folder: Path) -> bool:
        asked.append(folder)
        return answer

    monkeypatch.setattr(gui, "ask_to_download", ask)
    return asked


def finish_download(window: LauncherWindow) -> None:
    """The worker thread done, then what the Tk loop's next look (download_tick) does."""
    assert window.download_thread is not None
    window.download_thread.join(timeout=10)
    assert not window.download_thread.is_alive()
    window.download_tick()


def test_the_offer_shows_while_an_official_picture_is_missing(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """No race picture: the offer, and under it the line that opens the folder. Some of
    terran, protoss, zerg: the offer alone. All three (random has no official one): neither."""
    from copilot.ui_text import ui_words

    window = make_window(root, maps_dir, tmp_path)
    assert window.offer_link is not None and str(window.offer_link.cget("text")) == OFFER
    assert str(window.offer_link.cget("cursor")) == "hand2"
    assert window.emblems_hint is not None
    assert window.offer_link.master is window.emblems_hint.master  # one place under the cards
    assert int(window.offer_link.grid_info()["row"]) < int(window.emblems_hint.grid_info()["row"])
    race_pictures(tmp_path, "terran", "random")
    window = make_window(root, maps_dir, tmp_path)
    assert window.offer_link is not None and window.emblems_hint is None
    race_pictures(tmp_path, "protoss", "zerg")
    window = make_window(root, maps_dir, tmp_path)
    assert window.offer_link is None and window.emblems_hint is None
    assert ui_words("zh")("gui_official_offer") == "从暴雪官网下载官方种族图标"


def test_cancel_downloads_nothing(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked = answer_dialog(monkeypatch, False)
    stub = StubDownload()
    window = make_window(root, maps_dir, tmp_path, fetch_emblems=stub)
    window.offer_link.event_generate("<Button-1>")  # a click on it
    assert asked == [tmp_path / "images"]
    assert stub.calls == [] and window.download_thread is None and not window.downloading
    assert str(window.offer_link.cget("text")) == OFFER
    assert not (tmp_path / "images").exists() and not (tmp_path / "last.json").exists()
    assert all(b.instate(["disabled"]) for b in window.emblems_buttons.values())


def test_a_download_puts_the_emblems_on_the_cards(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Download: the line says it is downloading while a worker thread does it (the window
    keeps answering; no language switch meanwhile); then every card shows its picture at
    once, random stays drawn, the switch is on pictures and that is saved; the folder's line
    goes, the offer says what was saved and is not offered again."""
    asked = answer_dialog(monkeypatch, True)
    errors: list[Any] = []  # what a Tk callback raised (Tk only prints it)
    monkeypatch.setattr(root._root(), "report_callback_exception", lambda *e: errors.append(e))
    stub = StubDownload()
    window = make_window(root, maps_dir, tmp_path, fetch_emblems=stub)
    hint = window.emblems_hint
    window.offer_link.event_generate("<Button-1>")
    assert window.downloading
    assert str(window.offer_link.cget("text")) == "Downloading the emblems from Blizzard's site..."
    window.language_var.set("zh")
    assert window.switch_language() is window and window.language_var.get() == "en"
    finish_download(window)
    assert stub.calls == [(tmp_path / "images", "official-emblems")]  # not the Tk thread
    assert not window.downloading
    pictures = ["picture", "picture", "picture", "drawn"]  # terran protoss zerg random
    assert every_card(window) == {"race": pictures, "vs": pictures}
    assert window.emblems.get() == "pictures"
    assert not any(b.instate(["disabled"]) for b in window.emblems_buttons.values())
    assert load_last(tmp_path / "last.json")["emblems"] == "pictures"
    assert window.emblems_hint is None and hint.grid_info() == {}  # hidden
    # the panel resized: the lines' wrapping still finds them (2026-12-04: a destroyed hint
    # raised TclError here)
    window.offer_link.master.master.event_generate("<Configure>", width=600, height=400)
    assert errors == []
    text = str(window.offer_link.cget("text"))
    assert (
        text == "Saved in images\\: terran.png, protoss.png, zerg.png (Blizzard's official emblems)"
    )
    window.offer_link.event_generate("<Button-1>")  # done: not offered again
    assert len(asked) == 1
    window.emblems_buttons["drawn"].invoke()  # the switch works as with pictures put there
    assert every_card(window)["race"] == ["drawn"] * 4
    reopened = make_window(root, maps_dir, tmp_path)
    assert reopened.offer_link is None and every_card(reopened)["vs"] == ["drawn"] * 4


def test_a_download_after_drawn_was_chosen_switches_to_pictures(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Your own terran.png kept, drawn saved: the download fills protoss and zerg and the cards
    show the pictures (the click asked for them)."""
    from copilot.launcher import remember

    answer_dialog(monkeypatch, True)
    folder = race_pictures(tmp_path, "terran")
    own = (folder / "terran.png").read_bytes()
    remember("emblems", "drawn", tmp_path / "last.json")
    stub = StubDownload()
    window = make_window(root, maps_dir, tmp_path, fetch_emblems=stub)
    assert window.emblems.get() == "drawn" and window.emblems_hint is None
    window.offer_emblems()
    finish_download(window)
    assert (folder / "terran.png").read_bytes() == own
    assert str(window.offer_link.cget("text")).startswith(
        "Saved in images\\: protoss.png, zerg.png"
    )
    assert window.emblems.get() == "pictures"
    assert load_last(tmp_path / "last.json")["emblems"] == "pictures"
    assert every_card(window)["race"] == ["picture", "picture", "picture", "drawn"]


def test_a_failed_download_says_why_and_offers_the_site(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The message says why and asks whether to open Blizzard's page in the browser; the
    offer is back, to try again; nothing changed on the cards or in start-last.json."""
    from tkinter import messagebox

    from copilot.official_emblems import OFFICIAL_PAGE, EmblemError

    answer_dialog(monkeypatch, True)
    said: list[str] = []
    answers = [True, False, False]

    def askyesno(title: str, text: str, **kw: Any) -> bool:
        said.append(text)
        return answers.pop(0)

    monkeypatch.setattr(messagebox, "askyesno", askyesno)
    opened: list[str] = []
    monkeypatch.setattr(gui.webbrowser, "open_new_tab", opened.append)
    stub = StubDownload(EmblemError("unreachable", "could not read it", "timed out"))
    window = make_window(root, maps_dir, tmp_path, fetch_emblems=stub)
    window.offer_emblems()
    finish_download(window)
    assert "Blizzard's site could not be reached: timed out" in said[0]
    assert "Open Blizzard's site in your browser?" in said[0]
    assert opened == [OFFICIAL_PAGE]
    assert str(window.offer_link.cget("text")) == OFFER and not window.offer_done
    assert every_card(window)["race"] == ["drawn"] * 4 and window.emblems_hint is not None
    assert not (tmp_path / "last.json").exists()
    stub.error = EmblemError("site_changed", "no zerg emblem", "zerg")
    window.offer_emblems()  # tried again
    finish_download(window)
    assert "Blizzard's site has changed" in said[1] and opened == [OFFICIAL_PAGE]
    stub.error = RuntimeError("boom")  # anything else is said too, not lost in the thread
    window.offer_emblems()
    finish_download(window)
    assert "Something went wrong: RuntimeError: boom" in said[2]
    assert len(stub.calls) == 3


def test_the_confirmation_says_whose_pictures_they_are(root: Any, tmp_path: Path) -> None:
    """The notice (Blizzard's art and trademarks, their site, this computer's folder) and
    Download / Cancel, in each language; Cancel answers no, Download yes, and both close it."""
    from copilot.official_emblems import OFFICIAL_PAGE
    from copilot.ui_text import ui_words

    folder = tmp_path / "images"
    dialog = gui.DownloadDialog(root, ui_words("en"), folder)
    notice = str(dialog.notice.cget("text"))
    assert "Blizzard Entertainment's art and trademarks" in notice
    assert OFFICIAL_PAGE in notice and str(folder) in notice and "your own use" in notice
    assert label_texts(dialog.top)[0] == "Official race emblems"
    assert [str(b.cget("text")) for b in (dialog.download_button, dialog.cancel_button)] == [
        "Download",
        "Cancel",
    ]
    dialog.cancel_button.invoke()
    assert dialog.answer is False and not dialog.top.winfo_exists()
    dialog = gui.DownloadDialog(root, ui_words("zh"), folder)
    assert "暴雪娱乐" in str(dialog.notice.cget("text"))
    assert str(dialog.download_button.cget("text")) == "下载"
    dialog.download_button.invoke()
    assert dialog.answer is True and not dialog.top.winfo_exists()


def test_a_map_picture_replaces_the_minimap(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    (tmp_path / "images" / "maps").mkdir(parents=True)
    (tmp_path / "images" / "maps" / "Simple64.png").write_bytes(a_picture(300, 200).png())
    window = make_window(root, maps_dir, tmp_path)
    assert window.map_title.cget("text") == "Simple64" and len(images(window)) == 1
    assert "picture: images/maps/Simple64.png" in str(window.map_note.cget("text"))
    image = window.preview.itemcget(images(window)[0], "image")
    assert root.tk.call("image", "width", image) == window.preview_size  # fitted, 3:2 kept
    assert root.tk.call("image", "height", image) == round(window.preview_size * 2 / 3)


def test_the_game_icon_is_the_windows_icon_and_logo(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    window = make_window(root, maps_dir, tmp_path, game_icon=lambda: a_picture(256, 256))
    assert window.logo is not None and len(window.icons) == 3
    assert [i.width() for i in window.icons] == [256, 64, 32]
    plain = make_window(root, maps_dir, tmp_path)  # no game icon: the drawn one
    assert plain.logo is None and len(plain.icons) == 1


def test_icon_png_comes_before_the_game_icon(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    from copilot.images import Picture

    def green() -> Picture:
        return Picture(256, 256, bytes([20, 200, 20, 255]) * 65536)

    def middle(image: Any) -> tuple[int, ...]:
        return tuple(image.get(image.width() // 2, image.height() // 2))

    png = tmp_path / "images" / "icon.png"
    png.parent.mkdir()
    png.write_bytes(a_picture(300, 150).png())  # red, 2:1
    window = make_window(root, maps_dir, tmp_path, game_icon=green)
    assert [(i.width(), i.height()) for i in window.icons] == [(256, 256), (64, 64), (32, 32)]
    big = window.icons[0]
    assert middle(big) == (200, 30, 30) and big.transparency_get(0, 0)  # padded, 2:1 kept
    assert not big.transparency_get(0, 128) and big.transparency_get(128, 255)
    logo = int(gui.Header.LOGO_POINTS * window.unit)
    assert (window.logo.width(), window.logo.height()) == (logo, round(logo / 2))
    for broken in (b"not a png", None):  # unreadable, then gone: StarCraft II's icon
        if broken is None:
            png.unlink()
        else:
            png.write_bytes(broken)
        fallback = make_window(root, maps_dir, tmp_path, game_icon=green)
        assert middle(fallback.icons[0]) == (20, 200, 20)
        assert middle(fallback.logo) == (20, 200, 20)


# ---------------------------------------------------------------- the Assists tab


def segment(window: LauncherWindow, assist_id: str, value: str) -> Any:
    """The button of `value` in an assist's row (what Steven clicks)."""
    var = str(window.assist_vars[assist_id])
    return next(
        b
        for b in window.inputs
        if b.winfo_class() == "TRadiobutton"
        and str(b.cget("variable")) == var
        and b.cget("value") == value
    )


def shown(widgets: list[Any]) -> bool:
    return all(w.winfo_manager() == "grid" for w in widgets)


def test_the_assists_tab_lists_the_catalog(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    window = make_window(root, maps_dir, tmp_path)
    assert set(window.assist_vars) == {a.id for a in window.catalog.assists}
    assert window.notebook.tab(gui.ASSISTS_TAB, "text") == "Assists"  # nothing changed
    for assist in window.catalog.assists:  # each starts on the config's value, one button each
        assert window.assist_vars[assist.id].get() == assist.default("terran")
        if assist.kind in ("number", "choice"):  # a dropdown (test_the_group_numbers_..., scout)
            continue
        assert [segment(window, assist.id, v).cget("text") for v in assist.values] == list(
            assist.values
        )
    # Terran: Terran's own section; random: every race's
    assert shown(window.race_sections["terran"])
    assert not shown(window.race_sections["protoss"]) and not shown(window.race_sections["zerg"])
    window.race.set("zerg")
    assert shown(window.race_sections["zerg"]) and not shown(window.race_sections["terran"])
    assert window.assist_labels["auto_supply"].cget("text") == window.catalog.by_id()[
        "auto_supply"
    ].name("zerg")
    window.race.set("random")
    assert all(shown(widgets) for widgets in window.race_sections.values())


def test_the_coach_rules_are_in_the_coach_section(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """The plan, the scout, "钱够了" and the two hints (deviation 190): on/off rows under the
    coach, with their Chinese names and chat words; production_more only where the race has
    it (not Zerg; random: shown). None of them in a race's own section on the right."""
    from copilot.control.switches import COACH_SWITCHES

    window = make_window(root, maps_dir, tmp_path)
    for rule in COACH_SWITCHES:
        assert window.assist_labels[rule].cget("text") == window.catalog.by_id()[rule].name(
            "terran"
        )
        assert [segment(window, rule, v).cget("text") for v in ("off", "on")] == ["off", "on"]
    assert window.assist_labels["plan"].cget("text") == "Battle plan"  # English (CFG)
    own = [w for widgets in window.race_sections.values() for w in widgets]
    assert not {str(window.assist_labels[r]) for r in COACH_SWITCHES} & {str(w) for w in own}
    (races, more), *_ = [
        (r, w) for r, w in window.race_rows if window.assist_labels["production_more"] in w
    ]
    assert races == ("terran", "protoss") and shown(more)
    assert any(w.cget("text") == "!more" for w in more if w.winfo_class() == "TLabel")
    window.race.set("zerg")
    assert not any(w.winfo_manager() == "grid" for w in more) and shown(
        [window.assist_labels["plan"]]
    )
    window.race.set("random")
    assert shown(more)
    window.race.set("terran")
    segment(window, "plan", "off").invoke()
    segment(window, "production_more", "off").invoke()
    assert window.argv()[-4:] == ["--assist", "plan=off", "--assist", "production_more=off"]
    window.race.set("zerg")  # Zerg's game: production_more is not its
    assert window.argv()[-2:] == ["--assist", "plan=off"]


def test_a_changed_assist_reaches_the_games_argv(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    started: list[list[str]] = []

    def start_game(argv: list[str], log_path: Path) -> FakeRun:
        started.append(list(argv))
        return FakeRun(log_path, codes=[None], lines=[])

    window = make_window(root, maps_dir, tmp_path, start_game=start_game)
    segment(window, "auto_gas", "off").invoke()
    segment(window, "auto_join", "off").invoke()
    segment(window, "auto_inject", "remind").invoke()  # Zerg's: not in a Terran game
    assert window.assist_labels["auto_gas"].cget("style") == "Changed.TLabel"
    assert window.assist_labels["idle_worker"].cget("style") == "Panel.TLabel"
    assert window.notebook.tab(gui.ASSISTS_TAB, "text") == "Assists (2 changed)"
    tail = ["--assist", "auto_join=off", "--assist", "auto_gas=off"]
    assert window.argv()[-4:] == tail and "auto_inject" not in window.command.get()
    assert window.command.get().endswith("--assist auto_join=off --assist auto_gas=off")
    window.start()
    assert started == [window.argv()] and started[0][-4:] == tail
    assert "assists: auto_join off, auto_gas off" in window.headline.get()
    assert segment(window, "auto_gas", "auto").instate(["disabled"])  # not while a game runs
    assert window.reset_button.instate(["disabled"])
    # remembered as they are: every race's, the Zerg one too
    saved = load_last(tmp_path / "last.json")["assists"]
    assert saved == {"auto_join": "off", "auto_gas": "off", "auto_inject": "remind"}
    window.race.set("random")  # random: every race's own goes to the game
    assert window.argv()[-2:] == ["--assist", "auto_inject=remind"]


def test_the_assists_are_remembered_and_reset(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    from copilot.launcher import save_last

    last = Choices(
        "zerg",
        "terran",
        "Hard",
        "Air",
        "Flat32",
        NO_BUILD,
        (("auto_creep", "off"),),
        language="en",
        display="sc2",
        screen="primary",
    )
    save_last(last, tmp_path / "last.json")
    window = make_window(root, maps_dir, tmp_path)
    assert window.choices() == last
    assert window.assist_vars["auto_creep"].get() == "off"
    assert window.argv()[-2:] == ["--assist", "auto_creep=off"]
    window.assist_vars["coach"].set("off")
    window.reset_assists()
    assert all(
        var.get() == window.catalog.by_id()[i].default("zerg")
        for i, var in window.assist_vars.items()
    )
    assert "--assist" not in window.argv() and window.choices().assists == ()
    assert window.notebook.tab(gui.ASSISTS_TAB, "text") == "Assists"
    # a remembered assist that is gone (renamed) or a value it does not take: dropped
    (tmp_path / "last.json").write_text(
        json.dumps({"race": "terran", "assists": {"auto_gaz": "off", "auto_join": "remind"}}),
        encoding="utf-8",
    )
    assert make_window(root, maps_dir, tmp_path).choices().assists == ()


def test_the_assists_start_on_the_configs_values(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    cfg = config({"macro": {"auto_gas": {"mode": "remind"}}, "auto_group": {"enabled": False}})
    window = make_window(root, maps_dir, tmp_path, cfg=cfg)
    assert window.assist_vars["auto_gas"].get() == "remind"
    assert window.assist_vars["auto_group"].get() == "off"
    assert "--assist" not in window.argv()  # the config's own values: nothing to pass
    segment(window, "auto_gas", "auto").invoke()
    assert window.argv()[-2:] == ["--assist", "auto_gas=auto"]


def test_the_group_numbers_in_the_window(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """auto_group's numbers (Steven, 2026-11-29): a dropdown each, on the config's group,
    offering the groups the other two do not have (never 9, the copilot's); a change is an
    --assist on the command line, remembered, and reset."""
    started: list[list[str]] = []

    def start_game(argv: list[str], log_path: Path) -> FakeRun:
        started.append(list(argv))
        return FakeRun(log_path, codes=[None], lines=[])

    window = make_window(root, maps_dir, tmp_path, start_game=start_game)
    boxes = window.group_boxes
    assert list(boxes) == ["army_group", "exclude_group", "buildings_group"]
    assert [boxes[i].get() for i in boxes] == ["2", "1", "4"]
    offered = {i: list(box.cget("values")) for i, box in boxes.items()}
    assert offered["army_group"] == ["0", "2", "3", "5", "6", "7", "8"]
    assert offered["exclude_group"] == ["0", "1", "3", "5", "6", "7", "8", "none"]
    assert offered["buildings_group"] == ["0", "3", "4", "5", "6", "7", "8"]
    assert window.assist_labels["army_group"].cget("text") == "New army's group"
    window.assist_vars["army_group"].set("3")  # what picking 3 in its dropdown does
    window.assist_vars["exclude_group"].set("none")
    assert boxes["army_group"].get() == "3"
    assert window.argv()[-4:] == ["--assist", "army_group=3", "--assist", "exclude_group=none"]
    assert window.assist_labels["army_group"].cget("style") == "Changed.TLabel"
    assert window.notebook.tab(gui.ASSISTS_TAB, "text") == "Assists (2 changed)"
    assert "1" in boxes["buildings_group"].cget("values")  # none frees 1
    assert "3" not in boxes["buildings_group"].cget("values")
    window.start()
    assert started[0][-4:] == ["--assist", "army_group=3", "--assist", "exclude_group=none"]
    assert boxes["army_group"].instate(["disabled"])  # not while a game runs
    saved = load_last(tmp_path / "last.json")["assists"]
    assert saved == {"army_group": "3", "exclude_group": "none"}
    again = make_window(root, maps_dir, tmp_path)  # the last game's groups
    assert again.group_boxes["army_group"].get() == "3"
    again.reset_assists()
    assert [again.group_boxes[i].get() for i in boxes] == ["2", "1", "4"]
    assert "--assist" not in again.argv()


def test_the_scout_choices_in_the_window(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """One-key scouting (Steven, 2026-12-07: "make this configurable in option page"): what a
    scout does after its route and the scout key, a dropdown each in the window's words; a
    choice is an --assist on the command line, remembered, restored, reset, and in Chinese."""
    started: list[list[str]] = []

    def start_game(argv: list[str], log_path: Path) -> FakeRun:
        started.append(list(argv))
        return FakeRun(log_path, codes=[None], lines=[])

    window = make_window(root, maps_dir, tmp_path, start_game=start_game)
    boxes = window.choice_boxes
    # how much the Computer gets (2026-12-14) is a dropdown too, in the coach's block
    assert list(boxes) == ["reinforce_percent", "scout_after", "scout_key"]
    assert [boxes[i].get() for i in boxes] == ["70%", "Go home", "Ctrl+E"]
    assert list(boxes["reinforce_percent"].cget("values")) == ["50%", "70%", "100%", "120%", "150%"]
    assert (
        window.assist_labels["reinforce_percent"].cget("text") == "Reinforcements, % of your army"
    )
    after = ["Go home", "Watch their natural", "Keep circling"]
    assert list(boxes["scout_after"].cget("values")) == after
    keys = ["Ctrl+E", "F13", "F14", "F15", "F16", "No scout key"]
    assert list(boxes["scout_key"].cget("values")) == keys
    assert window.assist_labels["scout_after"].cget("text") == "After scouting"
    assert window.assist_labels["scout_key"].cget("text") == "Scout key"
    boxes["scout_after"].set("Watch their natural")  # what picking it in the dropdown does
    boxes["scout_after"].event_generate("<<ComboboxSelected>>")
    assert window.assist_vars["scout_after"].get() == "watch"
    window.assist_vars["scout_key"].set("off")  # set from outside: the dropdown shows it
    assert boxes["scout_key"].get() == "No scout key"
    pair = ["--assist", "scout_after=watch", "--assist", "scout_key=off"]
    assert window.argv()[-4:] == pair
    assert window.assist_labels["scout_after"].cget("style") == "Changed.TLabel"
    window.start()
    assert started[0][-4:] == pair
    assert boxes["scout_key"].instate(["disabled"])  # not while a game runs
    saved = load_last(tmp_path / "last.json")["assists"]
    assert saved == {"scout_after": "watch", "scout_key": "off"}
    again = make_window(root, maps_dir, tmp_path)  # the last game's choices
    assert again.choice_boxes["scout_after"].get() == "Watch their natural"
    assert again.choice_boxes["scout_key"].get() == "No scout key"
    again.language_var.set("zh")
    chinese = again.switch_language()
    BUILT.append(chinese)
    assert chinese.choice_boxes["scout_after"].get() == "在对面二矿外放哨"
    assert chinese.choice_boxes["scout_key"].get() == "不用探路键"
    assert chinese.assist_labels["scout_after"].cget("text") == "探路之后"
    chinese.reset_assists()
    assert [chinese.choice_boxes[i].get() for i in boxes] == ["70%", "回家", "Ctrl+E"]
    assert "--assist" not in chinese.argv()


@pytest.mark.parametrize("remembered", ["f9", "ctrl+f9"])
def test_a_remembered_f9_scout_key_starts_on_ctrl_e(
    root: Any, maps_dir: Path, tmp_path: Path, remembered: str
) -> None:
    """F9 is no choice any more (deviation 214: alone it opens SC2's achievements panel), nor
    Ctrl+F9 (SC2 opens it for that too; deviation 217): a start-last.json that kept either
    opens on the default, Ctrl+E, and the game gets no --assist for it; the other keys kept
    there still come back."""
    last = tmp_path / "last.json"
    last.write_text(json.dumps({"assists": {"scout_key": remembered}}), encoding="utf-8")
    window = make_window(root, maps_dir, tmp_path)
    assert window.choice_boxes["scout_key"].get() == "Ctrl+E"
    assert window.assist_vars["scout_key"].get() == "ctrl+e"
    assert "f9" not in " ".join(window.argv())
    assert "--assist" not in window.argv()
    last.write_text(json.dumps({"assists": {"scout_key": "f13"}}), encoding="utf-8")
    kept = make_window(root, maps_dir, tmp_path)
    assert kept.choice_boxes["scout_key"].get() == "F13"
    assert kept.argv()[-2:] == ["--assist", "scout_key=f13"]


# ---------------------------------------------------------------- team games (2026-11-25)


def test_the_window_offers_a_2v2_on_a_team_map(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mode buttons (3v3 and 4v4 greyed out: no map), the ally and the second opponent's
    rows only in a team game, the mode's maps, the command and what is remembered."""
    from copilot import launcher

    touch(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    started: list[list[str]] = []

    def start_game(argv: Sequence[str], log_path: Path) -> FakeRun:
        started.append(list(argv))  # what Start would launch: never a real game
        return FakeRun(log_path, [None], [[]])

    window = make_window(root, maps_dir, tmp_path, start_game=start_game)
    one_v_one = window.argv()
    assert window.mode.get() == "1v1" and "--mode" not in one_v_one
    assert "Flat64_2v2" not in [e.value for e in window.map_entries]  # a team map: not a 1v1
    assert window.mode_buttons["3v3"].instate(["disabled"])
    assert not window.mode_buttons["2v2"].instate(["disabled"])
    assert "3v3, 4v4: no team map yet" in str(window.mode_note.cget("text"))
    assert not window.ally_rows[0].label.winfo_manager()  # hidden in a 1v1
    window.mode.set("2v2")
    window.refresh_mode()
    assert [e.value for e in window.map_entries] == ["Flat64_2v2"]
    assert window.ally_rows[0].label.winfo_manager() == "grid"
    assert not window.ally_rows[1].label.winfo_manager()  # one ally in a 2v2
    assert window.titles["vs"].cget("text") == "OPPONENT 1"
    window.ally_rows[0].race.set("protoss")
    window.opponent_rows[0].ai_build.set("Air")
    window.refresh_command()
    argv = window.argv()
    assert argv[:5] == ["play", "--mode", "2v2", "--race", "terran"]
    assert argv[argv.index("--ally") + 1] == "protoss:Medium:Macro"
    assert argv[argv.index("--vs") + 1] == "zerg:Medium:RandomBuild,random:Medium:Air"
    assert "start locations are random" in str(window.map_note.cget("text"))
    assert window.command.get() == command_line(argv)
    window.start()  # remembered at Start; the fake launcher gets the 2v2 command
    assert started == [argv]
    saved = load_last(tmp_path / "last.json")
    assert saved["mode"] == "2v2" and saved["allies"][0]["race"] == "protoss"
    window.mode.set("1v1")  # back: the 1v1's map again, the team rows hidden
    window.refresh_mode()
    assert window.map_entries[window.map.current()].value == "Simple64"
    assert window.argv() == one_v_one


def test_the_window_offers_a_1v3_alone(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deviation 302: in a 1v3 you play alone: no ally rows, the second and third opponents'
    rows; 1v2 greyed out (no map of its own)."""
    from copilot import launcher

    touch(maps_dir / "Teams" / "Flat64_1v3.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    window = make_window(root, maps_dir, tmp_path)
    assert window.mode_buttons["1v2"].instate(["disabled"])
    assert not window.mode_buttons["1v3"].instate(["disabled"])
    window.mode.set("1v3")
    window.refresh_mode()
    assert [e.value for e in window.map_entries] == ["Flat64_1v3"]
    assert not any(row.label.winfo_manager() for row in window.ally_rows)
    assert [bool(row.label.winfo_manager()) for row in window.opponent_rows] == [True, True, False]
    window.refresh_command()
    argv = window.argv()
    assert argv[:3] == ["play", "--mode", "1v3"] and "--ally" not in argv
    assert argv[argv.index("--vs") + 1].count(",") == 2  # three opponents
    assert window.command.get() == command_line(argv)
    # the computers build up first (game.team_ai_builds, "默认 Macro"); back in a 1v1 the
    # computer's style is the one it had
    assert argv[argv.index("--vs") + 1].split(",")[0].endswith(":Macro")
    assert window.computer_styles() == ("Macro",) * 4
    window.opponent_rows[0].ai_build.set("Rush")
    window.mode.set("1v1")
    window.refresh_mode()
    assert window.computer_styles()[0] == "RandomBuild"
    window.mode.set("1v3")
    window.refresh_mode()
    assert window.computer_styles()[:2] == ("Macro", "Rush")  # as left in the 1v3


def test_a_remembered_2v2_opens_as_it_was(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from copilot import launcher
    from copilot.launcher import Slot, save_last

    touch(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    allies = (Slot("zerg", "Hard", "Power"),) * 3
    last = Choices(
        "protoss",
        "terran",
        "Easy",
        "Macro",
        "Flat64_2v2",
        mode="2v2",
        allies=allies,
        language="en",
        display="borderless",
        screen="sc2",
    )
    save_last(last, tmp_path / "last.json")
    window = make_window(root, maps_dir, tmp_path)
    assert window.choices() == last
    assert window.map_entries[window.map.current()].value == "Flat64_2v2"


# ---------------------------------------------------------------- how SC2 opens (2026-12-04)


def test_the_display_choice_beside_start(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """Steven: "能不能记住我以前的模式，或者是在启动菜单里让用户重新选一下". SC2's own setting
    first, saying what that is now (never the real Variables.txt here); a choice goes on the
    play command, survives the language switch, is saved when the game starts and comes back;
    no change while a game runs."""  # noqa: RUF002 (his words)
    window = make_window(root, maps_dir, tmp_path, sc2_display=lambda: "borderless")
    values = [e.value for e in window.display_entries]
    assert values == ["sc2", "windowed", "fullscreen", "borderless"]
    assert window.display_box.get() == "SC2's setting: Borderless window"
    assert "DISPLAY" in label_texts(root)
    argv = window.argv()
    assert argv[argv.index("--display") + 1] == "sc2"
    pick(window.display_box, window.display_entries, "fullscreen")
    window.refresh_command()  # what choosing it runs
    assert "--display fullscreen" in window.command.get()
    window.language_var.set("zh")
    chinese = window.switch_language()
    BUILT.append(chinese)
    assert chinese.choices().display == "fullscreen" and chinese.display_box.get() == "全屏"
    assert chinese.display_entries[0].text == "跟随星际2设置：无边框窗口" and "画面" in label_texts(
        root
    )
    chinese.start()
    assert load_last(tmp_path / "last.json")["display"] == "fullscreen"
    assert chinese.display_box.instate(["disabled"])
    again = make_window(root, maps_dir, tmp_path)  # SC2's own setting not found this time
    assert again.choices().display == "fullscreen"
    assert again.display_entries[0].text == "跟随星际2设置：没找到，用窗口"
    english = gui.display_items(None, None)
    assert english[0].text == "SC2's setting: none, windowed"


# ---------------------------------------------------------------- which screen (2026-12-06)


def test_the_screen_entries() -> None:
    """Where SC2 keeps its window (saying which screen that is), then each monitor: the main
    one with its size, the others with their side; no monitors (not Windows): only the first;
    two alike told apart by Windows' names."""
    from copilot.ui_text import ui_words

    zh, en = ui_words("zh"), ui_words("en")
    entries = gui.screen_items(zh, MONITORS, LEFT)
    assert [e.value for e in entries] == ["sc2", "primary", "DISPLAY2@-2560,0,2560x1440"]
    assert [e.text for e in entries] == [
        "跟随星际2设置：副屏（左）",
        "主屏 2880×1800",
        "副屏 2560×1440（左）",
    ]
    assert [e.text for e in gui.screen_items(en, MONITORS, LAPTOP)] == [
        "SC2's setting: main",
        "Main 2880×1800",
        "Second 2560×1440 (left)",
    ]
    assert gui.screen_items(en, MONITORS, None)[0].text == "SC2's setting"
    assert gui.screen_items(zh, [], None) == [Item("sc2", "跟随星际2设置")]
    right = Monitor("DISPLAY3", Rect(2880, 0, 2560, 1440), Rect(2880, 0, 2560, 1400), False)
    above = Monitor("DISPLAY4", Rect(0, -1440, 2560, 1440), Rect(0, -1440, 2560, 1400), False)
    twin = Monitor("DISPLAY5", Rect(-5120, 0, 2560, 1440), Rect(-5120, 0, 2560, 1400), False)
    texts = [e.text for e in gui.screen_items(en, [*MONITORS, right, above, twin], above)]
    assert texts == [
        "SC2's setting: second (above)",
        "Main 2880×1800",
        "Second 2560×1440 (left)",
        "Second 2560×1440 (right)",
        "Second 2560×1440 (above)",
        "Second 2560×1440 (left) DISPLAY5",  # beside DISPLAY2, as wide, also on the left
    ]


def test_the_screen_choice_beside_display(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """Steven: "要支持选择哪个屏幕吗？" — SCREEN beside DISPLAY: where SC2 keeps its window first
    (saying which screen; never the real Variables.txt or monitors here), then his two; a choice
    goes on the play command, survives the language switch, is saved when the game starts and
    comes back; no change while a game runs."""  # noqa: RUF002 (his words)
    window = make_window(root, maps_dir, tmp_path, sc2_screen=lambda found: found[1])
    assert [e.value for e in window.screen_entries] == ["sc2", "primary", LEFT.value]
    assert window.screen_box.get() == "SC2's setting: second (left)"
    assert "SCREEN" in label_texts(root)
    argv = window.argv()
    assert argv[argv.index("--screen") + 1] == "sc2"
    pick(window.screen_box, window.screen_entries, LEFT.value)
    window.refresh_command()  # what choosing it runs
    assert f"--screen {LEFT.value}" in window.command.get()
    window.language_var.set("zh")
    chinese = window.switch_language()
    BUILT.append(chinese)
    assert chinese.choices().screen == LEFT.value
    assert chinese.screen_box.get() == "副屏 2560×1440（左）" and "屏幕" in label_texts(root)
    chinese.start()
    assert load_last(tmp_path / "last.json")["screen"] == LEFT.value
    assert chinese.screen_box.instate(["disabled"])
    again = make_window(root, maps_dir, tmp_path)  # SC2's window not found this time
    assert again.choices().screen == LEFT.value
    assert again.screen_entries[0].text == "跟随星际2设置"


def test_a_remembered_screen_as_it_is_now(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """Windows numbered the remembered monitor again: found by its place, its entry chosen (the
    value as it is now); unplugged: where SC2 keeps its window; no monitor list (not Windows):
    only that."""
    from copilot.launcher import save_last

    save_last(
        Choices("terran", "zerg", "Medium", "RandomBuild", "Simple64", screen=LEFT.value),
        tmp_path / "last.json",
    )
    renumbered = Monitor("DISPLAY3", LEFT.bounds, LEFT.work, primary=False)
    window = make_window(root, maps_dir, tmp_path, monitors=lambda: [LAPTOP, renumbered])
    assert window.choices().screen == "DISPLAY3@-2560,0,2560x1440"
    unplugged = make_window(root, maps_dir, tmp_path, monitors=lambda: [LAPTOP])
    assert unplugged.choices().screen == "sc2"
    assert unplugged.screen_box.get() == "SC2's setting"
    alone = make_window(root, maps_dir, tmp_path, monitors=lambda: [])
    assert [e.value for e in alone.screen_entries] == ["sc2"] and alone.choices().screen == "sc2"


def test_no_test_can_start_a_game(tmp_path: Path) -> None:
    """The guard (no_game_from_a_test): GameRun's real Popen refuses a copilot command that
    would launch StarCraft II, before any process starts; `copilot builds` is allowed."""
    with pytest.raises(pytest.fail.Exception, match="must not start a game"):
        GameRun(["play", "--race", "terran"], tmp_path / "x.log", python=Path(sys.executable))
    with pytest.raises(pytest.fail.Exception, match="must not start a game"):
        GameRun(["scenario", "gas"], tmp_path / "y.log", python=Path(sys.executable))


# ---------------------------------------------------------------- two languages (2026-11-27)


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


def test_the_window_in_chinese(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """The config's language (zh, the default): the window's words, the build list's names and
    descriptions, the assists' names, the race cards; the game is played in Chinese."""
    window = make_window(root, maps_dir, tmp_path, cfg=config())
    root.update_idletasks()
    texts = label_texts(root)
    assert {"开始游戏", "教练的开局", "你的种族", "地图", "模式", "复制", "语言"} <= set(texts)
    assert window.notebook.tab(0, "text") == "对局"
    assert window.cards["race"][0].name == "人族"
    build = window.builds[window.build.current()]
    assert build.value == DEFAULT_BUILD and "hellbanshee" in build.text
    assert "人族打虫族" in build.text  # the matchup's build by its Chinese name
    assert "死神开矿" in str(window.build_note.cget("text"))  # and its Chinese description
    assert window.assist_labels["plan"].cget("text") == "作战计划"
    assert window.argv()[-2:] == ["--lang", "zh"]
    assert window.difficulties[0].text.startswith("VeryEasy")  # values stay as typed


def test_the_language_switch_builds_the_window_again(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """English -> 中文: remembered at once (the last game's choices untouched), the window built
    again with what was chosen in it; back to English the same way."""
    from copilot.launcher import save_last

    played = Choices("protoss", "terran", "Hard", "Air", "Flat32", NO_BUILD, language="en")
    save_last(played, tmp_path / "last.json")
    window = make_window(root, maps_dir, tmp_path, cfg=config())
    assert window.language == "en" and "START GAME" in label_texts(root)
    window.race.set("zerg")  # chosen, not played
    window.language_var.set("zh")
    chinese = window.switch_language()
    BUILT.append(chinese)
    assert window.replaced_by is chinese and chinese.language == "zh"
    assert "开始游戏" in label_texts(root) and "START GAME" not in label_texts(root)
    assert chinese.choices().race == "zerg" and chinese.choices().vs == "terran"
    saved = load_last(tmp_path / "last.json")
    assert saved["language"] == "zh" and saved["race"] == "protoss"  # the last game stays
    assert chinese.argv()[chinese.argv().index("--lang") + 1] == "zh"
    chinese.language_var.set("zh")  # the same language: nothing happens
    assert chinese.switch_language() is chinese
    chinese.language_var.set("en")
    english = chinese.switch_language()
    BUILT.append(english)
    assert english.language == "en" and english.choices().race == "zerg"


def test_no_switch_while_a_game_runs(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    window = make_window(root, maps_dir, tmp_path)
    window.start()
    assert all(b.instate(["disabled"]) for b in window.language_buttons.values())
    window.language_var.set("zh")
    assert window.switch_language() is window and window.language_var.get() == "en"


def test_gui_lang_opens_in_that_language(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    def run_gui(cfg: Any, config: Path | None = None, language: str | None = None) -> int:
        seen.append(language)
        return 0

    monkeypatch.setattr(gui, "run_gui", run_gui)
    assert cli.main(["gui", "--lang", "en"]) == 0 and cli.main(["gui"]) == 0
    assert seen == ["en", None]


def test_a_result_in_each_language(tmp_path: Path) -> None:
    (tmp_path / "summary.json").write_text(
        json.dumps({"race": "zerg", "game_seconds": 75, "result": "Victory"}), encoding="utf-8"
    )
    assert outcome_of(0, tmp_path).headline == "Victory as zerg, game time 1:15"
    assert outcome_of(0, tmp_path, "zh").headline == "胜利，你用的是zerg，游戏时间 1:15"
    assert outcome_of(4, None, "zh").headline.startswith("这台机器上有别的游戏在打")


# ---------------------------------------------------------------- fitting the screen (2026-11-30)

# Tk's pixels per point (a scaled display) and the free area (the screen less a taskbar 40
# pixels tall at 100%, as Windows 10 has it): 1366x768 and 1920x1080 at 100%, 125% and 150%
SCREENS = {
    "1366x768 100%": (4 / 3, (1366, 728)),
    "1366x768 125%": (5 / 3, (1366, 718)),
    "1366x768 150%": (2.0, (1366, 708)),
    "1920x1080 100%": (4 / 3, (1920, 1040)),
    "1920x1080 125%": (5 / 3, (1920, 1030)),
    "1920x1080 150%": (2.0, (1920, 1020)),
}


@pytest.fixture
def scaling(tk_app: Any) -> Iterator[Any]:
    """Sets Tk's pixels per point for the test (fonts and sizes in points follow it); set
    back after it."""
    before = float(tk_app.tk.call("tk", "scaling"))
    yield lambda value: tk_app.tk.call("tk", "scaling", value)
    tk_app.tk.call("tk", "scaling", before)


def on_screen(root: Any) -> None:
    """Lay the window out as when it is shown (a withdrawn one's widgets are not placed):
    shown far off the screen and without a frame, so no window or taskbar button appears;
    the `root` fixture destroys it."""
    root.overrideredirect(True)
    root.geometry("+-12000+-12000")
    root.deiconify()
    root.update()


def bottom(widget: Any, root: Any) -> int:
    """How far down the window `widget`'s bottom edge is, in pixels."""
    return int(widget.winfo_rooty()) - int(root.winfo_rooty()) + int(widget.winfo_height())


def test_placement_keeps_the_window_inside_the_free_area() -> None:
    # too tall (200% on a 2880x1800 screen, what it asked for before): the area's height less
    # the title bar, at the top; centred across
    assert gui.placement((1700, 2713), (0, 0, 2880, 1720), (32, 80)) == (2848, 1640, 574, 0)
    # room to spare: a third of the spare height above it, the area's own corner counted
    most_w, most_h, x, y = gui.placement((900, 600), (100, 50, 1920, 1040), (16, 40))
    assert (most_w, most_h) == (1904, 1000)
    assert (x, y) == (100 + (1904 - 900) // 2, 50 + (1000 - 600) // 3)


@pytest.mark.parametrize("screen", list(SCREENS))
def test_the_window_fits_the_screen_and_start_stays_in_view(
    root: Any, maps_dir: Path, tmp_path: Path, scaling: Any, screen: str
) -> None:
    """Never taller (or wider) than the free area with its title bar on; Same as, Start and
    the buttons below the log always in view; what does not fit scrolls in its tab (at 200%
    on an 1800-pixel screen the window asked for 2713 pixels and Start was cut off)."""
    scale, (width, height) = SCREENS[screen]
    scaling(scale)
    window = make_window(root, maps_dir, tmp_path, screen=lambda _root: (0, 0, width, height))
    most_w, most_h = (int(n) for n in root.wm_maxsize())
    assert most_w <= width and most_h + window.frame_room()[1] <= height
    on_screen(root)
    assert root.winfo_width() <= most_w and root.winfo_height() <= most_h
    for widget in (window.command_entry, window.start_button, window.summary_button):
        assert widget.winfo_viewable()
        assert 0 < bottom(widget, root) <= root.winfo_height(), widget
    game = window.pages[0]
    assert game.bar.winfo_ismapped() == (not game.fits())  # a scrollbar when it scrolls
    assert int(window.log.cget("height")) >= gui.LOG_MIN_LINES
    if screen == "1920x1080 100%":  # room enough: the Game tab whole, the log not cut
        assert game.fits() and window.log_cut == 0


def test_a_short_screen_takes_the_logs_lines_before_the_tabs(
    root: Any, maps_dir: Path, tmp_path: Path, scaling: Any
) -> None:
    """1920x1080 at 125%: about a line too tall, so the log gives one up and the Game tab
    stays whole."""
    scaling(5 / 3)
    window = make_window(root, maps_dir, tmp_path, screen=lambda _root: (0, 0, 1920, 1030))
    on_screen(root)
    assert 0 < window.log_cut <= gui.LOG_LINES - gui.LOG_MIN_LINES
    assert int(window.log.cget("height")) == gui.LOG_LINES - window.log_cut
    assert window.pages[0].fits()


def test_the_assists_tab_scrolls_instead_of_making_the_window_taller(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The notebook asks for the Game tab's height; the longer Assists tab scrolls in it, by
    the mouse wheel over it, but not over a dropdown (it steps its value) or the other tab."""
    from types import SimpleNamespace

    window = make_window(root, maps_dir, tmp_path, screen=lambda _root: (0, 0, 4000, 4000))
    game, assists = window.pages
    root.update_idletasks()
    assert assists.inner.winfo_reqheight() > game.inner.winfo_reqheight()
    assert window.notebook.winfo_reqheight() < assists.inner.winfo_reqheight()
    on_screen(root)
    assert game.fits() and not game.bar.winfo_ismapped()
    window.notebook.select(gui.ASSISTS_TAB)
    root.update()
    assert not assists.fits() and assists.bar.winfo_ismapped()

    def wheel(page: Any, over: Any, delta: int) -> float:
        monkeypatch.setattr(page.frame, "winfo_containing", lambda _x, _y: over)
        page.wheel(SimpleNamespace(x_root=0, y_root=0, delta=delta))
        return float(page.canvas.yview()[0])

    assert wheel(assists, assists.inner, -120) > 0  # a notch down
    assert wheel(assists, assists.inner, 120) == 0  # and back up
    box = next(iter(window.group_boxes.values()))
    assert wheel(assists, box, -120) == 0  # a dropdown's own
    assert wheel(assists, window.start_button, -120) == 0  # not over this tab


def test_a_team_game_keeps_the_window_on_the_screen(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The team rows make the window taller: if its bottom would go past the free area, it
    moves up."""
    from copilot import launcher

    touch(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    area = (0, 0, 1920, 1040)
    window = make_window(root, maps_dir, tmp_path, screen=lambda _root: area)
    root.geometry("+300+900")  # moved low by hand
    window.mode.set("2v2")
    window.refresh_mode()
    root.update_idletasks()
    y = int(root.wm_geometry().rsplit("+", 1)[1])
    tall = min(int(root.winfo_reqheight()), int(root.wm_maxsize()[1]))
    assert y + tall + window.frame_room()[1] <= area[3]


# ---------------------------------------------------------------- a settled window (2026-12-08)

# Steven's last game's headline as the window said it (runs/20261208-204719)
LONG_HEADLINE = (
    "没有结果，你用的是zerg，游戏时间 4:44；出错：ValueError: Value out of range: 4294967296"
)


def handle_events(root: Any, seconds: float) -> list[tuple[int, int, int, int]]:
    """The window's events handled one at a time for `seconds` (a layout going round in
    circles would keep root.update() from ever returning), and the <Configure> events the
    window itself had meanwhile: (width, height, x, y)."""
    import _tkinter
    import time

    seen: list[tuple[int, int, int, int]] = []

    def configured(event: Any) -> None:
        if event.widget is root:
            seen.append((event.width, event.height, root.winfo_x(), root.winfo_y()))

    bound = root.bind("<Configure>", configured, add="+")
    end = time.monotonic() + seconds
    try:
        while time.monotonic() < end:
            if not root.tk.dooneevent(_tkinter.DONT_WAIT):
                time.sleep(0.002)
    finally:
        root.unbind("<Configure>", bound)
    return seen


def test_the_window_settles_whatever_its_size(
    root: Any, maps_dir: Path, tmp_path: Path, scaling: Any
) -> None:
    """Steven, 2026-12-08: "当我选了特定的一个组合时，这个窗口不停在抖动"; "抖到后面，整个程序
    就出错了，没有响应了". Chinese at 200%, race pictures, Zerg's pool12 picked after a game
    (the long result line), then Terran: the build gives way and the start row says so over
    several lines. The window at its own size went round between widths 27 pixels apart for
    ever, and root.update() never returned: the wrapped labels (that status line, the
    headline, the notes) asked for the width they wrapped at plus their margins, so the
    window's width depended on itself. Now what the window asks for is the same whatever
    size it has (it asked for 1640 pixels at its own size, 1836 at its own size again after
    being dragged wider), and at its own size, dragged narrower than its content or wider,
    it settles where it is."""  # noqa: RUF002 (his words, with their full-width commas)
    from copilot.launcher import save_last

    scaling(8 / 3)  # his laptop's 200%
    folder = tmp_path / "images"
    folder.mkdir()
    for race in ("terran", "protoss", "zerg"):
        (folder / f"{race}.png").write_bytes(a_picture(240, 240).png())
    touch(maps_dir / "Melee" / "Simple96.SC2Map")
    played = Choices("zerg", "zerg", "Harder", "Timing", "Simple96", language="zh")
    save_last(played, tmp_path / "last.json")
    window = make_window(
        root,
        maps_dir,
        tmp_path,
        cfg=config({"game": {"language": "zh"}}),
        screen=lambda _root: (0, 0, 2880, 1720),  # his laptop's free area
    )
    on_screen(root)
    window.headline.set(LONG_HEADLINE)
    pick(window.build, window.builds, "pool12")
    window.refresh_command()
    handle_events(root, 0.3)
    window.race.set("terran")
    assert "pool12" in window.status.get()  # the long line: the build gave way
    asked: list[tuple[str, int]] = []  # (size, the width the window asks for)
    for size in ("", "1620x1600", "2100x1400", ""):  # "": its own size
        root.geometry(f"{size}+-12000+-12000")
        handle_events(root, 0.4)  # laid out again
        assert handle_events(root, 0.3) == [], size  # then nothing: no size changes, no moves
        assert (root.winfo_x(), root.winfo_y()) == (-12000, -12000)
        if size:
            assert root.winfo_geometry().startswith(f"{size}+"), size
        asked.append((size or "own", int(root.winfo_reqwidth())))
    assert len({width for _, width in asked}) == 1, asked  # never following its own width
