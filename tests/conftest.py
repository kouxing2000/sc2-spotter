"""Shared test setup.

- No test touches the real machine-wide game lock (copilot/game_lock.py) in the user's home: a
  game running in another worktree must not make tests fail, and tests must not block it.
- No test starts SC2 (a stale test in another worktree once launched a real game from pytest,
  and with the lock redirected here it bypassed the machine-wide lock). burnysc2's
  `run_game` and `SC2Process` fail the test at once; `pytest.fail` is not an Exception, so the
  runner's `except Exception` cannot swallow it. Tests that need the runner use fakes; real
  games are `copilot scenario` / `copilot autotest`.
- No process a test starts can start SC2 either (a GUI test's window.start() once
  spawned `copilot play`, a realtime game that held both game slots): SC2_COPILOT_NO_SC2 is set
  here for the whole session and inherited by child processes; every place that starts SC2
  refuses with it there, before the machine's real game slots (copilot/no_sc2.py). In this
  process the two guards above do it, so `no_sc2.in_process_guard` is set here (tests drive
  main() with faked runners).
- No test changes with the machine's display language (CI's runner is English, this machine may
  be Chinese): game.language auto, the default, means Chinese in a test run and in every process
  it starts (SC2_COPILOT_LANGUAGE, copilot/config.py auto_language). tests/test_launcher.py and
  tests/test_languages.py test the real rule.
- No test reads the player's own settings, config/user.yaml (SC2_COPILOT_USER_CONFIG empty, for
  the session and every process it starts): a developer's hotkeys or language must not change
  a test. tests/test_user_settings.py gives its own file.
- No test prunes this checkout's own runs/ (the replays there are real ones):
  copilot/telemetry/prune.py's `prune` fails the test when its root is REPO/runs.
- `@pytest.mark.slow`: a test that starts a real process (about a second each). They run by
  default; `pytest -m "not slow"` leaves them out.
- No test hangs the run: one that takes longer than STUCK_S, setup and
  teardown included, has every thread's traceback written to the terminal and ends its process
  (faulthandler): pytest itself with `-n 0`, else its worker, which xdist reports as crashed
  (the test fails, the rest still run, exit code 1). The whole run is one test, at most 4
  minutes (CONTRIBUTING.md); no single test comes near STUCK_S (`pytest --durations=15` shows the
  slowest).
- The run is split over WORKERS processes, a test file to each (pytest-xdist: 180 s
  down to about 50): a module's fixtures run once in its process; nothing here is shared across
  processes but the read-only repo. Set here, not in pyproject.toml's addopts, so that a venv
  without pytest-xdist yet (not synced; `copilot integrate` runs pytest on its own session's
  Python) still runs, in one process. `-n 0` for one process; `-n 6` for six.
"""

from __future__ import annotations

import faulthandler
import itertools
import os
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from copilot import no_sc2 as no_sc2_env

NO_SC2 = "pytest must not launch SC2; use copilot autotest / copilot scenario, or fake the runner"
os.environ[no_sc2_env.ENV] = "1"  # the whole session, and every process it starts
# game.language auto: Chinese, whatever the machine's language (copilot.config.LANGUAGE_ENV: the
# name written out, so that copilot.config is not imported before dont_write_bytecode below;
# tests/test_languages.py checks it)
os.environ["SC2_COPILOT_LANGUAGE"] = "zh"
# No test reads the settings of whoever runs it (config/user.yaml): copilot.config.USER_CONFIG_ENV
# empty means none, here and in every process the session starts
os.environ["SC2_COPILOT_USER_CONFIG"] = ""
# pytest keeps each test module's assert-rewritten code in __pycache__ (gitignored) unless
# writing bytecode is off. The Claude desktop app's shells set PYTHONDONTWRITEBYTECODE, and
# every run there rewrote all the test modules again, in each worker: 23 s of collection
# instead of 6. Here, before any test module is imported.
sys.dont_write_bytecode = False
STUCK_ENV = "SC2_COPILOT_STUCK_S"  # tests/test_processes.py checks the guard with 1 s
# one test longer than this is stuck: its traceback, and the run ends
STUCK_S = float(os.environ.get(STUCK_ENV) or 60.0)
_terminal: list[int] = []  # the terminal's stderr, kept before pytest captures it
_lock_numbers = itertools.count(1)  # each test's own game lock file
WORKERS = 4  # pytest-xdist processes: 4 and 6 took the same (46-50 s); fewer beside games
REPO = Path(__file__).resolve().parents[1]


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config: pytest.Config) -> None:
    """WORKERS processes, a test file to each, unless `-n` was given; only where pytest-xdist is
    installed (else there is no `numprocesses`), only in this repo's own run (not a pytest a test
    starts in tmp_path with this conftest, tests/test_processes.py), never in a worker. Runs
    before xdist's own hook (registered later), which starts the processes."""
    option = config.option
    unset = getattr(option, "numprocesses", 0) is None
    if unset and not hasattr(config, "workerinput") and config.rootpath == REPO:
        option.numprocesses = WORKERS
        option.dist = "loadfile"


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "slow: starts a real process; runs by default")
    # pytest captures fd 2 while a test runs; faulthandler writes to a copy of the real one
    # (pytest's own faulthandler plugin does the same). Capture is suspended at configure.
    stream = sys.__stderr__
    _terminal.append(os.dup(stream.fileno() if stream is not None else 2))


def pytest_unconfigure(config: pytest.Config) -> None:
    while _terminal:
        os.close(_terminal.pop())


@pytest.fixture(autouse=True)
def stuck_test_ends_the_run() -> Iterator[None]:
    faulthandler.dump_traceback_later(STUCK_S, exit=True, file=_terminal[0])
    yield
    faulthandler.cancel_dump_traceback_later()


@pytest.fixture(scope="session")
def game_lock_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("game-lock")


@pytest.fixture(autouse=True)
def private_game_lock(game_lock_dir: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A lock file of this test's own (slot n beside it: <name>.n), in one folder for the session:
    a tmp_path for every test was about 2 ms each, 2000 times."""
    import copilot.game_lock as game_lock

    path = game_lock_dir / f"{next(_lock_numbers)}.sc2-copilot-game.lock"
    monkeypatch.setattr(game_lock, "LOCK_PATH", path)
    return path


@pytest.fixture(autouse=True)
def no_sc2(monkeypatch: pytest.MonkeyPatch) -> None:
    import sc2.main
    import sc2.sc2process

    def refuse(*_: Any, **__: Any) -> Any:
        pytest.fail(NO_SC2)

    monkeypatch.setattr(sc2.main, "run_game", refuse)
    monkeypatch.setattr(sc2.sc2process.SC2Process, "__init__", refuse)
    monkeypatch.setattr(no_sc2_env, "in_process_guard", True)  # children: the variable


@pytest.fixture(autouse=True)
def own_runs_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    from copilot.telemetry import prune

    real = prune.prune

    def guarded(root: Path, *args: Any, **kwargs: Any) -> Any:
        if Path(root).resolve() == (REPO / "runs").resolve():
            pytest.fail("a test pruned this checkout's runs/; give it a runs folder in tmp_path")
        return real(root, *args, **kwargs)

    monkeypatch.setattr(prune, "prune", guarded)
