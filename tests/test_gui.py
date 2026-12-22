"""`copilot gui` (copilot/gui.py), part one: the dropdowns' entries, the game process and its
output, what the window says when a game ends, the desktop shortcut, and the window's Game tab
(the two side cards and their + and x, the maps by base map, the folded command), team games,
how SC2 opens and on which screen, and its two languages. The race pictures and the official
emblems: tests/test_gui_pictures.py; the Assists tab and fitting the screen:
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
from copilot.launcher import (
    DEFAULT_BUILD,
    NO_BUILD,
    Choices,
    MapEntry,
    command_line,
    load_last,
    map_atlas,
)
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
    """A difficulty's or style's field shows its value (a player's row has room for no more),
    its open list the value and its note. The maps: one entry a base map, its file for the
    lineup as the value, its name in the field, with the lineups it has in the list."""
    difficulties = gui.named(("Medium", "CheatVision"))
    assert difficulties == [
        Item("Medium", "Medium"),
        Item("CheatVision", "CheatVision  -  cheats: sees the whole map"),
    ]
    assert [d.field_text() for d in difficulties] == ["Medium", "CheatVision"]
    maps = [
        MapEntry("Simple64", "Melee"),
        MapEntry("Flat64", "Melee"),
        MapEntry("Flat64_2v2", "Teams/Pinned"),
        MapEntry("Flat64_2v2_teammate", "Teams/Pinned"),
    ]
    atlas = map_atlas(maps, starts=lambda _entry: 4)
    ones = gui.map_items(atlas.for_lineup("1v1"), "1v1", "x")
    assert [(m.value, m.field_text()) for m in ones] == [
        ("Simple64", "Simple64"),
        ("Flat64", "Flat64 (test)"),
    ]
    assert [m.text for m in ones] == ["Simple64 — 1v1", "Flat64 (test) — 1v1 2v2 (+teammate)"]
    twos = gui.map_items(atlas.for_lineup("2v2"), "2v2", "x")
    assert [m.value for m in twos] == ["Flat64_2v2"]
    mates = gui.map_items(atlas.for_lineup("2v2", True), "2v2", "x", teammate=True)
    assert [m.value for m in mates] == ["Flat64_2v2_teammate"]  # what --map names
    assert gui.map_items([], "1v1", "Simple64")[0].value == "Simple64"  # nothing installed


def test_build_entries_follow_the_matchup() -> None:
    builds = gui.build_items("terran", "zerg", LIBRARY, CFG)
    key = CFG.default_builds()["terran"]["zerg"]
    assert builds[0].value == DEFAULT_BUILD and key in builds[0].text
    assert builds[-1].value == NO_BUILD
    # a 1v1: the builds meant for zerg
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
    assert outcome.summary_path == path and "SC2 Spotter post-game summary" in outcome.details
    # the SC2 window closed mid-game (as seen from the window): said plainly
    write_summary(run_dir, result=None, error="ClientConnectionResetError: Cannot write to x")
    assert outcome_of(1, run_dir).headline == (
        "No result: StarCraft II was closed. You played terran, game time 5:00"
    )
    write_summary(run_dir, result=None, error="KeyError: 'x'")
    assert outcome_of(1, run_dir).headline == (
        "No result as terran, game time 5:00; error: KeyError: 'x'"
    )
    # in each language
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
    said = f"{tmp_path / 'x.lnk'}\n"

    def run(command: list[str], **kw: Any) -> Any:
        seen.append({"command": command, **kw})
        return subprocess.CompletedProcess(command, 0, stdout=said)

    own = own_pictures(tmp_path)  # never the checkout's images/ or runs/
    assert gui.make_shortcut(tmp_path, run=run, **own) == gui.MadeShortcut(tmp_path / "x.lnk")
    env = seen[0]["env"]
    assert env["LNK_TARGET"] == str(uvw) and env["LNK_DIR"] == str(tmp_path)
    assert env["LNK_ARGS"] == f'run --no-dev --directory "{REPO_ROOT}" pythonw -m copilot.main gui'
    assert env["LNK_SAME"] == f'run --directory "{REPO_ROOT}" pythonw -m copilot.main gui'
    assert env["LNK_WORKDIR"] == str(REPO_ROOT) and env["LNK_NAME"] == "SC2 Spotter.lnk"
    assert env["LNK_OLD"] == "SC2 Copilot.lnk"  # the name before the rename
    said = f"replaced: {tmp_path / 'SC2 Copilot.lnk'}\n{tmp_path / 'x.lnk'}\n"
    made = gui.make_shortcut(tmp_path, run=run, **own)
    assert made == gui.MadeShortcut(tmp_path / "x.lnk", (tmp_path / "SC2 Copilot.lnk",))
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


def test_the_shortcut_icon_is_icon_png_else_the_copilots(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The .ico itself is checked entry by entry in tests/test_images.py."""
    from copilot import preflight
    from copilot.images import ICO_SIZES, Picture, read_png

    uvw = touch(tmp_path / "bin" / "uvw.exe")
    game = touch(tmp_path / "sc2" / "StarCraft II.exe")
    monkeypatch.setattr(preflight, "current_layout", lambda: preflight.WINDOWS)
    monkeypatch.setenv("SC2PATH", str(game.parent))
    own = own_pictures(tmp_path)
    ico, png = own["ico"], own["images_dir"] / "icon.png"

    def icon() -> str:
        return gui.shortcut_settings(uvw, **own)["LNK_ICON"]

    assert icon() == f"{game},0" and not ico.exists()  # no icon.png, no game icon read
    green = Picture(256, 256, bytes([20, 200, 20, 255]) * 65536)
    monkeypatch.setattr(gui, "exe_icon", lambda exe: green if exe == game else None)
    assert icon() == f"{ico},0"  # the copilot's, drawn from the game's
    drawn = read_png(ico.read_bytes()[struct.unpack("<I", ico.read_bytes()[18:22])[0] :])
    r, g, b, _ = drawn.array()[60, 60]
    assert r > g > b  # gold
    ico.unlink()
    png.parent.mkdir()
    png.write_bytes(a_picture(300, 120).png())
    assert icon() == f"{ico},0"
    data = ico.read_bytes()
    assert struct.unpack("<HHH", data[:6]) == (0, 1, len(ICO_SIZES))
    (offset,) = struct.unpack("<I", data[18:22])  # the first entry: 256 x 256 (size bytes 0)
    assert data[6:8] == b"\x00\x00" and read_png(data[offset:]).width == 256
    png.write_bytes(b"not a png")  # unreadable: the copilot's again
    assert icon() == f"{ico},0" and read_png(ico.read_bytes()[offset:]).width == 256
    png.write_bytes(a_picture().png())
    own["ico"] = touch(tmp_path / "a-file") / "copilot-icon.ico"  # its folder is a file
    assert icon() == f"{game},0"  # the .ico cannot be written: the game's own icon
    monkeypatch.setattr(gui, "exe_icon", lambda exe: None)
    assert icon() == f"{game},0"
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
    ours = f'run --no-dev --directory "{REPO_ROOT}" pythonw -m copilot.main gui'
    before = f'run --directory "{REPO_ROOT}" pythonw -m copilot.main gui'  # before --no-dev
    # before the rename: this checkout's "SC2 Copilot.lnk" (made before --no-dev), and in
    # another folder one that runs another checkout
    old, theirs = tmp_path / "SC2 Copilot.lnk", tmp_path / "other" / "SC2 Copilot.lnk"
    theirs.parent.mkdir()
    powershell(
        f"$w = New-Object -ComObject WScript.Shell; foreach ($x in @(@('{old}', '{before}'), "
        f"@('{theirs}', 'run --directory \"C:\\elsewhere\" pythonw -m copilot.main gui'))) "
        "{ $s = $w.CreateShortcut($x[0]); $s.TargetPath = 'uvw.exe'; $s.Arguments = $x[1]; "
        "$s.Save() }"
    )
    assert old.is_file() and theirs.is_file()
    made = gui.make_shortcut(tmp_path, **own)
    link = made.path
    assert link == tmp_path / "SC2 Spotter.lnk" and link.is_file()
    assert made.replaced == (old,) and not old.exists()  # the new one replaces it
    read = powershell(
        f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{link}'); "
        "$s.TargetPath; $s.Arguments; $s.IconLocation"
    )
    assert read == [str(uvw), ours, f"{own['ico']},0"]
    assert own["ico"].is_file()
    made = gui.make_shortcut(theirs.parent, **own)
    assert made.replaced == () and theirs.is_file()  # another checkout's: left alone


def powershell(command: str) -> list[str]:
    """`command`'s output lines (a real PowerShell)."""
    return subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()


# ---------------------------------------------------------------- the CLI


def test_copilot_gui_opens_the_window(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The config's window, or --lang's language; a bad config: a message box, no window;
    --shortcut makes the desktop shortcut and says which old-named one it replaced."""
    seen: list[Any] = []

    def run_gui(cfg: Any, config: Path | None = None, language: str | None = None) -> int:
        seen.append((cfg, config, language))
        return 0

    monkeypatch.setattr(gui, "run_gui", run_gui)
    assert cli.main(["gui"]) == 0
    assert seen[0][0].game.race == "terran" and seen[0][1:] == (None, None)
    assert cli.main(["gui", "--lang", "en"]) == 0 and seen[1][2] == "en"
    from copilot import error_box

    errors: list[str] = []
    monkeypatch.setattr(error_box, "message_box", errors.append)
    monkeypatch.setattr(error_box, "ERROR_LOG", tmp_path / "runs" / "start-gui-error.log")
    bad = tmp_path / "bad.yaml"
    bad.write_text("game: { race: orc }\n", encoding="utf-8")
    assert cli.main(["gui", "--config", str(bad)]) == cli.EXIT_CONFIG_ERROR
    assert "unknown race 'orc'" in errors[0] and len(seen) == 2  # a message box, no window
    assert "unknown race 'orc'" in error_box.ERROR_LOG.read_text(encoding="utf-8")
    capsys.readouterr()  # the box's words on the console too
    old, new = tmp_path / "SC2 Copilot.lnk", tmp_path / "SC2 Spotter.lnk"
    monkeypatch.setattr(gui, "make_shortcut", lambda: gui.MadeShortcut(new, (old,)))
    assert cli.main(["gui", "--shortcut"]) == 0 and len(seen) == 2
    out = capsys.readouterr().out
    assert f"removed {old}" in out and f"made {new}" in out and "SC2 Spotter window" in out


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


def test_no_maps_says_whether_starcraft_itself_is_missing(root: Any, tmp_path: Path) -> None:
    """No maps listed: when StarCraft II is not found the status line says how to point to it
    (not "no maps"); when it is there and only the maps are missing, it says so."""
    sc2 = tmp_path / "StarCraft II"
    nowhere = make_window(root, sc2 / "Maps", tmp_path)
    assert nowhere.status.get() == nowhere.words("gui_no_sc2")
    assert "setx SC2PATH" in nowhere.status.get()
    (sc2 / "Versions" / "Base98745").mkdir(parents=True)  # installed, no Maps folder
    installed = make_window(root, sc2 / "Maps", tmp_path)
    assert installed.status.get() == installed.words("gui_no_maps")


def test_a_build_not_for_the_new_opponent_gives_way(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """A 1v1 lists only the builds meant for the opponent. A start-last.json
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
                ["after the game", "SC2 Spotter post-game summary", "  no leases this game"],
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
    assert text.count("SC2 Spotter post-game summary") == 1  # printed by the game: not added again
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

    assert window.map.get() == "Simple64"
    assert "start locations: unknown" in str(window.map_note.cget("text"))
    assert window.preview.find_withtag("all") and not images(window)  # "no preview"
    note = show("Flat32")
    assert window.map.get() == "Flat32 (test)" and len(images(window)) == 1
    assert "Maps/Melee/Flat32" in note and "4 start locations" in note
    assert "lineups: 1v1" in note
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
    assert window.map.get() == "Flat96 (test)" and len(images(window)) == 1
    assert "picture: images/maps/Flat96.png" in note
    image = window.preview.itemcget(images(window)[0], "image")
    assert root.tk.call("image", "width", image) == window.preview_size  # fitted, 3:2 kept
    assert root.tk.call("image", "height", image) == round(window.preview_size * 2 / 3)


# ----------------------------------------------------------------------------- team games


def shown_rows(window: LauncherWindow) -> list[str]:
    """The players' rows shown, by their race chips' key (race, ally, vs, vs2...)."""
    return [key for key, row in window.rows.items() if row.strip.winfo_manager()]


def test_the_side_cards_add_and_take_away_players(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No mode buttons, a 1v1 to start; + in a side's card adds a player, x takes an added one
    away, as far as the maps go. The lineup's rows, maps, command and what is remembered; a
    remembered 2v2 opens as it was. A + whose lineup the chosen map has not moves to the nearest
    map that has, and says so; in a 1v3 you play alone, three enemy rows."""
    from copilot import launcher

    for name in ("Flat64_2v2", "Flat64_1v2", "Flat64_1v3"):
        touch(maps_dir / "Teams" / "Pinned" / f"{name}.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    started: list[list[str]] = []

    def start_game(argv: Sequence[str], log_path: Path) -> FakeRun:
        started.append(list(argv))  # what Start would launch: never a real game
        return FakeRun(log_path, [None], [[]])

    window = make_window(root, maps_dir, tmp_path, start_game=start_game)
    one_v_one = window.argv()
    assert window.mode.get() == "1v1" and "--mode" not in one_v_one
    assert [e.value for e in window.map_entries] == ["Simple64", "Flat32"]  # no team file
    assert shown_rows(window) == ["race", "vs"]
    assert window.rows["vs"].remove is None and window.rows["race"].remove is None
    ours, theirs = window.add_buttons[gui.OURS_SIDE], window.add_buttons[gui.ENEMY_SIDE]
    assert not ours.instate(["disabled"]) and ours.cget("style") == "Switch.Add.TButton"
    window.open_ally_menu()  # what it does is in its menu
    computer = window.ally_menu.items[1]
    assert computer.note.endswith("\nSimple64 has no 2v2: switches to Flat64")
    window.ally_menu.close()

    assert window.add_player(gui.OURS_SIDE).both  # a 1v1's + on our side: an enemy too
    assert window.mode.get() == "2v2" and shown_rows(window) == ["race", "ally", "vs", "vs2"]
    assert [e.value for e in window.map_entries] == ["Flat64_2v2"]
    assert window.switched.cget("text") == "Switched to Flat64: Simple64 has no 2v2"
    assert window.teammate_frame.winfo_manager() == "grid"  # who the ally is, in its name's place
    root.update_idletasks()  # the switch is the widest name: the chips still line up
    lefts = {key: window.rows[key].strip.winfo_x() for key in ("race", "ally", "vs", "vs2")}
    assert len(set(lefts.values())) == 1, lefts
    assert ours.instate(["disabled"])  # no 3v3 map here
    assert window.add_tips[gui.OURS_SIDE].text == "no map for 3v3"
    assert theirs.instate(["disabled"]) and window.add_tips[gui.ENEMY_SIDE].text == (
        "no map for 2v3"
    )
    assert window.rows["vs2"].remove.instate(["disabled"])  # no 2v1
    window.rows["ally"].race.set("protoss")
    window.rows["vs2"].ai_build.current(gui.index_of(window.styles, "Air"))
    window.refresh_command()
    argv = window.argv()
    assert argv[:5] == ["play", "--mode", "2v2", "--race", "terran"]
    assert argv[argv.index("--ally") + 1] == "protoss:Medium:Macro"
    assert argv[argv.index("--vs") + 1] == "zerg:Medium:RandomBuild,random:Medium:Air"
    assert argv[argv.index("--map") + 1] == "Flat64_2v2"
    assert "each game draws the start locations" in str(window.lineup_note.cget("text"))
    assert window.command.get() == command_line(argv)
    played = window.choices()
    window.start()  # remembered at Start; the fake launcher gets the 2v2 command
    assert started == [argv]
    assert ours.instate(["disabled"]) and window.rows["ally"].remove.instate(["disabled"])
    saved = load_last(tmp_path / "last.json")
    assert saved["mode"] == "2v2" and saved["allies"][0]["race"] == "protoss"
    window.finish(0)

    window.map_picked()  # a map picked from the list: the switch's line goes
    assert not window.switched.winfo_manager()
    assert window.remove_player("ally").lineup == "1v2"  # Flat64 has a 1v2: the map stays
    assert window.mode.get() == "1v2" and shown_rows(window) == ["race", "vs", "vs2"]
    assert window.map_entries[window.map.current()].value == "Flat64_1v2"
    assert "only the maps you can hold" in str(window.lineup_note.cget("text"))
    assert window.remove_player("vs2").lineup == "1v1"
    assert window.map_entries[window.map.current()].value == "Simple64"  # game.map
    assert window.switched.cget("text") == "Switched to Simple64: Flat64 has no 1v1"
    assert not window.lineup_note.winfo_manager()  # a 1v1: nothing to say
    assert window.argv() == one_v_one

    window.add_player(gui.ENEMY_SIDE)
    window.add_player(gui.ENEMY_SIDE)
    assert window.mode.get() == "1v3" and [e.value for e in window.map_entries] == ["Flat64_1v3"]
    assert shown_rows(window) == ["race", "vs", "vs2", "vs3"]
    assert theirs.instate(["disabled"]) and window.add_tips[gui.ENEMY_SIDE].text == (
        "no map for 1v4"
    )
    argv = window.argv()
    assert argv[:3] == ["play", "--mode", "1v3"] and "--ally" not in argv
    assert argv[argv.index("--vs") + 1].count(",") == 2  # three opponents
    assert window.command.get() == command_line(argv)
    # the computers build up first (game.team_ai_builds, "默认 Macro"); back in a 1v1 the
    # computer's style is the one it had
    assert argv[argv.index("--vs") + 1].split(",")[0].endswith(":Macro")
    assert window.computer_styles() == ("Macro",) * 4
    window.rows["vs2"].ai_build.current(gui.index_of(window.styles, "Rush"))
    window.remove_player("vs3")
    window.remove_player("vs2")
    assert window.computer_styles()[0] == "RandomBuild"
    window.add_player(gui.ENEMY_SIDE)
    window.add_player(gui.ENEMY_SIDE)
    assert window.computer_styles()[:2] == ("Macro", "Rush")  # as left in the 1v3

    again = make_window(root, maps_dir, tmp_path)  # the 2v2 played: as it was
    assert again.choices() == played
    assert again.map_entries[again.map.current()].value == "Flat64_2v2"
    assert shown_rows(again) == ["race", "ally", "vs", "vs2"]


def test_a_3v3_has_two_ally_rows(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Our side's + makes a 3v3 from a 2v2 or 2v3: two ally rows, the first with
    the 2v2's switch (our teammate or a Computer), the second a Computer. Our teammate added
    beside a Computer ally comes first, the Computer moves down; a Computer added keeps our
    teammate first. An x of the Computer leaves a 2v3 with our teammate, an x of our teammate
    a 2v2 with the Computer, moved up."""
    from copilot import launcher

    for name in ("Flat64_2v2", "Flat64_2v2_teammate", "Slowdive_2v3", "Slowdive_3v3"):
        touch(maps_dir / "Teams" / "Pinned" / f"{name}.SC2Map")
    touch(maps_dir / "Teams" / "Pinned" / "Slowdive_3v3_teammate.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 8)
    window = make_window(root, maps_dir, tmp_path)
    assert window.add_player(gui.OURS_SIDE, gui.COMPUTER).allowed
    assert window.mode.get() == "2v2" and not window.has_teammate()
    assert "ally2" not in shown_rows(window)
    window.rows["ally"].race.set("zerg")
    assert window.add_player(gui.OURS_SIDE, gui.TEAMMATE).allowed
    assert window.mode.get() == "3v3" and window.has_teammate()
    assert shown_rows(window) == ["race", "ally", "ally2", "vs", "vs2", "vs3"]
    assert window.rows["ally2"].race.get() == "zerg"  # the Computer, moved down
    assert window.rows["ally"].race.get() == "random"  # our teammate: no Zerg
    assert [e.value for e in window.map_entries] == ["Slowdive_3v3_teammate"]
    argv = window.argv()
    assert "--teammate" in argv and argv[argv.index("--ally") + 1].startswith("random,zerg:")
    assert window.add_buttons[gui.OURS_SIDE].instate(["disabled"])
    assert window.add_tips[gui.OURS_SIDE].text == "our side has three at most: no 4v4 yet"
    assert "every enemy on the other" in window.lineup_note.cget("text")  # pinned (dev. 359)
    window.teammate.set(gui.COMPUTER)  # the switch on the first ally: two Computers
    window.refresh_teammate()
    assert [e.value for e in window.map_entries] == ["Slowdive_3v3"]
    assert "--teammate" not in window.argv()
    window.teammate.set(gui.TEAMMATE)
    window.refresh_teammate()
    assert window.remove_player("ally2").lineup == "2v3"  # our teammate left
    assert window.mode.get() == "2v3" and window.has_teammate()
    assert window.add_player(gui.OURS_SIDE, gui.COMPUTER).allowed  # our teammate stays first
    assert window.mode.get() == "3v3" and window.teammate.get() == gui.TEAMMATE
    assert window.rows["ally2"].remove.instate(["!disabled"])
    assert window.remove_player("ally").both  # the Computer left: a 2v2, one enemy fewer
    assert window.mode.get() == "2v2" and window.teammate.get() == gui.COMPUTER
    assert window.rows["ally"].race.get() == "zerg"  # moved up
    assert shown_rows(window) == ["race", "ally", "vs", "vs2"]


def test_an_x_moves_the_later_enemies_up(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """x on the second of three enemies: the third takes its row, its choices go last and come
    back with the next +."""
    from copilot import launcher

    touch(maps_dir / "Teams" / "Pinned" / "Flat64_1v2.SC2Map")
    touch(maps_dir / "Teams" / "Pinned" / "Flat64_1v3.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    window = make_window(root, maps_dir, tmp_path)
    window.add_player(gui.ENEMY_SIDE)
    window.add_player(gui.ENEMY_SIDE)
    window.rows["vs2"].race.set("protoss")
    window.rows["vs3"].race.set("terran")
    window.rows["vs3"].difficulty.current(gui.index_of(window.difficulties, "Hard"))
    window.remove_player("vs2")
    assert window.mode.get() == "1v2"
    assert window.rows["vs2"].slot().race == "terran"  # the third moved up
    assert window.rows["vs2"].slot().difficulty == "Hard"
    window.add_player(gui.ENEMY_SIDE)
    assert window.rows["vs3"].slot().race == "protoss"  # and the removed one comes back
    assert window.argv()[window.argv().index("--vs") + 1].split(",")[1:] == [
        "terran:Hard:Macro",
        "protoss:Medium:Macro",
    ]


def test_a_plus_or_x_says_what_it_does(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """Hovering a + or an x shows what it makes, why it cannot, or the map it moves to: a
    small window under it, in the window's language, after a moment (Tip.show at once
    here)."""
    window = make_window(root, maps_dir, tmp_path)  # only 1v1 maps: no + can add
    for side, lineup in ((gui.OURS_SIDE, "2v2"), (gui.ENEMY_SIDE, "1v2")):
        button, tip = window.add_buttons[side], window.add_tips[side]
        assert button.instate(["disabled"]) and tip.text == f"no map for {lineup}"
        tip.show()
        assert tip.top is not None
        assert label_texts(tip.top) == [f"no map for {lineup}"]
        tip.hide()
        assert tip.top is None
    assert window.add_player(gui.ENEMY_SIDE).why == "no_map"
    assert window.mode.get() == "1v1"
    chinese = switched(window, "zh")
    assert chinese.add_tips[gui.ENEMY_SIDE].text == "没有 1v2 的地图"


def test_the_command_is_folded_under_start(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """The command line folded away under Start, "Command >" opens it with Copy (the same
    command as always), a click again folds it."""
    window = make_window(root, maps_dir, tmp_path)
    assert window.command_fold.cget("text") == "Command ▸"
    assert not window.command_entry.winfo_manager() and not window.copy_button.winfo_manager()
    window.fold_command(True)  # what a click on "Command >" runs
    assert window.command_entry.winfo_manager() == "grid" and window.command_open
    assert window.command_fold.cget("text") == "Command ▾"
    assert window.command.get() == command_line(window.argv())
    window.fold_command(False)
    assert not window.command_entry.winfo_manager()


def test_a_dropdowns_open_list_says_more_than_its_field(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """A row's difficulty shows "Hard", its open list "Hard  -  ..." with each level's note and
    as wide as its longest line; the map's list says each base map's lineups."""
    window = make_window(root, maps_dir, tmp_path)
    root.update_idletasks()
    box = window.difficulty
    assert box.cget("values")[0] == "VeryEasy" and box.get() == "Medium"
    window.open_list(box)  # its postcommand, as Tk runs it when it opens
    root.update_idletasks()  # Tk fills the list, then the long lines go in
    listed = root.tk.splitlist(root.tk.globalgetvar(f"ttk::combobox::Values({box})"))
    assert list(listed) == [e.text for e in window.difficulties]
    assert str(box.cget("style")).startswith("Right") and box.cget("style") != "TCombobox"
    window.open_list(window.map, True)
    root.update_idletasks()
    maps = root.tk.splitlist(root.tk.globalgetvar(f"ttk::combobox::Values({window.map})"))
    assert list(maps) == ["Simple64 — 1v1", "Flat32 (test) — 1v1"]
    assert str(window.map.cget("style")).startswith("Left")
    box.current(gui.index_of(window.difficulties, "Hard"))
    assert box.get() == "Hard"


def test_the_copilots_teammate_in_a_team_game(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 2v2's ally is the Computer or the copilot's teammate (`--teammate`: on the maps with a
    teammate version, whose file --map names); 2v3 and 2v4 always the teammate, which plays
    Terran or Protoss (random: the lineup's own; its Zerg chip greyed: the game refused it). The
    teammate has no difficulty or style: none on its row (the copilot plays it), none on the
    command."""
    from copilot import launcher

    for name in ("Flat64_2v2", "Flat64_2v2_teammate", "Rust_2v2", "Slowdive_2v3"):
        touch(maps_dir / "Teams" / "Pinned" / f"{name}.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 8)
    started: list[list[str]] = []

    def start_game(argv: Sequence[str], log_path: Path) -> FakeRun:
        started.append(list(argv))
        return FakeRun(log_path, [None], [[]])

    window = make_window(root, maps_dir, tmp_path, start_game=start_game)
    ally = window.rows["ally"]
    assert not ally.strip.winfo_manager()  # a 1v1: no ally
    window.add_player(gui.OURS_SIDE)
    assert window.teammate_frame.winfo_manager() == "grid" and not ally.label.winfo_manager()
    assert window.teammate.get() == gui.COMPUTER and ally.difficulty.winfo_manager() == "grid"
    assert not ally.note.winfo_manager()
    assert [e.value for e in window.map_entries] == ["Flat64_2v2", "Rust_2v2"]
    window.cards["ally"][2].click()  # Zerg
    window.refresh_command()
    assert window.argv()[window.argv().index("--ally") + 1] == "zerg:Medium:Macro"

    window.teammate_buttons[gui.TEAMMATE].invoke()
    assert [e.value for e in window.map_entries] == ["Flat64_2v2_teammate"]  # its own file
    assert [chip.enabled for chip in window.cards["ally"]] == [True, True, False, True]
    assert ally.race.get() == "random"  # Zerg it does not play: the lineup's own (Protoss)
    window.cards["ally"][2].click()  # a greyed chip does nothing
    assert ally.race.get() == "random"
    assert not ally.difficulty.winfo_manager() and not ally.ai_build.winfo_manager()
    assert ally.note.winfo_manager() == "grid"  # "the spotter plays it: race only"
    argv = window.argv()
    assert argv[:6] == ["play", "--mode", "2v2", "--race", "terran", "--teammate"]
    assert argv[argv.index("--map") + 1] == "Flat64_2v2_teammate"
    assert "--ally" not in argv and window.command.get() == command_line(argv)
    assert "our teammate (protoss)" in window.choices().describe()
    ally.race.set("terran")
    window.refresh_command()
    assert window.argv()[6:8] == ["--ally", "terran"]
    window.start()
    assert started[-1] == window.argv()
    assert window.teammate_buttons[gui.COMPUTER].instate(["disabled"])  # while a game runs
    window.finish(0)
    assert not ally.difficulty.winfo_manager()  # still the teammate's
    assert not window.teammate_buttons[gui.COMPUTER].instate(["disabled"])
    saved = load_last(tmp_path / "last.json")
    assert saved["teammate"] is True and saved["map"] == "Flat64_2v2_teammate"
    again = make_window(root, maps_dir, tmp_path)  # remembered
    assert again.teammate.get() == gui.TEAMMATE and "--teammate" in again.argv()
    assert again.map_entries[again.map.current()].value == "Flat64_2v2_teammate"

    window.add_player(gui.ENEMY_SIDE)  # 2v3: always the teammate, no switch
    assert window.mode.get() == "2v3" and window.switched.cget("text") == (
        "Switched to Slowdive: Flat64 has no 2v3"
    )
    assert ally.label.cget("text") == "Our teammate" and not window.teammate_frame.winfo_manager()
    assert not ally.difficulty.winfo_manager()
    argv = window.argv()
    assert "--teammate" not in argv and argv[argv.index("--ally") + 1] == "terran"
    assert argv[argv.index("--vs") + 1].count(",") == 2  # three Computers
    assert "your side together on one side" in str(window.lineup_note.cget("text"))
    window.remove_player("vs3")  # back to the 2v2: the nearest map with a teammate version
    assert window.map_entries[window.map.current()].value == "Flat64_2v2_teammate"
    window.teammate_buttons[gui.COMPUTER].invoke()  # back to the Computer: as before
    assert [e.value for e in window.map_entries] == ["Flat64_2v2", "Rust_2v2"]
    assert ally.difficulty.winfo_manager() == "grid" and not ally.note.winfo_manager()
    assert all(chip.enabled for chip in window.cards["ally"])
    assert "--teammate" not in window.argv()


def test_no_teammate_map_greys_the_teammate(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No 2v2 map has its teammate version: the teammate cannot be chosen (its button says why
    on hover), and one remembered from before plays with the Computer."""
    from copilot import launcher

    touch(maps_dir / "Teams" / "Pinned" / "Flat64_2v2.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    last = tmp_path / "last.json"
    last.write_text('{"mode": "2v2", "teammate": true}', encoding="utf-8")
    window = make_window(root, maps_dir, tmp_path)
    assert window.mode.get() == "2v2" and window.teammate.get() == gui.COMPUTER
    assert window.teammate_buttons[gui.TEAMMATE].instate(["disabled"])
    assert "no 2v2 map has a teammate version" in window.teammate_tip.text
    assert "--teammate" not in window.argv()


# ---------------------------------------------------------------------- two kinds of ally


def menu_texts(window: LauncherWindow) -> list[tuple[str, str, bool]]:
    """Our side's + menu as it is open: each entry's name, note and whether it can be picked."""
    return [(item.text, item.note, item.enabled) for item in window.ally_menu.items]


def test_our_sides_plus_offers_two_kinds_of_ally(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Our side's + opens a small menu, Our teammate (the copilot's) and Computer ally, each
    saying what it makes and the map it moves to; a pick adds that kind (the 2v2 switch shows
    it), a 2v2 with our teammate on its teammate version. The menu: the first entry marked, Up
    and Down move the mark, Enter picks, Escape or a click elsewhere closes it, a second click
    on the + too. Its commands are the ones the 2v2 switch made before."""
    from copilot import launcher

    for name in ("Flat64_2v2", "Flat64_2v2_teammate", "Rust_2v2"):
        touch(maps_dir / "Teams" / "Pinned" / f"{name}.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    window = make_window(root, maps_dir, tmp_path)
    plus, menu = window.add_buttons[gui.OURS_SIDE], window.ally_menu
    assert not plus.instate(["disabled"]) and str(plus.cget("takefocus")) in ("1", "True")
    assert window.add_tips[gui.OURS_SIDE].text == ""  # the menu says what each does
    assert set(plus.bind()) >= {"<Key-Return>", "<Key-Down>"}
    window.open_ally_menu()  # what a click on the + runs
    assert menu.opened and not menu.top.winfo_ismapped()  # built, not shown: a hidden window
    switch = "\nSimple64 has no 2v2{}: switches to Flat64"
    assert menu_texts(window) == [
        ("Our teammate", "makes it 2v2 (one more enemy too)" + switch.format(" (+teammate)"), True),
        ("Computer ally", "makes it 2v2 (one more enemy too)" + switch.format(""), True),
    ]
    keys = set(menu.top.bind())
    assert {"<Key-Escape>", "<Key-Up>", "<Key-Down>", "<Key-Return>", "<Key-space>"} <= keys
    assert menu.current == 0
    menu.move(1)
    assert menu.current == 1
    menu.move(1)  # round to the first
    assert menu.current == 0
    menu.close()  # Escape
    assert not menu.opened and window.mode.get() == "1v1"

    window.open_ally_menu()
    menu.pick()  # Enter on Our teammate
    assert not menu.opened and window.mode.get() == "2v2"
    assert window.teammate.get() == gui.TEAMMATE and window.has_teammate()
    assert window.map_entries[window.map.current()].value == "Flat64_2v2_teammate"
    assert window.switched.cget("text") == "Switched to Flat64: Simple64 has no 2v2 (+teammate)"
    teammate = window.argv()
    assert teammate[:6] == ["play", "--mode", "2v2", "--race", "terran", "--teammate"]
    before = make_window(root, maps_dir, tmp_path)  # the other way: + then the 2v2 switch
    before.add_player(gui.OURS_SIDE)
    before.teammate_buttons[gui.TEAMMATE].invoke()
    assert before.argv() == teammate
    assert plus.instate(["disabled"])  # our side full: as before, no menu
    window.open_ally_menu()
    assert not menu.opened

    window.remove_player("ally")
    window.open_ally_menu()
    menu.pick(1)  # a click on Computer ally
    assert window.mode.get() == "2v2" and window.teammate.get() == gui.COMPUTER
    argv = window.argv()
    assert "--teammate" not in argv and argv[argv.index("--ally") + 1] == "random:Medium:Macro"
    assert argv[argv.index("--map") + 1] == "Flat64_2v2"

    window.remove_player("ally")
    window.open_ally_menu()
    menu.top.event_generate("<ButtonPress-1>", rootx=-50, rooty=-50)  # a click elsewhere
    assert not menu.opened
    window.open_ally_menu()  # the click was on the +: it stays closed
    assert not menu.opened and window.mode.get() == "1v1"


def test_a_kind_of_ally_that_cannot_says_why(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A kind that cannot be added stays in the menu, greyed, its note saying why: 2v3 and 2v4
    take only our teammate (their maps put a Computer ally among the enemies), a 2v2 with our
    teammate needs a map's teammate version. No kind at all: the + greyed, its hover line
    saying why for each. The ally's row says who it is; an enemy's + or x that changes the
    ally's kind says so; our teammate picked into a 2v3 is ours back in the 2v2."""
    from copilot import launcher
    from copilot.gui_theme import FG

    teams = maps_dir / "Teams" / "Pinned"
    for name in ("Flat64_1v2", "Flat64_1v3", "Flat64_2v2", "Flat64_2v2_teammate", "Slowdive_2v3"):
        touch(teams / f"{name}.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 8)
    window = make_window(root, maps_dir, tmp_path)
    menu = window.ally_menu
    window.add_player(gui.ENEMY_SIDE)
    window.add_player(gui.ENEMY_SIDE)
    assert window.mode.get() == "1v3"
    window.open_ally_menu()
    refused = "2v3 maps take only our teammate: a Computer ally would start among the enemies"
    assert menu_texts(window) == [
        ("Our teammate", "makes it 2v3\nFlat64 has no 2v3: switches to Slowdive", True),
        ("Computer ally", refused, False),
    ]
    assert menu.lines[0][1].cget("foreground") == FG != menu.lines[1][1].cget("foreground")
    menu.move(1)  # one to pick: the mark stays on it
    assert menu.current == 0
    menu.pick(1)  # greyed: nothing
    assert menu.opened and window.mode.get() == "1v3"
    menu.pick()
    ally = window.rows["ally"]
    assert window.mode.get() == "2v3" and ally.label.cget("text") == "Our teammate"
    assert ally.label.winfo_manager() == "grid" and not window.teammate_frame.winfo_manager()
    tip = window.rows["vs3"].tip
    assert tip is not None and tip.text == "Slowdive has no 2v2 (+teammate): switches to Flat64"
    window.teammate.set(gui.COMPUTER)  # had the 2v2 been the Computer's: it says so
    window.refresh_steps()
    assert tip.text == "Slowdive has no 2v2: switches to Flat64 (the ally becomes a Computer ally)"
    window.remove_player("vs3")
    assert window.mode.get() == "2v2" and not window.has_teammate()
    assert window.add_tips[gui.ENEMY_SIDE].text == (
        "Flat64 has no 2v3: switches to Slowdive (the ally becomes our teammate)"
    )

    (teams / "Flat64_2v2_teammate.SC2Map").unlink()  # no teammate version
    plain = make_window(root, maps_dir, tmp_path)
    plain.open_ally_menu()
    assert menu_texts(plain)[0] == ("Our teammate", plain.words("gui_no_mate_maps"), False)
    assert plain.ally_menu.current == 1  # the first that can be picked

    (teams / "Slowdive_2v3.SC2Map").unlink()  # no 2v3 map: neither kind from a 1v3
    again = make_window(root, maps_dir, tmp_path)
    again.add_player(gui.ENEMY_SIDE)
    again.add_player(gui.ENEMY_SIDE)
    plus = again.add_buttons[gui.OURS_SIDE]
    assert plus.instate(["disabled"]) and again.add_tips[gui.OURS_SIDE].text == (
        f"Our teammate: no map for 2v3\nComputer ally: {refused}"
    )
    again.open_ally_menu()
    assert not again.ally_menu.opened
    chinese = switched(again, "zh")
    assert chinese.add_tips[gui.OURS_SIDE].text == (
        "我们的队友：没有 2v3 的地图\n"
        "电脑队友：2v3 的地图只能带我们的队友：电脑队友会出生在敌人中间"
    )


def test_a_running_game_closes_the_menu(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Start: every + and x greyed, our side's menu closed (and not opened again)."""
    from copilot import launcher

    touch(maps_dir / "Teams" / "Pinned" / "Flat64_2v2.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    window = make_window(root, maps_dir, tmp_path)
    window.open_ally_menu()
    assert window.ally_menu.opened
    window.start()
    assert not window.ally_menu.opened and window.add_buttons[gui.OURS_SIDE].instate(["disabled"])
    window.open_ally_menu()
    assert not window.ally_menu.opened


# ----------------------------------------------------------------------------- how SC2 opens
# ------------------------------------------------------------------------ and on which screen


def test_the_display_and_screen_choices_beside_start(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """DISPLAY: SC2's own setting first, saying what that is now; SCREEN beside it: where SC2
    keeps its window first, saying which screen, then the two screens (never the real
    Variables.txt or monitors here). A choice goes on the play command, survives the language
    switch, is saved when the game starts and comes back; no change while a game runs."""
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


# ----------------------------------------------------------------------------- two languages


def test_the_window_in_chinese(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """The config's language (zh, the default): the window's words, the build list's names and
    descriptions, the assists' names, the race chips, the emblems switch and its line (on the
    Assists tab); the game is played in Chinese."""
    window = make_window(root, maps_dir, tmp_path, cfg=config())
    root.update_idletasks()
    assert root.title() == "星际陪练"  # the product's Chinese name
    texts = label_texts(root)
    words = {"开始游戏", "教练的开局", "我方", "敌方（电脑）", "你", "对手 1", "难度", "打法"}
    assert words | {"1v1 的地图", "+ 添加", "命令 ▸", "复制", "语言"} <= set(texts)
    assert window.notebook.tab(0, "text") == "对局"
    assert window.cards["race"][0].name == "人族" and window.cards["vs"][3].name == "随机"
    build = window.builds[window.build.current()]
    assert build.value == DEFAULT_BUILD and "hellbanshee" in build.text
    assert "人族打虫族" in build.text  # the matchup's build by its Chinese name
    assert "死神开矿" in str(window.build_note.cget("text"))  # and its Chinese description
    assert window.assist_labels["plan"].cget("text") == "作战计划"
    assert label_texts(window.emblems_buttons["drawn"].master) == ["种族图案", "画的", "图片"]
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
    assert root.title() == "SC2 Spotter"
    window.race.set("zerg")  # chosen, not played
    chinese = switched(window, "zh")
    assert window.replaced_by is chinese and chinese.language == "zh"
    assert root.title() == "星际陪练"
    assert "开始游戏" in label_texts(root) and "START GAME" not in label_texts(root)
    assert chinese.choices().race == "zerg" and chinese.choices().vs == "terran"
    saved = load_last(tmp_path / "last.json")
    assert saved["language"] == "zh" and saved["race"] == "protoss"  # the last game stays
    assert chinese.argv()[chinese.argv().index("--lang") + 1] == "zh"
    chinese.language_var.set("zh")  # the same language: nothing happens
    assert chinese.switch_language() is chinese
    english = switched(chinese, "en")
    assert english.language == "en" and english.choices().race == "zerg"


def test_a_chinese_window_is_in_a_simplified_chinese_font(
    root: Any, maps_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Segoe UI has no Chinese, and Tk then takes any font that has it (a Traditional one on
    Windows): the Chinese window names one everywhere, the fields' own font too, and English
    goes back to Segoe UI. The first of CHINESE_FONTS installed; none: Segoe UI as before."""
    import tkinter.font as tkfont
    from tkinter import ttk

    from copilot.gui_theme import CHINESE_FONTS, FONT, chinese_font, ui_font

    def fields() -> str:
        return str(root.tk.call("font", "configure", "TkTextFont", "-family"))

    installed = [FONT, "Microsoft JhengHei UI", "Microsoft YaHei", "Microsoft YaHei UI"]
    monkeypatch.setattr(tkfont, "families", lambda *_a, **_kw: tuple(installed))
    window = make_window(root, maps_dir, tmp_path, cfg=config(), language="zh")
    assert ui_font(root) == fields() == "Microsoft YaHei UI" == CHINESE_FONTS[0]
    assert "Microsoft YaHei UI" in str(ttk.Style(root).lookup("Section.TLabel", "font"))
    english = switched(window, "en")
    assert english.language == "en" and ui_font(root) == fields() == FONT
    installed.remove("Microsoft YaHei UI")
    assert chinese_font(root) == "Microsoft YaHei"
    installed.remove("Microsoft YaHei")
    assert chinese_font(root) == FONT


def test_the_logs_chinese_is_in_the_chinese_font(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """The log's font (Consolas) has no Chinese either: a build review's Chinese names are
    tagged, in an English window too, and the text stays as it was."""
    from copilot.gui_theme import chinese_font

    window = make_window(root, maps_dir, tmp_path, cfg=config(), language="en")
    window.append(["@14 PYLON  水晶塔 / Pylon", "done", "领主，人族"])
    assert window.log_text().splitlines() == ["@14 PYLON  水晶塔 / Pylon", "done", "领主，人族"]
    ranges = [str(i) for i in window.log.tag_ranges("chinese")]
    tagged = [window.log.get(a, b) for a, b in zip(ranges[::2], ranges[1::2], strict=True)]
    assert tagged == ["水晶塔", "领主，人族"]
    assert chinese_font(root) in str(window.log.tag_cget("chinese", "font"))


def test_the_log_keeps_its_last_2000_lines(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """Not only the few it shows at a time: a game's output can be scrolled back to."""
    window = make_window(root, maps_dir, tmp_path, cfg=config(), language="en")
    lines = [f"line {i}" for i in range(gui.LOG_KEPT + 100)]
    window.append(lines[:50])
    assert window.log_text().splitlines() == lines[:50]
    window.append(lines[50:])
    assert gui.LOG_KEPT == 2000
    assert window.log_text().splitlines() == lines[100:]
