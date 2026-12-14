"""Spike S10i (2v2 teammate T1, 2026-12-13): can the copilot build with the ally's probes?

Questions for the teammate's macro (one fast game on S10b's `pre2` map, about 20 s wall):
  1. A building-placement query for a GATEWAY next to the ally's pylon: does it pass without a
     placing unit (the query is player 1's) and with an ally probe as `placing_unit_tag`?
  2. The ally probe's build command at the spot the query passed: Success, and does the
     gateway appear?
  3. A nexus told to rally workers to a mineral field: does a new probe go mining by itself?
  4. `is_active` of the ally's nexus while it trains (orders are never visible: S10b).
Run from the repo: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10i_ally_build.py
Evidence: runs/spikes/s10i-ally-build-<time>/result.json.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from s2clientprotocol import query_pb2
from s2clientprotocol import sc2api_pb2 as sc_pb
from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Alliance, Difficulty, Race
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _host_game
from sc2.player import Bot, Computer
from sc2.position import Point2
from sc2.unit_command import UnitCommand

sys.path.insert(0, str(Path(__file__).parent))
from s10h_unselectable import make_map  # noqa: E402


class Probe(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"queries": {}, "events": [], "errors": [], "nexus_active": []}
        self.done: set[str] = set()
        self.pylon_at: Point2 | None = None
        self.gate_spot: Point2 | None = None
        self.builder = 0
        self.probes_before: set[int] = set()

    async def on_start(self) -> None:
        self.client.game_step = 4

    def ally(self, t: UnitTypeId) -> list[Any]:
        return [u for u in self.all_units if u.alliance == Alliance.Ally.value and u.type_id == t]

    async def query(self, ability: AbilityId, spots: list[Point2], placer: int | None) -> list[str]:
        reqs = []
        for p in spots:
            q = query_pb2.RequestQueryBuildingPlacement(ability_id=ability.value)
            q.target_pos.x, q.target_pos.y = p.x, p.y
            if placer:
                q.placing_unit_tag = placer
            reqs.append(q)
        r = await self.client._execute(query=query_pb2.RequestQuery(placements=reqs,
                                                                    ignore_resource_requirements=True))
        from sc2.data import ActionResult
        return [ActionResult(x.result).name for x in r.query.placements]

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    async def _step(self) -> None:
        nexus = self.ally(UnitTypeId.NEXUS)
        if not nexus:
            return
        nx = nexus[0]
        self.log["nexus_active"].append((round(self.time, 1), bool(nx.is_active)))
        center = self.game_info.map_center
        if "pylon" not in self.done:
            self.done.add("pylon")
            self.pylon_at = nx.position.towards(center, 7).rounded
            await self.client.debug_create_unit([[UnitTypeId.PYLON, 1, self.pylon_at, 2]])
            return
        if self.time > 3 and "query" not in self.done and self.ally(UnitTypeId.PYLON):
            self.done.add("query")
            assert self.pylon_at is not None
            spots = [self.pylon_at + Point2((dx, dy)) for dx, dy in
                     ((3.5, 0.5), (-3.5, 0.5), (0.5, 3.5), (0.5, -3.5))]
            probes = self.ally(UnitTypeId.PROBE)
            self.builder = probes[0].tag
            self.log["queries"]["gateway_no_placer"] = await self.query(
                AbilityId.PROTOSSBUILD_GATEWAY, spots, None)
            self.log["queries"]["gateway_ally_probe"] = await self.query(
                AbilityId.PROTOSSBUILD_GATEWAY, spots, self.builder)
            self.log["queries"]["pylon_no_placer"] = await self.query(
                AbilityId.PROTOSSBUILD_PYLON, spots, None)
            far = [nx.position.towards(center, -25)]
            self.log["queries"]["gateway_unpowered_ally_probe"] = await self.query(
                AbilityId.PROTOSSBUILD_GATEWAY, far, self.builder)
            ok = [s for s, r in zip(spots, self.log["queries"]["gateway_ally_probe"], strict=True)
                  if r == "Success"]
            self.gate_spot = ok[0] if ok else spots[0]
            # rally the nexus's workers to a mineral field, then train one probe
            field = self.mineral_field.closest_to(nx)
            rally = await self.client.actions(
                [UnitCommand(AbilityId.RALLY_WORKERS, nx, field)], return_successes=True)
            self.log["rally"] = [x.name for x in rally]
            self.probes_before = {p.tag for p in probes}
            return
        if self.time > 6 and "train" not in self.done:
            self.done.add("train")
            r = await self.client.actions(
                [UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx)], return_successes=True)
            self.log["train"] = [x.name for x in r]
            self.log["events"].append((round(self.time, 1), "train sent"))
            return
        if self.time > 30 and "build" not in self.done:
            self.done.add("build")
            probe = next((p for p in self.ally(UnitTypeId.PROBE) if p.tag == self.builder), None)
            if probe is not None and self.gate_spot is not None:
                r = await self.client.actions(
                    [UnitCommand(AbilityId.PROTOSSBUILD_GATEWAY, probe, self.gate_spot)],
                    return_successes=True)
                self.log["build"] = [x.name for x in r]
                self.log["events"].append((round(self.time, 1), "build sent"))
            return
        new = [p for p in self.ally(UnitTypeId.PROBE)
               if "train" in self.done and p.tag not in self.probes_before]
        if new and "new_probe" not in self.done:
            self.done.add("new_probe")
            self.log["events"].append((round(self.time, 1), f"new probe at {new[0].position.rounded}"))
            self.new_tag = new[0].tag
            self.new_at = new[0].position
        if "new_probe" in self.done and "new_probe_later" not in self.done and self.time > 28:
            self.done.add("new_probe_later")
            p = next((u for u in self.ally(UnitTypeId.PROBE) if u.tag == self.new_tag), None)
            if p is not None:
                self.log["new_probe_moved"] = round(p.distance_to(self.new_at), 1)
                self.log["new_probe_carrying"] = [b.name for b in p.buffs]
        if "build" in self.done and "gate_seen" not in self.done:
            gates = self.ally(UnitTypeId.GATEWAY)
            if gates:
                self.done.add("gate_seen")
                self.log["events"].append(
                    (round(self.time, 1), f"gateway progress {gates[0].build_progress:.2f}"))
                self.log["gateway_active"] = bool(gates[0].is_active)


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require("Flat64_2v2")
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10i-ally-build-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    made = make_map(maps_dir, "pre2")
    bot = Probe()
    try:
        with game_lock(exclusive=False, label="s10i ally build spike (2v2 teammate)"):
            players = [
                Bot(Race.Terran, bot, name="us"),
                Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
            ]
            bot.log["outcome"] = repr(asyncio.run(_host_game(
                maps.get("S10h_pre2"), players, realtime=False, game_time_limit=45)))
    except Exception as e:
        bot.log["error"] = f"{type(e).__name__}: {e}"
    finally:
        made.unlink(missing_ok=True)
        if not any(made.parent.iterdir()):
            made.parent.rmdir()
    active = bot.log.pop("nexus_active")
    bot.log["nexus_active_true_at"] = [t for t, a in active if a][:3]
    bot.log["nexus_active_samples"] = len(active)
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    print(json.dumps(bot.log, indent=1))
    print(f"[s10i] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
