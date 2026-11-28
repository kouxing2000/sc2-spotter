"""The simulated player's hands on Terran builds (scenarios/sim_races.py): the add-on swap a
build asks for (tvtstd), and requirements met by what a building turns into (minedrop's
Engineering Bay with both command centers orbital). 2026-11-27, the Terran session."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from scenarios.sim_races import Hands, has_ready


class Group(list[Any]):
    @property
    def ready(self) -> Group:
        return Group(u for u in self if u.is_ready)


class Structures(Group):
    def __call__(self, kinds: Any) -> Group:
        wanted = {kinds} if isinstance(kinds, UnitTypeId) else set(kinds)
        return Group(u for u in self if u.type_id in wanted)

    def find_by_tag(self, tag: int) -> Any:
        return next((u for u in self if u.tag == tag), None)


def unit(
    tag: int,
    kind: UnitTypeId,
    addon: int = 0,
    techlab: bool = False,
    reactor: bool = False,
    orders: tuple[int, ...] = (),
    at: tuple[float, float] = (0.0, 0.0),
) -> Any:
    return SimpleNamespace(
        tag=tag,
        type_id=kind,
        is_ready=True,
        is_flying=False,
        has_add_on=bool(addon),
        add_on_tag=addon,
        has_techlab=techlab,
        has_reactor=reactor,
        position=Point2(at),
        _proto=SimpleNamespace(orders=[SimpleNamespace(ability_id=o) for o in orders]),
    )


def hands_for(*structures: Any) -> tuple[Hands, Any, list[tuple[int, AbilityId, Any]]]:
    bot = SimpleNamespace(structures=Structures(structures), time=0.0, can_afford=lambda _: True)
    hands = Hands.__new__(Hands)
    hands.bot = bot  # type: ignore[assignment]
    hands.race = "terran"
    hands.why = ""
    hands.actions = 0
    hands._ordered = {}
    hands._swap = None
    hands._addon_sent = {}
    hands.addons_not_taken = 0
    sent: list[tuple[int, AbilityId, Any]] = []

    async def order(tags: list[int], ability: AbilityId, target: Any = None, **_: Any) -> None:
        sent.append((tags[0], ability, target))

    hands.order = order  # type: ignore[method-assign,assignment]
    return hands, bot, sent


def tvtstd_at_the_swap(starport_busy: bool = False) -> tuple[Any, ...]:
    """One barracks on a reactor, a starport on a tech lab (tvtstd at 71 supply)."""
    busy = (AbilityId.STARPORTTRAIN_VIKINGFIGHTER.value,) if starport_busy else ()
    barracks = unit(1, UnitTypeId.BARRACKS, addon=11, reactor=True, at=(40.5, 30.5))
    starport = unit(2, UnitTypeId.STARPORT, addon=12, techlab=True, orders=busy, at=(46.5, 36.5))
    reactor = unit(11, UnitTypeId.BARRACKSREACTOR, at=(43.0, 30.0))
    techlab = unit(12, UnitTypeId.STARPORTTECHLAB, at=(49.0, 36.0))
    return barracks, starport, reactor, techlab


def fly(building: Any, kind: UnitTypeId) -> None:
    building.type_id, building.is_flying = kind, True
    building._proto.orders = []


def test_a_tech_lab_step_with_the_barracks_on_a_reactor_swaps_with_the_starport() -> None:
    """tvtstd's "swap barracks to tech lab": the player gave it up, "no maker free"."""
    barracks, starport, reactor, techlab = tvtstd_at_the_swap()
    hands, bot, sent = hands_for(barracks, starport, reactor, techlab)
    assert not asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB))
    assert sent == [(1, AbilityId.LIFT_BARRACKS, None), (2, AbilityId.LIFT_STARPORT, None)]
    assert hands.why == "swapping add-ons"
    sent.clear()
    bot.time = 1.0
    fly(barracks, UnitTypeId.BARRACKSFLYING)
    assert not asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB)) and not sent  # still lifting
    bot.time = 2.0
    fly(starport, UnitTypeId.STARPORTFLYING)
    assert asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB))
    assert sent == [
        (1, AbilityId.LAND_BARRACKS, Point2((46.5, 36.5))),  # onto the starport's tech lab
        (2, AbilityId.LAND_STARPORT, Point2((40.5, 30.5))),  # onto the barracks' reactor
    ]
    assert hands._swap is None


def test_the_swap_waits_for_both_buildings_and_keeps_production_off_them() -> None:
    barracks, starport, reactor, techlab = tvtstd_at_the_swap(starport_busy=True)
    hands, bot, sent = hands_for(barracks, starport, reactor, techlab)
    assert not asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB)) and not sent
    assert hands.held(1) and hands.held(2) and not hands.held(11)
    bot.time = 10.0  # the step stopped looking (given up): production may use them again
    assert not hands.held(2)
    starport._proto.orders = []
    techlab._proto.orders = [
        SimpleNamespace(
            ability_id=AbilityId.STARPORTTECHLABRESEARCH_RESEARCHRAVENINTERFERENCEMATRIX.value
        )
    ]
    assert not asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB)) and not sent  # research
    techlab._proto.orders = []
    assert not asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB))
    assert [a for _, a, _ in sent] == [AbilityId.LIFT_BARRACKS, AbilityId.LIFT_STARPORT]


def test_a_bare_barracks_gets_the_tech_lab_and_a_busy_one_is_waited_for() -> None:
    """minedrop: a second barracks without an add-on; no swap even while it is busy."""
    barracks, starport, reactor, techlab = tvtstd_at_the_swap()
    busy = (AbilityId.BARRACKSTRAIN_MARINE.value,)
    second = unit(3, UnitTypeId.BARRACKS, orders=busy, at=(40.5, 24.5))
    hands, _, sent = hands_for(barracks, starport, reactor, techlab, second)
    assert not asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB)) and not sent
    assert hands._swap is None
    second._proto.orders = []
    assert not asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB))  # ordered: not done yet
    assert sent == [(3, AbilityId.BUILD_TECHLAB_BARRACKS, None)]
    second._proto.orders = [SimpleNamespace(ability_id=AbilityId.BUILD_TECHLAB_BARRACKS.value)]
    assert asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB))  # it shows: done
    assert len(sent) == 1


def test_an_add_on_order_that_never_shows_is_sent_again_not_counted() -> None:
    """minedrop 2026-11-27: the Factory Tech Lab step was done at the order; the factory
    trained a widow mine instead and never had a tech lab."""
    factory = unit(5, UnitTypeId.FACTORY, at=(50.5, 30.5))
    hands, bot, sent = hands_for(factory)
    assert not asyncio.run(hands.addon(UnitTypeId.FACTORYTECHLAB))
    assert sent == [(5, AbilityId.BUILD_TECHLAB_FACTORY, None)]
    assert hands.why == "add-on ordered"
    bot.time = 1.0  # production looks: the factory was just ordered, it is left alone
    assert bot.time - hands._ordered[5] < 5.0
    bot.time = 6.0  # nothing showed: ordered again
    assert not asyncio.run(hands.addon(UnitTypeId.FACTORYTECHLAB))
    assert len(sent) == 2 and hands.addons_not_taken == 1
    factory.has_add_on, factory.add_on_tag = True, 15
    assert asyncio.run(hands.addon(UnitTypeId.FACTORYTECHLAB))


def test_no_tech_lab_to_take_no_swap() -> None:
    barracks, _, reactor, _ = tvtstd_at_the_swap()
    hands, _, sent = hands_for(barracks, reactor)
    assert not asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB)) and not sent
    assert hands.why == "no add-on to swap"


def test_an_orbital_is_a_command_center_and_a_lowered_depot_a_depot() -> None:
    _, bot, _ = hands_for(
        unit(1, UnitTypeId.ORBITALCOMMAND), unit(2, UnitTypeId.SUPPLYDEPOTLOWERED)
    )
    assert has_ready(bot, UnitTypeId.COMMANDCENTER)
    assert has_ready(bot, UnitTypeId.SUPPLYDEPOT)
    assert not has_ready(bot, UnitTypeId.BARRACKS)
    assert has_ready(bot, UnitTypeId.ORBITALCOMMAND)


def test_production_leaves_the_steps_gas_while_it_saves() -> None:
    """minedrop 2026-11-27: combat shield (100/100) given up "not affordable" after 60 s of
    marauders, medivacs and mines taking the gas; the player kept only the step's minerals."""
    from collections import defaultdict

    from scenarios.sim_profile import load_simtest
    from scenarios.simtest import SimPlayer

    made: list[str] = []

    class FakeHands:
        human = SimpleNamespace(sent=[])

        async def make(self, kind: UnitTypeId, at_home: bool = False) -> bool:
            made.append(kind.name)
            return True

    costs = {"MARINE": (50, 0), "MARAUDER": (100, 25)}
    bot: Any = SimpleNamespace(
        minerals=600,
        vespene=110,
        time=0.0,
        calculate_cost=lambda u: SimpleNamespace(
            minerals=costs[u.name][0], vespene=costs[u.name][1]
        ),
    )
    player = SimPlayer(load_simtest(), "careful", 1, 480.0)
    player.hands = FakeHands()  # type: ignore[assignment]
    army = {"MARAUDER": 1.0, "MARINE": 1.0}
    have: defaultdict[str, float] = defaultdict(float)
    have["MARINE"] = 5.0  # marauders are furthest below their share

    def one(gas_floor: int) -> str | None:
        return asyncio.run(player._produce_one(bot, army, have, 2.0, 6.0, 150, gas_floor))

    assert one(100) == "MARINE"  # a marauder would leave 85 gas of the step's 100
    assert one(0) == "MARAUDER"
    bot.vespene = 125
    assert one(100) == "MARAUDER"
