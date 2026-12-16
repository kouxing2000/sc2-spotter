"""auto_step's own half-built buildings (Steven, 2026-12-15, asked whether a half-built barracks
whose SCV died should be finished: "Only the copilot's"; deviation 303). A Terran building
auto_step placed (known by the spot its SCV was sent to, then by its tag) that no SCV builds
and whose progress has not risen for macro.auto_step.abandoned_after_s is abandoned. Safe: the
nearest mining SCV right-clicks it (SMART), no new try and no "帮你造了". Not safe: left, no
other one. A building the human placed is never touched. finish_abandoned false: as before.
The detection, safety and resume are copilot/macro/abandoned.py's (auto_supply's depots, 299).
No SC2: snapshots."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from fakes import GATHER_SCV, config, lease, snapshot, unit
from fakes import cc as command_center
from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.lease.models import Command, LeaseRequest
from copilot.macro import abandoned
from copilot.macro.abandoned import RESUME_RETRY_S, SMART, TERRAN_WORKER
from copilot.macro.auto_step import PLACED_WAIT_S, AutoStep
from copilot.macro.base import NextStep
from copilot.macro.danger import Danger, Lost
from copilot.races import get_race
from copilot.snapshot import OrderView, Point, Snapshot, UnitView

CFG = config()
BARRACKS = TRAIN_INFO[UnitTypeId.SCV][UnitTypeId.BARRACKS]["ability"].value  # type: ignore[union-attr]
REFINERY = TRAIN_INFO[UnitTypeId.SCV][UnitTypeId.REFINERY]["ability"].value  # type: ignore[union-attr]
SPOT: Point = (40.0, 22.0)  # where the bot told auto_step to put its barracks
HUMAN_SPOT: Point = (40.0, 34.0)  # where the human put another
WAIT = CFG.macro.auto_step.abandoned_after_s
RAX_RADIUS = 1.8125  # a barracks' (the safety check's half)


def helper(race: str = "terran", item: str = "BARRACKS", **changes: Any) -> AutoStep:
    played = config(
        {"game": {"race": race}, "macro": {"auto_step": {"mode": "auto", **changes}}}
    ).for_race()
    behavior = AutoStep(played.macro.auto_step, get_race(race))
    step = NextStep(item, 12, None, 150, 0, 35.0, index=3)
    behavior.build_step = lambda: step
    return behavior


def miner(tag: int, pos: Point, carrying: bool = False) -> UnitView:
    orders = (OrderView(GATHER_SCV, target_tag=900),)
    return unit(tag, "SCV", pos=pos, orders=orders, is_carrying=carrying)


def rax(tag: int = 60, pos: Point = SPOT, progress: float = 0.3, **kw: Any) -> UnitView:
    values: dict[str, Any] = {
        "is_structure": True,
        "build_progress": progress,
        "health_max": 1000.0,
        "health_percentage": progress,
        "radius": RAX_RADIUS,
        **kw,
    }
    return unit(tag, "BARRACKS", pos=pos, **values)


def base(*extra: UnitView) -> list[UnitView]:
    """The command center, a depot (the barracks needs one), a far miner, a near one carrying
    and a near empty one."""
    return [
        command_center(),
        unit(101, "SUPPLYDEPOT", pos=(20.0, 20.0), is_structure=True, radius=1.0),
        miner(1, (28.0, 30.0)),
        miner(2, (38.0, 25.0), carrying=True),
        miner(3, (37.0, 26.0)),
        *extra,
    ]


def at(
    t: float, own: list[UnitView], geysers: dict[int, Point] | None = None, **kw: Any
) -> Snapshot:
    loop = round(t * 22.4)
    snap = snapshot(own, time=t, loop=loop, step=loop, minerals=1000, vespene=1000, **kw)
    return replace(snap, geysers=geysers) if geysers is not None else snap


def placed(behavior: AutoStep, t: float = 10.0) -> None:
    """auto_step sends SCV 3 to build its barracks at SPOT (the bot's answer), as in a game."""
    behavior.find_triggers(at(t, base()))  # asks the bot for a spot
    behavior.spot = SPOT
    snap = at(t + 0.5, base())
    (request,) = behavior.find_triggers(snap)
    command = behavior.step(snap.own[request.tag], lease("auto_step", request.tag), snap)
    assert command == Command(BARRACKS, target_point=SPOT)
    behavior._end(request.tag)  # its lease ended (the SCV builds)


def over_time(
    behavior: AutoStep, own: list[UnitView], start: float, until: float, **kw: Any
) -> list[LeaseRequest]:
    """Steps from `start` to `until` with the same units; the last step's requests."""
    found: list[LeaseRequest] = []
    t = start
    while t <= until + 1e-9:
        found = behavior.find_triggers(at(t, own, **kw))
        t += 0.5
    return found


def resumes(found: list[LeaseRequest]) -> list[LeaseRequest]:
    return [r for r in found if r.reason.startswith("finish")]


def own_rax_abandoned(behavior: AutoStep, *extra: UnitView, **kw: Any) -> list[LeaseRequest]:
    """auto_step places its barracks; it stands at SPOT from 12 s; its SCV is gone; the last
    requests WAIT after."""
    placed(behavior)
    return over_time(behavior, base(rax(), *extra), 12.0, 12.0 + WAIT, **kw)


# ------------------------------------------------------------------ rule 3 and the config


def test_the_orders_and_the_config_are_real() -> None:
    assert AbilityId.SMART.value == SMART == 1
    assert AbilityId.TERRANBUILD_BARRACKS.value == BARRACKS
    assert BARRACKS in abandoned.TERRAN_BUILDS and REFINERY in abandoned.TERRAN_BUILDS
    assert get_race("terran").worker == TERRAN_WORKER
    cfg = CFG.macro.auto_step
    assert cfg.finish_abandoned is True
    assert cfg.abandoned_after_s == 3.0


# ------------------------------------------------------------------ which buildings are its own


def test_its_own_building_is_known_by_the_spot_then_by_its_tag() -> None:
    behavior = helper()
    placed(behavior)
    behavior.find_triggers(at(11.0, base()))  # not there yet: still waited for
    assert behavior.placed == set()
    human = rax(61, HUMAN_SPOT)
    behavior.find_triggers(at(12.0, base(rax(), human)))
    assert behavior.placed == {60}  # the human's is not its own
    behavior.find_triggers(at(13.0, base(rax(progress=1.0), human)))
    assert behavior.placed == set()  # finished: no longer looked after


def test_a_refinery_is_known_by_its_geyser_and_an_order_that_placed_nothing_is_forgotten() -> None:
    behavior = helper(item="REFINERY")
    geysers = {500: (34.0, 26.0)}
    snap = at(10.0, base(), geysers=geysers)
    (request,) = behavior.find_triggers(snap)
    command = behavior.step(snap.own[request.tag], lease("auto_step", request.tag), snap)
    assert command == Command(REFINERY, target_tag=500)
    shell = unit(70, "REFINERY", pos=(34.0, 26.0), is_structure=True, build_progress=0.1)
    behavior.find_triggers(at(12.0, base(shell), geysers=geysers))
    assert behavior.placed == {70}
    # an order that placed nothing within PLACED_WAIT_S: forgotten; a barracks there later is not
    behavior = helper()
    placed(behavior)
    late = 10.5 + PLACED_WAIT_S + 1.0
    behavior.find_triggers(at(late, base()))
    behavior.find_triggers(at(late + 0.5, base(rax())))
    assert behavior.placed == set()


# ------------------------------------------------------------------ abandoned and safe: finished


def test_its_own_abandoned_building_is_finished_by_the_nearest_empty_miner() -> None:
    behavior = helper()
    placed(behavior)
    assert not resumes(over_time(behavior, base(rax()), 12.0, 12.0 + WAIT - 0.5))
    behavior = helper()
    found = resumes(own_rax_abandoned(behavior))
    assert [r.tag for r in found] == [3]  # 2 is nearer but carrying
    assert "BARRACKS 60" in found[0].reason and found[0].restore == "keep"


def test_the_resume_is_one_right_click_no_new_try_and_no_new_line() -> None:
    behavior = helper()
    found = resumes(own_rax_abandoned(behavior))
    tag = found[0].tag
    tries, helped, made = dict(behavior.tries), list(behavior.helped), behavior.made
    held = lease("auto_step", tag, restore="keep")
    snap = at(15.5, base(rax()))
    command = behavior.step(snap.own[tag], held, snap)
    assert command == Command(SMART, target_tag=60)
    assert behavior.finisher.resumes == 1
    assert (behavior.tries, behavior.helped, behavior.made) == (tries, helped, made)
    assert "1 SCVs sent to finish" in behavior.report()["line"]
    held = lease("auto_step", tag, restore="keep", issued=command, step=snap.step)
    walking = unit(tag, "SCV", pos=(38.0, 24.0), orders=(OrderView(SMART, target_tag=60),))
    later = at(16.0, base(rax(), walking))
    assert behavior.step(walking, held, later) is None  # once
    assert not behavior.done(walking, held, later)  # on its way
    building = unit(
        tag,
        "SCV",
        pos=(39.0, 22.0),
        orders=(OrderView(BARRACKS, target_tag=60),),
        is_constructing=True,
    )
    assert behavior.done(building, held, at(17.0, base(rax(), building)))
    assert tag not in behavior.finisher.resume_for


def test_a_building_its_scv_builds_or_that_rises_is_not_abandoned() -> None:
    new = unit(9, "SCV", pos=(39.0, 22.0), orders=(OrderView(BARRACKS, target_point=SPOT),))
    resumed = unit(9, "SCV", pos=(39.0, 22.0), orders=(OrderView(BARRACKS, target_tag=60),))
    for scv in (new, resumed):
        assert not resumes(own_rax_abandoned(helper(), scv))
    behavior = helper()
    placed(behavior)
    for i in range(20):
        assert not resumes(
            behavior.find_triggers(at(12.0 + 0.5 * i, base(rax(progress=0.3 + 0.01 * i))))
        )


def test_a_refused_scv_is_skipped_and_another_one_asked_next_step() -> None:
    behavior = helper()
    found = resumes(own_rax_abandoned(behavior))
    behavior.note_rejected(found[0], 4, round(15.0 * 22.4))
    again = resumes(behavior.find_triggers(at(15.5, base(rax()))))
    assert [r.tag for r in again] == [1]  # the far empty one, now that 3 is the human's


def test_a_resume_that_never_shows_is_asked_again_later() -> None:
    behavior = helper()
    found = resumes(own_rax_abandoned(behavior))
    tag = found[0].tag
    first = at(15.5, base(rax()))
    command = behavior.step(first.own[tag], lease("auto_step", tag, restore="keep"), first)
    assert command is not None
    held = lease(
        "auto_step", tag, restore="keep", issued=command, step=first.step, start_loop=first.loop
    )
    idle = unit(tag, "SCV", pos=(37.0, 26.0))
    assert behavior.done(idle, held, at(18.0, base(rax(), idle)))  # ORDER_SETTLE_S, nothing
    asked = 12.0 + WAIT
    assert not resumes(behavior.find_triggers(at(asked + RESUME_RETRY_S - 0.5, base(rax()))))
    assert resumes(behavior.find_triggers(at(asked + RESUME_RETRY_S + 0.5, base(rax()))))


def test_a_resume_and_a_new_step_never_take_the_same_scv() -> None:
    """Its barracks is abandoned as the next step (an engineering bay) wants a builder: the
    resume takes the nearest empty miner, the engineering bay another one."""
    behavior = helper()
    placed(behavior)
    over_time(behavior, base(rax()), 12.0, 12.0 + WAIT - 0.5)
    bay = NextStep("ENGINEERINGBAY", 12, None, 125, 0, 35.0, index=4)
    behavior.build_step = lambda: bay
    behavior.wanted = None
    behavior.find_triggers(at(12.0 + WAIT - 0.2, base(rax())))  # asks for a spot (no resume yet)
    behavior.spot = (37.5, 27.0)
    found = behavior.find_triggers(at(12.0 + WAIT, base(rax())))
    assert [r.reason.split()[0] for r in found] == ["finish", "the"]
    assert [r.tag for r in found] == [3, 1]  # 3 finishes the barracks, 1 builds the bay


# ------------------------------------------------------------------ not the human's, not unsafe


def test_a_building_the_human_placed_is_never_finished() -> None:
    behavior = helper()
    placed(behavior)
    human = rax(61, HUMAN_SPOT)
    found = over_time(behavior, base(rax(progress=1.0), human), 12.0, 40.0)
    assert not resumes(found) and behavior.finisher.resumes == 0
    # nor with no order of auto_step's at all
    behavior = helper()
    assert not resumes(over_time(behavior, base(rax(61, SPOT)), 10.0, 40.0))


def roach(pos: Point) -> UnitView:
    return unit(700, "ROACH", pos=pos, ground_range=4.0, radius=0.625)


def test_an_enemy_in_reach_leaves_it_until_it_goes() -> None:
    danger = Danger(CFG.macro.placement)
    behavior = helper()
    behavior.danger = lambda: danger
    near = roach((SPOT[0] + 7.0, SPOT[1]))  # reach 4 + 0.625 + 2, + the barracks' 1.81: 8.44
    assert not resumes(own_rax_abandoned(behavior, enemies=[near]))
    assert behavior.finisher.unsafe == {60}
    assert not resumes(over_time(behavior, base(rax()), 15.5, 25.0, enemies=[near]))  # it waits
    gone = resumes(behavior.find_triggers(at(25.5, base(rax()))))
    assert [r.tag for r in gone] == [3]  # resumed once it is safe


def test_a_building_lost_near_it_or_a_hit_on_it_leaves_it() -> None:
    danger = Danger(CFG.macro.placement)
    danger.lost = [Lost(11.0, (SPOT[0] + 3.0, SPOT[1]), "SUPPLYDEPOT")]
    behavior = helper()
    behavior.danger = lambda: danger
    assert not resumes(own_rax_abandoned(behavior))
    # hit at 14.5 (Danger.watch saw its life drop): not before 19.5
    danger = Danger(CFG.macro.placement)
    danger.watch(at(11.0, base(rax(health_percentage=0.3))))
    danger.watch(at(14.5, base(rax(health_percentage=0.25))))
    behavior = helper()
    behavior.danger = lambda: danger
    hit = rax(health_percentage=0.25)
    placed(behavior)
    assert not resumes(over_time(behavior, base(hit), 12.0, 19.0))
    assert resumes(behavior.find_triggers(at(20.0, base(hit))))


def test_safe_placement_off_still_checks() -> None:
    danger = Danger(CFG.macro.placement.model_copy(update={"safe": False}))
    behavior = helper()
    behavior.danger = lambda: danger
    near = roach((SPOT[0] + 7.0, SPOT[1]))
    assert not resumes(own_rax_abandoned(behavior, enemies=[near]))


# ------------------------------------------------------------------ off, and the other races


def test_off_it_sits() -> None:
    behavior = helper(finish_abandoned=False)
    placed(behavior)
    assert not resumes(over_time(behavior, base(rax()), 12.0, 40.0))
    assert behavior.placed == {60}  # still known, in case it is switched on


def test_protoss_and_zerg_never_resume() -> None:
    for race, building, worker in (
        ("protoss", "GATEWAY", "PROBE"),
        ("zerg", "SPAWNINGPOOL", "DRONE"),
    ):
        behavior = helper(race, building)
        assert not behavior.finishes()
        shell = unit(60, building, pos=SPOT, is_structure=True, build_progress=0.4)
        behavior.placed = {60}
        drone = unit(3, worker, pos=(37.0, 26.0), orders=(OrderView(GATHER_SCV, target_tag=900),))
        snap = at(30.0, [command_center(), drone, shell])
        assert behavior.abandoned(snap) == []
        assert not resumes(behavior.find_triggers(replace(snap, loop=snap.loop + 1)))
