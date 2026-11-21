"""S1 environment: Bot(Terran) vs Computer(Easy) on Simple64, realtime, 60 s.

Prints supply and resources every 5 s.

Pass: the game window opens and runs 60 s of game time without an error.
Unattended.
"""

from __future__ import annotations

import sys
from typing import Any

from sc2.data import Difficulty, Race, Result
from sc2.player import Computer

from spikes._harness import VERDICT_FAIL, VERDICT_PASS, SpikeBot, run_spike

DURATION_S = 60
PRINT_EVERY_S = 5.0


class S1Env(SpikeBot):
    spike_id = "s1"

    def __init__(self) -> None:
        super().__init__()
        self.next_print = 0.0
        self.prints = 0

    async def spike_step(self, iteration: int) -> None:
        if self.time < self.next_print:
            return
        self.next_print += PRINT_EVERY_S
        self.prints += 1
        status = {
            "game_time": round(self.time, 1),
            "supply": f"{self.supply_used:.0f}/{self.supply_cap:.0f}",
            "minerals": self.minerals,
            "vespene": self.vespene,
            "workers": self.workers.amount,
        }
        print(f"[s1] {status}", flush=True)
        self.log.emit("status", **status)

    def summary(self) -> dict[str, Any]:
        # Against Computer, Tie only comes from game_time_limit, i.e. the full duration ran.
        ok = self.steps > 0 and self.result == Result.Tie
        return {
            "status_prints": self.prints,
            "verdict": VERDICT_PASS if ok else VERDICT_FAIL,
            "verdict_rule": f"game reached {DURATION_S}s and ended by the time limit (Tie)",
        }


def main() -> int:
    return run_spike(
        S1Env(), opponent=Computer(Race.Zerg, Difficulty.Easy), game_time_limit=DURATION_S
    )


if __name__ == "__main__":
    sys.exit(main())
