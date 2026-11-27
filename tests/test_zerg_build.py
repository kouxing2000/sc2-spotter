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


def test_short_of_energy_or_at_the_very_end_is_not_judged() -> None:
    s = scenario()
    third = Fake(2, (60.0, 0.0))
    s.watch_injects(300.0, [third], [Fake(11, (56.0, 0.0), energy=24.0)])
    s.watch_injects(zb.GAME_S - zb.INJECT_LAST_S + 0.1, [third], [Fake(12, (57.0, 0.0), 50.0)])
    assert s._with_queen == set() and s._queen_near == {2}
    assert s._queens == {11, 12}
