"""drone_count: what SC2's worker supply (`food_workers`, burnysc2's `supply_workers`) counts for
Zerg, against the drones in the observation (rule 3). The Protoss session found a worker inside
a gas building missing from the observation (ec2ffe8, deviation 105); the shared auto_worker
now counts the larger of the two. Before LarvaDrones does the same, this checks the Zerg cases:
a drone egg (LarvaDrones counts eggs on the way itself: an egg in food_workers too would count
twice), a drone becoming a building, drones inside an extractor. On Simple64, unattended, not
realtime, the copilot's assists off; about 30 s.

  setup    5000 minerals (debug); 2 drones from larva; a drone builds an extractor on the
           nearest geyser
  gas      when it is done: 3 drones to it
  samples  every step: drones seen, drone eggs, supply_workers, food_used; the end at END_S

The checks (the verdict): eggs not in food_workers (while eggs are there, before the extractor
and no drone inside anything); the building drone leaves it; with drones on gas, food_workers
above the drones seen at some step (one inside) and never below them.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import quiet
from scenarios.zerg_common import MICRO_OFF

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

SETUP_S = 1.0
ORDERS_S = 2.0  # run 1: the debug minerals come a step later; orders sent with them failed
END_S = 75.0
GAS_FOR_S = 20.0  # sampled this long with 3 on gas
MORPH_DRONE = AbilityId.LARVATRAIN_DRONE
BUILD_EXTRACTOR = AbilityId.ZERGBUILD_EXTRACTOR
GATHER = AbilityId.HARVEST_GATHER_DRONE


@dataclass
class Results:
    samples: list[dict[str, Any]] = field(default_factory=list)  # each change
    eggs_window: list[dict[str, Any]] = field(default_factory=list)  # steps with drone eggs
    extractor_placed_s: float | None = None
    extractor_done_s: float | None = None
    gas_from_s: float | None = None
    most_above_on_gas: int = 0  # food_workers - drones seen, with drones on gas
    least_above_on_gas: int = 0
    eggs_not_counted: bool = False
    builder_left: bool = False
    gas_counted: bool = False
    notes: list[str] = field(default_factory=list)


class DroneCountScenario:
    def __init__(self) -> None:
        self.results = Results()
        self.finished = False
        self.human: SyntheticHuman | None = None
        self._money = False
        self._setup = False
        self._gas_sent = False
        self._prev: tuple[int, int] | None = None  # (seen, food_workers) a step ago
        self.food_at_build: list[int] = []  # food_workers the step before and at placement
        self._last: tuple[int, int, int, int] | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        # the copilot stays out of it: its macro would spend the bank, its micro move the units
        quiet(bot, micro_off=MICRO_OFF)
        bot.telemetry.emit("scenario_start", scenario="drone_count")
        self.human = SyntheticHuman(bot)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t, r = bot.time, self.results
        if not self._money:
            if t >= SETUP_S:
                await bot.client.debug_minerals()
                self._money = True
            return
        if not self._setup:
            if t >= ORDERS_S:
                await self._start(bot)
            return
        self._sample(bot)
        done = bot.structures(UnitTypeId.EXTRACTOR).ready
        if done and r.extractor_done_s is None:
            r.extractor_done_s = round(t, 2)
        if done and not self._gas_sent and self.human is not None:
            mining = [d for d in bot.workers if d.is_gathering][:3]
            await self.human.order([d.tag for d in mining], GATHER, done.first.tag)
            self._gas_sent = True
            r.gas_from_s = round(t, 2)
        if t >= END_S or (r.gas_from_s is not None and t - r.gas_from_s >= GAS_FOR_S):
            self._finish()
            await bot.client.leave()

    async def _start(self, bot: CopilotBot) -> None:
        assert self.human is not None
        larva = sorted(bot.larva, key=lambda u: u.tag)[:2]
        for u in larva:
            await self.human.order([u.tag], MORPH_DRONE)
        geyser = bot.vespene_geyser.closest_to(bot.start_location)
        builder = bot.workers.closest_to(geyser)
        await self.human.order([builder.tag], BUILD_EXTRACTOR, geyser.tag)
        self._setup = True

    def _sample(self, bot: CopilotBot) -> None:
        r = self.results
        seen = len(bot.units.of_type({UnitTypeId.DRONE, UnitTypeId.DRONEBURROWED}))
        eggs = sum(
            1
            for e in bot.units(UnitTypeId.EGG)
            if any(o.ability_id == MORPH_DRONE.value for o in e._proto.orders)
        )
        food = int(bot.supply_workers)
        used = int(bot.supply_used)
        t = round(bot.time, 2)
        sample = {"t": t, "seen": seen, "drone_eggs": eggs, "food_workers": food, "used": used}
        if (seen, eggs, food, used) != self._last:
            r.samples.append(sample)
            self._last = (seen, eggs, food, used)
        if bot.structures(UnitTypeId.EXTRACTOR) and r.extractor_placed_s is None:
            r.extractor_placed_s = t  # the builder became it in this step
            if self._prev is not None:
                self.food_at_build = [self._prev[1], food]
        if eggs and r.extractor_placed_s is None:
            r.eggs_window.append(sample)
        self._prev = (seen, food)
        if r.gas_from_s is not None and t > r.gas_from_s + 2.0:
            above = food - seen
            r.most_above_on_gas = max(r.most_above_on_gas, above)
            r.least_above_on_gas = min(r.least_above_on_gas, above)

    def _finish(self) -> None:
        r = self.results
        # before the extractor, nothing is inside anything: food_workers is the drones seen
        # unless it counts the eggs too
        r.eggs_not_counted = bool(r.eggs_window) and all(
            s["food_workers"] == s["seen"] for s in r.eggs_window
        )
        build = self.food_at_build
        r.builder_left = len(build) == 2 and build[1] == build[0] - 1
        r.notes.append(f"food_workers the step before / at the extractor's placement: {build}")
        r.gas_counted = r.most_above_on_gas >= 1 and r.least_above_on_gas >= 0
        if not r.eggs_window:
            r.notes.append("no step with drone eggs before the extractor")
        self.finished = True

    def report(self) -> dict[str, Any]:
        r = self.results
        ok = r.eggs_not_counted and r.builder_left and r.gas_counted
        return {"scenario": "drone_count", "verdict": "PASS" if ok else "FAIL", **asdict(r)}


def run(cfg: Config, **_: object) -> int:
    changes: dict[str, Any] = {
        "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
    }
    scenario = DroneCountScenario()
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix="scenario-drone_count",
        scenario=scenario,
        game_time_limit=int(END_S) + 30,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[drone_count] result")
    for key, value in results.items():
        if key == "samples":
            for s in value:
                print(f"  sample: {s}")
            continue
        print(f"  {key}: {value}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
