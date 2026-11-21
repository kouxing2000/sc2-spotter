"""S7 performance baseline: how often an empty on_step runs in realtime, and what a step costs.

In realtime mode burnysc2 requests the observation ``client.game_step`` loops ahead
(default 4, about 179 ms at 22.4 loops/s), so the step cadence is a setting, not a given.
The spike runs three 30 s phases at game_step 4, 2 and 1 and records per phase:
  - wall interval between on_step calls (p50 / p95 / max)
  - game loops advanced per step, and steps where more loops than requested passed
  - burnysc2's ``BotAI.step_time`` in ms, which covers only issue_events + on_step; the
    observation round trip, GameState parsing and action sending show up in the interval
Unattended. Section 3's budget (dodge reaction < 150 ms) is judged against these numbers.
"""

from __future__ import annotations

import sys
import time
from typing import Any

from spikes._harness import (
    LOOPS_PER_SECOND,
    VERDICT_FAIL,
    VERDICT_PASS,
    SpikeBot,
    percentiles,
    run_spike,
)

PHASES: list[tuple[float, int]] = [(0.0, 4), (30.0, 2), (60.0, 1)]  # (start game time, game_step)
DURATION_S = 90
WARMUP_S = 2.0  # discard the first seconds of each phase


def phase_at(t: float) -> int:
    index = 0
    for i, (start, _) in enumerate(PHASES):
        if t >= start:
            index = i
    return index


class S7Perf(SpikeBot):
    spike_id = "s7"

    def __init__(self) -> None:
        super().__init__()
        self.phase = -1
        self.last_wall: float | None = None
        self.last_loop = 0
        self.intervals: dict[int, list[float]] = {i: [] for i in range(len(PHASES))}
        self.loop_deltas: dict[int, list[int]] = {i: [] for i in range(len(PHASES))}
        self.step_ms: dict[int, list[float]] = {i: [] for i in range(len(PHASES))}

    async def spike_step(self, iteration: int) -> None:
        now = time.perf_counter()
        loop = self.state.game_loop
        phase = phase_at(self.time)
        if phase != self.phase:
            self.phase = phase
            self.client.game_step = PHASES[phase][1]
            self.last_wall = None
            self.log.emit("phase", phase=phase, game_step=self.client.game_step, loop=loop)
            print(
                f"[s7] {self.time:5.1f}s phase {phase}: game_step={self.client.game_step}",
                flush=True,
            )
        elif self.last_wall is not None and self.time >= PHASES[phase][0] + WARMUP_S:
            self.intervals[phase].append((now - self.last_wall) * 1000)
            self.loop_deltas[phase].append(loop - self.last_loop)
            self.step_ms[phase].append(self.step_time[3])
        self.last_wall = now
        self.last_loop = loop

    def summary(self) -> dict[str, Any]:
        phases = {}
        for i, (_, game_step) in enumerate(PHASES):
            intervals, deltas = self.intervals[i], self.loop_deltas[i]
            wall_s = sum(intervals) / 1000
            phases[f"game_step_{game_step}"] = {
                "steps": len(intervals),
                "steps_per_s": round(len(intervals) / wall_s, 2) if wall_s else None,
                "loops_per_s": round(sum(deltas) / wall_s, 2) if wall_s else None,
                "loops_per_step_mean": round(sum(deltas) / len(deltas), 2) if deltas else None,
                "steps_with_extra_loops": sum(1 for d in deltas if d > game_step),
                "interval_ms": percentiles(intervals),
                "burnysc2_step_ms": percentiles(self.step_ms[i]),
            }
        ok = all(p["steps"] for p in phases.values())
        return {
            "phases": phases,
            "nominal_loops_per_s": LOOPS_PER_SECOND,
            "verdict": VERDICT_PASS if ok else VERDICT_FAIL,
            "verdict_rule": "every phase collected samples (a measurement, no threshold)",
        }


def main() -> int:
    return run_spike(S7Perf(), game_time_limit=DURATION_S)


if __name__ == "__main__":
    sys.exit(main())
