"""The per-step pipeline of section 3, without burnysc2: Snapshot in, commands out through the
ledger's sink. `CopilotBot` (copilot/bot.py) builds the Snapshot and draws the overlay around it.

Order (section 3), so that a human override is handled before any new takeover:
  1 Snapshot (given)          2 IntentDetector -> LeaseManager.human_override (take-backs) and
                                keep_through_group_order (group orders keep the lease)
  3 Controls (switches)       4 LeaseManager.tick (ends leases, sends restores)
  5 find_triggers/try_acquire 6 Behavior.step -> CommandLedger.issue
  7 Coach (section 8): rules -> the voice queue; the queue is pumped last, every step
Overlay (8) and telemetry (9) live in the bot and telemetry/. The coach runs whether the
master switch is on or off: the kill switch is about units, mute is about the voice.
"""

from __future__ import annotations

import contextlib
import time
import traceback
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any, TypeVar, cast

from copilot.coach.build_tracker import BuildOrder
from copilot.coach.library import Library, choose_build, load_library
from copilot.coach.messages import Messages, load_messages
from copilot.coach.rules import Coach
from copilot.coach.voice import NullSpeaker, Speaker
from copilot.config import Config, MacroMode, RaceConfig
from copilot.control.auto_group import AutoGroup
from copilot.control.chat import (
    BEHAVIOR_WORDS,
    COACH_WORDS,
    MACRO_WORDS,
    ControlAction,
    hotkey_action,
    parse_chat,
)
from copilot.control.listing import COACH, MACRO, MICRO, Switch, help_chat, status_chat
from copilot.control.switches import (
    COACH_SWITCHES,
    MACRO_IDS,
    SwitchBoard,
    coach_rule_applies,
    coach_rule_on,
    with_coach_rule,
)
from copilot.intent.detector import Detection, IntentDetector
from copilot.lease.ledger import CommandLedger, CommandSink
from copilot.lease.manager import Ended, LeaseManager
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.auto_gas import AutoGas
from copilot.macro.auto_repair import AutoRepair
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.auto_worker import AutoWorker
from copilot.macro.base import Hold, MacroBase, NextStep
from copilot.micro.base import Behavior
from copilot.micro.behaviors.auto_join import AutoJoin
from copilot.micro.registry import build_behaviors
from copilot.micro.strength import Strength
from copilot.races import RaceProfile, get_race, non_army_types
from copilot.snapshot import Snapshot, UnitView, distance
from copilot.telemetry.bases import base_sample
from copilot.telemetry.log import NullTelemetry, Telemetry
from copilot.telemetry.runlog import RUN_LOG, clock_text
from copilot.telemetry.state import (
    command_rows,
    hold_rows,
    lease_rows,
    mark_text,
    state_sample,
)
from copilot.telemetry.summary import RunStats, percentiles

T = TypeVar("T")
COACH_LINES_KEPT = 5  # the coach's last lines, for a `!bug` mark
NOTICE_S = 6.0  # how long "Marked 3:12" stays on the screen (game seconds)


class _GuardedDone:
    """The lease manager's view of a behavior's `done`, through Copilot._guarded: an error
    ends that lease (True) and switches the behavior off; its other leases end DISABLED."""

    def __init__(self, copilot: Copilot, behavior_id: str, behavior: Behavior, snap: Snapshot):
        self.copilot, self.behavior_id, self.behavior, self.snap = (
            copilot,
            behavior_id,
            behavior,
            snap,
        )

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
        self.messages = messages if messages is not None else load_messages(race=cfg.game.race)
        self.telemetry: Telemetry = telemetry if telemetry is not None else NullTelemetry()
        self.stats = RunStats()
        if behaviors is None:
            self.behaviors = build_behaviors(cfg, self.race)
            built = {
                b.id: b.macro_cfg.mode for b in self.behaviors.values() if isinstance(b, MacroBase)
            }
            # the shared ones in their usual order (!status, overlay), then the race's own
            order = [m for m in MACRO_IDS if m in built] + [m for m in built if m not in MACRO_IDS]
            self.switches = SwitchBoard(cfg, {m: built[m] for m in order})
        else:  # tests: the shared switches
            self.behaviors = behaviors
            self.switches = SwitchBoard(cfg)
        words = self.race.chat_words if self.race is not None else {}
        self.macro_words = {**MACRO_WORDS, **words}
        # never army (the bot puts them on every Snapshot): ours, and the opponents' (2v2:
        # both of them, copilot/teams.py)
        self.non_army = non_army_types(cfg.game.race)
        self.enemy_non_army = frozenset().union(
            *(non_army_types(o.race) for o in cfg.game.lineup()[1])
        )
        self.manager = LeaseManager(cfg.lease, step_loops=cfg.game.game_step, on_event=self.event)
        self.ledger = CommandLedger(
            sink,
            self.manager.is_leased,
            cfg.lease.ledger_match_loops,
            on_event=self.event,
            keep_recent=cfg.telemetry.mark_commands,
        )
        self.detector = IntentDetector(
            cfg.intent, self.ledger, group_min_units=cfg.lease.group_order_min_units
        )
        if build is None and cfg.coach.build:
            build = choose_build(cfg.coach.build, cfg.game.race, cfg.game.opponent.race, {})
        if build is not None and build.race != cfg.game.race:
            raise ValueError(f"build {build.name!r} is for {build.race}, you play {cfg.game.race}")
        coach_class = (self.race.coach if self.race is not None else None) or Coach
        # micro_only may play a race without settings (random): an empty RaceConfig then
        settings = cfg.race if self.race is not None else cfg.races.get(cfg.game.race)
        self.coach = coach_class(
            cfg.coach, self.messages, self.race, settings or RaceConfig(), build=build
        )
        self.library = library if library is not None else load_library()
        mine = self.library.for_race(cfg.game.race)
        self.coach.also_want(
            {i for b in mine for i in b.unit_items()} | {u for b in mine for u, _ in b.army},
            {i for b in mine for i in b.upgrade_items()},
        )
        # auto_gas watches what waits on gas, with the build's coming gas as a hint (deviation 163)
        gas = self.behaviors.get("auto_gas")
        if isinstance(gas, AutoGas):
            gas.demand = self.coach.gas_soon
            gas.watch = self.coach.gas_wait
        # auto_repair: no repair that costs gas while there is none (test audit, 2026-11-25)
        repair = self.behaviors.get("auto_repair")
        if isinstance(repair, AutoRepair):
            repair.costs = lambda name: self.coach.facts.costs.get(name)
        # auto_join weighs a fight by the game data's unit values (deviation 109)
        join = self.behaviors.get("auto_join")
        if isinstance(join, AutoJoin):
            join.value_of = lambda name: self.coach.facts.values.get(name)
        # Terran's auto_stim keeps the stim when auto_join's weighing says losing (deviation 182)
        stim = self.behaviors.get("auto_stim")
        if isinstance(join, AutoJoin) and hasattr(stim, "fight_odds"):
            stim.fight_odds = join.weigh  # type: ignore[union-attr]
        # the coach's plan weighs the armies as auto_join weighs a fight (deviation 178)
        self.coach.strength = Strength.of_config(cfg.behaviors.auto_join)
        self.coach.strength.value_of = lambda name: self.coach.facts.values.get(name)
        # a race's caster that ranks by value or weighs a fight as auto_join does (Protoss
        # auto_feedback, auto_shade; 2026-11-26). Not auto_join itself: its `join` is its config
        for other in self.behaviors.values():
            if other is join:
                continue
            if hasattr(other, "value_of"):
                other.value_of = lambda name: self.coach.facts.values.get(name)  # type: ignore[attr-defined]
            if hasattr(other, "join") and isinstance(join, AutoJoin):
                other.join = join  # type: ignore[attr-defined]
        # march leaves auto_deploy's units to it (deploy beats march, 2026-11-26; auto_deploy
        # is the Terran session's: wired once it is here)
        march, deploy = self.behaviors.get("march"), self.behaviors.get("auto_deploy")
        if hasattr(march, "deploy_holds") and hasattr(deploy, "holding"):
            march.deploy_holds = deploy.holding  # type: ignore[union-attr]
        # ... and does not deploy an observer (a wait_safe row) in danger: support_safety's,
        # which takes it out of fire first ("挨打时先躲, 部署等它安全", 2026-11-26)
        safety = self.behaviors.get("support_safety")
        if hasattr(deploy, "unsafe") and hasattr(safety, "exposed"):
            deploy.unsafe = safety.exposed  # type: ignore[union-attr]
        # auto_supply looks ahead at what the production buildings take (deviation 169)
        supply = self.behaviors.get("auto_supply")
        if isinstance(supply, AutoSupply):
            supply.production = self.coach.production_rate
            supply.burst = self.coach.idle_burst  # deviation 172
            item = supply.race.supply_item
            supply.build_time = lambda: self.coach.facts.times.get(item)  # deviation 170
            self.coach.supply_ahead = supply.ahead  # remind mode's supply_soon (deviation 171)
            self.coach.supply_opening = supply.opening
        # every race's auto_worker: the build's next step keeps its minerals for a while, a
        # townhall being built counts by its build time (deviation 188; Zerg's Z37, Z39 first)
        worker = self.behaviors.get("auto_worker")
        if isinstance(worker, AutoWorker):
            worker.build_step = self._build_step
            worker.assist_mode = self.switches.mode  # a step another assist makes itself
            worker.build_time = lambda name: self.coach.facts.times.get(name)
        self.auto_group = AutoGroup(cfg.auto_group)
        self._chat_out: list[str] = []  # Chinese build steps for the game chat (the bot sends)
        self._switch_queue: deque[tuple[str | None, bool]] = deque()
        self._perf_window: list[float] = []
        # where on_step's time goes (rule 5): total ms per part this game, the summary's
        # step_parts_ms (each behavior's calls through _guarded; snapshot and overlay: the bot)
        self.part_ms: dict[str, float] = {}
        self._parts_at_perf: dict[str, float] = {}  # part_ms at the last perf event
        self._next_bases_s = 0.0  # the next `bases` sample (telemetry.bases_every_s)
        self._next_state_s = 0.0  # the next `state` sample (telemetry.state_every_s)
        self.marks: list[dict[str, Any]] = []  # !bug / !mark this game (Copilot.mark)
        self._coach_said: deque[dict[str, Any]] = deque(maxlen=COACH_LINES_KEPT)
        # an ASCII line on the screen until a game time (the overlay draws it): "Marked 3:12"
        self.notice: tuple[str, float] | None = None
        # the macro behaviors' shared Budget: what it holds now, for the screen (Save 100: ...)
        self.budget = next(
            (b.budget for b in self.behaviors.values() if isinstance(b, MacroBase)), None
        )
        self.holds: list[Hold] = []
        # the snapshot of the last step (scenarios read the copilot's own numbers from it)
        self.last_snapshot: Snapshot | None = None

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

    def _apply_control(self, action: ControlAction, source: str, snap: Snapshot) -> None:
        """A chat command or hotkey: flip a switch now (this step's tick sees it) and say so."""
        say = self.speaker.say
        on: bool | None
        if action.kind == "master":
            on = not self.switches.master if action.on is None else action.on
            self.switches.set_master(on)
            say(self.messages.copilot_on if on else self.messages.copilot_off, urgent=True)
        elif action.kind == "behavior" and action.target is not None:
            on = not self.switches.enabled(action.target) if action.on is None else action.on
            self.switches.set(action.target, on)
            say(self.messages.switched(action.target, on), urgent=True)
        elif action.kind == "mode" and action.target is not None and action.mode is not None:
            mode = cast(MacroMode, action.mode)
            if self.switches.has_mode(action.target):
                self.switches.set_mode(action.target, mode)
                on = mode == "auto"
                say(self.messages.mode_changed(action.target, mode), urgent=True)
            else:  # e.g. !repair as Protoss: the race has no such behavior
                on = None
                name = self.messages.name(action.target)
                say(self.messages.reminder("not_for_race").format(name=name), urgent=True)
        elif action.kind == "voice":
            on = self.speaker.muted if action.on is None else action.on
            self.speaker.muted = not on
            if on:
                say(self.messages.voice_on, urgent=True)
        elif action.kind == "group":
            on = not self.auto_group.enabled if action.on is None else action.on
            if on and not self.auto_group.available:
                on = False  # no feature layer this game: the UI actions would all fail
                say(self.messages.reminder("group_unavailable"), urgent=True)
            else:
                say(self.messages.switched("auto_group", on), urgent=True)
            self.auto_group.enabled = on
        elif action.kind == "build":
            on = self._switch_build(action.target or "", snap)
        elif action.kind == "army":
            on = self._switch_army(action.target or "", snap)
        elif action.kind == "coach":
            on = not self.coach.enabled if action.on is None else action.on
            self.coach.enabled = on
            say(self.messages.switched("coach", on), urgent=True)
        elif action.kind == "coach_rule" and action.target is not None:
            on = self._switch_coach_rule(action.target, action.on)
        elif action.kind == "mark":
            on = None
            self.mark(action.text, snap, source)
        elif action.kind == "status":  # deviation 190: what is not on, and all in the chat
            on = self.switches.master
            lines = status_chat(self.messages, on, self.switch_list())
            say(lines[0], urgent=True)
            self._chat_out += lines
        elif action.kind == "help":
            on = None
            self._chat_out += help_chat(self.messages, self.switch_list())
            say(self.messages.reminder("help_sent"), urgent=True)
        else:
            on = None
            say(self.messages.unknown_command)
        self.event(
            "control",
            loop=snap.loop,
            source=source,
            mode=action.mode,
            action=action.kind,  # not `kind`: that is the record type
            target=action.target,
            on=on,
            text=action.text,
        )

    def _switch_coach_rule(self, rule: str, on: bool | None) -> bool | None:
        """!plan|!scout|!afford|!more|!gasmore on|off (deviation 190): the coach's config with
        the rule switched (it reads its rules' `enabled` each evaluation). The scout goes with
        its switch, as at the start (the coach makes it only when it starts on): off, it looks
        at nothing and holds no plan back; on again, it starts over. The plan keeps running
        while off (advice only): its screen line and markers go with the switch (overlay)."""
        say, coach = self.speaker.say, self.coach
        if self.race is None or not coach_rule_applies(rule, coach.settings.suggest):
            name = self.messages.name(rule)  # !more as Zerg: its form is larva_short
            say(self.messages.reminder("not_for_race").format(name=name), urgent=True)
            return None
        on = not coach_rule_on(coach.cfg, rule) if on is None else on
        coach.cfg = with_coach_rule(coach.cfg, rule, on)
        if rule == "scout" and not on:
            coach.scout = None
        elif rule == "scout" and coach.scout is None:
            coach.scout = coach._make_scout(coach.build)
        say(self.messages.switched(rule, on), urgent=True)
        return on

    def switch_list(self) -> list[Switch]:
        """Every switch this game has, by group, with its state and chat word (!status, !help):
        the micro behaviors built, the macro ones' modes, the coach, its rules and auto_group."""
        micro_word = {b: w for w, b in reversed(BEHAVIOR_WORDS.items())}
        macro_word = {b: w for w, b in reversed(self.macro_words.items())}  # the first word
        out = [
            Switch(b, MICRO, "on" if on else "off", micro_word.get(b))
            for b, on in self.switches.items()
            if b in self.behaviors
        ]
        out += [Switch(m, MACRO, mode, macro_word.get(m)) for m, mode in self.switches.modes()]
        out.append(Switch("coach", COACH, "on" if self.coach.enabled else "off", "coach"))
        if self.race is not None:
            rule_word = {r: w for w, r in COACH_WORDS.items()}
            out += [
                Switch(r, COACH, "on" if coach_rule_on(self.coach.cfg, r) else "off", rule_word[r])
                for r in COACH_SWITCHES
                if coach_rule_applies(r, self.coach.settings.suggest)
            ]
        out.append(Switch("auto_group", COACH, "on" if self.auto_group.enabled else "off", "group"))
        return out

    def _switch_build(self, key: str, snap: Snapshot) -> bool | None:
        """!build list | KEY | off (Steven: "how to select different 战术")."""
        say, line = self.speaker.say, self.messages.reminder
        race = self.cfg.game.race
        if key == "list":
            keys = self.library.keys(race)
            say(line("build_list").format(keys="，".join(keys) or "-"), urgent=True)
            self.coach.show("Builds: " + " | ".join(keys) + "   (!build KEY)", snap.time)
            return None
        if key in ("off", "none"):
            self.coach.set_build(None)
            say(line("build_off"), urgent=True)
            self.event("build_switch", loop=snap.loop, key=None)
            return False
        build = self.library.find(key, race)
        if build is None:
            say(line("build_unknown").format(key=key), urgent=True)
            return None
        self.coach.set_build(build)
        say(line("build_set").format(name=build.name), urgent=True)
        self.coach.show(f"Build: {build.key}  {build.description}", snap.time)
        self.event("build_switch", loop=snap.loop, key=build.key)
        return True

    def _switch_army(self, name: str, snap: Snapshot) -> bool | None:
        """!army list | NAME: one of the build's `armies:` mixes."""
        say, line = self.speaker.say, self.messages.reminder
        build = self.coach.build
        names = [n for n, _ in build.armies] if build is not None else []
        if name == "list":
            say(line("army_list").format(names="，".join(names) or "-"), urgent=True)
            self.coach.show("Armies: " + " | ".join(names) + "   (!army NAME)", snap.time)
            return None
        if not self.coach.set_army(name):
            say(line("army_unknown").format(name=name), urgent=True)
            return None
        say(line("army_set").format(name=name), urgent=True)
        self.coach.show(f"Army: {name}", snap.time)
        return True

    # ------------------------------------------------------------ the step

    def _build_step(self) -> NextStep | None:
        """The build's current step for a behavior (the coach's last update, a step old), its
        cost from the game data. None without a build or once every step is done."""
        status = self.coach.status
        if status is None or status.current is None:
            return None
        step = status.current
        minerals, vespene = self.coach.facts.costs.get(step.item, (0, 0))
        return NextStep(
            step.item, step.supply, step.time_s, int(minerals), int(vespene), status.due_for_s
        )

    def step(self, snap: Snapshot, hotkeys: Sequence[str] = ()) -> StepReport:
        """One pipeline step. `hotkeys`: action names pressed since the last step."""
        self.last_snapshot = snap
        change = self.stats.record_supply(snap.loop, snap.supply_left, snap.supply_cap)
        if change is not None:
            self.telemetry.emit(
                "supply_block",
                loop=snap.loop,
                event="start" if change else "end",
                supply_used=snap.supply_used,
                supply_cap=snap.supply_cap,
            )
        self.ledger.begin_frame(snap.loop, snap.positions, snap.dead, snap.enemy_unseen)
        for refused_tag, whose, result in self.ledger.note_errors(snap.errors, snap.loop):
            # a unit that cannot take the order (stasis, NotSupported): left alone a while
            self.manager.game_refused(refused_tag, result, whose, snap, self.ledger)
        for refused_on, whose, result in self.ledger.refused_targets:
            # an order refused for its target (CantTargetInvulnerableUnits: kite, 2026-11-25)
            behavior = self.behaviors.get(whose)
            note = getattr(behavior, "note_refused_target", None)
            if note is not None:
                self._guarded(whose, snap, None, note, refused_on, result, snap.loop)

        started = time.perf_counter()
        detection = self.detector.detect(snap, self.manager.leases)
        self.add_part_ms("detect", started)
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
        report.overridden = self.manager.human_override(
            detection.tags, snap, detection.sources, detection.details
        )
        self.ledger.block(detection.tags)
        for toggle in snap.toggles:
            human, _ = self.ledger.split_toggle(toggle)
            mine = sorted(t for t in human if t in snap.own)
            if mine:
                self.event("human_toggle", loop=snap.loop, ability=toggle.ability_id, tags=mine)
                for listener_id, listener in self.behaviors.items():
                    note = getattr(listener, "note_human_toggles", None)
                    if note is not None:
                        self._guarded(listener_id, snap, None, note, toggle.ability_id, mine)
        for observed in detection.human_commands:
            for tag in observed.unit_tags:
                if tag not in snap.own:
                    continue
                for listener_id, listener in self.behaviors.items():
                    note = getattr(listener, "note_human_command", None)
                    if note is not None:
                        self._guarded(listener_id, snap, None, note, tag, observed, snap.loop)
        for tag in detection.stalled:
            lease = self.manager.leases.get(tag)
            if lease is not None:
                lease.resend = True
        for tag, observed in detection.group_kept.items():
            if self.manager.keep_through_group_order(tag, observed, snap):
                report.group_kept.append(tag)

        master_was_on = self.switches.master
        self._apply_switches(snap)
        for message in snap.chat:
            action = parse_chat(message, self.macro_words)
            if action is not None:
                self._apply_control(action, "chat", snap)
        for name in hotkeys:
            self._apply_control(hotkey_action(name), "hotkey", snap)

        done_checks = {bid: _GuardedDone(self, bid, b, snap) for bid, b in self.behaviors.items()}
        started = time.perf_counter()
        report.ended = self.manager.tick(snap, done_checks, self.switches, self.ledger)
        self.add_part_ms("lease_tick", started)  # with the behaviors' done(): counted twice
        if master_was_on and not self.switches.master:
            # Gate G2: no lease may survive the frame the kill switch went off in.
            self.event("kill_switch", loop=snap.loop, leases_left=len(self.manager.leases))

        if self.switches.master:
            for behavior_id, candidate in self.behaviors.items():
                if not self.switches.enabled(behavior_id):
                    continue
                none: list[LeaseRequest] = []
                requests = self._guarded(behavior_id, snap, none, candidate.find_triggers, snap)
                rejected = getattr(candidate, "note_rejected", None)
                for request in requests:
                    decision = self.manager.try_acquire(request, snap, self.switches)
                    if decision.accepted:
                        report.acquired.append(request.tag)
                    elif rejected is not None:  # e.g. auto_gas asks for another worker
                        self._guarded(
                            behavior_id, snap, None, rejected, request, decision.rule, snap.loop
                        )

        self._end_holds(snap)
        if self.switches.master:
            self._remind(snap)
            self._notices(snap)
        if self.switches.master and self.auto_group.enabled:
            actions, record = self.auto_group.step(snap)
            if self.auto_group.outcome is not None:  # the last update changed the selection
                self.event("auto_group_selection", loop=snap.loop, **self.auto_group.outcome)
            if actions and self.ledger.send_ui(actions) and record is not None:
                self.event("auto_group", loop=snap.loop, **record)
        modes = self.switches
        supply = self.behaviors.get("auto_supply")
        self.coach.money_short = getattr(supply, "money_short", None)  # (occasion, item)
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
        for build_step in self.coach.drain_completed():
            self.event(
                "build_step",
                loop=snap.loop,
                index=build_step.index,
                item=build_step.item,
                time=round(snap.time, 1),
                supply=snap.supply_used,
            )

        for lease in self.manager.active():
            unit = snap.own.get(lease.tag)
            behavior = self.behaviors.get(lease.behavior)
            if unit is None or behavior is None:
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
                report.issued.append((lease.tag, command))
                if reassert:
                    self.event(
                        "group_order_reassert",
                        loop=snap.loop,
                        tag=lease.tag,
                        behavior=lease.behavior,
                        ability=command.ability_id,
                    )
        self._sample_bases(snap)
        self._sample_state(snap)
        self.speaker.pump()
        for outcome in self.speaker.drain_outcomes():
            if outcome.rule is not None:  # coach and remind-mode lines (section 10)
                self._coach_said.append(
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
        return report

    def _end_holds(self, snap: Snapshot) -> None:
        """What the Budget holds after the behaviors looked (for the screen), and each hold
        that ended (a `hold` event with its length; Steven, 2026-11-24: as short as possible)."""
        if self.budget is None:
            return
        self.holds = self.budget.holds(snap)
        for who, item, seconds in self.budget.end_step(snap):
            self.event("hold", loop=snap.loop, behavior=who, item=item, seconds=seconds)

    def _sample_bases(self, snap: Snapshot) -> None:
        """Workers per base and gas building, every telemetry.bases_every_s game seconds (one
        pass over the units then, nothing in between)."""
        every = self.cfg.telemetry.bases_every_s
        if self.race is None or every <= 0 or snap.time < self._next_bases_s:
            return
        self._next_bases_s = snap.time + every
        self.event("bases", loop=snap.loop, **base_sample(snap, self.race))

    def _sample_state(self, snap: Snapshot) -> None:
        """The economy and the leases, every telemetry.state_every_s game seconds."""
        every = self.cfg.telemetry.state_every_s
        if self.race is None or every <= 0 or snap.time < self._next_state_s:
            return
        self._next_state_s = snap.time + every
        sample = state_sample(snap, self.race, self.manager.leases.values(), self.holds)
        self.event("state", loop=snap.loop, **sample)

    # ------------------------------------------------------------ !bug: mark this moment

    def mark(
        self, note: str, snap: Snapshot, source: str = "chat", detector: str | None = None
    ) -> dict[str, Any]:
        """Steven types `!bug <note>` (or `!mark`) when he sees the copilot do something wrong
        (2026-11-24): a `mark` event with the game time, his note and the state then
        (copilot/telemetry/state.py), the same in copilot.log, "Marked 3:12" on the screen
        (ASCII only, S4) and the post-game summary lists it, to find it in the replay.
        `detector`: a mark the test rig's simulated player made by itself (copilot simtest,
        deviation 165): `auto` true and the detector's name, and nothing is said."""
        race = self.race
        mark: dict[str, Any] = {
            "n": len(self.marks) + 1,
            "loop": snap.loop,
            "t": round(snap.time, 1),
            "clock": clock_text(snap.time),
            "note": note,
            "source": source,
            "state": state_sample(snap, race, self.manager.leases.values(), self.holds)
            if race is not None
            else {},
            "bases": base_sample(snap, race) if race is not None else {},
            "leases": lease_rows(self.manager.active(), snap),
            "holds": hold_rows(self.holds),
            "build": self.coach.build_summary(),
            "switches": {
                "master": self.switches.master,
                "off": [i for i, on in self.switches.items() if not on],
                "modes": dict(self.switches.modes()),
                "coach": self.coach.enabled,
                "auto_group": self.auto_group.enabled,
            },
            "coach_said": list(self._coach_said),
            "commands": command_rows(self.ledger.recent, snap),
        }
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
            behavior = self.behaviors.get(behavior_id)
            remind = getattr(behavior, "remind", None)
            key = self._guarded(behavior_id, snap, None, remind, snap) if remind else None
            if key is not None:
                self.speaker.say(self.messages.reminder(key), priority=50, rule=key)
                screen = getattr(behavior, "screen", None)  # its ASCII numbers (auto_gas)
                if isinstance(screen, str):
                    self.coach.show(screen, snap.time)

    def _notices(self, snap: Snapshot) -> None:
        """A switched-on behavior with `notice(snap)` (unseen_fire: "高地上有看不见的敌人") says
        its line through the coach's queue when it gives a reminder key (it keeps its own
        cooldown), with its ASCII `screen` text; not while the coach is off (deviation 106)."""
        for behavior_id, behavior in self.behaviors.items():
            notice = getattr(behavior, "notice", None)
            if notice is None or not self.switches.enabled(behavior_id):
                continue
            key = self._guarded(behavior_id, snap, None, notice, snap)
            if key is None or not self.coach.enabled:
                continue
            self.speaker.say(self.messages.reminder(key), priority=60, rule=key)
            screen = getattr(behavior, "screen", None)
            if isinstance(screen, str):
                self.coach.show(screen, snap.time)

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

    def add_part_ms(self, part: str, started: float) -> None:
        """Time since `started` (perf_counter) to `part` (the summary's step_parts_ms)."""
        ms = (time.perf_counter() - started) * 1000
        self.part_ms[part] = self.part_ms.get(part, 0.0) + ms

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

    def record_step_ms(self, ms: float, loop: int) -> None:
        self.stats.record_step_ms(ms)
        self._perf_window.append(ms)
        if len(self._perf_window) >= self.cfg.telemetry.perf_every_steps:
            before = self._parts_at_perf
            delta = {k: v - before.get(k, 0.0) for k, v in self.part_ms.items()}
            top = sorted(delta.items(), key=lambda kv: -kv[1])[:8]
            self._parts_at_perf = dict(self.part_ms)
            self.event(
                "perf",
                loop=loop,
                on_step_ms=percentiles(self._perf_window),
                parts_ms={k: round(v, 1) for k, v in top},  # this window's most (ms in all)
            )
            self._perf_window = []

    def summary(self) -> dict[str, Any]:
        rejections: dict[str, dict[str, int]] = {}
        for (behavior, rule), count in sorted(self.manager.rejections.items()):
            rejections.setdefault(behavior, {})[f"rule_{rule}"] = count
        # Race hook: an auto_supply that picks its own spots sums them up (Protoss pylons)
        placement = getattr(self.behaviors.get("auto_supply"), "placement_summary", None)
        return self.stats.summary(
            {
                "placement": placement() if placement is not None else None,
                "ledger": self.ledger.stats.as_dict(),
                "rejections_by_rule": rejections,
                "auto_supply_mode": self.switches.mode("auto_supply"),
                "behavior_errors": dict(self.behavior_errors),
                # the parts' total ms this game, the most first (rule 5: what makes a step slow)
                "step_parts_ms": {
                    k: round(v, 1) for k, v in sorted(self.part_ms.items(), key=lambda kv: -kv[1])
                },
                "build": self.coach.build_summary(),
                "auto_group": {
                    "done": self.auto_group.done,
                    "steals": self.auto_group.steals,
                    "skipped_steps": dict(self.auto_group.skipped),
                    "selection_kept": self.auto_group.selection_kept,
                    "selection_changed": self.auto_group.selection_changed,
                },
                "reports": self.reports(),
            }
        )

    def reports(self) -> dict[str, dict[str, Any]]:
        """Race hook: a behavior with a `report()` method (a dict; its "line", if any, is
        printed in the summary: Zerg's queens and creep) adds it under summary["reports"]. A
        report that fails is left out: the game's summary must still be written."""
        out: dict[str, dict[str, Any]] = {}
        for behavior_id, behavior in self.behaviors.items():
            report = getattr(behavior, "report", None)
            if report is None:
                continue
            try:
                out[behavior_id] = dict(report())
            except Exception as error:  # the summary comes first
                out[behavior_id] = {"error": f"{type(error).__name__}: {error}"}
        return out
