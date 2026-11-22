"""The per-step pipeline of section 3, without burnysc2: Snapshot in, commands out through the
ledger's sink. `CopilotBot` (copilot/bot.py) builds the Snapshot and draws the overlay around it.

Order (section 3), so that a human override is handled before any new takeover:
  1 Snapshot (given)          2 IntentDetector -> LeaseManager.human_override (take-backs) and
                                keep_through_group_order (group orders keep the lease)
  3 Controls (switches)       4 LeaseManager.tick (ends leases, sends restores)
  5 find_triggers/try_acquire 6 Behavior.step -> CommandLedger.issue
Coach (7) arrives in Phase 3; overlay (8) and telemetry (9) live in the bot and telemetry/.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

from copilot.config import Config
from copilot.control.switches import SwitchBoard
from copilot.intent.detector import Detection, IntentDetector
from copilot.lease.ledger import CommandLedger, CommandSink
from copilot.lease.manager import Ended, LeaseManager
from copilot.lease.models import Command, Lease
from copilot.micro.base import Behavior
from copilot.micro.registry import build_behaviors
from copilot.snapshot import Snapshot, distance
from copilot.telemetry.log import NullTelemetry, Telemetry
from copilot.telemetry.summary import RunStats, percentiles


@dataclass
class StepReport:
    detection: Detection
    overridden: list[Ended] = field(default_factory=list)
    group_kept: list[int] = field(default_factory=list)
    ended: list[Ended] = field(default_factory=list)
    acquired: list[int] = field(default_factory=list)
    issued: list[tuple[int, Command]] = field(default_factory=list)


class Copilot:
    def __init__(
        self,
        cfg: Config,
        sink: CommandSink,
        telemetry: Telemetry | None = None,
        behaviors: dict[str, Behavior] | None = None,
    ) -> None:
        self.cfg = cfg
        self.telemetry: Telemetry = telemetry if telemetry is not None else NullTelemetry()
        self.stats = RunStats()
        self.switches = SwitchBoard(cfg)
        self.behaviors = behaviors if behaviors is not None else build_behaviors(cfg)
        self.manager = LeaseManager(cfg.lease, step_loops=cfg.game.game_step, on_event=self.event)
        self.ledger = CommandLedger(
            sink, self.manager.is_leased, cfg.lease.ledger_match_loops, on_event=self.event
        )
        self.detector = IntentDetector(
            cfg.intent, self.ledger, group_min_units=cfg.lease.group_order_min_units
        )
        self._switch_queue: deque[tuple[str | None, bool]] = deque()
        self._perf_window: list[float] = []

    def event(self, kind: str, /, **fields: Any) -> None:
        self.telemetry.emit(kind, **fields)
        self.stats.emit(kind, **fields)

    # ------------------------------------------------------------ controls (step 3 input)

    def queue_switch(self, behavior_id: str | None, on: bool) -> None:
        """Flip a behavior switch (None: the master switch) at the next step's Controls stage."""
        self._switch_queue.append((behavior_id, on))

    def _apply_switches(self, snap: Snapshot) -> None:
        while self._switch_queue:
            behavior_id, on = self._switch_queue.popleft()
            if behavior_id is None:
                self.switches.set_master(on)
            else:
                self.switches.set(behavior_id, on)
            self.event("switch", loop=snap.loop, behavior=behavior_id or "master", on=on)

    # ------------------------------------------------------------ the step

    def step(self, snap: Snapshot) -> StepReport:
        self.ledger.begin_frame(snap.loop)

        detection = self.detector.detect(snap, self.manager.leases)
        report = StepReport(detection)
        for observed in detection.human_commands:
            self.event(
                "human_command",
                loop=snap.loop,
                game_loop=observed.game_loop,
                ability=observed.ability_id,
                tags=[t for t in observed.unit_tags if t in snap.own],
                queue=observed.queue,
                group=self.detector.is_group(observed, snap),
            )
        for tag, human_loop, bot_loop, deliberate in detection.superseded:
            self.event(
                "superseded_human_command",
                loop=snap.loop,
                tag=tag,
                human_loop=human_loop,
                bot_loop=bot_loop,
                deliberate=deliberate,
            )
        report.overridden = self.manager.human_override(detection.tags, snap, detection.sources)
        self.ledger.block(detection.tags)
        for tag, observed in detection.group_kept.items():
            if self.manager.keep_through_group_order(tag, observed, snap):
                report.group_kept.append(tag)

        self._apply_switches(snap)

        report.ended = self.manager.tick(snap, self.behaviors, self.switches, self.ledger)

        if self.switches.master:
            for behavior_id, candidate in self.behaviors.items():
                if not self.switches.enabled(behavior_id):
                    continue
                for request in candidate.find_triggers(snap):
                    if self.manager.try_acquire(request, snap, self.switches).accepted:
                        report.acquired.append(request.tag)

        for lease in self.manager.active():
            unit = snap.own.get(lease.tag)
            behavior = self.behaviors.get(lease.behavior)
            if unit is None or behavior is None:
                continue
            command = behavior.step(unit, lease, snap)
            if command is None or self._repeats_last(command, lease):
                continue
            reassert = lease.following_group_order()
            issued = self.ledger.issue(lease.tag, command, snap.loop, snap.step)
            if issued is not None:
                lease.last_issued = issued
                report.issued.append((lease.tag, command))
                if reassert:
                    self.event(
                        "group_order_reassert",
                        loop=snap.loop,
                        tag=lease.tag,
                        behavior=lease.behavior,
                        ability=command.ability_id,
                    )
        return report

    def _repeats_last(self, command: Command, lease: Lease) -> bool:
        last = lease.last_issued
        if last is None or lease.following_group_order():
            return False  # a group order replaced the bot's command in the game: send again
        sent = last.command
        if sent.ability_id != command.ability_id or sent.target_tag != command.target_tag:
            return False
        if sent.target_point is None or command.target_point is None:
            return sent.target_point is None and command.target_point is None
        moved = distance(sent.target_point, command.target_point)
        return moved < self.cfg.lease.reissue_min_distance

    # ------------------------------------------------------------ timing and summary

    def record_step_ms(self, ms: float, loop: int) -> None:
        self.stats.record_step_ms(ms)
        self._perf_window.append(ms)
        if len(self._perf_window) >= self.cfg.telemetry.perf_every_steps:
            self.event("perf", loop=loop, on_step_ms=percentiles(self._perf_window))
            self._perf_window = []

    def summary(self) -> dict[str, Any]:
        rejections: dict[str, dict[str, int]] = {}
        for (behavior, rule), count in sorted(self.manager.rejections.items()):
            rejections.setdefault(behavior, {})[f"rule_{rule}"] = count
        return self.stats.summary(
            {"ledger": self.ledger.stats.as_dict(), "rejections_by_rule": rejections}
        )
