"""macro: the three auto-macro behaviors in one game on Simple64, unattended (deviation 36).

  idle    spawn IDLE_SCVS idle SCVs next to the Command Center; each must get a mining order
          (HARVEST_GATHER_SCV) within idle_s + JOB_SLACK_S (idle_worker)
  supply  the game starts at 12/15, at the early threshold: the copilot must start a supply depot,
          never two at once, finish it, and the builder must be back mining within
          JOB_SLACK_S of the depot finishing (auto_supply, then idle_worker's quick return:
          Steven, G3 game 2026-11-22, "should go back immediately")
  repair  damage the Command Center to REPAIR_FRACTION; its health must go up within
          REPAIR_WAIT_S. All SCVs are mining, so SC2's autocast does nothing here (verified
          2026-11-22); auto_repair has to pull a miner (Steven's choice, 2026-11-22).
  scv     the idle Command Center must start an SCV within its idle_s + JOB_SLACK_S of the
          moment one is possible (idle, 50 minerals, 1 supply left; the 3 spawned SCVs fill
          the supply at first) (auto_worker; Steven, after game 3)
  load    a mid-game supply cap (LOAD_DEPOTS more depots: past the opening's one-at-a-time
          rule, as in Steven's game 3, blocked from cap 54 on) and 5000 minerals, then
          marines faster and faster, as production grows in a game: one
          every LOAD_START_EVERY_S, down to every LOAD_EVERY_S (0.5 supply/s) over
          LOAD_RAMP_S, for LOAD_S in all; auto_supply must keep up, supply blocked at most
          LOAD_BLOCK_OK_S (Steven's game 3: one depot at a time, blocked 5 times). A jump
          straight to 0.5/s with 5 left cannot be covered by any depot timing (21 s to build):
          the first try did that and was blocked 13 s before the depots landed.
  gas     (deviation 212) after the load, the marines are removed and the main is at
          auto_worker's target (the command center idle); the synthetic human (as Steven
          would) has a mining SCV build a refinery on the nearest geyser. The command center
          must start an SCV within its idle_s + JOB_SLACK_S of the refinery being placed,
          before the refinery is done: a gas building being built counts in the target
          (Steven's 3rax game: no SCV from 0:55 to 1:10, the 3 for the refinery came only once
          it was done). With macro.auto_worker.count_gas_building false this part fails.

Each part reports PASS / FAIL with its numbers; the scenario passes when all of them do.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.macro.auto_worker import AutoWorker
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

IDLE_SCVS = 3
JOB_SLACK_S = 2.0
SUPPLY_WAIT_S = 60.0  # minerals for the depot, walking, 21 s of building
REPAIR_FRACTION = 0.5
REPAIR_WAIT_S = 20.0
LIFE = 2
LOAD_DEPOTS = 2
LOAD_START_EVERY_S = 6.0
LOAD_EVERY_S = 2.0
LOAD_RAMP_S = 40.0
LOAD_S = 100.0
LOAD_BLOCK_OK_S = 1.0
GAS_SETTLE_S = 3.0  # after the load's marines are removed, before the refinery is ordered
GAS_IDLE_WAIT_S = 30.0  # ...waiting at most this long for the command center idle at its target
GAS_WAIT_S = 45.0  # from the order: the walk, 21 s of building, and the SCV
TRAIN_SCV = AbilityId.COMMANDCENTERTRAIN_SCV
GATHER = AbilityId.HARVEST_GATHER_SCV.value
DEPOTS = {UnitTypeId.SUPPLYDEPOT, UnitTypeId.SUPPLYDEPOTLOWERED}


def gathering(unit: Unit) -> bool:
    return bool(unit.orders) and unit.orders[0].ability.exact_id.value == GATHER


@dataclass
class Results:
    idle_spawn_time: float | None = None
    idle_jobs_after_s: dict[str, float] = field(default_factory=dict)  # tag -> seconds to a job
    idle_ok: bool = False
    depot_started_time: float | None = None
    depot_finished_time: float | None = None
    depots_at_once_max: int = 0
    builder: int | None = None
    builder_job_after_s: float | None = None
    supply_cap_end: float | None = None
    supply_ok: bool = False
    repair_start_time: float | None = None
    cc_health_start: float | None = None
    cc_health_end: float | None = None
    repair_toggles: int = 0
    repair_ok: bool = False
    scv_after_s: float | None = None
    scv_ok: bool = False
    load_marines: int = 0
    load_depots_at_once_max: int = 0
    load_supply_blocked_s: float | None = None
    load_ok: bool = False
    gas_workers_before: int | None = None  # SCVs (alive + training) when the refinery is ordered
    gas_target_before: int | None = None  # auto_worker's target then (the main full)
    gas_target_building: int | None = None  # ...while the refinery is being built
    gas_ordered_time: float | None = None
    gas_placed_time: float | None = None
    gas_done_time: float | None = None
    gas_scv_time: float | None = None  # the command center's first SCV after it was placed
    gas_ok: bool = False
    notes: list[str] = field(default_factory=list)


class MacroScenario:
    def __init__(self, idle_s: float, scv_idle_s: float = 0.5) -> None:
        self.idle_s = idle_s
        self.scv_idle_s = scv_idle_s
        self._load_next = 0.0
        self._load_blocked_start = 0
        self._scv_possible_since: float | None = None
        self.results = Results()
        self.phase = "idle"
        self.since = 0.0
        self.known: set[int] = set()
        self.idle_tags: list[int] = []
        self.finished = False
        self._builder_idle_since: float | None = None
        self.human: SyntheticHuman | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        self.known = {u.tag for u in bot.workers}
        th = bot.townhalls.first
        await bot.client.debug_create_unit(
            [
                (
                    UnitTypeId.SCV,
                    IDLE_SCVS,
                    th.position.towards(bot.game_info.map_center, 4),
                    player(bot.player_id),
                )
            ]
        )
        self.results.idle_spawn_time = round(bot.time, 2)
        bot.telemetry.emit("scenario_start", scenario="macro")

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        r = self.results
        depots = [u for u in bot.structures if u.type_id in DEPOTS]
        building = [d for d in depots if d.build_progress < 1.0]
        r.depots_at_once_max = max(r.depots_at_once_max, len(building))
        if r.scv_after_s is None and bot.townhalls:
            th = bot.townhalls.first
            if any(o.ability.exact_id == TRAIN_SCV for o in th.orders):
                since = self._scv_possible_since if self._scv_possible_since is not None else t
                r.scv_after_s = round(t - since, 2)
                r.scv_ok = r.scv_after_s <= self.scv_idle_s + JOB_SLACK_S
            elif not th.orders and bot.supply_left >= 1 and bot.minerals >= 50:
                if self._scv_possible_since is None:
                    self._scv_possible_since = t
            else:
                self._scv_possible_since = None  # not possible (yet): start over
        if building and r.depot_started_time is None:
            r.depot_started_time = round(t, 2)
        if (
            depots
            and not building
            and r.depot_started_time is not None
            and r.depot_finished_time is None
        ):
            r.depot_finished_time = round(t, 2)
        if r.builder is None:
            for u in bot.workers:
                if u.orders and u.orders[0].ability.exact_id == AbilityId.TERRANBUILD_SUPPLYDEPOT:
                    r.builder = u.tag

        if self.phase == "idle":
            if not self.idle_tags:
                self.idle_tags = [u.tag for u in bot.workers if u.tag not in self.known]
            for u in bot.workers:
                new = u.tag in self.idle_tags and str(u.tag) not in r.idle_jobs_after_s
                if new and gathering(u):
                    r.idle_jobs_after_s[str(u.tag)] = round(t - (r.idle_spawn_time or 0), 2)
            limit = self.idle_s + JOB_SLACK_S
            if len(r.idle_jobs_after_s) == IDLE_SCVS or t - (r.idle_spawn_time or 0) > limit + 2:
                r.idle_ok = len(r.idle_jobs_after_s) == IDLE_SCVS and all(
                    s <= limit for s in r.idle_jobs_after_s.values()
                )
                self.phase, self.since = "supply", t
            return

        if self.phase == "supply":
            if r.depot_finished_time is not None and r.builder is not None:
                builder = bot.workers.find_by_tag(r.builder)
                if builder is not None and gathering(builder) and r.builder_job_after_s is None:
                    r.builder_job_after_s = round(t - r.depot_finished_time, 2)
                if (
                    r.builder_job_after_s is not None
                    or t - r.depot_finished_time > self.idle_s + JOB_SLACK_S + 3
                ):
                    r.supply_cap_end = bot.supply_cap
                    r.supply_ok = (
                        r.depots_at_once_max == 1
                        and r.builder_job_after_s is not None
                        and r.builder_job_after_s <= JOB_SLACK_S
                    )
                    await self._start_repair(bot)
            elif t - self.since > SUPPLY_WAIT_S:
                r.notes.append("no depot finished in time")
                r.supply_cap_end = bot.supply_cap
                await self._start_repair(bot)
            return

        if self.phase == "repair":
            cc = bot.townhalls.first if bot.townhalls else None
            if cc is not None:
                r.cc_health_end = round(cc.health, 1)
            if t - self.since > REPAIR_WAIT_S:
                r.repair_toggles = bot.copilot.stats.acquires["auto_repair"]
                r.repair_ok = (
                    r.cc_health_start is not None
                    and r.cc_health_end is not None
                    and r.cc_health_end > r.cc_health_start + 1
                )
                await bot.client.debug_all_resources()
                th = bot.townhalls.first
                for _ in range(LOAD_DEPOTS):
                    spot = await bot.find_placement(
                        UnitTypeId.SUPPLYDEPOT,
                        near=th.position.towards(bot.game_info.map_center, -9),
                        max_distance=15,
                    )
                    if spot is not None:
                        await bot.client.debug_create_unit(
                            [(UnitTypeId.SUPPLYDEPOT, 1, spot, player(bot.player_id))]
                        )
                # at the cap (deviation 213: the marines come by debug, nothing waits)
                self._load_blocked_start = bot.copilot.stats.supply_capped_loops
                self.phase, self.since, self._load_next = "load", t, t
            return

        if self.phase == "load":
            r.load_depots_at_once_max = max(r.load_depots_at_once_max, len(building))
            if t - self.since < LOAD_S:
                if t >= self._load_next:
                    spot = bot.townhalls.first.position.towards(bot.game_info.map_center, 6)
                    await bot.client.debug_create_unit(
                        [(UnitTypeId.MARINE, 1, spot, player(bot.player_id))]
                    )
                    r.load_marines += 1
                    ramp = min(1.0, (t - self.since) / LOAD_RAMP_S)
                    every = LOAD_START_EVERY_S + (LOAD_EVERY_S - LOAD_START_EVERY_S) * ramp
                    self._load_next += every
                return
            blocked = bot.copilot.stats.supply_capped_loops - self._load_blocked_start
            r.load_supply_blocked_s = round(blocked / 22.4, 1)
            r.load_ok = r.load_supply_blocked_s <= LOAD_BLOCK_OK_S
            marines = [u.tag for u in bot.units(UnitTypeId.MARINE)]
            if marines:  # their supply back: the SCV for the refinery must not wait for it
                await bot.client.debug_kill_unit(marines)
            self.phase, self.since = "gas", t
            return

        if self.phase == "gas":
            await self._gas(bot, t)

    async def _gas(self, bot: CopilotBot, t: float) -> None:
        """The gas part (module docstring): the main at auto_worker's target, a refinery
        ordered; an SCV must start while it is being built."""
        r = self.results
        worker = bot.copilot.behaviors.get("auto_worker")
        snap = bot.copilot.last_snapshot
        cc = bot.townhalls.first if bot.townhalls else None
        if not isinstance(worker, AutoWorker) or snap is None or cc is None:
            r.notes.append("gas: no auto_worker, snapshot or command center")
            await self._finish(bot)
            return
        if r.gas_ordered_time is None:
            if t - self.since < GAS_SETTLE_S:
                return
            count, target = worker.worker_count(snap), worker.target(snap)
            if cc.orders or count < target or bot.supply_left < 1 or bot.minerals < 125:
                if t - self.since > GAS_SETTLE_S + GAS_IDLE_WAIT_S:
                    r.notes.append(f"gas: the command center never idle at its target ({count})")
                    await self._finish(bot)
                return
            await self._order_refinery(bot, cc)
            r.gas_workers_before, r.gas_target_before = count, target
            r.gas_ordered_time, self.since = round(t, 2), t
            return
        refinery = next(iter(bot.structures(UnitTypeId.REFINERY)), None)
        if refinery is not None and r.gas_placed_time is None:
            r.gas_placed_time = round(t, 2)
        if refinery is not None and refinery.build_progress < 1.0:
            r.gas_target_building = worker.target(snap)
        if refinery is not None and refinery.build_progress >= 1.0 and r.gas_done_time is None:
            r.gas_done_time = round(t, 2)
        training = any(o.ability.exact_id == TRAIN_SCV for o in cc.orders)
        if r.gas_placed_time is not None and r.gas_scv_time is None and training:
            r.gas_scv_time = round(t, 2)
        if (r.gas_scv_time is None or r.gas_done_time is None) and t - self.since <= GAS_WAIT_S:
            return
        placed, scv, done = r.gas_placed_time, r.gas_scv_time, r.gas_done_time
        r.gas_ok = (
            placed is not None
            and scv is not None
            and (done is None or scv < done)
            and scv - placed <= self.scv_idle_s + JOB_SLACK_S
        )
        await self._finish(bot)

    async def _order_refinery(self, bot: CopilotBot, cc: Unit) -> None:
        """The human's part: the mining SCV nearest the main's nearest geyser builds a
        refinery on it, then goes back to the minerals (queued)."""
        assert self.human is not None
        geyser = bot.vespene_geyser.closest_to(cc)
        miners = [u for u in bot.workers if gathering(u) and not u.is_carrying_resource]
        if not miners:
            miners = [u for u in bot.workers if gathering(u)]
        if not miners:
            self.results.notes.append("gas: no mining SCV")
            return
        scv = min(miners, key=lambda u: u.distance_to(geyser))
        await self.human.order([scv.tag], AbilityId.TERRANBUILD_REFINERY, geyser.tag)
        field_ = bot.mineral_field.closest_to(cc)
        await self.human.order([scv.tag], AbilityId.HARVEST_GATHER_SCV, field_.tag, queue=True)

    async def _finish(self, bot: CopilotBot) -> None:
        self.finished = True
        bot.telemetry.emit("macro_results", **asdict(self.results))
        await bot.client.leave()

    async def _start_repair(self, bot: CopilotBot) -> None:
        cc = bot.townhalls.first
        value = max(1.0, cc.health_max * REPAIR_FRACTION)
        await bot.client.debug_set_unit_value([cc.tag], LIFE, value)
        self.results.cc_health_start = round(value, 1)
        self.results.repair_start_time = round(bot.time, 2)
        self.phase, self.since = "repair", bot.time

    def report(self) -> dict[str, Any]:
        r = self.results
        parts = (r.idle_ok, r.supply_ok, r.repair_ok, r.scv_ok, r.load_ok, r.gas_ok)
        verdict = "PASS" if all(parts) else "FAIL"
        return {"scenario": "macro", "verdict": verdict, **asdict(r)}


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    cfg = with_overrides(cfg, {"game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}}})
    scenario = MacroScenario(cfg.macro.idle_worker.idle_s, cfg.macro.auto_worker.idle_s)
    outcome = run_copilot_game(
        cfg, realtime=False, run_prefix="scenario-macro", scenario=scenario, game_time_limit=280
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[macro] result")
    for key in (
        "idle_jobs_after_s",
        "idle_ok",
        "depot_started_time",
        "depot_finished_time",
        "depots_at_once_max",
        "builder_job_after_s",
        "supply_cap_end",
        "supply_ok",
        "cc_health_start",
        "cc_health_end",
        "repair_toggles",
        "repair_ok",
        "scv_after_s",
        "scv_ok",
        "load_marines",
        "load_depots_at_once_max",
        "load_supply_blocked_s",
        "load_ok",
        "gas_workers_before",
        "gas_target_before",
        "gas_target_building",
        "gas_ordered_time",
        "gas_placed_time",
        "gas_scv_time",
        "gas_done_time",
        "gas_ok",
        "notes",
        "verdict",
    ):
        print(f"  {key}: {results[key]}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
