"""The Protoss assists Steven approved 2026-11-24: auto_shield (Guardian Shield) and buildings
without power (the coach's line and auto_supply's repower pylon). Battery Overcharge is parked:
SC2 5.0.17 has no such nexus ability (docs/races/protoss.md P15)."""

from __future__ import annotations

import asyncio
import math
from pathlib import Path
from typing import Any

import fakes
from fakes import config, ling, marine, snapshot, unit
from fakes_bot import FakePlacementBot

from copilot.coach.messages import load_messages
from copilot.lease.models import Command, Lease
from copilot.macro.base import MacroBase
from copilot.micro.cast import CastBehavior
from copilot.micro.damage import DamageWatch
from copilot.races import get_race
from copilot.races.protoss import ProtossConfig
from copilot.races.protoss_beam import BEAM_OFF, AutoBeam
from copilot.races.protoss_coach import ProtossCoach
from copilot.races.protoss_feedback import FEEDBACK, AutoFeedback
from copilot.races.protoss_placement import repower_spot
from copilot.races.protoss_shade import CANCEL_SHIFT, AutoShade
from copilot.races.protoss_shield import GUARDIAN, AutoShield
from copilot.races.protoss_supply import ProtossSupply
from copilot.snapshot import OrderView, Snapshot, UnitView

PROTOSS = get_race("protoss")
PLAYED = config({"game": {"race": "protoss"}}).for_race()
SETTINGS = PLAYED.races["protoss"]
assert isinstance(SETTINGS, ProtossConfig)
MSG = load_messages(race="protoss")


def lease(
    tag: int, behavior: str, step: int | None = None, command: Command | None = None
) -> Lease:
    """A macro lease (priority 30, keep); its last command `command` sent at `step`."""
    sent = command if step is not None else None
    return fakes.lease(
        behavior, tag, priority=30, max_loops=11, restore="keep", issued=sent, step=step or 0
    )


def nexus(
    tag: int = 100, energy: float = 50.0, pos: tuple[float, float] = (30.0, 30.0)
) -> UnitView:
    return unit(tag, "NEXUS", pos=pos, is_structure=True, energy=energy, radius=2.75)


def battery(tag: int = 200, pos: tuple[float, float] = (36.0, 30.0), **kw: Any) -> UnitView:
    return unit(tag, "SHIELDBATTERY", pos=pos, is_structure=True, radius=1.0, **kw)


def zealot(
    tag: int, pos: tuple[float, float], health: float = 1.0, shield: float = 50.0
) -> UnitView:
    return unit(tag, "ZEALOT", pos=pos, health_percentage=health, health_max=100.0, shield=shield)


def two_steps(
    own_before: list[UnitView], own_now: list[UnitView], enemies: list[UnitView]
) -> tuple[Snapshot, Snapshot]:
    return (
        snapshot(own_before, enemies, loop=100, step=10),
        snapshot(own_now, enemies, loop=102, step=11),
    )


# ---------------------------------------------------------------- the damage watch


def test_the_damage_watch_sees_life_and_shields_drop() -> None:
    watch = DamageWatch()
    watch.observe(snapshot([zealot(1, (0.0, 0.0))], loop=100))
    watch.observe(snapshot([zealot(1, (0.0, 0.0), shield=40.0)], loop=102))
    assert watch.hit_since(1, 101) and not watch.hit_since(1, 103)
    watch.observe(snapshot([zealot(1, (0.0, 0.0), shield=45.0)], loop=104))  # recharging
    assert not watch.hit_since(1, 103)
    watch.observe(snapshot([zealot(2, (0.0, 0.0))], loop=106))  # new: not hit; 1 gone
    assert not watch.any_hit([1, 2], 0)


# ---------------------------------------------------------------- auto_shield


def sentry(tag: int, pos: tuple[float, float], energy: float = 75.0, **kw: Any) -> UnitView:
    return unit(tag, "SENTRY", pos=pos, energy=energy, health_max=40.0, shield=40.0, **kw)


def stalker(tag: int, pos: tuple[float, float], shield: float = 80.0, **kw: Any) -> UnitView:
    """fakes.stalker with only its life and shields, as these tests had it: the default radius,
    no weapon, no full shield, no speed."""
    values: dict[str, Any] = {
        "radius": 0.375, "ground_range": 0.0, "shield_max": 0.0, "speed": 0.0, **kw,
    }  # fmt: skip
    return fakes.stalker(tag, pos, shield=shield, **values)


def shot(
    sentries: list[UnitView], enemies: list[UnitView], hit: bool = True
) -> tuple[Snapshot, Snapshot]:
    before = [*sentries, stalker(1, (50.0, 51.0)), stalker(2, (51.0, 50.0))]
    now = [
        *sentries,
        stalker(1, (50.0, 51.0), shield=60.0 if hit else 80.0),
        stalker(2, (51.0, 50.0)),
    ]
    return two_steps(before, now, enemies)


def shield() -> AutoShield:
    return AutoShield(SETTINGS.auto_shield, PROTOSS)


def test_guardian_shield_when_ranged_units_shoot_the_army() -> None:
    s = shield()
    first, now = shot(
        [sentry(10, (50.0, 50.0))], [marine(500, (55.0, 51.0)), marine(501, (55.5, 50.0))]
    )
    assert s.find_triggers(first) == []
    (request,) = s.find_triggers(now)
    assert request.tag == 10 and request.macro and not request.structure
    command = s.step(now.own[10], lease(10, s.id), now)
    assert command == Command(GUARDIAN)
    _, again = shot(
        [sentry(10, (50.0, 50.0))], [marine(500, (55.0, 51.0)), marine(501, (55.5, 50.0))]
    )
    assert s.find_triggers(again) == []  # it just cast


def test_no_shield_against_melee_or_without_the_means() -> None:
    lings = [ling(500, (51.5, 51.5)), ling(501, (52.0, 50.5)), ling(502, (51.0, 52.0))]
    marines = [marine(500, (55.0, 51.0)), marine(501, (55.5, 50.0))]
    far = [marine(500, (70.0, 51.0)), marine(501, (70.0, 50.0))]
    cases = [
        ([sentry(10, (50.0, 50.0))], lings, True),  # melee: the shield does nothing
        ([sentry(10, (50.0, 50.0))], marines[:1], True),  # one marine
        ([sentry(10, (50.0, 50.0))], far, True),  # out of their reach
        ([sentry(10, (50.0, 50.0))], marines, False),  # nobody hit
        ([sentry(10, (50.0, 50.0), energy=50.0)], marines, True),
        ([sentry(10, (50.0, 50.0), buffs=frozenset({"GUARDIANSHIELD"}))], marines, True),
    ]
    for sentries, enemies, hit in cases:
        s = shield()
        first, now = shot(sentries, enemies, hit)
        s.find_triggers(first)
        assert s.find_triggers(now) == [], (sentries[0], enemies, hit)


def test_one_sentry_per_spot_two_for_two_fights() -> None:
    marines = [marine(500, (55.0, 51.0)), marine(501, (55.5, 50.0))]
    s = shield()
    first, now = shot([sentry(10, (50.0, 50.0)), sentry(11, (50.5, 49.0))], marines)
    s.find_triggers(first)
    assert [r.tag for r in s.find_triggers(now)] == [10]  # covers one more: 11 is close
    s.step(now.own[10], lease(10, s.id), now)
    later = snapshot([*now.own.values()], now.enemies, loop=104, step=12)
    assert s.find_triggers(later) == []  # 10's shield covers 11's units: no second one
    # far away, another fight: both
    s = shield()
    other = [stalker(3, (90.0, 91.0)), stalker(4, (91.0, 90.0))]
    other_hit = [stalker(3, (90.0, 91.0), shield=10.0), stalker(4, (91.0, 90.0))]
    enemies = [*marines, marine(502, (95.0, 91.0)), marine(503, (95.5, 90.0))]
    before = [
        sentry(10, (50.0, 50.0)),
        sentry(12, (90.0, 90.0)),
        stalker(1, (50.0, 51.0)),
        stalker(2, (51.0, 50.0)),
        *other,
    ]
    after = [
        sentry(10, (50.0, 50.0)),
        sentry(12, (90.0, 90.0)),
        stalker(1, (50.0, 51.0), shield=1.0),
        stalker(2, (51.0, 50.0)),
        *other_hit,
    ]
    first, now = two_steps(before, after, enemies)
    s.find_triggers(first)
    assert sorted(r.tag for r in s.find_triggers(now)) == [10, 12]


def test_shield_remind_words() -> None:
    s = shield()
    first, now = shot(
        [sentry(10, (50.0, 50.0))], [marine(500, (55.0, 51.0)), marine(501, (55.5, 50.0))]
    )
    s.remind(first)
    assert s.remind(now) == "guardian_shield"
    assert MSG.reminder("guardian_shield") == "开守护者护盾"
    assert MSG.name("auto_shield") == "自动守护者护盾"


# ---------------------------------------------------------------- unpowered: repower and the coach


def supply() -> ProtossSupply:
    return ProtossSupply(
        PLAYED.macro.auto_supply, PROTOSS, 2, SETTINGS.pylon_placement, SETTINGS.repower
    )


def gateway(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(tag, "GATEWAY", pos=pos, is_structure=True, radius=1.8)


def probe(tag: int, pos: tuple[float, float] = (20.0, 20.0)) -> UnitView:
    return unit(tag, "PROBE", pos=pos, orders=(OrderView(298, target_tag=900),))


def dark_base(loop: int, extra: list[UnitView] = (), enemies: list[UnitView] = ()) -> Snapshot:  # type: ignore[assignment]
    own = [nexus(), gateway(300, (40.5, 40.5)), gateway(301, (44.5, 40.5)), probe(1), *extra]
    return snapshot(own, enemies, loop=loop, step=loop // 2, minerals=300, supply=(20, 31))


def test_buildings_without_power_become_targets_after_a_second() -> None:
    now = supply()  # the default: at once (a supply pylon wanted then goes there too)
    now.unpowered_now = {300, 301}
    assert now.targets(dark_base(100)) == [(40.5, 40.5), (44.5, 40.5)]
    s = ProtossSupply(
        PLAYED.macro.auto_supply,
        PROTOSS,
        2,
        SETTINGS.pylon_placement,
        SETTINGS.repower.model_copy(update={"after_s": 1.0}),
    )
    s.unpowered_now = {300, 301}
    assert s.targets(dark_base(100)) == []  # just now: a second first
    assert s.targets(dark_base(100 + 23)) == [(40.5, 40.5), (44.5, 40.5)]
    coming = unit(400, "PYLON", pos=(42.0, 42.0), is_structure=True, build_progress=0.3)
    assert s.targets(dark_base(130, [coming])) == []  # a pylon on the way powers them
    s.unpowered_now = set()
    assert s.targets(dark_base(140)) == []


def test_auto_supply_asks_for_a_repower_spot_then_sends_a_probe() -> None:
    s = supply()
    s.unpowered_now = {300, 301}
    s.find_triggers(dark_base(100))
    assert s.find_triggers(dark_base(130)) == [] and s.placement_wanted  # the spot first
    s.placement, s._repower_placement = (42.0, 43.0), True  # what find_spot answered
    (request,) = s.find_triggers(dark_base(132))
    assert request.tag == 1 and "repower 2 buildings" in request.reason
    zerglings = [ling(500, (42.0, 44.0)), ling(501, (43.0, 44.0))]
    calm = supply()
    calm.unpowered_now = {300, 301}
    calm.find_triggers(dark_base(100, enemies=zerglings))
    assert calm.find_triggers(dark_base(130, enemies=zerglings)) == [] and not calm.placement_wanted


def test_the_repower_spot_covers_the_buildings() -> None:
    bot = FakePlacementBot()
    targets = [(40.5, 40.5), (44.5, 40.5)]
    spot, info = asyncio.run(
        repower_spot(bot, targets, SETTINGS.pylon_placement, 0.5, PROTOSS.same_as("PYLON"), [])
    )  # type: ignore[arg-type]
    assert spot is not None and info["tier"] == "repower" and info["covers"] == 2
    assert all(math.dist(spot, t) <= 6.5 - 0.5 for t in targets)
    s = supply()
    s.repower_targets = targets
    found = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert found == spot and s._repower_placement
    assert bot.events[-1][1]["tier"] == "repower"


def make_coach() -> ProtossCoach:
    return ProtossCoach(PLAYED.coach, MSG, PROTOSS, SETTINGS)


def test_the_coach_says_buildings_lost_their_power() -> None:
    coach = make_coach()
    coach.unpowered_all = {300, 301}
    base = [nexus(), gateway(300, (40.5, 40.5)), gateway(301, (44.5, 40.5))]

    def at(t: float, own: list[UnitView] = base) -> Snapshot:
        return snapshot(own, loop=round(t * 22.4), step=round(t * 11.2), time=t, supply=(20, 31))

    def said(t: float, mode: str = "auto", own: list[UnitView] = base) -> list[Any]:
        return [r for r in coach.step(at(t, own), mode, "auto") if r.rule == "unpowered"]

    assert said(1.0) == []  # a second first
    (line,) = said(2.2)
    assert line.text == MSG.reminder("unpowered_auto") and line.keys is None
    assert line.priority == 70
    assert coach.make_line == "No power: 2 buildings"
    assert said(5.0) == []  # cooldown
    coach.unpowered_all = {300, 301, 302}
    third = [*base, gateway(302, (48.5, 40.5))]
    said(6.0, own=third)
    (more,) = said(7.2, "remind", third)  # one more lost power: at once
    assert more.text == MSG.reminder("unpowered") and more.keys == "B E"
    coach.unpowered_all = set()
    assert said(30.0) == []


def test_a_stalker_shot_ahead_of_the_sentry_counts() -> None:
    s = shield()
    ahead_before = [sentry(10, (50.0, 50.0)), stalker(1, (50.5, 50.5)), stalker(2, (56.0, 50.0))]
    ahead_now = [
        sentry(10, (50.0, 50.0)),
        stalker(1, (50.5, 50.5)),
        stalker(2, (56.0, 50.0), shield=40.0),
    ]
    marines = [marine(500, (60.0, 51.0)), marine(501, (60.5, 50.0))]
    first, now = two_steps(ahead_before, ahead_now, marines)
    s.find_triggers(first)
    assert [r.tag for r in s.find_triggers(now)] == [10]  # 6 ahead: within hit_reach (6.5)


def test_the_casts_go_into_the_summary() -> None:
    s = shield()
    assert s.report() == {"line": "auto_shield: 0 casts; 0 remind lines", "cast": 0, "lines": 0}
    first, now = shot(
        [sentry(10, (50.0, 50.0))], [marine(500, (55.0, 51.0)), marine(501, (55.5, 50.0))]
    )
    s.find_triggers(first)
    s.find_triggers(now)
    s.step(now.own[10], lease(10, s.id), now)
    assert s.report()["line"] == "auto_shield: 1 casts; 0 remind lines"


def test_the_spot_reads_dark_buildings_from_the_bot_itself() -> None:
    """A pylon that just died drops supply in the same step: the supply pylon's spot must
    already be the repower one (find_spot runs before bot_query; protoss_repower)."""
    from fakes_bot import thing

    bot = FakePlacementBot()
    bot.structures.append(thing("GATEWAY", 20.5, 44.5, 1.5, tag=300, is_powered=False))
    s = supply()
    assert s.repower_targets == []  # the pipeline has not seen it yet
    spot = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert spot is not None and math.dist(spot, (20.5, 44.5)) <= 6.0  # (40, 40) is planned
    assert bot.events[-1][1]["tier"] == "repower" and s.unpowered_now == {300}


# ---------------------------------------------------------------- the first batch of casts
# Steven, 2026-11-26: "交给会话做第一批吧". copilot/races/protoss_feedback.py, protoss_beam.py,
# protoss_shade.py; auto_shield's in-range trigger.


def test_guardian_shield_before_the_first_hit_when_three_are_in_range() -> None:
    marines = [marine(500 + i, (54.5, 49.0 + i)) for i in range(3)]  # in their range already
    s = shield()
    first, now = shot([sentry(10, (50.0, 50.0))], marines, hit=False)
    s.find_triggers(first)
    assert [r.tag for r in s.find_triggers(now)] == [10]  # nobody hit yet: three in range
    s = shield()
    first, now = shot([sentry(10, (50.0, 50.0))], marines[:2], hit=False)
    s.find_triggers(first)
    assert s.find_triggers(now) == []  # two: wait for the hit


def templar(tag: int, pos: tuple[float, float], energy: float = 75.0) -> UnitView:
    return unit(tag, "HIGHTEMPLAR", pos=pos, energy=energy, health_max=40.0, shield=40.0)


def caster(tag: int, name: str, pos: tuple[float, float], energy: float) -> UnitView:
    return unit(tag, name, pos=pos, energy=energy, health_max=140.0, radius=0.6)


def feedback() -> AutoFeedback:
    f = AutoFeedback(SETTINGS.auto_feedback, PROTOSS)
    f.value_of = {"RAVEN": 300.0, "MEDIVAC": 200.0, "GHOST": 275.0}.get
    return f


def test_feedback_the_caster_with_the_most_energy_one_templar_each() -> None:
    f = feedback()
    raven = caster(500, "RAVEN", (58.0, 50.0), 120.0)
    medivac = caster(501, "MEDIVAC", (58.0, 52.0), 120.0)
    weak = caster(502, "GHOST", (57.0, 48.0), 40.0)  # under min_target_energy
    far = caster(503, "RAVEN", (80.0, 50.0), 200.0)  # out of range
    enemies = [raven, medivac, weak, far]
    snap = snapshot([templar(10, (50.0, 50.0)), templar(11, (50.0, 52.0))], enemies)
    requests = f.find_triggers(snap)
    assert sorted(r.tag for r in requests) == [10, 11]
    # the same energy: the raven (worth more) first, to the nearest templar; one each
    assert {t: c.target_tag for t, c in f._commands.items()} == {10: 500, 11: 501}
    assert f.step(snap.own[10], lease(10, f.id), snap) == Command(FEEDBACK, target_tag=500)
    # the raven was just sent at: another templar takes the medivac, not the raven again
    again = snapshot([templar(11, (50.0, 52.0))], enemies, loop=104)
    assert {t: c.target_tag for t, c in f.choose(again).items()} == {11: 501}


def test_no_feedback_without_energy_or_a_caster() -> None:
    cases = [
        ([templar(10, (50.0, 50.0), energy=40.0)], [caster(500, "RAVEN", (55.0, 50.0), 150.0)]),
        ([templar(10, (50.0, 50.0))], [marine(500, (55.0, 50.0), energy=80.0)]),  # no caster
        ([templar(10, (50.0, 50.0))], [caster(500, "RAVEN", (55.0, 50.0), 20.0)]),
    ]
    for own, enemies in cases:
        assert feedback().find_triggers(snapshot(own, enemies)) == [], (own, enemies)


def test_feedback_ends_once_cast_and_says_its_words() -> None:
    f = feedback()
    raven = caster(500, "RAVEN", (58.0, 50.0), 120.0)
    snap = snapshot([templar(10, (50.0, 50.0))], [raven])
    f.find_triggers(snap)
    sent = f.step(snap.own[10], lease(10, f.id), snap)
    held = lease(10, f.id, step=10, command=sent)
    order = OrderView(FEEDBACK, 500)
    casting = unit(10, "HIGHTEMPLAR", (50.0, 50.0), orders=[order], energy=75.0)
    assert not f.done(casting, held, snapshot([casting], [raven], step=11))
    spent = templar(10, (50.0, 50.0), energy=25.0)
    assert f.done(spent, held, snapshot([spent], [raven], step=12))
    ghost = caster(504, "GHOST", (55.0, 50.0), 90.0)
    assert f.remind(snapshot([templar(10, (50.0, 50.0))], [ghost], loop=200)) == "feedback_ready"
    assert MSG.reminder("feedback_ready") == "可以反馈" and MSG.name("auto_feedback") == "自动反馈"


def oracle(tag: int, pos: tuple[float, float], on: bool = True) -> UnitView:
    buffs = frozenset({"ORACLEWEAPON"}) if on else frozenset()
    return unit(tag, "ORACLE", pos=pos, energy=100.0, is_flying=True, buffs=buffs)


def test_the_beam_goes_off_after_idle_s_with_nothing_on_the_ground_near() -> None:
    loops = int(SETTINGS.auto_beam.idle_s * 22.4)
    lone = [oracle(10, (50.0, 50.0))]
    b = AutoBeam(SETTINGS.auto_beam, PROTOSS)
    assert b.find_triggers(snapshot(lone, loop=100)) == []  # quiet from now
    assert b.find_triggers(snapshot(lone, loop=100 + loops - 4)) == []
    (request,) = b.find_triggers(snapshot(lone, loop=100 + loops + 1))
    assert request.tag == 10
    assert b.step(lone[0], lease(10, b.id), snapshot(lone)) == Command(BEAM_OFF)
    # a drone near: the beam is working
    b = AutoBeam(SETTINGS.auto_beam, PROTOSS)
    drone = unit(500, "DRONE", (54.0, 50.0))
    for loop in (100, 100 + loops + 1):
        assert b.find_triggers(snapshot(lone, [drone], loop=loop)) == []
    # a flier near does not count: the beam cannot hit it
    b = AutoBeam(SETTINGS.auto_beam, PROTOSS)
    flier = unit(500, "OVERLORD", (54.0, 50.0), is_flying=True)
    b.find_triggers(snapshot(lone, [flier], loop=100))
    assert [r.tag for r in b.find_triggers(snapshot(lone, [flier], loop=100 + loops + 1))] == [10]
    # the beam off: nothing to do
    off = [oracle(10, (50.0, 50.0), on=False)]
    b = AutoBeam(SETTINGS.auto_beam, PROTOSS)
    for loop in (100, 100 + loops + 1):
        assert b.find_triggers(snapshot(off, loop=loop)) == []
    assert MSG.reminder("beam_idle") == "先知光束可以关了" and MSG.name("auto_beam")


def adept(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(tag, "ADEPT", pos=pos, health_max=70.0, shield=70.0, shield_max=70.0)


def shade_of(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(tag, "ADEPTPHASESHIFT", pos=pos)


def shades() -> AutoShade:
    s = AutoShade(SETTINGS.auto_shade, PROTOSS)
    values = {"ADEPT": 125.0, "ROACH": 100.0, "STALKER": 50.0}
    s.strength = lambda u: values.get(u.type_name, 50.0)  # type: ignore[method-assign]
    s.counts = lambda u, non_army: u.type_name != "ADEPTPHASESHIFT"  # type: ignore[method-assign]
    return s


def at(
    adepts: list[UnitView], places: list[tuple[float, float]], *more: UnitView
) -> list[UnitView]:
    return [*adepts, *more, *(shade_of(90 + i, p) for i, p in enumerate(places))]


def test_a_shade_into_a_lost_fight_is_cancelled_a_safe_one_not() -> None:
    s = shades()
    adepts = [adept(10, (30.0, 30.0)), adept(11, (30.5, 30.0))]
    born = snapshot(at(adepts, [(30.0, 30.0), (30.5, 30.0)]), loop=100)
    assert s.find_triggers(born) == []  # no enemy near the shades yet
    assert {t: v.adept for t, v in s.shades.items()} == {90: 10, 91: 11}
    roaches = [unit(500 + i, "ROACH", (50.0 + i * 0.5, 30.0)) for i in range(6)]  # 600
    there = snapshot(at(adepts, [(48.0, 30.0), (48.5, 30.0)]), roaches, loop=120)
    assert sorted(r.tag for r in s.find_triggers(there)) == [10, 11]  # 600 vs 250: cancel
    assert s.step(there.own[10], lease(10, s.id), there) == Command(CANCEL_SHIFT)
    assert s.step(there.own[10], lease(10, s.id), there) is None  # once a shade
    # two roaches: 200 vs 250, not clearly lost: the shade goes on
    s = shades()
    s.find_triggers(born)
    two = snapshot(at(adepts, [(48.0, 30.0), (48.5, 30.0)]), roaches[:2], loop=120)
    assert s.find_triggers(two) == []
    # too late: the adepts are about to be there
    s = shades()
    s.find_triggers(born)
    late = 100 + int(SETTINGS.auto_shade.shade_s * 22.4) - 2
    end = snapshot(at(adepts, [(48.0, 30.0), (48.5, 30.0)]), roaches, loop=late)
    assert s.find_triggers(end) == []
    assert MSG.reminder("shade_danger") == "影子那边危险" and MSG.name("auto_shade") == "安全影子"


def test_own_units_already_there_count_for_the_shade() -> None:
    adepts = [adept(10, (30.0, 30.0))]
    roaches = [unit(500 + i, "ROACH", (50.0, 30.0 + i)) for i in range(3)]  # 300
    stalkers = [unit(20 + i, "STALKER", (47.0, 30.0 + i)) for i in range(2)]  # 2 x 50 there
    s = shades()
    s.find_triggers(snapshot(at(adepts, [(30.0, 30.0)]), loop=100))
    alone = snapshot(at(adepts, [(48.0, 30.0)]), roaches, loop=120)
    assert [r.tag for r in s.find_triggers(alone)] == [10]  # 300 vs 125
    s = shades()
    s.find_triggers(snapshot(at(adepts, [(30.0, 30.0)]), loop=100))
    helped = snapshot(at(adepts, [(48.0, 30.0)], *stalkers), roaches, loop=120)
    assert s.find_triggers(helped) == []  # 300 vs 225: not clearly lost


def test_no_cancel_while_the_shade_is_at_its_adept_or_both_spots_are_lost() -> None:
    """The scenario's first run: roaches near the adepts and the shade's start; the shade was
    cancelled at 0.09 s and the adepts died where they stood."""
    adepts = [adept(10, (30.0, 30.0))]
    roaches = [unit(500 + i, "ROACH", (36.0, 30.0 + i)) for i in range(4)]  # near both spots
    s = shades()
    s.find_triggers(snapshot(at(adepts, [(30.0, 30.0)]), roaches, loop=100))
    start = snapshot(at(adepts, [(31.0, 30.0)]), roaches, loop=104)  # 1 away: still here
    assert s.find_triggers(start) == []
    both = snapshot(at(adepts, [(38.0, 30.0)]), roaches, loop=120)  # lost here as well
    assert s.find_triggers(both) == []


# ---------------------------------------------------------------- the shared cast base
# Refactor batch 2 (2026-11-27): the four casts on copilot/micro/cast.py's CastBehavior.


def test_the_four_casts_are_cast_behaviors_with_macro_leases() -> None:
    casts = [
        AutoShield(SETTINGS.auto_shield, PROTOSS),
        AutoFeedback(SETTINGS.auto_feedback, PROTOSS),
        AutoBeam(SETTINGS.auto_beam, PROTOSS),
        AutoShade(SETTINGS.auto_shade, PROTOSS),
    ]
    for c in casts:
        request = c.request(1)
        assert isinstance(c, CastBehavior) and not isinstance(c, MacroBase), c.id
        assert request.macro and request.share and not request.cast, c.id  # as before


def test_the_shade_report_has_the_shared_line_and_the_shades_seen() -> None:
    s = shades()
    adepts = [adept(10, (30.0, 30.0)), adept(11, (30.5, 30.0))]
    s.find_triggers(snapshot(at(adepts, [(30.0, 30.0), (30.5, 30.0)]), loop=100))
    roaches = [unit(500 + i, "ROACH", (50.0 + i * 0.5, 30.0)) for i in range(6)]
    there = snapshot(at(adepts, [(48.0, 30.0), (48.5, 30.0)]), roaches, loop=120)
    s.find_triggers(there)
    s.step(there.own[10], lease(10, s.id), there)
    line = "auto_shade: 1 casts; 0 remind lines; 2 shades"
    assert s.report() == {"line": line, "cast": 1, "lines": 0, "shades": 2}


def test_the_protoss_files_take_the_damage_watch_from_the_shared_module() -> None:
    """copilot/micro/damage.py, not protoss_combat.py's pass-on (left for terran_stim.py)."""
    races = Path(__file__).resolve().parents[1] / "copilot" / "races"
    users = [
        p.name
        for p in sorted(races.glob("protoss_*.py"))
        if p.name != "protoss_combat.py" and "protoss_combat" in p.read_text(encoding="utf-8")
    ]
    assert users == []
