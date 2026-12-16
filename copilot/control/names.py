"""The shared switches' ids, chat words and display order, written once (code audit, 2026-11-26).

Every other list is made from these:
  - copilot/control/chat.py: BEHAVIOR_WORDS, MACRO_WORDS, COACH_WORDS (the `!` commands; the
    micro words are also the hotkeys' action names);
  - copilot/control/switches.py: BEHAVIOR_IDS, MACRO_IDS (the switchboard), COACH_SWITCHES;
  - copilot/overlay/draw.py: SHORT_NAMES (the status line, ASCII);
  - !status, !help and the start window: each id's chat word (`first_words`), in the usual
    order (`shared_first`).

A race's own behaviors (auto_chrono, auto_inject, ...) and the race's words for the shared ones
(!probe, !drone, !siege) stay in its RaceProfile.chat_words (copilot/races/<race>.py). The words
of an id: the first one is the one shown; the others are typed as well.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Named:
    id: str
    words: tuple[str, ...]  # its chat words: the first one is shown (!help, the overlay)


@dataclass(frozen=True)
class CoachRule(Named):
    """One of the coach's rules switched on its own (deviation 190)."""

    config: tuple[str, ...] = ()  # its section of CoachConfig, whose `enabled` is the switch


# Micro behaviors (on/off), in display order
MICRO: tuple[Named, ...] = (
    Named("effect_dodge", ("dodge",)),
    Named("baneling_split", ("split",)),
    Named("low_hp_retreat", ("retreat",)),
    Named("blink_back", ("blink",)),
    Named("auto_join", ("join",)),
    Named("kite", ("kite",)),
    Named("air_focus", ("aa",)),  # an air army shoots anti-air first (deviation 306)
    Named("armed_first", ("armed",)),  # the armed before the harmless (deviation 312)
    Named("unseen_fire", ("unseen",)),
    Named("march", ("march",)),
    Named("support_safety", ("safety",)),
    # the scout key's behavior (2026-12-07); `!scout` alone sends the selection, `!scout on|off`
    # stays the coach's scouting reminders
    Named("scout_run", ("scoutrun",)),
)
# The shared auto-macro behaviors (off/remind/auto), in display order
MACRO: tuple[Named, ...] = (
    Named("idle_worker", ("work",)),
    Named("auto_repair", ("repair",)),
    Named("auto_supply", ("supply",)),
    Named("auto_worker", ("scv",)),
    Named("auto_gas", ("gas",)),
    Named("auto_cancel", ("cancel",)),
    Named("auto_deploy", ("deploy",)),  # shared micro with a mode (deviation 185)
    Named("auto_step", ("step",)),  # the build's step made for you, off by default (2026-11-27)
)
# The coach's rules switched on their own (2026-11-26, for Steven's test: the plan, the scout,
# "钱够了" and the two hints of deviation 187; deviation 190). In the start window and
# --assist (copilot/assists.py); in game !plan|!scout|!afford|!more|!gasmore on|off. 2026-11-30
# (getting ready to open-source): the skip of a step left behind ("先跳过星门"; off: the build
# waits for it) and the upgrade hints ("锻炉空着: 升地面攻击二级") too: !skip|!upgrade on|off.
COACH_RULES: tuple[CoachRule, ...] = (
    CoachRule("plan", ("plan",), ("plan",)),
    CoachRule("scout", ("scout",), ("scout",)),
    CoachRule("build_afford", ("afford",), ("build_afford",)),
    CoachRule("production_more", ("more",), ("idle_production", "more")),
    CoachRule("gas_more", ("gasmore",), ("gas_more",)),
    CoachRule("build_skip", ("skip",), ("build_skip",)),
    CoachRule("upgrade_next", ("upgrade",), ("upgrade_next",)),
)


def ids(named: Iterable[Named]) -> tuple[str, ...]:
    return tuple(n.id for n in named)


def words(named: Iterable[Named]) -> dict[str, str]:
    """Chat word -> id, each id's words in order."""
    return {w: n.id for n in named for w in n.words}


def first_words(by_word: Mapping[str, str]) -> dict[str, str]:
    """Id -> its first chat word in `by_word` (word -> id): the word shown for it."""
    out: dict[str, str] = {}
    for word, behavior_id in by_word.items():
        out.setdefault(behavior_id, word)
    return out


def shared_first(present: Iterable[str], shared: Sequence[str]) -> list[str]:
    """`present` in the usual order: the shared ones in `shared`'s order, then the others (a
    race's own) as they come (built: by priority)."""
    others = list(dict.fromkeys(present))
    return [i for i in shared if i in others] + [i for i in others if i not in shared]


def short_names() -> dict[str, str]:
    """Id -> its ASCII name on the overlay's status line: its first chat word, the shared
    words first, then each race's (RaceProfile.chat_words), then the coach's rules."""
    from copilot.config import RACE_NAMES
    from copilot.races import RaceNotSupported, get_race

    pairs = {**words(MICRO), **words(MACRO)}
    out = first_words(pairs)
    for race in RACE_NAMES:
        try:
            race_words = get_race(race).chat_words
        except RaceNotSupported:
            continue
        for behavior_id, word in first_words(race_words).items():
            out.setdefault(behavior_id, word)
    for behavior_id, word in first_words(words(COACH_RULES)).items():
        out.setdefault(behavior_id, word)
    out.setdefault("reinforce", "reinforce")  # the Computer's reinforcements (deviation 264)
    return out
