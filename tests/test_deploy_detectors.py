"""auto_deploy's detector rows: the observer's surveillance and the overseer's oversight on once
stopped, off for your order, on again where it gets to; never on the way; not while in danger,
where support_safety takes it away first and turns it mobile again (2026-11-26, the coordinator:
"停下来就开，你移动它就关，到了再开", "挨打时先躲，部署等它安全"). No SC2."""  # noqa: RUF002

from __future__ import annotations

from typing import Any

from fakes import Game, config, observed, order, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.config import seconds_to_loops
from copilot.lease.models import Command, IssuedCommand, Lease, OrderSnapshot
from copilot.micro.behaviors.auto_deploy import STOPPED_DEPLOY, YOUR_ORDER, AutoDeploy
from copilot.micro.behaviors.support_safety import SupportSafety
from copilot.races import get_race
from copilot.snapshot import Point, Snapshot, UnitView

CFG = config()
DEPLOY = CFG.macro.auto_deploy
SURVEIL = AbilityId.MORPH_SURVEILLANCEMODE.value
OBSERVE = AbilityId.MORPH_OBSERVERMODE.value
SETTLE = seconds_to_loops(DEPLOY.settle_s)
MOVE = AbilityId.MOVE_MOVE.value


def observer(tag: int = 5, pos: Point = (50.0, 50.0), fixed: bool = False, **kw: Any) -> UnitView:
    values: dict[str, Any] = {"radius": 0.5, "is_flying": True, "health_max": 40.0, **kw}
    return unit(tag, "OBSERVERSIEGEMODE" if fixed else "OBSERVER", pos=pos, **values)


def marine(tag: int, pos: Point) -> UnitView:
    return unit(tag, "MARINE", pos=pos, ground_range=5.0, air_range=5.0, radius=0.375)


def deployer(race: str = "protoss") -> AutoDeploy:
    return AutoDeploy(DEPLOY, get_race(race))


def run(d: AutoDeploy, s: Snapshot) -> dict[int, Command]:
    out = {}
    for ask in d.find_triggers(s):
        lease = Lease(ask.tag, "auto_deploy", 38, s.loop, 11, OrderSnapshot(None), "keep")
        command = d.step(s.own[ask.tag], lease, s)
        if command is not None:
            out[ask.tag] = command
    return out


def test_the_rows_are_in_the_table_with_the_game_s_ids() -> None:
    obs, ovs = DEPLOY.units["OBSERVER"], DEPLOY.units["OVERSEER"]
    assert (obs.deployed, ovs.deployed) == ("OBSERVERSIEGEMODE", "OVERSEERSIEGEMODE")
    assert obs.wait_safe and ovs.wait_safe and obs.reach == ovs.reach == 0.0
    assert obs.place == ovs.place == "here"
    kinds = deployer().kinds
    assert (kinds["OBSERVER"].deploy, kinds["OBSERVER"].undeploy) == (3741, 3739)
    assert (kinds["OVERSEER"].deploy, kinds["OVERSEER"].undeploy) == (3743, 3745)
    assert {"OBSERVERSIEGEMODE", "OVERSEERSIEGEMODE"} <= deployer().deployed_types


def test_stopped_it_turns_on_surveillance_where_it_is_never_on_the_way() -> None:
    d = deployer()
    assert run(d, snapshot([observer()], loop=100)) == {}
    assert run(d, snapshot([observer()], loop=100 + SETTLE)) == {5: Command(SURVEIL)}
    # flying your order, an enemy just below: no weapon, so nothing on the way
    moving = observer(orders=(order(MOVE, (80.0, 50.0)),))
    d = deployer()
    for loop in (100, 100 + SETTLE, 100 + 3 * SETTLE):
        assert run(d, snapshot([moving], [marine(900, (50.5, 50.0))], loop=loop)) == {}


def test_your_order_turns_it_off_it_goes_and_turns_it_on_where_it_got_to() -> None:
    d = deployer()
    target = (70.0, 50.0)
    hear = observed(99, MOVE, [5], point=target)
    d.note_human_command(5, hear, 100)
    assert run(d, snapshot([observer(fixed=True)], loop=100)) == {5: Command(OBSERVE)}
    mobile = snapshot([observer()], loop=130)
    assert {a.tag: a.reason for a in d.find_triggers(mobile)} == {5: YOUR_ORDER}
    assert run(d, snapshot([observer()], loop=131)) == {5: Command(MOVE, target_point=target)}
    there = observer(pos=target)
    assert run(d, snapshot([there], loop=200)) == {}
    asks = d.find_triggers(snapshot([there], loop=200 + SETTLE))
    assert [(a.tag, a.reason) for a in asks] == [(5, STOPPED_DEPLOY)]


def test_in_danger_it_waits_and_its_settle_starts_once_safe() -> None:
    d = deployer()
    danger = {"on": True}
    d.unsafe = lambda u, s: danger["on"]
    for loop in (100, 100 + SETTLE, 100 + 2 * SETTLE):
        assert run(d, snapshot([observer()], loop=loop)) == {}
    danger["on"] = False
    safe_at = 100 + 3 * SETTLE
    assert run(d, snapshot([observer()], loop=safe_at)) == {}  # the wait starts now
    assert run(d, snapshot([observer()], loop=safe_at + SETTLE)) == {5: Command(SURVEIL)}
    # a tank (no wait_safe) is not held back by it
    tank = unit(1, "SIEGETANK", pos=(40.0, 50.0), ground_range=7.0, radius=0.875)
    t = AutoDeploy(DEPLOY, get_race("terran"))
    t.unsafe = lambda u, s: True
    run(t, snapshot([tank], loop=100))
    assert run(t, snapshot([tank], loop=100 + SETTLE)) == {
        1: Command(AbilityId.SIEGEMODE_SIEGEMODE.value)
    }


def lease(tag: int, issued: Command | None = None, step: int = 10) -> Lease:
    got = Lease(tag, "support_safety", 55, 100, 200, OrderSnapshot(None), "keep")
    if issued is not None:
        got.last_issued = IssuedCommand(tag, issued, 100, step)
    return got


def test_support_safety_turns_a_fixed_one_mobile_first_then_moves_it() -> None:
    safety = SupportSafety(CFG.behaviors.support_safety)
    shooter = marine(900, (53.0, 50.0))  # 2 edge to edge: within its 5
    fixed = observer(fixed=True)
    s = snapshot([fixed], [shooter], loop=100, step=10)
    assert [a.tag for a in safety.find_triggers(s)] == [5]
    assert safety.exposed(fixed, s)
    first = safety.step(fixed, lease(5), s)
    assert first == Command(OBSERVE)
    morphing = observer(fixed=True, orders=(order(OBSERVE),))
    assert safety.step(morphing, lease(5, first), snapshot([morphing], [shooter], step=11)) is None
    moving = observer()
    later = snapshot([moving], [shooter], loop=110, step=12)
    command = safety.step(moving, lease(5, first, step=10), later)
    assert command is not None and command.ability_id == MOVE  # out of fire now
    assert safety.moved == 1
    # safe where it stands, still fixed: done (nothing to follow)
    alone = snapshot([fixed], loop=300, step=40)
    assert not safety.exposed(fixed, alone) and safety.done(fixed, lease(5, first), alone)


def test_a_lone_observer_is_outside_the_army_share() -> None:
    """Observers are not army (Protoss's non_army): alone, the army count is 0, and rule 5
    refused support_safety's lease every time (deploy_observer, 2026-11-26)."""
    from fakes import FakeSwitches

    from copilot.lease.manager import LeaseManager

    safety = SupportSafety(CFG.behaviors.support_safety)
    non_army = frozenset({"OBSERVER", "OBSERVERSIEGEMODE"})
    s = snapshot([observer(fixed=True)], [marine(900, (53.0, 50.0))], non_army=non_army)
    assert s.army_count == 0
    (ask,) = safety.find_triggers(s)
    assert not ask.share and LeaseManager(CFG.lease).try_acquire(ask, s, FakeSwitches()).accepted
    medivac = unit(6, "MEDIVAC", pos=(50.0, 50.0), is_flying=True, radius=0.75)
    s2 = snapshot([medivac], [marine(900, (53.0, 50.0))], non_army=non_army)
    (ask2,) = safety.find_triggers(s2)
    assert ask2.share  # a medivac is army: in the share as before


def test_exposed_is_danger_whatever_its_job() -> None:
    """A detector with a job (a fight, a hidden enemy) is left by support_safety; auto_deploy
    still does not turn on its surveillance there."""
    safety = SupportSafety(CFG.behaviors.support_safety)
    zealot = unit(10, "ZEALOT", pos=(48.0, 50.0), ground_range=0.1, radius=0.5)
    near = [marine(900, (53.0, 50.0)), unit(901, "BANSHEE", pos=(55.0, 50.0))]
    s = snapshot([observer(), zealot], near)
    assert safety.has_job(s.own[5], s) and not safety.endangered(s.own[5], s)
    assert safety.exposed(s.own[5], s)


def test_the_pipeline_wires_deploy_to_support_safety() -> None:
    game = Game(config({"game": {"race": "protoss"}}))
    built = game.copilot.behaviors
    deploy, safety = built["auto_deploy"], built["support_safety"]
    assert isinstance(deploy, AutoDeploy) and isinstance(safety, SupportSafety)
    assert deploy.unsafe is not None and deploy.unsafe.__self__ is safety  # type: ignore[attr-defined]
