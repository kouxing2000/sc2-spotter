"""runs/index.jsonl and `copilot runs` (copilot/telemetry/runs.py; Steven, 2026-11-24: find
what to improve across games): one line per game, the table and the totals. No SC2."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import config

from copilot import main as cli
from copilot import runner
from copilot.assists import differences
from copilot.telemetry import runs
from copilot.telemetry.summary import RunStats, format_marks


def game_summary(overrides: int = 1, marks: int = 1, error: str | None = None) -> dict[str, Any]:
    stats = RunStats()
    for i in range(4):
        stats.emit("lease", behavior="effect_dodge", event="acquire")
        reason = "human_override" if i < overrides else "done"
        stats.emit("lease", behavior="effect_dodge", event="release", reason=reason)
    for n in range(1, marks + 1):
        stats.emit("mark", n=n, clock=f"3:1{n}", t=190.0 + n, loop=4300, note=f"采气 {n}")
    summary = stats.summary(
        {
            "ledger": {
                "issued": 50,
                "refused": 2,
                "echoes_missing": 3,
                "game_errors": {"NotEnoughMinerals": 4},
                "missing_by_behavior": {"auto_worker": 3},
            },
            "behavior_errors": {"auto_gas": 1} if error else {},
            "build": {"key": "TvZ1", "done": 5, "steps": 20, "current": "Barracks"},
        }
    )
    summary.update(
        race="terran", result="Victory", error=error, game_seconds=605.0, wall_seconds=630.2
    )
    summary["supply_blocked_s"], summary["supply_blocks"] = 12.5, 2
    return summary


def test_one_line_per_game(tmp_path: Path) -> None:
    cfg = config({"game": {"opponent": {"race": "zerg", "difficulty": "Hard"}}})
    record = runs.index_record(
        game_summary(), cfg, tmp_path / "run", ["play", "--race", "terran"], {"auto_gas": "off"}
    )
    assert record["kind"] == "play" and record["command"] == "copilot play --race terran"
    assert record["vs"] == {"race": "zerg", "difficulty": "Hard", "ai_build": "RandomBuild"}
    assert record["build"] == "TvZ1" and record["build_done"] == [5, 20]
    assert record["assists"] == {"auto_gas": "off"} and record["result"] == "Victory"
    assert (record["refused"], record["missing"], record["game_refused"]) == (
        2,
        3,
        {"NotEnoughMinerals": 4},
    )
    assert record["behaviors"]["effect_dodge"] == {"takeovers": 4, "overrides": 1, "ended": 4}
    assert record["marks"] == [{"clock": "3:11", "note": "采气 1"}]
    assert record["supply_blocked_s"] == 12.5 and record["game_s"] == 605.0
    path = tmp_path / "index.jsonl"
    runs.append_run(record, path)
    with path.open("a", encoding="utf-8") as fh:
        fh.write('{"broken": \n')  # another process's half line: skipped
    runs.append_run(record, path)
    assert len(runs.load_runs(path)) == 2


def test_the_table_and_the_totals(tmp_path: Path) -> None:
    cfg = config()
    records = [
        runs.index_record(game_summary(overrides=0), cfg, tmp_path, ["play"], {}),
        runs.index_record(
            game_summary(overrides=3, marks=2, error="RuntimeError: x"),
            cfg,
            tmp_path,
            ["autotest", "--fast"],
            {"coach": "off"},
        ),
    ]
    text = runs.format_runs(records)
    lines = text.splitlines()
    assert lines[0].startswith("when ") and "assists changed" in lines[0]
    assert "play" in lines[1] and "Victory" in lines[1] and "10:05" in lines[1]
    assert lines[2].rstrip().endswith("coach off")
    totals = runs.totals(records)
    assert totals["behaviors"]["effect_dodge"] == {"takeovers": 8, "overrides": 3, "rate": 0.375}
    assert totals["with_errors"] == 1 and totals["marks"] == 3
    assert "taken back by you, per behavior: effect_dodge 3 of 8 (38%) <-- over 30%" in text
    assert "game errors: 1x RuntimeError: x" in text
    assert "behavior errors (switched off for that game): auto_gas 1" in text
    assert "refused by the game: NotEnoughMinerals 8" in text
    assert "never echoed, by behavior: auto_worker 6" in text
    assert "supply blocked: 25.0 s in 2 of 2 games (4 blocks)" in text
    assert "at 3:12  采气 2" in text  # the marks, with their notes and run folders
    assert "no games in" in runs.format_runs([], tmp_path / "none.jsonl")


def test_copilot_runs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "index.jsonl"
    monkeypatch.setattr(runs, "INDEX_PATH", path)
    for kind in ("play", "scenario", "play"):
        runs.append_run(runs.index_record(game_summary(), config(), tmp_path, [kind], {}))
    assert cli.main(["runs", "--kind", "play", "--last", "1"]) == 0
    out = capsys.readouterr().out
    assert "1 games: Victory 1" in out and "scenario" not in out


def test_the_assists_that_differ_from_the_shipped_config() -> None:
    assert differences(config(), "zerg") == {}
    changed = config({"macro": {"auto_gas": {"mode": "off"}}, "coach": {"enabled": False}})
    assert differences(changed, "terran") == {"auto_gas": "off", "coach": "off"}


def test_the_runner_adds_the_line(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Next to the run folders: a test that points runner.RUNS_DIR elsewhere keeps runs/ clean."""
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path)
    path = tmp_path / runs.INDEX_NAME
    cfg = config({"behaviors": {"auto_join": {"enabled": False}}})
    runner.add_to_index(game_summary(), cfg, tmp_path / "20261124-101500")
    (record,) = runs.load_runs(path)
    assert record["assists"] == {"auto_join": "off"} and record["run"].endswith("20261124-101500")


def test_the_simulated_players_own_marks(tmp_path: Path) -> None:
    """copilot simtest (deviation 165): a detector's mark keeps `auto` and its name in the
    summary, the summary's lines say which, and the index counts them by detector."""
    stats = RunStats()
    stats.emit("mark", n=1, clock="0:25", t=25.0, loop=560, note="supply blocked 8 s")
    stats.emit("mark", n=2, clock="0:25", t=25.0, loop=560, note="x", auto=True, detector="a")
    stats.emit("mark", n=3, clock="4:43", t=283.0, loop=6339, note="y", auto=True, detector="a")
    summary = stats.summary({})
    assert "auto" not in summary["marks"][0]  # Steven's !bug: as before
    assert summary["marks"][1]["auto"] and summary["marks"][1]["detector"] == "a"
    assert "#2 0:25  [auto: a] x" in format_marks(summary["marks"])[2]
    record = runs.index_record(summary, config(), tmp_path / "run", ["simtest"], {})
    assert record["kind"] == "simtest" and record["auto_marks"] == {"a": 2}
    assert record["marks"][0] == {"clock": "0:25", "note": "supply blocked 8 s"}
    assert record["marks"][2] == {"clock": "4:43", "note": "y", "detector": "a"}
