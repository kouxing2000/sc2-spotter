"""S2 co-control [needs human]: the human plays the bot's own side, then the bot moves an SCV.

Phase A (0:00-0:45): the bot sends no command. The human box-selects, moves, trains SCVs,
and binds a control group.
Phase B (0:45-1:45): every 3 s the bot moves one SCV (marked "BOT") back and forth.
Pass: human control works, every bot move takes effect, and the bot's moves never change the
human's selection or control groups. The selection check is automated (selected-tag set
before vs after each bot move); the rest needs the human's eyes.
Steps: docs/manual-testing.md, After an SC2 patch or on a new machine.
"""

from __future__ import annotations

import sys
from typing import Any

from sc2.ids.ability_id import AbilityId
from sc2.position import Point2, Point3
from sc2.unit import Unit

from spikes._harness import VERDICT_FAIL, VERDICT_HUMAN, SpikeBot, run_spike

PHASE_A_END_S = 45.0
DURATION_S = 105
MOVE_EVERY_S = 3.0
CHECK_AFTER_LOOPS = 12  # ~0.5 s: by then the move must show in the SCV's orders or position
MOVE_ABILITIES = {AbilityId.MOVE, AbilityId.MOVE_MOVE}


class S2CoControl(SpikeBot):
    spike_id = "s2"

    def __init__(self) -> None:
        super().__init__()
        self.bot_tag: int | None = None
        self.targets: tuple[Point2, Point2] | None = None
        self.next_move = PHASE_A_END_S
        self.flip = False
        self.pending: list[dict[str, Any]] = []
        self.moves: list[dict[str, Any]] = []
        self.last_selected: set[int] = set()
        self.selection_changes = 0
        self.ui_data_present: bool | None = None
        self.last_groups: list[tuple[int, int, int]] | None = None

    async def on_start(self) -> None:
        await super().on_start()
        start = self.start_location
        minerals = self.mineral_field.closer_than(12, start)
        anchor = minerals.center if minerals else self.game_info.map_center
        # Two points on the far side of the Command Center from the mineral line.
        self.targets = (start.towards(anchor, -4.5), start.towards(anchor, -7.5))
        self.log.emit(
            "targets",
            points=[tuple(p) for p in self.targets],
            pathable=[self.in_pathing_grid(p) for p in self.targets],
        )

    def bot_unit(self) -> Unit | None:
        unit = self.workers.find_by_tag(self.bot_tag) if self.bot_tag else None
        if unit is None and self.workers:
            unit = self.workers.furthest_to(self.start_location)
            self.bot_tag = unit.tag
            self.log.emit("bot_unit", tag=unit.tag)
        return unit

    def phase(self) -> str:
        return "A" if self.time < PHASE_A_END_S else "B"

    async def spike_step(self, iteration: int) -> None:
        unit = self.bot_unit()
        phase = self.phase()
        self.track_selection(phase)
        self.track_control_groups(phase)

        if unit is not None:
            p = unit.position3d
            self.client.debug_sphere_out(unit, unit.radius + 0.6, color=(255, 0, 255))
            self.client.debug_text_world("BOT", Point3((p.x, p.y, p.z + 1.2)), (255, 0, 255), 14)

        if phase == "A":
            left = PHASE_A_END_S - self.time
            self.banner(
                [
                    f"S2 PHASE A ({left:.0f}s left): the bot sends NOTHING.",
                    "Box-select SCVs, right-click to move, train SCVs, Ctrl+1 a group.",
                ]
            )
        else:
            self.banner(
                [
                    "S2 PHASE B: the bot moves the SCV marked BOT every 3 s.",
                    "Keep OTHER units selected; press 1 now and then. Does your selection change?",
                ],
                color=(255, 128, 0),
            )
            if unit is not None and self.time >= self.next_move:
                self.next_move += MOVE_EVERY_S
                self.issue_move(unit)

        self.check_pending(unit)

    def issue_move(self, unit: Unit) -> None:
        assert self.targets is not None
        target = self.targets[int(self.flip)]
        self.flip = not self.flip
        before = self.selected_tags()
        record = {
            "loop": self.state.game_loop,
            "tag": unit.tag,
            "target": (round(target.x, 2), round(target.y, 2)),
            "distance_before": round(unit.distance_to(target), 2),
            "selected_before": sorted(before),
            "bot_unit_selected_before": unit.is_selected,
        }
        unit.move(target)
        self.pending.append(record)
        self.log.emit("bot_move", **record)

    def check_pending(self, unit: Unit | None) -> None:
        due = [m for m in self.pending if self.state.game_loop >= m["loop"] + CHECK_AFTER_LOOPS]
        for m in due:
            self.pending.remove(m)
            if unit is None or unit.tag != m["tag"]:
                m["effective"] = None
            else:
                target = Point2(m["target"])
                order = unit.orders[0] if unit.orders else None
                ordered = order is not None and order.ability.id in MOVE_ABILITIES
                distance = unit.distance_to(target)
                closer = distance < 1.0 or distance < m["distance_before"] - 0.5
                m["effective"] = ordered or closer
                m["order_after"] = order.ability.id.name if order else "idle"
                m["bot_unit_selected_after"] = unit.is_selected
            after = self.selected_tags()
            m["selection_unchanged"] = after == set(m["selected_before"])
            m["selected_after"] = sorted(after)
            self.moves.append(m)
            self.log.emit("bot_move_check", **m)
            flag = "" if m["selection_unchanged"] else "  <-- selection changed"
            print(
                f"[s2] bot move at loop {m['loop']}: effective={m['effective']}{flag}", flush=True
            )

    def track_selection(self, phase: str) -> None:
        now = self.selected_tags()
        if now != self.last_selected:
            self.selection_changes += 1
            self.log.emit(
                "selection",
                phase=phase,
                loop=self.state.game_loop,
                added=sorted(now - self.last_selected),
                removed=sorted(self.last_selected - now),
                count=len(now),
                includes_bot_unit=self.bot_tag in now,
            )
            self.last_selected = now

    def track_control_groups(self, phase: str) -> None:
        obs = self.state.observation
        present = obs.HasField("ui_data")
        if present != self.ui_data_present:
            self.ui_data_present = present
            self.log.emit("ui_data_present", present=present)
        if not present:
            return
        groups = [(g.control_group_index, g.leader_unit_type, g.count) for g in obs.ui_data.groups]
        if groups != self.last_groups:
            self.last_groups = groups
            self.log.emit("control_groups", phase=phase, loop=self.state.game_loop, groups=groups)

    def summary(self) -> dict[str, Any]:
        effective = [m for m in self.moves if m.get("effective")]
        changed = [m["loop"] for m in self.moves if not m["selection_unchanged"]]
        grabbed = [
            m["loop"]
            for m in self.moves
            if m.get("bot_unit_selected_after") and not m["bot_unit_selected_before"]
        ]
        verdict = VERDICT_FAIL if self.moves and not effective else VERDICT_HUMAN
        return {
            "bot_moves": len(self.moves),
            "bot_moves_effective": len(effective),
            "selection_changed_during_bot_move_loops": changed,
            "bot_unit_became_selected_loops": grabbed,
            "selection_changes_total": self.selection_changes,
            "ui_data_present": self.ui_data_present,
            "control_group_snapshots_logged": self.last_groups is not None,
            "verdict": verdict,
            "verdict_rule": "FAIL if no bot move took effect; otherwise the human confirms "
            "that their control worked and selection/groups never changed on a bot move",
        }


def main() -> int:
    return run_spike(S2CoControl(), game_time_limit=DURATION_S)


if __name__ == "__main__":
    sys.exit(main())
