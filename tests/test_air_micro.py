"""Flying units in kite, low_hp_retreat and auto_join (Steven, 2026-12-10, about battlecruisers
and other air units that fire on the move; deviations 240-242), and copilot/micro/air.py.

No SC2: units by hand with the game data's numbers (scenario air_moving, 2026-12-10: phoenix
air 5 and 5.95 a second, mutalisk 3 and 5.6, viking air 9 and 3.85, banshee ground 6 and 3.85,
battlecruiser 6 both, burnysc2's, and 2.62; a void ray has no weapon in the data)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from fakes import Game, config, lease, ling, order, snapshot, unit

from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE, Command
from copilot.micro.air import Air
from copilot.micro.base import Services
from copilot.micro.behaviors.air_focus import AirFocus
from copilot.micro.behaviors.auto_join import AutoJoin
from copilot.micro.behaviors.kite import Kite
from copilot.micro.behaviors.low_hp_retreat import LowHpRetreat
from copilot.micro.registry import BEHAVIOR_IDS
from copilot.snapshot import ObservedCommand, OrderView, Point, Snapshot, UnitView, distance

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


# ---------------------------------------------------------------- kite: carriers (301)


def carrier(tag: int, pos: Point, **kw: Any) -> UnitView:
    """No weapon in the data (UnitView: ranges 0, cooldown -1); threats.weapon_ranges 8/8."""
    values = {"radius": 1.25, "health_max": 300.0, "speed": 2.62, **kw}
    return flyer(tag, "CARRIER", pos, weapon_cooldown=-1.0, **values)


def interceptor(tag: int, pos: Point) -> UnitView:
    return flyer(tag, "INTERCEPTOR", pos, radius=0.25)


def queen(tag: int, pos: Point) -> UnitView:
    """Off creep: slower than a carrier (1.31), air range 7."""
    values = {"ground_range": 5.0, "air_range": 7.0, "speed": 1.31, "radius": 0.875}
    return unit(tag, "QUEEN", pos=pos, health_max=175.0, **values)


def hydra(tag: int, pos: Point) -> UnitView:
    """Faster than a carrier (3.15), air range 5."""
    values = {"ground_range": 5.0, "air_range": 5.0, "speed": 3.15, "radius": 0.625}
    return unit(tag, "HYDRALISK", pos=pos, health_max=90.0, **values)


def ultra(tag: int, pos: Point) -> UnitView:
    values = {"ground_range": 1.0, "speed": 4.13, "radius": 1.0}
    return unit(tag, "ULTRALISK", pos=pos, health_max=500.0, **values)


def launch(k: Kite, s: Snapshot) -> Snapshot:
    """The steps before `s` for carrier_launch_s (2 s, every 2 loops): the carrier launched."""
    for loop in range(s.loop - 46, s.loop, 2):
        k.find_triggers(replace(s, loop=loop))
    return s


def test_a_carrier_with_interceptors_out_backs_off_slower_anti_air() -> None:
    """Deviation 301: interceptors out, an enemy to shoot within the leash (14), a queen (off
    creep: slower) within its air range 7 + carrier_margin 1 (edge to edge): a step back."""
    k = kite()
    c = carrier(1, (50.0, 50.0))
    out = [interceptor(2, (55.0, 50.0))]
    s = snapshot([c, *out], [queen(10, (58.0, 50.0))], loop=1000)  # edge 5.875 < 8
    (request,) = k.find_triggers(launch(k, s))
    assert request.tag == 1 and "QUEEN air range 7" in request.reason
    command = k.step(c, kite_lease(1), s)
    assert command is not None and command.ability_id == MOVE_MOVE
    assert command.target_point is not None and command.target_point[0] < 50.0
    assert not k.done(c, kite_lease(1), s)
    # far enough (edge 8.375: beyond 7 + 1) it stays: no command, the interceptors fight on
    far = snapshot([c, *out], [queen(10, (60.5, 50.0))])
    assert k.find_triggers(far) == [] and k.step(c, kite_lease(1), far) is None
    assert not k.done(c, kite_lease(1), far)  # within 7 + 1 + carrier_release 2
    gone = snapshot([c, *out], [queen(10, (62.5, 50.0))])  # edge 10.375: released
    assert k.done(c, kite_lease(1), gone)


def test_a_carrier_launches_first() -> None:
    """Scenario carrier_kite: it launches one interceptor every 6 loops, and a MOVE stops the
    launching (taken at the first one out it had one out). So it backs off only after its
    interceptors have been out, an enemy within its range, for carrier_launch_s (45 loops); a
    break of more than 8 loops starts that over."""
    k = kite()
    c = carrier(1, (50.0, 50.0))
    out = [interceptor(2, (55.0, 50.0))]
    s = snapshot([c, *out], [queen(10, (58.0, 50.0))], loop=1000)

    def at(loop: int) -> list[int]:
        return [r.tag for r in k.find_triggers(replace(s, loop=loop))]

    assert all(at(loop) == [] for loop in range(1000, 1044, 2))  # 1000-1042: launching
    assert at(1054) == []  # 12 loops unseen: a break, over again from 1054
    assert all(at(loop) == [] for loop in range(1056, 1099, 2))  # up to 44 loops
    assert at(1100) == [1]  # 46 loops: launched
    alone = snapshot([c], [queen(10, (58.0, 50.0))], loop=1102)  # they came back
    assert k.find_triggers(alone) == [] and 1 not in k.launching


def test_a_carrier_stands_against_faster_anti_air() -> None:
    """Steven, 2026-12-15: "只躲比它慢的防空" (scenario carrier_kite: four hydralisks, 3.15 to
    its 2.62, caught it as it backed off). A faster one near: no lease; one coming near ends
    it."""
    k = kite()
    c = carrier(1, (50.0, 50.0))
    out = [interceptor(2, (55.0, 50.0))]
    fast = snapshot([c, *out], [hydra(10, (56.0, 50.0))], loop=1000)
    assert k.find_triggers(launch(k, fast)) == []
    both = snapshot([c, *out], [queen(10, (58.0, 50.0)), hydra(11, (57.0, 52.0))], loop=2000)
    assert k.find_triggers(launch(k, both)) == [] and k.step(c, kite_lease(1), both) is None
    assert k.done(c, kite_lease(1), both)


def test_a_carrier_never_steps_beyond_its_leash() -> None:
    """The step ends within carrier_leash - carrier_leash_margin of the nearest enemy it can
    shoot; none does: no step."""
    c = carrier(1, (50.0, 50.0))
    out = [interceptor(2, (55.0, 50.0))]
    s = snapshot([c, *out], [queen(10, (58.0, 50.0))])  # 8 east: the one to shoot, pressing
    command = kite().step(c, kite_lease(1), s)  # the leash 14 (13): straight back, 10.5 from it
    assert command is not None and command.target_point is not None
    assert 10.0 <= distance(command.target_point, (58.0, 50.0)) <= 13.0
    short = kite(carrier_leash=10.0)  # 9 at most: not straight back, a step aside
    command = short.step(c, kite_lease(1), s)
    assert command is not None and command.target_point is not None
    assert 7.75 <= distance(command.target_point, (58.0, 50.0)) <= 9.0
    shorter = kite(carrier_leash=8.5)  # 7.5: no step ends there without going closer
    assert shorter.step(c, kite_lease(1), s) is None


def test_a_carrier_is_left_alone_without_interceptors_out_or_switched_off() -> None:
    k = kite()
    c = carrier(1, (50.0, 50.0))
    near = [queen(10, (58.0, 50.0))]
    assert k.find_triggers(launch(k, snapshot([c], near, loop=1000))) == []  # none out
    docked = [interceptor(2, (70.0, 50.0))]  # another carrier's, beyond the leash
    assert k.find_triggers(launch(k, snapshot([c, *docked], near, loop=2000))) == []
    out = [interceptor(2, (55.0, 50.0))]
    assert k.done(c, kite_lease(1), snapshot([c], near))  # they came back: done
    off = kite(carrier=False)
    assert off.find_triggers(launch(off, snapshot([c, *out], near, loop=3000))) == []
    # no anti-air: an ultralisk cannot shoot it
    assert (
        k.find_triggers(launch(k, snapshot([c, *out], [ultra(10, (54.0, 50.0))], loop=4000))) == []
    )
    # a missile turret is anti-air too (air range 7), and never faster
    s = snapshot([c, *out], [ultra(10, (60.0, 50.0))], loop=5000)
    s = structures(s, turret(30, (57.0, 50.0)))
    assert [r.tag for r in k.find_triggers(launch(k, s))] == [1]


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


def test_a_hurt_carrier_pulls_back_too() -> None:
    """Steven, 2026-12-15: "航母本体受伤害...超过一定的比例，就要撤退". low_hp_retreat already
    takes a carrier (its range from threats.weapon_ranges): shields and hull below
    hp_threshold (0.35) of the 300 hull, 105, with anti-air in reach."""  # noqa: RUF002 (his words)
    r = retreat()
    near = structures(
        snapshot([carrier(1, (50.0, 50.0), health_percentage=0.3)], []), turret(30, (58.0, 50.0))
    )
    (request,) = r.find_triggers(near)
    assert request.tag == 1 and "MISSILETURRET in range" in request.reason
    shields_up = carrier(1, (50.0, 50.0), health_percentage=0.3, shield=150.0, shield_max=150.0)
    assert r.find_triggers(structures(snapshot([shields_up], []), turret(30, (58.0, 50.0)))) == []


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


# ---------------------------------------------------------------- air_focus (deviation 306)


def focus(**changes: Any) -> AirFocus:
    cfg = config({"behaviors": {"air_focus": changes}}) if changes else CFG
    return AirFocus(cfg.behaviors.air_focus, cfg.threats)


def amove(point: Point = (80.0, 50.0)) -> tuple[OrderView, ...]:
    return (order(ATTACK, point=point),)


def zealot(tag: int, pos: Point, **kw: Any) -> UnitView:
    values = {"ground_range": 0.1, "speed": 3.15, "health_max": 100.0, **kw}
    return unit(tag, "ZEALOT", pos=pos, **values)


def test_an_air_army_on_an_amove_shoots_anti_air_first() -> None:
    """Steven, 2026-12-15: "我觉得如果我们都是空军的话，那我们应该优先打那些能防空的单位啊", then
    "新行为：全空军时自动点防空". Two carriers a-moved: past the zealot in front (no anti-air,
    the least life), the marine with the least life left in range; kept while in range."""  # noqa: RUF002 (his words)
    f = focus()
    ours = [carrier(1, (50.0, 50.0), orders=amove()), carrier(2, (50.0, 53.0), orders=amove())]
    front = zealot(10, (54.0, 50.0), health_percentage=0.2)
    weak, strong = marine(11, (58.0, 51.0), health_percentage=0.5), marine(12, (57.0, 52.0))
    snap = snapshot(ours, [front, weak, strong])
    assert [r.tag for r in f.find_triggers(snap)] == [1, 2]
    assert f.step(ours[0], lease("air_focus", 1), snap) == Command(ATTACK, target_tag=11)
    weaker = replace(strong, health_percentage=0.1)
    kept = snapshot(ours, [front, weak, weaker])
    assert f.step(ours[0], lease("air_focus", 1), kept) == Command(ATTACK, target_tag=11)
    assert not f.done(ours[0], lease("air_focus", 1), kept)
    gone = snapshot(ours, [front, weaker])  # the first one died: the next
    assert f.step(ours[0], lease("air_focus", 1), gone) == Command(ATTACK, target_tag=12)
    assert f.done(ours[0], lease("air_focus", 1), snapshot(ours, [front]))  # none left
    spore = unit(20, "SPORECRAWLER", pos=(57.0, 50.0), is_structure=True, air_range=7.0)
    hit = f.step(ours[0], lease("air_focus", 1), structures(snapshot(ours, [front]), spore))
    assert hit == Command(ATTACK, target_tag=20)  # an anti-air structure counts too


def test_a_carrier_building_interceptors_keeps_the_help_and_gets_your_amove_back() -> None:
    """Deviation 362: a carrier building interceptors shows the build (1042) first, the order it
    was given after it, all through the copilot's attack. Signal B took the build for your
    take-back (runs/20261216-194747: 68 times in one game), and the restore gave the build back
    (NotSupported: 10 s left alone; scenario armed_first, 2026-12-15). The whole pipeline: the
    lease runs on while it builds, and your a-move comes back when the marine is gone."""
    behaviors = {b: {"enabled": b == "air_focus"} for b in BEHAVIOR_IDS}
    game = Game(config({"game": {"race": "protoss"}, "behaviors": behaviors}), micro_only=True)
    build = order(1042)

    def building() -> None:  # beside whatever it was told: the Game gives a command alone
        for tag, u in game.own.items():
            if u.orders[:1] != (build,):
                game.own[tag] = replace(u, orders=(build, *u.orders))

    game.add(carrier(1, (50.0, 50.0)))
    game.add_enemy(marine(11, (58.0, 51.0)))
    game.human_command(ATTACK, [1], (80.0, 50.0))  # your a-move
    leases = game.copilot.manager.leases
    for _ in range(8):  # min_human_quiet_ms after your a-move
        building()
        game.tick()
    assert 1 in leases
    for step in range(6):  # the copilot's attack under the build: not your take-back
        building()
        game.tick()
        assert 1 in leases, step
    game.enemies.pop(11)
    game.dead.add(11)
    _, sent = game.tick()
    assert sent == [(1, Command.attack_move_to((80.0, 50.0)))]
    releases = game.copilot.stats.releases["air_focus"]
    assert dict(releases) == {"done": 1}


def test_air_focus_keeps_the_unit_while_anti_air_is_within_keep_slack() -> None:
    """Scenario air_focus, 2026-12-15 (deviation 341): once the marines in range died, the
    others stood 0.1-0.7 beyond range + range_slack; the lease ended, your a-move came back and
    the carriers shot the zealots in front first (13.6 s on, 13.3 s off). While it has the
    unit, an anti-air within range + keep_slack keeps it and is the next target; a new lease
    still needs one within range + range_slack."""
    f = focus()
    me = carrier(1, (50.0, 50.0), orders=amove())  # edge to a marine: distance - 1.625
    front = zealot(10, (54.0, 50.0), health_percentage=0.2)
    near = marine(11, (59.0, 50.0))  # edge 7.375: in range 8 + 0.5
    beyond = marine(12, (60.5, 50.5), health_percentage=0.5)  # edge 8.89: within 8 + 3
    assert f.step(me, lease("air_focus", 1), snapshot([me], [front, near, beyond])) == Command(
        ATTACK, target_tag=11
    )  # in range first, though the other has less life
    left = snapshot([me], [front, beyond])  # the one it shot died
    assert f.find_triggers(left) == []  # no new lease for it
    assert not f.done(me, lease("air_focus", 1), left)
    assert f.step(me, lease("air_focus", 1), left) == Command(ATTACK, target_tag=12)
    assert focus(keep_slack=0.5).done(me, lease("air_focus", 1), left)  # as before 341
    kept = snapshot([me], [front, replace(near, tag=13), beyond])  # another came in range
    assert f.step(me, lease("air_focus", 1), kept) == Command(ATTACK, target_tag=12)  # kept
    farther = replace(beyond, position=(63.0, 50.0))  # edge 11.375: past 8 + 3
    assert f.done(me, lease("air_focus", 1), snapshot([me], [front, farther]))


def test_air_focus_leaves_your_own_targets_moves_and_mixed_armies() -> None:
    f = focus()
    enemies = [zealot(10, (54.0, 50.0)), marine(11, (57.0, 50.0))]

    def triggered(*ours: UnitView) -> list[int]:
        return [r.tag for r in f.find_triggers(snapshot(list(ours), enemies))]

    assert triggered(carrier(1, (50.0, 50.0))) == [1]  # no order: fighting where it stands
    picked = (order(ATTACK, target=10),)  # on your a-move it picked the zealot itself
    f.note_human_command(1, ObservedCommand(90, ATTACK, (1,), target_point=(80.0, 50.0)), 90)
    assert triggered(carrier(1, (50.0, 50.0), orders=picked)) == [1]
    f.note_human_command(1, ObservedCommand(95, ATTACK, (1,), target_tag=10), 95)  # yours
    assert triggered(carrier(1, (50.0, 50.0), orders=picked)) == []
    f.note_human_command(1, ObservedCommand(97, MOVE_MOVE, (1,), target_point=(30.0, 50.0)), 97)
    assert triggered(carrier(1, (50.0, 50.0), orders=amove())) == []  # you pulled it back
    f.amoved.clear()
    moved = (order(MOVE_MOVE, point=(30.0, 50.0)),)  # moving, no order of yours seen
    assert triggered(carrier(1, (50.0, 50.0), orders=moved)) == []
    stalker = unit(3, "STALKER", pos=(48.0, 52.0), ground_range=6.0, air_range=6.0)
    assert triggered(carrier(1, (50.0, 50.0), orders=amove()), stalker) == []  # not all air
    far_stalker = replace(stalker, position=(30.0, 50.0))  # beyond army_radius
    assert triggered(carrier(1, (50.0, 50.0), orders=amove()), far_stalker) == [1]
    assert triggered(carrier(1, (40.0, 50.0), orders=amove())) == []  # out of range
    assert triggered(viking(1, (50.0, 50.0), orders=amove())) == []  # a viking: flyers only
    ground_ours = carrier(1, (50.0, 50.0), orders=amove())
    snap = snapshot([ground_ours, stalker], enemies)
    assert f.done(ground_ours, lease("air_focus", 1), snap)  # a stalker came: as before


def test_a_kited_flyer_shoots_anti_air_first_while_air_focus_is_on() -> None:
    """Kite keeps its flyers (priority 45 over 44) and picks as air_focus does when it is on
    and ours near are all air; off: the least health, as before."""
    k, f = kite(), focus()
    switches = {"air_focus": True}
    k.wire(Services(behaviors={"air_focus": f}, enabled=lambda b: switches.get(b, False)))
    me = banshee(1, (50.0, 50.0))
    weak = zealot(10, (54.0, 50.0), health_percentage=0.1)
    shooter = marine(11, (55.0, 50.0))
    snap = snapshot([me], [weak, shooter])
    assert k.target_in_range(me, snap) is not None
    assert k.target_in_range(me, snap).tag == 11  # type: ignore[union-attr]
    switches["air_focus"] = False
    assert k.target_in_range(me, snap).tag == 10  # type: ignore[union-attr]
    switches["air_focus"] = True
    hellion = unit(2, "HELLION", pos=(48.0, 50.0), ground_range=5.0)
    mixed = snapshot([me, hellion], [weak, shooter])
    assert k.target_in_range(me, mixed).tag == 10  # type: ignore[union-attr]
    assert kite().target_in_range(me, snap).tag == 10  # type: ignore[union-attr]  # not wired


def test_the_carrier_scenarios_fail_on_refusals_and_air_focus_plays_topup() -> None:
    """Deviation 362 in the game: air_focus's topup kind (carriers building as their leases
    start and end), and a refused command fails each carrier scenario."""
    from types import SimpleNamespace

    from scenarios import air_focus, armed_first, carrier_kite

    assert air_focus.spec(CFG).plan[-1] == (True, "topup")
    assert air_focus.spec(CFG, matchup="topup").plan == [(True, "topup")]
    for module in (air_focus, armed_first, carrier_kite):
        assert module.spec(CFG).no_refusals, module.__name__

    def proto(*orders: tuple[int, bool]) -> Any:
        return SimpleNamespace(
            _proto=SimpleNamespace(
                orders=[
                    SimpleNamespace(
                        ability_id=a, HasField=lambda f, p=p: p and f == "target_world_space_pos"
                    )
                    for a, p in orders
                ]
            )
        )

    building_amove = proto((1042, False), (ATTACK_ATTACK, True))
    assert air_focus._building(building_amove) and air_focus._amove(building_amove)
    assert air_focus._building(proto((1042, False))) and not air_focus._amove(proto((1042, False)))
    assert not air_focus._building(proto((ATTACK_ATTACK, True)))
    assert not air_focus._amove(proto((1042, False), (MOVE_MOVE, True)))
    assert not air_focus._amove(proto((ATTACK_ATTACK, False)))  # on a unit: not an a-move
