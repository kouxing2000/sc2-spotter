"""zerg_build's inject check, without SC2 (scenarios/zerg_build.py watch_injects): a hatchery
is judged once a queen auto_inject could use was there, not when one only came near."""

from __future__ import annotations

import math
from types import SimpleNamespace
from typing import Any

from scenarios import zerg_build as zb


class Fake:
    """A burnysc2 Unit's few fields the check reads."""

    def __init__(
        self,
        tag: int,
        at: tuple[float, float],
        energy: float = 0.0,
        orders: tuple[int, ...] = (),
        buffs: tuple[int, ...] = (),
    ) -> None:
        self.tag, self.at, self.energy = tag, at, energy
        self._proto = SimpleNamespace(buff_ids=list(buffs), orders=list(orders))

    def distance_to(self, other: Fake) -> float:
        return math.dist(self.at, other.at)


def scenario() -> zb.ZergBuildScenario:
    return zb.ZergBuildScenario([], {}, reach=10.0, energy=25.0)


def report(s: zb.ZergBuildScenario) -> dict[str, Any]:
    s.results.queen_hatcheries = sorted(s._with_queen)
    s.results.injected_hatcheries = sorted(s._injected)
    s.results.acquires = {"auto_inject": zb.MIN_INJECTS}
    s.finished = True
    return s.report(None, {})


def test_a_queen_that_only_fought_near_the_hatchery_does_not_count() -> None:
    """The flaky runs: the fetched queen came within reach of the third (at the Terran's
    natural), fought its marines (an attack order: not idle) and died; never injected."""
    s = scenario()
    main, third = Fake(1, (0.0, 0.0), buffs=(zb.INJECTED,)), Fake(2, (60.0, 0.0))
    home = Fake(10, (3.0, 0.0), energy=30.0)
    fetched = Fake(11, (55.0, 0.0), energy=76.0, orders=(23, 16))  # attack, then the move
    s.watch_injects(340.0, [main, third], [home, fetched])
    assert s._queen_near == {1, 2} and s._with_queen == {1} and s._injected == {1}
    assert report(s)["checks"]["inject"]


def test_an_idle_queen_with_the_energy_in_reach_is_judged() -> None:
    s = scenario()
    third = Fake(2, (60.0, 0.0))
    s.watch_injects(345.0, [third], [Fake(11, (56.0, 0.0), energy=25.0)])
    assert s._with_queen == {2}
    assert not report(s)["checks"]["inject"]  # never injected: the check fails


def test_a_queen_auto_join_took_into_a_fight_at_home_at_once_is_not_judged() -> None:
    """Lean 2026-12-08 (deviation 220): the queen made at the third was ready one step, then
    auto_join (asked before auto_inject) sent her at the marines there and she died. Ready for
    longer than JOIN_GRACE_S before auto_join took her: judged, as before."""
    s = scenario()
    main, third = Fake(1, (0.0, 0.0), buffs=(zb.INJECTED,)), Fake(2, (60.0, 0.0))
    home = Fake(10, (3.0, 0.0), energy=30.0)
    queen = Fake(11, (56.0, 0.0), energy=25.0)
    s.watch_injects(300.0, [main, third], [home, queen])
    s.watch_injects(300.1, [main, third], [home], joined={11})  # her lease, the step after
    assert s._with_queen == {1} and s._joined_only == {2}
    assert report(s)["checks"]["inject"]
    later = scenario()
    for t in (300.0, 301.0, 302.0, 303.0):
        later.watch_injects(t, [third], [queen])
    later.watch_injects(303.1, [third], [], joined={11})
    assert later._with_queen == {2} and later._joined_only == set()
    assert not report(later)["checks"]["inject"]  # ready 3 s, never injected: fails


def test_short_of_energy_or_at_the_very_end_is_not_judged() -> None:
    s = scenario()
    third = Fake(2, (60.0, 0.0))
    s.watch_injects(300.0, [third], [Fake(11, (56.0, 0.0), energy=24.0)])
    s.watch_injects(zb.GAME_S - zb.INJECT_LAST_S + 0.1, [third], [Fake(12, (57.0, 0.0), 50.0)])
    assert s._with_queen == set() and s._queen_near == {2}
    assert s._queens == {11, 12}


def test_a_drone_waiting_for_the_queens_hold_is_not_late() -> None:
    """2026-11-27: with the third hatchery built (the human used to give it up), auto_queens
    saved 175 for its inject queen and the drones waited (Z3, Z22's turn); auto_worker only
    spends what the Budget leaves, so those seconds are drone_queen_wait_s, not late."""
    money = zb.ZergBuildScenario.drone_money
    assert money(200, None, 0) == "could"
    assert money(200, None, 175) == "queens"  # 25 left
    assert money(400, None, 175) == "could"  # 225 left: a drone and an overlord
    assert money(140, None, 175) == "no"  # short anyway
    assert money(200, (0, 100), 175) == "no"  # the build's step keeps it (Z39) first
    s = scenario()
    for t in (1.0, 2.0, 3.0):  # 3 s the queens hold it: not late
        s.count_drones("queens", 1.0, t)
    s.count_drones("no", 1.0, 4.0)
    assert s.results.drone_late_s == 0.0 and s.results.drone_queen_wait_s == 3.0
    for t in (5.0, 6.0, 7.0):  # 3 s it could: late beyond LATE_SLACK_S, as before
        s.count_drones("could", 1.0, t)
    s.count_drones("queens", 1.0, 8.0)  # the queens' hold ends that stretch
    assert s.results.drone_late_s == 3.0 - zb.LATE_SLACK_S
    assert s.results.drone_late_gaps == ["0:08 +3.0s"]
    r = report(s)
    assert r["drone_queen_wait_s"] == 4.0 and r["checks"]["drones"]


def test_the_coach_must_skip_the_third_the_human_takes_anyway() -> None:
    """Simple64 gives us two bases: the coach marks the build's third hatchery off the map
    (deviation 313), and only that; the synthetic human still takes it, on purpose."""
    from copilot.coach.build_tracker import BuildStep

    def step(index: int, item: str) -> BuildStep:
        return BuildStep(index=index, item=item, kind="unit", say=item, label=item.title())

    steps = [step(1, "OVERLORD"), step(3, "HATCHERY"), step(9, "HATCHERY"), step(10, "QUEEN")]
    for off_map, ok in ((["9 HATCHERY"], True), ([], False), (["3 HATCHERY", "9 HATCHERY"], False)):
        s = zb.ZergBuildScenario(steps, {}, reach=10.0, energy=25.0)
        assert s.third == "9 HATCHERY"
        s.results.coach_off_map = off_map
        assert report(s)["checks"]["coach"] is ok
