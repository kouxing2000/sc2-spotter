"""What a game against the computer is made of, for the start window (`copilot gui`,
copilot/gui.py), so nobody has to remember `copilot play`'s flags (Steven, 2026-11-23):

  mode             1v1 | 1v2 | 1v3 | 2v2 | 3v3 | 4v4: a team mode only when a team map is
                   installed (Maps/Teams, copilot maps make-team); without one, "no team map
                   yet". 1v2, 1v3: you alone against two or three computers (deviation 302)
  your race        terran | protoss | zerg | random (SC2 picks when the game starts)
  computer race    terran | protoss | zerg | random
  difficulty       burnysc2's Difficulty: VeryEasy ... VeryHard, CheatVision ... CheatInsane
  computer style   burnysc2's AIBuild: RandomBuild, Rush, Timing, Power, Macro, Air
  (team games)     your ally's and each opponent's race, difficulty and style; the first
                   opponent is the 1v1 computer (the build's matchup)
  teammate         2v2: the ally is SC2's Computer or the copilot's teammate (`--teammate`,
                   Protoss unless terran is chosen; only the maps with a teammate version,
                   <map>_2v2_teammate); 2v3, 2v4: always the teammate, Terran unless protoss
                   (deviation 330). The teammate has only a race: terran, protoss or random
                   (the mode's own); no difficulty or style (deviation 346)
  map              the .SC2Map files installed under <SC2PATH>/Maps, at the two folder depths
                   burnysc2's maps.get searches (copilot.preflight.map_files)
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
(`--lang` on the play command). So is what the race cards show (EMBLEMS: drawn | pictures),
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
    DISPLAY_MODES,
    LANGUAGES,
    RACE_NAMES,
    RANDOM,
    REPO_ROOT,
    TEAM_SIDES,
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
# 这些地图"). A team mode needs a team map: Maps/Teams/<name>_<mode>.SC2Map (copilot/team_maps.py)
# with a start location for every player. On one, player 2 is our ally: a 1v1 never uses it.
ONE_V_ONE = "1v1"
MODES = tuple(TEAM_SIDES)  # 1v1, 1v2, 1v3 (deviation 302), 2v2, 3v3, 4v4
TEAMS_FOLDER = "Teams"  # copilot.team_maps.TEAMS_FOLDER
TEAM_MAP_NAME = re.compile(r".+_(\dv\d)")
MAX_SLOTS = 3  # 4v4: three allies, and three opponents after the first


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
        """Is the ally the copilot's teammate: 2v3, 2v4 always, 2v2 when chosen."""
        return self.mode in TEAMMATE_MODES or (self.mode in WITH_TEAMMATE and self.teammate)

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
                argv += ["--ally", race] if race else []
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
                default = "terran" if self.mode in TEAMMATE_MODES else "protoss"
                allies = t("describe_teammate", race=self.teammate_race() or default)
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
            folder = path.parent.name if path.parent != maps_dir else ""
            out.append(MapEntry(path.stem, folder, path))
    return sorted(out, key=map_order)


def team_mode(entry: MapEntry) -> str | None:
    """The mode of a team map (Maps/Teams/<name>_2v2.SC2Map), else None."""
    found = TEAM_MAP_NAME.fullmatch(entry.name)
    if entry.folder != TEAMS_FOLDER or found is None or found.group(1) not in TEAM_SIDES:
        return None
    return found.group(1)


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
    `copilot play --teammate` plays; deviation 346)."""
    if mode == ONE_V_ONE:
        return [m for m in maps if team_mode(m) is None]
    count = starts or start_count
    players = players_in(mode)
    found = [m for m in maps if team_mode(m) == mode and count(m) >= players]
    if teammate and mode in WITH_TEAMMATE and mode not in TEAMMATE_MODES:  # 2v2 (2v3, 2v4: all are)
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
    modes: Mapping[str, bool] | None = None,
    language: str | None = None,
) -> Choices:
    """What each question starts on: the last game's value where it is still one of the
    options, else the config's (the mode: the last one when it can be played, else 1v1; the
    map: the config's when installed and of the mode, else the mode's first; the build: the
    matchup's; the assists: the last game's that are still assists, given `catalog`; the team
    players: the last ones, else DEFAULT_ALLY / DEFAULT_OPPONENT; the 2v2 teammate: the last
    game's when a 2v2 map has its teammate version, else off). For the window
    (copilot/gui.py). `modes`: available_modes(maps), when already known. The language:
    `language` (--lang), else the last one, else Windows' display language (system_language:
    a first start opens in the player's language, not always the config's Chinese), else the
    config's. The display and the screen: the last ones, else the config's
    (game.display_mode, game.screen); which monitor a screen is, the window works out
    (copilot/gui.py)."""
    game, them = cfg.game, cfg.game.opponent
    playable = modes if modes is not None else available_modes(maps)
    mode = last.get("mode")
    mode = mode if isinstance(mode, str) and playable.get(mode) else ONE_V_ONE
    # the 2v2 teammate, when a 2v2 map has its teammate version (deviation 346)
    teammate = last.get("teammate") is True and bool(maps_for_mode(maps, "2v2", teammate=True))
    map_names = [m.name for m in maps_for_mode(maps, mode, teammate=teammate)]
    map_default = game.map if game.map in map_names or not map_names else map_names[0]
    first = Choices(
        race=_pick(last.get("race"), RACES, game.race),
        vs=_pick(last.get("vs"), RACES, them.race),
        difficulty=_pick(last.get("difficulty"), DIFFICULTIES, them.difficulty),
        ai_build=_pick(last.get("ai_build"), AI_BUILDS, them.ai_build),
        map=_pick(last.get("map"), map_names, map_default),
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
