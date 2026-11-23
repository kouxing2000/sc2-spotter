"""`copilot` command line (docs/design.md section 11).

copilot preflight                      check SC2, the map folder and Simple64
copilot keytest [--seconds 30]         show how each mouse button / key press is named
copilot play [--race terran] [--vs zerg] [--difficulty Medium] [--map Simple64] [--config F]
             [--build KEY|FILE|none]   the coach's build (default: the matchup's)
copilot builds                         list the build orders (keys for --build and !build)
copilot scenario banelings [--compare] [--trials N] [--gap D] [--drill]
copilot scenario storm [--effect storm|bile] [--trials N]
copilot scenario sandbox [--waves N]     realtime, you play with an army from the start
copilot spike [sN]                     Phase 0 spikes
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path
from typing import Any

from copilot import preflight
from scenarios import SCENARIOS
from spikes import SPIKES

COMPARE_TRIALS = 5  # section 10: "各跑 5 次"
EXIT_CONFIG_ERROR = 2
DRILL_WAVES = 6


def _cmd_spike(name: str | None) -> int:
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


def _load_unchecked(args: argparse.Namespace) -> Any:
    from copilot.config import load_config, with_overrides

    cfg = load_config(args.config)
    changes: dict[str, Any] = {}
    game: dict[str, Any] = {}
    opponent: dict[str, Any] = {}
    if getattr(args, "race", None):
        game["race"] = args.race
    if getattr(args, "map", None):
        game["map"] = args.map
    if getattr(args, "vs", None):
        opponent["race"] = args.vs
    if getattr(args, "difficulty", None):
        opponent["difficulty"] = args.difficulty
    if opponent:
        game["opponent"] = opponent
    if game:
        changes["game"] = game
    cfg = with_overrides(cfg, changes) if changes else cfg
    if getattr(args, "command", None) == "play":  # choose now, not after SC2 has started
        from copilot.coach.library import choose_build

        choice = str(args.build) if getattr(args, "build", None) else cfg.coach.build
        build = choose_build(
            choice, cfg.game.race, cfg.game.opponent.race, cfg.coach.default_builds
        )
        if build is not None and build.race != cfg.game.race:
            raise ValueError(f"build {build.name!r} is for {build.race}, you play {cfg.game.race}")
        cfg = with_overrides(cfg, {"coach": {"build": build.path if build else None}})
        label = f"{build.key} ({build.description or build.path})" if build else "none"
        print(f"[copilot] build: {label}", flush=True)
    elif cfg.coach.build:
        from copilot.coach.library import choose_build

        build = choose_build(cfg.coach.build, cfg.game.race, cfg.game.opponent.race, {})
        if build is not None and build.race != cfg.game.race:
            raise ValueError(f"build {build.name!r} is for {build.race}, you play {cfg.game.race}")
    return cfg


def _cmd_builds(args: argparse.Namespace) -> int:
    from copilot.coach.library import load_library

    cfg = _load(args)
    library = load_library()
    print(f"{'key':8} {'race':8} {'vs':26} {'steps':>5}  description")
    for b in library.builds:
        vs = "any" if len(b.vs) >= 4 else ",".join(b.vs)
        print(f"{b.key:8} {b.race:8} {vs:26} {len(b.steps):5}  {b.description}")
    for race, table in cfg.coach.default_builds.items():
        pairs = ", ".join(f"vs {opp}: {key}" for opp, key in table.items())
        print(f"default ({race}, coach.default_builds): {pairs}")
    for problem in library.problems:
        print(f"not loaded: {problem}")
    print("use: copilot play --build KEY (or none); in game: !build list, !build KEY, !army list")
    return 1 if library.problems else 0


def _cmd_play(args: argparse.Namespace) -> int:
    from copilot.runner import run_copilot_game

    cfg = _load(args)
    outcome = run_copilot_game(cfg, realtime=True, interactive=True)
    return 1 if outcome.error else 0


def _cmd_scenario(args: argparse.Namespace) -> int:
    if args.compare and args.drill:
        print("--compare and --drill do not mix: a drill has no control group", file=sys.stderr)
        return EXIT_CONFIG_ERROR
    cfg = _load(args)
    module = importlib.import_module(SCENARIOS[args.name][0])
    default = COMPARE_TRIALS if args.compare else DRILL_WAVES if args.drill else 1
    trials = args.trials if args.trials is not None else default
    return int(
        module.run(
            cfg,
            compare=args.compare,
            trials=trials,
            gap=args.gap,
            drill=args.drill,
            effect=args.effect,
            waves=args.waves,
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="copilot", description="SC2 Copilot")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("preflight", help="check that StarCraft II and the Simple64 map are in place")
    keytest = sub.add_parser(
        "keytest", help="show what the copilot sees when you press a mouse button or key"
    )
    keytest.add_argument("--seconds", type=float, default=30.0, help="how long to listen")
    keytest.add_argument("--config", type=Path, help="YAML file merged over config/default.yaml")

    play = sub.add_parser("play", help="play a realtime game vs the computer with the copilot")
    play.add_argument("--race", help="your race (default: game.race in the config)")
    play.add_argument("--vs", help="computer race: zerg, terran, protoss, random")
    play.add_argument("--difficulty", help="computer difficulty, e.g. Easy, Medium, Hard")
    play.add_argument("--map", help="map name (default: game.map, Simple64)")
    play.add_argument("--config", type=Path, help="YAML file merged over config/default.yaml")
    play.add_argument(
        "--build", help="build key (copilot builds), a build file, or none (default: the matchup's)"
    )
    builds = sub.add_parser("builds", help="list the build orders and the matchup defaults")
    builds.add_argument("--config", type=Path, help="YAML file merged over config/default.yaml")

    scenario = sub.add_parser("scenario", help="run an unattended scenario test")
    scenario.add_argument(
        "name", choices=sorted(SCENARIOS), metavar="NAME", help=", ".join(sorted(SCENARIOS))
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
    scenario.add_argument("--config", type=Path, help="YAML file merged over config/default.yaml")

    spike = sub.add_parser("spike", help="run one Phase 0 spike (no id: list them)")
    spike.add_argument(
        "id",
        nargs="?",
        choices=sorted(SPIKES),
        metavar="ID",
        help="one of: " + ", ".join(sorted(SPIKES)),
    )
    args = parser.parse_args(argv)

    if args.command == "preflight":
        return preflight.main()
    if args.command == "keytest":
        from copilot.control.hotkeys import run_keytest

        return run_keytest(_load(args).hotkeys, args.seconds)
    if args.command == "play":
        return _cmd_play(args)
    if args.command == "builds":
        return _cmd_builds(args)
    if args.command == "scenario":
        return _cmd_scenario(args)
    return _cmd_spike(args.id)


if __name__ == "__main__":
    sys.exit(main())
