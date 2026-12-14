"""Spike S10m (2v2 teammate, 2026-12-14): can the map script show the teammate its own bank?

The teammate cannot see player 2's money (S10b); its estimate (S10d) goes wrong when Steven
spends from player 2's bank (S10j), and reading the flow off Steven's score does not add up
(S10l: a depot counts as paid while its SCV walks, a cancelled depot and a killed marine leave
the sum off). The map script can read player 2's bank (PlayerGetPropertyInt). Here it writes
it, 16 times a game second, into the life of a marker unit of player 2 the API shows: life =
minerals + 1 and gas + 1 (a unit at life 0 would be dead), life max 100001 and 100002 to tell
them apart and from every other unit.

Runs 1 and 2 (larvae of player 2, all states set or none): every larva left the observation at
loop 1, even one whose life was never set. Run 3: InvisibleTargetDummy (all states, or none),
Beacon_Protoss and ShapeCube all stayed, life = minerals + 1 from loop 1 (51, 1 after its
probe, then 5 a trip). This, the final form: two InvisibleTargetDummy markers with every state
below (invulnerable, not selectable, targetable, cursorable, highlightable; no tooltip, status
bar or radar; no moving).

One fast game on a copy of Maps/Teams/Flat64_2v2_teammate (Maps/Spikes/S10m_beacon, removed
after), about 25 s wall:
  0 s   one assimilator for player 2 by debug; at 2 s we send three of its probes to it (run 4
        left the gas to its leftover AI, which sent none in 25 s): the gas marker counts up 4
        a trip
  0.5 s the ally's nexus trains a probe: the minerals marker 51 -> 1
  9 s   with our bank 100-149, our command center trains three SCVs: we pay 100 and what is
        left of our bank, player 2 the rest (S10j, S10k), and its marker drops by that
  every step: the markers' life and position
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10m_bank_beacon.py
Evidence: runs/spikes/s10m-bank-beacon-<time>/result.json.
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

SOURCE = "Flat64_2v2_teammate"
FUNC_ANCHOR = "bool gt_MeleeInitialization_Func"
LAST_ALLIANCE = "libNtve_gf_SetAlliance(2, 4, libNtve_ge_AllianceSetting_Enemy);"
FUNCS = """// Copilot bank markers: player 2's minerals and gas + 1 in the life of two units
unit gv_copilotBankMinerals;
unit gv_copilotBankGas;

unit gf_CopilotBankMarker (int k) {
    unit u;
    UnitCreate(1, "InvisibleTargetDummy", c_unitCreateIgnorePlacement, 2, PlayerStartLocation(2), 270.0);
    u = UnitLastCreated();
    UnitSetPropertyFixed(u, c_unitPropLifeMax, IntToFixed(100000 + k));
    UnitSetState(u, c_unitStateInvulnerable, true);
    UnitSetState(u, c_unitStateSelectable, false);
    UnitSetState(u, c_unitStateTargetable, false);
    UnitSetState(u, c_unitStateCursorable, false);
    UnitSetState(u, c_unitStateHighlightable, false);
    UnitSetState(u, c_unitStateTooltipable, false);
    UnitSetState(u, c_unitStateStatusBar, false);
    UnitSetState(u, c_unitStateMoveSuppressed, true);
    UnitSetState(u, c_unitStateRadarable, false);
    return u;
}

bool gt_CopilotBank_Func (bool testConds, bool runActions) {
    UnitSetPropertyFixed(gv_copilotBankMinerals, c_unitPropLife, IntToFixed(PlayerGetPropertyInt(2, c_playerPropMinerals) + 1));
    UnitSetPropertyFixed(gv_copilotBankGas, c_unitPropLife, IntToFixed(PlayerGetPropertyInt(2, c_playerPropVespene) + 1));
    return true;
}

void gt_CopilotBank_Init () {
    trigger t = TriggerCreate("gt_CopilotBank_Func");
    gv_copilotBankMinerals = gf_CopilotBankMarker(1);
    gv_copilotBankGas = gf_CopilotBankMarker(2);
    TriggerAddEventTimePeriodic(t, 0.0625, c_timeGame);
}

"""


def make_map(maps_dir: Path) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / f"{SOURCE}.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    nl = "\r\n" if "\r\n" in script else "\n"
    assert script.count(FUNC_ANCHOR) == 1
    script = script.replace(FUNC_ANCHOR, FUNCS.replace("\n", nl) + FUNC_ANCHOR)
    head, sep, tail = script.rpartition(LAST_ALLIANCE)
    assert sep
    script = head + LAST_ALLIANCE + nl + "    gt_CopilotBank_Init();" + tail
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / "S10m_beacon.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Probe(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"markers": [], "events": [], "errors": []}
        self.last: Any = None
        self.done: set[str] = set()

    async def on_start(self) -> None:
        self.client.game_step = 1

    def ally(self, kind: UnitTypeId) -> list[Any]:
        return [u for u in self.all_units
                if u.alliance == Alliance.Ally.value and u.type_id == kind]

    def markers(self) -> dict[int, Any]:
        return {int(u.health_max) - 100000: u for u in self.all_units
                if u.alliance == Alliance.Ally.value and u.health_max > 100000}

    async def act(self, label: str, commands: list[UnitCommand], **extra: Any) -> None:
        r = await self.client.actions(commands, return_successes=True)
        self.log["events"].append({"t": round(self.time, 3), "what": label,
                                   "result": [ActionResult(x).name for x in r],
                                   "our_bank": self.minerals, **extra})

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    async def _step(self) -> None:
        ms = self.markers()
        now = {k: (u.health - 1, tuple(round(c, 2) for c in u.position)) for k, u in ms.items()}
        if now != self.last:
            self.log["markers"].append({
                "t": round(self.time, 3), "loop": self.state.game_loop,
                "minerals": now.get(1), "gas": now.get(2), "our_bank": self.minerals,
            })
            self.last = now
        if "first" not in self.done:
            self.done.add("first")
            self.log["marker_types"] = {k: (u.type_id.name, u.is_flying, u.radius,
                                            u.is_visible) for k, u in ms.items()}
        nexus = self.ally(UnitTypeId.NEXUS)
        if not nexus:
            return
        nx = nexus[0]
        if "gas" not in self.done:
            self.done.add("gas")
            g = min(self.vespene_geyser, key=lambda g: g.distance_to(nx))
            await self.client.debug_create_unit([[UnitTypeId.ASSIMILATOR, 1, g.position, 2]])
        gas = self.ally(UnitTypeId.ASSIMILATOR)
        if self.time > 2 and "gassers" not in self.done and gas:
            self.done.add("gassers")
            probes = sorted(self.ally(UnitTypeId.PROBE), key=lambda p: p.distance_to(gas[0]))
            await self.act("three ally probes to its assimilator", [
                UnitCommand(AbilityId.HARVEST_GATHER_PROBE, p, gas[0]) for p in probes[:3]],
                assimilator=(gas[0].build_progress, gas[0].vespene_contents))
        if self.time > 0.5 and "probe" not in self.done:
            self.done.add("probe")
            await self.act("the ally's nexus trains a probe",
                           [UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx)])
        if self.time > 9 and "scvs" not in self.done and 100 <= self.minerals < 150:
            self.done.add("scvs")
            cc = self.townhalls.first
            ally_bank = ms[1].health - 1 if 1 in ms else None
            await self.act("our CC trains three SCVs", [
                UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True)
                for _ in range(3)], ally_bank=ally_bank,
                expected_ally_pays=150 - self.minerals)


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require(SOURCE)
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10m-bank-beacon-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    made = make_map(maps_dir)
    bot = Probe()
    try:
        with game_lock(exclusive=False, label="s10m bank beacon (2v2 teammate)"):
            players = [
                Bot(Race.Terran, bot, name="us"),
                Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
            ]
            bot.log["outcome"] = repr(asyncio.run(_host_game(
                maps.get("S10m_beacon"), players, realtime=False, game_time_limit=25)))
    except Exception as e:
        bot.log["error"] = f"{type(e).__name__}: {e}"
    finally:
        made.unlink(missing_ok=True)
        if made.parent.is_dir() and not any(made.parent.iterdir()):
            made.parent.rmdir()
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    print(json.dumps(bot.log))
    print(f"[s10m] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
