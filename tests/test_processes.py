"""Nothing the test tools start can hang them (code audit, 2026-11-26): scenarios/processes.py
kills a command past its deadline with every process it started, and tests/conftest.py ends a
pytest run whose test is stuck. Real processes, no SC2 (each a few seconds: slow)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scenarios.processes import run_until

TESTS = Path(__file__).resolve().parent

# The child starts a grandchild that appends a line every 0.1 s (as SC2 is the copilot's child),
# then sleeps: the deadline must stop both.
LOOP = """
import sys, time
while True:
    open(sys.argv[1], "a", encoding="utf-8").write("x")
    time.sleep(0.1)
"""
CHILD = f"""
import subprocess, sys, time
subprocess.Popen([sys.executable, "-c", {LOOP!r}, sys.argv[1]])
print("started", flush=True)
time.sleep(60)
"""


@pytest.mark.slow
def test_a_command_in_time_gives_its_exit_code(tmp_path: Path) -> None:
    log = tmp_path / "out.log"
    with log.open("w", encoding="utf-8") as out:
        code = run_until(
            [sys.executable, "-c", "print('hi'); raise SystemExit(3)"],
            timeout_s=30.0,
            cwd=tmp_path,
            env=os.environ,
            out=out,
        )
    assert code == 3 and "hi" in log.read_text(encoding="utf-8")


@pytest.mark.slow
def test_past_the_deadline_the_command_and_what_it_started_are_killed(tmp_path: Path) -> None:
    beat = tmp_path / "beat.txt"
    log = tmp_path / "out.log"
    start = time.monotonic()
    with log.open("w", encoding="utf-8") as out:
        code = run_until(
            [sys.executable, "-c", CHILD, str(beat)],
            timeout_s=3.0,
            cwd=tmp_path,
            env=os.environ,
            out=out,
        )
    assert code is None and time.monotonic() - start < 20
    assert "started" in log.read_text(encoding="utf-8")
    assert beat.is_file()  # the grandchild ran
    time.sleep(0.5)  # a line it was writing as it died
    size = beat.stat().st_size
    time.sleep(0.6)  # six beats if it still ran
    assert beat.stat().st_size == size, "the grandchild still runs"


@pytest.mark.slow
def test_a_stuck_test_ends_the_run_with_its_traceback(tmp_path: Path) -> None:
    """A pytest run with this conftest (as a plugin) and a test that sleeps 60 s: at
    SC2_COPILOT_STUCK_S (1 s here) the traceback is on the terminal and the run ends."""
    from conftest import STUCK_ENV

    (tmp_path / "test_hangs.py").write_text(
        "import time\n\ndef test_hangs():\n    time.sleep(60)\n", encoding="utf-8"
    )
    env = dict(os.environ, PYTHONPATH=str(TESTS), **{STUCK_ENV: "1"})
    start = time.monotonic()
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "conftest", "-p", "no:cacheprovider", "-q"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    assert done.returncode != 0 and time.monotonic() - start < 30
    assert "Timeout" in done.stderr and "test_hangs" in done.stderr, done.stderr[-2000:]
