"""Protoss pylon placement (copilot/races/protoss_placement.py): pylons spread out with room for
gateways (Steven, 2026-11-23), the bot's placement hook, and ProtossSupply.find_spot."""

from __future__ import annotations

import asyncio
import math
from types import SimpleNamespace
from typing import Any

import numpy as np
from fakes import config

from copilot.bot import CopilotBot
from copilot.macro.auto_supply import AutoSupply
from copilot.races import get_race
from copilot.races.protoss import ProtossConfig, macro_behaviors
from copilot.races.protoss_placement import (
    PylonPlacementConfig,
    Site,
    box_cells,
    candidates,
    count_slots,
    find_pylon_spot,
    footprint_cells,
    gateway_offsets,
    main_area,
    pairwise_min,
    read_site,
    segment_distance,
    spacing_levels,
)
from copilot.races.protoss_supply import ProtossSupply
from copilot.snapshot import Point

PROTOSS = get_race("protoss")
CFG = PylonPlacementConfig()
SUPPLY = config().macro.auto_supply


def open_site(size: int = 60, **kw: Any) -> Site:
    """Everything buildable inside a size x size map, nothing standing."""
    defaults: dict[str, Any] = {
        "buildable": lambda x, y: 0 <= x < size and 0 <= y < size,
        "blocked": set(),
        "pylons": [],
        "keep_clear": [],
        "power_radius": 6.5,
    }
    defaults.update(kw)
    return Site(**defaults)


def place_pylon(site: Site, spot: Point) -> None:
    site.pylons.append(spot)
    site.blocked.update(footprint_cells(spot, site.pylon_half))
    site._usable.clear()


def test_footprints_on_the_grid() -> None:
    assert sorted(footprint_cells((10.0, 20.0), 1.0)) == [(9, 19), (9, 20), (10, 19), (10, 20)]
    assert len(footprint_cells((10.5, 20.5), 1.5)) == 9
    assert min(footprint_cells((10.5, 20.5), 1.5)) == (9, 19)
    assert sorted(box_cells((20.0, 30.5), 1.0, 0.5)) == [(19, 30), (20, 30)]  # a mineral field
    assert segment_distance((0.0, 3.0), (-5.0, 0.0), (5.0, 0.0)) == 3.0
    assert segment_distance((8.0, 0.0), (-5.0, 0.0), (5.0, 0.0)) == 3.0
    assert pairwise_min([(0.0, 0.0)]) is None
    assert pairwise_min([(0.0, 0.0), (3.0, 4.0), (10.0, 0.0)]) == 5.0


def test_gateway_offsets_are_inside_the_power_field_on_half_cells() -> None:
    offsets = gateway_offsets(open_site())
    assert offsets[0] == (-0.5, -0.5)  # nearest first
    assert all(math.hypot(*d) <= 6.5 - 0.25 for d in offsets)
    assert all(abs(d[0] % 1 - 0.5) < 1e-9 for d in offsets)  # a 3x3 sits on .5 next to a 2x2


def test_the_first_pylon_goes_at_the_search_point() -> None:
    ranked = candidates(open_site(), (30.0, 30.0), CFG)
    assert ranked[0].spot == (30.0, 30.0)
    assert ranked[0].room and ranked[0].slots == CFG.gateway_slots
    assert math.isinf(ranked[0].gap)


def test_eight_pylons_in_a_row_keep_the_spacing_and_room_for_gateways() -> None:
    site = open_site()
    near = (30.0, 30.0)
    spots = []
    for _ in range(8):
        best = candidates(site, near, CFG)[0]
        assert best.room
        spots.append(best.spot)
        place_pylon(site, best.spot)
    closest = pairwise_min(spots)
    assert closest is not None and closest >= CFG.min_spacing
    # every pylon still has a gateway spot in its field with all eight standing
    offsets = gateway_offsets(site)
    assert all(count_slots(site, s, 1, offsets) == 1 for s in spots)
    # and they stay close to the search point (a compact base, not the map's edge)
    assert max(math.dist(s, near) for s in spots) <= 13


def test_the_shared_placement_would_have_crowded_them() -> None:
    """With no spacing (the old behavior) the second pylon lands touching the first."""
    site = open_site()
    loose = PylonPlacementConfig(min_spacing=0.0, structure_gap=0, gateway_slots=0)
    first = candidates(site, (30.0, 30.0), loose)[0].spot
    place_pylon(site, first)
    second = candidates(site, (30.0, 30.0), loose)[0].spot
    assert math.dist(first, second) <= 2.0


def test_a_human_pylon_is_kept_away_from_and_left_alone() -> None:
    site = open_site()
    place_pylon(site, (31.0, 30.0))  # the human's, next to the search point
    best = candidates(site, (30.0, 30.0), CFG)[0]
    assert math.dist(best.spot, (31.0, 30.0)) >= CFG.min_spacing
    assert site.pylons[0] == (31.0, 30.0)


def test_no_pylon_hugs_a_building() -> None:
    site = open_site()
    gateway = footprint_cells((30.5, 30.5), 1.5)  # a gateway at the search point
    site.blocked.update(gateway)
    best = candidates(site, (30.0, 30.0), CFG)[0]
    ring = footprint_cells(best.spot, site.pylon_half + 1)
    assert not set(ring) & set(gateway)


def test_out_of_the_mineral_line_and_the_ramp() -> None:
    nexus, mineral = (30.5, 30.5), (30.0, 38.5)
    ramp = ((40.0, 30.0), (34.0, 30.0), 4.0)
    site = open_site(keep_clear=[(nexus, mineral, 2.5), ramp])
    for c in candidates(site, (30.0, 34.0), CFG):
        assert segment_distance(c.spot, nexus, mineral) >= 2.5
        assert segment_distance(c.spot, ramp[0], ramp[1]) >= 4.0


def test_a_spot_without_room_is_only_a_fallback() -> None:
    """A strip 2 cells high: a pylon fits, a 3x3 gateway nowhere. With open ground at the far
    end, the spots there come first, though farther."""
    strip = open_site(buildable=lambda x, y: 0 <= x < 60 and 30 <= y < 32)
    ranked = candidates(strip, (30.0, 31.0), CFG)
    assert ranked and not any(c.room for c in ranked)
    assert ranked[0].slots == 0 and ranked[0].spot == (30.0, 31.0)
    room_far = open_site(
        buildable=lambda x, y: (0 <= x < 60 and 30 <= y < 32) or (x >= 50 and 0 <= y < 60)
    )
    ranked = candidates(room_far, (30.0, 31.0), PylonPlacementConfig(search_radius=30))
    assert ranked[0].room and ranked[0].spot[0] > 40  # room first, even if farther
    assert not ranked[-1].room


def test_nothing_buildable_gives_nothing() -> None:
    assert candidates(open_site(buildable=lambda x, y: False), (30.0, 30.0), CFG) == []


# ------------------------------------------------------------------ reading the bot


class Pt(SimpleNamespace):
    x: float
    y: float


def pt(x: float, y: float) -> Pt:
    return Pt(x=x, y=y)


def thing(name: str, x: float, y: float, half: float | None = 1.0, **kw: Any) -> SimpleNamespace:
    defaults: dict[str, Any] = {
        "tag": hash((name, x, y)) % 10_000,
        "type_id": SimpleNamespace(name=name),
        "position": pt(x, y),
        "is_flying": False,
        "is_mineral_field": False,
        "is_vespene_geyser": False,
        "footprint_radius": half,
        "radius": 1.0,
        "build_progress": 1.0,
        "is_powered": True,
    }
    defaults.update(kw)
    unit = SimpleNamespace(**defaults)
    unit.distance_to = lambda other: math.dist((x, y), (other.position.x, other.position.y))
    return unit


class Ready(list[Any]):
    """bot.structures: a list with burnysc2's `.ready`."""

    @property
    def ready(self) -> Ready:
        return Ready(u for u in self if u.build_progress >= 1.0)


class Order(SimpleNamespace):
    def HasField(self, name: str) -> bool:
        return name == "target_world_space_pos" and self.target_world_space_pos is not None


class FakePlacementBot:
    """What read_site and find_pylon_spot read from burnysc2's BotAI."""

    def __init__(
        self, refuse: int = 0, sources: list[Any] | None = None, refuse_queries: int = 99
    ) -> None:
        grid = np.ones((64, 64), dtype=np.uint8)
        grid[:, :5] = 0  # a cliff on the left
        heights = np.full((64, 64), 100, dtype=np.uint8)
        heights[:, 48:] = 84  # the low ground, one level down, right of x = 48
        self.game_info = SimpleNamespace(
            placement_grid=SimpleNamespace(data_numpy=grid),
            pathing_grid=SimpleNamespace(data_numpy=grid),
            terrain_height=SimpleNamespace(data_numpy=heights),
        )
        self.start_location = pt(20.5, 20.5)
        self.nexus = thing("NEXUS", 20.5, 20.5, 2.5)
        self.structures = Ready([self.nexus, thing("PYLON", 30.0, 20.0, tag=7)])
        self.townhalls = [self.nexus]
        self.enemy_structures: list[Any] = []
        self.mineral_field = [thing("MINERALFIELD", 20.0, 28.5, None, is_mineral_field=True)]
        self.vespene_geyser = [thing("VESPENEGEYSER", 27.5, 27.5, None, is_vespene_geyser=True)]
        self.destructables: list[Any] = []
        planned = Order(ability_id=881, target_world_space_pos=pt(40.0, 40.0))  # a pylon
        gateway = Order(ability_id=883, target_world_space_pos=pt(10.5, 40.5))
        self.workers = [SimpleNamespace(_proto=SimpleNamespace(orders=[planned, gateway]))]
        footprints = {881: 1.0, 883: 1.5}
        self.game_data = SimpleNamespace(
            units={
                60: SimpleNamespace(  # PYLON
                    creation_ability=SimpleNamespace(id=SimpleNamespace(value=881)),
                    footprint_radius=1.0,
                ),
                62: SimpleNamespace(footprint_radius=1.5),  # GATEWAY
            },
            abilities={
                a: SimpleNamespace(_proto=SimpleNamespace(footprint_radius=r))
                for a, r in footprints.items()
            },
        )
        self.state = SimpleNamespace(
            psionic_matrix=SimpleNamespace(sources=sources or []), game_loop=100
        )
        self.main_base_ramp = SimpleNamespace(top_center=pt(20.0, 10.0), bottom_center=pt(20, 5))
        self.refuse = refuse  # the first `refuse` spots of a query are refused,
        self.refuse_queries = refuse_queries  # in this many queries
        self.asked: list[list[Any]] = []
        self.events: list[tuple[str, dict[str, Any]]] = []
        self.telemetry = SimpleNamespace(emit=lambda kind, **f: self.events.append((kind, f)))
        self.default_asked = 0

    async def can_place(self, building: Any, positions: list[Any]) -> list[bool]:
        self.asked.append(positions)
        refuse = self.refuse if len(self.asked) <= self.refuse_queries else 0
        return [i >= refuse for i in range(len(positions))]

    async def default_supply_spot(self, supply: Any, near: Point) -> Point | None:
        self.default_asked += 1
        return (11.0, 11.0)


def test_read_site_sees_buildings_resources_plans_and_the_api_radius() -> None:
    bot = FakePlacementBot(sources=[SimpleNamespace(unit_tag=7, radius=6.5)])
    site = read_site(bot, CFG, PROTOSS.same_as("PYLON"), [(50.0, 50.0)])  # type: ignore[arg-type]
    assert set(site.pylons) == {(30.0, 20.0), (40.0, 40.0), (50.0, 50.0)}  # own, planned, sent
    assert (20, 20) in site.blocked  # under the nexus
    assert {(19, 28), (20, 28)} <= site.blocked  # the 2x1 mineral field
    assert (27, 27) in site.blocked and (29, 29) not in site.blocked  # the 3x3 geyser
    assert (10, 40) in site.blocked  # the human's planned gateway
    assert not site.buildable(2, 30)  # the cliff
    assert site.power_radius == 6.5 and site.gateway_half == 1.5
    # the mining area (nexus to mineral and to geyser) and the ramp's way are kept clear
    assert len(site.keep_clear) == 3
    assert not site.usable((20, 25))  # between the nexus and its mineral field
    assert not site.usable((20, 12))  # just past the ramp's top


def test_the_power_radius_comes_from_the_api_once_a_pylon_stands() -> None:
    bot = FakePlacementBot(sources=[SimpleNamespace(unit_tag=7, radius=6.75)])
    site = read_site(bot, CFG, PROTOSS.same_as("PYLON"), [])  # type: ignore[arg-type]
    assert site.power_radius == 6.75
    no_pylon = FakePlacementBot(sources=[SimpleNamespace(unit_tag=99, radius=3.75)])  # a prism
    site = read_site(no_pylon, CFG, PROTOSS.same_as("PYLON"), [])  # type: ignore[arg-type]
    assert site.power_radius == CFG.power_radius


def test_find_pylon_spot_takes_the_first_the_game_accepts() -> None:
    bot = FakePlacementBot(refuse=2)
    near = (35.0, 30.0)
    spot, info = asyncio.run(find_pylon_spot(bot, near, CFG, PROTOSS.same_as("PYLON"), []))  # type: ignore[arg-type]
    assert len(bot.asked) == 1 and len(bot.asked[0]) == CFG.verify  # one batched query
    assert info["refused_by_game"] == 2 and info["tier"] == "room"
    assert spot == (bot.asked[0][2].x, bot.asked[0][2].y)
    assert spot is not None and math.dist(spot, (30.0, 20.0)) >= CFG.min_spacing
    assert math.dist(spot, (40.0, 40.0)) >= CFG.min_spacing  # the planned pylon too
    assert info["gap"] >= CFG.min_spacing and info["slots"] == CFG.gateway_slots


def supply(**placement: Any) -> ProtossSupply:
    return ProtossSupply(SUPPLY, PROTOSS, 2, PylonPlacementConfig(**placement))


def test_find_spot_falls_back_to_the_shared_placement() -> None:
    s = supply()
    bot = FakePlacementBot(refuse=99)  # the game refuses every spot
    spot = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert spot == (11.0, 11.0) and bot.default_asked == 1
    kind, fields = bot.events[-1]
    assert kind == "pylon_spot" and fields["tier"] == "shared" and fields["loop"] == 100
    off = supply(enabled=False)
    bot = FakePlacementBot()
    assert asyncio.run(off.find_spot(bot, (35.0, 30.0))) == (11.0, 11.0)  # type: ignore[arg-type]
    assert not bot.asked and bot.events[-1][1]["tier"] == "off"


def test_find_spot_spreads_and_sums_up() -> None:
    s = supply()
    bot = FakePlacementBot()
    first = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert first is not None
    bot.structures.append(thing("PYLON", first[0], first[1]))
    second = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert second is not None and math.dist(first, second) >= CFG.min_spacing
    summary = s.placement_summary()
    assert summary["spots"] == 2 and summary["tiers"] == {"room": 2}
    assert summary["min_gap"] >= CFG.min_spacing and summary["min_spacing"] == 6.0


def test_the_bot_asks_the_race_hook_and_otherwise_the_shared_placement() -> None:
    class Hooked(ProtossSupply):
        async def find_spot(self, bot: Any, near: Point) -> Point | None:
            self.asked_near = near
            return (12.0, 13.0)

    hooked = Hooked(SUPPLY, PROTOSS, 2)
    hooked.placement_wanted = True
    events: list[Any] = []
    fake = SimpleNamespace(
        copilot=SimpleNamespace(behaviors={"auto_supply": hooked}),
        depot_search_point=lambda s: (40.0, 40.0),
        telemetry=SimpleNamespace(emit=lambda kind, **f: events.append((kind, f))),
        state=SimpleNamespace(game_loop=5),
    )
    asyncio.run(CopilotBot._answer_placement(fake))  # type: ignore[arg-type]
    assert hooked.placement == (12.0, 13.0) and not hooked.placement_wanted
    assert hooked.asked_near == (40.0, 40.0) and events[-1][0] == "placement"

    terran = AutoSupply(SUPPLY, get_race("terran"))  # the shared one: no find_spot
    terran.placement_wanted = True

    async def shared(s: Any, near: Point) -> Point:
        return (1.0, 2.0)

    fake.copilot.behaviors["auto_supply"] = terran
    fake.default_supply_spot = lambda s, near: shared(s, near)
    asyncio.run(CopilotBot._answer_placement(fake))  # type: ignore[arg-type]
    assert terran.placement == (1.0, 2.0)


def test_the_placement_settings_come_from_protoss_yaml() -> None:
    cfg = config()
    settings = cfg.races.get("protoss")
    assert isinstance(settings, ProtossConfig)
    assert settings.pylon_placement.min_spacing == 6.0
    assert settings.pylon_placement.gateway_slots == 2
    behaviors = macro_behaviors(cfg, PROTOSS)
    pylons = next(b for b in behaviors if isinstance(b, ProtossSupply))
    assert pylons.placement_cfg == settings.pylon_placement


def test_the_post_game_summary_has_a_pylon_line() -> None:
    from copilot.telemetry.summary import format_summary

    s = supply()
    s.spots = [
        {"spot": (30.0, 30.0), "tier": "room"},
        {"spot": (36.0, 30.0), "tier": "room"},
        {"spot": (36.0, 31.0), "tier": "shared"},
    ]
    text = format_summary({"placement": s.placement_summary()})
    assert "pylon spots: 3, closest two 1.0 apart (setting 6.0); room 2, shared 1" in text
    assert "pylon spots" not in format_summary({"placement": None})  # Terran, Zerg


def test_the_main_area_stops_at_the_cliff() -> None:
    bot = FakePlacementBot()
    area = main_area(bot)  # type: ignore[arg-type]
    assert (20, 20) in area and (47, 30) in area
    assert (48, 30) not in area  # one level down
    assert (2, 30) not in area  # neither pathable nor buildable
    # near the edge of the main the nearer spots below the cliff are not taken
    s = supply()
    spot = asyncio.run(s.find_spot(bot, (46.0, 30.0)))  # type: ignore[arg-type]
    assert spot is not None and spot[0] <= 47 - 1  # the pylon's two cells left of x = 48
    assert bot.events[-1][1]["area_cells"] == len(area)


def test_a_spot_given_twice_and_never_built_is_skipped() -> None:
    s = supply()
    bot = FakePlacementBot()
    first = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    again = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert first == again  # the probe did not build it: one more try
    third = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert third is not None and third != first
    assert bot.events[-1][1]["avoided"] == 1


def test_packed_when_the_game_takes_no_spaced_spot() -> None:
    s = supply()
    bot = FakePlacementBot(refuse=99, refuse_queries=1)  # the first query: all refused
    spot = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert spot is not None and len(bot.asked) == 2
    fields = bot.events[-1][1]
    assert fields["tier"] == "packed" and fields["refused_by_game"] == len(bot.asked[0])
    assert bot.default_asked == 0


def test_a_full_main_steps_the_spacing_down_to_the_floor() -> None:
    assert spacing_levels(CFG) == [6.0, 5.0, 4.0]
    assert spacing_levels(PylonPlacementConfig(min_spacing=6.5, min_spacing_floor=4.0)) == [
        6.5,
        5.5,
        4.5,
        4.0,
    ]
    assert spacing_levels(PylonPlacementConfig(min_spacing=0.0)) == [0.0]
    site = open_site(size=22)  # a small main: 22 x 22
    tiers, spots = [], []
    for _ in range(40):
        ranked = candidates(site, (11.0, 11.0), CFG)
        if not ranked:
            break
        best = ranked[0]
        tiers.append(best.spacing)
        spots.append(best.spot)
        place_pylon(site, best.spot)
    assert tiers.count(6.0) == 9 and 5.0 in tiers  # nine 6 apart, then the edges at 5
    assert tiers == sorted(tiers, reverse=True)  # full spacing first, then a step at a time
    closest = pairwise_min(spots)
    assert closest is not None and closest >= CFG.min_spacing_floor


def test_the_first_pylon_goes_where_the_shared_rule_puts_it() -> None:
    """Nothing to spread from, and the opening (P10) was tuned with that spot."""
    s = supply()
    bot = FakePlacementBot()
    bot.structures = [bot.nexus]  # no pylon standing
    bot.workers = []  # none planned
    assert asyncio.run(s.find_spot(bot, (35.0, 30.0))) == (11.0, 11.0)  # type: ignore[arg-type]
    assert bot.default_asked == 1 and not bot.asked
    assert bot.events[-1][1]["tier"] == "first"
    # a pylon on the way (reserved) or the human's planned one: spread from it
    s._sent[99] = (0, (11.0, 11.0))
    spot = asyncio.run(s.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert spot is not None and math.dist(spot, (11.0, 11.0)) >= CFG.min_spacing
    assert bot.events[-1][1]["tier"] == "room"
    off = supply(shared_first=False)
    bot = FakePlacementBot()
    bot.structures, bot.workers = [bot.nexus], []
    asyncio.run(off.find_spot(bot, (35.0, 30.0)))  # type: ignore[arg-type]
    assert bot.events[-1][1]["tier"] == "room" and bot.default_asked == 0


def test_spots_are_summed_up_where_the_game_puts_them() -> None:
    from copilot.races.protoss_placement import snap_center

    assert snap_center((26.66, 53.75), 1.0) == (27.0, 54.0)
    assert snap_center((61.22, 34.29), 1.0) == (61.0, 34.0)  # seen in protoss_pylons
    assert snap_center((10.2, 20.9), 1.5) == (10.5, 20.5)
    s = supply()
    s.spots = [{"spot": (26.66, 53.75), "tier": "first"}, {"spot": (21.0, 54.0), "tier": "room"}]
    assert s.placement_summary()["min_gap"] == 6.0  # not 5.67
