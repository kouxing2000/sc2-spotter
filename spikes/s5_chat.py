"""S5 chat [needs human]: does a message the human types in game chat reach ``self.state.chat``?

The human presses Enter, types ``!test`` and presses Enter again. The spike logs every
``self.state.chat`` message with its player id, plus any ``action_chat`` entry in the raw
observation actions (the other place the game could report the human's own chat). The game
ends at 1:00 by the time limit.
Pass: ``!test`` read from ``self.state.chat``. Steps: docs/manual-testing.md, After an SC2
patch or on a new machine.
"""

from __future__ import annotations

import sys
from typing import Any

from spikes._harness import VERDICT_FAIL, VERDICT_PASS, SpikeBot, raw_actions, run_spike

DURATION_S = 60
EXPECTED = "!test"


class S5Chat(SpikeBot):
    spike_id = "s5"

    def __init__(self) -> None:
        super().__init__()
        self.messages: list[dict[str, Any]] = []
        self.action_chats: list[dict[str, Any]] = []
        self.hit_at: float | None = None

    async def spike_step(self, iteration: int) -> None:
        for m in self.state.chat:
            record = {
                "game_time": round(self.time, 2),
                "player_id": m.player_id,
                "own_player": m.player_id == self.player_id,
                "message": m.message,
            }
            self.messages.append(record)
            self.log.emit("chat", **record)
            print(f"[s5] chat from player {m.player_id}: {m.message!r}", flush=True)
            if m.message.strip() == EXPECTED and self.hit_at is None:
                self.hit_at = self.time
                print(f"[s5] PASS: {EXPECTED!r} received in self.state.chat", flush=True)

        for action in raw_actions(self):
            if "action_chat" in action:
                record = {"game_time": round(self.time, 2), "action_chat": action["action_chat"]}
                self.action_chats.append(record)
                self.log.emit("action_chat", **record)
                print(
                    f"[s5] action_chat in observation actions: {action['action_chat']}", flush=True
                )

        left = DURATION_S - self.time
        if self.hit_at is None:
            self.banner(
                [
                    f"S5 ({left:.0f}s left): press Enter, type {EXPECTED}, press Enter.",
                    f"messages seen so far: {len(self.messages)}",
                ]
            )
        else:
            self.banner(
                [
                    f"S5: {EXPECTED} received. Game ends in {left:.0f}s.",
                    # ASCII only: SC2 drops any debug text that contains Chinese (S4).
                    "Optional: Shift+Enter, type a short Chinese message, Enter.",
                ],
                color=(0, 255, 0),
            )

    def summary(self) -> dict[str, Any]:
        return {
            "messages": self.messages,
            "action_chat_entries": self.action_chats,
            "expected_received": self.hit_at is not None,
            "verdict": VERDICT_PASS if self.hit_at is not None else VERDICT_FAIL,
            "verdict_rule": f"{EXPECTED!r} appears in self.state.chat; if it shows up only in "
            "action_chat_entries, chat.py must read observation actions instead",
        }


def main() -> int:
    return run_spike(S5Chat(), game_time_limit=DURATION_S)


if __name__ == "__main__":
    sys.exit(main())
