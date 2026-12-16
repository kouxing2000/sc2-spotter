"""`copilot suite NAME`: a named list of game tests (config/suites.yaml), run unattended (test
audit, 2026-11-25; it replaces a script that lived in a scratchpad).

Each item is one `copilot` command, run as its own process, so each takes its own game slot
(copilot/game_lock.py) and keeps its own limits.max_wall_s. The suite's streams run in
parallel, the second a few seconds after the first. `copilot suite NAME` spreads the commands
over as many streams as the suite has, the longest first by their last wall times
(scenarios/changed.py's evened; test review, 2026-12-16): the lists as written say how many
streams and where an item is listed, not the order it runs in. An item that finds both slots
busy (exit 4) waits RETRY_S and tries again, up to MAX_TRIES. A simtest gets --strict. Each
item's output goes to a log in runs/suite-<name>-<time>/; after it, the run folders it names are
read for the game's refusals not on config/refusals.yaml (copilot/telemetry/refusals.py), which
fail it.

Each try of an item may take limits.max_wall_s plus TIMEOUT_EXTRA_S (code audit, 2026-11-26: a
game stuck while SC2 started held the whole suite); past that the command and the SC2 it
started are killed (scenarios/processes.py).

The verdict per item: PASS (exit 0, nothing refused), FAIL (another exit), REFUSED (exit 0 but
the game refused something unexpected), BUSY (exit 4 to the end), NOT JUDGED (exit 5: a
scenario that ran without a verdict), TIMEOUT (killed at its deadline; exit -1 in the table).
The summary table is printed and written as summary.json; the suite exits 1 unless every item
passed.

A group (test 8 of the code audit, Steven 2026-11-27: "可以一个里面包含多个相关的"): an item
whose value is a list of items, each a `scenario NAME ...` of a trial scenario. Its items (the
parts) stay items of the stream (`Item.group` names the group: the covers check and the lists
read them as before), but run as one command, one game: `copilot scenario together --matchup
GROUP` (scenarios/together.py; `GROUP:A,B` for some of them, --only). The table has the group's
own row (the game: its wall time, refusals, tries) and each part's row under it, with the
part's verdict and its own wall time in the game; a part's log points to its own folder
(parts/<name>/ of the game's run folder), so scenarios/value.py reads it as a run of its own.
The group passes when the game and every part passed.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import threading
import time
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from copilot.config import REPO_ROOT, LimitsConfig, load_config, safe_load
from copilot.game_lock import EXIT_BUSY
from copilot.telemetry.refusals import unexpected
from scenarios.processes import run_until

SUITES = REPO_ROOT / "config" / "suites.yaml"
EXIT_NOT_JUDGED = 5  # a scenario that ran but judged nothing (banelings without --compare)
EXIT_TIMEOUT = -1  # not an exit: killed at its deadline (the table and summary.json show it)
# A try's deadline past limits.max_wall_s: Python and the config before the limit starts, and
# after it leaving the game and closing SC2 (the slowest lean item ran to the limit: 180 s)
TIMEOUT_EXTRA_S = 60.0
RETRY_S = 20.0
MAX_TRIES = 20
STAGGER_S = 10.0  # the second stream starts this much later (two SC2 starts at once are slow)
RUN_FOLDER = re.compile(r"\[copilot\] run folder: (.+)$")


@dataclass(frozen=True)
class Item:
    name: str
    args: tuple[str, ...]
    # the behavior, assist or feature ids the item exercises (tests/test_suite_covers.py:
    # every id in the code is in some lean item's list)
    covers: tuple[str, ...] = ()
    group: str = ""  # a group's part: the group's parts play in one game (the docstring)


@dataclass
class Suite:
    name: str
    about: str
    streams: list[list[Item]]
    strict: bool = True  # its simtests get --strict (false: a measurement, `value`)


@dataclass
class Outcome:
    name: str
    command: str
    exit: int
    verdict: str
    wall_s: float
    tries: int
    log: str
    refused: dict[str, int] = field(default_factory=dict)
    group: str = ""  # a part's row: its group
    parts: int = 0  # a group's own row: how many parts its game played


def parse_item(raw: dict[str, Any], strict: bool = True) -> Item:
    """One item. A simtest gets --strict (a fixed seed's game with a finding fails), unless
    the suite says `strict: false` (a measurement: the outcome counts, not the marks)."""
    raw = dict(raw)
    covers = tuple(str(c) for c in raw.pop("covers", None) or ())
    strict = bool(raw.pop("strict", strict))  # an item may say it too (nightly's value games)
    ((name, words),) = raw.items()
    args = shlex.split(words)
    if strict and args and args[0] == "simtest" and "--strict" not in args:
        args.append("--strict")
    return Item(str(name), tuple(args), covers)


def as_group(raw: dict[str, Any]) -> tuple[str, list[Any]] | None:
    """A group (its name and items) or None: an item whose only key holds a list."""
    if len(raw) != 1:
        return None
    ((name, value),) = raw.items()
    return (str(name), value) if isinstance(value, list) else None


def parse_stream(raw: list[dict[str, Any]], strict: bool = True) -> list[Item]:
    """A stream's items; a group's items in its place, each with `group` set."""
    out: list[Item] = []
    for entry in raw:
        group = as_group(entry)
        if group is None:
            out.append(parse_item(entry, strict))
            continue
        name, parts = group
        if not parts or any(c in name for c in ":,"):
            raise ValueError(f"group {name!r}: no items, or a ':' or ',' in its name")
        for part in parts:
            item = parse_item(part, strict)
            if item.args[:1] != ("scenario",) or any(c in item.name for c in ":,"):
                raise ValueError(f"group {name}: {item.name} is not a `scenario` item")
            out.append(replace(item, group=name))
    return out


def groups(suites: dict[str, Suite]) -> dict[str, list[Item]]:
    """Each group's parts, in order (a suite that includes another has its groups too: the same
    parts); ValueError if a name is two groups, or a group and an item."""
    out: dict[str, list[Item]] = {}
    items: set[str] = set()
    for suite in suites.values():
        mine: dict[str, list[Item]] = {}
        for stream in suite.streams:
            for item in stream:
                items.add(item.name)
                if item.group:
                    mine.setdefault(item.group, []).append(item)
        for name, parts in mine.items():
            if out.setdefault(name, parts) != parts:
                raise ValueError(f"group {name}: two groups of that name in {SUITES.name}")
    clash = sorted(set(out) & items)
    if clash:
        raise ValueError(f"{clash}: both a group and an item")
    return out


def load_suites(path: Path = SUITES) -> dict[str, Suite]:
    return parse_suites(safe_load(path.read_text(encoding="utf-8")) or {})


def parse_suites(data: dict[str, Any]) -> dict[str, Suite]:
    """The suites of config/suites.yaml's data (scenarios/changed.py reads an earlier one)."""
    out: dict[str, Suite] = {}
    for name in data:  # in order: an include names an earlier suite
        spec = data[name]
        strict = bool(spec.get("strict", True))
        streams = [parse_stream(stream, strict) for stream in spec.get("streams") or []]
        named = [run[0].group for s in streams for run in runs_of(s) if run[0].group]
        if len(named) != len(set(named)):
            raise ValueError(f"{name}: a group name used twice: {sorted(named)}")
        base = spec.get("include")
        if base is not None:
            earlier = out[base].streams
            width = max(len(earlier), len(streams))
            streams = [
                (earlier[i] if i < len(earlier) else []) + (streams[i] if i < len(streams) else [])
                for i in range(width)
            ]
        out[name] = Suite(name, str(spec.get("about", "")), streams, strict)
    groups(out)  # a name that is two groups, or a group and an item: ValueError
    return out


def run_folders(log_text: str) -> list[Path]:
    return [
        Path(m.group(1).strip()) for line in log_text.splitlines() if (m := RUN_FOLDER.search(line))
    ]


def refused_in(folders: list[Path]) -> dict[str, int]:
    """The game's unexpected refusals across these run folders' summaries."""
    out: dict[str, int] = {}
    for folder in folders:
        summary = folder / "summary.json"
        if not summary.is_file():
            continue
        try:
            ledger = json.loads(summary.read_text(encoding="utf-8")).get("ledger") or {}
        except (OSError, ValueError):
            continue
        for key, n in unexpected(ledger, folder.name).items():
            out[key] = out.get(key, 0) + n
    return out


def item_timeout_s(limits: LimitsConfig) -> float | None:
    """How long one try of an item may run (None: max_wall_s 0, no limit)."""
    return limits.max_wall_s + TIMEOUT_EXTRA_S if limits.max_wall_s > 0 else None


def item_command(item: Item) -> list[str]:
    return [sys.executable, "-m", "copilot.main", *item.args]


def verdict(code: int, refused: dict[str, int]) -> str:
    if code == EXIT_TIMEOUT:
        return "TIMEOUT"
    if code == EXIT_BUSY:
        return "BUSY"
    if code == EXIT_NOT_JUDGED:
        return "NOT JUDGED"
    if code != 0:
        return "FAIL"
    return "REFUSED" if refused else "PASS"


def run_item(
    item: Item,
    folder: Path,
    retry_s: float = RETRY_S,
    tries: int = MAX_TRIES,
    limits: LimitsConfig | None = None,
) -> Outcome:
    """`limits`: the limits the item's command runs under (default: the repo config's), whose
    max_wall_s sets each try's deadline (item_timeout_s)."""
    log = folder / f"{item.name}.log"
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    command = item_command(item)
    timeout_s = item_timeout_s(limits or load_config().limits)
    start = time.monotonic()
    code, n = EXIT_BUSY, 0
    while n < tries:
        n += 1
        with log.open("w", encoding="utf-8") as out:
            done = run_until(command, timeout_s=timeout_s, cwd=REPO_ROOT, env=env, out=out)
            if done is None:
                out.write(f"\n[suite] TIMEOUT: past {timeout_s} s, killed with its game\n")
        code = EXIT_TIMEOUT if done is None else done
        if code != EXIT_BUSY:
            break
        time.sleep(retry_s)  # both game slots busy: another session's game
    refused = refused_in(run_folders(log.read_text(encoding="utf-8", errors="replace")))
    return Outcome(
        item.name, "copilot " + " ".join(item.args), code, verdict(code, refused),
        round(time.monotonic() - start, 1), n, str(log), refused,
    )  # fmt: skip


def runs_of(items: list[Item]) -> list[list[Item]]:
    """A stream's commands: a group's parts (next to each other) as one, every other item alone."""
    out: list[list[Item]] = []
    for item in items:
        if item.group and out and out[-1][0].group == item.group:
            out[-1].append(item)
        else:
            out.append([item])
    return out


def group_item(parts: list[Item], every: int) -> Item:
    """The command of a group's game: all its parts (`every` of them), or these by name."""
    name = parts[0].group
    which = name if len(parts) == every else f"{name}:{','.join(p.name for p in parts)}"
    covers = tuple(dict.fromkeys(c for p in parts for c in p.covers))
    return Item(name, ("scenario", "together", "--matchup", which), covers)


def part_reports(log: Path) -> dict[str, dict[str, Any]]:
    """The parts' reports of a group's game (its scenario.json), by part name."""
    text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    folders = run_folders(text)
    for folder in reversed(folders):
        try:
            data = json.loads((folder / "scenario.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        return {str(r.get("part")): r for r in data.get("parts") or [] if isinstance(r, dict)}
    return {}


def part_code(verdict_text: str) -> int:
    """A part's exit as its command alone would give it (trials.exit_code's)."""
    if verdict_text == "PASS":
        return 0
    return EXIT_NOT_JUDGED if verdict_text.startswith("RAN") else 1


def run_group(
    parts: list[Item], folder: Path, every: int, limits: LimitsConfig | None = None
) -> list[Outcome]:
    """A group's game (one command, run_item's tries and deadline), then a row for each part:
    its verdict and wall time from the game's scenario.json, its log a pointer to its own folder
    (parts/<name>/); with no report (the game timed out, crashed, never got a slot) the game's
    verdict. The group's row passes when the game and every part passed."""
    game = run_item(group_item(parts, every), folder, limits=limits)
    reports = part_reports(Path(game.log))
    rows = []
    for item in parts:
        report = reports.get(item.name)
        log = folder / f"{item.name}.log"
        lines = [f"[suite] {item.name}: a part of {game.name}; the game's log is {game.log}"]
        if report is None:
            code, wall = (game.exit if game.exit != 0 else 1), 0.0
            text = game.verdict if game.verdict != "PASS" else "FAIL"
            lines.append(f"no report of this part in the game's scenario.json: {text}")
        else:
            words = str(report.get("verdict"))
            code, wall = part_code(words), float(report.get("wall_s") or 0.0)
            text = verdict(code, {})
            details = report.get("details")
            if details:
                lines.append(f"[copilot] run folder: {Path(str(details)).parent}")
            lines.append(f"verdict: {words}")
        log.write_text("\n".join(lines) + "\n", encoding="utf-8")
        command = "copilot " + " ".join(item.args)
        rows.append(
            Outcome(item.name, command, code, text, round(wall, 1), game.tries, str(log),
                    group=item.group)
        )  # fmt: skip
    if game.verdict == "PASS" and any(r.verdict != "PASS" for r in rows):
        game.verdict, game.exit = "FAIL", game.exit or 1
    game.parts = len(parts)
    return [game, *rows]


def table(outcomes: list[Outcome], elapsed_s: float | None = None) -> str:
    """Every item's row; a group's row (the game) with its parts' rows under it. The count is of
    the items (parts included), as before groups; the wall time of the commands (each game once)
    under it. elapsed_s: the suite from start to end. The streams run at the same time, so the
    commands' wall s added up is about twice that (lean's 2034.5 s added up was read as 31-34
    minutes; the suite took about 17, 2026-11-30)."""
    rows = [f"{'item':26} {'verdict':10} {'exit':>4} {'wall s':>7} {'tries':>5}  refused"]
    for o in outcomes:
        refused = ", ".join(f"{k} {n}" for k, n in o.refused.items())
        name = f"  {o.name}" if o.group else o.name
        name = f"{name} ({o.parts} in 1 game)" if o.parts else name
        rows.append(
            f"{name:26} {o.verdict:10} {o.exit:>4} {o.wall_s:>7.1f} {o.tries:>5}  {refused}"
        )
    items = [o for o in outcomes if not o.parts]
    passed = sum(1 for o in items if o.verdict == "PASS")
    rows.append(f"{passed} of {len(items)} passed")
    games = [o for o in outcomes if not o.group]
    if len(games) != len(items):
        bad = [o.name for o in games if o.parts and o.verdict != "PASS"]
        rows.append(
            f"{len(games)} commands (groups: {sum(1 for o in games if o.parts)}"
            + (f", not passed: {', '.join(bad)}" if bad else "")
            + f"), {sum(o.wall_s for o in games):.1f} wall s in all"
        )
    if elapsed_s is not None:
        rows.append(f"{elapsed_s:.1f} s from start to end (the streams run at the same time)")
    return "\n".join(rows)


def run_suite(
    suite: Suite,
    only: set[str] | None = None,
    root: Path | None = None,
    streams: list[list[Item]] | None = None,
    preface: str = "",
) -> int:
    """`streams`: these items in these streams instead of the suite's (`--changed` spreads its
    pick over them; a group's parts next to each other, in order); its groups' parts are counted
    in the suite's own streams. `preface`: written to changed.txt in the run folder."""
    folder = (root or REPO_ROOT / "runs") / f"suite-{suite.name}-{datetime.now():%Y%m%d-%H%M%S}"
    folder.mkdir(parents=True, exist_ok=True)
    if preface:
        (folder / "changed.txt").write_text(preface + "\n", encoding="utf-8")
    if streams is None:
        streams = [[i for i in s if only is None or i.name in only] for s in suite.streams]
    every: dict[str, int] = {}  # each group's parts in the suite (all of them: GROUP alone)
    for item in (i for s in suite.streams for i in s if i.group):
        every[item.group] = every.get(item.group, 0) + 1
    outcomes: list[Outcome] = []
    lock = threading.Lock()
    limits = load_config().limits
    total = sum(len(s) for s in streams)
    started = time.monotonic()
    print(f"[suite] {suite.name}: {total} items in {len(streams)} stream(s); logs in {folder}")

    def stream(items: list[Item], delay: float) -> None:
        time.sleep(delay)
        for run in runs_of(items):
            if run[0].group:
                done = run_group(run, folder, every[run[0].group], limits=limits)
            else:
                done = [run_item(run[0], folder, limits=limits)]
            with lock:
                for o in done:
                    outcomes.append(o)
                    extra = f" ({', '.join(o.refused)})" if o.refused else ""
                    n = sum(1 for x in outcomes if not x.parts)
                    which = f"{n}/{total} {o.name}"
                    which = f"{o.name} ({o.parts} in 1 game)" if o.parts else which
                    print(f"[suite] {which}: {o.verdict}{extra} in {o.wall_s:.0f} s", flush=True)

    threads = [
        threading.Thread(target=stream, args=(items, i * STAGGER_S), daemon=True)
        for i, items in enumerate(streams)
        if items
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    order: dict[str, float] = {}
    for n, i in enumerate(i for s in streams for i in s):
        order[i.name] = n
        if i.group:
            order.setdefault(i.group, n - 0.5)  # a group's row just before its parts
    outcomes.sort(key=lambda o: order.get(o.name, 0))
    elapsed = round(time.monotonic() - started, 1)
    text = table(outcomes, elapsed_s=elapsed)
    print("\n" + text)
    report: dict[str, Any] = {
        "suite": suite.name,
        "items": [asdict(o) for o in outcomes],
        "passed": all(o.verdict == "PASS" for o in outcomes),
        "elapsed_s": elapsed,
    }
    (folder / "summary.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (folder / "summary.txt").write_text(text + "\n", encoding="utf-8")
    return 0 if report["passed"] else 1


def describe(suites: dict[str, Suite]) -> str:
    lines = []
    for s in suites.values():
        n = sum(len(x) for x in s.streams)
        lines.append(f"{s.name}: {n} items, {len(s.streams)} stream(s) - {s.about}")
    return "\n".join(lines)
