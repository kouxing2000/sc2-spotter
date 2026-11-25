"""SC2 games on this machine, across all worktrees and sessions (2026-11-22, Steven away for the
night: several sessions run games unattended; 2026-11-24, Steven: "同时跑两局").

Two slots (`limits.game_slots`, 2; 1 is the old one-game-at-a-time):
  - slot 1 is the file C:\\Users\\flash\\.sc2-copilot-game.lock (`LOCK_PATH`, the user's home),
    the only one older code knows; slot 2 is the same name + ".2". A slot is held by creating its
    file exclusively; the file says who took it (worktree folder, pid, command), when, and
    whether the run is exclusive.
  - an unattended test (a --fast autotest, a scenario) takes one free slot, slot 1 first: so an
    older copy of this file in another worktree still waits while slot 1 is held, and a test in
    slot 2 never blocks it.
  - an exclusive run takes every slot: a person's game (`play`, `start`, the window, sandbox,
    the drill) and a realtime autotest (it measures step time). A test does not start next to
    one either: not next to a record marked exclusive, nor next to an older record whose owner
    names a person's game (play, start, gui, sandbox, --drill).
  - no slot for us: GameLockHeld at once (no waiting); `copilot` exits with EXIT_BUSY (4). Do
    other work and try again later.
  - a slot not touched for STALE_S (30 min) is stale (its owner died) and is taken over. The
    owner touches its slots every HEARTBEAT_S (60 s) from a background thread while its game
    runs, so a long game (a 40-minute `play`) is never stale. Nothing of this runs in on_step.
  - only the owner's own slot files are removed at the end (the token in the file is checked).
Two games at once do not collide: burnysc2 picks free ports and its own temp folder for each SC2
and kills only the SC2 it started; run folders get -2, -3 when two start in the same second.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

from copilot.config import REPO_ROOT

LOCK_PATH = Path.home() / ".sc2-copilot-game.lock"
STALE_S = 30 * 60.0
HEARTBEAT_S = 60.0
EXIT_BUSY = 4
DEFAULT_SLOTS = 2
# An older record (no "exclusive" field) whose owner runs one of these is a person's game
PERSON_WORDS = (" play", " start", " gui", " sandbox", "--drill")


class GameLockHeld(RuntimeError):
    """No game slot for this run: other SC2 games hold them."""


def owner_label() -> str:
    """Who takes the lock: COPILOT_LOCK_OWNER, else the worktree folder and the command."""
    label = os.environ.get("COPILOT_LOCK_OWNER")
    if label:
        return label
    command = " ".join(os.path.basename(a) for a in sys.argv[:4])
    return f"{REPO_ROOT.name}: {command}"


def slot_paths(slots: int = DEFAULT_SLOTS) -> list[Path]:
    """Slot 1 is LOCK_PATH (older code knows only it), slot n is LOCK_PATH + ".n"."""
    base = LOCK_PATH
    return [base] + [base.with_name(f"{base.name}.{n}") for n in range(2, max(1, slots) + 1)]


def read_lock(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        return {}  # half written or garbage: still a lock
    return data if isinstance(data, dict) else {}


def _age_s(path: Path) -> float | None:
    try:
        return time.time() - path.stat().st_mtime
    except FileNotFoundError:
        return None


def _create(path: Path, record: dict[str, Any]) -> bool:
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=True)
    return True


def _record(label: str | None, exclusive: bool) -> dict[str, Any]:
    return {
        "owner": label or owner_label(),
        "pid": os.getpid(),
        "since": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
        "token": uuid.uuid4().hex,
        "exclusive": exclusive,
    }


def _held_text(held: dict[str, Any]) -> str:
    return f"{held.get('owner', '?')} (pid {held.get('pid', '?')}, since {held.get('since', '?')})"


def _try(path: Path, record: dict[str, Any], stale_s: float) -> tuple[bool, dict[str, Any]]:
    """Create the slot file (taking over a stale one): (True, {}), or (False, the holder's
    record; {} when it cannot be read)."""
    for _ in range(2):  # a second try after removing a stale file
        if _create(path, record):
            return True, {}
        age = _age_s(path)
        if age is None:
            continue  # released between the two calls
        if age <= stale_s:
            return False, read_lock(path) or {}
        with contextlib.suppress(FileNotFoundError):
            path.unlink()  # stale: its owner stopped touching it STALE_S ago
    return False, read_lock(path) or {}


def _is_exclusive(held: dict[str, Any]) -> bool:
    if "exclusive" in held:
        return bool(held["exclusive"])
    owner = f" {held.get('owner', '')}"
    return any(word in owner for word in PERSON_WORDS)  # an older record: guess from the command


def _busy(holders: list[tuple[Path, dict[str, Any]]]) -> GameLockHeld:
    names = "; ".join(_held_text(h) for _, h in holders) or "?"
    where = ", ".join(str(p) for p, _ in holders)
    return GameLockHeld(
        f"another SC2 game is running: {names}; try again later, or delete {where} if no game "
        "is running"
    )


def acquire_slots(
    paths: list[Path], exclusive: bool, stale_s: float = STALE_S, label: str | None = None
) -> tuple[dict[str, Any], list[Path]]:
    """Take every slot (exclusive) or one free slot, slot 1 first; or raise GameLockHeld.
    Returns the record written and the paths taken."""
    record = _record(label, exclusive)
    taken: list[Path] = []
    holders: list[tuple[Path, dict[str, Any]]] = []
    for path in paths:
        ok, held = _try(path, record, stale_s)
        if ok:
            taken.append(path)
            if not exclusive:
                break
            continue
        holders.append((path, held))
        if exclusive:
            break
    person = [(p, h) for p, h in holders if _is_exclusive(h)]
    if (exclusive and holders) or not taken or person:
        for path in taken:
            release(record, path)
        raise _busy(holders)
    if not exclusive:  # a test does not start next to a person's game in another slot
        others = [(p, read_lock(p)) for p in paths if p not in taken]
        person = [(p, h) for p, h in others if h is not None and _is_exclusive(h)]
        if person:
            for path in taken:
                release(record, path)
            raise _busy([(p, h or {}) for p, h in person])
    return record, taken


def acquire(path: Path, stale_s: float = STALE_S, label: str | None = None) -> dict[str, Any]:
    """One slot file (the old single lock): take it or raise GameLockHeld."""
    record, _ = acquire_slots([path], exclusive=True, stale_s=stale_s, label=label)
    return record


def release(record: dict[str, Any], path: Path) -> bool:
    """Remove the slot file if it is still ours; False when it is gone or someone else's."""
    held = read_lock(path)
    if held is None or held.get("token") != record["token"]:
        return False
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


_held: dict[str, Any] | None = None  # this process's lock: nested game_lock() reuses it


def beat_once(slots: list[Path], token: str) -> list[Path]:
    """One heartbeat: touch each slot that is still ours; returns the slots to keep beating.
    A slot stops only when its file is gone (removed by hand) or holds another session's token
    (taken over: we were stale). A read that fails ({}: an antivirus or an indexer had the file
    open) or a failing utime is tried again next beat: before, one bad read ended the
    heartbeat for good, and a game over STALE_S then looked stale (test audit, 2026-11-25)."""
    keep = []
    for slot in slots:
        held = read_lock(slot)
        if held is None:
            continue  # removed by hand
        other = held.get("token")
        if other and other != token:
            continue  # taken over
        keep.append(slot)
        with contextlib.suppress(OSError):
            os.utime(slot)
    return keep


@contextmanager
def game_lock(
    path: Path | None = None,
    stale_s: float = STALE_S,
    heartbeat_s: float = HEARTBEAT_S,
    label: str | None = None,
    exclusive: bool = True,
    slots: int | None = None,
) -> Iterator[dict[str, Any]]:
    """Hold a game slot for the block (`exclusive`: all of them; else one; `path`: just that
    one file, the old single lock). Re-entrant within a process: `copilot scenario gas` holds
    it across its three games, and each game's own game_lock() just reuses it, so no other
    session takes the slot in between (a nested call keeps the outer one's kind)."""
    global _held
    if _held is not None:
        yield _held
        return
    paths = [path] if path is not None else slot_paths(DEFAULT_SLOTS if slots is None else slots)
    record, taken = acquire_slots(paths, exclusive, stale_s, label)
    _held = record
    stop = threading.Event()

    def beat() -> None:
        alive = list(taken)
        while alive and not stop.wait(heartbeat_s):
            alive = beat_once(alive, record["token"])

    thread = threading.Thread(target=beat, name="sc2-game-lock", daemon=True)
    thread.start()
    try:
        yield record
    finally:
        _held = None
        stop.set()
        thread.join(timeout=1.0)
        for slot in taken:
            release(record, slot)
