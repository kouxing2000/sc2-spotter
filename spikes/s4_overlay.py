"""S4 overlay: are debug spheres, world text and screen text visible in a realtime game?

Draws for 60 s: a colored circle and a label over each SCV and the Command Center, and a
status line in the top-left corner. Labels like "AI·躲" on leased units and a status line
like "躲✓ 散✓ 撤✗ 闪✓" were planned, so the spike draws Chinese and check-mark text next to
ASCII text to learn whether the game font renders them.
Runs unattended; someone has to look at the window (docs/manual-testing.md, After an SC2
patch or on a new machine).
"""

from __future__ import annotations

import sys
from typing import Any

from sc2.position import Point3

from spikes._harness import VERDICT_HUMAN, SpikeBot, run_spike

DURATION_S = 60
COLORS = [(255, 0, 0), (0, 255, 0), (0, 128, 255), (255, 255, 0)]
CJK_LABELS = ["AI·躲", "AI·散", "AI·撤", "AI·闪"]


class S4Overlay(SpikeBot):
    spike_id = "s4"

    def __init__(self) -> None:
        super().__init__()
        self.draw_steps = 0

    async def spike_step(self, iteration: int) -> None:
        self.draw_steps += 1
        for i, worker in enumerate(self.workers.sorted_by_distance_to(self.start_location)[:8]):
            color = COLORS[i % len(COLORS)]
            p = worker.position3d
            self.client.debug_sphere_out(worker, worker.radius + 0.5, color=color)
            label = CJK_LABELS[i] if i < len(CJK_LABELS) else f"AI-{i}"
            self.client.debug_text_world(label, Point3((p.x, p.y, p.z + 1.0)), color, 14)
        for th in self.townhalls:
            p = th.position3d
            self.client.debug_sphere_out(th, th.radius + 0.5, color=(255, 255, 255))
            self.client.debug_text_world("CC ascii", Point3((p.x, p.y, p.z + 2.0)), None, 16)
        self.client.debug_text_screen(
            f"S4 ASCII status line | t={self.time:4.0f}s | leased 2", (0.01, 0.01), (0, 255, 0), 16
        )
        self.client.debug_text_screen(
            "Copilot ON | 躲✓ 散✓ 撤✗ 闪✓ | 接管 2", (0.01, 0.04), (0, 255, 0), 16
        )

    def summary(self) -> dict[str, Any]:
        return {
            "draw_steps": self.draw_steps,
            "verdict": VERDICT_HUMAN,
            "verdict_rule": "visible on screen: circles, world labels (ASCII and Chinese), "
            "both screen lines; record which of them rendered",
        }


def main() -> int:
    return run_spike(S4Overlay(), game_time_limit=DURATION_S)


if __name__ == "__main__":
    sys.exit(main())
