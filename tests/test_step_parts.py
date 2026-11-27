"""step_parts_ms: where on_step's time goes, each behavior's calls (and the bot's snapshot,
overlay, awaited requests and scenario hook in a game), totals in the summary and each window's
most in the `perf` events (2026-11-26: sim-t-tvz211 at the 3-minute limit; rule 5)."""

from __future__ import annotations

import time

from fakes import Game, config


def test_each_behavior_s_time_is_summed_and_shown() -> None:
    game = Game()
    for _ in range(3):
        game.tick()
    parts = game.copilot.summary()["step_parts_ms"]
    assert {"detect", "lease_tick", "coach", "idle_worker", "kite"} <= set(parts)
    assert all(v >= 0 for v in parts.values())
    assert list(parts.values()) == sorted(parts.values(), reverse=True)  # the most first


def test_a_part_adds_up_and_the_perf_window_names_its_most() -> None:
    game = Game(config({"telemetry": {"perf_every_steps": 2}}))
    copilot = game.copilot
    started = time.perf_counter() - 0.005
    copilot.add_part_ms("snapshot", started)
    copilot.add_part_ms("snapshot", started)
    assert copilot.part_ms["snapshot"] >= 10.0
    events: list[dict] = []  # type: ignore[type-arg]
    copilot.event = lambda kind, **f: events.append({"kind": kind, **f})  # type: ignore[method-assign]
    copilot.record_step_ms(1.0, 100)
    copilot.record_step_ms(1.0, 102)
    (perf,) = [e for e in events if e["kind"] == "perf"]
    assert next(iter(perf["parts_ms"])) == "snapshot"
