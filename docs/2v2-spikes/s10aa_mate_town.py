"""Spike S10aa (2v4 with the teammate, 2026-12-16): where does player 2's campaign AI send the
teammate's idle SCVs, and how to keep them home?

Steven's 2v4 (runs/20261216-194747, s10aa_far_mining.py): from 16:40 on, as the teammate's main
and natural ran dry, up to 22 of its SCVs walked across the map to the eight fields of the far
main at (63.5, 210.5), 170 cells from its nearest town hall, and mined there. The teammate
(copilot/teammate/teammate.py) only names fields within 12 of its own town halls. Guess: player
2's campaign AI (AIStart, S10e: "idle ones go mining") sends idle workers to its town, which is
at PlayerStartLocation(2): where SC2 put player 2 before the map's script moved it to our side
(deviation 349: every start location is on the far side now). Steven's own workers: none far.

One SC2 process, a fast game per variant of Maps/Teams/Slowdive_2v4 (written to Maps/Spikes/,
removed after), seed 1, four random Medium Computers; we order nothing but this:
  1 s   three of the teammate's SCVs move 14 cells off its town hall toward the map center
        (they are idle there once the move is done)
  16 s  every mineral field within 12 of its town hall is removed (debug): its mining SCVs
        go idle, as at the end of Steven's game
  every 2 s to GAME_S: each of its SCVs' position
Variants:
  base    the map as `copilot maps make-team Slowdive 2v4` writes it
  town    after MeleeInitAI: AIDeclareTown(2, c_townOne, its town hall), AISetMainTown(2,
          c_townOne), AIHarvest(2, c_townOne) (what BaseAI.galaxy's AIMeleeStart does with
          PlayerStartLocation; S10y: a moved melee Computer then built nothing, but the
          teammate's AI builds nothing anyway)
  script  the map's army trigger (team_maps.ARMY_SCRIPT, S10x) takes the workers too: the AI
          leaves every unit of player 2 alone
Per variant: where the three moved SCVs are at 15 s (back mining, still there, or gone off), and
at the end how many SCVs are more than FAR from the town hall, and the start location nearest
the ones that are.

Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10aa_mate_town.py [VARIANT...]
Evidence: runs/spikes/s10aa-mate-town-<time>/result.json. Windowed, about 2 minutes.
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Difficulty, Race
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _play_game, _setup_host_game
from sc2.player import Bot, Computer
from sc2.position import Point2
from sc2.sc2process import SC2Process

SOURCE = "Slowdive_2v4"
VARIANTS = ("base", "town", "script", "script-loop")
SEED = 1
ALLY = 2  # Unit.alliance is the proto's int (copilot.teams.ALLY); sc2.data.Alliance is no IntEnum
# `kill`: the fields removed (debug) at KILL_AT_S; else drained: at DRAIN_AT_S the map's script
# leaves DRAIN_LEFT minerals in each (c_unitPropResources) and the SCVs mine them out
KILL = "kill" in sys.argv[1:]
GAME_S = 60 if KILL else 100
# `late`: everything LATE_S later (the AI may not look after its workers so early)
LATE_S = 150.0
OFFSET = LATE_S if "late" in sys.argv[1:] else 0.0
DRAIN_AT_S = 16.0
DRAIN_LEFT = 25
WALL_S = 210.0
MOVE_AT_S = 1.0
MOVE_OFF = 14.0
NEW_SCVS = 4
KILL_AT_S = 16.0
FIELD_NEAR = 12.0
FAR = 25.0
SAMPLE_S = 2.0
AI_ANCHOR = "    MeleeInitAI();"
WORKER_IF = '        if (kind != "SCV" && kind != "Probe" && kind != "Drone" && kind != "MULE") {'
PLACE_DEF = "void gf_CopilotPlaceTeam () {"
ARMY_PERIOD = "TriggerAddEventTimePeriodic(a, 0.5, c_timeGame);"
HALL_FUNC = """point gf_CopilotMateHall () {
    unitgroup g;
    int i;
    unit u;
    g = UnitGroup(null, 2, RegionEntireMap(), UnitFilter(0, 0, 0, 0), 0);
    i = UnitGroupCount(g, c_unitCountAll);
    while (i > 0) {
        u = UnitGroupUnit(g, i);
        if (UnitGetType(u) == "CommandCenter" || UnitGetType(u) == "Nexus") {
            return UnitGetPosition(u);
        }
        i = i - 1;
    }
    return PlayerStartLocation(2);
}

"""
TOWN_LINES = (
    "    AIDeclareTown(2, c_townOne, gf_CopilotMateHall());",
    "    AISetMainTown(2, c_townOne);",
    "    AIHarvest(2, c_townOne);",
)
DRAIN_FUNC = """bool gt_CopilotDrain_Func (bool testConds, bool runActions) {
    unitgroup g;
    int i;
    unit u;
    g = UnitGroup(null, 0, RegionCircle(gf_CopilotMateHall(), FIELD), UnitFilter(0, 0, 0, 0), 0);
    i = UnitGroupCount(g, c_unitCountAll);
    while (i > 0) {
        u = UnitGroupUnit(g, i);
        if (StringContains(UnitGetType(u), "Mineral", c_stringAnywhere, c_stringNoCase)) {
            UnitSetPropertyInt(u, c_unitPropResources, LEFT);
        }
        i = i - 1;
    }
    return true;
}

"""


def make_map(maps_dir: Path, variant: str) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / f"{SOURCE}.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    nl = "\r\n" if "\r\n" in script else "\n"
    for anchor in (AI_ANCHOR, WORKER_IF, PLACE_DEF):
        assert script.count(anchor) == 1, anchor
    funcs = HALL_FUNC
    after_ai: list[str] = []
    if not KILL:
        funcs += DRAIN_FUNC.replace("FIELD", f"{FIELD_NEAR:.1f}").replace("LEFT", str(DRAIN_LEFT))
        after_ai.append(
            '    TriggerAddEventTimeElapsed(TriggerCreate("gt_CopilotDrain_Func"), '
            f"{DRAIN_AT_S + OFFSET:.1f}, c_timeGame);"
        )
    script = script.replace(PLACE_DEF, funcs.replace("\n", nl) + PLACE_DEF)
    if variant == "town":
        after_ai = [*TOWN_LINES, *after_ai]
    script = script.replace(AI_ANCHOR, nl.join((AI_ANCHOR, *after_ai)))
    if variant in ("script", "script-loop"):
        script = script.replace(WORKER_IF, '        if (kind != "") {')
    if variant == "script-loop":  # the trigger every game loop, not every 0.5 s
        assert script.count(ARMY_PERIOD) == 1, ARMY_PERIOD
        script = script.replace(ARMY_PERIOD, ARMY_PERIOD.replace("0.5,", "0.0625,"))
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"S10aa_{variant}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


class Watcher(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"samples": []}
        self.hall: Point2 | None = None
        self.moved: list[int] = []
        self.killed = False
        self.before: set[int] = set()
        self.next_t = SAMPLE_S + OFFSET

    def mates(self) -> list[Any]:
        # by the proto's type: the map's signal critter is not in UnitTypeId (type_id raises)
        scv = UnitTypeId.SCV.value
        return [u for u in self.all_units if u.alliance == ALLY and u._proto.unit_type == scv]

    async def on_step(self, iteration: int) -> None:
        t = float(self.time)
        if self.hall is None:
            cc = UnitTypeId.COMMANDCENTER.value
            halls = [u for u in self.all_units if u.alliance == ALLY and u._proto.unit_type == cc]
            if not halls:
                return
            self.hall = halls[0].position
            self.log["hall"] = [round(self.hall.x, 1), round(self.hall.y, 1)]
            self.log["our_hall"] = [
                round(self.start_location.x, 1),
                round(self.start_location.y, 1),
            ]
            self.log["enemy_starts"] = [
                [round(p.x, 1), round(p.y, 1)] for p in self.enemy_start_locations
            ]
        if t >= MOVE_AT_S + OFFSET and not self.moved:
            spot = self.hall.towards(self.game_info.map_center, MOVE_OFF)
            for scv in sorted(self.mates(), key=lambda u: u.tag)[:3]:
                scv.move(spot)
                self.moved.append(scv.tag)
            self.log["moved_to"] = [round(spot.x, 1), round(spot.y, 1)]
            # new SCVs of player 2 (debug: its own, S11b), idle where they appear: the far-sent
            # SCVs of Steven's game were all trained mid-game, none of the 12 it starts with
            await self.client.debug_create_unit([[UnitTypeId.SCV, NEW_SCVS, spot, 2]])
            self.before = {u.tag for u in self.mates()}
        if KILL and t >= KILL_AT_S + OFFSET and not self.killed:
            fields = [f for f in self.mineral_field if f.distance_to(self.hall) <= FIELD_NEAR]
            await self.client.debug_kill_unit([f.tag for f in fields])
            self.killed = True
            self.log["fields_removed"] = len(fields)
        if t >= self.next_t:
            self.next_t += SAMPLE_S
            if self.before and "new" not in self.log:
                new = [u.tag for u in self.mates() if u.tag not in self.before]
                if new:
                    self.log["new"] = new
            self.log["samples"].append(
                {
                    "t": round(t, 1),
                    "fields": [
                        f.mineral_contents
                        for f in self.mineral_field
                        if f.distance_to(self.hall) <= FIELD_NEAR
                    ],
                    "scvs": {
                        str(u.tag): [round(u.position.x, 1), round(u.position.y, 1)]
                        for u in self.mates()
                    },
                }
            )


def judge(game: dict[str, Any]) -> None:
    hall = game.get("hall")
    samples = game.get("samples") or []
    if not hall or not samples:
        return
    moved = [str(t) for t in game.get("moved", [])]
    at15 = min(samples, key=lambda s: abs(s["t"] - 15.0 - OFFSET))
    game["moved_at_15s"] = {
        t: round(math.dist(at15["scvs"][t], hall), 1) for t in moved if t in at15["scvs"]
    }
    last = samples[-1]
    dist = {t: math.dist(p, hall) for t, p in last["scvs"].items()}
    game["new_at_end"] = {
        str(t): round(dist[str(t)], 1) for t in game.get("new", []) if str(t) in dist
    }
    far = [t for t, d in dist.items() if d > FAR]
    starts = game.get("enemy_starts") or []
    heading: dict[str, int] = {}
    for t in far:
        p = last["scvs"][t]
        s = min(starts, key=lambda s: math.dist(s, p), default=None)
        if s is not None:
            heading[str(s)] = heading.get(str(s), 0) + 1
    game["end"] = {
        "t": last["t"],
        "scvs": len(dist),
        "far": len(far),
        "farthest": round(max(dist.values(), default=0.0), 1),
        "far_ones_nearest_start": heading,
        "most_far": max(
            sum(1 for p in s["scvs"].values() if math.dist(p, hall) > FAR) for s in samples
        ),
    }


async def play(server: Any, variant: str) -> dict[str, Any]:
    bot = Watcher()
    players = [
        Bot(Race.Protoss, bot, name="us"),
        Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro),  # the teammate's slot
        *[Computer(Race.Random, Difficulty.Medium, AIBuild.Macro) for _ in range(4)],
    ]
    game: dict[str, Any] = {"variant": variant, "seed": SEED, "offset_s": OFFSET, "kill": KILL}
    t0 = time.monotonic()
    try:
        await server.ping()
        client = await _setup_host_game(server, maps.get(f"S10aa_{variant}"), players, False, SEED)
        await _play_game(players[0], client, False, None, round(GAME_S + OFFSET))
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"
    game.update(bot.log)
    game["moved"] = bot.moved
    game["wall_s"] = round(time.monotonic() - t0, 1)
    judge(game)
    return game


async def run(variants: list[str]) -> dict[str, Any]:
    log: dict[str, Any] = {"map": SOURCE, "games": []}
    start = time.monotonic()
    async with SC2Process(fullscreen=False) as server:
        for variant in variants:
            spent = time.monotonic() - start
            if log["games"] and spent + log["games"][-1]["wall_s"] > WALL_S:
                log["skipped"] = variant
                break
            game = await play(server, variant)
            print(
                json.dumps(
                    {
                        k: game.get(k)
                        for k in ("variant", "moved_at_15s", "new_at_end", "end", "error")
                    }
                ),
                flush=True,
            )
            log["games"].append(game)
    log["wall_s"] = round(time.monotonic() - start, 1)
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require(SOURCE)
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10aa-mate-town-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    variants = [a for a in sys.argv[1:] if a not in ("late", "kill")] or list(VARIANTS)
    made = [make_map(maps_dir, v) for v in variants]
    log: dict[str, Any] = {}
    try:
        with game_lock(exclusive=False, label="s10aa mate town (2v4)"):
            log = asyncio.run(run(variants))
    except Exception as e:
        log["error"] = f"{type(e).__name__}: {e}"
    finally:
        for path in made:
            path.unlink(missing_ok=True)
        spikes = maps_dir / "Spikes"
        if spikes.is_dir() and not any(spikes.iterdir()):
            spikes.rmdir()
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10aa] wall={log.get('wall_s')}s {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
