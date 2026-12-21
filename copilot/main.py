"""`copilot` command line.

copilot preflight [--verbose]          check SC2, the map folder and Simple64 (--verbose: the
                                       details for developers too)
copilot keytest [--seconds 30]         show how each mouse button / key press is named
copilot gui [--lang zh|en] [--config F] [--shortcut]  the start window (copilot/gui.py): race,
                                       opponent, difficulty, AI style, map, build, assists,
                                       language; remembers the last choices, then plays;
                                       a 中文 / English switch; --shortcut:
                                       put an "SC2 Spotter" shortcut on the desktop (no console)
copilot play [--race terran|protoss|zerg|random] [--vs zerg] [--difficulty Medium]
             [--ai-build RandomBuild] [--map Simple64] [--config F]
             [--build KEY|FILE|none]   the coach's build (default: the matchup's)
             [--assist auto_gas=off]   start an assist off/remind/auto, on/off (repeatable;
                                       copilot/assists.py; in game: the chat words)
             [--lang zh|en]            what the coach says (game.language; play, autotest,
                                       simtest, scenario, gui); the screen stays English
             [--display sc2|windowed|fullscreen|borderless]  how SC2 opens (game.display_mode;
                                       sc2: its own setting; copilot/display.py); play, and
                                       scenario sandbox / --drill: unattended games are windowed
             [--screen sc2|primary|DISPLAYn[@LEFT,TOP,WxH]]  which monitor (game.screen; sc2:
                                       where SC2 keeps its window; copilot/screens.py); where
                                       --display is taken; unattended games: sc2
copilot screens                        list the monitors and their --screen values
copilot images download [--overwrite] [--yes]  Blizzard's official race emblems from their
                                       site into images/, once you type yes (the start
                                       window's offer does the same; copilot/official_emblems.py)
copilot builds                         list the build orders (keys for --build and !build)
copilot builds --check [FILE_OR_KEY ...] [--timeline]  check build files without a game (all of
                                       builds/ when none is named; copilot/coach/build_check.py)
copilot builds --check KEY --game [--vs RACE] [--seed N]
                                       one game, under 4 minutes: is every step done? PASS or
                                       FAIL with the first step not done (scenarios/build_game.py)
copilot docs [--check]                 the feature tables of README.md and README.zh.md from the
                                       assists and docs/assists.yaml (copilot/feature_tables.py)
copilot autotest [--race R] [--vs Z] [--difficulty D] [--ai-build A] [--build KEY] [--games N]
                 [--fast]              unattended games, each summary checked (copilot/autotest.py)
copilot scenario banelings [--compare] [--trials N] [--gap D] [--drill]
copilot scenario storm [--effect storm|bile] [--trials N] [--compare]
copilot scenario lowhp|blink [--compare]  --compare: the behavior on/off (value suite)
copilot scenario sandbox [--waves N]     realtime, you play with an army from the start
                                         (--waves: a trial run, windowed unless --display)
copilot scenario gas [--race R]          auto_gas, one game per race (default all three)
copilot scenario drain [--race R] [--compare]   a drained main: expand line, pre-transfer
copilot scenario join [--race R]         auto_join: an even fight joined, a hopeless one not
copilot simtest [--race R] [--build KEY] [--vs Z] [--difficulty D] [--seed N] [--profile P]
                [--assist name=mode]   a simulated player plays the build with the copilot
copilot scenario kite --compare [--matchup M] [--trials N]   kiting on/off, debug matchups
                                         (play, autotest and scenario take --assist too)
copilot suite [NAME] [--only ITEMS]    a named list of game tests (config/suites.yaml; no name:
                                       list them), each item with a deadline (scenarios/suite.py)
copilot runs [--last 20] [--kind play]  the last games (runs/index.jsonl) and their totals:
                                       override rate per behavior, errors, refusals, marks
copilot runs prune [--dry-run]         old replays and map copies out of runs/ now, as each
                                       game's start does (config `runs`; your newest 5 games
                                       keep theirs, the rest's go after 24 h), and test runs
                                       older than 7 days whole, but those the docs cite
copilot maps make-team MAP 2v2         a team map made in code: Maps/Teams/Pinned/MAP_2v2.SC2Map,
                                       players 1 and 2 against 3 and 4 (copilot/team_maps.py;
                                       1v2, 1v3: player 1 alone against the rest)
copilot spike [sN]                     the bot API spikes (spikes/)
copilot integrate BRANCH [BRANCH ...] [--base master] [--suite lean|nightly|none] [--only ITEMS]
                  [--apply] [--keep]   merge the branches in a temporary worktree, run ruff,
                                       mypy, pytest and the suite there; --apply: the same merges
                                       here if all passed and the tree matches (scenarios/
                                       integrate.py; never pushes; --apply never onto master)

The parser (build_parser): each command's `func` runs it; options several commands share come
from one parent parser each (--config; the lineup's --mode --ally --difficulty --ai-build --map;
--assist; --display and --screen, only where a person plays); play, autotest, simtest and a named
scenario run under a game slot (_with_game_lock).

Run as a command, everything the console shows also goes into the game's run folder as
copilot.log, with every traceback (copilot/telemetry/runlog.py); a crash before any game
leaves runs/crash-<time>.log. And Windows' QuickEdit is off in its console window until it ends,
so a click there cannot hold its prints and the command with them (copilot/console.py;
game.quick_edit_off).
"""

from __future__ import annotations

import argparse
import importlib
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from copilot import preflight
from copilot.build_choice import resolve_build
from copilot.console import QuickEdit, quick_edit_off
from copilot.exit_codes import EXIT_CONFIG_ERROR
from scenarios import SCENARIOS
from spikes import SPIKES

Command = Callable[[argparse.Namespace], int]
COMPARE_TRIALS = 5  # --compare: 5 trials each, on and off (all trials in one game: about 35 s)
MODES = ("1v1", "1v2", "1v3", "2v2", "2v3", "2v4", "3v3", "4v4")
MODE_HELP = (
    "1v1 (default); 1v2, 1v3, 2v2, 2v3, 2v4, 3v3: on a team map made once with copilot maps "
    "make-team (Maps/Teams/Pinned/*_2v2, *_1v3...; 1v2 and 1v3: you alone against two or three "
    "Computers; 2v3 and 2v4: you and the spotter's teammate, Terran unless --ally protoss, "
    "against three or four; 3v3: you and two allies against three). 2v3, 2v4 and 3v3 need a "
    "map with 6 or 8 start locations (2v4: 8). 4v4: not played yet"
)
VS_HELP = (
    "computer race (zerg, terran, protoss, random), or RACE[:DIFFICULTY[:AIBUILD]]; "
    "a team mode: one per opponent, comma-separated (one: all of them)"
)
ALLY_HELP = (
    "2v2: the Computer on your side, RACE[:DIFFICULTY[:AIBUILD]] (default: random race); "
    "2v3, 2v4: the teammate's race, terran (default) or protoss; 3v3: one or two, "
    "comma-separated (with --teammate the first is the teammate's race)"
)
TEAMMATE_HELP = (
    "2v2 (implied): the ally is the spotter's teammate, Protoss, on the teammate map "
    "(Maps/Teams/Pinned/*_2v2_teammate: copilot maps make-team MAP 2v2 --teammate); 3v3: the "
    "first ally is the teammate, Terran, on *_3v3_teammate; 2v3 and 2v4 always have it"
)
# burnysc2 7.3's Difficulty and AIBuild names (tests/test_launcher.py checks them)
DIFFICULTY_HELP = (
    "computer difficulty: VeryEasy, Easy, Medium, MediumHard, Hard, Harder, VeryHard, "
    "CheatVision, CheatMoney, CheatInsane (default: Medium)"
)
AI_BUILD_HELP = "computer style: RandomBuild, Rush, Timing, Power, Macro, Air (default RandomBuild)"
MAP_HELP = "map name (default: game.map, Simple64; copilot gui shows the installed ones)"
CONFIG_HELP = (
    "YAML file merged over config/default.yaml (and over your config/user.yaml, for the commands "
    "that read it: play, gui, keytest, builds, runs)"
)
LANG_HELP = (
    "zh or en: the coach's voice and chat, the build words, the start window (default: "
    "game.language, auto: Windows' display language)"
)
ASSIST_HELP = (
    "start an assist with this value, e.g. auto_gas=off, auto_join=off, coach=off (repeatable or "
    "a comma list; macro: off|remind|auto, others: on|off; the chat word works as the name); "
    "auto_group's groups: army_group=3, exclude_group=1|none, buildings_group=4 (0-8, all "
    "different: 9 is the spotter's)"
)
DISPLAY_HELP = (
    "how StarCraft II opens: sc2 (as its own setting, displaymode in Documents\\StarCraft II\\"
    "Variables.txt; not found: windowed), windowed, fullscreen, borderless (default: "
    "game.display_mode, sc2); only a game you play: unattended ones are always windowed"
)
SCREEN_HELP = (
    "which monitor StarCraft II opens on: sc2 (where SC2 keeps its own window; nothing sent), "
    "primary, DISPLAYn, DISPLAYn@LEFT,TOP,WIDTHxHEIGHT (copilot screens lists them; default: "
    "game.screen, sc2); a monitor that is gone: sc2; only a game you play"
)
DRILL_WAVES = 6


def _cmd_spike(args: argparse.Namespace) -> int:
    name = args.id
    if name is None:
        for spike_id, (_, description) in SPIKES.items():
            print(f"  {spike_id}  {description}")
        return 0
    module = importlib.import_module(SPIKES[name][0])
    return int(module.main())


def _load(args: argparse.Namespace) -> Any:
    from pydantic import ValidationError

    try:
        return _load_unchecked(args)
    except (ValidationError, ValueError, OSError) as e:
        print(f"config error:\n{e}", file=sys.stderr)
        raise SystemExit(EXIT_CONFIG_ERROR) from e


# The commands whose config takes the player's own settings, config/user.yaml (copilot/config.py
# user_config_path): the games a person plays and the tools around them. The test commands
# (autotest, simtest, scenario, suite, builds --game, spike...) leave it out, so that a result
# does not depend on one person's settings; --config still works for every command.
WITH_USER_SETTINGS = ("play", "gui", "keytest", "builds", "runs")


def user_settings(args: argparse.Namespace) -> Path | None:
    """config/user.yaml for a command in WITH_USER_SETTINGS (not builds --game), else None."""
    from copilot.config import user_config_path

    command = getattr(args, "command", None)
    if command not in WITH_USER_SETTINGS or getattr(args, "game", False):
        return None
    return user_config_path()


def _load_unchecked(args: argparse.Namespace) -> Any:
    from copilot.config import RANDOM, load_config, with_overrides

    cfg = load_config(args.config, user=user_settings(args))
    changes: dict[str, Any] = {}
    game: dict[str, Any] = {}
    if getattr(args, "race", None):
        game["race"] = args.race
    if getattr(args, "map", None):
        game["map"] = args.map
    if getattr(args, "lang", None):
        game["language"] = args.lang
    if getattr(args, "display", None):
        game["display_mode"] = args.display
    if getattr(args, "screen", None):
        game["screen"] = args.screen
    game.update(_lineup_changes(args, cfg))
    if game:
        changes["game"] = game
    cfg = with_overrides(cfg, changes) if changes else cfg
    if getattr(args, "assist", None):
        from copilot.assists import catalog, describe, parse

        assists = catalog(cfg)
        values = assists.resolve(parse(args.assist))
        cfg = assists.apply(cfg, values)
        print(f"[copilot] assists: {describe(values)}", flush=True)
    if getattr(args, "command", None) in ("play", "autotest", "simtest"):  # before SC2
        from copilot.races import RACE_NAMES, assigned, get_race, random_build

        choice = str(args.build) if getattr(args, "build", None) else cfg.coach.build
        if cfg.game.race == RANDOM:  # SC2 picks the race; the bot takes it at on_start
            cfg = with_overrides(cfg, {"coach": {"build": random_build(choice)}})
            for race in RACE_NAMES:  # SC2 may give any: each needs a PROFILE and its build
                assigned(cfg, race)
            label = "none" if cfg.coach.build else "the matchup's, for the race SC2 gives you"
            print(f"[copilot] race: random; build: {label}", flush=True)
            return cfg
        get_race(cfg.game.race)  # RaceNotSupported (a ValueError): a race without a PROFILE
        mode, defaults = cfg.game.mode, cfg.default_builds()
        build = resolve_build(cfg, choice)
        cfg = with_overrides(cfg, {"coach": {"build": build.path if build else None}})
        label = f"{build.key} ({build.description or build.path})" if build else "none"
        races = sorted({o.race for o in cfg.game.lineup()[1]})
        if build is not None and not choice and mode in defaults.get(cfg.game.race, {}):
            label += f"; the {mode} default"  # the team mode's own (default_key)
        elif len(races) > 1:  # 2v2 against two races: the matchup is the first opponent's
            label += f"; vs {len(races)} races, the matchup of the first ({cfg.game.opponent.race})"
        print(f"[copilot] build: {label}", flush=True)
    elif cfg.coach.build and cfg.game.race == RANDOM:
        from copilot.races import random_build

        random_build(cfg.coach.build)
    elif cfg.coach.build:  # keytest, builds, scenario, gui: the config's own, checked
        resolve_build(cfg, cfg.coach.build, matchup_default=False)
    return cfg


def _lineup_changes(args: argparse.Namespace, cfg: Any) -> dict[str, Any]:
    """game.mode / opponent / opponents / allies / map from --mode, --vs, --ally,
    --difficulty, --ai-build (copilot/teams.py). 1v1: --vs is the opponent's race (or one
    spec), as before. A team mode: --vs a spec per opponent (one: all of them), --ally per
    ally; a missing part of a spec is --difficulty / --ai-build, else the config opponent's
    (the style: game.team_ai_builds' for the mode first: 1v2, 1v3 Macro);
    no --map: game.team_maps' map for the mode."""
    from copilot.config import TEAMMATE_MODES, WITH_TEAMMATE, allies_in, opponents_in
    from copilot.teams import TeamError, parse_specs

    teammate = bool(getattr(args, "teammate", False))
    mode = getattr(args, "mode", None) or ("2v2" if teammate else cfg.game.mode)
    teammate = teammate or mode in TEAMMATE_MODES  # 2v3, 2v4: always
    difficulty = getattr(args, "difficulty", None)
    ai_build = getattr(args, "ai_build", None)
    vs_text = getattr(args, "vs", None)
    ally_text = getattr(args, "ally", None)
    out: dict[str, Any] = {}
    if getattr(args, "mode", None) or teammate:
        out["mode"] = mode
    if teammate and mode not in WITH_TEAMMATE:
        raise TeamError(f"--teammate: only in {', '.join(WITH_TEAMMATE)}, not {mode}")
    if mode == "1v1":
        if ally_text:
            raise TeamError("--ally: only in a team game (--mode 2v2)")
        opponent: dict[str, Any] = {}
        specs = parse_specs(vs_text)
        if len(specs) > 1:
            raise TeamError(f"--vs: one opponent in 1v1, not {len(specs)} (or --mode 2v2)")
        if specs:
            opponent.update(specs[0])
        if difficulty:
            opponent.setdefault("difficulty", difficulty)
        if ai_build:
            opponent.setdefault("ai_build", ai_build)
        if opponent:
            out["opponent"] = opponent
        return out
    size, n_allies = opponents_in(mode), allies_in(mode)
    lead = cfg.game.opponent
    difficulty = difficulty or lead.difficulty
    ai_build = ai_build or cfg.game.team_ai_builds.get(mode) or lead.ai_build
    same_mode = cfg.game.mode == mode
    opponents = parse_specs(vs_text, difficulty, ai_build)
    if len(opponents) == 1:
        opponents *= size
    if not opponents:
        if same_mode and cfg.game.opponents:
            opponents = [o.model_dump() for o in cfg.game.opponents]
        else:
            base = {"race": lead.race, "difficulty": difficulty, "ai_build": ai_build}
            opponents = [base] * size
    if len(opponents) != size:
        raise TeamError(f"--vs: {size} opponents in {mode}, not {len(opponents)}")
    allies = parse_specs(ally_text, difficulty, ai_build)
    given = len(allies)  # 3v3 with the teammate: one names its race, two its and the Computer's
    if allies and not n_allies:
        raise TeamError(f"--ally: none in {mode} (you alone against {size})")
    if len(allies) == 1:
        allies *= n_allies
    if not allies and same_mode and cfg.game.allies:
        allies = [a.model_dump() for a in cfg.game.allies]
    if allies and len(allies) != n_allies:
        raise TeamError(f"--ally: {n_allies} in {mode}, not {len(allies)}")
    if teammate:  # 2v2: Protoss, 2v3, 2v4 and 3v3: Terran, unless --ally names the race
        default = "protoss" if mode == "2v2" else "terran"
        base = allies[0] if allies and ally_text else {"race": default}
        if base.get("race") == "random":
            base = {**base, "race": default}
        # 3v3: the teammate is player 2, the other allies Computers: as --ally
        # names them (its second spec on), as saved, or random ones
        if (ally_text and given > 1) or (not ally_text and allies):
            computers = [{**a, "controller": "computer"} for a in allies[1:]]
        else:
            computers = [{"race": "random", "difficulty": difficulty}] * (n_allies - 1)
        allies = [{**base, "controller": "teammate"}, *computers]
    out.update(mode=mode, opponents=opponents)
    if allies:
        out["allies"] = allies
    chosen = getattr(args, "map", None)
    if not chosen and not cfg.game.map.removesuffix("_teammate").endswith(f"_{mode}"):
        chosen = cfg.game.team_maps.get(mode)
    if chosen:
        out["map"] = chosen
    if teammate:
        from copilot.teams import teammate_map

        out["map"] = teammate_map(out.get("map", cfg.game.map))
    return out


def _cmd_builds(args: argparse.Namespace) -> int:
    from copilot.coach.library import load_library

    if args.targets and not args.check:
        print("copilot builds: name files or keys with --check", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    if args.check:
        return _check_builds(args)
    cfg = _load(args)
    library = load_library()
    print(f"{'key':8} {'race':8} {'vs':26} {'steps':>5}  description")
    for b in library.builds:
        vs = "any" if len(b.vs) >= 4 else ",".join(b.vs)
        print(f"{b.key:8} {b.race:8} {vs:26} {len(b.steps):5}  {b.description}")
    for race, table in cfg.default_builds().items():
        if table:  # an opponent race, or a team mode (in 2v2: its own default)
            pairs = ", ".join(
                f"{'in' if opp[0].isdigit() else 'vs'} {opp}: {key}" for opp, key in table.items()
            )
            print(f"default ({race}, config/races/{race}.yaml): {pairs}")
    for problem in library.problems:
        print(f"not loaded: {problem}")
    print("use: copilot play --build KEY (or none); in game: !build list, !build KEY, !army list")
    return 1 if library.problems else 0


def _check_builds(args: argparse.Namespace) -> int:
    """--check (copilot/coach/build_check.py); with --game, one build's game after its check
    passed (scenarios/build_game.py, under a game slot: exit code 4 when none is free)."""
    from copilot.coach.build_check import run_check

    if args.game and len(args.targets) != 1:
        print("copilot builds --check --game: name one build (a key or a file)", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    code = run_check(args.targets, show_timelines=args.timeline)
    if code or not args.game:
        return code
    return _with_game_lock(_build_game, args)


def _build_game(args: argparse.Namespace) -> int:
    from copilot.coach.build_check import find_files
    from copilot.coach.build_tracker import load_build

    files, _ = find_files(args.targets)
    if len(files) != 1:  # a key two races use (onebase): name the file
        names = ", ".join(str(f) for f in files)
        print(f"copilot builds --game: {args.targets[0]} is {names}; name one file")
        return EXIT_CONFIG_ERROR
    build = load_build(files[0])
    module = importlib.import_module("scenarios.build_game")
    cfg = module.game_config(_load(args), build, args.vs)
    return int(module.run_build_game(cfg, build, seed=args.seed))


def _cmd_docs(args: argparse.Namespace) -> int:
    """The README feature tables (copilot/feature_tables.py): rewritten, or --check."""
    from copilot.feature_tables import main as feature_tables

    return feature_tables(check=args.check)


def _cmd_gui(args: argparse.Namespace) -> int:
    """The window (copilot/gui.py). Started from the shortcut there is no console: a window
    that cannot open says why in a message box and in runs/start-gui-error.log
    (copilot/error_box.py), whatever failed: the config, Tk, copilot.gui itself."""
    from copilot.error_box import guarded

    if args.shortcut:
        from copilot import gui

        try:
            made = gui.make_shortcut()
        except (OSError, subprocess.CalledProcessError) as e:
            print(f"could not make the shortcut: {e}", file=sys.stderr)
            return 1
        for old in made.replaced:
            print(f"removed {old}: the old name of this shortcut")
        print(f"made {made.path}: double-click it (or pin it) to open the SC2 Spotter window")
        return 0
    return guarded(lambda: _open_window(args), language=args.lang)


def _open_window(args: argparse.Namespace) -> int:
    """`copilot gui`'s window, run inside error_box.guarded (the imports too)."""
    from pydantic import ValidationError

    from copilot.error_box import StartFailed

    try:
        cfg = _load_unchecked(args)
    except (ValidationError, ValueError, OSError) as e:
        raise StartFailed(f"config error:\n{e}", EXIT_CONFIG_ERROR) from e
    from copilot import gui

    return gui.run_gui(cfg, config=args.config, language=args.lang)


def _cmd_images(args: argparse.Namespace) -> int:
    """download: the official race emblems from Blizzard's site into images/, after the notice
    and a typed yes (copilot/official_emblems.py)."""
    from copilot import official_emblems

    return official_emblems.command(overwrite=args.overwrite, yes=args.yes)


def _cmd_play(args: argparse.Namespace) -> int:
    from copilot.runner import run_copilot_game

    cfg = spoken_language(_load(args))
    # !restart plays the game again on the same SC2, as often as typed: the last game's error
    # is the exit code
    outcome = run_copilot_game(cfg, realtime=True, interactive=True, restartable=True)
    return 1 if outcome.error else 0


LANGUAGE_NAMES = {"zh": "Chinese", "en": "English"}
ADD_VOICE = "Windows: Settings, Time & Language, Speech, Add voices; macOS: the voice {voice}"
NO_VOICE = (
    "[copilot] no {language} voice is installed, so the coach speaks {other} this game (to hear "
    "{language}, add a voice: " + ADD_VOICE + ")"
)
NO_VOICE_AT_ALL = (
    "[copilot] no {language} voice is installed, and no {other} one either: the coach is silent "
    "this game (add a voice: " + ADD_VOICE + ")"
)


def spoken_language(cfg: Any, installed: Callable[[Any], bool | None] | None = None) -> Any:
    """A game a person plays with the voice on: is a voice of its language installed
    (copilot/coach/voice.py installed, asked here, before the game)? None installed: say so and
    play the game in the other language (its voice, chat and build words) when that one has a
    voice, rather than a line in the wrong voice or none at all; neither has one: say the coach
    is silent, and keep the language. Cannot tell (None): the language as chosen."""
    if not cfg.voice.enabled:
        return cfg
    from copilot.coach.voice import for_language
    from copilot.coach.voice import installed as voice_installed
    from copilot.config import with_overrides

    ask = installed or voice_installed
    language = cfg.game.language
    other = "en" if language == "zh" else "zh"
    voice = for_language(cfg.voice, language)
    if ask(voice) is not False:
        return cfg
    words = {"language": LANGUAGE_NAMES[language], "other": LANGUAGE_NAMES[other]}
    if ask(for_language(cfg.voice, other)) is False:
        print(NO_VOICE_AT_ALL.format(voice=voice.voice, **words), flush=True)
        return cfg
    print(NO_VOICE.format(voice=voice.voice, **words), flush=True)
    return with_overrides(cfg, {"game": {"language": other}})


def _cmd_scenario(args: argparse.Namespace) -> int:
    """No name: the scenarios by group (no game slot taken); a name: that scenario, in a game
    slot."""
    if args.name is None:
        print(scenario_groups())
        return 0
    return _with_game_lock(_run_scenario, args)


def _run_scenario(args: argparse.Namespace) -> int:
    if args.compare and args.drill:
        print("--compare and --drill do not mix: a drill has no control group", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    cfg = _load(args)
    if args.name == "sandbox" and args.waves is not None:
        # --waves: a trial run, maybe with nobody at the keyboard (the unattended smoke test):
        # windowed where SC2 keeps it unless --display / --screen say otherwise
        # (copilot/display.py)
        from copilot.config import with_overrides

        trial = {"display_mode": "windowed", "screen": "sc2"}
        given = {"display_mode": args.display, "screen": args.screen}
        changes = {key: value for key, value in trial.items() if not given[key]}
        cfg = with_overrides(cfg, {"game": changes}) if changes else cfg
    module = importlib.import_module(SCENARIOS[args.name][0])
    default = COMPARE_TRIALS if args.compare else DRILL_WAVES if args.drill else 1
    trials = args.trials if args.trials is not None else default
    from copilot.wall_limit import wall_limit

    # one scenario command is one test: at most limits.max_wall_s; a person's games (sandbox,
    # the drill) have no limit (the runner leaves those alone)
    with wall_limit(cfg.limits.max_wall_s, f"scenario {args.name}"):
        return int(
            module.run(
                cfg,
                compare=args.compare,
                trials=trials,
                gap=args.gap,
                drill=args.drill,
                effect=args.effect,
                waves=args.waves,
                race=args.race,
                matchup=args.matchup,
                realtime=args.realtime,
            )
        )


def scenario_groups() -> str:
    """The scenarios by what they are for (scenarios/__init__.py; the suites' lists)."""
    from scenarios import GROUPS, INVESTIGATE, YOU
    from scenarios.suite import load_suites

    suites = load_suites()
    named: dict[str, set[str]] = {}
    for suite in suites.values():
        for item in (i for s in suite.streams for i in s):
            if item.args and item.args[0] == "scenario" and len(item.args) > 1:
                named.setdefault(item.args[1], set()).add(suite.name)
    groups: dict[str, list[str]] = {
        "regression": [],
        "investigate": [],
        "you": [],
        "groups": [],
        "none": [],
    }
    for name in sorted(SCENARIOS):
        if name in YOU:
            groups["you"].append(name)
        elif name in GROUPS:
            groups["groups"].append(name)
        elif name in INVESTIGATE:
            groups["investigate"].append(name)
        elif name in named and named[name] - {"investigate"}:
            suites_in = ", ".join(sorted(named[name] - {"investigate"}))
            groups["regression"].append(f"{name} ({suites_in})")
        else:
            groups["none"].append(name)
    lines = [
        "regression (in a suite: copilot suite lean|nightly):",
        *(f"  {n}" for n in groups["regression"]),
        "investigate (measurements; copilot suite investigate, also every --compare variant"
        " but the value suite's, and banelings --drill):",
        *(f"  {n}" for n in groups["investigate"]),
        "you play (realtime): " + ", ".join(groups["you"]),
        "plays other scenarios (a suite's group of them in one game): "
        + ", ".join(groups["groups"]),
    ]
    if groups["none"]:
        lines.append("in no suite yet: " + ", ".join(groups["none"]))
    return "\n".join(lines)


def _cmd_suite(args: argparse.Namespace) -> int:
    """A named list of game tests (scenarios/suite.py). It takes no game slot itself: each item
    is its own copilot command and takes its own."""
    from scenarios.suite import describe, load_suites, run_suite

    suites = load_suites()
    if args.name is None:
        print(describe(suites))
        return 0
    if args.name not in suites:
        print(f"[suite] no suite {args.name!r}; there are: {', '.join(suites)}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    chosen = suites[args.name]
    if args.changed is not None or args.dry_run:
        if args.changed is None or args.only or args.name != "lean":
            print("[suite] --changed [REF] picks from lean alone, not with --only; --dry-run "
                  "goes with --changed", file=sys.stderr)  # fmt: skip
            return EXIT_CONFIG_ERROR
        from scenarios.changed import run_changed  # git runs there (rule 5: not in copilot/)

        return run_changed(args.changed, dry_run=args.dry_run)
    only = {n.strip() for n in args.only.split(",") if n.strip()} if args.only else None
    unknown = sorted((only or set()) - {i.name for s in chosen.streams for i in s})
    if unknown or only == set():  # nothing to run would pass as "0 of 0 passed"
        names = ", ".join(i.name for s in chosen.streams for i in s)
        print(f"[suite] {args.name} has no item {unknown or args.only!r}; it has: {names}")
        return EXIT_CONFIG_ERROR
    from copilot.no_sc2 import refuse_if_set

    refuse_if_set(f"suite {args.name}")  # its items would each refuse anyway (no_sc2.py)
    from scenarios.changed import evened, load_walls

    return run_suite(chosen, streams=evened(chosen, load_walls(), only))


def _cmd_runs(args: argparse.Namespace) -> int:
    from copilot.telemetry import runs as index

    if args.action == "prune":
        return _prune_runs(dry_run=args.dry_run)
    if args.dry_run:
        print("--dry-run goes with prune: copilot runs prune --dry-run", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    records = index.load_runs()
    if args.kind:
        records = [r for r in records if r.get("kind") == args.kind]
    print(index.format_runs(records[-args.last :] if args.last > 0 else records))
    return 0


def _prune_runs(*, dry_run: bool) -> int:
    """`copilot runs prune [--dry-run]`: old replays and map copies out of runs/ now, and old
    test runs whole, by the rules each game's start follows (copilot/telemetry/prune.py), with
    config/default.yaml's `runs` numbers (runs.prune off or not: you asked). Every folder is
    opened, the ones a game's start passes over too, and every old test run goes (a game's start
    stops after LAUNCH_BUDGET_S)."""
    from copilot import runner
    from copilot.config import load_config, user_config_path
    from copilot.telemetry.prune import prune, report

    try:
        settings = load_config(user=user_config_path()).runs
    except (ValueError, OSError) as e:  # config/user.yaml (a pydantic error is a ValueError)
        print(f"config error:\n{e}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    keep, hours = settings.keep_replays, settings.test_replay_hours
    done = prune(
        runner.RUNS_DIR, keep, hours, days=settings.test_run_days, dry_run=dry_run, full=True
    )
    print("\n".join(report(done, runner.RUNS_DIR, keep, hours)), flush=True)
    return 1 if done.failures else 0


def _cmd_maps(args: argparse.Namespace) -> int:
    """make-team: a melee map copied with the teams' alliances in its script."""
    from copilot.config import TEAMMATE_MODES
    from copilot.team_maps import TEAMS, make_team_map, sides

    folder = preflight.maps_folder()
    source = preflight.find_map(folder, args.map) if folder is not None else None
    if folder is None or source is None:
        print(f"no map {args.map!r} in {folder or 'the Maps folder'}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    try:
        made = make_team_map(source, args.teams, folder, teammate=args.teammate)
    except ValueError as e:
        print(f"could not make it: {e}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    print(f"made {made}")
    mode = "" if args.teams == "2v2" else f"--mode {args.teams} "  # --teammate alone: 2v2
    if args.teammate or args.teams in TEAMMATE_MODES:
        print(
            f"  player 2 is the spotter's teammate; play it with {mode}--teammate --map {made.stem}"
        )
    else:
        print(f"  {sides(TEAMS[args.teams])}; play it with {mode}--map {made.stem}")
    return 0


def _cmd_maps_survey(args: argparse.Namespace) -> int:
    """survey: each map's ground read from SC2 once (runs/map-survey/), measured
    (copilot/map_terrain.py), the table saved in config/map_terrain.yaml and printed."""
    from copilot.config import REPO_ROOT
    from copilot.game_lock import DEFAULT_SLOTS, EXIT_BUSY, GameLockHeld
    from copilot.map_preview import read_preview, start_points
    from copilot.map_survey import SURVEY_DIR, survey
    from copilot.map_terrain import (
        Rules,
        across_row,
        load,
        measure,
        measure_across,
        read_raw,
        row,
        save,
        with_starts,
    )
    from copilot.start_pins import tied_sides
    from copilot.team_maps import slots_problem

    folder = preflight.maps_folder()
    if folder is None:
        print("no Maps folder", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    files = {f.stem: f for f in reversed(list(preflight.map_files(folder)))}
    if args.maps:
        names = list(args.maps)
    else:
        previews = {
            n: read_preview(f) for n, f in files.items() if not preflight.is_team_map_file(f)
        }
        names = [n for n, p in previews.items() if p is not None and (p.start_locations or 0) >= 3]
    unknown = [n for n in names if n not in files]
    if unknown:
        print(f"no map {', '.join(unknown)} in {folder}", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    out = REPO_ROOT / "runs" / SURVEY_DIR
    missing = [n for n in names if args.again or not (out / f"{n}.json").exists()]
    if missing:
        preflight.require(names[0])
        try:
            survey(missing, out, DEFAULT_SLOTS)
        except GameLockHeld as e:
            print(f"[copilot] {e}", flush=True)
            return EXIT_BUSY
    rules = Rules()
    rows = read_raw()
    for name in sorted(names):
        dump = out / f"{name}.json"
        if not dump.exists():
            print(f"  {name}: not read from SC2", flush=True)
            continue
        import mpyq

        archive = mpyq.MPQArchive(str(files[name]), listfile=False)
        objects = archive.read_file("Objects") or b""
        points = start_points(objects)
        terrain = with_starts(load(dump), points)
        info = archive.read_file("MapInfo") or b""
        hosts = [k for k in ("1v2", "1v3") if slots_problem(name, info, k) is None]
        rows[name] = row(measure(terrain), rules, hosts)
        if hosts and len(points) >= 4:  # every computer across
            ids = dict(enumerate(points))
            splits = [([ids[i] for i in a], [ids[i] for i in b]) for a, b in tied_sides(ids)]
            rows[name]["across"] = across_row(measure_across(terrain, splits), rules)
    save(rows, rules)
    print(_survey_table(rows))
    return 0


def _survey_table(rows: dict[str, dict[str, Any]]) -> str:
    from copilot.map_terrain import rank

    head = f"{'map':22s} {'starts':>6s} {'natural':>8s} {'main':>6s} {'near':>6s} {'rocks':>5s}"
    lines = [head + "  verdict"]
    for name in rank(rows):
        r = rows[name]
        show = lambda v: "-" if v is None else f"{v:.1f}"  # noqa: E731
        verdict = ", ".join(r["fits"]) if r["fits"] else f"no: {r['not']}"
        across = r.get("across")
        if across:  # every computer across
            verdict += f"; across: {', '.join(across['fits']) or 'no: ' + across['not']}"
        lines.append(
            f"{name:22s} {r['starts']:>6d} {show(r['nat_width']):>8s} {show(r['main_width']):>6s} "
            f"{show(r['near']):>6s} {r['rocks']:>2d}/{r['starts']:<2d}  {verdict}"
        )
    return "\n".join(lines)


def _cmd_preflight(args: argparse.Namespace) -> int:
    return preflight.main(verbose=args.verbose)


def _cmd_screens(args: argparse.Namespace) -> int:
    """The monitors and their --screen values (copilot/screens.py), and the one SC2's own window
    position is on."""
    from copilot.display import screen_lines

    for line in screen_lines():
        print(line)
    return 0


def _cmd_keytest(args: argparse.Namespace) -> int:
    from copilot.control.hotkeys import run_keytest

    return run_keytest(_load(args).hotkeys, args.seconds)


def _cmd_integrate(args: argparse.Namespace) -> int:
    from scenarios.integrate import run as run_integrate  # the rig: subprocess, git

    return run_integrate(
        args.branches, args.base, args.suite, args.only, args.apply, args.keep, args.changed
    )


def _in_a_game_slot(command: Command) -> Command:
    """`command` under a game slot of this machine (_with_game_lock, looked up when it runs)."""

    def run(args: argparse.Namespace) -> int:
        return _with_game_lock(command, args)

    return run


def _config_options() -> argparse.ArgumentParser:
    """--config: every command that loads the config (a parent parser: one definition)."""
    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("--config", type=Path, help=CONFIG_HELP)
    return options


def _lineup_options() -> argparse.ArgumentParser:
    """Who plays on which map, besides --race and --vs: play, autotest, simtest (teams.py)."""
    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("--mode", choices=MODES, help=MODE_HELP)
    options.add_argument("--ally", help=ALLY_HELP)
    options.add_argument("--teammate", action="store_true", help=TEAMMATE_HELP)
    options.add_argument("--difficulty", help=DIFFICULTY_HELP)
    options.add_argument("--ai-build", help=AI_BUILD_HELP)
    options.add_argument("--map", help=MAP_HELP)
    return options


def _language_options() -> argparse.ArgumentParser:
    """--lang: what the coach says and the start window shows (game.language). The game
    screen is English in both."""
    from copilot.config import LANGUAGES

    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("--lang", choices=LANGUAGES, help=LANG_HELP)
    return options


def _assist_options() -> argparse.ArgumentParser:
    """--assist: play, autotest, simtest, scenario (copilot/assists.py)."""
    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("--assist", action="append", help=ASSIST_HELP)
    return options


def _display_options() -> argparse.ArgumentParser:
    """--display: how SC2 opens (game.display_mode, copilot/display.py), and --screen: on
    which monitor (game.screen, copilot/screens.py). Only the commands a person plays take
    them: play, and scenario (its sandbox and --drill); autotest and simtest have no screen of
    anyone's to take (they are always windowed where SC2 keeps them)."""
    from copilot.config import DISPLAY_MODES

    options = argparse.ArgumentParser(add_help=False)
    options.add_argument("--display", choices=DISPLAY_MODES, help=DISPLAY_HELP)
    options.add_argument("--screen", type=_screen_value, metavar="VALUE", help=SCREEN_HELP)
    return options


def _screen_value(text: str) -> str:
    """--screen's value as game.screen keeps it; a wrong one is the parser's error (exit 2)."""
    from copilot.screens import normalize

    try:
        return normalize(text)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from e


def build_parser() -> argparse.ArgumentParser:
    """The command line. Each command's `func` runs it; the game commands take a game slot
    (play, autotest, simtest, a named scenario). The options several commands share come from
    one parent parser each."""
    config, lineup, assist = _config_options(), _lineup_options(), _assist_options()
    lang, display = _language_options(), _display_options()
    parser = argparse.ArgumentParser(prog="copilot", description="SC2 Spotter")
    sub = parser.add_subparsers(dest="command", required=True)
    preflight_cmd = sub.add_parser(
        "preflight", help="check that StarCraft II and the Simple64 map are in place"
    )
    preflight_cmd.add_argument(
        "--verbose", action="store_true", help="also the details for developers (dev: lines)"
    )
    preflight_cmd.set_defaults(func=_cmd_preflight)
    screens_cmd = sub.add_parser(
        "screens", help="list the monitors and their --screen values (and where SC2's window is)"
    )
    screens_cmd.set_defaults(func=_cmd_screens)
    keytest = sub.add_parser(
        "keytest",
        parents=[config],
        help="show what the spotter sees when you press a mouse button or key",
    )
    keytest.add_argument("--seconds", type=float, default=30.0, help="how long to listen")
    keytest.set_defaults(func=_cmd_keytest)

    window = sub.add_parser(
        "gui",
        parents=[lang, config],
        help="the start window: choose race, opponent, map and build, then play (remembered)",
    )
    window.add_argument(
        "--shortcut", action="store_true", help="make an 'SC2 Spotter' shortcut on the desktop"
    )
    window.set_defaults(func=_cmd_gui)
    images = sub.add_parser("images", help="pictures for the start window (images/README.md)")
    images_sub = images.add_subparsers(dest="images_command", required=True)
    official = images_sub.add_parser(
        "download",
        help="download Blizzard's official Terran, Protoss and Zerg emblems into images/ "
        "(asks first: they are Blizzard's art, for your own use)",
    )
    official.add_argument(
        "--overwrite", action="store_true", help="replace the pictures already in images/"
    )
    official.add_argument("--yes", action="store_true", help="agree without being asked")
    official.set_defaults(func=_cmd_images)

    game = [lineup, assist, lang, config]
    play = sub.add_parser(
        "play",
        parents=[*game, display],
        help="play a realtime game vs the computer with the spotter",
    )
    play.add_argument(
        "--race", help="your race: terran, protoss, zerg, random (default: game.race, terran)"
    )
    play.add_argument("--vs", help=VS_HELP)
    play.add_argument(
        "--build", help="build key (copilot builds), a build file, or none (default: the matchup's)"
    )
    play.set_defaults(func=_in_a_game_slot(_cmd_play))
    auto = sub.add_parser(
        "autotest",
        parents=game,
        help="unattended games with the spotter alone, each summary checked",
    )
    auto.add_argument("--race", help="the spotter's race, or random (default: game.race)")
    auto.add_argument(
        "--vs", help="1v1: computer race, or a list run back to back (zerg,terran); " + VS_HELP
    )
    auto.add_argument("--build", help="build key or file the coach follows (default: matchup's)")
    auto.add_argument("--games", type=int, default=1, help="how many games (default 1)")
    auto.add_argument(
        "--fast", action="store_true", help="no realtime: a quick smoke run (p95 not checked)"
    )
    auto.add_argument("--minutes", type=float, help="game minutes per game (autotest.minutes)")
    auto.add_argument(
        "--seed", type=int, help="SC2 random seed of game 1; game N: seed + N - 1 (autotest.seed)"
    )
    auto.set_defaults(func=_in_a_game_slot(_cmd_autotest))
    sim = sub.add_parser(
        "simtest",
        parents=game,
        help="a simulated player does what is not the spotter's job (fast, unattended)",
    )
    sim.add_argument("--race", help="the spotter's race (default: game.race)")
    sim.add_argument("--build", help="build key or file the player and coach follow")
    sim.add_argument("--vs", help=VS_HELP)
    sim.add_argument("--seed", type=int, help="the player's choices and SC2's (simtest.yaml seed)")
    sim.add_argument("--profile", help="careful, sloppy... (config/simtest.yaml profiles)")
    sim.add_argument("--minutes", type=float, help="game minutes (config/simtest.yaml minutes)")
    sim.add_argument(
        "--strict", action="store_true", help="any mark fails the run (exit 1; the suites use it)"
    )
    sim.add_argument(
        "--long",
        action="store_true",
        help="a one-off full game: limits.long_wall_s of wall time (8 min), not max_wall_s",
    )
    sim.set_defaults(func=_in_a_game_slot(_cmd_simtest))
    builds = sub.add_parser(
        "builds",
        parents=[config],
        help="list the build orders and the matchup defaults; --check: check build files",
    )
    builds.add_argument(
        "targets",
        nargs="*",
        metavar="FILE_OR_KEY",
        help="with --check: build files or keys (default: every file in builds/)",
    )
    builds.add_argument(
        "--check",
        action="store_true",
        help="check build files without a game: what the loader refuses, the tech order, the "
        "race, supply and time order, the plan, the words (exit 1 on an error)",
    )
    builds.add_argument(
        "--timeline",
        action="store_true",
        help="with --check: every build's steps, not only those named",
    )
    builds.add_argument(
        "--game",
        action="store_true",
        help="with --check KEY: then one unattended game (under 4 minutes) that plays the "
        "build; PASS when every step got done",
    )
    builds.add_argument("--vs", help="--game: the Computer's race (default: the build's first vs)")
    builds.add_argument(
        "--seed", type=int, help="--game: the player's and SC2's seed (simtest.yaml)"
    )
    builds.set_defaults(func=_cmd_builds)
    docs = sub.add_parser(
        "docs", help="the feature tables of README.md and README.zh.md, from the assists"
    )
    docs.add_argument(
        "--check", action="store_true", help="only say if they are out of date (exit 1)"
    )
    docs.set_defaults(func=_cmd_docs)

    scenario = sub.add_parser(
        "scenario",
        parents=[assist, lang, display, config],
        help="run an unattended scenario test (sandbox, --drill: you play)",
    )
    scenario.add_argument(
        "name",
        nargs="?",
        choices=sorted(SCENARIOS),
        metavar="NAME",
        help="no name: the scenarios by group; one of " + ", ".join(sorted(SCENARIOS)),
    )
    scenario.add_argument(
        "--compare", action="store_true", help="alternate behavior on/off trials (5 each)"
    )
    scenario.add_argument("--trials", type=int, help="trials (per group with --compare)")
    scenario.add_argument(
        "--gap", type=float, help="banelings: spawn distance from the marines (default 4.0)"
    )
    scenario.add_argument(
        "--drill",
        action="store_true",
        help="banelings: realtime waves near your base, for the manual grab-back check",
    )
    scenario.add_argument(
        "--effect", choices=["storm", "bile"], help="storm: which effect to cast (default storm)"
    )
    scenario.add_argument("--waves", type=int, help="sandbox: stop after this many waves")
    scenario.add_argument(
        "--race",
        choices=["terran", "protoss", "zerg"],
        help="gas, money, drain, gas_plan: one race (default: each); join: the race played "
        "(default terran)",
    )
    scenario.add_argument(
        "--matchup", help="kite: one matchup (default: all); restart: the mode (default 1v1)"
    )
    scenario.add_argument(
        "--realtime", action="store_true", help="building_group: in real time (default: not)"
    )
    scenario.set_defaults(func=_cmd_scenario)

    suite = sub.add_parser(
        "suite", help="run a named list of game tests (config/suites.yaml), two streams"
    )
    suite.add_argument("name", nargs="?", help="lean, nightly, investigate, realtime (none: list)")
    suite.add_argument("--only", help="just these items (comma list of item names)")
    suite.add_argument(
        "--changed",
        nargs="?",
        const="",
        metavar="REF",
        help="lean: only the items the changes can affect (config/changed.yaml): since the merge "
        "base with REF (default master) to the working tree; or A..B, A...B, C^! (one commit)",
    )
    suite.add_argument(
        "--dry-run", action="store_true", help="with --changed: print the pick and why, run nothing"
    )
    suite.set_defaults(func=_cmd_suite)
    integrate = sub.add_parser(
        "integrate",
        help="merge branches in a temporary worktree, check them there; --apply merges here",
    )
    integrate.add_argument("branches", nargs="+", help="the branches, merged in this order")
    integrate.add_argument(
        "--base", default="master", help="merged into (default master; --apply: not master)"
    )
    integrate.add_argument(
        "--suite", default="lean", choices=["lean", "nightly", "none"], help="games after pytest"
    )
    integrate.add_argument("--only", help="just these suite items (comma list)")
    integrate.add_argument(
        "--changed",
        action="store_true",
        help="lean: only the items the merged branches can affect (suite lean --changed BASE)",
    )
    integrate.add_argument(
        "--apply", action="store_true", help="if all passed: the same merges in this checkout"
    )
    integrate.add_argument("--keep", action="store_true", help="keep the temporary worktree")
    integrate.set_defaults(func=_cmd_integrate)
    runs = sub.add_parser(
        "runs", help="the last games (runs/index.jsonl): a table and totals across them"
    )
    runs.add_argument(
        "action",
        nargs="?",
        choices=["prune"],
        help="prune: delete old replays and map copies, and old test runs whole, now, as each "
        "game's start does (the config's runs section)",
    )
    runs.add_argument("--last", type=int, default=20, help="how many games (0: all; default 20)")
    runs.add_argument("--kind", help="only these: play, autotest or scenario")
    runs.add_argument(
        "--dry-run", action="store_true", help="with prune: say what would go, delete nothing"
    )
    runs.set_defaults(func=_cmd_runs)
    maps = sub.add_parser("maps", help="maps made in code (copilot/team_maps.py)")
    maps_sub = maps.add_subparsers(dest="maps_command", required=True)
    make_team = maps_sub.add_parser(
        "make-team",
        help="copy a melee map into Maps/Teams/Pinned with team alliances in its script",
    )
    make_team.add_argument("map", help="a melee map with enough start locations, e.g. Flat64")
    make_team.add_argument(
        "teams", choices=["2v2", "1v2", "1v3", "2v3", "2v4", "3v3", "4v4"], help="the teams"
    )
    make_team.add_argument(
        "--teammate",
        action="store_true",
        help="2v2 and 3v3: player 2 is the spotter's teammate (Maps/Teams/Pinned/MAP_2v2_teammate, "
        "MAP_3v3_teammate; 2v3 and 2v4 maps always are)",
    )
    make_team.set_defaults(func=_cmd_maps)
    survey = maps_sub.add_parser(
        "survey",
        help="each map's ground for 1v2/1v3: natural choke, rocks, island "
        "(config/map_terrain.yaml; starts SC2 for maps not read yet)",
    )
    survey.add_argument("maps", nargs="*", help="these maps (default: every one with 3+ starts)")
    survey.add_argument("--again", action="store_true", help="read the maps from SC2 again")
    survey.set_defaults(func=_cmd_maps_survey)
    get_melee = maps_sub.add_parser(
        "get-melee",
        help="download Blizzard's Melee map pack (Simple64...) into StarCraft II's Maps/Melee "
        "(asks you to accept Blizzard's AI and Machine Learning License; copilot/melee_pack.py)",
    )
    get_melee.add_argument(
        "--accept-license",
        action="store_true",
        help="you accept Blizzard's AI and Machine Learning License: do not ask",
    )
    get_melee.add_argument(
        "--lang", choices=["zh", "en"], help="the messages' language (default: Windows')"
    )
    get_melee.set_defaults(func=lambda a: importlib.import_module("copilot.melee_pack").cli(a))
    spike = sub.add_parser("spike", help="run one bot API spike (no id: list them)")
    spike.add_argument(
        "id",
        nargs="?",
        choices=sorted(SPIKES),
        metavar="ID",
        help="one of: " + ", ".join(sorted(SPIKES)),
    )
    spike.set_defaults(func=_cmd_spike)
    _players_first(parser, sub)
    return parser


# `copilot --help` lists the commands for players, in this order (any other command after
# them); the DEVELOPER_COMMANDS are under "for developers" below them, and run as ever.
PLAYER_COMMANDS = ("gui", "play", "preflight", "screens", "keytest", "maps", "runs", "builds")
DEVELOPER_COMMANDS = ("autotest", "simtest", "scenario", "suite", "integrate", "spike", "docs")
HELP_TOP = (
    "SC2 Spotter: a practice partner for StarCraft II games against the computer.\n"
    "Start with: uv run copilot gui (the start window), or uv run copilot play.\n"
    "Each command has its own help: uv run copilot COMMAND --help"
)
HELP_SETTINGS = "Your own settings: config/user.yaml (config/user.example.yaml shows how)."


def _players_first(parser: argparse.ArgumentParser, sub: Any) -> None:
    """`copilot --help` for a player: their commands, then the developer commands in a short
    list of their own (CONTRIBUTING.md has them). Only the help changes: argparse's list of
    the subcommands it shows (`_choices_actions`); `sub.choices` keeps every command."""
    shown = {action.dest: action for action in sub._choices_actions}
    first = [shown[name] for name in PLAYER_COMMANDS if name in shown]
    rest = [a for n, a in shown.items() if n not in PLAYER_COMMANDS + DEVELOPER_COMMANDS]
    sub._choices_actions[:] = first + rest
    sub.metavar = "COMMAND"
    parser._positionals.title = "commands"  # not "positional arguments"
    width = max(len(name) for name in DEVELOPER_COMMANDS)
    developers = [
        f"  {name:<{width}}  {shown[name].help}" for name in DEVELOPER_COMMANDS if name in shown
    ]
    parser.description = HELP_TOP
    developers.insert(0, "for developers (CONTRIBUTING.md), each with its own --help:")
    parser.epilog = "\n".join([HELP_SETTINGS, "", *developers])
    parser.formatter_class = argparse.RawDescriptionHelpFormatter


def main(argv: list[str] | None = None) -> int:
    if argv is not None:  # a test calling main(): the console is not the copilot's to change
        return _main(argv, None)
    # Run as a command, every command: QuickEdit off in its console window first, before the
    # imports and any print, back when the command ends (copilot/console.py)
    with quick_edit_off() as quick_edit:
        return _main(None, quick_edit)


def _main(argv: list[str] | None, quick_edit: QuickEdit | None) -> int:
    from copilot.config import REPO_ROOT
    from copilot.telemetry.runlog import RUN_LOG

    if argv is None:  # run as a command, not a test calling main(): copilot.log (runlog.py)
        RUN_LOG.install(crash_dir=REPO_ROOT / "runs")
    RUN_LOG.command = list(sys.argv[1:] if argv is None else argv)
    args = build_parser().parse_args(argv)
    if quick_edit is not None and quick_edit.changed and not quick_edit_wanted_off(args):
        quick_edit.restore()  # game.quick_edit_off false: the console window as it was
    command: Command = args.func
    return int(command(args))


def quick_edit_wanted_off(args: argparse.Namespace) -> bool:
    """game.quick_edit_off of the command's config (its --config, if it takes one); a config
    that does not load: true (the command itself reports it)."""
    from copilot.config import load_config

    try:
        config = load_config(getattr(args, "config", None), user=user_settings(args))
        return bool(config.game.quick_edit_off)
    except Exception:
        return True


def _cmd_autotest(args: argparse.Namespace) -> int:
    """`--vs zerg,terran,protoss`: the opponents back to back inside this one command, so under
    one acquisition of the machine's game lock (main holds it for the whole command); each
    opponent gets its matchup's default build. Every config is checked before any game."""
    from copilot.autotest import new_folder, run_autotest, total_line

    opponents = [o.strip().lower() for o in (args.vs or "").split(",") if o.strip()]
    configs = []
    if (args.mode or "1v1") != "1v1":  # --vs names one game's opponents, not a list of games
        configs.append(_load(args))
    for opponent in [] if configs else opponents or [None]:
        args.vs = opponent
        configs.append(_load(args))
    folder = new_folder() if len(configs) > 1 else None
    results = []
    for cfg in configs:
        race = cfg.game.opponent.race
        reports = run_autotest(
            cfg,
            games=args.games,
            realtime=not args.fast,
            minutes=args.minutes,
            seed=args.seed,
            folder=folder / f"vs-{race}" if folder is not None else None,
        )
        results.append((race, reports))
    ok = all(r.ok for _, reports in results for r in reports)
    if folder is not None:
        line = total_line(results)
        (folder / "total.txt").write_text(line + "\n", encoding="utf-8")
        print(f"[autotest] {line}; {folder}", flush=True)
    return 0 if ok else 1


def _cmd_simtest(args: argparse.Namespace) -> int:
    """A simulated player plays the build alongside the copilot (scenarios/simtest.py, the
    test rig, loaded here and not imported by the copilot)."""
    cfg = _load(args)
    module = importlib.import_module("scenarios.simtest")
    return int(
        module.run_simtest(
            cfg,
            profile=args.profile,
            seed=args.seed,
            minutes=args.minutes,
            strict=args.strict,
            long=args.long,
        )
    )


def exclusive_run(args: argparse.Namespace) -> bool:
    """Does this command need the whole machine (copilot/game_lock.py)? A person's game (play;
    the sandbox; the drill) and a realtime autotest (it measures step time) do; unattended fast
    tests share the game slots."""
    if args.command == "play":
        return True
    if args.command == "autotest":
        return not args.fast
    if args.command in ("simtest", "builds"):
        return False  # fast and unattended (builds --game): it shares the game slots
    if args.command == "scenario":
        return args.name == "sandbox" or bool(getattr(args, "drill", False))
    return True


def _with_game_lock(command: Callable[[argparse.Namespace], int], args: argparse.Namespace) -> int:
    """A game slot on this machine (copilot/game_lock.py), held for the whole command, so a
    scenario's several games run back to back in it; busy: EXIT_BUSY, SC2 not started. In a
    test run (SC2_COPILOT_NO_SC2, copilot/no_sc2.py) nothing is taken: a child `copilot play`
    a test spawned would otherwise hold the machine's real slots before the runner refused."""
    from copilot.config import load_config
    from copilot.game_lock import DEFAULT_SLOTS, EXIT_BUSY, GameLockHeld, game_lock
    from copilot.no_sc2 import refuse_if_set

    refuse_if_set(f"copilot {args.command}")
    try:
        config = load_config(getattr(args, "config", None), user=user_settings(args))
        slots = config.limits.game_slots
    except Exception:  # a broken config: the command itself reports it
        slots = DEFAULT_SLOTS
    try:
        with game_lock(exclusive=exclusive_run(args), slots=slots):
            return command(args)
    except GameLockHeld as e:
        print(f"[copilot] {e}", file=sys.stderr)
        return EXIT_BUSY


if __name__ == "__main__":
    sys.exit(main())
