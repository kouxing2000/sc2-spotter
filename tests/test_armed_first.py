"""armed_first (deviation 312): a unit of ours hitting a harmless enemy switches to an armed one
in range; the game's choice among armed ones is left alone. Steven, 2026-12-15, after his
carrier game: "我觉得有时候好像我们的航母优先攻击那些没有杀伤力的建筑。比如说他们的炮台，应该更优先
攻击吧，哪怕它们不能对空；当然，对空的更优先。", "照这个改", then "这种打击顺序有可能不光是
航母，可能稍微 common 一点"."""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import random
from dataclasses import replace
from typing import Any

from fakes import config, lease, ling, order, snapshot, stalker, unit

from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE, Command
from copilot.micro.base import Services
from copilot.micro.behaviors.armed_first import ArmedFirst, attack_target
from copilot.micro.behaviors.kite import Kite
from copilot.micro.geometry import edge
from copilot.snapshot import ObservedCommand, OrderView, Point, Snapshot, UnitView

CFG = config()
ATTACK = ATTACK_ATTACK


def armed(**changes: Any) -> ArmedFirst:
    cfg = config({"behaviors": {"armed_first": changes}}) if changes else CFG
    return ArmedFirst(cfg.behaviors.armed_first, cfg.threats)


def carrier(tag: int, pos: Point, **kw: Any) -> UnitView:
    """No weapon in the data (ranges 0, cooldown -1): threats.weapon_ranges' 8/8."""
    values = {"radius": 1.25, "health_max": 300.0, "speed": 2.62, **kw}
    return unit(tag, "CARRIER", pos=pos, is_flying=True, weapon_cooldown=-1.0, **values)


def on(target: int) -> tuple[OrderView, ...]:
    """On an a-move, attacking the enemy the game picked."""
    return (order(ATTACK, target=target),)


def amove(point: Point = (80.0, 50.0)) -> tuple[OrderView, ...]:
    return (order(ATTACK, point=point),)


def chamber(tag: int, pos: Point, **kw: Any) -> UnitView:
    """An evolution chamber: no weapon."""
    return unit(tag, "EVOLUTIONCHAMBER", pos=pos, is_structure=True, radius=1.5, **kw)


def spine(tag: int, pos: Point, **kw: Any) -> UnitView:
    values = {"radius": 1.0, "ground_range": 7.0, "health_max": 300.0, **kw}
    return unit(tag, "SPINECRAWLER", pos=pos, is_structure=True, **values)


def queen(tag: int, pos: Point) -> UnitView:
    values = {"ground_range": 5.0, "air_range": 7.0, "radius": 0.875, "health_max": 175.0}
    return unit(tag, "QUEEN", pos=pos, **values)


def overlord(tag: int, pos: Point) -> UnitView:
    return unit(tag, "OVERLORD", pos=pos, is_flying=True, radius=1.0, health_max=200.0)


def drone(tag: int, pos: Point) -> UnitView:
    return unit(tag, "DRONE", pos=pos, ground_range=0.1, health_max=40.0)


def with_structures(snap: Snapshot, *seen: UnitView) -> Snapshot:
    return replace(snap, enemy_structures=tuple(seen))


def tags(f: ArmedFirst, snap: Snapshot) -> list[int]:
    return [r.tag for r in f.find_triggers(snap)]


def test_a_carrier_on_a_harmless_building_switches_to_the_spine_beside_it() -> None:
    """Steven's case: carriers a-moved, the game had them on an evolution chamber, a spine
    crawler (it cannot shoot them) in range: they attack the spine, kept while in range."""
    f = armed()
    ours = [carrier(1, (50.0, 50.0), orders=on(20)), carrier(2, (50.0, 53.0), orders=on(20))]
    evo, sp = chamber(20, (56.0, 50.0)), spine(21, (55.0, 54.0))
    snap = with_structures(snapshot(ours), evo, sp)
    requests = f.find_triggers(snap)
    assert [r.tag for r in requests] == [1, 2]
    assert not requests[0].capped  # in no lease cap: every carrier switches at once
    assert "SPINECRAWLER" in requests[0].reason
    assert f.step(ours[0], lease("armed_first", 1), snap) == Command(ATTACK, target_tag=21)
    assert not f.done(ours[0], lease("armed_first", 1), snap)
    gone = with_structures(snapshot(ours), evo)  # the spine died: nothing armed left
    assert f.done(ours[0], lease("armed_first", 1), gone)
    assert tags(f, gone) == []  # on the chamber again, the game's choice: nothing armed near


def test_it_takes_what_can_shoot_it_first_then_the_least_life() -> None:
    """Anti-air first for a flyer, ground shooters for a ground unit; then the least life +
    shields; the one picked is kept while in range, unless a better kind comes."""
    f = armed()
    evo = chamber(20, (56.0, 50.0))
    weak_ling = ling(10, (54.0, 51.0), hp=0.5)  # shoots ground only
    q = queen(11, (55.0, 49.0))  # shoots air and ground
    me = carrier(1, (50.0, 50.0), orders=on(20))
    snap = with_structures(snapshot([me], [weak_ling, q]), evo)
    assert f.step(me, lease("armed_first", 1), snap).target_tag == 11  # type: ignore[union-attr]
    walker = stalker(2, (50.0, 50.0), orders=on(20))
    ground = with_structures(snapshot([walker], [weak_ling, q]), evo)
    assert f.step(walker, lease("armed_first", 2), ground).target_tag == 10  # type: ignore[union-attr]
    weaker_q = replace(q, health_percentage=0.05)  # kept: the zergling, while in range
    kept = with_structures(snapshot([walker], [weak_ling, weaker_q]), evo)
    assert f.step(walker, lease("armed_first", 2), kept).target_tag == 10  # type: ignore[union-attr]
    # a carrier sent at the zergling (no anti-air near then) takes the queen once it comes
    f2 = armed()
    alone = with_structures(snapshot([me], [weak_ling]), evo)
    assert f2.step(me, lease("armed_first", 1), alone).target_tag == 10  # type: ignore[union-attr]
    assert f2.step(me, lease("armed_first", 1), snap).target_tag == 11  # type: ignore[union-attr]


def test_the_games_choice_among_armed_enemies_and_your_own_orders_are_left_alone() -> None:
    f = armed()
    evo, sp = chamber(20, (56.0, 50.0)), spine(21, (55.0, 54.0))
    z = ling(10, (53.0, 50.0))

    def triggered(*ours: UnitView, enemies: tuple[UnitView, ...] = (z,)) -> list[int]:
        return tags(f, with_structures(snapshot(list(ours), list(enemies)), evo, sp))

    assert triggered(stalker(1, (50.0, 50.0), orders=on(20))) == [1]
    assert triggered(stalker(1, (50.0, 50.0), orders=on(10))) == []  # on the zergling: armed
    assert triggered(stalker(1, (50.0, 50.0), orders=on(21))) == []  # on the spine
    assert triggered(stalker(1, (50.0, 50.0), orders=on(999))) == []  # no enemy in sight
    f.note_human_command(1, ObservedCommand(95, ATTACK, (1,), target_tag=20), 95)  # yours
    assert triggered(stalker(1, (50.0, 50.0), orders=on(20))) == []
    f.note_human_command(1, ObservedCommand(96, ATTACK, (1,), target_point=(80.0, 50.0)), 96)
    assert triggered(stalker(1, (50.0, 50.0), orders=on(20))) == [1]  # your a-move again
    f.note_human_command(1, ObservedCommand(97, MOVE_MOVE, (1,), target_point=(30.0, 50.0)), 97)
    assert triggered(stalker(1, (50.0, 50.0), orders=on(20))) == []  # you pulled it back
    f.amoved.clear()
    moving = (order(MOVE_MOVE, point=(30.0, 50.0)),)
    assert triggered(stalker(1, (50.0, 50.0), orders=moving)) == []
    far = stalker(1, (40.0, 50.0), orders=on(20))  # the spine and the zergling out of range
    assert triggered(far, enemies=()) == []
    probe = unit(1, "PROBE", pos=(50.0, 50.0), ground_range=0.1, orders=on(20))
    assert triggered(probe) == []  # not army
    lib = unit(1, "LIBERATORAG", pos=(50.0, 50.0), is_flying=True, ground_range=10.0)
    assert triggered(replace(lib, orders=on(20))) == []  # skip_types
    held = armed()
    kite_lease = lease("kite", 1, priority=45)
    held.wire(Services(lease_of=lambda tag: kite_lease if tag == 1 else None))
    snap = with_structures(snapshot([stalker(1, (50.0, 50.0), orders=on(20))], [z]), evo, sp)
    assert tags(held, snap) == []  # kite has it (priority 45): nothing to ask for


def test_what_is_harmless_and_what_is_armed() -> None:
    """No weapon: harmless (a structure, an overlord, a structure not finished); a worker and an
    interceptor are neither; casters of armed_types are armed; only what an attack can be
    ordered on is a target."""
    f = armed()
    me = stalker(1, (50.0, 50.0), orders=on(20))
    evo = chamber(20, (56.0, 50.0))

    def triggered(*enemies: UnitView, on_tag: int = 20, **kw: Any) -> list[int]:
        units = [e for e in enemies if not e.is_structure]
        built = [e for e in enemies if e.is_structure]
        mine = replace(me, orders=on(on_tag))
        return tags(f, with_structures(snapshot([mine], units, **kw), evo, *built))

    assert triggered(drone(10, (53.0, 50.0))) == []  # a drone is never a target
    assert triggered(ling(10, (53.0, 50.0)), drone(11, (53.0, 51.0)), on_tag=11) == []
    unfinished = spine(21, (55.0, 54.0), build_progress=0.5)
    assert triggered(unfinished) == []  # it cannot shoot yet: harmless
    assert triggered(ling(10, (53.0, 50.0)), unfinished, on_tag=21) == [1]  # sent from it
    infestor = unit(12, "INFESTOR", pos=(54.0, 51.0), health_max=90.0)  # no weapon in the data
    assert triggered(infestor) == [1]
    assert armed(armed_types=[]).harmless(infestor)
    ov = overlord(13, (53.0, 50.0))
    sky = carrier(2, (50.0, 50.0), orders=on(13))
    snap = snapshot([sky], [ov, ling(10, (53.0, 51.0))])
    assert tags(f, snap) == [2]  # on an overlord, a zergling it can shoot near
    burrowed = ling(10, (53.0, 50.0), is_burrowed=True)
    assert triggered(burrowed) == []
    assert triggered(ling(10, (53.0, 50.0), cloaked=True)) == []
    assert triggered(ling(10, (53.0, 50.0)), enemy_unseen=[10]) == []  # no vision of it
    assert triggered(unit(14, "INTERCEPTOR", pos=(53.0, 50.0), is_flying=True)) == []
    f.note_refused_target(10, "CantTargetThatUnit", 100)
    assert triggered(ling(10, (53.0, 50.0))) == []  # refused: not for refused_target_s


def test_with_no_target_it_waits_for_the_game_first() -> None:
    """An armed enemy in range and no target: the game picks one within a few loops; still
    none after no_target_s (0.5 s, 11 loops), as on a harmless enemy."""
    f = armed()
    me = stalker(1, (50.0, 50.0), orders=amove())
    z = ling(10, (53.0, 50.0))
    assert tags(f, snapshot([me], [z], loop=100)) == []
    assert tags(f, snapshot([me], [z], loop=106)) == []
    assert tags(f, snapshot([me], [z], loop=112)) == [1]
    assert tags(f, snapshot([replace(me, orders=on(10))], [z], loop=114)) == []  # it picked
    assert tags(f, snapshot([me], [z], loop=116)) == []  # none again: the wait starts over
    assert tags(f, snapshot([me], [z], loop=127)) == [1]
    f = armed()
    idle = stalker(1, (50.0, 50.0))  # no order at all: the same
    assert tags(f, snapshot([idle], [z], loop=130)) == []
    assert tags(f, snapshot([idle], [z], loop=141)) == [1]
    assert tags(armed(no_target_s=0.0), snapshot([idle], [z], loop=130)) == [1]


def test_the_attack_target_is_the_first_attack_order() -> None:
    build = OrderView(1042)  # a carrier building interceptors (BUILD_INTERCEPTORS)
    assert attack_target(unit(1, "CARRIER", orders=(build, order(ATTACK, target=7)))) == 7
    assert attack_target(unit(1, "CARRIER", orders=amove())) is None
    assert attack_target(unit(1, "CARRIER")) is None


def test_the_grid_finds_what_a_scan_of_every_enemy_finds() -> None:
    """The cost (deviation 312): enemies in a grid, each unit looks only at the cells near it;
    the answers are those of measuring to every armed enemy."""
    rng = random.Random(312)
    f = armed()
    for _ in range(30):
        enemies: list[UnitView] = []
        for i in range(rng.randint(0, 40)):
            pos = (rng.uniform(0, 100), rng.uniform(0, 100))
            kind = rng.choice(["ZERGLING", "QUEEN", "SPINECRAWLER", "HYDRALISK"])
            ground, air = {"ZERGLING": (0.1, 0), "QUEEN": (5, 7), "SPINECRAWLER": (7, 0)}.get(
                kind, (5, 5)
            )
            radius = rng.choice([0.375, 0.625, 1.0, 2.75])
            enemies.append(
                unit(100 + i, kind, pos=pos, radius=radius, ground_range=ground, air_range=air)
            )
        snap = snapshot([], enemies)
        for j in range(20):
            pos = (rng.uniform(0, 100), rng.uniform(0, 100))
            ours = (
                carrier(j, pos)
                if rng.random() < 0.5
                else stalker(j, pos, ground_range=rng.choice([0.1, 6.0, 13.0]))
            )
            slack = f.first.range_slack
            scan = {
                e.tag
                for e in enemies
                if f.air.against(ours, e) > 0 and edge(ours, e) <= f.air.against(ours, e) + slack
            }
            assert {e.tag for e in f.armed_in_range(ours, snap)} == scan


def test_kite_shoots_an_armed_enemy_before_a_harmless_one_while_on() -> None:
    """Kite's (and low_hp_retreat's) shot: larvae and eggs last while armed_first is on."""
    k, f = Kite(CFG.behaviors.kite, CFG.threats), armed()
    switches = {"armed_first": True}
    k.wire(Services(behaviors={"armed_first": f}, enabled=lambda b: switches.get(b, False)))
    me = stalker(1, (50.0, 50.0))
    larva = unit(10, "LARVA", pos=(54.0, 50.0), health_max=25.0)
    z = ling(11, (55.0, 50.0))
    snap = snapshot([me], [larva, z])
    assert k.target_in_range(me, snap).tag == 11  # type: ignore[union-attr]
    switches["armed_first"] = False
    assert k.target_in_range(me, snap).tag == 10  # type: ignore[union-attr]  # the least life
    switches["armed_first"] = True
    k2 = Kite(CFG.behaviors.kite, CFG.threats)
    off = armed(kite_too=False)
    k2.wire(Services(behaviors={"armed_first": off}, enabled=lambda b: True))
    assert k2.target_in_range(me, snap).tag == 10  # type: ignore[union-attr]


def test_it_keeps_the_unit_while_an_armed_enemy_is_within_keep_slack() -> None:
    """Scenario armed_first, 2026-12-16 (deviation 342): a stalker sent at the spine let go when
    the spine was just past its range + range_slack, and its a-move went back to the chamber.
    Starting still needs range + range_slack; once it has the unit, range + keep_slack (3)
    keeps it and it walks the last bit; past that, done."""
    f = armed()
    evo = chamber(20, (55.0, 50.0))
    held = lease("armed_first", 1)

    def at(gap: float) -> tuple[UnitView, Snapshot]:
        """The stalker on the chamber, the spine `gap` from its edge."""
        s = stalker(1, (50.0, 50.0), orders=on(20))
        sp = spine(21, (50.0, 50.0 + gap + 0.625 + 1.0))
        return s, with_structures(snapshot([s]), evo, sp)

    s, snap = at(7.5)  # past range 6 + 0.5, within 6 + 3
    assert tags(f, snap) == []  # does not start
    assert not f.done(s, held, snap)  # but keeps it
    assert f.step(s, held, snap) == Command(ATTACK, target_tag=21)
    s, snap = at(9.5)  # past 6 + 3
    assert f.done(s, held, snap)
    s, snap = at(7.5)
    assert not f.done(s, held, snap)
    assert armed(keep_slack=0.0).done(s, held, snap)  # 0: as before, range_slack only
