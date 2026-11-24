"""`copilot start` (and `start.cmd` at the repo root): a terminal menu for a game against the
computer, so nobody has to remember `copilot play`'s flags (Steven, 2026-11-23).

  your race        terran | protoss | zerg | random (SC2 picks when the game starts)
  computer race    terran | protoss | zerg | random
  difficulty       burnysc2's Difficulty: VeryEasy ... VeryHard, CheatVision ... CheatInsane
  computer style   burnysc2's AIBuild: RandomBuild, Rush, Timing, Power, Macro, Air
  map              the .SC2Map files installed under <SC2PATH>/Maps, at the two folder depths
                   burnysc2's maps.get searches (copilot.preflight.map_files)
  coach build      the matchup's default, a build of your race (`copilot builds`), or none

Each question has a default: the last game's choice (runs/start-last.json, UTF-8; runs/ is not
in git and not under AppData), else the config's. With a valid last game, one Enter plays it
again. The launcher prints the same game as a `copilot play` command, then main.py runs that
command (which takes the machine's game lock). No new dependency: input() and print().
Menu text is ASCII: piped output on this Windows is cp1252.

The window (`copilot gui`, copilot/gui.py) offers the same options with the same defaults
(initial_choices, build_options) and shares runs/start-last.json.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path
from typing import TYPE_CHECKING

from sc2.data import AIBuild, Difficulty

from copilot.config import RACE_NAMES, RANDOM, REPO_ROOT

if TYPE_CHECKING:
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
class Choices:
    race: str
    vs: str
    difficulty: str
    ai_build: str
    map: str
    build: str = DEFAULT_BUILD  # DEFAULT_BUILD, NO_BUILD or a build key

    def play_argv(self, config: Path | None = None) -> list[str]:
        argv = ["play", "--race", self.race, "--vs", self.vs, "--difficulty", self.difficulty]
        argv += ["--ai-build", self.ai_build, "--map", self.map]
        if self.build != DEFAULT_BUILD:
            argv += ["--build", self.build]
        if config is not None:
            argv += ["--config", str(config)]
        return argv

    def describe(self) -> str:
        build = "the matchup's" if self.build == DEFAULT_BUILD else self.build
        return (
            f"{self.race} vs {self.vs} {self.difficulty} ({self.ai_build}) on {self.map}, "
            f"build: {build}"
        )


def command_line(argv: Sequence[str]) -> str:
    """`uv run copilot ...` as Steven would type it in PowerShell."""
    return "uv run copilot " + " ".join(f'"{a}"' if " " in a or not a else a for a in argv)


# ---------------------------------------------------------------- what is installed


def installed_maps(maps_dir: Path | None) -> list[MapEntry]:
    """The maps `--map` can load, one entry per name (the first maps.get would find)."""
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
    return out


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
) -> list[Option]:
    """The matchup's build first, then `race`'s builds (those meant for `vs` first), then
    none. Random: SC2 picks the race, so only the matchup's build or none."""
    none = Option(NO_BUILD, "no build order (the coach still reminds: supply, idle workers...)")
    if race == RANDOM:
        return [Option(DEFAULT_BUILD, "the matchup's build for the race SC2 gives you"), none]
    if configured:
        default = f"your config's: {configured}"
    else:
        key = defaults.get(race, {}).get(vs) or defaults.get(race, {}).get(RANDOM)
        build = library.find(key, race) if key else None
        default = f"the matchup's: {build.key}, {build.description}" if build else "none set"
    options = [Option(DEFAULT_BUILD, default)]
    mine = library.for_race(race)
    meant = [b for b in mine if vs in b.vs]
    others = [b for b in mine if vs not in b.vs]
    options += [Option(b.key, b.description) for b in meant]
    options += [Option(b.key, f"{b.description} (for vs {', '.join(b.vs)})") for b in others]
    return [*options, none]


# ---------------------------------------------------------------- remembered choices


def load_last(path: Path = LAST_PATH) -> dict[str, str]:
    """The last game's choices; {} when there are none or the file is not readable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): str(v) for k, v in data.items() if isinstance(v, str)}


def save_last(choices: Choices, path: Path = LAST_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(asdict(choices), indent=2, ensure_ascii=False) + "\n"
    path.write_text(text, encoding="utf-8")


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


def _valid(last: Mapping[str, str], choices: Choices, maps: Sequence[MapEntry]) -> bool:
    """The remembered game can be played as it is: every value was kept, none fell back."""
    names = {m.name for m in maps}
    return all(last.get(f.name) == getattr(choices, f.name) for f in fields(Choices)) and (
        choices.map in names
    )


def initial_choices(
    cfg: Config, maps: Sequence[MapEntry], library: Library, last: Mapping[str, str]
) -> Choices:
    """What each question starts on: the last game's value where it is still one of the
    options, else the config's (the map: the config's when installed, else the first one; the
    build: the matchup's). Shared by the console menu and the window (copilot/gui.py)."""
    game, them = cfg.game, cfg.game.opponent
    map_names = [m.name for m in maps]
    map_default = game.map if game.map in map_names or not maps else map_names[0]
    first = Choices(
        race=_pick(last.get("race"), RACES, game.race),
        vs=_pick(last.get("vs"), RACES, them.race),
        difficulty=_pick(last.get("difficulty"), DIFFICULTIES, them.difficulty),
        ai_build=_pick(last.get("ai_build"), AI_BUILDS, them.ai_build),
        map=_pick(last.get("map"), map_names, map_default),
    )
    builds = build_options(first.race, first.vs, library, cfg.default_builds(), cfg.coach.build)
    return replace(first, build=_pick(last.get("build"), [o.value for o in builds], DEFAULT_BUILD))


def ask_choices(
    cfg: Config,
    maps: Sequence[MapEntry],
    library: Library,
    last: Mapping[str, str],
    ask: Ask,
    say: Say,
    maps_dir: Path | None = None,
) -> Choices:
    """The six questions (or one Enter for the last game). Raises Quit."""
    defaults = cfg.default_builds()
    remembered = initial_choices(cfg, maps, library, last)
    if last and _valid(last, remembered, maps):
        say(f"Last game: {remembered.describe()}")
        answer = ask("Enter = play it again, c = choose again, q = quit: ").strip().lower()
        if answer in QUIT_WORDS:
            raise Quit
        if not answer:
            return remembered

    race = choose("Your race:", _options(RACES), remembered.race, ask, say)
    vs = choose("Computer's race:", _options(RACES), remembered.vs, ask, say)
    difficulty = choose("Difficulty:", _options(DIFFICULTIES), remembered.difficulty, ask, say)
    ai_build = choose("Computer's style:", _options(AI_BUILDS), remembered.ai_build, ask, say)
    if maps:
        options = [Option(m.name, f"Maps/{m.folder}" if m.folder else "Maps") for m in maps]
        map_name = choose("Map:", options, remembered.map, ask, say)
    else:
        where = maps_dir if maps_dir is not None else "the StarCraft II Maps folder"
        say(f"\nNo maps found in {where}: README.md section 6 says how to add them.")
        say(f"Map: {remembered.map} (preflight will say what is missing)")
        map_name = remembered.map
    builds = build_options(race, vs, library, defaults, cfg.coach.build)
    build_default = _pick(remembered.build, [o.value for o in builds], DEFAULT_BUILD)
    build = choose(f"Coach build ({race} vs {vs}):", builds, build_default, ask, say)
    return Choices(race, vs, difficulty, ai_build, map_name, build)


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
    from copilot.coach.library import load_library
    from copilot.preflight import maps_folder
    from copilot.runner import console_safe

    console_safe()
    folder = maps_dir if maps_dir is not None else maps_folder()
    maps = installed_maps(folder)
    say("SC2 Copilot: a game against the computer. Enter keeps the [default]; q quits.")
    for path in too_deep(folder):
        say(f"  note: {path} is too deep to load: move it into Maps/<folder>/")
    try:
        choices = ask_choices(
            cfg,
            maps,
            library if library is not None else load_library(),
            load_last(last_path),
            ask,
            say,
            folder,
        )
    except (Quit, EOFError, KeyboardInterrupt):
        say("\nNo game started.")
        return None
    save_last(choices, last_path)
    argv = choices.play_argv(config)
    say("")
    say(f"Starting: {choices.describe()}")
    say(f"Same as:  {command_line(argv)}")
    return argv
