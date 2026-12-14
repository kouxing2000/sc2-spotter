"""Spike S10p (2v2 teammate, 2026-12-14): can the copilot open the teammate's bank one step
before its own orders, so that Steven's orders cannot use it?

Steven 2026-12-14 ("我不能借你"; then "Try the switch"). S10n: the 2 -> 1 spend
permission is both the copilot's (orders for the teammate's units) and Steven's (his own orders
fall back on it); S10o: a trigger runs after the game has charged an order, so it cannot switch
it per order. This variant of Maps/Teams/Flat64_2v2_teammate (written to Maps/Spikes/, removed
after) closes it after the second alliance block and opens it only on a signal. First try: an
order on the minerals marker (`TriggerAddEventUnitOrder`): InvisibleTargetDummy takes no order
(stop, hold, move: NotSupported, `runs/spikes/s10p-open-ahead-20261214-095658`). So a third
marker (life max BANK_LIFE + 3, life 1): we set its life with the debug API
(`debug_set_unit_value`), the bank trigger looks every loop: life 1000 opens it for OPEN_LOOPS
loops, 2000 closes it, and it puts the life back to 1 every loop (the dummy regenerates: with
2 and 3 for open and close it read over 1.5 every loop, `-100218`). The copilot would
signal one step, then send
the teammate's spending orders the next.

One fast game, game_step 1 (about one loop a step, as in realtime), about 30 s wall. Our SCVs
patrol away (our bank stays 0 after D1), its probes mine:
  A0  its 50, no signal: its nexus trains a probe                    -> CantSpend
  Z   signal and its probe in the same step                         -> ?
  A1  signal; next step its nexus trains a probe                     -> Success, its bank -50
  L   signal; next step OUR command center trains an SCV (our 0)      -> Success from its bank:
      the leak inside the window
  X   signal; OPEN_LOOPS + 2 loops later our SCV                     -> NotEnoughMinerals
  C   signal; next step its probe; next step close; next step our SCV
                                                                    -> Success; NotEnoughMinerals
Results:
- -095658 (order on the marker): stop, hold and move NotSupported: InvisibleTargetDummy has no
  ability, so no order event.
- -095903, -100038, -100127 (life 2 opens, 3 closes): every order Success, also with no signal,
  the permission never closed; -100218 with a fourth marker showing what the trigger saw: the
  signal read over 1.5 every loop (the dummy regenerates), so it kept opening.
- -100525 (1000 opens, 2000 closes, life back to 1 every loop): with no signal its probe
  CantSpend and our SCV NotEnoughMinerals. The trigger saw a signal 2 loops after we set it
  (game_step 1: set at 188, seen open at 190), so orders one step after the signal were still
  refused; our SCV at 191, while open, took 45 of its money (the leak inside the window); the
  close at 190 came too late for it. copilot/team_maps.py's gate: the trigger writes the loops
  left into the marker, the teammate sends its orders once it sees the gate open (S10q).
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10p_open_ahead.py
Evidence: runs/spikes/s10p-open-ahead-<time>/result.json.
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
VARIANT = "S10p_open"
OPEN_LOOPS = 4
LAST_ALLIANCE = "libNtve_gf_SetAlliance(2, 4, libNtve_ge_AllianceSetting_Enemy);"
LEND_DECL = "bool gv_copilotLend;"
GAS_INIT = "    gv_copilotBankGas = gf_CopilotBankMarker(2);"
# what the trigger saw, in a fourth marker's life: 1 + 1000 x signal + 10 x open loops + 1 if
# 2 -> 1 spending is on (after this loop's switch)
PROBE_LIFE = """    probe = 1 + 1000 * (FixedToInt(signal) / 1000) + 10 * gv_copilotOpen;
    if (PlayerGetAlliance(2, c_allianceIdSpend, 1)) {
        probe = probe + 1;
    }
    UnitSetPropertyFixed(gv_copilotProbe, c_unitPropLife, IntToFixed(probe));
"""
LEND_LINE = "    lend = PlayerGetPropertyInt(1, c_playerPropMinerals) > 400;"
COUNTDOWN = f"""    signal = UnitGetPropertyFixed(gv_copilotSignal, c_unitPropLife, true);
    UnitSetPropertyFixed(gv_copilotSignal, c_unitPropLife, 1.0);
    if (signal > 1500.0) {{
        gv_copilotOpen = 0;
        PlayerSetAlliance(2, c_allianceIdSpend, 1, false);
    }}
    else if (signal > 500.0) {{
        gv_copilotOpen = {OPEN_LOOPS};
        PlayerSetAlliance(2, c_allianceIdSpend, 1, true);
    }}
    else if (gv_copilotOpen > 0) {{
        gv_copilotOpen = gv_copilotOpen - 1;
        if (gv_copilotOpen == 0) {{
            PlayerSetAlliance(2, c_allianceIdSpend, 1, false);
        }}
    }}
"""


def make_map(maps_dir: Path) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / f"{SOURCE}.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    nl = "\r\n" if "\r\n" in script else "\n"

    def once(old: str, new: str) -> None:
        nonlocal script
        assert script.count(old) == 1, old
        script = script.replace(old, new)

    head, sep, tail = script.rpartition(LAST_ALLIANCE)
    assert sep
    script = head + sep + nl + "    PlayerSetAlliance(2, c_allianceIdSpend, 1, false);" + tail
    once(
        LEND_DECL,
        f"{LEND_DECL}{nl}unit gv_copilotSignal;{nl}int gv_copilotOpen;{nl}unit gv_copilotProbe;",
    )
    once("    bool lend;", f"    bool lend;{nl}    fixed signal;{nl}    int probe;")
    once(LEND_LINE, (COUNTDOWN + PROBE_LIFE).replace("\n", nl) + LEND_LINE)
    once(
        GAS_INIT,
        f"{GAS_INIT}{nl}    gv_copilotSignal = gf_CopilotBankMarker(3);{nl}"
        f"    UnitSetPropertyFixed(gv_copilotSignal, c_unitPropLife, 1.0);{nl}"
        "    gv_copilotProbe = gf_CopilotBankMarker(4);",
    )
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"{VARIANT}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Probe(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"steps": [], "errors": []}
        self.stage = "start"
        self.at = 0  # the loop the stage waits for

    async def on_start(self) -> None:
        self.client.game_step = 1

    def ally(self, kind: UnitTypeId) -> list[Any]:
        return [
            u for u in self.all_units if u.alliance == Alliance.Ally.value and u.type_id == kind
        ]

    def marker(self, life_max: int) -> Any:
        for u in self.all_units:
            if u.alliance == Alliance.Ally.value and round(u.health_max) == life_max:
                return u
        return None

    def ally_bank(self) -> int:
        m = self.marker(100001)
        return round(m.health) - 1 if m else -1

    async def signal(self, what: str, life: float = 1000.0) -> None:
        m = self.marker(100003)
        before = round(m.health, 2)
        await self.client.debug_set_unit_value([m.tag], 2, life)
        self.note(what, signal_life_before=before)

    def seen(self) -> int:
        m = self.marker(100004)
        return round(m.health) - 1 if m else -1

    def note(self, what: str, **extra: Any) -> None:
        self.log["steps"].append(
            {
                "loop": self.state.game_loop,
                "what": what,
                "ours": self.minerals,
                "ally": self.ally_bank(),
                "seen": self.seen(),
                **extra,
            }
        )

    async def send(self, what: str, commands: list[UnitCommand]) -> list[str]:
        before = (self.minerals, self.ally_bank())
        r = await self.client.actions(commands, return_successes=True)
        names = [ActionResult(x).name for x in r]
        self.log["steps"].append(
            {
                "loop": self.state.game_loop,
                "what": what,
                "result": names,
                "ours_before": before[0],
                "ally_before": before[1],
                "seen": self.seen(),
            }
        )
        return names

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    async def _step(self) -> None:
        nexus = self.ally(UnitTypeId.NEXUS)
        if not nexus or not self.townhalls or self.marker(100003) is None:
            return
        nx, cc, loop = nexus[0], self.townhalls.first, self.state.game_loop
        s, ally = self.stage, self.ally_bank()
        scv = UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True)
        probe = UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx, queue=True)
        if loop < self.at:
            return
        if s == "start":
            away = self.game_info.map_center.towards(cc.position, -25)
            await self.send(
                "our SCVs patrol away",
                [UnitCommand(AbilityId.PATROL_PATROL, w, away) for w in self.workers],
            )
            await self.send("D1 our command center trains an SCV", [scv])
            self.stage = "A0"
        elif s == "A0" and ally >= 50:
            await self.send("A0 no signal: its probe", [probe])
            self.stage, self.at = "Z", loop + 12
        elif s == "Z" and ally >= 50:
            await self.signal("Z signal")
            await self.send("Z same step: its probe", [probe])
            self.stage, self.at = "A1", loop + 12
        elif s == "A1" and ally >= 50:
            await self.signal("A1 signal")
            self.stage = "A1 spend"
        elif s == "A1 spend":
            await self.send("A1 next step: its probe", [probe])
            self.stage, self.at = "L", loop + 12
        elif s == "L" and ally >= 50:
            await self.signal("L signal")
            self.stage = "L spend"
        elif s == "L spend":
            await self.send("L next step: OUR SCV (our 0)", [scv])
            self.stage, self.at = "X", loop + 12
        elif s == "X" and ally >= 50:
            await self.signal("X signal")
            self.stage, self.at = "X spend", loop + OPEN_LOOPS + 2
        elif s == "X spend":
            await self.send(f"X {OPEN_LOOPS + 2} loops later: our SCV", [scv])
            self.stage, self.at = "C", loop + 12
        elif s == "C" and ally >= 100:
            await self.signal("C signal")
            self.stage = "C spend"
        elif s == "C spend":
            await self.send("C next step: its probe", [probe])
            self.stage = "C close"
        elif s == "C close":
            await self.signal("C close", 2000.0)
            self.stage = "C after"
        elif s == "C after":
            await self.send("C next step: our SCV (closed?)", [scv])
            self.stage, self.at = "C note", loop + 4
        elif s == "C note":
            self.note("C end")
            self.stage = "done"


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require(SOURCE)
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10p-open-ahead-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    made = make_map(maps_dir)
    bot = Probe()
    try:
        with game_lock(exclusive=False, label="s10p open ahead (2v2 teammate)"):
            players = [
                Bot(Race.Terran, bot, name="us"),
                Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
            ]
            bot.log["outcome"] = repr(
                asyncio.run(
                    _host_game(maps.get(VARIANT), players, realtime=False, game_time_limit=70)
                )
            )
    except Exception as e:
        bot.log["error"] = f"{type(e).__name__}: {e}"
    finally:
        made.unlink(missing_ok=True)
        spikes = maps_dir / "Spikes"
        if spikes.is_dir() and not any(spikes.iterdir()):
            spikes.rmdir()
    bot.log["stage_reached"] = bot.stage
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    print(json.dumps(bot.log))
    print(f"[s10p] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
