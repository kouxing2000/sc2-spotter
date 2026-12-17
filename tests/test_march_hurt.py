"""march's hurt rule (Steven, 2026-12-17: "如果有血少的单位和血多的单位在A过去的时候，永远倾向于把
血少的放后面"; deviation 356), without SC2: on an attack-move a hurt unit keeps behind the healthy
ones (copilot/micro/behaviors/march.py, the docstring's Hurt); carriers and void rays are of a
march at all (the docstring's Units)."""  # noqa: RUF002 (his words)

from __future__ import annotations

from typing import Any

import pytest
from fakes import config, fighter, snapshot, unit
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.lease.models import STOP_STOP, Command, Lease, OrderSnapshot
from copilot.micro.behaviors.march import ATTACKS, Marcher, along
from copilot.micro.registry import build_behaviors
from copilot.snapshot import ObservedCommand, Point, UnitView

CFG = config()
ATTACK = min(ATTACKS)
TARGET = (80.0, 30.0)
STALKER = 4.13  # the game data's speed at faster
CARRIER, VOIDRAY = 2.62, 3.85


def stalker(tag: int, pos: Point, hull: float = 1.0, shield: float = 80.0) -> UnitView:
    """A stalker: 80 life (hull: its share), 80 shields at most (`shield` now)."""
    return fighter(
        tag, "STALKER", pos, STALKER, health_max=80.0, shield_max=80.0, shield=shield,
        health_percentage=hull, ground_range=6.0, air_range=6.0,
    )  # fmt: skip


def hurt_stalker(tag: int, pos: Point) -> UnitView:
    return stalker(tag, pos, hull=0.375, shield=0.0)  # 30 of 160: hurt


def flyer(tag: int, name: str, pos: Point, speed: float, hurt: bool = False) -> UnitView:
    """A carrier or a void ray as the game data has it: no weapon (ranges 0)."""
    most = {"CARRIER": (300.0, 150.0), "VOIDRAY": (150.0, 100.0)}[name]
    return unit(
        tag, name, pos=pos, is_flying=True, speed=speed, health_max=most[0], shield_max=most[1],
        health_percentage=0.3 if hurt else 1.0, shield=0.0 if hurt else most[1],
    )  # fmt: skip


def lease(tag: int) -> Lease:
    return Lease(tag, "march", 20, 100, 1344, OrderSnapshot(None), "prior")


def ordered(m: Marcher, units: list[UnitView], at: Point = TARGET) -> None:
    order = ObservedCommand(98, ATTACK, tuple(u.tag for u in units), target_point=at)
    for u in units:
        m.note_human_command(u.tag, order, 100)


def marcher(**changes: Any) -> Marcher:
    cfg: Config = with_overrides(CFG, {"behaviors": {"march": changes}}) if changes else CFG
    return Marcher(cfg.behaviors.march, cfg.threats)


def held(m: Marcher, units: list[UnitView], **kw: Any) -> list[int]:
    return sorted(r.tag for r in m.find_triggers(snapshot(units, **kw)))


def stalkers(healthy_x: float = 30.0, hurt_x: float = 34.0) -> list[UnitView]:
    """5 healthy stalkers (0-4) and 3 hurt ones (5-7) in front of them."""
    return [
        *(stalker(i, (healthy_x, 28.0 + i)) for i in range(5)),
        *(hurt_stalker(5 + i, (hurt_x, 29.0 + i)) for i in range(3)),
    ]


def test_the_defaults_and_the_check() -> None:
    c = CFG.behaviors.march
    assert c.hurt_back and (c.hurt_ratio, c.healed_ratio, c.hurt_behind) == (0.5, 0.6, 3.0)
    with pytest.raises(ValueError, match="healed_ratio"):
        with_overrides(CFG, {"behaviors": {"march": {"healed_ratio": 0.4}}})
    assert hasattr(UnitTypeId, "STALKER") and hasattr(UnitTypeId, "CARRIER")  # rule 3


def test_hurt_counts_life_and_shields_of_the_most_it_can_have() -> None:
    m = marcher()
    assert m.hurt(stalker(1, (0.0, 0.0), hull=0.5, shield=0.0))  # 40 of 160
    assert not m.hurt(stalker(2, (0.0, 0.0), hull=1.0, shield=0.0))  # 80 of 160: 0.5, not below
    assert not m.hurt(stalker(3, (0.0, 0.0), hull=0.3, shield=80.0))  # 104 of 160: its shields
    assert m.hurt(fighter(4, "MARINE", (0.0, 0.0), 3.15, health_percentage=0.4))  # no shields
    assert not m.hurt(unit(5, "MARINE", health_percentage=0.6))  # no maximum: the hull's share


def test_a_hurt_one_stays_hurt_until_healed_ratio() -> None:
    m = marcher()
    assert m.hurt(fighter(1, "MARINE", (0.0, 0.0), 3.15, health_percentage=0.45))
    assert m.hurt(fighter(1, "MARINE", (0.0, 0.0), 3.15, health_percentage=0.55))  # still
    assert not m.hurt(fighter(1, "MARINE", (0.0, 0.0), 3.15, health_percentage=0.62))  # healed
    assert not m.hurt(fighter(1, "MARINE", (0.0, 0.0), 3.15, health_percentage=0.55))  # not again


def test_hurt_and_healthy_are_mixed_all_hurt_or_none_as_before() -> None:
    mixed = stalkers()
    m = marcher()
    ordered(m, mixed)
    m.find_triggers(snapshot(mixed))
    assert m.started == 1  # one kind, one speed: mixed by the hurt
    for units in (
        [stalker(i, (30.0, 28.0 + i)) for i in range(8)],  # none hurt
        [hurt_stalker(i, (30.0, 28.0 + i)) for i in range(8)],  # all hurt
    ):
        alone = marcher()
        ordered(alone, units)
        alone.find_triggers(snapshot(units))
        assert alone.started == 0 and alone.marches == []
    off = marcher(hurt_back=False)  # the switch: as before
    ordered(off, mixed)
    off.find_triggers(snapshot(mixed))
    assert off.started == 0


def test_hurt_ones_ahead_wait_for_the_healthy_then_follow_behind() -> None:
    m = marcher()
    start = stalkers()
    ordered(m, start)
    snap = snapshot(start)
    assert held(m, start) == [5, 6, 7]  # the healthy walk on, the hurt are ahead of them
    march = m.marches[0]
    pace = m.state(march, snap)
    assert pace is not None
    healthy_front = max(along(u.position, march) for u in start[:5])
    assert pace.front == pytest.approx(healthy_front)  # the hurt set no front
    assert m.line(snap.own[5], pace) == pytest.approx(healthy_front - 3.0)
    assert m.line(snap.own[0], pace) == pytest.approx(healthy_front + 3.0)  # healthy: as before
    first = m.step(snap.own[5], lease(5), snap)
    assert first == Command.halt() and first.ability_id == STOP_STOP  # waits where it stands
    assert m.step(snap.own[5], lease(5), snap) is None
    # the healthy at 35: 1 past the hurt, not 3: it still waits
    going = stalkers(healthy_x=35.0)
    assert m.step(going[5], lease(5), snapshot(going, loop=104)) is None
    # at 37.5 the line (34.5) has come by: it follows at once, forward, never back
    passed = stalkers(healthy_x=37.5)
    move = m.step(passed[5], lease(5), snapshot(passed, loop=108))
    assert move is not None and move.target_point is not None
    front = max(along(u.position, march) for u in passed[:5])
    assert along(move.target_point, march) == pytest.approx(front - 3.0)
    assert along(move.target_point, march) >= along(passed[5].position, march) - 1e-6
    report = m.report()
    assert report["hurt_held"] == 1 and report["let_pass"] == 0
    assert "1 hurt kept behind the healthy" in str(report["line"])
    # a fight: the march ends, your attack-move back (low_hp_retreat's then, as ever)
    roach = unit(900, "ROACH", pos=(46.0, 30.0), ground_range=4.0)
    paced = lease(5)
    assert m.done(passed[5], paced, snapshot(passed, [roach], loop=112))
    assert paced.restore == "prior"


def test_a_healed_one_rejoins() -> None:
    m = marcher()
    start = stalkers()
    ordered(m, start)
    snap = snapshot(start)
    held(m, start)
    assert m.step(snap.own[6], lease(6), snap) == Command.halt()
    # its shields come back: 0.6 of 160 (96) and more, it is healthy again: its line is the
    # healthy's (the front + lead) and it walks on to it at once
    healed = [*start[:6], stalker(6, start[6].position, hull=0.375, shield=70.0), start[7]]
    later = snapshot(healed, loop=104)
    pace = m.state(m.marches[0], later)
    assert pace is not None and 6 not in pace.behind and 5 in pace.behind
    move = m.step(later.own[6], lease(6), later)
    assert move is not None and move.target_point is not None
    assert along(move.target_point, m.marches[0]) == pytest.approx(pace.front + 3.0)
    # at 0.55 of the most (88): still hurt by the hysteresis, had it been hurt
    edge = [*start[:6], stalker(6, start[6].position, hull=0.375, shield=58.0), start[7]]
    again = marcher()
    ordered(again, start)
    held(again, start)
    pace = again.state(again.marches[0], snapshot(edge, loop=104))
    assert pace is not None and 6 in pace.behind


def test_the_switch_off_mid_game_is_as_before() -> None:
    """With front-liners the march starts anyway; hurt_back off then: no unit held for it."""
    marines = [fighter(i, "MARINE", (36.0, 27.0 + i * 0.75), 3.15) for i in range(4)]
    hurt = [fighter(10 + i, "MARINE", (40.0, 28.0 + i), 3.15, health_percentage=0.3)
            for i in range(2)]  # fmt: skip
    marauders = [fighter(20 + i, "MARAUDER", (38.0, 28.0 + i), 3.15) for i in range(2)]
    units = [*marines, *hurt, *marauders]
    on, off = marcher(), marcher()
    off.hurt_back = False  # the scenario's switch
    for m in (on, off):
        ordered(m, units)
        held(m, units)
    pace_on = on.state(on.marches[0], snapshot(units))
    pace_off = off.state(off.marches[0], snapshot(units))
    assert pace_on is not None and pace_off is not None
    assert set(pace_on.behind) == {10, 11} and dict(pace_off.behind) == {}
    # off: the hurt marines keep the front line's gap only, as any marine
    assert off.line(units[4], pace_off) == pytest.approx(pace_off.first - 2.0)  # type: ignore[operator]
    assert on.line(units[4], pace_on) < on.paced_line(units[4], pace_on)


def test_a_hurt_front_liner_is_no_front_line() -> None:
    marines = [fighter(i, "MARINE", (36.0, 27.0 + i * 0.75), 3.15) for i in range(6)]
    marauders = [
        fighter(20, "MARAUDER", (40.0, 29.0), 3.15),
        fighter(21, "MARAUDER", (44.0, 30.0), 3.15, health_percentage=0.3),
    ]
    units = [*marines, *marauders]
    m = marcher()
    ordered(m, units)
    held(m, units)
    pace = m.state(m.marches[0], snapshot(units))
    assert pace is not None and pace.first is not None
    march = m.marches[0]
    assert pace.first == pytest.approx(along((40.0, 29.0), march))  # the healthy marauder's
    assert m.line(units[7], pace) == pytest.approx(max(pace.first, pace.front) - 3.0)


def test_hurt_flyers_keep_behind_the_healthy_flyers() -> None:
    """Carriers and void rays have no weapon in the game data: of a march by weapon_ranges (they
    were not before: Steven's game of 2026-12-17). 8 carriers, 3 hurt: the hurt behind."""
    carriers = [flyer(i, "CARRIER", (30.0, 26.0 + i * 1.5), CARRIER) for i in range(5)]
    hurt = [flyer(5 + i, "CARRIER", (34.0, 27.0 + i * 2.5), CARRIER, hurt=True) for i in range(3)]
    units = [*carriers, *hurt]
    without = Marcher(CFG.behaviors.march)  # no threats: unarmed, as the data has them
    ordered(without, units)
    without.find_triggers(snapshot(units))
    assert without.started == 0
    m = marcher()
    ordered(m, units)
    assert held(m, units) == [5, 6, 7]
    march = m.marches[0]
    pace = m.state(march, snapshot(units))
    assert pace is not None
    assert m.line(hurt[0], pace) == pytest.approx(along((30.0, 26.0 + 6.0), march) - 3.0)
    # the game's own: the registry gives march the ranges
    built = build_behaviors(CFG, None)["march"]
    assert (
        isinstance(built, Marcher)
        and built.air.armed(carriers[0])
        and built.air.armed(flyer(99, "VOIDRAY", (0.0, 0.0), VOIDRAY))
    )


def test_layers_air_behind_air_ground_behind_ground() -> None:
    """Stalkers and void rays: a hurt void ray keeps behind the healthy void rays' front, a hurt
    stalker behind the healthy stalkers', each its own layer."""
    ground = [stalker(i, (30.0, 28.0 + i)) for i in range(4)]
    hurt_ground = [hurt_stalker(4, (31.0, 33.0))]
    rays = [flyer(10 + i, "VOIDRAY", (36.0, 28.0 + i * 2), VOIDRAY) for i in range(3)]
    hurt_ray = [flyer(13, "VOIDRAY", (34.0, 35.0), VOIDRAY, hurt=True)]
    units = [*ground, *hurt_ground, *rays, *hurt_ray]
    m = marcher()
    ordered(m, units)
    held(m, units)
    march = m.marches[0]
    pace = m.state(march, snapshot(units))
    assert pace is not None
    ray_front = max(along(u.position, march) for u in rays)
    stalker_front = max(along(u.position, march) for u in ground)
    assert pace.behind[13] == pytest.approx(ray_front - 3.0)
    assert pace.behind[4] == pytest.approx(stalker_front - 3.0)
    # no healthy flyer: a hurt one keeps behind the healthy ground units' front
    alone = [*ground, stalker(5, (29.0, 30.5)), *hurt_ray]
    m2 = marcher()
    ordered(m2, alone)
    held(m2, alone)
    pace2 = m2.state(m2.marches[0], snapshot(alone))
    assert pace2 is not None
    assert pace2.behind[13] == pytest.approx(
        max(along(u.position, m2.marches[0]) for u in alone[:5]) - 3.0
    )


def test_a_core_all_hurt_sets_the_pace() -> None:
    """3 hurt thors (the slowest) and healthy hellions: the thors are not held (the hellions
    are faster and walk ahead anyway, up to lead; held behind them too, both would wait)."""
    thors = [fighter(i, "THOR", (30.0, 28.0 + i * 2), 2.62, health_percentage=0.3)
             for i in range(3)]  # fmt: skip
    hellions = [fighter(10 + i, "HELLION", (31.0, 28.0 + i), 5.95) for i in range(4)]
    hurt_hellion = [fighter(20, "HELLION", (32.0, 33.0), 5.95, health_percentage=0.3)]
    units = [*thors, *hellions, *hurt_hellion]
    m = marcher()
    ordered(m, units)
    assert held(m, units) == [20]  # the hurt hellion, 4 past the healthy hellions' front - 3
    march = m.marches[0]
    pace = m.state(march, snapshot(units))
    assert pace is not None
    assert set(pace.behind) == {20}  # only the hurt hellion
    assert pace.front == pytest.approx(max(along(u.position, march) for u in thors))
    assert m.line(thors[0], pace) == pytest.approx(pace.front + 3.0)


def test_support_units_and_a_lone_fighter_kind_are_as_before() -> None:
    """A hurt medivac is a support unit: behind the front as ever, not of the hurt rule."""
    marines = [fighter(i, "MARINE", (30.0, 27.0 + i), 3.15) for i in range(6)]
    medivac = unit(40, "MEDIVAC", pos=(29.0, 30.0), is_flying=True, speed=4.9,
                   health_max=150.0, health_percentage=0.2)  # fmt: skip
    units = [*marines, medivac]
    m = marcher()
    ordered(m, units)
    held(m, units)
    pace = m.state(m.marches[0], snapshot(units))
    assert pace is not None and dict(pace.behind) == {}
    assert m.line(medivac, pace) == pytest.approx(pace.front - 2.0)


def test_the_scenario_needs_the_hurt_behind_your_order_back_and_a_contrast() -> None:
    """scenarios/march_hurt.py judged without SC2: a run with a hurt stalker ahead, too close,
    off with none ahead, a long wait, a unit without your attack-move or nobody held must not
    pass."""
    from scenarios.march_hurt import GAP_MIN, MORE_S, MarchHurtSpec
    from scenarios.trials import Trial, TrialRig

    def verdict(on: dict[str, float], off: dict[str, float]) -> str:
        rig = TrialRig(MarchHurtSpec([(True, ""), (False, "")]))
        rig.trials = [Trial(0, True, measures=on), Trial(1, False, measures=off)]
        rig.finished = True
        return str(rig.report(None)["verdict"])

    good = {
        "hurt_ahead": 0.0, "gap": 3.2, "mid_hurt_ahead": 0.0, "mid_gap": 3.0,
        "walk_s": 7.0, "not_amoving": 0.0, "held": 3.0, "start_gap": -4.0, "hurt_share": 0.21,
    }  # fmt: skip
    off = {"hurt_ahead": 3.0, "gap": -4.0, "mid_hurt_ahead": 3.0, "mid_gap": -4.0,
           "walk_s": 6.0, "not_amoving": 0.0, "held": 0.0}  # fmt: skip
    assert verdict(good, off) == "PASS"
    assert "not behind the healthy mid-walk" in verdict({**good, "mid_hurt_ahead": 1.0}, off)
    assert "not behind the healthy at contact" in verdict({**good, "hurt_ahead": 1.0}, off)
    assert "behind the healthy front at contact" in verdict({**good, "gap": GAP_MIN - 0.5}, off)
    assert "no mid-walk sample" in verdict({k: v for k, v in good.items() if "mid" not in k}, off)
    assert "tested nothing" in verdict(good, {**off, "hurt_ahead": 0.0})
    assert "the walk" in verdict({**good, "walk_s": 6.0 + MORE_S + 0.1}, off)
    assert "not attack-moving" in verdict({**good, "not_amoving": 1.0}, off)
    assert "no hurt stalker held" in verdict({**good, "held": 0.0}, off)
    assert "no contact in trials [2]" in verdict(good, {})
    assert "trial 1: the hurt not ahead at the order" in verdict({**good, "start_gap": 0.9}, off)
    assert "trial 2: the hurt at 0.69" in verdict(good, {**off, "hurt_share": 0.69})
    spec = MarchHurtSpec([(True, ""), (False, "")])
    assert (spec.switch_at, spec.micro_only, spec.race, spec.behavior) == (
        "never",
        True,
        "terran",
        "march",
    )
