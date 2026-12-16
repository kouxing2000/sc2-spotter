"""Spike S10n (2v2 teammate, 2026-12-14): does the teammate map keep the teammate off
Steven's money while he has 400 minerals or less, and Steven off the teammate's always?

Steven 2026-12-14: "你也别借我的低于400" (and "我不能借你"). The teammate map's bank
trigger (copilot/team_maps.py) sets `PlayerSetAlliance(1, c_allianceIdSpend, 2, lend)` each
game loop that `lend` (player 1 has over 400 minerals) changes; the alliance is off at start
(the second alliance block clears it, S10k). With it off, an order of player 2 that its own
bank cannot pay should be refused (NotEnoughMinerals) instead of taking ours. The second run
also cleared 2 -> 1 spending after the second alliance block (the control alliance gives it,
S10j), so an order of ours that our bank cannot pay should be refused too.

Results (runs/spikes/s10n-lend-guard-20261214-093248 and -093500):
- first run, the guard alone: A1 Success from its 50; A2 NotEnoughMinerals, ours 50 untouched;
  B Success at our 455, 25 from its bank and 25 from ours; C2 NotEnoughMinerals at our 230.
- second run, 2 -> 1 spending cleared too: D2 NotEnoughMinerals, its 50 untouched; but every
  order for its units was refused, CantSpend, even A1 with its own 50; B Success at our 455
  took all 100 from ours, its 50 untouched. The copilot needs that permission to spend the
  teammate's money at all, so the map keeps it (S10o tried a switch per order).

One fast game on Maps/Teams/Flat64_2v2_teammate as `copilot maps make-team` writes it now,
about 25 s wall. We (player 1) never spend until C1. Player 2's probes patrol far away from
the start, so its bank stays near 0:
  D1  0 s:   our command center trains an SCV (our 50)              -> Success
  D2  next:  one more SCV, our bank 0, its 50                       -> NotEnoughMinerals, its 50
  A1  0.5 s: its nexus trains a probe (its 50)                     -> Success, ours stays
  A2  next:  its nexus queues one more than its bank pays          -> NotEnoughMinerals
  B   once ours is over 450: one more than its bank pays           -> Success, ours drops
  C1  our command center queues SCVs until ours is under 300
  C2  3 steps later: one more than its bank pays                   -> NotEnoughMinerals
Its bank is read off the bank markers (S10m). Run from the worktree:
.venv\\Scripts\\python.exe docs\\2v2-spikes\\s10n_lend_guard.py
Evidence: runs/spikes/s10n-lend-guard-<time>/result.json.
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
        self.stage = "patrol"
        self.wait = 0

    async def on_start(self) -> None:
        self.client.game_step = 2

    def ally(self, kind: UnitTypeId) -> list[Any]:
        return [
            u for u in self.all_units if u.alliance == Alliance.Ally.value and u.type_id == kind
        ]

    def ally_bank(self) -> int | None:
        for u in self.all_units:
            if u.alliance == Alliance.Ally.value and round(u.health_max) == 100001:
                return round(u.health) - 1
        return None

    def note(self, what: str, **extra: Any) -> None:
        self.log["steps"].append(
            {
                "t": round(self.time, 2),
                "what": what,
                "ours": self.minerals,
                "ally": self.ally_bank(),
                **extra,
            }
        )

    async def send(self, what: str, commands: list[UnitCommand]) -> None:
        before = (self.minerals, self.ally_bank())
        r = await self.client.actions(commands, return_successes=True)
        self.log["steps"].append(
            {
                "t": round(self.time, 2),
                "what": what,
                "result": [ActionResult(x).name for x in r],
                "ours_before": before[0],
                "ally_before": before[1],
            }
        )

    async def short_order(self, what: str, nexus: Any) -> None:
        """Probes queued: as many as its bank pays, and one more."""
        bank = self.ally_bank() or 0
        n = min(5, bank // 50 + 1)
        await self.send(
            what, [UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nexus, queue=True) for _ in range(n)]
        )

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
        s = self.stage
        if s == "patrol":
            far = self.game_info.map_center.towards(nx.position, -20)
            await self.send(
                "its probes patrol far away",
                [UnitCommand(AbilityId.PATROL_PATROL, p, far) for p in self.ally(UnitTypeId.PROBE)],
            )
            self.stage = "D1"
        elif s == "D1":
            await self.send(
                "D1 our command center trains an SCV",
                [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, self.townhalls.first)],
            )
            self.stage = "D2"
        elif s == "D2":
            self.note("before D2")
            await self.send(
                "D2 one more SCV (our bank short, its 50)",
                [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, self.townhalls.first, queue=True)],
            )
            self.stage = "after D2"
        elif s == "after D2":
            self.note("after D2", our_orders=len(self.townhalls.first.orders))
            self.stage = "A1"
        elif s == "A1" and self.time > 0.5:
            await self.send(
                "A1 its nexus trains a probe", [UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx)]
            )
            self.stage = "A2"
        elif s == "A2":
            self.note("after A1")
            await self.short_order("A2 one more than its bank pays (ours under 400)", nx)
            self.stage = "after A2"
        elif s == "after A2":
            self.note("after A2", nexus_orders=len(nx.orders))
            self.stage = "B"
        elif s == "B" and self.minerals > 450:
            await self.short_order("B one more than its bank pays (ours over 450)", nx)
            self.stage = "after B"
        elif s == "after B":
            self.note("after B")
            self.stage = "C1"
        elif s == "C1":
            cc = self.townhalls.first
            n = min(5, max(1, (self.minerals - 250) // 50 + 1))
            await self.send(
                f"C1 our command center queues {n} SCVs",
                [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True) for _ in range(n)],
            )
            self.stage = "C2"
            self.wait = 3
        elif s == "C2":
            self.wait -= 1
            if self.wait > 0:
                return
            self.note("before C2")
            await self.short_order("C2 one more than its bank pays (ours under 300)", nx)
            self.stage = "after C2"
        elif s == "after C2":
            self.note("after C2")
            self.stage = "done"


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    require(MAP)
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10n-lend-guard-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    bot = Probe()
    try:
        with game_lock(exclusive=False, label="s10n lend guard (2v2 teammate)"):
            players = [
                Bot(Race.Terran, bot, name="us"),
                Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
            ]
            bot.log["outcome"] = repr(
                asyncio.run(_host_game(maps.get(MAP), players, realtime=False, game_time_limit=75))
            )
    except Exception as e:
        bot.log["error"] = f"{type(e).__name__}: {e}"
    bot.log["stage_reached"] = bot.stage
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    print(json.dumps(bot.log))
    print(f"[s10n] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
