"""`copilot autotest` (copilot/autotest.py): the checks on a game's summary, the CLI, and the
race overrides of the thresholds. No SC2: summaries are written by hand."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import config

from copilot.autotest import GameReport, Probe, check, values_of
from copilot.config import load_config

LIMITS = config().autotest


def summary(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "result": "Defeat",
        "error": None,
        "game_seconds": 510.0,
        "on_step_ms": {"p50": 1.0, "p95": 3.2, "max": 9.0},
        "ledger": {"refused": 0, "echoes_missing": 0},
        "supply_blocked_s": 2.0,
        "behaviors": {
            "idle_worker": {"acquires": 4, "releases": {"done": 4}},
            "auto_worker": {"acquires": 9, "releases": {"done": 9}},
        },
    }
    base.update(changes)
    return base


def probe(workers: dict[float, int] | None = None, idle_s: float = 10.0) -> Probe:
    p = Probe(8.5, (4.0, 6.0, 8.0))
    p.workers_at = workers if workers is not None else {2.0: 16, 4.0: 16, 6.0: 15}
    p.idle_worker_s = idle_s
    return p


def test_a_good_game_passes_and_reads_as_one_line() -> None:
    values = values_of(summary(), probe())
    assert check(values, LIMITS, realtime=True) == []
    line = GameReport(1, True, [], values, "runs/x").line()
    assert line.startswith("game 1: PASS | Defeat at 510.0 s | p95 3.2 ms")
    assert "workers 2m 16 4m 16 6m 15" in line and "auto_worker 9" in line


@pytest.mark.parametrize(
    ("changes", "workers", "idle_s", "message"),
    [
        ({"error": "ConnectionError: x"}, None, 10.0, "error: ConnectionError"),
        ({"on_step_ms": {"p95": 25.0}}, None, 10.0, "on_step p95 25.0 ms"),
        ({"ledger": {"refused": 1, "echoes_missing": 0}}, None, 10.0, "ledger refused 1"),
        ({"ledger": {"refused": 0, "echoes_missing": 2}}, None, 10.0, "echoes missing 2"),
        ({"supply_blocked_s": 99.0}, None, 10.0, "supply blocked 99.0 s"),
        ({}, None, 9999.0, "idle 9999.0 worker-s"),
        ({}, {2.0: 16, 4.0: 3}, 10.0, "3 workers at 4 min"),
        ({"game_seconds": 200.0}, {2.0: 16}, 10.0, "no worker count at 4 min (game over at 200"),
    ],
)
def test_each_threshold_fails_a_game(
    changes: dict[str, Any], workers: dict[float, int] | None, idle_s: float, message: str
) -> None:
    failures = check(values_of(summary(**changes), probe(workers, idle_s)), LIMITS, True)
    assert any(f.startswith(message) for f in failures), failures


def test_on_step_time_is_only_checked_in_realtime() -> None:
    slow = values_of(summary(on_step_ms={"p95": 80.0}), probe())
    assert check(slow, LIMITS, realtime=False) == []


def test_min_acquires_per_behavior_come_from_the_race(tmp_path: Path) -> None:
    """Terran's are in terran.yaml; Protoss adds e.g. `autotest: { min_acquires: { auto_chrono:
    5 } }` to protoss.yaml. The shared default has none."""
    cfg = load_config()
    assert cfg.autotest.min_acquires == {}
    terran = cfg.for_race().autotest
    want = {"auto_worker": 4, "auto_supply": 1, "idle_worker": 1, "auto_repair": 12}
    assert terran.min_acquires == want
    failures = check(values_of(summary(), probe()), terran, True)
    assert failures == ["auto_repair took 0 leases < 12", "auto_supply took 0 leases < 1"]
    text = "races:\n  terran:\n    autotest: { min_acquires: { auto_worker: 12 } }\n"
    override = tmp_path / "o.yaml"
    override.write_text(text, encoding="utf-8")
    changed = load_config(override).for_race().autotest.min_acquires
    assert changed["auto_worker"] == 12 and changed["auto_supply"] == 1


def test_cli_runs_n_games_with_the_options(monkeypatch: pytest.MonkeyPatch) -> None:
    from copilot import autotest
    from copilot import main as cli

    seen: dict[str, Any] = {}

    def fake(cfg: Any, games: int, realtime: bool, minutes: float | None = None) -> int:
        seen.update(race=cfg.game.race, vs=cfg.game.opponent.race, build=cfg.coach.build)
        seen.update(games=games, realtime=realtime, minutes=minutes)
        return 0

    monkeypatch.setattr(autotest, "run_autotest", fake)
    assert cli.main(["autotest", "--vs", "protoss", "--games", "3"]) == 0
    assert seen["games"] == 3 and seen["realtime"] and seen["minutes"] is None
    assert seen["race"] == "terran" and seen["vs"] == "protoss"
    assert str(seen["build"]).replace("\\", "/").endswith("builds/terran/111.yaml")
    assert cli.main(["autotest", "--fast", "--minutes", "2"]) == 0
    assert not seen["realtime"] and seen["minutes"] == 2.0


def test_cli_refuses_an_unsupported_race_before_sc2(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import copilot.races.zerg as zerg
    from copilot import main as cli

    monkeypatch.setattr(zerg, "PROFILE", None)  # a race without a PROFILE, made explicitly
    with pytest.raises(SystemExit) as exc:
        cli.main(["autotest", "--race", "zerg"])
    assert exc.value.code == cli.EXIT_CONFIG_ERROR
    assert "zerg is not supported yet" in capsys.readouterr().err
