"""Spike S10j (2v2 teammate, 2026-12-14): on the teammate map, does player 1 spend player 2's
money when its own runs out, and the other way round?

Steven's first game with the teammate (runs/20261214-075736): "发现好像我的钱不够，怎么也能花得出去啊？
现在资源是共享的吗？", and the teammate's orders were refused NotEnoughMinerals six times while
his bank was at 40-55. The map gives player 2's control and spending to player 1, one way
(S10b); S10b checked only orders to player 2's units.

One fast game on the shipped Maps/Teams/Flat64_2v2_teammate (about 25 s wall):
  A (the first steps; both banks 50, nothing mined yet)
    A1  our command center trains an SCV (50): Success, our bank 0
    A2  it trains a second one (queued): with our bank at 0, is it accepted, and does our
        bank stay 0 (someone else paid)?
    A3  the ally's nexus trains a probe (50): if A2 took player 2's 50, NotEnoughMinerals
  B (at 12 s; both have mined a little)
    B1  our bank M1; the ally's nexus is told to train 5 probes (250, more than player 2 has);
        a step later our bank M2: lower than M1 means player 2's orders spend ours too
Run from the repo (worktree): .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10j_shared_money.py
Evidence: runs/spikes/s10j-shared-money-<time>/result.json.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import ActionResult, AIBuild, Alliance, Difficulty, Race
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _host_game
from sc2.player import Bot, Computer
from sc2.unit_command import UnitCommand

MAP = "Flat64_2v2_teammate"


class Probe(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"steps": [], "errors": []}
        self.stage = 0
        self.m1 = 0

    async def on_start(self) -> None:
        self.client.game_step = 1

    def ally(self, t: UnitTypeId) -> list[Any]:
        return [u for u in self.all_units if u.alliance == Alliance.Ally.value and u.type_id == t]

    async def send(self, label: str, commands: list[UnitCommand]) -> list[str]:
        r = await self.client.actions(commands, return_successes=True)
        names = [ActionResult(x).name for x in r]
        self.log["steps"].append(
            {"t": round(self.time, 2), "loop": self.state.game_loop, "what": label,
             "result": names, "our_bank_before": self.minerals}
        )
        return names

    def note(self, label: str, **kw: Any) -> None:
        score = self.state.score
        self.log["steps"].append(
            {"t": round(self.time, 2), "loop": self.state.game_loop, "what": label,
             "our_bank": self.minerals,
             # 50 + collected - spent: what our bank would be if only we paid for our orders
             "our_score": {
                 "collected": score.collected_minerals,
                 "spent": score.spent_minerals,
                 "used_economy": score.used_minerals_economy,
                 "total_used_economy": score.total_used_minerals_economy,
                 "total_value_units": score.total_value_units,
             },
             "ally_probes": len(self.ally(UnitTypeId.PROBE)),
             "our_scvs": len(self.workers),
             **kw}
        )

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    async def _step(self) -> None:
        cc = self.townhalls.first
        nexus = self.ally(UnitTypeId.NEXUS)
        if not nexus:
            return
        nx = nexus[0]
        s = self.stage
        if s == 0:
            self.note("start", cc_orders=len(cc.orders))
            await self.send("A1 our CC trains an SCV", [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc)])
        elif s == 1:
            self.note("after A1", cc_orders=len(cc.orders))
            await self.send(
                "A2 our CC trains a second SCV, our bank 0",
                [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True)],
            )
        elif s == 2:
            self.note("after A2", cc_orders=len(cc.orders))
            await self.send("A3 the ally's nexus trains a probe", [UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx)])
        elif s == 3:
            self.note("after A3", nexus_active=bool(nx.is_active))
        elif s == 4:
            if self.time < 12:
                return
            self.m1 = self.minerals
            await self.send(
                "B1 the ally's nexus trains 5 probes",
                [UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx, queue=True) for _ in range(5)],
            )
        elif s == 5:
            self.note("after B1", our_bank_m1=self.m1, nexus_active=bool(nx.is_active))
        elif s == 6:
            self.note("after B1, a step later", our_bank_m1=self.m1)
        elif s == 7:
            # probes take 12 s: one paid shows one new probe by 40 s, all five show two or three
            if self.time < 40:
                return
            self.note("at 40 s: how many of B1's probes came", nexus_active=bool(nx.is_active))
        else:
            return
        self.stage += 1


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    require(MAP)
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10j-shared-money-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    bot = Probe()
    try:
        with game_lock(exclusive=False, label="s10j shared money spike (2v2 teammate)"):
            players = [
                Bot(Race.Terran, bot, name="us"),
                Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
            ]
            bot.log["outcome"] = repr(asyncio.run(_host_game(
                maps.get(MAP), players, realtime=False, game_time_limit=42)))
    except Exception as e:
        bot.log["error"] = f"{type(e).__name__}: {e}"
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    print(json.dumps(bot.log, indent=1))
    print(f"[s10j] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
