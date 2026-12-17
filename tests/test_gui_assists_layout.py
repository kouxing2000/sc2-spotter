"""`copilot gui` (copilot/gui.py), part three: the Assists tab (each assist's buttons or
dropdown, what reaches the game's command line, what is remembered and reset), and the window
fitting the screen (2026-11-30) and settling at any size (2026-12-08). The rest of the window:
tests/test_gui.py and test_gui_pictures.py; the helpers and how the windows are built:
tests/fakes_gui.py."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fakes import config
from fakes_gui import (
    LEFT,
    FakeRun,
    a_picture,
    fresh_root,
    guard_game_run,
    make_window,
    melee_maps,
    pick,
    shared_tk,
    switched,
    touch,
)

from copilot import gui
from copilot.gui import LauncherWindow
from copilot.launcher import NO_BUILD, Choices, load_last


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


def recording(started: list[list[str]]) -> Callable[[list[str], Path], FakeRun]:
    """A start_game that notes each game's argv; the game runs on."""

    def start_game(argv: list[str], log_path: Path) -> FakeRun:
        started.append(list(argv))
        return FakeRun(log_path, codes=[None], lines=[])

    return start_game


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
        if assist.kind in ("number", "choice"):  # a dropdown (test_the_dropdowns_in_the_window)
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
    window = make_window(root, maps_dir, tmp_path, start_game=recording(started))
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


def test_the_last_game_and_its_assists_are_remembered_and_reset(
    root: Any, maps_dir: Path, tmp_path: Path
) -> None:
    """The window opens on the last game's choices (runs/start-last.json), its assists, how SC2
    opened and on which screen (his screen on the left) too; reset puts the race's defaults
    back."""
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
        display="fullscreen",
        screen=LEFT.value,
    )
    save_last(last, tmp_path / "last.json")
    window = make_window(root, maps_dir, tmp_path)
    assert window.choices() == last  # a plain map name, saved before the "(test)" labels
    assert window.map_entries[window.map.current()].value == "Flat32"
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


def test_the_dropdowns_in_the_window(root: Any, maps_dir: Path, tmp_path: Path) -> None:
    """auto_group's numbers (Steven, 2026-11-29): a dropdown each, on the config's group,
    offering the groups the other two do not have (never 9, the copilot's). One-key scouting
    (Steven, 2026-12-07: "make this configurable in option page"): what a scout does after its
    route and the scout key, a dropdown each in the window's words, as is how much the Computer
    gets (2026-12-14) and which of the coach's lines go to the chat (deviation 346). A choice is
    an --assist on the command line, remembered, restored, reset, and in Chinese."""
    started: list[list[str]] = []
    window = make_window(root, maps_dir, tmp_path, start_game=recording(started))
    groups = window.group_boxes
    assert list(groups) == ["army_group", "exclude_group", "buildings_group"]
    assert [groups[i].get() for i in groups] == ["2", "1", "4"]
    offered = {i: list(box.cget("values")) for i, box in groups.items()}
    assert offered["army_group"] == ["0", "2", "3", "5", "6", "7", "8"]
    assert offered["exclude_group"] == ["0", "1", "3", "5", "6", "7", "8", "none"]
    assert offered["buildings_group"] == ["0", "3", "4", "5", "6", "7", "8"]
    assert window.assist_labels["army_group"].cget("text") == "New army's group"
    boxes = window.choice_boxes
    # how much the Computer gets (2026-12-14) and what goes to the chat (deviation 346) are
    # dropdowns too, in the coach's block
    assert list(boxes) == ["reinforce_percent", "chat", "scout_after", "scout_key"]
    assert [boxes[i].get() for i in boxes] == ["70%", "Build steps and plan", "Go home", "Ctrl+E"]
    assert list(boxes["chat"].cget("values")) == ["Build steps and plan", "Every line", "None"]
    assert window.assist_labels["chat"].cget("text") == "Coach lines in the chat"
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

    window.assist_vars["army_group"].set("3")  # what picking 3 in its dropdown does
    window.assist_vars["exclude_group"].set("none")
    assert groups["army_group"].get() == "3"
    assert "1" in groups["buildings_group"].cget("values")  # none frees 1
    assert "3" not in groups["buildings_group"].cget("values")
    boxes["scout_after"].set("Watch their natural")  # what picking it in the dropdown does
    boxes["scout_after"].event_generate("<<ComboboxSelected>>")
    assert window.assist_vars["scout_after"].get() == "watch"
    window.assist_vars["scout_key"].set("off")  # set from outside: the dropdown shows it
    assert boxes["scout_key"].get() == "No scout key"
    boxes["chat"].set("None")  # the chat's off is "off", not the scout key's (deviation 346)
    boxes["chat"].event_generate("<<ComboboxSelected>>")
    assert window.assist_vars["chat"].get() == "off"
    chosen = {
        "chat": "off",
        "army_group": "3",
        "exclude_group": "none",
        "scout_after": "watch",
        "scout_key": "off",
    }
    # in the catalog's order, last on the command line
    given = [a for i, v in chosen.items() for a in ("--assist", f"{i}={v}")]
    assert window.argv()[-10:] == given
    assert window.assist_labels["army_group"].cget("style") == "Changed.TLabel"
    assert window.assist_labels["scout_after"].cget("style") == "Changed.TLabel"
    assert window.notebook.tab(gui.ASSISTS_TAB, "text") == "Assists (5 changed)"
    window.start()
    assert started[0][-10:] == given
    assert groups["army_group"].instate(["disabled"])  # not while a game runs
    assert boxes["scout_key"].instate(["disabled"])
    assert load_last(tmp_path / "last.json")["assists"] == chosen

    again = make_window(root, maps_dir, tmp_path)  # the last game's choices
    assert again.group_boxes["army_group"].get() == "3"
    assert again.choice_boxes["scout_after"].get() == "Watch their natural"
    assert again.choice_boxes["scout_key"].get() == "No scout key"
    assert again.choice_boxes["chat"].get() == "None"
    chinese = switched(again, "zh")
    assert chinese.choice_boxes["scout_after"].get() == "在对面二矿外放哨"
    assert chinese.choice_boxes["scout_key"].get() == "不用探路键"
    assert chinese.choice_boxes["chat"].get() == "都不发"
    assert chinese.assist_labels["scout_after"].cget("text") == "探路之后"
    chinese.reset_assists()
    assert [chinese.group_boxes[i].get() for i in groups] == ["2", "1", "4"]
    assert [chinese.choice_boxes[i].get() for i in boxes] == [
        "70%",
        "只发 build 和作战计划",
        "回家",
        "Ctrl+E",
    ]
    assert "--assist" not in chinese.argv()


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


@pytest.mark.parametrize("screen", list(SCREENS))
def test_the_window_fits_the_screen_and_start_stays_in_view(
    root: Any, maps_dir: Path, tmp_path: Path, scaling: Any, screen: str
) -> None:
    """Never taller (or wider) than the free area with its title bar on; Start, the folded
    command under it and the buttons below the log always in view; what does not fit scrolls
    in its tab (at 200% on an 1800-pixel screen the window asked for 2713 pixels and Start was
    cut off)."""
    scale, (width, height) = SCREENS[screen]
    scaling(scale)
    window = make_window(root, maps_dir, tmp_path, screen=lambda _root: (0, 0, width, height))
    most_w, most_h = (int(n) for n in root.wm_maxsize())
    assert most_w <= width and most_h + window.frame_room()[1] <= height
    on_screen(root)
    assert root.winfo_width() <= most_w and root.winfo_height() <= most_h
    for widget in (window.command_fold, window.start_button, window.summary_button):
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
    """At 125%, a screen about a line too short for the window (1920x1080 was, until the Game
    tab's side cards made it shorter: deviation 352): the log gives one up and the Game tab
    stays whole."""
    scaling(5 / 3)
    tall = make_window(root, maps_dir, tmp_path, screen=lambda _root: (0, 0, 1920, 4000))
    on_screen(root)
    need = int(root.winfo_reqheight()) + tall.frame_room()[1]  # the whole log shown
    root.withdraw()
    window = make_window(root, maps_dir, tmp_path, screen=lambda _root: (0, 0, 1920, need - 8))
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
    """The + that makes a 2v2 makes the window taller: if its bottom would go past the free
    area, it moves up (once it has laid itself out again: settle, at idle)."""
    from copilot import launcher

    touch(maps_dir / "Teams" / "Pinned" / "Flat64_2v2.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 4)
    area = (0, 0, 1920, 1040)
    window = make_window(root, maps_dir, tmp_path, screen=lambda _root: area)
    root.geometry("+300+900")  # moved low by hand
    window.add_player(gui.OURS_SIDE)
    assert window.mode.get() == "2v2"
    root.update_idletasks()
    y = int(root.wm_geometry().rsplit("+", 1)[1])
    tall = min(int(root.winfo_reqheight()), int(root.wm_maxsize()[1]))
    assert y + tall + window.frame_room()[1] <= area[3]


@pytest.mark.parametrize("language", ["en", "zh"])
def test_a_2v4_fits_1920x1080_at_125_percent_without_a_scrollbar(
    root: Any,
    maps_dir: Path,
    tmp_path: Path,
    scaling: Any,
    monkeypatch: pytest.MonkeyPatch,
    language: str,
) -> None:
    """Steven, 2026-12-16 (deviation 352): the most players the window has, a 2v4 made with the
    + buttons (its six rows, the note on its start locations), on 1920x1080 at 125%: the Game
    tab whole, no scrollbar; Start and the buttons in view."""
    from copilot import launcher

    for name in ("Flat64_2v2", "Slowdive_2v3", "Slowdive_2v4"):
        touch(maps_dir / "Teams" / "Pinned" / f"{name}.SC2Map")
    monkeypatch.setattr(launcher, "start_count", lambda entry: 8)
    scaling(5 / 3)
    cfg = config({"game": {"language": language}})
    window = make_window(root, maps_dir, tmp_path, cfg=cfg, screen=lambda _r: (0, 0, 1920, 1030))
    on_screen(root)
    for side in (gui.OURS_SIDE, gui.ENEMY_SIDE, gui.ENEMY_SIDE):
        assert window.add_player(side).allowed
    root.update()
    assert window.mode.get() == "2v4"
    assert len([r for r in window.rows.values() if r.strip.winfo_manager()]) == 6
    game = window.pages[0]
    assert game.fits() and not game.bar.winfo_ismapped()
    for widget in (window.command_fold, window.start_button, window.summary_button):
        assert widget.winfo_viewable()
        assert 0 < bottom(widget, root) <= root.winfo_height(), widget


# ---------------------------------------------------------------- a settled window (2026-12-08)

# Steven's last game's headline as the window said it (runs/20261208-204719)
LONG_HEADLINE = (
    "没有结果，你用的是zerg，游戏时间 4:44；出错：ValueError: Value out of range: 4294967296"
)
QUIET_S = 0.3  # no change of the window's size or place for this long: it has settled
MOST_S = 5.0  # a window still changing after this never settles (a busy machine: well within)


def settle(root: Any) -> tuple[bool, list[tuple[int, int, int, int]]]:
    """The window's events handled one at a time (a layout going round in circles would keep
    root.update() from ever returning) until none of its own <Configure> events has come for
    QUIET_S with nothing left to handle, at most MOST_S: whether it settled, and the
    <Configure> events it had meanwhile: (width, height, x, y). Quiet is only judged with the
    queue empty, so a busy machine that is late handling them does not pass for settled."""
    import _tkinter
    import time

    seen: list[tuple[int, int, int, int]] = []
    last = [time.monotonic()]

    def configured(event: Any) -> None:
        if event.widget is root:
            seen.append((event.width, event.height, root.winfo_x(), root.winfo_y()))
            last[0] = time.monotonic()

    bound = root.bind("<Configure>", configured, add="+")
    start = time.monotonic()
    try:
        while True:
            handled = root.tk.dooneevent(_tkinter.DONT_WAIT)
            now = time.monotonic()
            if now - start >= MOST_S:
                return False, seen
            if handled:
                continue  # one handled: look again before judging
            if now - last[0] >= QUIET_S:
                return True, seen
            time.sleep(0.002)
    finally:
        root.unbind("<Configure>", bound)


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
    it settles where it is (no size change or move for QUIET_S, within MOST_S)."""  # noqa: RUF002 (his words, with their full-width commas)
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
    settle(root)
    window.race.set("terran")
    assert "pool12" in window.status.get()  # the long line: the build gave way
    asked: list[tuple[str, int]] = []  # (size, the width the window asks for)
    for size in ("", "1620x1600", "2100x1400", ""):  # "": its own size
        root.geometry(f"{size}+-12000+-12000")
        settled, seen = settle(root)  # laid out again, then nothing: no size changes, no moves
        assert settled, (size, seen[-6:])
        assert (root.winfo_x(), root.winfo_y()) == (-12000, -12000)
        if size:
            assert root.winfo_geometry().startswith(f"{size}+"), size
        asked.append((size or "own", int(root.winfo_reqwidth())))
    assert len({width for _, width in asked}) == 1, asked  # never following its own width
