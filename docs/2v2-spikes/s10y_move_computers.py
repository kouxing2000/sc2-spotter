"""Spike S10y (2v3 and 2v4 with the teammate, 2026-12-16): can the map script move a Computer
to the far side of the map, if its AI is also told where its new main is?

Steven played 2v4 on Slowdive_2v4 (runs/20261216-134841, SC2 seed 12) and found the starts
unfair: we and the Computers were mixed up. Seed 12 is in the seed table (deviation 334): one
Computer on our side, at the far end (201.5, 74.5; 40.7 from the teammate's main, 53 from
ours). His third at (180, 92) was next to it and was attacked at 6:20. He finds even one
Computer on our side unfair.

S10s moved a Computer's starting units (UnitSetPosition) and its AI kept building at its old
start: the melee AI's town is declared from PlayerStartLocation in AIMeleeStart (BaseAI.galaxy:
AIDeclareTown(player, c_townOne, PlayerStartLocation(player)); AISetMainTown; AIHarvest; the
waves' gather points from c_townMain), and no native sets a start location. But AIDeclareTown,
AISetMainTown, AIHarvest and the wave natives are natives in AI.galaxy, which natives.galaxy
includes: a map script can call them (our teammate maps call AIStart). This spike does after
MeleeInitAI, for each moved Computer, what AIMeleeStart did, with the new start (now, at 0.5
and at 2 game seconds, in case the AI thread starts later).

The variant of Maps/Teams/Slowdive_2v4 (written to Maps/Spikes/, removed after): before our team
is placed, the side (of the map's two, four starts each) with fewer Computers (a tie: player 1's
side) is ours; each Computer on it is moved to a start on the other side that no Computer has,
an empty one first. Our team then goes to the free pair as before (deviation 330), the
Computers' new starts counted.

One SC2 process, two games of GAME_S game seconds, SC2 seeds whose set-race starts are known
(S10u runs/spikes/s10u-seeds-20261215-224944: two Computers on each side), races chosen so that
a Zerg, a Terran and a Protoss are moved. We are player 1 and only watch (the whole map shown);
player 2 is a Computer as in S10u. Every 30 s per player: town halls, workers, buildings, how
far its buildings are from its first town hall, army units.
  PASS: every Computer on the side away from us; every moved Computer plays like an unmoved one
  (its buildings near its new town hall, 20 or more workers at 3:00, it expands near it).
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10y_move_computers.py
  [town] [late]  (instead: seed 3 once per variant; "town": only AIDeclareTown and AISetMainTown,
  right after MeleeInitAI; "late": the same once, at 0.5 game seconds)
Evidence: runs/spikes/s10y-move-computers-<time>/result.json.

Result: FAIL, a Computer cannot be moved. The script itself works: in all four games every
Computer ended on the side away from us (193.8 from our main, 197.2 from the teammate's) and our
team on the other. But each moved Computer stopped playing, the unmoved ones on the same map
did not:
  runs/spikes/s10y-move-computers-20261216-140843 (full; 200 game s): seed 1, moved Zerg and
    Protoss: 17 and 12 workers, 0 buildings (unmoved: 16-20 workers, 6-8 buildings, 3-6 army);
    the Zerg's second hatchery went to a main next to its old start. Seed 3, moved Terran and
    Protoss: 12 workers each, 0 buildings, 0 army (unmoved: 22, 10-11 buildings).
  -141414 (town, late; seed 3): the same, moved Terran and Protoss 12 workers, 0 buildings.
Without the AI calls (S10s) a moved Computer builds at its old start; with any of them it does
nothing. The melee AI's town is not something a map script can move.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import AIBuild, Difficulty, Race
from sc2.main import _play_game, _setup_host_game
from sc2.player import Bot, Computer
from sc2.sc2process import SC2Process

SOURCE = "Slowdive_2v4"
VARIANT = "Slowdive_2v4_s10y"
GAME_S = 200
WALL_S = 225.0
TOWNHALLS = {"NEXUS", "COMMANDCENTER", "ORBITALCOMMAND", "HATCHERY", "LAIR"}
WORKERS = {"PROBE", "SCV", "DRONE"}
SKIP = {"LARVA", "EGG", "OVERLORD", "MULE"}
# seed, the Computers' races (players 3-6), their SC2 starts (S10u, set races)
GAMES = [
    (
        1,
        (Race.Zerg, Race.Zerg, Race.Protoss, Race.Terran),
        {3: (63.5, 210.5), 4: (184.5, 37.5), 5: (84.5, 210.5), 6: (201.5, 74.5)},
    ),
    (
        3,
        (Race.Terran, Race.Protoss, Race.Terran, Race.Protoss),
        {3: (45.5, 195.5), 4: (202.5, 52.5), 5: (184.5, 37.5), 6: (63.5, 210.5)},
    ),
]


def two_sides(starts: list[tuple[float, float]]) -> list[int]:
    """Each start's side (0 or 1): nearer the one or the other of the two farthest starts."""
    a, b = max(((p, q) for p in starts for q in starts), key=lambda pq: math.dist(pq[0], pq[1]))
    return [0 if math.dist(s, a) <= math.dist(s, b) else 1 for s in starts]


def computer_funcs(starts: list[tuple[float, float]], variant: str = "full") -> list[str]:
    n = len(starts)
    side = two_sides(starts)
    out = [
        "// the Computers on the side away from ours (spike S10y)",
        "bool[16] gv_CopilotMoved;",
        "point[16] gv_CopilotTown;",
        "",
        "point gf_CopilotStartOf (int p) {",
        "    if (gv_CopilotMoved[p]) {",
        "        return gv_CopilotTown[p];",
        "    }",
        "    return PlayerStartLocation(p);",
        "}",
        "",
        "void gf_CopilotPlaceComputers () {",
        f"    point[{n}] s;",
        f"    int[{n}] side;",
        f"    int[{n}] who;",
        f"    bool[{n}] taken;",
        "    int[2] count;",
        "    int i;",
        "    int j;",
        "    int p;",
        "    int bj;",
        "    int ours;",
        "    unitgroup g;",
    ]
    out += [f"    s[{i}] = Point({x:.1f}, {y:.1f});" for i, (x, y) in enumerate(starts)]
    out += [f"    side[{i}] = {side[i]};" for i in range(n)]
    out += [
        "    ours = -1;",
        "    i = 0;",
        f"    while (i < {n}) {{",
        "        who[i] = 0;",
        "        taken[i] = false;",
        "        p = 1;",
        "        while (p <= 15) {",
        "            if (PlayerStatus(p) == c_playerStatusActive && "
        "DistanceBetweenPoints(PlayerStartLocation(p), s[i]) < 2.0) {",
        "                who[i] = p;",
        "            }",
        "            p = p + 1;",
        "        }",
        "        if (who[i] >= 3) {",
        "            count[side[i]] = count[side[i]] + 1;",
        "        }",
        "        if (who[i] == 1) {",
        "            ours = side[i];",
        "        }",
        "        i = i + 1;",
        "    }",
        "    if (count[0] < count[1]) {",
        "        ours = 0;",
        "    }",
        "    if (count[1] < count[0]) {",
        "        ours = 1;",
        "    }",
        "    if (ours < 0) {",
        "        return;",
        "    }",
        "    i = 0;",
        f"    while (i < {n}) {{",
        "        if (side[i] == ours && who[i] >= 3) {",
        "            bj = -1;",
        "            j = 0;",
        f"            while (j < {n}) {{",
        "                if (side[j] != ours && who[j] < 3 && !taken[j]) {",
        "                    if (bj < 0) {",
        "                        bj = j;",
        "                    } else if (who[j] == 0 && who[bj] != 0) {",
        "                        bj = j;",
        "                    }",
        "                }",
        "                j = j + 1;",
        "            }",
        "            if (bj >= 0) {",
        "                taken[bj] = true;",
        "                p = who[i];",
        "                g = UnitGroup(null, p, RegionEntireMap(), UnitFilter(0, 0, 0, 0), 0);",
        "                gf_CopilotMoveGroup(g, s[i], s[bj]);",
        "                gv_CopilotMoved[p] = true;",
        "                gv_CopilotTown[p] = s[bj];",
        "            }",
        "        }",
        "        i = i + 1;",
        "    }",
        "}",
        "",
        "// what AIMeleeStart (BaseAI.galaxy) did with PlayerStartLocation, with the new start",
        "void gf_CopilotRetownOne (int p) {",
        "    point d;",
        "    point o;",
        "    wavetarget tgd;",
        "    wavetarget tgo;",
        "    AIDeclareTown(p, c_townOne, gv_CopilotTown[p]);",
        "    AISetMainTown(p, c_townOne);",
    ]
    if variant != "full":
        out += ["}", ""]
    else:
        out += [
            "    AIHarvest(p, c_townOne);",
            "    d = AIWaveTargetGatherDPoint(p, c_townMain);",
            "    o = AIWaveTargetGatherOPoint(p, c_townMain);",
            "    tgd = AIWaveTargetGatherD(p, c_townMain);",
            "    tgo = AIWaveTargetGatherMelee(p);",
        ]
    for wave, point, target in (
        ()
        if variant != "full"
        else (
            ("c_waveMain", "o", "tgo"),
            ("c_waveAttack", "o", "tgo"),
            ("c_waveDivert1", "o", "tgo"),
            ("c_waveDivert2", "o", "tgo"),
            ("c_waveClearObs", "o", "tgo"),
            ("c_waveHome", "d", "tgd"),
            ("c_waveDefend", "d", "tgd"),
        )
    ):
        out += [
            f"    AIWaveSet(p, {wave}, AIWaveCreate(AIWaveInfoCreate(), p, {point}));",
            f"    AIWaveSetType(AIWaveGet(p, {wave}), c_waveStateIdle, {target});",
        ]
    if variant == "full":
        out += [
            "    AITransportSetReturn(p, d);",
            "}",
            "",
        ]
    out += [
        "void gf_CopilotRetown () {",
        "    int p;",
        "    p = 3;",
        "    while (p <= 15) {",
        "        if (gv_CopilotMoved[p]) {",
        "            gf_CopilotRetownOne(p);",
        "        }",
        "        p = p + 1;",
        "    }",
        "}",
        "",
        "bool gt_CopilotRetown_Func (bool testConds, bool runActions) {",
        "    gf_CopilotRetown();",
        "    return true;",
        "}",
        "",
        "void gt_CopilotRetown_Init () {",
        "    trigger t;",
        *(["    gf_CopilotRetown();"] if variant != "late" else []),
        '    t = TriggerCreate("gt_CopilotRetown_Func");',
        *(["    TriggerAddEventTimeElapsed(t, 0.5, c_timeGame);"] if variant != "town" else []),
        *(["    TriggerAddEventTimeElapsed(t, 2.0, c_timeGame);"] if variant == "full" else []),
        "}",
        "",
    ]
    return out


def make_map(
    maps_dir: Path, variant: str = "full"
) -> tuple[Path, list[tuple[float, float]], list[int]]:
    from copilot import mpq

    source = maps_dir / "Teams" / f"{SOURCE}.SC2Map"
    files = mpq.read_all(source)
    script = files["MapScript.galaxy"].decode("utf-8")
    nl = "\r\n" if "\r\n" in script else "\n"
    starts = [
        (float(x), float(y))
        for _, x, y in re.findall(r"s\[(\d+)\] = Point\(([\d.]+), ([\d.]+)\);", script)
    ]
    place_def = "void gf_CopilotPlaceTeam () {"
    place_call = "    gf_CopilotPlaceTeam();"
    stale = "DistanceBetweenPoints(PlayerStartLocation(p), s[i])"
    ai = "    MeleeInitAI();"
    for anchor in (place_def, place_call, stale, ai):
        assert script.count(anchor) == 1, anchor
    script = script.replace(place_def, nl.join(computer_funcs(starts, variant)) + nl + place_def)
    script = script.replace(stale, "DistanceBetweenPoints(gf_CopilotStartOf(p), s[i])")
    script = script.replace(place_call, f"    gf_CopilotPlaceComputers();{nl}{place_call}")
    script = script.replace(ai, f"{ai}{nl}    gt_CopilotRetown_Init();")
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / f"{VARIANT}_{variant}.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target, starts, two_sides(starts)


def _name(u: Any) -> str | None:
    try:
        return str(u.type_id.name)
    except ValueError:  # a type burnysc2 does not know (2009 on Slowdive)
        return None


class Watcher(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"looks": [], "first": {}}
        self.next_t = 2.0

    async def on_start(self) -> None:
        await self.client.debug_show_map()

    async def on_step(self, iteration: int) -> None:
        t = float(self.time)
        if t < self.next_t:
            return
        self.next_t = 30.0 if t < 30.0 else t + 30.0
        look: dict[str, Any] = {"t": round(t)}
        by_owner: dict[int, list[Any]] = {}
        for u in self.all_units:
            if u.owner_id in range(1, 16):
                by_owner.setdefault(u.owner_id, []).append(u)
        for owner, units in sorted(by_owner.items()):
            named = [(n, u) for u in units if (n := _name(u)) is not None]
            halls = [u for n, u in named if n in TOWNHALLS]
            if str(owner) not in self.log["first"] and halls:
                h = halls[0].position
                self.log["first"][str(owner)] = (round(h.x, 1), round(h.y, 1))
            first = self.log["first"].get(str(owner))
            buildings = [u for n, u in named if u.is_structure and n not in TOWNHALLS]
            dists = (
                sorted(round(b.position.distance_to(first), 1) for b in buildings) if first else []
            )
            look[str(owner)] = {
                "halls": [(round(h.position.x, 1), round(h.position.y, 1)) for h in halls],
                "workers": sum(1 for n, _ in named if n in WORKERS),
                "buildings": len(buildings),
                "far_from_hall": dists[-1] if dists else None,
                "over_25": sum(1 for d in dists if d > 25.0),
                "army": sum(
                    1 for n, u in named if not u.is_structure and n not in WORKERS and n not in SKIP
                ),
            }
        self.log["looks"].append(look)


def judge(game: dict[str, Any], sides: dict[tuple[float, float], int]) -> None:
    first = {int(k): tuple(v) for k, v in game.get("first", {}).items()}
    if 1 not in first or not game.get("looks"):
        game["pass"] = False
        return
    side = {p: sides.get(h) for p, h in first.items()}
    ours = side[1]
    computers = [p for p in first if p >= 3]
    game["computer_sides_ok"] = all(side[p] is not None and side[p] != ours for p in computers)
    game["teammate_side_ok"] = side.get(2) == ours
    game["nearest_to_us"] = round(min(math.dist(first[1], first[p]) for p in computers), 1)
    if 2 in first:
        game["nearest_to_ally"] = round(min(math.dist(first[2], first[p]) for p in computers), 1)
    start = game["sc2_starts"]
    game["moved"] = [p for p in computers if math.dist(first[p], start[str(p)]) > 2.0]
    last = game["looks"][-1]
    rows = {}
    for p in computers:
        row = last.get(str(p), {})
        rows[p] = {
            "moved": p in game["moved"],
            "workers": row.get("workers"),
            "halls": row.get("halls"),
            "buildings": row.get("buildings"),
            "over_25": row.get("over_25"),
            "army": row.get("army"),
        }
    game["computers_at_end"] = rows
    plays = all(
        (r["workers"] or 0) >= 18 and (r["buildings"] or 0) >= 3 and (r["over_25"] or 0) <= 1
        for r in rows.values()
    )
    game["pass"] = game["computer_sides_ok"] and game["teammate_side_ok"] and plays


async def play(
    server: Any, seed: int, races: tuple[Race, ...], starts: dict[int, Any], variant: str
) -> dict[str, Any]:
    bot = Watcher()
    players = [
        Bot(Race.Protoss, bot, name="us"),
        Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro),  # the teammate's slot
        *[Computer(r, Difficulty.Medium, AIBuild.Macro) for r in races],
    ]
    game: dict[str, Any] = {
        "seed": seed,
        "variant": variant,
        "races": {str(p): r.name for p, r in zip(range(3, 7), races, strict=True)},
        "sc2_starts": {str(p): s for p, s in starts.items()},
    }
    t0 = time.monotonic()
    try:
        await server.ping()
        client = await _setup_host_game(
            server, maps.get(f"{VARIANT}_{variant}"), players, False, seed
        )
        await _play_game(players[0], client, False, None, GAME_S)
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"
    game.update(bot.log)
    game["wall_s"] = round(time.monotonic() - t0, 1)
    return game


async def run(sides: dict[tuple[float, float], int], plan: list[tuple[str, int]]) -> dict[str, Any]:
    log: dict[str, Any] = {"map": VARIANT, "games": []}
    start = time.monotonic()
    known = {seed: (races, starts) for seed, races, starts in GAMES}
    async with SC2Process() as server:
        for variant, seed in plan:
            races, starts = known[seed]
            spent = time.monotonic() - start
            if log["games"] and spent + log["games"][-1]["wall_s"] > WALL_S:
                log["skipped"] = seed
                break
            game = await play(server, seed, races, starts, variant)
            judge(game, sides)
            print(
                json.dumps(
                    {
                        k: game.get(k)
                        for k in (
                            "seed",
                            "variant",
                            "pass",
                            "moved",
                            "computer_sides_ok",
                            "teammate_side_ok",
                            "nearest_to_us",
                            "nearest_to_ally",
                            "computers_at_end",
                            "wall_s",
                            "error",
                        )
                    }
                ),
                flush=True,
            )
            log["games"].append(game)
    log["wall_s"] = round(time.monotonic() - start, 1)
    log["pass"] = bool(log["games"]) and all(g.get("pass") for g in log["games"])
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require(SOURCE)
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10y-move-computers-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    # default: the first run (full, seeds 1 and 3); "town" / "late": seed 3 with each
    plan = [(v, 3) for v in sys.argv[1:]] or [("full", 1), ("full", 3)]
    made = [make_map(maps_dir, v) for v in sorted({v for v, _ in plan})]
    _, starts, side = made[0]
    sides = {s: k for s, k in zip(starts, side, strict=True)}
    log: dict[str, Any] = {}
    try:
        with game_lock(exclusive=False, label="s10y move computers (2v4)"):
            log = asyncio.run(run(sides, plan))
    except Exception as e:
        log["error"] = f"{type(e).__name__}: {e}"
    finally:
        for path, _, _ in made:
            path.unlink(missing_ok=True)
        spikes = maps_dir / "Spikes"
        if spikes.is_dir() and not any(spikes.iterdir()):
            spikes.rmdir()
    log["starts"] = starts
    log["sides"] = side
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10y] pass={log.get('pass')} wall={log.get('wall_s')}s {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
