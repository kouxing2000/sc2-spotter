"""scenarios/sim_tally.py's counting, pure: no SC2 and no bot (code audit, 2026-11-26; the game
reading half is tested through SimPlayer in tests/test_simtest.py)."""

from __future__ import annotations

from typing import Any

from scenarios.sim_detectors import Observation
from scenarios.sim_tally import Results, Tally, WorkerSeen, report, totals


def test_the_tally_counts_from_plain_data() -> None:
    r = Results(race="terran")
    tally = Tally(r)
    asked: list[int] = []

    def why(tag: int, at: tuple[float, float]) -> dict[str, Any]:
        asked.append(tag)  # once, as the worker stands
        return {"idle_worker": "off"}

    idle = WorkerSeen(7, None, (10.2, 20.6))
    busy = WorkerSeen(8, 295, (0.0, 0.0))
    obs = Observation(t=175.0, idle=[("BARRACKS", "player")], bases=[(22, 16), (10, 16)])
    tally.step(obs, 12, [idle, busy], makers_idle=1, held=False, why=why)  # the first: no time
    assert r.worker_idle_production_s == 0.0 and r.workers_at == {}
    later = Observation(t=181.0, idle=obs.idle, bases=obs.bases, gas_waiting="STIMPACK")
    tally.step(later, 13, [idle, busy], makers_idle=1, held=True, why=why)
    assert r.worker_held_s == 6.0 and r.worker_idle_production_s == 0.0  # held: apart
    assert r.army_idle_production_s == 6.0 and r.idle_worker_s == 6.0
    assert r.imbalance_s == 6.0 and r.gas_wait_s == 6.0 and r.workers_at == {"180": 13}
    assert asked == [7]  # asked when it stood, not every step
    assert r.idle_seen == [
        {"t": 175.0, "tag": 7, "at": [10, 21], "before": None, "idle_worker": "off"}
    ]  # idle IDLE_SEEN_S (5 s) by 181


def test_the_totals_round_and_the_report_has_every_field() -> None:
    r = Results(race="zerg", idle_worker_s=12.345, gas_wait_s=0.04)
    totals(r, 480.0, player_idle_s=3.21, player_blocked_s=1.06, actions=960)
    assert (r.idle_worker_s, r.gas_wait_s, r.end_s) == (12.3, 0.0, 480.0)
    assert (r.player_idle_banked_s, r.player_blocked_s, r.apm) == (3.2, 1.1, 120.0)
    out = report(r, None)
    assert out["scenario"] == "simtest" and out["ok"] and out["race"] == "zerg"
    assert not report(r, "SC2 crashed")["ok"]
