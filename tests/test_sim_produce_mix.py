"""The simulated player's army production follows the build's army shares (scenarios/simtest.py
`_produce_one`): the type furthest below its share waits for its minerals instead of a cheaper
one over its share, and the warp-ins of one look go to different spots (scenarios/sim_races.py
`warp_points`). 2026-12-04, the adept practice build (ADEPT 12, SENTRY 2, VOIDRAY 1): 40
sentries ordered to 21 adepts, the 50-mineral sentry bought each time the money passed 50 on
its way to an adept's 100, and most warp-ins refused (the second of a look went to the first
one's spot), so adepts "never came" and were left 60 s at a time (runs
simtest-protoss-20261204-191849, -192439)."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from types import SimpleNamespace
from typing import Any

from sc2.ids.unit_typeid import UnitTypeId

from scenarios.sim_profile import load_simtest
from scenarios.simtest import SimPlayer

COSTS = {
    "ADEPT": (100, 25),
    "SENTRY": (50, 100),
    "VOIDRAY": (250, 150),
    "MARINE": (50, 0),
    "SIEGETANK": (150, 125),
}
ADEPT_MIX = {"ADEPT": 12.0, "SENTRY": 2.0, "VOIDRAY": 1.0}


class FakeHands:
    human = SimpleNamespace(sent=[])

    def __init__(self, makeable: set[str] | None = None) -> None:
        self.made: list[str] = []
        self.makeable = makeable

    async def make(self, kind: UnitTypeId, at_home: bool = False) -> bool:
        self.made.append(kind.name)
        return True

    def could_make(self, kind: UnitTypeId) -> bool:
        return self.makeable is None or kind.name in self.makeable


def produce(
    army: dict[str, float],
    have: dict[str, float],
    minerals: int,
    gas: int = 300,
    floor: int = 50,
    makeable: set[str] | None = None,
) -> str | None:
    bot: Any = SimpleNamespace(
        minerals=minerals,
        vespene=gas,
        time=0.0,
        calculate_cost=lambda u: SimpleNamespace(
            minerals=COSTS[u.name][0], vespene=COSTS[u.name][1]
        ),
    )
    player = SimPlayer(load_simtest(), "careful", 1, 480.0)
    player.hands = FakeHands(makeable)  # type: ignore[assignment]
    counts: defaultdict[str, float] = defaultdict(float, have)
    weight = sum(army.values())
    total = sum(counts[u] for u in army) + 1
    return asyncio.run(player._produce_one(bot, army, counts, weight, total, floor))


def test_the_adept_below_its_share_is_waited_for_not_a_sentry_over_its_share() -> None:
    have = {"ADEPT": 10.0, "SENTRY": 2.0, "VOIDRAY": 1.0}  # adepts 10 of 11.2
    assert produce(ADEPT_MIX, have, minerals=140) is None  # 90 after the floor: wait
    assert produce(ADEPT_MIX, have, minerals=160) == "ADEPT"


def test_a_cheaper_type_still_below_its_share_is_made_meanwhile() -> None:
    have = {"ADEPT": 10.0, "SENTRY": 0.0, "VOIDRAY": 1.0}  # sentries 0 of 1.5
    assert produce(ADEPT_MIX, have, minerals=140) == "SENTRY"


def test_no_wait_for_a_unit_with_no_maker() -> None:
    """Colossi before the robotics bay (2026-12-01, blinkcolossus): the money is not held."""
    have = {"ADEPT": 10.0, "SENTRY": 2.0, "VOIDRAY": 1.0}
    assert produce(ADEPT_MIX, have, minerals=140, makeable={"SENTRY"}) == "SENTRY"


def test_two_warp_ins_of_one_look_go_to_two_spots() -> None:
    """The game answers can_place before the first warp-in lands: the second went to the same
    spot and was refused (2026-12-04, adept: 23 of 74 warp-in orders came)."""
    from sc2.ids.ability_id import AbilityId
    from sc2.position import Point2

    from scenarios.sim_races import WARP_REORDER_S, Hands

    def building(tag: int, kind: UnitTypeId, at: tuple[float, float]) -> Any:
        return SimpleNamespace(
            tag=tag,
            type_id=kind,
            is_ready=True,
            position=Point2(at),
            distance_to=lambda p, at=at: Point2(at).distance_to(p),
        )

    class Group(list[Any]):
        def __call__(self, kinds: Any) -> Group:
            wanted = {kinds} if isinstance(kinds, UnitTypeId) else set(kinds)
            return Group(u for u in self if u.type_id in wanted)

        @property
        def ready(self) -> Group:
            return self

    gates = [
        building(1, UnitTypeId.WARPGATE, (30.5, 30.5)),
        building(2, UnitTypeId.WARPGATE, (34.5, 30.5)),
    ]
    core = building(3, UnitTypeId.CYBERNETICSCORE, (30.5, 34.5))
    pylon = building(4, UnitTypeId.PYLON, (40.0, 40.0))

    async def abilities(units: list[Any]) -> list[list[AbilityId]]:
        return [[AbilityId.TRAINWARP_ADEPT] for _ in units]

    async def can_place(ability: Any, points: list[Point2]) -> list[bool]:
        return [True] * len(points)  # this observation's answer: every spot open

    bot: Any = SimpleNamespace(
        structures=Group([*gates, core, pylon]),
        start_location=Point2((20.0, 20.0)),
        state=SimpleNamespace(game_loop=100, psionic_matrix=SimpleNamespace(covers=lambda p: True)),
        in_pathing_grid=lambda p: True,
        get_available_abilities=abilities,
        can_place=can_place,
        can_afford=lambda _: True,
        time=60.0,
    )
    hands = Hands(bot, SimpleNamespace(), "protoss")  # type: ignore[arg-type]
    sent: list[tuple[int, Any]] = []

    async def order(tags: list[int], ability: AbilityId, target: Any = None, **_: Any) -> None:
        sent.append((tags[0], target))

    hands.order = order  # type: ignore[method-assign]
    assert asyncio.run(hands.warp_in(UnitTypeId.ADEPT))
    assert asyncio.run(hands.warp_in(UnitTypeId.ADEPT))
    assert [g for g, _ in sent] == [1, 2] and sent[0][1].distance_to(sent[1][1]) >= 1.5
    bot.time += WARP_REORDER_S
    bot.state.game_loop += 50
    assert hands._warped == [(sent[0][1], 60.0), (sent[1][1], 60.0)]
    assert asyncio.run(hands.warp_in(UnitTypeId.ADEPT))  # later: the first spot again
    assert sent[2] == (1, sent[0][1])


def test_waiting_for_gas_the_others_go_on() -> None:
    """A tank short of gas: marines over their share are made (gas can take long)."""
    army = {"SIEGETANK": 3.0, "MARINE": 20.0}
    have = {"SIEGETANK": 0.0, "MARINE": 10.0}
    assert produce(army, have, minerals=400, gas=50) == "MARINE"
    assert produce(army, have, minerals=140, gas=200) is None  # short of minerals: wait
