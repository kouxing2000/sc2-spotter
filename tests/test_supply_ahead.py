"""auto_supply in the simtest's Terran block (2026-11-24, deviation 169): a dropped depot order
frees the builder after ORDER_SETTLE_S, and the rate looks at what the production buildings
take, not only the supply seen rising."""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import config, unit
from sc2.ids.ability_id import AbilityId
from test_coach_steps import coach_for, write_build
from test_macro import TERRAN, cc, lease, scv, supply_snap

from copilot.coach.facts import GameFacts
from copilot.config import seconds_to_loops, with_overrides
from copilot.lease.models import Command, IssuedCommand
from copilot.macro.auto_supply import ORDER_SETTLE_S, AutoSupply
from copilot.snapshot import OrderView

CFG = config()
DEPOT = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
MARINE = AbilityId.BARRACKSTRAIN_MARINE.value
TANK = AbilityId.FACTORYTRAIN_SIEGETANK.value
FACTS = GameFacts(
    creation={"MARINE": MARINE, "SIEGETANK": TANK},
    supply={"MARINE": 1.0, "SIEGETANK": 3.0},
    times={"MARINE": 18.0, "SIEGETANK": 32.0},
)


def test_a_dropped_depot_order_frees_the_builder_after_order_settle_s() -> None:
    """The simtest's 4:50: the order went out in the same game loop as the player's Siege
    Tank, the game dropped it, and the SCV was held 8 s (the lease's timeout) with nothing
    built; the depot was asked for again only at 299 s, blocked from 303 s."""
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    held = lease("auto_supply")
    held.last_issued = IssuedCommand(1, Command(DEPOT, (34.0, 34.0)), 100, 10)
    settle = seconds_to_loops(ORDER_SETTLE_S)
    early = supply_snap(left=2, loop=100 + settle - 1)
    early = early.__class__(**{**early.__dict__, "step": 11})
    assert not supply.done(scv(1, gathering=True), held, early)  # it may still show
    late = early.__class__(**{**early.__dict__, "loop": 100 + settle})
    assert supply.done(scv(1, gathering=True), held, late)  # never got it: free, ask again
    assert supply.done(scv(1, is_constructing=True), held, early)  # walking or building


def production(tmp_path: Path) -> tuple[object, list[object]]:
    build = write_build(tmp_path, "terran", "  - { time: '9:00', item: MARINE, say: x }\n")
    coach = coach_for("terran", build, facts=FACTS)
    reactor = unit(
        10, "BARRACKS", is_structure=True, addon="REACTOR",
        orders=(OrderView(MARINE), OrderView(MARINE), OrderView(MARINE)),
    )  # fmt: skip
    plain = unit(11, "BARRACKS", is_structure=True, orders=(OrderView(MARINE), OrderView(MARINE)))
    factory = unit(12, "FACTORY", is_structure=True, orders=(OrderView(TANK),))
    idle = unit(13, "STARPORT", is_structure=True)
    building = unit(14, "BARRACKS", is_structure=True, build_progress=0.5)
    return coach, [reactor, plain, factory, idle, building]


def test_the_production_rate_counts_what_the_buildings_make_now(tmp_path: Path) -> None:
    coach, own = production(tmp_path)
    snap = supply_snap(left=6, cap=54, own=own)  # type: ignore[arg-type]
    # reactor: two marines at once (the third waits), the plain one: one, the factory: a tank
    expected = 3 * 1.0 / 18.0 + 3.0 / 32.0
    assert abs(coach.production_rate(snap) - expected) < 1e-9  # type: ignore[attr-defined]
    assert coach_for("terran", coach.tracker.order).production_rate(snap) == 0.0  # type: ignore[attr-defined]  # no facts


def test_auto_supply_looks_ahead_at_the_production(tmp_path: Path) -> None:
    coach, own = production(tmp_path)
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    supply.production = coach.production_rate  # type: ignore[attr-defined]
    snap = supply_snap(left=8, cap=54, own=[cc(), scv(1, gathering=True), *own])  # type: ignore[list-item]
    rate = 3 / 18 + 3 / 32  # 0.26 a second: 25 s of it is 6.5, + margin 2
    assert supply.rate(snap) == rate
    assert supply.ahead(snap) == 9
    assert supply.needed(snap)  # 8 left: a depot now (the supply seen rising said not yet)
    off = with_overrides(CFG, {"macro": {"auto_supply": {"production_rate": False}}})
    plain = AutoSupply(off.macro.auto_supply, TERRAN)
    plain.production = coach.production_rate  # type: ignore[attr-defined]
    assert plain.rate(snap) == 0.0 and not plain.needed(snap)


def test_a_cap_dropping_back_after_losses_is_not_the_opening() -> None:
    """Round 2 (2026-11-25, deviation 171): pylons killed, 36/46 -> 29/23, and auto_supply,
    calling a cap below late_from_cap the opening, built one at a time with 5000 banked."""
    s = AutoSupply(CFG.macro.auto_supply, TERRAN)
    own = [cc(), scv(1, gathering=True), scv(2, (40.0, 40.0), gathering=True)]
    assert s.opening(supply_snap(left=2, cap=15, own=own))  # a new game: the opening
    s.needed(supply_snap(left=10, cap=46, own=own))  # the cap got past 31 once
    assert not s.opening(supply_snap(left=-6, cap=23, own=own))


def test_supply_lost_below_used_orders_the_deficit_at_once() -> None:
    s = AutoSupply(CFG.macro.auto_supply, TERRAN)
    own = [cc(), scv(1, gathering=True), scv(2, (40.0, 40.0), gathering=True)]
    s.needed(supply_snap(left=10, cap=46, own=own))
    walking = [
        unit(10 + i, "SCV", is_constructing=True, orders=(OrderView(DEPOT, (30.0 + i, 40.0)),))
        for i in range(3)
    ]  # three depots on the way (max_depots)
    lost = supply_snap(left=-20, cap=31, own=[*own, *walking])  # 51/31
    assert s.on_the_way(lost) == 3
    assert s.needed(lost)  # -20 + 24 < the need: a fourth, past max_depots
    fine = supply_snap(left=4, cap=31, own=[*own, *walking])
    assert not s.needed(fine)  # not below used: max_depots as before


def test_remind_modes_supply_soon_comes_in_time_at_the_rate(tmp_path: Path) -> None:
    """Round 2 (2026-11-25, deviation 171): with supply on remind, "快卡人口了" came at 6 left
    while supply rose 0.4 a second; the player's depot was too late, blocked 8 s. The coach's
    threshold is now auto_supply's look ahead after the opening."""
    from fakes import snapshot

    build = write_build(tmp_path, "terran", "  - { time: '9:00', item: MARINE, say: x }\n")
    coach = coach_for("terran", build)
    ten_left = snapshot([], supply=(59, 69), time=420.0)
    assert coach._supply_soon(ten_left) is None  # 10 > 6: not yet, as before
    coach.supply_ahead = lambda s: 12  # 0.4 a second x 25 s + 2
    coach.supply_opening = lambda s: False
    assert coach._supply_soon(ten_left) is not None  # in time for a depot
    coach.supply_opening = lambda s: True  # the opening: its own 3
    assert coach._supply_soon(ten_left) is None


def test_idle_production_with_money_banked_is_supply_about_to_go(tmp_path: Path) -> None:
    """Round 3 (2026-11-25, deviation 172): 79/93 with 320 minerals and the barracks idle;
    80 -> 86 in 5 s when the money came. The look ahead adds what idle production could start
    now with the bank: its cheapest unit per free slot, cheapest first, while the money lasts."""
    facts = GameFacts(
        creation={"MARINE": MARINE, "SIEGETANK": TANK},
        supply={"MARINE": 1.0, "SIEGETANK": 3.0, "MARAUDER": 2.0, "HELLION": 2.0},
        times={"MARINE": 18.0, "SIEGETANK": 32.0},
        costs={
            "MARINE": (50, 0),
            "MARAUDER": (100, 25),
            "SIEGETANK": (150, 125),
            "HELLION": (100, 0),
        },
    )
    build = write_build(tmp_path, "terran", "  - { time: '9:00', item: MARINE, say: x }\n")
    coach = coach_for("terran", build, facts=facts)
    reactor = unit(10, "BARRACKS", is_structure=True, addon="REACTOR")  # two free slots
    busy = unit(11, "BARRACKS", is_structure=True, orders=(OrderView(MARINE),))
    factory = unit(12, "FACTORY", is_structure=True)  # a hellion (no tech lab: no tank)
    own = [reactor, busy, factory]
    rich = supply_snap(left=14, cap=93, own=own, minerals=320)  # type: ignore[arg-type]
    assert coach.idle_burst(rich) == 1 + 1 + 2  # two marines (100), a hellion (200 in all)
    poor = supply_snap(left=14, cap=93, own=own, minerals=120)  # type: ignore[arg-type]
    assert coach.idle_burst(poor) == 2  # two marines, then out of money
    s = AutoSupply(CFG.macro.auto_supply, TERRAN)
    s.needed(supply_snap(left=40, cap=93, own=own))  # past the opening
    s.production = lambda snap: 0.4  # 0.4 x 25 + 2 = 12
    s.burst = coach.idle_burst
    assert s.ahead(rich) == 16  # + the 4 the idle production could start: 14 left is needed
    assert s.needed(rich)
    s.burst = None
    assert s.ahead(rich) == 12 and not s.needed(rich)  # the rate alone: not yet (round 3)


def test_the_coach_says_when_a_capped_line_may_come_again(tmp_path: Path) -> None:
    """Round 3 (2026-11-25, deviation 172): worker_idle was held back by Steven's per-minute
    cap (6 capped lines in 60 s): not wrongly quiet. The rig asks the coach when it may speak."""
    build = write_build(tmp_path, "terran", "  - { time: '9:00', item: MARINE, say: x }\n")
    coach = coach_for("terran", build)
    assert coach.next_allowed("worker_idle", 100.0) == float("-inf")  # never said: free
    coach._last_fired["worker_idle"] = 103.2
    coach._streak["worker_idle"] = 1
    assert coach.next_allowed("worker_idle", 110.0) == pytest.approx(113.2)  # its 10 s cooldown
    coach._capped_times.extend([67.0, 84.1, 91.6, 100.7, 103.2, 109.8])  # the cap is full
    # the first slot frees at 127
    assert coach.next_allowed("worker_idle", 120.0) == pytest.approx(127.0)
    assert coach.next_allowed("supply_soon", 120.0) == float("-inf")  # not capped
