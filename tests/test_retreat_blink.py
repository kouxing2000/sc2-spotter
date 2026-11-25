"""low_hp_retreat and blink_back: trigger, step and done (spec section 6), with fake units."""

from __future__ import annotations

from fakes import Game, config, snapshot, unit

from copilot.lease.models import STOP_STOP, IssuedCommand, Lease, OrderSnapshot
from copilot.micro.behaviors.blink_back import EFFECT_BLINK_STALKER, BlinkBack
from copilot.micro.behaviors.low_hp_retreat import LowHpRetreat, edge_distance
from copilot.micro.registry import IMPLEMENTED, build_behaviors
from copilot.races import get_race
from copilot.snapshot import UnitView, distance

CFG = config()
RETREAT = LowHpRetreat(CFG.behaviors.low_hp_retreat)


def marine(tag: int = 1, hp: float = 0.2, pos: tuple[float, float] = (50.0, 50.0)) -> UnitView:
    return unit(tag, pos=pos, health_percentage=hp, ground_range=5.0)


def ling(tag: int, pos: tuple[float, float]) -> UnitView:
    return UnitView(tag=tag, type_name="ZERGLING", position=pos, ground_range=0.1)


def lease(behavior: str, tag: int = 1) -> Lease:
    return Lease(tag, behavior, 50, 100, 45, OrderSnapshot(None), "idle")


def test_all_behaviors_are_built() -> None:
    micro = {
        "effect_dodge",
        "baneling_split",
        "low_hp_retreat",
        "blink_back",
        "auto_join",
        "kite",
        "unseen_fire",
    }
    assert micro == IMPLEMENTED
    built = build_behaviors(CFG, get_race("terran"))
    macro = {"idle_worker", "auto_repair", "auto_supply", "auto_worker", "auto_gas"}
    assert set(built) == IMPLEMENTED | macro
    priorities = [b.priority for b in built.values()]
    assert priorities == [100, 90, 80, 50, 48, 45, 40, 30, 25, 20, 15, 10]


# ---------------------------------------------------------------- low_hp_retreat


def test_retreat_defaults() -> None:
    assert RETREAT.priority == 50 and RETREAT.restore == "idle" and RETREAT.max_duration_s == 2.0
    assert RETREAT.label == "AI-retreat"


def test_retreat_triggers_on_low_hp_with_an_enemy_in_range_plus_one() -> None:
    army = [unit(t, pos=(45.0, 50.0 + t), ground_range=5.0) for t in (2, 3)]
    near = snapshot([marine(), *army], [ling(900, (56.5, 50.0))])  # edge 6.5-0.75 = 5.75 <= 6
    far = snapshot([marine(), *army], [ling(900, (57.5, 50.0))])
    assert [r.tag for r in RETREAT.find_triggers(near)] == [1]
    assert RETREAT.find_triggers(far) == []


def test_retreat_needs_low_hp_ranged_ground_units() -> None:
    enemies = [ling(900, (53.0, 50.0))]
    healthy = snapshot([marine(hp=0.5)], enemies)
    melee = snapshot([unit(1, "ZEALOT", health_percentage=0.2, ground_range=0.1)], enemies)
    scv = snapshot([unit(1, "SCV", health_percentage=0.2, ground_range=5.0)], enemies)
    flyer = snapshot(
        [unit(1, "VIKINGFIGHTER", health_percentage=0.2, ground_range=5.0, is_flying=True)], enemies
    )
    for snap in (healthy, melee, scv, flyer):
        assert RETREAT.find_triggers(snap) == []


def test_retreat_goes_behind_the_army_or_to_a_medivac() -> None:
    hurt = marine(pos=(50.0, 50.0))
    army = [unit(t, pos=(46.0, 49.0 + t), ground_range=5.0) for t in (1 + 1, 3, 4)]
    snap = snapshot([hurt, *army], [ling(900, (53.0, 50.0))])
    command = RETREAT.step(hurt, lease("low_hp_retreat"), snap)
    assert command is not None and command.target_point is not None
    assert command.target_point[0] < 46.0  # behind the army, away from the enemy
    medivac = unit(9, "MEDIVAC", pos=(40.0, 40.0), is_flying=True)
    with_medivac = snapshot([hurt, *army, medivac], [ling(900, (53.0, 50.0))])
    command = RETREAT.step(hurt, lease("low_hp_retreat"), with_medivac)
    assert command is not None and command.target_point == (40.0, 40.0)


def test_retreat_alone_steps_straight_away() -> None:
    hurt = marine()
    command = RETREAT.step(
        hurt, lease("low_hp_retreat"), snapshot([hurt], [ling(900, (53.0, 50.0))])
    )
    assert command is not None and command.target_point is not None
    assert command.target_point[0] < 50.0


def test_retreat_done_beyond_enemy_range_plus_two() -> None:
    hurt = marine()
    still = snapshot([hurt], [ling(900, (52.5, 50.0))])
    clear = snapshot([hurt], [ling(900, (53.0, 50.0))])  # edge 3 - 0.75 = 2.25 > 0.1 + 2
    assert not RETREAT.done(hurt, lease("low_hp_retreat"), still)
    assert RETREAT.done(hurt, lease("low_hp_retreat"), clear)
    assert edge_distance(hurt, ling(900, (53.0, 50.0))) == 3.0 - 0.75


def test_retreat_restores_idle_with_stop() -> None:
    game = Game()
    game.add(marine(), *[unit(t, pos=(45.0, 48.0 + t), ground_range=5.0) for t in (2, 3, 4)])
    game.add_enemy(ling(900, (54.0, 50.0)))
    game.tick()
    assert game.copilot.manager.leases[1].behavior == "low_hp_retreat"
    game.enemies.clear()
    _, sent = game.tick()
    assert (1, STOP_STOP) in {(t, c.ability_id) for t, c in sent}


# ---------------------------------------------------------------- blink_back


def stalker(tag: int = 1, hp: float = 0.3, shield: float = 0.0) -> UnitView:
    return unit(tag, "STALKER", pos=(50.0, 50.0), health_percentage=hp, shield=shield, radius=0.625)


def blink_snap(
    *own: UnitView, upgrades: frozenset[str] = frozenset({"BLINKTECH"}), loop: int = 100
):  # type: ignore[no-untyped-def]
    snap = snapshot(own, [ling(900, (53.0, 50.0))], loop=loop)
    return snap.__class__(**{**snap.__dict__, "upgrades": upgrades})


def test_blink_defaults() -> None:
    blink = BlinkBack(CFG.behaviors.blink_back)
    assert blink.priority == 80 and blink.restore == "idle" and blink.max_duration_s == 0.3
    assert blink.label == "AI-blink" and blink.cooldown_loops == 157


def test_blink_needs_tech_no_shields_and_low_hp() -> None:
    blink = BlinkBack(CFG.behaviors.blink_back)
    assert [r.tag for r in blink.find_triggers(blink_snap(stalker()))] == [1]
    assert blink.find_triggers(blink_snap(stalker(), upgrades=frozenset())) == []
    assert blink.find_triggers(blink_snap(stalker(shield=10.0))) == []
    assert len(blink.find_triggers(blink_snap(stalker(shield=0.5)))) == 1  # below 1 counts as 0
    assert blink.find_triggers(blink_snap(stalker(hp=0.6))) == []


def test_blink_once_away_then_done_and_cooldown() -> None:
    blink = BlinkBack(CFG.behaviors.blink_back)
    s = stalker()
    held = lease("blink_back")
    snap = blink_snap(s)
    command = blink.step(s, held, snap)
    assert command is not None and command.ability_id == EFFECT_BLINK_STALKER
    assert command.target_point is not None and command.target_point[0] < 50.0
    assert distance(command.target_point, s.position) == CFG.behaviors.blink_back.distance
    held.last_issued = IssuedCommand(1, command, snap.loop, snap.step)
    assert blink.step(s, held, snap) is None  # one blink per lease
    later = blink_snap(s, loop=102)
    later = later.__class__(**{**later.__dict__, "step": snap.step + 1})
    assert blink.done(s, held, later)
    assert blink.find_triggers(blink_snap(s, loop=200)) == []  # cooldown
    assert len(blink.find_triggers(blink_snap(s, loop=100 + 157))) == 1
