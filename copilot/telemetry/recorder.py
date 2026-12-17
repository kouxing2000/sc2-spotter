"""What the pipeline records as it steps (section 9: telemetry) and the game's summary, moved out
of copilot/pipeline.py (code audit, refactor batch 2). The pipeline decides; this only writes
down what it was told.

`StepRecorder` keeps the per-step records:
  - the supply blocks (`supply_block` events, and RunStats' blocked time): while something
    waits for supply (the pipeline gives the coach's supply_waiting; deviation 213);
  - the human's orders the detector saw this step (`human_command`, and the bot's orders that
    replaced one of yours: `superseded_human_command`);
  - where on_step's time goes (`part_ms`, the summary's step_parts_ms; rule 5) and the `perf`
    events every telemetry.perf_every_steps steps, with that window's slowest parts;
  - the `bases` and `state` samples, every telemetry.bases_every_s / state_every_s seconds;
  - the coach's lines as the voice said them (`coach` events, and the last few for a `!bug`).
`mark_record` (the state at a `!bug`) and `game_summary` read the whole copilot when asked.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, Any

from copilot.telemetry.bases import base_sample
from copilot.telemetry.runlog import clock_text
from copilot.telemetry.state import command_rows, hold_rows, lease_rows, state_sample
from copilot.telemetry.summary import RunStats, percentiles

if TYPE_CHECKING:
    from copilot.coach.voice import Outcome
    from copilot.config import TelemetryConfig
    from copilot.intent.detector import Detection
    from copilot.lease.models import Lease
    from copilot.macro.base import Hold
    from copilot.micro.hooks import Hooks
    from copilot.pipeline import Copilot
    from copilot.races import RaceProfile
    from copilot.snapshot import ObservedCommand, Snapshot
    from copilot.telemetry.log import Telemetry

__all__ = ["COACH_LINES_KEPT", "StepRecorder", "behavior_reports", "game_summary", "mark_record"]

COACH_LINES_KEPT = 5  # the coach's last lines, for a `!bug` mark
PERF_TOP = 8  # a perf event names this many of its window's slowest parts


class StepRecorder:
    def __init__(
        self,
        cfg: TelemetryConfig,
        race: RaceProfile | None,
        telemetry: Telemetry,
        stats: RunStats,
        event: Callable[..., None],
        waiting: Callable[[Snapshot], str | None] | None = None,
    ) -> None:
        """`event` is the copilot's (to the telemetry and RunStats); `telemetry` alone takes
        what RunStats already counted (supply blocks). `race` None: micro only, no samples.
        `waiting`: what waits for supply (the coach's supply_waiting, deviation 213); None:
        a block is 0 supply left, as before."""
        self.cfg = cfg
        self.race = race
        self.telemetry = telemetry
        self.stats = stats
        self.event = event
        self.waiting = waiting
        # where on_step's time goes (rule 5): total ms per part this game, the summary's
        # step_parts_ms (each behavior's calls through Copilot._guarded; snapshot and overlay:
        # the bot)
        self.part_ms: dict[str, float] = {}
        self._parts_at_perf: dict[str, float] = {}  # part_ms at the last perf event
        self._perf_window: list[float] = []
        self._next_bases_s = 0.0  # the next `bases` sample (telemetry.bases_every_s)
        self._next_state_s = 0.0  # the next `state` sample (telemetry.state_every_s)
        self.coach_said: deque[dict[str, Any]] = deque(maxlen=COACH_LINES_KEPT)

    # ------------------------------------------------------------ during the step

    def supply(self, snap: Snapshot) -> None:
        """A supply block starts or ends (RunStats counts it; the telemetry gets the event,
        a start with what waits): while something waits for supply (deviation 213; Steven's
        3rax game counted 15/15 with the SCV still in production), without `waiting` at 0
        supply left."""
        what = self.waiting(snap) if self.waiting is not None else None
        waits = None if self.waiting is None else what is not None
        change = self.stats.record_supply(snap.loop, snap.supply_left, snap.supply_cap, waits)
        if change is not None:
            fields: dict[str, Any] = {"waiting": what} if change and what else {}
            self.telemetry.emit(
                "supply_block",
                loop=snap.loop,
                event="start" if change else "end",
                supply_used=snap.supply_used,
                supply_cap=snap.supply_cap,
                **fields,
            )

    def detection(
        self,
        detection: Detection,
        snap: Snapshot,
        is_group: Callable[[ObservedCommand, Snapshot], bool],
        keeps: Callable[[ObservedCommand], bool] | None = None,
    ) -> None:
        """The human's orders this step, and the bot's that replaced one of them. `group`: to
        group_order_min_units or more; `keeps`: a group order that keeps leases (an a-move on the
        ground; deviation 355), any other group order takes back."""
        for observed in detection.human_commands:
            group = is_group(observed, snap)
            self.event(
                "human_command",
                loop=snap.loop,
                game_loop=observed.game_loop,
                ability=observed.ability_id,
                tags=[t for t in observed.unit_tags if t in snap.own],
                queue=observed.queue,
                group=group,
                keeps=group and keeps is not None and keeps(observed),
                target=observed.target_kind,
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

    def add_part_ms(self, part: str, started: float) -> None:
        """Time since `started` (perf_counter) to `part` (the summary's step_parts_ms)."""
        ms = (time.perf_counter() - started) * 1000
        self.part_ms[part] = self.part_ms.get(part, 0.0) + ms

    def sample(self, snap: Snapshot, leases: Iterable[Lease], holds: list[Hold]) -> None:
        """Workers per base and gas building, every telemetry.bases_every_s game seconds; the
        economy and the leases, every telemetry.state_every_s (one pass over the units then,
        nothing in between)."""
        if self.race is None:
            return
        every = self.cfg.bases_every_s
        if every > 0 and snap.time >= self._next_bases_s:
            self._next_bases_s = snap.time + every
            self.event("bases", loop=snap.loop, **base_sample(snap, self.race))
        every = self.cfg.state_every_s
        if every > 0 and snap.time >= self._next_state_s:
            self._next_state_s = snap.time + every
            sample = state_sample(snap, self.race, leases, holds)
            self.event("state", loop=snap.loop, **sample)

    def voice(self, outcomes: Iterable[Outcome], snap: Snapshot) -> None:
        """The voice's lines since the last step: the coach's and remind mode's (those with a
        rule; section 10) are `coach` events, the last few kept for a `!bug`."""
        for outcome in outcomes:
            if outcome.rule is None:
                continue
            self.coach_said.append(
                {
                    "t": round(snap.time, 1),
                    "rule": outcome.rule,
                    "text": outcome.text,
                    "spoken": outcome.spoken,
                    "why": outcome.why,
                }
            )
            self.event(
                "coach",
                loop=snap.loop,
                rule=outcome.rule,
                text=outcome.text,
                spoken=outcome.spoken,
                why=outcome.why,
            )

    # ------------------------------------------------------------ after the step (the bot)

    def record_step_ms(self, ms: float, loop: int) -> None:
        """One on_step's time; every perf_every_steps steps a `perf` event with the window's
        percentiles and its slowest parts."""
        self.stats.record_step_ms(ms)
        self._perf_window.append(ms)
        if len(self._perf_window) >= self.cfg.perf_every_steps:
            before = self._parts_at_perf
            delta = {k: v - before.get(k, 0.0) for k, v in self.part_ms.items()}
            top = sorted(delta.items(), key=lambda kv: -kv[1])[:PERF_TOP]
            self._parts_at_perf = dict(self.part_ms)
            self.event(
                "perf",
                loop=loop,
                on_step_ms=percentiles(self._perf_window),
                parts_ms={k: round(v, 1) for k, v in top},  # this window's most (ms in all)
            )
            self._perf_window = []


# ------------------------------------------------------------ the whole copilot, when asked


def mark_record(copilot: Copilot, note: str, snap: Snapshot, source: str) -> dict[str, Any]:
    """A `!bug` mark (Copilot.mark): the game time, the note and the state then."""
    race = copilot.race
    leases = copilot.manager.leases.values()
    switches = copilot.switches
    return {
        "n": len(copilot.marks) + 1,
        "loop": snap.loop,
        "t": round(snap.time, 1),
        "clock": clock_text(snap.time),
        "note": note,
        "source": source,
        "state": state_sample(snap, race, leases, copilot.holds) if race is not None else {},
        "bases": base_sample(snap, race) if race is not None else {},
        "leases": lease_rows(copilot.manager.active(), snap),
        "holds": hold_rows(copilot.holds),
        "build": copilot.coach.build_summary(),
        "switches": {
            "master": switches.master,
            "off": [i for i, on in switches.items() if not on],
            "modes": dict(switches.modes()),
            "coach": copilot.coach.enabled,
            "auto_group": copilot.auto_group.enabled,
        },
        "coach_said": list(copilot.recorder.coach_said),
        "commands": command_rows(copilot.ledger.recent, snap),
    }


def game_summary(copilot: Copilot) -> dict[str, Any]:
    """The post-game summary (RunStats' counts plus the copilot's parts)."""
    rejections: dict[str, dict[str, int]] = {}
    for (behavior, rule), count in sorted(copilot.manager.rejections.items()):
        rejections.setdefault(behavior, {})[f"rule_{rule}"] = count
    # workers he had selected that a behavior left alone (deviation 348): how many times (a
    # worker and a selection of it), and the steps by what (pick, lease, wait, restore)
    left: dict[str, dict[str, int]] = {
        behavior: {"times": times} for behavior, times in sorted(copilot.manager.left_times.items())
    }
    for (behavior, what), steps in sorted(copilot.manager.left_alone.items()):
        left.setdefault(behavior, {"times": 0})[what] = steps
    # Race hook: an auto_supply that picks its own spots sums them up (Protoss pylons)
    placement = copilot.hooks.placement
    auto_group = copilot.auto_group
    part_ms = copilot.recorder.part_ms
    return copilot.stats.summary(
        {
            "placement": placement.placement_summary() if placement is not None else None,
            "ledger": copilot.ledger.stats.as_dict(),
            "rejections_by_rule": rejections,
            "selected_workers_left": left,
            "auto_supply_mode": copilot.switches.mode("auto_supply"),
            "behavior_errors": dict(copilot.behavior_errors),
            # the parts' total ms this game, the most first (rule 5: what makes a step slow)
            "step_parts_ms": {
                k: round(v, 1) for k, v in sorted(part_ms.items(), key=lambda kv: -kv[1])
            },
            "build": copilot.coach.build_summary(),
            "auto_group": {
                "done": auto_group.done,
                "steals": auto_group.steals,
                "skipped_steps": dict(auto_group.skipped),
                # the updates that went after waiting, by why (each counted once a reason)
                "waited_updates": dict(auto_group.waited),
                "selection_kept": auto_group.selection_kept,
                "selection_changed": auto_group.selection_changed,
                "buildings_added": auto_group.buildings_added,
                # the buildings' updates: held like the army's (deviation 235)
                "buildings_skipped_steps": dict(auto_group.buildings_due.skipped),
                "buildings_waited_updates": dict(auto_group.buildings_due.waited),
                # SelectionWrap's requests by how the selection came back (buildings on)
                "wrapped": dict(auto_group.wrapped),
            },
            "reports": {**behavior_reports(copilot.hooks), **reinforce_report(copilot)},
        }
    )


def reinforce_report(copilot: Copilot) -> dict[str, dict[str, Any]]:
    """The Computer's reinforcements (copilot/reinforce.py, deviation 264), in a game that
    may have them (a person's, or the scenario's): what was sent, when, how much."""
    reinforce = copilot.reinforce
    if not reinforce.allowed and not reinforce.sent:
        return {}
    return {"reinforce": reinforce.report()}


def behavior_reports(hooks: Hooks) -> dict[str, dict[str, Any]]:
    """Race hook: a behavior with a `report()` method (a dict; its "line", if any, is printed in
    the summary: Zerg's queens and creep) adds it under summary["reports"]. A report that fails
    is left out: the game's summary must still be written."""
    out: dict[str, dict[str, Any]] = {}
    for behavior_id, reports in hooks.report:
        try:
            out[behavior_id] = dict(reports.report())
        except Exception as error:  # the summary comes first
            out[behavior_id] = {"error": f"{type(error).__name__}: {error}"}
    return out
