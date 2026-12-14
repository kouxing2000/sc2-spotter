"""Spike S10h (2v2 teammate, 2026-12-13): can the teammate's units be kept out of Steven's
hands while the copilot still commands them?

S10c with Steven: with shared control he box-selected the teammate's units and commanded them.
Steven: "it will be like a mess if both I and team mate want control", "better avoid co-control
for now". Control goes to player 1, which is Steven and the copilot together, so the map script
has to keep player 2's units out of his selection while the copilot's raw commands (by tag, no
selection) still reach them. Variants, one game each (fast, unattended, the feature layer on as
the copilot's auto_group has it), all on S10b's `pre2` script:
  pre2         nothing more (the baseline: what Steven saw)
  unsel        a trigger every 0.5 s: UnitSetState(u, c_unitStateSelectable, false)
  desel        a trigger every 1/16 s: UnitSelect(u, 1, false) for each of player 2's units
  desel_event  TriggerAddEventUnitSelected(t, null, 1, true): a unit of player 2 that player 1
               selects is taken out of the selection at once
Results 2026-12-13 (runs/spikes/s10h-unselectable-20261213-220326 and -220458): pre2 box 6 of 6
zealots, click 1, right-click moved them 8.9; F2 never takes them. unsel keeps them out of every
selection but the raw move is refused too (NotSupported). desel and desel_event: none selected,
the right-click does not move them, the raw move Success. desel_event is the one to use (no
polling). Six marines of ours and six ally zealots
side by side, the camera on them. Then, with UI actions as Steven's mouse and keys send them
(the synthetic human's way, scenarios/synthetic_human.py):
  2 s  F2 (select army)               4 s  a box over the whole screen
  6 s  a click on a zealot             8 s  the box again, then a right-click on the ground
 13 s  our raw move of the zealots (the copilot's way)
Recorded: how many of ours and theirs are selected after each, the commands in the observation
that name an ally unit (what the IntentDetector would see), and how far the zealots moved.

Run from the repo: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10h_unselectable.py [VARIANT ...]
Evidence: runs/spikes/s10h-unselectable-<time>/result.json. Not a registered spike; ruff and mypy
do not check docs/.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from s2clientprotocol import common_pb2, spatial_pb2, ui_pb2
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

OLD_ALLY = "libNtve_gf_SetAlliance(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVision);"
ONEWAY = (
    "libNtve_gf_SetAllianceOneWay(2, 1, libNtve_ge_AllianceSetting_AllyWithSharedVisionControlAndSpending); "
    "libNtve_gf_SetAllianceOneWay(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVision);"
)
UNSEL_FUNCS = """//--------------------------------------------------------------------------------------------------
// copilot teammate (spike S10h): player 2's units cannot be selected (only raw commands reach them)
//--------------------------------------------------------------------------------------------------
bool gt_CopilotUnselectable_Func (bool testConds, bool runActions) {
    unitgroup g = UnitGroup(null, 2, RegionEntireMap(), UnitFilter(0, 0, 0, 0), 0);
    int i = UnitGroupCount(g, c_unitCountAll);
    while (i > 0) {
        UnitSetState(UnitGroupUnit(g, i), c_unitStateSelectable, false);
        i -= 1;
    }
    return true;
}

void gt_CopilotUnselectable_Init () {
    trigger t = TriggerCreate("gt_CopilotUnselectable_Func");
    TriggerAddEventTimePeriodic(t, 0.5, c_timeGame);
}

"""
MELEE_FUNC = "bool gt_MeleeInitialization_Func (bool testConds, bool runActions) {"
DESEL_FUNCS = """//--------------------------------------------------------------------------------------------------
// copilot teammate (spike S10h): player 2's units leave player 1's selection (every 1/16 s)
//--------------------------------------------------------------------------------------------------
bool gt_CopilotDeselect_Func (bool testConds, bool runActions) {
    unitgroup g = UnitGroup(null, 2, RegionEntireMap(), UnitFilter(0, 0, 0, 0), 0);
    int i = UnitGroupCount(g, c_unitCountAll);
    while (i > 0) {
        UnitSelect(UnitGroupUnit(g, i), 1, false);
        i -= 1;
    }
    return true;
}

void gt_CopilotDeselect_Init () {
    trigger t = TriggerCreate("gt_CopilotDeselect_Func");
    TriggerAddEventTimePeriodic(t, 0.0625, c_timeGame);
}

"""
DESEL_EVENT_FUNCS = """//--------------------------------------------------------------------------------------------------
// copilot teammate (spike S10h): a unit of player 2 that player 1 selects leaves the selection
//--------------------------------------------------------------------------------------------------
bool gt_CopilotDeselectEv_Func (bool testConds, bool runActions) {
    if (UnitGetOwner(EventUnit()) == 2) {
        UnitSelect(EventUnit(), 1, false);
    }
    return true;
}

void gt_CopilotDeselectEv_Init () {
    trigger t = TriggerCreate("gt_CopilotDeselectEv_Func");
    TriggerAddEventUnitSelected(t, null, 1, true);
}

"""
VARIANTS = {
    "pre2": [(OLD_ALLY, ONEWAY), ("MeleeInitAI();", "AIStart(2, true, 0); MeleeInitAI();")],
    "unsel": [
        (OLD_ALLY, ONEWAY),
        ("MeleeInitAI();", "AIStart(2, true, 0); MeleeInitAI(); gt_CopilotUnselectable_Init();"),
        (MELEE_FUNC, UNSEL_FUNCS + MELEE_FUNC),
    ],
    "desel": [
        (OLD_ALLY, ONEWAY),
        ("MeleeInitAI();", "AIStart(2, true, 0); MeleeInitAI(); gt_CopilotDeselect_Init();"),
        (MELEE_FUNC, DESEL_FUNCS + MELEE_FUNC),
    ],
    "desel_event": [
        (OLD_ALLY, ONEWAY),
        ("MeleeInitAI();", "AIStart(2, true, 0); MeleeInitAI(); gt_CopilotDeselectEv_Init();"),
        (MELEE_FUNC, DESEL_EVENT_FUNCS + MELEE_FUNC),
    ],
}


def make_map(maps_dir: Path, variant: str) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    newline = "\r\n" if "\r\n" in script else "\n"
    for old, new in VARIANTS[variant]:
        assert old in script, old
        script = script.replace(old, new.replace("\n", newline))
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"S10h_{variant}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Probe(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"selected": [], "ally_commands": [], "results": {},
                                    "errors": []}
        self.done: set[str] = set()
        self.spot: Point2 | None = None
        self.zealots_at: dict[int, Point2] = {}

    async def on_start(self) -> None:
        self.client.game_step = 2

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    def zealots(self) -> list[Any]:
        return [u for u in self.all_units if u.alliance == Alliance.Ally.value
                and u.type_id == UnitTypeId.ZEALOT]

    def screen(self) -> tuple[int, int]:
        img = self.state.observation.feature_layer_data.renders.unit_type
        return img.size.x, img.size.y

    async def ui(self, action: sc_pb.Action) -> None:
        await self.client._execute(action=sc_pb.RequestAction(actions=[action]))

    async def box_all(self) -> None:
        w, h = self.screen()
        rect = spatial_pb2.ActionSpatialUnitSelectionRect(selection_add=False)
        r = rect.selection_screen_coord.add()
        r.p0.x, r.p0.y, r.p1.x, r.p1.y = 0, 0, w - 1, h - 1
        await self.ui(sc_pb.Action(action_feature_layer=spatial_pb2.ActionSpatial(
            unit_selection_rect=rect)))

    async def click_zealot(self) -> str:
        import numpy as np

        img = self.state.observation.feature_layer_data.renders.unit_type
        if not img.data:
            return "no feature layer"
        grid = np.frombuffer(img.data, dtype="<i4").reshape(img.size.y, img.size.x)
        ys, xs = np.nonzero(grid == UnitTypeId.ZEALOT.value)
        if len(xs) == 0:
            return "no zealot on the screen"
        click = spatial_pb2.ActionSpatialUnitSelectionPoint(
            selection_screen_coord=common_pb2.PointI(x=int(xs[0]), y=int(ys[0])))
        click.type = spatial_pb2.ActionSpatialUnitSelectionPoint.Select
        await self.ui(sc_pb.Action(action_feature_layer=spatial_pb2.ActionSpatial(
            unit_selection_point=click)))
        return "clicked"

    async def right_click_ground(self) -> None:
        w, h = self.screen()
        cmd = spatial_pb2.ActionSpatialUnitCommand(
            ability_id=AbilityId.SMART.value,
            target_screen_coord=common_pb2.PointI(x=int(w * 0.9), y=int(h * 0.5)))
        await self.ui(sc_pb.Action(action_feature_layer=spatial_pb2.ActionSpatial(
            unit_command=cmd)))

    def record(self, what: str) -> None:
        zealots = self.zealots()
        self.log["selected"].append({
            "t": round(self.time, 1), "after": what,
            "ours": sum(1 for u in self.units if u.is_selected),
            "ally": sum(1 for u in zealots if u.is_selected),
        })

    def moved(self) -> float:
        return max((round(u.distance_to(self.zealots_at[u.tag]), 1) for u in self.zealots()
                    if u.tag in self.zealots_at), default=-1.0)

    async def _step(self) -> None:
        if self.spot is None:
            self.spot = self.start_location.towards(self.game_info.map_center, 9)
            await self.client.debug_create_unit([
                [UnitTypeId.MARINE, 6, self.spot, 1],
                [UnitTypeId.ZEALOT, 6, self.spot.towards(self.game_info.map_center, 3), 2],
            ])
            await self.client.move_camera(self.spot.towards(self.game_info.map_center, 1.5))
            return
        ally_tags = {u.tag for u in self.zealots()}
        for a in self.state.actions_unit_commands:
            named = [t for t in a.unit_tags if t in ally_tags]
            if named:
                self.log["ally_commands"].append({
                    "t": round(self.time, 1), "ability": a.exact_id.name,
                    "ally_units": len(named), "all_units": len(a.unit_tags)})
        t = self.time
        plan = [
            (2.0, "f2", self.f2), (2.6, "rec_f2", None),
            (4.0, "box", self.box_all), (4.6, "rec_box", None),
            (6.0, "click", self.click), (6.6, "rec_click", None),
            (8.0, "box2", self.box_all), (8.6, "rec_box2", None),
            (9.0, "right", self.right), (12.0, "rec_right", None),
            (13.0, "raw", self.raw), (17.0, "rec_raw", None),
        ]
        for at, key, fn in plan:
            if t >= at and key not in self.done:
                self.done.add(key)
                if fn is not None:
                    await fn()
                elif key.startswith("rec_"):
                    self.record(key[4:])
                    if key in ("rec_right", "rec_raw"):
                        self.log["results"][f"zealots_moved_after_{key[4:]}"] = self.moved()
                break

    async def f2(self) -> None:
        await self.ui(sc_pb.Action(action_ui=ui_pb2.ActionUI(
            select_army=ui_pb2.ActionSelectArmy(selection_add=False))))

    async def click(self) -> None:
        self.log["results"]["click"] = await self.click_zealot()

    async def right(self) -> None:
        self.zealots_at = {u.tag: u.position for u in self.zealots()}
        await self.right_click_ground()

    async def raw(self) -> None:
        zealots = self.zealots()
        self.zealots_at = {u.tag: u.position for u in zealots}
        target = self.spot.towards(self.start_location, 4) if self.spot else None
        results = await self.client.actions(
            [UnitCommand(AbilityId.MOVE_MOVE, u, target) for u in zealots], return_successes=True)
        self.log["results"]["raw_move"] = sorted({r.name for r in results})


def main() -> int:
    variants = sys.argv[1:] or ["pre2", "unsel", "desel", "desel_event"]
    sys.path.insert(0, str(Path.cwd()))
    from copilot.compat import feature_layer_interface
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require("Flat64_2v2")
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10h-unselectable-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    out: dict[str, Any] = {}
    with game_lock(exclusive=False, label="s10h unselectable spike (2v2 teammate)"):
        for v in variants:
            made = make_map(maps_dir, v)
            bot = Probe()
            started = time.perf_counter()
            try:
                with feature_layer_interface(True):
                    players = [
                        Bot(Race.Terran, bot, name="Steven"),
                        Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
                        Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
                        Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
                    ]
                    bot.log["outcome"] = repr(asyncio.run(_host_game(
                        maps.get(f"S10h_{v}"), players, realtime=False, game_time_limit=20)))
            except Exception as e:
                bot.log["error"] = f"{type(e).__name__}: {e}"
            finally:
                made.unlink(missing_ok=True)
            bot.log["wall_s"] = round(time.perf_counter() - started, 1)
            out[v] = bot.log
    spikes = maps_dir / "Spikes"
    if spikes.is_dir() and not any(spikes.iterdir()):
        spikes.rmdir()
    (run_dir / "result.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    for v, log in out.items():
        print("==", v, log.get("wall_s"), log.get("error"), log["errors"])
        print("  selected:", [(s["after"], s["ours"], s["ally"]) for s in log["selected"]])
        print("  results:", log["results"])
        print("  ally commands seen:", log["ally_commands"][:6])
    print(f"[s10h] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
