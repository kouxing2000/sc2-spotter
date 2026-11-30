"""A silent voice for scenarios: what the copilot says is recorded, not spoken (code audit,
2026-11-26: seven scenarios had their own copy: coach, coach_steps, drain, gas_plan, mineout,
money, simtest).

`silent_voice(bot, heard)` is a Voice (copilot/coach/voice.py) whose process is FakeSay: it
"speaks" for as long as the real one would, in game time, so the voice's queue, its urgent lines
and its pauses work as in a game. Each line goes to `heard(game time, text)` as it starts.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from copilot.coach.voice import KEYS_ENV, TEXT_ENV, Voice, full_text

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

Heard = Callable[[float, str], None]  # (game time, rounded to 0.1 s; the text with its keys)


class FakeSay:
    """A Popen stand-in: 'speaks' for 0.6 s + 0.15 s per character of game time (Mandarin); an
    English line (all ASCII, game.language en) for 1.0 s + 0.04 s per character. Measured
    2026-11-27 into WAV files, Microsoft David at Rate 2: 14 characters 1.85 s, 32 2.70 s, 46
    3.03 s, 67 3.80 s (the Mandarin rate made English lines twice as long as they are)."""

    def __init__(self, bot: CopilotBot, text: str) -> None:
        self.bot = bot
        english = text.isascii()
        self.until = bot.time + (1.0 + 0.04 * len(text) if english else 0.6 + 0.15 * len(text))

    def poll(self) -> int | None:
        return None if self.bot.time < self.until else 0

    def terminate(self) -> None:
        self.until = self.bot.time


def spoken_text(argv: Sequence[str], env: Mapping[str, str] | None) -> str:
    """The line a Voice gave its process: on Windows the words and the keys in two variables
    (others may be in `env` too), elsewhere the last argument."""
    if env and TEXT_ENV in env:
        return full_text(env[TEXT_ENV], env.get(KEYS_ENV) or None)
    return argv[-1]


def said_form(chat: str) -> str:
    """A game chat line as the voice said it (voice.chat): the words, then the keys after the
    language's comma instead of in brackets (pipeline.chat_line the other way)."""
    if chat.endswith("]") and " [" in chat:
        words, keys = chat[:-1].rsplit(" [", 1)
        return full_text(words, keys)
    return chat


def silent_voice(bot: CopilotBot, heard: Heard | None = None) -> Voice:
    """For `bot.copilot.speaker`: nothing is spoken; each line goes to `heard`."""

    def popen(argv: list[str], env: dict[str, str] | None = None, **_: Any) -> FakeSay:
        text = spoken_text(argv, env)
        if heard is not None:
            heard(round(bot.time, 1), text)
        return FakeSay(bot, text)

    return Voice(bot.cfg.voice, popen=popen, clock=lambda: bot.time)
