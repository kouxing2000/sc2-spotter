"""march and support_safety (Steven, 2026-11-26), without SC2: copilot/micro/behaviors/march.py
and support_safety.py."""

from __future__ import annotations

from typing import Any

from fakes import config, snapshot, unit

from copilot.coach.messages import load_messages
from copilot.control.chat import BEHAVIOR_WORDS, parse_chat
from copilot.lease.models import Command, IssuedCommand, Lease, OrderSnapshot
from copilot.micro.behaviors.march import ATTACKS, Marcher
from copilot.micro.behaviors.support_safety import HEAL, SupportSafety
from copilot.overlay.draw import SHORT_NAMES
from copilot.snapshot import ObservedCommand, OrderView, Point, UnitView

CFG = config()
ATTACK = min(ATTACKS)
TARGET = (80.0, 30.0)


def fighter(tag: int, name: str, pos: Point, speed: float, **kw: Any) -> UnitView:
    values: dict[str, Any] = {"ground_range": 5.0, "speed": speed, "health_max": 45.0, **kw}
    return unit(tag, name, pos=pos, **values)


def medivac(tag: int, pos: Point, hp: float = 1.0, **kw: Any) -> UnitView:
    values: dict[str, Any] = {"is_flying": True, "speed": 4.9, "health_max": 150.0, **kw}
    return unit(tag, "MEDIVAC", pos=pos, health_percentage=hp, radius=0.75, **values)


def army(hellion_x: float = 36.0, medivac_x: float = 33.0) -> list[UnitView]:
    marines = [fighter(i, "MARINE", (30.0 + i * 0.3, 30.0 + i), 3.15) for i in range(1, 5)]
    hellions = [fighter(10 + i, "HELLION", (hellion_x, 29.0 + i), 5.95) for i in range(2)]
    return [*marines, *hellions, medivac(20, (medivac_x, 30.0))]


def lease(tag: int, behavior: str) -> Lease:
    return Lease(tag, behavior, 20, 100, 1344, OrderSnapshot(None), "prior")


def ordered(m: Marcher, units: list[UnitView], ability: int = ATTACK, at: Point = TARGET) -> None:
    order = ObservedCommand(98, ability, tuple(u.tag for u in units), target_point=at)
    for u in units:
        m.note_human_command(u.tag, order, 100)


def test_the_defaults_words_and_names() -> None:
    m, s = CFG.behaviors.march, CFG.behaviors.support_safety
    assert m.enabled and m.restore == "prior" and m.min_human_quiet_ms == 0
    assert m.label == "AI-march" and s.label == "AI-safe"
    by = CFG.behaviors.by_id()
    assert m.priority < by["kite"].priority  # the lowest: anything else takes the unit first
    assert by["low_hp_retreat"].priority < s.priority < by["blink_back"].priority
    assert BEHAVIOR_WORDS["march"] == "march" and BEHAVIOR_WORDS["safety"] == "support_safety"
    assert SHORT_NAMES["march"] == "march" and SHORT_NAMES["support_safety"] == "safety"
    action = parse_chat("!march off")
    assert action is not None and action.target == "march" and action.on is False
    msg = load_messages()
    assert msg.name("march") == "保持阵型" and msg.name("support_safety") == "辅助单位躲火力"


def test_a_far_attack_move_holds_the_fast_and_the_support_to_the_core() -> None:
    m = Marcher(CFG.behaviors.march)
    units = army()
    ordered(m, units)
    snap = snapshot(units)
    held = sorted(r.tag for r in m.find_triggers(snap))
    # the core: the marines, front at 30.9; hellions may lead to 33.9 (+1 slack), the
    # medivac keeps behind at 28.9
    assert held == [10, 11, 20]
    hellion = snap.own[10]
    command = m.step(hellion, lease(10, m.id), snap)
    assert command is not None and command.target_point is not None
    assert abs(command.target_point[0] - (30.9 + 3.0)) < 0.3  # its place on the line
    back = m.step(snap.own[20], lease(20, m.id), snap)
    assert back is not None and back.target_point is not None
    assert abs(back.target_point[0] - (30.9 - 2.0)) < 0.3
    assert m.step(hellion, lease(10, m.id), snap) is None  # the same place: no new move
    assert not m.done(hellion, lease(10, m.id), snap)
    # an enemy in reach: the march ends, everyone free (the micro takes over)
    roach = unit(900, "ROACH", pos=(40.0, 30.0), ground_range=4.0)
    fight = snapshot(units, [roach], loop=104)
    assert m.done(hellion, lease(10, m.id), fight)
    assert m.find_triggers(fight) == []
    assert m.report()["marches"] == 1


def test_no_march_for_few_near_uniform_or_a_right_click() -> None:
    cases = []
    few = army()[:5]  # 4 marines, a hellion
    cases.append((few, ATTACK, TARGET))
    cases.append((army(), ATTACK, (45.0, 30.0)))  # 15 away
    cases.append((army(), 16, TARGET))  # MOVE_MOVE: you may be running
    marines = [fighter(i, "MARINE", (30.0 + i * 0.3, 30.0 + i % 4), 3.15) for i in range(1, 9)]
    cases.append((marines, ATTACK, TARGET))  # all one kind: nothing to hold
    for units, ability, at in cases:
        m = Marcher(CFG.behaviors.march)
        ordered(m, units, ability, at)
        assert m.find_triggers(snapshot(units)) == [], (len(units), ability, at)
        assert m.marches == []


def test_sieged_and_burrowed_units_are_not_of_the_march_until_they_move_again() -> None:
    """Deploy beats march (2026-11-26): a sieged tank or a burrowed roach far ahead is neither
    the front nor paced; unsieged, the tank is of the march again, of its core."""
    m = Marcher(CFG.behaviors.march)
    sieged = fighter(30, "SIEGETANKSIEGED", (45.0, 31.0), 0.0, ground_range=13.0)
    burrowed = fighter(31, "ROACH", (44.0, 32.0), 3.15, is_burrowed=True)
    units = [*army(), sieged, burrowed]
    ordered(m, units)
    snap = snapshot(units)
    assert sorted(r.tag for r in m.find_triggers(snap)) == [10, 11, 20]  # front 30.9, as alone
    assert m.marches[0].tags >= {30, 31}  # it follows your attack-move once undeployed
    tank = fighter(30, "SIEGETANK", (45.0, 31.0), 3.15, ground_range=7.0)
    moving = snapshot([*army(), tank, burrowed], loop=104)
    assert m.find_triggers(moving) == []  # the tank is the front now: the hellions within
    few = [*army()[:5], sieged, burrowed]  # 5 that move: fewer than min_units
    m2 = Marcher(CFG.behaviors.march)
    ordered(m2, few)
    assert m2.find_triggers(snapshot(few)) == [] and m2.marches == []
    assert "SIEGETANKSIEGED" in CFG.behaviors.march.deployed_types


def test_a_unit_auto_deploy_has_is_left_to_it() -> None:
    """AutoDeploy.holding (the Terran session's): a hellion it has is neither paced nor, once
    paced, given your attack-move back when it ends (restore keep: deploy's cast rode on it)."""
    m = Marcher(CFG.behaviors.march)
    held: set[int] = {11}
    m.deploy_holds = lambda tag, loop: tag in held
    units = army()
    ordered(m, units)
    snap = snapshot(units)
    assert sorted(r.tag for r in m.find_triggers(snap)) == [10, 20]  # 11 is deploy's
    paced = lease(10, m.id)
    m.step(snap.own[10], paced, snap)
    assert not m.done(snap.own[10], paced, snap) and paced.restore == "prior"
    held.add(10)  # deploy takes it (its cast rode on march's lease)
    assert m.done(snap.own[10], paced, snap) and paced.restore == "keep"


def test_the_pipeline_wires_march_to_auto_deploy_when_it_is_there() -> None:
    from fakes import FakeSink

    from copilot.micro.behaviors.auto_deploy import AutoDeploy
    from copilot.pipeline import Copilot
    from copilot.races import get_race

    class Holds(AutoDeploy):
        def holding(self, tag: int, loop: int) -> bool:
            return tag == 7

    # auto_deploy is shared now (the Terran session, 2026-11-26)
    shipped = Copilot(CFG, FakeSink())
    march, real = shipped.behaviors["march"], shipped.behaviors["auto_deploy"]
    assert isinstance(march, Marcher) and march.deploy_holds == real.holding  # type: ignore[attr-defined]
    alone = Marcher(CFG.behaviors.march)
    Copilot(CFG, FakeSink(), behaviors={"march": alone})
    assert alone.deploy_holds is None  # without auto_deploy: nothing to leave to it
    deploy = Holds(CFG.macro.auto_deploy, get_race("terran"))  # Marcher.wire takes its holding
    m = Marcher(CFG.behaviors.march)
    Copilot(CFG, FakeSink(), behaviors={"march": m, "auto_deploy": deploy})
    assert m.deploy_holds is not None and m.deploy_holds(7, 100)


def test_your_next_order_frees_the_unit() -> None:
    m = Marcher(CFG.behaviors.march)
    units = army()
    ordered(m, units)
    snap = snapshot(units)
    m.find_triggers(snap)
    m.step(snap.own[10], lease(10, m.id), snap)
    again = ObservedCommand(140, 16, (10,), target_point=(20.0, 20.0))
    m.note_human_command(10, again, 142)
    assert m.done(snap.own[10], lease(10, m.id), snapshot(units, loop=142))


def safety() -> SupportSafety:
    return SupportSafety(CFG.behaviors.support_safety)


def marine_enemy(tag: int, pos: Point) -> UnitView:
    return unit(tag, "MARINE", pos=pos, ground_range=5.0, air_range=5.0, radius=0.375)


GROUND = [fighter(i, "MARINE", (44.0, 50.0 + i), 3.15) for i in range(3)]


def test_a_medivac_in_reach_with_nothing_to_do_goes_behind_the_army() -> None:
    s = safety()
    med = medivac(20, (50.0, 50.0))
    snap = snapshot([*GROUND, med], [marine_enemy(900, (55.0, 50.0))])
    (request,) = s.find_triggers(snap)
    assert request.tag == 20
    command = s.step(med, lease(20, s.id), snap)
    assert command is not None and command.target_point is not None
    assert command.target_point[0] < 44.0  # behind the marines, away from the enemy
    # a zergling cannot shoot it: no threat; one far away: none
    for enemies in (
        [unit(901, "ZERGLING", pos=(51.0, 50.0), ground_range=0.1)],
        [marine_enemy(900, (70.0, 50.0))],
    ):
        assert safety().find_triggers(snapshot([*GROUND, med], enemies)) == []


def test_a_healing_medivac_stays_unless_it_is_low_or_many_shoot_it() -> None:
    heal = (OrderView(HEAL, 1),)
    one = [marine_enemy(900, (55.0, 50.0))]
    many = [marine_enemy(900 + i, (55.0, 49.0 + i * 0.5)) for i in range(4)]
    healthy = medivac(20, (50.0, 50.0), orders=heal)
    assert safety().find_triggers(snapshot([*GROUND, healthy], one)) == []  # its job
    low = medivac(20, (50.0, 50.0), hp=0.3, orders=heal)
    assert [r.tag for r in safety().find_triggers(snapshot([*GROUND, low], one))] == [20]
    assert [r.tag for r in safety().find_triggers(snapshot([*GROUND, healthy], many))] == [20]


def test_once_safe_it_follows_the_army_then_lets_go() -> None:
    s = safety()
    med = medivac(20, (30.0, 50.0))
    far = [marine_enemy(900, (70.0, 50.0))]
    held = lease(20, s.id)
    snap = snapshot([*GROUND, med], far, step=11)
    command = s.step(med, held, snap)
    assert command is not None and command.target_point in {g.position for g in GROUND}
    held.last_issued = IssuedCommand(20, command, 100, 11)  # as the lease manager records it
    assert not s.done(med, held, snap)  # issued this step
    assert s.done(med, held, snapshot([*GROUND, med], far, step=12))
    assert s.report()["moved"] == 0  # it never had to run
    assert isinstance(command, Command)
