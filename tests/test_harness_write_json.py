"""meta.json / summary.json are UTF-8 whatever the locale (S5's Chinese chat broke cp1252)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from spikes import _harness

SUMMARY = {"spike": "s5", "messages": [{"message": " 你好"}], "mark": "✓"}


def test_write_json_is_utf8(tmp_path: Path) -> None:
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
