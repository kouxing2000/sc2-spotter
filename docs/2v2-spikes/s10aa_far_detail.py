"""Spike S10aa, the detail: in Steven's 2v4 of 2026-12-16 (runs/20261216-194747), how did the
teammate's SCVs come to mine the far main's fields (s10aa_far_mining.py: from 16:40 on)?

The replay observed as player 2 (its units come with their orders), every game second from
FROM_S to TO_S: each town hall of player 2 with its rally targets (point, and the unit it names),
each SCV with its orders (ability, target unit and where it is), its position and whether it
carries minerals, and the mineral fields within 12 of each town hall.

Run from the worktree:
  .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10aa_far_detail.py RUN_DIR OUT.jsonl [FROM_S TO_S]
Evidence: OUT.jsonl, a line a second. The replay runs from the start (about 70 game loops a
second on Steven's Windows machine: some 5 minutes to 16:00).
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
from pathlib import Path
from typing import Any

from sc2.bot_ai import BotAI

sys.path.insert(0, str(Path(__file__).parent))
from s10aa_far_mining import FAR, WORKERS
from s10y_sim_starts import HALLS, Seen, host, wait_for_lock

PLAYER = 2
FROM_S, TO_S = 950.0, 1130.0
BIG_STEP = 2240  # loops a step until FROM_S
CARRY = {271, 272, 273, 274, 275, 276}  # BuffId CARRYMINERALFIELDMINERALS and the rest (burnysc2)


class Detail(BotAI):
    def __init__(self, log: Any, start: float, end: float) -> None:
        super().__init__()
        self.log = log
        self.player = PLAYER  # host() observes this player
        self.start_loop = round(start * 22.4)
        self.end_loop = round(end * 22.4)

    def _prepare_start(  # type: ignore[no-untyped-def]
        self, client, player_id, game_info, game_data, realtime=False, base_build=-1
    ):
        super()._prepare_start(
            client, PLAYER, game_info, game_data, realtime=realtime, base_build=base_build
        )

    async def on_start(self) -> None:
        self.client.game_step = min(BIG_STEP, self.start_loop)

    async def on_step(self, iteration: int) -> None:
        loop = self.state.game_loop
        if loop < self.start_loop:
            self.client.game_step = max(1, min(BIG_STEP, self.start_loop - loop))
            return
        self.client.game_step = 22
        units = self.state.observation_raw.units
        by_tag = {u.tag: u for u in units}

        def at(tag: int) -> list[float] | None:
            u = by_tag.get(tag)
            return None if u is None else [round(u.pos.x, 1), round(u.pos.y, 1)]

        halls = [u for u in units if u.owner == PLAYER and u.unit_type in HALLS]
        hall_at = [(h.pos.x, h.pos.y) for h in halls]
        row: dict[str, Any] = {
            "t": round(loop / 22.4, 1),
            "halls": [
                {
                    "tag": h.tag,
                    "at": [round(h.pos.x, 1), round(h.pos.y, 1)],
                    "rally": [
                        {
                            "point": [round(r.point.x, 1), round(r.point.y, 1)],
                            "tag": r.tag,
                            "unit_at": at(r.tag) if r.tag else None,
                        }
                        for r in h.rally_targets
                    ],
                    "fields": sorted(
                        u.mineral_contents
                        for u in units
                        if u.mineral_contents > 0 and math.dist((u.pos.x, u.pos.y), hall_at[i]) < 12
                    ),
                    "orders": [o.ability_id for o in h.orders],
                }
                for i, h in enumerate(halls)
            ],
            "scvs": [],
        }
        for u in units:
            if u.owner != PLAYER or u.unit_type not in WORKERS:
                continue
            orders = []
            for o in u.orders:
                target = at(o.target_unit_tag) if o.target_unit_tag else None
                hall_dist = (
                    round(min(math.dist(target, h) for h in hall_at), 1)
                    if target and hall_at
                    else None
                )
                orders.append(
                    {
                        "ability": o.ability_id,
                        "target": target,
                        "point": [
                            round(o.target_world_space_pos.x, 1),
                            round(o.target_world_space_pos.y, 1),
                        ]
                        if o.HasField("target_world_space_pos")
                        else None,
                        "hall_dist": hall_dist,
                        "far": hall_dist is not None and hall_dist > FAR,
                    }
                )
            row["scvs"].append(
                {
                    "tag": u.tag,
                    "at": [round(u.pos.x, 1), round(u.pos.y, 1)],
                    "carry": any(b in CARRY for b in u.buff_ids),
                    "orders": orders,
                }
            )
        self.log.write(json.dumps(row) + "\n")
        self.log.flush()
        if loop >= self.end_loop:
            raise Seen


def main() -> None:
    run = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2])
    start, end = (float(sys.argv[3]), float(sys.argv[4])) if len(sys.argv) > 4 else (FROM_S, TO_S)
    with out.open("w", encoding="utf-8") as log:
        ai = Detail(log, start, end)
        lock = wait_for_lock("s10aa far detail (replay)")
        try:
            print("replay:", asyncio.run(host(run / "replay.SC2Replay", ai)))
        finally:
            lock.__exit__(None, None, None)


if __name__ == "__main__":
    main()
