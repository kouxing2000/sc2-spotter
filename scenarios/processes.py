"""A child process with a deadline, for the test tools (code audit, 2026-11-26): `copilot suite`'s
items (scenarios/suite.py) and `copilot integrate`'s checks (scenarios/integrate.py) waited on
their commands with no limit, so a game stuck while SC2 started held the whole suite.

`run_until` waits at most `timeout_s`; past it the command and every process it started are
killed (on Windows `taskkill /T`: SC2 is a child of the `copilot` process, and killing only that
one would leave the game running), and it returns None. It lives in scenarios/ (the rig):
rule 5's static check keeps subprocess out of copilot/.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import IO, Any

KILL_WAIT_S = 30.0  # after the kill: the process gone, its output flushed


def run_until(
    argv: Sequence[str],
    *,
    timeout_s: float | None,
    cwd: Path,
    env: Mapping[str, str],
    out: IO[Any],
) -> int | None:
    """argv's exit code, its stdout and stderr into `out`; None when it ran past `timeout_s`
    (None: no limit): then it and its children are killed."""
    # elsewhere its own process group, so the kill reaches its children too
    group: dict[str, Any] = {} if sys.platform == "win32" else {"start_new_session": True}
    proc = subprocess.Popen(
        list(argv), cwd=cwd, env=dict(env), stdin=subprocess.DEVNULL, stdout=out,
        stderr=subprocess.STDOUT, **group,
    )  # fmt: skip
    try:
        return proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        return None


def kill_tree(proc: subprocess.Popen[Any]) -> None:
    """`proc` and every process it started, then waited for (at most KILL_WAIT_S)."""
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)], stdin=subprocess.DEVNULL,
            capture_output=True, check=False,
        )  # fmt: skip
    else:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
    if proc.poll() is None:
        proc.kill()  # taskkill could not (it is gone already, or access denied)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=KILL_WAIT_S)
