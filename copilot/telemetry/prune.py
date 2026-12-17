"""Old replays and map copies out of runs/ (deviation 360). Steven, 2026-12-17:
"回放没有那么重要，我觉得第二天就可以删掉了，除非你自己觉得测试需要。
我觉得我们可以留最近 5 个回放以及对应的地图，其他都没有必要保留。"
Since deviation 359 every team game writes a 2-4 MB map copy beside its replay.

Two rules, by the run folder's name (config/default.yaml `runs`):

- Your games: the folders directly under runs/ named `<YYYYMMDD-HHMMSS>[-N]` (`copilot play`,
  the start window), `sandbox-<time>` and `drill-<name>-<time>` (the sandbox and the drill;
  PERSON_RUN). Of those that hold a replay or a map copy, the newest `keep_replays` by the time
  in the name keep them, the game being launched counted as one; in the older ones both go. A
  kept game started again by `!restart` on the same SC2 has its map copy in an earlier
  folder (summary.json `restart.from`): that copy stays too, or its replay would not open.
- Everything else under runs/, at any depth (scenario-*, simtest-*, suite-*, autotest/,
  spikes/): a replay or map copy last written more than `test_replay_hours` ago goes (at
  least an hour: other sessions' tests are running).

Only *.SC2Replay and *.SC2Map files are deleted. Never a folder, never another file
(events.jsonl, summaries, logs, screenshots stay: the games are analysed from them), never the
folder of the game being launched, never a link followed out of runs/, and never a root that is
not named `runs`. A file that cannot go (open, or already gone) is skipped and counted.

`at_launch` runs it as each game starts, before SC2 (copilot/runner.py `_run_locked`), and says
`[copilot] removed N old replays and M map copies (X MB)` when it removed something (the run's
`runs_pruned` event too); `copilot runs prune [--dry-run]` runs it by hand.

Speed: runs/ had 6,400 folders (2026-12-17); opening each took 0.65 s. A run folder writes its
replay and map copy while its game runs, minutes after the time in its name. So a folder whose
name has a time more than SETTLE_S ago (STAMP: `scenario-storm-20261201-100000`,
`game1-20261201-100000`) and that has no replay, map copy or link left anywhere under it is
done: its name goes into runs/prune-state.json and it is not opened again. Folders without a
time in the name (autotest/, spikes/, scratch/) are always opened. A folder's time as its
parent lists it can lag behind a file just added (seen on this NTFS), so it is not used.
`copilot runs prune` opens every folder again (FULL), and writes the list afresh.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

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
class Pruned:
    """What went (or would go, in a dry run): your older games' files and the rest's."""

    games: Tally = field(default_factory=Tally)  # your games older than the kept ones
    tests: Tally = field(default_factory=Tally)  # everything else older than the hours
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
        return bool(self.replays or self.maps)

    def line(self) -> str:
        """The console's one line (ASCII)."""
        verb = "would remove" if self.dry_run else "removed"
        text = f"{verb} {self.replays} old replays and {self.maps} map copies"
        text += f" ({self.size / MB:.1f} MB)"
        if self.failed:
            text += f"; {self.failed} could not be deleted"
        return text

    def record(self) -> dict[str, Any]:
        """The `runs_pruned` event."""
        return {
            "replays": self.replays,
            "maps": self.maps,
            "mb": round(self.size / MB, 1),
            "failed": self.failed,
            "kept": self.kept,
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


class _Walk:
    """One look through runs/: what goes, and the run folders done."""

    def __init__(
        self, root: Path, current: Path | None, hours: float, now: float, full: bool
    ) -> None:
        self.root = str(root)
        self.cutoff_ns = int((now - max(hours, MIN_HOURS) * 3600.0) * 1e9)
        self.settled_before = f"{datetime.fromtimestamp(now - SETTLE_S):{STAMP_FORMAT}}"
        self.current = self._relative(current)
        self.known = set() if full else _read_state(root / STATE_NAME)
        self.done: set[str] = set()  # this look's: known ones seen, and new ones
        self.old: list[tuple[str, int]] = []  # the rest's, older than the hours
        self.persons: dict[str, list[tuple[str, int]]] = {}  # your games with files
        self.current_person: str | None = None  # the game being launched, when it is yours
        self.opened = 0

    def _relative(self, path: Path | None) -> str | None:
        if path is None:
            return None
        try:
            rel = os.path.relpath(path, self.root)
        except ValueError:  # another drive
            return None
        return None if rel.startswith("..") else os.path.normcase(rel)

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


def prune(
    root: Path,
    keep: int,
    hours: float,
    *,
    current: Path | None = None,
    dry_run: bool = False,
    full: bool = False,
    now: float | None = None,
) -> Pruned:
    """Delete the old replays and map copies under `root` (runs/) by the two rules above;
    `current`: the game being launched (never touched; when it is yours, one of the kept);
    `full`: open every folder, the done ones too. A dry run deletes nothing, writes nothing."""
    started = time.perf_counter()
    done = Pruned(dry_run=dry_run)
    if root.name.lower() != ROOT_NAME:
        raise ValueError(f"only a folder named {ROOT_NAME!r} is pruned, not {root}")
    if not root.is_dir():
        return done
    walk = _Walk(root, current, hours, time.time() if now is None else now, full)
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
        done = prune(root, settings.keep_replays, settings.test_replay_hours, current=current)
    except Exception as e:  # the game goes on
        print(f"[copilot] old replays not cleaned up: {type(e).__name__}: {e}", flush=True)
        return None
    if done.removed or done.failed:
        print(f"[copilot] {done.line()}", flush=True)
        telemetry.emit("runs_pruned", **done.record())
    return done


def report(done: Pruned, root: Path, keep: int, hours: float) -> list[str]:
    """`copilot runs prune [--dry-run]`: what went (or would), by rule, and the games kept."""
    lines = [f"[copilot] {done.line()} in {root}" + ("; nothing deleted" if done.dry_run else "")]
    lines.append(
        f"  your games (runs\\<time>, sandbox-, drill-) with a replay or map copy: "
        f"{done.your_games}; the newest {keep} kept: {', '.join(done.kept) or 'none'}"
    )
    lines.append(f"  your older games: {done.games.text()}")
    lines.append(f"  everything else, older than {hours:g} h: {done.tests.text()}")
    lines.append(f"  {done.opened} folders opened in {done.seconds:.2f} s")
    return lines
