"""protoss_pylons: auto_supply's pylons spread out with room for gateways (Steven, 2026-11-23:
spread them, or gateways are hard to place; copilot/races/protoss_placement.py, deviation 100).
Plays Protoss on Simple64, unattended, without realtime.

Setup: debug_all_resources (minerals are not the test) and debug_fast_build (a pylon stands the
moment it is placed, so its power field is real at once). At HUMAN_PYLON_AT_S the synthetic
human places a pylon of its own in the main, a little off the copilot's search point: the
copilot must leave it there and keep its spacing from it. The scenario then uses up the supply
with zealots it spawns (debug) at the map center, away from the main, whenever supply left is
above FILL_LEFT, so auto_supply orders pylon after pylon (up to 3 on the way at once after the
opening: spots planned while others are still walking).

It ends once PYLONS copilot pylons stand, or at TIME_LIMIT_S. Simple64's main takes five or
six pylons 6 apart (572 cells); the rest step the spacing down (tier "closer"). Checks:
  count     at least MIN_PYLONS copilot pylons stand
  spacing   the smallest distance between any two pylons, the human's too, >= min_spacing_floor
  full      the first pylon (tier "first": the shared spot), those at the full spacing (tiers
            room/spaced) and the human's: every two >= min_spacing; at least MIN_FULL of them
  tiers     no answer "packed" or "shared"
  gateways  every copilot pylon's field takes a gateway: one can_place query per pylon over
            every 3x3 spot whose center is within the API's power radius of it
  mining    no copilot pylon cell within mining_clearance of a nexus-to-resource line
  ramp      none within ramp_clearance of the ramp's way
  human     the human's pylon still stands where it put it
  no_error, ledger_refused_0
--compare adds a second game with `pylon_placement.enabled: false` (the shared placement: each
pylon next to the last) for the before/after numbers; its checks are reported, not required.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import LOOPS_PER_SECOND, Config, with_overrides
from copilot.races.protoss_placement import (
    MINING_REACH,
    SLOT_MARGIN,
    footprint_cells,
    pairwise_min,
    segment_distance,
)
from copilot.races.protoss_supply import ProtossSupply
from copilot.runner import run_copilot_game, write_json
from copilot.telemetry.refusals import unexpected
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot
    from copilot.races.protoss_placement import PylonPlacementConfig

PYLONS = 8
MIN_PYLONS = 6
MIN_FULL = 4  # copilot pylons at the full spacing (Simple64: 4-5 besides the human's)
# Game seconds. 8 pylons stand by 12-15 s (fast build); a run that gets stuck is checked at
# TIME_LIMIT_S and fails `count`. About 20 s wall a game (Steven: no test over 3 minutes).
TIME_LIMIT_S = 60.0
HUMAN_PYLON_AT_S = 4.0
HUMAN_PYLON_OFFSET = 7.0  # from the start location, toward the map center
FILL_LEFT = 1  # zealots fill supply down to this
FILL_EVERY_S = 1.0  # the next spawn waits for the observation to count the last one
ZEALOT_SUPPLY = 2
LOW_MINERALS = 600  # debug_all_resources again below this
GAME_LIMIT_S = 90  # the runner ends the game here if the checks never ran


@dataclass
class Results:
    placement: str = "spread"  # or "shared" (--compare's second game)
    copilot_pylons: list[tuple[float, float]] = field(default_factory=list)
    human_pylon: tuple[float, float] | None = None
    human_pylon_standing: bool = False
    min_gap: float | None = None  # any two pylons, the human's too
    min_gap_copilot: float | None = None
    min_gap_full: float | None = None  # the full-spacing ones and the human's
    full_spacing: int = 0
    gateway_spots: dict[str, int] = field(default_factory=dict)  # pylon -> spots the game took
    no_gateway: list[str] = field(default_factory=list)
    mining_min: float | None = None  # nearest copilot pylon cell to a mining line
    ramp_min: float | None = None
    tiers: dict[str, int] = field(default_factory=dict)
    spot_ms_max: float | None = None
    power_radius: float | None = None
    supply_blocked_s: float | None = None
    zealots_spawned: int = 0
    end_time: float | None = None
    checks: dict[str, bool] = field(default_factory=dict)
    ledger: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _key(p: tuple[float, float]) -> str:
    return f"{p[0]:.1f},{p[1]:.1f}"


class ProtossPylonsScenario:
    def __init__(self, placement: PylonPlacementConfig, spread: bool) -> None:
        self.cfg = placement
        self.spread = spread
        self.results = Results(placement="spread" if spread else "shared")
        self.human: SyntheticHuman | None = None
        self.human_ordered = False
        self.next_fill = 0.0
        self.finished = False
        self.checking = False

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        await bot.client.debug_all_resources()
        await bot.client.debug_fast_build()

    def supply(self, bot: CopilotBot) -> ProtossSupply | None:
        s = bot.copilot.behaviors.get("auto_supply")
        return s if isinstance(s, ProtossSupply) else None

    def copilot_pylons(self, bot: CopilotBot) -> list[Unit]:
        s = self.supply(bot)
        spots = [i["spot"] for i in (s.spots if s else []) if i.get("spot") is not None]
        return [
            p
            for p in bot.structures(UnitTypeId.PYLON)
            if any(math.dist((p.position.x, p.position.y), spot) < 1.0 for spot in spots)
        ]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.checking:
            return
        t = bot.time
        if not self.human_ordered and t >= HUMAN_PYLON_AT_S:
            await self._human_pylon(bot)
        if bot.minerals < LOW_MINERALS:
            await bot.client.debug_all_resources()
        if t >= self.next_fill and 0 < bot.supply_cap < 200 and bot.supply_left > FILL_LEFT:
            count = int((bot.supply_left - FILL_LEFT) // ZEALOT_SUPPLY)
            if count > 0:
                center = bot.game_info.map_center
                await bot.client.debug_create_unit(
                    [(UnitTypeId.ZEALOT, count, center, player(bot.player_id))]
                )
                self.results.zealots_spawned += count
                self.next_fill = t + FILL_EVERY_S
        if len(self.copilot_pylons(bot)) >= PYLONS or t >= TIME_LIMIT_S:
            self.checking = True
            await self._check(bot)

    async def _human_pylon(self, bot: CopilotBot) -> None:
        """The synthetic human sends a mining probe to place a pylon of its own."""
        assert self.human is not None
        self.human_ordered = True
        start = bot.start_location
        spot = await bot.find_placement(
            UnitTypeId.PYLON,
            near=start.towards(bot.game_info.map_center, HUMAN_PYLON_OFFSET),
            max_distance=6,
            random_alternative=False,
        )
        if spot is None:
            self.results.notes.append("no spot for the human's pylon")
            return
        probe = bot.workers.closest_to(spot)
        await self.human.order([probe.tag], AbilityId.PROTOSSBUILD_PYLON, spot)
        self.results.human_pylon = (spot.x, spot.y)

    async def _check(self, bot: CopilotBot) -> None:
        from sc2.position import Point2

        r = self.results
        r.end_time = round(bot.time, 1)
        cfg = self.cfg
        mine = self.copilot_pylons(bot)
        r.copilot_pylons = [(p.position.x, p.position.y) for p in mine]
        everything = [(p.position.x, p.position.y) for p in bot.structures(UnitTypeId.PYLON)]
        if r.human_pylon is not None:  # the ordered point; the pylon stands snapped to the grid
            ordered = r.human_pylon
            standing = [p for p in everything if math.dist(p, ordered) < 1.0]
            r.human_pylon_standing = bool(standing)
            if standing:
                r.human_pylon = standing[0]
        r.min_gap = _round(pairwise_min(everything))
        r.min_gap_copilot = _round(pairwise_min(r.copilot_pylons))
        s = self.supply(bot)
        answers = s.spots if s is not None else []
        full = [
            c
            for c in r.copilot_pylons
            if any(
                i.get("spot") is not None
                and math.dist(c, i["spot"]) < 1.0
                and i.get("tier") in ("first", "room", "spaced")
                for i in answers
            )
        ]
        r.full_spacing = len(full)
        human = [r.human_pylon] if r.human_pylon_standing and r.human_pylon else []
        r.min_gap_full = _round(pairwise_min(full + human))

        tags = {p.tag for p in mine}
        radii = [s.radius for s in bot.state.psionic_matrix.sources if s.unit_tag in tags]
        radius = max(radii) if radii else cfg.power_radius
        r.power_radius = radius
        reach = radius - SLOT_MARGIN
        for p in mine:
            c = (p.position.x, p.position.y)
            slots = [
                Point2((math.floor(c[0]) + i + 0.5, math.floor(c[1]) + j + 0.5))
                for i in range(-7, 7)
                for j in range(-7, 7)
                if math.dist((math.floor(c[0]) + i + 0.5, math.floor(c[1]) + j + 0.5), c) <= reach
            ]
            ok = await bot.can_place(UnitTypeId.GATEWAY, slots)
            r.gateway_spots[_key(c)] = sum(1 for x in ok if x)
            if not any(ok):
                r.no_gateway.append(_key(c))

        lines = []
        for hall in bot.townhalls:
            for res in (*bot.mineral_field, *bot.vespene_geyser):
                if res.distance_to(hall) <= MINING_REACH:
                    lines.append(
                        ((hall.position.x, hall.position.y), (res.position.x, res.position.y))
                    )
        ramp = _ramp_way(bot, cfg)
        mining: list[float] = []
        ramp_d: list[float] = []
        for c in r.copilot_pylons:
            for cell in footprint_cells(c, 1.0):
                center = (cell[0] + 0.5, cell[1] + 0.5)
                mining.extend(segment_distance(center, a, b) for a, b in lines)
                if ramp is not None:
                    ramp_d.append(segment_distance(center, ramp[0], ramp[1]))
        r.mining_min = _round(min(mining, default=None))
        r.ramp_min = _round(min(ramp_d, default=None))

        if s is not None:
            summary = s.placement_summary()
            r.tiers = summary["tiers"]
            times = [float(i["ms"]) for i in s.spots if "ms" in i]
            r.spot_ms_max = max(times) if times else None
        stats = bot.copilot.stats
        r.supply_blocked_s = round(stats.supply_blocked_loops / LOOPS_PER_SECOND, 1)
        r.ledger = bot.copilot.ledger.stats.as_dict()
        eps = 1e-6
        r.checks = {
            "count": len(mine) >= MIN_PYLONS,
            "spacing": r.min_gap is not None and r.min_gap >= cfg.min_spacing_floor - eps,
            "full": r.full_spacing >= MIN_FULL
            and (r.min_gap_full is None or r.min_gap_full >= cfg.min_spacing - eps),
            "tiers": bool(r.tiers) and not set(r.tiers) & {"packed", "shared", "off"},
            "gateways": bool(mine) and not r.no_gateway,
            "mining": r.mining_min is None or r.mining_min >= cfg.mining_clearance - eps,
            "ramp": r.ramp_min is None or r.ramp_min >= cfg.ramp_clearance - eps,
            "human": r.human_pylon_standing,
            "ledger_refused_0": r.ledger.get("refused", 0) == 0,
            "game_refused_allowed": not unexpected(r.ledger, "scenario-protoss_pylons"),
        }
        bot.telemetry.emit("protoss_pylons_results", **asdict(r))
        self.finished = True
        await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        r = self.results
        checks = dict(r.checks)
        checks["finished"] = self.finished
        checks["no_error"] = error is None
        verdict = "PASS" if all(checks.values()) else "FAIL"
        return {
            "scenario": "protoss_pylons",
            "verdict": verdict,
            **asdict(r),
            "checks": checks,
            "game_error": error,
        }


def _round(x: float | None) -> float | None:
    return None if x is None else round(x, 2)


def _ramp_way(
    bot: CopilotBot, cfg: PylonPlacementConfig
) -> tuple[tuple[float, float], tuple[float, float]] | None:
    try:
        ramp = bot.main_base_ramp
        top, bottom = ramp.top_center, ramp.bottom_center
    except Exception:
        return None
    dx, dy = top.x - bottom.x, top.y - bottom.y
    length = math.hypot(dx, dy) or 1.0
    end = (top.x + dx / length * cfg.ramp_approach, top.y + dy / length * cfg.ramp_approach)
    return (bottom.x, bottom.y), end


def _game(cfg: Config, spread: bool) -> dict[str, Any]:
    played = with_overrides(
        cfg,
        {
            "game": {"race": "protoss", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "races": {"protoss": {"pylon_placement": {"enabled": spread}}},
        },
    )
    settings = played.races.get("protoss")
    placement = settings.pylon_placement  # type: ignore[union-attr]
    scenario = ProtossPylonsScenario(placement, spread)
    outcome = run_copilot_game(
        played,
        realtime=False,
        run_prefix=f"scenario-protoss_pylons-{'spread' if spread else 'shared'}",
        scenario=scenario,
        game_time_limit=GAME_LIMIT_S,
    )
    results = scenario.report(outcome.error)
    results["details"] = str(outcome.run_dir / "scenario.json")
    write_json(outcome.run_dir / "scenario.json", results)
    return results


def run(cfg: Config, *, compare: bool = False, **_: object) -> int:
    games = [_game(cfg, spread=True)]
    if compare:
        games.append(_game(cfg, spread=False))
    for results in games:
        print(f"\n[protoss_pylons] {results['placement']} placement")
        for key in (
            "verdict",
            "copilot_pylons",
            "human_pylon",
            "min_gap",
            "min_gap_copilot",
            "min_gap_full",
            "full_spacing",
            "gateway_spots",
            "no_gateway",
            "mining_min",
            "ramp_min",
            "tiers",
            "spot_ms_max",
            "power_radius",
            "supply_blocked_s",
            "zealots_spawned",
            "end_time",
            "checks",
            "ledger",
            "notes",
            "game_error",
            "details",
        ):
            print(f"  {key}: {results.get(key)}")
    print(flush=True)
    return 0 if games[0]["verdict"] == "PASS" else 1
