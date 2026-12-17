"""Deviation 349 check (2026-12-16): where every player of a 2v4 simtest started.

A simtest plays with the fog on, so its run does not say where the Computers are. This replays
the run's replay twice, records the town halls it sees at about 10 game seconds, and leaves:
observed as player 1 (us and the ally, who shares vision), then as player 3 (the four Computers
share vision too). The fog off (disable_fog) did not show the other team on this map. Per
Computer: its main and how far it is from us (player 1) and the ally (player 2). From the run's
events: the copilot's enemy starts and enemy_main (plan_targets), and how far each is from us:
with a checked seed none should be on our side.

Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10y_sim_starts.py RUN_DIR
Evidence: RUN_DIR/starts.json. Two SC2 processes, about 50 s; waits for the game lock like S11a.
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from pathlib import Path

from s2clientprotocol import sc2api_pb2 as sc_pb
from sc2.bot_ai import BotAI
from sc2.client import Client
from sc2.main import _play_replay, get_replay_version
from sc2.sc2process import SC2Process

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from copilot.game_lock import GameLockHeld, game_lock  # noqa: E402

# UnitTypeId values (burnysc2): NEXUS, COMMANDCENTER, ORBITALCOMMAND, PLANETARYFORTRESS,
# HATCHERY, LAIR, HIVE. Raw units: the map's own units (the teammate's signal critter, type
# 2009) are not in UnitTypeId, and Unit.type_id raises on them
HALLS = {59, 18, 132, 130, 86, 100, 101}
AT_LOOP = 224  # about 10 game seconds: every player's first town hall stands
FAR = 80.0  # S10u, S10y: across the map is 190 or more; our side 21-53


class Seen(Exception):
    pass


class Observer(BotAI):
    def __init__(self, player: int) -> None:
        super().__init__()
        self.player = player
        self.halls: dict[int, list[float]] = {}

    def _prepare_start(
        self, client, player_id, game_info, game_data, realtime=False, base_build=-1
    ):
        super()._prepare_start(
            client, self.player, game_info, game_data, realtime=realtime, base_build=base_build
        )

    async def on_start(self) -> None:
        self.client.game_step = 16

    async def on_step(self, iteration: int) -> None:
        if self.state.game_loop < AT_LOOP:
            return
        for u in self.state.observation_raw.units:
            if u.unit_type in HALLS and u.owner not in self.halls:
                self.halls[u.owner] = [u.pos.x, u.pos.y]
        raise Seen


async def host(replay: Path, ai: Observer) -> str:
    base_build, data_version = get_replay_version(str(replay))
    async with SC2Process(
        fullscreen=False, base_build=base_build, data_hash=data_version
    ) as server:
        ifopts = sc_pb.InterfaceOptions(raw=True, score=False, raw_crop_to_playable_area=False)
        req = sc_pb.RequestStartReplay(
            replay_path=str(replay),
            observed_player_id=ai.player,
            realtime=False,
            disable_fog=True,
            options=ifopts,
        )
        result = await server._execute(start_replay=req)
        assert result.status == 4, result
        try:
            await _play_replay(Client(server._ws), ai, False)
        except Seen:  # burnysc2 logs it and leaves the replay itself
            return "seen"
        except (KeyError, RuntimeError) as e:
            return repr(e)
    return "ended"


def wait_for_lock(label: str, wait_s: float = 600.0):
    deadline = time.monotonic() + wait_s
    while True:
        try:
            lock = game_lock(label=label)
            lock.__enter__()
            return lock
        except GameLockHeld as held:
            if time.monotonic() > deadline:
                raise
            print("waiting for the game lock:", str(held)[:120], flush=True)
            time.sleep(15)


def main() -> None:
    run = Path(sys.argv[1]).resolve()
    t0 = time.monotonic()
    halls: dict[int, list[float]] = {}
    ends = []
    for player in (1, 3):
        ai = Observer(player)
        lock = wait_for_lock("s10y sim starts (2v4 replay)")
        try:
            ends.append(asyncio.run(host(run / "replay.SC2Replay", ai)))
        finally:
            lock.__exit__(None, None, None)
        halls.update(ai.halls)
    targets: dict[str, list[float]] = {}
    for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("kind") == "plan_targets":
            targets = event["points"]
            break
    us, ally = halls.get(1), halls.get(2)
    computers = {}
    for pid, at in sorted(halls.items()):
        if pid > 2 and us and ally:
            computers[pid] = {
                "at": at,
                "from_us": round(math.dist(at, us), 1),
                "from_ally": round(math.dist(at, ally), 1),
            }
    nearest = min((min(c["from_us"], c["from_ally"]) for c in computers.values()), default=None)
    enemy = {k: v for k, v in targets.items() if k.startswith("enemy_start") or k == "enemy_main"}
    enemy_far = {k: round(math.dist(v, us), 1) for k, v in enemy.items()} if us else {}
    result = {
        "run": run.name,
        "replay_ends": ends,
        "wall_s": round(time.monotonic() - t0, 1),
        "us": us,
        "ally": ally,
        "computers": computers,
        "nearest": nearest,
        "all_across": nearest is not None and len(computers) == 4 and nearest > FAR,
        "copilot_enemy_starts_from_us": enemy_far,
        "copilot_enemy_starts_all_across": bool(enemy_far) and min(enemy_far.values()) > FAR,
    }
    (run / "starts.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
