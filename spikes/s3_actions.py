"""S3 human-action visibility [needs human]: are the human's UI commands visible to the bot?

A fixed schedule of windows prompts the human (on screen and in the terminal). For every
observation the spike logs the raw ``observation.actions`` protos (all interfaces, not only
the ``action_raw`` part burnysc2 parses), burnysc2's ``actions_unit_commands``,
``action_errors``, and every change in the set of ``is_selected`` units. In the ``bot_only``
window the bot moves one SCV itself, to see whether its own raw commands echo back.

Outcome, one of (spec section 12, S3):
  (a) human commands are visible with unit_tags
  (b) visible but without tags, so is_selected has to fill them in
  (c) not visible: rely on signal B (order diffing) only
The summary prints a suggested outcome from the per-window counts; the human confirms that
they actually performed each step. Steps: docs/manual-test.md.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from sc2.ids.ability_id import AbilityId
from sc2.position import Point2

from spikes._harness import VERDICT_HUMAN, SpikeBot, raw_actions, run_spike

# (label, seconds, prompt). Labels starting with "h_" ask the human for a command.
WINDOWS: list[tuple[str, float, str]] = [
    ("ready", 10.0, "Get ready: box-select 2 SCVs and press Ctrl+1."),
    ("quiet", 6.0, "Hands OFF: do nothing (baseline)."),
    ("h_move_one", 6.0, "Click ONE SCV, then right-click the ground."),
    ("h_move_box", 6.0, "Box-select 3+ SCVs, then right-click the ground."),
    ("h_stop", 6.0, "With SCVs still selected, press S (Stop)."),
    ("select_only", 6.0, "Box-select some SCVs. Give NO order."),
    ("h_train", 6.0, "Click the Command Center and train one SCV."),
    ("h_attack_move", 6.0, "Select an SCV, press A, then left-click the ground."),
    ("bot_only", 6.0, "Hands OFF: the BOT moves one SCV now."),
    ("h_group", 6.0, "Click the Command Center, press 1, then right-click the ground."),
    ("h_queue", 6.0, "Select an SCV, Shift+right-click two points."),
]
DURATION_S = int(sum(w[1] for w in WINDOWS)) + 2
OUTCOME_A = "(a) human commands visible with unit_tags"
OUTCOME_B = "(b) visible, but some lack unit_tags: complete them with is_selected"
OUTCOME_C = "(c) human commands not visible: use signal B only"
BOT_MOVE_DELAY_S = 1.0  # into the bot_only window
ECHO_WINDOW_LOOPS = 16


def window_at(t: float) -> tuple[int, str, str, float]:
    """(index, label, prompt, seconds left) for game time t; the last window extends to the end."""
    start = 0.0
    for i, (label, length, prompt) in enumerate(WINDOWS):
        if t < start + length or i == len(WINDOWS) - 1:
            return i, label, prompt, max(0.0, start + length - t)
        start += length
    raise AssertionError("unreachable")


COMMAND_WINDOWS = [w[0] for w in WINDOWS if w[0].startswith("h_")]


def suggest_outcome(per_window: Mapping[str, Mapping[str, int]]) -> dict[str, Any]:
    """Suggested outcome (a)/(b)/(c) from the raw unit commands seen in the human-command windows.

    Only raw unit commands count as a visible command: UI actions (selection, control-group
    recall) and camera moves are not the command itself. (b) as soon as any human unit
    command arrives without unit_tags. A command window without any unit command is listed,
    since it is either a missed step or a command type the bot cannot see.
    """

    def count(window: str, key: str) -> int:
        return per_window.get(window, {}).get(key, 0)

    with_commands = [w for w in COMMAND_WINDOWS if count(w, "raw_unit_commands")]
    untagged = [w for w in COMMAND_WINDOWS if count(w, "raw_unit_commands_without_tags")]
    without_commands = [w for w in COMMAND_WINDOWS if w not in with_commands]
    if not with_commands:
        outcome = OUTCOME_C
    elif untagged:
        outcome = OUTCOME_B
    else:
        outcome = OUTCOME_A
    if with_commands and without_commands:
        outcome += f"; no unit command in {', '.join(without_commands)} (missed step or invisible)"
    return {
        "suggested_outcome": outcome,
        "command_windows_with_unit_commands": with_commands,
        "command_windows_with_untagged_commands": untagged,
        "command_windows_without_unit_commands": without_commands,
        "command_windows_with_other_actions_only": [
            w for w in without_commands if count(w, "actions")
        ],
    }


def ability_name(ability_id: int) -> str:
    try:
        return AbilityId(ability_id).name
    except ValueError:
        return f"unknown:{ability_id}"


def window_start(index: int) -> float:
    return sum(w[1] for w in WINDOWS[:index])


class S3Actions(SpikeBot):
    spike_id = "s3"

    def __init__(self) -> None:
        super().__init__()
        self.current = -1
        self.last_selected: set[int] = set()
        self.counts: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self.bot_cmd: dict[str, Any] | None = None
        self.bot_echo_seen = False

    async def spike_step(self, iteration: int) -> None:
        index, label, prompt, left = window_at(self.time)
        if index != self.current:
            self.current = index
            nxt = WINDOWS[index + 1][2] if index + 1 < len(WINDOWS) else "(end)"
            print(
                f"[s3] {self.time:5.1f}s  STEP {index}/{len(WINDOWS) - 1} [{label}]: {prompt}"
                f"   next: {nxt}",
                flush=True,
            )
            self.log.emit(
                "window", index=index, label=label, prompt=prompt, loop=self.state.game_loop
            )
        self.banner(
            [
                f"S3 STEP {index}/{len(WINDOWS) - 1} ({left:.0f}s): {prompt}",
                "next: " + (WINDOWS[index + 1][2] if index + 1 < len(WINDOWS) else "(end)"),
            ]
        )

        loop = self.state.game_loop
        c = self.counts[label]
        for action in raw_actions(self):
            c["actions"] += 1
            for kind in action:
                if kind != "game_loop":
                    c[f"kind:{kind}"] += 1
            unit_command = action.get("action_raw", {}).get("unit_command")
            if unit_command is not None:
                tags = [int(t) for t in unit_command.get("unit_tags", [])]
                c["raw_unit_commands"] += 1
                c["raw_unit_commands_with_tags" if tags else "raw_unit_commands_without_tags"] += 1
                if (
                    self.bot_cmd
                    and self.bot_cmd["tag"] in tags
                    and (0 <= loop - self.bot_cmd["loop"] <= ECHO_WINDOW_LOOPS)
                ):
                    self.bot_echo_seen = True
            self.log.emit("obs_action", window=label, loop=loop, action=action)

        for cmd in self.state.actions_unit_commands:
            self.log.emit(
                "parsed_unit_command",
                window=label,
                loop=loop,
                ability=ability_name(cmd.ability_id),
                unit_tags=cmd.unit_tags,
                queue=cmd.queue_command,
                target_pos=tuple(cmd.target_world_space_pos)
                if cmd.target_world_space_pos
                else None,
                target_unit=cmd.target_unit_tag,
            )
        for err in self.state.action_errors:
            c["action_errors"] += 1
            self.log.emit("action_error", window=label, loop=loop, error=str(err))

        now = self.selected_tags()
        if now != self.last_selected:
            c["selection_changes"] += 1
            self.log.emit(
                "selection",
                window=label,
                loop=loop,
                added=sorted(now - self.last_selected),
                removed=sorted(self.last_selected - now),
                count=len(now),
            )
            self.last_selected = now

        if (
            label == "bot_only"
            and self.bot_cmd is None
            and (self.time >= window_start(index) + BOT_MOVE_DELAY_S)
        ):
            self.issue_bot_move()

    def issue_bot_move(self) -> None:
        idle_first = sorted(self.workers, key=lambda w: (w.is_selected, w.tag))
        if not idle_first:
            return
        unit = idle_first[0]
        target: Point2 = unit.position.towards(self.game_info.map_center, 3)
        unit.move(target)
        self.bot_cmd = {
            "tag": unit.tag,
            "loop": self.state.game_loop,
            "target": tuple(target),
            "unit_was_selected": unit.is_selected,
        }
        self.log.emit("bot_move", **self.bot_cmd)
        print(f"[s3] bot moved SCV {unit.tag} at loop {self.state.game_loop}", flush=True)

    def summary(self) -> dict[str, Any]:
        per_window = {w[0]: dict(self.counts.get(w[0], {})) for w in WINDOWS}
        return {
            **suggest_outcome(per_window),
            "select_only_produced_unit_commands": per_window["select_only"].get(
                "raw_unit_commands", 0
            ),
            "bot_command_issued": self.bot_cmd is not None,
            "bot_command_echoed_in_actions": self.bot_echo_seen if self.bot_cmd else None,
            "per_window": per_window,
            "verdict": VERDICT_HUMAN,
            "verdict_rule": "the suggestion holds only if the human really did every h_* step; "
            "a window in command_windows_without_unit_commands is a missed step or an invisible "
            "command type",
        }


def main() -> int:
    return run_spike(S3Actions(), game_time_limit=DURATION_S)


if __name__ == "__main__":
    sys.exit(main())
