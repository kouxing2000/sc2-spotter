"""No test can start SC2, whichever way it gets there, in this process or a child.

Two layers (tests/conftest.py):
  1. SC2_COPILOT_NO_SC2=1 for the whole session, inherited by child processes: the runner, the
     spike harness and `copilot suite` refuse before any run folder, game slot or SC2
     (copilot/no_sc2.py; 2026-11-25: a GUI test spawned a real `copilot play`, a realtime game
     nobody played, holding both game slots).
  2. In this process, burnysc2's run_game and SC2Process fail the test at once (2026-11-23: a
     stale test launched a real game and, with the lock redirected, bypassed the machine-wide
     lock); `pytest.fail` is not an Exception, so the runner's `except Exception` cannot
     swallow it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import NO_SC2
from fakes import config

from copilot import no_sc2
from copilot.config import REPO_ROOT

FAILED = pytest.fail.Exception  # not an Exception: `except Exception` cannot swallow it


def no_preflight(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Get as far as starting SC2: the map check passes, run folders go to tmp. burnysc2's map
    lookup is faked too: it reads the SC2 install (SC2PATH) and exits without one, as on CI
    (2026-11-30, .github/workflows/ci.yml), before the guard this file tests is reached."""
    import sc2.maps

    from copilot import runner

    monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(sc2.maps, "get", lambda name: name)


def test_the_session_sets_it() -> None:
    assert os.environ[no_sc2.ENV] == "1" and no_sc2.is_set()
    assert no_sc2.in_process_guard  # this process: conftest's fixtures guard


@pytest.fixture
def as_a_child(monkeypatch: pytest.MonkeyPatch) -> None:
    """Act like a process a test started: only the variable guards."""
    monkeypatch.setattr(no_sc2, "in_process_guard", False)


@pytest.mark.usefixtures("as_a_child")
def test_the_runner_refuses_before_a_run_folder_or_a_slot(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from copilot import game_lock
    from copilot.runner import run_copilot_game

    no_preflight(monkeypatch, tmp_path)
    with pytest.raises(SystemExit) as exc:
        run_copilot_game(config(), realtime=False, print_summary=False)
    assert exc.value.code == no_sc2.EXIT_NO_SC2
    assert f"{no_sc2.ENV} is set" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()
    assert not any(p.exists() for p in game_lock.slot_paths(2))


@pytest.mark.usefixtures("as_a_child")
def test_the_spike_harness_and_the_suite_refuse(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from copilot import main as cli
    from copilot.preflight import Report
    from spikes import _harness
    from spikes.s1_env import S1Env

    monkeypatch.setattr(_harness, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(_harness, "require", lambda _map: Report(root=tmp_path, source="test"))
    with pytest.raises(SystemExit) as exc:
        _harness.run_spike(S1Env())
    assert exc.value.code == no_sc2.EXIT_NO_SC2 and not (tmp_path / "runs").exists()
    with pytest.raises(SystemExit) as exc:
        cli.main(["suite", "lean", "--only", "storm"])
    assert exc.value.code == no_sc2.EXIT_NO_SC2


@pytest.mark.usefixtures("as_a_child")
def test_the_cli_refuses_before_the_game_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """`play` takes every slot of the machine's real lock before it runs: refused first."""
    from copilot import game_lock
    from copilot import main as cli

    no_preflight(monkeypatch, tmp_path)

    def no_lock(*_a: object, **_k: object) -> None:
        raise AssertionError("a refused command took a game slot")

    monkeypatch.setattr(game_lock, "acquire_slots", no_lock)
    for argv in (["autotest", "--fast", "--minutes", "1"], ["play"], ["scenario", "macro"]):
        with pytest.raises(SystemExit) as exc:
            cli.main(argv)
        assert exc.value.code == no_sc2.EXIT_NO_SC2


def test_in_this_process_the_fixtures_fail_the_test(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """What happened in the Zerg worktree: `autotest --race ...` reached the runner."""
    from copilot import main as cli
    from copilot.runner import run_copilot_game

    no_preflight(monkeypatch, tmp_path)
    with pytest.raises(FAILED, match="pytest must not launch SC2"):
        run_copilot_game(config(), realtime=False, print_summary=False)
    with pytest.raises(FAILED, match="pytest must not launch SC2"):
        cli.main(["autotest", "--fast", "--minutes", "1"])


def test_burnysc2_itself_cannot_start_sc2() -> None:
    """The spikes bind run_game at import; they still go through SC2Process."""
    import sc2.main
    from sc2.sc2process import SC2Process

    with pytest.raises(FAILED, match=NO_SC2):
        SC2Process()
    with pytest.raises(FAILED, match=NO_SC2):
        sc2.main.run_game(None, [])  # type: ignore[arg-type]


@pytest.mark.slow
def test_a_copilot_play_a_test_spawns_refuses_without_sc2() -> None:
    """The 2026-11-25 case: a child `copilot play` (a person's game: no wall-clock limit)
    started from a test. It inherits the variable and exits before SC2, a run folder or a game
    slot. On a machine without SC2 the preflight stops it first (exit 3 too)."""
    runs = REPO_ROOT / "runs"
    before = set(runs.iterdir()) if runs.is_dir() else set()
    child = subprocess.run(
        [sys.executable, "-m", "copilot.main", "play", "--mode", "2v2", "--vs", "zerg"],
        cwd=REPO_ROOT,
        env=dict(os.environ, PYTHONIOENCODING="utf-8"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert child.returncode == no_sc2.EXIT_NO_SC2, child.stdout + child.stderr
    assert f"{no_sc2.ENV} is set" in child.stderr or "NOT READY" in child.stdout
    after = set(runs.iterdir()) if runs.is_dir() else set()
    made = [p for p in after - before if p.name[:1].isdigit()]  # a play run folder
    assert made == []
