"""Overlay: ASCII-only text (S4), one circle and label per leased unit, the status line."""

from __future__ import annotations

from typing import Any

from fakes import Game, enemy, unit

from copilot.config import load_config
from copilot.control.switches import BEHAVIOR_IDS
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


def test_status_line_micro_part() -> None:
    """ASCII (S4); each micro behavior on / off, or -- when it is not built (even if on)."""
    switches = {"effect_dodge": True, "baneling_split": True, "low_hp_retreat": False}
    line = status_line(True, switches, {"baneling_split", "low_hp_retreat"}, 2)
    words = line.split()
    assert line.startswith("Copilot ON | ") and line.endswith(" | leased 2") and line.isascii()
    assert {"split:on", "retreat:off", "dodge:--"} <= set(words)
    assert sum(w.endswith(":--") for w in words) == len(BEHAVIOR_IDS) - 2
    off = status_line(False, {"baneling_split": False}, {"baneling_split"}, 0)
    assert off.startswith("Copilot OFF | ") and "split:off" in off.split()


def test_status_line_macro_modes_and_flags() -> None:
    """The macro modes: the shared ones first, then a race's own (a short name, else its id);
    the coach, auto_group and voice show only when off."""
    modes = {
        "auto_creep": "remind",
        "auto_chrono": "auto",
        "idle_worker": "off",
        "auto_queens": "auto",
        "auto_supply": "remind",
        "auto_nydus": "remind",  # a race behavior with no short name
    }
    line = status_line(True, {}, set(), 0, modes=modes)
    names = line.split(" | ")[2].split()
    assert set(names[:2]) == {"work:off", "supply:remind"}  # shared first
    assert set(names[2:]) == {"chrono:auto", "queens:auto", "creep:remind", "auto_nydus:remind"}
    plain = status_line(True, {}, set(), 0)
    assert not {"coach:off", "group:off", "voice:off"} & set(plain.split())
    flags = status_line(True, {}, set(), 0, muted=True, coach=False, group=False)
    assert flags.endswith("| leased 0 | coach:off | group:off | voice:off") and flags.isascii()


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
    status = [t for t in texts if t.startswith("Copilot")]  # the coach's lines come after it
    assert status[-1].endswith("| leased 4") and all(t.isascii() for t in texts)
    assert "SCOUT: not seen yet" in texts  # the scout's line (deviation 186)
