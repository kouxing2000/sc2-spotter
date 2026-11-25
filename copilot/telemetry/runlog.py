"""copilot.log: a text log in each run folder (Steven, 2026-11-24: "make sure we have a mechanism
which have good logging for future improve opportunity and debug troubleshoot").

Everything the process writes to its console goes into the log too: our `[copilot]` lines and
the post-game summary, burnysc2's loguru lines, warnings, and every traceback (an uncaught
exception, a thread's, asyncio's, a game's error the runner catches, a behavior's isolated
error). Each line starts with the wall time and, during a game, the game time (the replay's
clock), then where it came from:

  20:28:29.677  3:12 out | [copilot] run folder: runs\\20261124-202801
  20:28:31.002  3:14 sc2 | INFO    sc2.main:_play_game_ai:150 - ...
  20:28:40.410  3:23 err | Traceback (most recent call last):
  20:28:40.410  3:23 log | (copilot's own notes: a behavior's error, a !bug mark)

How: `RUN_LOG.install()` (copilot/main.py, when run as a command, never in tests) puts a tee on
sys.stdout and sys.stderr. Until a game's run folder exists the lines are kept in memory (the
last KEEP_LINES). The runner's `open_run(run_dir)` writes them to run_dir/copilot.log and the
rest follows there, until the next run opens (a scenario's next game) or the process ends, so
the post-game summary is in it too. The caller only puts a line on a queue; a background
thread writes the file (rule 5: nothing blocking in on_step). Always UTF-8 (CLAUDE.md: this
Windows defaults to cp1252).

burnysc2 sends its loguru lines to the console at INFO (sc2/main.py); `open_run` keeps that and
adds the log file at `telemetry.log_level` (DEBUG: every step's requests, a lot).

A process that crashes before any game (an uncaught exception in the console menu, say) writes
what it kept to runs/crash-<time>.log. The window (copilot/gui.py) appends its own errors to
runs/start-gui-error.log.
"""

from __future__ import annotations

import atexit
import io
import os
import queue
import re
import sys
import threading
import time
from collections import deque
from contextlib import suppress
from datetime import datetime
from pathlib import Path
from types import TracebackType
from typing import Any, TextIO

LOG_NAME = "copilot.log"
KEEP_LINES = 5000  # kept before the run folder exists (the menu, preflight, the lock)
CONSOLE_LEVEL = "INFO"  # burnysc2's own (sc2/main.py adds sys.stdout at INFO)
# the log file's loguru lines: the time is the log line's own
FILE_FORMAT = "{level: <7} {name}:{function}:{line} - {message}"
ANSI = re.compile(r"\x1b\[[0-9;]*m")
_STOP = object()

# one line: wall time, game seconds (None outside a game), where from (out, err, sc2, log), text
Line = tuple[float, float | None, str, str]


def clock_text(seconds: float | None) -> str:
    """Game seconds as the game shows them: 192.4 -> "3:12"; None -> "-"."""
    if seconds is None:
        return "-"
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def format_line(line: Line) -> str:
    wall, game, source, text = line
    stamp = datetime.fromtimestamp(wall).strftime("%H:%M:%S.%f")[:-3]
    return f"{stamp} {clock_text(game):>5} {source} | {ANSI.sub('', text)}\n"


class _Writer:
    """One copilot.log, written by its own thread from a queue."""

    def __init__(self, path: Path, first: list[Line]) -> None:
        self.path = path
        self._queue: queue.SimpleQueue[object] = queue.SimpleQueue()
        for line in first:
            self._queue.put(line)
        self._thread = threading.Thread(target=self._run, name="copilot-log", daemon=True)
        self._thread.start()

    def put(self, line: Line) -> None:
        self._queue.put(line)

    def _run(self) -> None:
        with self.path.open("a", encoding="utf-8", errors="backslashreplace") as fh:
            while True:
                item = self._queue.get()
                if item is _STOP:
                    break
                if isinstance(item, threading.Event):  # flush(): everything before it is out
                    fh.flush()
                    item.set()
                    continue
                fh.write(format_line(item))  # type: ignore[arg-type]
                if self._queue.empty():
                    fh.flush()

    def flush(self, timeout: float = 5.0) -> None:
        done = threading.Event()
        self._queue.put(done)
        if self._thread.is_alive():
            done.wait(timeout)

    def close(self, timeout: float = 5.0) -> None:
        if self._thread.is_alive():
            self._queue.put(_STOP)
            self._thread.join(timeout)


class _Tee:
    """sys.stdout / sys.stderr: writes go to the console as before, and each complete line to
    the run log. Under pythonw (the desktop shortcut) there is no console: the log only."""

    def __init__(self, log: RunLog, stream: TextIO | None, source: str) -> None:
        self._log, self._stream, self._source = log, stream, source
        self._partial = ""
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        if self._stream is not None:
            with suppress(OSError, ValueError):  # a closed console must not stop the game
                self._stream.write(text)
        with self._lock:
            *lines, self._partial = (self._partial + text).split("\n")
        for line in lines:
            self._log.add(self._source, line.rstrip("\r"))
        return len(text)

    def flush(self) -> None:
        if self._stream is not None:
            with suppress(OSError, ValueError):
                self._stream.flush()

    def isatty(self) -> bool:
        return bool(self._stream is not None and self._stream.isatty())

    def fileno(self) -> int:
        if self._stream is None:
            raise OSError("no console")
        return self._stream.fileno()

    @property
    def encoding(self) -> str:
        return str(getattr(self._stream, "encoding", None) or "utf-8")

    @property
    def errors(self) -> str | None:
        return getattr(self._stream, "errors", None)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


class RunLog:
    """The process's text log (module docstring). One per process: RUN_LOG."""

    def __init__(self) -> None:
        self.installed = False
        self.path: Path | None = None  # the current run's copilot.log
        self.game_time: float | None = None  # game seconds, set by the bot each step
        self.command: list[str] = []  # the copilot command's arguments (copilot/main.py)
        self.crashed = False
        self.crash_dir: Path | None = None
        self._kept: deque[Line] = deque(maxlen=KEEP_LINES)
        self._writer: _Writer | None = None
        self._lock = threading.Lock()
        self._stdout: TextIO | None = None
        self._stderr: TextIO | None = None
        self._hook: Any = None

    # ------------------------------------------------------------ lines

    def add(self, source: str, text: str) -> None:
        """One line (no newline). Before install(): nothing (tests, imports)."""
        if not self.installed:
            return
        line = (time.time(), self.game_time, source, text)
        with self._lock:
            writer = self._writer
            if writer is None:
                self._kept.append(line)
                return
        writer.put(line)

    def note(self, text: str, source: str = "log") -> None:
        """Into the log only, not the console: a traceback, a mark's state."""
        for line in text.rstrip("\n").split("\n"):
            self.add(source, line)

    # ------------------------------------------------------------ the process

    def install(self, crash_dir: Path | None = None) -> None:
        """The tee on stdout and stderr, the crash hook, the close at exit (once)."""
        if self.installed:
            return
        self.installed = True
        self.crash_dir = crash_dir
        self._stdout, self._stderr = sys.stdout, sys.stderr
        for stream in (self._stdout, self._stderr):
            if isinstance(stream, io.TextIOWrapper):
                # piped output on Windows is cp1252: escape what it cannot encode
                stream.reconfigure(errors="backslashreplace")
        sys.stdout = _Tee(self, self._stdout, "out")  # type: ignore[assignment]
        sys.stderr = _Tee(self, self._stderr, "err")  # type: ignore[assignment]
        self._hook = sys.excepthook
        sys.excepthook = self._excepthook
        atexit.register(self.close)

    def uninstall(self) -> None:
        """Back to the plain console (tests)."""
        if not self.installed:
            return
        self.close()
        sys.stdout = self._stdout  # type: ignore[assignment]
        sys.stderr = self._stderr  # type: ignore[assignment]
        sys.excepthook = self._hook or sys.__excepthook__
        atexit.unregister(self.close)
        self.installed = False
        self._kept.clear()

    def _excepthook(
        self, kind: type[BaseException], value: BaseException, tb: TracebackType | None
    ) -> None:
        self.crashed = True
        (self._hook or sys.__excepthook__)(kind, value, tb)  # prints it: into the log too

    # ------------------------------------------------------------ the run folder

    def open_run(self, run_dir: Path, level: str = "INFO", loguru: bool = True) -> Path | None:
        """run_dir/copilot.log from now on, starting with the lines kept so far. None: not
        installed (tests), nothing is written."""
        if not self.installed:
            return None
        path = run_dir / LOG_NAME
        header: Line = (
            time.time(),
            None,
            "log",
            f"copilot {' '.join(self.command)}  (pid {os.getpid()}, {sys.version.split()[0]})",
        )
        with self._lock:
            old, kept = self._writer, list(self._kept)
            self._kept.clear()
            self._writer = _Writer(path, [header, *kept] if old is None else [header])
            self.path = path
        if old is not None:
            old.close()
        if loguru:
            self._loguru(level)
        return path

    def _loguru(self, level: str) -> None:
        """burnysc2's loguru: the console as before (INFO), and the log file at `level`."""
        try:
            from loguru import logger
        except ImportError:  # pragma: no cover (burnysc2 depends on it)
            return
        logger.remove()
        if self._stdout is not None:
            logger.add(self._stdout, level=CONSOLE_LEVEL)
        logger.add(self._loguru_line, level=level.upper(), format=FILE_FORMAT, colorize=False)

    def _loguru_line(self, message: Any) -> None:
        name = str(getattr(message, "record", {}).get("name") or "")
        self.note(str(message), "sc2" if name.startswith("sc2") else "log")

    def flush(self, timeout: float = 5.0) -> None:
        """Wait until every line so far is in the file (a scenario reading its own log)."""
        writer = self._writer
        if writer is not None:
            writer.flush(timeout)

    def close(self) -> None:
        """At exit: the last lines out. A crash with no run folder: runs/crash-<time>.log."""
        with self._lock:
            writer, self._writer = self._writer, None
            kept = list(self._kept)
        if writer is not None:
            writer.close()
            return
        if self.crashed and kept and self.crash_dir is not None:
            with suppress(OSError):
                self.crash_dir.mkdir(parents=True, exist_ok=True)
                path = self.crash_dir / f"crash-{datetime.now():%Y%m%d-%H%M%S}.log"
                text = "".join(format_line(line) for line in kept)
                path.write_text(text, encoding="utf-8", errors="backslashreplace")
                if self._stderr is not None:
                    with suppress(OSError, ValueError):
                        self._stderr.write(f"[copilot] crash log: {path}\n")


RUN_LOG = RunLog()
