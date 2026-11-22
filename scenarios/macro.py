"""macro: the three auto-macro behaviors in one game on Simple64, unattended (deviation 36).

  idle    spawn IDLE_SCVS idle SCVs next to the Command Center; each must get a mining order
          (HARVEST_GATHER_SCV) within idle_s + JOB_SLACK_S (idle_worker)
  supply  the game starts at 12/15, at the early threshold: the copilot must start a supply depot,
          never two at once, finish it, and the builder must be back mining within
          idle_s + JOB_SLACK_S of the depot finishing (auto_supply, then idle_worker)
  repair  damage the Command Center to REPAIR_FRACTION; its health must go up within
          REPAIR_WAIT_S. All SCVs are mining, so SC2's autocast does nothing here (verified
          2026-11-22); auto_repair has to pull a miner (Steven's choice, 2026-11-22).

Each part reports PASS / FAIL with its numbers; the scenario passes when all three do.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

IDLE_SCVS = 3
JOB_SLACK_S = 2.0
SUPPLY_WAIT_S = 60.0  # minerals for the depot, walking, 21 s of building
REPAIR_FRACTION = 0.5
REPAIR_WAIT_S = 20.0
LIFE = 2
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
    notes: list[str] = field(default_factory=list)


class MacroScenario:
    def __init__(self, idle_s: float) -> None:
        self.idle_s = idle_s
        self.results = Results()
        self.phase = "idle"
        self.since = 0.0
        self.known: set[int] = set()
        self.idle_tags: list[int] = []
        self.finished = False
        self._builder_idle_since: float | None = None

    async def on_start(self, bot: CopilotBot) -> None:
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
                        and r.builder_job_after_s <= self.idle_s + JOB_SLACK_S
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
                self.finished = True
                bot.telemetry.emit("macro_results", **asdict(r))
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
        verdict = "PASS" if (r.idle_ok and r.supply_ok and r.repair_ok) else "FAIL"
        return {"scenario": "macro", "verdict": verdict, **asdict(r)}


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    cfg = with_overrides(cfg, {"game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}}})
    scenario = MacroScenario(cfg.macro.idle_worker.idle_s)
    outcome = run_copilot_game(
        cfg, realtime=False, run_prefix="scenario-macro", scenario=scenario, game_time_limit=160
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
        "notes",
        "verdict",
    ):
        print(f"  {key}: {results[key]}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
