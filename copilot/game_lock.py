"""One SC2 game at a time on this machine, across all worktrees and sessions (2026-11-22,
Steven away for the night: several sessions run games unattended).

`run_copilot_game` takes the lock before SC2 starts and gives it back when the game is over:
  - the lock is the file C:\\Users\\flash\\.sc2-copilot-game.lock (`LOCK_PATH`, the user's home),
    created exclusively; it holds who took it (worktree folder, pid, command) and when
  - held by someone else: GameLockHeld at once (no waiting); `copilot` exits with EXIT_BUSY (4).
    Do other work and try again later.
  - a lock not touched for STALE_S (30 min) is stale (its owner died) and is taken over. The
    owner touches it every HEARTBEAT_S (60 s) from a background thread while its game runs, so
    a long game (a 40-minute `play`) is never stale. Nothing of this runs in on_step (rule 5).
  - only the owner's own lock is removed at the end (the token in the file is checked).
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


class GameLockHeld(RuntimeError):
    """Another SC2 game holds the machine-wide lock."""


def owner_label() -> str:
    """Who takes the lock: COPILOT_LOCK_OWNER, else the worktree folder and the command."""
    label = os.environ.get("COPILOT_LOCK_OWNER")
    if label:
        return label
    command = " ".join(os.path.basename(a) for a in sys.argv[:4])
    return f"{REPO_ROOT.name}: {command}"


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


def acquire(path: Path, stale_s: float = STALE_S, label: str | None = None) -> dict[str, Any]:
    """Take the lock or raise GameLockHeld; returns the record written into it."""
    record = {
        "owner": label or owner_label(),
        "pid": os.getpid(),
        "since": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
        "token": uuid.uuid4().hex,
    }
    for _ in range(2):  # a second try after removing a stale lock
        if _create(path, record):
            return record
        age = _age_s(path)
        if age is None:
            continue  # released between the two calls
        if age <= stale_s:
            held = read_lock(path) or {}
            raise GameLockHeld(
                f"another SC2 game is running: {held.get('owner', '?')} (pid "
                f"{held.get('pid', '?')}, since {held.get('since', '?')}); try again later, "
                f"or delete {path} if no game is running"
            )
        with contextlib.suppress(FileNotFoundError):
            path.unlink()  # stale: its owner stopped touching it STALE_S ago
    raise GameLockHeld(f"could not take {path}: another session took it first")


def release(record: dict[str, Any], path: Path) -> bool:
    """Remove the lock if it is still ours; False when it is gone or someone else's."""
    held = read_lock(path)
    if held is None or held.get("token") != record["token"]:
        return False
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


_held: dict[str, Any] | None = None  # this process's lock: nested game_lock() reuses it


@contextmanager
def game_lock(
    path: Path | None = None,
    stale_s: float = STALE_S,
    heartbeat_s: float = HEARTBEAT_S,
    label: str | None = None,
) -> Iterator[dict[str, Any]]:
    """Hold the lock for the block. Re-entrant within a process: `copilot scenario banelings
    --compare` holds it across its ten games, and each game's own game_lock() just reuses it,
    so no other session starts a game in between."""
    global _held
    if _held is not None:
        yield _held
        return
    path = path if path is not None else LOCK_PATH
    record = acquire(path, stale_s, label)
    _held = record
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(heartbeat_s):
            held = read_lock(path)
            if held is None or held.get("token") != record["token"]:
                return  # taken over (we were stale) or removed by hand
            try:
                os.utime(path)
            except OSError:
                return

    thread = threading.Thread(target=beat, name="sc2-game-lock", daemon=True)
    thread.start()
    try:
        yield record
    finally:
        _held = None
        stop.set()
        thread.join(timeout=1.0)
        release(record, path)
