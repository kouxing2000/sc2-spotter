"""kite (copilot/micro/behaviors/kite.py; Steven, 2026-11-23): fire, step back while the weapon
cools down, follow up when the enemy backs off. No SC2: units by hand with game-data numbers
(stalker range 6 and speed 2.95 x 1.4, zergling 0.1 and 2.95 x 1.4)."""

from __future__ import annotations

from typing import Any

import fakes
from fakes import Game, config, ling, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.config import seconds_to_loops
from copilot.lease.models import MOVE_MOVE, Lease, OrderSnapshot
from copilot.micro.behaviors.kite import Kite
from copilot.micro.geometry import edge as edge_distance
from copilot.snapshot import UnitView, distance

CFG = config()
ATTACK = AbilityId.ATTACK_ATTACK.value
STALKER_SPEED = 2.95 * 1.4
LING_SPEED = 2.95 * 1.4


def stalker(tag: int, pos: tuple[float, float], cooldown: float = 0.0, **kw: Any) -> UnitView:
    """fakes.stalker without shields, as these tests had it; its weapon ready in `cooldown`."""
    values: dict[str, Any] = {"shield": 0.0, "shield_max": 0.0, "weapon_cooldown": cooldown, **kw}
    return fakes.stalker(tag, pos, **values)


def enemy_stalker(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(
        tag, "STALKER", pos=pos, radius=0.625, ground_range=6.0, speed=STALKER_SPEED, health_max=80
    )


def lease_on(tag: int, start: int = 100) -> Lease:
    return Lease(tag, "kite", 45, start, 134, OrderSnapshot(None), "prior")


def kite() -> Kite:
    return Kite(CFG.behaviors.kite)


def test_the_defaults_and_its_place_among_the_behaviors() -> None:
    c = CFG.behaviors.kite
    assert c.label == "AI-kite" and c.restore == "prior"  # its priority: among the others, below
    priorities = {b: CFG.behaviors.by_id()[b].priority for b in ("blink_back", "low_hp_retreat")}
    assert all(c.priority < p for p in priorities.values())  # below every other micro behavior
    assert c.priority > CFG.behaviors.auto_join.priority
    assert not c.army_share


def test_who_can_be_kited_comes_from_range_and_speed() -> None:
    k = kite()
    me = stalker(1, (50.0, 50.0))
    s = snapshot([me], [ling(10, (54.0, 50.0))])
    assert k.can_kite(me, s.enemies[0], s)  # 6 > 0.1 + 0.5, the same speed
    s = snapshot([me], [enemy_stalker(11, (56.0, 50.0))])
    assert not k.can_kite(me, s.enemies[0], s)  # the same range: no
    assert k.find_triggers(s) == []


def test_a_ling_seen_moving_faster_than_us_is_not_kited() -> None:
    """Speedlings: the game data says 4.13, the observation says more."""
    k = kite()
    me = stalker(1, (50.0, 50.0))
    first = snapshot([me], [ling(10, (58.0, 50.0))], loop=100)
    k.find_triggers(first)
    # 0.9 map units in 2 loops: 10.1 a second (no: implausible, a jump); 0.6 in 2: 6.7 a second
    fast = snapshot([me], [ling(10, (57.4, 50.0))], loop=102, enemy_prev={10: (58.0, 50.0)})
    k.find_triggers(fast)
    assert k.enemy_speed(fast.enemies[0], fast) > STALKER_SPEED
    assert not k.can_kite(me, fast.enemies[0], fast)
    later = snapshot([me], [ling(10, (57.4, 50.0))], loop=102 + seconds_to_loops(11))
    assert k.enemy_speed(later.enemies[0], later) == LING_SPEED  # forgotten after 10 s


def test_it_starts_when_the_fight_reaches_the_unit() -> None:
    k = kite()
    me = stalker(1, (50.0, 50.0))
    far = snapshot([me], [ling(10, (60.5, 50.0))])  # 9.5 edge to edge: beyond range + 3
    assert k.find_triggers(far) == []
    near = snapshot([me], [ling(10, (56.0, 50.0))])
    (request,) = k.find_triggers(near)
    assert request.tag == 1 and request.priority == 45 and not request.share
    assert "ZERGLING" in request.reason


def test_fire_then_step_back_while_the_weapon_cools_down() -> None:
    k = kite()
    lings = [ling(10, (53.0, 50.0), hp=1.0), ling(11, (53.5, 51.0), hp=0.3)]
    ready = stalker(1, (50.0, 50.0), cooldown=0.0)
    s = snapshot([ready], lings)
    command = k.step(ready, lease_on(1), s)
    assert command is not None and command.ability_id == ATTACK and command.target_tag == 11
    cooling = stalker(1, (50.0, 50.0), cooldown=20.0)
    s = snapshot([cooling], lings)
    command = k.step(cooling, lease_on(1), s)
    assert command is not None and command.ability_id == MOVE_MOVE
    back = command.target_point
    assert back is not None
    assert all(distance(back, e.position) > distance(cooling.position, e.position) for e in lings)
    calm = snapshot([cooling], [ling(10, (56.5, 50.0))])  # 5.5 apart: not inside range - 0.5
    assert k.step(cooling, lease_on(1), calm) is None  # cool down where it stands


def test_the_step_back_leans_toward_the_own_army() -> None:
    k = kite()
    me = stalker(1, (50.0, 50.0), cooldown=20.0)
    army = [stalker(2 + i, (50.0, 42.0 + i)) for i in range(3)]  # south of it
    s = snapshot([me, *army], [ling(10, (53.0, 50.0))])  # the ling comes from the east
    command = k.step(me, lease_on(1), s)
    assert command is not None and command.target_point is not None
    x, y = command.target_point
    assert x < 50.0 and y < 50.0  # west and toward the army in the south


def test_follow_up_when_they_back_off_on_a_leash() -> None:
    k = kite()
    me = stalker(1, (50.0, 50.0), cooldown=0.0)
    away = snapshot([me], [ling(10, (58.0, 50.0))])  # out of range, ready: chase
    command = k.step(me, lease_on(1), away)
    assert command is not None and command.ability_id == ATTACK and command.target_tag == 10
    moved = stalker(1, (61.0, 50.0), cooldown=0.0)  # 11 from where the lease began
    later = snapshot([moved], [ling(10, (69.0, 50.0))])
    assert k.step(moved, lease_on(1), later) is None
    assert k.done(moved, lease_on(1), later)


def test_an_enemy_out_of_our_vision_is_never_attacked() -> None:
    """simtest 2026-11-24 (deviation 104): roaches shooting down from high ground are in the
    observation, but their spot is not in our vision; SC2 turned kite's attacks on them into
    attacks on a point and none echoed. Kite attacks only what it can see; the hurt ling it
    cannot see is skipped for the one it can."""
    k = kite()
    me = stalker(1, (50.0, 50.0), cooldown=0.0)
    lings = [ling(10, (53.0, 50.0), hp=0.3), ling(11, (53.5, 51.0), hp=1.0)]
    command = k.step(me, lease_on(1), snapshot([me], lings))
    assert command is not None and command.target_tag == 10  # the most hurt
    up = snapshot([me], lings, enemy_unseen=[10])
    command = k.step(me, lease_on(1), up)
    assert command is not None and command.ability_id == ATTACK and command.target_tag == 11
    beyond = snapshot([me], [ling(10, (58.0, 50.0))], enemy_unseen=[10])  # out of range
    assert k.step(me, lease_on(1), beyond) is None  # no follow-up onto it either


def test_an_invulnerable_enemy_is_never_attacked() -> None:
    """Zerg 2v2 value run 2026-11-25: a ravager's kite attack on an enemy was refused,
    CantTargetInvulnerableUnits. An enemy with a stasis or Nexus buff (UnitView.invulnerable)
    is skipped for the next one."""
    k = kite()
    me = stalker(1, (50.0, 50.0), cooldown=0.0)
    lings = [ling(10, (53.0, 50.0), hp=0.3, invulnerable=True), ling(11, (53.5, 51.0))]
    command = k.step(me, lease_on(1), snapshot([me], lings))
    assert command is not None and command.ability_id == ATTACK and command.target_tag == 11
    only = snapshot([me], [ling(10, (58.0, 50.0), invulnerable=True)])  # out of range
    assert k.step(me, lease_on(1), only) is None  # no follow-up onto it either


def test_a_target_the_game_refused_is_skipped_for_a_while() -> None:
    """Whatever made the game refuse it (a buff we do not list): kite leaves that enemy alone
    for refused_target_s, then may try it again."""
    k = kite()
    me = stalker(1, (50.0, 50.0), cooldown=0.0)
    lings = [ling(10, (53.0, 50.0), hp=0.3), ling(11, (53.5, 51.0))]
    command = k.step(me, lease_on(1), snapshot([me], lings, loop=100))
    assert command is not None and command.target_tag == 10  # the most hurt
    k.note_refused_target(10, "CantTargetInvulnerableUnits", 102)
    command = k.step(me, lease_on(1), snapshot([me], lings, loop=104))
    assert command is not None and command.target_tag == 11
    wait = 102 + seconds_to_loops(CFG.behaviors.kite.refused_target_s) + 2
    command = k.step(me, lease_on(1), snapshot([me], lings, loop=wait))
    assert command is not None and command.target_tag == 10  # the wait is over


def test_the_pipeline_passes_a_refused_target_to_its_behavior() -> None:
    """The ledger keeps what each refused order was on; a CantTarget* refusal of kite's
    attack reaches kite (note_refused_target)."""
    from copilot.snapshot import ObservedError

    game = Game(CFG)
    game.add(stalker(1, (50.0, 50.0)))
    game.add_enemy(ling(10, (53.0, 50.0)))
    attack = None
    for _ in range(10):
        _, sent = game.tick()
        attack = next((c for t, c in sent if t == 1 and c.ability_id == ATTACK), None)
        if attack is not None:
            break
    assert attack is not None and attack.target_tag == 10  # kite attacked the zergling
    game.errors = [ObservedError(1, ATTACK, "CantTargetInvulnerableUnits")]
    game.tick()
    assert game.copilot.ledger.refused_targets == [(10, "kite", "CantTargetInvulnerableUnits")]
    k = game.copilot.behaviors["kite"]
    assert isinstance(k, Kite) and 10 in k.refused
    errors = [e for e in game.telemetry.events if e.get("kind") == "command_error"]
    assert errors and errors[-1]["target"] == 10  # the event names the target now


def test_with_only_unseen_enemies_near_it_does_not_start_and_ends() -> None:
    k = kite()
    me = stalker(1, (50.0, 50.0))
    up = snapshot([me], [ling(10, (54.0, 50.0))], enemy_unseen=[10])
    assert k.find_triggers(up) == []  # nothing to trade with
    assert k.done(me, lease_on(1), up)
    both = snapshot([me], [ling(10, (54.0, 50.0)), ling(11, (55.0, 52.0))], enemy_unseen=[10])
    (request,) = k.find_triggers(both)
    assert request.tag == 1 and not k.done(me, lease_on(1), both)


def test_it_still_steps_back_from_an_enemy_it_cannot_see() -> None:
    k = kite()
    cooling = stalker(1, (50.0, 50.0), cooldown=20.0)
    near, seen = ling(10, (52.5, 50.0)), ling(11, (50.0, 55.0))
    s = snapshot([cooling], [near, seen], enemy_unseen=[10])
    command = k.step(cooling, lease_on(1), s)
    assert command is not None and command.ability_id == MOVE_MOVE
    back = command.target_point
    assert back is not None and distance(back, near.position) > distance(
        (50.0, 50.0), near.position
    )


def test_no_follow_up_into_static_defense_or_a_bigger_army() -> None:
    k = kite()
    me = stalker(1, (50.0, 50.0), cooldown=0.0)
    cannon = unit(
        50, "PHOTONCANNON", pos=(62.0, 50.0), is_structure=True, ground_range=7.0, radius=1.0
    )
    s = snapshot([me], [ling(10, (58.0, 50.0))], enemy_defense=[cannon])
    assert k.step(me, lease_on(1), s) is None
    bunker = unit(51, "BUNKER", pos=(62.0, 50.0), is_structure=True, radius=1.5)
    s = snapshot([me], [ling(10, (58.0, 50.0))], enemy_defense=[bunker])
    assert k.step(me, lease_on(1), s) is None  # bunker_range 6, no weapon in the data
    horde = [ling(10 + i, (58.0, 49.0 + 0.3 * i)) for i in range(8)]  # 280 hp against 80
    assert k.step(me, lease_on(1), snapshot([me], horde)) is None


def test_out_ranged_or_outrun_ends_it() -> None:
    k = kite()
    me = stalker(1, (50.0, 50.0))
    mixed = snapshot([me], [ling(10, (54.0, 50.0)), enemy_stalker(11, (57.0, 50.0))])
    assert k.find_triggers(mixed) == [] and k.done(me, lease_on(1), mixed)
    assert k.done(me, lease_on(1), snapshot([me], []))  # the fight is over


def test_every_stalker_kites_together_not_only_rule_5s_share() -> None:
    """Four stalkers, eight lings: with the army share (0.4) only two could; kite's leases do
    not count there by default (army_share: false), still under max_concurrent."""
    for share, want in ((False, 4), (True, 2)):
        cfg = config({"behaviors": {"kite": {"army_share": share}}})
        game = Game(cfg)
        game.add(*(stalker(i, (50.0, 48.0 + i)) for i in range(1, 5)))
        game.add_enemy(*(ling(10 + i, (56.0, 47.0 + i)) for i in range(8)))
        game.tick()
        leased = {t for t, lease in game.copilot.manager.leases.items() if lease.behavior == "kite"}
        assert len(leased) == want, share


def test_kite_on_and_off_in_chat() -> None:
    game = Game()
    game.chat = ["!kite off"]
    game.tick()
    assert not game.copilot.switches.enabled("kite")
    assert game.speaker.lines[-1] == (game.copilot.messages.switched("kite", False), True)
    game.chat = ["!kite on"]
    game.tick()
    assert game.copilot.switches.enabled("kite")


def test_one_command_per_turn_of_the_cycle() -> None:
    """In the pipeline: while it cools down and steps back, the same move is not re-sent."""
    game = Game()
    game.add(stalker(1, (50.0, 50.0), cooldown=20.0))
    game.add_enemy(ling(10, (53.0, 50.0)))
    sent = []
    for _ in range(5):
        _, out = game.tick()
        sent += out
    moves = [c for t, c in sent if t == 1 and c.ability_id == MOVE_MOVE]
    assert len(moves) == 1  # the unit does not move in the fake game: one move, kept


def test_edge_distance_is_weapon_range_distance() -> None:
    a, b = stalker(1, (50.0, 50.0)), ling(10, (53.0, 50.0))
    assert abs(edge_distance(a, b) - (3.0 - 0.625 - 0.375)) < 1e-9
