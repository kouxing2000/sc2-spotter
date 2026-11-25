"""Overlay: ASCII-only text (S4), one circle and label per leased unit, the status line."""

from __future__ import annotations

from typing import Any

from fakes import Game, enemy, unit

from copilot.config import load_config
from copilot.overlay.draw import draw as draw_overlay
from copilot.overlay.draw import status_line


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def __getattr__(self, name: str) -> Any:
        def record(*args: Any, **kwargs: Any) -> None:
            self.calls.append((name, args, kwargs))

        return record

    def of(self, name: str) -> list[tuple[tuple[Any, ...], dict[str, Any]]]:
        return [(a, k) for n, a, k in self.calls if n == name]


def test_status_line_is_ascii_and_marks_unbuilt_behaviors() -> None:
    line = status_line(
        True,
        {"effect_dodge": True, "baneling_split": True, "low_hp_retreat": False, "blink_back": True},
        {"baneling_split"},
        2,
    )
    assert line == (
        "Copilot ON | dodge:-- split:on retreat:-- blink:-- join:-- kite:-- unseen:-- | leased 2"
    )
    assert line.isascii()
    off = status_line(False, {"baneling_split": False}, {"baneling_split"}, 0)
    assert off == (
        "Copilot OFF | dodge:-- split:off retreat:-- blink:-- join:-- kite:-- unseen:-- | leased 0"
    )


def test_draw_marks_every_leased_unit() -> None:
    game = Game()
    game.add(*[unit(i, pos=(50.0, 48.0 + i * 0.4), height=11.0) for i in range(1, 11)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    snap, _ = game.tick()
    client = FakeClient()
    draw_overlay(client, snap, game.copilot, load_config().overlay)  # type: ignore[arg-type]
    spheres = client.of("debug_sphere_out")
    labels = client.of("debug_text_world")
    screen = client.of("debug_text_screen")
    split = load_config().behaviors.baneling_split
    assert len(spheres) == len(labels) == 4
    assert all(kw["color"] == split.color for _, kw in spheres)
    assert all(args[0] == "AI-split" and args[2] == split.color for args, _ in labels)
    assert all(args[1].z == 12.0 for args, _ in labels)  # label above the unit
    texts = [args[0] for args, _ in screen]
    assert texts[-1].endswith("| leased 4") and all(t.isascii() for t in texts)
