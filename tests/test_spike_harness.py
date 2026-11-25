"""The Phase 0 spike harness (spikes/_harness.py), with no SC2: the banner it draws, the FAIL
verdict when a game ends before its first step, and UTF-8 JSON whatever the locale.
(Three one-test files before the test audit, 2026-11-25.)"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from copilot.preflight import Report
from spikes import _harness
from spikes.s4_overlay import S4Overlay

# ---------------------------------------------------------------- the banner


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[float, float], Any, int]] = []

    def debug_text_screen(
        self, text: str, pos: tuple[float, float], color: Any = None, size: int = 8
    ) -> None:
        self.calls.append((text, pos, color, size))


def test_banner_draws_shadow_then_text_per_line() -> None:
    """Each prompt line large, with a black shadow underneath, on the screen."""
    bot = _harness.SpikeBot()
    client = FakeClient()
    bot.client = client  # type: ignore[assignment]

    bot.banner(["first", "second"], color=(255, 128, 0))

    assert [c[0] for c in client.calls] == ["first", "first", "second", "second"]
    shadow, text = client.calls[0], client.calls[1]
    assert shadow[2] == (0, 0, 0) and text[2] == (255, 128, 0)
    assert shadow[1][0] > text[1][0] and shadow[1][1] > text[1][1]
    assert all(c[3] == _harness.BANNER_SIZE for c in client.calls)
    second_text = client.calls[3]
    assert second_text[1][1] - text[1][1] == pytest.approx(_harness.BANNER_LINE_GAP)
    assert all(0 <= c[1][0] <= 1 and 0 <= c[1][1] <= 1 for c in client.calls)


# ---------------------------------------------------------------- the verdict


def test_game_without_any_step_is_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """burnysc2 catches an exception in on_start, logs it and ends the game normally: without
    this check a crashed spike would exit 0."""
    monkeypatch.setattr(_harness, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(_harness, "require", lambda _map: Report(root=tmp_path, source="test"))
    monkeypatch.setattr(_harness.maps, "get", lambda _name: None)

    def ended_in_on_start(*_args: Any, **_kwargs: Any) -> None:
        return None  # what run_game does after burnysc2 swallowed an on_start exception

    monkeypatch.setattr(_harness, "run_game", ended_in_on_start)

    assert _harness.run_spike(S4Overlay(), game_time_limit=60) == 1
    (summary_file,) = (tmp_path / "runs").glob("s4-*/summary.json")
    summary = json.loads(summary_file.read_text(encoding="utf-8"))
    assert summary["verdict"] == _harness.VERDICT_FAIL
    assert "before the first on_step" in summary["error"]


# ---------------------------------------------------------------- UTF-8 JSON

SUMMARY = {"spike": "s5", "messages": [{"message": " 你好"}], "mark": "✓"}


def test_write_json_is_utf8(tmp_path: Path) -> None:
    """meta.json / summary.json are UTF-8 whatever the locale (S5's Chinese chat broke cp1252)."""
    path = tmp_path / "summary.json"
    _harness.write_json(path, SUMMARY)
    raw = path.read_bytes()
    assert "你好".encode() in raw  # stored as UTF-8 text, not \\u escapes
    assert json.loads(raw.decode("utf-8")) == SUMMARY


def test_write_json_ignores_a_non_utf8_locale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Simulate Windows' cp1252 default: an unspecified encoding would raise here.
    real_write_text = Path.write_text

    def strict_write_text(self: Path, data: str, encoding: str | None = None, **kw: object) -> int:
        return real_write_text(self, data, encoding=encoding or "cp1252", **kw)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "write_text", strict_write_text)
    _harness.write_json(tmp_path / "summary.json", SUMMARY)
    loaded = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert loaded == SUMMARY
