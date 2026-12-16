"""`copilot gui` (copilot/gui.py), part one: the dropdowns' entries, the game process and its
output, what the window says when a game ends, the desktop shortcut, and the window's Game tab,
team games, how SC2 opens and on which screen, and its two languages. The race pictures and the
official emblems: tests/test_gui_pictures.py; the Assists tab and fitting the screen:
tests/test_gui_assists_layout.py. Windows are built withdrawn, each test's in its own Toplevel
on one Tk for the module (tests/fakes_gui.py); skipped where Tk cannot start. No SC2: games are
fakes; the one real child is `copilot builds`."""

from __future__ import annotations

import struct
import subprocess
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from fakes import config
from fakes_gui import (
    CFG,
    LAPTOP,
    LEFT,
    LIBRARY,
    MONITORS,
    FakeRun,
    a_picture,
    fresh_root,
    guard_game_run,
    label_texts,
    make_window,
    melee_maps,
    pick,
    shared_tk,
    switched,
    touch,
    write_summary,
)

from copilot import gui
from copilot import main as cli
from copilot.config import REPO_ROOT
from copilot.gui import GameRun, Item, LauncherWindow, outcome_of
from copilot.launcher import DEFAULT_BUILD, NO_BUILD, Choices, MapEntry, command_line, load_last
from copilot.runner import RUN_FOLDER_LINE
from copilot.screens import Monitor, Rect


@pytest.fixture(autouse=True)
def no_game_from_a_test(monkeypatch: pytest.MonkeyPatch) -> None:
    guard_game_run(monkeypatch)  # fakes_gui.py says why


@pytest.fixture(scope="module")
def tk_app() -> Iterator[Any]:
    yield from shared_tk()


@pytest.fixture
def root(tk_app: Any) -> Iterator[Any]:
    yield from fresh_root(tk_app)


@pytest.fixture
def maps_dir(tmp_path: Path) -> Path:
    return melee_maps(tmp_path)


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


def test_no_test_can_start_a_game(tmp_path: Path) -> None:
    """The guard (no_game_from_a_test): GameRun's real Popen refuses a copilot command that
    would launch StarCraft II, before any process starts; `copilot builds` is allowed."""
    with pytest.raises(pytest.fail.Exception, match="must not start a game"):
        GameRun(["play", "--race", "terran"], tmp_path / "x.log", python=Path(sys.executable))
    with pytest.raises(pytest.fail.Exception, match="must not start a game"):
        GameRun(["scenario", "gas"], tmp_path / "y.log", python=Path(sys.executable))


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
    # in each language (two languages, 2026-11-27)
    played = tmp_path / "r2"
    write_summary(played, race="zerg", game_seconds=75)
    assert outcome_of(0, played).headline == "Victory as zerg, game time 1:15"
    assert outcome_of(0, played, "zh").headline == "胜利，你用的是zerg，游戏时间 1:15"
    assert outcome_of(4, None, "zh").headline.startswith("这台机器上有别的游戏在打")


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
    """The config's window, or --lang's language; a bad config: a message box, no window;
    --shortcut makes the desktop shortcut."""
    seen: list[Any] = []

    def run_gui(cfg: Any, config: Path | None = None, language: str | None = None) -> int:
        seen.append((cfg, config, language))
        return 0

    monkeypatch.setattr(gui, "run_gui", run_gui)
    assert cli.main(["gui"]) == 0
    assert seen[0][0].game.race == "terran" and seen[0][1:] == (None, None)
    assert cli.main(["gui", "--lang", "en"]) == 0 and seen[1][2] == "en"
    errors: list[str] = []
    monkeypatch.setattr(gui, "show_error", errors.append)
    bad = tmp_path / "bad.yaml"
    bad.write_text("game: { race: orc }\n", encoding="utf-8")
    assert cli.main(["gui", "--config", str(bad)]) == cli.EXIT_CONFIG_ERROR
    assert "unknown race 'orc'" in errors[0] and len(seen) == 2  # a message box, no window
    monkeypatch.setattr(gui, "make_shortcut", lambda: tmp_path / "SC2 Copilot.lnk")
    assert cli.main(["gui", "--shortcut"]) == 0 and len(seen) == 2


def test_colors_mix() -> None:
    from copilot.gui_theme import mix

    assert mix("#000000", "#ffffff", 0.5) == "#808080"
    assert mix("#102030", "#102030", 0.7) == "#102030"


def test_placement_keeps_the_window_inside_the_free_area() -> None:
    # too tall (200% on a 2880x1800 screen, what it asked for before): the area's height less
    # the title bar, at the top; centred across
    assert gui.placement((1700, 2713), (0, 0, 2880, 1720), (32, 80)) == (2848, 1640, 574, 0)
    # room to spare: a third of the spare height above it, the area's own corner counted
    most_w, most_h, x, y = gui.placement((900, 600), (100, 50, 1920, 1040), (16, 40))
    assert (most_w, most_h) == (1904, 1000)
    assert (x, y) == (100 + (1904 - 900) // 2, 50 + (1000 - 600) // 3)


# ---------------------------------------------------------------- the window: the Game tab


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


def test_a_build_not_for_the_new_opponent_gives_way(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """Steven, 2026-11-27: a 1v1 lists only the builds meant for the opponent. A start-last.json
    from before the filter (a vs-zerg build played vs protoss) opens on the matchup's build and
    the status line says why; so does changing the computer to protoss after picking
    hellbanshee (vs zerg); back to zerg, the line clears."""
    from copilot.launcher import save_last

    last = Choices("terran", "protoss", "Hard", "Air", "Flat32", "hellbanshee")
    save_last(last, tmp_path / "last.json")
    window = make_window(root, maps_dir, tmp_path)
    assert window.choices().build == DEFAULT_BUILD
    note = "Build hellbanshee is not one for terran vs protoss: the matchup's build instead."
    assert window.status.get() == note
    window.vs.set("zerg")
    assert window.status.get() == ""
    window.build.current(next(i for i, e in enumerate(window.builds) if e.value == "hellbanshee"))
    window.vs.set("protoss")  # its trace runs refresh_builds, as the radio button does
    assert "hellbanshee" not in [e.value for e in window.builds]
    assert window.choices().build == DEFAULT_BUILD
    assert window.status.get() == note
    window.refresh_builds()  # again, the same matchup: the line stays
    assert window.status.get() == note
    window.vs.set("zerg")
    assert window.status.get() == ""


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
    assert window.meter.level == 2  # the difficulty meter: Medium
    window.race.set("random")
    window.refresh_builds()
    pick(window.difficulty, window.difficulties, "Hard")
    pick(window.style, window.styles, "Rush")
    pick(window.map, window.map_entries, "Flat32")
    window.refresh_command()
    assert window.meter.level == 4  # follows the level: Hard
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
    """Another game held the lock (exit 4); then the launcher itself failed."""
    tries: list[int] = []

    def start_game(argv: list[str], log_path: Path) -> FakeRun:
        tries.append(1)
        if len(tries) == 1:  # busy
            return FakeRun(log_path, codes=[4], lines=[["[copilot] another game holds the lock"]])
        raise OSError("no python.exe")  # broken

    window = make_window(root, maps_dir, tmp_path, start_game=start_game)
    window.start()
    window.tick()
    assert "Another game is running" in window.headline.get()
    assert window.summary_button.instate(["disabled"]) and window.running is None
    window.start()
    assert window.headline.get() == "Could not start the game: no python.exe"
    assert not window.start_button.instate(["disabled"])


def selected(window: LauncherWindow, key: str) -> list[str]:
    return [card.race for card in window.cards[key] if card.selected]


def test_race_cards_pick_the_race_and_a_running_game_holds_the_window(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The race cards pick; while a game runs they do nothing, the language does not switch,
    and closing the window asks first."""
    from tkinter import messagebox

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
    # no language switch while a game runs
    assert all(b.instate(["disabled"]) for b in window.language_buttons.values())
    window.language_var.set("zh")
    assert window.switch_language() is window and window.language_var.get() == "en"
    # closing while a game runs asks first
    answers = [False, True]
    monkeypatch.setattr(messagebox, "askokcancel", lambda *a, **k: answers.pop(0))
    window.close()  # "Cancel": the window stays
    assert root.winfo_exists()
    window.close()  # "OK": it closes; the game would keep running
    assert not root.winfo_exists()


def images(window: LauncherWindow) -> list[Any]:
    canvas = window.preview
    return [i for i in canvas.find_all() if canvas.type(i) == "image"]


def test_the_map_preview_shows_the_chosen_map(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The chosen map's minimap, read once; a test map's one-color minimap: its start locations
    drawn on, a line saying why it is blank, and with no start locations the box says so;
    images/maps/<name>.png instead of the minimap, fitted (3:2 kept)."""
    from copilot.map_preview import MARK_FILL, Preview

    navy = bytes((6, 12, 36)) * 16
    given = {
        "Flat32": Preview(2, 2, bytes(range(12)), 4),
        "Flat48": Preview(4, 4, navy, 2, ((1.0, 1.0), (3.0, 3.0))),  # blank, starts marked
        "Flat64": Preview(4, 4, navy, 0),  # blank, nothing placed (Empty128)
    }  # Simple64 here is not a real map file: no preview
    read: list[str] = []

    def fake_preview(path: Path) -> Preview | None:
        read.append(path.stem)
        return given.get(path.stem)

    monkeypatch.setattr(gui, "read_preview", fake_preview)
    for name in ("Flat48", "Flat64", "Flat96"):
        touch(maps_dir / "Melee" / f"{name}.SC2Map")
    (tmp_path / "images" / "maps").mkdir(parents=True)
    (tmp_path / "images" / "maps" / "Flat96.png").write_bytes(a_picture(300, 200).png())
    window = make_window(root, maps_dir, tmp_path)

    def show(name: str) -> str:
        pick(window.map, window.map_entries, name)
        window.refresh_command()
        return str(window.map_note.cget("text"))

    assert window.map_title.cget("text") == "Simple64"
    assert "start locations: unknown" in str(window.map_note.cget("text"))
    assert window.preview.find_withtag("all") and not images(window)  # "no preview"
    note = show("Flat32")
    assert window.map_title.cget("text") == "Flat32" and len(images(window)) == 1
    assert "Maps/Melee" in note and "4 start locations" in note
    show("Simple64")
    show("Flat32")
    assert read == ["Simple64", "Flat32"]  # each read once

    note = show("Flat48")
    assert "test map: no terrain in its minimap; start locations marked" in note
    assert "2 start locations" in note and note.isascii()
    (item,) = images(window)
    image = window.preview.itemcget(item, "image")
    size = window.preview_size
    at = round(1.0 / 4 * size), round(1.0 / 4 * size)  # the first start, scaled to the box
    assert tuple(window.root.tk.call(image, "get", *at)) == MARK_FILL
    note = show("Flat64")
    texts = [
        window.preview.itemcget(i, "text")
        for i in window.preview.find_all()
        if window.preview.type(i) == "text"
    ]
    assert texts == ["no start locations"] and "no start locations" in note

    note = show("Flat96")
    assert window.map_title.cget("text") == "Flat96" and len(images(window)) == 1
    assert "picture: images/maps/Flat96.png" in note
    image = window.preview.itemcget(images(window)[0], "image")
    assert root.tk.call("image", "width", image) == window.preview_size  # fitted, 3:2 kept
    assert root.tk.call("image", "height", image) == round(window.preview_size * 2 / 3)


# ---------------------------------------------------------------- team games (2026-11-25)


def test_the_window_offers_the_team_modes_on_their_maps(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mode buttons (3v3 and 4v4 greyed out: no map; 1v2 too: a 1v3 map is not one), the
    ally and the second opponent's rows only in a team game, the mode's maps, the command and
    what is remembered; a remembered 2v2 opens as it was. Deviation 302: in a 1v3 you play
    alone: no ally rows, the second and third opponents' rows."""
    from copilot import launcher

    touch(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    touch(maps_dir / "Teams" / "Flat64_1v3.SC2Map")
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
    assert window.mode_buttons["1v2"].instate(["disabled"])
    assert not window.mode_buttons["2v2"].instate(["disabled"])
    assert not window.mode_buttons["1v3"].instate(["disabled"])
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
    played = window.choices()
    window.start()  # remembered at Start; the fake launcher gets the 2v2 command
    assert started == [argv]
    saved = load_last(tmp_path / "last.json")
    assert saved["mode"] == "2v2" and saved["allies"][0]["race"] == "protoss"
    window.finish(0)  # the game over: a fresh 1v1 and 1v3 as from a new window
    window.mode.set("1v1")  # back: the 1v1's map again, the team rows hidden
    window.refresh_mode()
    assert window.map_entries[window.map.current()].value == "Simple64"
    assert window.argv() == one_v_one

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

    again = make_window(root, maps_dir, tmp_path)  # the 2v2 played: as it was
    assert again.choices() == played
    assert again.map_entries[again.map.current()].value == "Flat64_2v2"


def test_the_copilots_teammate_in_a_team_game(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deviation 346 (the start window's audit): a 2v2's ally is the Computer or the copilot's
    teammate (`--teammate`: on the maps with a teammate version); 2v3 and 2v4 always the
    teammate, which plays Terran or Protoss (random: the mode's own; Zerg was offered and the
    game refused it). The teammate has no difficulty or style: greyed, not on the command."""
    from copilot import launcher

    for name in ("Flat64_2v2", "Flat64_2v2_teammate", "Rust_2v2", "Slowdive_2v3"):
        touch(maps_dir / "Teams" / f"{name}.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 8)
    started: list[list[str]] = []

    def start_game(argv: Sequence[str], log_path: Path) -> FakeRun:
        started.append(list(argv))
        return FakeRun(log_path, [None], [[]])

    window = make_window(root, maps_dir, tmp_path, start_game=start_game)
    assert not window.teammate_frame.winfo_manager()  # a 1v1: no ally
    window.mode.set("2v2")
    window.refresh_mode()
    ally = window.ally_rows[0]
    assert window.teammate_frame.winfo_manager() == "grid"
    assert window.teammate.get() == gui.COMPUTER and not ally.difficulty.instate(["disabled"])
    assert [e.value for e in window.map_entries] == ["Flat64_2v2", "Rust_2v2"]
    ally.race.set("zerg")
    window.refresh_command()
    assert window.argv()[window.argv().index("--ally") + 1] == "zerg:Medium:Macro"

    window.teammate_buttons[gui.TEAMMATE].invoke()
    assert [e.value for e in window.map_entries] == ["Flat64_2v2"]  # has a teammate version
    assert list(ally.race.cget("values")) == ["terran", "protoss", "random"]
    assert ally.race.get() == "random"  # Zerg it does not play: the mode's own (Protoss)
    assert ally.difficulty.instate(["disabled"]) and ally.ai_build.instate(["disabled"])
    argv = window.argv()
    assert argv[:6] == ["play", "--mode", "2v2", "--race", "terran", "--teammate"]
    assert "--ally" not in argv and window.command.get() == command_line(argv)
    assert "the copilot's teammate (protoss)" in window.choices().describe()
    ally.race.set("terran")
    window.refresh_command()
    assert window.argv()[6:8] == ["--ally", "terran"]
    window.start()
    assert started[-1] == window.argv()
    assert window.teammate_buttons[gui.COMPUTER].instate(["disabled"])  # while a game runs
    window.finish(0)
    assert ally.difficulty.instate(["disabled"])  # still the teammate's
    assert not window.teammate_buttons[gui.COMPUTER].instate(["disabled"])
    assert load_last(tmp_path / "last.json")["teammate"] is True
    again = make_window(root, maps_dir, tmp_path)  # remembered
    assert again.teammate.get() == gui.TEAMMATE and "--teammate" in again.argv()

    window.mode.set("2v3")  # always the teammate: the row says so, no toggle
    window.refresh_mode()
    assert ally.label.cget("text") == "Teammate" and not window.teammate_frame.winfo_manager()
    assert ally.difficulty.instate(["disabled"])
    argv = window.argv()
    assert "--teammate" not in argv and argv[argv.index("--ally") + 1] == "terran"
    assert argv[argv.index("--vs") + 1].count(",") == 2  # three Computers
    assert "neighboring starts" in str(window.map_note.cget("text"))
    window.mode.set("2v2")
    window.refresh_mode()
    assert window.map_entries[window.map.current()].value == "Flat64_2v2"
    window.teammate_buttons[gui.COMPUTER].invoke()  # back to the Computer: as before
    assert [e.value for e in window.map_entries] == ["Flat64_2v2", "Rust_2v2"]
    assert ally.label.cget("text") == "Your ally" and not ally.difficulty.instate(["disabled"])
    assert list(ally.race.cget("values")) == ["terran", "protoss", "zerg", "random"]
    assert "--teammate" not in window.argv()


def test_a_team_lineup_with_no_checked_seed_says_so(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deviation 349: a 2v3 or 2v4 game takes a checked seed (every Computer across the map)
    only when the Computers are all random or all set; a mix gets SC2's own starts, and the
    map note says a Computer may start on your side, and what to choose instead. The game is
    not held back."""
    from copilot import launcher

    touch(maps_dir / "Teams" / "Slowdive_2v3.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 8)
    window = make_window(root, maps_dir, tmp_path)
    window.mode.set("2v3")
    window.refresh_mode()

    def note() -> str:
        window.refresh_command()
        return str(window.map_note.cget("text"))

    window.vs.set("random")
    assert {o.race for o in window.choices().team_opponents()} == {"random"}
    assert "neighboring starts" in note() and "your side" not in note()  # all random
    window.vs.set("zerg")  # zerg and two random: a mix
    assert "mix random and set races" in note() and "all random or all set" in note()
    assert not window.start_button.instate(["disabled"])  # said, not refused
    for row, race in zip(window.opponent_rows[:2], ("terran", "zerg"), strict=True):
        row.race.set(race)
    assert "your side" not in note()  # all set: the 2v3 set seeds


def test_no_teammate_map_greys_the_teammate(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No 2v2 map has its teammate version: the teammate cannot be chosen, and one remembered
    from before plays with the Computer."""
    from copilot import launcher

    touch(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    last = tmp_path / "last.json"
    last.write_text('{"mode": "2v2", "teammate": true}', encoding="utf-8")
    window = make_window(root, maps_dir, tmp_path)
    assert window.mode.get() == "2v2" and window.teammate.get() == gui.COMPUTER
    assert window.teammate_buttons[gui.TEAMMATE].instate(["disabled"])
    assert "--teammate" not in window.argv()


# ---------------------------------------------------------------- how SC2 opens (2026-12-04)
# ---------------------------------------------------------------- and on which screen (12-06)


def test_the_display_and_screen_choices_beside_start(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """Steven: "能不能记住我以前的模式，或者是在启动菜单里让用户重新选一下";
    "要支持选择哪个屏幕吗？". DISPLAY: SC2's own setting first, saying what that is now;
    SCREEN beside it: where SC2 keeps its window first, saying which screen, then his two
    (never the real Variables.txt or monitors here). A choice goes on the play command,
    survives the language switch, is saved when the game starts and comes back; no change while
    a game runs."""  # noqa: RUF002 (his words)
    window = make_window(
        root,
        maps_dir,
        tmp_path,
        sc2_display=lambda: "borderless",
        sc2_screen=lambda found: found[1],
    )
    values = [e.value for e in window.display_entries]
    assert values == ["sc2", "windowed", "fullscreen", "borderless"]
    assert window.display_box.get() == "SC2's setting: Borderless window"
    assert [e.value for e in window.screen_entries] == ["sc2", "primary", LEFT.value]
    assert window.screen_box.get() == "SC2's setting: second (left)"
    assert {"DISPLAY", "SCREEN"} <= set(label_texts(root))
    argv = window.argv()
    assert argv[argv.index("--display") + 1] == "sc2"
    assert argv[argv.index("--screen") + 1] == "sc2"
    pick(window.display_box, window.display_entries, "fullscreen")
    pick(window.screen_box, window.screen_entries, LEFT.value)
    window.refresh_command()  # what choosing either runs
    assert "--display fullscreen" in window.command.get()
    assert f"--screen {LEFT.value}" in window.command.get()
    chinese = switched(window, "zh")
    assert chinese.choices().display == "fullscreen" and chinese.display_box.get() == "全屏"
    assert chinese.display_entries[0].text == "跟随星际2设置：无边框窗口"
    assert chinese.choices().screen == LEFT.value
    assert chinese.screen_box.get() == "副屏 2560×1440（左）"
    assert {"画面", "屏幕"} <= set(label_texts(root))
    chinese.start()
    saved = load_last(tmp_path / "last.json")
    assert (saved["display"], saved["screen"]) == ("fullscreen", LEFT.value)
    assert chinese.display_box.instate(["disabled"]) and chinese.screen_box.instate(["disabled"])
    again = make_window(root, maps_dir, tmp_path)  # SC2's setting and window not found now
    assert again.choices().display == "fullscreen" and again.choices().screen == LEFT.value
    assert again.display_entries[0].text == "跟随星际2设置：没找到，用窗口"
    assert again.screen_entries[0].text == "跟随星际2设置"
    english = gui.display_items(None, None)
    assert english[0].text == "SC2's setting: none, windowed"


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


def test_a_remembered_screen_as_it_is_now(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """Windows numbered the remembered monitor again: found by its place, its entry chosen (the
    value as it is now). Unplugged, or no monitor list: copilot.screens.find
    (tests/test_screens.py) and the entries (test_the_screen_entries)."""
    from copilot.launcher import save_last

    save_last(
        Choices("terran", "zerg", "Medium", "RandomBuild", "Simple64", screen=LEFT.value),
        tmp_path / "last.json",
    )
    renumbered = Monitor("DISPLAY3", LEFT.bounds, LEFT.work, primary=False)
    window = make_window(root, maps_dir, tmp_path, monitors=lambda: [LAPTOP, renumbered])
    assert window.choices().screen == "DISPLAY3@-2560,0,2560x1440"


# ---------------------------------------------------------------- two languages (2026-11-27)


def test_the_window_in_chinese(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """The config's language (zh, the default): the window's words, the build list's names and
    descriptions, the assists' names, the race cards, the EMBLEMS switch and its line (Steven,
    2026-12-03); the game is played in Chinese."""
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
    assert label_texts(window.emblems_buttons["drawn"].master) == ["图案", "画的", "图片"]
    assert window.emblems_hint is not None  # no race picture here
    hint = str(window.emblems_hint.cget("text"))
    assert "terran.png" in hint and "images\\" in hint and not hint.isascii()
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
    chinese = switched(window, "zh")
    assert window.replaced_by is chinese and chinese.language == "zh"
    assert "开始游戏" in label_texts(root) and "START GAME" not in label_texts(root)
    assert chinese.choices().race == "zerg" and chinese.choices().vs == "terran"
    saved = load_last(tmp_path / "last.json")
    assert saved["language"] == "zh" and saved["race"] == "protoss"  # the last game stays
    assert chinese.argv()[chinese.argv().index("--lang") + 1] == "zh"
    chinese.language_var.set("zh")  # the same language: nothing happens
    assert chinese.switch_language() is chinese
    english = switched(chinese, "en")
    assert english.language == "en" and english.choices().race == "zerg"
