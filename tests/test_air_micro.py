"""Flying units in kite, low_hp_retreat and auto_join (Steven, 2026-12-10, about battlecruisers
and other air units that fire on the move; deviations 240-242), and copilot/micro/air.py.

No SC2: units by hand with the game data's numbers (scenario air_moving, 2026-12-10: phoenix
air 5 and 5.95 a second, mutalisk 3 and 5.6, viking air 9 and 3.85, banshee ground 6 and 3.85,
battlecruiser 6 both, burnysc2's, and 2.62; a void ray has no weapon in the data)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from fakes import config, lease, ling, snapshot, unit

from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE, Command
from copilot.micro.air import Air
from copilot.micro.behaviors.auto_join import AutoJoin
from copilot.micro.behaviors.kite import Kite
from copilot.micro.behaviors.low_hp_retreat import LowHpRetreat
from copilot.snapshot import Point, Snapshot, UnitView, distance

CFG = config()
ATTACK = ATTACK_ATTACK


def flyer(tag: int, name: str, pos: Point, **kw: Any) -> UnitView:
    return unit(tag, name, pos=pos, is_flying=True, **kw)


def phoenix(tag: int, pos: Point, cooldown: float = 0.0, **kw: Any) -> UnitView:
    values = {"air_range": 5.0, "speed": 5.95, "radius": 0.75, "health_max": 120.0, **kw}
    return flyer(tag, "PHOENIX", pos, weapon_cooldown=cooldown, **values)


def muta(tag: int, pos: Point, hp: float = 1.0) -> UnitView:
    values = {"ground_range": 3.0, "air_range": 3.0, "speed": 5.6, "radius": 0.5}
    return flyer(tag, "MUTALISK", pos, health_percentage=hp, health_max=120.0, **values)


def viking(tag: int, pos: Point, cooldown: float = 0.0, **kw: Any) -> UnitView:
    values = {"air_range": 9.0, "speed": 3.85, "radius": 0.75, "health_max": 135.0, **kw}
    return flyer(tag, "VIKINGFIGHTER", pos, weapon_cooldown=cooldown, **values)


def bc(tag: int, pos: Point, **kw: Any) -> UnitView:
    values = {"ground_range": 6.0, "air_range": 6.0, "speed": 2.62, "radius": 1.25, **kw}
    return flyer(tag, "BATTLECRUISER", pos, health_max=550.0, **values)


def banshee(tag: int, pos: Point, cooldown: float = 0.0, **kw: Any) -> UnitView:
    values = {"ground_range": 6.0, "speed": 3.85, "radius": 0.75, "health_max": 140.0, **kw}
    return flyer(tag, "BANSHEE", pos, weapon_cooldown=cooldown, **values)


def marine(tag: int, pos: Point, **kw: Any) -> UnitView:
    values = {"ground_range": 5.0, "air_range": 5.0, "speed": 3.15, "health_max": 45.0, **kw}
    return unit(tag, "MARINE", pos=pos, **values)


def turret(tag: int, pos: Point) -> UnitView:
    return unit(tag, "MISSILETURRET", pos=pos, is_structure=True, air_range=7.0, radius=1.0)


def voidray(tag: int, pos: Point, **kw: Any) -> UnitView:
    return flyer(tag, "VOIDRAY", pos, weapon_cooldown=-1.0, radius=1.0, health_max=150.0, **kw)


class Border:
    """A playable area from (x0, y0) to (x1, y1) (GridTerrain.in_playable's stand-in)."""

    def __init__(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.box = (x0, y0, x1, y1)

    def is_pathable(self, p: Point) -> bool:
        return False  # a flyer needs no pathing: nothing of the air code may ask

    def in_playable(self, p: Point, margin: float = 0.0) -> bool:
        x0, y0, x1, y1 = self.box
        return x0 + margin <= p[0] <= x1 - margin and y0 + margin <= p[1] <= y1 - margin


def structures(snap: Snapshot, *seen: UnitView) -> Snapshot:
    return replace(snap, enemy_structures=tuple(seen))


# ---------------------------------------------------------------- copilot/micro/air.py


def test_ranges_come_from_the_data_or_the_table() -> None:
    air = Air.of_config(CFG.threats)
    ray = voidray(1, (50.0, 50.0))
    assert (air.ground(ray), air.air(ray)) == (6.0, 6.0)  # threats.weapon_ranges (待核实)
    assert (air.ground(marine(2, (0, 0))), air.air(marine(2, (0, 0)))) == (5.0, 5.0)
    v = viking(3, (0.0, 0.0))
    assert air.against(v, muta(4, (1.0, 1.0))) == 9.0
    assert air.against(v, marine(5, (1.0, 1.0))) == 0.0  # a viking cannot shoot ground
    assert not air.armed(unit(6, "MEDIVAC", is_flying=True))
    assert not Air().armed(ray)  # no table: no weapon


def test_anti_air_is_units_and_structures_that_shoot_air() -> None:
    air = Air.of_config(CFG.threats)
    bunker = unit(20, "BUNKER", pos=(60.0, 60.0), is_structure=True)
    spine = unit(21, "SPINECRAWLER", pos=(61.0, 61.0), is_structure=True, ground_range=7.0)
    snap = snapshot(
        [viking(1, (50.0, 50.0))],
        [marine(10, (55.0, 50.0)), ling(11, (56.0, 50.0))],
        enemy_defense=[bunker, spine],
    )
    snap = structures(snap, turret(22, (40.0, 40.0)), spine, bunker)
    assert sorted(a.tag for a in air.anti_air(snap)) == [10, 20, 22]


def test_a_flight_enters_no_anti_air_reach_and_stays_on_the_map() -> None:
    air = Air.of_config(CFG.threats)
    me = viking(1, (50.0, 50.0))
    snap = structures(snapshot([me], []), turret(30, (56.0, 50.0)))
    assert not air.clear(me, (55.0, 50.0), snap, 1.0)  # into the turret's 7
    assert not air.clear(me, (56.0, 58.5), snap, 1.0)  # past it: the middle of the line is in
    assert air.clear(me, (40.0, 50.0), snap, 1.0)  # away
    in_reach = viking(2, (60.0, 50.0))  # already in its reach: farther is fine, closer not
    assert air.clear(in_reach, (63.0, 50.0), snap, 1.0)
    assert not air.clear(in_reach, (58.0, 50.0), snap, 1.0)
    walled = replace(snap, terrain=Border(0.0, 0.0, 52.0, 100.0))
    beyond = replace(snap, terrain=Border(45.0, 0.0, 99.0, 99.0))
    assert not air.clear(me, (40.0, 50.0), beyond, 1.0)  # off the playable area
    spot = air.fly_point(me, (1.0, 0.0), 3.0, walled, 1.0)  # east: the border and the turret
    assert spot is not None and spot[0] < 50.5 + 1e-9  # turned away from both


# ---------------------------------------------------------------- kite (deviation 240)


def kite(**changes: Any) -> Kite:
    cfg = config({"behaviors": {"kite": changes}}) if changes else CFG
    return Kite(cfg.behaviors.kite, cfg.threats)


def kite_lease(tag: int) -> Any:
    return lease("kite", tag, priority=45, max_loops=268, restore="prior")


def test_phoenixes_kite_mutalisks_vikings_a_battlecruiser() -> None:
    k = kite()
    p = phoenix(1, (50.0, 50.0))
    s = snapshot([p], [muta(10, (57.0, 50.0))])
    assert k.eligible(p, s) and k.can_kite(p, s.enemies[0], s)  # 5 vs 3, 5.95 vs 5.6
    (request,) = k.find_triggers(s)
    assert request.tag == 1 and "MUTALISK range 3 vs 5" in request.reason
    v = viking(2, (50.0, 50.0))
    s = snapshot([v], [bc(11, (60.0, 50.0))])
    assert k.can_kite(v, s.enemies[0], s)  # 9 vs 6, 3.85 vs 2.62
    assert [r.tag for r in k.find_triggers(s)] == [2]
    # a viking cannot shoot the marines that shoot it: no kite; a battlecruiser (6) does not
    # kite marines (5): they are faster
    s = snapshot([v], [marine(12, (55.0, 50.0))])
    assert not k.can_kite(v, s.enemies[0], s) and k.find_triggers(s) == []
    big = bc(3, (50.0, 50.0), weapon_cooldown=0.0)
    s = snapshot([big], [marine(12, (55.0, 50.0))])
    assert not k.can_kite(big, s.enemies[0], s)


def test_a_flyer_that_fires_on_the_move_backs_off_whatever_its_cooldown() -> None:
    """air_moving 2026-12-10: a phoenix and a battlecruiser hit their target on a MOVE. Pressed,
    a phoenix keeps backing off, weapon ready or not; a viking stops to fire as ground units do."""
    k = kite()
    mutas = [muta(10, (53.5, 50.0)), muta(11, (54.0, 51.0), hp=0.3)]
    ready = phoenix(1, (50.0, 50.0), cooldown=0.0)
    command = k.step(ready, kite_lease(1), snapshot([ready], mutas))
    assert command is not None and command.ability_id == MOVE_MOVE
    assert command.target_point is not None and command.target_point[0] < 50.0
    calm = [muta(10, (56.0, 50.0)), muta(11, (56.0, 50.8), hp=0.3)]  # 4.75 apart: in range
    command = k.step(ready, kite_lease(1), snapshot([ready], calm))
    assert command == Command(ATTACK, target_tag=11)  # not pressed: the weakest
    v = viking(2, (50.0, 50.0), cooldown=0.0)
    near = [bc(12, (55.0, 50.0))]
    assert k.step(v, kite_lease(2), snapshot([v], near)) == Command(ATTACK, target_tag=12)
    cooling = viking(2, (50.0, 50.0), cooldown=20.0)
    command = k.step(cooling, kite_lease(2), snapshot([cooling], near))
    assert command is not None and command.ability_id == MOVE_MOVE
    moving = kite(air_fire_moving=[])
    command = moving.step(ready, kite_lease(1), snapshot([ready], mutas))
    assert command is not None and command.ability_id == ATTACK  # as a viking without the list


def test_a_flyer_attacks_only_what_its_weapon_hits() -> None:
    k = kite()
    b = banshee(1, (50.0, 50.0))
    overlord = flyer(20, "OVERLORD", (53.0, 50.0), health_percentage=0.1, radius=1.0)
    marines = [marine(10, (54.0, 50.0)), marine(11, (54.0, 51.0), health_percentage=0.5)]
    s = snapshot([b], [overlord, *marines])
    assert k.can_kite(b, marines[0], s)  # 6 vs 5, 3.85 vs 3.15
    assert k.target_in_range(b, s) is marines[1]  # not the overlord, weaker as it is
    v = viking(2, (50.0, 50.0))
    s = snapshot([v], [bc(12, (58.0, 50.0)), ling(13, (52.0, 50.0), hp=0.1)])
    assert k.target_in_range(v, s) is s.enemies[0]


def test_a_flyer_steps_back_on_the_map_and_off_anti_air() -> None:
    k = kite()
    me = viking(1, (50.0, 50.0), cooldown=20.0)
    s = snapshot([me], [bc(10, (56.0, 50.0))])
    back = k.back_point(me, list(s.enemies), s)
    assert back is not None and back[0] < 50.0  # straight west
    s = structures(s, turret(30, (40.0, 50.0)))  # a turret west of it, out of its reach
    back = k.back_point(me, list(s.enemies), s)
    assert back is not None and distance(back, (40.0, 50.0)) > 7.0 + 1.0 + 0.75 + 1.0
    walled = replace(snapshot([me], [bc(10, (56.0, 50.0))]), terrain=Border(48.0, 0.0, 99.0, 99.0))
    back = k.back_point(me, list(walled.enemies), walled)
    assert back is not None and back[0] >= 48.0 + 1.5  # the map's edge: turned along it


def test_a_flyer_follows_up_but_not_into_anti_air() -> None:
    k = kite()
    me = phoenix(1, (50.0, 50.0), cooldown=0.0)
    away = snapshot([me], [muta(10, (57.5, 50.0))])  # 6.25 edge to edge: out of range, chase
    assert k.step(me, kite_lease(1), away) == Command(ATTACK, target_tag=10)
    guarded = structures(away, turret(30, (61.0, 50.0)))  # the mutalisk in its 7
    assert k.step(me, kite_lease(1), guarded) is None


def test_flyers_kite_leaves_alone() -> None:
    k = kite()
    mutas = [muta(10, (55.0, 50.0))]
    for u in (
        voidray(1, (50.0, 50.0)),  # no weapon in the data: no cooldown
        replace(phoenix(1, (50.0, 50.0)), type_name="ORACLE"),
        replace(phoenix(1, (50.0, 50.0)), type_name="BROODLORD"),
        replace(phoenix(1, (50.0, 50.0)), type_name="LIBERATORAG"),
    ):
        assert not k.eligible(u, snapshot([u], mutas))
    off = kite(air=False)
    p = phoenix(1, (50.0, 50.0))
    assert not off.eligible(p, snapshot([p], mutas))


# ---------------------------------------------------------------- low_hp_retreat (241)


def retreat(**changes: Any) -> LowHpRetreat:
    cfg = config({"behaviors": {"low_hp_retreat": changes}}) if changes else CFG
    return LowHpRetreat(cfg.behaviors.low_hp_retreat, cfg.threats)


def hurt_viking(pos: Point = (50.0, 50.0)) -> UnitView:
    return viking(1, pos, health_percentage=0.2)


def test_a_hurt_flyer_pulls_back_from_anti_air() -> None:
    r = retreat()
    me = hurt_viking()
    assert [x.tag for x in r.find_triggers(snapshot([me], [viking(10, (58.0, 50.0))]))] == [1]
    assert r.find_triggers(snapshot([me], [ling(11, (51.0, 50.0))])) == []  # nothing shoots up
    assert r.find_triggers(snapshot([viking(1, (50.0, 50.0))], [viking(10, (58.0, 50.0))])) == []
    reach = snapshot([me], [marine(12, (57.0, 50.0))])  # 5 + 1 from it: within
    assert [x.tag for x in r.find_triggers(reach)] == [1]
    turret_only = structures(snapshot([me], []), turret(30, (58.0, 50.0)))
    assert [x.tag for x in r.find_triggers(turret_only)] == [1]


def test_a_hurt_flyer_flies_behind_the_army_home_or_straight_away() -> None:
    r = retreat()
    me = hurt_viking()
    army = [marine(2, (44.0, 50.0)), marine(3, (44.0, 51.0))]
    enemy = viking(10, (58.0, 50.0))
    command = r.step(me, lease("low_hp_retreat"), snapshot([me, *army], [enemy]))
    assert command is not None and command.target_point is not None
    assert command.target_point[0] < 44.0  # behind the army, away from the enemy
    cc = unit(5, "COMMANDCENTER", pos=(50.0, 30.0), is_structure=True, radius=2.75)
    guarded = structures(snapshot([me, *army, cc], [enemy]), turret(30, (40.0, 50.0)))
    command = r.step(me, lease("low_hp_retreat"), guarded)
    assert command is not None and command.target_point == (
        50.0,
        30.0,
    )  # home: the army's way is guarded
    alone = snapshot([me], [enemy])
    command = r.step(me, lease("low_hp_retreat"), alone)
    assert command is not None and command.target_point is not None
    assert command.target_point[0] < 50.0 and distance(command.target_point, me.position) == 4.0
    assert r.done(me, lease("low_hp_retreat"), snapshot([me], [viking(10, (64.0, 50.0))]))
    assert not r.done(me, lease("low_hp_retreat"), alone)


def test_which_flyers_pull_back() -> None:
    r = retreat()
    enemy = [viking(10, (56.0, 50.0))]
    for u in (
        replace(voidray(1, (50.0, 50.0)), health_percentage=0.2),  # weapon_ranges
        unit(
            1,
            "BATTLECRUISER",
            pos=(50.0, 50.0),
            is_flying=True,
            ground_range=6.0,
            air_range=6.0,
            health_percentage=0.2,
        ),
    ):
        assert r.eligible(u, snapshot([u], enemy))
    for u in (
        replace(hurt_viking(), type_name="LIBERATORAG"),
        unit(1, "MEDIVAC", pos=(50.0, 50.0), is_flying=True, health_percentage=0.2),
    ):
        assert not r.eligible(u, snapshot([u], enemy))
    assert not retreat(air=False).eligible(hurt_viking(), snapshot([hurt_viking()], enemy))


# ---------------------------------------------------------------- auto_join (242)


VALUES = {"MARINE": 50.0, "ZERGLING": 25.0, "MUTALISK": 200.0, "VIKINGFIGHTER": 225.0}
VALUES |= {"BATTLECRUISER": 700.0, "BANSHEE": 250.0, "ROACH": 100.0}


def joiner(**changes: Any) -> AutoJoin:
    cfg = config({"behaviors": {"auto_join": changes}}) if changes else CFG
    join = AutoJoin(cfg.behaviors.auto_join, cfg.threats)
    join.value_of = VALUES.get
    return join


def tags(join: AutoJoin, snap: Snapshot) -> set[int]:
    return {r.tag for r in join.find_triggers(snap)}


def test_an_idle_flyer_joins_a_fight_it_can_shoot_into() -> None:
    front = marine(90, (58.0, 50.0))
    v = viking(1, (50.0, 50.0))
    snap = snapshot([front, v], [muta(900, (60.0, 50.0))])
    join = joiner()
    assert tags(join, snap) == {90, 1}
    assert join.step(v, lease("auto_join", 1), snap) == Command.attack_move_to((60.0, 50.0))
    assert join.stats["air"] == 1 and "flyers sent 1 times" in join.report()["line"]
    lings = snapshot([front, v], [ling(900, (60.0, 50.0))])
    assert tags(joiner(), lings) == {90}  # a viking cannot shoot zerglings
    b = banshee(2, (50.0, 50.0))
    assert tags(joiner(), snapshot([front, b], [ling(900, (60.0, 50.0))])) == {90, 2}
    assert tags(joiner(air=False), snapshot([front, b], [ling(900, (60.0, 50.0))])) == {90}


def test_flyers_without_a_weapon_or_in_skip_types_never_join() -> None:
    front = marine(90, (58.0, 50.0))
    idle = [
        flyer(1, "MEDIVAC", (50.0, 50.0)),
        flyer(2, "OVERSEER", (50.0, 51.0)),
        flyer(3, "WARPPRISM", (50.0, 52.0)),
        flyer(4, "ORACLE", (50.0, 53.0), ground_range=4.0),  # its beam needs switching on
        flyer(5, "OBSERVER", (50.0, 54.0)),
    ]
    snap = snapshot([front, *idle], [ling(900, (60.0, 50.0))])
    assert tags(joiner(), snap) == {90}
    ray = voidray(6, (50.0, 55.0))  # no weapon in the data: weapon_ranges
    assert tags(joiner(), snapshot([front, ray], [ling(900, (60.0, 50.0))])) == {90, 6}


def test_enemy_flyers_that_shoot_only_air_are_a_fight_for_our_flyers() -> None:
    """Enemy vikings at our battlecruiser: no fight for the ground units (they shoot no ground),
    but our idle vikings join it."""
    ours = [bc(90, (58.0, 50.0)), viking(1, (50.0, 50.0)), marine(2, (50.0, 52.0))]
    snap = snapshot(ours, [viking(900, (62.0, 50.0)), viking(901, (62.0, 51.0))])
    join = joiner()
    assert join.fighting_enemies(snap) == [] and len(join.air_fights(snap)) == 2
    assert tags(join, snap) == {90, 1}


def test_a_flyer_keeps_out_of_anti_air_that_outranges_it_unless_winning() -> None:
    """A banshee (6) and a missile turret (7): kept out of a fight in between (the marine and
    the banshee, 300, against four roaches, 400); it goes into one it weighs even or winning,
    and into one in between without the turret."""
    front = marine(90, (58.0, 50.0))
    b = banshee(1, (50.0, 50.0))
    roaches = [unit(900 + i, "ROACH", pos=(60.0, 49.0 + i), ground_range=4.0) for i in range(4)]
    between = structures(snapshot([front, b], roaches), turret(30, (63.0, 50.0)))
    join = joiner()
    assert tags(join, between) == {90}
    assert join.odds[0].state == "between" and join.odds[0].ours == 300.0
    assert join.stats["outranged"] == 1 and "1 kept off anti-air" in join.report()["line"]
    assert tags(joiner(), snapshot([front, b], roaches)) == {90, 1}  # no turret: it goes
    one = structures(snapshot([front, b], roaches[:1]), turret(30, (63.0, 50.0)))
    assert tags(joiner(), one) == {90, 1}  # 300 vs 100: winning, it goes


def test_flyers_count_in_the_weighing_when_they_can_shoot_the_other_side() -> None:
    join = joiner()
    ours = [marine(90, (58.0, 50.0)), viking(1, (50.0, 50.0))]
    join.weigh(snapshot(ours, [muta(900, (60.0, 50.0))]))
    assert join.odds[0].ours == 50.0 + 225.0 and join.odds[0].theirs == 200.0
    join = joiner()
    join.weigh(snapshot(ours, [ling(900, (60.0, 50.0))]))
    assert join.odds[0].ours == 50.0  # the viking cannot shoot a zergling: it does not count
    join = joiner()
    flown = [bc(90, (58.0, 50.0), orders=())]
    join.weigh(snapshot(flown, [marine(900, (60.0, 50.0)), viking(901, (61.0, 50.0))]))
    assert join.odds[0].theirs == 50.0 + 225.0  # their viking shoots our battlecruiser
    join = joiner()
    join.weigh(
        snapshot([marine(90, (58.0, 50.0))], [marine(900, (60.0, 50.0)), viking(901, (61.0, 50.0))])
    )
    assert join.odds[0].theirs == 50.0  # nothing of ours there for it to shoot: as before


# ---------------------------------------------------------------- a battlecruiser's orders (243)


def test_a_battlecruisers_own_orders_read_as_the_usual_ones() -> None:
    """scenario air_micro 2026-12-10: a battlecruiser sent MOVE_MOVE showed MOVE_BATTLECRUISER in
    its orders, and signal B ended its retreat as a take-back. Rule 3: the ids are burnysc2's,
    and each pair shares its generic ability in the game data."""
    from sc2.dicts.generic_redirect_abilities import GENERIC_REDIRECT_ABILITIES
    from sc2.ids.ability_id import AbilityId

    from copilot.snapshot import ORDER_ALIASES, _raw_orders

    for own, usual in ORDER_ALIASES.items():
        a, b = AbilityId(own), AbilityId(usual)
        assert a.name.endswith("_BATTLECRUISER")
        assert GENERIC_REDIRECT_ABILITIES[a] == GENERIC_REDIRECT_ABILITIES[b]

    class Order:
        ability_id = AbilityId.MOVE_BATTLECRUISER.value
        target_unit_tag = 0

        def HasField(self, name: str) -> bool:
            return False

    (view,) = _raw_orders([Order()])
    assert view.ability_id == MOVE_MOVE
