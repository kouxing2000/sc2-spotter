"""With SC2 absent, every spike stops at preflight: exit code 3, no run folder, no game."""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

from copilot.preflight import EXIT_PREFLIGHT_FAILED
from spikes import SPIKES, _harness


@pytest.mark.parametrize("spike_id", sorted(SPIKES))
def test_spike_fails_fast_without_sc2(
    spike_id: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("SC2PATH", str(tmp_path / "no StarCraft II here"))
    monkeypatch.setattr(_harness, "RUNS_DIR", tmp_path / "runs")
    module = importlib.import_module(SPIKES[spike_id][0])

    with pytest.raises(SystemExit) as exc:
        module.main()

    assert exc.value.code == EXIT_PREFLIGHT_FAILED
    assert "NOT READY" in capsys.readouterr().out
    assert not (tmp_path / "runs").exists()
