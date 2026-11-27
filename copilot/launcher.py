"""`copilot start` (and `start.cmd` at the repo root): a terminal menu for a game against the
computer, so nobody has to remember `copilot play`'s flags (Steven, 2026-11-23).

  mode             1v1 | 2v2 | 3v3 | 4v4: asked only when a team map is installed (Maps/Teams,
                   copilot maps make-team); a mode without one is "no team map yet"
  your race        terran | protoss | zerg | random (SC2 picks when the game starts)
  computer race    terran | protoss | zerg | random
  difficulty       burnysc2's Difficulty: VeryEasy ... VeryHard, CheatVision ... CheatInsane
  computer style   burnysc2's AIBuild: RandomBuild, Rush, Timing, Power, Macro, Air
  (team games)     your ally's and each opponent's race, difficulty and style; the first
                   opponent is the 1v1 questions' computer (the build's matchup)
  map              the .SC2Map files installed under <SC2PATH>/Maps, at the two folder depths
                   burnysc2's maps.get searches (copilot.preflight.map_files)
  coach build      the matchup's default, a build of your race (`copilot builds`), or none
  assists          Enter keeps them; c changes them (each micro behavior on/off, each macro
                   behavior off/remind/auto, the coach, its rules, auto_group:
                   copilot/assists.py), each with its chat word (!gas) and Chinese name

Each question has a default: the last game's choice (runs/start-last.json, UTF-8; runs/ is not
in git and not under AppData), else the config's. With a valid last game, one Enter plays it
again. The launcher prints the same game as a `copilot play` command, then main.py runs that
command (which takes the machine's game lock). No new dependency: input() and print().
Menu text is ASCII: piped output on this Windows is cp1252. The one exception is the assists'
Chinese names (deviation 190), printed only to a console that can encode them (`names_shown`;
whether its font draws them is up to the console: Consolas on this machine has no Chinese).

The window (`copilot gui`, copilot/gui.py) offers the same options with the same defaults
(initial_choices, build_options) and shares runs/start-last.json.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sc2.data import AIBuild, Difficulty

from copilot.config import RACE_NAMES, RANDOM, REPO_ROOT

if TYPE_CHECKING:
    from copilot.assists import Assist, Catalog
    from copilot.coach.library import Library
    from copilot.config import Config

LAST_PATH = REPO_ROOT / "runs" / "start-last.json"
DEFAULT_BUILD = "default"  # the menu's "the matchup's build": no --build
NO_BUILD = "none"  # copilot.coach.library.NO_BUILD
QUIT_WORDS = ("q", "quit", "exit")

RACES = (*RACE_NAMES, RANDOM)
DIFFICULTIES = tuple(Difficulty.__members__)  # burnysc2 7.3: VeryEasy (1) ... CheatInsane (10)
AI_BUILDS = tuple(AIBuild.__members__)  # RandomBuild, Rush, Timing, Power, Macro, Air
NOTES = {
    RANDOM: "SC2 picks one when the game starts",
    "VeryHard": "the strongest that does not cheat",
    "CheatVision": "cheats: sees the whole map",
    "CheatMoney": "cheats: extra income",
    "CheatInsane": "cheats: map vision, extra income, faster",
    "RandomBuild": "the AI picks one of the styles below",
    "Rush": "early all-in attack",
    "Timing": "attacks at a strong timing",
    "Power": "big army, aggressive",
    "Macro": "economy first, late game",
    "Air": "goes for air units",
}

# Team games (Steven, 2026-11-25: "等我们有了多对多的地图之后，我们的菜单可能也要升级一下，能支持  # noqa: RUF003 (his words)
# 这些地图"). A team mode needs a team map: Maps/Teams/<name>_<mode>.SC2Map (copilot/team_maps.py)
# with a start location for every player. On one, player 2 is our ally: a 1v1 never uses it.
ONE_V_ONE = "1v1"
MODES = (ONE_V_ONE, "2v2", "3v3", "4v4")
TEAM_SIZES = {"1v1": 1, "2v2": 2, "3v3": 3, "4v4": 4}
TEAMS_FOLDER = "Teams"  # copilot.team_maps.TEAMS_FOLDER
TEAM_MAP_NAME = re.compile(r".+_(\dv\d)")
NO_TEAM_MAP = "no team map yet"
RANDOM_STARTS = "start locations are random: your ally may spawn across the map"
MAX_SLOTS = 3  # 4v4: three allies, and three opponents after the first

Ask = Callable[[str], str]
Say = Callable[[str], None]


class Quit(Exception):
    """q at a prompt: no game."""


@dataclass(frozen=True)
class Option:
    value: str
    note: str = ""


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
    # first team size - 1 of each: allies, and the opponents after the first (vs ...)
    allies: tuple[Slot, ...] = DEFAULT_ALLIES
    more_opponents: tuple[Slot, ...] = DEFAULT_OPPONENTS

    @property
    def team_size(self) -> int:
        return TEAM_SIZES.get(self.mode, 1)

    def team_allies(self) -> tuple[Slot, ...]:
        return self.allies[: self.team_size - 1]

    def team_opponents(self) -> tuple[Slot, ...]:
        """Every opponent of this mode, the first (vs, difficulty, ai_build) first."""
        first = Slot(self.vs, self.difficulty, self.ai_build)
        return (first, *self.more_opponents[: self.team_size - 1])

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
            argv += ["--ally", ",".join(a.spec() for a in self.team_allies())]
            argv += ["--vs", ",".join(o.spec() for o in self.team_opponents())]
            argv += ["--map", self.map]
        if self.build != DEFAULT_BUILD:
            argv += ["--build", self.build]
        argv += assist_argv(dict(self.assists))
        if config is not None:
            argv += ["--config", str(config)]
        return argv

    def describe(self) -> str:
        from copilot.assists import describe

        build = "the matchup's" if self.build == DEFAULT_BUILD else self.build
        if self.mode == ONE_V_ONE:
            players = f"{self.race} vs {self.vs} {self.difficulty} ({self.ai_build})"
        else:
            allies = ", ".join(a.describe() for a in self.team_allies())
            opponents = ", ".join(o.describe() for o in self.team_opponents())
            players = f"{self.mode}: {self.race} with {allies} vs {opponents}"
        text = f"{players} on {self.map}, build: {build}"
        return text + (f"; assists: {describe(dict(self.assists))}" if self.assists else "")


def command_line(argv: Sequence[str]) -> str:
    """`uv run copilot ...` as Steven would type it in PowerShell."""
    return "uv run copilot " + " ".join(f'"{a}"' if " " in a or not a else a for a in argv)


# ---------------------------------------------------------------- what is installed


# The Melee pack's bare test maps (a blank minimap, no terrain: copilot/map_preview.py), listed
# last and marked (Steven, 2026-11-25: Flat32's solid dark preview)
TEST_MAP = re.compile(r"(Flat|Empty)\d+")


def map_where(entry: MapEntry) -> str:
    return f"Maps/{entry.folder}" if entry.folder else "Maps"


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
    if entry.folder != TEAMS_FOLDER or found is None or found.group(1) not in TEAM_SIZES:
        return None
    return found.group(1)


def start_count(entry: MapEntry) -> int:
    """The map's start locations, read from the file (0: unreadable)."""
    from copilot.map_preview import read_preview

    preview = read_preview(entry.path) if entry.path is not None else None
    return (preview.start_locations or 0) if preview is not None else 0


def maps_for_mode(
    maps: Sequence[MapEntry], mode: str, starts: Callable[[MapEntry], int] | None = None
) -> list[MapEntry]:
    """1v1: every map but the team maps (on one, player 2 is our ally); a team mode: its team
    maps with a start location for every player."""
    if mode == ONE_V_ONE:
        return [m for m in maps if team_mode(m) is None]
    count = starts or start_count
    players = 2 * TEAM_SIZES[mode]
    return [m for m in maps if team_mode(m) == mode and count(m) >= players]


def available_modes(
    maps: Sequence[MapEntry], starts: Callable[[MapEntry], int] | None = None
) -> dict[str, bool]:
    """Each mode, and whether it can be played here (1v1 always; a team mode: a map for it)."""
    return {mode: mode == ONE_V_ONE or bool(maps_for_mode(maps, mode, starts)) for mode in MODES}


def too_deep(maps_dir: Path | None) -> list[Path]:
    """.SC2Map files below Maps/<folder>/: burnysc2 never looks there."""
    if maps_dir is None or not maps_dir.is_dir():
        return []
    return sorted(p for p in maps_dir.rglob("*.SC2Map") if len(p.relative_to(maps_dir).parts) > 2)


def build_options(
    race: str,
    vs: str,
    library: Library,
    defaults: Mapping[str, Mapping[str, str]],
    configured: str | None = None,
    mode: str = ONE_V_ONE,
) -> list[Option]:
    """The matchup's build first (a team mode's own when the race has one: `2v2: onebase`),
    then `race`'s builds, then none. In a 1v1 only the builds meant for `vs`, as each build's
    `vs:` says (Steven, 2026-11-27: leave out the builds not meant for the opponent's race); a
    random opponent: the builds marked for random. A team game: all, those meant for `vs` (the
    first opponent) first. Random race: SC2 picks it, so only the matchup's build or none."""
    none = Option(NO_BUILD, "no build order (the coach still reminds: supply, idle workers...)")
    if race == RANDOM:
        return [Option(DEFAULT_BUILD, "the matchup's build for the race SC2 gives you"), none]
    if configured:
        default = f"your config's: {configured}"
    else:
        from copilot.coach.library import default_key

        key = default_key(defaults, race, vs, mode)
        build = library.find(key, race) if key else None
        whose = f"the {mode} default" if mode in defaults.get(race, {}) else "the matchup's"
        default = f"{whose}: {build.key}, {build.description}" if build else "none set"
    options = [Option(DEFAULT_BUILD, default)]
    mine = library.for_race(race)
    meant = [b for b in mine if vs in b.vs]
    others = [b for b in mine if vs not in b.vs]
    options += [Option(b.key, b.description) for b in meant]
    if mode != ONE_V_ONE:
        options += [Option(b.key, f"{b.description} (for vs {', '.join(b.vs)})") for b in others]
    return [*options, none]


def swapped_build(build: object, offered: Iterable[str], race: str, vs: str) -> str | None:
    """Why `build` (chosen before this change, or the last game's) is not in the list for this
    matchup any more, and the matchup's build is picked instead; None when it still is, or when
    it was the matchup's build or nothing."""
    if not isinstance(build, str) or build == DEFAULT_BUILD or build in set(offered):
        return None
    return f"Build {build} is not one for {race} vs {vs}: the matchup's build instead."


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


def save_last(choices: Choices, path: Path = LAST_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {**asdict(choices), "assists": dict(choices.assists)}
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- the menu


def choose(title: str, options: Sequence[Option], default: str, ask: Ask, say: Say) -> str:
    """One numbered question; Enter takes `default`; a number or the name picks; q quits."""
    say("")
    say(title)
    width = max(len(o.value) for o in options)
    for i, o in enumerate(options, 1):
        mark = "*" if o.value == default else " "
        say(f" {mark}{i:2}  {o.value:<{width}}  {o.note}".rstrip())
    number = next(i for i, o in enumerate(options, 1) if o.value == default)
    while True:
        answer = ask(f"Choose 1-{len(options)} or a name [Enter = {number} {default}]: ").strip()
        if not answer:
            return default
        if answer.lower() in QUIT_WORDS:
            raise Quit
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return options[int(answer) - 1].value
        named = [o.value for o in options if o.value.lower() == answer.lower()]
        if named:
            return named[0]
        say(f"  {answer!r} is not in the list: type its number or name (q: quit)")


def _pick(value: str | None, allowed: Sequence[str], fallback: str) -> str:
    return value if value is not None and value in allowed else fallback


def _valid(last: Mapping[str, Any], choices: Choices, maps: Sequence[MapEntry]) -> bool:
    """The remembered game can be played as it is: every value was kept, none fell back (a
    file from before team games has no mode: a 1v1)."""
    names = {m.name for m in maps_for_mode(maps, choices.mode)}
    plain = [f.name for f in fields(Choices) if f.name not in ("assists", *SLOT_FIELDS)]
    kept = dict(choices.assists) == dict(last.get("assists") or {})
    same = all(last.get(n, _default(n)) == getattr(choices, n) for n in plain)
    slots = all(
        key not in last or last[key] == [asdict(s) for s in getattr(choices, key)]
        for key in SLOT_FIELDS
    )
    return same and kept and slots and choices.map in names


SLOT_FIELDS = ("allies", "more_opponents")


def _default(name: str) -> Any:
    field_of = next(f for f in fields(Choices) if f.name == name)
    return field_of.default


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
    """The last game's assists that are still assists, each with a value it takes."""
    saved = last.get("assists")
    if catalog is None or not isinstance(saved, Mapping):
        return ()
    known = catalog.by_id()
    return tuple((i, v) for i, v in saved.items() if i in known and v in known[i].values)


def initial_choices(
    cfg: Config,
    maps: Sequence[MapEntry],
    library: Library,
    last: Mapping[str, Any],
    catalog: Catalog | None = None,
    modes: Mapping[str, bool] | None = None,
) -> Choices:
    """What each question starts on: the last game's value where it is still one of the
    options, else the config's (the mode: the last one when it can be played, else 1v1; the
    map: the config's when installed and of the mode, else the mode's first; the build: the
    matchup's; the assists: the last game's that are still assists, given `catalog`; the team
    players: the last ones, else DEFAULT_ALLY / DEFAULT_OPPONENT). Shared by the console menu
    and the window (copilot/gui.py). `modes`: available_modes(maps), when already known."""
    game, them = cfg.game, cfg.game.opponent
    playable = modes if modes is not None else available_modes(maps)
    mode = last.get("mode")
    mode = mode if isinstance(mode, str) and playable.get(mode) else ONE_V_ONE
    map_names = [m.name for m in maps_for_mode(maps, mode)]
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
    )
    builds = build_options(
        first.race, first.vs, library, cfg.default_builds(), cfg.coach.build, first.mode
    )
    return replace(first, build=_pick(last.get("build"), [o.value for o in builds], DEFAULT_BUILD))


def ask_choices(
    cfg: Config,
    maps: Sequence[MapEntry],
    library: Library,
    last: Mapping[str, Any],
    ask: Ask,
    say: Say,
    maps_dir: Path | None = None,
    catalog: Catalog | None = None,
) -> Choices:
    """The mode (when a team map is installed), the six questions (a team game: each
    computer player's race, difficulty and style), then the assists given `catalog` (or one
    Enter for the last game). Raises Quit."""
    defaults = cfg.default_builds()
    playable = available_modes(maps)
    remembered = initial_choices(cfg, maps, library, last, catalog, playable)
    if last and _valid(last, remembered, maps):
        game = remembered.for_game(catalog) if catalog is not None else remembered
        say(f"Last game: {game.describe()}")
        answer = ask("Enter = play it again, c = choose again, q = quit: ").strip().lower()
        if answer in QUIT_WORDS:
            raise Quit
        if not answer:
            return remembered

    mode = remembered.mode
    if sum(playable.values()) > 1:  # a team map is installed: the mode first
        options = [Option(m, "" if playable[m] else NO_TEAM_MAP) for m in MODES if playable[m]]
        missing = [m for m in MODES if not playable[m]]
        if missing:
            say(f"\n{', '.join(missing)}: {NO_TEAM_MAP} (copilot maps make-team)")
        mode = choose("Mode:", options, mode, ask, say)
    race = choose("Your race:", _options(RACES), remembered.race, ask, say)
    allies, more = list(remembered.allies), list(remembered.more_opponents)
    if mode == ONE_V_ONE:
        vs = choose("Computer's race:", _options(RACES), remembered.vs, ask, say)
        difficulty = choose("Difficulty:", _options(DIFFICULTIES), remembered.difficulty, ask, say)
        ai_build = choose("Computer's style:", _options(AI_BUILDS), remembered.ai_build, ask, say)
    else:
        size = TEAM_SIZES[mode]
        for i in range(size - 1):
            allies[i] = ask_slot("Your ally" if size == 2 else f"Ally {i + 1}", allies[i], ask, say)
        first = Slot(remembered.vs, remembered.difficulty, remembered.ai_build)
        first = ask_slot("Opponent 1", first, ask, say)
        vs, difficulty, ai_build = first.race, first.difficulty, first.ai_build
        for i in range(size - 1):
            more[i] = ask_slot(f"Opponent {i + 2}", more[i], ask, say)
    mode_maps = maps_for_mode(maps, mode)
    if mode_maps:
        options = [
            Option(m.name, ("test map, " if is_test_map(m.name) else "") + map_where(m))
            for m in mode_maps
        ]
        names = [m.name for m in mode_maps]
        fallback = cfg.game.map if mode == ONE_V_ONE and cfg.game.map in names else names[0]
        map_default = _pick(remembered.map, names, fallback)
        if mode != ONE_V_ONE:
            say(f"\n({RANDOM_STARTS})")
        map_name = choose("Map:", options, map_default, ask, say)
    else:
        where = maps_dir if maps_dir is not None else "the StarCraft II Maps folder"
        say(f"\nNo maps found in {where}: README.md section 6 says how to add them.")
        say(f"Map: {remembered.map} (preflight will say what is missing)")
        map_name = remembered.map
    builds = build_options(race, vs, library, defaults, cfg.coach.build, mode)
    offered = [o.value for o in builds]
    before = last.get("build")  # the last game's, for the matchup chosen now
    build_default = _pick(before if isinstance(before, str) else None, offered, DEFAULT_BUILD)
    swapped = swapped_build(before, offered, race, vs)
    if swapped:
        say(f"\n({swapped})")
    build = choose(f"Coach build ({race} vs {vs}):", builds, build_default, ask, say)
    assists = remembered.assists
    if catalog is not None:
        assists = ask_assists(catalog, race, assists, ask, say)
    return Choices(
        race, vs, difficulty, ai_build, map_name, build, assists, mode, tuple(allies), tuple(more)
    )


def ask_slot(title: str, slot: Slot, ask: Ask, say: Say) -> Slot:
    """A computer player of a team game: race, difficulty, style."""
    race = choose(f"{title}'s race:", _options(RACES), slot.race, ask, say)
    difficulty = choose(f"{title}'s difficulty:", _options(DIFFICULTIES), slot.difficulty, ask, say)
    ai_build = choose(f"{title}'s style:", _options(AI_BUILDS), slot.ai_build, ask, say)
    return Slot(race, difficulty, ai_build)


def ask_assists(
    catalog: Catalog, race: str, values: Sequence[tuple[str, str]], ask: Ask, say: Say
) -> tuple[tuple[str, str], ...]:
    """Enter keeps them; c changes them one by one; d puts every one back to its start."""
    from copilot.assists import describe

    current = dict(values)
    while True:
        changed = catalog.changed(current, race)
        say("")
        say(f"Assists: {describe(changed) if changed else 'all as the config starts them'}")
        answer = ask("Enter = keep, c = change, d = all back to the defaults: ").strip().lower()
        if answer in QUIT_WORDS:
            raise Quit
        if not answer:
            known = catalog.by_id()
            return tuple((i, v) for i, v in current.items() if v != known[i].default(race))
        if answer == "d":
            current = {}
        elif answer == "c":
            current = _change_assists(catalog, race, current, ask, say)
        else:
            say(f"  {answer!r}: press Enter, c or d (q: quit)")


def names_shown() -> bool:
    """May the menu print the assists' Chinese names? Only to a console (not piped: cp1252)
    whose encoding has them."""
    out = sys.stdout
    try:
        "自动采气".encode(out.encoding or "ascii")
    except (LookupError, UnicodeEncodeError):
        return False
    return bool(out.isatty())


def assist_row(a: Assist, race: str, value: str, number: int, width: int, names: bool) -> str:
    """ " * 9  auto_gas  off     off|remind|auto  !gas       自动采气" (the name: `names`)."""
    mark = "*" if value != a.default(race) else " "
    word = f"!{a.word}" if a.word else ""
    name = f"  {a.name(race)}" if names else ""
    only = "" if a.shared else f"  ({', '.join(a.races)} only)"
    values = "|".join(a.values)
    return f" {mark}{number:2}  {a.id:<{width}}  {value:<6}  {values:<15}  {word:<10}{name}{only}"


def _change_assists(
    catalog: Catalog, race: str, current: dict[str, str], ask: Ask, say: Say
) -> dict[str, str]:
    mine = catalog.for_race(race)
    width = max(len(a.id) for a in mine)
    names = names_shown()
    while True:
        say("")
        for i, a in enumerate(mine, 1):
            value = current.get(a.id, a.default(race))
            say(assist_row(a, race, value, i, width, names).rstrip())
        answer = ask("Number (or name) and value, e.g. 9 off [Enter = done]: ").strip().lower()
        if not answer:
            return current
        if answer in QUIT_WORDS:
            raise Quit
        parts = answer.replace("=", " ").split()
        if len(parts) != 2:
            say("  type a number and a value, e.g. 9 off")
            continue
        key, value = parts
        if key.isdigit():
            found = mine[int(key) - 1] if 1 <= int(key) <= len(mine) else None
        else:
            found = next((a for a in mine if key in (a.id, a.word)), None)
        if found is None:
            say(f"  {key!r} is not in the list")
        elif value not in found.values:
            say(f"  {found.id} takes {' | '.join(found.values)}")
        else:
            current[found.id] = value


def _options(values: Sequence[str]) -> list[Option]:
    return [Option(v, NOTES.get(v, "")) for v in values]


def run_launcher(
    cfg: Config,
    config: Path | None = None,
    ask: Ask = input,
    say: Say = print,
    maps_dir: Path | None = None,
    last_path: Path = LAST_PATH,
    library: Library | None = None,
) -> list[str] | None:
    """The menu; the `copilot play` argv of the chosen game (also remembered and printed), or
    None when Steven quits (q, Ctrl+C, end of input). `maps_dir` None: the Maps folder of the
    install preflight checks."""
    from copilot.assists import catalog
    from copilot.coach.library import load_library
    from copilot.preflight import maps_folder
    from copilot.runner import console_safe

    console_safe()
    folder = maps_dir if maps_dir is not None else maps_folder()
    maps = installed_maps(folder)
    say("SC2 Copilot: a game against the computer. Enter keeps the [default]; q quits.")
    for path in too_deep(folder):
        say(f"  note: {path} is too deep to load: move it into Maps/<folder>/")
    assists = catalog(cfg)
    try:
        choices = ask_choices(
            cfg,
            maps,
            library if library is not None else load_library(),
            load_last(last_path),
            ask,
            say,
            folder,
            assists,
        )
    except (Quit, EOFError, KeyboardInterrupt):
        say("\nNo game started.")
        return None
    save_last(choices, last_path)  # every race's assists; the game gets its own
    game = choices.for_game(assists)
    argv = game.play_argv(config)
    say("")
    say(f"Starting: {game.describe()}")
    say(f"Same as:  {command_line(argv)}")
    return argv
