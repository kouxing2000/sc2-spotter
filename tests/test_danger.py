"""Safe building spots (copilot/macro/danger.py, copilot/macro/placement.py; Steven, 2026-12-14:
"如果我们的建筑能被敌人轻易打到, 我们的农民却一直孜孜不倦地在同一个位置修房子", then "三个都改";
deviation 295). His game (runs/20261214-204641): depots went to the same few spots again and
again, each shot while being built and cancelled by auto_cancel."""

from __future__ import annotations

import asyncio
import math
from types import SimpleNamespace
from typing import Any

from fakes import Game, config, snapshot, unit
from fakes_bot import FakePlacementBot
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import PlacementConfig
from copilot.macro.auto_step import AutoStep, Want
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.danger import BILE_RANGE, GROUND_CASTS, HURT_S, Danger, SpotCheck
from copilot.macro.placement import (
    MINING_REACH,
    TOWNHALL_HALF,
    answer_step,
    default_supply_spot,
    footprints,
    mining_lines,
    spaced_spots,
)
from copilot.races import get_race
from copilot.races.protoss_placement import PylonPlacementConfig, find_pylon_spot
from copilot.snapshot import Point, Snapshot, UnitView

CFG = config()
PLACE = CFG.macro.placement
TERRAN = get_race("terran")
PROTOSS = get_race("protoss")
DEPOT_HP = 400.0
NEAR: Point = (36.0, 22.0)  # the depot search point of the fake bots


def depot(tag: int = 5, pos: Point = (27.0, 54.0), hp: float = 0.5, **kw: Any) -> UnitView:
    """A depot (being built: half done, half its life, unless said)."""
    values: dict[str, Any] = {
        "is_structure": True,
        "build_progress": 0.5,
        "health_max": DEPOT_HP,
        "health_percentage": hp,
        "radius": 1.0,
        **kw,
    }
    return unit(tag, "SUPPLYDEPOT", pos=pos, **values)


def at(t: float, own: list[UnitView] = (), **kw: Any) -> Snapshot:  # type: ignore[assignment]
    return snapshot(own, time=t, loop=round(t * 22.4), **kw)


def foe(tag: int, name: str, pos: Point, ground: float, radius: float = 0.5) -> UnitView:
    return unit(tag, name, pos=pos, ground_range=ground, radius=radius)


# ------------------------------------------------------------------ the rules (pure)


def test_the_casts_and_the_section_are_real() -> None:
    """Rule 3: the ravager and its bile are burnysc2's names; the section's numbers are the
    yaml's (60 s, 6 cells, a margin of 2)."""
    for name, ability in GROUND_CASTS.items():
        assert UnitTypeId[name] and AbilityId[ability].value == 2338
    assert PLACE.safe and PLACE.avoid_lost_s == 60.0 and PLACE.avoid_radius == 6.0
    assert PLACE.threat_margin == 2.0 and PlacementConfig() == PLACE
    assert "placement" not in CFG.macro.by_id()  # no behavior: no mode


def test_a_depot_shot_and_cancelled_is_remembered_for_avoid_lost_s() -> None:
    """Steven's game: a depot losing life, then gone (auto_cancel's cancel, or destroyed)."""
    danger = Danger(PLACE)
    assert danger.watch(at(10.0, [depot(hp=0.5)])) == []
    assert danger.watch(at(10.1, [depot(hp=0.3)])) == []  # shot
    lost = danger.watch(at(10.2, []))  # gone
    assert [(x.spot, x.type_name) for x in lost] == [((27.0, 54.0), "SUPPLYDEPOT")]
    assert danger.lost == lost and danger.lost_total == 1
    assert danger.watch(at(10.2 + PLACE.avoid_lost_s - 0.1)) == [] and danger.lost == lost
    danger.watch(at(10.2 + PLACE.avoid_lost_s + 0.1))
    assert danger.lost == [] and danger.lost_total == 1  # forgotten, still counted


def test_a_building_gone_in_peace_long_after_a_hit_or_turned_into_a_unit_is_not_lost() -> None:
    danger = Danger(PLACE)
    growing = [depot(1, hp=0.2), depot(2, (40.0, 40.0)), depot(3, (50.0, 50.0))]
    growing.append(unit(4, "CREEPTUMORBURROWED", pos=(20.0, 20.0), is_structure=True))
    danger.watch(at(0.0, growing))
    # 1 grows (built: more life), 2 is shot, 3 untouched, the tumor shot
    hurt = [depot(1, hp=0.25), depot(2, (40.0, 40.0), hp=0.4), depot(3, (50.0, 50.0))]
    hurt.append(unit(4, "CREEPTUMORBURROWED", (20.0, 20.0), is_structure=True, health_max=50.0))
    danger.watch(at(0.1, hurt))
    # 1 and 3 gone without a hit (cancelled in peace), the tumor gone (spread to be lost)
    assert danger.watch(at(0.2, [hurt[1]])) == []
    assert danger.watch(at(HURT_S + 0.5, [])) == []  # 2: hit at 0.1, gone 5.4 s later
    assert danger.lost == []
    # a structure that is no structure any more under the same tag (lifted off) is not gone
    danger = Danger(PLACE)
    rax = unit(9, "BARRACKS", (30.0, 30.0), is_structure=True, health_max=1000.0)
    danger.watch(at(0.0, [rax]))
    danger.watch(at(0.1, [unit(9, "BARRACKS", (30.0, 30.0), is_structure=True, health_max=900)]))
    assert danger.watch(at(0.2, [unit(9, "BARRACKSFLYING", (30.0, 30.0))])) == []
    # dead in the observation (still listed this step): lost
    danger = Danger(PLACE)
    danger.watch(at(0.0, [depot(hp=0.5)]))
    danger.watch(at(0.1, [depot(hp=0.1)]))
    assert len(danger.watch(at(0.2, [depot(hp=0.0)], dead=[5]))) == 1


def test_threats_reach_their_range_their_radius_and_the_margin() -> None:
    danger = Danger(PLACE, CFG.threats.weapon_ranges)
    marine = foe(1, "MARINE", (40.0, 40.0), 5.0, 0.375)
    ravager = foe(2, "RAVAGER", (50.0, 40.0), 6.0, 0.75)  # its bile reaches 9
    scv = foe(3, "SCV", (45.0, 45.0), 0.1)  # a worker: no threat to a building
    overlord = foe(4, "OVERLORD", (46.0, 46.0), 0.0, 1.0)  # no ground weapon
    bunker = foe(5, "BUNKER", (60.0, 60.0), 0.0, 1.5)  # the data gives it none: 6 (threats)
    snap = snapshot([], [marine, ravager, scv, overlord], enemy_defense=[bunker])
    reach = {t.type_name: t.reach for t in danger.threats(snap)}
    m = PLACE.threat_margin
    assert reach == {
        "MARINE": 5.0 + 0.375 + m,
        "RAVAGER": BILE_RANGE + 0.75 + m,
        "BUNKER": 6.0 + 1.5 + m,
    }


def test_a_spot_check_turns_away_lost_and_threatened_spots_and_counts_them() -> None:
    danger = Danger(PLACE)
    danger.watch(at(0.0, [depot(hp=0.5)]))
    danger.watch(at(0.1, [depot(hp=0.2)]))
    danger.watch(at(0.2, []))
    marine = foe(1, "MARINE", (60.0, 54.0), 5.0, 0.375)
    check = danger.check(snapshot([], [marine]), half=1.0)
    assert isinstance(check, SpotCheck)
    assert check.why((27.0, 54.0)) == "lost" and check.why((30.0, 57.0)) == "lost"  # 4.2 away
    assert check.why((33.0, 54.0)) is None  # 6 away: the next row is free again
    edge = 60.0 - (5.0 + 0.375 + PLACE.threat_margin + 1.0)
    assert check.why((edge, 54.0)) == "enemy" and check.why((edge - 0.1, 54.0)) is None
    kept = check.keep([(27.0, 54.0), (24.0, 54.0), (33.0, 54.0), (58.0, 54.0)])
    assert kept == [(33.0, 54.0)] and dict(danger.counts) == {"lost": 2, "enemy": 1}
    danger.fresh_counts()
    assert not danger.counts
    off = Danger(PLACE.model_copy(update={"avoid_lost_s": 0.0}))
    off.lost = list(danger.lost)
    assert off.check(None, 1.0).why((27.0, 54.0)) is None  # the lost rule off, no snapshot


# ------------------------------------------------------------------ the placement


class Thing:
    def __init__(self, name: str, x: float, y: float, radius: float | None = 1.5) -> None:
        self.type_id = SimpleNamespace(name=name)
        self.position = SimpleNamespace(x=x, y=y)
        self.footprint_radius = radius
        self.is_flying = False
        self.has_add_on = False

    def distance_to(self, other: Thing) -> float:
        return math.dist((self.position.x, self.position.y), (other.position.x, other.position.y))


class SafeBot:
    """A main on one level (the start at 30, 30), every spot placeable; the copilot's Danger
    and this step's snapshot; the game data has no cast range (BILE_RANGE stays)."""

    def __init__(self, danger: Danger | None, snap: Snapshot | None = None) -> None:
        hall = Thing("COMMANDCENTER", 30.0, 30.0, 2.5)
        self.townhalls = [hall]
        self.structures = [hall]
        self.mineral_field = [Thing("MINERALFIELD", 30.0, 38.0, None)]
        self.vespene_geyser = [Thing("VESPENEGEYSER", 30.0 + MINING_REACH + 1, 30.0, None)]
        self.start_location = SimpleNamespace(x=30.0, y=30.0)
        self.main_base_ramp = SimpleNamespace(top_center=SimpleNamespace(x=0.0, y=0.0))
        self.game_data = SimpleNamespace(abilities={})
        self.copilot = SimpleNamespace(danger=danger, last_snapshot=snap or snapshot())
        self.asked: list[list[Point]] = []

    def get_terrain_z_height(self, p: Any) -> float:
        return 10.0

    async def can_place(self, building: Any, positions: list[Any]) -> list[bool]:
        self.asked.append([(p.x, p.y) for p in positions])
        return [True] * len(positions)


def lost_at(spot: Point, cfg: PlacementConfig = PLACE) -> Danger:
    danger = Danger(cfg)
    danger.watch(at(0.0, [depot(pos=spot, hp=0.5)]))
    danger.watch(at(0.1, [depot(pos=spot, hp=0.2)]))
    danger.watch(at(0.2, []))
    return danger


def first_ring(bot: SafeBot) -> list[Point]:
    reach = CFG.macro.auto_supply.placement_distance
    return spaced_spots(NEAR, 2, reach, footprints(bot), mining_lines(bot))  # type: ignore[arg-type]


def test_the_next_depot_keeps_away_from_the_lost_one_and_from_an_enemy_in_reach() -> None:
    """The loop of Steven's game: the depot at the nearest spot was lost; the next one goes
    at least avoid_radius from it, and out of reach of the enemy standing there."""
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    nearest = first_ring(SafeBot(None))[0]
    bot = SafeBot(None)
    assert asyncio.run(default_supply_spot(bot, supply, NEAR)) == nearest  # type: ignore[arg-type]
    bot = SafeBot(lost_at(nearest))
    spot = asyncio.run(default_supply_spot(bot, supply, NEAR))  # type: ignore[arg-type]
    assert spot is not None and math.dist(spot, nearest) >= PLACE.avoid_radius
    assert all(math.dist(p, nearest) >= PLACE.avoid_radius for p in bot.asked[0])  # not asked
    ravager = foe(1, "RAVAGER", (NEAR[0] + 4, NEAR[1]), 6.0, 0.75)
    bot = SafeBot(Danger(PLACE), snapshot([], [ravager]))
    spot = asyncio.run(default_supply_spot(bot, supply, NEAR))  # type: ignore[arg-type]
    reach = BILE_RANGE + 0.75 + PLACE.threat_margin + 1.0
    assert spot is not None and math.dist(spot, ravager.position) > reach
    assert bot.copilot.danger.counts["enemy"] > 0


def test_no_safe_spot_in_the_first_ring_takes_the_wider_one_and_none_anywhere_waits() -> None:
    """Never an unsafe spot: a sieged tank on the search point covers the first ring (12): the
    wider ring's spots out of its reach; an enemy covering the wider ring too: None, and the
    game is not asked about any spot."""
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    tank = foe(1, "SIEGETANKSIEGED", NEAR, 13.0, 0.875)
    bot = SafeBot(Danger(PLACE), snapshot([], [tank]))
    spot = asyncio.run(default_supply_spot(bot, supply, NEAR))  # type: ignore[arg-type]
    reach = 13.0 + 0.875 + PLACE.threat_margin + 1.0
    assert len(bot.asked) == 1  # the first ring had no safe spot: not asked
    assert spot is not None and math.dist(spot, NEAR) > reach
    assert all(math.dist(p, NEAR) > reach for p in bot.asked[0])
    widest = CFG.macro.auto_supply.placement_distance_max
    huge = foe(2, "SIEGETANKSIEGED", NEAR, float(widest + 5), 0.875)
    bot = SafeBot(Danger(PLACE), snapshot([], [huge]))
    assert asyncio.run(default_supply_spot(bot, supply, NEAR)) is None  # type: ignore[arg-type]
    assert bot.asked == []
    off = Danger(PLACE.model_copy(update={"safe": False}))
    bot = SafeBot(off, snapshot([], [huge]))
    assert asyncio.run(default_supply_spot(bot, supply, NEAR)) == first_ring(bot)[0]  # type: ignore[arg-type]


def test_the_wider_ring_skips_the_lost_spot_too() -> None:
    """A lost spot and a threat together: each rule's spots are counted."""
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    tank = foe(1, "SIEGETANKSIEGED", NEAR, 13.0, 0.875)
    danger = lost_at((NEAR[0] + 18, NEAR[1]))
    bot = SafeBot(danger, snapshot([], [tank]))
    spot = asyncio.run(default_supply_spot(bot, supply, NEAR))  # type: ignore[arg-type]
    assert spot is not None and math.dist(spot, (NEAR[0] + 18, NEAR[1])) >= PLACE.avoid_radius
    assert danger.counts["enemy"] > 0 and danger.counts["lost"] > 0


def test_auto_steps_expansion_waits_while_an_enemy_holds_it() -> None:
    """auto_step's townhall: the next expansion within an enemy's reach is no spot (it asks
    again later); once the enemy is gone, it is."""
    played = config({"game": {"race": "terran"}, "macro": {"auto_step": {"mode": "auto"}}})
    step = AutoStep(played.for_race().macro.auto_step, TERRAN)
    step.wanted = Want(3, "COMMANDCENTER", "expand", 0)
    natural: Point = (60.5, 30.5)
    spine = foe(1, "SPINECRAWLER", (natural[0] + 7, natural[1]), 7.0, 1.0)
    events: list[dict[str, Any]] = []
    danger = Danger(PLACE)

    async def next_expansion() -> Any:
        return SimpleNamespace(x=natural[0], y=natural[1])

    bot = SimpleNamespace(
        copilot=SimpleNamespace(
            behaviors={"auto_step": step},
            danger=danger,
            last_snapshot=snapshot([], enemy_defense=[spine]),
        ),
        get_next_expansion=next_expansion,
        game_data=SimpleNamespace(abilities={}),
        telemetry=SimpleNamespace(emit=lambda kind, **f: events.append(f)),
        state=SimpleNamespace(game_loop=200),
    )
    asyncio.run(answer_step(bot))  # type: ignore[arg-type]
    assert step.spot is None and step.wanted is None and step.ask_after > 200
    assert events[-1]["spot"] is None and events[-1]["unsafe"] == {"enemy": 1}
    reach = 7.0 + 1.0 + PLACE.threat_margin + TOWNHALL_HALF
    assert math.dist(natural, spine.position) <= reach
    step.wanted = Want(3, "COMMANDCENTER", "expand", 0)
    bot.copilot.last_snapshot = snapshot()
    asyncio.run(answer_step(bot))  # type: ignore[arg-type]
    assert step.spot == natural and events[-1]["unsafe"] == {}


def test_protoss_pylons_are_safe_in_every_tier() -> None:
    """find_pylon_spot asks the game only about safe spots; none safe: None."""
    near: Point = (35.0, 30.0)
    pylons = PROTOSS.same_as("PYLON")
    cfg = PylonPlacementConfig()
    bot = FakePlacementBot()
    best, _ = asyncio.run(find_pylon_spot(bot, near, cfg, pylons, []))  # type: ignore[arg-type]
    assert best is not None
    radius = 3.0  # the fake main is small: its best spot and the ones next to it
    check = SpotCheck([best], radius, [], 1.0)
    bot = FakePlacementBot()
    spot, _ = asyncio.run(find_pylon_spot(bot, near, cfg, pylons, [], is_safe=check))  # type: ignore[arg-type]
    assert spot is not None and math.dist(spot, best) >= radius
    asked = [(p.x, p.y) for query in bot.asked for p in query]
    assert asked and all(math.dist(p, best) >= radius for p in asked)
    assert check.counts["lost"] > 0
    bot = FakePlacementBot()
    never, info = asyncio.run(
        find_pylon_spot(bot, near, cfg, pylons, [], is_safe=lambda p: False)  # type: ignore[arg-type]
    )
    assert never is None and bot.asked == [] and info["tier"] == "none"


# ------------------------------------------------------------------ the pipeline


def test_the_pipeline_remembers_a_building_lost_and_logs_it() -> None:
    game = Game()
    game.add(depot(hp=0.5))
    game.tick()
    game.add(depot(hp=0.3))
    game.tick()
    game.kill(5)
    game.tick()
    events = [e for e in game.telemetry.events if e["kind"] == "building_lost"]
    assert [(e["unit_type"], e["spot"]) for e in events] == [("SUPPLYDEPOT", (27.0, 54.0))]
    assert [x.spot for x in game.copilot.danger.lost] == [(27.0, 54.0)]
