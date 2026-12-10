"""auto_join (Steven, 2026-11-22; deviation 51): idle army near a fight joins it."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import fakes
import numpy as np
from fakes import SMART, Game, config, ling, marine, observed, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.config import seconds_to_loops
from copilot.lease.models import ATTACK_ATTACK, Command
from copilot.micro.behaviors.auto_join import HOLDPOSITION_HOLD, AutoJoin
from copilot.races import non_army_types
from copilot.snapshot import GridCreep, Point, UnitView

CFG = config()
JOIN = AutoJoin(CFG.behaviors.auto_join, CFG.threats)


def fight(*own: UnitView, enemy_at: tuple[float, float] = (60.0, 50.0)):  # type: ignore[no-untyped-def]
    front = marine(90, (58.0, 50.0), orders=())  # already in the fight
    return snapshot([front, *own], [ling(900, enemy_at)])


def test_idle_units_near_a_fight_join_with_an_attack_move() -> None:
    near = marine(1, (50.0, 50.0))  # 10 from the zergling: within join_radius 12
    far = marine(2, (40.0, 50.0))  # 20 away
    snap = fight(near, far)
    assert [r.tag for r in JOIN.find_triggers(snap)] == [90, 1]
    command = JOIN.step(near, _lease(1), snap)
    assert command == Command(ATTACK_ATTACK, target_point=(60.0, 50.0))


def test_banelings_are_no_reason_to_charge() -> None:
    bane = UnitView(tag=901, type_name="BANELING", position=(60.0, 50.0), ground_range=0.25)
    snap = snapshot([marine(90, (58.0, 50.0)), marine(1, (50.0, 50.0))], [bane])
    assert JOIN.find_triggers(snap) == []


def test_an_enemy_out_of_our_vision_is_no_fight_to_join() -> None:
    """kite_amove cliff 2026-11-25 (deviation 106): a roach shooting down from high ground we
    cannot see is in the observation; attack-moving at it walked the marines unseen_fire had
    just pulled back straight into its fire. Not a fight to join."""
    roach = UnitView(tag=903, type_name="ROACH", position=(54.0, 50.0), ground_range=4.0)
    own = [marine(1, (50.0, 50.0))]
    assert len(JOIN.find_triggers(snapshot(own, [roach]))) == 1  # one we can see: join
    assert JOIN.find_triggers(snapshot(own, [roach], enemy_unseen=[903])) == []


def test_an_unarmed_scout_is_no_fight() -> None:
    overlord = UnitView(tag=902, type_name="OVERLORD", position=(55.0, 50.0), is_flying=True)
    snap = snapshot([marine(1, (50.0, 50.0))], [overlord])
    assert JOIN.find_triggers(snap) == []


def test_no_fight_no_join() -> None:
    quiet = snapshot([marine(1, (50.0, 50.0))], [ling(900, (90.0, 90.0))])  # far from all of ours
    assert JOIN.find_triggers(quiet) == []


def test_units_that_must_stay_are_left_alone() -> None:
    busy = marine(1, (50.0, 50.0), orders=[])
    busy = replace(busy, orders=(replace_order(),))
    sieged = unit(2, "SIEGETANKSIEGED", pos=(51.0, 50.0), ground_range=13.0)
    hurt = marine(3, (52.0, 50.0), health_percentage=0.2)
    medivac = unit(4, "MEDIVAC", pos=(53.0, 50.0), is_flying=True)
    scv = unit(5, "SCV", pos=(54.0, 50.0), ground_range=0.1)
    snap = fight(busy, sieged, hurt, medivac, scv)
    assert [r.tag for r in JOIN.find_triggers(snap)] == [90]


def replace_order():  # type: ignore[no-untyped-def]
    from copilot.snapshot import OrderView

    return OrderView(ATTACK_ATTACK, None, (70.0, 70.0))


def test_units_you_moved_away_stay_out_for_moved_hold_s() -> None:
    """Protoss 2v2 simtests 2026-11-25 (deviation 109): the player's group retreat sets no
    rule-4 quiet time, so the units idle at home with the enemy following were attack-moved
    straight back in. A move (a group one too) or a right-click on the ground keeps them out
    for moved_hold_s; an attack-move does not."""
    from sc2.ids.ability_id import AbilityId

    hold = seconds_to_loops(CFG.behaviors.auto_join.moved_hold_s)
    move, attack = AbilityId.MOVE_MOVE.value, ATTACK_ATTACK
    join = AutoJoin(CFG.behaviors.auto_join)
    retreat = observed(100, move, [1, 2, 3], (40.0, 50.0))  # a group order
    for tag in (1, 2, 3):
        join.note_human_command(tag, retreat, 100)
    join.note_human_command(4, observed(100, SMART, [4], (40.0, 50.0)), 100)  # right-click
    join.note_human_command(5, observed(100, attack, [5], (60.0, 50.0)), 100)  # attack-move
    join.note_human_command(6, observed(100, SMART, [6], target=900), 100)  # on a unit
    own = [marine(t, (50.0, 48.0 + t)) for t in range(1, 7)]
    soon = fight(*own)  # loop 100
    assert {r.tag for r in join.find_triggers(soon)} == {90, 5, 6}
    later = snapshot([*soon.own.values()], list(soon.enemies), loop=100 + hold + 1)
    assert {1, 2, 3, 4} <= {r.tag for r in join.find_triggers(later)}


VALUES = {"MARINE": 50.0, "ZERGLING": 25.0, "ROACH": 100.0}


def weighing() -> AutoJoin:
    join = AutoJoin(CFG.behaviors.auto_join, CFG.threats)
    join.value_of = VALUES.get
    return join


def roach(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(tag, "ROACH", pos=pos, ground_range=4.0, health_max=145.0)


def test_an_even_fight_is_joined_sooner_and_from_farther() -> None:
    """Steven 2026-11-25: "if this is an even or winning trend then can join battle soon".
    Terran: three marines against two zerglings: even, so a marine 14 away (beyond join_radius 12)
    joins too, and a unit you ordered 3 s ago is held only even_quiet_ms."""
    c = CFG.behaviors.auto_join
    join = weighing()
    lings = [ling(900, (60.0, 50.0)), ling(901, (60.0, 51.0))]
    own = [marine(90, (58.0, 50.0), orders=()), marine(1, (50.0, 50.0)), marine(2, (46.0, 50.0))]
    requests = {r.tag: r for r in join.find_triggers(snapshot(own, lings))}
    assert set(requests) == {90, 1, 2}  # 2 is 14 from the zerglings
    assert requests[1].min_human_quiet_loops == seconds_to_loops(c.even_quiet_ms / 1000)
    assert requests[1].min_human_quiet_loops < c.min_human_quiet_loops
    assert "even" in requests[1].reason
    assert join.odds[0].state == "even" and join.stats["far"] == 1


def test_a_losing_fight_is_not_joined_and_the_coach_says_so_once() -> None:
    """Steven 2026-11-25: "if there are too many enemies, then avoid battle". Two marines
    (one in it, one idle nearby) against six roaches: nobody joins, one coach line."""
    join = weighing()
    roaches = [roach(900 + i, (60.0, 48.0 + i)) for i in range(6)]
    own = [marine(90, (57.0, 50.0), orders=()), marine(1, (50.0, 50.0))]
    snap = snapshot(own, roaches)
    assert join.find_triggers(snap) == []
    assert join.odds[0].state == "losing" and join.odds[0].ratio < 0.7
    assert join.notice(snap) == "join_outnumbered" and join.screen is not None
    assert join.screen.isascii()
    later = snapshot(own, roaches, loop=200)
    assert join.find_triggers(later) == []
    assert join.notice(later) is None  # notice_cooldown_s
    assert join.report()["held"] == 2


def test_in_between_it_joins_as_before() -> None:
    """Ours 0.8 of theirs: join_radius and min_human_quiet_ms, as before the weighing."""
    join = weighing()
    lings = [ling(900 + i, (60.0, 46.0 + i)) for i in range(10)]  # 250
    own = [marine(90, (58.0, 50.0), orders=()), marine(1, (50.0, 50.0)), marine(2, (46.0, 50.0))]
    own += [marine(3, (59.0, 48.0)), marine(4, (57.0, 52.0))]  # 200 with 1 joining; 2 is out
    requests = {r.tag: r for r in join.find_triggers(snapshot(own, lings))}
    assert join.odds[0].state == "between"
    assert 1 in requests and 2 not in requests
    assert requests[1].min_human_quiet_loops == CFG.behaviors.auto_join.min_human_quiet_loops


def test_the_odds_keep_until_past_the_line() -> None:
    """Hysteresis: even holds to join_at - hysteresis, losing to hold_below + hysteresis."""
    join = weighing()
    assert join._state(0.85, "even") == "even" and join._state(0.85, "between") == "between"
    assert join._state(0.75, "even") == "between"
    assert join._state(0.75, "losing") == "losing" and join._state(0.75, "between") == "between"
    assert join._state(0.85, "losing") == "between"
    assert join._state(float("inf"), "losing") == "even"


def test_health_counts_and_unknown_types_have_a_value() -> None:
    join = weighing()
    assert join.strength(marine(1, hp=0.5)) == 25.0
    assert join.strength(unit(2, "THOR", ground_range=7.0)) == CFG.behaviors.auto_join.unknown_value


def test_a_retreat_is_left_alone_even_when_winning_and_a_move_in_is_not() -> None:
    """Your move away from the fight holds the unit out for moved_hold_s whatever the odds; a
    move toward it is a plain order (rule 4 only)."""
    join = weighing()
    lings = [ling(900, (60.0, 50.0))]
    join.note_human_command(1, observed(100, AbilityId.MOVE_MOVE.value, [1, 2], (40.0, 50.0)), 100)
    join.note_human_command(2, observed(100, AbilityId.MOVE_MOVE.value, [1, 2], (40.0, 50.0)), 100)
    join.note_human_command(3, observed(100, SMART, [3], (58.0, 50.0)), 100)  # toward it
    own = [marine(90, (58.0, 50.0), orders=()), marine(1, (50.0, 50.0)), marine(2, (51.0, 52.0))]
    own += [marine(3, (49.0, 50.0))]
    tags = {r.tag for r in join.find_triggers(snapshot(own, lings, loop=104))}
    assert join.odds[0].state == "even"
    assert tags == {90, 3} and join.stats["retreats"] == 2


def test_a_retreat_counts_when_the_enemy_shows_up_a_step_later() -> None:
    """join scenario 2026-11-25: the step your order was seen had no enemy in it yet; the move
    is judged from where the unit stood, once an enemy is in reach."""
    join = weighing()
    join.note_human_command(1, observed(100, AbilityId.MOVE_MOVE.value, [1], (49.0, 50.0)), 100)
    front = marine(90, (58.0, 50.0), orders=())
    assert join.find_triggers(snapshot([front, marine(1, (50.0, 50.0))], loop=102)) == []
    walked = marine(1, (49.0, 50.0))  # arrived: idle, 11 from the zergling
    later = snapshot([front, walked], [ling(900, (60.0, 50.0))], loop=104)
    tags = {r.tag for r in join.find_triggers(later)}
    assert tags == {90} and join.stats["retreats"] == 1


RACE_VALUES = {
    **VALUES,
    "STALKER": 175.0,
    "SIEGETANKSIEGED": 275.0,
    "ROACHBURROWED": 100.0,
    "MEDIVAC": 200.0,
    "INTERCEPTOR": 15.0,
    "PROBE": 50.0,
    "SCV": 50.0,
    "BROODLING": 0.0,
}


def every_race() -> AutoJoin:
    join = AutoJoin(CFG.behaviors.auto_join, CFG.threats)
    join.value_of = RACE_VALUES.get
    return join


def stalker(tag: int, pos: tuple[float, float], shield: float = 80.0, **kw: Any) -> UnitView:
    """fakes.stalker with the default radius and no speed, as these tests had it."""
    values: dict[str, Any] = {"radius": 0.375, "speed": 0.0, **kw}
    return fakes.stalker(tag, pos, shield=shield, **values)


def test_zerg_a_hopeless_fight_is_not_joined() -> None:
    """Steven 2026-11-25: "this can be a common practice for all races". Zerg: three roaches
    (one burrowed: no weapon, it does not count) against six marines and a sieged tank."""
    join = every_race()
    own = [
        unit(1, "ROACH", pos=(57.0, 50.0), ground_range=4.0),
        unit(2, "ROACH", pos=(50.0, 50.0), ground_range=4.0),
    ]
    own += [unit(3, "ROACHBURROWED", pos=(56.0, 50.0), is_burrowed=True)]
    enemy = [marine(900 + i, (60.0, 47.0 + i)) for i in range(6)]
    enemy += [unit(910, "SIEGETANKSIEGED", pos=(63.0, 50.0), ground_range=13.0)]
    assert join.find_triggers(snapshot(own, enemy)) == []
    odds = join.odds[0]
    assert odds.state == "losing" and odds.ours == 200.0 and odds.theirs == 575.0


def test_protoss_a_retreat_is_respected_and_shields_count() -> None:
    """Protoss: stalkers win against two zerglings, but the two you pulled back stay out; a
    stalker with half its shields counts three quarters (80 health + 40 of 80 shields)."""
    join = every_race()
    assert join.strength(stalker(9, (0.0, 0.0), shield=40.0)) == 175.0 * 0.75
    lings = [ling(900, (60.0, 50.0)), ling(901, (60.0, 51.0))]
    move = AbilityId.MOVE_MOVE.value
    for tag in (1, 2):
        join.note_human_command(tag, observed(100, move, [1, 2], (40.0, 50.0)), 100)
    own = [stalker(90, (57.0, 50.0), orders=()), stalker(1, (50.0, 50.0)), stalker(2, (50.0, 52.0))]
    own += [stalker(3, (51.0, 48.0))]
    tags = {r.tag for r in join.find_triggers(snapshot(own, lings, loop=104))}
    assert join.odds[0].state == "even" and tags == {90, 3}


def test_what_counts_in_a_fight_for_every_race() -> None:
    from copilot.snapshot import NON_ARMY_TYPES, OrderView

    join = every_race()
    counts = join.counts
    assert counts(unit(1, "MEDIVAC", is_flying=True), NON_ARMY_TYPES)  # a healer: support
    assert not counts(unit(2, "INTERCEPTOR", ground_range=8.0), NON_ARMY_TYPES)  # the carrier's
    assert not counts(unit(3, "PROBE", ground_range=0.1), NON_ARMY_TYPES)  # a worker mining
    attacking = unit(4, "SCV", ground_range=0.1, orders=(OrderView(ATTACK_ATTACK),))
    assert counts(attacking, NON_ARMY_TYPES)  # a worker you sent in
    assert not counts(unit(5, "ROACHBURROWED"), NON_ARMY_TYPES)  # no weapon while burrowed
    assert counts(unit(6, "SIEGETANKSIEGED", ground_range=13.0), NON_ARMY_TYPES)
    assert not counts(unit(7, "PHOTONCANNON", is_structure=True, ground_range=7.0), NON_ARMY_TYPES)
    assert join.strength(unit(8, "BROODLING")) == CFG.behaviors.auto_join.free_value


def test_hold_position_stays_until_the_next_order() -> None:
    join = AutoJoin(CFG.behaviors.auto_join)
    join.note_human_command(1, observed(90, HOLDPOSITION_HOLD, [1]), 90)
    snap = fight(marine(1, (50.0, 50.0)))
    assert 1 not in [r.tag for r in join.find_triggers(snap)]
    # the next order ends it (an attack-move: a move would keep it out for moved_hold_s)
    join.note_human_command(1, observed(95, ATTACK_ATTACK, [1], (50.0, 50.0)), 95)
    assert 1 in [r.tag for r in join.find_triggers(snap)]


def test_pipeline_joins_once_and_respects_recent_human_orders() -> None:
    game = Game()
    game.add(marine(90, (58.0, 50.0)), marine(1, (50.0, 50.0)), marine(2, (50.0, 52.0)))
    game.add_enemy(ling(900, (60.0, 50.0)))
    game.human_command(SMART, [2], (50.0, 52.0))  # the human just placed marine 2
    game.own[2] = replace(game.own[2], orders=())
    _, sent = game.tick()
    joined = {t for t, c in sent if c.ability_id == ATTACK_ATTACK}
    assert 1 in joined and 2 not in joined
    game.tick()
    releases = [e for e in game.telemetry.of("lease") if e["event"] == "release"]
    assert releases and all(e["restore"] is None for e in releases)  # keep: nothing sent


def _lease(tag: int):  # type: ignore[no-untyped-def]
    from copilot.lease.models import Lease, OrderSnapshot

    return Lease(tag, "auto_join", 40, 100, 11, OrderSnapshot(None), "keep")


# ---------------------------------------------------------------- at home (deviations 220-223)
# Steven 2026-12-08: "我的虫族女王离得很近都不主动参加战斗", "附近兵自动加入附近战斗……女王应该
# 也属于其中一种兵种啊". Zerg: a hatchery at (50, 50); queens are not army (Z5) but join there.

ZERG_NON_ARMY = non_army_types("zerg")
HOME_VALUES = {
    **RACE_VALUES,
    "QUEEN": 150.0,
    "SPINECRAWLER": 100.0,
    "SPORECRAWLER": 75.0,
    "BUNKER": 100.0,
    "MUTALISK": 200.0,
    "HATCHERY": 300.0,
}


def at_home(**changes: Any) -> AutoJoin:
    cfg = CFG.behaviors.auto_join.model_copy(update=changes)
    join = AutoJoin(cfg, CFG.threats)
    join.value_of = HOME_VALUES.get
    return join


def hatch(tag: int = 1, pos: tuple[float, float] = (50.0, 50.0), **kw: Any) -> UnitView:
    return fakes.hatchery(tag, pos, **kw)


def zqueen(tag: int, pos: tuple[float, float], **kw: Any) -> UnitView:
    """A queen as the game data has her: 5 range against ground, 7 against air."""
    values: dict[str, Any] = {"ground_range": 5.0, "air_range": 7.0, "health_max": 175.0, **kw}
    return fakes.queen(tag, pos, **values)


def creep(*discs: tuple[Point, float], size: int = 100) -> GridCreep:
    """The game's creep grid ([y, x], a cell's middle) with creep in these discs (center,
    radius)."""
    grid = np.zeros((size, size), dtype=np.uint8)
    ys, xs = np.mgrid[0:size, 0:size]
    for (cx, cy), r in discs:
        grid[(xs + 0.5 - cx) ** 2 + (ys + 0.5 - cy) ** 2 <= r * r] = 1
    return GridCreep(grid)


HOME_CREEP = creep(((50.0, 50.0), 11.0))  # the hatchery's own
TUMOR_CREEP = creep(((50.0, 50.0), 11.0), ((61.0, 50.0), 10.0))  # and a tumor's, east of it


def zsnap(  # type: ignore[no-untyped-def]
    own: list[UnitView], enemies: list[UnitView], ground: GridCreep = HOME_CREEP, **kw: Any
):
    return replace(snapshot(own, enemies, non_army=ZERG_NON_ARMY, **kw), ground=ground)


def test_a_queen_at_home_joins_a_fight_there_outside_the_army_share() -> None:
    """Her hatchery 3 away, a zergling 5 from her and 8 from the hatchery: one attack-move,
    not counted in rule 5's army share (queens are not in the army count either)."""
    join = at_home()
    snap = zsnap([hatch(), zqueen(30, (53.0, 50.0))], [ling(900, (58.0, 50.0))])
    [request] = join.find_triggers(snap)
    assert request.tag == 30 and not request.share and "at home" in request.reason
    assert join.step(snap.own[30], _lease(30), snap) == Command.attack_move_to((58.0, 50.0))
    assert join.stats["queens"] == 1 and join.posts == {30: (53.0, 50.0)}
    army = zsnap([hatch(), roach(5, (52.0, 50.0))], [ling(900, (58.0, 50.0))])
    assert at_home().find_triggers(army)[0].share  # army: in the share as before


def test_a_queen_stays_away_from_home_and_off_her_base() -> None:
    """No finished hatchery within home_types_radius (20) of her, or burrowed, or home_types
    empty: she does not go (a roach of ours in that fight does)."""
    lings = [ling(900, (58.0, 50.0))]
    no_base = zsnap([zqueen(30, (53.0, 50.0)), roach(5, (57.0, 52.0))], lings)
    assert [r.tag for r in at_home().find_triggers(no_base)] == [5]
    building = zsnap([hatch(build_progress=0.5), zqueen(30, (53.0, 50.0))], lings)
    assert at_home().find_triggers(building) == []
    burrowed = unit(31, "QUEENBURROWED", pos=(53.0, 50.0), is_burrowed=True)
    assert at_home().find_triggers(zsnap([hatch(), burrowed], lings)) == []
    off = at_home(home_types=[])
    assert off.find_triggers(zsnap([hatch(), zqueen(30, (53.0, 50.0))], lings)) == []


def test_a_queen_joins_on_creep_and_never_chases_off_it() -> None:
    """Steven 2026-12-08/09 ("她和敌人都在菌毯上"; deviation 231): the game's creep, not a
    distance. The hatchery's creep reaches 11 here, a tumor's east of it to 21.
      - a zergling 14 from the hatchery, off creep: she (8 from it) does not go; the roach
        of ours in that fight does; counted (off_creep)
      - the same zergling on the tumor's creep: she goes
      - on spread creep 15 from the hatchery (beyond the 12 that was the rule), she joins
        the fight there
      - she stands off creep: she does not go
      - a creep highway: she and the zergling on creep 22 and more from the hatchery
        (beyond home_types_radius 20): not
      - home_types_creep off: the radius alone (the zergling off creep, 14: she goes)"""
    own = [hatch(), zqueen(30, (56.0, 50.0)), roach(5, (61.0, 50.0))]
    edge = [ling(900, (64.0, 50.0))]  # 14 from the hatchery, 8 from her
    join = at_home()
    assert [r.tag for r in join.find_triggers(zsnap(own, edge))] == [5]
    assert join.stats["off_creep"] == 1 and "1 not drawn off creep" in join.report()["line"]
    assert {r.tag for r in at_home().find_triggers(zsnap(own, edge, TUMOR_CREEP))} == {5, 30}
    spread = zsnap([hatch(), zqueen(30, (65.0, 51.0))], [ling(900, (68.0, 50.0))], TUMOR_CREEP)
    sent = at_home()
    [request] = sent.find_triggers(spread)
    assert request.tag == 30
    assert sent.step(spread.own[30], _lease(30), spread) == Command.attack_move_to((68.0, 50.0))
    off = zsnap([hatch(), zqueen(30, (63.0, 50.0))], [ling(900, (58.0, 50.0))])
    assert at_home().find_triggers(off) == []  # 13 from the hatchery, past its creep
    highway = creep(((50.0, 50.0), 11.0), ((75.0, 50.0), 6.0))
    far = zsnap([hatch(), zqueen(30, (73.0, 50.0))], [ling(900, (78.0, 50.0))], highway)
    assert at_home().find_triggers(far) == []
    assert at_home(home_types_radius=30.0).find_triggers(far)  # the cap is the reason
    plain = at_home(home_types_creep=False)
    assert {r.tag for r in plain.find_triggers(zsnap(own, edge, HOME_CREEP))} == {5, 30}


def test_a_losing_fight_at_home_is_defended_and_not_announced() -> None:
    """Six roaches at the hatchery against a roach and a queen: losing, but at home: both
    join (as in between: join_radius, min_human_quiet_ms), no "too many enemies". The same
    fight away from home holds the roach back and the coach says so."""
    roaches = [roach(900 + i, (60.0, 48.0 + i)) for i in range(6)]  # 10 from the hatchery
    own = [hatch(), roach(5, (54.0, 50.0)), zqueen(30, (52.0, 52.0))]
    join = at_home()
    snap = zsnap(own, roaches)
    requests = {r.tag: r for r in join.find_triggers(snap)}
    odds = join.odds[0]
    assert odds.state == "losing" and odds.home
    assert set(requests) == {5, 30}
    assert requests[5].min_human_quiet_loops == CFG.behaviors.auto_join.min_human_quiet_loops
    assert join.notice(snap) is None and join.held_tags == set()
    join.step(snap.own[5], _lease(5), snap)
    assert join.stats["home"] == 1
    away = at_home()
    abroad = zsnap([roach(5, (54.0, 50.0))], roaches)
    assert away.find_triggers(abroad) == [] and away.notice(abroad) == "join_outnumbered"
    assert not away.odds[0].home


def test_a_queen_does_not_go_alone_into_a_losing_fight_at_home() -> None:
    """Steven 2026-12-08 ("落单就别去"; deviation 224): a queen alone against five roaches at
    her hatchery stays out (and is counted); with a roach of ours there, a second queen
    going, or a spine that can shoot them, she goes; home_types_alone on: alone too."""
    roaches = [roach(900 + i, (58.0, 46.0 + 2 * i)) for i in range(5)]
    alone = at_home()
    snap = zsnap([hatch(), zqueen(30, (53.0, 50.0))], roaches)
    assert alone.find_triggers(snap) == []
    assert alone.odds[0].state == "losing" and alone.odds[0].home
    assert alone.stats["alone"] == 1 and alone.notice(snap) is None
    assert "1 kept out alone" in alone.report()["line"]
    with_roach = zsnap([hatch(), zqueen(30, (53.0, 50.0)), roach(5, (54.0, 52.0))], roaches)
    assert {r.tag for r in at_home().find_triggers(with_roach)} == {5, 30}
    two = zsnap([hatch(), zqueen(30, (53.0, 50.0)), zqueen(31, (52.0, 48.0))], roaches)
    assert {r.tag for r in at_home().find_triggers(two)} == {30, 31}
    spine = unit(40, "SPINECRAWLER", pos=(55.0, 50.0), is_structure=True, ground_range=7.0)
    guarded = at_home()
    assert [
        r.tag
        for r in guarded.find_triggers(zsnap([hatch(), spine, zqueen(30, (53.0, 50.0))], roaches))
    ] == [30]
    assert [r.tag for r in at_home(home_types_alone=True).find_triggers(snap)] == [30]


def test_home_is_an_enemy_of_the_group_within_home_radius() -> None:
    r = CFG.behaviors.auto_join.home_radius
    front = marine(90, (50.0 + r + 2.0, 50.0))
    near = at_home()
    near.weigh(zsnap([hatch(), front], [ling(900, (50.0 + r - 0.5, 50.0))]))
    assert near.odds[0].home
    far = at_home()
    far.weigh(zsnap([hatch(), front], [ling(900, (50.0 + r + 4.0, 50.0))]))
    assert not far.odds[0].home


def test_a_fight_at_home_for_auto_creep_too() -> None:
    """copilot/micro/home.py (shared with Zerg's auto_creep): a fighting enemy near a finished
    town hall on the ground; a flying command center, banelings and an enemy far from the
    hall are none."""
    from copilot.micro.home import HomeFights

    home = HomeFights.of_config(CFG.behaviors.auto_join, CFG.threats)
    lings = [ling(900, (58.0, 50.0))]
    assert home.any(zsnap([hatch()], lings))
    flying = unit(1, "COMMANDCENTERFLYING", pos=(50.0, 50.0), is_structure=True)
    assert not home.any(zsnap([flying], lings))
    bane = unit(901, "BANELING", pos=(58.0, 50.0), ground_range=0.25)
    assert not home.any(zsnap([hatch()], [bane]))
    out = [marine(90, (80.0, 50.0))]
    assert not home.any(zsnap([hatch(), *out], [ling(900, (84.0, 50.0))]))


def test_the_weighing_counts_queens_and_the_defenses_that_can_shoot() -> None:
    """Ours: the queen (wherever she is: busy here), the spine against ground; the spore only
    against the mutalisk; an unfinished spine never; a loaded bunker with its cargo as
    marines, an empty one not."""
    from copilot.snapshot import OrderView

    busy = zqueen(30, (55.0, 50.0), orders=(OrderView(AbilityId.MOVE_MOVE.value),))
    spine = unit(40, "SPINECRAWLER", pos=(56.0, 52.0), is_structure=True, ground_range=7.0)
    spore = unit(41, "SPORECRAWLER", pos=(56.0, 48.0), is_structure=True, air_range=7.0)
    building = replace(spine, tag=42, build_progress=0.5)
    bunker = unit(43, "BUNKER", pos=(57.0, 46.0), is_structure=True, cargo=4)
    empty = replace(bunker, tag=44, cargo=0)
    own = [hatch(), busy, spine, spore, building, bunker, empty]
    join = at_home()
    join.weigh(zsnap(own, [ling(900, (60.0, 50.0))]))
    assert join.odds[0].ours == 150.0 + 100.0 + (100.0 + 4 * 50.0)
    muta = unit(901, "MUTALISK", pos=(60.0, 50.0), is_flying=True, ground_range=3.0)
    join = at_home()
    join.weigh(zsnap(own, [muta]))
    assert join.odds[0].ours == 150.0 + 75.0 + (100.0 + 4 * 50.0)  # the spine cannot shoot up
    plain = at_home(count_defenses=False)
    plain.weigh(zsnap(own, [ling(900, (60.0, 50.0))]))
    assert plain.odds[0].ours == 150.0


def test_a_queen_walks_back_to_where_she_stood_once_the_fight_is_over() -> None:
    """Her inject spot stays in reach of her hatchery (auto_inject's 10): back with a MOVE,
    once she is idle with nothing to join; your order to her ends that."""
    first = zsnap([hatch(), zqueen(30, (53.0, 50.0))], [ling(900, (58.0, 50.0))])
    join = at_home()
    join.find_triggers(first)
    join.step(first.own[30], _lease(30), first)
    fighting = zsnap([hatch(), zqueen(30, (57.0, 50.0), orders=(replace_order(),))], [], loop=120)
    assert join.find_triggers(fighting) == []  # still on her attack-move
    over = zsnap([hatch(), zqueen(30, (58.0, 50.0))], [], loop=140)
    [back] = join.find_triggers(over)
    assert back.tag == 30 and not back.share
    assert join.step(over.own[30], _lease(30), over) == Command(
        AbilityId.MOVE_MOVE.value, target_point=(53.0, 50.0)
    )
    assert join.stats["back"] == 1 and join.posts == {}
    yours = at_home()
    yours.find_triggers(first)
    yours.step(first.own[30], _lease(30), first)
    yours.note_human_command(30, observed(130, SMART, [30], (70.0, 50.0)), 130)
    assert yours.find_triggers(over) == [] and yours.posts == {}
    stay = at_home(home_types_return=False)
    stay.find_triggers(first)
    stay.step(first.own[30], _lease(30), first)
    assert stay.posts == {} and stay.find_triggers(over) == []


def test_a_queen_walks_back_on_creep() -> None:
    """She stood on a tumor's creep (15 east of the hatchery) and fought further out; the
    tumor is gone with its creep: she walks to beside the hatchery (its edge + 1.5, on her
    side), not to the spot now off creep (deviation 231)."""
    start = zsnap([hatch(), zqueen(30, (65.0, 50.0))], [ling(900, (69.0, 50.0))], TUMOR_CREEP)
    join = at_home()
    join.find_triggers(start)
    join.step(start.own[30], _lease(30), start)
    assert join.posts == {30: (65.0, 50.0)}
    over = zsnap([hatch(), zqueen(30, (70.0, 50.0))], [], HOME_CREEP, loop=140)
    [back] = join.find_triggers(over)
    spot = (50.0 + 2.75 + 1.5, 50.0)
    assert back.tag == 30 and join.step(over.own[30], _lease(30), over) == Command(
        AbilityId.MOVE_MOVE.value, target_point=spot
    )
    assert join.stats["back"] == 1 and join.posts == {}


def test_pipeline_a_queen_goes_to_the_fight_at_home_not_to_inject() -> None:
    """Zerg, no army at all (rule 5's army share would allow none): the idle inject queen with
    an inject due is sent to the zergling at her hatchery; auto_inject (35) asks after auto_join
    (40) and gets nothing; while she is on her attack-move it leaves her alone."""
    game = fakes.zerg_game()
    game.extra["ground"] = HOME_CREEP  # the hatchery's creep (the Snapshot's ground)
    game.add(hatch(), fakes.pool(), zqueen(30, (53.0, 50.0), energy=50.0))
    game.add_enemy(ling(900, (58.0, 50.0)))
    _, sent = game.tick()
    assert [(t, c.ability_id) for t, c in sent if t == 30] == [(30, ATTACK_ATTACK)]
    inject = AbilityId.EFFECT_INJECTLARVA.value
    for _ in range(4):
        _, sent = game.tick()
        assert not [t for t, c in sent if c.ability_id == inject]
    report = game.copilot.behaviors["auto_join"].report()
    assert report["queens"] == 1 and "queens sent 1 times" in report["line"]
