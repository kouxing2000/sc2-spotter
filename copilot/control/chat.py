"""Chat commands (section 7): typed in the game chat, read from `self.state.chat` (S5).

Only messages starting with `!` count; everything else is ordinary chat and ignored.

  !on / !off                         master switch (the kill switch)
  !dodge|!split|!retreat|!blink|!join|!kite|!unseen on|off   one micro behavior
  !voice on|off                      voice (mute)
  !coach on|off                      the coach's reminders (section 8); voice stays on
  !group on|off                      auto_group: new army in control group 2, minus group 1
  !build list|KEY|off                the coach's build order: list, switch, none
  !army list|NAME                    the build's army mix (its armies: section)
  !work|!repair|!supply|!scv off|remind|auto   an auto-macro behavior's mode (deviation 36);
                                     a race may add words (RaceProfile.chat_words)
  !plan|!scout|!afford|!more|!gasmore on|off   one of the coach's rules (deviation 190):
                                     the plan, the scout, "钱够了", "再造一个兵营", "再造一个气矿"
  !status                            say the switches that are off or on remind ("其余都开着");
                                     every switch goes to the game chat (deviation 190)
  !help                              every command and what it switches, to the game chat
  !bug <note> / !mark <note>         mark this moment: the note (any language) and the state
                                     then go in the log and the post-game summary (Steven,
                                     2026-11-24: to find what the copilot did wrong, later)

S5: the human's own messages arrive with the human's player id, and Chinese text arrives intact;
messages can carry leading spaces, so they are stripped.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

# chat word -> behavior id (and the hotkey action names in config/default.yaml)
BEHAVIOR_WORDS = {
    "dodge": "effect_dodge",
    "split": "baneling_split",
    "retreat": "low_hp_retreat",
    "blink": "blink_back",
    "join": "auto_join",
    "kite": "kite",
    "unseen": "unseen_fire",
    "march": "march",
    "safety": "support_safety",
}
ON_OFF = {"on": True, "off": False}
MACRO_WORDS = {
    "work": "idle_worker",
    "repair": "auto_repair",
    "supply": "auto_supply",
    "scv": "auto_worker",
    "gas": "auto_gas",
    "cancel": "auto_cancel",
    "deploy": "auto_deploy",  # !deploy off|remind|auto (deviation 185)
}
MODES = ("off", "remind", "auto")
# chat word -> one of the coach's rules (copilot/control/switches.py COACH_SWITCHES)
COACH_WORDS = {
    "plan": "plan",
    "scout": "scout",
    "afford": "build_afford",
    "more": "production_more",
    "gasmore": "gas_more",
}
MARK_WORDS = ("bug", "mark")


@dataclass(frozen=True)
class ControlAction:
    # master | behavior | mode | voice | coach | coach_rule | group | build | army | status |
    # help | mark | unknown
    kind: str
    target: str | None = None  # behavior id for "behavior"; the rule for "coach_rule"
    on: bool | None = None  # None: toggle (hotkeys)
    text: str = ""  # the original message, for "unknown"; the note, as typed, for "mark"
    mode: str | None = None  # for "mode": off | remind | auto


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
    """A pressed hotkey (config action name) as a toggle."""
    if action == "master":
        return ControlAction("master")
    if action == "mute":
        return ControlAction("voice")
    return ControlAction("behavior", target=BEHAVIOR_WORDS[action])
