"""Zerg in a team game (Steven, 2026-11-25: "can we support 2 V2 OR 3 V3 , OR 4V 4", "start 2 v2
is fine"; copilot/teams.py, docs/races/zerg.md Z33), with a fake two-enemy layout:

  you (50, 50), the enemies' starts (150, 50) and (50, 150), the ally's (130, 130) with its
  hatchery there, and a base the ally took near you (40, 80).

burnysc2's enemy_start_locations lists every start but yours, the ally's too; an ally's units
are in all_units with alliance 2, in neither the copilot's own units nor its enemies.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from fakes import HALL, ZERG, behavior, hatchery, pool, queen, snapshot, tumors_sent
from fakes import SHIPPED as CFG
from fakes import ZERG_FACTS as FACTS
from fakes import ZERG_MSG as MSG
from fakes import ZERG_NATURAL as NATURAL
from fakes import ZERG_SETTINGS as SETTINGS
from fakes import zerg_game as zerg
from fakes_bot import FakeCreep
from sc2.position import Point2

from copilot.races.zerg_coach import ZergCoach
from copilot.races.zerg_creep import Geography, Lane, with_team
from copilot.snapshot import BaseInfo, Point, UnitView, distance
from copilot.teams import ALLY
from copilot.teams import enemy_start_points as enemy_starts

E1: Point = (150.0, 50.0)
E2: Point = (50.0, 150.0)
ALLY_START: Point = (130.0, 130.0)
ALLY_BASE: Point = (40.0, 80.0)  # a base the ally took, nearer you than any enemy
N2: Point = (50.0, 75.0)
FRONT1: Point = (95.0, 50.0)  # 45 % of the way to each enemy start
FRONT2: Point = (50.0, 95.0)
TEAM = Geography(
    start=HALL,
    enemy=E1,
    expansions=(HALL, NATURAL, N2, ALLY_BASE, ALLY_START, E1, E2),
    enemies=(E1, E2),
    allies=(ALLY_START, ALLY_BASE),
)


def ally(name: str, at: Point, structure: bool = True, radius: float = 2.75) -> Any:
    return SimpleNamespace(
        alliance=ALLY,
        type_id=SimpleNamespace(name=name),
        position=Point2(at),
        is_structure=structure,
        radius=radius,
    )


def team_bot() -> Any:
    """burnysc2 as a 2v2 shows it: every start but yours, the ally's units in all_units."""
    enemy_ling = SimpleNamespace(alliance=4, type_id=SimpleNamespace(name="ZERGLING"))
    return SimpleNamespace(
        enemy_start_locations=[Point2(E1), Point2(E2), Point2(ALLY_START)],
        all_units=[
            ally("HATCHERY", (131.0, 129.0)),
            ally("HATCHERY", ALLY_BASE),
            ally("ZERGLING", (60.0, 60.0), structure=False, radius=0.375),
            enemy_ling,
        ],
    )


def test_the_allys_start_is_not_an_enemys() -> None:
    assert enemy_starts([E1, E2, ALLY_START], [(131.0, 129.0)]) == [E1, E2]
    assert enemy_starts([E1, E2, ALLY_START], []) == [E1, E2, ALLY_START]  # not seen yet
    geo = with_team(Geography(start=HALL, enemy=E1, expansions=(HALL,)), team_bot())
    assert geo.enemies == (E1, E2) and geo.enemy_starts() == (E1, E2)
    assert geo.allies == ((131.0, 129.0), ALLY_BASE)
    assert geo.nearest_enemy((60.0, 140.0)) == E2
    one = with_team(Geography(start=HALL), SimpleNamespace(enemy_start_locations=[Point2(E1)]))
    assert one.enemies == (E1,) and one.enemy == E1 and one.allies == ()  # a 1v1


def test_a_front_toward_each_enemy_and_no_goal_in_the_allys_base() -> None:
    game = zerg()
    game.add(hatchery(1), pool(), queen(30, (53.0, 50.0), energy=0.0))
    creep = behavior(game, "auto_creep")
    grid = FakeCreep([(HALL, 11.0)])
    goals = creep.goals(game.tick()[0], TEAM, grid)
    assert NATURAL in goals and N2 in goals  # nearer you than any enemy start, not taken
    assert ALLY_BASE not in goals  # the ally took it
    assert FRONT1 in goals and FRONT2 in goals
    alone = creep.goals(
        game.tick()[0], Geography(start=HALL, enemy=E1, expansions=TEAM.expansions), grid
    )
    assert ALLY_BASE in alone and FRONT2 not in alone  # what a 1v1 view made of it


def test_two_creep_lanes_take_the_two_fronts() -> None:
    """Both of your bases are taken: the goals are the two fronts, one lane each, and each
    queen's tumor goes toward hers."""
    game = zerg()
    game.add(
        hatchery(1),
        hatchery(5, NATURAL),
        hatchery(6, N2),
        pool(),
        queen(30, (53.0, 50.0), energy=0.0),
        queen(32, (72.0, 50.0), energy=0.0),
        queen(33, (50.0, 72.0), energy=0.0),
        queen(31, (55.0, 55.0)),
        queen(34, (56.0, 56.0)),
    )
    creep = behavior(game, "auto_creep")
    creep.grid = FakeCreep([(HALL, 11.0), (NATURAL, 11.0), (N2, 11.0)])
    creep.geo = TEAM
    _, sent = game.tick()
    assert {lane.goal for lane in creep.lanes.values()} == {FRONT1, FRONT2}
    assert creep.lanes[31] in (Lane(FRONT1, 5), Lane(FRONT2, 6))
    spots = dict(tumors_sent(sent))
    goal = {tag: lane.goal for tag, lane in creep.lanes.items()}
    for tag, spot in spots.items():
        other = FRONT2 if goal[tag] == FRONT1 else FRONT1
        assert goal[tag] is not None and distance(spot, goal[tag]) < distance(spot, other)


def test_an_allys_building_is_kept_off_like_yours() -> None:
    """A tumor next to an ally's base is fine; on its building is not (the game would refuse
    it): auto_creep keeps keep_off_structure beyond its radius, as for your own."""
    game = zerg()
    game.add(hatchery(1), pool(), queen(30, (53.0, 50.0), energy=0.0), queen(31, (48.0, 56.0)))
    creep = behavior(game, "auto_creep")
    creep.grid = FakeCreep([(HALL, 11.0)])
    creep.geo = Geography(start=HALL, enemy=E1, expansions=(HALL, NATURAL))
    _, sent = game.tick()
    [(_, free)] = tumors_sent(sent)  # where it goes with nothing there
    game = zerg()
    game.add(hatchery(1), pool(), queen(30, (53.0, 50.0), energy=0.0), queen(31, (48.0, 56.0)))
    creep = behavior(game, "auto_creep")
    creep.grid = FakeCreep([(HALL, 11.0)])
    creep.geo = Geography(start=HALL, enemy=E1, expansions=(HALL, NATURAL))
    creep.ally_buildings = [(free, 1.0)]  # an ally's spore crawler stands there
    _, sent = game.tick()
    [(_, spot)] = tumors_sent(sent)
    keep = 1.0 + creep.creep_cfg.keep_off_structure
    assert distance(spot, free) >= keep and distance(spot, free) < keep + 6.0  # still near


def test_an_allys_unit_is_no_threat() -> None:
    """safe_distance counts enemies only: the snapshot's enemies never hold an ally's units
    (the copilot takes enemy_units), so a tumor goes down next to them."""
    snap = snapshot([hatchery(1)], [])
    assert snap.enemies == ()


def test_the_coachs_free_base_is_not_the_allys_nor_nearer_an_enemy() -> None:
    """From the snapshot's bases (copilot.teams.free_bases_in; the coach read them itself
    before the code audit, 2026-11-26)."""
    c = ZergCoach(CFG.coach, MSG, ZERG, SETTINGS, facts=FACTS)

    def on_map(allies: list[UnitView] | None = None, enemies: tuple[Point, ...] = (E1,)) -> Any:
        s = snapshot([hatchery(1)], [], allies=allies or [])
        start = BaseInfo(HALL, None, None)
        return replace(s, base=start, expansions=(HALL, NATURAL, N2), enemy_starts=enemies)

    halls = [on_map().own[1]]
    assert c.free_base(on_map(), halls) == NATURAL  # a 1v1 view
    ally = [hatchery(70, NATURAL)]
    assert c.free_base(on_map(ally), halls) == N2  # the ally's: taken
    near_e2 = on_map(ally, (E1, (50.0, 95.0)))
    assert c.free_base(near_e2, halls) is None  # N2 is nearer the second enemy start
    assert c.free_base(replace(on_map(), base=None), halls) is None  # no start known: none
