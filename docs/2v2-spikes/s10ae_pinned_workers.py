"""Spike S10ae (deviation 359, 2026-12-17): on a pinned 2v4, does the army trigger still need to
take the teammate's workers?

S10aa: player 2's campaign AI sends an idle worker it has seen made to mine at its town,
PlayerStartLocation(2), which was across the map once place_funcs had moved player 2; so the
2v3, 2v4 and 3v3-teammate maps' army trigger takes the workers too (WORKERS_SCRIPT, deviation
350). With every start pinned at launch (S10ac) player 2 is not moved: PlayerStartLocation(2) is
its town hall. Guess: the trigger can leave the workers to the AI again, as on a 2v2 map.

S10aa's test (its Watcher and judge, docs/2v2-spikes/s10aa_mate_town.py) on the Slowdive 2v4
team map made now (copilot maps make-team, in the run folder), pinned as a launch pins it
(copilot.start_pins.seat, seed PIN_SEED: players 1 and 2 on one side, 3-6 on the other), seed 1;
we Protoss, player 2 a Terran Medium Macro Computer (the teammate's slot: its campaign AI on, the
copilot's commands off), four random Medium Macro Computers; 100 game seconds:
  1 s   three of player 2's SCVs move 14 cells toward the map center; 4 idle SCVs (debug) there
  16 s  the map's script leaves 25 minerals in each field within 12 of its town hall: its SCVs
        mine them out and go idle
  every 2 s each of its SCVs' position
Variants:
  free   the army trigger of a 2v2 teammate map: every unit of player 2 but its workers
  taken  as the map is made (WORKERS_SCRIPT): the workers too
Per variant: at the end, how many of its SCVs are more than 25 from its town hall, how far the
4 new ones are, and the start nearest the far ones.

Run from the worktree: .venv\\Scripts\\python.exe -X utf8 docs\\2v2-spikes\\s10ae_pinned_workers.py
Evidence: runs/spikes/s10ae-pinned-workers-<time>/result.json. Windowed, about 2 minutes.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.data import AIBuild, Difficulty, Race
from sc2.main import _play_game, _setup_host_game
from sc2.player import Bot, Computer
from sc2.sc2process import SC2Process

HERE = Path(__file__).resolve().parent
SOURCE = "Ladder2026-4v4/Slowdive.SC2Map"
VARIANTS = ("free", "taken")
SEED = 1
PIN_SEED = 1
INIT_FUNC = "bool gt_MeleeInitialization_Func (bool testConds, bool runActions) {"
TAKEN = "        AISetUnitScriptControlled(u, true);"


def _aa() -> Any:
    spec = importlib.util.spec_from_file_location("s10aa", HERE / "s10aa_mate_town.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


AA = _aa()


def make(maps_dir: Path, run_dir: Path, variant: str) -> tuple[Path, dict[int, Any]]:
    from copilot import mpq
    from copilot.start_pins import pinned, seat, starts_by_id
    from copilot.team_maps import WORKER_TYPES, WORKERS_SCRIPT, make_team_map

    made = run_dir / "made" / "Teams" / "Slowdive_2v4.SC2Map"
    if not made.is_file():
        source = run_dir / "made" / "Ladder" / "Slowdive.SC2Map"
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes((maps_dir / SOURCE).read_bytes())
        made = make_team_map(source, "2v4", run_dir / "made")
    files = mpq.read_all(made)
    script = files["MapScript.galaxy"].decode("utf-8")
    nl = "\r\n" if "\r\n" in script else "\n"
    for anchor, n in ((INIT_FUNC, 1), (AA.AI_ANCHOR, 1), (TAKEN, 1), (WORKERS_SCRIPT, 1)):
        assert script.count(anchor) == n, anchor
    funcs = AA.HALL_FUNC + AA.DRAIN_FUNC.replace("FIELD", f"{AA.FIELD_NEAR:.1f}").replace(
        "LEFT", str(AA.DRAIN_LEFT)
    )
    script = script.replace(INIT_FUNC, funcs.replace("\n", nl) + INIT_FUNC)
    drain = (
        '    TriggerAddEventTimeElapsed(TriggerCreate("gt_CopilotDrain_Func"), '
        f"{AA.DRAIN_AT_S:.1f}, c_timeGame);"
    )
    script = script.replace(AA.AI_ANCHOR, nl.join((AA.AI_ANCHOR, drain)))
    if variant == "free":  # the 2v2 trigger (team_maps.bank_funcs(workers=False))
        script = script.replace(WORKERS_SCRIPT + nl, "")
        free = (
            "        if (" + " && ".join(f'kind != "{w}"' for w in WORKER_TYPES) + ") {",
            "            AISetUnitScriptControlled(u, true);",
            "        }",
        )
        script = script.replace(TAKEN, nl.join(free))
    files["MapScript.galaxy"] = script.encode("utf-8")
    starts = starts_by_id(files["Objects"])
    pins, _ = seat(starts, 2, 4, PIN_SEED)
    files["MapInfo"] = pinned(files["MapInfo"], pins)
    target = run_dir / f"Slowdive_2v4_{variant}.SC2Map"
    mpq.write(target, files, level=1)
    return target, {p: starts[i] for p, i in pins.items()}


async def play(server: Any, path: Path, variant: str) -> dict[str, Any]:
    bot = AA.Watcher()
    players = [
        Bot(Race.Protoss, bot, name="us"),
        Computer(Race.Terran, Difficulty.Medium, AIBuild.Macro),  # the teammate's slot
        *[Computer(Race.Random, Difficulty.Medium, AIBuild.Macro) for _ in range(4)],
    ]
    game: dict[str, Any] = {"variant": variant, "seed": SEED}
    t0 = time.monotonic()
    try:
        await server.ping()
        client = await _setup_host_game(server, maps.Map(path), players, False, SEED)
        await _play_game(players[0], client, False, None, round(AA.GAME_S))
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"
    game.update(bot.log)
    game["moved"] = bot.moved
    game["wall_s"] = round(time.monotonic() - t0, 1)
    AA.judge(game)
    return game


async def run(made: dict[str, Path]) -> dict[str, Any]:
    log: dict[str, Any] = {"games": []}
    start = time.monotonic()
    async with SC2Process(fullscreen=False) as server:
        for variant, path in made.items():
            game = await play(server, path, variant)
            shown = {k: game.get(k) for k in ("variant", "new_at_end", "end", "error")}
            print(json.dumps(shown, ensure_ascii=True), flush=True)
            log["games"].append(game)
    log["wall_s"] = round(time.monotonic() - start, 1)
    return log


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock
    from copilot.preflight import require

    report = require("Simple64")
    maps_dir = Path(report.map_path).parents[1]
    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10ae-pinned-workers-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    variants = [a for a in sys.argv[1:] if a in VARIANTS] or list(VARIANTS)
    made: dict[str, Path] = {}
    log: dict[str, Any] = {}
    for v in variants:
        made[v], pins = make(maps_dir, run_dir, v)
        log["pins"] = {str(p): list(s) for p, s in pins.items()}
    try:
        with game_lock(exclusive=False, label="s10ae pinned workers (2v4)"):
            log.update(asyncio.run(run(made)))
    except Exception as e:
        log["error"] = f"{type(e).__name__}: {e}"
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(f"[s10ae] wall={log.get('wall_s')}s {run_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
