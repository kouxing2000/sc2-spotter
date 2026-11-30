"""auto_prismatic: void rays turn on Prismatic Alignment against armored targets (Steven,
2026-11-29: "可以加自动开启"; deviation 197). copilot/races/protoss_prismatic.py."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import fakes
from fakes import config, snapshot, unit
from sc2.data import Attribute
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.messages import load_messages
from copilot.lease.models import Command
from copilot.races import get_race
from copilot.races.protoss import ProtossConfig
from copilot.races.protoss_prismatic import ALIGN, ALIGNED, AutoPrismatic
from copilot.snapshot import OrderView, Snapshot, UnitView

PROTOSS = get_race("protoss")
PLAYED = config({"game": {"race": "protoss"}}).for_race()
SETTINGS = PLAYED.races["protoss"]
assert isinstance(SETTINGS, ProtossConfig)
CFG = SETTINGS.auto_prismatic
ARMORED = frozenset({"ROACH", "STALKER", "SPINECRAWLER"})
MOVE = AbilityId.MOVE_MOVE.value
ATTACK = AbilityId.ATTACK_ATTACK.value


def void_ray(
    tag: int, pos: tuple[float, float], *orders: OrderView, aligned: bool = False
) -> UnitView:
    buffs = frozenset({ALIGNED}) if aligned else frozenset()
    # the game data gives the void ray no weapon: its ranges read 0 (the scenario's first run)
    return unit(tag, "VOIDRAY", pos, orders, is_flying=True, radius=1.0, buffs=buffs)


def roach(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(tag, "ROACH", pos, health_max=145.0, radius=0.625)


def ling(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(tag, "ZERGLING", pos, health_max=35.0, radius=0.375)


def stalker(tag: int, pos: tuple[float, float]) -> UnitView:
    return unit(tag, "STALKER", pos, health_max=80.0, shield=80.0, radius=0.625)


def prism() -> AutoPrismatic:
    b = AutoPrismatic(CFG, PROTOSS)
    b.armored = ARMORED  # bot_query reads them from the game data
    return b


def listed(b: AutoPrismatic, snap: Snapshot, *tags: int, ok: bool = True) -> None:
    """The game's answer for these void rays, as bot_query keeps it."""
    for tag in tags:
        b.available[tag] = (snap.loop, ok)


FLEET = [void_ray(10 + i, (30.0 + i, 30.0), OrderView(ATTACK, target_tag=500)) for i in range(3)]
ROACHES = [roach(500 + i, (35.0, 29.0 + i)) for i in range(3)]  # 435 life, all within 6 + 1


def test_a_fleet_on_roaches_aligns_at_once_once_the_game_lists_the_cast() -> None:
    b = prism()
    snap = snapshot(FLEET, ROACHES, loop=100)
    assert b.choose(snap) == {}  # not asked yet
    assert b.asking == {10, 11, 12}  # bot_query asks the game about these
    listed(b, snap, 10, 11, 12)
    assert b.choose(snap) == {t: Command(ALIGN) for t in (10, 11, 12)}
    requests = b.find_triggers(snap)
    assert sorted(r.tag for r in requests) == [10, 11, 12]
    r = requests[0]
    assert r.cast and r.macro and r.restore == "keep" and r.priority == 47
    lease = fakes.lease(b.id, 10, priority=47, restore="keep")
    assert b.step(snap.own[10], lease, snap) == Command(ALIGN)
    assert b.step(snap.own[10], lease, snap) is None  # one cast a lease
    # cast: not again before the buff shows (pending_s), and the game is asked again later
    again = snapshot(FLEET, ROACHES, loop=104)
    assert 10 not in b.choose(again) and 10 not in b.asking and 10 not in b.available
    aligned = [void_ray(10, (30.0, 30.0), aligned=True), *FLEET[1:]]
    listed(b, again, 10)
    assert 10 not in b.choose(snapshot(aligned, ROACHES, loop=200))  # the buff is on


def test_nothing_without_armored_enough_or_in_reach() -> None:
    b = prism()
    lings = [ling(500 + i, (35.0, 29.0 + i)) for i in range(8)]
    snap = snapshot(FLEET, lings, loop=100)
    listed(b, snap, 10, 11, 12)
    assert b.choose(snap) == {} and b.asking == set()  # light only: nobody casts
    lone = snapshot(FLEET, [stalker(500, (35.0, 30.0))], loop=100)  # 160 < 250
    assert b.choose(lone) == {} and b.asking == set()
    two = snapshot(FLEET, [stalker(500, (35.0, 30.0)), stalker(501, (35.0, 31.0))], loop=100)
    assert sorted(b.choose(two)) == [10, 11, 12]  # 320: worth it
    far = snapshot(FLEET, [roach(500 + i, (50.0, 30.0 + i)) for i in range(3)], loop=100)
    assert b.choose(far) == {}  # 18 away: not engaged
    hidden = [
        unit(500 + i, "ROACH", (35.0, 30.0 + i), health_max=145.0, is_burrowed=True)
        for i in range(3)
    ]
    assert b.choose(snapshot(FLEET, hidden, loop=100)) == {}
    unseen = snapshot(FLEET, ROACHES, loop=100, enemy_unseen=[500, 501, 502])
    assert b.choose(unseen) == {}
    b.armored = None  # the game data not read yet
    assert b.choose(snap) == {}


def test_a_defense_structure_counts_and_the_group_adds_up() -> None:
    b = prism()
    spine = unit(600, "SPINECRAWLER", (35.0, 30.0), is_structure=True, health_max=300.0, radius=1.0)
    snap = snapshot(FLEET, enemy_defense=[spine], loop=100)
    listed(b, snap, 10, 11, 12)
    assert sorted(b.choose(snap)) == [10, 11, 12]
    # two roaches near two different void rays of one group: 290 together
    spread = [void_ray(10, (30.0, 30.0)), void_ray(11, (36.0, 30.0)), void_ray(12, (50.0, 30.0))]
    two = [roach(500, (25.0, 30.0)), roach(501, (41.0, 30.0))]
    snap = snapshot(spread, two, loop=100)
    listed(b, snap, 10, 11, 12)
    assert sorted(b.choose(snap)) == [10, 11]  # 12 is 14 from 11: another group, nothing near


def test_a_moving_void_ray_does_not_cast_its_group_does() -> None:
    b = prism()
    pulled = void_ray(10, (30.0, 30.0), OrderView(MOVE, target_point=(10.0, 10.0)))
    right_click = void_ray(
        11, (31.0, 30.0), OrderView(AbilityId.SMART.value, target_point=(10.0, 10.0))
    )
    idle = void_ray(12, (32.0, 30.0))
    holding = void_ray(13, (32.0, 31.0), OrderView(AbilityId.HOLDPOSITION_HOLD.value))
    snap = snapshot([pulled, right_click, idle, holding], ROACHES, loop=100)
    listed(b, snap, 10, 11, 12, 13)
    assert sorted(b.choose(snap)) == [12, 13]


def test_on_cooldown_or_an_old_answer_no_cast() -> None:
    b = prism()
    snap = snapshot(FLEET, ROACHES, loop=100)
    listed(b, snap, 10, 11, 12, ok=False)  # on cooldown: the game does not list it
    assert b.choose(snap) == {} and b.asking == {10, 11, 12}
    listed(b, snap, 10, 11, 12)
    late = snapshot(FLEET, ROACHES, loop=100 + int(CFG.answer_s * 22.4) + 2)
    assert b.choose(late) == {}  # the answer is too old


class FakeBot:
    """What bot_query reads: the game data's attributes, our units, the game's answer."""

    def __init__(self, tags: list[int], listed: bool = True) -> None:
        self.game_data = SimpleNamespace(
            units={
                UnitTypeId.ROACH.value: SimpleNamespace(attributes=[Attribute.Armored]),
                UnitTypeId.ZERGLING.value: SimpleNamespace(attributes=[Attribute.Light]),
                UnitTypeId.SPINECRAWLER.value: SimpleNamespace(
                    attributes=[Attribute.Armored, Attribute.Structure]
                ),
            }
        )
        self.units = [SimpleNamespace(tag=t) for t in tags]
        self.listed = listed
        self.asked: list[list[int]] = []

    async def get_available_abilities(self, units: list[Any]) -> list[list[AbilityId]]:
        self.asked.append([u.tag for u in units])
        ability = AbilityId.EFFECT_VOIDRAYPRISMATICALIGNMENT
        return [[AbilityId.ATTACK_ATTACK, *([ability] if self.listed else [])] for _ in units]


def test_bot_query_reads_the_armored_types_and_asks_only_who_would_cast() -> None:
    b = AutoPrismatic(CFG, PROTOSS)
    bot = FakeBot([10, 11, 12, 99])
    asyncio.run(b.bot_query(bot))
    assert b.armored == {"ROACH", "SPINECRAWLER"} and bot.asked == []  # nobody to ask yet
    snap = snapshot(FLEET, ROACHES, loop=100)
    assert b.choose(snap) == {}
    asyncio.run(b.bot_query(bot))
    assert bot.asked == [[10, 11, 12]]
    assert sorted(b.choose(snapshot(FLEET, ROACHES, loop=102))) == [10, 11, 12]
    # again within ask_every_s: no second question; a new void ray is asked at once
    asyncio.run(b.bot_query(bot))
    assert len(bot.asked) == 1
    b.asking.add(99)
    asyncio.run(b.bot_query(bot))
    assert bot.asked[-1] == [10, 11, 12, 99]
    # on cooldown: not listed
    cool = FakeBot([10], listed=False)
    b = AutoPrismatic(CFG, PROTOSS)
    asyncio.run(b.bot_query(cool))
    b.choose(snap)
    asyncio.run(b.bot_query(cool))
    assert b.available[10][1] is False and b.choose(snapshot(FLEET, ROACHES, loop=102)) == {}


def test_the_auto_line_once_when_it_casts_and_the_remind_line() -> None:
    b = prism()
    snap = snapshot(FLEET, ROACHES, loop=100)
    listed(b, snap, 10, 11, 12)
    b.find_triggers(snap)
    assert b.notice(snap) is None  # nothing cast yet
    for tag in (10, 11, 12):
        b.step(snap.own[tag], fakes.lease(b.id, tag, priority=47, restore="keep"), snap)
    assert b.notice(snap) == "prismatic_on"
    assert b.screen == "AI-prism: 3 void rays aligned" and b.screen.isascii()
    assert b.notice(snap) is None and b.screen is None  # once
    later = snapshot(FLEET, ROACHES, loop=200, step=20)
    b._commands[10] = Command(ALIGN)  # another cast 4.5 s later
    assert b.step(later.own[10], fakes.lease(b.id, 10, priority=47, restore="keep"), later)
    assert b.notice(later) is None  # within notice_cooldown_s
    assert b.report() == {
        "cast": 4,
        "groups": 2,
        "lines": 0,
        "line": "auto_prismatic: 4 void rays aligned in 2 steps; 0 remind lines",
    }
    r = prism()
    listed(r, snap, 10, 11, 12)
    assert r.remind(snap) == "prismatic_ready" and r.remind(snap) is None  # remind_cooldown_s
    zh, en = load_messages(race="protoss"), load_messages(race="protoss", language="en")
    assert (
        zh.reminder("prismatic_on") == "棱光校准" and zh.reminder("prismatic_ready") == "开棱光校准"
    )
    assert en.reminder("prismatic_on") == "Void Rays aligned"
    assert en.reminder("prismatic_ready") == "Prismatic Alignment"
    assert zh.name("auto_prismatic") == "自动棱光校准"


def test_the_config_defaults_and_the_chat_words() -> None:
    assert CFG.mode == "auto" and CFG.label == "AI-prism" and CFG.restore == "keep"
    assert (CFG.duration_s, CFG.cooldown_s, CFG.range) == (14.3, 43.0, 6.0)  # unverified
    words = {w for w, b in PROTOSS.chat_words.items() if b == "auto_prismatic"}
    assert words == {"prismatic", "align", "voidray"}


def test_no_answer_from_the_game_no_cast_and_no_crash() -> None:
    class Failing(FakeBot):
        async def get_available_abilities(self, units: list[Any]) -> list[list[AbilityId]]:
            raise RuntimeError("the game did not answer")

    b = prism()
    snap = snapshot(FLEET, ROACHES, loop=100)
    b.choose(snap)
    asyncio.run(b.bot_query(Failing([10, 11, 12])))
    assert b.available == {} and b.choose(snapshot(FLEET, ROACHES, loop=102)) == {}
