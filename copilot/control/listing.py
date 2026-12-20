"""What !status says and what !status and !help put in the game chat (deviation 190; 2026-11-26,
for Steven's test of the new behaviors: every switch and its `!` command can be found in game).

The voice says only the switches that are not on (off, or on remind) and then "其余都开着":
reading every switch of a race (about 30 now) would take half a minute. The game chat (team
channel, Chinese is fine there: S4 is only the screen) gets every switch with its state
(!status) or every command with what it switches (!help), a few to a line.

No line starts with "!": the copilot's own lines come back in the chat, and only `!` messages
are commands (copilot/control/chat.py).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from copilot.coach.messages import Messages

MICRO, MACRO, COACH = "micro", "macro", "coach"
ON, OFF = "on", "off"
SWITCH_VALUES = (ON, OFF)
MODE_VALUES = ("off", "remind", "auto")
STATES_PER_LINE = 5  # a line of !status: the group, then five switches with their states
COMMANDS_PER_LINE = 4  # a line of !help: the group and its values, then four commands
MAX_LINE = 80  # and a line is broken earlier when it would be longer (2026-11-27: !step)
# The commands that switch no assist: (as typed, its words in reminders)
OTHER_COMMANDS = (
    ("!on / !off", "help_master"),
    ("!voice on|off", "help_voice"),
    ("!status", "help_status"),
    ("!help", "help_help"),
    ("!build list|KEY|off", "help_build"),
    ("!army list|NAME", "help_army"),
    ("!bug ...", "help_bug"),
    ("!scout", "help_scout_send"),
    ("!reinforce [N]|off|remind|auto", "help_reinforce"),
    ("!restart", "help_restart"),  # says unattended runs ignore it (deviation 347)
)


@dataclass(frozen=True)
class Switch:
    id: str  # a behavior id, coach, auto_group, or one of the coach's rules
    group: str  # MICRO (on/off) | MACRO (off/remind/auto) | COACH (on/off)
    value: str  # on | off | remind | auto
    word: str | None  # the chat word, without its "!"
    detail: str = ""  # after its state in !status: auto_group's groups (" (group 2, not 1)")

    @property
    def quiet(self) -> bool:
        """Not doing all it can: off, or on remind."""
        return self.value not in (ON, "auto")


def state(messages: Messages, s: Switch) -> str:
    if s.group == MACRO:
        return messages.modes.get(s.value, s.value)
    return messages.on if s.value == ON else messages.off


def status_voice(messages: Messages, master: bool, switches: Iterable[Switch]) -> str:
    """The quiet switches, then status_rest: "陪练开: 拉散关, 自动采气提醒; 其余都开着" (with
    the messages' full-width punctuation); status_all when none is quiet."""
    quiet = [s for s in switches if s.quiet]
    if quiet:
        listed = messages.joined([switch_state(messages, s) for s in quiet])
        behaviors = f"{listed}{messages.semicolon}{messages.reminder('status_rest')}"
    else:
        behaviors = messages.reminder("status_all")
    master_state = messages.on if master else messages.off
    return messages.status.format(state=master_state, behaviors=behaviors)


def switch_state(messages: Messages, s: Switch) -> str:
    """ "拉散关" / "Split off": the switch's name and its state (English puts a space)."""
    gap = " " if messages.language == "en" else ""
    return f"{messages.name(s.id)}{gap}{state(messages, s)}{s.detail}"


def group_detail(
    messages: Messages, group: int, exclude: int | None, buildings: int | None = None
) -> str:
    """auto_group's groups as !status and `!group on` say them, the numbers chosen before the
    game (2026-11-29): " (group 2, not 1)" (Chinese: in full-width brackets); `buildings`: the
    production buildings' group when they are grouped too."""
    line = messages.reminder
    text = line("group_detail" if exclude is not None else "group_detail_all").format(
        group=group, exclude=exclude
    )
    if buildings is not None:
        text += line("group_detail_buildings").format(buildings=buildings)
    return line("group_detail_wrap").format(groups=text)


def _line(messages: Messages, label: str, chunk: Sequence[str]) -> str:
    return f"{label}{messages.colon}{messages.joined(list(chunk))}"


def _groups(switches: Sequence[Switch]) -> list[tuple[str, list[Switch]]]:
    return [(g, [s for s in switches if s.group == g]) for g in (MICRO, MACRO, COACH)]


def _chunks(items: Sequence[str], size: int) -> list[Sequence[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def _lines(messages: Messages, label: str, items: Sequence[str], size: int) -> list[str]:
    """The items `size` a line at most, and a line no longer than MAX_LINE while it has more
    than one item."""
    out: list[str] = []
    chunk: list[str] = []
    for item in items:
        longer = len(_line(messages, label, [*chunk, item])) > MAX_LINE
        if chunk and (len(chunk) == size or longer):
            out.append(_line(messages, label, chunk))
            chunk = []
        chunk.append(item)
    if chunk:
        out.append(_line(messages, label, chunk))
    return out


def status_chat(messages: Messages, master: bool, switches: Sequence[Switch]) -> list[str]:
    """The voice's line, then every switch with its state, by group."""
    lines = [status_voice(messages, master, switches)]
    for group, members in _groups(switches):
        label = messages.reminder(f"group_{group}")
        states = [switch_state(messages, s) for s in members]
        lines += _lines(messages, label, states, STATES_PER_LINE)
    return lines


def help_chat(messages: Messages, switches: Sequence[Switch]) -> list[str]:
    """Every command: the switches' by group ("微操 on|off: !dodge 躲技能, ..."), then the
    others (OTHER_COMMANDS)."""
    lines: list[str] = []
    for group, members in _groups(switches):
        values = "|".join(MODE_VALUES if group == MACRO else SWITCH_VALUES)
        label = f"{messages.reminder(f'group_{group}')} {values}"
        named = [f"!{s.word} {messages.name(s.id)}" for s in members if s.word]
        lines += _lines(messages, label, named, COMMANDS_PER_LINE)
    other = [f"{typed} {messages.reminder(key)}" for typed, key in OTHER_COMMANDS]
    label = messages.reminder("group_other")
    lines += _lines(messages, label, other, COMMANDS_PER_LINE)
    return lines
