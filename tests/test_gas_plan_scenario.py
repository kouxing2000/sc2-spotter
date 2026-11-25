"""The gas_plan scenario's verdicts (scenarios/gas_plan.py, deviation 163): they follow the
rule, so a run where the copilot rightly waits is not a failure. No SC2: results by hand."""

from __future__ import annotations

from typing import Any

from fakes import config

from scenarios.gas_plan import Results, refill_ok, terran_checks, your_take_off_back

GAS = config().macro.auto_gas


def sample(t: float, short: bool = True, minerals: int = 100) -> dict[str, Any]:
    return {"t": t, "short": short, "minerals": minerals}


def test_your_take_off_is_put_back_quickly_or_when_gas_is_short_again() -> None:
    r = Results(race="zerg", pulled_at=170.0, refilled_at=175.5)
    r.samples = [sample(170.0 + i) for i in range(20)]
    assert refill_ok(r, GAS)  # 5.5 s: short_hold_s and the walk
    r.refilled_at = 185.5  # 15.5 s, gas short all along: too slow
    assert not refill_ok(r, GAS)
    r.samples[3] = sample(173.0, short=False)  # short went off right after: it waited
    assert refill_ok(r, GAS)
    r.refilled_at = None
    assert not refill_ok(r, GAS)


def test_the_terran_part_reaches_0_or_stops_where_minerals_are_not_short() -> None:
    r = Results(race="terran", piled_at=72.9, down_at=[103.2, 118.9, 134.6])
    r.counts = [(34.0, 0), (35.0, 3), (103.2, 2), (118.9, 1), (134.6, 0)]
    r.samples = [sample(100.0 + i) for i in range(50)]
    assert all(terran_checks(r, GAS).values())
    # stopped at 1: minerals up to 450 after the last drop, so it was right to stop
    r.down_at = [103.2, 118.9]
    r.counts = r.counts[:-1]
    r.samples = [sample(100.0 + i, minerals=450 if i > 40 else 100) for i in range(50)]
    assert terran_checks(r, GAS)["taken_off_one_at_a_time"]
    # stopped at 1 with minerals short to the end: wrong
    r.samples = [sample(100.0 + i) for i in range(50)]
    assert not terran_checks(r, GAS)["taken_off_one_at_a_time"]
    # one at a time, spaced
    r.down_at = [103.2, 105.0]
    assert not terran_checks(r, GAS)["steady"]


def test_the_zerg_part_puts_your_early_take_off_back_at_once() -> None:
    """Deviation 166: gas short long after you took two off: back to 3 in one change."""
    r = Results(roach_at=100.0, up_at=[130.0], up_to=[3])
    assert your_take_off_back(r)
    assert not your_take_off_back(Results(roach_at=100.0, up_at=[130.0, 145.0], up_to=[2, 3]))
    assert not your_take_off_back(Results(roach_at=None, up_at=[130.0], up_to=[3]))
    assert not your_take_off_back(Results(roach_at=100.0, up_at=[50.0], up_to=[3]))
