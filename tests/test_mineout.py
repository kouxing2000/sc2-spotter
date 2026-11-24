"""The mineout scenarios' verdicts (scenarios/mineout.py, deviation 161) and the snapshot the
pipeline keeps for them. No SC2: hand-made results."""

from __future__ import annotations

from typing import Any

from fakes import Game, config, unit

from copilot.snapshot import Snapshot
from scenarios.mineout import Results, move_checks, rate_checks


def sample(t: float, **kw: Any) -> dict[str, Any]:
    base = {"t": t, "fields": [300, 300, 300], "ideal": 6, "need": 3, "target": 20}
    base.update(kw)
    base.setdefault("mining", base["need"])
    base.setdefault("workers", 20)
    return base


def test_the_rates_part_wants_three_phases_every_field_gone_and_2_a_field() -> None:
    r = Results(part="mineout", kept=[{"tag": 1}, {"tag": 2}, {"tag": 3}])
    r.phases = [{"workers_per_field": n} for n in (1, 2, 3)]
    r.gone = [{"field": t} for t in (1, 2, 3)]
    r.near_empty = [{"field": t} for t in (1, 2, 3)]
    r.samples = [sample(10.0), sample(20.0, fields=[5, None, 40], ideal=4)]
    assert all(rate_checks(r).values())
    r.samples.append(sample(30.0, fields=[5, None, None], ideal=4))  # a step late: caught
    assert not rate_checks(r)["ideal_2_a_field"]
    r.phases = r.phases[:2]
    assert not rate_checks(r)["three_phases"]


def test_the_moves_part_allows_extra_only_with_no_room_elsewhere() -> None:
    r = Results(part="mineout_moves", moved=3, third_at=370.0)
    r.samples = [sample(15.0 + 2 * i, need=4 if i < 10 else 3, room=0, mining=6) for i in range(25)]
    checks = move_checks(r)
    assert checks["need_fell"] and checks["moved_off"] and checks["third_base"]
    assert checks["main_at_its_need_when_there_is_room"]  # 6 > 3, but nowhere to go
    # room 13 and the main two samples over its need: stuck
    r.samples += [sample(70.0, room=13, mining=6), sample(72.0, room=13, mining=6)]
    assert not move_checks(r)["main_at_its_need_when_there_is_room"]
    # one sample over (moved by the next): fine; little room allows balance_slack
    r.samples = [*r.samples[:-2], sample(70.0, room=13, mining=6), sample(72.0, room=13)]
    assert move_checks(r)["main_at_its_need_when_there_is_room"]
    r.samples += [sample(74.0, room=2, mining=5), sample(76.0, room=2, mining=5)]
    assert move_checks(r)["main_at_its_need_when_there_is_room"]


def test_a_worker_started_at_its_target_is_caught() -> None:
    r = Results(part="mineout_moves", moved=1, third_at=1.0)
    r.samples = [sample(15.0 + 2 * i, need=4 if i < 10 else 3) for i in range(21)]
    assert move_checks(r)["no_worker_over_target"]
    r.samples.append(sample(60.0, need=3, workers=21))  # 20 >= target 20: one more started
    assert not move_checks(r)["no_worker_over_target"]


def test_the_pipeline_keeps_its_last_snapshot() -> None:
    game = Game(config())
    game.add(unit(1, "SCV"))
    assert game.copilot.last_snapshot is None
    game.tick()
    snap = game.copilot.last_snapshot
    assert isinstance(snap, Snapshot) and 1 in snap.own
