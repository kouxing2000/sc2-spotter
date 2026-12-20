"""Telemetry: the background JSONL writer and the post-game summary."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from copilot.telemetry.log import JsonlTelemetry
from copilot.telemetry.summary import RunStats, format_summary, percentiles


def test_jsonl_writer_runs_in_its_own_thread_and_writes_utf8(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    log = JsonlTelemetry(path)
    assert any(t.name == "telemetry-writer" for t in threading.enumerate())
    # Section 10's lease record has its own "event" field (acquire|release).
    log.emit("lease", loop=1, tag=2, event="acquire", note="陪练")
    log.emit("perf", loop=100)
    log.close()
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [r["kind"] for r in lines] == ["lease", "perf"]
    assert lines[0]["event"] == "acquire"
    assert lines[0]["note"] == "陪练" and "wall" in lines[0]
    log.close()  # closing twice is fine


def release(
    behavior: str, reason: str, duration: int, max_loops: int = 27, **kw: object
) -> dict[str, object]:
    return {
        "behavior": behavior,
        "event": "release",
        "reason": reason,
        "duration_loops": duration,
        "max_loops": max_loops,
        **kw,
    }


def test_summary_rates_durations_and_budget() -> None:
    stats = RunStats()
    for _ in range(4):
        stats.emit("lease", behavior="baneling_split", event="acquire")
    stats.emit("lease", **release("baneling_split", "done", 20))
    stats.emit("lease", **release("baneling_split", "timeout", 26))
    stats.emit("lease", **release("baneling_split", "human_override", 10, signal="A"))
    stats.emit("lease", **release("baneling_split", "preempted", 5))
    stats.emit("superseded_human_command", tag=1)
    for ms in [1.0] * 95 + [30.0] * 5:
        stats.record_step_ms(ms)
    summary = stats.summary(
        {"ledger": {"issued": 9, "echoes": 8, "echoes_missing": 1, "refused": 0}}
    )
    split = summary["behaviors"]["baneling_split"]
    assert split["acquires"] == 4
    assert split["human_override_rate"] == round(1 / 3, 3)  # preempted is not counted
    assert split["mean_duration_s"] == round((20 + 26 + 10 + 5) / 4 / 22.4, 3)
    assert split["over_max_loops"] == 0
    assert summary["override_signals"] == {"A": 1}
    assert summary["on_step_ms"]["p95"] == 30.0
    text = format_summary(summary)
    assert text.isascii()
    assert "human override 33%" in text and "<-- over 30%" in text
    assert "OVER the 20 ms budget" in text
    assert "1 never echoed" in text


def test_a_scout_the_player_takes_back_is_not_flagged() -> None:
    """scout_run is ended by the player's own command (a new command cancels it): a high
    take-back rate there is the way to use it, not a sign it gets in the player's way."""
    stats = RunStats()
    for behavior in ("scout_run", "effect_dodge"):
        for _ in range(2):
            stats.emit("lease", behavior=behavior, event="acquire")
        stats.emit("lease", **release(behavior, "human_override", 10, signal="move"))
        stats.emit("lease", **release(behavior, "done", 20))
    text = format_summary(stats.summary())
    scout = next(line for line in text.splitlines() if "scout_run" in line)
    dodge = next(line for line in text.splitlines() if "effect_dodge" in line)
    assert "human override 50%" in scout and "<-- over 30%" not in scout
    assert "<-- over 30%" in dodge


def test_over_max_and_empty_summary() -> None:
    stats = RunStats()
    stats.emit("lease", **release("baneling_split", "timeout", 30))
    assert stats.summary()["behaviors"]["baneling_split"]["over_max_loops"] == 1
    assert "no leases" in format_summary(RunStats().summary())


def test_percentiles() -> None:
    assert percentiles([]) == {"n": 0}
    assert percentiles([3.0, 1.0, 2.0]) == {"n": 3, "p50": 2.0, "p95": 3.0, "max": 3.0}


def test_supply_blocked_time_and_episodes() -> None:
    stats = RunStats()
    assert stats.record_supply(100, 3, 15) is None
    assert stats.record_supply(102, 0, 15) is True  # blocked
    assert stats.record_supply(146, 0, 15) is None
    assert stats.record_supply(148, 8, 23) is False  # a depot finished
    assert stats.record_supply(200, 0, 200) is None  # at 200 it is not a block
    assert stats.record_supply(202, 0, 23) is True
    assert stats.record_supply(224, 2, 31) is False
    summary = stats.summary()
    assert summary["supply_blocks"] == 2
    assert summary["supply_blocked_s"] == round((46 + 22) / 22.4, 1)
    assert "supply blocked: 3.0 s in total, 2 times" in format_summary(summary)
    assert "supply blocked: never" in format_summary(RunStats().summary())


def test_kill_switch_leases_left_is_flagged() -> None:
    stats = RunStats()
    stats.emit("kill_switch", loop=10, leases_left=0)
    stats.emit("kill_switch", loop=90, leases_left=2)
    text = format_summary(stats.summary())
    line = "kill switch: turned off 2 times, leases left in that frame: 2"
    assert f"{line}  <-- FAIL: the switch must end every lease" in text
    assert "kill switch" not in format_summary(RunStats().summary())
