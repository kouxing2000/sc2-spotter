"""`copilot suite NAME`: a named list of game tests (config/suites.yaml), run unattended (test
audit, 2026-11-25; it replaces a script that lived in a scratchpad).

Each item is one `copilot` command, run as its own process, so each takes its own game slot
(copilot/game_lock.py) and keeps its own limits.max_wall_s. The suite's streams run in
parallel, the second a few seconds after the first; an item that finds both slots busy (exit
4) waits RETRY_S and tries again, up to MAX_TRIES. A simtest gets --strict. Each item's output
goes to a log in runs/suite-<name>-<time>/; after it, the run folders it names are read for the
game's refusals not on config/refusals.yaml (copilot/telemetry/refusals.py), which fail it.

Each try of an item may take limits.max_wall_s plus TIMEOUT_EXTRA_S (code audit, 2026-11-26: a
game stuck while SC2 started held the whole suite); past that the command and the SC2 it
started are killed (scenarios/processes.py).

The verdict per item: PASS (exit 0, nothing refused), FAIL (another exit), REFUSED (exit 0 but
the game refused something unexpected), BUSY (exit 4 to the end), NOT JUDGED (exit 5: a
scenario that ran without a verdict), TIMEOUT (killed at its deadline; exit -1 in the table).
The summary table is printed and written as summary.json; the suite exits 1 unless every item
passed.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import threading
import time
from dataclasses import asdict, dataclass, field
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


def load_suites(path: Path = SUITES) -> dict[str, Suite]:
    data = safe_load(path.read_text(encoding="utf-8")) or {}
    out: dict[str, Suite] = {}
    for name in data:  # in order: an include names an earlier suite
        spec = data[name]
        strict = bool(spec.get("strict", True))
        streams = [[parse_item(i, strict) for i in stream] for stream in spec.get("streams") or []]
        base = spec.get("include")
        if base is not None:
            earlier = out[base].streams
            width = max(len(earlier), len(streams))
            streams = [
                (earlier[i] if i < len(earlier) else []) + (streams[i] if i < len(streams) else [])
                for i in range(width)
            ]
        out[name] = Suite(name, str(spec.get("about", "")), streams, strict)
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


def table(outcomes: list[Outcome]) -> str:
    rows = [f"{'item':26} {'verdict':10} {'exit':>4} {'wall s':>7} {'tries':>5}  refused"]
    for o in outcomes:
        refused = ", ".join(f"{k} {n}" for k, n in o.refused.items())
        rows.append(
            f"{o.name:26} {o.verdict:10} {o.exit:>4} {o.wall_s:>7.1f} {o.tries:>5}  {refused}"
        )
    passed = sum(1 for o in outcomes if o.verdict == "PASS")
    rows.append(f"{passed} of {len(outcomes)} passed")
    return "\n".join(rows)


def run_suite(suite: Suite, only: set[str] | None = None, root: Path | None = None) -> int:
    folder = (root or REPO_ROOT / "runs") / f"suite-{suite.name}-{datetime.now():%Y%m%d-%H%M%S}"
    folder.mkdir(parents=True, exist_ok=True)
    streams = [[i for i in s if only is None or i.name in only] for s in suite.streams]
    outcomes: list[Outcome] = []
    lock = threading.Lock()
    limits = load_config().limits
    total = sum(len(s) for s in streams)
    print(f"[suite] {suite.name}: {total} items in {len(streams)} stream(s); logs in {folder}")

    def stream(items: list[Item], delay: float) -> None:
        time.sleep(delay)
        for item in items:
            o = run_item(item, folder, limits=limits)
            with lock:
                outcomes.append(o)
                extra = f" ({', '.join(o.refused)})" if o.refused else ""
                done = f"{len(outcomes)}/{total} {o.name}"
                print(f"[suite] {done}: {o.verdict}{extra} in {o.wall_s:.0f} s", flush=True)

    threads = [
        threading.Thread(target=stream, args=(items, i * STAGGER_S), daemon=True)
        for i, items in enumerate(streams)
        if items
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    order = {i.name: n for n, i in enumerate(i for s in streams for i in s)}
    outcomes.sort(key=lambda o: order.get(o.name, 0))
    text = table(outcomes)
    print("\n" + text)
    report: dict[str, Any] = {
        "suite": suite.name,
        "items": [asdict(o) for o in outcomes],
        "passed": all(o.verdict == "PASS" for o in outcomes),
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
