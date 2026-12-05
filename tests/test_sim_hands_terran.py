"""The simulated player's hands on Terran builds (scenarios/sim_races.py): the add-on swap a
build asks for (tvtstd; 2026-12-04 the swap steps by their words, hellbanshee's factory onto the
barracks reactor), the tech lab a step's stim or tank needs, placement that keeps every
production building's add-on spot free, and requirements met by what a building turns into
(minedrop's Engineering Bay with both command centers orbital). 2026-11-27, the Terran session."""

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

    def __or__(self, other: Any) -> Group:  # type: ignore[override]
        return Group([*self, *other])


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
        is_structure=True,
        is_flying=False,
        has_add_on=bool(addon),
        add_on_tag=addon,
        has_techlab=techlab,
        has_reactor=reactor,
        position=Point2(at),
        _proto=SimpleNamespace(orders=[SimpleNamespace(ability_id=o) for o in orders]),
    )


def hands_for(*structures: Any) -> tuple[Hands, Any, list[tuple[int, AbilityId, Any]]]:
    bot = SimpleNamespace(
        structures=Structures(structures),
        units=Structures([]),
        time=0.0,
        can_afford=lambda _: True,
    )
    hands = Hands.__new__(Hands)
    hands.bot = bot  # type: ignore[assignment]
    hands.race = "terran"
    hands.why = ""
    hands.actions = 0
    hands._ordered = {}
    hands._swap = None
    hands._addon_sent = {}
    hands.addons_not_taken = 0
    hands.notes = []
    hands._refused = {}
    hands.worker = UnitTypeId.SCV
    hands._builds = []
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


# ---------------------------------------------------------------- swaps the build asks for


def swaps(key: str) -> list[tuple[str, str | None]]:
    from copilot.coach.build_tracker import load_build
    from scenarios.sim_races import is_swap, swap_donor

    steps = load_build(f"builds/terran/{key}.yaml").steps
    out = []
    for step in steps:
        if is_swap(step):
            donor = swap_donor(steps, step)
            out.append((step.item, donor.name if donor is not None else None))
    return out


def test_the_swap_steps_and_whose_add_on_each_takes_come_from_the_build() -> None:
    """2026-12-04: hellbanshee's "Swap Factory to Reactor" built the factory a reactor of its
    own. tvt211's starport takes the factory reactor "给星港用" (the barracks has one too);
    tvtmech's the barracks tech lab "给星港用" (a factory tech lab ordered after it)."""
    hellbanshee = [("FACTORYREACTOR", "BARRACKS"), ("STARPORTTECHLAB", "BARRACKS")]
    assert swaps("hellbanshee") == hellbanshee
    assert swaps("tvz211") == swaps("libpractice") == [("FACTORYREACTOR", "BARRACKS")]
    assert swaps("fastbc") == [("FACTORYREACTOR", "BARRACKS")]
    assert swaps("tvt211") == [("STARPORTREACTOR", "FACTORY")]
    assert swaps("tvtmech") == [("STARPORTTECHLAB", "BARRACKS")]
    assert swaps("tvpstd") == [("STARPORTTECHLAB", "FACTORY")]
    assert swaps("tvtstd") == [("BARRACKSTECHLAB", "STARPORT")]
    for key in ("111", "211", "3rax", "2v2rax", "minedrop", "reaperpractice"):
        assert swaps(key) == [], key


def hellbanshee_at_the_swap() -> tuple[Any, ...]:
    """The barracks on its reactor, the factory bare (hellbanshee at 27 supply)."""
    barracks = unit(1, UnitTypeId.BARRACKS, addon=11, reactor=True, at=(40.5, 30.5))
    factory = unit(2, UnitTypeId.FACTORY, at=(40.5, 36.5))
    reactor = unit(11, UnitTypeId.BARRACKSREACTOR, at=(43.0, 30.0))
    return barracks, factory, reactor


def test_a_swap_step_lands_the_factory_on_the_barracks_reactor() -> None:
    barracks, factory, reactor = hellbanshee_at_the_swap()
    hands, bot, sent = hands_for(barracks, factory, reactor)

    def step() -> bool:
        return asyncio.run(
            hands.addon(UnitTypeId.FACTORYREACTOR, swap=True, donor=UnitTypeId.BARRACKS)
        )

    assert not step()
    assert sent == [(2, AbilityId.LIFT_FACTORY, None), (1, AbilityId.LIFT_BARRACKS, None)]
    assert hands.held(1) and hands.held(2)  # production leaves both alone
    sent.clear()
    bot.time = 1.0
    fly(factory, UnitTypeId.FACTORYFLYING)
    fly(barracks, UnitTypeId.BARRACKSFLYING)
    assert step()
    assert sent == [
        (2, AbilityId.LAND_FACTORY, Point2((40.5, 30.5))),  # onto the barracks reactor
        (1, AbilityId.LAND_BARRACKS, Point2((40.5, 36.5))),  # where the factory stood
    ]


def test_without_the_swap_words_the_factory_gets_a_reactor_of_its_own() -> None:
    """tvz211's later "Starport Reactor" and libpractice's: no swap, the factory keeps it."""
    hands, _, sent = hands_for(*hellbanshee_at_the_swap())
    assert not asyncio.run(hands.addon(UnitTypeId.FACTORYREACTOR))
    assert sent == [(2, AbilityId.BUILD_REACTOR_FACTORY, None)]


def test_a_swap_takes_only_the_add_on_the_build_meant_else_builds_one() -> None:
    """tvt211: the starport takes the factory reactor, not the barracks'; with no factory
    reactor (its step given up), it builds its own."""
    barracks = unit(1, UnitTypeId.BARRACKS, addon=11, reactor=True, at=(40.5, 30.5))
    factory = unit(2, UnitTypeId.FACTORY, addon=12, reactor=True, at=(40.5, 36.5))
    starport = unit(3, UnitTypeId.STARPORT, at=(40.5, 42.5))

    def step(hands: Hands) -> bool:
        return asyncio.run(
            hands.addon(UnitTypeId.STARPORTREACTOR, swap=True, donor=UnitTypeId.FACTORY)
        )

    hands, _, sent = hands_for(barracks, factory, starport)
    assert not step(hands)
    assert [t for t, _, _ in sent] == [3, 2]
    hands, _, sent = hands_for(barracks, unit(2, UnitTypeId.FACTORY, at=(40.5, 36.5)), starport)
    assert not step(hands)
    assert sent == [(3, AbilityId.BUILD_REACTOR_STARPORT, None)]


def test_a_swap_waits_for_the_add_on_it_takes_while_that_is_built() -> None:
    """tvpstd 2026-12-04: "Swap Starport to Tech Lab" at 3:55, the factory's tech lab "给星港用"
    ordered at 3:41 still building; the starport built a tech lab of its own."""
    building = (AbilityId.BUILD_TECHLAB_FACTORY.value,)
    factory = unit(2, UnitTypeId.FACTORY, orders=building, at=(40.5, 36.5))
    starport = unit(3, UnitTypeId.STARPORT, at=(40.5, 42.5))
    hands, bot, sent = hands_for(factory, starport)

    def step() -> bool:
        return asyncio.run(
            hands.addon(UnitTypeId.STARPORTTECHLAB, swap=True, donor=UnitTypeId.FACTORY)
        )

    assert not step() and not sent
    assert hands.why == "waiting for the add-on to swap"
    factory._proto.orders = []  # the tech lab is done
    factory.has_add_on, factory.add_on_tag, factory.has_techlab = True, 12, True
    bot.structures.append(unit(12, UnitTypeId.FACTORYTECHLAB, at=(43.0, 36.0)))
    assert not step()
    assert sent == [(3, AbilityId.LIFT_STARPORT, None), (2, AbilityId.LIFT_FACTORY, None)]


def test_no_swap_for_a_tech_lab_while_a_bare_barracks_is_being_built() -> None:
    """tvpstd 2026-12-04, 4:47: "Barracks Tech Lab" with the barracks on its reactor and two
    more going up; the barracks took the starport's tech lab and left it the reactor."""
    barracks, starport, reactor, techlab = tvtstd_at_the_swap()
    new = unit(3, UnitTypeId.BARRACKS, at=(40.5, 24.5))
    new.is_ready = False
    hands, _, sent = hands_for(barracks, starport, reactor, techlab, new)
    assert not asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB)) and not sent
    assert hands._swap is None
    new.is_ready = True
    assert not asyncio.run(hands.addon(UnitTypeId.BARRACKSTECHLAB))
    assert sent == [(3, AbilityId.BUILD_TECHLAB_BARRACKS, None)]


# ---------------------------------------------------------------- the tech lab a step needs


def test_stim_with_no_barracks_tech_lab_puts_one_on_a_bare_barracks_first() -> None:
    """hellbanshee 2026-12-01: "6:45 STIMPACK (no researcher free)", the starport had taken
    the barracks' tech lab ("兵营挂科技" then "研究兴奋剂")."""
    from sc2.ids.upgrade_id import UpgradeId

    barracks = unit(1, UnitTypeId.BARRACKS, at=(40.5, 30.5))
    hands, bot, sent = hands_for(barracks)
    assert not asyncio.run(hands.research(UpgradeId.STIMPACK))
    assert sent == [(1, AbilityId.BUILD_TECHLAB_BARRACKS, None)]
    assert hands.why == "BARRACKSTECHLAB ordered for it"
    barracks._proto.orders = [SimpleNamespace(ability_id=AbilityId.BUILD_TECHLAB_BARRACKS.value)]
    lab = unit(11, UnitTypeId.BARRACKSTECHLAB, at=(43.0, 30.0))
    lab.is_ready = False
    barracks.has_add_on, barracks.add_on_tag, barracks.has_techlab = True, 11, True
    bot.structures.append(lab)
    bot.time = 10.0
    assert not asyncio.run(hands.research(UpgradeId.STIMPACK)) and len(sent) == 1  # building
    lab.is_ready, barracks._proto.orders = True, []
    assert asyncio.run(hands.research(UpgradeId.STIMPACK))
    assert sent[-1] == (11, AbilityId.BARRACKSTECHLABRESEARCH_STIMPACK, None)


def test_a_tank_step_with_a_bare_factory_puts_a_tech_lab_on_it_first() -> None:
    """tvpstd: the starport took the factory's tech lab; "重工厂再挂科技" then "出坦克". Army
    production (no `fit`) does not."""
    factory = unit(2, UnitTypeId.FACTORY, at=(40.5, 36.5))
    hands, _, sent = hands_for(factory)
    assert not asyncio.run(hands.make(UnitTypeId.SIEGETANK)) and not sent
    assert not asyncio.run(hands.make(UnitTypeId.SIEGETANK, fit=True))
    assert sent == [(2, AbilityId.BUILD_TECHLAB_FACTORY, None)]


def test_no_tech_lab_is_fitted_while_a_swap_lands() -> None:
    """tvtstd: stim right after the swap step; the barracks is still in the air."""
    from sc2.ids.upgrade_id import UpgradeId

    flying = unit(1, UnitTypeId.BARRACKSFLYING, at=(46.5, 36.5))
    flying.is_flying = True
    bare = unit(3, UnitTypeId.BARRACKS, at=(40.5, 24.5))
    hands, _, sent = hands_for(flying, bare)
    assert not asyncio.run(hands.research(UpgradeId.STIMPACK)) and not sent


# ---------------------------------------------------------------- placement keeps add-on spots


def placement_game(find: tuple[float, float]) -> tuple[Hands, Any, list[Any]]:
    """A barracks at (40.5, 30.5) with no add-on yet (its add-on spot: (43, 30)); the game's
    find_placement answers `find`; every grid spot can be placed."""
    barracks = unit(1, UnitTypeId.BARRACKS, at=(40.5, 30.5))
    barracks.footprint_radius = 1.5
    asked: list[Any] = []

    async def find_placement(item: Any, near: Point2, **_: Any) -> Point2:
        return Point2(find)

    async def can_place(item: Any, spots: list[Point2]) -> list[bool]:
        asked.append((item, list(spots)))
        return [True] * len(spots)

    bot: Any = SimpleNamespace(
        structures=Structures([barracks]),
        townhalls=Structures([]),
        mineral_field=Structures([]),
        vespene_geyser=Structures([]),
        start_location=Point2((30.5, 30.5)),
        game_info=SimpleNamespace(map_center=Point2((60.0, 60.0))),
        find_placement=find_placement,
        can_place=can_place,
        time=0.0,
    )
    hands = Hands(bot, SimpleNamespace(), "terran")  # type: ignore[arg-type]
    return hands, bot, asked


def test_a_building_is_not_placed_on_a_barracks_add_on_spot() -> None:
    """libpractice 2026-12-04: add-on orders after the 3rd barracks and the engineering bay
    were placed never came."""
    from scenarios.sim_races import Keep, overlaps

    hands, _, asked = placement_game((43.5, 30.5))  # on the add-on spot
    spot = asyncio.run(hands.place(UnitTypeId.ENGINEERINGBAY))
    assert spot is not None and spot != Point2((43.5, 30.5)) and asked
    assert not overlaps(spot, 1.5, Keep(43.0, 30.0, 1.0, ""))  # the add-on spot
    assert not overlaps(spot, 1.5, Keep(40.5, 30.5, 1.5, ""))  # the barracks
    assert hands.notes and "the add-on spot of a BARRACKS" in hands.notes[0]


def test_a_spot_that_keeps_the_add_on_spots_is_taken_as_the_game_found_it() -> None:
    hands, _, asked = placement_game((36.5, 30.5))  # left of the barracks: flush, clear
    assert asyncio.run(hands.place(UnitTypeId.ENGINEERINGBAY)) == Point2((36.5, 30.5))
    assert not asked and not hands.notes


def test_a_new_barracks_keeps_its_add_on_off_a_building_on_its_way() -> None:
    """find_placement checks the add-on spot against the ground only, not against a build
    order still on its way."""
    from scenarios.sim_races import Sent, in_the_way

    hands, _, _ = placement_game((50.5, 40.5))
    ability = AbilityId.TERRANBUILD_ENGINEERINGBAY.value
    ebay = Sent(UnitTypeId.ENGINEERINGBAY, 9, ability, Point2((53.5, 40.5)), 0.0, frozenset())
    hands._builds.append(ebay)
    keep = hands.kept_free()
    at = in_the_way(UnitTypeId.BARRACKS, Point2((50.5, 40.5)), 1.5, keep)
    assert at == "the ENGINEERINGBAY ordered"
    assert in_the_way(UnitTypeId.SUPPLYDEPOT, Point2((50.0, 44.0)), 1.0, keep) is None
    spot = asyncio.run(hands.place(UnitTypeId.BARRACKS))
    assert spot is not None and in_the_way(UnitTypeId.BARRACKS, spot, 1.5, keep) is None


def test_a_refused_add_on_names_what_stands_on_its_spot() -> None:
    factory = unit(5, UnitTypeId.FACTORY, at=(50.5, 30.5))
    depot = unit(6, UnitTypeId.SUPPLYDEPOT, at=(53.0, 31.0))
    depot.footprint_radius = 1.0
    hands, bot, _ = hands_for(factory, depot)
    assert not asyncio.run(hands.addon(UnitTypeId.FACTORYTECHLAB))
    bot.time = 6.0
    assert not asyncio.run(hands.addon(UnitTypeId.FACTORYTECHLAB))
    assert hands.addons_not_taken == 1  # and ordered again
    assert hands.notes == ["0:06 FACTORYTECHLAB order not taken; on its spot: SUPPLYDEPOT"]
    assert hands.why == "add-on ordered again (SUPPLYDEPOT on its spot)"
