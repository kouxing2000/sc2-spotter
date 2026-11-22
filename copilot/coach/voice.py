"""Minimal Mandarin voice (Phase 2; Steven chose it for the auto behaviors' remind mode).

One line at a time, started with Popen and never waited for (rule 5). An urgent line (on/off
announcements) interrupts the current one; any other line is dropped while one is playing or
within `min_gap_s` of the last. Phase 3's `coach/` replaces this with the full queue.

Windows (S6, deviations 14-15): Windows PowerShell 5.1 runs one fixed System.Speech script given
with -EncodedCommand; the text travels in an environment variable, so the command line never
changes (Defender flagged changing -EncodedCommand payloads in S6). The first enabled SAPI5
voice of `windows_culture` speaks (e.g. Microsoft Huihui Desktop). macOS: `say -v -r`.
"""

from __future__ import annotations

import base64
import ntpath
import os
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any, Protocol

from copilot.config import VoiceConfig

TEXT_ENV = "COPILOT_VOICE_TEXT"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Speaker(Protocol):
    muted: bool

    def say(self, text: str, urgent: bool = False) -> bool: ...

    def close(self) -> None: ...


class NullSpeaker:
    """Says nothing (scenarios, tests, voice disabled); still tracks mute for the overlay."""

    def __init__(self) -> None:
        self.muted = False

    def say(self, text: str, urgent: bool = False) -> bool:
        return False

    def close(self) -> None:
        pass


class RecordingSpeaker(NullSpeaker):
    """Keeps what would have been said (tests)."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[tuple[str, bool]] = []

    def say(self, text: str, urgent: bool = False) -> bool:
        if self.muted:
            return False
        self.lines.append((text, urgent))
        return True


def sapi_script(cfg: VoiceConfig) -> str:
    return "\n".join(
        [
            "Add-Type -AssemblyName System.Speech",
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
            "$v = $s.GetInstalledVoices() | Where-Object "
            f"{{ $_.Enabled -and $_.VoiceInfo.Culture.Name -eq '{cfg.windows_culture}' }} "
            "| Select-Object -First 1",
            "if (-not $v) { exit 3 }",
            "$s.SelectVoice($v.VoiceInfo.Name)",
            f"$s.Rate = {cfg.windows_rate}",
            f"$s.Speak($env:{TEXT_ENV})",
        ]
    )


def voice_argv(cfg: VoiceConfig, text: str) -> tuple[list[str], dict[str, str] | None]:
    """argv and environment (None: inherit) that speak `text` once."""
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
        return [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded], env
    return ["say", "-v", cfg.voice, "-r", str(cfg.rate), text], None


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
        self._last = float("-inf")
        self.started = 0
        self.dropped = 0
        self.errors = 0

    def speaking(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def say(self, text: str, urgent: bool = False) -> bool:
        """Start speaking `text` now; False when muted, dropped, or the process did not start."""
        if self.muted:
            return False
        now = self._clock()
        if self.speaking():
            if not urgent:
                self.dropped += 1
                return False
            self._proc.terminate()
        elif not urgent and now - self._last < self.cfg.min_gap_s:
            self.dropped += 1
            return False
        argv, env = voice_argv(self.cfg, text)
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
            self.errors += 1
            return False
        self._last = now
        self.started += 1
        return True

    def close(self) -> None:
        if self.speaking():
            self._proc.terminate()
