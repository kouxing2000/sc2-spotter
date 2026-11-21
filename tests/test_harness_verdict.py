"""run_spike must report FAIL when the game ends before the first on_step.

burnysc2 catches an exception in on_start, logs it to the terminal and ends the game
normally, so without this check a crashed spike would exit 0.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from copilot.preflight import Report
from spikes import _harness
from spikes.s4_overlay import S4Overlay


def test_game_without_any_step_is_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_harness, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(_harness, "require", lambda _map: Report(root=tmp_path, source="test"))
    monkeypatch.setattr(_harness.maps, "get", lambda _name: None)

    def ended_in_on_start(*_args: Any, **_kwargs: Any) -> None:
        return None  # what run_game does after burnysc2 swallowed an on_start exception

    monkeypatch.setattr(_harness, "run_game", ended_in_on_start)

    assert _harness.run_spike(S4Overlay(), game_time_limit=60) == 1
    (summary_file,) = (tmp_path / "runs").glob("s4-*/summary.json")
    summary = json.loads(summary_file.read_text())
    assert summary["verdict"] == _harness.VERDICT_FAIL
    assert "before the first on_step" in summary["error"]
