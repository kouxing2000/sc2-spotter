"""Spike S10ad (2026-12-17): a team map pinned fresh at each launch (deviation 359), from the
run folder; its replay; pins against MapInfo's start groups.

Steven chose "Fresh each launch": at each launch the copilot draws every player's start
location and writes the team map with those pins (spike S10ac). Open before building it:
  1. Does RequestCreateGame take an absolute map path outside Maps/ (the run folder)? burnysc2
     passes one through (sc2/maps.py: "Using absolute path").
  2. Does the replay of such a game open (RequestStartReplay), and does it still once the map
     file is gone? replay.details' strings show where it looks for the map.
  3. The 12 ladder maps with start groups in MapInfo (S10z: Concord's 1v1 used only its group
     starts; six players were dealt over all eight): do pins override them? Pins that break the
     groups on purpose (MIXED: an enemy on our side, an ally across).
  4. How long the launch copy takes (copilot.start_pins.launch_copy).

Games, one SC2 process, 3 game seconds each, us (player 1, Protoss, watching, map revealed) and
Computers (random race, Medium, Macro), the copy in the run folder made from the ladder map plus
the alliances (copilot.team_maps.team_script, nothing moved):
  slowdive   Slowdive 2v4, pins drawn by copilot.start_pins.seat (seed 7); no start groups
  concord    ConcordLE 2v4 (start groups), the drawn pins with players 2 and 3 swapped
  augustine  AugustineFallLE 1v3 (six starts, start groups), player 2 on our side's free start
Then the slowdive replay: opened with its map moved away (expected to fail), then with it back.

Unattended, windowed, at most WALL_S; the slot and Steven checks of S10ac (a person's game, a
fresh play run, an SC2 without a slot: stop).

  <worktree>\\.venv\\Scripts\\python.exe docs\\2v2-spikes\\s10ad_launch_copy.py
Evidence: runs/spikes/s10ad-launch-<time>/ (result.json, the copies, the replays).
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

WT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(WT))
_spec = importlib.util.spec_from_file_location(
    "s10ac", Path(__file__).with_name("s10ac_start_loc.py")
)
assert _spec and _spec.loader
s10ac = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(s10ac)

from s2clientprotocol import sc2api_pb2 as sc_pb  # noqa: E402
from sc2 import maps  # noqa: E402
from sc2.data import AIBuild, Difficulty, Race  # noqa: E402
from sc2.main import _play_game, _setup_host_game  # noqa: E402
from sc2.player import Bot, Computer  # noqa: E402
from sc2.sc2process import SC2Process  # noqa: E402

from copilot import mpq, start_pins, team_maps  # noqa: E402
from copilot.game_lock import GameLockHeld, game_lock  # noqa: E402

WALL_S = 200.0
SEED = 7
GAMES = {
    "slowdive": ("Ladder2026-4v4/Slowdive.SC2Map", "2v4"),
    "concord": ("Ladder2026-4v4/ConcordLE.SC2Map", "2v4"),
    "augustine": ("Ladder2026-3v3/AugustineFallLE.SC2Map", "1v3"),
}


def make(maps_dir: Path, run_dir: Path, key: str) -> dict[str, Any]:
    source, kind = GAMES[key]
    t0 = time.perf_counter()
    files = mpq.read_all(maps_dir / source)
    teams = team_maps.TEAMS[kind]
    starts = start_pins.starts_by_id(files["Objects"])
    pins, side = start_pins.seat(starts, len(teams[0]), len(teams[1]), SEED)
    if key == "concord":
        pins[2], pins[3] = pins[3], pins[2]
    if key == "augustine":
        free = [i for i in side if i not in pins.values()]
        pins[2] = free[0]
    script = team_maps.team_script(files["MapScript.galaxy"].decode("utf-8"), teams, kind)
    files["MapScript.galaxy"] = script.encode("utf-8")
    team = run_dir / "source" / f"{Path(source).stem}_{kind}.SC2Map"
    mpq.write(team, files)
    t1 = time.perf_counter()
    copy = start_pins.launch_copy(team, run_dir, pins)
    t2 = time.perf_counter()
    back = start_pins.read_pins(mpq.read_all(copy)["MapInfo"])
    assert back == pins, (back, pins)
    return {
        "copy": str(copy),
        "players": len(pins),
        "pins": {str(p): [i, list(starts[i])] for p, i in pins.items()},
        "our_side": [list(starts[i]) for i in side],
        "team_map_s": round(t1 - t0, 2),
        "launch_copy_s": round(t2 - t1, 2),
        "copy_bytes": copy.stat().st_size,
    }


async def play(server: Any, run_dir: Path, key: str, made: dict[str, Any]) -> dict[str, Any]:
    bot = s10ac.Watcher(())
    players = [
        Bot(Race.Protoss, bot, name="us"),
        *[
            Computer(Race.Random, Difficulty.Medium, AIBuild.Macro)
            for _ in range(made["players"] - 1)
        ],
    ]
    game: dict[str, Any] = {"key": key}
    replay = run_dir / f"{key}.SC2Replay"
    t0 = time.monotonic()
    try:
        await server.ping()
        client = await _setup_host_game(server, maps.Map(Path(made["copy"])), players, False, SEED)
        game["result"] = str(await _play_game(players[0], client, False, None, 3))
        await client.save_replay(str(replay))
        await client.leave()
    except Exception as e:
        game["error"] = f"{type(e).__name__}: {e}"[:400]
    game.update(bot.looks)
    halls = {int(p): h for p, h in bot.looks.get("halls", {}).items()}
    game["on_pin"] = {
        p: int(p) in halls and math.dist(halls[int(p)], spot) <= s10ac.ON_SPOT
        for p, (_, spot) in made["pins"].items()
    }
    game["all_pinned"] = bool(game["on_pin"]) and all(game["on_pin"].values())
    game["wall_s"] = round(time.monotonic() - t0, 1)
    if replay.exists():
        game["details_strings"] = details_strings(replay)
    shown = {k: game.get(k) for k in ("key", "all_pinned", "error", "wall_s")}
    print(json.dumps(shown, ensure_ascii=True), flush=True)
    return game


def details_strings(replay: Path) -> dict[str, str]:
    top = s10ac.Versioned(s10ac.mpyq.MPQArchive(str(replay)).read_file("replay.details")).val()
    return {str(k): v for k, v in top.items() if isinstance(v, str) and v}


async def open_replay(server: Any, replay: Path) -> dict[str, Any]:
    req = sc_pb.RequestStartReplay(
        replay_path=str(replay),
        observed_player_id=1,
        realtime=False,
        options=sc_pb.InterfaceOptions(raw=True, score=True),
    )
    out: dict[str, Any] = {}
    try:
        res = await server._execute(start_replay=req)
        out["status"] = int(res.status)
        if res.start_replay.HasField("error"):
            out["error"] = f"{res.start_replay.error} {res.start_replay.error_details}"[:300]
            return out
        await server._execute(step=sc_pb.RequestStep(count=44))
        obs = await server._execute(observation=sc_pb.RequestObservation())
        out["game_loop"] = obs.observation.observation.game_loop
        info = await server._execute(game_info=sc_pb.RequestGameInfo())
        out["map_name"] = info.game_info.map_name
        out["local_map_path"] = info.game_info.local_map_path
        out["units"] = len(obs.observation.observation.raw_data.units)
    except Exception as e:
        out["exception"] = f"{type(e).__name__}: {e}"[:300]
    return out


async def run(maps_dir: Path, run_dir: Path, log: dict[str, Any]) -> None:
    start = time.monotonic()
    for key in GAMES:
        log["made"][key] = make(maps_dir, run_dir, key)
    async with SC2Process(fullscreen=False) as server:
        for key in GAMES:
            why = s10ac.steven(ours=1)
            if why:
                log["stopped"] = why
                return
            log["games"].append(await play(server, run_dir, key, log["made"][key]))
            (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
        replay = run_dir / "slowdive.SC2Replay"
        copy = Path(log["made"]["slowdive"]["copy"])
        if replay.exists() and time.monotonic() - start < WALL_S - 40:
            moved = copy.with_name(copy.name + ".moved")
            copy.rename(moved)
            try:
                log["replay_map_gone"] = await open_replay(server, replay)
            finally:
                moved.rename(copy)
        if replay.exists() and time.monotonic() - start < WALL_S - 25:
            log["replay_map_there"] = await open_replay(server, replay)
    log["wall_s"] = round(time.monotonic() - start, 1)


def main() -> int:
    from copilot.preflight import require

    maps_dir = Path(require("Simple64").map_path).parents[1]
    run_dir = WT / "runs" / "spikes" / time.strftime("s10ad-launch-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    log: dict[str, Any] = {"games": [], "made": {}, "seed": SEED}
    waited = 0.0
    while True:
        why = s10ac.steven()
        if why:
            log["stopped"] = why
            break
        if waited > 1500:
            log["stopped"] = "other tests held the game slots for 1500 s"
            break
        try:
            with game_lock(exclusive=False, label="s10ad-launch spike"):
                try:
                    asyncio.run(asyncio.wait_for(run(maps_dir, run_dir, log), WALL_S + 15.0))
                except Exception as e:
                    log["error"] = f"{type(e).__name__}: {e}"[:400]
            break
        except GameLockHeld:
            time.sleep(5.0)
            waited += 5.0
    log["waited_s"] = waited
    (run_dir / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    pinned = {g["key"]: g.get("all_pinned") for g in log["games"]}
    gone, there = log.get("replay_map_gone"), log.get("replay_map_there")
    print(f"[s10ad] pinned={pinned} stopped={log.get('stopped')} wall={log.get('wall_s')}s")
    print(f"[s10ad] replay, map gone: {gone!a}")
    print(f"[s10ad] replay, map there: {there!a}")
    print(f"[s10ad] {run_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
