"""Spike S10c (2v2 teammate, 2026-12-13) [needs Steven]: with shared control from the ally
(player 2) to us (player 1), does Steven's normal play pick up the teammate's units?

The teammate map gives control of player 2's units to player 1, which is Steven and the copilot
together (one API client), so Steven's own UI can reach them too. Steven decided the teammate and
he do not use each other's units ("不需要支持互相用兵"), so what matters is whether box select,
F2 (select army; the copilot's auto_group uses it) and control groups take them by accident, and
whether a command of his to one of them shows in the observation (then the teammate can step
aside when it happens).

The game (realtime, windowed, every game slot): Flat64_2v2 with S10b's `pre2` script, us Terran,
the ally Protoss (no AI of its own), two Very Easy Computers. Six marines of ours and six ally
zealots stand side by side near our base; the camera starts on them. Steven types `!n` in the
chat after each step (the step shows on the screen, top left); `!done` or 6 game minutes ends it.
  1  drag a box over all twelve (marines and zealots)
  2  press F2 (select army)
  3  click one zealot
  4  drag a box over all twelve again, then right-click the ground somewhere near
  5  with that selection press Ctrl+3, click empty ground, then press 3
Each step logs, every observation: which of our and the ally's units are selected, and every
command of his (state.actions_unit_commands) that names an ally unit; and whether the zealots
moved after step 4.

Run from the repo: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10c_selection.py [--deselect]
(--smoke: 20 game seconds, fast, nobody playing: checks the script only.)

First run with Steven (2026-12-13): he box-selected the zealots and commanded them ("seems I can
select all", "and control them"; the log was lost to an error after !done, fixed since), and
decided "better avoid co-control for now". --deselect: the map also takes each of player 2's
units out of player 1's selection as soon as it is selected (S10h's `desel_event` trigger), to
check by hand what S10h checked with API clicks: his boxes and clicks no longer keep them.
Evidence: runs/spikes/s10c-selection-<time>/result.json. Not a registered spike; ruff and mypy
do not check docs/.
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
from sc2.data import AIBuild, Alliance, Difficulty, Race
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _host_game
from sc2.player import Bot, Computer
from sc2.position import Point2

OLD_ALLY = "libNtve_gf_SetAlliance(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVision);"
ONEWAY = (
    "libNtve_gf_SetAllianceOneWay(2, 1, libNtve_ge_AllianceSetting_AllyWithSharedVisionControlAndSpending); "
    "libNtve_gf_SetAllianceOneWay(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVision);"
)
PRE2 = [(OLD_ALLY, ONEWAY), ("MeleeInitAI();", "AIStart(2, true, 0); MeleeInitAI();")]
MAP_NAME = "S10c_pre2"
DESELECT = "--deselect" in sys.argv
if DESELECT:
    MAP_NAME = "S10c_desel"
STEPS = [
    "1: drag a box over all 12 (marines + zealots), then type !n",
    "2: press F2 (select army), then type !n",
    "3: click ONE zealot, then type !n",
    "4: box all 12 again, right-click the ground nearby, then type !n",
    "5: Ctrl+3, click empty ground, press 3, then type !n",
    "done: type !done (or wait)",
]


def make_map(maps_dir: Path) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    edits = PRE2
    if DESELECT:
        sys.path.insert(0, str(Path(__file__).parent))
        from s10h_unselectable import DESEL_EVENT_FUNCS, MELEE_FUNC

        newline = "\r\n" if "\r\n" in script else "\n"
        edits = [
            (OLD_ALLY, ONEWAY),
            ("MeleeInitAI();", "AIStart(2, true, 0); MeleeInitAI(); gt_CopilotDeselectEv_Init();"),
            (MELEE_FUNC, DESEL_EVENT_FUNCS.replace("\n", newline) + MELEE_FUNC),
        ]
    for old, new in edits:
        assert old in script, old
        script = script.replace(old, new)
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"{MAP_NAME}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Probe(BotAI):
    def __init__(self, smoke: bool = False) -> None:
        super().__init__()
        self.smoke = smoke  # --smoke: "!done" is typed for nobody at 10 s (checks the way out)
        self.step_index = 0
        self.spot: Point2 | None = None
        self.made = False
        self.zealots_at: dict[int, Point2] = {}
        self.log: dict[str, Any] = {"steps": {}, "ally_commands": [], "chat": [], "errors": []}

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    def ally_units(self) -> list[Any]:
        return [u for u in self.all_units if u.alliance == Alliance.Ally.value]

    async def _step(self) -> None:
        if not self.made:
            self.made = True
            self.spot = self.start_location.towards(self.game_info.map_center, 9)
            beside = self.spot.towards(self.game_info.map_center, 3)
            await self.client.debug_create_unit([
                [UnitTypeId.MARINE, 6, self.spot, 1],
                [UnitTypeId.ZEALOT, 6, beside, 2],
            ])
            await self.client.move_camera(self.spot.towards(self.game_info.map_center, 1.5))
            return
        chat = [(c.player_id, c.message) for c in self.state.chat]
        if self.smoke and self.time > 10:
            chat.append((self.player_id, "!done"))
        for player_id, message in chat:
            if player_id != self.player_id:
                continue
            text = message.strip().lower()
            self.log["chat"].append({"t": round(self.time, 1), "message": message})
            if text == "!n" and self.step_index < len(STEPS) - 1:
                self.step_index += 1
                if self.step_index == 4:  # step 4 begins: remember where the zealots stand
                    self.zealots_at = {u.tag: u.position for u in self.ally_units()
                                       if u.type_id == UnitTypeId.ZEALOT}
            elif text == "!done":
                # what was drawn last step is not cleared after leaving (burnysc2 would ask the
                # game, which is gone: "Not in a game"; the first run with Steven lost its log so)
                from copilot.compat import clear_debug_draws

                clear_debug_draws(self.client)
                self.log["ended_by"] = "!done"
                await self.client.leave()
                return
        allies = self.ally_units()
        ally_tags = {u.tag for u in allies}
        name = STEPS[self.step_index].split(":")[0]
        rec = self.log["steps"].setdefault(name, {
            "max_ours_selected": 0, "max_ally_selected": 0, "ally_selected_types": [],
            "observations": 0, "both_at_once": 0,
        })
        ours = sum(1 for u in self.units if u.is_selected)
        theirs = [u for u in allies if u.is_selected]
        rec["observations"] += 1
        rec["max_ours_selected"] = max(rec["max_ours_selected"], ours)
        rec["max_ally_selected"] = max(rec["max_ally_selected"], len(theirs))
        if ours and theirs:
            rec["both_at_once"] += 1
        for u in theirs:
            if u.type_id.name not in rec["ally_selected_types"]:
                rec["ally_selected_types"].append(u.type_id.name)
        for a in self.state.actions_unit_commands:
            named = [t for t in a.unit_tags if t in ally_tags]
            if named:
                self.log["ally_commands"].append({
                    "t": round(self.time, 1), "step": name, "ability": a.exact_id.name,
                    "ally_units": len(named), "all_units": len(a.unit_tags),
                })
        if self.zealots_at:
            moved = [round(u.distance_to(self.zealots_at[u.tag]), 1) for u in allies
                     if u.tag in self.zealots_at]
            self.log["zealots_moved_after_step4"] = max(moved, default=0.0)
        self.client.debug_text_screen("S10c " + STEPS[self.step_index], (0.01, 0.12), size=18)
        self.client.debug_text_screen(
            f"selected: ours {ours}, ally {len(theirs)}", (0.01, 0.16), size=16)

    async def on_end(self, game_result: Any) -> None:
        self.log["result"] = str(game_result)


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require("Flat64_2v2")
    maps_dir = Path(report.map_path).parents[1]
    smoke = "--smoke" in sys.argv  # a fast, unattended check of the script itself (nobody plays)
    prefix = "s10c-selection-smoke" if smoke else "s10c-selection"
    if DESELECT:
        prefix += "-deselect"
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime(f"{prefix}-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    print("[s10c] steps (also shown in the game, top left; type !n in the chat after each):")
    for s in STEPS:
        print("   ", s)
    made = make_map(maps_dir)
    bot = Probe(smoke)
    try:  # the log is written whatever happens (the first run lost it to an error at the end)
        with game_lock(exclusive=not smoke, label="s10c selection spike (2v2 teammate, Steven)"):
            players = [
                Bot(Race.Terran, bot, name="Steven"),
                Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
            ]
            outcome = asyncio.run(_host_game(maps.get(MAP_NAME), players, realtime=not smoke,
                                             game_time_limit=20 if smoke else 360))
            bot.log["outcome"] = repr(outcome)
    except Exception as e:
        bot.log["error"] = f"{type(e).__name__}: {e}"
    finally:
        (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
        made.unlink(missing_ok=True)
        if not any(made.parent.iterdir()):
            made.parent.rmdir()
    print(json.dumps(bot.log, indent=1))
    print(f"[s10c] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
