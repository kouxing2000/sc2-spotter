"""Abandoned depots (Steven, 2026-12-15: "两个都修"; deviation 299): a Terran depot being built
that no SCV builds (its SCV died or was pulled away) and whose progress has not risen for
macro.auto_supply.abandoned_after_s is abandoned. Safe: the nearest mining SCV right-clicks it
(SMART) and builds it on. Not safe (macro.placement's checks, or hit lately): it is not on the
way, so a new depot is wanted. finish_abandoned false: as before. No SC2: snapshots."""

from __future__ import annotations

from typing import Any

from fakes import GATHER_SCV, config, lease, snapshot, unit
from fakes import cc as command_center
from sc2.constants import IS_CONSTRUCTING_SCV
from sc2.ids.ability_id import AbilityId

from copilot.config import with_overrides
from copilot.lease.models import Command, LeaseRequest
from copilot.macro.auto_supply import (
    RESUME_RETRY_S,
    SMART,
    TERRAN_BUILDS,
    TERRAN_WORKER,
    AutoSupply,
)
from copilot.macro.danger import Danger, Lost
from copilot.races import get_race
from copilot.snapshot import OrderView, Point, Snapshot, UnitView

CFG = config()
TERRAN = get_race("terran")
BUILD = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
SPOT: Point = (36.0, 22.0)  # the half-built depot
WAIT = CFG.macro.auto_supply.abandoned_after_s


def depot(tag: int = 50, pos: Point = SPOT, progress: float = 0.4, **kw: Any) -> UnitView:
    values: dict[str, Any] = {
        "is_structure": True,
        "build_progress": progress,
        "health_max": 400.0,
        "health_percentage": progress,
        "radius": 1.0,
        **kw,
    }
    return unit(tag, "SUPPLYDEPOT", pos=pos, **values)


def miner(tag: int, pos: Point, carrying: bool = False) -> UnitView:
    orders = (OrderView(GATHER_SCV, target_tag=900),)
    return unit(tag, "SCV", pos=pos, orders=orders, is_carrying=carrying)


def builder_on(tag: int, target: Point | int, pos: Point = (35.0, 22.0)) -> UnitView:
    """An SCV building: a new depot's order names its spot, a resumed one's its tag."""
    if isinstance(target, int):
        order = OrderView(BUILD, target_tag=target)
    else:
        order = OrderView(BUILD, target_point=target)
    return unit(tag, "SCV", pos=pos, orders=(order,), is_constructing=True)


def at(t: float, own: list[UnitView], left: float = 5, **kw: Any) -> Snapshot:
    """Game time t; the opening (cap 15) with `left` free; money for a depot."""
    loop = round(t * 22.4)
    return snapshot(own, time=t, loop=loop, step=loop, minerals=150, supply=(15 - left, 15), **kw)


def base(*extra: UnitView) -> list[UnitView]:
    """The command center, a far miner, a near one carrying and a near empty one."""
    return [
        command_center(),
        miner(1, (28.0, 30.0)),
        miner(2, (34.0, 26.0), carrying=True),
        miner(3, (33.0, 27.0)),
        *extra,
    ]


def supply(danger: Danger | None = None, **changes: Any) -> AutoSupply:
    cfg = with_overrides(CFG, {"macro": {"auto_supply": changes}}) if changes else CFG
    s = AutoSupply(cfg.macro.auto_supply, TERRAN)
    s.budget.describe(s.id, "SUPPLYDEPOT", 100)
    if danger is not None:
        s.danger = lambda: danger
    return s


def over_time(
    s: AutoSupply, own: list[UnitView], until: float = 10.0 + WAIT, **kw: Any
) -> list[LeaseRequest]:
    """Steps from 10 s to `until` with the same units; the last step's requests."""
    found: list[LeaseRequest] = []
    t = 10.0
    while t <= until + 1e-9:
        snap = at(t, own, **kw)
        found = s.find_triggers(snap)
        s.budget.end_step(snap)
        t += 0.5
    return found


def resumes(found: list[LeaseRequest]) -> list[LeaseRequest]:
    return [r for r in found if r.reason.startswith("finish")]


# ------------------------------------------------------------------ rule 3 and the config


def test_the_orders_and_the_config_are_real() -> None:
    assert SMART == AbilityId.SMART.value == 1
    assert BUILD in TERRAN_BUILDS
    assert frozenset(a.value for a in IS_CONSTRUCTING_SCV) == TERRAN_BUILDS
    assert TERRAN.worker == TERRAN_WORKER
    cfg = CFG.macro.auto_supply
    assert cfg.finish_abandoned is True
    assert cfg.abandoned_after_s == 3.0


# ------------------------------------------------------------------ when it is abandoned


def test_a_depot_with_no_scv_is_abandoned_once_it_has_not_risen_for_the_wait() -> None:
    s = supply()
    assert not resumes(over_time(s, base(depot()), until=10.0 + WAIT - 0.5))
    s = supply()
    found = resumes(over_time(s, base(depot())))
    assert [r.tag for r in found] == [3]  # the nearest not carrying (2 is nearer, carrying)
    assert "SUPPLYDEPOT 50" in found[0].reason


def test_a_depot_its_scv_builds_or_that_rises_is_not_abandoned() -> None:
    for scv in (builder_on(9, SPOT), builder_on(9, 50)):  # a new one, a resumed one
        assert not resumes(over_time(supply(), base(depot(), scv), until=20.0))
    # a right-click on it on the way there
    walking = unit(9, "SCV", pos=(30.0, 26.0), orders=(OrderView(SMART, target_tag=50),))
    assert not resumes(over_time(supply(), base(depot(), walking), until=20.0))
    # rising: being built, whatever the orders show
    s = supply()
    for i in range(30):
        t = 10.0 + 0.5 * i
        found = s.find_triggers(at(t, base(depot(progress=0.2 + 0.01 * i))))
        assert not resumes(found)


def test_the_resume_is_a_right_click_and_ends_once_the_scv_builds() -> None:
    s = supply()
    found = resumes(over_time(s, base(depot())))
    tag = found[0].tag
    held = lease("auto_supply", tag, restore="keep")
    snap = at(13.5, base(depot()))
    command = s.step(miner(tag, (33.0, 27.0)), held, snap)
    assert command == Command(SMART, target_tag=50)
    assert s.resumes == 1
    held = lease("auto_supply", tag, restore="keep", issued=command, step=snap.step)
    walking = unit(tag, "SCV", pos=(34.0, 24.0), orders=(OrderView(SMART, target_tag=50),))
    later = at(14.5, base(depot(), walking))
    assert s.step(walking, held, later) is None  # sent once
    assert not s.done(walking, held, later)  # on its way
    building = builder_on(tag, 50)
    assert s.done(building, held, at(16.0, base(depot(), building)))
    assert tag not in s.finisher.resume_for


def test_a_resume_that_never_shows_ends_and_is_asked_again_later() -> None:
    s = supply()
    found = resumes(over_time(s, base(depot())))
    tag = found[0].tag
    held = lease("auto_supply", tag, restore="keep")
    first = at(13.5, base(depot()))
    command = s.step(miner(tag, (33.0, 27.0)), held, first)
    assert command is not None
    held = lease(
        "auto_supply", tag, restore="keep", issued=command, step=first.step, start_loop=first.loop
    )
    idle = unit(tag, "SCV", pos=(33.0, 27.0))
    assert not s.done(idle, held, at(14.5, base(depot(), idle)))
    assert s.done(idle, held, at(16.0, base(depot(), idle)))  # ORDER_SETTLE_S, nothing
    # not asked again within RESUME_RETRY_S of the last ask, then asked
    asked = 10.0 + WAIT  # over_time's last step
    soon = s.find_triggers(at(asked + RESUME_RETRY_S - 0.5, base(depot())))
    assert not resumes(soon)
    assert resumes(s.find_triggers(at(asked + RESUME_RETRY_S + 0.5, base(depot()))))


def test_a_refused_scv_is_skipped_and_another_one_asked_next_step() -> None:
    s = supply()
    found = resumes(over_time(s, base(depot())))
    s.note_rejected(found[0], 4, round(13.5 * 22.4))
    again = resumes(s.find_triggers(at(14.0, base(depot()))))
    assert [r.tag for r in again] == [1]  # the far one not carrying, now that 3 is the human's


def test_the_same_scv_never_gets_a_new_depot_and_a_resume_in_one_step() -> None:
    s = supply()
    s.placement = (40.0, 20.0)
    over_time(s, base(depot()), until=10.0 + WAIT - 0.5, left=1)
    # left 1 in the opening: a new depot is wanted only once the shell is not on the way;
    # here it is safe, so it counts: only the resume
    found = s.find_triggers(at(10.0 + WAIT, base(depot()), left=1))
    assert [r.reason.split()[0] for r in found] == ["finish"]


# ------------------------------------------------------------------ safe or not


def roach(pos: Point) -> UnitView:
    return unit(700, "ROACH", pos=pos, ground_range=4.0, radius=0.625)


def test_an_enemy_in_reach_leaves_it_and_a_new_depot_is_wanted() -> None:
    danger = Danger(CFG.macro.placement)
    near = roach((SPOT[0] + 6.0, SPOT[1]))  # reach 4 + 0.625 + 2, + the depot's half: 7.6
    s = supply(danger)
    found = over_time(s, base(depot()), left=1, enemies=[near])
    assert not resumes(found)
    snap = at(10.0 + WAIT + 0.5, base(depot()), left=1, enemies=[near])
    assert s.on_the_way(snap) == 0
    s.find_triggers(snap)
    assert s.placement_wanted  # a new depot, at a spot placement.py finds safe
    # the same enemy farther: safe, it counts and is finished
    far = roach((SPOT[0] + 9.0, SPOT[1]))
    s = supply(danger)
    found = over_time(s, base(depot()), left=1, enemies=[far])
    assert [r.tag for r in resumes(found)] == [3]
    assert s.on_the_way(at(20.0, base(depot()), left=1, enemies=[far])) == 1


def test_a_building_lost_near_it_or_a_hit_on_it_leaves_it() -> None:
    danger = Danger(CFG.macro.placement)
    danger.lost = [Lost(9.0, (SPOT[0] + 3.0, SPOT[1]), "SUPPLYDEPOT")]
    assert not resumes(over_time(supply(danger), base(depot()), left=1))
    # hit 1 s ago (Danger.watch saw its life drop): not now; HURT_S later it is finished
    danger = Danger(CFG.macro.placement)
    danger.watch(at(9.0, base(depot(health_percentage=0.5))))
    danger.watch(at(12.5, base(depot(health_percentage=0.45))))
    s = supply(danger)
    assert not resumes(over_time(s, base(depot(health_percentage=0.45)), until=13.0))
    assert resumes(s.find_triggers(at(18.0, base(depot(health_percentage=0.45)))))


def test_safe_placement_off_still_checks_before_sending_an_scv() -> None:
    """macro.placement.safe is about where to place: with it off (safe_placement's off trial)
    an SCV sent to a depot in a roach's range was killed, five times over."""
    danger = Danger(CFG.macro.placement.model_copy(update={"safe": False}))
    near = roach((SPOT[0] + 6.0, SPOT[1]))
    s = supply(danger)
    assert not resumes(over_time(s, base(depot()), enemies=[near]))
    assert s.unsafe_abandoned(at(20.0, base(depot()), enemies=[near])) == {50}


# ------------------------------------------------------------------ off, and the other races


def test_off_it_counts_as_on_the_way_and_sits() -> None:
    danger = Danger(CFG.macro.placement)
    near = roach((SPOT[0] + 6.0, SPOT[1]))
    s = supply(danger, finish_abandoned=False)
    assert not over_time(s, base(depot()), until=20.0, left=1, enemies=[near])
    snap = at(20.5, base(depot()), left=1, enemies=[near])
    assert s.on_the_way(snap) == 1
    s.find_triggers(snap)
    assert not s.placement_wanted  # the supply block of the bug


def test_protoss_and_zerg_never_resume() -> None:
    for race, building, worker in (("protoss", "PYLON", "PROBE"), ("zerg", "OVERLORD", "DRONE")):
        s = AutoSupply(CFG.macro.auto_supply, get_race(race))
        assert not s.finishes()
        shell = unit(50, building, pos=SPOT, is_structure=True, build_progress=0.4)
        drone = unit(3, worker, pos=(33.0, 27.0), orders=(OrderView(GATHER_SCV, target_tag=900),))
        assert s.abandoned(at(30.0, [command_center(), drone, shell])) == []
