"""Steven's 2v4 of 2026-12-16 (runs/20261216-194747): "有时候还农民又去远程采矿去了". Whose
workers mined far from a town hall of their own, when, and where.

The run's replay is played twice: observed as player 1 (Steven) and as player 2 (the teammate).
Observed as a player, that player's units come with their orders. Every SAMPLE_S game seconds,
for each worker of the observed player: its gather order's target (a mineral field or a gas
building) and how far that target is from the nearest town hall of the same player. A worker
whose target is more than FAR from every town hall of its owner mines far (it walks the field's
distance with every load). Also each town hall and how much its fields have left.

Run from the worktree:
  .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10aa_far_mining.py RUN_DIR OUT.json [PLAYER...]
Evidence: OUT.json, and OUT.json's samples as they come in OUT.jsonl (a replay of a 21-minute
2v4 takes about 7 minutes a player on Steven's Windows machine). Players 1 and 2 by default;
waits for the game lock.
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

sys.path.insert(0, str(Path(__file__).parent))
from s10y_sim_starts import HALLS, Seen, host, wait_for_lock

SAMPLE_S = 10.0
FAR = 15.0  # a base's fields are 6-8 from its town hall, its geysers about 7
# UnitTypeId values (burnysc2)
WORKERS = {45, 84, 104}  # SCV, PROBE, DRONE
GATHER = {295, 298, 1183, 3666}  # HARVEST_GATHER_SCV, _PROBE, _DRONE, HARVEST_GATHER
RETURN = {296, 299, 1184, 3667}  # HARVEST_RETURN_SCV, _PROBE, _DRONE, HARVEST_RETURN
GAS = {20, 61, 88, 1980, 1981, 1982}  # REFINERY, ASSIMILATOR, EXTRACTOR and their rich forms


class Sampler(BotAI):
    def __init__(self, player: int, until_loop: int | None, log: Any = None) -> None:
        super().__init__()
        self.player = player
        self.log = log
        self.until_loop = until_loop
        self.samples: list[dict[str, Any]] = []
        self.next_loop = 0

    def _prepare_start(  # type: ignore[no-untyped-def]
        self, client, player_id, game_info, game_data, realtime=False, base_build=-1
    ):
        super()._prepare_start(
            client, self.player, game_info, game_data, realtime=realtime, base_build=base_build
        )

    async def on_start(self) -> None:
        self.client.game_step = int(SAMPLE_S * 22.4)

    async def on_step(self, iteration: int) -> None:
        loop = self.state.game_loop
        units = self.state.observation_raw.units
        by_tag = {u.tag: u for u in units}
        halls = [u for u in units if u.owner == self.player and u.unit_type in HALLS]
        hall_at = [(h.pos.x, h.pos.y) for h in halls]
        fields = [u for u in units if u.mineral_contents > 0]
        row: dict[str, Any] = {
            "loop": loop,
            "t": round(loop / 22.4, 1),
            "halls": [
                {
                    "at": [round(h.pos.x, 1), round(h.pos.y, 1)],
                    "done": round(h.build_progress, 2),
                    "minerals_left": sum(
                        f.mineral_contents
                        for f in fields
                        if math.dist((f.pos.x, f.pos.y), (h.pos.x, h.pos.y)) < 12
                    ),
                }
                for h in halls
            ],
            "workers": 0,
            "gathering": 0,
            "far": [],
            "no_order": 0,
        }
        for u in units:
            if u.owner != self.player or u.unit_type not in WORKERS:
                continue
            row["workers"] += 1
            if not u.orders:
                row["no_order"] += 1
                continue
            order = u.orders[0]
            if order.ability_id not in GATHER | RETURN:
                continue
            row["gathering"] += 1
            target = by_tag.get(order.target_unit_tag)
            if target is None:
                continue  # a return order names the town hall, or a field out of sight
            at = (target.pos.x, target.pos.y)
            near = min((math.dist(at, h) for h in hall_at), default=999.0)
            if near > FAR and order.ability_id in GATHER:
                row["far"].append(
                    {
                        "tag": u.tag,
                        "worker": [round(u.pos.x, 1), round(u.pos.y, 1)],
                        "target": [round(at[0], 1), round(at[1], 1)],
                        "gas": target.unit_type in GAS,
                        "hall_dist": round(near, 1),
                    }
                )
        self.samples.append(row)
        if self.log is not None:
            self.log.write(json.dumps({"player": self.player, **row}) + "\n")
            self.log.flush()
        if self.until_loop is not None and loop >= self.until_loop:
            raise Seen


def main() -> None:
    run = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2])
    players = [int(a) for a in sys.argv[3:]] or [1, 2]
    t0 = time.monotonic()
    result: dict[str, Any] = {"run": run.name, "far": FAR, "sample_s": SAMPLE_S, "players": {}}
    log = out.with_suffix(".jsonl").open("w", encoding="utf-8")
    for player in players:
        ai = Sampler(player, None, log)
        lock = wait_for_lock("s10aa far mining (replay)")
        try:
            end = asyncio.run(host(run / "replay.SC2Replay", ai))
        finally:
            lock.__exit__(None, None, None)
        far_samples = [s for s in ai.samples if s["far"]]
        result["players"][player] = {
            "replay_end": end,
            "samples": len(ai.samples),
            "samples_with_far": len(far_samples),
            "most_far": max((len(s["far"]) for s in ai.samples), default=0),
            "far_tags": len({f["tag"] for s in ai.samples for f in s["far"]}),
            "timeline": ai.samples,
        }
    log.close()
    result["wall_s"] = round(time.monotonic() - t0, 1)
    out.write_text(json.dumps(result, indent=1), encoding="utf-8")
    for player, r in result["players"].items():
        print(player, {k: v for k, v in r.items() if k != "timeline"})
    print("wall_s", result["wall_s"])


if __name__ == "__main__":
    main()
