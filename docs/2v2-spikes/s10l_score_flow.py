"""Spike S10l (2v2 teammate, 2026-12-14): can the money that moves between player 1 and the
teammate be read off player 1's score?

S10j/S10k: on the teammate map the game pays for an order from the owner's bank first and the
rest from the ally that lets it spend (Steven spends the teammate's money; with the reverse
line, the teammate spends Steven's). Player 1's score counts only what player 1's own bank
paid (bank = 50 + collected - spent). The idea: flow = spent - made, where made = the value
of everything player 1 has (score used_* + lost_*, minus where it started) plus the price of
the orders it paid for that have not started (queued units, research waiting). With nobody
else paying, flow should stay 0 whatever player 1 does; a step is off only if a kind of
spending shows in `used` late (or never).

One fast game, player 1 alone (Terran; on Maps/Teams/Flat64_2v2_teammate as shipped), about
25 s wall. Debug: a barracks and an engineering bay (ready), 5000 minerals and gas; then the
flow's starting point. Then: 5 marines queued at the barracks; infantry weapons 1; the
command center to an orbital; an SCV builds a supply depot; the last marine cancelled; the
depot cancelled while building; a marine killed. Every step the flow changes is logged.
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10l_score_flow.py
Evidence: runs/spikes/s10l-score-flow-<time>/result.json.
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
from sc2.data import ActionResult, AIBuild, Difficulty, Race
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _host_game
from sc2.player import Bot, Computer
from sc2.position import Point2
from sc2.unit_command import UnitCommand

MAP = "Flat64_2v2_teammate"
KINDS = ("none", "army", "economy", "technology", "upgrade")


def made(score: Any, what: str) -> float:
    return sum(
        getattr(score, f"used_{what}_{k}") + getattr(score, f"lost_{what}_{k}") for k in KINDS
    )


class Probe(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"events": [], "flow": [], "errors": []}
        self.base: tuple[float, float] | None = None
        self.last: tuple[float, float] | None = None
        self.done: set[str] = set()
        self.depot_at: Point2 | None = None

    async def on_start(self) -> None:
        self.client.game_step = 2

    def queued(self) -> tuple[float, float]:
        """The price of orders paid for and not started: a structure's orders after the first
        (no reactors here)."""
        m = g = 0.0
        for s in self.structures:
            for order in s.orders[1:]:
                cost = self.game_data.abilities[order.ability.id.value].cost
                m += cost.minerals
                g += cost.vespene
        return m, g

    def flow(self) -> tuple[float, float]:
        score = self.state.score
        qm, qg = self.queued()
        return (
            score.spent_minerals - made(score, "minerals") - qm,
            score.spent_vespene - made(score, "vespene") - qg,
        )

    async def act(self, label: str, commands: list[UnitCommand]) -> None:
        r = await self.client.actions(commands, return_successes=True)
        self.log["events"].append(
            {"t": round(self.time, 2), "what": label, "result": [ActionResult(x).name for x in r]}
        )

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    async def _step(self) -> None:
        t = self.time
        cc = self.townhalls.first
        center = self.game_info.map_center
        if "setup" not in self.done:
            self.done.add("setup")
            here = cc.position.towards(center, 8)
            await self.client.debug_create_unit(
                [
                    [UnitTypeId.BARRACKS, 1, here.offset((0, 4)), 1],
                    [UnitTypeId.ENGINEERINGBAY, 1, here.offset((0, -4)), 1],
                ]
            )
            await self.client.debug_minerals()
            await self.client.debug_gas()
            self.depot_at = cc.position.towards(center, -6).rounded
            return
        f = self.flow()
        if self.base is None:
            if t < 1.0:
                return
            self.base = f
            self.last = f
            self.log["base"] = f
            return
        rel = (round(f[0] - self.base[0], 1), round(f[1] - self.base[1], 1))
        if f != self.last:
            self.log["flow"].append({"t": round(t, 2), "flow": rel, "queued": self.queued()})
            self.last = f
        rax = self.structures(UnitTypeId.BARRACKS)
        bay = self.structures(UnitTypeId.ENGINEERINGBAY)
        if t > 2 and "marines" not in self.done and rax:
            self.done.add("marines")
            await self.act("5 marines", [UnitCommand(AbilityId.BARRACKSTRAIN_MARINE, rax.first,
                                                     queue=True) for _ in range(5)])
        elif t > 3 and "research" not in self.done and bay:
            self.done.add("research")
            await self.act("infantry weapons 1", [UnitCommand(
                AbilityId.ENGINEERINGBAYRESEARCH_TERRANINFANTRYWEAPONSLEVEL1, bay.first)])
        elif t > 4 and "orbital" not in self.done:
            self.done.add("orbital")
            await self.act("orbital", [UnitCommand(AbilityId.UPGRADETOORBITAL_ORBITALCOMMAND, cc)])
        elif t > 5 and "depot" not in self.done and self.depot_at is not None:
            self.done.add("depot")
            scv = self.workers.closest_to(self.depot_at)
            await self.act("depot", [UnitCommand(AbilityId.TERRANBUILD_SUPPLYDEPOT, scv,
                                                 self.depot_at)])
        elif t > 9 and "cancel_marine" not in self.done and rax:
            self.done.add("cancel_marine")
            await self.act("cancel the last marine",
                           [UnitCommand(AbilityId.CANCEL_LAST, rax.first)])
        elif t > 14 and "cancel_depot" not in self.done:
            depots = self.structures(UnitTypeId.SUPPLYDEPOT).not_ready
            if depots:
                self.done.add("cancel_depot")
                await self.act("cancel the depot",
                               [UnitCommand(AbilityId.CANCEL_BUILDINPROGRESS, depots.first)])
        elif t > 26 and "kill" not in self.done:
            marines = self.units(UnitTypeId.MARINE)
            if marines:
                self.done.add("kill")
                await self.client.debug_kill_unit([marines.first.tag])
                self.log["events"].append({"t": round(t, 2), "what": "a marine killed"})


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    require(MAP)
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10l-score-flow-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    bot = Probe()
    try:
        with game_lock(exclusive=False, label="s10l score flow (2v2 teammate)"):
            players = [
                Bot(Race.Terran, bot, name="us"),
                Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
            ]
            bot.log["outcome"] = repr(asyncio.run(_host_game(
                maps.get(MAP), players, realtime=False, game_time_limit=40)))
    except Exception as e:
        bot.log["error"] = f"{type(e).__name__}: {e}"
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    print(json.dumps(bot.log))
    print(f"[s10l] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
