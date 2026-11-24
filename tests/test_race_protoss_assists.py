"""The Protoss assists Steven approved 2026-11-24: auto_shield (Guardian Shield) and buildings
without power (the coach's line and auto_supply's repower pylon). Battery Overcharge is parked:
SC2 5.0.17 has no such nexus ability (docs/races/protoss.md P15)."""

from __future__ import annotations

import asyncio
import math
from typing import Any

from fakes import config, snapshot, unit
from test_race_protoss_placement import FakePlacementBot

from copilot.coach.messages import load_messages
from copilot.lease.models import Command, IssuedCommand, Lease, OrderSnapshot
from copilot.races import get_race
from copilot.races.protoss import ProtossConfig
from copilot.races.protoss_coach import ProtossCoach
from copilot.races.protoss_combat import DamageWatch
from copilot.races.protoss_placement import repower_spot
from copilot.races.protoss_shield import GUARDIAN, AutoShield
from copilot.races.protoss_supply import ProtossSupply
from copilot.snapshot import OrderView, Snapshot, UnitView

PROTOSS = get_race("protoss")
PLAYED = config({"game": {"race": "protoss"}}).for_race()
SETTINGS = PLAYED.races["protoss"]
assert isinstance(SETTINGS, ProtossConfig)
MSG = load_messages(race="protoss")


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


def ling(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(tag, "ZERGLING", pos=pos, ground_range=0.1, radius=0.375)


def marine(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(tag, "MARINE", pos=pos, ground_range=5.0, radius=0.375)


def lease(
    tag: int, behavior: str, step: int | None = None, command: Command | None = None
) -> Lease:
    out = Lease(tag, behavior, 30, 100, 11, OrderSnapshot(None), "keep")
    if step is not None and command is not None:
        out.last_issued = IssuedCommand(tag, command, 100, step)
    return out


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
    return unit(tag, "STALKER", pos=pos, health_max=80.0, shield=shield, **kw)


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
    assert line.text == "建筑没电了，副驾补水晶塔" and line.keys is None and line.priority == 70
    assert coach.make_line == "No power: 2 buildings"
    assert said(5.0) == []  # cooldown
    coach.unpowered_all = {300, 301, 302}
    third = [*base, gateway(302, (48.5, 40.5))]
    said(6.0, own=third)
    (more,) = said(7.2, "remind", third)  # one more lost power: at once
    assert more.text == "建筑没电了，补个水晶塔" and more.keys == "B E"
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
    assert s.report() == {"casts": 0, "line": "guardian shield: 0 cast"}
    first, now = shot(
        [sentry(10, (50.0, 50.0))], [marine(500, (55.0, 51.0)), marine(501, (55.5, 50.0))]
    )
    s.find_triggers(first)
    s.find_triggers(now)
    s.step(now.own[10], lease(10, s.id), now)
    assert s.report()["line"] == "guardian shield: 1 cast"


def test_the_spot_reads_dark_buildings_from_the_bot_itself() -> None:
    """A pylon that just died drops supply in the same step: the supply pylon's spot must
    already be the repower one (find_spot runs before bot_query; protoss_repower)."""
    from test_race_protoss_placement import thing

    bot = FakePlacementBot()
    bot.structures.append(thing("GATEWAY", 20.5, 44.5, 1.5, tag=300, is_powered=False))
    s = supply()
    assert s.repower_targets == []  # the pipeline has not seen it yet
    spot = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert spot is not None and math.dist(spot, (20.5, 44.5)) <= 6.0  # (40, 40) is planned
    assert bot.events[-1][1]["tier"] == "repower" and s.unpowered_now == {300}
