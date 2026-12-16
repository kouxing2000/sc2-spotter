"""The coach's voice with the section 8 queue (Phase 3): Mandarin, or English (game.language en,
`for_language`: voice_en / windows_culture_en; Steven, 2026-11-27).

One line at a time, started with Popen and never waited for (rule 5); `pump()` runs every step
and only polls the process. Rules of the queue (section 8):
  - a line with a higher priority than the one playing interrupts it (terminate, then start)
  - otherwise it waits; at most `queue_max` lines wait, and past that the oldest of the lowest
    priority is dropped
  - at least `min_gap_s` between the starts of two lines (an interrupting line does not wait)
  - urgent lines (on/off announcements) are above every rule (URGENT)
Added: a waiting line older than `max_queue_age_s` is dropped, since it may no longer be true;
a new line from a rule replaces that rule's waiting line. Muted: nothing plays, nothing waits.
A line given `still` (a check) is asked again just before it starts from the queue, and dropped
("stale") when it no longer holds: a build step's line waiting behind another while you
started that step (simtest 2026-11-24: "下一步, 升级巢穴" said 0.4 s after the lair was
started; deviation 166).

Hotkeys (`keys`, e.g. "B B"; Steven, G3 game: "I cannot tell which build shortcut, it is too
fast"): said after the words, each key on its own with a short pause, at `keys_rate`.

What happened to each line (started or why not) is kept for `drain_outcomes()`; the pipeline
writes the coach's lines to telemetry from it (section 10: {loop, rule, text, spoken}), and
sends each line that started to the game chat too (voice.chat; Steven, 2026-11-29; since
deviation 344 only the build's steps and the plan's calls by default: voice.chat_rules).

Windows (S6, deviations 14-15): Windows PowerShell 5.1 runs one fixed System.Speech script given
with -EncodedCommand; the text travels in an environment variable, so the command line never
changes (Defender flagged changing -EncodedCommand payloads in S6); the keys travel in a second
variable. The first enabled SAPI5 voice of `windows_culture` speaks (e.g. Microsoft Huihui
Desktop), through a PromptBuilder in that voice's culture (another culture could switch the
voice). Checked 2026-11-22 into a WAV file: Huihui; "next: barracks" plus B B at Slow
3.6 s, against 2.6 s for the old single line. macOS: `say -v -r`, the keys after a comma.

English: `installed(cfg)` asks once, before the game (main.py, never in on_step: rule 5), whether
a voice of the language is installed; this machine has Microsoft Zira and David (en-US), as
English Windows does. Without one main.py warns and the game speaks Chinese.
"""

from __future__ import annotations

import base64
import itertools
import ntpath
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from copilot.config import VoiceConfig

TEXT_ENV = "COPILOT_VOICE_TEXT"
KEYS_ENV = "COPILOT_VOICE_KEYS"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
URGENT = 100  # above every rule priority (0-99)


@dataclass(frozen=True)
class Outcome:
    """What became of one line: spoken (it started) or not, and why."""

    rule: str | None  # None: not a coach line (on/off announcements)
    text: str  # with the keys after a full-width comma, as said
    spoken: bool
    # started | interrupting | queue_full | replaced | expired | stale | muted | error | silent
    why: str
    # the words and the hotkeys apart (None: `text` is all of it): the game chat shows the
    # keys in brackets (pipeline.chat_line; voice.chat). `text` already has both: not compared
    words: str | None = field(default=None, compare=False)
    keys: str | None = field(default=None, compare=False)


class Speaker(Protocol):
    muted: bool

    def say(
        self,
        text: str,
        urgent: bool = False,
        *,
        priority: int = 0,
        rule: str | None = None,
        keys: str | None = None,
        still: Callable[[], bool] | None = None,
    ) -> bool: ...

    def pump(self) -> None: ...

    def drain_outcomes(self) -> list[Outcome]: ...

    def close(self) -> None: ...


class NullSpeaker:
    """Says nothing (scenarios, tests, voice disabled); still tracks mute for the overlay, and
    reports each line as not spoken so telemetry shows which rules fired."""

    def __init__(self) -> None:
        self.muted = False
        self._outcomes: list[Outcome] = []

    def say(
        self,
        text: str,
        urgent: bool = False,
        *,
        priority: int = 0,
        rule: str | None = None,
        keys: str | None = None,
        still: Callable[[], bool] | None = None,
    ) -> bool:
        why = "muted" if self.muted else "silent"
        self._outcomes.append(Outcome(rule, full_text(text, keys), False, why, text, keys))
        return False

    def pump(self) -> None:
        pass

    def drain_outcomes(self) -> list[Outcome]:
        out, self._outcomes = self._outcomes, []
        return out

    def close(self) -> None:
        pass


class RecordingSpeaker(NullSpeaker):
    """Keeps what would have been said, with no queue (tests)."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[tuple[str, bool]] = []
        self.priorities: list[int] = []

    def say(
        self,
        text: str,
        urgent: bool = False,
        *,
        priority: int = 0,
        rule: str | None = None,
        keys: str | None = None,
        still: Callable[[], bool] | None = None,
    ) -> bool:
        said = full_text(text, keys)
        if self.muted:
            self._outcomes.append(Outcome(rule, said, False, "muted", text, keys))
            return False
        self.lines.append((said, urgent))
        self.priorities.append(URGENT if urgent else priority)
        self._outcomes.append(Outcome(rule, said, True, "started", text, keys))
        return True


def full_text(text: str, keys: str | None) -> str:
    """The words, then the hotkeys after a comma: full-width after Chinese, ", " after English."""
    if not keys:
        return text
    return f"{text}, {keys}" if text.isascii() else f"{text}，{keys}"


def for_language(cfg: VoiceConfig, language: str) -> VoiceConfig:
    """The voice settings that speak `language`: en takes voice_en and windows_culture_en."""
    if language != "en":
        return cfg
    return cfg.model_copy(update={"voice": cfg.voice_en, "windows_culture": cfg.windows_culture_en})


def installed(cfg: VoiceConfig, timeout_s: float = 20.0) -> bool | None:
    """Is a voice for these settings installed (Windows: an enabled SAPI5 voice of
    windows_culture; macOS: `voice`)? None when it cannot be told. Runs a process and waits:
    only before a game, never in on_step (rule 5)."""
    if sys.platform == "win32":
        exe = voice_argv(cfg, "")[0][0]
        culture = cfg.windows_culture
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | "
            f"Where-Object {{ $_.Enabled -and $_.VoiceInfo.Culture.Name -eq '{culture}' }} "
            "| ForEach-Object { $_.VoiceInfo.Name }"
        )
        argv = [exe, "-NoProfile", "-NonInteractive", "-Command", script]
    else:
        argv = ["say", "-v", "?"]
    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=NO_WINDOW,
        )
        out, _ = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        return None
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    if sys.platform == "win32":
        return bool(out.strip())
    return any(line.split(" ")[0] == cfg.voice for line in out.splitlines())


def sapi_script(cfg: VoiceConfig) -> str:
    ss = "System.Speech.Synthesis"
    return "\n".join(
        [
            "Add-Type -AssemblyName System.Speech",
            f"$s = New-Object {ss}.SpeechSynthesizer",
            "$v = $s.GetInstalledVoices() | Where-Object "
            f"{{ $_.Enabled -and $_.VoiceInfo.Culture.Name -eq '{cfg.windows_culture}' }} "
            "| Select-Object -First 1",
            "if (-not $v) { exit 3 }",
            "$s.SelectVoice($v.VoiceInfo.Name)",
            f"$s.Rate = {cfg.windows_rate}",
            f"$p = New-Object {ss}.PromptBuilder($v.VoiceInfo.Culture)",
            f"$p.AppendText($env:{TEXT_ENV})",
            f"$keys = $env:{KEYS_ENV}",
            "if ($keys) {",
            f"  $p.AppendBreak([{ss}.PromptBreak]::Small)",
            f"  $st = New-Object {ss}.PromptStyle",
            f"  $st.Rate = [{ss}.PromptRate]::{cfg.keys_rate}",
            "  $p.StartStyle($st)",
            "  foreach ($k in $keys.Split(' ')) {",
            f"    $p.AppendText($k); $p.AppendBreak([{ss}.PromptBreak]::Small)",
            "  }",
            "  $p.EndStyle()",
            "}",
            "$s.Speak($p)",
        ]
    )


def voice_argv(
    cfg: VoiceConfig, text: str, keys: str | None = None
) -> tuple[list[str], dict[str, str] | None]:
    """argv and environment (None: inherit) that speak `text` (then `keys`, slowly) once."""
    if sys.platform == "win32":
        exe = ntpath.join(
            os.environ.get("SYSTEMROOT", r"C:\Windows"),
            "System32",
            "WindowsPowerShell",
            "v1.0",
            "powershell.exe",
        )
        encoded = base64.b64encode(sapi_script(cfg).encode("utf-16-le")).decode("ascii")
        env = dict(os.environ)
        env[TEXT_ENV] = text
        env[KEYS_ENV] = keys or ""
        return [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded], env
    return ["say", "-v", cfg.voice, "-r", str(cfg.rate), full_text(text, keys)], None


@dataclass
class _Line:
    text: str
    priority: int
    rule: str | None
    queued_at: float
    seq: int
    keys: str | None = None
    still: Callable[[], bool] | None = None  # asked before it starts from the queue

    @property
    def said(self) -> str:
        return full_text(self.text, self.keys)

    def outcome(self, spoken: bool, why: str) -> Outcome:
        return Outcome(self.rule, self.said, spoken, why, self.text, self.keys)


class Voice:
    def __init__(
        self,
        cfg: VoiceConfig,
        popen: Callable[..., Any] = subprocess.Popen,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.cfg = cfg
        self.muted = False
        self._popen = popen
        self._clock = clock
        self._proc: Any = None
        self._playing: _Line | None = None
        self._queue: list[_Line] = []
        self._outcomes: list[Outcome] = []
        self._seq = itertools.count()
        self._last = float("-inf")
        self.started = 0
        self.dropped = 0
        self.errors = 0

    # ------------------------------------------------------------ public

    def speaking(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def waiting(self) -> list[str]:
        return [line.said for line in self._queue]

    def say(
        self,
        text: str,
        urgent: bool = False,
        *,
        priority: int = 0,
        rule: str | None = None,
        keys: str | None = None,
        still: Callable[[], bool] | None = None,
    ) -> bool:
        """Start `text` now, or queue it. False when it was refused or dropped right away."""
        if self.muted:
            self._drop(_Line(text, priority, rule, 0.0, 0, keys), "muted")
            return False
        now = self._clock()
        line = _Line(text, URGENT if urgent else priority, rule, now, next(self._seq), keys, still)
        if self.speaking():
            current = self._playing.priority if self._playing is not None else 0
            if line.priority > current:
                self._proc.terminate()
                return self._start(line, now, "interrupting")
            return self._enqueue(line)
        if urgent or (not self._queue and now - self._last >= self.cfg.min_gap_s):
            return self._start(line, now, "started")
        return self._enqueue(line)

    def pump(self) -> None:
        """Every step: drop stale lines, and start the best waiting line when the gap allows."""
        if self.muted:
            if self.speaking():
                self._proc.terminate()
            for line in self._queue:
                self._drop(line, "muted")
            self._queue = []
            return
        now = self._clock()
        fresh = []
        for line in self._queue:
            if now - line.queued_at > self.cfg.max_queue_age_s:
                self._drop(line, "expired")
            else:
                fresh.append(line)
        self._queue = fresh
        if not self._queue or self.speaking() or now - self._last < self.cfg.min_gap_s:
            return
        fresh = []
        for line in self._queue:  # only now, when one could start: no longer true, dropped
            if line.still is not None and not line.still():
                self._drop(line, "stale")
            else:
                fresh.append(line)
        self._queue = fresh
        if not self._queue:
            return
        best = max(self._queue, key=lambda line: (line.priority, -line.seq))
        self._queue.remove(best)
        self._start(best, now, "started")

    def drain_outcomes(self) -> list[Outcome]:
        out, self._outcomes = self._outcomes, []
        return out

    def close(self) -> None:
        if self.speaking():
            self._proc.terminate()

    # ------------------------------------------------------------ internals

    def _enqueue(self, line: _Line) -> bool:
        if line.rule is not None:
            for old in [q for q in self._queue if q.rule == line.rule]:
                self._queue.remove(old)
                self._drop(old, "replaced")
        self._queue.append(line)
        if len(self._queue) <= self.cfg.queue_max:
            return True
        lowest = min(q.priority for q in self._queue)
        victim = min((q for q in self._queue if q.priority == lowest), key=lambda q: q.seq)
        self._queue.remove(victim)
        self._drop(victim, "queue_full")
        return victim is not line

    def _start(self, line: _Line, now: float, why: str) -> bool:
        argv, env = voice_argv(self.cfg, line.text, line.keys)
        try:
            self._proc = self._popen(
                argv,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            )
        except OSError:  # e.g. Defender refusing the command line: lose this line only
            self._proc = None
            self._playing = None
            self.errors += 1
            self._outcomes.append(line.outcome(False, "error"))
            return False
        self._playing = line
        self._last = now
        self.started += 1
        self._outcomes.append(line.outcome(True, why))
        return True

    def _drop(self, line: _Line, why: str) -> None:
        self.dropped += 1
        self._outcomes.append(line.outcome(False, why))
