"""SpikeBot.banner draws each prompt line large, with a black shadow underneath."""

from __future__ import annotations

from typing import Any

import pytest

from spikes import _harness


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[float, float], Any, int]] = []

    def debug_text_screen(
        self, text: str, pos: tuple[float, float], color: Any = None, size: int = 8
    ) -> None:
        self.calls.append((text, pos, color, size))


def test_banner_draws_shadow_then_text_per_line() -> None:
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
