"""Spikes S10d, S10e, S10g (2v2 teammate, 2026-12-13), one game: us (player 1, Terran) plus a
Protoss ally (player 2) and two enemies on Flat64_2v2 with S10b's `pre2` script (one-way shared
control and spending from 2 to 1; `AIStart(2, true, 0); MeleeInitAI();`).

S10d  Can we know the ally's minerals? The observation has only ours. Estimate:
        bank = 50 + (drop in mineral_contents of the fields near the ally's nexus)
                  - 5 x (ally probes carrying minerals) - what we spent with its units
      Checked against the game: when the estimate first reaches a cost T, a build order with an
      ally probe (assimilator 75, pylon 100, nexus 400) should be Success; at T-5 it should be
      NotEnoughMinerals. The probe is stopped the next step, so nothing is spent. Then three
      probes are trained (150 spent) and pylon 100 is checked again.
S10e  What does the ally's "campaign AI" still do? At 85 s four enemy zerglings (player 3) are
      made at the ally's mineral line and an ally zealot 14 away, idle: do probes or the zealot
      move on their own? Does it ever chrono boost by itself?
S10g  Is the ally nexus's energy visible, and does our chrono boost on it work?

Run from the repo: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10d_ally_state.py [pre2|noai]
Evidence: runs/spikes/s10d-ally-state-<time>/result.json. Not a registered spike; ruff and mypy
do not check docs/.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Alliance, Difficulty, Race
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _host_game
from sc2.player import Bot, Computer
from sc2.position import Point2
from sc2.sc2process import SC2Process
from sc2.unit_command import UnitCommand

WALL_CAP_S = 225.0
LAUNCHED: list[Any] = []
OLD_ALLY = "libNtve_gf_SetAlliance(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVision);"
ONEWAY = (
    "libNtve_gf_SetAllianceOneWay(2, 1, libNtve_ge_AllianceSetting_AllyWithSharedVisionControlAndSpending); "
    "libNtve_gf_SetAllianceOneWay(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVision);"
)
VARIANTS = {
    "pre2": [(OLD_ALLY, ONEWAY), ("MeleeInitAI();", "AIStart(2, true, 0); MeleeInitAI();")],
    # the control for S10e: no Computer has an AI, so what units do there is their own reaction
    "noai": [(OLD_ALLY, ONEWAY), ("MeleeInitAI();", "")],
}
CARRY_MINERALS = BuffId.CARRYMINERALFIELDMINERALS


def make_map(maps_dir: Path, variant: str) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    for old, new in VARIANTS[variant]:
        assert old in script, old
        script = script.replace(old, new)
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"S10d_{variant}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Probe(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"trials": [], "events": [], "errors": [], "energy": [],
                                    "attack": []}
        self.fields0: dict[int, int] = {}
        self.fields_now: dict[int, int] = {}
        self.spent = 0
        self.nexus: Any = None
        self.done: set[str] = set()
        self.to_stop: list[int] = []
        self.trial_plan = [("assimilator", 75), ("pylon", 100), ("nexus", 400)]
        self.after_spend_plan = [("nexus", 400)]
        self.zealot_start: Point2 | None = None

    def note(self, what: str, **data: Any) -> None:
        self.log["events"].append({"t": round(self.time, 1), "what": what, **data})

    async def on_start(self) -> None:
        self.client.game_step = 2

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    def ally(self, *types: UnitTypeId) -> list[Any]:
        return [u for u in self.all_units if u.alliance == Alliance.Ally.value
                and (not types or u.type_id in types)]

    def estimate(self, probes: list[Any]) -> int:
        mined = sum(self.fields0[t] - self.fields_now[t] for t in self.fields0)
        carrying = sum(1 for p in probes if CARRY_MINERALS in p.buffs)
        return 50 + mined - 5 * carrying - self.spent

    async def act(self, cmd: UnitCommand) -> str:
        results = await self.client.actions([cmd], return_successes=True)
        return ",".join(r.name for r in results) or "none"

    async def _step(self) -> None:
        probes = self.ally(UnitTypeId.PROBE)
        nexi = self.ally(UnitTypeId.NEXUS)
        if self.nexus is None and nexi:
            self.nexus = min(nexi, key=lambda n: n.distance_to(self.game_info.map_center))
            home = self.nexus.position
            p = home.towards(self.game_info.map_center, 7)
            await self.client.debug_create_unit([[UnitTypeId.PYLON, 2, p, 2]])
            self.note("ally_nexus", at=[round(home.x, 1), round(home.y, 1)])
        if self.nexus is None:
            return
        nexus = next((n for n in nexi if n.tag == self.nexus.tag), self.nexus)
        for f in self.mineral_field.closer_than(12, nexus):
            if f.is_visible and f.mineral_contents > 0:
                self.fields0.setdefault(f.tag, f.mineral_contents)
                self.fields_now[f.tag] = f.mineral_contents
        for tag in self.to_stop:
            unit = next((u for u in probes if u.tag == tag), None)
            if unit is not None:
                await self.act(UnitCommand(AbilityId.STOP, unit))
        self.to_stop.clear()
        est = self.estimate(probes)
        # S10d: affordability trials (build orders stopped before they spend)
        after = "spend" in self.done
        plan = self.after_spend_plan if after else self.trial_plan
        for name, cost in plan:
            for kind, low, high, expect in (("below", cost - 5, cost, "NotEnoughMinerals"),
                                            ("at", cost, cost + 5, "Success")):
                key = f"{name}{cost}-{kind}-{'after' if after else 'first'}"
                if key in self.done or not (low <= est < high) or not probes:
                    continue
                result = await self.try_build(name, probes, nexus)
                self.done.add(key)
                self.log["trials"].append({"t": round(self.time, 1), "trial": key,
                                           "estimate": est, "expect": expect,
                                           "result": result})
        # spend 150 once the estimate is 500: three probes from the ally nexus (paid at once);
        # the estimate then crosses 400 again for the after-spending check
        if est >= 500 and "spend" not in self.done:
            self.done.add("spend")
            results = [await self.act(UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nexus))
                       for _ in range(3)]
            paid = 50 * sum(1 for r in results if r == "Success")
            self.spent += paid
            self.note("trained", results=results, spent=paid, estimate_after=est - paid)
        # S10g: the nexus's energy; our chrono boost at 45 s
        if int(self.time) % 5 == 0 and f"e{int(self.time)}" not in self.done:
            self.done.add(f"e{int(self.time)}")
            self.log["energy"].append({
                "t": round(self.time, 1), "energy": round(nexus.energy, 1),
                "chrono": BuffId.CHRONOBOOSTENERGYCOST in nexus.buffs, "estimate": est,
                "probes": len(probes), "carrying": sum(1 for p in probes if CARRY_MINERALS in p.buffs),
                "structures": sorted({u.type_id.name for u in self.ally() if u.is_structure}),
            })
        if self.time >= 45 and "chrono" not in self.done:
            self.done.add("chrono")
            result = await self.act(
                UnitCommand(AbilityId.EFFECT_CHRONOBOOSTENERGYCOST, nexus, nexus))
            self.note("chrono", result=result, energy_before=round(nexus.energy, 1))
        # S10e: enemy zerglings at the ally's mineral line, an idle ally zealot 14 away
        if self.time >= 85 and "attack" not in self.done:
            self.done.add("attack")
            fields = self.mineral_field.closer_than(12, nexus)
            line = fields.center.towards(nexus.position, 2) if fields else nexus.position
            self.zealot_start = line.towards(self.game_info.map_center, 14)
            await self.client.debug_create_unit([
                [UnitTypeId.ZERGLING, 4, line, 3],
                [UnitTypeId.ZEALOT, 1, self.zealot_start, 2],
            ])
            self.note("attack_made", line=[round(line.x, 1), round(line.y, 1)])
        if "attack" in self.done and int(self.time * 2) % 2 == 0:
            lings = [u for u in self.all_units if u.type_id == UnitTypeId.ZERGLING
                     and u.owner_id == 3]
            zealots = self.ally(UnitTypeId.ZEALOT)
            row = {
                "t": round(self.time, 1), "probes": len(probes),
                "probes_far_from_nexus": sum(1 for p in probes if p.distance_to(nexus) > 9),
                "lings": len(lings), "ling_hp": [round(u.health) for u in lings],
                "zealot_moved": (round(zealots[0].distance_to(self.zealot_start), 1)
                                 if zealots and self.zealot_start else None),
            }
            if not self.log["attack"] or self.log["attack"][-1]["t"] != row["t"]:
                self.log["attack"].append(row)

    async def try_build(self, name: str, probes: list[Any], nexus: Any) -> str:
        center = self.game_info.map_center
        worker = min(probes, key=lambda p: p.distance_to(nexus))
        if name == "assimilator":
            geysers = self.vespene_geyser.closer_than(12, nexus)
            if not geysers:
                return "no geyser"
            cmd = UnitCommand(AbilityId.PROTOSSBUILD_ASSIMILATOR, worker, geysers.first)
        elif name == "pylon":
            spot = await self.find_placement(UnitTypeId.PYLON, nexus.position.towards(center, 10))
            if spot is None:
                return "no spot"
            cmd = UnitCommand(AbilityId.PROTOSSBUILD_PYLON, worker, spot)
        else:
            near = await self.get_next_expansion()
            spot = near and await self.find_placement(UnitTypeId.NEXUS, near, max_distance=8,
                                                      placement_step=1)
            if spot is None:
                return "no expansion"
            cmd = UnitCommand(AbilityId.PROTOSSBUILD_NEXUS, worker, spot)
        result = await self.act(cmd)
        self.to_stop.append(worker.tag)
        return result

    async def on_end(self, game_result: Any) -> None:
        self.log["result"] = str(game_result)


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require("Flat64_2v2")
    maps_dir = Path(report.map_path).parents[1]
    variant = sys.argv[1] if len(sys.argv) > 1 else "pre2"
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime(f"s10d-ally-state-{variant}-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    real_launch = SC2Process._launch

    def launch(self: Any) -> Any:
        p = real_launch(self)
        LAUNCHED.append(p)
        return p

    SC2Process._launch = launch  # type: ignore[method-assign]
    stop = threading.Event()

    def watchdog() -> None:
        if not stop.wait(WALL_CAP_S):
            for p in LAUNCHED:
                p.kill()

    threading.Thread(target=watchdog, daemon=True).start()
    started = time.perf_counter()
    made = make_map(maps_dir, variant)
    bot = Probe()
    try:
        with game_lock(exclusive=False, label="s10d ally state spike (2v2 teammate)"):
            players = [
                Bot(Race.Terran, bot, name="Steven"),
                Computer(Race.Protoss, Difficulty.Easy, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.Easy, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.Easy, AIBuild.Macro),
            ]
            outcome = asyncio.run(_host_game(maps.get(f"S10d_{variant}"), players, realtime=False,
                                             game_time_limit=115))
            bot.log["outcome"] = repr(outcome)
    finally:
        stop.set()
        made.unlink(missing_ok=True)
        if not any(made.parent.iterdir()):
            made.parent.rmdir()
    bot.log["wall_s"] = round(time.perf_counter() - started, 1)
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in bot.log.items() if k != "attack"}, indent=1))
    print("attack:", json.dumps(bot.log["attack"][::4]))
    print(f"[s10d] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
