"""Spike S10q (2v2 teammate, 2026-12-14): the gate on the map `copilot maps make-team` writes now
(copilot/team_maps.py, after S10p): Steven's orders cannot use the teammate's money, the
copilot's orders for the teammate's units can, a few loops after a signal.

The protocol as the teammate does it (Teammate.gate_signal, can_spend): set the gate marker's
life (life max BANK_LIFE + 3) to GATE_OPEN with the debug API; send the spending orders once
the marker shows at least GATE_MIN_LOOPS loops open (its life is 1 + 10 x the loops left).
One fast game on Maps/Teams/Flat64_2v2_teammate, game_step 2 as the copilot plays, about 30 s
wall. Our SCVs patrol away (our bank 0 after D1), its probes mine:
  D2  our 0, its 50: our command center trains an SCV               -> NotEnoughMinerals
  A0  its 50, gate closed: its nexus trains a probe                  -> CantSpend
  A1  signal; once open: its probe                                   -> Success, its bank -50
  W   signal; once open: OUR SCV (our 0)                              -> the leak in the window
  X   after the window: our SCV                                      -> NotEnoughMinerals
  B   our SCVs mine to over 450, its probes patrol (its bank 50); signal; once open: two
      probes                                                         -> its 50 and 50 of ours
Result (runs/spikes/s10q-gate-20261214-101222; -101138 the same up to X): PASS. D2
NotEnoughMinerals and A0 CantSpend; A1 open 2 loops after the signal, Success from its 50; W our
SCV Success from its bank (the leak, inside the window); X 104 loops later NotEnoughMinerals;
B at our 465 and its 50 both probes Success: its 50, then 50 of ours (465 -> 415).
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10q_gate.py
Evidence: runs/spikes/s10q-gate-<time>/result.json.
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
        self.stage = "start"
        self.at = 0
        self.signaled = 0

    async def on_start(self) -> None:
        self.client.game_step = 2

    def ally(self, kind: UnitTypeId) -> list[Any]:
        return [
            u for u in self.all_units if u.alliance == Alliance.Ally.value and u.type_id == kind
        ]

    def marker(self, k: int) -> Any:
        for u in self.all_units:
            if u.alliance == Alliance.Ally.value and round(u.health_max) == 100000 + k:
                return u
        return None

    def ally_bank(self) -> int:
        m = self.marker(1)
        return round(m.health) - 1 if m else -1

    def gate(self) -> int:
        m = self.marker(3)
        return round((m.health - 1) / 10) if m else -1

    def note(self, what: str, **extra: Any) -> None:
        self.log["steps"].append(
            {
                "loop": self.state.game_loop,
                "what": what,
                "ours": self.minerals,
                "ally": self.ally_bank(),
                "gate": self.gate(),
                **extra,
            }
        )

    async def send(self, what: str, commands: list[UnitCommand]) -> None:
        before = (self.minerals, self.ally_bank(), self.gate())
        r = await self.client.actions(commands, return_successes=True)
        self.log["steps"].append(
            {
                "loop": self.state.game_loop,
                "what": what,
                "result": [ActionResult(x).name for x in r],
                "ours_before": before[0],
                "ally_before": before[1],
                "gate": before[2],
            }
        )

    async def signal(self, what: str) -> None:
        self.signaled = self.state.game_loop
        await self.client.debug_set_unit_value([self.marker(3).tag], 2, 1000.0)
        self.note(what)

    def open_now(self) -> bool:
        return self.gate() >= 2

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    async def _step(self) -> None:
        nexus = self.ally(UnitTypeId.NEXUS)
        if not nexus or not self.townhalls or self.marker(3) is None:
            return
        nx, cc, loop = nexus[0], self.townhalls.first, self.state.game_loop
        s, ally = self.stage, self.ally_bank()
        scv = UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True)
        probe = UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx, queue=True)
        away = self.game_info.map_center.towards(cc.position, -25)
        if loop < self.at:
            return
        if s == "start":
            await self.send(
                "our SCVs patrol away",
                [UnitCommand(AbilityId.PATROL_PATROL, w, away) for w in self.workers],
            )
            await self.send("D1 our SCV (our 50)", [scv])
            self.stage = "D2"
        elif s == "D2":
            await self.send("D2 our SCV (our 0, its 50)", [scv])
            self.stage, self.at = "A0", loop + 8
        elif s == "A0" and ally >= 50:
            await self.send("A0 gate closed: its probe", [probe])
            self.stage, self.at = "A1", loop + 8
        elif s == "A1" and ally >= 50:
            await self.signal("A1 signal")
            self.stage = "A1 wait"
        elif s == "A1 wait" and self.open_now():
            await self.send(f"A1 open {loop - self.signaled} loops after: its probe", [probe])
            self.stage, self.at = "W", loop + 12
        elif s == "W" and ally >= 50:
            await self.signal("W signal")
            self.stage = "W wait"
        elif s == "W wait" and self.open_now():
            await self.send("W open: OUR SCV (our 0)", [scv])
            self.stage, self.at = "X", loop + 10
        elif s == "X" and ally >= 50:
            await self.send("X after the window: our SCV (our 0)", [scv])
            self.stage = "B0"
        elif s == "B0":
            fields = self.mineral_field.closer_than(10, cc)
            await self.send(
                "B0 our SCVs mine, its probes patrol",
                [
                    UnitCommand(AbilityId.HARVEST_GATHER_SCV, w, fields.closest_to(w))
                    for w in self.workers
                ]
                + [
                    UnitCommand(AbilityId.PATROL_PATROL, p, away.towards(nx.position, -5))
                    for p in self.ally(UnitTypeId.PROBE)
                ],
            )
            self.stage = "B"
        elif s == "B" and self.minerals > 460:
            await self.signal("B signal (ours over 450)")
            self.stage = "B wait"
        elif s == "B wait" and self.open_now():
            await self.send("B open: two of its probes (its 50 + 50 of ours)", [probe, probe])
            self.stage, self.at = "B note", loop + 4
        elif s == "B note":
            self.note("B after")
            self.stage = "done"
        if s.endswith("wait") and loop - self.signaled > 20:
            self.note(f"{s}: never open")
            self.stage = "done"


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    require(MAP)
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10q-gate-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    bot = Probe()
    try:
        with game_lock(exclusive=False, label="s10q gate (2v2 teammate)"):
            players = [
                Bot(Race.Terran, bot, name="us"),
                Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
            ]
            bot.log["outcome"] = repr(
                asyncio.run(_host_game(maps.get(MAP), players, realtime=False, game_time_limit=80))
            )
    except Exception as e:
        bot.log["error"] = f"{type(e).__name__}: {e}"
    bot.log["stage_reached"] = bot.stage
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    print(json.dumps(bot.log))
    print(f"[s10q] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
