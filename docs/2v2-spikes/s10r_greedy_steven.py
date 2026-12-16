"""Spike S10r (2v2 teammate, 2026-12-14): in a realtime game with the real teammate, how often
can Steven's orders still use the teammate's money?

Steven could not play a test game ("I have no time to test, can you do the verify by your
own"). The gate (copilot/team_maps.py, S10p, S10q) keeps his orders off the teammate's money
except for a few loops each time the copilot opens it for the teammate's own orders. S10q
checked it in a fast game, one step at a time; Steven plays in real time, where the copilot's
steps do not come every loop, and the teammate plays on its own.

One realtime game, 170 game seconds (under 4 minutes wall with the start), the
whole copilot with its macro off (micro_only: it spends nothing of ours) and the teammate on
Flat64_2v2_teammate against two Easy Zerg. A stand-in for Steven: our SCVs hold position
and the first SCV takes our 50, so our bank stays 0; every 0.25 game seconds our command
center tries one SCV.
  NotEnoughMinerals: his order could not use the teammate's money (what the gate is for)
  Success:           it did: paid from the teammate's bank (the leak while the gate is open)
And the teammate in real time: its spending orders refused because the gate had closed
(CantSpend), its probes, its nexus. Run from the worktree:
.venv\\Scripts\\python.exe docs\\2v2-spikes\\s10r_greedy_steven.py
Evidence: the run folder runs/s10r-<time>/ (events.jsonl, the teammate's summary) and
runs/spikes/s10r-greedy-steven-<time>/result.json.
"""

from __future__ import annotations

import json
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from sc2.data import ActionResult
from sc2.ids.ability_id import AbilityId
from sc2.unit_command import UnitCommand

MAP = "Flat64_2v2_teammate"
GAME_S = 170  # realtime: about 170 s wall plus the start, under limits.max_wall_s
EVERY_S = 0.25


class GreedySteven:
    micro_only = True  # the copilot spends nothing of ours

    def __init__(self) -> None:
        self.log: dict[str, Any] = {"results": Counter(), "leaks": [], "errors": []}
        self.next_t = 1.0
        self.started = False

    async def on_start(self, bot: Any) -> None:
        pass

    async def on_step(self, bot: Any) -> None:
        try:
            await self._step(bot)
        except Exception as e:
            self.log["errors"].append(f"{bot.time:.1f}s {type(e).__name__}: {e}")

    async def _step(self, bot: Any) -> None:
        if not bot.townhalls:
            return
        cc = bot.townhalls.first
        if not self.started:
            await bot.client.actions(
                [UnitCommand(AbilityId.HOLDPOSITION_HOLD, w) for w in bot.workers]
                + [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc)]  # our 50
            )
            self.started = True
            return
        t = float(bot.time)
        if t < self.next_t or bot.minerals >= 50:
            return
        self.next_t = t + EVERY_S
        mate = bot.teammate
        gate = None if mate is None else mate.gate
        theirs = None if mate is None else mate.bank.minerals()
        r = await bot.client.actions(
            [UnitCommand(AbilityId.COMMANDCENTERTRAIN_SCV, cc, queue=True)],
            return_successes=True,
        )
        name = ActionResult(r[0]).name if r else "none"
        self.log["results"][name] += 1
        if name == "Success":
            self.log["leaks"].append(
                {
                    "t": round(t, 2),
                    "loop": bot.state.game_loop,
                    "gate": gate,
                    "theirs": theirs,
                    "ours": bot.minerals,
                }
            )


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.config import load_config, with_overrides
    from copilot.runner import run_copilot_game
    from copilot.wall_limit import wall_limit

    zerg = {"race": "zerg", "difficulty": "Easy", "ai_build": "RandomBuild"}
    cfg = with_overrides(
        load_config(),
        {
            "game": {
                "mode": "2v2",
                "map": MAP,
                "opponents": [zerg, zerg],
                "allies": [{"race": "protoss", "controller": "teammate"}],
            },
            "coach": {"chat_next": False},
        },
    )
    steven = GreedySteven()
    with wall_limit(cfg.limits.max_wall_s, "s10r"):
        outcome = run_copilot_game(
            cfg, realtime=True, run_prefix="s10r", scenario=steven, game_time_limit=GAME_S
        )
    log = steven.log
    log["results"] = dict(log["results"])
    log["error"] = outcome.error
    log["run_dir"] = str(outcome.run_dir)
    tries = sum(log["results"].values())
    log["leak_share"] = round(len(log["leaks"]) / tries, 3) if tries else None
    events = Path(outcome.run_dir) / "events.jsonl"
    if events.is_file():
        for line in events.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("kind") == "teammate_end":
                log["teammate"] = {k: row.get(k) for k in ("workers", "bases", "stats")}
    out = Path.cwd() / "runs" / "spikes" / time.strftime("s10r-greedy-steven-%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    (out / "result.json").write_text(json.dumps(log, indent=1), encoding="utf-8")
    print(json.dumps(log))
    print(f"[s10r] {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
