"""What a game against the computer is made of, for the start window (`copilot gui`,
copilot/gui.py), so nobody has to remember `copilot play`'s flags (Steven, 2026-11-23):

  mode             the lineup: 1v1 | 1v2 | 1v3 | 2v2 | 2v3 | 2v4 | 3v3 (LINEUPS: the
                   window's + and x make them, our side three at most; `--mode 4v4` only on
                   the command line, deviations 352, 357), one only when a map has it
                   (Maps/Teams/Pinned, copilot maps make-team: lineup_step says why not, or the
                   map it moves to).
                   1v2, 1v3: you alone against two or three computers (deviation 302)
  your race        terran | protoss | zerg | random (SC2 picks when the game starts)
  computer race    terran | protoss | zerg | random
  difficulty       burnysc2's Difficulty: VeryEasy ... VeryHard, CheatVision ... CheatInsane
  computer style   burnysc2's AIBuild: RandomBuild, Rush, Timing, Power, Macro, Air
  (team games)     your ally's and each opponent's race, difficulty and style; the first
                   opponent is the 1v1 computer (the build's matchup)
  teammate         2v2: the ally is SC2's Computer or the copilot's teammate (`--teammate`,
                   Protoss unless terran is chosen; only the maps with a teammate version,
                   <map>_2v2_teammate); 2v3, 2v4: always the teammate, Terran unless protoss
                   (deviation 330); 3v3: the first ally is either (<map>_3v3_teammate), the
                   second a Computer (deviation 357). The teammate has only a race: terran,
                   protoss or random (the mode's own); no difficulty or style (deviation 346).
                   The kinds each lineup takes are config.LINEUP_ALLIES, one teammate at most
                   (MAX_TEAMMATES): our side's + adds the kind picked in its menu (lineup_step's
                   `kind`, deviation 353)
  map              the .SC2Map files installed under <SC2PATH>/Maps, at the two folder depths
                   burnysc2's maps.get searches (copilot.preflight.map_files), by base map
                   (map_atlas: FearandFaithLE and its _1v2, _1v3, _2v2, _2v2_teammate); the
                   lineup's file is what --map names
  coach build      the matchup's default, a build of your race (`copilot builds`), or none
  assists          each micro behavior on/off, each macro behavior off/remind/auto, the coach,
                   its rules, auto_group, and auto_group's group numbers 0-8, all different
                   (copilot/assists.py)
  display          how SC2 opens: sc2 (its own setting) | windowed | fullscreen | borderless
                   (game.display_mode, `--display` on the play command; copilot/display.py)
  screen           which monitor: sc2 (where SC2 keeps its window) | primary | DISPLAYn@LEFT,
                   TOP,WxH (game.screen, `--screen`; copilot/screens.py: a remembered monitor
                   that is gone is sc2 again in the window)

Each choice starts on the last game's (runs/start-last.json, UTF-8; runs/ is not in git and not
under AppData), else the config's (initial_choices). The game is a `copilot play` command
(Choices.play_argv, command_line: the window shows it), which takes the machine's game lock. The
language (zh | en, Steven 2026-11-27) is remembered with the rest and is the coach's too
(`--lang` on the play command). So is what the race chips show (emblems: drawn | pictures),
a setting of the window's that no game changes.

There was also a console menu, `copilot start` and start.cmd; Steven, 2026-11-30: "we don't
need command start option". The window is the only menu.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sc2.data import AIBuild, Difficulty

from copilot.config import (
    COMPUTER,
    DISPLAY_MODES,
    LANGUAGES,
    LINEUP_ALLIES,
    MAX_TEAMMATES,
    RACE_NAMES,
    RANDOM,
    REPO_ROOT,
    TEAM_SIDES,
    TEAMMATE,
    TEAMMATE_MODES,
    TEAMMATE_RACES,
    WITH_TEAMMATE,
    allies_in,
    opponents_in,
    players_in,
)
from copilot.screens import is_value as is_screen
from copilot.screens import normalize as normalize_screen
from copilot.ui_text import system_language, ui_words

if TYPE_CHECKING:
    from copilot.assists import Catalog
    from copilot.coach.library import Library
    from copilot.config import Config
    from copilot.map_terrain import Table

LAST_PATH = REPO_ROOT / "runs" / "start-last.json"
# The window's own settings in it, not a game's choices: a game saved (save_last) keeps them.
# EMBLEMS: what the race cards show, the drawn emblems or the pictures in images/ (copilot/gui.py;
# none saved: the pictures, when there are any)
EMBLEMS = "emblems"
DRAWN, PICTURES = "drawn", "pictures"
WINDOW_SETTINGS = (EMBLEMS,)
DEFAULT_BUILD = "default"  # "the matchup's build": no --build
NO_BUILD = "none"  # copilot.coach.library.NO_BUILD

RACES = (*RACE_NAMES, RANDOM)
DIFFICULTIES = tuple(Difficulty.__members__)  # burnysc2 7.3: VeryEasy (1) ... CheatInsane (10)
AI_BUILDS = tuple(AIBuild.__members__)  # RandomBuild, Rush, Timing, Power, Macro, Air

# Team games (Steven, 2026-11-25: "等我们有了多对多的地图之后，我们的菜单可能也要升级一下，能支持  # noqa: RUF003 (his words)
# 这些地图"). A team mode needs a team map: Maps/Teams/Pinned/<name>_<mode>.SC2Map
# (copilot/team_maps.py) with a start location for every player. On one, player 2 is our ally:
# a 1v1 never uses it.
ONE_V_ONE = "1v1"
MODES = tuple(TEAM_SIDES)  # 1v1, 1v2, 1v3 (deviation 302), 2v2, 3v3, 4v4
TEAMS_FOLDER = "Teams/Pinned"  # copilot.preflight.TEAM_MAPS (deviation 359)
TEAM_MAP_NAME = re.compile(r".+_(\dv\d)")
TEAMMATE_SUFFIX = "_teammate"  # Maps/Teams/Pinned/<map>_2v2_teammate: copilot.teams.teammate_map
MAX_SLOTS = 3  # 4v4: three allies, and three opponents after the first
# The lineups the start window builds with + and x (Steven, 2026-12-16, deviation 352): our side
# at most three (3v3 since deviation 357: you, our teammate or a Computer, and a Computer; 4v4 is
# not played yet), the enemies as many as TEAM_SIDES has with that side (three when you are
# alone, four with a teammate)
MAX_OURS = 3
LINEUPS = tuple(m for m, (ours, _) in TEAM_SIDES.items() if ours <= MAX_OURS)


def lineup(ours: int, theirs: int) -> str:
    """The lineup of `ours` against `theirs`: 2v3. Not always one TEAM_SIDES has (2v1, 1v4)."""
    return f"{ours}v{theirs}"


def ally_kind(mode: str, teammate: bool) -> str | None:
    """Who the (first) ally of `mode` is (config.LINEUP_ALLIES, deviation 353): the kind
    chosen (`teammate`: the copilot's, else SC2's Computer: the 2v2 and 3v3 switch) when the
    lineup takes it, else the one it takes (2v3, 2v4: the teammate); None: no ally (1v1, 1v2,
    1v3). A 3v3's second ally is a Computer (deviation 357)."""
    kinds = LINEUP_ALLIES.get(mode, ())
    chosen = TEAMMATE if teammate else COMPUTER
    return chosen if chosen in kinds else (kinds[0] if kinds else None)


def kind_chosen(mode: str) -> bool:
    """Is the (first) ally's kind yours to choose in `mode` (a 2v2, 3v3: the switch on its
    row), not the lineup's (2v3, 2v4: always the teammate)."""
    return len(LINEUP_ALLIES.get(mode, ())) > 1


def teammates_in(mode: str, teammate: bool) -> int:
    """The copilot's teammates on our side in `mode` (its first ally, when that is the
    teammate: the others are Computers, config.MAX_TEAMMATES)."""
    return 1 if ally_kind(mode, teammate) == TEAMMATE else 0


@dataclass(frozen=True)
class Option:
    value: str
    note: str = ""
    title: str = ""  # a build's name (the window's list shows it; the note under it)


@dataclass(frozen=True)
class MapEntry:
    name: str  # what --map and maps.get take: the file name without .SC2Map
    folder: str  # the folder under Maps/ it is in ("" when directly in Maps/)
    path: Path | None = field(default=None, compare=False)  # the file (the window's preview)


@dataclass(frozen=True)
class Slot:
    """A computer player of a team game: race (or random), difficulty and style."""

    race: str
    difficulty: str
    ai_build: str

    def spec(self) -> str:
        """For --ally and --vs: RACE:DIFFICULTY:AIBUILD."""
        return f"{self.race}:{self.difficulty}:{self.ai_build}"

    def describe(self) -> str:
        return f"{self.race} {self.difficulty} ({self.ai_build})"


DEFAULT_ALLY = Slot(RANDOM, "Medium", "Macro")
DEFAULT_OPPONENT = Slot(RANDOM, "Medium", "RandomBuild")
DEFAULT_ALLIES = (DEFAULT_ALLY,) * MAX_SLOTS
DEFAULT_OPPONENTS = (DEFAULT_OPPONENT,) * MAX_SLOTS


@dataclass(frozen=True)
class Choices:
    race: str
    vs: str  # the computer of a 1v1; in a team game the first opponent (the build's matchup)
    difficulty: str
    ai_build: str
    map: str
    build: str = DEFAULT_BUILD  # DEFAULT_BUILD, NO_BUILD or a build key
    # (assist id, value) set apart from the config's start (copilot/assists.py), every race's:
    # a race's own are kept while another race is chosen. for_game: the game's only.
    assists: tuple[tuple[str, str], ...] = ()
    mode: str = ONE_V_ONE
    # the team players, kept in every mode (remembered while a 1v1 is chosen); a mode uses the
    # first of each it has (config.TEAM_SIDES): allies, and the opponents after the first (vs)
    allies: tuple[Slot, ...] = DEFAULT_ALLIES
    more_opponents: tuple[Slot, ...] = DEFAULT_OPPONENTS
    # zh | en: the coach's and the window's (`--lang`); None: not chosen, the config's
    language: str | None = None
    # how SC2 opens, DISPLAY_MODES (`--display`; copilot/display.py); None: the config's
    display: str | None = None
    # which monitor, a game.screen value (`--screen`; copilot/screens.py); None: the config's
    screen: str | None = None
    # 2v2: the ally is the copilot's teammate, not SC2's Computer (`--teammate`; deviation 346).
    # 2v3 and 2v4 always have it (has_teammate)
    teammate: bool = False

    def has_teammate(self) -> bool:
        """Is the (first) ally the copilot's teammate: 2v3, 2v4 always, 2v2 and 3v3 when
        chosen."""
        return ally_kind(self.mode, self.teammate) == TEAMMATE

    def team_allies(self) -> tuple[Slot, ...]:
        return self.allies[: allies_in(self.mode)] if self.mode in TEAM_SIDES else ()

    def teammate_race(self) -> str | None:
        """The teammate's race as --ally names it; None: the mode's own (random, or a race it
        does not play: main.py picks Protoss in a 2v2, Terran in a 2v3, 2v4)."""
        race = self.allies[0].race
        return race if race in TEAMMATE_RACES else None

    def team_opponents(self) -> tuple[Slot, ...]:
        """Every opponent of this mode, the first (vs, difficulty, ai_build) first."""
        first = Slot(self.vs, self.difficulty, self.ai_build)
        more = opponents_in(self.mode) - 1 if self.mode in TEAM_SIDES else 0
        return (first, *self.more_opponents[:more])

    def for_game(self, catalog: Catalog) -> Choices:
        """These choices with only the assists this race's game has that differ from its start."""
        return replace(self, assists=tuple(catalog.changed(dict(self.assists), self.race).items()))

    def play_argv(self, config: Path | None = None) -> list[str]:
        """`copilot play` with these choices (the assists as they are: see for_game)."""
        from copilot.assists import argv as assist_argv

        if self.mode == ONE_V_ONE:
            argv = ["play", "--race", self.race, "--vs", self.vs, "--difficulty", self.difficulty]
            argv += ["--ai-build", self.ai_build, "--map", self.map]
        else:  # each player in full: RACE:DIFFICULTY:AIBUILD (main.py: --mode, --ally, --vs)
            argv = ["play", "--mode", self.mode, "--race", self.race]
            if self.has_teammate():  # only its race (2v3, 2v4 imply --teammate)
                argv += ["--teammate"] if self.mode not in TEAMMATE_MODES else []
                race = self.teammate_race()
                computers = self.team_allies()[1:]  # 3v3: the second ally (deviation 357)
                if computers:
                    specs = (race or RANDOM, *(a.spec() for a in computers))
                    argv += ["--ally", ",".join(specs)]
                elif race:
                    argv += ["--ally", race]
            elif self.team_allies():  # 1v2, 1v3: none
                argv += ["--ally", ",".join(a.spec() for a in self.team_allies())]
            argv += ["--vs", ",".join(o.spec() for o in self.team_opponents())]
            argv += ["--map", self.map]
        if self.display is not None:
            argv += ["--display", self.display]
        if self.screen is not None:
            argv += ["--screen", self.screen]
        if self.language is not None:
            argv += ["--lang", self.language]
        if self.build != DEFAULT_BUILD:
            argv += ["--build", self.build]
        argv += assist_argv(dict(self.assists))
        if config is not None:
            argv += ["--config", str(config)]
        return argv

    def describe(self) -> str:
        """The game in one line, in its language (none chosen: English)."""
        from copilot.assists import describe

        t = ui_words(self.language or "en")
        build = t("describe_build_default") if self.build == DEFAULT_BUILD else self.build
        if self.mode == ONE_V_ONE:
            players = t(
                "describe_1v1",
                race=self.race,
                vs=self.vs,
                difficulty=self.difficulty,
                ai_build=self.ai_build,
            )
        elif not self.team_allies():  # 1v2, 1v3: you alone (deviation 302)
            opponents = ", ".join(o.describe() for o in self.team_opponents())
            players = t("describe_alone", mode=self.mode, race=self.race, opponents=opponents)
        else:
            allies = ", ".join(a.describe() for a in self.team_allies())
            if self.has_teammate():
                default = "protoss" if self.mode == "2v2" else "terran"
                mate = t("describe_teammate", race=self.teammate_race() or default)
                computers = [a.describe() for a in self.team_allies()[1:]]  # 3v3's second
                allies = ", ".join((mate, *computers))
            opponents = ", ".join(o.describe() for o in self.team_opponents())
            players = t(
                "describe_team", mode=self.mode, race=self.race, allies=allies, opponents=opponents
            )
        text = t("describe_game", players=players, map=self.map, build=build)
        if self.assists:
            text += t("describe_assists", assists=describe(dict(self.assists)))
        return text


def command_line(argv: Sequence[str]) -> str:
    """`uv run copilot ...` as Steven would type it in PowerShell."""
    return "uv run copilot " + " ".join(f'"{a}"' if " " in a or not a else a for a in argv)


# ---------------------------------------------------------------- what is installed


# The Melee pack's bare test maps (a blank minimap, no terrain: copilot/map_preview.py), listed
# last and marked (Steven, 2026-11-25: Flat32's solid dark preview)
TEST_MAP = re.compile(r"(Flat|Empty)\d+")


def is_test_map(name: str) -> bool:
    return TEST_MAP.fullmatch(name) is not None


def map_order(entry: MapEntry) -> tuple[int, list[Any]]:
    """Simple64, Simple96, Simple128 first, then the other real maps, then the test maps;
    by name within each, numbers as numbers (96 before 128)."""
    group = 0 if entry.name.startswith("Simple") else 2 if is_test_map(entry.name) else 1
    words = re.split(r"(\d+)", entry.name.lower())
    return group, [int(w) if w.isdigit() else w for w in words]


def installed_maps(maps_dir: Path | None) -> list[MapEntry]:
    """The maps `--map` can load, one entry per name (the first maps.get would find), real maps
    first (map_order)."""
    from copilot.preflight import map_files

    if maps_dir is None or not maps_dir.is_dir():
        return []
    out: list[MapEntry] = []
    seen: set[str] = set()
    for path in map_files(maps_dir):
        if path.stem not in seen:
            seen.add(path.stem)
            folder = path.parent.relative_to(maps_dir).as_posix() if path.parent != maps_dir else ""
            out.append(MapEntry(path.stem, folder, path))
    return sorted(out, key=map_order)


def team_mode(entry: MapEntry) -> str | None:
    """The mode of a team map (Maps/Teams/Pinned/<name>_2v2.SC2Map), else None."""
    found = TEAM_MAP_NAME.fullmatch(entry.name)
    if entry.folder != TEAMS_FOLDER or found is None or found.group(1) not in TEAM_SIDES:
        return None
    return found.group(1)


def is_teammate_version(entry: MapEntry) -> bool:
    """Maps/Teams/Pinned/<map>_2v2_teammate, <map>_3v3_teammate: the map `copilot play --teammate`
    plays (deviations 346, 357); not a map of its own, so not a 1v1 one either."""
    stem = entry.name.removesuffix(TEAMMATE_SUFFIX)
    mode = team_mode(MapEntry(stem, entry.folder))
    return stem != entry.name and mode is not None and needs_teammate_version(mode, True)


def map_base(entry: MapEntry) -> str:
    """The base map a file is a version of: a team map's name without _<mode> (and _teammate),
    FearandFaithLE_2v2_teammate -> FearandFaithLE; any other map is its own (FearandFaithLE in
    Maps/Ladder2026-2v2, played as a 1v1)."""
    stem = entry.name.removesuffix(TEAMMATE_SUFFIX) if is_teammate_version(entry) else entry.name
    mode = team_mode(MapEntry(stem, entry.folder))
    return stem[: -len(mode) - 1] if mode is not None else stem


def start_count(entry: MapEntry) -> int:
    """The map's start locations, read from the file (0: unreadable)."""
    from copilot.map_preview import read_preview

    preview = read_preview(entry.path) if entry.path is not None else None
    return (preview.start_locations or 0) if preview is not None else 0


ALONE = ("1v2", "1v3")  # you alone: the maps config/map_terrain.yaml says fit (deviation 315)


def maps_for_mode(
    maps: Sequence[MapEntry],
    mode: str,
    starts: Callable[[MapEntry], int] | None = None,
    table: Table | None = None,
    teammate: bool = False,
) -> list[MapEntry]:
    """1v1: every map but the team maps (on one, player 2 is our ally); a team mode: its team
    maps with a start location for every player. 1v2, 1v3 (Steven, 2026-12-15: a choke to
    hold, rocks in the way, or an island): the ones config/map_terrain.yaml says fit, in its
    order, then any it has not surveyed; one it found open is left out (`--map` still plays
    it; the coach says so once). None of them fits: all, as before. A 2v2 with the copilot's
    `teammate`: the ones whose teammate version is installed (<map>_2v2_teammate, which
    `copilot play --teammate` plays; deviation 346). A teammate version is no 1v1 map
    (deviation 352)."""
    if mode == ONE_V_ONE:
        return [m for m in maps if team_mode(m) is None and not is_teammate_version(m)]
    count = starts or start_count
    players = players_in(mode)
    found = [m for m in maps if team_mode(m) == mode and count(m) >= players]
    if needs_teammate_version(mode, teammate):  # 2v2, 3v3 (2v3, 2v4: all are)
        from copilot.teams import teammate_map

        names = {m.name for m in maps}
        found = [m for m in found if teammate_map(m.name) in names]
    if mode not in ALONE:
        return found
    if table is None:
        from copilot.map_terrain import read_table

        table = read_table()
    fit = sorted((m for m in found if table.fits(m.name)), key=lambda m: table.order(m.name))
    unknown = [m for m in found if table.fits(m.name) is None]
    return fit + unknown if fit else found


def available_modes(
    maps: Sequence[MapEntry], starts: Callable[[MapEntry], int] | None = None
) -> dict[str, bool]:
    """Each mode, and whether it can be played here (1v1 always; a team mode: a map for it)."""
    return {mode: mode == ONE_V_ONE or bool(maps_for_mode(maps, mode, starts)) for mode in MODES}


# ---------------------------------------------------------------- maps by base map (deviation 352)


def needs_teammate_version(mode: str, teammate: bool) -> bool:
    """A 2v2 or 3v3 with the copilot's teammate plays the map's teammate version
    (<map>_2v2_teammate, <map>_3v3_teammate: deviation 357); 2v3 and 2v4 always have the
    teammate on their own files."""
    return teammate and mode in WITH_TEAMMATE and mode not in TEAMMATE_MODES


@dataclass(frozen=True, eq=False)
class MapGroup:
    """A base map and its files the window can play: the plain map (a 1v1) and its team
    versions in Maps/Teams/Pinned (<base>_1v2, <base>_2v2 and its teammate version...)."""

    base: str
    files: Mapping[str, MapEntry]  # lineup -> its file, as maps_for_mode lists it
    # lineup -> its teammate version, when installed: <base>_2v2_teammate, <base>_3v3_teammate
    mates: Mapping[str, MapEntry] = field(default_factory=dict)

    def lineups(self) -> tuple[str, ...]:
        return tuple(m for m in LINEUPS if m in self.files)

    def file(self, mode: str, teammate: bool = False) -> MapEntry | None:
        """The file `--map` names for `mode` (a 2v2 or 3v3 with the teammate: its teammate
        version)."""
        if needs_teammate_version(mode, teammate):
            return self.mates.get(mode) if mode in self.files else None
        return self.files.get(mode)

    def has(self, mode: str, teammate: bool = False) -> bool:
        return self.file(mode, teammate) is not None


@dataclass(frozen=True, eq=False)
class Atlas:
    """The installed maps by base map (the start window's list: one entry a base map), each
    lineup's in maps_for_mode's order (1v2, 1v3: config/map_terrain.yaml's)."""

    groups: Mapping[str, MapGroup]
    order: Mapping[str, tuple[str, ...]]  # lineup -> its base maps
    names: Mapping[str, str]  # every file's name -> its base map

    def for_lineup(self, mode: str, teammate: bool = False) -> list[MapGroup]:
        return [
            self.groups[b] for b in self.order.get(mode, ()) if self.groups[b].has(mode, teammate)
        ]

    def playable(self, mode: str, teammate: bool = False) -> bool:
        return bool(self.for_lineup(mode, teammate))

    def group_of(self, name: object) -> MapGroup | None:
        """The base map a file name (start-last.json's map, game.team_maps') belongs to."""
        base = self.names.get(name) if isinstance(name, str) else None
        return self.groups[base] if base is not None else None

    def nearest(
        self, mode: str, teammate: bool, current: str | None, default: str | None
    ) -> MapGroup | None:
        """The map for `mode`: the `current` base map when it has it, else the lineup's default
        (a file name: game.team_maps', a 1v1's game.map) when installed and fitting, else the
        lineup's first; None: no map has it."""
        for group in (self.groups.get(current or ""), self.group_of(default)):
            if group is not None and group.has(mode, teammate):
                return group
        shown = self.for_lineup(mode, teammate)
        return shown[0] if shown else None


def map_atlas(
    maps: Sequence[MapEntry],
    starts: Callable[[MapEntry], int] | None = None,
    table: Table | None = None,
) -> Atlas:
    """The maps of every lineup (maps_for_mode: each file's start locations read once), by
    base map; a base map's 2v2 and 3v3 with their teammate versions beside them."""
    count = starts or start_count
    read: dict[str, int] = {}

    def once(entry: MapEntry) -> int:
        if entry.name not in read:
            read[entry.name] = count(entry)
        return read[entry.name]

    if table is None:  # 1v2, 1v3: the maps you can hold (read once, not for each)
        from copilot.map_terrain import read_table

        table = read_table()
    files: dict[str, dict[str, MapEntry]] = {}
    order: dict[str, tuple[str, ...]] = {}
    for mode in LINEUPS:
        bases: list[str] = []
        for entry in maps_for_mode(maps, mode, once, table):
            base = map_base(entry)
            if mode not in files.setdefault(base, {}):  # two files of one base: the first
                files[base][mode] = entry
                bases.append(base)
        order[mode] = tuple(bases)
    by_name = {m.name: m for m in maps}
    groups: dict[str, MapGroup] = {}
    names: dict[str, str] = {}
    for base, found in files.items():
        mates = {
            mode: by_name[f"{entry.name}{TEAMMATE_SUFFIX}"]
            for mode, entry in found.items()
            if needs_teammate_version(mode, True) and f"{entry.name}{TEAMMATE_SUFFIX}" in by_name
        }
        groups[base] = MapGroup(base, found, mates)
        for entry in (*found.values(), *mates.values()):
            names[entry.name] = base
    return Atlas(groups, order, names)


# What a + or x of the window would do (deviation 352): why it cannot
NO_MAP = "no_map"  # no such lineup (2v1, 1v4), or no installed map has it
OURS_FULL = "ours_full"  # our side has MAX_OURS already
# our side's + adds a kind of ally (deviation 353): why that kind cannot be added
ONE_TEAMMATE = "one_teammate"  # our side has config.MAX_TEAMMATES of the copilot's already
KIND_REFUSED = "kind_refused"  # the lineup does not take it (config.LINEUP_ALLIES: 2v3, 2v4 no
# Computer ally: it would start among the enemies)
NO_MATE_MAP = "no_mate_map"  # a 2v2 with the teammate: no 2v2 map has its teammate version


@dataclass(frozen=True)
class Step:
    """A + or x of the start window: the lineup it makes; `why` it cannot (NO_MAP, OURS_FULL,
    ONE_TEAMMATE, KIND_REFUSED, NO_MATE_MAP; "" when it can); `switch_to`: the base map it
    moves to when the chosen one has no such lineup (None: the map stays); `both`: a + on our
    side that adds an enemy too (1v1 to 2v2: no lineup has more of us than of them), or an x
    of the ally that takes one away (2v2 to 1v1, when no map has a 1v2); `kind`: who the ally
    is in the lineup it makes (config.TEAMMATE, COMPUTER; None: no ally)."""

    lineup: str
    why: str = ""
    switch_to: str | None = None
    both: bool = False
    kind: str | None = None

    @property
    def allowed(self) -> bool:
        return not self.why


def ally_options(mode: str, chosen: str, picked: bool = False) -> tuple[str | None, ...]:
    """The kinds the ally of `mode` may be, the first a map plays being the one it is: `chosen`
    first when the lineup takes it (config.LINEUP_ALLIES), then its others (a 2v2 back from a
    2v3 with no teammate map: the Computer), or only `chosen` when it was `picked` (our side's
    +: that kind or none); (None,): no ally."""
    kinds = LINEUP_ALLIES.get(mode, ())
    if not kinds:
        return (None,)
    if picked:
        return (chosen,) if chosen in kinds else ()
    return (chosen, *(k for k in kinds if k != chosen)) if chosen in kinds else kinds


def ally_fit(atlas: Atlas, mode: str, chosen: str, picked: bool = False) -> tuple[bool, str | None]:
    """Whether a map plays `mode` with an ally it may have (ally_options), and who that ally
    is (None: no ally)."""
    for kind in ally_options(mode, chosen, picked):
        if atlas.playable(mode, kind == TEAMMATE):
            return True, kind
    return False, None


def lineup_step(
    atlas: Atlas,
    mode: str,
    teammate: bool,
    base: str | None,
    ours: int,
    theirs: int,
    defaults: Mapping[str, str],
    kind: str | None = None,
) -> Step:
    """+ or x from `mode` on base map `base`: our side changed by `ours`, the enemies by
    `theirs` (+1, -1 or 0); one more of us never makes fewer enemies than us (1v1 to 2v2:
    `both`), one fewer takes enemies away too while no map has the lineup (2v2 to 1v1 without
    a 1v2 map: `both`). `teammate`: the 2v2 switch is on the copilot's teammate; `kind`: who our
    side's + adds (config.TEAMMATE, COMPUTER: its menu, deviation 353; None: the switch's).
    Our side more than MAX_OURS: OURS_FULL; a teammate while our side has MAX_TEAMMATES of
    them: ONE_TEAMMATE. A lineup TEAM_SIDES does not have (2v1, 1v4): NO_MAP; one that does
    not take the kind added (config.LINEUP_ALLIES: a Computer in 2v3): KIND_REFUSED; none of
    the maps has it: NO_MAP (a 2v2 with the teammate when the 2v2 maps have no teammate
    version: NO_MATE_MAP). Else it can; when `base` has no such lineup, it switches to the
    nearest map that has (Atlas.nearest: the lineup's `defaults` entry, game.team_maps' or a
    1v1's game.map, else its first). The ally keeps its kind where the new lineup takes it
    with a map, else it is the lineup's (2v2 to 2v3: the teammate): Step.kind, the first
    ally's. 3v3 (deviation 357): our side's + into it keeps our teammate the first ally and
    adds the Computer (a teammate added beside a Computer ally comes first); on an x of our
    side `kind` is who the ally left is (an x of one of a 3v3's two), which stays as it is:
    a Computer left makes a 2v2, not a 2v3 (its maps take only our teammate)."""
    now_ours, now_theirs = TEAM_SIDES[mode]
    new_ours, new_theirs = now_ours + ours, now_theirs + theirs
    picked = kind is not None and ours > 0
    kept = kind is not None and ours < 0  # the ally an x leaves, as it is
    chosen = kind if kind is not None and ours else TEAMMATE if teammate else COMPUTER
    if ours > 0:  # never fewer enemies than us: a 1v1's + on our side is a 2v2
        new_theirs = max(new_theirs, new_ours)
    elif ours < 0:  # the ally gone: an enemy fewer too when no map has one more (2v2 to 1v1)
        new_theirs = next(
            (
                n
                for n in range(new_theirs, max(new_ours, 1) - 1, -1)
                if lineup(new_ours, n) in LINEUPS
                and ally_fit(atlas, lineup(new_ours, n), chosen, kept)[0]
            ),
            new_theirs,
        )
    target = lineup(new_ours, new_theirs)
    both = new_theirs != now_theirs + theirs
    if new_ours > MAX_OURS:
        return Step(target, OURS_FULL)
    if picked and chosen == TEAMMATE and teammates_in(mode, teammate) >= MAX_TEAMMATES:
        return Step(target, ONE_TEAMMATE)
    if target not in LINEUPS:
        return Step(target, NO_MAP)
    # a 3v3 from a lineup with our teammate: it stays the first ally, the + adds a Computer
    keep_mate = picked and allies_in(target) > 1 and teammates_in(mode, teammate) > 0
    first = TEAMMATE if keep_mate else chosen
    takes = LINEUP_ALLIES.get(target, ())
    if not ally_options(target, first, picked or kept) or (picked and chosen not in takes):
        return Step(target, KIND_REFUSED)
    found, who = ally_fit(atlas, target, first, picked or kept)
    if not found:
        mate_only = picked and needs_teammate_version(target, first == TEAMMATE)
        return Step(target, NO_MATE_MAP if mate_only and atlas.playable(target) else NO_MAP)
    mate = who == TEAMMATE
    here = atlas.groups.get(base or "")
    if here is not None and here.has(target, mate):
        return Step(target, both=both, kind=who)
    near = atlas.nearest(target, mate, None, defaults.get(target))
    return Step(target, switch_to=near.base if near is not None else None, both=both, kind=who)


def map_defaults(cfg: Config) -> dict[str, str]:
    """Each lineup's map when the chosen one has none: game.team_maps, a 1v1's game.map."""
    return {ONE_V_ONE: cfg.game.map, **cfg.game.team_maps}


def build_options(
    race: str,
    vs: str,
    library: Library,
    defaults: Mapping[str, Mapping[str, str]],
    configured: str | None = None,
    mode: str = ONE_V_ONE,
    language: str = "en",
) -> list[Option]:
    """The matchup's build first (a team mode's own when the race has one: `2v2: onebase`),
    then `race`'s builds, then none. In a 1v1 only the builds meant for `vs`, as each build's
    `vs:` says (Steven, 2026-11-27: leave out the builds not meant for the opponent's race); a
    random opponent: the builds marked for random. A team game: all, those meant for `vs` (the
    first opponent) first. Random race: SC2 picks it, so only the matchup's build or none.
    The notes in `language`: each build's description (`title`: its name)."""
    t = ui_words(language)
    none = Option(NO_BUILD, t("build_none"))
    if race == RANDOM:
        return [Option(DEFAULT_BUILD, t("build_random")), none]
    title = ""
    if configured:
        default = t("build_configured", key=configured)
    else:
        from copilot.coach.library import default_key

        key = default_key(defaults, race, vs, mode)
        build = library.find(key, race) if key else None
        if mode in defaults.get(race, {}):
            whose = t("build_whose_mode", mode=mode)
        else:
            whose = t("build_whose_matchup")
        default = t("build_none_set")
        if build is not None:
            default = t(
                "build_default", whose=whose, key=build.key, description=build.blurb(language)
            )
            title = t(
                "build_default", whose=whose, key=build.key, description=build.title(language)
            )
    options = [Option(DEFAULT_BUILD, default, title)]
    mine = library.for_race(race)
    meant = [b for b in mine if vs in b.vs]
    others = [b for b in mine if vs not in b.vs]
    options += [Option(b.key, b.blurb(language), b.title(language)) for b in meant]
    if mode != ONE_V_ONE:
        options += [
            Option(
                b.key,
                t("build_for_vs", description=b.blurb(language), races=", ".join(b.vs)),
                b.title(language),
            )
            for b in others
        ]
    return [*options, none]


def swapped_build(
    build: object, offered: Iterable[str], race: str, vs: str, language: str = "en"
) -> str | None:
    """Why `build` (chosen before this change, or the last game's) is not in the list for this
    matchup any more, and the matchup's build is picked instead; None when it still is, or when
    it was the matchup's build or nothing."""
    if not isinstance(build, str) or build == DEFAULT_BUILD or build in set(offered):
        return None
    return ui_words(language)("build_swapped", build=build, race=race, vs=vs)


# ---------------------------------------------------------------- remembered choices


def load_last(path: Path = LAST_PATH) -> dict[str, Any]:
    """The last game's choices (strings, and `assists`: id -> value); {} when there are none or
    the file is not readable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, Any] = {str(k): v for k, v in data.items() if isinstance(v, str)}
    if isinstance(data.get("teammate"), bool):  # 2v2's (deviation 346); older files: none
        out["teammate"] = data["teammate"]
    assists = data.get("assists")
    if isinstance(assists, dict):
        out["assists"] = {str(k): v for k, v in assists.items() if isinstance(v, str)}
    for key in ("allies", "more_opponents"):  # the team players: lists of {race, ...}
        slots = data.get(key)
        if isinstance(slots, list):
            out[key] = [
                {str(k): v for k, v in slot.items() if isinstance(v, str)}
                for slot in slots
                if isinstance(slot, dict)
            ]
    return out


def saved_form(choices: Choices) -> dict[str, Any]:
    """The choices as runs/start-last.json keeps them (what load_last reads back)."""
    data = {**asdict(choices), "assists": dict(choices.assists)}
    return {k: v for k, v in data.items() if v is not None}


def _saved(path: Path) -> dict[str, Any]:
    """runs/start-last.json as it is; {} when there is none or it is not readable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: Mapping[str, Any], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def save_last(choices: Choices, path: Path = LAST_PATH) -> None:
    """The game's choices; the window's own settings (WINDOW_SETTINGS) stay as they were."""
    before = _saved(path)
    kept = {k: before[k] for k in WINDOW_SETTINGS if isinstance(before.get(k), str)}
    _write({**saved_form(choices), **kept}, path)


def remember(key: str, value: str, path: Path = LAST_PATH) -> None:
    """A setting changed in the window (the language, the race cards' EMBLEMS): kept at once,
    the last game's choices as they are."""
    _write({**_saved(path), key: value}, path)


def remember_language(language: str, path: Path = LAST_PATH) -> None:
    """The language switched in the window: kept at once, the last game's choices as they are."""
    remember("language", language, path)


# ---------------------------------------------------------------- what the window starts on


def _pick(value: str | None, allowed: Sequence[str], fallback: str) -> str:
    return value if value is not None and value in allowed else fallback


def _screen(value: Any, fallback: str) -> str:
    """A remembered screen written as game.screen takes it (copilot/screens.py), else
    `fallback`."""
    return normalize_screen(value) if is_screen(value) else fallback


def remembered_slots(saved: Any, defaults: Sequence[Slot]) -> tuple[Slot, ...]:
    """MAX_SLOTS team players: each saved field that is still an option, else the default."""
    out = []
    for i, default in enumerate(defaults):
        slot = saved[i] if isinstance(saved, list) and i < len(saved) else {}
        slot = slot if isinstance(slot, Mapping) else {}
        out.append(
            Slot(
                _pick(slot.get("race"), RACES, default.race),
                _pick(slot.get("difficulty"), DIFFICULTIES, default.difficulty),
                _pick(slot.get("ai_build"), AI_BUILDS, default.ai_build),
            )
        )
    return tuple(out)


def remembered_assists(
    last: Mapping[str, Any], catalog: Catalog | None
) -> tuple[tuple[str, str], ...]:
    """The last game's assists that are still assists, each with a value it takes. Its group
    numbers only when no two share a group with the config's others (a config changed since:
    all three back to the config's)."""
    from copilot.assists import NUMBER

    saved = last.get("assists")
    if catalog is None or not isinstance(saved, Mapping):
        return ()
    known = catalog.by_id()
    kept = {i: v for i, v in saved.items() if i in known and v in known[i].values}
    if catalog.clashes(kept, RANDOM):
        kept = {i: v for i, v in kept.items() if known[i].kind != NUMBER}
    return tuple(kept.items())


def initial_choices(
    cfg: Config,
    maps: Sequence[MapEntry],
    library: Library,
    last: Mapping[str, Any],
    catalog: Catalog | None = None,
    atlas: Atlas | None = None,
    language: str | None = None,
) -> Choices:
    """What each question starts on: the last game's value where it is still one of the
    options, else the config's (the lineup, `mode`: the last one when the window builds it
    (LINEUPS: no 3v3, 4v4) and a map has it, else 1v1; the map: the last one's base map in
    this lineup (its file: FearandFaithLE_2v2 saved, the teammate's FearandFaithLE_2v2_teammate
    played), else the lineup's default (game.team_maps, a 1v1's game.map) when installed, else
    its first; the build: the matchup's; the assists: the last game's that are still assists,
    given `catalog`; the team players: the last ones, else DEFAULT_ALLY / DEFAULT_OPPONENT;
    the 2v2 teammate: the last game's when a 2v2 map has its teammate version, else off). For
    the window (copilot/gui.py). `atlas`: map_atlas(maps), when already made. The language:
    `language` (--lang), else the last one, else Windows' display language (system_language:
    a first start opens in the player's language, not always the config's Chinese), else the
    config's. The display and the screen: the last ones, else the config's
    (game.display_mode, game.screen); which monitor a screen is, the window works out
    (copilot/gui.py). runs/start-last.json keeps the keys it always had (saved_form): an old
    one opens as it was, a file from before team games as a 1v1."""
    game, them = cfg.game, cfg.game.opponent
    found = atlas if atlas is not None else map_atlas(maps)
    # the 2v2 (and 3v3) teammate, when a map has its teammate version (deviations 346, 357)
    teammate = last.get("teammate") is True and any(
        found.playable(m, True) for m in LINEUPS if kind_chosen(m)
    )
    mode = last.get("mode")
    if not (isinstance(mode, str) and mode in LINEUPS and found.playable(mode, teammate)):
        mode = ONE_V_ONE
    group = found.group_of(last.get("map"))
    if group is None or not group.has(mode, teammate):
        group = found.nearest(mode, teammate, None, map_defaults(cfg).get(mode))
    entry = group.file(mode, teammate) if group is not None else None
    first = Choices(
        race=_pick(last.get("race"), RACES, game.race),
        vs=_pick(last.get("vs"), RACES, them.race),
        difficulty=_pick(last.get("difficulty"), DIFFICULTIES, them.difficulty),
        ai_build=_pick(last.get("ai_build"), AI_BUILDS, them.ai_build),
        map=entry.name if entry is not None else game.map,
        assists=remembered_assists(last, catalog),
        mode=mode,
        allies=remembered_slots(last.get("allies"), DEFAULT_ALLIES),
        more_opponents=remembered_slots(last.get("more_opponents"), DEFAULT_OPPONENTS),
        language=language
        or _pick(last.get("language"), LANGUAGES, system_language() or cfg.game.language),
        display=_pick(last.get("display"), DISPLAY_MODES, game.display_mode),
        screen=_screen(last.get("screen"), game.screen),
        teammate=teammate,
    )
    builds = build_options(
        first.race, first.vs, library, cfg.default_builds(), cfg.coach.build, first.mode
    )
    return replace(first, build=_pick(last.get("build"), [o.value for o in builds], DEFAULT_BUILD))
