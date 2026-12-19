"""The per-step pipeline of section 3, without burnysc2: Snapshot in, commands out through the
ledger's sink. `CopilotBot` (copilot/bot.py) builds the Snapshot and draws the overlay around it.

`Copilot.step` runs the stages, one method each, in this order, so that a human override is
handled before any new takeover:
  1 Snapshot (given): the supply count (telemetry), the buildings of ours lost (`_danger`:
    where the copilot's buildings must not go, copilot/macro/danger.py, deviation 295), then
    SC2's answers to the last step's commands (`_answers`: orders refused)
  2 `_intent`: IntentDetector -> LeaseManager.human_override (take-backs) and
    keep_through_group_order (a group a-move keeps the lease); the behaviors' human-order hooks
  3 Controls: queued switches, chat commands, hotkeys (copilot/control/commands.py)
  4 `_tick`: LeaseManager.tick (ends leases, sends restores)
  5 `_acquire`: find_triggers / try_acquire
    then the Budget's holds (`_end_holds`), remind mode and notices, auto_group
  7 `_coach`: the coach's rules -> the voice queue (section 8). It runs here, before 6, as it
    always has: section 3 lists it after; then `_reinforce` (copilot/reinforce.py, deviation
    264): remind's question or auto's reinforcements for the Computer after a won fight
  6 `_issue`: Behavior.step -> CommandLedger.issue
  9 `_after`: the bases / state samples, the voice queue pumped, its lines recorded
Overlay (8) is the bot's; the telemetry's records and the summary are copilot/telemetry/
recorder.py's. The coach runs whether the master switch is on or off: the kill switch is about
units, mute is about the voice.
"""

from __future__ import annotations

import contextlib
import time
import traceback
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any, TypeVar

from copilot.coach import rules_build
from copilot.coach.build_tracker import BuildOrder, BuildStatus
from copilot.coach.facts import GameFacts
from copilot.coach.key_path import key_items
from copilot.coach.library import Library, choose_build, load_library
from copilot.coach.messages import Messages, load_messages
from copilot.coach.rules import Coach
from copilot.coach.voice import NullSpeaker, Outcome, Speaker
from copilot.config import RANDOM, Config, RaceConfig
from copilot.control.auto_group import AutoGroup
from copilot.control.commands import ControlHandler
from copilot.control.listing import Switch
from copilot.control.names import shared_first
from copilot.control.switches import MACRO_IDS, SwitchBoard
from copilot.intent.detector import Detection, IntentDetector
from copilot.lease.ledger import SELECT_TOGGLE, CommandLedger, CommandSink
from copilot.lease.manager import Ended, LeaseManager
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.auto_worker import AutoWorker
from copilot.macro.base import Hold, MacroBase, NextStep
from copilot.macro.danger import Danger
from copilot.micro.base import Behavior, BehaviorBase, ModedBehavior, Services
from copilot.micro.hooks import Hooks
from copilot.micro.registry import build_behaviors
from copilot.micro.strength import Strength
from copilot.races import RaceProfile, get_race, non_army_types
from copilot.reinforce import Reinforce, Spawn, all_unit_names
from copilot.snapshot import Snapshot, UnitView, distance
from copilot.telemetry.log import NullTelemetry, Telemetry
from copilot.telemetry.recorder import (
    StepRecorder,
    behavior_reports,
    game_summary,
    mark_record,
)
from copilot.telemetry.runlog import RUN_LOG
from copilot.telemetry.state import mark_text
from copilot.telemetry.summary import RunStats

T = TypeVar("T")
NOTICE_S = 6.0  # how long "Marked 3:12" stays on the screen (game seconds)


class _GuardedDone:
    """The lease manager's view of a behavior's `done`, through Copilot._guarded: an error
    ends that lease (True) and switches the behavior off; its other leases end DISABLED."""

    def __init__(self, copilot: Copilot, behavior_id: str, behavior: Behavior) -> None:
        self.copilot, self.behavior_id, self.behavior = copilot, behavior_id, behavior

    def done(self, unit: Any, lease: Lease, snap: Snapshot) -> bool:
        return self.copilot._guarded(
            self.behavior_id, snap, True, self.behavior.done, unit, lease, snap
        )


def target_info(snap: Snapshot, tag: int | None, unit: UnitView | None = None) -> str:
    """The command's target unit as the snapshot sees it, for the ledger's telemetry: its type
    and whose, flying, burrowed, hurt; "unseen" when it is not in the snapshot. With `unit`
    (the one ordered): what it was doing, "had <ability> on <target>"."""
    if tag is None:
        return ""
    had = ""
    if unit is not None and unit.order is not None:
        o = unit.order
        other = o.target_tag or ("point" if o.target_point else "-")
        on = "same" if o.target_tag == tag else other
        had = f"; had {o.ability_id} on {on}"
    own = snap.own.get(tag)
    seen = own or next((e for e in snap.enemies if e.tag == tag), None)
    if seen is None:
        kind = "neutral" if tag in snap.positions else "unseen"
        return kind + had
    flags = [
        "own" if own is not None else "enemy",
        "flying" if seen.is_flying else "",
        "burrowed" if seen.is_burrowed else "",
        # in the observation, but no vision of its spot (deviation 104)
        "out_of_vision" if tag in snap.enemy_unseen else "",
        f"hp {seen.health_percentage:.2f}",
    ]
    return " ".join([seen.type_name, *(f for f in flags if f)]) + had


def chat_line(text: str, keys: str | None) -> str:
    """A build step for the game chat: build_next's Chinese words, then the hotkeys in
    brackets ("[B B]"). Chat shows Chinese; the copilot reads only `!` messages, so its own
    lines coming back in the chat are ignored."""
    return f"{text} [{keys}]" if keys else text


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
        speaker: Speaker | None = None,
        messages: Messages | None = None,
        build: BuildOrder | None = None,
        library: Library | None = None,
        micro_only: bool = False,
        isolate_errors: bool = False,
    ) -> None:
        """The race played (cfg.game.race) must have a RaceProfile (copilot/races/): a race
        without one raises RaceNotSupported here, before the game starts. `micro_only`: only
        the micro behaviors, no macro and a silent coach, for any race (a scenario that tests
        micro with a race the copilot does not support yet: `scenario blink`)."""
        # isolate_errors (game.behavior_errors, the bot decides): an exception inside one
        # behavior switches that behavior off for the game instead of ending it (see _guarded)
        self.isolate_errors = isolate_errors
        self.behavior_errors: dict[str, int] = {}
        self._announced_errors: set[str] = set()
        self.race: RaceProfile | None = None if micro_only else get_race(cfg.game.race)
        cfg = cfg.for_race()  # the race's behaviors / macro overrides (config/races/)
        self.cfg = cfg
        self.speaker: Speaker = speaker if speaker is not None else NullSpeaker()
        self.messages = (
            messages
            if messages is not None
            else load_messages(race=cfg.game.race, language=cfg.game.language)
        )
        self.telemetry: Telemetry = telemetry if telemetry is not None else NullTelemetry()
        self.stats = RunStats()
        if behaviors is None:
            self.behaviors = build_behaviors(cfg, self.race)
            built = {
                b.id: b.macro_cfg.mode
                for b in self.behaviors.values()
                if isinstance(b, ModedBehavior)
            }
            # the shared ones in their usual order (!status, overlay), then the race's own
            order = shared_first(built, MACRO_IDS)
            self.switches = SwitchBoard(cfg, {m: built[m] for m in order})
        else:  # tests: the shared switches
            self.behaviors = behaviors
            self.switches = SwitchBoard(cfg)
        # never army (the bot puts them on every Snapshot): ours, and the opponents' (2v2:
        # both of them, copilot/teams.py)
        self.non_army = non_army_types(cfg.game.race)
        self.enemy_non_army = frozenset().union(
            *(non_army_types(o.race) for o in cfg.game.lineup()[1])
        )
        self.manager = LeaseManager(
            cfg.lease,
            step_loops=cfg.game.game_step,
            on_event=self.event,
            armed=cfg.threats.weapon_ranges,  # a carrier's a-move restored as an attack (312)
        )
        self.ledger = CommandLedger(
            sink,
            self.manager.is_leased,
            cfg.lease.ledger_match_loops,
            on_event=self.event,
            keep_recent=cfg.telemetry.mark_commands,
        )
        self.detector = IntentDetector(
            cfg.intent,
            self.ledger,
            group_min_units=cfg.lease.group_order_min_units,
            group_keeps=cfg.lease.group_order_keep_ids,
        )
        if build is None and cfg.coach.build:
            build = choose_build(cfg.coach.build, cfg.game.race, cfg.game.opponent.race, {})
        if build is not None and build.race != cfg.game.race:
            raise ValueError(f"build {build.name!r} is for {build.race}, you play {cfg.game.race}")
        if build is not None:  # its words in the game's language (zh: as it is)
            build = build.localized(cfg.game.language)
        coach_class = (self.race.coach if self.race is not None else None) or Coach
        # micro_only may play a race without settings (random): an empty RaceConfig then
        settings = cfg.race if self.race is not None else cfg.races.get(cfg.game.race)
        self.coach = coach_class(
            cfg.coach, self.messages, self.race, settings or RaceConfig(), build=build
        )
        library = library if library is not None else load_library()
        self.library = library.localized(cfg.game.language)  # !build KEY speaks it too
        mine = self.library.for_race(cfg.game.race)
        self.coach.also_want(
            {i for b in mine for i in b.unit_items()} | {u for b in mine for u, _ in b.army},
            {i for b in mine for i in b.upgrade_items()},
        )
        # the builds build_pause's line may name (deviation 366): 1v1 against a known race,
        # those meant for it, as the start window lists them; else all of the race's, a build
        # meant for one of the opponents' races first
        enemies = frozenset(o.race for o in cfg.game.lineup()[1])
        one_known = cfg.game.mode == "1v1" and RANDOM not in enemies
        self.coach.suggest_pool = [b for b in mine if enemies & set(b.vs)] if one_known else mine
        self.coach.suggest_meant = enemies
        # the game data: the bot reads it in on_start (set_facts), after this; the behaviors'
        # Services read it when they call
        self.facts: GameFacts = self.coach.facts
        self.services = Services(
            value_of=lambda name: self.facts.values.get(name),
            cost_of=lambda name: self.facts.costs.get(name),
            build_time=lambda name: self.facts.times.get(name),
            build_step=self._build_step,
            key_path=self._key_path,
            assist_mode=self.switches.mode,
            gas_soon=self.coach.gas_soon,
            gas_wait=self.coach.gas_wait,
            production_rate=self.coach.production_rate,
            idle_burst=self.coach.idle_burst,
            behaviors=self.behaviors,
            lease_of=self.manager.leases.get,
            tag_state=self.manager.state,
            messages=self.messages,
            danger=lambda: self.danger,  # made below; read when a behavior asks
            enabled=self.switches.enabled,
            leaves=self.manager.leaves,  # a worker he has selected: pick another (348)
        )
        # each behavior takes what it needs (BehaviorBase.wire; a test's stand-in has none)
        for behavior in self.behaviors.values():
            if isinstance(behavior, BehaviorBase):
                behavior.wire(self.services)
        # the coach's plan weighs the armies as auto_join weighs a fight (deviation 178)
        self.coach.strength = Strength.of_config(cfg.behaviors.auto_join, cfg.threats)
        self.coach.strength.value_of = self.services.value_of
        # remind mode's supply_soon reads auto_supply's look ahead and opening (deviation 171)
        supply = self.behaviors.get("auto_supply")
        if isinstance(supply, AutoSupply):
            self.coach.supply_ahead = supply.ahead
            self.coach.supply_opening = supply.opening
        # remind mode's worker_idle: auto_worker's target and count, so it says what auto would
        # train (a townhall being built counts; deviation 200)
        worker = self.behaviors.get("auto_worker")
        if isinstance(worker, AutoWorker):
            self.coach.worker_target = worker.target
            self.coach.worker_count = worker.worker_count
        # the behaviors' optional hooks, once (copilot/micro/hooks.py), in the behaviors' order
        self.hooks = Hooks.collect(self.behaviors)
        # while a scout of scout_run reports what it sees, the coach's scout does not say it
        # too (2026-12-07); what it saw then is not said again later
        if self.hooks.scouting:
            self.coach.scout_quiet = self.scouting
        # the behaviors' tell-first lines are the coach's to say (copilot/coach/tell.py)
        self.coach.collect_tellers(self.behaviors)
        self.auto_group = AutoGroup(cfg.auto_group)
        # reinforcements for the Computer (copilot/reinforce.py, deviation 264), weighed as
        # auto_join and the plan weigh; the bot allows them in a person's game, gives the
        # enemies (team games too, deviation 368) and sends them
        reinforce_strength = Strength.of_config(cfg.behaviors.auto_join, cfg.threats)
        reinforce_strength.value_of = self.services.value_of
        self.reinforce = Reinforce(
            cfg.reinforce,
            reinforce_strength,
            self.messages,
            enemy_names=all_unit_names(cfg.game.language),
            enemy_race=cfg.game.opponent.race,
            ally_non_army=non_army_types("random"),  # an ally may be any race
        )
        self._reinforce_logged = 0  # Reinforce.sent recorded so far (events, chat lines)
        self._chat_out: list[str] = []  # lines for the game chat (the bot sends them)
        # the telemetry's records (copilot/telemetry/recorder.py); `event` is read when it
        # records, as everywhere (a test may replace it)
        # a supply block is something waiting for supply (deviation 213); micro only without a
        # race: 0 supply left, as before
        self.recorder = StepRecorder(
            cfg.telemetry,
            self.race,
            self.telemetry,
            self.stats,
            lambda kind, /, **fields: self.event(kind, **fields),
            waiting=self.coach.supply_waiting if self.race is not None else None,
        )
        # stage 3: the chat commands, hotkeys and queued switches (copilot/control/commands.py);
        # the speaker is read when it speaks (the bot gives the copilot its voice in on_start)
        self.controls = ControlHandler(
            race_name=cfg.game.race,
            race=self.race,
            switches=self.switches,
            behaviors=self.behaviors,
            coach=self.coach,
            auto_group=self.auto_group,
            library=self.library,
            messages=self.messages,
            speaker=lambda: self.speaker,
            event=lambda kind, /, **fields: self.event(kind, **fields),
            mark=self.mark,
            chat=self._chat_out_add,
            reinforce=self.reinforce,
        )
        self.marks: list[dict[str, Any]] = []  # !bug / !mark this game (Copilot.mark)
        # an ASCII line on the screen until a game time (the overlay draws it): "Marked 3:12"
        self.notice: tuple[str, float] | None = None
        # the macro behaviors' shared Budget: what it holds now, for the screen (Save 100: ...)
        self.budget = next(
            (b.budget for b in self.behaviors.values() if isinstance(b, MacroBase)), None
        )
        self.holds: list[Hold] = []
        # the snapshot of the last step (scenarios read the copilot's own numbers from it)
        self.last_snapshot: Snapshot | None = None
        # buildings of ours lost lately and the enemies in reach: where placement.py puts no
        # building (deviation 295)
        self.danger = Danger(cfg.macro.placement, cfg.threats.weapon_ranges)
        self.start_supply: float | None = None  # supply used at the first step (Z46)

    def event(self, kind: str, /, **fields: Any) -> None:
        self.telemetry.emit(kind, **fields)
        self.stats.emit(kind, **fields)

    def set_facts(self, facts: GameFacts) -> None:
        """The game data, once the game has started (the bot reads it in on_start): the
        behaviors read it through their Services, and the coach gets it."""
        self.facts = facts
        self.coach.set_facts(facts)

    # ------------------------------------------------------------ controls (stage 3)

    def queue_switch(self, behavior_id: str | None, on: bool) -> None:
        """Flip a behavior switch (None: the master switch) at the next step's Controls stage."""
        self.controls.queue_switch(behavior_id, on)

    def switch_list(self) -> list[Switch]:
        """Every switch this game has, with its state and chat word (ControlHandler's)."""
        return self.controls.switch_list()

    def _chat_out_add(self, lines: list[str]) -> None:
        self._chat_out += lines

    # ------------------------------------------------------------ the step

    def _build_step(self) -> NextStep | None:
        """The build's current step for a behavior (the coach's last update, a step old), its
        cost from the game data. None without a build or once every step is done. Before the
        coach's first update of the game or of a new build (the coach runs after the
        behaviors): the tracker's current step in this snapshot, worked out without changing
        it, so a 12 pool keeps its minerals from the first frame (Z46; before, auto_worker
        made a drone on it)."""
        status = self.coach.status
        if status is None:
            status = self._peek_status()
        if status is None or status.current is None:
            return None
        step = status.current
        minerals, vespene = self.facts.costs.get(step.item, (0, 0))
        start = self.start_supply
        return NextStep(
            step.item,
            step.supply,
            step.time_s,
            int(minerals),
            int(vespene),
            status.due_for_s,
            index=step.index,
            supply_cost=self.facts.supply.get(step.item, 0.0) if step.kind == "unit" else 0.0,
            at_start=step.supply is not None and start is not None and step.supply <= start,
        )

    def _key_path(self, snap: Snapshot) -> dict[str, str]:
        """What the build and its plan's next phase wait for (copilot/coach/key_path.py;
        auto_chrono, deviation 340): the coach's build and plan as the coach left them; the
        plan alone while the build's prompts are paused (build_pause, deviation 366)."""
        plan = self.coach.plan
        nxt = plan.at + 1 if plan is not None else 0
        phase = plan.phases[nxt] if plan is not None and nxt < len(plan.phases) else None
        build = None if self.coach.build_paused else self.coach.build
        return dict(key_items(build, phase, snap))

    def _peek_status(self) -> BuildStatus | None:
        """The build's status in the last snapshot without the coach's update (BuildTracker
        .peek), with the steps the coach leaves to auto_supply skipped as it does."""
        tracker, snap = self.coach.tracker, self.last_snapshot
        if tracker is None or snap is None:
            return None
        auto_supply = self.switches.mode("auto_supply") == "auto"
        return tracker.peek(snap, rules_build.skipper(self.coach, auto_supply))

    def step(self, snap: Snapshot, hotkeys: Sequence[str] = ()) -> StepReport:
        """One pipeline step, its stages in the module docstring's order. `hotkeys`: action
        names pressed since the last step."""
        self.last_snapshot = snap
        if self.start_supply is None:
            self.start_supply = snap.supply_used
        self.recorder.supply(snap)
        self._danger(snap)
        self._answers(snap)
        report = self._intent(snap)
        master_was_on = self.switches.master
        self.controls.step(snap, hotkeys)
        report.ended = self._tick(snap, master_was_on)
        report.acquired = self._acquire(snap)
        self._end_holds(snap)
        if self.switches.master:
            self._remind(snap)
            self._notices(snap)
        self._auto_group(snap)
        self._coach(snap)
        self._reinforce(snap)
        report.issued = self._issue(snap)
        self._after(snap)
        return report

    def _danger(self, snap: Snapshot) -> None:
        """The buildings of ours lost since the last step (Danger.watch): a `building_lost`
        event each; placement.py keeps new buildings away from them for a while."""
        for lost in self.danger.watch(snap):
            spot = (round(lost.spot[0], 1), round(lost.spot[1], 1))
            self.event("building_lost", loop=snap.loop, unit_type=lost.type_name, spot=spot)

    def _answers(self, snap: Snapshot) -> None:
        """The ledger's new frame, with SC2's answers to the last step's commands: a unit that
        cannot take the order is left alone a while; an order refused for its target goes to
        the behavior that sent it."""
        self.ledger.begin_frame(snap.loop, snap.positions, snap.dead, snap.enemy_unseen)
        for refused_tag, whose, result in self.ledger.note_errors(snap.errors, snap.loop):
            # a unit that cannot take the order (stasis, NotSupported): left alone a while
            self.manager.game_refused(refused_tag, result, whose, snap, self.ledger)
        for refused_on, whose, result in self.ledger.refused_targets:
            # an order refused for its target (CantTargetInvulnerableUnits: kite, 2026-11-25)
            refused = self.hooks.refused_target.get(whose)
            if refused is not None:
                on_refused = refused.note_refused_target
                self._guarded(whose, snap, None, on_refused, refused_on, result, snap.loop)

    def _intent(self, snap: Snapshot) -> StepReport:
        """Stage 2: the human's orders this step take their units back (human_override), and
        the behaviors that listen hear of them; a group a-move on the ground keeps its leases
        (any other group order takes back: deviation 355)."""
        started = time.perf_counter()
        detection = self.detector.detect(snap, self.manager.leases)
        self.add_part_ms("detect", started)
        report = StepReport(detection)
        self.recorder.detection(detection, snap, self.detector.is_group, self.detector.keeps)
        report.overridden = self.manager.human_override(
            detection.tags, snap, detection.sources, detection.details, detection.group_taken
        )
        self.ledger.block(detection.tags)
        for toggle in snap.toggles:
            if toggle.ability_id == SELECT_TOGGLE:  # the sink selecting (auto_group buildings)
                continue
            human, _ = self.ledger.split_toggle(toggle)
            mine = sorted(t for t in human if t in snap.own)
            if mine:
                self.auto_group.note_human(toggle.game_loop)  # an action of his that landed
                self.event("human_toggle", loop=snap.loop, ability=toggle.ability_id, tags=mine)
                for listener_id, toggles in self.hooks.human_toggles:
                    on_toggle = toggles.note_human_toggles
                    self._guarded(listener_id, snap, None, on_toggle, toggle.ability_id, mine)
        for observed in detection.human_commands:
            # auto_group updates right after his command lands (copilot/control/auto_group.py)
            self.auto_group.note_human(observed.game_loop, observed.queue)
            for tag in observed.unit_tags:
                if tag not in snap.own:
                    continue
                for listener_id, listener in self.hooks.human_command:
                    on_command = listener.note_human_command
                    self._guarded(listener_id, snap, None, on_command, tag, observed, snap.loop)
        for tag in detection.stalled:
            lease = self.manager.leases.get(tag)
            if lease is not None:
                lease.resend = True
        for tag, observed in detection.group_kept.items():
            if self.manager.keep_through_group_order(tag, observed, snap):
                report.group_kept.append(tag)
        return report

    def _tick(self, snap: Snapshot, master_was_on: bool) -> list[Ended]:
        """Stage 4: the leases that end (done, timed out, dead, switched off), restored."""
        done_checks = {bid: _GuardedDone(self, bid, b) for bid, b in self.behaviors.items()}
        started = time.perf_counter()
        ended = self.manager.tick(snap, done_checks, self.switches, self.ledger)
        self.add_part_ms("lease_tick", started)  # with the behaviors' done(): counted twice
        if master_was_on and not self.switches.master:
            # Gate G2: no lease may survive the frame the kill switch went off in.
            self.event("kill_switch", loop=snap.loop, leases_left=len(self.manager.leases))
        return ended

    def _acquire(self, snap: Snapshot) -> list[int]:
        """Stage 5 (master switch on): each switched-on behavior's requests, in priority
        order, through the lease manager; a refused one goes back to its note_rejected."""
        acquired: list[int] = []
        if not self.switches.master:
            return acquired
        for behavior_id, candidate in self.behaviors.items():
            if not self.switches.enabled(behavior_id):
                continue
            none: list[LeaseRequest] = []
            requests = self._guarded(behavior_id, snap, none, candidate.find_triggers, snap)
            rejected = self.hooks.rejected.get(behavior_id)
            for request in requests:
                decision = self.manager.try_acquire(request, snap, self.switches)
                if decision.accepted:
                    acquired.append(request.tag)
                elif rejected is not None:  # e.g. auto_gas asks for another worker
                    on_rejected = rejected.note_rejected
                    self._guarded(
                        behavior_id, snap, None, on_rejected, request, decision.rule, snap.loop
                    )
        return acquired

    def _auto_group(self, snap: Snapshot) -> None:
        """auto_group's UI actions (master switch on and it enabled), sent by the ledger."""
        if not (self.switches.master and self.auto_group.enabled):
            return
        actions, record = self.auto_group.step(snap)
        if self.auto_group.outcome is not None:  # the last update changed the selection
            self.event("auto_group_selection", loop=snap.loop, **self.auto_group.outcome)
        if actions and self.ledger.send_ui(actions) and record is not None:
            self.event("auto_group", loop=snap.loop, **record)
        built, record = self.auto_group.buildings(snap)
        if built and self.ledger.send_ui(built) and record is not None:
            self.event("auto_group_buildings", loop=snap.loop, **record)

    def _coach(self, snap: Snapshot) -> None:
        """Stage 7: the coach's rules (on or off with the master switch), their lines to the
        voice queue and build_next's to the game chat; each build step done, an event."""
        modes = self.switches
        short = self.hooks.money_short  # auto_supply's (occasion, item)
        self.coach.money_short = short.money_short if short is not None else None
        # build_afford: the money the copilot does not hold after this step (deviation 179)
        self.coach.money_free = self.budget.left(snap) if self.budget is not None else None
        started = time.perf_counter()
        said = self.coach.step(snap, modes.mode("auto_supply"), modes.mode("auto_worker"))
        self.add_part_ms("coach", started)
        for reminder in said:
            still = partial(self.coach.still_true, reminder) if reminder.steps else None
            self.speaker.say(
                reminder.text,
                priority=reminder.priority,
                rule=reminder.rule,
                keys=reminder.keys,
                still=still,
            )
            if reminder.rule == "build_next" and self.cfg.coach.chat_next:
                line = chat_line(reminder.text, reminder.shown_keys or reminder.keys)
                self._chat_out.append(line)
                self.event("coach_chat", loop=snap.loop, text=line)
        record, self.coach.map_record = self.coach.map_record, None
        if record is not None:  # the bases this map gives us, the steps not on it (dev. 313)
            self.event("map_bases", loop=snap.loop, **record)
        paused, self.coach.pause_record = self.coach.pause_record, None
        if paused is not None:  # the build's prompts paused (build_pause, deviation 366)
            self.event("build_pause", loop=snap.loop, **paused)
            RUN_LOG.note(f"build_pause {paused.get('from')} (named: {paused.get('key')})")
        for build_step in self.coach.drain_completed():
            self.event(
                "build_step",
                loop=snap.loop,
                index=build_step.index,
                item=build_step.item,
                time=round(snap.time, 1),
                supply=snap.supply_used,
            )

    def _reinforce(self, snap: Snapshot) -> None:
        """After the coach (deviation 264): remind's question or auto's reinforcements after a
        won fight, said; each reinforcement queued this step (by !reinforce too) a `reinforce` event
        and its line in the game chat. The bot sends them after the step (Reinforce.drain).
        Reinforce's records (drain_log, deviation 369) an event each: `reinforce_request` (every
        request's outcome), `reinforce_enemy` (out or back in), `reinforce_ask_skipped`."""
        started = time.perf_counter()
        reinforce = self.reinforce
        line = reinforce.step(snap)
        if line is not None:
            self.speaker.say(line, priority=70, rule="reinforce")
        fresh = reinforce.sent[self._reinforce_logged :]
        if line is not None and not fresh:  # the question (remind)
            f = reinforce.fight
            self.event(
                "reinforce_ask",
                loop=snap.loop,
                killed=round(f.killed),
                lost=round(f.lost),
                ours=round(f.ours),
                theirs=round(f.theirs),
            )
        # each request's outcome (sent or refused, why), an enemy out or back in, a question
        # not asked: the run folder says why (deviation 369; !reinforce typed this step too)
        for kind, record in reinforce.drain_log():
            self.event(kind, **record)
            if kind != "reinforce_ask_skipped":
                RUN_LOG.note(f"{kind} {record}")
        by_request: dict[int, list[Spawn]] = {}  # a team game's request: a spawn per enemy
        for spawn in fresh:
            self.event("reinforce", **spawn.record())
            by_request.setdefault(spawn.request, []).append(spawn)
            RUN_LOG.note(f"reinforce {spawn.record()}")
        for spawns in by_request.values():  # one chat line a request
            self._chat_out.append(reinforce.chat_line(*spawns))
        self._reinforce_logged = len(reinforce.sent)
        self.add_part_ms("reinforce", started)

    def _issue(self, snap: Snapshot) -> list[tuple[int, Command]]:
        """Stage 6: one command per active lease from its behavior, through the ledger (not
        the same command again; a group order replaced it in the game: sent again). Nothing to a
        worker the human has selected (LeaseManager.withholds, deviation 348)."""
        issued_now: list[tuple[int, Command]] = []
        for lease in self.manager.active():
            unit = snap.own.get(lease.tag)
            behavior = self.behaviors.get(lease.behavior)
            if unit is None or behavior is None or self.manager.withholds(lease, snap):
                continue
            command = self._guarded(lease.behavior, snap, None, behavior.step, unit, lease, snap)
            if command is None or self._repeats_last(command, lease):
                continue
            reassert = lease.following_group_order()
            target = snap.positions.get(command.target_tag) if command.target_tag else None
            issued = self.ledger.issue(
                lease.tag,
                command,
                snap.loop,
                snap.step,
                target,
                behavior=lease.behavior,
                target_info=target_info(snap, command.target_tag, unit),
            )
            if issued is not None:
                lease.last_issued = issued
                lease.resend = False
                issued_now.append((lease.tag, command))
                if reassert:
                    self.event(
                        "group_order_reassert",
                        loop=snap.loop,
                        tag=lease.tag,
                        behavior=lease.behavior,
                        ability=command.ability_id,
                    )
        return issued_now

    def _after(self, snap: Snapshot) -> None:
        """Stage 9: the telemetry's samples; the voice queue pumped (last, every step), the
        lines it said recorded and sent to the game chat."""
        self.recorder.sample(snap, self.manager.leases.values(), self.holds)
        self.speaker.pump()
        outcomes = self.speaker.drain_outcomes()
        self.recorder.voice(outcomes, snap)
        self._chat_spoken(outcomes, snap)

    def _chat_spoken(self, outcomes: Sequence[Outcome], snap: Snapshot) -> None:
        """voice.chat (Steven, 2026-11-29: "有些时候我听不清楚"): each line the voice started
        goes to the game chat as it starts, in the voice's language, the keys in brackets as
        a build step's. Not: a line the queue dropped (the chat says what he heard); a build
        step chat_next sent when the coach said it; a line already going to the chat this
        step (!status's first line). voice.chat steps (the default; deviation 344, Steven,
        2026-12-16: "也精简"): only the lines of voice.chat_rules' coach rules, the rest voice
        only; all: every line; off: none."""
        mode = self.cfg.voice.chat
        if mode == "off":
            return
        rules = set(self.cfg.voice.chat_rules) if mode == "steps" else None
        for outcome in outcomes:
            if not outcome.spoken:
                continue
            if rules is not None and outcome.rule not in rules:
                continue  # voice only
            if outcome.rule == "build_next" and self.cfg.coach.chat_next:
                continue
            words = outcome.words if outcome.words is not None else outcome.text
            line = chat_line(words, outcome.keys)
            if line in self._chat_out:
                continue
            self._chat_out.append(line)
            self.event("voice_chat", loop=snap.loop, rule=outcome.rule, text=line)

    def _end_holds(self, snap: Snapshot) -> None:
        """What the Budget holds after the behaviors looked (for the screen), and each hold
        that ended (a `hold` event with its length; Steven, 2026-11-24: as short as possible)."""
        if self.budget is None:
            return
        self.holds = self.budget.holds(snap)
        for who, item, seconds in self.budget.end_step(snap):
            self.event("hold", loop=snap.loop, behavior=who, item=item, seconds=seconds)

    # ------------------------------------------------------------ !bug: mark this moment

    def mark(
        self, note: str, snap: Snapshot, source: str = "chat", detector: str | None = None
    ) -> dict[str, Any]:
        """Steven types `!bug <note>` (or `!mark`) when he sees the copilot do something wrong
        (2026-11-24): a `mark` event with the game time, his note and the state then
        (copilot/telemetry/recorder.py `mark_record`), the same in copilot.log, "Marked 3:12"
        on the screen (ASCII only, S4) and the post-game summary lists it, to find it in the
        replay. `detector`: a mark the test rig's simulated player made by itself (copilot
        simtest, deviation 165): `auto` true and the detector's name, and nothing is said."""
        mark = mark_record(self, note, snap, source)
        if detector is not None:
            mark["auto"], mark["detector"] = True, detector
        self.marks.append(mark)
        self.event("mark", **mark)
        RUN_LOG.note(mark_text(mark))
        text = f"Marked {mark['clock']} (#{mark['n']}): in the log and the summary"
        self.notice = (text, snap.time + NOTICE_S)
        if detector is None:
            self.speaker.say(self.messages.reminder("marked"), urgent=True)
        return mark

    def notice_line(self, now: float) -> str | None:
        """The overlay's notice line while it lasts."""
        if self.notice is None or now > self.notice[1]:
            return None
        return self.notice[0]

    def drain_chat(self) -> list[str]:
        """Lines for the game chat since the last call (the bot sends them after the step:
        an awaited request, outside the timed pipeline)."""
        out, self._chat_out = self._chat_out, []
        return out

    def _remind(self, snap: Snapshot) -> None:
        """Macro behaviors in remind mode speak instead of acting (deviation 36), through the
        coach's queue at the default priority. auto_supply has no remind of its own: the
        coach's supply_soon / supply_blocked speak whenever it is not on auto."""
        for behavior_id, mode in self.switches.modes():
            if mode != "remind":
                continue
            reminds = self.hooks.remind.get(behavior_id)
            if reminds is None:
                continue
            key = self._guarded(behavior_id, snap, None, reminds.remind, snap)
            if key is not None:
                # its own words for this line (auto_chrono: the building and what for), else
                # the key's
                words = self.hooks.words_of(behavior_id) or self.messages.reminder(key)
                self.speaker.say(words, priority=50, rule=key)
                screen = self.hooks.screen_of(behavior_id)  # its ASCII numbers (auto_gas)
                if screen is not None:
                    self.coach.show(screen, snap.time)

    def scouting(self) -> bool:
        """A behavior's scout is out and says what it sees (scout_run; Coach.scout_quiet)."""
        return any(scout.reporting() for _, scout in self.hooks.scouting)

    def _notices(self, snap: Snapshot) -> None:
        """A switched-on behavior with `notice(snap)` (unseen_fire: "高地上有看不见的敌人") says
        its line through the coach's queue when it gives a reminder key (it keeps its own
        cooldown), with its ASCII `screen` text; not while the coach is off (deviation 106).
        Then the lines a behavior makes up (`say_lines`: scout_run's report)."""
        for behavior_id, notices in self.hooks.notice:
            if not self.switches.enabled(behavior_id):
                continue
            key = self._guarded(behavior_id, snap, None, notices.notice, snap)
            if key is None or not self.coach.enabled:
                continue
            self.speaker.say(self.messages.reminder(key), priority=60, rule=key)
            screen = self.hooks.screen_of(behavior_id)
            if screen is not None:
                self.coach.show(screen, snap.time)
        # words a behavior makes up itself (scout_run's report): said with the coach off too,
        # as they answer the player's own key; muting the voice silences them
        for behavior_id, says in self.hooks.lines:
            if not self.switches.enabled(behavior_id):
                continue
            none: list[tuple[str, str]] = []
            for rule, text in self._guarded(behavior_id, snap, none, says.say_lines, snap):
                self.speaker.say(text, priority=60, rule=rule)

    # ------------------------------------------------------------ one behavior's error

    def _guarded(
        self, behavior_id: str, snap: Snapshot, default: T, call: Callable[..., T], *args: Any
    ) -> T:
        """call(*args), and with isolate_errors an exception switches that behavior off for
        the game (behavior_failed) and gives `default`; without, it raises (tests, scenarios)."""
        started = time.perf_counter()
        try:
            if not self.isolate_errors:
                return call(*args)
            try:
                return call(*args)
            except Exception as error:
                self.behavior_failed(behavior_id, snap, error)
                return default
        finally:
            self.add_part_ms(behavior_id, started)

    def behavior_failed(self, behavior_id: str, snap: Snapshot, error: Exception) -> None:
        """Log it with its traceback, switch the behavior off (its leases end at the next
        tick, DISABLED, with their restore), and say so once a game."""
        self.behavior_errors[behavior_id] = self.behavior_errors.get(behavior_id, 0) + 1
        text = traceback.format_exc()
        self.event(
            "behavior_error",
            loop=snap.loop,
            behavior=behavior_id,
            error=f"{type(error).__name__}: {error}",
            traceback=text,
        )
        RUN_LOG.note(f"{behavior_id} failed, switched off for this game:\n{text}", "err")
        if self.switches.has_mode(behavior_id):
            self.switches.set_mode(behavior_id, "off")
        else:
            with contextlib.suppress(KeyError):
                self.switches.set(behavior_id, False)
        if behavior_id not in self._announced_errors:
            self._announced_errors.add(behavior_id)
            name = self.messages.name(behavior_id)
            self.speaker.say(
                self.messages.reminder("behavior_error").format(name=name), urgent=True
            )

    def _repeats_last(self, command: Command, lease: Lease) -> bool:
        last = lease.last_issued
        if last is None or lease.resend or lease.following_group_order():
            return False  # a group order replaced the bot's command in the game: send again
        sent = last.command
        if sent.ability_id != command.ability_id or sent.target_tag != command.target_tag:
            return False
        if sent.target_point is None or command.target_point is None:
            return sent.target_point is None and command.target_point is None
        moved = distance(sent.target_point, command.target_point)
        return moved < self.cfg.lease.reissue_min_distance

    # ------------------------------------------------------------ timing and summary
    # copilot/telemetry/recorder.py keeps them; these are the copilot's side, which the bot,
    # scenarios and tests call

    @property
    def part_ms(self) -> dict[str, float]:
        """Where on_step's time goes: total ms per part this game (StepRecorder.part_ms)."""
        return self.recorder.part_ms

    def add_part_ms(self, part: str, started: float) -> None:
        """Time since `started` (perf_counter) to `part` (the summary's step_parts_ms)."""
        self.recorder.add_part_ms(part, started)

    def record_step_ms(self, ms: float, loop: int) -> None:
        self.recorder.record_step_ms(ms, loop)

    def summary(self) -> dict[str, Any]:
        return game_summary(self)

    def reports(self) -> dict[str, dict[str, Any]]:
        """Each behavior's report() for the summary (recorder.behavior_reports)."""
        return behavior_reports(self.hooks)
