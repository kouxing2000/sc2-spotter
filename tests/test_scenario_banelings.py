"""The banelings scenario's bookkeeping and verdict, without SC2."""

from __future__ import annotations

import pytest
from fakes import config
from sc2.position import Point2

from scenarios.banelings import (
    DEFAULT_GAP,
    MIN_GAIN,
    SIDES,
    WORKER_SIDES,
    BanelingsScenario,
    Setup,
    Trial,
    player,
    scenario_name,
    spawn_spot,
)


def finished(
    plan: list[bool], survivors: list[int], setup: Setup | None = None
) -> BanelingsScenario:
    s = BanelingsScenario(plan, setup)
    for i, (on, n) in enumerate(zip(plan, survivors, strict=True)):
        s.trials.append(Trial(index=i, split_on=on, survivors=n))
    return s


def test_compare_verdict_needs_min_gain() -> None:
    plan = [True, False] * 5
    good = finished(plan, [6, 1] * 5).results()
    assert good["verdict"] == "PASS" and good["gain"] == 5.0
    assert good["survivors_on"] == [6] * 5 and good["survivors_off"] == [1] * 5
    close = finished(plan, [6, 5] * 5).results()
    assert close["gain"] == 1.0 < MIN_GAIN and close["verdict"] == "FAIL"


def test_unfinished_and_single_group_runs() -> None:
    s = finished([True, False], [5, 1])
    s.plan = [True, False, True, False]
    assert s.results()["verdict"].startswith("FAIL (not every trial")
    assert finished([True], [7]).results()["verdict"].startswith("RAN")


def test_drill_is_judged_by_the_human_and_overrides_are_not_false() -> None:
    s = finished([True] * 2, [3, 4], Setup.for_drill(DEFAULT_GAP))
    s.trials[0].human_overrides = 2
    results = s.results()
    assert results["verdict"].startswith("DRILL")
    assert results["human_overrides"] == 2 and results["false_human_overrides"] is None
    assert finished([True], [3]).results()["false_human_overrides"] == 0


class FakeMap:
    """Pathable everywhere except a wall at x in [46, 47] (east of the marines)."""

    def in_map_bounds(self, p: Point2) -> bool:
        return 0 <= p.x <= 88 and 0 <= p.y <= 96

    def in_pathing_grid(self, p: Point2) -> bool:
        return not (46 <= p.x <= 47)


def test_spawn_spot_is_exactly_gap_away_with_a_straight_open_line() -> None:
    center = Point2((44.0, 46.0))
    spot = spawn_spot(FakeMap(), center, 6.0)  # type: ignore[arg-type]
    assert center.distance_to(spot) == pytest.approx(6.0)
    assert spot.x < 44.0  # east is walled off, so it goes west (180 degrees)
    toward = spawn_spot(FakeMap(), center, 4.0, toward=Point2((44.0, 80.0)))  # type: ignore[arg-type]
    assert toward.x == pytest.approx(44.0) and toward.y == pytest.approx(50.0)


def test_setup_and_player() -> None:
    assert Setup().gap == DEFAULT_GAP == 4.0 and not Setup().drill  # G1: Steven chose 4
    drill = Setup.for_drill(4.0)
    assert drill.drill and drill.gap == 4.0 and drill.settle_s > Setup().settle_s
    assert player(1) == 1 and player(2) == 2


def test_each_race_is_tested_with_units_its_list_splits() -> None:
    """Every race's side (and its workers) is made of the units baneling_split moves for that
    race: a side the behavior ignores would measure nothing."""
    split = config().behaviors.baneling_split
    for race in ("terran", "zerg", "protoss"):
        for side in (SIDES[race], WORKER_SIDES[race]):
            assert side.race == race and side.types <= split.units_for(race), side
    assert SIDES["terran"].count == 10 and SIDES["terran"].min_gain == MIN_GAIN  # G1 unchanged
    assert [scenario_name(s) for s in (SIDES["terran"], SIDES["zerg"], WORKER_SIDES["zerg"])] == [
        "banelings",
        "banelings-zerg",
        "banelings_workers-zerg",
    ]


def test_the_side_sets_the_bar_and_the_report() -> None:
    side = SIDES["protoss"]
    plan = [True, False] * 2
    s = BanelingsScenario(plan, side=side)
    for i, (on, n) in enumerate(zip(plan, [4, 2, 5, 2], strict=True)):
        s.trials.append(Trial(index=i, split_on=on, survivors=n))
    results = s.results()
    assert results["race"] == "protoss" and results["min_gain"] == side.min_gain
    assert results["gain"] == 2.5 and results["verdict"] == "PASS"
    (row,) = results["value_rows"]
    assert row["on"] == 4.5 and row["off"] == 2.0 and row["better"] == "higher"
