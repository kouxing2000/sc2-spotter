"""Deviation 349 check (2026-12-16): a 2v3 or 2v4 simtest on a map with every start location on
the far side (copilot.team_maps.far_side_starts): where every player started, and whether the
Computers that started at a far expansion build as the others do.

As s10y_sim_starts.py: the run's replay is played twice, observed as player 1 (us and the
teammate share vision) and as player 3 (the Computers share vision). At about 10 game seconds
each player's first town hall (its start); at LATE_S its workers, structures and town halls.
From the run's events: the copilot's enemy starts and enemy_main (plan_targets).

Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10z_sim_starts.py RUN_DIR
Evidence: RUN_DIR/starts.json. Two SC2 processes, about a minute; waits for the game lock.
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from pathlib import Path
from typing import Any

from sc2.bot_ai import BotAI
from sc2.data import Attribute

sys.path.insert(0, str(Path(__file__).parent))
from s10y_sim_starts import HALLS, Seen, host, wait_for_lock

from copilot.team_maps import FAR_EXTRA_STARTS

START_LOOP = 224  # about 10 game seconds: every player's first town hall stands
LATE_S = 170.0  # a 3-minute simtest's replay ends at 180 s
WORKERS = {45, 84, 104, 116, 268}  # SCV, PROBE, DRONE, DRONEBURROWED, MULE (burnysc2 values)
FAR = 80.0  # across the map is 150 or more on Slowdive; one side 21-53
EXTRAS = [list(p) for p in FAR_EXTRA_STARTS["Slowdive"]]
RACES = {59: "protoss", 18: "terran", 86: "zerg"}  # NEXUS, COMMANDCENTER, HATCHERY


class Observer(BotAI):
    def __init__(self, player: int) -> None:
        super().__init__()
        self.player = player
        self.halls: dict[int, list[float]] = {}
        self.races: dict[int, str] = {}
        self.late: dict[int, dict[str, int]] = {}

    def _prepare_start(  # type: ignore[no-untyped-def]
        self, client, player_id, game_info, game_data, realtime=False, base_build=-1
    ):
        super()._prepare_start(
            client, self.player, game_info, game_data, realtime=realtime, base_build=base_build
        )

    async def on_start(self) -> None:
        self.client.game_step = 16

    async def on_step(self, iteration: int) -> None:
        loop = self.state.game_loop
        units = self.state.observation_raw.units
        if loop >= START_LOOP and not self.halls:
            for u in units:
                if u.unit_type in HALLS and u.owner not in self.halls:
                    self.halls[u.owner] = [u.pos.x, u.pos.y]
                    self.races[u.owner] = RACES.get(u.unit_type, "?")
        if loop >= LATE_S * 22.4:
            for u in units:
                if not 1 <= u.owner <= 8 or u.build_progress < 1.0:
                    continue
                row = self.late.setdefault(u.owner, {"workers": 0, "structures": 0, "halls": 0})
                data = self.game_data.units.get(u.unit_type)
                row["workers"] += u.unit_type in WORKERS
                row["structures"] += bool(data and Attribute.Structure in data.attributes)
                row["halls"] += u.unit_type in HALLS
            raise Seen


def main() -> None:
    run = Path(sys.argv[1]).resolve()
    t0 = time.monotonic()
    halls: dict[int, list[float]] = {}
    races: dict[int, str] = {}
    late: dict[int, dict[str, int]] = {}
    ends = []
    for player in (1, 3):
        ai = Observer(player)
        lock = wait_for_lock("s10z sim starts (2v3, 2v4 replay)")
        try:
            ends.append(asyncio.run(host(run / "replay.SC2Replay", ai)))
        finally:
            lock.__exit__(None, None, None)
        team = (1, 2) if player == 1 else range(3, 9)  # what each side sees of its own team
        halls.update({p: h for p, h in ai.halls.items() if p in team})
        races.update({p: r for p, r in ai.races.items() if p in team})
        late.update({p: r for p, r in ai.late.items() if p in team})
    targets: dict[str, list[float]] = {}
    for line in (run / "events.jsonl").read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("kind") == "plan_targets":
            targets = event["points"]
            break
    us, ally = halls.get(1), halls.get(2)
    computers: dict[int, dict[str, Any]] = {}
    for pid, at in sorted(halls.items()):
        if pid > 2 and us and ally:
            computers[pid] = {
                "at": at,
                "race": races.get(pid),
                "start": "expansion" if at in EXTRAS else "main",
                "from_us": round(math.dist(at, us), 1),
                "from_ally": round(math.dist(at, ally), 1),
                "late": late.get(pid),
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
        "ours_late": {p: late.get(p) for p in (1, 2)},
        "computers": computers,
        "nearest": nearest,
        "all_across": nearest is not None and nearest > FAR,
        "copilot_enemy_starts_from_us": enemy_far,
        "copilot_enemy_starts_all_across": bool(enemy_far) and min(enemy_far.values()) > FAR,
    }
    (run / "starts.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
