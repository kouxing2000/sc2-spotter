"""auto_join (Steven, 2026-11-22; deviation 51): idle army near a fight joins it."""

from __future__ import annotations

from dataclasses import replace

from fakes import SMART, Game, config, observed, snapshot, unit

from copilot.lease.models import ATTACK_ATTACK, Command
from copilot.micro.behaviors.auto_join import HOLDPOSITION_HOLD, AutoJoin
from copilot.snapshot import UnitView

CFG = config()
JOIN = AutoJoin(CFG.behaviors.auto_join, CFG.threats)


def marine(tag: int, pos: tuple[float, float], **kw: object) -> UnitView:
    return unit(tag, pos=pos, ground_range=5.0, **kw)  # type: ignore[arg-type]


def ling(tag: int, pos: tuple[float, float]) -> UnitView:
    return UnitView(tag=tag, type_name="ZERGLING", position=pos, ground_range=0.1)


def fight(*own: UnitView, enemy_at: tuple[float, float] = (60.0, 50.0)):  # type: ignore[no-untyped-def]
    front = marine(90, (58.0, 50.0), orders=())  # already in the fight
    return snapshot([front, *own], [ling(900, enemy_at)])


def test_defaults() -> None:
    assert JOIN.priority == 40 and JOIN.restore == "keep" and JOIN.label == "AI-join"
    assert CFG.behaviors.auto_join.min_human_quiet_ms == 5000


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


def test_hold_position_stays_until_the_next_order() -> None:
    join = AutoJoin(CFG.behaviors.auto_join)
    join.note_human_command(1, observed(90, HOLDPOSITION_HOLD, [1]), 90)
    snap = fight(marine(1, (50.0, 50.0)))
    assert 1 not in [r.tag for r in join.find_triggers(snap)]
    join.note_human_command(1, observed(95, SMART, [1], (50.0, 50.0)), 95)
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
