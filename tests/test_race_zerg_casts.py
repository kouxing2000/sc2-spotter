"""The Zerg casts (copilot/races/zerg_casts.py; docs/races/zerg.md Z40, Z41): auto_transfuse and
auto_bile in the fake game, played as Zerg. The fake game has no game data: each
test gives the behavior the values its bot_query would read.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from fakes import Game, config, hatchery, order, unit
from sc2.ids.ability_id import AbilityId

from copilot.config import deep_merge
from copilot.races.zerg_casts import BILE, TRANSFUSE, AutoBile, AutoTransfuse
from copilot.snapshot import Point, UnitView

QUEEN_AT: Point = (50.0, 50.0)
SCAN_MOVE = AbilityId.SCAN_MOVE.value  # an unburrowed lurker's attack-move (no weapon)
MOVE = AbilityId.MOVE_MOVE.value


def zerg(changes: dict[str, Any] | None = None) -> Game:
    return Game(config(deep_merge({"game": {"race": "zerg"}}, changes or {})))


def casts(sent: list[tuple[int, Any]], ability: int) -> list[tuple[int, Any]]:
    out = []
    for tag, c in sent:
        if c.ability_id == ability:
            out.append((tag, c.target_tag if c.target_tag is not None else c.target_point))
    return out


# ---------------------------------------------------------------- auto_transfuse


def queen(tag: int = 30, energy: float = 100.0, pos: Point = QUEEN_AT) -> UnitView:
    return unit(tag, "QUEEN", pos, energy=energy, health_max=175.0)


def roach(tag: int = 40, share: float = 1.0, pos: Point = (53.0, 50.0), **kw: Any) -> UnitView:
    return unit(tag, "ROACH", pos, health_max=145.0, health_percentage=share, **kw)


def transfuse_game(*units: UnitView, changes: dict[str, Any] | None = None) -> Game:
    game = zerg(changes)
    game.add(*units)
    behavior = game.copilot.behaviors["auto_transfuse"]
    assert isinstance(behavior, AutoTransfuse)
    behavior.values.update({"ROACH": 100, "ZERGLING": 25, "QUEEN": 175, "HATCHERY": 275})
    return game


def hurt(game: Game, tag: int, share: float) -> list[tuple[int, Any]]:
    """The unit's life to `share` of its max this step (a hit); the step's commands."""
    game.own[tag] = replace(game.own[tag], health_percentage=share)
    return game.tick()[1]


def test_a_queen_transfuses_a_hurt_roach_in_a_fight() -> None:
    """Z40: half or less of its life, missing at least the heal (75), worth 100, hit just now:
    the nearest queen with the energy transfuses it, once (the target's cooldown)."""
    game = transfuse_game(queen(), roach())
    assert casts(game.tick()[1], TRANSFUSE) == []  # full life
    assert casts(hurt(game, 40, 0.4), TRANSFUSE) == [(30, 40)]
    assert casts(hurt(game, 40, 0.3), TRANSFUSE) == []  # just given: target_cooldown_s
    report = game.copilot.behaviors["auto_transfuse"].report()
    assert report["cast"] == 1 and "ROACH" in report["line"]


def test_the_lease_lasts_until_the_transfusion_is_out() -> None:
    """She was attacking: her attack comes back (restore prior) only once the transfusion is on
    the target. Ended the step after the order, the restored attack dropped the cast (the probe:
    life 72 -> 60 with the queen attacking)."""
    attack = AbilityId.ATTACK_ATTACK.value
    fighting = unit(30, "QUEEN", QUEEN_AT, energy=100.0, health_max=175.0,
                    orders=(order(attack, target=99),))  # fmt: skip
    game = transfuse_game(fighting, roach())
    game.add_enemy(unit(99, "ZEALOT", (55.0, 50.0), health_max=100.0))
    game.tick()
    assert casts(hurt(game, 40, 0.4), TRANSFUSE) == [(30, 40)]
    for _ in range(3):  # casting: her order is the transfusion now (the fake game)
        assert [c for t, c in game.tick()[1] if c.ability_id == attack] == []
    game.own[40] = replace(game.own[40], buffs=frozenset({"TRANSFUSION"}))
    sent: list[tuple[int, Any]] = []
    for _ in range(2):
        sent += game.tick()[1]
    assert [(t, c.ability_id, c.target_tag) for t, c in sent] == [(30, attack, 99)]
    assert 30 not in game.copilot.manager.leases


def test_no_transfusion_without_a_reason() -> None:
    """Not above half; not hurt long ago (no hit within hit_s); not a zergling (25 < 100); not
    one carrying a transfusion; not out of reach (7 + 1.5); not by a queen without 50."""
    above = transfuse_game(queen(), roach())
    above.tick()
    assert casts(hurt(above, 40, 0.6), TRANSFUSE) == []
    old = transfuse_game(queen(), roach(share=0.3))  # hurt before: no hit since
    assert casts(old.tick()[1] + old.tick()[1], TRANSFUSE) == []
    ling = unit(41, "ZERGLING", (52.0, 50.0), health_max=35.0)
    cheap = transfuse_game(
        queen(), ling, changes={"races": {"zerg": {"auto_transfuse": {"min_missing": 0}}}}
    )
    cheap.tick()
    assert casts(hurt(cheap, 41, 0.2), TRANSFUSE) == []
    buffed = transfuse_game(queen(), roach(buffs=frozenset({"TRANSFUSION"})))
    buffed.tick()
    assert casts(hurt(buffed, 40, 0.3), TRANSFUSE) == []
    far = transfuse_game(queen(), roach(pos=(60.0, 50.0)))  # 10 away
    far.tick()
    assert casts(hurt(far, 40, 0.3), TRANSFUSE) == []
    tired = transfuse_game(queen(energy=45.0), roach())
    tired.tick()
    assert casts(hurt(tired, 40, 0.3), TRANSFUSE) == []


def test_only_a_queen_on_creep_transfuses() -> None:
    """SC2 refuses a transfusion from a queen off creep (NotSupported; scenario zerg_casts: on
    creep at a roach off it, Success; off creep at one on it, NotSupported). bot_query reads
    which queens stand on creep; none read yet (these tests): no check."""
    for on_creep, sent in ((set(), []), ({30}, [(30, 40)])):
        game = transfuse_game(queen(), roach())
        game.copilot.behaviors["auto_transfuse"].on_creep = on_creep
        game.tick()
        assert casts(hurt(game, 40, 0.4), TRANSFUSE) == sent, on_creep


def test_an_inject_queen_keeps_her_next_inject() -> None:
    """Her hatchery's inject queen keeps inject_keep (25): 60 energy is not 50 + 25; 80 is."""
    hall = hatchery(1, (47.0, 50.0))
    for energy, sent in ((60.0, []), (80.0, [(30, 40)])):
        game = transfuse_game(hall, queen(energy=energy), roach())
        game.tick()
        roles = game.copilot.behaviors["auto_transfuse"].roles
        assert 30 in roles.inject.values()
        assert casts(hurt(game, 40, 0.3), TRANSFUSE) == sent, energy


def test_a_hurt_building_in_a_fight_is_transfused() -> None:
    hall = hatchery(1, (52.0, 50.0), health_max=1500.0)
    game = transfuse_game(hall, queen(tag=31, pos=(46.0, 50.0)))
    game.tick()
    assert casts(hurt(game, 1, 0.4), TRANSFUSE) == [(31, 1)]


def test_transfuse_remind_says_it_and_casts_nothing() -> None:
    game = transfuse_game(
        queen(), roach(), changes={"races": {"zerg": {"auto_transfuse": {"mode": "remind"}}}}
    )
    game.tick()
    assert casts(hurt(game, 40, 0.3), TRANSFUSE) == []
    assert [text for text, _ in game.speaker.lines].count("女王输血") == 1


# ---------------------------------------------------------------- auto_bile


TANK_AT: Point = (60.0, 50.0)


def ravager(tag: int, pos: Point = (52.0, 50.0)) -> UnitView:
    return unit(tag, "RAVAGER", pos, health_max=120.0)


def tank(tag: int = 90, pos: Point = TANK_AT, **kw: Any) -> UnitView:
    return unit(tag, "SIEGETANKSIEGED", pos, health_max=175.0, radius=0.875, **kw)


def bile_game(*ravagers: UnitView, changes: dict[str, Any] | None = None) -> Game:
    game = zerg(changes)
    game.add(*ravagers)
    behavior = game.copilot.behaviors["auto_bile"]
    assert isinstance(behavior, AutoBile)
    behavior.values.update({"SIEGETANKSIEGED": 275, "PHOTONCANNON": 150, "MARINE": 50})
    return game


def test_a_sieged_tank_gets_the_biles_it_takes() -> None:
    """Z41: 175 life / 60 a bile: 3, the nearest ravagers in range (9); the fourth keeps its."""
    game = bile_game(*(ravager(t, (51.0 + t - 10, 50.0)) for t in (10, 11, 12, 13)))
    game.add_enemy(tank())
    sent = casts(game.tick()[1], BILE)
    assert sorted(t for t, _ in sent) == [11, 12, 13]  # 13 is the nearest (54, 50)
    assert all(p == TANK_AT for _, p in sent)
    assert casts(game.tick()[1], BILE) == []  # in the air: enough
    report = game.copilot.behaviors["auto_bile"].report()
    assert report["cast"] == 3 and "SIEGETANKSIEGED" in report["line"]


def test_bile_never_at_what_can_move_or_out_of_range() -> None:
    marine = unit(91, "MARINE", TANK_AT, health_max=45.0)
    moving = bile_game(ravager(10))
    moving.add_enemy(marine)
    assert casts(moving.tick()[1], BILE) == []
    far = bile_game(ravager(10, (40.0, 50.0)))  # 20 away
    far.add_enemy(tank())
    assert casts(far.tick()[1], BILE) == []
    shielded = bile_game(ravager(10))
    shielded.add_enemy(tank(invulnerable=True))
    assert casts(shielded.tick()[1], BILE) == []


def test_your_bile_counts_and_its_ravager_waits() -> None:
    """Your bile at the tank: that ravager is on its cooldown, and the bile in the air counts:
    the other two make it 3."""
    game = bile_game(*(ravager(t, (51.0 + t - 10, 50.0)) for t in (10, 11, 12, 13)))
    game.add_enemy(tank())
    game.human_command(BILE, [13], TANK_AT)
    sent = casts(game.tick()[1], BILE)
    assert sorted(t for t, _ in sent) == [11, 12]


def test_a_cannon_takes_life_and_shields_into_account() -> None:
    """150 + 150 / 60: 5 biles; two ravagers throw two (enemy_defense: it shoots ground)."""
    cannon = unit(
        92, "PHOTONCANNON", TANK_AT, is_structure=True, health_max=150.0, shield=150.0,
        shield_max=150.0, radius=1.125,
    )  # fmt: skip
    game = bile_game(ravager(10), ravager(11, (53.0, 50.0)))
    game.enemy_defense = [cannon]
    assert sorted(t for t, _ in casts(game.tick()[1], BILE)) == [10, 11]


def test_bile_remind_says_it_and_casts_nothing() -> None:
    game = bile_game(ravager(10), changes={"races": {"zerg": {"auto_bile": {"mode": "remind"}}}})
    game.add_enemy(tank())
    assert casts(game.tick()[1], BILE) == []
    assert "胆汁打不会动的" in [text for text, _ in game.speaker.lines]


# ---------------------------------------------------------------- choose() and why()


def acquired(game: Game, behavior: str) -> list[str]:
    return [
        e["reason"]
        for e in game.telemetry.of("lease")
        if e["event"] == "acquire" and e["behavior"] == behavior
    ]


def test_the_casts_come_from_choose_and_their_leases_say_why_as_before() -> None:
    """Both casts on CastBehavior's choose() and why() (copilot/micro/cast.py; refactor batch
    2): the same casts and the same lease reasons as their own find_triggers gave."""
    game = transfuse_game(queen(), roach())
    behavior = game.copilot.behaviors["auto_transfuse"]
    snap = game.tick()[0]
    assert behavior.choose(snap) == {}
    assert casts(hurt(game, 40, 0.4), TRANSFUSE) == [(30, 40)]
    assert acquired(game, "auto_transfuse") == ["transfuse ROACH at 40%, 3.0 away, energy 100"]
    game = bile_game(ravager(10))
    game.add_enemy(tank())
    assert casts(game.tick()[1], BILE) == [(10, TANK_AT)]
    assert acquired(game, "auto_bile") == ["bile at SIEGETANKSIEGED"]
