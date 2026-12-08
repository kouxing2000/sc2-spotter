"""zerg_macro: Zerg's auto-macro behaviors in one game on Simple64, unattended (docs/races/zerg.md).

  opening  the game's start (12 drones, 3 larva, 12/14): drones from larva, the 13 overlord
           ordered at supply <= OPENING_OVERLORD_AT within OPENING_OVERLORD_BY_S, one overlord
           egg at a time, supply blocked at most OPENING_BLOCK_OK_S until it lands (auto_worker,
           auto_supply)
  idle     IDLE_DRONES idle drones spawned at the hatchery each get a mining order within idle_s
           + JOB_SLACK_S (idle_worker)
  inject   a spawning pool, a second hatchery at the natural and a queen at each (debug): both
           hatcheries are injected (QUEENSPAWNLARVATIMER) within INJECT_WAIT_S of the queens
           appearing, and again when the energy is back: at least MIN_INJECTS auto_inject leases
           in INJECT_PHASE_S (auto_inject)
  share    in the same INJECT_PHASE_S, the pool finished: auto_worker keeps a share of the larva
           for you. At every step drone eggs <= larva.share x (larva + eggs) + 1 (one egg of
           slack: an overlord egg hatching shrinks the eggs), and it still makes drones
  mid      from the end of the opening to the load (two hatcheries, two queens injecting,
           drones to 32): supply blocked at most MID_BLOCK_OK_S (run 1, before Z3's late_from_cap
           15: 21 s at 28/28 and 36/36 under the opening's one-at-a-time rule)
  load     the supply cap past the opening (LOAD_OVERLORDS overlords spawned) and all resources,
           then zerglings faster and faster, as production grows in a game: one every
           LOAD_START_EVERY_S down to every LOAD_EVERY_S (0.5 supply/s, as Terran's load) over
           LOAD_RAMP_S, for LOAD_S in all; auto_supply must keep up from larva: supply blocked at
           most LOAD_BLOCK_OK_S

Each part reports PASS / FAIL with its numbers; the scenario passes when all six do.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.zerg_common import natural, order_ids

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

OPENING_OVERLORD_AT = 14  # supply when the first overlord is ordered (13 is the standard)
OPENING_OVERLORD_BY_S = 25.0
# The 13 overlord's egg takes 18 s (unverified); the 14th drone fills 14/14 meanwhile.
OPENING_BLOCK_OK_S = 15.0
OPENING_WAIT_S = 60.0
IDLE_DRONES = 3
IDLE_SPOT_RADIUS = 2.5  # the spawned drones appear around the spot
JOB_SLACK_S = 2.0
INJECT_WAIT_S = 10.0
INJECT_PHASE_S = 75.0
MIN_INJECTS = 4  # two hatcheries, twice: 25 energy back in about 32 s (unverified)
SHARE_SLACK = 1
MIN_SHARE_DRONES = 2
LOAD_OVERLORDS = 2
LOAD_START_EVERY_S = 3.0
LOAD_EVERY_S = 1.0
LOAD_RAMP_S = 40.0
LOAD_S = 100.0
LOAD_BLOCK_OK_S = 1.0
MID_BLOCK_OK_S = 1.0
ENERGY = 1  # debug_set_unit_value
GATHER = AbilityId.HARVEST_GATHER_DRONE
MORPH_DRONE = AbilityId.LARVATRAIN_DRONE
MORPH_OVERLORD = AbilityId.LARVATRAIN_OVERLORD
INJECTED = BuffId.QUEENSPAWNLARVATIMER


def carrying(units: list[Unit], ability: AbilityId) -> int:
    return sum(order_ids(u).count(ability.value) for u in units)


@dataclass
class Results:
    first_drone_s: float | None = None
    overlord_ordered_s: float | None = None
    overlord_ordered_supply: float | None = None
    overlord_eggs_max: int = 0
    overlord_done_s: float | None = None
    opening_blocked_s: float | None = None
    opening_ok: bool = False
    idle_spawn_s: float | None = None
    idle_jobs_after_s: dict[str, float] = field(default_factory=dict)
    idle_ok: bool = False
    queens_s: float | None = None
    injected_after_s: dict[str, float] = field(default_factory=dict)  # hatchery -> seconds
    inject_leases: int = 0
    inject_ok: bool = False
    share: float = 0.5
    share_steps: int = 0
    share_max_excess: float = 0.0  # drone eggs - share x (larva + eggs), at worst
    share_violations: int = 0
    share_drones: int = 0  # drone eggs started in the phase
    share_ok: bool = False
    mid_supply_blocked_s: float | None = None
    mid_ok: bool = False
    load_lings: int = 0
    load_overlord_eggs_max: int = 0
    load_supply_blocked_s: float | None = None
    load_ok: bool = False
    notes: list[str] = field(default_factory=list)


class ZergMacroScenario:
    def __init__(self, idle_s: float, share: float) -> None:
        self.idle_s = idle_s
        self.results = Results(share=share)
        self.phase = "opening"
        self.since = 0.0
        self.finished = False
        self.known: set[int] = set()
        self.idle_tags: list[int] = []
        self.idle_spot = Point2((0, 0))
        self.halls: list[int] = []
        self.queens: list[int] = []
        self._energy_set = False
        self._drone_eggs: set[int] = set()
        self._load_next = 0.0
        self._load_blocked_start = 0

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="zerg_macro")

    def _eggs(self, bot: CopilotBot) -> list[Unit]:
        return list(bot.units(UnitTypeId.EGG)) + list(bot.larva)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t, r = bot.time, self.results
        eggs = self._eggs(bot)
        if r.first_drone_s is None and carrying(eggs, MORPH_DRONE):
            r.first_drone_s = round(t, 2)
        if self.phase == "opening":
            await self._opening(bot, eggs)
        elif self.phase == "idle":
            await self._idle(bot)
        elif self.phase == "inject":
            await self._inject(bot)
        elif self.phase == "load":
            await self._load(bot, eggs)

    async def _opening(self, bot: CopilotBot, eggs: list[Unit]) -> None:
        t, r = bot.time, self.results
        overlords = carrying(eggs, MORPH_OVERLORD)
        r.overlord_eggs_max = max(r.overlord_eggs_max, overlords)
        if overlords and r.overlord_ordered_s is None:
            r.overlord_ordered_s, r.overlord_ordered_supply = round(t, 2), bot.supply_used
        done = bot.supply_cap >= 22
        if done or t > OPENING_WAIT_S:
            if done:
                r.overlord_done_s = round(t, 2)
            else:
                r.notes.append("the first overlord did not land in time")
            # at the cap, as before deviation 213 (the load's zerglings come by debug)
            r.opening_blocked_s = round(bot.copilot.stats.supply_capped_loops / 22.4, 1)
            r.opening_ok = (
                done
                and r.overlord_ordered_supply is not None
                and r.overlord_ordered_supply <= OPENING_OVERLORD_AT
                and r.overlord_ordered_s is not None
                and r.overlord_ordered_s <= OPENING_OVERLORD_BY_S
                and r.overlord_eggs_max == 1
                and r.opening_blocked_s <= OPENING_BLOCK_OK_S
            )
            self.known = {u.tag for u in bot.workers}
            hall = bot.townhalls.first
            self.idle_spot = hall.position.towards(bot.game_info.map_center, 4)
            await bot.client.debug_create_unit(
                [(UnitTypeId.DRONE, IDLE_DRONES, self.idle_spot, player(bot.player_id))]
            )
            r.idle_spawn_s = round(bot.time, 2)
            self.phase, self.since = "idle", bot.time

    async def _idle(self, bot: CopilotBot) -> None:
        t, r = bot.time, self.results
        # the spawned ones: new, idle and at the spot (not a drone hatching from an egg then)
        self.idle_tags += [
            u.tag
            for u in bot.workers
            if u.tag not in self.known
            and not order_ids(u)
            and u.distance_to(self.idle_spot) < IDLE_SPOT_RADIUS
        ]
        self.known |= set(self.idle_tags)
        for u in bot.workers:
            new = u.tag in self.idle_tags and str(u.tag) not in r.idle_jobs_after_s
            if new and order_ids(u)[:1] == [GATHER.value]:
                r.idle_jobs_after_s[str(u.tag)] = round(t - (r.idle_spawn_s or 0), 2)
        limit = self.idle_s + JOB_SLACK_S
        if len(r.idle_jobs_after_s) == IDLE_DRONES or t - self.since > limit + 2:
            r.idle_ok = len(r.idle_jobs_after_s) == IDLE_DRONES and all(
                s <= limit for s in r.idle_jobs_after_s.values()
            )
            await self._start_inject(bot)

    async def _start_inject(self, bot: CopilotBot) -> None:
        me = player(bot.player_id)
        start, center = bot.start_location, bot.game_info.map_center
        pool = await bot.find_placement(
            UnitTypeId.SPAWNINGPOOL, near=start.towards(center, -6), max_distance=12
        )
        second = natural(bot)
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.SPAWNINGPOOL, 1, pool or start.towards(center, -6), me),
                (UnitTypeId.HATCHERY, 1, second, me),
                (UnitTypeId.QUEEN, 1, start.towards(center, 3), me),
                (UnitTypeId.QUEEN, 1, second.towards(start, 3), me),
            ]
        )
        self.phase, self.since = "inject", bot.time

    async def _inject(self, bot: CopilotBot) -> None:
        t, r = bot.time, self.results
        queens = list(bot.units(UnitTypeId.QUEEN))
        if not self._energy_set and len(queens) >= 2 and len(bot.townhalls) >= 2:
            self.queens = [q.tag for q in queens]
            self.halls = [h.tag for h in bot.townhalls]
            await bot.client.debug_set_unit_value(self.queens, ENERGY, 25.0)
            self._energy_set = True
            r.queens_s = round(t, 2)
            return
        if r.queens_s is None:
            if t - self.since > INJECT_WAIT_S:
                r.notes.append("the pool, natural or queens did not appear")
                await self._start_load(bot)
            return
        for hall in bot.townhalls:
            if hall.has_buff(INJECTED) and str(hall.tag) not in r.injected_after_s:
                r.injected_after_s[str(hall.tag)] = round(t - r.queens_s, 2)
        self._share(bot)
        if t - r.queens_s >= INJECT_PHASE_S:
            r.inject_leases = bot.copilot.stats.acquires["auto_inject"]
            r.inject_ok = (
                len(r.injected_after_s) == len(self.halls) == 2
                and all(s <= INJECT_WAIT_S for s in r.injected_after_s.values())
                and r.inject_leases >= MIN_INJECTS
            )
            r.share_ok = r.share_violations == 0 and r.share_drones >= MIN_SHARE_DRONES
            await self._start_load(bot)

    def _share(self, bot: CopilotBot) -> None:
        r = self.results
        larva = len(bot.larva)
        eggs = list(bot.units(UnitTypeId.EGG))
        drone_eggs = {e.tag for e in eggs if carrying([e], MORPH_DRONE)}
        r.share_drones += len(drone_eggs - self._drone_eggs)
        self._drone_eggs = drone_eggs
        excess = len(drone_eggs) - r.share * (larva + len(eggs))
        r.share_steps += 1
        r.share_max_excess = round(max(r.share_max_excess, excess), 2)
        if excess > SHARE_SLACK:
            r.share_violations += 1

    async def _start_load(self, bot: CopilotBot) -> None:
        r = self.results
        opening = round((r.opening_blocked_s or 0.0) * 22.4)
        mid = bot.copilot.stats.supply_capped_loops - opening
        r.mid_supply_blocked_s = round(mid / 22.4, 1)
        r.mid_ok = r.mid_supply_blocked_s <= MID_BLOCK_OK_S
        await bot.client.debug_all_resources()
        await bot.client.debug_create_unit(
            [(UnitTypeId.OVERLORD, LOAD_OVERLORDS, bot.start_location, player(bot.player_id))]
        )
        self._load_blocked_start = bot.copilot.stats.supply_capped_loops
        self.phase, self.since, self._load_next = "load", bot.time, bot.time

    async def _load(self, bot: CopilotBot, eggs: list[Unit]) -> None:
        t, r = bot.time, self.results
        r.load_overlord_eggs_max = max(r.load_overlord_eggs_max, carrying(eggs, MORPH_OVERLORD))
        if t - self.since < LOAD_S:
            if t >= self._load_next:
                spot = bot.start_location.towards(bot.game_info.map_center, 6)
                await bot.client.debug_create_unit(
                    [(UnitTypeId.ZERGLING, 1, spot, player(bot.player_id))]
                )
                r.load_lings += 1
                ramp = min(1.0, (t - self.since) / LOAD_RAMP_S)
                every = LOAD_START_EVERY_S + (LOAD_EVERY_S - LOAD_START_EVERY_S) * ramp
                self._load_next += every
            return
        blocked = bot.copilot.stats.supply_capped_loops - self._load_blocked_start
        r.load_supply_blocked_s = round(blocked / 22.4, 1)
        r.load_ok = r.load_supply_blocked_s <= LOAD_BLOCK_OK_S
        self.finished = True
        bot.telemetry.emit("zerg_macro_results", **asdict(r))
        await bot.client.leave()

    def report(self) -> dict[str, Any]:
        r = self.results
        parts = (r.opening_ok, r.idle_ok, r.inject_ok, r.share_ok, r.mid_ok, r.load_ok)
        verdict = "PASS" if all(parts) else "FAIL"
        return {"scenario": "zerg_macro", "verdict": verdict, **asdict(r)}


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    # `share` checks Z2's share itself while nobody morphs larva, which Z36 would release after
    # share_release_s (tests/test_race_zerg_macro.py has that rule): kept here
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "races": {"zerg": {"larva": {"share_release_s": 0.0}}},
        },
    )
    zerg = cfg.races["zerg"]
    share = float(getattr(getattr(zerg, "larva", None), "share", 0.5))
    played = cfg.for_race()
    scenario = ZergMacroScenario(played.macro.idle_worker.idle_s, share)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-zerg_macro",
        scenario=scenario,
        game_time_limit=320,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[zerg_macro] result")
    for key, value in results.items():
        print(f"  {key}: {value}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
