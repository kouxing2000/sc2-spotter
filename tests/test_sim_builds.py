"""The simulated player's worker builds (scenarios/sim_races.py `Hands.build`, `check`;
scenarios/simtest.py `_build_step`), every race: a build order is done once a new structure
stands at its spot, not when it is sent; one not taken (the game refused it) is ordered again at
another spot. 2026-11-27, zvtbane: the drone's Baneling Nest was refused
(CantBuildLocationInvalid) and the player took the step as done, no nest all game."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.coach.build_tracker import BuildStep
from scenarios.sim_profile import load_simtest
from scenarios.sim_races import BAD_SPOT_S, BUILD_SHOW_S, GATHER, Hands, Sent, base_of
from scenarios.simtest import SimPlayer

START = Point2((20.5, 20.5))
CENTER = Point2((60.0, 60.0))


class Group(list[Any]):
    def __call__(self, kinds: Any) -> Group:
        wanted = {kinds} if isinstance(kinds, UnitTypeId) else set(kinds)
        return Group(u for u in self if u.type_id in wanted)

    @property
    def ready(self) -> Group:
        return Group(u for u in self if u.is_ready)

    def closer_than(self, d: float, p: Any) -> Group:
        return Group(u for u in self if u.position.distance_to(p) < d)

    def closest_to(self, p: Any) -> Any:
        return min(self, key=lambda u: u.position.distance_to(p))

    @property
    def center(self) -> Point2:
        n = len(self)
        return Point2((sum(u.position.x for u in self) / n, sum(u.position.y for u in self) / n))

    def find_by_tag(self, tag: int) -> Any:
        return next((u for u in self if u.tag == tag), None)


def mining(worker: Any) -> None:
    """Refused: the worker is back on the minerals (an SCV or probe: its queued gather)."""
    worker._proto.orders = [SimpleNamespace(ability_id=GATHER[worker.type_id].value)]


def thing(tag: int, kind: UnitTypeId, at: Point2, orders: tuple[int, ...] = ()) -> Any:
    def distance_to(p: Any) -> float:
        return float(at.distance_to(p))

    return SimpleNamespace(
        tag=tag,
        type_id=kind,
        position=at,
        is_ready=True,
        is_carrying_resource=False,
        distance_to=distance_to,
        _proto=SimpleNamespace(orders=[SimpleNamespace(ability_id=o) for o in orders]),
    )


RACES = {
    # race: worker, the building, what it needs, its ability
    "terran": (UnitTypeId.SCV, UnitTypeId.BARRACKS, UnitTypeId.SUPPLYDEPOT),
    "protoss": (UnitTypeId.PROBE, UnitTypeId.GATEWAY, UnitTypeId.PYLON),
    "zerg": (UnitTypeId.DRONE, UnitTypeId.BANELINGNEST, UnitTypeId.SPAWNINGPOOL),
}
ABILITY = {
    UnitTypeId.BARRACKS: AbilityId.TERRANBUILD_BARRACKS,
    UnitTypeId.GATEWAY: AbilityId.PROTOSSBUILD_GATEWAY,
    UnitTypeId.BANELINGNEST: AbilityId.ZERGBUILD_BANELINGNEST,
}


def game(race: str) -> tuple[Hands, Any, list[tuple[int, AbilityId, Any]]]:
    """A main with a mining worker and what the building needs; find_placement answers the
    spot nearest `near` that is free (one per 4 cells), as the game does."""
    kind, _, needs = RACES[race]
    hall = thing(100, UnitTypeId.COMMANDCENTER, START)
    worker = thing(1, kind, Point2((25.0, 25.0)), (GATHER[kind].value,))
    need = thing(101, needs, Point2((24.0, 30.0)))
    bot: Any = SimpleNamespace(
        time=0.0,
        start_location=START,
        game_info=SimpleNamespace(map_center=CENTER),
        structures=Group([hall, need]),
        workers=Group([worker]),
        townhalls=Group([hall]),
        mineral_field=Group([thing(500, UnitTypeId.MINERALFIELD, Point2((14.0, 20.0)))]),
        can_afford=lambda _: True,
    )

    async def find_placement(item: Any, near: Point2, **_: Any) -> Point2:
        return Point2((round(near.x / 4) * 4 + 0.5, round(near.y / 4) * 4 + 0.5))

    bot.find_placement = find_placement
    hands = Hands(bot, SimpleNamespace(), race)  # type: ignore[arg-type]
    sent: list[tuple[int, AbilityId, Any]] = []

    async def order(tags: list[int], ability: AbilityId, target: Any = None, **_: Any) -> None:
        sent.append((tags[0], ability, target))
        if ability in ABILITY.values():  # the worker has it from the next observation
            worker._proto.orders = [SimpleNamespace(ability_id=ability.value)]

    hands.order = order  # type: ignore[method-assign,assignment]
    return hands, bot, sent


@pytest.mark.parametrize("race", sorted(RACES))
def test_a_build_the_game_refused_is_ordered_again_at_another_spot(race: str) -> None:
    hands, bot, sent = game(race)
    _, item, _ = RACES[race]
    assert asyncio.run(hands.make(item))  # the order went out
    first = hands.sent
    assert first is not None and sent[0][1] == ABILITY[item]
    bot.time = 1.0
    assert hands.check(first) is False and hands.why == "build ordered"  # on its way
    bot.time = 4.0
    assert hands.check(first) is False  # still: the worker has the order
    mining(bot.workers[0])
    assert hands.check(first) is None and hands.builds_not_taken == 1
    assert hands.why == "build order not taken (1x)"
    sent.clear()
    assert asyncio.run(hands.make(item))  # ordered again
    again = hands.sent
    assert again is not None and again.spot != first.spot  # not where it was refused
    bot.time = 5.0
    bot.structures.append(thing(300, item, again.spot))  # it is there
    assert hands.check(again) is True
    assert hands.check(again) is True  # and stays so for the step that asks again


def test_a_spot_is_avoided_a_while_and_a_spot_on_the_way_too() -> None:
    hands, bot, _ = game("terran")
    assert asyncio.run(hands.make(UnitTypeId.BARRACKS))
    first = hands.sent
    assert first is not None
    assert hands.avoided(first.spot)  # its worker is on its way there
    bot.time = BUILD_SHOW_S + 1.0
    mining(bot.workers[0])
    assert hands.check(first) is None and hands.avoided(first.spot)
    bot.time = BUILD_SHOW_S + 1.0 + BAD_SPOT_S
    assert asyncio.run(hands.make(UnitTypeId.BARRACKS))
    assert hands.sent is not None and hands.sent.spot == first.spot  # long enough ago


def test_a_structure_there_before_the_order_is_not_it() -> None:
    hands, bot, _ = game("terran")
    spot = Point2((40.5, 40.5))
    bot.structures.append(thing(200, UnitTypeId.SUPPLYDEPOT, spot))
    sent = Sent(
        UnitTypeId.BARRACKS, 1, AbilityId.TERRANBUILD_BARRACKS.value, spot, 0.0, frozenset({200})
    )
    bot.time = BUILD_SHOW_S + 1.0
    mining(bot.workers[0])
    assert hands.check(sent) is None  # the depot was there: not the barracks


# ---------------------------------------------------------------- the step (simtest.py)


def step_player(hands: Hands, bot: Any, tracker: Any) -> SimPlayer:
    player = SimPlayer(load_simtest(), "careful", 1, 480.0)
    player.hands = hands
    player._steps = (BuildStep(0, "BARRACKS", "unit", "兵营", "Barracks", supply=10),)
    player._step_due, player._step_ready = 0.0, 0.0
    player._skip_decided = {0: False}
    race = SimpleNamespace(supply_item="SUPPLYDEPOT", same_as=lambda item: {item})
    bot.supply_used = 20
    bot.minerals = 500
    bot.calculate_cost = lambda _: SimpleNamespace(minerals=150, vespene=0)
    bot.copilot = SimpleNamespace(
        holds=[],
        race=race,
        coach=SimpleNamespace(tracker=tracker),
        cfg=SimpleNamespace(coach=SimpleNamespace(build_next=SimpleNamespace(supply_ahead=2))),
        behaviors={},
        switches=SimpleNamespace(mode=lambda name: "auto"),
    )
    return player


def test_the_step_is_done_once_its_building_shows_and_ordered_again_when_refused() -> None:
    """The coach's tracker counts the order as done: the player does not take that for it."""
    hands, bot, sent = game("terran")
    tracker = SimpleNamespace(done=set(), on_order={})
    player = step_player(hands, bot, tracker)
    r = player.results
    assert asyncio.run(player._build_step(bot, 0.25))  # ordered
    tracker.done, tracker.on_order = {0}, {0: 0.0}  # the tracker counts the order
    bot.time = 1.0
    assert not asyncio.run(player._build_step(bot, 0.25)) and player._index == 0
    bot.time = 4.0
    mining(bot.workers[0])  # refused
    sent.clear()
    assert asyncio.run(player._build_step(bot, 0.25))  # ordered again, the tracker says done
    assert [a for _, a, _ in sent][:1] == [AbilityId.TERRANBUILD_BARRACKS]
    assert player._index == 0 and r.steps_done == []
    bot.time = 6.0
    spot = player._sent.spot if player._sent is not None else None
    assert spot is not None
    bot.structures.append(thing(300, UnitTypeId.BARRACKS, spot))
    assert not asyncio.run(player._build_step(bot, 0.25))
    assert r.steps_done == ["0:06 BARRACKS"] and player._index == 1 and r.steps_given_up == []


# ---------------------------------------------------------------- where: the step's words


def words(item: str, say: str, say_en: str = "") -> BuildStep:
    return BuildStep(0, item, "unit", say, item.title(), supply=20, say_en=say_en)


def test_a_steps_words_put_its_building_at_the_natural_or_the_third() -> None:
    """2026-12-15, carrierturtle: "分矿光子炮" is at the natural, as Steven reads it."""
    assert base_of(words("PHOTONCANNON", "分矿光子炮，放在基地前面")) == 1
    assert base_of(words("SHIELDBATTERY", "分矿第二个护盾充能器")) == 1
    assert base_of(words("SHIELDBATTERY", "三矿护盾充能器")) == 2
    assert base_of(words("PHOTONCANNON", "炮", "a photon cannon at the third")) == 2
    assert base_of(words("PHOTONCANNON", "主矿光子炮", "a photon cannon in the main")) is None
    assert base_of(words("PHOTONCANNON", "第三个光子炮", "third Photon Cannon")) is None
    assert base_of(words("NEXUS", "开分矿")) is None  # a town hall: the next expansion
    assert base_of(words("ASSIMILATOR", "分矿气矿")) is None  # a free geyser


NATURAL = Point2((40.5, 20.5))


def natural_game() -> tuple[Hands, Any, list[tuple[int, AbilityId, Any]]]:
    """Protoss with a forge and a natural whose minerals are east of it: its front is west."""
    hands, bot, sent = game("protoss")
    bot.structures.append(thing(102, UnitTypeId.FORGE, Point2((24.0, 34.0))))
    natural = thing(103, UnitTypeId.NEXUS, NATURAL)
    bot.structures.append(natural)
    bot.townhalls.append(natural)
    bot.mineral_field.append(thing(501, UnitTypeId.MINERALFIELD, Point2((47.0, 20.5))))

    async def find_placement(item: Any, near: Point2, **_: Any) -> Point2:
        p = Point2((round(near.x / 4) * 4 + 0.5, round(near.y / 4) * 4 + 0.5))
        while any(s.position.distance_to(p) < 1 for s in bot.structures):
            p = Point2((p.x, p.y + 4))  # taken: the next free one
        return p

    bot.find_placement = find_placement
    return hands, bot, sent


def test_a_cannon_at_the_natural_waits_for_a_pylon_there_then_stands_by_it() -> None:
    hands, bot, sent = natural_game()
    cannon = UnitTypeId.PHOTONCANNON
    assert not asyncio.run(hands.make(cannon, base=1))  # not done: a pylon there first
    assert hands.why == "a pylon there first" and hands.sent is None
    (_, ability, pylon_spot), back = sent  # then back to mining (queued)
    assert back[1] == GATHER[UnitTypeId.PROBE]
    assert ability == AbilityId.PROTOSSBUILD_PYLON
    assert pylon_spot.distance_to(NATURAL) < 7 and pylon_spot.x < NATURAL.x  # in front
    sent.clear()
    assert not asyncio.run(hands.make(cannon, base=1))  # on its way: no second pylon
    assert hands.why == "waiting for the pylon there" and not sent
    pylon = thing(300, UnitTypeId.PYLON, pylon_spot)
    bot.structures.append(pylon)
    pylon.is_ready = False
    assert not asyncio.run(hands.make(cannon, base=1)) and not sent  # still building
    pylon.is_ready = True
    assert asyncio.run(hands.make(cannon, base=1))
    assert hands.sent is not None and hands.sent.item == cannon
    assert hands.sent.spot.distance_to(pylon_spot) <= 4  # powered, by the natural's pylon
    assert sent[0][1] == AbilityId.PROTOSSBUILD_PHOTONCANNON


def test_without_a_natural_yet_the_cannon_goes_in_the_main() -> None:
    hands, bot, _ = game("protoss")
    bot.structures.append(thing(102, UnitTypeId.FORGE, Point2((24.0, 34.0))))
    assert asyncio.run(hands.make(UnitTypeId.PHOTONCANNON, base=1))
    assert hands.sent is not None and hands.sent.spot.distance_to(START) < 15
