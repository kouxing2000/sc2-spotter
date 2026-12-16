"""Spike S10w (2v2, 2v3, 2v4 with the teammate, 2026-12-16): a gate signal that prints nothing.

Steven won a 2v3 game (runs/20261216-105245, 16:44) but the chat was full of lines like
"Set Unit Value By Tag ... life" ("其实我前面想抱怨的就是set unit valuevbytag life这样的"): the
gate signal (S10p, S10q) is a debug_set_unit_value on the gate marker, 159 of them that game.
S10p: an order on an InvisibleTargetDummy is NotSupported (it has no ability). Here the map
gives the gate marker the "stop" ability (UnitAbilityAdd) and listens for orders to it
(TriggerAddEventUnitOrder; TriggerAddEventUnitAbility counted beside it): the copilot's STOP
to the marker would open the gate the way the debug signal does, with no chat line.

A variant of Maps/Teams/Flat64_2v2_teammate per case (written to Maps/Spikes/, removed after),
one fast game each in one SC2 process (windowed), game_step 2 as in the copilot's games. We
are player 1 (Terran, our SCVs patrol away and the first SCV spends our 50, so our bank stays
0), player 2 the teammate's slot. A fourth marker (life max BANK_LIFE + 4) shows what the
map's triggers saw: 1 + order events + 1000 x ability events.
  O0  no signal: its nexus trains a probe                         -> CantSpend
  O1  STOP to the gate marker                                     -> Success? the gate opens?
  O2  STOP; next step its probe                                   -> Success, from its bank
  L   STOP; next step OUR SCV (our 0)                             -> the leak in the window
  X   STOP; GATE_LOOPS + 2 loops later our SCV                    -> NotEnoughMinerals
  then three STOPs, a pause and a screenshot of the window ("order"); then three debug
  signals as the copilot sends them today, a pause and a screenshot ("debug").
Cases: "keep" (the marker stays unselectable, as now), "selectable" (S10h: an unselectable
unit refused raw orders), "dummy" (a separate InvisibleTargetDummy given stop, stop+hold,
move), "critter" (a Scantipede instead), "hidden" (the Scantipede unselectable, see-through,
1% size), "hidden_selectable" (the same, selectable but not cursorable: what the maps do now).
Results:
- `-113805` (keep, selectable): each debug signal printed "CHEAT us: SetUnitValueByTag Life
  1000.000000 <tag>" in the chat, the first one also "作弊后成就已禁用"
  (selectable-debug.png); the STOPs printed nothing (selectable-order.png). But the dummy
  refused them: Error, no order event.
- `-114053`: dummy with the stop ability added, STOP Error, STOP_STOP, HOLD, MOVE
  NotSupported. The critter: all four Success, one order event per STOP.
- `-114353`: hidden (unselectable) Error, as in S10h. hidden_selectable: STOP and STOP_STOP
  opened the gate (the trigger listens for AbilityCommand("stop", 0) only, so HOLD and MOVE
  did not); O2 its probe from its own 50; L our SCV from its money (the leak within the
  window, as with the debug signal); X six loops later NotEnoughMinerals. The order's trigger
  runs in the order's loop: 2 loops left at our next step with GATE_LOOPS 4 (the debug
  signal showed 4), so GATE_LOOPS is 5 now. Not seen on the camera over the ally's nexus.
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10w_silent_gate.py [CASE]
Evidence: runs/spikes/s10w-silent-gate-<time>/result.json and the screenshots beside it.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import ActionResult, AIBuild, Alliance, Difficulty, Race
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _play_game, _setup_host_game
from sc2.player import Bot, Computer
from sc2.sc2process import SC2Process
from sc2.unit_command import UnitCommand

SOURCE = "Flat64_2v2_teammate"
GATE_LOOPS = 4
BANK_LIFE = 100000
# case -> (the signal unit's type, abilities the map adds to it, selectable, hidden: still,
# no model (actor messages) and only a STOP opens the gate)
CASES: dict[str, tuple[str, tuple[str, ...], bool, bool]] = {
    "keep": ("InvisibleTargetDummy", ("stop",), False, False),
    "selectable": ("InvisibleTargetDummy", ("stop",), True, False),
    "dummy": ("InvisibleTargetDummy", ("stop", "move"), True, False),
    "critter": ("Scantipede", (), True, False),
    "hidden": ("Scantipede", (), False, True),
    "hidden_selectable": ("Scantipede", (), True, True),
}
HIDE = (
    "    UnitSetState(gv_copilotSignal, c_unitStateMoveSuppressed, true);",
    "    UnitSetState(gv_copilotSignal, c_unitStateFidget, false);",
    '    libNtve_gf_SendActorMessageToUnit(gv_copilotSignal, "SetOpacity 0.000000 0.000000");',
    '    libNtve_gf_SendActorMessageToUnit(gv_copilotSignal, "SetScale 0.010000");',
)
# what the bot tries on the signal unit, one each few loops (STOP is the generic 3665)
TRIES = (
    ("STOP", AbilityId.STOP, False),
    ("STOP_STOP", AbilityId.STOP_STOP, False),
    ("HOLDPOSITION_HOLD", AbilityId.HOLDPOSITION_HOLD, False),
    ("MOVE_MOVE to itself", AbilityId.MOVE_MOVE, True),
)
GLOBALS_AFTER = "int gv_copilotOpen;"
INIT_FIRST = '    trigger t = TriggerCreate("gt_CopilotBank_Func");'
GATE_INIT = "    UnitSetPropertyFixed(gv_copilotGate, c_unitPropLife, 1.0);"
GATE_WRITE = (
    "    UnitSetPropertyFixed(gv_copilotGate, c_unitPropLife, IntToFixed(1 + 10 * gv_copilotOpen));"
)
INIT = "void gt_CopilotBank_Init () {"
SEEN = (
    "    UnitSetPropertyFixed(gv_copilotSeen, c_unitPropLife, "
    "IntToFixed(1 + gv_copilotOrders + 1000 * gv_copilotAbils));"
)
EVENT_FUNCS = f"""bool gt_CopilotGateOrder_Func (bool testConds, bool runActions) {{
    gv_copilotOrders = gv_copilotOrders + 1;
    gv_copilotOpen = {GATE_LOOPS};
    PlayerSetAlliance(2, c_allianceIdSpend, 1, true);
{GATE_WRITE}
{SEEN}
    return true;
}}

bool gt_CopilotGateAbil_Func (bool testConds, bool runActions) {{
    gv_copilotAbils = gv_copilotAbils + 1;
    gv_copilotOpen = {GATE_LOOPS};
    PlayerSetAlliance(2, c_allianceIdSpend, 1, true);
{GATE_WRITE}
{SEEN}
    return true;
}}

"""
SHOT_PS = r"""
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System; using System.Runtime.InteropServices;
public class S10wShot {
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr h, IntPtr dc, uint f);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  public struct RECT { public int L, T, R, B; }
}
"@
[S10wShot]::SetProcessDPIAware() | Out-Null  # else the rectangle is scaled and the shot cut
$h = (Get-Process -Id ([int]$env:S10W_PID)).MainWindowHandle
$r = New-Object S10wShot+RECT
[S10wShot]::GetWindowRect($h, [ref]$r) | Out-Null
$bmp = New-Object System.Drawing.Bitmap ($r.R - $r.L), ($r.B - $r.T)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$dc = $g.GetHdc()
[S10wShot]::PrintWindow($h, $dc, 2) | Out-Null
$g.ReleaseHdc($dc)
$bmp.Save($env:S10W_OUT, [System.Drawing.Imaging.ImageFormat]::Png)
"""


def make_map(maps_dir: Path, name: str, case: str) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / f"{SOURCE}.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    nl = "\r\n" if "\r\n" in script else "\n"

    def once(old: str, new: str) -> None:
        nonlocal script
        assert script.count(old) == 1, old
        script = script.replace(old, new)

    once(
        GLOBALS_AFTER,
        f"{GLOBALS_AFTER}{nl}int gv_copilotOrders;{nl}int gv_copilotAbils;{nl}unit gv_copilotSeen;"
        f"{nl}unit gv_copilotSignal;",
    )
    once(GATE_WRITE, GATE_WRITE + nl + SEEN)
    once(INIT, EVENT_FUNCS.replace("\n", nl) + INIT)
    once(
        INIT_FIRST,
        f'{INIT_FIRST}{nl}    trigger t2 = TriggerCreate("gt_CopilotGateOrder_Func");{nl}'
        '    trigger t3 = TriggerCreate("gt_CopilotGateAbil_Func");',
    )
    kind, abilities, selectable, hidden = CASES[case]
    only = 'AbilityCommand("stop", 0)' if hidden else "null"
    lines = [
        GATE_INIT,
        "    gv_copilotSeen = gf_CopilotBankMarker(4);",
        "    UnitSetPropertyFixed(gv_copilotSeen, c_unitPropLife, 1.0);",
        # the signal unit: life max BANK_LIFE + 5, every state off like the markers
        f'    UnitCreate(1, "{kind}", c_unitCreateIgnorePlacement, 2, '
        "PlayerStartLocation(2), 270.0);",
        "    gv_copilotSignal = UnitLastCreated();",
        f"    UnitSetPropertyFixed(gv_copilotSignal, c_unitPropLifeMax, {BANK_LIFE + 5}.0);",
        "    UnitSetState(gv_copilotSignal, c_unitStateInvulnerable, true);",
        *(
            f"    UnitSetState(gv_copilotSignal, c_unitState{st}, false);"
            for st in ("Targetable", "Cursorable", "Highlightable", "Tooltipable", "StatusBar")
        ),
        "    UnitSetState(gv_copilotSignal, c_unitStateRadarable, false);",
        f"    UnitSetState(gv_copilotSignal, c_unitStateSelectable, {str(selectable).lower()});",
        *(f'    UnitAbilityAdd(gv_copilotSignal, "{ab}");' for ab in abilities),
        *(HIDE if hidden else ()),
        f"    TriggerAddEventUnitOrder(t2, UnitRefFromUnit(gv_copilotSignal), {only});",
        "    TriggerAddEventUnitAbility(t3, UnitRefFromUnit(gv_copilotSignal), null, "
        "c_unitAbilStageAll, false);",
    ]
    once(GATE_INIT, nl.join(lines))
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"{name}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


async def screenshot(pid: int, out: Path) -> str:
    env = {**os.environ, "S10W_PID": str(pid), "S10W_OUT": str(out)}
    proc = await asyncio.create_subprocess_exec(
        "powershell", "-NoProfile", "-Command", SHOT_PS, env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    _, err = await proc.communicate()
    return out.name if out.exists() else f"failed: {err.decode(errors='replace')[:300]}"


class Gate(BotAI):
    def __init__(self, case: str, pid: int, run_dir: Path) -> None:
        super().__init__()
        self.case, self.pid, self.run_dir = case, pid, run_dir
        self.log: dict[str, Any] = {"case": case, "steps": [], "errors": [], "shots": {}}
        self.stage = "start"
        self.at = 0
        self.watch = 0  # steps left to note the gate after a signal
        self.use = 0  # the TRIES entry the map saw first
        self.k = 0
        self.before = 0

    async def on_start(self) -> None:
        self.client.game_step = 2

    def ally(self, kind: UnitTypeId) -> list[Any]:
        return [
            u for u in self.all_units if u.alliance == Alliance.Ally.value and u.type_id == kind
        ]

    def marker(self, k: int) -> Any:
        for u in self.all_units:
            if u.alliance == Alliance.Ally.value and round(u.health_max) == BANK_LIFE + k:
                return u
        return None

    def read(self, k: int) -> int:
        m = self.marker(k)
        return round(m.health) - 1 if m else -1

    def note(self, what: str, **extra: Any) -> None:
        seen = self.read(4)
        self.log["steps"].append(
            {
                "loop": self.state.game_loop,
                "what": what,
                "ours": self.minerals,
                "ally": self.read(1),
                "gate": self.read(3),
                "orders_seen": seen % 1000 if seen >= 0 else None,
                "abils_seen": seen // 1000 if seen >= 0 else None,
                **extra,
            }
        )

    async def send(self, what: str, commands: list[UnitCommand]) -> list[str]:
        before = (self.minerals, self.read(1))
        r = await self.client.actions(commands, return_successes=True)
        names = [ActionResult(x).name for x in r]
        self.note(what, result=names, ours_before=before[0], ally_before=before[1])
        return names

    def seen_total(self) -> int:
        seen = self.read(4)
        return seen % 1000 + seen // 1000 if seen >= 0 else -1

    async def stop_gate(self, what: str, k: int | None = None) -> list[str]:
        signal = self.marker(5)
        _, ability, at_self = TRIES[self.use if k is None else k]
        command = UnitCommand(ability, signal, signal.position if at_self else None)
        names = await self.send(what, [command])
        self.watch = 4
        return names

    async def shot(self, name: str) -> None:
        for wait, suffix in ((0.5, ""), (3.0, "-3s")):
            await asyncio.sleep(wait)
            out = self.run_dir / f"{self.case}-{name}{suffix}.png"
            self.log["shots"][f"{name}{suffix}"] = await screenshot(self.pid, out)

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    async def _step(self) -> None:
        nexus = self.ally(UnitTypeId.NEXUS)
        if not nexus or not self.townhalls or self.marker(5) is None:
            if self.state.game_loop > 40 and "no markers" not in self.log:
                self.log["no markers"] = self.state.game_loop  # the script did not compile?
            return
        nx, cc, loop = nexus[0], self.townhalls.first, self.state.game_loop
        s, ally = self.stage, self.read(1)
        scv = UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True)
        probe = UnitCommand(AbilityId.NEXUSTRAIN_PROBE, nx, queue=True)
        if self.watch > 0:
            self.watch -= 1
            self.note(f"after the signal ({4 - self.watch})")
        if loop < self.at:
            return
        if s == "start":
            away = self.game_info.map_center.towards(cc.position, -25)
            await self.send(
                "our SCVs patrol away",
                [UnitCommand(AbilityId.PATROL_PATROL, w, away) for w in self.workers],
            )
            await self.send("our command center trains an SCV", [scv])
            self.stage = "O0"
        elif s == "O0" and ally >= 50:
            await self.send("O0 no signal: its probe", [probe])
            self.stage, self.at = "O1", loop + 12
        elif s == "O1":
            if self.k > 0 and self.seen_total() > self.before and "map saw" not in self.log:
                self.use = self.k - 1
                self.log["map saw"] = TRIES[self.use][0]
            if self.k == len(TRIES):
                self.stage, self.at = "O2", loop + 12
                return
            self.before = self.seen_total()
            await self.stop_gate(f"O1 try {TRIES[self.k][0]}", self.k)
            self.k += 1
            self.at = loop + 12
        elif s == "O2" and ally >= 50:
            await self.stop_gate("O2 signal")
            self.stage = "O2 spend"
        elif s == "O2 spend":
            await self.send("O2 next step: its probe", [probe])
            self.stage, self.at = "L", loop + 24
        elif s == "L" and ally >= 50:
            await self.stop_gate("L signal")
            self.stage = "L spend"
        elif s == "L spend":
            await self.send("L next step: OUR SCV (our 0)", [scv])
            self.stage, self.at = "X", loop + 24
        elif s == "X" and ally >= 50:
            await self.stop_gate("X signal")
            self.stage, self.at = "X spend", loop + GATE_LOOPS + 2
        elif s == "X spend":
            await self.send(f"X {GATE_LOOPS + 2} loops later: our SCV", [scv])
            self.stage, self.at = "shots", loop + 24
        elif s in ("shots", "shots 2", "shots 3"):
            await self.stop_gate(f"{s}: signal")
            self.stage, self.at = {"shots": "shots 2", "shots 2": "shots 3"}.get(s, "shot"), loop
        elif s == "shot":
            await self.client.move_camera(self.marker(5).position)  # is it seen?
            self.stage = "shot now"
        elif s == "shot now":
            await self.shot("order")
            self.stage, self.at = "debug", loop + 24
        elif s in ("debug", "debug 2", "debug 3"):
            await self.client.debug_set_unit_value([self.marker(3).tag], 2, 1000.0)
            self.note(f"{s}: debug_set_unit_value on the gate")
            self.stage, self.at = {"debug": "debug 2", "debug 2": "debug 3"}.get(s, "shot 2"), loop
        elif s == "shot 2":
            await self.shot("debug")
            self.stage = "done"
            await self.client.leave()


async def run(cases: list[str], maps_dir: Path, run_dir: Path) -> dict[str, Any]:
    log: dict[str, Any] = {"games": []}
    made = [make_map(maps_dir, f"S10w_{c}", c) for c in cases]
    try:
        async with SC2Process() as server:
            pid = server._process._process.pid  # Controller -> SC2Process -> Popen
            for case in cases:
                bot = Gate(case, pid, run_dir)
                players = [
                    Bot(Race.Terran, bot, name="us"),
                    Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                    Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                    Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
                ]
                try:
                    await server.ping()
                    client = await _setup_host_game(
                        server, maps.get(f"S10w_{case}"), players, False, None
                    )
                    await _play_game(players[0], client, False, None, 60)
                    if bot.stage != "done":
                        await client.leave()
                except Exception as e:
                    bot.log["error"] = f"{type(e).__name__}: {e}"
                bot.log["stage_reached"] = bot.stage
                log["games"].append(bot.log)
                print(json.dumps(bot.log), flush=True)
    finally:
        for m in made:
            m.unlink(missing_ok=True)
        spikes = maps_dir / "Spikes"
        if spikes.is_dir() and not any(spikes.iterdir()):
            spikes.rmdir()
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    cases = sys.argv[1:] or list(CASES)
    report = require(SOURCE)
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10w-silent-gate-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    with game_lock(exclusive=False, label="s10w silent gate (teammate)"):
        log = asyncio.run(run(cases, maps_dir, run_dir))
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10w] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
