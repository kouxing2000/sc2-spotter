"""Everything a player can choose for a game shows in the start window, or is listed here with
why not (Steven, 2026-12-16: "你确保我们的游戏启动 UI 中，已经体现了我们新加的所有功能";
deviation 346). The audit that day found the 2v2 teammate (`--teammate`) and the team chat
(voice.chat: steps / all / off) missing, and the 2v3 teammate's row offering Zerg, which the
game refuses. In the style of tests/test_suite_covers.py: each kind of thing a player can pick
is read from where the code keeps it, the window's from what it is built of:

  chat switches   every `!word on|off` / `off|remind|auto` (copilot/control/names.py's MICRO,
                  MACRO and COACH_RULES, each race's chat_words, and the few parse_chat knows
                  by name: GENERAL_SWITCHES) -> a row of the Assists tab (the assists catalog:
                  tests/test_gui_assists_layout.py checks the tab lists it, one row each)
  modes           every Literal of the config with two values or more (a mode: macro.*.mode,
                  voice.chat, teammate.role...) -> an assist's config key, or the Game tab's own
                  (GAME_TAB)
  play's options  every option of `copilot play` -> in the command the window starts
                  (Choices.play_argv)
  lineups, builds every `--mode` (main.py) -> a lineup the Game tab's + and x make
                  (launcher.LINEUPS: deviation 352); every build of `copilot builds` -> the
                  coach build list of some lineup's matchup (build_options)

Something deliberately not in the window goes into NOT_IN_WINDOW with the reason: what nobody
switches (Steven prefers simple rules: no control for it), what is a test's, or what is set in
game. A sub-feature's switch of its own (test_suite_covers.FEATURES: kite.carrier,
auto_chrono.key_path...) needs no control: the window switches its feature; deviation 346's
table in docs/progress.md says why for each one of that day.
"""  # noqa: RUF002 (his words, with their full-width comma)

from __future__ import annotations

import argparse
import fnmatch
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel

from copilot.assists import catalog
from copilot.coach.library import load_library
from copilot.config import RACE_NAMES, load_config
from copilot.control import names
from copilot.control.chat import parse_chat
from copilot.launcher import (
    LINEUPS,
    RACES,
    Choices,
    Slot,
    build_options,
)
from copilot.main import build_parser
from copilot.races import get_race

CFG = load_config()
CATALOG = catalog(CFG)

# The switches parse_chat knows by name, not from a table: chat word -> (parse_chat's kind,
# the id it switches: the assist's where there is one), checked against parse_chat below
GENERAL_SWITCHES = {
    "on": ("master", "master"),  # !on / !off, the kill switch
    "voice": ("voice", "voice"),
    "coach": ("coach", "coach"),
    "group": ("group", "auto_group"),
    "reinforce": ("reinforce", "reinforce"),  # !reinforce off|remind|auto
}

# The Game tab's own config keys (not assists): the lineup (the side cards' + and x), the
# language switch, the display dropdown; the 2v2 teammate switch (game.allies[].controller,
# `--teammate`)
GAME_TAB = {
    "game.mode",
    "game.language",
    "game.display_mode",
    "game.allies.*.controller",
}

# Deliberately not in the window, and why: a switch's id, a config key (a pattern: * is one
# key), or a play option. Each must be real and not in the window (the last test).
NOT_IN_WINDOW = {
    # chat switches
    "master": "the kill switch in game (!off, mouse5); a game starts with the copilot on",
    "voice": "mute in game (!voice off, mouse4); a game starts with the voice on",
    # modes nobody switches before a game, or a test's
    "game.behavior_errors": "play isolates a broken behavior, tests raise: chosen by who runs",
    "game.opponent.controller": "an opponent is always SC2's Computer",
    "game.opponents.*.controller": "an opponent is always SC2's Computer",
    "teammate.role": "auto is Steven's 一个主防一个主攻 (Terran holds, Protoss attacks); "
    "attack and defend are a --config file's",
    "voice.keys_rate": "how slowly the voice spells a hotkey (B B); set once in the config",
    "telemetry.log_level": "the log's detail, for debugging",
    "behaviors.*.restore": "what a unit does after a lease: each behavior's own design",
    "macro.*.restore": "what a unit does after a lease: each behavior's own design",
    "races.*.*.restore": "what a unit does after a lease: each behavior's own design",
    "macro.auto_repair.repair_structures": "which buildings SCVs repair: the config's",
    "macro.auto_deploy.units.*.place": "where each unit sets up: the config's",
    # lineups (`--mode`) the side cards do not make (deviation 352)
    "3v3": "our side has two at most for now (Steven, 2026-12-16); --mode 3v3 still plays it",
    "4v4": "our side has two at most for now (Steven, 2026-12-16); --mode 4v4 still plays it",
}


# ---------------------------------------------------------------- what can be chosen


def chat_switches() -> dict[str, str]:
    """Every chat word that switches something -> the id it switches."""
    out = {**names.words(names.MICRO), **names.words(names.MACRO)}
    out |= names.words(names.COACH_RULES)
    for race in RACE_NAMES:
        out |= get_race(race).chat_words
    return {**out, **{word: switched for word, (_, switched) in GENERAL_SWITCHES.items()}}


def _literal(annotation: Any) -> tuple[Any, ...]:
    """A Literal's values (through Annotated and Optional); () when it is none."""
    origin = get_origin(annotation)
    if origin is Annotated:
        return _literal(get_args(annotation)[0])
    if origin is Literal:
        return get_args(annotation)
    if origin is Union:
        return next((v for a in get_args(annotation) if (v := _literal(a))), ())
    return ()


def _items(annotation: Any) -> type[BaseModel] | None:
    """The model a list or dict field holds, if it holds one."""
    args = [a for a in get_args(annotation) if isinstance(a, type) and issubclass(a, BaseModel)]
    for a in get_args(annotation):  # SerializeAsAny[...] and the like
        args += [b for b in get_args(a) if isinstance(b, type) and issubclass(b, BaseModel)]
    return args[0] if args else None


def config_modes(node: Any, kind: type[BaseModel], path: str = "") -> Iterator[str]:
    """Every field of the config that is one of two values or more (a Literal), as its dotted
    key; a list's or dict's items by their keys in `node` (the loaded config), else as *."""
    for name, info in kind.model_fields.items():
        here = f"{path}{name}"
        if len(_literal(info.annotation)) >= 2:
            yield here
            continue
        value = getattr(node, name, None) if node is not None else None
        if isinstance(value, BaseModel):
            yield from config_modes(value, type(value), here + ".")
        elif (
            isinstance(value, dict) and value and isinstance(next(iter(value.values())), BaseModel)
        ):
            for key, item in value.items():
                yield from config_modes(item, type(item), f"{here}.{key}.")
        elif (model := _items(info.annotation)) is not None:
            yield from config_modes(None, model, f"{here}.*.")
        elif isinstance(info.annotation, type) and issubclass(info.annotation, BaseModel):
            yield from config_modes(None, info.annotation, here + ".")


def play_options() -> set[str]:
    """`copilot play`'s options (their long names)."""
    sub = next(a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    play = sub.choices["play"]
    return {
        max(a.option_strings, key=len)
        for a in play._actions
        if a.option_strings and not isinstance(a, argparse._HelpAction)
    }


def cli_modes() -> tuple[str, ...]:
    sub = next(a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    mode = next(a for a in sub.choices["play"]._actions if "--mode" in a.option_strings)
    return tuple(mode.choices or ())


# ---------------------------------------------------------------- what the window has


def window_keys() -> set[str]:
    """The config keys the window sets: each assist's (the Assists tab) and the Game tab's."""
    return {".".join(a.path) for a in CATALOG.assists} | GAME_TAB


def window_options() -> set[str]:
    """The options in the commands the window starts: a 1v1 with everything chosen, a 2v2
    with the Computer and with the teammate, a 2v3 with a Protoss teammate."""
    one = Choices(
        "terran",
        "zerg",
        "Hard",
        "Rush",
        "Simple64",
        build="3rax",
        assists=(("auto_gas", "off"),),
        language="zh",
        display="windowed",
        screen="primary",
    )
    allies = (Slot("protoss", "Medium", "Macro"),) * 3
    two = replace(one, mode="2v2", map="Flat64_2v2", allies=allies)
    games = [one, two, replace(two, teammate=True), replace(two, mode="2v3", map="Slowdive_2v3")]
    return {a for g in games for a in g.play_argv(Path("my.yaml")) if a.startswith("--")}


def offered_builds() -> set[str]:
    library, cfg = load_library(), CFG
    return {
        o.value
        for race in RACES
        for vs in RACES
        for mode in LINEUPS
        for o in build_options(race, vs, library, cfg.default_builds(), None, mode)
    }


def covered(name: str, shown: set[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in shown)


def not_listed(names_: set[str]) -> list[str]:
    return sorted(n for n in names_ if not covered(n, set(NOT_IN_WINDOW)))


# ---------------------------------------------------------------- the tests


def test_the_general_switches_are_what_parse_chat_says() -> None:
    for word, (kind, _) in GENERAL_SWITCHES.items():
        action = parse_chat(f"!{word}" if kind == "master" else f"!{word} off")
        assert action is not None and action.kind == kind, (word, action)


def test_every_chat_switch_is_in_the_window() -> None:
    ids = {a.id for a in CATALOG.assists}
    missing = not_listed({i for i in chat_switches().values() if i not in ids})
    assert not missing, (
        f"switched in game but not in the start window: {missing}. Give it a row (an assist: "
        "copilot/assists.py), or NOT_IN_WINDOW here with the reason"
    )


def test_every_mode_of_the_config_is_in_the_window() -> None:
    modes = set(config_modes(CFG, type(CFG)))
    assert {"voice.chat", "teammate.role", "macro.auto_gas.mode", "game.mode"} <= modes
    assert "races.protoss.auto_chrono.mode" in modes  # a race's own
    missing = not_listed({m for m in modes if not covered(m, window_keys())})
    assert not missing, (
        f"a choice of the config's not in the start window: {missing}. Give it a control (an "
        "assist: copilot/assists.py, or the Game tab), or NOT_IN_WINDOW here with the reason"
    )


def test_every_option_of_play_is_in_the_windows_command() -> None:
    options = play_options()
    assert {"--teammate", "--assist", "--mode", "--display"} <= options
    missing = not_listed(options - window_options())
    assert not missing, (
        f"copilot play takes {missing}, which no game from the start window has. Give the "
        "window the choice (launcher.Choices.play_argv), or NOT_IN_WINDOW here with the reason"
    )


def test_every_mode_and_build_the_command_line_takes_is_offered() -> None:
    missing_lineups = not_listed(set(cli_modes()) - set(LINEUPS))
    assert not missing_lineups, f"--mode takes {missing_lineups}: no + and x make it"
    library = load_library()
    builds = {b.key for b in library.builds}
    assert {"carrierturtle", "teamcarrier", "masscarrier"} <= builds
    missing = not_listed(builds - offered_builds())
    assert not missing, f"builds in no matchup's list of the start window: {missing}"


def test_the_exceptions_are_real_and_still_needed() -> None:
    real = (
        set(chat_switches().values())
        | set(config_modes(CFG, type(CFG)))
        | play_options()
        | {b.key for b in load_library().builds}
        | set(cli_modes())
    )
    unknown = [n for n in NOT_IN_WINDOW if not any(fnmatch.fnmatchcase(r, n) for r in real)]
    assert not unknown, f"NOT_IN_WINDOW names nothing real: {unknown}"
    shown = window_keys() | {a.id for a in CATALOG.assists} | window_options() | set(LINEUPS)
    stale = [n for n in NOT_IN_WINDOW if n in shown]
    assert not stale, f"in the window now, take them out of NOT_IN_WINDOW: {stale}"
