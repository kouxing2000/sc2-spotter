"""Zerg's queens (Steven, 2026-11-23: inject queens and creep queens): the roles
(copilot/races/zerg_macro.py QueenRoles), auto_queens (zerg_queens.py) and auto_creep
(zerg_creep.py), in the fake game played as Zerg, plus the summary hook they report through.

The fake game has no creep: a test gives auto_creep a FakeCreep (creep in disks) and the map's
geography, as bot_query would from the real game.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import numpy as np
from fakes import (
    HALL,
    MINERAL,
    Game,
    behavior,
    config,
    hatchery,
    order,
    pool,
    queen,
    sent_with,
    snapshot,
    tumors_sent,
    unit,
)
from fakes import ZERG_NATURAL as NATURAL
from fakes import zerg_game as zerg
from fakes_bot import FakeCreep
from sc2.ids.ability_id import AbilityId
from sc2.position import Point2

from copilot.config import seconds_to_loops
from copilot.macro.base import NextStep
from copilot.races.zerg_creep import (
    BURROWED,
    TUMOR_BY_QUEEN,
    TUMOR_SPREAD,
    AutoCreep,
    Geography,
    GridCreep,
    Lane,
)
from copilot.races.zerg_macro import INJECT_BUFF, QueenRoles
from copilot.races.zerg_queens import TRAIN_QUEEN, AutoQueens
from copilot.snapshot import BaseInfo, ObservedError, Point, UnitView, distance
from copilot.telemetry.summary import format_summary

MOVE = AbilityId.MOVE_MOVE.value
INJECT = AbilityId.EFFECT_INJECTLARVA.value
DRONE = AbilityId.LARVATRAIN_DRONE.value
GATHER = AbilityId.HARVEST_GATHER_DRONE.value
ENEMY: Point = (150.0, 50.0)
GEO = Geography(start=HALL, enemy=ENEMY, expansions=(HALL, NATURAL), ramps=())
HALLS = frozenset({"HATCHERY", "LAIR", "HIVE"})


def tumor(tag: int, pos: Point, kind: str = BURROWED) -> UnitView:
    return unit(tag, kind, pos, is_structure=True, radius=0.5)


def creep_game(*units: UnitView, disks: list[tuple[Point, float]] | None = None) -> Game:
    """A main with its pool, the inject queen 30 next to it, and what the test adds; creep 11
    around the main (and the given disks)."""
    game = zerg()
    game.add(hatchery(), pool(), queen(30, (53.0, 50.0)), *units)
    creep = behavior(game, "auto_creep")
    creep.grid = FakeCreep(disks if disks is not None else [(HALL, 11.0)])
    creep.geo = GEO
    return game


def ticks_for(game: Game, seconds: float) -> int:
    return seconds_to_loops(seconds) // game.step_loops + 1


# ---------------------------------------------------------------- QueenRoles


def roles_of(*units: UnitView, roles: QueenRoles | None = None, loop: int = 100) -> QueenRoles:
    roles = roles or QueenRoles(10.0, HALLS)
    return roles.update(snapshot(units, loop=loop))


def test_one_inject_queen_per_hatchery_the_others_spread_creep() -> None:
    roles = roles_of(
        hatchery(1),
        hatchery(5, NATURAL),
        queen(30, (53.0, 50.0)),
        queen(31, (51.0, 50.0)),  # the nearest to the main
        queen(32, (72.0, 50.0)),
        queen(33, (60.0, 62.0)),  # in reach of none
    )
    assert roles.inject == {1: 31, 5: 32}
    assert roles.creep == [30, 33]
    assert roles.total == 4 and roles.peak == 4


def test_a_role_is_kept() -> None:
    roles = roles_of(hatchery(1), queen(30, (53.0, 50.0)))
    assert roles.inject == {1: 30}
    # a nearer queen comes along: 30 stays the inject queen while she is in reach
    roles_of(hatchery(1), queen(30, (53.0, 50.0)), queen(31, (51.0, 50.0)), roles=roles, loop=101)
    assert roles.inject == {1: 30} and roles.creep == [31]
    # you move 30 away, nobody else near: still hers
    roles_of(hatchery(1), queen(30, (90.0, 90.0)), roles=roles, loop=102)
    assert roles.inject == {1: 30} and roles.creep == []
    # ...until another queen is in reach while she is away
    roles_of(hatchery(1), queen(30, (90.0, 90.0)), queen(31, (51.0, 50.0)), roles=roles, loop=103)
    assert roles.inject == {1: 31} and roles.creep == [30]
    # a dead inject queen is replaced
    roles_of(hatchery(1), queen(32, (55.0, 50.0)), roles=roles, loop=104)
    assert roles.inject == {1: 32}


def test_an_unfinished_hatchery_has_no_inject_queen() -> None:
    roles = roles_of(hatchery(1, build_progress=0.5), queen(30, (53.0, 50.0)))
    assert roles.inject == {} and roles.creep == [30]


def test_a_creep_queen_does_not_inject() -> None:
    game = zerg()
    game.add(hatchery(), queen(30, (53.0, 50.0), energy=0.0), queen(31, (55.0, 50.0)))
    _, sent = game.tick()
    assert sent_with(sent, INJECT) == []  # 31 is a creep queen; 30, the inject queen, has none
    game.own[30] = queen(30, (53.0, 50.0))
    _, sent = game.tick()
    assert [(t, c.target_tag) for t, c in sent_with(sent, INJECT)] == [(30, 1)]


def test_an_inject_queen_also_injects_a_hatchery_without_one() -> None:
    """Two hatcheries close together and one queen: she injects both, her own first."""
    game = zerg()
    game.add(hatchery(1), hatchery(5, (58.0, 50.0)), queen(30, (52.0, 50.0)))
    _, sent = game.tick()
    assert [(t, c.target_tag) for t, c in sent_with(sent, INJECT)] == [(30, 1)]
    game.own[1] = hatchery(1, buffs=frozenset({INJECT_BUFF}))
    game.own[30] = queen(30, (52.0, 50.0))  # cast, idle again with energy
    for _ in range(ticks_for(game, 3.0)):
        _, sent = game.tick()
        if sent_with(sent, INJECT):
            break
    assert [(t, c.target_tag) for t, c in sent_with(sent, INJECT)] == [(30, 5)]


# ---------------------------------------------------------------- auto_queens


# ---------------------------------------------------------------- every base an inject queen (Z31)

FAR: Point = (130.0, 50.0)  # a new base no queen is near


def test_a_base_out_of_reach_takes_the_nearest_queen_beyond_creep_queens() -> None:
    """Steven, 2026-11-25: "not every base has queen". A finished hatchery with no queen in
    reach takes the nearest one beyond creep_queens (2), at any distance."""
    roles = QueenRoles(10.0, HALLS, creep_queens=2)
    units = (
        hatchery(1),
        hatchery(7, FAR),
        queen(30, (53.0, 50.0)),  # the main's
        queen(31, (60.0, 62.0)),
        queen(32, (90.0, 52.0)),  # the nearest to the new base
        queen(33, (55.0, 70.0)),
    )
    roles_of(*units, roles=roles)
    assert roles.inject == {1: 30, 7: 32} and roles.fetching == {32: 7}
    assert roles.creep == [31, 33] and roles.uncovered == [] and roles.fetched == 1
    without = roles_of(*units, roles=QueenRoles(10.0, HALLS))  # creep_queens None: as before
    assert without.inject == {1: 30} and without.uncovered == [7]


def test_no_queen_is_fetched_below_creep_queens() -> None:
    roles = roles_of(
        hatchery(1),
        hatchery(7, FAR),
        queen(30, (53.0, 50.0)),
        queen(31, (60.0, 62.0)),
        queen(32, (90.0, 52.0)),
        roles=QueenRoles(10.0, HALLS, creep_queens=2),
    )
    assert roles.inject == {1: 30} and roles.creep == [31, 32] and roles.uncovered == [7]


def test_the_role_holds_while_she_walks() -> None:
    """On her way (fetching) no queen nearer by takes the base; in reach, she is its queen as
    any other (the walk is over)."""
    roles = QueenRoles(10.0, HALLS, creep_queens=1)
    base = (hatchery(1), hatchery(7, FAR), queen(30, (53.0, 50.0)))
    roles_of(*base, queen(31, (60.0, 62.0)), queen(32, (90.0, 52.0)), roles=roles)
    assert roles.inject[7] == 32
    walking = queen(32, (110.0, 51.0))
    passing = queen(31, (127.0, 50.0))  # a creep queen in reach of the new base
    roles_of(*base, passing, walking, roles=roles, loop=101)
    assert roles.inject == {1: 30, 7: 32} and roles.creep == [31] and roles.fetching == {32: 7}
    roles_of(*base, passing, queen(32, (126.0, 50.0)), roles=roles, loop=102)  # arrived
    assert roles.inject == {1: 30, 7: 32} and roles.fetching == {}
    assert roles.fetched == 1  # once


def test_a_queen_you_commanded_is_not_fetched() -> None:
    roles = QueenRoles(10.0, HALLS, creep_queens=2, hold_s=20.0)
    roles.note_human(32, 100)
    units = (
        hatchery(1),
        hatchery(7, FAR),
        queen(30, (53.0, 50.0)),
        queen(31, (60.0, 62.0)),
        queen(32, (90.0, 52.0)),  # the nearest, but yours for 20 s
        queen(33, (55.0, 70.0)),
    )
    roles_of(*units, roles=roles, loop=110)
    assert roles.inject == {1: 30, 7: 31}
    later = QueenRoles(10.0, HALLS, creep_queens=2, hold_s=20.0)
    later.note_human(32, 100)
    roles_of(*units, roles=later, loop=100 + seconds_to_loops(21.0))
    assert later.inject == {1: 30, 7: 32}  # the hold is over


def test_four_bases_seven_queens_four_inject_three_creep() -> None:
    """The simtest of 2026-11-25 (simtest-zerg-20261125-011350): 4 bases, 7 queens, 2 of them
    inject queens. creep_queens (2) is what stays creep while a base lacks one; the seventh
    queen stays a creep queen (nothing else to do)."""
    far = [(130.0, 50.0), (50.0, 130.0), (130.0, 130.0)]
    halls = [hatchery(1), *(hatchery(5 + i, p) for i, p in enumerate(far))]
    queens = [queen(30, (53.0, 50.0))] + [queen(31 + i, (60.0 + 3 * i, 60.0)) for i in range(6)]
    roles = roles_of(*halls, *queens, roles=QueenRoles(10.0, HALLS, creep_queens=2))
    assert len(roles.inject) == 4 and len(roles.creep) == 3 and roles.uncovered == []


def test_a_fetched_queen_is_walked_to_her_base() -> None:
    """auto_inject: one move to WALK_TO (4) from her new hatchery, a lease of one step; while
    she walks (her order) she is not sent again."""
    game = queens_game(
        hatchery(1),
        hatchery(7, FAR),
        pool(),
        queen(30, (53.0, 50.0), energy=0.0),
        queen(31, (60.0, 62.0), energy=0.0),
        queen(32, (90.0, 50.0), energy=0.0),
        queen(33, (55.0, 70.0), energy=0.0),
        minerals=0,
    )
    _, sent = game.tick()
    walks = sent_with(sent, MOVE)
    assert [t for t, _ in walks] == [32]
    point = walks[0][1].target_point
    assert point is not None and abs(distance(point, FAR) - 4.0) < 1e-6
    assert game.copilot.manager.leases[32].behavior == "auto_inject"
    for _ in range(3):  # she walks: her order now (the fake game), no second move
        assert sent_with(game.tick()[1], MOVE) == []
    assert behavior(game, "auto_inject").walks_sent == 1


def test_no_queen_to_fetch_trains_one_at_that_base() -> None:
    """The total is met (4 of 4), but the only queens beyond creep_queens are yours for now:
    the new base is uncovered, so auto_queens trains one there (not at the main)."""
    game = queens_game(
        hatchery(1),
        hatchery(7, FAR),
        pool(),
        queen(30, (53.0, 50.0), energy=0.0),
        queen(31, (60.0, 62.0), energy=0.0),
        queen(32, (90.0, 50.0), energy=0.0),
        queen(33, (55.0, 70.0), energy=0.0),
    )
    roles = behavior(game, "auto_queens").roles
    for tag in (31, 32, 33):
        roles.note_human(tag, game.loop)
    _, sent = game.tick()
    assert roles.uncovered == [7]
    assert trained(sent) == [7]


def queens_game(*units: UnitView, minerals: int = 500) -> Game:
    game = zerg()
    game.add(*units)
    game.minerals = minerals
    return game


def trained(sent: list[tuple[int, Any]]) -> list[int]:
    return sorted(t for t, _ in sent_with(sent, TRAIN_QUEEN))


def test_no_queen_before_the_pool() -> None:
    game = queens_game(hatchery())
    for _ in range(5):
        assert trained(game.tick()[1]) == []
    game.add(pool())
    assert trained(game.tick()[1]) == [1]
    assert game.copilot.manager.leases[1].behavior == "auto_queens"


def test_queens_up_to_one_per_hatchery_plus_the_creep_queens() -> None:
    game = queens_game(hatchery(1), hatchery(5, NATURAL), pool())
    assert trained(game.tick()[1]) == [1, 5]  # 0 of 4: both hatcheries
    assert trained(game.tick()[1]) == []  # both train now (their orders)
    game.own[1] = hatchery(1)  # done: two queens out
    game.own[5] = hatchery(5, NATURAL)
    game.add(queen(30, (53.0, 50.0)), queen(31, (72.0, 50.0)))
    for _ in range(ticks_for(game, 1.5)):  # the lease cooldown on a hatchery (1 s)
        sent = trained(game.tick()[1])
        if sent:
            break
    assert sent == [1, 5]  # 2 of 4: the creep queens
    game.own[1] = hatchery(1)
    game.own[5] = hatchery(5, NATURAL)
    game.add(queen(32, (53.0, 52.0)), queen(33, (72.0, 52.0)))
    for _ in range(5):
        assert trained(game.tick()[1]) == []  # 4 of 4
    assert behavior(game, "auto_queens").sent == 4


def test_the_target_is_configurable() -> None:
    game = Game(
        config({"game": {"race": "zerg"}, "races": {"zerg": {"auto_queens": {"creep_queens": 0}}}})
    )
    game.add(hatchery(), pool(), queen(30, (53.0, 50.0)))
    game.minerals, game.supply = 500, (20, 30)
    for _ in range(5):
        assert trained(game.tick()[1]) == []  # one hatchery, one queen: enough


def test_a_hatchery_without_its_queen_trains_first() -> None:
    game = queens_game(hatchery(1), hatchery(5, NATURAL), pool(), queen(30, (53.0, 50.0)))
    game.minerals = 175  # one queen
    assert trained(game.tick()[1]) == [5]


def test_your_main_trains_creep_queens_last() -> None:
    """You morph the main into a lair; a hatchery training a queen cannot."""
    q = AutoQueens(
        behavior(zerg(), "auto_queens").queens_cfg,
        behavior(zerg(), "auto_queens").race,
        QueenRoles(10.0, HALLS),
    )
    units = [
        hatchery(1),
        hatchery(5, NATURAL),
        pool(),
        queen(30, (53.0, 50.0)),
        queen(31, (72.0, 50.0)),
    ]
    snap = replace(snapshot(units), base=BaseInfo(HALL, None, None))
    assert [h.tag for h in q.trainers(snap)] == [5, 1]


def test_queens_in_training_and_just_ordered_count() -> None:
    training = hatchery(1, orders=(order(TRAIN_QUEEN),))
    game = queens_game(training, hatchery(5, NATURAL), pool(), queen(30, (72.0, 50.0)))
    game.add(queen(31, (73.0, 52.0)), queen(32, (73.0, 48.0)))
    assert trained(game.tick()[1]) == []  # 3 alive + 1 training = 4 of 4
    q = behavior(game, "auto_queens")
    snap = snapshot([hatchery(1), pool()], loop=1000)
    q._sent[1] = 999  # ordered a step ago, not shown yet
    assert q.training(snap) == 1


def test_no_queen_without_minerals_supply_or_an_idle_hatchery() -> None:
    cases = [
        (queens_game(hatchery(), pool(), minerals=174), (20, 30)),
        (queens_game(hatchery(), pool()), (29, 30)),  # 1 supply left: a queen is 2
        (
            queens_game(hatchery(orders=(order(AbilityId.UPGRADETOLAIR_LAIR.value),)), pool()),
            (20, 30),
        ),
    ]
    for game, supply in cases:
        game.supply = supply
        assert trained(game.tick()[1]) == []


def test_an_inject_queen_is_saved_for_a_creep_queen_is_not() -> None:
    larva = [unit(t, "LARVA", (50.0 + 0.1 * i, 48.0)) for i, t in enumerate((10, 11, 12))]
    mining = (order(GATHER, target=MINERAL),)
    drones = [unit(100 + i, "DRONE", (46.0, 50.0), orders=mining) for i in range(12)]
    # no queen at two hatcheries: the 100 minerals are held for the first one, no drone
    game = queens_game(hatchery(1), hatchery(5, NATURAL), pool(), *larva, *drones, minerals=100)
    _, sent = game.tick()
    assert sent_with(sent, DRONE) == [] and trained(sent) == []
    # both inject queens out: a creep queen waits for spare minerals, the drones go first
    game = queens_game(hatchery(1), hatchery(5, NATURAL), pool(), *larva, *drones, minerals=100)
    game.add(queen(30, (53.0, 50.0)), queen(31, (72.0, 50.0)))
    _, sent = game.tick()
    assert sent_with(sent, DRONE) and trained(sent) == []


def test_queens_and_drones_share_the_step_supply() -> None:
    """zerg_cocontrol 2026-11-23: two queens and two drones against 4 supply left; the game
    dropped the drones. The queens claim theirs first, the drones get what is left."""
    larva = [unit(t, "LARVA", (50.0 + 0.1 * i, 48.0)) for i, t in enumerate((10, 11, 12))]
    mining = (order(GATHER, target=MINERAL),)
    drones = [unit(100 + i, "DRONE", (46.0, 50.0), orders=mining) for i in range(12)]
    game = queens_game(hatchery(1), hatchery(5, NATURAL), pool(), *larva, *drones, minerals=2000)
    game.supply = (21, 26)  # 5 left: two queens (4), then one drone
    _, sent = game.tick()
    assert trained(sent) == [1, 5]
    assert len(sent_with(sent, DRONE)) == 1


def test_a_hatchery_you_commanded_trains_no_queen_for_a_while() -> None:
    game = queens_game(hatchery(), pool())
    game.human_command(AbilityId.RALLY_HATCHERY_UNITS.value, [1], (40.0, 40.0))
    game.own[1] = hatchery()  # a rally leaves it idle
    hold = ticks_for(game, 20.0)
    for _ in range(hold - 2):
        assert trained(game.tick()[1]) == []
    for _ in range(5):
        if trained(game.tick()[1]):
            break
    else:
        raise AssertionError("no queen after human_hold_s")


def test_queens_on_remind_say_so() -> None:
    game = queens_game(hatchery(), pool())
    game.chat = ["!queens remind"]
    _, sent = game.tick()
    game.tick()
    assert trained(sent) == []
    assert (game.copilot.messages.reminder("queens_short"), False) in game.speaker.lines
    game = queens_game(hatchery(), pool(), minerals=100)  # not affordable: quiet
    game.chat = ["!queens remind"]
    game.tick()
    game.tick()
    assert ("补女王", False) not in game.speaker.lines


def test_the_queens_report() -> None:
    game = queens_game(hatchery(), pool(), queen(30, (53.0, 50.0)))
    game.tick()
    report = game.copilot.summary()["reports"]["auto_queens"]
    assert report["queens"] == 1 and report["inject_queens"] == 1 and report["target"] == 3
    assert report["trained"] == 1
    assert "auto_queens: queens 1 at the end (inject 1, creep 0)" in format_summary(
        game.copilot.summary()
    )


# ---------------------------------------------------------------- auto_creep: queens


def assert_a_good_spot(spot: Point, game: Game, near: Point, reach: float) -> None:
    c = behavior(game, "auto_creep").creep_cfg
    assert distance(spot, near) <= reach + 1.0
    assert distance(spot, HALL) >= c.keep_off_base and distance(spot, NATURAL) >= c.keep_off_base
    assert distance(spot, game.mineral_fields[MINERAL]) >= c.keep_off_minerals
    assert behavior(game, "auto_creep").grid.creep(spot)


def test_a_creep_queen_puts_a_tumor_toward_the_next_base() -> None:
    game = creep_game(queen(31, (48.0, 56.0)))
    _, sent = game.tick()
    [(tag, spot)] = tumors_sent(sent)
    assert tag == 31  # not the inject queen
    assert_a_good_spot(spot, game, (48.0, 56.0), 12.0)
    assert distance(spot, NATURAL) < distance((48.0, 56.0), NATURAL) - 10.0  # the creep's edge
    assert game.copilot.manager.leases[31].behavior == "auto_creep"
    assert tumors_sent(game.tick()[1]) == []  # sent once
    game.add(tumor(70, spot, "CREEPTUMORQUEEN"))  # it is down
    game.tick()
    assert 31 not in game.copilot.manager.leases
    assert behavior(game, "auto_creep").queen_placed == 1


def test_no_tumor_without_a_reason() -> None:
    lings = unit(80, "ZERGLING", (55.0, 58.0))
    cases = [
        creep_game(queen(31, (48.0, 56.0), energy=24.0)),  # not enough energy
        creep_game(queen(31, (48.0, 56.0), orders=(order(MOVE, (40.0, 40.0)),))),  # busy
        creep_game(queen(31, (48.0, 56.0)), disks=[]),  # no creep
    ]
    enemy_near = creep_game(queen(31, (48.0, 56.0)))
    enemy_near.add_enemy(replace(lings, tag=81, position=(52.0, 58.0)))
    cases.append(enemy_near)
    for game in cases:
        for _ in range(3):
            assert tumors_sent(game.tick()[1]) == []


def test_every_goal_on_creep_no_tumor() -> None:
    """The natural and the front are reached: the energy stays for injects."""
    game = creep_game(
        queen(31, (48.0, 56.0)), disks=[(HALL, 11.0), (NATURAL, 2.0), ((95.0, 50.0), 2.0)]
    )
    for _ in range(3):
        assert tumors_sent(game.tick()[1]) == []


# ---------------------------------------------------------------- creep queens' lanes (Z32)

THIRD: Point = (50.0, 80.0)
SOUTH: Point = (50.0, 20.0)  # a base nobody has taken: a goal
FRONT: Point = (95.0, 50.0)  # 45 % of the way to the enemy
GEO4 = Geography(start=HALL, enemy=ENEMY, expansions=(HALL, NATURAL, THIRD, SOUTH), ramps=())


def three_bases(*creep_queens: UnitView, disks: list[tuple[Point, float]] | None = None) -> Game:
    """Three bases, each with its inject queen (no energy), and these creep queens; creep 11
    around each base: the goals are SOUTH and FRONT."""
    game = zerg()
    game.add(
        hatchery(1),
        hatchery(5, NATURAL),
        hatchery(6, THIRD),
        pool(),
        queen(30, (53.0, 50.0), energy=0.0),
        queen(32, (72.0, 50.0), energy=0.0),
        queen(33, (50.0, 77.0), energy=0.0),
        *creep_queens,
    )
    creep = behavior(game, "auto_creep")
    creep.grid = FakeCreep(disks or [(HALL, 11.0), (NATURAL, 11.0), (THIRD, 11.0)])
    creep.geo = GEO4
    return game


def test_creep_queens_work_different_fronts_from_different_bases() -> None:
    """Steven, 2026-11-25: "did we try to balance them between bases?" Both creep queens stand
    at the main; each gets her own goal and her own base, and her tumor goes her way."""
    game = three_bases(queen(31, (48.0, 56.0)), queen(34, (49.0, 57.0)))
    _, sent = game.tick()
    creep = behavior(game, "auto_creep")
    roles = behavior(game, "auto_queens").roles
    assert roles.inject == {1: 30, 5: 32, 6: 33}  # every base its inject queen
    assert creep.lanes == {34: Lane(FRONT, 5), 31: Lane(SOUTH, 1)}  # the front from the natural
    spots = dict(tumors_sent(sent))
    assert distance(spots[34], FRONT) < distance(spots[31], FRONT)
    assert distance(spots[31], SOUTH) < distance(spots[34], SOUTH)
    assert creep.lane_goals() == 2 and creep.lane_homes() == 2 and creep.extras == 0


def test_lanes_stay_and_move_when_a_goal_is_reached() -> None:
    game = three_bases(queen(31, (48.0, 56.0), energy=0.0), queen(34, (49.0, 57.0), energy=0.0))
    creep = behavior(game, "auto_creep")
    game.tick()
    first = dict(creep.lanes)
    for _ in range(creep.plan_loops // game.step_loops + 2):  # a few looks later
        game.tick()
    assert creep.lanes == first and creep.lane_changes == 0
    creep.grid = FakeCreep([(HALL, 11.0), (NATURAL, 11.0), (THIRD, 11.0), (SOUTH, 3.0)])
    for _ in range(creep.plan_loops // game.step_loops + 2):
        game.tick()
    # SOUTH is reached: that queen works the front too, from another base than 34
    assert creep.lanes[34] == first[34]
    assert creep.lanes[31].goal == FRONT and creep.lanes[31].home not in (5,)
    assert creep.lane_changes == 1


def test_a_creep_queen_waits_at_her_own_base() -> None:
    """No energy: she walks to her base (the natural), not to the nearest one (the main, which
    she is beside: before lanes she stayed)."""
    game = three_bases(queen(31, (48.0, 56.0), energy=0.0))
    _, sent = game.tick()
    assert behavior(game, "auto_creep").lanes[31] == Lane(FRONT, 5)
    [(tag, command)] = sent_with(sent, MOVE)
    assert tag == 31 and command.target_point is not None
    assert distance(command.target_point, NATURAL) <= 4.0 + 1e-6


def test_a_creep_queen_beyond_creep_queens_has_no_lane() -> None:
    """creep_queens 2: a third creep queen (yours, a spare) works toward any goal from the
    nearest hatchery, as before."""
    game = three_bases(queen(31, (48.0, 56.0)), queen(34, (49.0, 57.0)), queen(35, (47.0, 44.0)))
    _, sent = game.tick()
    creep = behavior(game, "auto_creep")
    assert len(creep.lanes) == 2 and creep.extras == 1
    assert len(tumors_sent(sent)) == 3  # the extra one still puts a tumor


def test_not_beyond_the_front() -> None:
    """front 0.1: no spot further than a tenth of the way to the enemy (x 60)."""
    game = Game(
        config({"game": {"race": "zerg"}, "races": {"zerg": {"auto_creep": {"front": 0.1}}}})
    )
    game.mineral_fields = {MINERAL: (44.0, 50.0)}
    game.supply = (20, 30)
    game.add(hatchery(), pool(), queen(30, (53.0, 50.0)), queen(31, (48.0, 56.0)))
    creep = behavior(game, "auto_creep")
    creep.grid, creep.geo = FakeCreep([(HALL, 11.0)]), GEO
    _, sent = game.tick()
    [(_, spot)] = tumors_sent(sent)
    mine, theirs = distance(spot, HALL), distance(spot, ENEMY)
    assert mine / (mine + theirs) <= 0.1 + 1e-9


def test_a_queen_you_ordered_is_yours_for_a_while() -> None:
    game = creep_game(queen(31, (48.0, 56.0)))
    game.human_command(MOVE, [31], (48.0, 57.0))
    game.own[31] = queen(31, (48.0, 57.0))  # arrived: idle
    hold = ticks_for(game, 20.0)
    for _ in range(hold - 2):
        assert tumors_sent(game.tick()[1]) == []
    for _ in range(ticks_for(game, 2.0)):
        if tumors_sent(game.tick()[1]):
            break
    else:
        raise AssertionError("no tumor after human_hold_s")


def test_your_group_amove_keeps_the_creep_lease() -> None:
    lings = [unit(40, "ZERGLING", (54.0, 58.0)), unit(41, "ZERGLING", (54.0, 59.0))]
    game = creep_game(queen(31, (48.0, 56.0)), *lings)
    [(_, spot)] = tumors_sent(game.tick()[1])
    game.tick()
    game.human_command(AbilityId.ATTACK_ATTACK.value, [31, 40, 41], (40.0, 60.0))
    _, sent = game.tick()
    assert tumors_sent(sent) == [(31, spot)]  # sent again
    assert game.copilot.manager.leases[31].behavior == "auto_creep"
    assert game.copilot.stats.group_order_reasserts == 1


def test_your_group_move_takes_the_creep_queen_back() -> None:
    """Deviation 355 (Steven, 2026-12-17, "Right-click gives back"): a group move is his, as
    an order to her alone; no tumor sent again."""
    lings = [unit(40, "ZERGLING", (54.0, 58.0)), unit(41, "ZERGLING", (54.0, 59.0))]
    game = creep_game(queen(31, (48.0, 56.0)), *lings)
    game.tick()
    game.tick()
    game.human_command(MOVE, [31, 40, 41], (40.0, 60.0))
    _, sent = game.tick()
    assert tumors_sent(sent) == [] and 31 not in game.copilot.manager.leases
    stats = game.copilot.stats
    assert stats.releases["auto_creep"]["human_override"] == 1
    assert stats.group_order_takebacks == 1 and stats.group_order_reasserts == 0


def test_you_take_the_creep_queen_back() -> None:
    game = creep_game(queen(31, (48.0, 56.0)))
    game.tick()
    game.tick()
    game.human_command(MOVE, [31], (40.0, 60.0))
    game.tick()
    assert 31 not in game.copilot.manager.leases
    assert game.copilot.stats.releases["auto_creep"]["human_override"] == 1


def test_creep_modes() -> None:
    for mode in ("off", "remind"):
        game = creep_game(queen(31, (48.0, 56.0)))
        game.chat = [f"!creep {mode}"]
        for _ in range(3):
            assert tumors_sent(game.tick()[1]) == []
        said = ("可以铺军毯", False) in game.speaker.lines
        assert said == (mode == "remind")


# ---------------------------------------------------------------- auto_creep: tumors


def test_a_tumor_spreads_once_toward_a_goal() -> None:
    disks = [(HALL, 11.0), ((60.0, 50.0), 10.0)]
    game = creep_game(tumor(60, (60.0, 50.0)), disks=disks)
    creep = behavior(game, "auto_creep")
    creep.ready_tumors = {60}
    _, sent = game.tick()
    [(tag, spot)] = tumors_sent(sent, TUMOR_SPREAD)
    assert tag == 60
    assert_a_good_spot(spot, game, (60.0, 50.0), 9.0)
    assert distance(spot, NATURAL) < distance((60.0, 50.0), NATURAL) - 1.0
    assert distance(spot, (60.0, 50.0)) >= creep.creep_cfg.min_gap
    game.tick()
    assert 60 not in game.copilot.manager.leases and 60 in creep.spent
    creep.ready_tumors = {60}  # even if the game said so again: spent
    for _ in range(ticks_for(game, 1.0)):
        assert tumors_sent(game.tick()[1], TUMOR_SPREAD) == []
    assert creep.spreads == 1


class SeenCreep(FakeCreep):
    """FakeCreep with vision: in sight only where `seen` says."""

    def __init__(self, disks: list[tuple[Point, float]], seen: Callable[[Point], bool]) -> None:
        super().__init__(disks)
        self.seen = seen

    def visible(self, p: Point) -> bool:
        return self.seen(p)


def test_a_tumor_spreads_only_to_a_spot_in_vision() -> None:
    """r3-zerg-hgp, 2026-11-25: a spread refused CantSeeBuildLocation (a spot up a cliff:
    creep gives no vision, a tumor below sees no higher ground). Z34: a tumor's spot is one
    in vision now; with none, no spread (tried again later)."""
    disks = [(HALL, 11.0), ((60.0, 50.0), 10.0)]
    game = creep_game(tumor(60, (60.0, 50.0)), disks=disks)
    creep = behavior(game, "auto_creep")
    creep.grid = SeenCreep(disks, lambda p: p[0] < 66.0)  # the best spots (east) unseen
    creep.ready_tumors = {60}
    _, sent = game.tick()
    [(_, spot)] = tumors_sent(sent, TUMOR_SPREAD)
    assert spot[0] < 66.0
    blind = creep_game(tumor(60, (60.0, 50.0)), disks=disks)
    creep = behavior(blind, "auto_creep")
    creep.grid = SeenCreep(disks, lambda p: False)
    creep.ready_tumors = {60}
    for _ in range(3):
        assert tumors_sent(blind.tick()[1], TUMOR_SPREAD) == []


def test_a_queen_walks_to_a_spot_out_of_vision() -> None:
    """A queen's tumor is unchanged: she walks to the spot, and the game took hers (no refusal
    in 27 runs); vision is the tumor's rule only."""
    game = creep_game(queen(31, (48.0, 56.0)))
    behavior(game, "auto_creep").grid = SeenCreep([(HALL, 11.0)], lambda p: False)
    assert len(tumors_sent(game.tick()[1])) == 1


def test_the_grid_reads_the_games_vision() -> None:
    vision = np.zeros((4, 4), dtype=np.uint8)
    vision[1, 2] = 2  # in vision: (2, 1)
    vision[2, 1] = 1  # fogged: explored, not seen now
    grid = GridCreep(np.ones((4, 4)), np.ones((4, 4)), vision)
    assert grid.visible((2.5, 1.5)) and not grid.visible((1.5, 2.5))
    assert not grid.visible((9.0, 9.0))  # off the map
    assert GridCreep(np.ones((4, 4)), np.ones((4, 4))).visible((1.5, 2.5))  # no grid: seen


def test_a_refused_spread_is_tried_again() -> None:
    disks = [(HALL, 11.0), ((60.0, 50.0), 10.0)]
    game = creep_game(tumor(60, (60.0, 50.0)), disks=disks)
    creep: AutoCreep = behavior(game, "auto_creep")
    creep.ready_tumors = {60}
    snap, _ = game.tick()
    lease = game.copilot.manager.leases[60]
    later = replace(
        snap,
        loop=snap.loop + 2,
        step=snap.step + 1,
        errors=(ObservedError(60, TUMOR_SPREAD, "CantBuildLocationInvalid"),),
    )
    assert creep.done(game.own[60], lease, later)
    assert 60 not in creep.spent and creep.spreads == 0


def test_a_tumor_with_no_way_forward_is_left() -> None:
    """Every spot around it is behind it: tried MAX_FAILS times, then spent."""
    disks = [(HALL, 11.0), ((60.0, 50.0), 10.0)]
    game = creep_game(tumor(60, (60.0, 50.0)), disks=disks)
    creep = behavior(game, "auto_creep")
    creep.geo = Geography(start=HALL, enemy=None, expansions=(HALL, (60.0, 51.0)))
    creep.grid = FakeCreep(disks)
    creep.ready_tumors = {60}
    for _ in range(ticks_for(game, 25.0)):
        assert tumors_sent(game.tick()[1], TUMOR_SPREAD) == []
    assert 60 in creep.spent


def test_tumors_can_be_left_to_you() -> None:
    game = Game(
        config({"game": {"race": "zerg"}, "races": {"zerg": {"auto_creep": {"tumors": False}}}})
    )
    game.add(hatchery(), pool(), queen(30, (53.0, 50.0)), tumor(60, (60.0, 50.0)))
    creep = behavior(game, "auto_creep")
    creep.grid, creep.geo = FakeCreep([(HALL, 11.0), ((60.0, 50.0), 10.0)]), GEO
    creep.ready_tumors = {60}
    for _ in range(3):
        assert tumors_sent(game.tick()[1], TUMOR_SPREAD) == []


def test_a_tumor_you_spread_is_spent() -> None:
    game = creep_game(tumor(60, (60.0, 50.0)), disks=[(HALL, 11.0), ((60.0, 50.0), 10.0)])
    creep = behavior(game, "auto_creep")
    game.human_command(TUMOR_SPREAD, [60], (66.0, 50.0))
    game.tick()
    assert 60 in creep.spent


def test_a_tumor_unable_for_long_is_spent() -> None:
    creep = behavior(zerg(), "auto_creep")
    after = seconds_to_loops(creep.creep_cfg.spent_after_s)
    assert creep.able(100, [(60, False), (61, True)]) == {61}
    assert creep.able(100 + after + 1, [(60, False), (61, True)]) == {61}
    assert 60 in creep.spent and 61 not in creep.spent


# ---------------------------------------------------------------- auto_creep: the bot side


def test_grid_creep_reads_the_game_grids() -> None:
    creep = np.zeros((100, 200), dtype=np.uint8)
    creep[50, 60] = 1  # [y, x]
    placement = np.ones((100, 200), dtype=np.uint8)
    grid = GridCreep(creep, placement)
    assert grid.creep((60.5, 50.5)) and grid.creep((60.0, 50.99))
    assert not grid.creep((60.5, 49.9)) and not grid.creep((250.0, 50.0))
    assert grid.placeable((10.0, 10.0)) and not grid.placeable((-1.0, 10.0))
    assert grid.creep_cells() == 1 and grid.placeable_cells() == 20000


class Structures:
    """burnysc2's `bot.structures` for one type: called with a type, or of_type(types)."""

    def __init__(self, units: list[Any]) -> None:
        self.units = units

    def __call__(self, type_id: Any) -> list[Any]:
        return self.units

    def of_type(self, types: Any) -> list[Any]:
        return self.units


class StubBot:
    """What bot_query reads of burnysc2's BotAI."""

    def __init__(self, loop: int, tumors: list[int], ready: set[int]) -> None:
        creep = np.zeros((100, 200), dtype=np.uint8)
        creep[40:60, 40:60] = 1
        self.state = SimpleNamespace(game_loop=loop, creep=SimpleNamespace(data_numpy=creep))
        placement = np.ones((100, 200), dtype=np.uint8)
        self.game_info = SimpleNamespace(
            placement_grid=SimpleNamespace(data_numpy=placement),
            map_ramps=[
                SimpleNamespace(top_center=Point2((40, 40)), bottom_center=Point2((38, 38)))
            ],
        )
        self.start_location = Point2(HALL)
        self.enemy_start_locations = [Point2(ENEMY)]
        self.expansion_locations_list = [Point2(HALL), Point2(NATURAL)]
        self.structures = Structures([SimpleNamespace(tag=t) for t in tumors])
        self.ready = ready
        self.asked: list[list[int]] = []

    async def get_available_abilities(self, units: list[Any]) -> list[list[AbilityId]]:
        self.asked.append([u.tag for u in units])
        return [[AbilityId.BUILD_CREEPTUMOR_TUMOR] if u.tag in self.ready else [] for u in units]


def test_bot_query_reads_the_map_and_asks_only_while_wanted() -> None:
    creep = behavior(zerg(), "auto_creep")
    bot = StubBot(loop=0, tumors=[60, 61], ready={61})
    asyncio.run(creep.bot_query(bot))  # type: ignore[arg-type]
    assert creep.geo is not None and creep.geo.expansions == (HALL, NATURAL)
    assert creep.geo.ramps == ((40.0, 40.0), (38.0, 38.0)) and creep.geo.enemy == ENEMY
    assert creep.grid is not None and creep.grid.creep((45.0, 45.0))
    assert bot.asked == []  # auto_creep has not run: no query
    assert creep.samples and creep.samples[0]["creep_pct"] == round(100 * 400 / 20000, 1)
    creep._wanted_loop = 10
    bot.state.game_loop = 12
    asyncio.run(creep.bot_query(bot))  # type: ignore[arg-type]
    assert bot.asked == [[60, 61]] and creep.ready_tumors == {61}
    bot.state.game_loop = 14
    asyncio.run(creep.bot_query(bot))  # type: ignore[arg-type]
    assert len(bot.asked) == 1  # once every check_every_s


def test_the_creep_report() -> None:
    game = creep_game(queen(31, (48.0, 56.0)))
    game.tick()
    report = game.copilot.summary()["reports"]["auto_creep"]
    assert report["queen_sent"] == 1 and report["spreads"] == 0
    assert "auto_creep: tumors: creep queens placed 0 (sent 1), inject queens' spare 0" in (
        format_summary(game.copilot.summary())
    )


def test_a_failing_report_does_not_stop_the_summary() -> None:
    game = queens_game(hatchery())
    queens = behavior(game, "auto_queens")
    queens.report = lambda: 1 / 0
    summary = game.copilot.summary()
    assert summary["reports"]["auto_queens"]["error"].startswith("ZeroDivisionError")
    format_summary(summary)


# ---------------------------------------------------------------- inject queens' spare tumors

BUFFED = frozenset({INJECT_BUFF})


def spare_game(energy: float = 60.0, **kw: Any) -> Game:
    """The main, injected just now (seen coming on), its inject queen 30 with `energy`."""
    game = creep_game(**kw)
    game.own[30] = queen(30, (53.0, 50.0), energy=0.0)  # no inject of her own yet
    game.tick()  # seen without the inject
    game.own[1] = hatchery(buffs=BUFFED)  # it lands (yours)
    game.own[30] = queen(30, (53.0, 50.0), energy=energy)
    return game


def test_an_inject_queen_puts_a_tumor_with_spare_energy() -> None:
    game = spare_game()
    sent = []
    for _ in range(ticks_for(game, 1.0)):
        sent += tumors_sent(game.tick()[1])
    [(tag, spot)] = sent
    assert tag == 30
    c = behavior(game, "auto_creep").creep_cfg
    assert c.keep_off_base <= distance(spot, HALL) <= c.inject_reach + 1.0  # her own creep
    assert distance(spot, NATURAL) < distance(HALL, NATURAL)  # toward a goal
    assert behavior(game, "auto_creep").spare_sent == 1


def test_no_spare_tumor_without_a_reason() -> None:
    low = spare_game(energy=49.0)  # 25 must stay for the next inject
    unseen = creep_game()  # the inject was on when first seen: how long it has left is unknown
    unseen.own[30] = queen(30, (53.0, 50.0), energy=60.0)
    unseen.own[1] = hatchery(buffs=BUFFED)
    for game in (low, unseen):
        for _ in range(ticks_for(game, 1.0)):
            assert tumors_sent(game.tick()[1]) == []
    late = spare_game()  # the inject is about done: she stays for the next one
    creep = behavior(late, "auto_creep")
    creep._buff_off.discard(1)
    creep._buff_on_at[1] = late.loop - seconds_to_loops(22.0)  # 7 s left
    for _ in range(ticks_for(late, 1.0)):
        assert tumors_sent(late.tick()[1]) == []
    off = Game(
        config(
            {"game": {"race": "zerg"}, "races": {"zerg": {"auto_creep": {"inject_queens": False}}}}
        )
    )
    off.add(hatchery(), pool(), queen(30, (53.0, 50.0), energy=60.0))
    creep = behavior(off, "auto_creep")
    creep.grid, creep.geo = FakeCreep([(HALL, 11.0)]), GEO
    off.tick()
    off.own[1] = hatchery(buffs=BUFFED)
    for _ in range(ticks_for(off, 1.0)):
        assert tumors_sent(off.tick()[1]) == []


def test_after_a_spare_tumor_she_walks_back() -> None:
    game = spare_game()
    for _ in range(ticks_for(game, 1.0)):
        sent = tumors_sent(game.tick()[1])
        if sent:
            break
    [(_, spot)] = sent
    game.add(tumor(70, spot, "CREEPTUMORQUEEN"))
    game.own[30] = queen(30, (59.5, 50.0), energy=35.0)  # cast from 9.5 away: idle there
    moves = []
    for _ in range(ticks_for(game, 2.0)):
        _, out = game.tick()
        moves += [(t, c.target_point) for t, c in sent_with(out, MOVE)]
    assert behavior(game, "auto_creep").spare_placed == 1
    [(tag, home)] = moves
    assert tag == 30 and abs(distance(home, HALL) - 4.0) < 0.01 and home[0] > HALL[0]


# ---------------------------------------------------------------- creep queens walk back


def test_a_creep_queen_waiting_for_energy_walks_back() -> None:
    game = creep_game(queen(31, (61.0, 50.0), energy=3.0))  # 11 from the main
    _, sent = game.tick()
    [(tag, home)] = [(t, c.target_point) for t, c in sent_with(sent, MOVE)]
    assert tag == 31 and home == (54.0, 50.0)  # 4 from the main, on her side
    assert game.copilot.manager.leases[31].behavior == "auto_creep"
    assert sent_with(game.tick()[1], MOVE) == []  # sent once
    game.own[31] = queen(31, (54.5, 50.0), energy=3.0)  # there
    game.tick()
    assert 31 not in game.copilot.manager.leases
    assert behavior(game, "auto_creep").home_trips == 1
    for _ in range(ticks_for(game, 2.0)):
        assert sent_with(game.tick()[1], MOVE) == []  # home: she waits


def test_a_creep_queen_with_no_spot_walks_back_too() -> None:
    game = creep_game(
        queen(31, (61.0, 50.0)), disks=[(HALL, 11.0), (NATURAL, 2.0), ((95.0, 50.0), 2.0)]
    )
    _, sent = game.tick()
    assert tumors_sent(sent) == [] and [t for t, _ in sent_with(sent, MOVE)] == [31]


def test_no_walk_back_without_a_reason() -> None:
    cases = [
        creep_game(queen(31, (57.0, 50.0), energy=3.0)),  # 7 from the main: near enough
        creep_game(queen(31, (80.0, 70.0), energy=3.0)),  # far from any hatchery: on purpose
        creep_game(queen(31, (61.0, 50.0), energy=3.0, orders=(order(MOVE, (40.0, 40.0)),))),
    ]
    off = Game(
        config({"game": {"race": "zerg"}, "races": {"zerg": {"auto_creep": {"home": False}}}})
    )
    off.add(hatchery(), pool(), queen(30, (53.0, 50.0)), queen(31, (61.0, 50.0), energy=3.0))
    behavior(off, "auto_creep").grid, behavior(off, "auto_creep").geo = (
        FakeCreep([(HALL, 11.0)]),
        GEO,
    )
    cases.append(off)
    for game in cases:
        for _ in range(3):
            assert sent_with(game.tick()[1], MOVE) == []


def test_a_creep_queen_you_moved_is_not_walked_back() -> None:
    game = creep_game(queen(31, (61.0, 50.0), energy=3.0))
    game.human_command(MOVE, [31], (62.0, 50.0))
    game.own[31] = queen(31, (62.0, 50.0), energy=3.0)  # there, idle
    for _ in range(ticks_for(game, 20.0) - 2):
        assert sent_with(game.tick()[1], MOVE) == []


def test_your_group_amove_keeps_the_walk_back() -> None:
    lings = [unit(40, "ZERGLING", (62.0, 52.0)), unit(41, "ZERGLING", (62.0, 53.0))]
    game = creep_game(queen(31, (61.0, 50.0), energy=3.0), *lings)
    game.tick()
    game.tick()
    game.human_command(AbilityId.ATTACK_ATTACK.value, [31, 40, 41], (70.0, 60.0))
    _, sent = game.tick()
    assert [(t, c.target_point) for t, c in sent_with(sent, MOVE) if t == 31] == [
        (31, (54.0, 50.0))
    ]
    assert game.copilot.manager.leases[31].behavior == "auto_creep"


def test_a_spot_the_game_refused_is_not_chosen_again() -> None:
    """zerg_queens 2026-11-24: CantFindPlacementLocation at the same spot three times."""
    game = creep_game(queen(31, (48.0, 56.0)))
    creep: AutoCreep = behavior(game, "auto_creep")
    snap, sent = game.tick()
    [(_, spot)] = tumors_sent(sent)
    lease = game.copilot.manager.leases[31]
    later = replace(
        snap,
        loop=snap.loop + 2,
        step=snap.step + 1,
        errors=(ObservedError(31, TUMOR_BY_QUEEN, "CantFindPlacementLocation"),),
    )
    assert creep.done(game.own[31], lease, later)
    assert creep.refused_spots == [spot]
    game.own[31] = queen(
        31, (48.0, 56.0)
    )  # idle again (the lease ends after ORDER_SETTLE_S, then 1 s cooldown)
    for _ in range(ticks_for(game, 5.0)):
        again = tumors_sent(game.tick()[1])
        if again:
            break
    [(_, other)] = again
    assert distance(other, spot) >= 1.5


# ---------------------------------------------------------------- give way to a fight at home
# Steven 2026-12-08 (deviation 223): his game runs/20261208-204719 sent a creep queen to a tumor
# at 4:25, during the defense of his main, and walked her home with a MOVE.

ATTACK = AbilityId.ATTACK_ATTACK.value
RAIDER: Point = (57.0, 44.0)  # 7.2 from the inject queen 30 (a fight), 9.2 from the main
BY_THE_POOL: Point = (40.0, 62.0)  # 7.2 from the pool (a fight), 15.6 from the main
OUTSIDE: Point = (70.0, 30.0)  # 28 from the main, 8 from the zergling standing out there


def raid(game: Game, at: Point = RAIDER, tag: int = 90) -> None:
    game.add_enemy(unit(tag, "ZERGLING", at, ground_range=0.1))


def test_a_fight_at_home_holds_the_creep_queens_tumor() -> None:
    """The creep queen 15 from the zergling (beyond safe_distance) would go; while it fights
    at the main she does not, and goes once it is gone. A fight away from home holds nothing."""
    game = creep_game(queen(31, (48.0, 56.0)))
    raid(game)
    for _ in range(ticks_for(game, 1.5)):
        assert tumors_sent(game.tick()[1]) == []
    creep: AutoCreep = behavior(game, "auto_creep")
    assert creep.gave_way == 1  # once a fight for each queen
    del game.enemies[90]
    sent = []
    for _ in range(ticks_for(game, 1.0)):
        sent += tumors_sent(game.tick()[1])
    assert [tag for tag, _ in sent] == [31]
    away = creep_game(queen(31, (48.0, 56.0)), unit(40, "ZERGLING", (66.0, 34.0)))
    raid(away, OUTSIDE)
    assert [tag for tag, _ in tumors_sent(away.tick()[1])] == [31]


def test_a_fight_at_home_holds_the_spare_tumor_too() -> None:
    """The zergling at the pool, 15.6 from the main and 17.7 from the inject queen."""
    game = spare_game()
    raid(game, BY_THE_POOL)
    for _ in range(ticks_for(game, 1.5)):
        assert tumors_sent(game.tick()[1]) == []
    assert behavior(game, "auto_creep").gave_way == 1


def test_in_a_fight_at_home_the_walk_home_is_an_attack_move() -> None:
    """She fights on the way: an attack-move to the same spot, sent once; done there as a
    walk. One walking with a MOVE when the fight starts is sent the attack-move once."""
    game = creep_game(queen(31, (61.0, 50.0), energy=3.0))  # 11 from the main
    raid(game)
    _, sent = game.tick()
    assert [(t, c.target_point) for t, c in sent_with(sent, ATTACK)] == [(31, (54.0, 50.0))]
    assert sent_with(sent, MOVE) == [] and sent_with(game.tick()[1], ATTACK) == []
    game.own[31] = queen(31, (54.5, 50.0), energy=3.0, orders=(order(ATTACK, (54.0, 50.0)),))
    game.tick()
    assert 31 not in game.copilot.manager.leases
    walking = creep_game(queen(31, (61.0, 50.0), energy=3.0))
    assert [t for t, _ in sent_with(walking.tick()[1], MOVE)] == [31]
    raid(walking)
    _, sent = walking.tick()
    assert [(t, c.target_point) for t, c in sent_with(sent, ATTACK)] == [(31, (54.0, 50.0))]
    assert sent_with(walking.tick()[1], ATTACK) == []
    creep: AutoCreep = behavior(walking, "auto_creep")
    assert creep.fight_walks == 1 and creep.home_trips == 1
    assert (
        "a fight at home held 0 queens' tumors, 1 walks home as an attack-move"
        in (creep.report()["line"])
    )


def test_give_way_off_and_remind() -> None:
    """give_way false: the tumor goes as before. remind: no "可以铺军毯" during the fight."""
    off = Game(
        config({"game": {"race": "zerg"}, "races": {"zerg": {"auto_creep": {"give_way": False}}}})
    )
    off.mineral_fields = {MINERAL: (44.0, 50.0)}
    off.add(hatchery(), pool(), queen(30, (53.0, 50.0)), queen(31, (48.0, 56.0)))
    creep = behavior(off, "auto_creep")
    creep.grid, creep.geo = FakeCreep([(HALL, 11.0)]), GEO
    raid(off)
    assert [tag for tag, _ in tumors_sent(off.tick()[1])] == [31]
    remind = creep_game(queen(31, (48.0, 56.0)))
    remind.chat = ["!creep remind"]
    raid(remind)
    for _ in range(3):
        remind.tick()
    assert ("可以铺军毯", False) not in remind.speaker.lines


# ------------------------------------------------------------ the build (Z45)

HATCH = NextStep("HATCHERY", None, 1.0, 300, 0, 0.0)  # "the third at 0:01", due now


def follow(game: Game, step: NextStep | None) -> Game:
    """The build's current step, as the pipeline gives auto_worker and auto_queens."""
    behavior(game, "auto_worker").build_step = lambda: step
    behavior(game, "auto_queens").build_step = lambda: step
    return game


def covered(minerals: int, step: NextStep | None, changes: dict[str, Any] | None = None) -> Game:
    """Two hatcheries, each with its inject queen: the two creep queens are missing."""
    game = zerg(changes)
    game.add(hatchery(1), hatchery(5, NATURAL), pool(), queen(30), queen(31, (72.0, 50.0)))
    game.minerals = minerals
    return follow(game, step)


def test_queens_leave_the_builds_step_its_minerals() -> None:
    """hgp, zvtbane 2026-11-27: the third hatchery due, auto_queens trained the build's later
    queens with its 300. While the step keeps its minerals from the drones (Z39), a queen only
    from the minerals above them; no "补女王" for it (the money is the build's)."""
    assert trained(covered(400, None).tick()[1]) == [1, 5]  # no build: as before
    game = covered(400, HATCH)
    for _ in range(5):
        assert trained(game.tick()[1]) == []  # 400 - 300 < 175
    queens = behavior(game, "auto_queens")
    assert not queens.tell.open and queens.tell.told == 0
    assert queens.yielded_s > 0.0 and queens.report()["yielded_s"] == round(queens.yielded_s, 1)
    assert len(trained(covered(500, HATCH).tick()[1])) == 1  # 500 - 300: one
    off = covered(400, HATCH, {"races": {"zerg": {"auto_queens": {"follow_build": False}}}})
    assert trained(off.tick()[1]) == [1, 5]


def test_queens_wait_for_the_step_as_the_drones_do() -> None:
    """The same rule as Z39's: not once the step is due build_yield_s (you are not following
    the build), not for a step waiting for its gas, not before its time; a step by supply once
    a queen would take the supply past it."""
    late = replace(HATCH, due_for_s=21.0)
    assert trained(covered(400, late).tick()[1]) == [1, 5]
    lair = NextStep("LAIR", None, 1.0, 150, 100, 0.0)  # no gas: you cannot start it
    assert trained(covered(400, lair).tick()[1]) == [1, 5]
    later = replace(HATCH, time_s=60.0)
    assert trained(covered(400, later).tick()[1]) == [1, 5]
    by_supply = NextStep("HATCHERY", 25, None, 300, 0, 0.0)  # 20 used: room for a queen
    assert trained(covered(400, by_supply).tick()[1]) == [1, 5]
    game = covered(400, replace(by_supply, supply=21))  # a queen takes it past 21
    assert trained(game.tick()[1]) == []


def test_queens_go_on_once_you_had_build_react_s_with_the_money() -> None:
    """Z39's build_react_s (6 s): the money is there and you did not start the step."""
    game = covered(400, HATCH)
    assert trained(game.tick()[1]) == []  # 400 there, the step's: 6 s from now
    for _ in range(ticks_for(game, 6.5)):
        if trained(game.tick()[1]):
            break
    else:
        raise AssertionError("no queen after build_react_s")


def test_the_builds_queen_is_saved_for() -> None:
    """zvpmacro 2026-11-27: the build's third queen (a creep queen) waited 32 s for 175
    minerals the drones kept taking, and the third hatchery behind it was late. The build's
    queen step is the copilot's (Z39 leaves it to auto_queens): saved for, the drones wait."""
    larva = [unit(t, "LARVA", (50.0 + 0.1 * i, 48.0)) for i, t in enumerate((10, 11, 12))]
    mining = (order(GATHER, target=MINERAL),)
    drones = [unit(100 + i, "DRONE", (46.0, 50.0), orders=mining) for i in range(12)]
    step = NextStep("QUEEN", 20, None, 175, 0, 0.0)  # 20 used: due
    game = covered(100, step)
    game.add(*larva, *drones)
    _, sent = game.tick()
    assert sent_with(sent, DRONE) == [] and trained(sent) == []
    game = covered(100, replace(step, supply=26))  # not due yet: the drones go first
    game.add(*larva, *drones)
    assert sent_with(game.tick()[1], DRONE)


def test_the_builds_queen_is_made_with_the_target_met() -> None:
    """The build asks for a queen beyond the target (2 + 2 here): one, and not a second while
    it trains (the step the copilot sees is a step old)."""
    game = covered(1000, NextStep("QUEEN", 20, None, 175, 0, 0.0))
    game.add(queen(32, (53.0, 51.0)), queen(33, (53.0, 52.0)))
    _, sent = game.tick()
    assert len(trained(sent)) == 1
    queens = behavior(game, "auto_queens")
    assert queens.for_build == 1 and queens.report()["for_build"] == 1
    for _ in range(5):
        assert trained(game.tick()[1]) == []


def test_the_pipeline_wires_auto_queens_to_the_build() -> None:
    game = zerg()
    queens = behavior(game, "auto_queens")
    assert queens.build_step is not None and queens.drones is behavior(game, "auto_worker")
    assert queens.next_step() is None  # no build in the tests' config
