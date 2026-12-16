"""Spike S10s (2vN with the teammate, 2026-12-15): can the map script put each player's start
where we want, and does a Computer still play after its start was moved?

Steven, 2026-12-15: "2 打多 ... 比如说 2 打 4". Our two starts
must share a front, but SC2 gives start locations at random and no native sets one
(copilot/team_maps.py). A map script can move a player's starting units, though: after
MeleeInitUnits, before MeleeInitAI, every unit of the player is moved by the offset from its
start location to the one we want (UnitSetPosition). The question is whether the melee AI then
plays from where its units are, or from its start location (PlayerStartLocation still reads the
old one).

A variant of Flat64 (four corners; written to Maps/Spikes/, removed after): players 2, 3 and 4
(Computers: Protoss, Zerg, Terran, Medium, Macro) are rotated, 2 to 3's start, 3 to 4's, 4 to
2's. We are player 1 and only watch (debug: the whole map shown). One fast game, 180 game
seconds, about a minute of wall time. Every 30 s per Computer: its town halls, workers,
buildings, and how far its buildings are from where its town hall was moved to and from its old
start location.
  PASS: each Computer's workers grow as usual (20 or more at 3:00) and its new buildings are
  near its moved town hall, not at its old start.
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10s_place.py
Evidence: runs/spikes/s10s-place-<time>/result.json.

Result (runs/spikes/s10s-place-20261215-211935): FAIL. The units moved, but each Computer's AI
kept building at its old start (PlayerStartLocation): buildings 41-43 from its moved town hall,
workers stuck at 16-17 by 2:30, the Zerg built nothing. Only our team is moved (deviation 330).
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
from sc2.data import AIBuild, Difficulty, Race
from sc2.main import _host_game
from sc2.player import Bot, Computer

SOURCE = "Flat64"
VARIANT = "Flat64_s10s_place"
MOVE_FUNCS = """void gf_CopilotMoveGroup (unitgroup lp_g, point lp_from, point lp_to) {
    int i;
    unit u;
    point p;
    i = UnitGroupCount(lp_g, c_unitCountAll);
    while (i > 0) {
        u = UnitGroupUnit(lp_g, i);
        p = UnitGetPosition(u);
        UnitSetPosition(u, Point(PointGetX(lp_to) + PointGetX(p) - PointGetX(lp_from), \
PointGetY(lp_to) + PointGetY(p) - PointGetY(lp_from)), false);
        i = i - 1;
    }
}

void gf_CopilotRotate () {
    unitgroup g2;
    unitgroup g3;
    unitgroup g4;
    point s2;
    point s3;
    point s4;
    s2 = PlayerStartLocation(2);
    s3 = PlayerStartLocation(3);
    s4 = PlayerStartLocation(4);
    g2 = UnitGroup(null, 2, RegionEntireMap(), UnitFilter(0, 0, 0, 0), 0);
    g3 = UnitGroup(null, 3, RegionEntireMap(), UnitFilter(0, 0, 0, 0), 0);
    g4 = UnitGroup(null, 4, RegionEntireMap(), UnitFilter(0, 0, 0, 0), 0);
    gf_CopilotMoveGroup(g2, s2, s3);
    gf_CopilotMoveGroup(g3, s3, s4);
    gf_CopilotMoveGroup(g4, s4, s2);
}

"""
FUNC_ANCHOR = "bool gt_MeleeInitialization_Func"
UNITS = "MeleeInitUnits();"
TOWNHALLS = {"NEXUS", "COMMANDCENTER", "ORBITALCOMMAND", "HATCHERY", "LAIR"}
WORKERS = {"PROBE", "SCV", "DRONE"}


def make_map(maps_dir: Path) -> Path:
    from copilot import mpq

    source = next(maps_dir.rglob(f"{SOURCE}.SC2Map"))
    files = mpq.read_all(source)
    script = files["MapScript.galaxy"].decode("utf-8")
    nl = "\r\n" if "\r\n" in script else "\n"
    assert script.count(FUNC_ANCHOR) == 1 and script.count(UNITS) == 1
    script = script.replace(FUNC_ANCHOR, MOVE_FUNCS.replace("\n", nl) + FUNC_ANCHOR)
    script = script.replace(UNITS, f"{UNITS}{nl}    gf_CopilotRotate();")
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"{VARIANT}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Watcher(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"looks": [], "first": {}}
        self.next_t = 0.0
        self.first_halls: dict[int, tuple[float, float]] = {}

    async def on_start(self) -> None:
        await self.client.debug_show_map()

    async def on_step(self, iteration: int) -> None:
        t = float(self.time)
        if iteration == 1:
            starts = [(round(p.x, 1), round(p.y, 1)) for p in self.game_info.start_locations]
            self.log["starts_seen_by_api"] = starts
        if t < self.next_t:
            return
        self.next_t = t + 30.0
        look: dict[str, Any] = {"t": round(t)}
        for owner in (2, 3, 4):
            units = [u for u in self.all_units if u.owner_id == owner]
            halls = [u for u in units if u.type_id.name in TOWNHALLS]
            if owner not in self.first_halls and halls:
                h = halls[0].position
                self.first_halls[owner] = (round(h.x, 1), round(h.y, 1))
                self.log["first"][str(owner)] = {
                    "race": halls[0].race.name if hasattr(halls[0], "race") else None,
                    "hall": self.first_halls[owner],
                }
            first = self.first_halls.get(owner)
            buildings = [u for u in units if u.is_structure and u.type_id.name not in TOWNHALLS]
            near_hall = [
                round(b.position.distance_to(first), 1) for b in buildings if first is not None
            ]
            look[str(owner)] = {
                "halls": [(round(h.position.x, 1), round(h.position.y, 1)) for h in halls],
                "workers": sum(1 for u in units if u.type_id.name in WORKERS),
                "buildings": len(buildings),
                "far_from_hall": max(near_hall) if near_hall else None,
            }
        self.log["looks"].append(look)


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require(SOURCE)
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10s-place-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    made = make_map(maps_dir)
    bot = Watcher()
    try:
        with game_lock(exclusive=False, label="s10s place (2vN teammate)"):
            players = [
                Bot(Race.Terran, bot, name="us"),
                Computer(Race.Protoss, Difficulty.Medium, AIBuild.Macro),
                Computer(Race.Zerg, Difficulty.Medium, AIBuild.Macro),
                Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro),
            ]
            bot.log["outcome"] = repr(
                asyncio.run(
                    _host_game(maps.get(VARIANT), players, realtime=False, game_time_limit=185)
                )
            )
    except Exception as e:
        bot.log["error"] = f"{type(e).__name__}: {e}"
    finally:
        made.unlink(missing_ok=True)
        spikes = maps_dir / "Spikes"
        if spikes.is_dir() and not any(spikes.iterdir()):
            spikes.rmdir()
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    print(json.dumps(bot.log))
    print(f"[s10s] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
