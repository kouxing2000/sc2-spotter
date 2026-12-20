"""`copilot gui`: a window for a game against the computer (Steven, 2026-11-23: "I don't like
this cmd, can you make it a real ui for me"). Tkinter from the standard library: no new
dependency (uv's CPython 3.12.16 here has Tk 8.6.15).

  the players                   two cards (Steven, 2026-12-16, deviation 352: no mode buttons, a
                                1v1 to start): OUR SIDE (blue) and the ENEMY SIDE, the computers
                                (red), a row each player of the same shape: a name, small race
                                chips (terran, protoss, zerg, random: the drawn emblems or the
                                pictures in images/, copilot/gui_theme.py), then a computer's
                                difficulty (with a meter) and style, dropdowns whose open list
                                says what each one is (burnysc2's Difficulty, AIBuild). + in a
                                card's title adds a player, x on an added row takes it away: the
                                lineups TEAM_SIDES has with our side at most two (launcher.LINEUPS:
                                1v1, 1v2, 1v3, 2v2, 2v3, 2v4). A + or x that cannot is greyed and
                                says why on hover ("no map for 2v5"); one whose lineup the chosen
                                map has not is dim and switches the map (launcher.lineup_step).
                                Our side's + opens a small menu (Steven, 2026-12-17, deviation
                                353): Our teammate (the copilot's, one at most) or a Computer
                                ally, each saying what it makes and the map it moves to, or
                                greyed with why not (2v3, 2v4 take only our teammate:
                                config.LINEUP_ALLIES); gui_theme.PopMenu. The ally: in a 2v2 the
                                Computer | Our teammate switch in its name's place (`--teammate`:
                                on the maps with a teammate version); 2v3, 2v4 always our
                                teammate. The teammate plays terran, protoss or random (the
                                lineup's own): Zerg greyed, no difficulty or style (the copilot
                                plays it: deviation 346)
  coach build                   its own box under the players: the matchup's first, then the
                                race's builds with their one-line descriptions, then none
  map                           the card on the right: one entry a base map with the lineups it
                                has (FearandFaithLE — 1v1 1v2 1v3 2v2; launcher.map_atlas), only
                                those of this lineup (1v2, 1v3: the ones you can hold; 2v2 with the
                                teammate: those with a teammate version); the file of the lineup
                                is what `--map` names (FearandFaithLE_2v2_teammate). Its own
                                minimap and start locations (copilot/map_preview.py), the note
                                saying how the start locations are given, and a line when a +, x
                                or the ally switch moved to another map
  race emblems                  on the Assists tab: drawn | pictures switches every race chip
                                between its drawn emblem and its picture in images/ (one click,
                                remembered; greyed with a hint to the folder when it has none);
                                under it, while a Terran, Protoss or Zerg picture is missing,
                                "Download the official emblems from Blizzard's site": a
                                confirmation (Blizzard's art, for your own use), the download
                                on a worker thread, then the chips show them
                                (copilot/official_emblems.py; Steven, 2026-12-04)
  display                       dropdown: how SC2 opens, as its own setting (saying what that is
                                now: Variables.txt), windowed, fullscreen or borderless
                                (copilot/display.py; Steven, 2026-12-04)
  screen                        dropdown beside it: which monitor, where SC2 keeps its window
                                (saying which screen that is), or each monitor: the main one,
                                the others with their side (copilot/screens.py; 2026-12-06)
  Assists (the second tab)     each micro behavior on/off, each macro behavior off/remind/auto,
                                the coach and auto_group on/off, read from the code and config
                                (copilot/assists.py): the shared ones, and the chosen race's own
                                (random: every race's); with the coach's, the Computer's
                                reinforcements, how much, and which of the coach's lines go to
                                the chat (chat: steps / all / off); auto_group's three group
                                numbers, a dropdown each with the free groups (not 9: the
                                copilot's); one-key scouting's two choices; Reset puts them back
                                to the config's
  Start                         runs `copilot play ...` (the command, folded under Start until
                                "Command >" opens it with Copy; a changed assist is an
                                `--assist id=value` there)

The choices and their defaults are copilot/launcher.py's; the last game's are kept in
runs/start-last.json (the console menu, `copilot start`, is gone: Steven, 2026-11-30).

The game runs in its own process (`python -m copilot.main play ...`, CREATE_NO_WINDOW): the
copilot's voice and hotkeys run there as in `copilot play`, and closing the window does not stop
the game. Its output goes to runs/start-gui.log; the window reads that file every POLL_MS (never
blocking the Tk loop), shows the new lines, and when the process ends shows the result and the
summary (summary.json in the run folder the game printed: runner.RUN_FOLDER_LINE).

Everything a player can choose for a game is here, or on tests/test_window_covers.py's list of
what is not and why (Steven, 2026-12-16: "你确保我们的游戏启动 UI 中，已经体现了我们新加的所有功能";
deviation 346).

Two languages (Steven, 2026-11-27): a 中文 / English switch beside the tabs (`copilot gui --lang
en` to open in one). Every word is config/ui.<language>.yaml (copilot/ui_text.py), the build
list shows each build's name and description in it, and the game's coach speaks it (`--lang` on
the play command). The switch remembers the language at once (runs/start-last.json, with the
last game's choices untouched) and builds the window again with what was chosen in it.

No console: the "SC2 Spotter" shortcut (`copilot gui --shortcut` makes it on the desktop) runs
`uvw.exe run --directory <repo> pythonw -m copilot.main gui`. uvw and pythonw open no console
window; the game process gets a hidden one, which the voice's PowerShell inherits. The window's
icon and the shortcut's: images/icon.png when there is one (the shortcut's made into
runs/copilot-icon.ico; Steven, 2026-12-03: "加上"), else the copilot's own, drawn from StarCraft
II's (gold, with a headset badge: copilot/app_icon.py, deviation 354).
"""  # noqa: RUF002 (his words, with their full-width comma)

from __future__ import annotations

import contextlib
import functools
import gc
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import traceback
import webbrowser
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from copilot.app_icon import copilot_icon
from copilot.assists import (
    COACH_CHOICE_IDS,
    GENERAL,
    MACRO,
    MICRO,
    MODED_GENERAL_IDS,
    NONE,
    Assist,
    Catalog,
    catalog,
)
from copilot.config import (
    ALLY_KINDS,
    COMPUTER,
    RACE_NAMES,
    RANDOM,
    REPO_ROOT,
    TEAM_SIDES,
    TEAMMATE,
    TEAMMATE_RACES,
    allies_in,
    hotkey_label,
)
from copilot.display import SC2, sc2_monitor, sc2_setting
from copilot.gui_theme import (
    BG,
    BORDER,
    ENEMY,
    FIELD,
    FONT,
    LOG_BG,
    LOG_FG,
    MUTED,
    OURS,
    Header,
    LevelMeter,
    MenuItem,
    PopMenu,
    RaceChip,
    Scrolled,
    Tip,
    apply_theme,
    points,
)
from copilot.images import (
    CACHE_DIR,
    IMAGES_DIR,
    Picture,
    exe_icon,
    fitted,
    game_exe,
    map_file,
    own_icon,
    photo,
    race_file,
    write_ico,
)
from copilot.launcher import (
    AI_BUILDS,
    ALONE,
    DIFFICULTIES,
    DRAWN,
    EMBLEMS,
    KIND_REFUSED,
    LAST_PATH,
    LINEUPS,
    NO_MATE_MAP,
    ONE_TEAMMATE,
    ONE_V_ONE,
    OURS_FULL,
    PICTURES,
    RACES,
    Choices,
    MapGroup,
    Option,
    Slot,
    Step,
    ally_kind,
    build_options,
    command_line,
    initial_choices,
    installed_maps,
    is_test_map,
    kind_chosen,
    lineup_step,
    load_last,
    map_atlas,
    map_defaults,
    needs_teammate_version,
    remember,
    remember_language,
    save_last,
    saved_form,
    swapped_build,
)
from copilot.map_preview import Preview, blank_text, players_text, read_preview
from copilot.official_emblems import (
    OFFICIAL_PAGE,
    OFFICIAL_RACES,
    Downloaded,
    EmblemError,
)
from copilot.official_emblems import download as download_emblems
from copilot.screens import Monitor
from copilot.screens import find as find_screen
from copilot.screens import monitors as list_monitors
from copilot.ui_text import Words, ui_words

if TYPE_CHECKING:
    import tkinter as tk

    from copilot.coach.library import Library
    from copilot.config import Config

GUI_LOG = REPO_ROOT / "runs" / "start-gui.log"  # the last game's output (overwritten)
ERROR_LOG = REPO_ROOT / "runs" / "start-gui-error.log"  # the window's own errors
POLL_MS = 300
LOG_LINES = 2000  # the window keeps this many lines of the game's output
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SHORTCUT_NAME = "SC2 Spotter.lnk"
# the shortcut's name before the rename (2026-12-20): `--shortcut` replaces one of this checkout's
OLD_SHORTCUT_NAMES = ("SC2 Copilot.lnk",)
SHORTCUT_ICO = REPO_ROOT / "runs" / "copilot-icon.ico"  # the shortcut's, from images/icon.png
ANSI = re.compile(r"\x1b\[[0-9;]*m")  # loguru's colors
# burnysc2's loguru prefix ("2026-11-23 20:28:29.677 -08:00 | INFO     | sc2.main:_play:225 - "),
# shown as "20:28:29 sc2: "
LOGURU = re.compile(r"^\d{4}-\d\d-\d\d (\d\d:\d\d:\d\d)\.\d+ \S+ \| (\w+)\s*\| ([\w.]+):\S+ - ")
# what a game's error says when the connection to SC2 went away (its window was closed)
CLOSED = re.compile(r"Connection|closing transport|ProtocolError", re.IGNORECASE)
# why the official emblems were not downloaded (EmblemError.kind) in the window's words
FAILURE_WORDS = {
    "unreachable": "gui_official_unreachable",
    "site_changed": "gui_official_site_changed",
    "bad_image": "gui_official_bad_image",
    "write": "gui_official_write",
    "other": "gui_official_other",
}


def tidy(line: str) -> str:
    """A log line as the window shows it (the log file keeps the full line)."""
    m = LOGURU.match(line)
    if m is None:
        return line
    level = "" if m.group(2) == "INFO" else f" {m.group(2)}"
    return f"{m.group(1)} {m.group(3).split('.')[0]}{level}: {line[m.end() :]}"


TITLE = "SC2 Spotter"  # a message box before the window's language is known
WRAP_START = 400  # pixels: a wrapped label's wraplength until it is laid out (wrap_to)
# a wrapped label's text is this much narrower than the label (ttk's label margins: 4 pixels
# at 100% and 200%), and never narrower than WRAP_LEAST
WRAP_MARGIN, WRAP_LEAST = 8, 100
PREVIEW_POINTS = (
    140  # the map preview's side (150 until deviation 352: a team lineup's window too tall)
)
ASSISTS_TAB = 1  # the notebook's second tab (Game is 0)
# fitting the screen (2026-11-30), in points: a tab and the log never shrink below these, a
# wheel notch scrolls a tab this far, and the room Windows adds around the window (a 100%
# title bar is about 31 pixels, 23 points; its borders under 8 pixels each)
TAB_MIN_POINTS = 90
LOG_MIN_POINTS = 30
LOG_LINES, LOG_MIN_LINES = 5, 2  # the log's lines; a short screen takes them down to 2 first
WHEEL_POINTS = 24
FRAME_DOWN_POINTS = 30
FRAME_ACROSS_POINTS = 12
ASSISTS_NOTE = ui_words("en")("gui_assists_note")  # config/ui.<language>.yaml
# the switch: each language in its own words, whichever is shown
LANGUAGE_BUTTONS = (("zh", "中文"), ("en", "English"))
# a choice's values in words (config/ui.<language>.yaml), by assist: one-key scouting's and
# the chat's (deviation 346); a key as written (Ctrl+E), a percent as one (70%)
CHOICE_WORDS = {
    "scout_after": {"home": "gui_scout_home", "watch": "gui_scout_watch", "loop": "gui_scout_loop"},
    "scout_key": {"off": "gui_scout_key_off"},
    "chat": {"steps": "gui_chat_steps", "all": "gui_chat_all", "off": "gui_chat_off"},
}
# Who the ally is (deviation 346): SC2's Computer or the copilot's teammate (`--teammate`;
# config.COMPUTER, TEAMMATE: game.allies[].controller's words), and the races the teammate
# plays (random: the mode's own). Our side's + offers each kind (config.ALLY_KINDS, deviation
# 353): their words in its menu, what a + or x says when it changes the ally's kind, and why
# a lineup does not take one (launcher.KIND_REFUSED)
TEAMMATE_CHOICES = tuple(r for r in RACES if r in TEAMMATE_RACES or r == RANDOM)
KIND_WORDS = {TEAMMATE: "gui_kind_teammate", COMPUTER: "gui_kind_computer"}
KIND_BECOMES = {TEAMMATE: "gui_ally_becomes_teammate", COMPUTER: "gui_ally_becomes_computer"}
KIND_REFUSED_WORDS = {TEAMMATE: "gui_refused_teammate", COMPUTER: "gui_refused_computer"}
# The Game tab's two side cards (deviation 352) and their rows, by the key of each row's race
# chips in LauncherWindow.cards: you ("race"), the ally ("ally"; a 3v3's second, a Computer:
# "ally2", deviation 357), the enemies ("vs": the first, the build's matchup, then "vs2"...)
OURS_SIDE, ENEMY_SIDE = "ours", "enemy"
YOU, ALLY, ALLY2 = "race", "ally", "ally2"
ENEMY_KEYS = tuple(
    "vs" if n == 1 else f"vs{n}" for n in range(1, max(TEAM_SIDES[m][1] for m in LINEUPS) + 1)
)
# a card's columns: name, race chips, difficulty, its meter, style, spare room, + and x
NAME, CHIPS, LEVEL, METER, STYLE, SPARE, REMOVE = range(7)
LEVEL_CHARS, STYLE_CHARS = 11, 11  # CheatInsane, RandomBuild: the longest values
METER_CELL = 5  # points: a row's difficulty meter, one segment to the next
MAP_CHARS = 22  # the map dropdown's field: a base map's name (its list says the lineups)
BUILD_CHARS = 30  # the coach build dropdown's least width (it fills its box)


def window_icon(tk_module: Any) -> Any:
    """A small drawn icon (Tk's default is a feather): a light crosshair on navy."""
    icon = tk_module.PhotoImage(width=32, height=32)
    icon.put("#17324d", to=(0, 0, 32, 32))
    icon.put("#7fd3ff", to=(14, 4, 18, 28))
    icon.put("#7fd3ff", to=(4, 14, 28, 18))
    icon.put("#17324d", to=(12, 12, 20, 20))
    icon.put("#ffffff", to=(14, 14, 18, 18))
    return icon


# ---------------------------------------------------------------- what the dropdowns show


@dataclass(frozen=True)
class Item:
    value: str  # what goes into Choices
    text: str  # what the dropdown shows (in its open list, when `short` is the field's)
    note: str = field(default="", compare=False)  # the line under it (a build's description)
    # what the field shows when its list says more (a difficulty: Medium; a map: its base name);
    # "" for the dropdowns that show `text` in both
    short: str = field(default="", compare=False)

    def field_text(self) -> str:
        return self.short or self.text


def items(options: Sequence[Option]) -> list[Item]:
    """ "key  -  its name" (a build: the description under it), or "value  -  its note"."""
    return [
        Item(
            o.value, f"{o.value}  -  {o.title or o.note}" if o.title or o.note else o.value, o.note
        )
        for o in options
    ]


def named(values: Sequence[str], words: Words | None = None) -> list[Item]:
    """A difficulty's or a style's entries: the value in the field, "value  -  its note" in the
    open list (a player's row has room for the value only)."""
    t = words or ui_words("en")
    return [
        replace(item, short=item.value) for item in items([Option(v, t.note(v)) for v in values])
    ]


def lineups_text(group: MapGroup, words: Words | None = None) -> str:
    """The lineups a base map has: "1v1 1v2 1v3 2v2 (+teammate)" (its teammate version)."""
    t = words or ui_words("en")
    return " ".join(
        t("gui_mate_lineup", mode=m) if m in group.mates else m for m in group.lineups()
    )


def map_items(
    groups: Sequence[MapGroup],
    mode: str,
    fallback: str,
    words: Words | None = None,
    teammate: bool = False,
) -> list[Item]:
    """One entry a base map that has `mode` (deviation 352): its file for the lineup (what
    `--map` takes: FearandFaithLE_2v2, the teammate's FearandFaithLE_2v2_teammate), its name in
    the field and with the lineups it has in the open list ("FearandFaithLE — 1v1 1v2 1v3
    2v2"); a test map marked. None: only `fallback` (preflight will say what is missing)."""
    t = words or ui_words("en")
    if not groups:
        missing = t("gui_map_missing", name=fallback)
        return [Item(fallback, missing, short=missing)]
    out = []
    for group in groups:  # the lineup's order: the Simple maps first, the test maps last
        entry = group.file(mode, teammate)
        name = t("gui_map_test", name=group.base) if is_test_map(group.base) else group.base
        text = t("gui_map_group", name=name, lineups=lineups_text(group, t))
        out.append(Item(entry.name if entry else group.base, text, short=name))
    return out


def chip_widths(root: Any, words: Words) -> dict[str, float]:
    """Each race chip's width in points: its race's name in the window's language (bold, as
    the chosen one) beside the emblem; the same in every row, so the rows' chips line up."""
    import tkinter.font as tkfont

    bold = tkfont.Font(root=root, family=FONT, size=9, weight="bold")
    unit = points(root)
    return {r: RaceChip.ICON + 3 + int(bold.measure(words.race(r))) / unit + 6 for r in RACES}


def long_list(box: Any, texts: Sequence[str]) -> None:
    """A dropdown's open list says each entry in full (LauncherWindow.open_list): Tk's list
    shows the variable ttk::combobox::Values(<box>), which it fills with the field's values
    as it opens."""
    with contextlib.suppress(Exception):  # tk.TclError: closed in between
        box.tk.call("set", f"ttk::combobox::Values({box})", tuple(texts))


def build_items(
    race: str,
    vs: str,
    library: Library,
    cfg: Config,
    mode: str = ONE_V_ONE,
    language: str = "en",
) -> list[Item]:
    defaults, configured = cfg.default_builds(), cfg.coach.build
    return items(build_options(race, vs, library, defaults, configured, mode, language))


# the display dropdown's own modes and their words (literal keys: tests/test_languages.py looks
# for every word of config/ui.<language>.yaml in the code); its width in characters
DISPLAY_CHARS = 30
DISPLAY_WORDS = {
    "windowed": "display_windowed",
    "fullscreen": "display_fullscreen",
    "borderless": "display_borderless",
}


def display_items(words: Words | None = None, now: str | None = None) -> list[Item]:
    """How SC2 opens (copilot/display.py): as its own setting, saying what that is `now`
    (windowed | fullscreen | borderless; None: not found, so windowed), then the three."""
    t = words or ui_words("en")
    if now in DISPLAY_WORDS:
        follow = t("display_sc2", now=t(DISPLAY_WORDS[now]))
    else:
        follow = t("display_sc2_unknown")
    return [Item(SC2, follow), *(Item(mode, t(key)) for mode, key in DISPLAY_WORDS.items())]


# the screen dropdown (copilot/screens.py): where SC2 keeps its window, then each monitor; at
# least this wide in characters (else as its longest entry: fitting_chars), and the words for a
# screen's side of the main one (literal keys, as above)
SCREEN_CHARS = 14
SIDE_WORDS = {
    "left": "screen_left",
    "right": "screen_right",
    "above": "screen_above",
    "below": "screen_below",
}


def _side(t: Words, monitor: Monitor, primary: Monitor | None) -> str:
    side = monitor.side(primary)
    return t(SIDE_WORDS[side]) if side else ""


def screen_items(
    words: Words | None = None, found: Sequence[Monitor] = (), sc2_on: Monitor | None = None
) -> list[Item]:
    """Which monitor SC2 opens on (copilot/screens.py): where SC2 keeps its window, saying which
    screen that is when its saved place is on one of `found` (`sc2_on`), then each monitor of
    `found`: the main one with its size (主屏 2880×1800), the others with their side too
    (副屏 2560×1440（左）). No monitors (not Windows): only the first."""  # noqa: RUF002
    t = words or ui_words("en")
    primary = next((m for m in found if m.primary), None)
    if sc2_on is None:
        follow = t("screen_sc2")
    elif sc2_on.primary:
        follow = t("screen_sc2_main")
    else:
        follow = t("screen_sc2_second", side=_side(t, sc2_on, primary))
    entries = [Item(SC2, follow)]
    for monitor in found:
        size = monitor.bounds.size("×")
        if monitor.primary:
            name = t("screen_main", size=size)
        else:
            name = t("screen_second", size=size, side=_side(t, monitor, primary))
        if any(e.text == name for e in entries):  # two alike: Windows' names tell them apart
            name = f"{name} {monitor.device}"
        entries.append(Item(monitor.value, name))
    return entries


def fitting_chars(root: Any, texts: Sequence[str], least: int) -> int:
    """A dropdown's width in characters (the field font's "0"s) that shows the longest of
    `texts` whole, in its field (TkTextFont) and in its list (the theme's FONT): no wider than
    it needs, so the status line beside it keeps its room."""
    import tkinter.font as tkfont

    field = tkfont.nametofont("TkTextFont", root=root)
    listed = tkfont.Font(root=root, family=FONT, size=10)
    zero = max(1, int(field.measure("0")))
    widest = max((max(field.measure(t), listed.measure(t)) for t in texts), default=0)
    return max(least, -(-int(widest) // zero) + 1)


def index_of(entries: Sequence[Item], value: str) -> int:
    return next((i for i, e in enumerate(entries) if e.value == value), 0)


# ---------------------------------------------------------------- the game process


class Running(Protocol):
    """A started game: GameRun, or a fake in tests."""

    run_dir: Path | None
    log_path: Path

    def new_lines(self) -> list[str]: ...

    def poll(self) -> int | None: ...


def console_python(executable: str = sys.executable) -> Path:
    """python.exe next to the pythonw.exe running the window: the game gets a (hidden) console,
    which the voice's PowerShell inherits instead of opening a window of its own."""
    exe = Path(executable)
    console = exe.with_name("python.exe")
    return console if exe.name.lower() == "pythonw.exe" and console.is_file() else exe


class GameRun:
    """`copilot play <argv>` in its own process; its output in `log_path`, read as it comes."""

    def __init__(
        self,
        argv: Sequence[str],
        log_path: Path = GUI_LOG,
        popen: Callable[..., Any] = subprocess.Popen,
        python: Path | None = None,
    ) -> None:
        self.log_path = log_path
        self.run_dir: Path | None = None
        log_path.parent.mkdir(parents=True, exist_ok=True)
        self._log = log_path.open("wb")
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
        self.command = [str(python or console_python()), "-m", "copilot.main", *argv]
        try:
            self.process = popen(
                self.command,
                cwd=str(REPO_ROOT),
                stdin=subprocess.DEVNULL,
                stdout=self._log,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=NO_WINDOW,
            )
        except BaseException:
            self._log.close()
            raise
        self._reader = log_path.open("rb")
        self._partial = b""
        self.code: int | None = None

    def new_lines(self) -> list[str]:
        """The complete lines written since the last call (ANSI colors removed)."""
        if self._reader.closed:
            return []
        data = self._partial + self._reader.read()
        *done, self._partial = data.split(b"\n")
        if self.code is not None and self._partial:  # ended: its last line has no newline
            done.append(self._partial)
            self._partial = b""
        lines = [ANSI.sub("", d.decode("utf-8", errors="replace").rstrip("\r")) for d in done]
        for line in lines:
            self.note(line)
        return lines

    def note(self, line: str) -> None:
        from copilot.runner import RUN_FOLDER_LINE

        if line.startswith(RUN_FOLDER_LINE):
            self.run_dir = Path(line[len(RUN_FOLDER_LINE) :].strip())

    def poll(self) -> int | None:
        """The exit code once the game process has ended (its last lines are then read too:
        call new_lines once more)."""
        if self.code is None:
            self.code = self.process.poll()
            if self.code is not None:
                self._log.close()
        return self.code

    def close(self) -> None:
        self._log.close()
        self._reader.close()


@dataclass(frozen=True)
class PlayerRow:
    """One player's row in a side card (deviation 352): its name, its race chips, and a
    computer's difficulty (with its meter) and style (copilot.launcher.Slot); `remove`: the x
    of a row added with + (`tip`: what it does, or why it cannot); `note`: the teammate's "the
    spotter plays it" in the computer's place (the ally's row)."""

    key: str  # its race chips' key in LauncherWindow.cards
    name: Any  # the name's cell (the ally's: its label or the 2v2 switch)
    label: Any
    race: Any  # a tk.StringVar
    chips: list[RaceChip]
    strip: Any  # the chips' frame
    difficulty: Any = None
    ai_build: Any = None
    meter: LevelMeter | None = None
    remove: Any = None
    tip: Tip | None = None
    note: Any = None

    def slot(self) -> Slot:
        return Slot(self.race.get(), self.difficulty.get(), self.ai_build.get())

    def set_slot(self, slot: Slot) -> None:
        self.race.set(slot.race)
        self.difficulty.set(slot.difficulty)
        self.ai_build.set(slot.ai_build)

    def show(self, shown: bool, computer: bool = True) -> None:
        """Shown or hidden; `computer`: its difficulty and style (else the teammate's note)."""
        machine = [self.difficulty, self.ai_build, self.meter.canvas if self.meter else None]
        for widget, on in (
            *((w, shown) for w in (self.name, self.strip, self.remove)),
            *((w, shown and computer) for w in machine),
            (self.note, shown and not computer),
        ):
            if widget is not None and on:
                widget.grid()
            elif widget is not None:
                widget.grid_remove()


@dataclass(frozen=True)
class Outcome:
    code: int
    headline: str
    summary_path: Path | None  # summary.json, when the game got that far
    details: str  # the summary as `copilot play` prints it


def game_clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def outcome_of(code: int, run_dir: Path | None, language: str = "en") -> Outcome:
    """What the window says when the game process has ended (exit codes: docs/usage.md), in
    `language` (the summary under it is `copilot play`'s, in English)."""
    import json

    from copilot.telemetry.summary import format_summary

    t = ui_words(language)

    path = run_dir / "summary.json" if run_dir is not None else None
    summary: dict[str, Any] | None = None
    if path is not None and path.is_file():
        try:
            summary = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            summary = None
    if summary is not None:
        race = str(summary.get("race") or "?")
        if summary.get("race_requested"):
            race = t("out_random", race=race)
        clock = game_clock(float(summary.get("game_seconds") or 0.0))
        result, error = summary.get("result"), str(summary.get("error") or "")
        if summary.get("ended") == "menu_restart":  # runner.ENDED_MENU_RESTART (deviation 347)
            headline = t("out_menu_restart", race=race, clock=clock)
            return Outcome(code, headline, path, format_summary(summary))
        if result:
            said = t.table.get(f"result_{result}", str(result))
            headline = t("out_result", result=said, race=race, clock=clock)
        elif CLOSED.search(error):  # the SC2 window was closed (or SC2 quit)
            headline = t("out_closed", race=race, clock=clock)
        else:
            headline = t("out_none", race=race, clock=clock)
        if error and not CLOSED.search(error):
            headline += t("out_error", error=error)
        return Outcome(code, headline, path, format_summary(summary))
    keys = {0: "out_ended", 2: "out_config", 3: "out_preflight", 4: "out_busy"}
    headline = t(keys[code]) if code in keys else t("out_code", code=code)
    return Outcome(code, headline, None, "")


# ---------------------------------------------------------------- the window


class LauncherWindow:
    """The widgets and what they do; `start_game` starts a game (GameRun; a fake in tests)."""

    def __init__(
        self,
        root: tk.Tk,
        cfg: Config,
        library: Library,
        *,
        maps_dir: Path | None = None,
        config: Path | None = None,
        last_path: Path = LAST_PATH,
        log_path: Path = GUI_LOG,
        start_game: Callable[[Sequence[str], Path], Running] = GameRun,
        open_path: Callable[[Path], None] | None = None,
        images_dir: Path = IMAGES_DIR,
        cache_dir: Path = CACHE_DIR,
        game_icon: Callable[[], Picture | None] | None = None,
        assists: Catalog | None = None,
        language: str | None = None,
        last: dict[str, Any] | None = None,
        screen: Callable[[Any], tuple[int, int, int, int]] | None = None,
        fetch_emblems: Callable[[Path], Downloaded] | None = None,
        sc2_display: Callable[[], str | None] | None = None,
        monitors: Callable[[], Sequence[Monitor]] | None = None,
        sc2_screen: Callable[[Sequence[Monitor]], Monitor | None] | None = None,
    ) -> None:
        """`images_dir`: Steven's pictures (copilot/images.py); its icon.png is the window's
        icon, else the copilot's drawn from `game_icon`: the StarCraft II icon (default: from
        StarCraft II.exe in the install; copilot/app_icon.py), else a drawn crosshair;
        `fetch_emblems`: what the offer under the race cards runs
        on its worker thread (default: copilot.official_emblems.download, into `images_dir`;
        tests pass their own, never the network); `assists`: the assists of `cfg`
        (default: read from it, copilot/assists.py). `language`: --lang (else the last one,
        else the config's); `last`: start from these choices, not runs/start-last.json (the
        window built again in another language). `screen`: the desktop's free area the window
        must fit (default: work_area, the screen less the taskbar). `sc2_display`: what SC2's
        own display setting is now (default: copilot.display.sc2_setting, Variables.txt);
        `monitors`: the monitors (default: copilot.screens.monitors, Windows' list);
        `sc2_screen`: which of them SC2's own window is on (default:
        copilot.display.sc2_monitor, Variables.txt)."""
        import tkinter as tk
        from tkinter import ttk

        # what builds the window again in another language (switch_language)
        self._made_with: dict[str, Any] = {
            "maps_dir": maps_dir,
            "config": config,
            "last_path": last_path,
            "log_path": log_path,
            "start_game": start_game,
            "open_path": open_path,
            "images_dir": images_dir,
            "cache_dir": cache_dir,
            "game_icon": game_icon,
            "screen": screen,
            "fetch_emblems": fetch_emblems,
            "sc2_display": sc2_display,
            "monitors": monitors,
            "sc2_screen": sc2_screen,
        }
        self.fetch_emblems: Callable[[Path], Downloaded] = fetch_emblems or download_emblems
        self.downloading = False  # the official emblems are being downloaded (worker thread)
        self.download_thread: threading.Thread | None = None
        self._downloads: queue.SimpleQueue[Downloaded | EmblemError] = queue.SimpleQueue()
        self.replaced_by: LauncherWindow | None = None
        self.screen = screen or work_area
        self.fitted = False  # fit_to_screen has placed it (the last step of building it)
        self.log_cut = 0  # the log's lines given up for a short screen (trim_log)
        self.settle_job: Any = None  # settle's after_idle, until it has run

        self.root, self.cfg, self.library = root, cfg, library
        self.images_dir, self.cache_dir = images_dir, cache_dir
        self.maps_dir, self.config, self.last_path, self.log_path = (
            maps_dir,
            config,
            last_path,
            log_path,
        )
        self.start_game = start_game
        self.open_path = open_path or open_in_windows
        self.running: Running | None = None
        self.outcome: Outcome | None = None
        # the status line's word on a build that gave way, and the matchup it was said for
        self.swap_note: tuple[str, tuple[str, str]] | None = None
        self.maps = installed_maps(maps_dir)
        self.atlas = map_atlas(self.maps)  # the maps by base map, each lineup's
        self.map_defaults = map_defaults(cfg)  # each lineup's map when the chosen one has none
        last = last if last is not None else load_last(last_path)
        first = initial_choices(cfg, self.maps, library, last, None, self.atlas, language)
        self.language: str = first.language or cfg.game.language
        t = self.words = ui_words(self.language)
        same = assists is not None and assists.language == self.language
        self.catalog: Catalog = (
            assists if assists is not None and same else catalog(cfg, self.language)
        )
        first = initial_choices(
            cfg, self.maps, library, last, self.catalog, self.atlas, self.language
        )
        # each lineup's computers' styles shown before, this time (the first opponent's first)
        self.mode_styles: dict[str, tuple[str, ...]] = {}
        self.shown_mode = first.mode  # the lineup the rows and the map list show
        # the allies of a 4v4 (no row: not offered yet), kept as they were remembered
        self.kept_allies = first.allies

        root.title(t("gui_title"))
        apply_theme(root)
        u = self.unit = points(root)
        # Tk drops an image nobody refers to: every PhotoImage shown is kept on self
        # the window, the taskbar, the header: images/icon.png, else the copilot's (StarCraft
        # II's own icon, gold, with the headset badge)
        icon = own_icon(images_dir, cache_dir)
        if icon is None:
            game = (game_icon or (lambda: exe_icon(game_exe())))()
            icon = None if game is None else copilot_icon(game)
        if icon is not None:
            self.icons = [photo(tk, icon.square(n)) for n in (256, 64, 32)]
            self.logo: Any = photo(tk, icon.fit(int(Header.LOGO_POINTS * u)))
        else:
            self.icons, self.logo = [window_icon(tk)], None
        root.iconphoto(True, *self.icons)
        self.previews: dict[str, Any] = {}  # map name -> PhotoImage (or None: no preview)
        outer = ttk.Frame(root, padding=(0, 0, 0, int(8 * u)))
        outer.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        outer.columnconfigure(0, weight=1)
        # a window shorter than it asks for (a small screen) takes the room from the tabs, which
        # scroll, and a little from the log; Same as, Start and the buttons keep theirs
        outer.rowconfigure(1, weight=3, minsize=int(TAB_MIN_POINTS * u))
        outer.rowconfigure(5, weight=1, minsize=int(LOG_MIN_POINTS * u))
        pad = int(10 * u)

        header = Header(outer, u, t("gui_title"), t("gui_header"), self.logo)
        header.canvas.grid(row=0, column=0, sticky="ew")

        # two tabs: the game (the players, the coach's opening, the map) and the assists, each a
        # page that scrolls when the screen is too short for it
        self.notebook = ttk.Notebook(outer)
        self.notebook.grid(row=1, column=0, sticky="nsew", padx=pad, pady=(pad, 0))
        game_page = Scrolled(
            self.notebook, follow=True, step=int(WHEEL_POINTS * u), padding=(0, pad, 0, 0)
        )
        self.pages = [game_page]
        body = game_page.inner
        body.columnconfigure(0, weight=1)
        self.notebook.add(game_page.frame, text=t("gui_tab_game"))
        players = ttk.Frame(body)  # the two side cards and the coach's opening, one above another
        players.grid(row=0, column=0, sticky="nsew", padx=(0, pad))
        players.columnconfigure(0, weight=1)
        right = ttk.Frame(body, style="Panel.TFrame", padding=pad)  # the map
        right.grid(row=0, column=1, sticky="nsew")

        # the race chips' pictures (Steven's picture of the race when he has one) or their drawn
        # emblems (the emblems switch on the Assists tab; start-last.json): the pictures unless
        # "drawn" is saved; no picture at all, drawn (the switch greyed)
        self.race_pictures: dict[str, tuple[Any, Any]] = {}
        self.load_race_pictures()
        saved = last.get(EMBLEMS)
        self.emblems_wanted: str = saved if saved in (DRAWN, PICTURES) else PICTURES
        self.emblems = tk.StringVar(value=self.emblems_wanted if self.race_pictures else DRAWN)
        self.race = tk.StringVar(value=first.race)
        self.vs = tk.StringVar(value=first.vs)
        self.mode = tk.StringVar(value=first.mode)  # the lineup the + and x make
        self.teammate = tk.StringVar(value=TEAMMATE if first.teammate else COMPUTER)
        self.cards: dict[str, list[RaceChip]] = {}
        self.cards_enabled = True
        self.inputs: list[Any] = []
        # a dropdown's open list when it says more than its field (str(box) -> each entry's text)
        self.lists: dict[str, list[str]] = {}
        self._language_switch(outer)
        self.difficulties = named(DIFFICULTIES, t)
        self.styles = named(AI_BUILDS, t)
        self.rows: dict[str, PlayerRow] = {}
        self.races: dict[str, Any] = {}  # each row's race (a tk.StringVar), by its chips' key
        self._side_cards(players, first)
        self.builds = build_items(first.race, first.vs, library, cfg, first.mode, self.language)
        self._coach_box(players, first)
        self._map_card(right, first)

        self.inputs.extend(self._assists_tab(first))

        # Start, how SC2 opens and on which screen; under them the command, folded away
        start_row = ttk.Frame(outer, padding=(pad, int(10 * u), pad, 0))
        start_row.grid(row=2, column=0, sticky="ew")
        start_row.columnconfigure(2, weight=1)
        self.start_button: Any = ttk.Button(
            start_row, text=t("gui_start"), style="Start.TButton", command=self.start
        )
        self.start_button.grid(row=0, column=0, sticky="w", padx=(0, int(12 * u)))
        # how SC2 opens (Steven, 2026-12-04), beside Start: SC2's own setting (saying what that
        # is now, from its Variables.txt) or one of three; and on which screen (2026-12-06):
        # where SC2 keeps its window or a monitor. Lower than the button, so the window is no
        # taller (tests/test_gui_assists_layout.py's screen sizes)
        display = ttk.Frame(start_row)
        display.grid(row=0, column=1, sticky="w", padx=(0, int(12 * u)))
        ttk.Label(display, text=t("gui_display"), style="Small.TLabel").grid(
            row=0, column=0, padx=(0, int(6 * u))
        )
        self.display_entries = display_items(t, (sc2_display or sc2_setting)())
        self.display_box = ttk.Combobox(
            display,
            state="readonly",
            width=DISPLAY_CHARS,
            values=[e.text for e in self.display_entries],
        )
        self.display_box.current(index_of(self.display_entries, first.display or SC2))
        self.display_box.grid(row=0, column=1)
        self.display_box.bind("<<ComboboxSelected>>", lambda _e: self.refresh_command())
        self.inputs.append(self.display_box)
        ttk.Label(display, text=t("gui_screen"), style="Small.TLabel").grid(
            row=0, column=2, padx=(int(12 * u), int(6 * u))
        )
        self.monitors = list((monitors or list_monitors)())
        here = (sc2_screen or sc2_monitor)(self.monitors)
        self.screen_entries = screen_items(t, self.monitors, here)
        self.screen_box = ttk.Combobox(
            display,
            state="readonly",
            width=fitting_chars(root, [e.text for e in self.screen_entries], SCREEN_CHARS),
            values=[e.text for e in self.screen_entries],
        )
        # the remembered monitor as it is now (found again if Windows numbered it again); gone:
        # where SC2 keeps its window
        chosen = find_screen(first.screen, self.monitors) if first.screen else None
        self.screen_box.current(index_of(self.screen_entries, chosen.value if chosen else SC2))
        self.screen_box.grid(row=0, column=3)
        self.screen_box.bind("<<ComboboxSelected>>", lambda _e: self.refresh_command())
        self.inputs.append(self.screen_box)
        self.status = tk.StringVar()
        self.status_label = ttk.Label(start_row, textvariable=self.status, style="Status.TLabel")
        self.status_label.grid(row=0, column=2, sticky="ew")
        wrap_to(self.status_label)  # the row's width less Start and the display, screen

        # the same game as a command (Steven, 2026-12-16: folded away): "Command >" opens it
        # with Copy, "Command v" folds it again
        command_row = ttk.Frame(outer, padding=(pad, int(4 * u), pad, 0))
        command_row.grid(row=3, column=0, sticky="ew")
        command_row.columnconfigure(1, weight=1)
        self.command_open = True
        self.command_fold = ttk.Label(command_row, style="Fold.TLabel", cursor="hand2")
        self.command_fold.grid(row=0, column=0, sticky="w", padx=(0, int(8 * u)))
        self.command_fold.bind("<Button-1>", lambda _e: self.fold_command(not self.command_open))
        for event, style in (("<Enter>", "FoldHover.TLabel"), ("<Leave>", "Fold.TLabel")):
            self.command_fold.bind(event, functools.partial(self.hover_fold, style))
        self.command = tk.StringVar()
        self.command_entry = ttk.Entry(command_row, textvariable=self.command, state="readonly")
        self.command_entry.grid(row=0, column=1, sticky="ew")
        self.copy_button = ttk.Button(command_row, text=t("gui_copy"), command=self.copy_command)
        self.copy_button.grid(row=0, column=2, padx=(6, 0))
        self.fold_command(False)

        self.headline = tk.StringVar(value=t("gui_intro"))
        self.headline_label = ttk.Label(outer, textvariable=self.headline, style="Headline.TLabel")
        self.headline_label.grid(
            row=4, column=0, sticky="ew", padx=pad, pady=(int(6 * u), int(4 * u))
        )
        wrap_to(self.headline_label)
        log_frame = ttk.Frame(outer, padding=(pad, 0))
        log_frame.grid(row=5, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log = tk.Text(
            log_frame,
            height=LOG_LINES,
            wrap="word",
            font=("Consolas", 9),
            bg=LOG_BG,
            fg=LOG_FG,
            insertbackground=LOG_FG,
            relief="flat",
            highlightthickness=1,
            highlightbackground=BORDER,
            padx=int(6 * u),
            pady=int(4 * u),
        )
        self.log.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scroll.set, state="disabled")

        actions = ttk.Frame(outer, padding=(pad, int(8 * u), pad, 0))
        actions.grid(row=6, column=0, sticky="ew")
        self.summary_button = ttk.Button(
            actions, text=t("gui_open_summary"), command=self.open_summary, state="disabled"
        )
        self.summary_button.pack(side="left")
        self.folder_button = ttk.Button(
            actions, text=t("gui_open_folder"), command=self.open_folder, state="disabled"
        )
        self.folder_button.pack(side="left", padx=6)
        ttk.Button(actions, text=t("gui_open_log"), command=self.open_log).pack(side="left")

        for var in (self.race, self.vs):  # the matchup: the build list follows it
            var.trace_add("write", lambda *_: self.refresh_builds())
        for key, row in self.rows.items():  # the other players' races
            if key not in (YOU, ENEMY_KEYS[0]):
                row.race.trace_add("write", lambda *_: self.refresh_players())
        for var in self.assist_vars.values():
            var.trace_add("write", lambda *_: self.refresh_command())
        self.show_rows()
        self.refresh_builds()
        # the last game's build, when this matchup's list does not have it (start-last.json)
        offered = [e.value for e in self.builds]
        matchup = (first.race, first.vs)
        swapped = swapped_build(last.get("build"), offered, *matchup, self.language)
        self.say_swapped(swapped, matchup)
        if not self.maps:
            self.status.set(t("gui_no_maps"))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.fit_to_screen()

    def _assists_tab(self, first: Choices) -> list[Any]:
        """The Assists tab: micro and general on the left, macro (the shared ones, then each
        race's own) on the right; one row per assist. Returns its inputs."""
        import tkinter as tk
        from tkinter import ttk

        u, pad = self.unit, int(10 * self.unit)
        # it asks for no height of its own: as tall as the Game tab, the rest scrolls
        page = Scrolled(
            self.notebook, follow=False, step=int(WHEEL_POINTS * u), padding=(0, pad, 0, 0)
        )
        self.pages.append(page)
        tab = page.inner
        tab.columnconfigure(0, weight=1)
        tab.columnconfigure(1, weight=1)
        tab.rowconfigure(0, weight=1)  # both panels as tall as the tab
        self.notebook.add(page.frame, text=self.words("gui_tab_assists"))
        left = ttk.Frame(tab, style="Panel.TFrame", padding=pad)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, pad))
        right = ttk.Frame(tab, style="Panel.TFrame", padding=pad)
        right.grid(row=0, column=1, sticky="nsew")
        for panel in (left, right):  # the spare width after the chat words, not between columns
            panel.columnconfigure(3, weight=1)

        race, saved, t = first.race, dict(first.assists), self.words
        self.assist_vars: dict[str, Any] = {}
        self.assist_labels: dict[str, Any] = {}
        # race -> the widgets of its own section (shown for that race and for random)
        self.race_sections: dict[str, list[Any]] = {}
        # the coach's rows some races have (production_more): (its races, its widgets)
        self.race_rows: list[tuple[tuple[str, ...], list[Any]]] = []
        inputs: list[Any] = []

        def section(parent: Any, row: int, title: str) -> tuple[int, Any]:
            label = ttk.Label(parent, text=title, style="Section.TLabel")
            label.grid(
                row=row, column=0, columnspan=4, sticky="w", pady=(0 if row == 0 else pad, 2)
            )
            return row + 1, label

        def add(parent: Any, row: int, assist: Assist) -> list[Any]:
            value = saved.get(assist.id, assist.default(race))
            # one value per assist, also when two races' own sections both show it
            var = self.assist_vars.setdefault(assist.id, tk.StringVar(value=value))
            name = ttk.Label(parent, text=assist.name(race), style="Panel.TLabel")
            name.grid(row=row, column=0, sticky="w", pady=1)
            self.assist_labels[assist.id] = name
            ident = ttk.Label(parent, text=assist.id, style="Small.TLabel")
            ident.grid(row=row, column=1, sticky="w", padx=(int(6 * u), int(8 * u)))
            segments = ttk.Frame(parent, style="Panel.TFrame")
            segments.grid(row=row, column=2, sticky="w", pady=1)
            for i, choice in enumerate(assist.values):
                button = ttk.Radiobutton(
                    segments,
                    text=choice,
                    value=choice,
                    variable=var,
                    style=f"{choice.capitalize()}.Seg.Toolbutton",
                    takefocus=False,
                )
                button.grid(row=0, column=i, sticky="ew")
                inputs.append(button)
            word = ttk.Label(
                parent, text=f"!{assist.word}" if assist.word else "", style="Small.TLabel"
            )
            word.grid(row=row, column=3, sticky="w", padx=(int(8 * u), 0))
            return [name, ident, segments, word]

        row, _ = section(left, 0, t("gui_micro"))
        for assist in [a for a in self.catalog.shared() if a.kind == MICRO]:
            add(left, row, assist)
            row += 1
        # a dropdown in the window's words: one-key scouting's (2026-12-07, "make this
        # configurable in option page") and how much the Computer gets (2026-12-14)
        self.choice_boxes: dict[str, Any] = {}

        def choice_row(parent: Any, row: int, assist: Assist) -> None:
            value = saved.get(assist.id, assist.default(race))
            var = self.assist_vars.setdefault(assist.id, tk.StringVar(value=value))
            name = ttk.Label(parent, text=assist.name(race), style="Panel.TLabel")
            name.grid(row=row, column=0, sticky="w", pady=1)
            self.assist_labels[assist.id] = name
            ident = ttk.Label(parent, text=assist.id, style="Small.TLabel")
            ident.grid(row=row, column=1, sticky="w", padx=(int(6 * u), int(8 * u)))
            texts = {v: self.choice_text(v, assist.id) for v in assist.values}
            box = ttk.Combobox(parent, state="readonly", width=20, values=list(texts.values()))
            box.set(texts.get(var.get(), var.get()))
            box.bind("<<ComboboxSelected>>", functools.partial(self.choice_picked, box, var, texts))
            var.trace_add("write", functools.partial(self.choice_shown, box, var, texts))
            box.grid(row=row, column=2, columnspan=2, sticky="w", pady=1)
            self.choice_boxes[assist.id] = box
            inputs.append(box)

        row, _ = section(left, row, t("gui_coach_group"))
        # with the coach's: the Computer's reinforcements off / remind / auto (deviation 264),
        # and how much (reinforce_percent) right below
        coach_rows = [
            a
            for a in self.catalog.assists
            if a.kind == GENERAL or a.id in MODED_GENERAL_IDS or a.id in COACH_CHOICE_IDS
        ]
        for assist in coach_rows:
            if assist.id in COACH_CHOICE_IDS:
                choice_row(left, row, assist)
                row += 1
                continue
            widgets = add(left, row, assist)
            if not assist.shared:  # in the coach's section, shown for its races (and random)
                self.race_rows.append((assist.races, widgets))
            row += 1
        # auto_group's numbers (2026-11-29): a dropdown each, offering the free groups only
        self.group_boxes: dict[str, Any] = {}
        row, _ = section(left, row, t("gui_groups"))
        for assist in self.catalog.numbers():
            value = saved.get(assist.id, assist.default(race))
            var = self.assist_vars.setdefault(assist.id, tk.StringVar(value=value))
            name = ttk.Label(left, text=assist.name(race), style="Panel.TLabel")
            name.grid(row=row, column=0, sticky="w", pady=1)
            self.assist_labels[assist.id] = name
            ident = ttk.Label(left, text=assist.id, style="Small.TLabel")
            ident.grid(row=row, column=1, sticky="w", padx=(int(6 * u), int(8 * u)))
            box = ttk.Combobox(
                left, state="readonly", width=6, textvariable=var, values=list(assist.values)
            )
            box.grid(row=row, column=2, sticky="w", pady=1)
            self.group_boxes[assist.id] = box
            inputs.append(box)
            row += 1
        groups_note = ttk.Label(
            left, text=t("gui_groups_note"), style="Small.TLabel", justify="left"
        )
        groups_note.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(2, 0))
        wrap_to(groups_note)
        row += 1
        # one-key scouting (2026-12-07, "make this configurable in option page"): what a scout
        # does after its route and the key, a dropdown each in the window's language
        row, _ = section(left, row, t("gui_scout"))
        for assist in self.catalog.choices():
            if assist.id in COACH_CHOICE_IDS:  # in the coach's block, above
                continue
            choice_row(left, row, assist)
            row += 1
        scout_note = ttk.Label(left, text=t("gui_scout_note"), style="Small.TLabel", justify="left")
        scout_note.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(2, 0))
        wrap_to(scout_note)
        row += 1
        note = ttk.Label(left, text=t("gui_assists_note"), style="Small.TLabel", justify="left")
        note.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(pad, 0))
        wrap_to(note)
        self.reset_button = ttk.Button(left, text=t("gui_reset"), command=self.reset_assists)
        self.reset_button.grid(
            row=row + 1, column=0, columnspan=4, sticky="w", pady=(int(6 * u), 0)
        )
        inputs.append(self.reset_button)

        row, _ = section(right, 0, t("gui_macro"))
        for assist in [
            a for a in self.catalog.shared() if a.kind == MACRO and a.id not in MODED_GENERAL_IDS
        ]:
            add(right, row, assist)
            row += 1
        for own_race in RACE_NAMES:
            own = [a for a in self.catalog.own(own_race) if a.kind != GENERAL]
            if not own:
                continue
            row, label = section(right, row, t("gui_race_only", race=t.race(own_race).upper()))
            widgets = [label]
            for assist in own:
                widgets += add(right, row, assist)
                row += 1
            self.race_sections[own_race] = widgets
        self._emblems_switch(right, row)
        return inputs

    # ------------------------------------------------------------ the Game tab (deviation 352)

    def _side_cards(self, parent: Any, first: Choices) -> None:
        """OUR SIDE (blue) and the ENEMY SIDE, the computers (red): a row each player, made for
        the most players a lineup has (shown as the lineup has them, every row keeping its
        choices); + in a card's title, x on each row added with it."""
        import tkinter as tk
        from tkinter import ttk

        u, t, pad = self.unit, self.words, int(10 * self.unit)
        self.chip_widths = chip_widths(self.root, t)
        self.side_cards: dict[str, Any] = {}
        self.add_buttons: dict[str, Any] = {}
        self.add_tips: dict[str, Tip] = {}
        sides = (
            (OURS_SIDE, t("gui_side_ours"), "Ours.TLabel", OURS),
            (ENEMY_SIDE, t("gui_side_enemy"), "Enemy.TLabel", ENEMY),
        )
        for i, (side, title, style, color) in enumerate(sides):
            card = ttk.Frame(parent, style="Panel.TFrame")
            card.grid(row=i, column=0, sticky="ew", pady=(0 if i == 0 else int(6 * u), 0))
            card.columnconfigure(1, weight=1)
            tk.Frame(card, background=color, width=max(2, int(3 * u))).grid(
                row=0, column=0, sticky="ns"
            )
            inner = ttk.Frame(card, style="Panel.TFrame", padding=(pad, int(6 * u), int(6 * u)))
            inner.grid(row=0, column=1, sticky="nsew")
            inner.columnconfigure(SPARE, weight=1)
            ttk.Label(inner, text=title, style=style).grid(
                row=0, column=NAME, columnspan=2, sticky="w", pady=(0, int(2 * u))
            )
            if side == ENEMY_SIDE:  # the computers' columns
                for column, word in ((LEVEL, "gui_difficulty"), (STYLE, "gui_style")):
                    ttk.Label(inner, text=t(word), style="Small.TLabel").grid(
                        row=0, column=column, sticky="sw", padx=(int(6 * u), 0)
                    )
            # our side's + opens a menu of the kinds of ally (deviation 353), the Tab key reaches
            # it; the enemies' adds a Computer at once
            ours = side == OURS_SIDE
            add = ttk.Button(
                inner,
                text=t("gui_add"),
                width=0,  # its text's width (the theme's buttons are 11 characters at least)
                style="Add.TButton",
                takefocus=ours,
                command=self.open_ally_menu if ours else functools.partial(self.add_player, side),
            )
            # over the style column too (the words over it at its left): the x column as narrow
            # as an x
            add.grid(row=0, column=STYLE, columnspan=3, sticky="e", pady=(0, int(2 * u)))
            self.add_buttons[side], self.add_tips[side] = add, Tip(add)
            self.side_cards[side] = inner
        ours_add = self.add_buttons[OURS_SIDE]
        self.ally_menu = PopMenu(ours_add, u)
        for key in ("<Return>", "<KP_Enter>", "<Down>"):  # Space presses it, as any button
            ours_add.bind(key, lambda _e: self.open_ally_menu())
        ours, theirs = self.side_cards[OURS_SIDE], self.side_cards[ENEMY_SIDE]
        self._player_row(ours, 1, YOU, t("gui_you"), self.race)
        ally = self._player_row(ours, 2, ALLY, t("your_teammate"), None, first.allies[0])
        # a 3v3's second ally: always a Computer (deviation 357)
        self._player_row(ours, 3, ALLY2, t("gui_kind_computer"), None, first.allies[1])
        # 2v2: who the ally is, in its name's place (deviation 346): the Computer or our teammate
        # (greyed when no 2v2 map has its teammate version)
        self.teammate_frame = ttk.Frame(ally.name, style="Panel.TFrame")
        self.teammate_frame.grid(row=0, column=0, sticky="w")
        self.teammate_buttons: dict[str, Any] = {}
        for i, (value, key) in enumerate(
            ((COMPUTER, "gui_ally_computer"), (TEAMMATE, "gui_ally_teammate"))
        ):
            button = ttk.Radiobutton(
                self.teammate_frame,
                text=t(key),
                value=value,
                variable=self.teammate,
                style="Mode.Seg.Toolbutton",
                takefocus=False,
                command=self.refresh_teammate,
            )
            button.grid(row=0, column=i, sticky="ew")
            self.teammate_buttons[value] = button
        self.teammate_tip = Tip(self.teammate_buttons[TEAMMATE])
        first_enemy = Slot(first.vs, first.difficulty, first.ai_build)
        for i, key in enumerate(ENEMY_KEYS):
            slot = first_enemy if i == 0 else first.more_opponents[i - 1]
            var = self.vs if i == 0 else None
            self._player_row(theirs, i + 1, key, t("opponent", n=i + 1), var, slot)
        # how the lineup's maps place the players (refresh_map), under the enemies' rows
        self.lineup_note = ttk.Label(theirs, style="Small.TLabel")
        self.lineup_note.grid(
            row=len(ENEMY_KEYS) + 1, column=NAME, columnspan=REMOVE + 1, sticky="ew", pady=(2, 0)
        )
        wrap_to(self.lineup_note)
        enemy = self.rows[ENEMY_KEYS[0]]  # the first: the 1v1's computer, the build's matchup
        self.difficulty, self.style, self.meter = enemy.difficulty, enemy.ai_build, enemy.meter
        # every row's name as wide as the widest (the ally's switch too) with the gap after it
        # (_player_row's padx, outside the cell): the two cards' columns line up in a 2v2 too
        self.root.update_idletasks()
        widest = max(int(row.name.winfo_reqwidth()) for row in self.rows.values())
        for card in (ours, theirs):
            card.columnconfigure(NAME, minsize=widest + int(6 * u))

    def _player_row(
        self,
        parent: Any,
        row: int,
        key: str,
        name: str,
        var: Any = None,
        slot: Slot | None = None,
    ) -> PlayerRow:
        """A player's row: its name, race chips on `var` (None: a new one, on `slot`'s race),
        and with a `slot` a computer's difficulty, meter and style; every row but yours and the
        first enemy's has a x (added with +)."""
        import tkinter as tk
        from tkinter import ttk

        u, t, gap = self.unit, self.words, int(6 * self.unit)  # _side_cards' name minsize too
        var = var if var is not None else tk.StringVar(value=slot.race if slot else RANDOM)
        cell = ttk.Frame(parent, style="Panel.TFrame")
        cell.grid(row=row, column=NAME, sticky="w", padx=(0, gap))
        label = ttk.Label(cell, text=name, style="Panel.TLabel")
        label.grid(row=0, column=0, sticky="w")
        strip = ttk.Frame(parent, style="Panel.TFrame")
        strip.grid(row=row, column=CHIPS, sticky="w", pady=int(2 * u))
        chips = []
        for i, race in enumerate(RACES):
            chip = RaceChip(
                strip,
                race,
                u,
                functools.partial(self.pick_race, var),
                self.race_pictures.get(race),
                name=t.race(race),
                width=self.chip_widths[race],
            )
            chip.canvas.grid(row=0, column=i, padx=(0, int(3 * u)))
            chips.append(chip)
        self.cards[key], self.races[key] = chips, var
        level = style = meter = note = remove = tip = None
        if slot is not None:
            level = self._noted_box(parent, self.difficulties, slot.difficulty, LEVEL_CHARS)
            level.grid(row=row, column=LEVEL, sticky="w", padx=(gap, 0))
            meter = LevelMeter(parent, u, METER_CELL)
            meter.canvas.grid(row=row, column=METER, sticky="w", padx=(int(5 * u), 0))
            style = self._noted_box(parent, self.styles, slot.ai_build, STYLE_CHARS)
            style.grid(row=row, column=STYLE, sticky="w", padx=(gap, 0))
        if key == ALLY:  # the teammate's note in the computer's place
            note = ttk.Label(parent, text=t("gui_mate_note"), style="Small.TLabel")
            note.grid(row=row, column=LEVEL, columnspan=3, sticky="w", padx=(gap, 0))
        if key not in (YOU, ENEMY_KEYS[0]):
            remove = ttk.Button(
                parent,
                text="×",
                width=0,  # as narrow as the x
                style="Remove.TButton",
                takefocus=False,
                command=functools.partial(self.remove_player, key),
            )
            remove.grid(row=row, column=REMOVE, sticky="e", padx=(int(4 * u), 0))
            tip = Tip(remove)
        player = PlayerRow(
            key, cell, label, var, chips, strip, level, style, meter, remove, tip, note
        )
        self.rows[key] = player
        return player

    def _noted_box(self, parent: Any, entries: list[Item], value: str, width: int) -> Any:
        """A readonly dropdown of `entries`: each one's short text in the field, its full text
        (with its note) in the open list (open_list)."""
        from tkinter import ttk

        box = ttk.Combobox(
            parent, state="readonly", width=width, values=[e.field_text() for e in entries]
        )
        box.current(index_of(entries, value))
        self.lists[str(box)] = [e.text for e in entries]
        box.configure(postcommand=functools.partial(self.open_list, box))
        box.bind("<<ComboboxSelected>>", lambda _e: self.refresh_command())
        self.inputs.append(box)
        return box

    def open_list(self, box: Any, leftward: bool = False) -> None:
        """A dropdown opening (its postcommand): its list says each entry in full, the field
        only its short text, and is as wide as its longest line (Tk's own list is the field's
        width: the style's postoffset widens it; `leftward`: towards the left, the map's at the
        window's right edge). The lines go in once Tk has filled the list with the field's
        texts (after_idle: Tk updates the idle tasks before it shows the list)."""
        import tkinter.font as tkfont
        from tkinter import ttk

        texts = self.lists.get(str(box))
        if not texts:
            return
        listed = tkfont.Font(root=self.root, family=FONT, size=10)
        need = max(int(listed.measure(text)) for text in texts) + int(14 * self.unit)
        if len(texts) > int(box.cget("height") or 10):  # a scrollbar beside them
            need += int(14 * self.unit)
        extra = max(0, need - int(box.winfo_width()))
        name = f"{'Left' if leftward else 'Right'}{extra}.TCombobox"
        ttk.Style(self.root).configure(name, postoffset=(-extra if leftward else 0, 0, extra, 0))
        box.configure(style=name)
        box.after_idle(functools.partial(long_list, box, texts))

    def _coach_box(self, parent: Any, first: Choices) -> None:
        """The coach's opening in its own box under the players, its description under it."""
        from tkinter import ttk

        u, t, pad = self.unit, self.words, int(10 * self.unit)
        box = ttk.Frame(parent, style="Panel.TFrame", padding=(pad, int(6 * u)))
        box.grid(row=2, column=0, sticky="ew", pady=(int(6 * u), 0))
        box.columnconfigure(1, weight=1)
        ttk.Label(box, text=t("gui_coach_build"), style="Section.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, int(10 * u))
        )
        self.build = ttk.Combobox(
            box, state="readonly", width=BUILD_CHARS, values=[e.text for e in self.builds]
        )
        self.build.current(index_of(self.builds, first.build))
        self.build.grid(row=0, column=1, sticky="ew")
        self.build.bind("<<ComboboxSelected>>", lambda _e: self.refresh_command())
        self.inputs.append(self.build)
        self.build_note = ttk.Label(box, style="Muted.TLabel")
        self.build_note.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(int(4 * u), 0))
        wrap_to(self.build_note)  # as wide as the box

    def _map_card(self, right: Any, first: Choices) -> None:
        """The map: this lineup's base maps, the chosen one's own minimap, the lineups it has,
        its file and start locations, and a line when a + or x moved to another map."""
        import tkinter as tk
        from tkinter import ttk

        u = self.unit
        right.columnconfigure(0, weight=1)
        self.map_heading = ttk.Label(right, style="Section.TLabel")
        self.map_heading.grid(row=0, column=0, sticky="w")
        self.preview_size = int(PREVIEW_POINTS * u)
        self.preview = tk.Canvas(
            right,
            width=self.preview_size,
            height=self.preview_size,
            highlightthickness=0,
            bg=FIELD,
        )
        self.preview.grid(row=1, column=0, pady=(2, int(6 * u)))
        self.map = ttk.Combobox(right, state="readonly", width=MAP_CHARS)
        self.map.configure(postcommand=functools.partial(self.open_list, self.map, True))
        self.map.grid(row=2, column=0, sticky="ew")
        self.map.bind("<<ComboboxSelected>>", lambda _e: self.map_picked())
        self.inputs.append(self.map)
        self.switched = ttk.Label(right, style="Offer.TLabel")  # "Switched to Slowdive: ..."
        self.switched.grid(row=3, column=0, sticky="ew", pady=(int(4 * u), 0))
        wrap_to(self.switched)
        # its name is the dropdown's: the note right under it (the window must fit the screen)
        self.map_note = ttk.Label(right, style="Muted.TLabel")
        self.map_note.grid(row=4, column=0, sticky="ew", pady=(int(4 * u), 0))
        wrap_to(self.map_note)  # as wide as the preview and the dropdown
        self.shown_groups: list[MapGroup] = []
        group = self.atlas.group_of(first.map)
        self.show_maps(group.base if group is not None else None)

    # ------------------------------------------------------------ reading the widgets

    def choices(self) -> Choices:
        """What the window shows; `assists`: every one set apart from its start (every race's:
        remembered as they are; the game gets its own, `game_choices`)."""
        race = self.race.get()
        known = self.catalog.by_id()
        assists = tuple(
            (i, var.get())
            for i, var in self.assist_vars.items()
            if var.get() != known[i].default(race)
        )
        return Choices(
            race=race,
            vs=self.vs.get(),
            difficulty=self.difficulties[max(self.difficulty.current(), 0)].value,
            ai_build=self.styles[max(self.style.current(), 0)].value,
            map=self.map_entries[max(self.map.current(), 0)].value,
            build=self.builds[max(self.build.current(), 0)].value,
            assists=assists,
            mode=self.mode.get(),
            allies=(self.rows[ALLY].slot(), self.rows[ALLY2].slot(), *self.kept_allies[2:]),
            more_opponents=tuple(self.rows[key].slot() for key in ENEMY_KEYS[1:]),
            language=self.language,
            display=self.display_entries[max(self.display_box.current(), 0)].value,
            screen=self.screen_entries[max(self.screen_box.current(), 0)].value,
            teammate=self.teammate.get() == TEAMMATE,
        )

    def game_choices(self) -> Choices:
        """The choices of the game Start plays: only its race's assists that are changed."""
        return self.choices().for_game(self.catalog)

    def argv(self) -> list[str]:
        return self.game_choices().play_argv(self.config)

    def pick_race(self, var: Any, race: str) -> None:
        """A race chip was clicked (nothing while a game runs, nor on a race the player does
        not play: the teammate's Zerg)."""
        if not self.cards_enabled or var.get() == race:
            return
        if var is self.rows[ALLY].race and self.has_teammate() and race not in TEAMMATE_CHOICES:
            return
        var.set(race)  # its trace refreshes the chips (and the builds, for the matchup)

    def refresh_cards(self) -> None:
        """Every row's chips: the chosen race, clickable, its picture or drawn emblem."""
        picture = self.emblems.get() == PICTURES  # a race without one stays drawn either way
        mate = self.has_teammate()
        for key, row in self.rows.items():
            for chip in row.chips:
                plays = not (key == ALLY and mate and chip.race not in TEAMMATE_CHOICES)
                chip.set(chip.race == row.race.get(), self.cards_enabled and plays, picture)

    def refresh_players(self) -> None:
        """Another player's race (not the matchup's): the chips and the command."""
        self.refresh_cards()
        self.refresh_command()

    def switch_emblems(self) -> None:
        """The emblems switch was clicked: every race chip at once, its picture from images/ or
        its drawn emblem, remembered for next time (start-last.json). Nothing without a
        picture (the switch is greyed then)."""
        if not self.race_pictures:
            self.emblems.set(DRAWN)
            return
        chosen = self.emblems.get()
        if chosen != self.emblems_wanted:
            self.emblems_wanted = chosen
            remember(EMBLEMS, chosen, self.last_path)
        self.refresh_cards()

    def load_race_pictures(self) -> None:
        """Each race's picture in images/ fitted to a chip, as it is and faded (a disabled
        chip); a race without one (or with one that cannot be read) is not in race_pictures."""
        import tkinter as tk

        u = self.unit
        box = (int(RaceChip.PICTURE[0] * u), int(RaceChip.PICTURE[1] * u))
        self.race_pictures = {}
        for race in RACES:
            picture = fitted(race_file(race, self.images_dir), *box, cache=self.cache_dir)
            if picture is not None:
                self.race_pictures[race] = (photo(tk, picture), photo(tk, picture.faded(0.6)))

    def open_images(self) -> None:
        """images/ in Explorer (made when it is not there), to put the race pictures in."""
        with contextlib.suppress(OSError):
            self.images_dir.mkdir(parents=True, exist_ok=True)
        if self.images_dir.is_dir():
            self.open_path(self.images_dir)

    # ------------------------------------------------------------ the lineup: + and x

    def teammate_on(self) -> bool:
        """The 2v2 switch is on our teammate (what a 2v2 would be; launcher.MapGroup.file)."""
        return self.teammate.get() == TEAMMATE

    def has_teammate(self) -> bool:
        """Is the ally the copilot's teammate (2v3, 2v4; a 2v2 when chosen)."""
        return ally_kind(self.mode.get(), self.teammate_on()) == TEAMMATE

    def current_base(self) -> str | None:
        """The base map chosen in the list."""
        i = self.map.current()
        return self.shown_groups[i].base if 0 <= i < len(self.shown_groups) else None

    def step(self, ours: int, theirs: int, kind: str | None = None) -> Step:
        """What a + (1) or x (-1) on our side (`ours`) or the enemy's (`theirs`) would do;
        `kind`: who our side's + adds (its menu: config.TEAMMATE or COMPUTER), or who the ally
        an x of a 3v3's leaves is (left_by)."""
        mode, mate, base = self.mode.get(), self.teammate_on(), self.current_base()
        return lineup_step(self.atlas, mode, mate, base, ours, theirs, self.map_defaults, kind)

    def ally_steps(self) -> dict[str, Step]:
        """What our side's + would do with each kind of ally (its menu, deviation 353)."""
        return {kind: self.step(1, 0, kind) for kind in ALLY_KINDS}

    def add_player(self, side: str, kind: str | None = None) -> Step:
        """+ in a side's card: one more player there, on a map that has the lineup (another
        one is said in the map card); our side's: the `kind` of ally its menu picked (None: as
        the 2v2 switch is), which the switch shows from then on. Into a 3v3 (deviation 357)
        the switch shows the first ally's kind: our teammate added beside a Computer ally is
        the first, the Computer moves to the second row."""
        done = self.step(1, 0, kind) if side == OURS_SIDE else self.step(0, 1)
        if done.allowed and self.cards_enabled:
            two = side == OURS_SIDE and allies_in(done.lineup) > 1
            if two and kind == TEAMMATE and self.ally_count() and not self.has_teammate():
                self.rows[ALLY2].set_slot(self.rows[ALLY].slot())
            self.keep_kind(done, done.kind if two else kind)
            self.mode.set(done.lineup)
            self.refresh_mode()
        return done

    def ally_count(self) -> int:
        mode = self.mode.get()
        return allies_in(mode) if mode in TEAM_SIDES else 0

    def left_by(self, key: str) -> str | None:
        """Who the ally an x of row `key` leaves is, in a 3v3 (deviation 357): the other one's
        kind (the second is a Computer); None: one ally or none (the x's lineup decides)."""
        if self.ally_count() < 2 or key not in (ALLY, ALLY2):
            return None
        return COMPUTER if key == ALLY else ally_kind(self.mode.get(), self.teammate_on())

    def remove_player(self, key: str) -> Step:
        """x on a row added with +: the ally, or an enemy after the first; the enemies after it
        move up a row and its choices go to the row the x hides (back with the next +)."""
        ours = key in (ALLY, ALLY2)
        done = self.step(-1, 0, self.left_by(key)) if ours else self.step(0, -1)
        if not (done.allowed and self.cards_enabled):
            return done
        self.mode_styles[self.mode.get()] = self.computer_styles()
        if key == ALLY and self.ally_count() > 1:  # a 3v3's first: the second moves up
            first, second = self.rows[ALLY], self.rows[ALLY2]
            gone = first.slot()
            first.set_slot(second.slot())
            second.set_slot(gone)
        if not ours:
            rows = [self.rows[k] for k in ENEMY_KEYS[1:]]
            slots = [row.slot() for row in rows]
            gone = slots.pop(ENEMY_KEYS.index(key) - 1)
            slots.insert(TEAM_SIDES[self.mode.get()][1] - 2, gone)  # the last shown, hidden now
            for row, slot in zip(rows, slots, strict=True):
                row.set_slot(slot)
        self.keep_kind(done, done.kind if self.ally_count() > 1 else None)
        self.mode.set(done.lineup)
        self.refresh_mode(keep=False)
        return done

    def keep_kind(self, done: Step, picked: str | None = None) -> None:
        """The 2v2 (and 3v3) switch after a step: the kind our side's menu `picked` (into a 2v3
        too: back in a 2v2 the ally is still ours; into or out of a 3v3: its first ally's),
        else the kind of the new lineup's ally where it is yours to choose (a 2v2 left with no
        teammate map: the Computer); else as it was."""
        if picked is None and done.kind is not None and kind_chosen(done.lineup):
            picked = done.kind
        if picked is not None:
            self.teammate.set(picked)

    def open_ally_menu(self) -> None:
        """Our side's + (a click, Space, Enter or Down on it): a small menu of the kinds of
        ally (deviation 353), our teammate (the copilot's: one at most) and a Computer ally,
        each saying what it makes or, greyed, why it cannot; a pick adds that kind. A second
        click on the + closes it."""
        menu, button = self.ally_menu, self.add_buttons[OURS_SIDE]
        if menu.opened or menu.just_closed():
            menu.close()
            return
        if not self.cards_enabled or button.instate(["disabled"]):
            return
        menu.show(self.ally_items())

    def ally_items(self) -> list[MenuItem]:
        """The menu's entries: each kind of ally, what it makes (and the map it moves to) or
        why it cannot."""
        t = self.words
        return [
            MenuItem(
                t(KIND_WORDS[kind]),
                self.kind_note(step, kind),
                step.allowed,
                functools.partial(self.add_player, OURS_SIDE, kind),
            )
            for kind, step in self.ally_steps().items()
        ]

    def kind_note(self, step: Step, kind: str) -> str:
        """A menu entry's note: the lineup it makes (a 1v1's: an enemy more too), and the map
        it moves to; or why it cannot."""
        t = self.words
        if not step.allowed:
            return self.why_text(step, kind)
        note = t("gui_kind_makes_both" if step.both else "gui_kind_makes", mode=step.lineup)
        if step.switch_to is not None:
            mode = self.lineup_name(step.lineup, kind == TEAMMATE)
            base = self.current_base() or ""
            note += "\n" + t("gui_will_switch", map=base, mode=mode, other=step.switch_to)
        return note

    def lineup_name(self, mode: str, mate: bool) -> str:
        """A lineup in a sentence: a 2v2 with our teammate, which plays a map's teammate
        version, as one ("2v2 (+teammate)")."""
        return (
            self.words("gui_mate_lineup", mode=mode) if needs_teammate_version(mode, mate) else mode
        )

    def why_text(self, step: Step, kind: str | None = None) -> str:
        """Why a + or x cannot, in the window's words (`kind`: the ally our side's + adds)."""
        t = self.words
        if step.why == OURS_FULL:
            return t("gui_ours_full")
        if step.why == ONE_TEAMMATE:
            return t("gui_one_teammate")
        if step.why == KIND_REFUSED and kind is not None:
            return t(KIND_REFUSED_WORDS[kind], mode=step.lineup)
        if step.why == NO_MATE_MAP:
            return t("gui_no_mate_maps")
        return t("gui_no_map_for", mode=step.lineup)

    def refresh_mode(self, keep: bool = True) -> None:
        """Another lineup (a + or x, or self.mode set): the map (the chosen base map when it
        has the lineup, else the nearest that has, said in the map card), the rows, the
        computers' styles (the ones shown for it before, else the lineup's in
        game.team_ai_builds: 1v2, 1v3, 2v3, 2v4 Macro; else as they are), the builds.
        `keep`: note the styles of the lineup it leaves (x noted them before its rows moved)."""
        mode = self.mode.get()
        if mode == self.shown_mode:
            return
        if keep:
            self.mode_styles[self.shown_mode] = self.computer_styles()
        self.shown_mode = mode
        self.show_maps(self.current_base(), say=True)
        self.show_rows()
        styles = self.mode_styles.get(mode)
        default = self.cfg.game.team_ai_builds.get(mode)  # 1v2, 1v3, 2v3, 2v4: Macro
        if styles is None and default is not None:
            styles = (default,) * len(ENEMY_KEYS)
        if styles is not None:
            self.show_computer_styles(styles)
        self.refresh_builds()  # a team lineup may have its own default build (and the command)

    def show_maps(self, wanted: str | None, say: bool = False) -> None:
        """This lineup's base maps in the list (a 2v2 with the teammate: those with a teammate
        version), `wanted` chosen when it has the lineup, else the nearest (Atlas.nearest: the
        lineup's game.team_maps, a 1v1's game.map, else its first). `say`: a move to another
        map is said under the list (the + or x that made it)."""
        t, mode, mate = self.words, self.mode.get(), self.teammate_on()
        shown = self.atlas.for_lineup(mode, mate)
        group = self.atlas.nearest(mode, mate, wanted, self.map_defaults.get(mode))
        self.shown_groups = shown
        self.map_entries = map_items(shown, mode, self.cfg.game.map, t, mate)
        self.map.configure(values=[e.field_text() for e in self.map_entries])
        self.lists[str(self.map)] = [e.text for e in self.map_entries]
        self.map.current(next((i for i, g in enumerate(shown) if g is group), 0))
        self.map_heading.configure(text=t("gui_maps_for", mode=mode))
        moved = ""
        if say and wanted is not None and group is not None and group.base != wanted:
            named = self.lineup_name(mode, mate)  # 2v2 (+teammate): the teammate version
            moved = t("gui_switched", map=group.base, old=wanted, mode=named)
        self.say_switched(moved)

    def say_switched(self, text: str) -> None:
        """The map card's line on the last map switch ("" hides it: no room taken)."""
        self.switched.configure(text=text)
        if text:
            self.switched.grid()
        else:
            self.switched.grid_remove()

    def map_picked(self) -> None:
        """A map picked from the list: the last switch's line goes."""
        self.say_switched("")
        self.refresh_command()

    def refresh_teammate(self) -> None:
        """The 2v2 ally switched between the Computer and the copilot's teammate: the maps (the
        teammate's have a teammate version; the chosen one without: the nearest with, said),
        its row, the command."""
        self.show_maps(self.current_base(), say=True)
        self.show_rows()
        self.refresh_command()

    def set_teammate_inputs(self, enabled: bool) -> None:
        """The 2v2 (and 3v3) switch's buttons: the teammate's greyed without a teammate map
        of the lineup (saying so on hover)."""
        mode = self.mode.get()
        mate_maps = self.atlas.playable(mode if kind_chosen(mode) else "2v2", True)
        self.teammate_buttons[COMPUTER].state(["!disabled"] if enabled else ["disabled"])
        on = enabled and mate_maps
        self.teammate_buttons[TEAMMATE].state(["!disabled"] if on else ["disabled"])
        self.teammate_tip.text = "" if mate_maps else self.words("gui_no_mate_maps")

    def computer_styles(self) -> tuple[str, ...]:
        """The enemies' styles shown: the first's (the 1v1 computer's), then the other rows'."""
        return tuple(self.rows[key].ai_build.get() for key in ENEMY_KEYS)

    def show_computer_styles(self, styles: Sequence[str]) -> None:
        for key, style in zip(ENEMY_KEYS, styles, strict=False):
            box = self.rows[key].ai_build
            box.current(index_of(self.styles, style))

    def show_rows(self) -> None:
        """This lineup's rows (the others hidden, keeping their choices), the ally's (who it
        is), and each + and x."""
        ours, theirs = TEAM_SIDES[self.mode.get()]
        self.show_ally(ours > 1)
        self.rows[ALLY2].show(ours > 2)  # a 3v3's second: a Computer (deviation 357)
        for i, key in enumerate(ENEMY_KEYS):
            self.rows[key].show(i < theirs)
        self.refresh_steps()
        self.settle()

    def show_ally(self, shown: bool) -> None:
        """The ally's row says who it is: a 2v2's and 3v3's the Computer | Our teammate switch
        in its name's place (the kind is yours to choose), a 2v3's and 2v4's "our teammate"; the
        teammate's races only (the lineup's own for one it does not play), its note in the
        computer's place."""
        mode, mate, row = self.mode.get(), self.has_teammate(), self.rows[ALLY]
        if kind_chosen(mode):  # 2v2, 3v3: the switch
            self.teammate_frame.grid()
            row.label.grid_remove()
        else:
            self.teammate_frame.grid_remove()
            row.label.grid()
        row.show(shown, computer=not mate)
        if mate and row.race.get() not in TEAMMATE_CHOICES:
            row.race.set(RANDOM)
        self.set_teammate_inputs(self.cards_enabled)
        self.refresh_cards()

    def refresh_steps(self) -> None:
        """Each + and x: what it makes (on hover; our side's +: in its menu), dim when it
        moves to another map, greyed when it cannot (why, on hover) or while a game runs."""
        self.show_ally_add(self.ally_steps())
        self.show_step(
            self.add_buttons[ENEMY_SIDE], self.add_tips[ENEMY_SIDE], self.step(0, 1), True
        )
        for key in (ALLY, ALLY2, *ENEMY_KEYS[1:]):
            row = self.rows[key]
            done = self.step(-1, 0, self.left_by(key)) if key in (ALLY, ALLY2) else self.step(0, -1)
            if row.remove is not None and row.tip is not None:
                self.show_step(row.remove, row.tip, done, False)

    def show_ally_add(self, steps: dict[str, Step]) -> None:
        """Our side's +: it opens its menu while some kind of ally can be added (dim when every
        one that can moves to another map; no hover line: the menu says what each makes);
        greyed when none can, saying why (each kind's reason when they differ)."""
        t = self.words
        button, tip = self.add_buttons[OURS_SIDE], self.add_tips[OURS_SIDE]
        able = [step for step in steps.values() if step.allowed]
        on = self.cards_enabled and bool(able)
        button.state(["!disabled"] if on else ["disabled"])
        dim = bool(able) and all(step.switch_to is not None for step in able)
        button.configure(style="Switch.Add.TButton" if dim else "Add.TButton")
        reasons = {kind: self.why_text(step, kind) for kind, step in steps.items()}
        if able:
            tip.text = ""
        elif len(set(reasons.values())) == 1:
            tip.text = next(iter(reasons.values()))
        else:
            tip.text = "\n".join(
                t("gui_kind_why", kind=t(KIND_WORDS[kind]), why=why)
                for kind, why in reasons.items()
            )
        if not on:
            self.ally_menu.close()

    def show_step(self, button: Any, tip: Tip, done: Step, add: bool) -> None:
        t = self.words
        if done.why:
            tip.text = self.why_text(done)
        elif done.switch_to is not None:
            base, mode = (
                self.current_base() or "",
                self.lineup_name(done.lineup, done.kind == TEAMMATE),
            )
            tip.text = t("gui_will_switch", map=base, mode=mode, other=done.switch_to)
        elif done.both:  # a 1v1's + on our side: an enemy too (an x: one fewer)
            tip.text = t("gui_add_both" if add else "gui_remove_both", mode=done.lineup)
        else:
            tip.text = t("gui_add_tip" if add else "gui_remove_tip", mode=done.lineup)
        # the ally's kind changes with the lineup (a 2v2's Computer in a 2v3: our teammate); not
        # an x of one of a 3v3's two (the other stays as it is) or a + into one (the menu says)
        now = ally_kind(self.mode.get(), self.teammate_on())
        one = (
            self.ally_count() < 2 and allies_in(done.lineup) < 2
            if done.lineup in TEAM_SIDES
            else True
        )
        if one and done.allowed and done.kind is not None and now is not None and done.kind != now:
            tip.text += t(KIND_BECOMES[done.kind])
        on = self.cards_enabled and done.allowed
        button.state(["!disabled"] if on else ["disabled"])
        if add:
            button.configure(style="Switch.Add.TButton" if done.switch_to else "Add.TButton")

    def fold_command(self, opened: bool) -> None:
        """The command line under Start: folded ("Command >") or open with Copy."""
        self.command_open = opened
        self.command_fold.configure(text=f"{self.words('gui_command')} {'▾' if opened else '▸'}")
        for widget in (self.command_entry, self.copy_button):
            if opened:
                widget.grid()
            else:
                widget.grid_remove()
        self.settle()

    def hover_fold(self, style: str, _event: object = None) -> None:
        self.command_fold.configure(style=style)

    def frame_room(self) -> tuple[int, int]:
        """Pixels the title bar and borders add around the window (across, down)."""
        return int(FRAME_ACROSS_POINTS * self.unit), int(FRAME_DOWN_POINTS * self.unit)

    def size_log(self) -> None:
        """The log's lines, less `log_cut` (a short screen), never under LOG_MIN_LINES."""
        self.log.configure(height=max(LOG_MIN_LINES, LOG_LINES - self.log_cut))

    def fit_to_screen(self) -> None:
        """Never taller or wider than the desktop's free area (the screen less the taskbar):
        Tk keeps the window within wm maxsize, the log gives up lines first (trim_log, once
        the window is shown and its text wrapped as it will be), and the tabs scroll in what
        is left. Placed inside that area, centred across (2026-11-30: at 200% on a 1800-pixel
        screen the window asked for 2713 pixels and Windows cut off Same as, Start and the
        log)."""
        root = self.root
        root.update_idletasks()
        size = (root.winfo_reqwidth(), root.winfo_reqheight())
        most_w, most_h, x, y = placement(size, self.screen(root), self.frame_room())
        root.maxsize(most_w, most_h)
        root.geometry(f"+{x}+{y}")
        self.fitted = True
        if root.winfo_ismapped():  # built again in another language: shown already
            root.after_idle(self.trim_log)
        else:
            root.bind("<Map>", self.on_map, add="+")

    def on_map(self, event: Any) -> None:
        """Shown: trim the log once the window's text has wrapped (its events go first)."""
        if event.widget is self.root and self.log_cut == 0 and self.replaced_by is None:
            self.root.after_idle(self.trim_log)

    def trim_log(self) -> None:
        """Lines off the log while the window would be taller than it may be (wm maxsize),
        so the tabs keep that room; down to LOG_MIN_LINES."""
        import tkinter.font as tkfont

        root = self.root
        if self.replaced_by is not None or not self.log.winfo_exists():
            return
        root.update_idletasks()
        over = int(root.winfo_reqheight()) - int(root.wm_maxsize()[1])
        if over <= 0:
            return
        line = max(1, int(tkfont.Font(font=self.log.cget("font")).metrics("linespace")))
        self.log_cut = min(LOG_LINES - LOG_MIN_LINES, self.log_cut + -(-over // line))
        self.size_log()

    def settle(self) -> None:
        """Rows shown or hidden, the command opened or folded: once the window has laid itself
        out again (its wrapped notes too, at idle), the log takes back its lines or gives some
        up (trim_log) and the window stays on the screen."""
        if self.fitted and self.settle_job is None:
            self.settle_job = self.root.after_idle(self._settle)

    def _settle(self) -> None:
        self.settle_job = None
        if self.replaced_by is not None or not self.log.winfo_exists():
            return
        self.root.update_idletasks()  # the wrapped labels' new widths, then their heights
        self.log_cut = 0
        self.size_log()
        self.trim_log()
        self.keep_on_screen()

    def keep_on_screen(self) -> None:
        """Moved up when it grew past the bottom of the free area."""
        root = self.root
        root.update_idletasks()
        _, top, _, height = self.screen(root)
        tall = min(root.winfo_reqheight(), int(root.wm_maxsize()[1]))
        where = re.match(r"\d+x\d+\+(-?\d+)\+(-?\d+)", root.wm_geometry())
        if where is None:
            return
        x, y = int(where.group(1)), int(where.group(2))
        bottom = top + height - self.frame_room()[1]
        if y + tall > bottom:
            root.geometry(f"+{x}+{max(top, bottom - tall)}")

    def refresh_builds(self) -> None:
        """The build list follows the matchup; the chosen build stays when it is still offered."""
        current = self.builds[max(self.build.current(), 0)].value
        race, vs = self.race.get(), self.vs.get()
        self.builds = build_items(race, vs, self.library, self.cfg, self.mode.get(), self.language)
        self.build.configure(values=[e.text for e in self.builds])
        self.build.current(index_of(self.builds, current))
        offered = [e.value for e in self.builds]
        self.say_swapped(swapped_build(current, offered, race, vs, self.language), (race, vs))
        self.refresh_cards()
        self.refresh_command()

    def say_swapped(self, note: str | None, matchup: tuple[str, str]) -> None:
        """The status line says why the chosen build gave way to the matchup's (a 1v1 lists only
        the builds meant for the opponent), until the races change again."""
        if note:
            self.status.set(note)
            self.swap_note = (note, matchup)
        elif self.swap_note is not None and matchup != self.swap_note[1]:
            if self.status.get() == self.swap_note[0]:
                self.status.set("")
            self.swap_note = None

    def refresh_command(self) -> None:
        build = self.builds[max(self.build.current(), 0)]
        self.build_note.configure(text=build.note)
        for row in self.rows.values():
            if row.meter is not None:
                row.meter.set(max(row.difficulty.current(), 0))
        self.refresh_map()
        self.refresh_steps()  # a + is dim or not by the map chosen
        self.refresh_assists()
        self.command.set(command_line(self.argv()))

    def refresh_assists(self) -> None:
        """The race's names (Zerg's 自动补领主), changed ones in the accent color, the race's own
        sections shown (random: all), and the tab's title with how many are changed."""
        race = self.race.get()
        known = self.catalog.by_id()
        for assist_id, label in self.assist_labels.items():
            assist = known[assist_id]
            changed = self.assist_vars[assist_id].get() != assist.default(race)
            label.configure(
                text=assist.name(race), style="Changed.TLabel" if changed else "Panel.TLabel"
            )
        shown = [((own_race,), widgets) for own_race, widgets in self.race_sections.items()]
        for races, widgets in [*shown, *self.race_rows]:
            for widget in widgets:
                if race in races or race == RANDOM:
                    widget.grid()
                else:
                    widget.grid_remove()
        self.refresh_groups()
        changed = len(self.game_choices().assists)
        t = self.words
        title = t("gui_tab_assists_changed", count=changed) if changed else t("gui_tab_assists")
        self.notebook.tab(ASSISTS_TAB, text=title)

    def refresh_groups(self) -> None:
        """Each group number's dropdown offers the groups the other two do not have (the three
        differ: AutoGroupConfig); none stays offered where it is one."""
        chosen = {i: self.assist_vars[i].get() for i in self.group_boxes}
        for assist_id, box in self.group_boxes.items():
            taken = {v for i, v in chosen.items() if i != assist_id and v != NONE}
            values = self.catalog.by_id()[assist_id].values
            box.configure(values=[v for v in values if v not in taken])

    def choice_text(self, value: str, assist_id: str = "") -> str:
        """A choice in the window's words: 回家 / Go home, 每句都发 / Every line; a key as
        people write it (Ctrl+E); a percent (reinforce_percent) as one: 70%."""
        if value.isdigit():
            return f"{value}%"
        key = CHOICE_WORDS.get(assist_id, {}).get(value)
        return self.words(key) if key else hotkey_label(value)

    def choice_picked(self, box: Any, var: Any, texts: dict[str, str], *_: object) -> None:
        """A choice's dropdown picked: its value into the assist's variable."""
        back = {text: value for value, text in texts.items()}
        var.set(back.get(box.get(), var.get()))

    def choice_shown(self, box: Any, var: Any, texts: dict[str, str], *_: object) -> None:
        """The assist's variable set (reset, restored): its dropdown shows it."""
        box.set(texts.get(var.get(), var.get()))

    def reset_assists(self) -> None:
        """Every assist back to its start for the chosen race (every race's own too)."""
        race = self.race.get()
        for assist in self.catalog.assists:
            self.assist_vars[assist.id].set(assist.default(race))

    def refresh_map(self) -> None:
        """The chosen map's minimap (read once, then kept), the lineups it has, its file for
        this lineup and its start locations."""
        entry = self.map_entries[max(self.map.current(), 0)]
        found = next((m for m in self.maps if m.name == entry.value), None)
        if entry.value not in self.previews:
            self.previews[entry.value] = self._preview_image(
                entry.value, found.path if found else None
            )
        image, preview = self.previews[entry.value]
        starts = preview.start_locations if preview is not None else None
        blank = preview is not None and preview.blank
        c, size = self.preview, self.preview_size
        c.delete("all")
        if image is not None:
            c.create_image(size // 2, size // 2, image=image)
        else:
            c.create_text(size // 2, size // 2, text=self.words("gui_no_preview"), fill=MUTED)
        if blank and not starts:  # a blank test map with nothing to mark: say so
            c.create_text(size // 2, size // 2, text=self.words("gui_no_starts"), fill=MUTED)
        c.create_rectangle(1, 1, size - 1, size - 1, outline=BORDER)
        t, lang, mode = self.words, self.language, self.mode.get()
        group = self.atlas.group_of(entry.value)
        # the lineups it has, then its file for this lineup (what --map names)
        lines = [t("gui_lineups", lineups=lineups_text(group, t))] if group is not None else []
        if found is None:
            lines.append(t("gui_not_installed"))
        else:
            lines.append("/".join(("Maps", *([found.folder] if found.folder else []), found.name)))
        lines.append(players_text(starts, mode != ONE_V_ONE, lang))
        note = "\n".join(lines)
        if blank and preview is not None:
            note += f"\n{blank_text(preview, lang)}"
        if map_file(entry.value, self.images_dir).is_file():
            note += "\n" + t("gui_picture", name=entry.value)
        self.map_note.configure(text=note)
        # how this lineup's maps place the players: under the enemies' rows, where there is
        # room across (the map card is as narrow as its preview)
        lineup = ""
        if mode in ALONE:  # the maps you can hold only (deviation 315)
            lineup = t("alone_maps")
        elif mode != ONE_V_ONE:  # every start pinned at launch (deviation 359)
            lineup = t("pinned_starts")
        self.lineup_note.configure(text=lineup)
        if lineup:
            self.lineup_note.grid()
        else:
            self.lineup_note.grid_remove()

    def _preview_image(self, name: str, path: Path | None) -> tuple[Any, Preview | None]:
        """images/maps/<name>.png when Steven has one, else the map's own minimap, its start
        locations marked when the minimap is blank (a test map); and what was read."""
        import tkinter as tk

        preview = read_preview(path) if path is not None else None
        own = fitted(map_file(name, self.images_dir), self.preview_size, cache=self.cache_dir)
        if own is not None:
            return photo(tk, own), preview
        if preview is None:
            return None, None
        image = preview.fit(self.preview_size)
        if preview.blank:  # the colors of the map's own minimap, not the scaled one's
            image = image.marked()
        return tk.PhotoImage(data=image.ppm(), format="PPM"), preview

    # ------------------------------------------------------------ a game

    def set_inputs(self, enabled: bool) -> None:
        for widget in (*self.inputs, self.start_button):
            widget.state(["!disabled"] if enabled else ["disabled"])  # dropdowns stay readonly
        self.cards_enabled = enabled
        self.set_teammate_inputs(enabled)
        self.refresh_cards()
        self.refresh_steps()  # + and x greyed while a game runs

    def start(self) -> None:
        if self.running is not None:
            return
        save_last(self.choices(), self.last_path)  # every race's assists, as they are
        choices = self.game_choices()
        self.clear_log()
        self.outcome = None
        self.summary_button.configure(state="disabled")
        self.folder_button.configure(state="disabled")
        self.headline.set(self.words("starting", game=choices.describe()))
        self.status.set(self.words("gui_sc2_starting"))
        try:
            self.running = self.start_game(self.argv(), self.log_path)
        except OSError as e:
            self.headline.set(self.words("gui_cannot_start", error=e))
            self.status.set("")
            return
        self.set_inputs(False)
        self.root.after(POLL_MS, self.tick)

    def tick(self) -> None:
        """Every POLL_MS while a game runs: new output, then whether it has ended."""
        run = self.running
        if run is None:
            return
        code = run.poll()
        lines = run.new_lines()  # after poll: an ended game's last lines too
        self.append([tidy(line) for line in lines])
        said = [line for line in lines if line.startswith("[copilot]")]
        if said:
            self.status.set(said[-1])
        if code is None:
            self.root.after(POLL_MS, self.tick)
            return
        self.finish(code)

    def finish(self, code: int) -> None:
        run, self.running = self.running, None
        close = getattr(run, "close", None)
        if close is not None:
            close()
        self.outcome = outcome_of(code, run.run_dir if run is not None else None, self.language)
        self.headline.set(self.outcome.headline)
        self.status.set(self.words("gui_next_game") if code in (0, 1) else "")
        first = self.outcome.details.splitlines()[:1]
        if first and first[0] not in self.log_text():  # `copilot play` printed it already
            self.append(["", *self.outcome.details.splitlines()])
        if self.outcome.summary_path is not None:
            self.summary_button.configure(state="normal")
            self.folder_button.configure(state="normal")
        self.set_inputs(True)

    # ------------------------------------------------------------ the log and the buttons

    def append(self, lines: Sequence[str]) -> None:
        if not lines:
            return
        self.log.configure(state="normal")
        self.log.insert("end", "\n".join(lines) + "\n")
        extra = int(self.log.index("end-1c").split(".")[0]) - LOG_LINES
        if extra > 0:
            self.log.delete("1.0", f"{extra + 1}.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def clear_log(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def log_text(self) -> str:
        return str(self.log.get("1.0", "end-1c"))

    def copy_command(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self.command.get())
        self.status.set(self.words("gui_copied"))

    def open_summary(self) -> None:
        if self.outcome is not None and self.outcome.summary_path is not None:
            self.open_path(self.outcome.summary_path)

    def open_folder(self) -> None:
        if self.outcome is not None and self.outcome.summary_path is not None:
            self.open_path(self.outcome.summary_path.parent)

    def open_log(self) -> None:
        if self.log_path.is_file():
            self.open_path(self.log_path)

    def close(self) -> None:
        if self.running is not None:
            from tkinter import messagebox

            t = self.words
            if not messagebox.askokcancel(t("gui_title"), t("gui_close_running"), parent=self.root):
                return
        self.root.destroy()

    # ------------------------------------------------------------ the race cards' emblems

    def _emblems_switch(self, panel: Any, row: int) -> None:
        """RACE EMBLEMS  drawn | pictures, the last section of the Assists tab's right panel
        (Steven, 2026-12-03: "种族卡片上的图案一键切换"; off the Game tab since 2026-12-16,
        deviation 352): every race chip of the Game tab at once. Greyed when images/ has no
        race picture, and a small line under it says which files to put there; a click on it
        opens the folder. Above that line, the offer to download the official emblems
        (_emblems_offer). Not one of the inputs: it may switch while a game runs."""
        from tkinter import ttk

        u, t, pad = self.unit, self.words, int(10 * self.unit)
        frame = ttk.Frame(panel, style="Panel.TFrame")
        frame.grid(row=row, column=0, columnspan=4, sticky="w", pady=(pad, 2))
        ttk.Label(frame, text=t("gui_emblems"), style="Section.TLabel").grid(
            row=0, column=0, padx=(0, int(10 * u))
        )
        self.emblems_buttons: dict[str, Any] = {}
        for i, (value, word) in enumerate(
            ((DRAWN, "gui_emblems_drawn"), (PICTURES, "gui_emblems_pictures"))
        ):
            button = ttk.Radiobutton(
                frame,
                text=t(word),
                value=value,
                variable=self.emblems,
                style="Mode.Seg.Toolbutton",
                takefocus=False,
                command=self.switch_emblems,
            )
            button.grid(row=0, column=i + 1, sticky="ew")
            if not self.race_pictures:
                button.state(["disabled"])
            self.emblems_buttons[value] = button
        self._emblems_offer(panel, row + 1)

    def _emblems_offer(self, panel: Any, row: int) -> None:
        """Under the emblems switch, while images/ lacks a Terran, Protoss or Zerg picture:
        "Download the official emblems from Blizzard's site" (Steven, 2026-12-04), in the
        accent color; and with no race picture at all, the line naming the four files, which
        opens the folder. Nothing when all three are there (random has no official emblem)."""
        from tkinter import ttk

        u, t = self.unit, self.words
        self.emblems_hint: Any = None
        self.offer_link: Any = None
        self.offer_done = False  # downloaded: the line says what was saved
        offer = any(race not in self.race_pictures for race in OFFICIAL_RACES)
        if not offer:
            return
        box = ttk.Frame(panel, style="Panel.TFrame")  # the panel's width
        box.grid(row=row, column=0, columnspan=4, sticky="ew", pady=(int(4 * u), int(2 * u)))
        box.columnconfigure(0, weight=1)
        link = ttk.Label(box, text=t("gui_official_offer"), style="Offer.TLabel", cursor="hand2")
        link.grid(row=0, column=0, sticky="ew")
        link.bind("<Button-1>", lambda _e: self.offer_emblems())
        link.bind("<Enter>", lambda _e: self._hover_offer(True))
        link.bind("<Leave>", lambda _e: self._hover_offer(False))
        wrap_to(link)
        self.offer_link = link
        if self.race_pictures:
            return
        hint = ttk.Label(box, text=t("gui_emblems_hint"), style="Small.TLabel", cursor="hand2")
        hint.grid(row=1, column=0, sticky="ew", pady=(int(2 * u), 0))
        hint.bind("<Button-1>", lambda _e: self.open_images())
        hint.bind("<Enter>", lambda _e: hint.configure(style="Link.TLabel"))
        hint.bind("<Leave>", lambda _e: hint.configure(style="Small.TLabel"))
        wrap_to(hint)
        self.emblems_hint = hint

    def _hover_offer(self, on: bool) -> None:
        if self.offer_link is not None and not (self.downloading or self.offer_done):
            self.offer_link.configure(style="Link.TLabel" if on else "Offer.TLabel")

    def offer_emblems(self) -> None:
        """The offer was clicked: the notice with Download / Cancel (ask_to_download); on
        Download, the download on a worker thread (the window keeps answering), its result
        picked up in the Tk loop every POLL_MS (download_tick), as a game's output is."""
        if self.downloading or self.offer_done or self.offer_link is None:
            return
        if not ask_to_download(self.root, self.words, self.images_dir):
            return
        self.downloading = True
        self.offer_link.configure(
            text=self.words("gui_official_downloading"), style="Small.TLabel", cursor="arrow"
        )
        fetch, folder, results = self.fetch_emblems, self.images_dir, self._downloads

        def work() -> None:  # the worker thread: nothing of Tk here
            try:
                results.put(fetch(folder))
            except EmblemError as e:
                results.put(e)
            except Exception as e:  # said in the window, not lost with the thread
                what = f"{type(e).__name__}: {e}"
                results.put(EmblemError("other", what, what))

        # Garbage collected on the worker thread would call Tk from it: a PhotoImage or Variable
        # of a closed window frees itself through Tk, which then waits for this thread (seen in
        # the tests: 1 s each, the worker stuck). Collected here, in Tk's own thread, first.
        gc.collect()
        self.download_thread = threading.Thread(target=work, name="official-emblems", daemon=True)
        self.download_thread.start()
        self.root.after(POLL_MS, self.download_tick)

    def download_tick(self) -> None:
        """Every POLL_MS while the emblems download: done, failed, or look again."""
        if not self.downloading:
            return
        try:
            result = self._downloads.get_nowait()
        except queue.Empty:
            self.root.after(POLL_MS, self.download_tick)
            return
        self.downloading = False
        if isinstance(result, EmblemError):
            self.emblems_failed(result)
        else:
            self.emblems_downloaded(result)

    def emblems_downloaded(self, done: Downloaded) -> None:
        """The pictures are in images/: every race chip shows its own at once (no reopening),
        the switch is on pictures and that is remembered; the line says what was saved."""
        self.load_race_pictures()
        for chips in self.cards.values():
            for chip in chips:
                chip.pictures = self.race_pictures.get(chip.race)
        if self.race_pictures:
            for button in self.emblems_buttons.values():
                button.state(["!disabled"])
            self.emblems.set(PICTURES)
            self.emblems_wanted = PICTURES
            remember(EMBLEMS, PICTURES, self.last_path)
            if self.emblems_hint is not None:  # the folder's line: there are pictures now
                self.emblems_hint.grid_remove()  # hidden, not destroyed
                self.emblems_hint = None
        self.offer_done = True
        names = ", ".join(path.name for path in done.written)
        text = (
            self.words("gui_official_done", files=names)
            if names
            else self.words("gui_official_kept")
        )
        if self.offer_link is not None:
            self.offer_link.configure(text=text, style="Small.TLabel", cursor="arrow")
        self.refresh_cards()

    def emblems_failed(self, error: EmblemError) -> None:
        """Not downloaded: the offer as it was (to try again), and a message saying why that
        offers Blizzard's page in the browser."""
        from tkinter import messagebox

        t = self.words
        if self.offer_link is not None:
            self.offer_link.configure(
                text=t("gui_official_offer"), style="Offer.TLabel", cursor="hand2"
            )
        reason = t(FAILURE_WORDS.get(error.kind, "gui_official_other"), error=error.detail)
        text = t("gui_official_failed", reason=reason)
        if messagebox.askyesno(t("gui_title"), text, parent=self.root, icon="warning"):
            webbrowser.open_new_tab(OFFICIAL_PAGE)  # the user's own browser

    # ------------------------------------------------------------ the language

    def _language_switch(self, outer: Any) -> None:
        """中文 | English, at the right of the tabs; a click builds the window again."""
        import tkinter as tk
        from tkinter import ttk

        u = self.unit
        frame = ttk.Frame(outer)
        frame.place(in_=self.notebook, relx=1.0, x=0, y=0, anchor="ne")
        ttk.Label(frame, text=self.words("gui_language"), style="Small.TLabel").grid(
            row=0, column=0, padx=(0, int(6 * u))
        )
        self.language_var = tk.StringVar(value=self.language)
        self.language_buttons: dict[str, Any] = {}
        for i, (language, text) in enumerate(LANGUAGE_BUTTONS):
            button = ttk.Radiobutton(
                frame,
                text=text,
                value=language,
                variable=self.language_var,
                style="Mode.Seg.Toolbutton",
                takefocus=False,
                command=self.switch_language,
            )
            button.grid(row=0, column=i + 1, sticky="ew")
            self.language_buttons[language] = button
            self.inputs.append(button)  # not while a game runs

    def switch_language(self) -> LauncherWindow:
        """The window in the language chosen: remembered at once, built again with what is
        chosen now (not yet played: the last game stays the last game). This window, when
        the language did not change, a game runs or the emblems are downloading."""
        language = self.language_var.get()
        if language == self.language or self.running is not None or self.downloading:
            self.language_var.set(self.language)
            return self
        remember_language(language, self.last_path)
        now = {**saved_form(self.choices()), EMBLEMS: self.emblems_wanted}
        for child in self.root.winfo_children():
            child.destroy()
        window = LauncherWindow(
            self.root, self.cfg, self.library, language=language, last=now, **self._made_with
        )
        self.replaced_by = window
        return window


def placement(
    size: tuple[int, int], area: tuple[int, int, int, int], frame: tuple[int, int]
) -> tuple[int, int, int, int]:
    """(most width, most height, x, y) of a window asking for `size` (inside its frame) on a
    desktop whose free area is `area` (left, top, width, height); `frame`: what the title bar
    and borders add (across, down). Never wider or taller than the area with its frame on;
    centred across, a third of the spare height above it (room to grow for a team game)."""
    left, top, width, height = area
    most_w, most_h = max(1, width - frame[0]), max(1, height - frame[1])
    w, h = min(size[0], most_w), min(size[1], most_h)
    return most_w, most_h, left + (most_w - w) // 2, top + (most_h - h) // 3


def work_area(root: Any) -> tuple[int, int, int, int]:
    """The desktop's free area (left, top, width, height) in pixels: Windows' work area (the
    primary screen less the taskbar), else the whole screen. Pixels as Tk counts them: the
    window is DPI aware (dpi_aware), so both are the screen's own pixels."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
    return 0, 0, int(root.winfo_screenwidth()), int(root.winfo_screenheight())


def wrap_to(label: Any) -> None:
    """Wrap `label`'s text at its own width, as wide as its grid cell makes it (gridded
    sticky "ew" in a cell that other widgets or the window make wide). The label asks for one
    character's width, never its text's, so no width in the window depends on its text and
    its wrapping changes only its height (2026-12-08: the window jittered, at last not
    responding: the status line, the headline and the notes asked for the width they wrapped
    at plus the label's margins, which widened what they wrapped to, so that wrapped them
    wider, and with Steven's long build_swapped status the window's width went round in
    circles). It starts at WRAP_START, until it is laid out."""
    label.configure(width=1, wraplength=WRAP_START)

    def follow(event: Any) -> None:
        width = max(int(event.width) - WRAP_MARGIN, WRAP_LEAST)
        if str(width) != str(label.cget("wraplength")):
            label.configure(wraplength=width)

    label.bind("<Configure>", follow, add="+")


def open_in_windows(path: Path) -> None:
    """A folder in Explorer; a text file (summary.json, the log) in Notepad, which every
    Windows has (a .json file may have no program set)."""
    if path.is_dir():
        os.startfile(path)  # type: ignore[attr-defined]  # Windows only
    else:
        subprocess.Popen(["notepad.exe", str(path)], creationflags=NO_WINDOW)


# ---------------------------------------------------------------- the official emblems


class DownloadDialog:
    """Asked before the official emblems are downloaded: the notice (Blizzard's art and
    trademarks, from their site, kept in `folder` for your own use; config/ui.*.yaml
    official_notice, the command line's too) and Download / Cancel. Enter downloads, Escape
    and the close box cancel. `answer`: True once Download was pressed."""

    def __init__(self, root: Any, words: Words, folder: Path) -> None:
        import tkinter as tk
        from tkinter import ttk

        self.answer = False
        top = self.top = tk.Toplevel(root)
        top.withdraw()  # shown by show(), in its place
        top.title(words("gui_official_title"))
        top.configure(background=BG)
        top.resizable(False, False)
        u = points(top)
        frame = ttk.Frame(top, style="Panel.TFrame", padding=int(14 * u))
        frame.grid(sticky="nsew")
        ttk.Label(frame, text=words("gui_official_title"), style="Title.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        self.notice = ttk.Label(
            frame,
            text=words("official_notice", site=OFFICIAL_PAGE, folder=folder),
            style="Panel.TLabel",
            wraplength=int(340 * u),
            justify="left",
        )
        self.notice.grid(row=1, column=0, sticky="w", pady=(int(8 * u), int(14 * u)))
        buttons = ttk.Frame(frame, style="Panel.TFrame")
        buttons.grid(row=2, column=0, sticky="e")
        self.download_button = ttk.Button(
            buttons, text=words("gui_official_download"), command=self.download
        )
        self.download_button.grid(row=0, column=0, padx=(0, int(6 * u)))
        self.cancel_button = ttk.Button(
            buttons, text=words("gui_official_cancel"), command=self.cancel
        )
        self.cancel_button.grid(row=0, column=1)
        top.bind("<Return>", lambda _e: self.download())
        top.bind("<Escape>", lambda _e: self.cancel())
        top.protocol("WM_DELETE_WINDOW", self.cancel)

    def download(self) -> None:
        self.answer = True
        self.top.destroy()

    def cancel(self) -> None:
        self.answer = False
        self.top.destroy()

    def show(self, root: Any) -> None:
        """In front of the window, centred on it, the only one that takes clicks (grab)."""
        top = self.top
        top.transient(root)
        top.update_idletasks()
        width, height = top.winfo_reqwidth(), top.winfo_reqheight()
        x = root.winfo_rootx() + (root.winfo_width() - width) // 2
        y = root.winfo_rooty() + (root.winfo_height() - height) // 3
        top.geometry(f"+{max(0, x)}+{max(0, y)}")
        top.deiconify()
        top.grab_set()
        self.download_button.focus_set()


def ask_to_download(root: Any, words: Words, folder: Path) -> bool:
    """DownloadDialog over the window until it is answered: True for Download. Tests replace
    this function (it waits for a person)."""
    dialog = DownloadDialog(root, words, folder)
    dialog.show(root)
    root.wait_window(dialog.top)
    return dialog.answer


# ---------------------------------------------------------------- starting the window


def show_error(text: str) -> None:
    """A message box: started from the shortcut there is no console to print to."""
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(TITLE, text, parent=root)
        root.destroy()
    except Exception:  # no Tk at all: the error log is all there is
        pass
    log_error(text)


def log_error(text: str) -> None:
    """Add one error to ERROR_LOG with the time (kept: each run of the window adds to it)."""
    from datetime import datetime

    ERROR_LOG.parent.mkdir(parents=True, exist_ok=True)
    with ERROR_LOG.open("a", encoding="utf-8") as fh:
        fh.write(f"---- {datetime.now():%Y-%m-%d %H:%M:%S}\n{text.rstrip()}\n")


def dpi_aware() -> None:
    """Sharp text on a scaled (Retina) display, as IDLE does; harmless where it fails."""
    try:
        import ctypes

        ctypes.OleDLL("shcore").SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def run_gui(cfg: Config, config: Path | None = None, language: str | None = None) -> int:
    import tkinter as tk

    from copilot.coach.library import load_library
    from copilot.preflight import maps_folder

    dpi_aware()
    root = tk.Tk()

    def report(kind: type[BaseException], value: BaseException, tb: Any) -> None:
        text = "".join(traceback.format_exception(kind, value, tb))
        log_error(text)
        from tkinter import messagebox

        words = ui_words(language or cfg.game.language)
        messagebox.showerror(
            TITLE, words("gui_error_details", error=value, log=ERROR_LOG), parent=root
        )

    root.report_callback_exception = report  # type: ignore[method-assign]
    LauncherWindow(
        root, cfg, load_library(), maps_dir=maps_folder(), config=config, language=language
    )
    root.mainloop()
    return 0


# ---------------------------------------------------------------- the desktop shortcut


SHORTCUT_PS = r"""
$dir = if ($env:LNK_DIR) { $env:LNK_DIR } else { [Environment]::GetFolderPath('Desktop') }
$path = Join-Path $dir $env:LNK_NAME
$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($path)
$s.TargetPath = $env:LNK_TARGET
$s.Arguments = $env:LNK_ARGS
$s.WorkingDirectory = $env:LNK_WORKDIR
$s.IconLocation = $env:LNK_ICON
$s.Description = 'SC2 Spotter: choose a game against the computer and play'
$s.Save()
foreach ($name in ($env:LNK_OLD -split '\|')) {
    if (-not $name) { continue }
    $old = Join-Path $dir $name
    if (-not (Test-Path -LiteralPath $old -PathType Leaf)) { continue }
    $o = $shell.CreateShortcut($old)
    if ($o.Arguments -eq $env:LNK_ARGS) {
        Remove-Item -LiteralPath $old
        Write-Output "replaced: $old"
    }
}
Write-Output $path
"""
REPLACED = "replaced: "  # SHORTCUT_PS's line for an old shortcut it removed


@dataclass(frozen=True)
class MadeShortcut:
    """What `copilot gui --shortcut` made: the new shortcut, and the old-named ones of this
    checkout it removed (OLD_SHORTCUT_NAMES)."""

    path: Path
    replaced: tuple[Path, ...] = ()


def uvw_path() -> Path | None:
    home = Path.home() / ".local" / "bin" / "uvw.exe"
    found = home if home.is_file() else shutil.which("uvw")
    return Path(found) if found else None


def shortcut_icon(
    uvw: Path, images_dir: Path = IMAGES_DIR, cache_dir: Path = CACHE_DIR, ico: Path = SHORTCUT_ICO
) -> str:
    """The shortcut's IconLocation: images/icon.png, else the copilot's icon drawn from
    StarCraft II.exe's (copilot/app_icon.py), made into `ico` (a .lnk cannot show a PNG); when
    neither can be had or written, StarCraft II.exe's own icon, else uvw's."""
    game = game_exe()
    picture = own_icon(images_dir, cache_dir)
    if picture is None and game is not None:
        drawn = exe_icon(game)
        picture = None if drawn is None else copilot_icon(drawn)
    if picture is not None:
        with contextlib.suppress(OSError):  # not written: the game's own icon
            return f"{write_ico(picture, ico)},0"
    return f"{game},0" if game is not None else str(uvw)


def shortcut_settings(
    uvw: Path,
    repo: Path = REPO_ROOT,
    *,
    images_dir: Path = IMAGES_DIR,
    cache_dir: Path = CACHE_DIR,
    ico: Path = SHORTCUT_ICO,
) -> dict[str, str]:
    """What the shortcut runs: uv's windowless uvw, this repo's project, pythonw (no console);
    its icon: shortcut_icon."""
    return {
        "LNK_NAME": SHORTCUT_NAME,
        "LNK_TARGET": str(uvw),
        "LNK_ARGS": f'run --directory "{repo}" pythonw -m copilot.main gui',
        "LNK_WORKDIR": str(repo),
        "LNK_ICON": shortcut_icon(uvw, images_dir, cache_dir, ico),
        "LNK_OLD": "|".join(OLD_SHORTCUT_NAMES),
    }


def make_shortcut(
    folder: Path | None = None,
    run: Callable[..., Any] = subprocess.run,
    *,
    images_dir: Path = IMAGES_DIR,
    cache_dir: Path = CACHE_DIR,
    ico: Path = SHORTCUT_ICO,
) -> MadeShortcut:
    """`SC2 Spotter.lnk` on the desktop (or in `folder`). Its icon is images/icon.png when there
    is one, else the copilot's drawn from StarCraft II's (either written to `ico`), else
    StarCraft II's own. An old-named shortcut in the same folder (`SC2 Copilot.lnk`, from before
    the rename) that runs this checkout's window, as this function made it, is removed: the new
    one replaces it. One with other arguments (another checkout, made by hand) is left alone."""
    uvw = uvw_path()
    if uvw is None:
        raise FileNotFoundError("uvw.exe not found in ~/.local/bin or on PATH (it comes with uv)")
    settings = shortcut_settings(uvw, images_dir=images_dir, cache_dir=cache_dir, ico=ico)
    env = {**os.environ, **settings}
    if folder is not None:
        env["LNK_DIR"] = str(folder)
    done = run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SHORTCUT_PS],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        creationflags=NO_WINDOW,
    )
    lines = done.stdout.strip().splitlines()
    replaced = tuple(Path(x[len(REPLACED) :]) for x in lines[:-1] if x.startswith(REPLACED))
    return MadeShortcut(Path(lines[-1]), replaced)
