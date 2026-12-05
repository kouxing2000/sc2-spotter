"""The build tracker and orders (copilot/coach/build_tracker.py): an order a finished building
answers already is not one more on the way, and a step done on orders alone opens again when
the game refuses the order. 2026-11-27, the Terran session: tvtstd's third command center was
done the frame the natural finished (its SCV still had the build order), and zvtbane's Baneling
Nest stayed done after the game refused it (CantBuildLocationInvalid)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from fakes import snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import BuildOrder, BuildStep, BuildTracker
from copilot.coach.facts import GameFacts
from copilot.races import get_race
from copilot.snapshot import OrderView, Point, Snapshot, UnitView

BUILD_CC = AbilityId.TERRANBUILD_COMMANDCENTER.value
BUILD_REFINERY = AbilityId.TERRANBUILD_REFINERY.value
BUILD_BARRACKS = AbilityId.TERRANBUILD_BARRACKS.value
TECH_LAB = AbilityId.BUILD_TECHLAB_BARRACKS.value
ORBITAL = AbilityId.UPGRADETOORBITAL_ORBITALCOMMAND.value
BUILD_GATEWAY = AbilityId.PROTOSSBUILD_GATEWAY.value
BUILD_NEST = AbilityId.ZERGBUILD_BANELINGNEST.value
STIM = AbilityId.BARRACKSTECHLABRESEARCH_STIMPACK.value
FACTS = GameFacts(
    creation={
        "COMMANDCENTER": BUILD_CC,
        "REFINERY": BUILD_REFINERY,
        "BARRACKS": BUILD_BARRACKS,
        "BARRACKSTECHLAB": TECH_LAB,
        "ORBITALCOMMAND": ORBITAL,
        "GATEWAY": BUILD_GATEWAY,
        "BANELINGNEST": BUILD_NEST,
    },
    research={"STIMPACK": STIM},
)
MAIN: Point = (92.5, 24.5)
NATURAL: Point = (52.5, 21.5)


def tracker(race: str, *steps: tuple[str, int]) -> BuildTracker:
    """Steps of (item, count), all at 10 supply; the race's aliases (an orbital is a CC)."""
    kind = "upgrade" if steps and steps[0][0] == "STIMPACK" else "unit"
    order = BuildOrder(
        "t",
        race,
        tuple(
            BuildStep(i, item, kind, item, item, supply=10, count=count)
            for i, (item, count) in enumerate(steps)
        ),
    )
    aliases = {k: list(v) for k, v in get_race(race).aliases.items()}
    return BuildTracker(order, FACTS, aliases)


def building(tag: int, kind: str, pos: Point, progress: float = 1.0, **kw: Any) -> UnitView:
    return unit(tag, kind, pos=pos, is_structure=True, build_progress=progress, **kw)


def worker(
    tag: int, kind: str, ability: int, point: Point | None = None, target: int = 0
) -> UnitView:
    return unit(tag, kind, orders=(OrderView(ability, target or None, point),))


def at(t: float, *units: UnitView, **kw: Any) -> Snapshot:
    return snapshot(units, time=t, supply=(10, 15), **kw)


def done(t: BuildTracker) -> list[str]:
    return [s.item for s in t.order.steps if s.index in t.done]


# ---------------------------------------------------------------- an order answered already


def test_the_natural_finished_with_its_scv_still_ordered_is_one_base_not_two() -> None:
    """tvtstd (runs/simtest-terran-20261127-205136, loop 5472; -203608, loop 5172): the main an
    orbital, the natural just finished, its SCV's order to build it not gone yet. It counted
    as a third command center: the third base's step done with two bases all game."""
    t = tracker("terran", ("COMMANDCENTER", 1), ("COMMANDCENTER", 2))
    main = building(100, "ORBITALCOMMAND", MAIN)
    t.update(at(1.0, main))  # the start: one
    builder = worker(50, "SCV", BUILD_CC, NATURAL)
    t.update(at(2.0, main, builder, building(101, "COMMANDCENTER", NATURAL, 0.99)))
    assert done(t) == ["COMMANDCENTER"]
    finished = at(3.0, main, builder, building(101, "COMMANDCENTER", NATURAL))
    status = t.update(finished)
    assert t.have("COMMANDCENTER", finished) == 2
    assert done(t) == ["COMMANDCENTER"]
    assert status.current is not None and status.current.index == 1  # the third: still to do
    walking = worker(51, "SCV", BUILD_CC, (24.5, 23.5))  # an SCV on its way to the third
    t.update(at(4.0, main, building(101, "COMMANDCENTER", NATURAL), walking))
    assert done(t) == ["COMMANDCENTER", "COMMANDCENTER"]


@pytest.mark.parametrize(
    ("item", "units", "geysers"),
    [
        # a construction resumed: the SCV's order names the building
        (
            "COMMANDCENTER",
            [worker(50, "SCV", BUILD_CC, target=101), building(101, "COMMANDCENTER", NATURAL)],
            {},
        ),
        # a refinery's order names the geyser; the refinery stands on it
        (
            "REFINERY",
            [
                worker(50, "SCV", BUILD_REFINERY, target=900),
                building(901, "REFINERY", (60.5, 30.5)),
            ],
            {900: (60.5, 30.5)},
        ),
        # an add-on: the barracks' order has no target; the tech lab is at its add-on spot
        (
            "BARRACKSTECHLAB",
            [
                building(200, "BARRACKS", (80.5, 30.5), orders=(OrderView(TECH_LAB),)),
                building(201, "BARRACKSTECHLAB", (83.0, 30.0)),
            ],
            {},
        ),
        # a morph done (the orbital is that unit), its order not gone yet
        (
            "ORBITALCOMMAND",
            [building(101, "ORBITALCOMMAND", NATURAL, orders=(OrderView(ORBITAL),))],
            {},
        ),
    ],
)
def test_an_order_for_a_finished_one_is_not_another(
    item: str, units: list[UnitView], geysers: dict[int, Point]
) -> None:
    t = tracker("terran", (item, 1))
    assert t.have(item, replace(at(1.0, *units), geysers=geysers)) == 1


def test_an_order_for_another_spot_is_still_on_the_way() -> None:
    t = tracker("terran", ("REFINERY", 1))
    first = building(901, "REFINERY", (60.5, 30.5))
    second = worker(50, "SCV", BUILD_REFINERY, target=902)  # the other geyser
    snap = replace(at(1.0, first, second), geysers={900: (60.5, 30.5), 902: (67.5, 33.5)})
    assert t.have("REFINERY", snap) == 2
    lab = building(201, "BARRACKSTECHLAB", (83.0, 30.0))
    other = building(210, "BARRACKS", (80.5, 40.5), orders=(OrderView(TECH_LAB),))
    assert (
        tracker("terran", ("BARRACKSTECHLAB", 1)).have("BARRACKSTECHLAB", at(1.0, lab, other)) == 2
    )


# ---------------------------------------------------------------- the game refused the order


@pytest.mark.parametrize(
    ("race", "kind", "item", "ability"),
    [
        ("terran", "SCV", "BARRACKS", BUILD_BARRACKS),
        ("protoss", "PROBE", "GATEWAY", BUILD_GATEWAY),
        ("zerg", "DRONE", "BANELINGNEST", BUILD_NEST),
    ],
)
def test_a_step_done_on_an_order_the_game_refused_is_open_again(
    race: str, kind: str, item: str, ability: int
) -> None:
    """zvtbane (runs/simtest-zerg-20261127-203420): the drone's Baneling Nest was done at the
    order (5:16) and stayed done after the game refused it (CantBuildLocationInvalid, 5:19):
    no nest, no banelings, and the coach never said it again."""
    t = tracker(race, (item, 1))
    t.update(at(1.0))
    ordered = worker(50, kind, ability, (40.0, 40.0))
    status = t.update(at(2.0, ordered))
    assert [s.item for s in status.completed] == [item]
    refused = unit(50, kind)  # back to mining: no order, no building
    assert t.update(at(3.0, refused)).current is None  # within order_grace_s: still done
    status = t.update(at(4.0, refused))
    assert status.current is not None and status.current.item == item
    assert done(t) == [] and t.reopened == [(0, 4.0)]
    t.update(at(5.0, worker(50, kind, ability, (44.0, 40.0))))  # ordered again
    t.update(at(6.0, building(300, item, (44.0, 40.0), 0.1)))  # and it is there
    assert done(t) == [item] and t.on_order == {}
    assert t.update(at(20.0)).current is None  # sticky now: destroyed, it stays done


def test_an_order_that_turns_into_the_unit_stays_done() -> None:
    """The order gone the frame the building shows: built, never open again."""
    t = tracker("terran", ("BARRACKS", 1))
    t.update(at(1.0))
    t.update(at(2.0, worker(50, "SCV", BUILD_BARRACKS, (40.5, 40.5))))
    for time in (2.5, 5.0, 9.0):
        t.update(at(time, building(300, "BARRACKS", (40.5, 40.5), 0.1 * time)))
    t.update(at(30.0))  # destroyed
    assert done(t) == ["BARRACKS"] and t.on_order == {} and t.reopened == []


def test_a_research_cancelled_is_open_again() -> None:
    t = tracker("terran", ("STIMPACK", 1))
    lab = building(201, "BARRACKSTECHLAB", (83.0, 30.0))
    t.update(at(1.0, lab))
    t.update(at(2.0, replace(lab, orders=(OrderView(STIM),))))
    assert done(t) == ["STIMPACK"]
    t.update(at(5.0, lab))
    assert done(t) == []
    t.update(at(6.0, replace(lab, orders=(OrderView(STIM),))))
    t.update(at(200.0, lab, upgrades=["STIMPACK"]))
    t.update(at(201.0, lab))  # researched: never open again
    assert done(t) == ["STIMPACK"] and t.on_order == {}


# ---------------------------------------------------------------- a unit morphed on

ROACH_EGG = AbilityId.LARVATRAIN_ROACH.value
TO_RAVAGER = AbilityId.MORPHTORAVAGER_RAVAGER.value  # 2330 in this SC2 (Z27)


def test_a_roach_morphed_into_a_ravager_still_counts_for_the_roach_step() -> None:
    """The ravager practice build (runs/simtest-zerg-20261204-192110): "six roaches", done on
    the eggs; two roaches became ravagers while the last eggs hatched, the step counted four
    roaches, opened again and the coach said they were behind (build_behind). A ravager (its
    cocoon too) is still a roach the step made, as a lair is still a hatchery."""
    facts = replace(FACTS, creation={**FACTS.creation, "ROACH": ROACH_EGG})
    steps = tuple(BuildStep(i, "ROACH", "unit", "蟑螂", "Roach", 10, count=i + 1) for i in range(4))
    aliases = {k: list(v) for k, v in get_race("zerg").aliases.items()}
    t = BuildTracker(BuildOrder("t", "zerg", steps), facts, aliases)
    t.update(at(1.0))
    roaches = [unit(60 + i, "ROACH") for i in range(2)]
    eggs = [unit(70 + i, "EGG", orders=(OrderView(ROACH_EGG),)) for i in range(2)]
    t.update(at(2.0, *roaches, *eggs))
    assert done(t) == ["ROACH"] * 4 and len(t.on_order) == 2  # the last two on their eggs
    cocoons = [unit(60 + i, "RAVAGERCOCOON", orders=(OrderView(TO_RAVAGER),)) for i in range(2)]
    hatched = [unit(70 + i, "ROACH") for i in range(2)]
    for time in (3.0, 5.0, 10.0):
        t.update(at(time, *cocoons, *hatched))
    t.update(at(20.0, *(unit(60 + i, "RAVAGER") for i in range(2)), *hatched))
    assert done(t) == ["ROACH"] * 4 and t.reopened == [] and t.on_order == {}


def test_the_morphs_are_burnysc2_names() -> None:
    from sc2.ids.unit_typeid import UnitTypeId

    from copilot.coach.build_tracker import MORPHED_INTO

    names = {name for base, into in MORPHED_INTO.items() for name in (base, *into)}
    assert names <= set(UnitTypeId.__members__)


# ---------------------------------------------------------------- peek (Z46)


def test_peek_gives_the_current_step_and_changes_nothing() -> None:
    """Z46: the behaviors look before the coach's first update (copilot.pipeline
    `_build_step`): `peek` gives the step `update` would, what the game started with counted
    from the first snapshot, the steps a `skip` leaves out passed over, and the tracker as
    it was (nothing done, the start not taken)."""
    t = tracker("terran", ("BARRACKS", 1), ("REFINERY", 1))
    main = building(300, "BARRACKS", (40.5, 40.5))  # there from the start: not the step's
    status = t.peek(at(0.0, main))
    assert status.current is not None and status.current.item == "BARRACKS"
    assert status.due and status.due_for_s == 0.0 and status.completed == ()
    skipped = t.peek(at(0.0, main), lambda s: s.item == "BARRACKS").current
    assert skipped is not None and skipped.item == "REFINERY"
    assert t.done == set() and t.on_order == {}
    assert t.update(at(0.0, main)).current == status.current  # update agrees
    assert t.peek(at(5.0, main)).due_for_s == 5.0  # due since the update at 0:00
    ordered = t.peek(at(6.0, main, worker(50, "SCV", BUILD_BARRACKS, (44.5, 40.5))))
    assert ordered.current is not None and ordered.current.item == "REFINERY"
    assert t.done == set() and t.on_order == {}  # still not done: peek marks nothing
