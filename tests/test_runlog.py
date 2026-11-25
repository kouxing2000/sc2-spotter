"""copilot.log (copilot/telemetry/runlog.py; Steven, 2026-11-24: "good logging for future
improve opportunity and debug troubleshoot"): the console's lines, loguru's, tracebacks, kept
before the run folder exists, UTF-8, the game time on each line; a crash before any game. No SC2.
"""

from __future__ import annotations

import io
import sys
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from loguru import logger

from copilot import main as cli
from copilot.telemetry.runlog import LOG_NAME, RUN_LOG, RunLog, clock_text, format_line


@contextmanager
def installed(tmp_path: Path) -> Iterator[tuple[RunLog, io.StringIO]]:
    """A RunLog on a StringIO console (out; err is another), inside the test itself: pytest
    puts its own sys.stdout back between a fixture's setup and the test."""
    saved = sys.stdout, sys.stderr
    out = io.StringIO()
    sys.stdout, sys.stderr = out, io.StringIO()
    run_log = RunLog()
    run_log.command = ["play", "--race", "zerg"]
    run_log.install(crash_dir=tmp_path / "runs")
    try:
        yield run_log, out
    finally:
        run_log.uninstall()
        sys.stdout, sys.stderr = saved
        logger.remove()  # loguru back to a plain stderr handler (open_run replaced its own)
        logger.add(sys.__stderr__)


def read(path: Path | None) -> str:
    assert path is not None
    return path.read_text(encoding="utf-8")


def test_clock_and_line_format() -> None:
    assert clock_text(192.4) == "3:12" and clock_text(None) == "-" and clock_text(5) == "0:05"
    line = format_line((0.0, 72.0, "out", "\x1b[32m[copilot] hi\x1b[0m"))
    assert line.endswith(" 1:12 out | [copilot] hi\n")  # loguru's colors taken out


def test_lines_before_and_after_the_run_folder(tmp_path: Path) -> None:
    with installed(tmp_path) as (log, out):
        print("[copilot] assists: auto_gas off")  # before the game: kept, then written first
        path = log.open_run(tmp_path, loguru=False)
        log.game_time = 192.4
        print("气矿 3 个 ok", flush=True)  # UTF-8, whatever the console's code page
        print("no newline yet", end="")
        print(" ... now")
        log.flush()
    text = read(path)
    assert path == tmp_path / LOG_NAME
    lines = text.splitlines()
    assert "copilot play --race zerg" in lines[0]  # the command that made it
    assert lines[1].endswith("    - out | [copilot] assists: auto_gas off")
    assert lines[2].endswith(" 3:12 out | 气矿 3 个 ok")
    assert lines[3].endswith(" 3:12 out | no newline yet ... now")
    assert "气矿 3 个 ok" in out.getvalue()  # the console still shows it


def test_tracebacks_go_in(tmp_path: Path) -> None:
    with installed(tmp_path) as (log, _):
        path = log.open_run(tmp_path, loguru=False)
        try:
            raise RuntimeError("injected for the test")
        except RuntimeError:
            traceback.print_exc()  # to stderr, as Python prints a thread's or asyncio's
            log.note(traceback.format_exc(), "err")  # the runner's: the log only
        log.flush()
    text = read(path)
    assert text.count("RuntimeError: injected for the test") == 2
    assert " err | Traceback (most recent call last):" in text


def test_loguru_lines_at_the_log_level(tmp_path: Path) -> None:
    """burnysc2's loguru: INFO on the console as before; the file at telemetry.log_level."""
    with installed(tmp_path) as (log, out):
        path = log.open_run(tmp_path, level="INFO")
        sc2 = logger.patch(lambda r: r.update(name="sc2.main"))  # type: ignore[call-arg]
        sc2.info("Starting a game")
        sc2.debug("Running AI step")  # below INFO: not in the file
        try:
            raise ValueError("bad step")
        except ValueError:
            sc2.exception("Caught unknown exception")
        log.flush()
    text = read(path)
    assert "Starting a game" in out.getvalue()  # the console as before
    assert " sc2 | INFO    sc2.main:" in text and "Starting a game" in text
    assert "Running AI step" not in text
    assert "Caught unknown exception" in text and "ValueError: bad step" in text


def test_the_next_run_gets_its_own_file(tmp_path: Path) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    with installed(tmp_path) as (log, _):
        first = log.open_run(tmp_path / "a", loguru=False)
        print("game one")
        second = log.open_run(tmp_path / "b", loguru=False)
        print("game two")
        log.flush()
    assert "game one" in read(first) and "game two" not in read(first)
    assert "game two" in read(second) and "game one" not in read(second)


def test_a_crash_before_any_game_leaves_a_crash_log(tmp_path: Path) -> None:
    with installed(tmp_path) as (log, _):
        print("menu: race?")
        try:
            raise KeyError("no such race")
        except KeyError:
            kind, value, tb = sys.exc_info()
            assert kind is not None and value is not None
            log._excepthook(kind, value, tb)  # what Python calls for an uncaught exception
        log.close()
    (crash,) = (tmp_path / "runs").glob("crash-*.log")
    text = crash.read_text(encoding="utf-8")
    assert "menu: race?" in text and "KeyError: 'no such race'" in text


def test_nothing_happens_before_install(tmp_path: Path) -> None:
    run_log = RunLog()
    run_log.note("not kept")
    assert run_log.open_run(tmp_path) is None and not (tmp_path / LOG_NAME).exists()
    run_log.close()


def test_main_installs_it_only_as_a_command(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Tests call main(argv): no tee, no file; the command is still noted for the index."""
    from copilot.telemetry import runs

    monkeypatch.setattr(runs, "INDEX_PATH", tmp_path / "index.jsonl")
    assert cli.main(["runs", "--last", "1"]) == 0
    assert not RUN_LOG.installed and RUN_LOG.command == ["runs", "--last", "1"]
    capsys.readouterr()
