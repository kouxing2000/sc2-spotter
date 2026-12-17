"""Old replays and map copies out of runs/ (deviation 360), and old test runs whole (deviation
361). Steven, 2026-12-17: "回放没有那么重要，我觉得第二天就可以删掉了，除非你自己觉得测试需要。
我觉得我们可以留最近 5 个回放以及对应的地图，其他都没有必要保留。"
Since deviation 359 every team game writes a 2-4 MB map copy beside its replay.

Two rules for the replays and map copies, by the run folder's name (config/default.yaml `runs`):

- Your games: the folders directly under runs/ named `<YYYYMMDD-HHMMSS>[-N]` (`copilot play`,
  the start window), `sandbox-<time>` and `drill-<name>-<time>` (the sandbox and the drill;
  PERSON_RUN). Of those that hold a replay or a map copy, the newest `keep_replays` by the time
  in the name keep them, the game being launched counted as one; in the older ones both go. A
  kept game started again by `!restart` on the same SC2 has its map copy in an earlier
  folder (summary.json `restart.from`): that copy stays too, or its replay would not open.
- Everything else under runs/, at any depth (scenario-*, simtest-*, suite-*, autotest/,
  spikes/): a replay or map copy last written more than `test_replay_hours` ago goes (at
  least an hour: other sessions' tests are running).

These two delete only *.SC2Replay and *.SC2Map files. Never a folder, never another file
(events.jsonl, summaries, logs, screenshots stay: the games are analysed from them), never the
folder of the game being launched, never a link followed out of runs/, and never a root that is
not named `runs`. A file that cannot go (open, or already gone) is skipped and counted.

`at_launch` runs them as each game starts, before SC2 (copilot/runner.py `_run_locked`), and
says `[copilot] removed N old replays and M map copies (X MB)[, and K test runs older than D
days (Y MB)]` when it removed something (the run's `runs_pruned` event too); `copilot runs
prune [--dry-run]` runs them by hand.

Speed: runs/ had 6,400 folders (2026-12-17); opening each took 0.65 s. A run folder writes its
replay and map copy while its game runs, minutes after the time in its name. So a folder whose
name has a time more than SETTLE_S ago (STAMP: `scenario-storm-20261201-100000`,
`game1-20261201-100000`) and that has no replay, map copy or link left anywhere under it is
done: its name goes into runs/prune-state.json and it is not opened again. Folders without a
time in the name (autotest/, spikes/, scratch/) are always opened. A folder's time as its
parent lists it can lag behind a file just added (seen on this NTFS), so it is not used.
`copilot runs prune` opens every folder again (FULL), and writes the list afresh.

Test runs whole (deviation 361; Steven asked "why we keep so many runs" and chose "Yes, 7 days"
to "Delete test runs older than 7 days, keeping the ones the docs cite?"): a folder directly
under runs/ or runs/spikes/ with a time in its name (STAMP) that is not one of your games goes
whole, everything in it, once that time is more than `test_run_days` days ago (at least
MIN_DAYS: other sessions' runs). Folders without a time in the name (autotest/, map-survey/,
spikes/ itself) and your games never go. Kept, however old:
- the runs the checkout's docs cite (CITE_DIRS, CITE_FILES): the full time
  (`scenario-air_focus-20261217-092917`, `runs/20261216-134841`), a time alone (`-093227`,
  `（-114053）`: the same day's run of a nearby full cite; any day's run with that time is kept),
  a range (`…-125406` … `125434`, `…-192257` 到 `-192924`) and a name with * or …
  (`runs\\spikes\\r1-restart-*`, `simtest-protoss-20261215-…`; one that names more than
  GLOB_CAP folders and no day, like `scenario-*`, is a kind, not runs). No docs/ beside runs/:
  nothing goes;
- what the code reads back from runs/: the newest SUITE_RUNS_READ suite runs with a
  summary.json (scenarios/changed.py load_walls: each item's wall time for the suite's
  streams). The rest it reads has no time in its name (index.jsonl, map-survey/,
  start-last.json, image-cache/) or is read by a script given the run folder, which the docs
  cite (docs/2v2-spikes/s10y_sim_starts.py RUN_DIR);
- the game being launched and the folders it is in; a folder with a link or a junction
  anywhere in it (left whole, never followed).
A folder that fails part-way (a file open) keeps the rest and is counted; the next start tries
it again. At a game's start this rule deletes for at most LAUNCH_BUDGET_S, oldest first, and
leaves the rest to the next start; `copilot runs prune` has no limit. The replays rule then
passes over the folders gone (a dry run's too).
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import bisect
import json
import os
import re
import time
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from copilot.config import RunsConfig
    from copilot.telemetry.log import Telemetry

GAME_FILES = (".sc2replay", ".sc2map")  # the only files deleted (lower case)
REPLAY = ".sc2replay"
# a game you play (copilot/runner.py new_run_dir: play and the start window no prefix, the
# sandbox `sandbox`, the drill `drill-banelings`), directly under runs/: the time, the -N
# a second game in the same second gets
PERSON_RUN = re.compile(r"(?:sandbox-|drill-[a-z0-9_]+-)?(\d{8}-\d{6})(?:-(\d+))?", re.ASCII)
STAMP = re.compile(r"(?<!\d)(\d{8}-\d{6})(?!\d)", re.ASCII)  # a run folder's time (local)
STAMP_FORMAT = "%Y%m%d-%H%M%S"  # runner.new_run_dir's
ROOT_NAME = "runs"  # the only folder name pruned (a misplaced root does nothing)
STATE_NAME = "prune-state.json"  # in runs/: the run folders done, not opened again
SETTLE_S = 24 * 3600.0  # a run folder this old by its name, with nothing left, is done
MIN_HOURS = 1.0  # tests younger than this are never touched (others run at the same time)
MB = 1024 * 1024
RESTART_CHAIN = 100  # !restart folders followed back for a map copy, at most

# test runs whole (deviation 361)
DAY_S = 24 * 3600.0
MIN_DAYS = 2.0  # test runs younger than this are never deleted (other sessions' are running)
TEST_PARENTS = ("", "spikes")  # runs/ and runs/spikes/: the test runs directly in them
# at a game's start: test runs deleted for at most this long, the oldest first; the rest wait for
# the next start (about 1.4 ms a folder, 2026-12-17: some 300 a start)
LAUNCH_BUDGET_S = 0.5
# the suite's streams are evened by each item's last wall time in the newest suite runs with a
# summary.json (scenarios/changed.py load_walls, HISTORY): those stay
SUITE_RUNS_READ = 40
SUITE_RUN = re.compile(r"(\d{8}-\d{6})$", re.ASCII)  # load_walls's: a suite run's time, last
CITE_DIRS = ("docs",)  # the checkout's: every text file in them, any depth
CITE_FILES = ("*.md", "config/*.yaml")  # README.md, README.zh.md, ...; the config's comments
CITE_SUFFIXES = frozenset({".md", ".py", ".yaml", ".yml", ".txt", ".ps1"})
GLOB_CAP = 100  # a cite with * or … naming more folders than this and no day: a kind, not runs
# why an old test run stayed (Folders.kept), in this order
CITED = "cited"  # its full time in a doc
CITED_TIME = "cited_time"  # its time alone (`-093227`)
CITED_RANGE = "cited_range"  # in a range of times (`…-125406` … `125434`)
CITED_GLOB = "cited_glob"  # a name with * or … (`r1-restart-*`)
SUITE = "suite"  # one of the suite runs load_walls reads
CURRENT = "current"  # the game being launched is in it
LINK = "link"  # a link or a junction in it (or it is one)
NO_DOCS = "no_docs"  # no docs/ beside runs/, or one could not be read: nothing deleted
REMOVED, FAILED, GONE = "removed", "failed", "gone"  # one test run's end (GONE: by another)
KEPT_TEXT = {
    CITED: "cited by full time",
    CITED_TIME: "cited by time alone",
    CITED_RANGE: "in a cited range",
    CITED_GLOB: "cited with * (or an ellipsis)",
    SUITE: f"read by the suite (its newest {SUITE_RUNS_READ} runs' wall times)",
    CURRENT: "the game starting",
    LINK: "holding a link",
    NO_DOCS: "no docs to read",
}


@dataclass
class Tally:
    replays: int = 0
    maps: int = 0
    size: int = 0  # bytes

    def add(self, path: str, size: int) -> None:
        if path.lower().endswith(REPLAY):
            self.replays += 1
        else:
            self.maps += 1
        self.size += size

    def text(self) -> str:
        return f"{self.replays} replays and {self.maps} map copies ({self.size / MB:.1f} MB)"


@dataclass
class Folders:
    """The test runs (deviation 361): those that went whole (or would, in a dry run), and why
    the old ones left stayed."""

    days: float = 0.0  # older than this by the time in the name (0: the rule is off)
    removed: int = 0
    size: int = 0  # bytes
    failed: int = 0  # stopped part-way (a file open): the rest of it stays
    left: int = 0  # old, not reached in the time a game's start gives (LAUNCH_BUDGET_S)
    recent: int = 0  # younger than the days
    kept: dict[str, int] = field(default_factory=dict)  # old ones that stay, by why (CITED, ...)
    sources: int = 0  # the doc files read for cites
    broad: list[str] = field(default_factory=list)  # cites with * that name a kind (GLOB_CAP)
    seconds: float = 0.0

    @property
    def old(self) -> int:
        return self.removed + self.failed + self.left + sum(self.kept.values())

    def keep(self, why: str) -> None:
        self.kept[why] = self.kept.get(why, 0) + 1


@dataclass
class Pruned:
    """What went (or would go, in a dry run): your older games' files, the rest's, and the old
    test runs whole."""

    games: Tally = field(default_factory=Tally)  # your games older than the kept ones
    tests: Tally = field(default_factory=Tally)  # everything else older than the hours
    folders: Folders = field(default_factory=Folders)  # test runs older than the days
    kept: list[str] = field(default_factory=list)  # your games whose files stay, newest first
    your_games: int = 0  # your games that held a replay or map copy (this one counted)
    failed: int = 0  # files that could not be deleted (open, or read-only)
    opened: int = 0  # folders looked into (the rest were done)
    seconds: float = 0.0
    dry_run: bool = False

    @property
    def replays(self) -> int:
        return self.games.replays + self.tests.replays

    @property
    def maps(self) -> int:
        return self.games.maps + self.tests.maps

    @property
    def size(self) -> int:
        return self.games.size + self.tests.size

    @property
    def removed(self) -> bool:
        return bool(self.replays or self.maps or self.folders.removed)

    @property
    def failures(self) -> int:
        """Files and test runs that could not be deleted."""
        return self.failed + self.folders.failed

    def line(self) -> str:
        """The console's one line (ASCII)."""
        verb = "would remove" if self.dry_run else "removed"
        text = f"{verb} {self.replays} old replays and {self.maps} map copies"
        text += f" ({self.size / MB:.1f} MB)"
        folders = self.folders
        if folders.removed:
            text += f", and {folders.removed} test runs older than {folders.days:g} days"
            text += f" ({folders.size / MB:.1f} MB)"
        if folders.left:
            text += f"; {folders.left} more old test runs at the next start"
        if self.failures:
            text += f"; {self.failures} could not be deleted"
        return text

    def record(self) -> dict[str, Any]:
        """The `runs_pruned` event."""
        return {
            "replays": self.replays,
            "maps": self.maps,
            "mb": round(self.size / MB, 1),
            "failed": self.failed,
            "kept": self.kept,
            "folders": self.folders.removed,
            "folders_mb": round(self.folders.size / MB, 1),
            "folders_failed": self.folders.failed,
            "folders_left": self.folders.left,
            "seconds": round(self.seconds, 3),
        }


def is_person_run(name: str) -> bool:
    return PERSON_RUN.fullmatch(name) is not None


def _order(name: str) -> tuple[str, int, str]:
    """A game you played, by the time in its folder name (then -N, then the name)."""
    match = PERSON_RUN.fullmatch(name)
    if match is None:
        return ("", 0, name)
    return (match.group(1), int(match.group(2) or 1), name)


def _stamped_before(name: str, before: str) -> bool:
    """Is the time in this run folder's name before `before` (both YYYYMMDD-HHMMSS: as text
    they sort as times)? No time in it: no."""
    match = STAMP.search(name)
    return match is not None and match.group(1) < before


def _link(entry: os.DirEntry[str]) -> bool:
    """A link or a junction: never followed (nothing outside runs/)."""
    return entry.is_symlink() or entry.is_junction()


def _game_file(entry: os.DirEntry[str]) -> bool:
    return entry.name.lower().endswith(GAME_FILES) and entry.is_file(follow_symlinks=False)


def _listing(path: str) -> list[os.DirEntry[str]] | None:
    try:
        with os.scandir(path) as listing:
            return list(listing)
    except OSError:
        return None


def _files_in(folder: str) -> Iterator[tuple[str, int]]:
    """Every replay and map copy under one of your game folders: (path, bytes)."""
    stack = [folder]
    while stack:
        for entry in _listing(stack.pop()) or []:
            try:
                if _link(entry):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(entry.path)
                elif _game_file(entry):
                    yield entry.path, entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue


def _read_state(path: Path) -> set[str]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(name) for name in data.get("done", [])}
    except (OSError, ValueError, TypeError, AttributeError):
        return set()  # none yet, or unreadable: every folder is opened


def _write_state(path: Path, done: set[str]) -> None:
    """Written whole, then moved in place; two launches at once: the last one's (a folder left
    out is only opened again)."""
    data = {
        "about": "copilot/telemetry/prune.py: run folders with no replay or map copy left, "
        "not opened again",
        "done": sorted(done),
    }
    temp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_text(json.dumps(data, indent=0), encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        with suppress(OSError):
            temp.unlink(missing_ok=True)


def _relative(root: str, path: Path | None) -> str | None:
    """A path under runs/ as runs/ lists it (normcase); None: none, or not under runs/."""
    if path is None:
        return None
    try:
        rel = os.path.relpath(path, root)
    except ValueError:  # another drive
        return None
    return None if rel.startswith("..") else os.path.normcase(rel)


class _Walk:
    """One look through runs/: what goes, and the run folders done."""

    def __init__(
        self,
        root: Path,
        current: Path | None,
        hours: float,
        now: float,
        full: bool,
        skip: frozenset[str] = frozenset(),
    ) -> None:
        self.root = str(root)
        self.cutoff_ns = int((now - max(hours, MIN_HOURS) * 3600.0) * 1e9)
        self.settled_before = f"{datetime.fromtimestamp(now - SETTLE_S):{STAMP_FORMAT}}"
        self.current = _relative(self.root, current)
        self.skip = skip  # test runs gone whole (or going, in a dry run): passed over
        self.known = set() if full else _read_state(root / STATE_NAME)
        self.done: set[str] = set()  # this look's: known ones seen, and new ones
        self.old: list[tuple[str, int]] = []  # the rest's, older than the hours
        self.persons: dict[str, list[tuple[str, int]]] = {}  # your games with files
        self.current_person: str | None = None  # the game being launched, when it is yours
        self.opened = 0

    def run(self) -> None:
        self.opened += 1
        for entry in _listing(self.root) or []:
            try:
                if _link(entry):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if is_person_run(entry.name):
                        self._person(entry)
                    else:
                        self._folder(entry, entry.name)
                elif _game_file(entry):
                    self._file(entry)
            except OSError:
                continue

    def _folder(self, entry: os.DirEntry[str], rel: str) -> bool:
        """Look into one folder under runs/. True: nothing is left under it (no replay or map
        copy staying, no link, nothing that could not be read)."""
        if os.path.normcase(rel) == self.current:
            return False  # the game being launched: never touched
        if rel in self.skip:
            return True
        if rel in self.known:
            self.done.add(rel)
            return True
        self.opened += 1
        entries = _listing(entry.path)
        clear = entries is not None
        for child in entries or []:
            try:
                if _link(child):
                    clear = False
                elif child.is_dir(follow_symlinks=False):
                    clear = self._folder(child, os.path.join(rel, child.name)) and clear
                elif _game_file(child) and self._file(child):
                    clear = False
            except OSError:
                clear = False
        if clear and _stamped_before(entry.name, self.settled_before):
            self.done.add(rel)
        return clear

    def _file(self, entry: os.DirEntry[str]) -> bool:
        """A replay or map copy of the rest: True when it stays (newer than the hours)."""
        stat = entry.stat(follow_symlinks=False)
        if stat.st_mtime_ns < self.cutoff_ns:
            self.old.append((entry.path, stat.st_size))
            return False
        return True

    def _person(self, entry: os.DirEntry[str]) -> None:
        if os.path.normcase(entry.name) == self.current:
            self.current_person = entry.name  # counted, never touched
            return
        files = list(_files_in(entry.path))
        if files:
            self.persons[entry.name] = files

    def not_done(self, path: str) -> None:
        """A file under these folders stayed (it could not be deleted): look again next time."""
        rel = os.path.relpath(os.path.dirname(path), self.root)
        while rel and rel != os.curdir:
            self.done.discard(rel)
            rel = os.path.dirname(rel)


def _restart_maps(root: Path, kept: list[str]) -> set[str]:
    """The map copies kept games need from earlier folders: a game `!restart` began again on
    the same map (RequestRestartGame) has none of its own; summary.json names the copy
    (`start_pins.map_copy`) and the game it came from (`restart.from`)."""
    needed: set[str] = set()
    for name in kept:
        folder, summary = name, _summary(root / name)
        copy = _field(summary, "start_pins", "map_copy")
        if not copy:
            continue
        for _ in range(RESTART_CHAIN):
            path = root / folder / copy
            if path.is_file():
                needed.add(os.path.normcase(str(path)))
                break
            came_from = _field(summary, "restart", "from")
            if not is_person_run(came_from):
                break
            folder, summary = came_from, _summary(root / came_from)
    return needed


def _summary(folder: Path) -> dict[str, Any]:
    try:
        data = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _field(summary: dict[str, Any], section: str, key: str) -> str:
    part = summary.get(section)
    value = part.get(key) if isinstance(part, dict) else None
    return value if isinstance(value, str) else ""


# ---------------------------------------------------------------- test runs whole (361)


@dataclass(frozen=True)
class _Run:
    """A test run: a time-named folder directly in runs/ or runs/spikes/, not one of yours."""

    rel: str  # as runs/ lists it: `scenario-storm-20261201-100000`, `spikes\\s9-20261201-...`
    path: str
    name: str
    stamps: tuple[str, ...]  # the times in its name (YYYYMMDD-HHMMSS)

    @property
    def newest(self) -> str:
        return max(self.stamps)


def _stamps(name: str) -> tuple[str, ...]:
    """The times in a folder's name that are times: a year 20xx, a month, a day, an hour, a
    minute and a second (checked by hand: strptime took 0.12 s for 4,700 names)."""
    out = []
    for stamp in STAMP.findall(name):
        month, day = int(stamp[4:6]), int(stamp[6:8])
        hour, minute, second = int(stamp[9:11]), int(stamp[11:13]), int(stamp[13:15])
        day_ok = stamp.startswith("20") and 1 <= month <= 12 and 1 <= day <= 31
        if day_ok and hour < 24 and minute < 60 and second < 60:
            out.append(stamp)
    return tuple(out)


def _test_runs(root: Path) -> tuple[list[_Run], list[str], list[_Run]]:
    """The test runs, every folder name directly in runs/ and runs/spikes/ (sorted, for cites
    with *), and the time-named links and junctions there (never followed, never deleted)."""
    runs: list[_Run] = []
    names: list[str] = []
    links: list[_Run] = []
    for parent in TEST_PARENTS:
        folder = os.path.join(str(root), parent) if parent else str(root)
        if parent and (os.path.islink(folder) or os.path.isjunction(folder)):
            continue  # runs/spikes a link: not followed
        for entry in _listing(folder) or []:
            try:
                link = _link(entry)
                if not link and not entry.is_dir(follow_symlinks=False):
                    continue  # a file (index.jsonl, crash-<time>.log): not a run
            except OSError:
                continue
            names.append(entry.name)
            stamps = _stamps(entry.name)
            if not stamps or is_person_run(entry.name):
                continue  # no time in the name (map-survey, autotest), or your game
            rel = os.path.join(parent, entry.name) if parent else entry.name
            (links if link else runs).append(_Run(rel, entry.path, entry.name, stamps))
    return runs, sorted(names), links


# what a doc's bytes are scanned with: every digit as 0 (a date, a time and a range found with
# bytes.find, much faster than a regular expression over 3 MB of docs)
_ZEROS = bytes(0x30 if 0x30 <= i <= 0x39 else i for i in range(256))
_NAME = frozenset(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")
_ELLIPSIS = "\u2026".encode()
_DATE = re.compile(rb"(?<![0-9])20[0-9]{6}(?![0-9])")
# after a time (full, or a day and the start of one): a range word and where the range ends, a
# time or a day and a time (`… `125434``, `到 `-192924``, `* 到 `-1015*`)
_RANGE = re.compile(
    rb"[*`'\" \t]{0,3}(?:\xe2\x80\xa6|\.\.\.|\xe2\x80\x93|\xe2\x80\x94|~|\xe5\x88\xb0|\xe8\x87\xb3)"
    rb"[`'\" \t*-]{0,4}(?:([0-9]{8})-)?([0-9]{4,6})(?![0-9])"
)


@dataclass
class Cites:
    """The runs a checkout's docs cite."""

    stamps: set[str] = field(default_factory=set)  # 20261217-092917: a run's full time
    times: set[str] = field(default_factory=set)  # 093227 (`-093227`): a time alone
    ranges: set[tuple[str, str]] = field(default_factory=set)  # (first, last), both kept
    prefixes: set[str] = field(default_factory=set)  # `r1-restart-*`: the name before * or …

    def read(self, data: bytes) -> None:
        """One doc's cites (its bytes: the docs are UTF-8; only ASCII is looked at)."""
        zeros = data.translate(_ZEROS)
        n = len(zeros)
        at = zeros.find(b"000000")
        while at != -1:
            if at and zeros[at - 1] == 0x30:  # inside a longer number
                at = zeros.find(b"000000", at + 1)
                continue
            end = at + 6
            while end < n and zeros[end] == 0x30:
                end += 1
            if end - at == 8 and end < n and zeros[end] == 0x2D:  # a day and a hyphen
                end = self._dated(data, zeros, at, end)
            elif end - at == 6 and not (
                at >= 9 and zeros[at - 1] == 0x2D and zeros[at - 9 : at - 1] == b"0" * 8
            ):
                time_ = data[at:end]
                if time_[:2] < b"24" and time_[2:4] < b"60" and time_[4:] < b"60":
                    self.times.add(time_.decode())
            at = zeros.find(b"000000", end)
        for mark in (b"*", _ELLIPSIS):
            at = data.find(mark)
            while at != -1:
                if at and data[at - 1] in _NAME:  # most are markdown's ** after a space
                    self._prefix(data, at, mark)
                at = data.find(mark, at + 1)

    def _dated(self, data: bytes, zeros: bytes, at: int, hyphen: int) -> int:
        """A day (data[at:hyphen]) and what follows the hyphen: a full time, or the start of one
        a range or a * goes on from. Returns where it ends."""
        end = hyphen + 1
        while end < len(zeros) and zeros[end] == 0x30:
            end += 1
        digits = end - hyphen - 1
        if digits == 6:
            self.stamps.add(data[at:end].decode())
        if digits <= 6:
            day = data[at:hyphen].decode()
            m = _RANGE.match(data, end, end + 40)
            if m is not None:
                last_day = m.group(1).decode() if m.group(1) else day
                first = data[at:end].decode().ljust(15, "0")
                last = f"{last_day}-{m.group(2).decode().ljust(6, '9')}"
                if last_day == day and first <= last:  # within a day
                    self.ranges.add((first, last))
        return end

    def _prefix(self, data: bytes, at: int, mark: bytes) -> None:
        """A name right before * or … (`r1-restart-*`): one ending in - or _, or with a day
        (`…-air-20261216-1009*`). Not markdown's ** (nothing but * before or after it)."""
        if mark == b"*" and data[at + 1 : at + 2] == b"*":
            return
        start = at
        while start and data[start - 1] in _NAME:
            start -= 1
        name = data[start:at]
        if len(name) >= 3 and (name[-1:] in (b"-", b"_") or _DATE.search(name)):
            self.prefixes.add(name.decode())

    def usable(self, names: list[str]) -> tuple[tuple[str, ...], list[str]]:
        """The prefixes that keep runs, and those that name a kind (more than GLOB_CAP of these
        sorted folder names, and no day: `scenario-*`, `simtest-terran-*`)."""
        keep, broad = [], []
        for prefix in sorted(self.prefixes):
            first = bisect.bisect_left(names, prefix)
            count = bisect.bisect_left(names, prefix + "\U0010ffff") - first
            if count > GLOB_CAP and not _DATE.search(prefix.encode()):
                broad.append(prefix)
            elif count:
                keep.append(prefix)
        return tuple(keep), broad

    def why(self, run: _Run, prefixes: tuple[str, ...]) -> str | None:
        """Why the docs keep this run (CITED, CITED_TIME, ...), or None."""
        if any(s in self.stamps for s in run.stamps):
            return CITED
        if any(s[9:] in self.times for s in run.stamps):
            return CITED_TIME
        if any(first <= s <= last for s in run.stamps for first, last in self.ranges):
            return CITED_RANGE
        if prefixes and run.name.startswith(prefixes):
            return CITED_GLOB
        return None


def _sources(checkout: Path) -> list[Path] | None:
    """The files whose cites keep test runs (CITE_DIRS any depth, CITE_FILES); None when the
    checkout has no docs/ (runs/ elsewhere: no test run is deleted)."""
    if not (checkout / CITE_DIRS[0]).is_dir():
        return None
    files: list[Path] = []
    for top in CITE_DIRS:
        for folder, _, names in os.walk(checkout / top):
            files += [Path(folder, n) for n in names if Path(n).suffix.lower() in CITE_SUFFIXES]
    for pattern in CITE_FILES:
        files += checkout.glob(pattern)
    return sorted(set(files))


def read_cites(checkout: Path) -> tuple[Cites, int] | None:
    """What the checkout's docs cite, and how many files said it; None: no docs/, or a doc
    that could not be read (no test run is deleted then)."""
    files = _sources(checkout)
    if files is None:
        return None
    cites = Cites()
    for path in files:
        try:
            cites.read(path.read_bytes())
        except OSError:
            return None
    return cites, len(files)


def _suite_read(root: Path, runs: list[_Run]) -> set[str]:
    """The suite runs scenarios/changed.py load_walls reads: the newest SUITE_RUNS_READ in
    runs/ named `suite-*<time>` that hold a summary.json."""
    found = []
    for run in runs:
        match = SUITE_RUN.search(run.name)
        if run.rel == run.name and run.name.startswith("suite-") and match:
            found.append((match.group(1), run.name))
    read: set[str] = set()
    for _, name in sorted(found, reverse=True):
        if (root / name / "summary.json").is_file():
            read.add(name)
            if len(read) >= SUITE_RUNS_READ:
                break
    return read


def _remove_folder(path: str, dry_run: bool) -> tuple[str, int]:
    """One test run whole: (REMOVED, bytes); (LINK, 0) when a link or a junction is anywhere in
    it (left whole, never followed); (FAILED, 0); (GONE, 0): another start got there first.
    Everything in it is read first; then the files go, then the folders, deepest first; the
    first error stops it (the rest stays)."""
    folders, files, size = [path], [], 0
    index = 0
    while index < len(folders):
        entries = _listing(folders[index])
        index += 1
        if entries is None:
            return (GONE, 0) if not os.path.lexists(path) else (FAILED, 0)
        for entry in entries:
            try:
                if _link(entry):
                    return LINK, 0
                if entry.is_dir(follow_symlinks=False):
                    folders.append(entry.path)
                else:
                    files.append(entry.path)
                    size += entry.stat(follow_symlinks=False).st_size
            except OSError:
                return FAILED, 0
    if dry_run:
        return REMOVED, size
    try:
        for file in files:
            with suppress(FileNotFoundError):
                os.remove(file)
        for folder in reversed(folders):
            with suppress(FileNotFoundError):
                os.rmdir(folder)
    except OSError:  # open, or read-only
        return FAILED, 0
    return REMOVED, size


def _prune_folders(
    root: Path,
    checkout: Path,
    current: str | None,
    days: float,
    now: float,
    budget_s: float | None,
    dry_run: bool,
    out: Folders,
) -> frozenset[str]:
    """The test runs older than `days` that nothing keeps, deleted whole, oldest first, until
    `budget_s` is spent (None: all). Returns those gone (or going, in a dry run)."""
    started = time.perf_counter()
    try:
        return _old_runs_out(root, checkout, current, days, now, budget_s, dry_run, out, started)
    finally:
        out.seconds = time.perf_counter() - started


def _old_runs_out(
    root: Path,
    checkout: Path,
    current: str | None,
    days: float,
    now: float,
    budget_s: float | None,
    dry_run: bool,
    out: Folders,
    started: float,
) -> frozenset[str]:
    days = max(days, MIN_DAYS)
    out.days = days
    before = f"{datetime.fromtimestamp(now - days * DAY_S):{STAMP_FORMAT}}"
    runs, names, links = _test_runs(root)
    old = []
    for run in runs:
        if run.newest >= before:
            out.recent += 1
        else:
            old.append(run)
    for link in links:
        if link.newest < before:
            out.keep(LINK)
    if not old:
        return frozenset()
    found = read_cites(checkout)
    if found is None:
        out.kept[NO_DOCS] = len(old)
        return frozenset()
    cites, out.sources = found
    prefixes, out.broad = cites.usable(names)
    suite: set[str] | None = None
    gone = set()
    for run in sorted(old, key=lambda r: (r.newest, r.rel)):
        rel = os.path.normcase(run.rel)
        if current is not None and (current == rel or current.startswith(rel + os.sep)):
            out.keep(CURRENT)
            continue
        why = cites.why(run, prefixes)
        if why is None and run.rel == run.name and run.name.startswith("suite-"):
            if suite is None:
                suite = _suite_read(root, runs)
            why = SUITE if run.name in suite else None
        if why is not None:
            out.keep(why)
            continue
        if budget_s is not None and time.perf_counter() - started > budget_s:
            out.left += 1
            continue
        result, size = _remove_folder(run.path, dry_run)
        if result == REMOVED:
            out.removed += 1
            out.size += size
        elif result == LINK:
            out.keep(LINK)
        elif result == FAILED:
            out.failed += 1
        if result in (REMOVED, GONE):
            gone.add(run.rel)
    return frozenset(gone)


def prune(
    root: Path,
    keep: int,
    hours: float,
    *,
    days: float = 0.0,
    current: Path | None = None,
    dry_run: bool = False,
    full: bool = False,
    now: float | None = None,
    budget_s: float | None = None,
    checkout: Path | None = None,
) -> Pruned:
    """Delete the old replays and map copies under `root` (runs/) by the two rules above, and
    the test runs older than `days` whole (0: none; at least MIN_DAYS) that the docs of
    `checkout` (runs/'s parent when None) do not cite and the code does not read, for at most
    `budget_s` (None: all of them); `current`: the game being launched (never touched; when it
    is yours, one of the kept); `full`: open every folder, the done ones too. A dry run
    deletes nothing, writes nothing."""
    started = time.perf_counter()
    done = Pruned(dry_run=dry_run)
    if root.name.lower() != ROOT_NAME:
        raise ValueError(f"only a folder named {ROOT_NAME!r} is pruned, not {root}")
    if not root.is_dir():
        return done
    clock = time.time() if now is None else now
    gone: frozenset[str] = frozenset()
    if days > 0:  # first: the replays rule then passes over the runs gone
        where = root.parent if checkout is None else checkout
        here = _relative(str(root), current)
        gone = _prune_folders(root, where, here, days, clock, budget_s, dry_run, done.folders)
    walk = _Walk(root, current, hours, clock, full, gone)
    walk.run()
    yours = sorted(walk.persons, key=_order, reverse=True)
    if walk.current_person is not None:
        yours = sorted([walk.current_person, *yours], key=_order, reverse=True)
    done.your_games = len(yours)
    done.kept = yours[: max(keep, 0)]
    if walk.current_person is not None and walk.current_person not in done.kept:
        done.kept.append(walk.current_person)  # keep_replays 0: this game's still
    needed = _restart_maps(root, done.kept)
    for name in yours:
        if name in done.kept or name not in walk.persons:
            continue
        for path, size in walk.persons[name]:
            if os.path.normcase(path) not in needed:
                _delete(path, size, done.games, done, dry_run)
    for path, size in walk.old:
        if not _delete(path, size, done.tests, done, dry_run):
            walk.not_done(path)
    if not dry_run and walk.done != walk.known:
        _write_state(root / STATE_NAME, walk.done)
    done.opened = walk.opened
    done.seconds = time.perf_counter() - started
    return done


def _delete(path: str, size: int, tally: Tally, done: Pruned, dry_run: bool) -> bool:
    """False: it is still there."""
    if not dry_run:
        try:
            os.remove(path)
        except FileNotFoundError:
            return True  # already gone (another game's launch got there first)
        except OSError:
            done.failed += 1  # open, or read-only: left
            return False
    tally.add(path, size)
    return True


def at_launch(
    settings: RunsConfig, root: Path, current: Path, telemetry: Telemetry
) -> Pruned | None:
    """As a game starts, before SC2 (copilot/runner.py): pruned, one line said and the run's
    `runs_pruned` event when something went. Never stops the game: a problem is one line."""
    if not settings.prune or root.name.lower() != ROOT_NAME:
        return None  # off, or not a runs/ folder (a test's own): nothing to say
    try:
        done = prune(
            root,
            settings.keep_replays,
            settings.test_replay_hours,
            days=settings.test_run_days,
            current=current,
            budget_s=LAUNCH_BUDGET_S,
        )
    except Exception as e:  # the game goes on
        print(f"[copilot] old replays not cleaned up: {type(e).__name__}: {e}", flush=True)
        return None
    if done.removed or done.failures:
        print(f"[copilot] {done.line()}", flush=True)
        telemetry.emit("runs_pruned", **done.record())
    return done


def report(done: Pruned, root: Path, keep: int, hours: float) -> list[str]:
    """`copilot runs prune [--dry-run]`: what went (or would), by rule, the games kept, and
    the old test runs kept, by why."""
    lines = [f"[copilot] {done.line()} in {root}" + ("; nothing deleted" if done.dry_run else "")]
    lines.append(
        f"  your games (runs\\<time>, sandbox-, drill-) with a replay or map copy: "
        f"{done.your_games}; the newest {keep} kept: {', '.join(done.kept) or 'none'}"
    )
    lines.append(f"  your older games: {done.games.text()}")
    lines.append(f"  everything else, older than {hours:g} h: {done.tests.text()}")
    lines += _folder_lines(done.folders, done.dry_run)
    lines.append(f"  {done.opened} folders opened in {done.seconds:.2f} s")
    return lines


def _folder_lines(folders: Folders, dry_run: bool) -> list[str]:
    if not folders.days:
        return ["  test runs: none deleted whole (runs.test_run_days 0)"]
    days = f"{folders.days:g} days"
    lines = [
        f"  test runs (time-named folders in runs\\ and runs\\spikes\\, not your games): "
        f"{folders.recent} under {days}, kept; {folders.old} older"
    ]
    verb = "would go" if dry_run else "went"
    kept = ", ".join(f"{KEPT_TEXT[k]} {folders.kept[k]}" for k in KEPT_TEXT if k in folders.kept)
    lines.append(
        f"  older than {days}: {folders.removed} {verb} ({folders.size / MB:.1f} MB); "
        f"kept: {kept or 'none'}"
    )
    if folders.failed or folders.left:
        lines.append(
            f"  could not be deleted: {folders.failed}; left for the next start: {folders.left}"
        )
    if folders.sources:
        broad = ", ".join(f"{p}*" for p in folders.broad)
        text = f"  cites read from {folders.sources} files in docs\\, *.md and config\\"
        lines.append(text + (f"; naming a kind, not runs: {broad}" if broad else ""))
    lines.append(f"  test runs looked at in {folders.seconds:.2f} s")
    return lines
