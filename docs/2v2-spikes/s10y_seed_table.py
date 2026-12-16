"""Spike S10y, part 2 (2026-12-16): the seed tables (copilot/config.py TEAM_SEEDS) again on
today's maps (they were made again for the silent gate, deviation 345). S10u's play() for each
listed seed (3 game seconds; the Computers random, or all set): our and the teammate's town
halls, and each Computer's distance from the nearer of them, nearest first.
Run from the worktree: .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10y_seed_table.py
Evidence: runs/spikes/seedcheck-<time>.json.

Result (runs/spikes/seedcheck-20261216-142107.json, 19 games, 199 s): the starts S10u found.
2v3: all six seeds put every Computer across (193.8-197.2 from us at the nearest). 2v4: random
16 and set 5 put all four across; the other eleven put one 40.7-41.8 from one of us.
"""

from __future__ import annotations

import asyncio
import json
import math
import sys
import time
from pathlib import Path

WT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(WT / "docs" / "2v2-spikes"))
sys.path.insert(0, str(WT))

import s10u_seeds as u  # noqa: E402
from sc2.sc2process import SC2Process  # noqa: E402

from copilot.config import TEAM_SEEDS  # noqa: E402
from copilot.game_lock import game_lock  # noqa: E402

FAR_SIDE = 80.0


async def run() -> list[dict]:
    out = []
    async with SC2Process() as server:
        for mode in ("2v3", "2v4"):
            table = TEAM_SEEDS[f"Slowdive_{mode}"]
            for kind, lineup in (("random", u.RANDOM), ("set", u.FIXED)):
                for seed in table[kind]:
                    g = await u.play(server, f"Slowdive_{mode}", seed, lineup, int(mode[-1]))
                    halls = {int(k): v for k, v in g.get("halls", {}).items()}
                    ours = [halls[p] for p in (1, 2) if p in halls]
                    comp = [h for p, h in halls.items() if p > 2]
                    near = sorted(round(min(math.dist(c, o) for o in ours), 1) for c in comp)
                    row = {
                        "mode": mode,
                        "kind": kind,
                        "seed": seed,
                        "us": halls.get(1),
                        "ally": halls.get(2),
                        "computers_nearest_first": near,
                        "on_our_side": sum(1 for d in near if d < FAR_SIDE),
                        "error": g.get("error"),
                    }
                    print(json.dumps(row), flush=True)
                    out.append(row)
    return out


def main() -> int:
    t = time.monotonic()
    with game_lock(exclusive=False, label="seed table check"):
        rows = asyncio.run(run())
    path = WT / "runs" / "spikes" / time.strftime("seedcheck-%Y%m%d-%H%M%S.json")
    path.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"[seedcheck] {len(rows)} games, {time.monotonic() - t:.0f}s, {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
