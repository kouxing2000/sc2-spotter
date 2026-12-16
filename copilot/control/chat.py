"""Chat commands (section 7): typed in the game chat, read from `self.state.chat` (S5).

Only messages starting with `!` count; everything else is ordinary chat and ignored.

  !on / !off                         master switch (the kill switch)
  !dodge|!split|... on|off           one micro behavior (its words: copilot/control/names.py)
  !voice on|off                      voice (mute)
  !coach on|off                      the coach's reminders (section 8); voice stays on
  !group on|off                      auto_group: new army in control group 2, minus group 1 (the
                                     numbers: auto_group.group, exclude_group; the start window)
  !build list|KEY|off                the coach's build order: list, switch, none
  !army list|NAME                    the build's army mix (its armies: section)
  !work|!supply|... off|remind|auto  a moded behavior's mode (deviation 36; names.py); a race
                                     adds words (RaceProfile.chat_words: !chrono, !drone...)
  !scout                             the units selected go scouting (scout_run, as the scout
                                     key: hotkeys.scout, Ctrl+E; 2026-12-07/08)
  !plan|!scout|!afford|!more|!gasmore|!skip|!upgrade on|off   a coach rule (deviation 190):
                                     the plan, the scout, "钱够了", "再造一个兵营", "再造一个气矿",
                                     "先跳过星门" (off: the build waits), "锻炉空着: 升攻击二级"
  !status                            say the switches that are off or on remind ("其余都开着");
                                     every switch goes to the game chat (deviation 190)
  !help                              every command and what it switches, to the game chat
  !bug <note> / !mark <note>         mark this moment: the note (any language) and the state
                                     then go in the log and the post-game summary (Steven,
                                     2026-11-24: to find what the copilot did wrong, later)
  !reinforce [N]                     reinforcements for the Computer now: N percent of your
                                     army (default reinforce.percent); the hotkey too
                                     (hotkeys.reinforce; copilot/reinforce.py, deviation 264)
  !reinforce off|remind|auto         its mode: remind asks after a won fight (English words
                                     only, as every command: Steven, 2026-12-14)
  !restart                           this game again from the start on the same SC2, a new
                                     copilot and run folder (Steven, 2026-12-16; deviation 347):
                                     a game a person plays from `copilot play` or the start
                                     window; unattended runs ignore it (copilot/runner.py)

S5: the human's own messages arrive with the human's player id, and Chinese text arrives intact;
messages can carry leading spaces, so they are stripped.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from copilot.control import names
from copilot.reinforce import parse_args

# chat word -> behavior id (and the hotkey action names in config/default.yaml); the words and
# ids are copilot/control/names.py's
BEHAVIOR_WORDS = names.words(names.MICRO)
ON_OFF = {"on": True, "off": False}
MACRO_WORDS = names.words(names.MACRO)  # !deploy off|remind|auto (deviation 185)
MODES = ("off", "remind", "auto")
# chat word -> one of the coach's rules (copilot/control/switches.py COACH_SWITCHES)
COACH_WORDS = names.words(names.COACH_RULES)
MARK_WORDS = ("bug", "mark")
SCOUT = "scout"  # the scout key's action, and `!scout` alone: the selection goes scouting
REINFORCE = "reinforce"  # the hotkey's action and the kind; its chat words: REINFORCE_WORDS
REINFORCE_WORDS = ("reinforce",)
RESTART = "restart"  # !restart: the kind, and its word (deviation 347)


@dataclass(frozen=True)
class ControlAction:
    # master | behavior | mode | voice | coach | coach_rule | group | build | army | status |
    # help | mark | scout (send the selection scouting) | reinforce | restart | unknown
    kind: str
    target: str | None = None  # behavior id for "behavior"; the rule for "coach_rule"
    on: bool | None = None  # None: toggle (hotkeys)
    text: str = ""  # the original message, for "unknown"; the note, as typed, for "mark"
    mode: str | None = None  # for "mode" (and "reinforce": its mode): off | remind | auto
    amount: float | None = None  # "reinforce" now: the percent asked (None: the config's)


def parse_chat(message: str, macro_words: Mapping[str, str] = MACRO_WORDS) -> ControlAction | None:
    """The action a chat message asks for; None when it is not a `!` command. `macro_words`:
    MACRO_WORDS plus the race's own (RaceProfile.chat_words)."""
    text = message.strip()
    if not text.startswith("!"):
        return None
    words = text[1:].lower().split()
    if not words:
        return ControlAction("unknown", text=text)
    head, args = words[0], words[1:]
    if head in MARK_WORDS:  # the note keeps its case and its spaces (Chinese is fine)
        typed = text[1:].strip()
        return ControlAction("mark", text=typed[len(typed.split()[0]) :].strip())
    if head in ("on", "off") and not args:
        return ControlAction("master", on=head == "on")
    if head in ("status", "help") and not args:
        return ControlAction(head)
    if head == SCOUT and not args:  # !scout on|off is the coach's rule (below)
        return ControlAction(SCOUT)
    if head == RESTART and not args:
        return ControlAction(RESTART)
    if head in REINFORCE_WORDS:  # !reinforce, !reinforce 90, !reinforce auto
        parsed = parse_args(args)
        if parsed is None:
            return ControlAction("unknown", text=text)
        what, percent = parsed
        if what == "now":
            return ControlAction(REINFORCE, amount=percent, text=text)
        return ControlAction(REINFORCE, mode=what, text=text)
    if len(args) == 1 and head in ("build", "army"):
        return ControlAction(head, target=args[0], text=text)
    if len(args) == 1 and head in macro_words and args[0] in MODES:
        return ControlAction("mode", target=macro_words[head], mode=args[0])
    if len(args) == 1 and args[0] in ON_OFF:
        on = ON_OFF[args[0]]
        if head == "voice":
            return ControlAction("voice", on=on)
        if head == "coach":
            return ControlAction("coach", on=on)
        if head == "group":
            return ControlAction("group", on=on)
        if head in COACH_WORDS:
            return ControlAction("coach_rule", target=COACH_WORDS[head], on=on)
        if head in BEHAVIOR_WORDS:
            return ControlAction("behavior", target=BEHAVIOR_WORDS[head], on=on)
    return ControlAction("unknown", text=text)


def hotkey_action(action: str) -> ControlAction:
    """A pressed hotkey (config action name) as a toggle; `scout` sends the selection,
    `reinforce` the Computer's reinforcements."""
    if action == SCOUT:
        return ControlAction(SCOUT)
    if action == REINFORCE:
        return ControlAction(REINFORCE)
    if action == "master":
        return ControlAction("master")
    if action == "mute":
        return ControlAction("voice")
    return ControlAction("behavior", target=BEHAVIOR_WORDS[action])
