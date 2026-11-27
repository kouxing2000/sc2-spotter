"""`copilot scenario together --matchup GROUP`: a group of config/suites.yaml played in one game
(test 8 of the code audit; Steven, 2026-11-27: "每次游戏启动其实挺浪费时间, 也浪费资源 ... 可以
一个里面包含多个相关的"). A group is an item of a suite's stream whose value is a list of items,
each a `scenario NAME [options]` of a trial scenario (its module has spec(): the Spec its run()
plays):

    - t-arena:              # one game: Terran in the arena
        - lowhp: scenario lowhp
          covers: [low_hp_retreat]
        - storm: scenario storm   # last: it turns debug upgrades on
          covers: [effect_dodge]

The parts play one after another in that game (scenarios/trials.py, run_together: each with its
own rig, switches, report and value rows, as alone); `copilot suite` runs a group as this one
command and shows each part on its own row (scenarios/suite.py). `copilot scenario storm` still
plays one part alone. `--matchup GROUP:A,B`: only those parts (copilot suite --only). With no
--matchup: the groups. A part's options are its own (--compare, --trials, --race, --effect,
--matchup, --gap); --assist and --config are the game's (this command's).
"""

from __future__ import annotations

import importlib

from copilot.config import Config
from scenarios import SCENARIOS
from scenarios.suite import Item, groups, load_suites
from scenarios.trials import Part, check_together, run_together


def part_of(cfg: Config, item: Item) -> Part:
    """The item's spec, as `copilot <its words>` would make it (copilot/main.py's options and
    defaults: --compare plays COMPARE_TRIALS a side)."""
    from copilot.main import COMPARE_TRIALS, build_parser

    try:
        args = build_parser().parse_args(list(item.args))
    except SystemExit as e:  # argparse said why on stderr
        raise ValueError(f"{item.name}: not a command: {' '.join(item.args)}") from e
    if args.command != "scenario" or args.name is None:
        raise ValueError(f"{item.name}: not a scenario: {' '.join(item.args)}")
    if args.drill or args.waves is not None or args.assist or args.config is not None:
        raise ValueError(f"{item.name}: --drill, --waves, --assist, --config are not a part's")
    module = importlib.import_module(SCENARIOS[args.name][0])
    make = getattr(module, "spec", None)
    if make is None:
        raise ValueError(f"{item.name}: {args.name} plays no trials spec (no spec())")
    trials = args.trials if args.trials is not None else COMPARE_TRIALS if args.compare else 1
    spec = make(
        cfg,
        compare=args.compare,
        trials=trials,
        gap=args.gap,
        effect=args.effect,
        race=args.race,
        matchup=args.matchup,
    )
    return Part(item.name, " ".join(item.args), spec)


def parts(cfg: Config, which: str) -> tuple[str, list[Part]]:
    """GROUP or GROUP:A,B: the group's name and its parts (all, or those named), in order."""
    name, _, only = which.partition(":")
    known = groups(load_suites())
    if name not in known:
        raise ValueError(f"no group {name!r}; there are: {', '.join(known) or 'none'}")
    items = known[name]
    wanted = [n.strip() for n in only.split(",") if n.strip()]
    unknown = sorted(set(wanted) - {i.name for i in items})
    if unknown:
        have = ", ".join(i.name for i in items)
        raise ValueError(f"{name} has no part {unknown}; it has: {have}")
    return name, [part_of(cfg, i) for i in items if not wanted or i.name in wanted]


def run(cfg: Config, *, matchup: str | None = None, **_: object) -> int:
    if not matchup:
        print("[together] --matchup GROUP (or GROUP:PART,PART); the groups:")
        for name, items in groups(load_suites()).items():
            print(f"  {name}: {', '.join(i.name for i in items)}")
        return 2
    try:
        name, chosen = parts(cfg, matchup)
        check_together(cfg, chosen)
    except ValueError as e:
        print(f"[together] {e}", flush=True)
        return 2
    return run_together(cfg, name, chosen)
