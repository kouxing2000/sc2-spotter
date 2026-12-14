"""Spike S10k (2v2 teammate, 2026-12-14): stop player 2's AI from putting probes on gas, and
let the teammate spend player 1's money.

Steven's games with the teammate: each assimilator showed 6/3. In a simtest, 8-14 different
probes carried gas in 30 s while the teammate had sent 3-6: player 2's campaign AI (AIStart in
the teammate map, S10b) puts its own on gas too. And Steven: the teammate may spend his money
once he has more than 400 ("超过 400 就允许他花").

Three fast games on copies of Maps/Teams/Flat64_2v2_teammate (written to Maps/Spikes/, removed
after), about 25 s wall each:
  base    the map as shipped
  gasoff  + AISetGasPeonCountOverride(2, town, 0) for the main town (-1) and towns 0-2,
          after MeleeInitAI (TriggerLibs/AI.galaxy, SC2Mapster/SC2GameData)
  spend   + PlayerSetAlliance(1, c_allianceIdSpend, 2, true): player 1 lets player 2 spend
          its money (NativeLib: SetAllianceOneWay(2, 1, ...ControlAndSpending) does the same
          the other way)
In each game:
  gas     two assimilators for player 2 by debug at its geysers; we never send a probe to gas;
          distinct player 2 probes seen carrying gas from 3 s to 45 s
  S1      the ally's nexus trains a probe (both banks 50): who pays (our bank after)
  S2      it trains a second one (queued; player 2 now has 0): refused, or paid by us?
  S3      our command center trains an SCV (spends what we have left)
  P       partial: with our bank 30-45 (mined since S3), our CC trains an SCV (50): refused,
          or Success with our bank 0 (we paid part, player 2 the rest), or our bank unchanged
          (player 2 paid all)
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10k_ai_gas_and_spending.py
Evidence: runs/spikes/s10k-ai-gas-spending-<time>/result.json.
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
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _host_game
from sc2.player import Bot, Computer
from sc2.unit_command import UnitCommand

SOURCE = "Flat64_2v2_teammate"
AI_LINE = "MeleeInitAI();"
VARIANTS = {
    "base": [],
    "gasoff": [
        "AISetGasPeonCountOverride(2, -1, 0);",
        "AISetGasPeonCountOverride(2, 0, 0);",
        "AISetGasPeonCountOverride(2, 1, 0);",
        "AISetGasPeonCountOverride(2, 2, 0);",
    ],
    "spend": ["PlayerSetAlliance(1, c_allianceIdSpend, 2, true);"],
}
# where each variant's lines go: after MeleeInitAI, or after the last alliance line (the
# second alliance block clears 1 -> 2 first: libNtve_gf_SetAllianceOneWay calls
# libNtve_gf_ClearAlliance, so a spend line before it is undone; first run, 2026-12-14)
LAST_ALLIANCE = "libNtve_gf_SetAlliance(2, 4, libNtve_ge_AllianceSetting_Enemy);"
AFTER = {"base": AI_LINE, "gasoff": AI_LINE, "spend": LAST_ALLIANCE}
GAS_CARRY = BuffId.CARRYHARVESTABLEVESPENEGEYSERGASPROTOSS


def make_map(maps_dir: Path, variant: str) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / f"{SOURCE}.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    newline = "\r\n" if "\r\n" in script else "\n"
    anchor = AFTER[variant]
    extra = "".join(f"{newline}    {line}" for line in VARIANTS[variant])
    head, sep, tail = script.rpartition(anchor)
    assert sep, anchor
    script = head + anchor + extra + tail
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"S10k_{variant}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Probe(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"steps": [], "errors": [], "gas_carriers": {}}
        self.stage = 0
        self.carriers: set[int] = set()

    async def on_start(self) -> None:
        self.client.game_step = 2

    def ally(self, t: UnitTypeId) -> list[Any]:
        return [u for u in self.all_units if u.alliance == Alliance.Ally.value and u.type_id == t]

    async def send(self, label: str, commands: list[UnitCommand]) -> None:
        before = self.minerals
        r = await self.client.actions(commands, return_successes=True)
        self.log["steps"].append({"t": round(self.time, 2), "what": label,
                                  "result": [ActionResult(x).name for x in r],
                                  "our_bank_before": before})

    def note(self, label: str, **kw: Any) -> None:
        self.log["steps"].append({"t": round(self.time, 2), "what": label,
                                  "our_bank": self.minerals, **kw})

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    async def _step(self) -> None:
        nexus = self.ally(UnitTypeId.NEXUS)
        if not nexus:
            self.log.setdefault("no_ally_nexus_at", round(self.time, 2))
            return
        nx = nexus[0]
        cc = self.townhalls.first
        if self.time >= 3:
            self.carriers.update(
                u.tag for u in self.ally(UnitTypeId.PROBE) if GAS_CARRY in u.buffs
            )
            second = int(self.time // 10) * 10
            self.log["gas_carriers"][str(second)] = len(self.carriers)
        s = self.stage
        if s == 0:
            geysers = sorted(self.vespene_geyser, key=lambda g: g.distance_to(nx))[:2]
            await self.client.debug_create_unit(
                [[UnitTypeId.ASSIMILATOR, 1, g.position, 2] for g in geysers]
            )
            await self.send("S1 the ally's nexus trains a probe",
                            [UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx)])
        elif s == 1:
            self.note("after S1")
            await self.send("S2 the ally's nexus trains a second probe (queued)",
                            [UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx, queue=True)])
        elif s == 2:
            self.note("after S2")
            await self.send("S3 our CC trains an SCV",
                            [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc)])
        elif s == 3:
            gas = self.ally(UnitTypeId.ASSIMILATOR)
            self.note("after S3", cc_orders=len(cc.orders),
                      ally_assimilators=[(round(a.build_progress, 2), a.vespene_contents)
                                         for a in gas])
        elif s == 4:
            # both banks spent to 0 near the start and mine alike: at 30-45 here, together
            # they have more than 50
            if not (30 <= self.minerals <= 45) or self.time < 3:
                return
            await self.send("P our CC trains an SCV with our bank 30-45",
                            [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True)])
        elif s == 5:
            self.note("after P", cc_orders=len(cc.orders))
        else:
            return
        self.stage += 1


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require(SOURCE)
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10k-ai-gas-spending-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, Any] = {}
    for variant in sys.argv[1:] or list(VARIANTS):
        made = make_map(maps_dir, variant)
        bot = Probe()
        try:
            with game_lock(exclusive=False, label=f"s10k {variant} (2v2 teammate)"):
                players = [
                    Bot(Race.Terran, bot, name="us"),
                    Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                    Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                    Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
                ]
                bot.log["outcome"] = repr(asyncio.run(_host_game(
                    maps.get(f"S10k_{variant}"), players, realtime=False, game_time_limit=45)))
        except Exception as e:
            bot.log["error"] = f"{type(e).__name__}: {e}"
        finally:
            made.unlink(missing_ok=True)
        out[variant] = bot.log
        print(f"[s10k] {variant}: {json.dumps(bot.log)}")
    spikes = maps_dir / "Spikes"
    if spikes.is_dir() and not any(spikes.iterdir()):
        spikes.rmdir()
    (run_dir / "result.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"[s10k] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
