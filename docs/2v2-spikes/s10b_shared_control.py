"""Spike S10b (2v2 design, 2026-12-13): one API client (us, player 1) plus three Computers on a
team map whose script gives the 1-2 pair shared control. Can the copilot's client command the
ally Computer's units (raw commands with the ally's tags), who pays, does the ally's own AI
take them back, and can the ally's AI be left off by the map script?

Variants (map script edits of Maps/Teams/Flat64_2v2, written to Maps/Spikes/, removed after;
the table VARIANTS below). The bot, about 40 game seconds each: moves one ally SCV at 3 s,
trains an SCV from the ally's command center at 6 s, builds a supply depot with an ally SCV at
20 s, and records our minerals, what the ally and the enemies have, and the ally units' fields.
Results (docs/2v2-proposal.md, docs/spike-results.md S10): `pre2` is the one that works (the
ally's own AI passive, the enemies' melee AI running, the ally pays for what we order, our money
untouched).
Run from the repo (not a registered spike; ruff and mypy do not check docs/):
  .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10b_shared_control.py pre2 [ctl spend ...]
Evidence: runs/spikes/s10b-control-<time>/result.json.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Alliance, Difficulty, Race
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _host_game
from sc2.player import Bot, Computer
from sc2.sc2process import SC2Process
from sc2.unit_command import UnitCommand

WALL_CAP_S = 225.0
T0 = time.perf_counter()
LAUNCHED: list[Any] = []
OLD_ALLY = "libNtve_gf_SetAlliance(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVision);"
NEW_ALLY = "libNtve_gf_SetAlliance(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVisionAndControl);"
SPEND_ALLY = NEW_ALLY.replace("AndControl", "ControlAndSpending")
ONEWAY = (
    "libNtve_gf_SetAllianceOneWay(2, 1, libNtve_ge_AllianceSetting_AllyWithSharedVisionControlAndSpending); "
    "libNtve_gf_SetAllianceOneWay(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVision);"
)
VARIANTS = {
    "ctl": [(OLD_ALLY, NEW_ALLY)],
    "spend": [(OLD_ALLY, SPEND_ALLY)],
    "oneway": [(OLD_ALLY, ONEWAY)],
    "pre2": [
        (OLD_ALLY, ONEWAY),
        ("MeleeInitAI();", "AIStart(2, true, 0); MeleeInitAI();"),
    ],
    "campaign2": [
        (OLD_ALLY, ONEWAY),
        ("MeleeInitAI();", "MeleeInitAI(); AIStart(2, true, 0);"),
    ],
    "noai_apm": [
        (OLD_ALLY, SPEND_ALLY),
        ("MeleeInitAI();", "AIStart(3, false, 1500); AIStart(4, false, 1500);"),
    ],
    "noai_forplayer": [
        (OLD_ALLY, SPEND_ALLY),
        ("MeleeInitAI();", "MeleeInitAIForPlayer(3); MeleeInitAIForPlayer(4);"),
    ],
    "noai_start": [
        (OLD_ALLY, SPEND_ALLY),
        ("MeleeInitAI();", "AIStart(3, false, 0); AIStart(4, false, 0);"),
    ],
}


def wall() -> float:
    return round(time.perf_counter() - T0, 1)


def make_map(variant: str, maps_dir: Path) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / "Flat64_2v2.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    for old, new in VARIANTS[variant]:
        if old not in script:
            raise ValueError(f"{old!r} not in the script")
        script = script.replace(old, new)
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"S10b_{variant}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Probe(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"events": [], "timeline": [], "errors": []}
        self.done: set[str] = set()
        self.moved_tag: int | None = None
        self.move_target: Any = None
        self.ally_start: Any = None

    def note(self, what: str, **data: Any) -> None:
        self.log["events"].append({"t": round(self.time, 1), "what": what, **data})

    async def on_start(self) -> None:
        await self.client.debug_show_map()
        self.log["player_id"] = self.player_id

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    def allies(self) -> list[Any]:
        return [u for u in self.all_units if u.alliance == Alliance.Ally.value]

    async def act(self, name: str, cmd: UnitCommand) -> None:
        before = (self.minerals, self.vespene)
        results = await self.client.actions([cmd], return_successes=True)
        self.note(name, result=[r.name for r in results], minerals_before=before[0])
        self.done.add(name)

    async def _step(self) -> None:
        allies = self.allies()
        owners = {str(u.owner_id): Alliance(u.alliance).name for u in self.all_units}
        self.log.setdefault("alliances", {}).update(owners)
        scvs = [u for u in allies if u.type_id == UnitTypeId.SCV]
        ccs = [u for u in allies if u.type_id == UnitTypeId.COMMANDCENTER]
        if ccs and self.ally_start is None:
            self.ally_start = ccs[0].position
            self.log["ally_start"] = [round(ccs[0].position.x, 1), round(ccs[0].position.y, 1)]
        # 1. move one ally SCV away from its minerals
        if self.time > 3 and "move" not in self.done and scvs and self.ally_start is not None:
            scv = min(scvs, key=lambda u: u.distance_to(self.ally_start))
            self.moved_tag = scv.tag
            self.move_target = self.ally_start.towards(self.game_info.map_center, 12)
            await self.act("move", UnitCommand(AbilityId.MOVE_MOVE, scv, self.move_target))
        if self.moved_tag is not None:
            u = next((s for s in scvs if s.tag == self.moved_tag), None)
            if u is not None and len(self.log["timeline"]) < 400:
                self.log["timeline"].append({
                    "t": round(self.time, 1),
                    "to_target": round(u.distance_to(self.move_target), 1),
                    "orders": [o.ability.id.name for o in u.orders],
                })
        # 2. train an SCV from the ally's command center
        if self.time > 6 and "train" not in self.done and ccs:
            await self.act("train", UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, ccs[0]))
            self.log["minerals_after_train_step"] = self.minerals
        if "train" in self.done and "train_seen" not in self.done and ccs:
            orders = [o.ability.id.name for o in ccs[0].orders]
            self.note("ally_cc_orders", orders=orders, our_minerals=self.minerals)
            self.done.add("train_seen")
        # 3. build a depot with an ally SCV (who pays: our minerals are watched)
        if self.time > 20 and "build" not in self.done and scvs and self.ally_start is not None:
            spot = await self.find_placement(
                UnitTypeId.SUPPLYDEPOT, self.ally_start.towards(self.game_info.map_center, 7)
            )
            if spot is not None:
                worker = min(scvs, key=lambda u: u.distance_to(spot))
                await self.act(
                    "build", UnitCommand(AbilityId.TERRANBUILD_SUPPLYDEPOT, worker, spot)
                )
        # what the observation shows of ally units (orders are hidden)
        for when in (10, 30):
            if self.time > when and f"fields{when}" not in self.done:
                self.done.add(f"fields{when}")
                seen: dict[str, Any] = {}
                for u in allies:
                    name = u.type_id.name
                    if name in seen:
                        continue
                    seen[name] = {
                        "hp": u.health, "build_progress": round(u.build_progress, 2),
                        "buffs": sorted(b.name for b in u.buffs),
                        "carrying": u.is_carrying_resource,
                        "assigned_harvesters": u.assigned_harvesters,
                        "ideal_harvesters": u.ideal_harvesters,
                        "energy": u.energy, "orders": len(u.orders),
                        "is_active": u.is_active,
                    }
                carrying = sum(1 for u in scvs if u.is_carrying_resource)
                self.note(f"ally_fields{when}", seen=seen, scvs_carrying=carrying)
        # every 2 s: what the ally and the enemies have, and our money
        whole = int(self.time // 2)
        key = f"tick{whole}"
        if key not in self.done:
            self.done.add(key)
            enemy = [u for u in self.all_units if u.alliance == Alliance.Enemy.value]
            self.log.setdefault("ticks", []).append({
                "t": round(self.time, 1),
                "our_minerals": self.minerals,
                "our_workers": self.workers.amount,
                "ally": dict(Counter(u.type_id.name for u in allies)),
                "ally_with_orders": sum(1 for u in allies if u.orders),
                "enemy_workers": sum(1 for u in enemy if u.type_id in (
                    UnitTypeId.SCV, UnitTypeId.DRONE, UnitTypeId.PROBE)),
                "enemy_total": len(enemy),
            })

    async def on_end(self, game_result: Any) -> None:
        self.log["result"] = str(game_result)


def patch_launch() -> None:
    real = SC2Process._launch

    def launch(self: Any) -> Any:
        p = real(self)
        LAUNCHED.append(p)
        return p

    SC2Process._launch = launch  # type: ignore[method-assign]


def watchdog(stop: threading.Event) -> None:
    if not stop.wait(WALL_CAP_S):
        print(f"[s10b] wall cap {WALL_CAP_S}s: killing SC2", flush=True)
        for p in LAUNCHED:
            try:
                p.kill()
            except Exception:
                pass


def main() -> int:
    variants = sys.argv[1:] or ["ctl"]
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require("Flat64_2v2")
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10b-control-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    patch_launch()
    stop = threading.Event()
    threading.Thread(target=watchdog, args=(stop,), daemon=True).start()
    results: dict[str, Any] = {}
    made: list[Path] = []
    with game_lock(exclusive=False, label="s10b control spike (2v2 design)"):
        for v in variants:
            started = wall()
            try:
                made.append(make_map(v, maps_dir))
                bot = Probe()
                players = [
                    Bot(Race.Terran, bot, name="Steven"),
                    Computer(Race.Terran, Difficulty.Easy, AIBuild.Macro),
                    Computer(Race.Zerg, Difficulty.Easy, AIBuild.Macro),
                    Computer(Race.Terran, Difficulty.Easy, AIBuild.Macro),
                ]
                outcome = asyncio.run(_host_game(maps.get(f"S10b_{v}"), players, realtime=False,
                                                 game_time_limit=40))
                results[v] = {"outcome": repr(outcome), **bot.log}
            except Exception as e:
                results[v] = {"error": f"{type(e).__name__}: {e}"}
            results[v]["wall_s"] = round(wall() - started, 1)
    stop.set()
    for p in made:
        p.unlink(missing_ok=True)
    (run_dir / "result.json").write_text(json.dumps(results, indent=1), encoding="utf-8")
    for v, r in results.items():
        brief = {k: r.get(k) for k in ("outcome", "error", "wall_s", "alliances", "events",
                                        "errors", "minerals_after_train_step")}
        brief["timeline_head"] = r.get("timeline", [])[:3] + r.get("timeline", [])[-3:]
        brief["ticks"] = [r["ticks"][i] for i in (0, 3, 8, 12, -1)
                          if r.get("ticks") and len(r["ticks"]) > abs(i)]
        print(v, json.dumps(brief, indent=1))
    print(f"[s10b] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
