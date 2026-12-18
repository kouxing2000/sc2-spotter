"""Stage 3 of section 3 (Controls): the switches queued since the last step, then the chat
commands and the hotkeys, applied before the lease tick (stage 4) sees the switches. Moved out of
copilot/pipeline.py (code audit, refactor batch 2): the pipeline calls `ControlHandler.step`.

Each command flips its switch at once (this step's tick sees it), says so, and leaves a
`control` event. `!status` and `!help` also put their lines in the game chat (the bot sends
them after the step), `!bug` marks the moment (Copilot.mark). The words are
copilot/control/chat.py's, their ids and order copilot/control/names.py's.

The handler reads the speaker when it speaks (`speaker()`): the bot and some scenarios give the
copilot its voice after it is built.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, cast

from copilot.control.chat import (
    BEHAVIOR_WORDS,
    COACH_WORDS,
    MACRO_WORDS,
    REINFORCE,
    RESTART,
    SCOUT,
    ControlAction,
    hotkey_action,
    parse_chat,
)
from copilot.control.listing import (
    COACH,
    MACRO,
    MICRO,
    Switch,
    group_detail,
    help_chat,
    status_chat,
)
from copilot.control.names import first_words
from copilot.control.switches import (
    COACH_SWITCHES,
    SwitchBoard,
    coach_rule_applies,
    coach_rule_on,
)
from copilot.micro.hooks import SendsScout

SCOUT_RUN = "scout_run"  # the behavior the scout key and !scout go to

if TYPE_CHECKING:
    from copilot.coach.library import Library
    from copilot.coach.messages import Messages
    from copilot.coach.rules import Coach
    from copilot.coach.voice import Speaker
    from copilot.config import MacroMode, ReinforceMode
    from copilot.control.auto_group import AutoGroup
    from copilot.races import RaceProfile
    from copilot.reinforce import Reinforce
    from copilot.snapshot import Snapshot

__all__ = ["ControlHandler"]


class ControlHandler:
    def __init__(
        self,
        *,
        race_name: str,
        race: RaceProfile | None,
        switches: SwitchBoard,
        behaviors: Mapping[str, object],
        coach: Coach,
        auto_group: AutoGroup,
        library: Library,
        messages: Messages,
        speaker: Callable[[], Speaker],
        event: Callable[..., None],
        mark: Callable[[str, Snapshot, str], object],
        chat: Callable[[list[str]], None],
        reinforce: Reinforce | None = None,
    ) -> None:
        """`race_name`: the race played (cfg.game.race), whose builds `!build` lists; `race`
        its profile (None: micro only, no coach rules). `event` leaves a telemetry event,
        `mark` is `!bug`'s, `chat` takes lines for the game chat; `reinforce` is `!reinforce`'s
        (copilot/reinforce.py; None in tests that do not need it)."""
        self.race_name = race_name
        self.race = race
        self.switches = switches
        self.behaviors = behaviors
        self.coach = coach
        self.auto_group = auto_group
        self.library = library
        self.messages = messages
        self.speaker = speaker
        self.event = event
        self.mark = mark
        self.chat = chat
        self.reinforce = reinforce
        words = race.chat_words if race is not None else {}
        self.macro_words = {**MACRO_WORDS, **words}  # a race adds its own (!chrono, !drone...)
        self._switch_queue: deque[tuple[str | None, bool]] = deque()
        # !restart (deviation 347): allowed only in a game the runner can restart (copilot play,
        # the start window's: the bot sets it at on_start); asked, the bot ends this game at its
        # next step and the runner starts it again
        self.restart_allowed = False
        self.restart_wanted = False

    # ------------------------------------------------------------ the stage

    def queue_switch(self, behavior_id: str | None, on: bool) -> None:
        """Flip a behavior switch (None: the master switch) at the next step's Controls stage."""
        self._switch_queue.append((behavior_id, on))

    def step(self, snap: Snapshot, hotkeys: Sequence[str] = ()) -> None:
        """The queued switches, then this step's chat commands, then the hotkeys pressed."""
        self._apply_switches(snap)
        for message in snap.chat:
            action = parse_chat(message, self.macro_words)
            if action is not None:
                self.apply(action, "chat", snap)
        for name in hotkeys:
            self.apply(hotkey_action(name), "hotkey", snap)

    def _apply_switches(self, snap: Snapshot) -> None:
        while self._switch_queue:
            behavior_id, on = self._switch_queue.popleft()
            if behavior_id is None:
                self.switches.set_master(on)
            else:
                self.switches.set(behavior_id, on)
            self.event("switch", loop=snap.loop, behavior=behavior_id or "master", on=on)

    # ------------------------------------------------------------ one command

    def apply(self, action: ControlAction, source: str, snap: Snapshot) -> None:
        """A chat command or hotkey: flip a switch now (this step's tick sees it) and say so."""
        speaker = self.speaker()
        say = speaker.say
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
            mode = cast("MacroMode", action.mode)
            if self.switches.has_mode(action.target):
                self.switches.set_mode(action.target, mode)
                on = mode == "auto"
                say(self.messages.mode_changed(action.target, mode), urgent=True)
            else:  # e.g. !repair as Protoss: the race has no such behavior
                on = None
                name = self.messages.name(action.target)
                say(self.messages.reminder("not_for_race").format(name=name), urgent=True)
        elif action.kind == "voice":
            on = speaker.muted if action.on is None else action.on
            speaker.muted = not on
            if on:
                say(self.messages.voice_on, urgent=True)
        elif action.kind == "group":
            on = not self.auto_group.enabled if action.on is None else action.on
            if on and not self.auto_group.available:
                on = False  # no feature layer this game: the UI actions would all fail
                say(self.messages.reminder("group_unavailable"), urgent=True)
            else:
                detail = self.group_detail() if on else ""
                say(self.messages.switched("auto_group", on) + detail, urgent=True)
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
        elif action.kind == SCOUT:
            on = None
            self._send_scout(snap)
        elif action.kind == REINFORCE:
            on = self._reinforce(action, source, snap)
        elif action.kind == RESTART:
            on = self._restart()
        elif action.kind == "status":  # deviation 190: what is not on, and all in the chat
            on = self.switches.master
            lines = status_chat(self.messages, on, self.switch_list())
            say(lines[0], urgent=True)
            self.chat(lines)
        elif action.kind == "help":
            on = None
            self.chat(help_chat(self.messages, self.switch_list()))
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

    def _send_scout(self, snap: Snapshot) -> None:
        """The scout key or !scout (2026-12-07): scout_run sends the units selected, or calls
        back the ones scouting among them, and says so; nothing while it is switched off."""
        say = self.speaker().say
        scout = self.behaviors.get(SCOUT_RUN)
        if not isinstance(scout, SendsScout):
            say(self.messages.unknown_command, urgent=True)
            return
        if not (self.switches.master and self.switches.enabled(SCOUT_RUN)):
            say(self.messages.reminder("scout_run_off"), urgent=True)
            return
        for line in scout.press(snap):
            say(line, urgent=True)

    def _reinforce(self, action: ControlAction, source: str, snap: Snapshot) -> bool | None:
        """!reinforce [N] / the hotkey: reinforcements for the Computer now (what was sent or
        why not, said); !reinforce off|remind|auto: its mode (deviation 264)."""
        say = self.speaker().say
        reinforce = self.reinforce
        if reinforce is None:
            say(self.messages.unknown_command, urgent=True)
            return None
        if action.mode is not None:
            mode = cast("ReinforceMode", action.mode)
            reinforce.set_mode(mode)
            say(self.messages.mode_changed(REINFORCE, mode), urgent=True)
            return mode != "off"
        say(reinforce.request(snap, source, action.amount), urgent=True)
        return None

    def _restart(self) -> bool | None:
        """!restart (Steven, 2026-12-16; deviation 347): "重新开始" said, and the game restarts
        at the next step (CopilotBot.on_step, copilot/runner.py). Not in an unattended run
        (scenarios, simtests, autotests, suites: nobody hears it) or a scenario a person plays
        (the sandbox, the drill): "这局不能重开". Typed again before it restarted: nothing more."""
        say = self.speaker().say
        if not self.restart_allowed:
            say(self.messages.reminder("restart_not_here"), urgent=True)
            return False
        if self.restart_wanted:
            return None
        self.restart_wanted = True
        say(self.messages.reminder("restart"), urgent=True)
        return True

    def _switch_coach_rule(self, rule: str, on: bool | None) -> bool | None:
        """!plan|!scout|!afford|!more|!gasmore|!skip|!upgrade on|off (deviation 190):
        Coach.set_rule switches it (its config, and the scout with it); here only whether it
        applies to the race and what is said. The plan keeps running while off (advice only):
        its screen line and markers go with the switch (overlay)."""
        say, coach = self.speaker().say, self.coach
        if self.race is None or not coach_rule_applies(rule, coach.settings.suggest):
            name = self.messages.name(rule)  # !more as Zerg: its form is larva_short
            say(self.messages.reminder("not_for_race").format(name=name), urgent=True)
            return None
        on = not coach_rule_on(coach.cfg, rule) if on is None else on
        coach.set_rule(rule, on)
        say(self.messages.switched(rule, on), urgent=True)
        return on

    def switch_list(self) -> list[Switch]:
        """Every switch this game has, by group, with its state and chat word (!status, !help):
        the micro behaviors built, the macro ones' modes, the coach, its rules and auto_group."""
        micro_word = first_words(BEHAVIOR_WORDS)
        macro_word = first_words(self.macro_words)
        out = [
            Switch(b, MICRO, "on" if on else "off", micro_word.get(b))
            for b, on in self.switches.items()
            if b in self.behaviors
        ]
        out += [Switch(m, MACRO, mode, macro_word.get(m)) for m, mode in self.switches.modes()]
        out.append(Switch("coach", COACH, "on" if self.coach.enabled else "off", "coach"))
        if self.race is not None:
            rule_word = first_words(COACH_WORDS)
            out += [
                Switch(r, COACH, "on" if coach_rule_on(self.coach.cfg, r) else "off", rule_word[r])
                for r in COACH_SWITCHES
                if coach_rule_applies(r, self.coach.settings.suggest)
            ]
        on = self.auto_group.enabled
        detail = self.group_detail() if on else ""
        out.append(Switch("auto_group", COACH, "on" if on else "off", "group", detail))
        if self.reinforce is not None and self.reinforce.allowed:  # a game a person plays
            out.append(Switch(REINFORCE, MACRO, self.reinforce.mode, REINFORCE))  # ASCII: en too
        return out

    def group_detail(self) -> str:
        """The groups auto_group fills, as chosen before the game: " (group 2, not 1)"."""
        cfg = self.auto_group.cfg
        buildings = cfg.buildings_group if self.auto_group.buildings_on else None
        return group_detail(self.messages, cfg.group, cfg.exclude_group, buildings)

    def _switch_build(self, key: str, snap: Snapshot) -> bool | None:
        """!build list | KEY | off (Steven: "how to select different 战术")."""
        say, line = self.speaker().say, self.messages.reminder
        race = self.race_name
        if key == "list":
            keys = self.library.keys(race)
            say(line("build_list").format(keys=self.messages.joined(keys) or "-"), urgent=True)
            self.coach.show("Builds: " + " | ".join(keys) + "   (!build KEY)", snap.time)
            return None
        # the build's prompts were paused (build_pause, deviation 366): this ends the pause
        resumed = {"resumed": True} if self.coach.build_paused else {}
        if key in ("off", "none"):
            self.coach.set_build(None, chosen_at=snap.time)
            say(line("build_off"), urgent=True)
            self.event("build_switch", loop=snap.loop, key=None, **resumed)
            return False
        build = self.library.find(key, race)
        if build is None:
            say(line("build_unknown").format(key=key), urgent=True)
            return None
        self.coach.set_build(build, chosen_at=snap.time)  # yours: build_pause leaves it
        say(line("build_set").format(name=build.name), urgent=True)
        self.coach.show(f"Build: {build.key}  {build.description}", snap.time)
        self.event("build_switch", loop=snap.loop, key=build.key, **resumed)
        return True

    def _switch_army(self, name: str, snap: Snapshot) -> bool | None:
        """!army list | NAME: one of the build's `armies:` mixes."""
        say, line = self.speaker().say, self.messages.reminder
        build = self.coach.build
        names = [n for n, _ in build.armies] if build is not None else []
        if name == "list":
            say(line("army_list").format(names=self.messages.joined(names) or "-"), urgent=True)
            self.coach.show("Armies: " + " | ".join(names) + "   (!army NAME)", snap.time)
            return None
        if not self.coach.set_army(name):
            say(line("army_unknown").format(name=name), urgent=True)
            return None
        say(line("army_set").format(name=name), urgent=True)
        self.coach.show(f"Army: {name}", snap.time)
        return True
