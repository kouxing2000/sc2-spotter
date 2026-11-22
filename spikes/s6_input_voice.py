"""S6 input and voice [needs human]: global hotkeys while SC2 has focus, and a non-blocking voice.

Checks, with the game window in front:
  1. pynput receives F13-F16 and the mouse side buttons (mouse4 / mouse5);
  2. those inputs do not trigger anything in SC2 (the human watches; the spike also logs any
     action SC2 reports within ~0.5 s after an input);
  3. a Mandarin voice line started with Popen returns at once and the game does not stutter
     while it speaks (step-interval percentiles while speaking vs silent).

macOS: `say -v Tingting -r 220`. pynput 1.8 reports every non-left/right mouse button as
``Button.middle`` (pynput/mouse/_darwin.py), so a listen-only tap subclass reads the raw button
number (2 = middle, 3 = mouse4, 4 = mouse5). The S6 preflight checks Accessibility and Input
Monitoring. Quartz (pyobjc) is installed only on macOS, so it is imported inside a platform check.

Windows: pynput's public API reports the side buttons as ``Button.x1`` / ``Button.x2``
(pynput/mouse/_win32.py), so a plain ``mouse.Listener`` is enough. The voice is SAPI5 through
PowerShell's System.Speech (only "Desktop" voices, HKLM\\SOFTWARE\\Microsoft\\Speech\\Voices; it
cannot see OneCore voices), a zh-CN voice such as Microsoft Huihui Desktop. Each line is one
``powershell.exe -EncodedCommand`` process running the same fixed script; the text goes in an
environment variable (see SAPI_SPEAK_SCRIPT). The S6 preflight checks that the keyboard and
mouse hooks stay up, that a zh-CN voice is installed and that the voice command line runs (output
to null), and records whether this process is elevated: SC2 started by the spike inherits our
token, but if an elevated SC2 window had focus while we are not elevated, Windows (UIPI) would
hide its input from our hooks. So the spike also samples the foreground process and its
elevation.

Other systems stop at the S6 preflight, before SC2 starts. Printable keys are counted, never
logged by content. Steps: docs/manual-test.md.
"""

from __future__ import annotations

import base64
import ntpath
import os
import queue
import subprocess
import sys
import time
from typing import Any, NamedTuple

from pynput import keyboard, mouse

from copilot.preflight import WINDOWS
from spikes._harness import VERDICT_HUMAN, SpikeBot, percentiles, raw_actions, run_spike

DURATION_S = 120
VOICE = "Tingting"
RATE = "220"
SPEECH_TEST_EVERY_S = 15.0
SPEECH_TEST_TEXT = "语音测试：这句话用来检查播放时游戏是否卡顿。"
REACTION_WINDOW_LOOPS = 12
LISTENER_GRACE_S = 0.5
FOREGROUND_SAMPLE_EVERY_S = 1.0
TARGET_KEYS = ["f13", "f14", "f15", "f16"]
BUTTON_NAMES = {2: "middle", 3: "mouse4", 4: "mouse5"}
# Windows: pynput Button member name -> our name. Left and right clicks are ignored.
WIN_BUTTON_NAMES = {"middle": "middle", "x1": "mouse4", "x2": "mouse5"}
WIN_VOICE_CULTURE = "zh-CN"
# System.Speech Rate runs -10..10 and scales speed by about 3 ** (Rate / 10); 2 is ~1.25x the
# default, like `say -r 220` against its ~175 wpm default. Approximate, to be checked by ear.
WIN_RATE = 2
SC2_EXE = WINDOWS.binary.name
# OneCore voices (System.Speech cannot use them), to explain a missing zh-CN voice.
ONECORE_VOICES_KEY = r"SOFTWARE\Microsoft\Speech_OneCore\Voices\Tokens"
ZH_CN_LCID = "804"  # Attributes\Language of a voice token: hex LCIDs separated by ';'
SPOKEN = {
    "f13": "F13",
    "f14": "F14",
    "f15": "F15",
    "f16": "F16",
    "mouse4": "侧键四",
    "mouse5": "侧键五",
    "middle": "中键",
}

InputEvent = tuple[float, str, str, bool]  # (perf_counter, kind, name, injected)

NOT_PORTED = (
    "S6 runs on macOS (Quartz event tap, `say -v Tingting`) and Windows (pynput hooks, SAPI "
    "voice) only; this system is not supported"
)

# Filled by check_input_and_voice (runs before SC2 starts) and copied into the summary.
PREFLIGHT_NOTES: dict[str, Any] = {}

if sys.platform == "darwin":
    import Quartz

    class SideButtonListener(mouse.Listener):
        """Listen-only tap for 'other' mouse buttons that reports the raw button number."""

        _EVENTS = Quartz.CGEventMaskBit(Quartz.kCGEventOtherMouseDown)

        def __init__(self, sink: queue.SimpleQueue[InputEvent]) -> None:
            super().__init__()
            self._sink = sink

        def _handle_message(self, _proxy, event_type, event, _refcon, injected):
            number = Quartz.CGEventGetIntegerValueField(event, Quartz.kCGMouseEventButtonNumber)
            name = BUTTON_NAMES.get(number, f"button{number}")
            self._sink.put((time.perf_counter(), "mouse", name, bool(injected)))

else:
    # pyobjc is macOS-only. check_input_and_voice returns before touching Quartz off macOS.
    Quartz: Any = None

if sys.platform == "win32":
    import ctypes
    import winreg
    from ctypes import wintypes

    NO_WINDOW = subprocess.CREATE_NO_WINDOW  # no console window may pop up over SC2

    # Own WinDLL objects: prototypes set on ctypes.windll's shared ones would also apply to
    # pynput's calls through them. Handles need restype HANDLE or they are cut to 32 bits.
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    _advapi32.OpenProcessToken.restype = wintypes.BOOL
    _advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _advapi32.GetTokenInformation.restype = wintypes.BOOL
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _TOKEN_QUERY = 0x0008
    _TOKEN_ELEVATION = 20  # TOKEN_INFORMATION_CLASS.TokenElevation

    def spike_elevated() -> bool | None:
        """Whether this process runs elevated (as administrator)."""
        return bool(ctypes.windll.shell32.IsUserAnAdmin())

    def process_info(pid: int) -> tuple[str, bool | None]:
        """(exe file name, elevated) of a process; "?" / None where Windows does not say."""
        handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return "?", None
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buf))
            ok = _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
            exe = buf.value.rsplit("\\", 1)[-1] if ok else "?"
            elevated: bool | None = None
            token = wintypes.HANDLE()
            if _advapi32.OpenProcessToken(handle, _TOKEN_QUERY, ctypes.byref(token)):
                try:
                    value, length = wintypes.DWORD(), wintypes.DWORD()
                    if _advapi32.GetTokenInformation(
                        token,
                        _TOKEN_ELEVATION,
                        ctypes.byref(value),
                        ctypes.sizeof(value),
                        ctypes.byref(length),
                    ):
                        elevated = bool(value.value)
                finally:
                    _kernel32.CloseHandle(token)
            return exe, elevated
        finally:
            _kernel32.CloseHandle(handle)

    def foreground_app() -> tuple[str, bool | None] | None:
        """(exe, elevated) of the window that has focus; a few syscalls, never blocks."""
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return process_info(pid.value)

    def onecore_zh_voices() -> list[str]:
        """zh-CN voices registered only for OneCore (which System.Speech cannot use)."""
        found: list[str] = []
        try:
            root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ONECORE_VOICES_KEY)
        except OSError:
            return found
        with root:
            index = 0
            while True:
                try:
                    token = winreg.EnumKey(root, index)
                except OSError:
                    break
                index += 1
                try:
                    with winreg.OpenKey(root, token) as key:
                        name = str(winreg.QueryValueEx(key, "")[0])
                    with winreg.OpenKey(root, token + "\\Attributes") as attributes:
                        language = str(winreg.QueryValueEx(attributes, "Language")[0])
                except OSError:
                    continue
                if ZH_CN_LCID in language.lower().split(";"):
                    found.append(name)
        return found

else:
    NO_WINDOW = 0

    def spike_elevated() -> bool | None:
        return None

    def foreground_app() -> tuple[str, bool | None] | None:
        return None

    def onecore_zh_voices() -> list[str]:
        return []


VOICE_TEXT_ENV = "S6_VOICE_TEXT"
VOICE_SILENT_ENV = "S6_VOICE_SILENT"
EXIT_NO_VOICE = 3

# One fixed script for every line; the text travels in an environment variable. The text never
# reaches a command line, so nothing needs quoting, and the command line never changes: while
# this port was written, Defender's command-line scan flagged some -EncodedCommand test payloads
# as Trojan:Win32/Commando.C!ml and CreateProcess failed with "Access is denied". The S6
# preflight runs this same command line once with output to null.
SAPI_SPEAK_SCRIPT = "\n".join(
    [
        "Add-Type -AssemblyName System.Speech",
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
        "$v = $s.GetInstalledVoices() | Where-Object "
        f"{{ $_.Enabled -and $_.VoiceInfo.Culture.Name -eq '{WIN_VOICE_CULTURE}' }} "
        "| Select-Object -First 1",
        f"if (-not $v) {{ exit {EXIT_NO_VOICE} }}",
        "$s.SelectVoice($v.VoiceInfo.Name)",
        f"$s.Rate = {WIN_RATE}",
        f"if ($env:{VOICE_SILENT_ENV}) {{ $s.SetOutputToNull() }}",
        f"$s.Speak($env:{VOICE_TEXT_ENV})",
    ]
)

SAPI_LIST_SCRIPT = "\n".join(
    [
        "$ErrorActionPreference = 'Stop'",
        "[Console]::OutputEncoding = [Text.Encoding]::UTF8",
        "Add-Type -AssemblyName System.Speech",
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
        "foreach ($v in $s.GetInstalledVoices()) {",
        "  '{0}|{1}|{2}' -f $v.VoiceInfo.Culture.Name, $v.Enabled, $v.VoiceInfo.Name",
        "}",
    ]
)


class SapiVoice(NamedTuple):
    culture: str
    enabled: bool
    name: str


def powershell_command(script: str) -> list[str]:
    """argv for Windows PowerShell 5.1 running `script`, passed as base64 of UTF-16LE."""
    exe = ntpath.join(
        os.environ.get("SYSTEMROOT", r"C:\Windows"),
        "System32",
        "WindowsPowerShell",
        "v1.0",
        "powershell.exe",
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded]


def voice_command(text: str) -> tuple[list[str], dict[str, str] | None]:
    """argv and environment (None: inherit ours) that speak `text` once."""
    if sys.platform == "win32":
        env = {k: v for k, v in os.environ.items() if k.upper() != VOICE_SILENT_ENV}
        env[VOICE_TEXT_ENV] = text
        return powershell_command(SAPI_SPEAK_SCRIPT), env
    return ["say", "-v", VOICE, "-r", RATE, text], None


def voice_description() -> str:
    if sys.platform == "win32":
        voice = PREFLIGHT_NOTES.get("voice", f"first {WIN_VOICE_CULTURE} voice")
        return f"System.Speech (SAPI5) via powershell.exe: {voice}, Rate {WIN_RATE}"
    return f"say -v {VOICE} -r {RATE}"


def parse_sapi_voices(stdout: str) -> list[SapiVoice]:
    """Lines of SAPI_LIST_SCRIPT, `culture|enabled|name`, as SapiVoice tuples."""
    voices = []
    for line in stdout.splitlines():
        parts = line.strip().split("|", 2)
        if len(parts) == 3:
            voices.append(SapiVoice(parts[0], parts[1].strip().lower() == "true", parts[2]))
    return voices


def sapi_voices() -> list[SapiVoice]:
    """The voices System.Speech can use. Runs PowerShell once; only call before SC2 starts."""
    out = subprocess.run(
        powershell_command(SAPI_LIST_SCRIPT),
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=60,
        creationflags=NO_WINDOW,
    )
    if out.returncode != 0:
        detail = out.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"exit code {out.returncode}: {detail[-500:]}")
    return parse_sapi_voices(out.stdout.decode("utf-8", errors="replace"))


def windows_button_name(button: Any) -> str | None:
    """Our name for a pynput Windows mouse button; None for left and right clicks."""
    name = str(getattr(button, "name", button))
    if name in ("left", "right"):
        return None
    return WIN_BUTTON_NAMES.get(name, f"button_{name}")


def windows_button_listener(sink: queue.SimpleQueue[InputEvent]) -> mouse.Listener:
    def on_click(_x: int, _y: int, button: Any, pressed: bool, injected: bool = False) -> None:
        name = windows_button_name(button)
        if pressed and name is not None:
            sink.put((time.perf_counter(), "mouse", name, bool(injected)))

    return mouse.Listener(on_click=on_click)


def side_button_listener(sink: queue.SimpleQueue[InputEvent]) -> mouse.Listener:
    if sys.platform == "darwin":
        return SideButtonListener(sink)
    if sys.platform == "win32":
        return windows_button_listener(sink)
    raise RuntimeError(NOT_PORTED)


def key_name(key: keyboard.Key | keyboard.KeyCode | None) -> str:
    if isinstance(key, keyboard.Key):
        return key.name
    if isinstance(key, keyboard.KeyCode):
        return "printable" if key.char else f"vk{key.vk}"
    return "unknown"


def check_input_and_voice() -> str | None:
    """Before SC2 launches: fail if input can't be watched or the voice is missing."""
    PREFLIGHT_NOTES.clear()
    if sys.platform == "darwin":
        return _check_macos()
    if sys.platform == "win32":
        return _check_windows()
    return NOT_PORTED


def _check_macos() -> str | None:
    # No listener.wait(): it has no timeout and never returns if the listener thread dies
    # before it is ready. A dead thread after the grace period means the tap failed.
    listener = keyboard.Listener()
    listener.start()
    time.sleep(LISTENER_GRACE_S)
    trusted, alive = listener.IS_TRUSTED, listener.is_alive()
    listener.stop()
    listen_access = bool(Quartz.CGPreflightListenEventAccess())
    if not (trusted and alive and listen_access):
        return (
            "this terminal app may not watch keyboard/mouse input "
            f"(Accessibility={trusted}, Input Monitoring={listen_access}, "
            f"event tap running={alive}). "
            "Open System Settings > Privacy & Security, enable your terminal app under BOTH "
            "Accessibility and Input Monitoring, quit and reopen the terminal, rerun."
        )
    voices = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=10).stdout
    if not any(line.startswith(f"{VOICE} ") for line in voices.splitlines()):
        return (
            f"macOS voice {VOICE} is not installed. System Settings > Accessibility > "
            "Spoken Content > System voice > Manage Voices > Chinese (China mainland) > Tingting."
        )
    PREFLIGHT_NOTES["voice"] = VOICE
    return None


_DEFENDER_HINT = (
    " (if it says 'Access is denied': Windows Security > Virus & threat protection > "
    "Protection history may show that Defender blocked the powershell.exe command line)"
)


def _check_windows() -> str | None:
    elevated = spike_elevated()
    PREFLIGHT_NOTES["spike_elevated"] = elevated
    print(
        f"[s6] this process is {'elevated' if elevated else 'not elevated'} "
        "(SC2 started by the spike runs at the same level)",
        flush=True,
    )
    # Same reasoning as on macOS: no wait(); a thread that died within the grace period means
    # the low-level hook could not be installed.
    listeners = {"keyboard": keyboard.Listener(), "mouse": mouse.Listener()}
    for listener in listeners.values():
        listener.start()
    time.sleep(LISTENER_GRACE_S)
    alive = {kind: listener.is_alive() for kind, listener in listeners.items()}
    for listener in listeners.values():
        listener.stop()
    if not all(alive.values()):
        return (
            f"pynput's low-level input hooks did not stay running ({alive}). Copy the terminal "
            "output into the S6 section of docs/spike-results.md."
        )

    try:
        voices = sapi_voices()
    except (OSError, subprocess.SubprocessError, RuntimeError) as e:
        return f"could not list System.Speech voices with powershell.exe: {e}{_DEFENDER_HINT}"
    chinese = [v for v in voices if v.enabled and v.culture.lower() == WIN_VOICE_CULTURE.lower()]
    if chinese:
        PREFLIGHT_NOTES["voice"] = chinese[0].name
        print(f"[s6] voice: {chinese[0].name} ({chinese[0].culture})", flush=True)
        return _check_silent_line()
    installed = ", ".join(f"{v.name} ({v.culture})" for v in voices) or "none"
    onecore = onecore_zh_voices()
    if onecore:
        return (
            f"the Chinese voices on this PC ({', '.join(onecore)}) are OneCore voices only, "
            "which System.Speech (SAPI5) cannot use; it sees: "
            f"{installed}. S6 needs a SAPI5 'Desktop' {WIN_VOICE_CULTURE} voice such as "
            "Microsoft Huihui Desktop. Speaking through OneCore (WinRT "
            "Windows.Media.SpeechSynthesis) is not written yet: record this in the S6 section "
            "of docs/spike-results.md instead of copying registry keys by hand."
        )
    return (
        f"no {WIN_VOICE_CULTURE} voice that System.Speech can use (installed: {installed}). "
        "Settings > Time & Language > Language: add Chinese (Simplified, China) with "
        "'Text-to-speech' checked and 'Set as my Windows display language' unchecked; if it "
        "is already listed, select it > Options and download its speech feature. Then rerun: "
        "a voice such as Microsoft Huihui Desktop should appear."
    )


def _check_silent_line() -> str | None:
    """Run the exact in-game voice command line once, with the output going to null."""
    argv, env = voice_command(SPEECH_TEST_TEXT)
    env = {**(env or {}), VOICE_SILENT_ENV: "1"}
    try:
        out = subprocess.run(
            argv,
            env=env,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
            creationflags=NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as e:
        return f"the voice command line did not run: {e}{_DEFENDER_HINT}"
    if out.returncode != 0:
        detail = out.stderr.decode("utf-8", errors="replace").strip()[-500:]
        return f"a silent test line exited with code {out.returncode}: {detail}"
    return None


class S6InputVoice(SpikeBot):
    spike_id = "s6"

    def __init__(self) -> None:
        super().__init__()
        self.events: queue.SimpleQueue[InputEvent] = queue.SimpleQueue()
        self.kb: keyboard.Listener | None = None
        self.mouse: mouse.Listener | None = None
        self.proc: subprocess.Popen[bytes] | None = None
        self.seen: dict[str, int] = {}
        self.popen_ms: list[float] = []
        self.queue_latency_ms: list[float] = []
        self.interval_speaking: list[float] = []
        self.interval_silent: list[float] = []
        self.last_wall: float | None = None
        self.next_speech_test = 5.0
        self.last_input_loop: int | None = None
        self.last_input_name = ""
        self.reactions: list[dict[str, Any]] = []
        self.listeners_alive: dict[str, bool] | None = None
        self.voice_exits: dict[str, int] = {}
        self.spike_elevated: bool | None = None
        self.next_foreground_sample = 0.0
        self.foreground_samples: dict[str, int] = {}
        self.foreground_at_input: dict[str, int] = {}
        self.sc2_elevated: bool | None = None
        self.uipi_warned = False

    async def on_start(self) -> None:
        await super().on_start()

        def on_press(key: keyboard.Key | keyboard.KeyCode | None, injected: bool = False) -> None:
            self.events.put((time.perf_counter(), "key", key_name(key), bool(injected)))

        self.kb = keyboard.Listener(on_press=on_press)
        self.mouse = side_button_listener(self.events)
        # Not wait(): it can block forever, and on_start runs inside the game loop.
        self.kb.start()
        self.mouse.start()
        self.spike_elevated = spike_elevated()
        self.log.emit(
            "listeners_started",
            platform=sys.platform,
            voice=voice_description(),
            spike_elevated=self.spike_elevated,
        )

    def speaking(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def reap_voice(self) -> None:
        """Record the exit code of a voice line that ended by itself (poll() never blocks)."""
        if self.proc is not None and self.proc.poll() is not None:
            code = str(self.proc.returncode)
            self.voice_exits[code] = self.voice_exits.get(code, 0) + 1
            self.log.emit("voice_exit", returncode=self.proc.returncode)
            self.proc = None

    def speak(self, text: str) -> None:
        self.reap_voice()
        if self.speaking():
            assert self.proc is not None
            self.proc.terminate()
            self.voice_exits["interrupted"] = self.voice_exits.get("interrupted", 0) + 1
        argv, env = voice_command(text)
        t0 = time.perf_counter()
        try:
            self.proc = subprocess.Popen(
                argv,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            )
        except OSError as e:  # e.g. Defender refusing the command line: lose the line only
            self.proc = None
            self.voice_exits["popen_error"] = self.voice_exits.get("popen_error", 0) + 1
            self.log.emit("voice_popen_error", error=str(e))
            print(f"[s6] voice line not started: {e}", flush=True)
            return
        self.popen_ms.append((time.perf_counter() - t0) * 1000)

    def sample_foreground(self, counts: dict[str, int]) -> str | None:
        """Count the focused app (Windows only) and watch for an elevated SC2 (UIPI)."""
        app = foreground_app()
        if app is None:
            return None
        exe, elevated = app
        counts[exe] = counts.get(exe, 0) + 1
        if exe.lower() == SC2_EXE.lower():
            self.sc2_elevated = elevated
            if elevated is not False and not self.spike_elevated and not self.uipi_warned:
                self.uipi_warned = True
                self.log.emit("uipi_risk", sc2_elevated=elevated, spike_elevated=False)
                print(
                    f"[s6] WARNING: SC2 elevated={elevated} while this process is not: "
                    "Windows may hide SC2's input from the hooks (UIPI)",
                    flush=True,
                )
        return exe

    async def spike_step(self, iteration: int) -> None:
        now = time.perf_counter()
        self.reap_voice()
        if self.listeners_alive is None and self.time >= 1.0:
            self.listeners_alive = {
                "keyboard": bool(self.kb and self.kb.is_alive()),
                "mouse": bool(self.mouse and self.mouse.is_alive()),
            }
            self.log.emit("listeners_alive", **self.listeners_alive)
        if self.last_wall is not None:
            interval = (now - self.last_wall) * 1000
            (self.interval_speaking if self.speaking() else self.interval_silent).append(interval)
        self.last_wall = now
        loop = self.state.game_loop
        if self.time >= self.next_foreground_sample:
            self.next_foreground_sample = self.time + FOREGROUND_SAMPLE_EVERY_S
            self.sample_foreground(self.foreground_samples)

        while True:
            try:
                t, kind, name, injected = self.events.get_nowait()
            except queue.Empty:
                break
            latency = (now - t) * 1000
            self.queue_latency_ms.append(latency)
            self.seen[name] = self.seen.get(name, 0) + 1
            foreground = self.sample_foreground(self.foreground_at_input)
            self.log.emit(
                "input",
                kind=kind,
                name=name,
                injected=injected,
                loop=loop,
                queue_latency_ms=round(latency, 2),
                foreground=foreground,
            )
            if name != "printable":
                where = f", foreground {foreground}" if foreground else ""
                print(
                    f"[s6] {kind} {name} (seen in on_step after {latency:.0f} ms{where})",
                    flush=True,
                )
            if name in SPOKEN:
                self.speak(f"收到 {SPOKEN[name]}")
                self.last_input_loop, self.last_input_name = loop, name

        if (
            self.last_input_loop is not None
            and loop - self.last_input_loop <= REACTION_WINDOW_LOOPS
        ):
            for action in raw_actions(self):
                record = {"after_input": self.last_input_name, "loop": loop, "action": action}
                self.reactions.append(record)
                self.log.emit("sc2_action_after_input", **record)

        if self.time >= self.next_speech_test:
            self.next_speech_test += SPEECH_TEST_EVERY_S
            if not self.speaking():
                self.speak(SPEECH_TEST_TEXT)

        missing = [k.upper() for k in TARGET_KEYS if k not in self.seen]
        missing += [b for b in ("mouse4", "mouse5") if b not in self.seen]
        lines = [
            "S6: game window in front. Press each slowly: F13 F14 F15 F16, mouse4, mouse5.",
            "Not seen yet: " + (" ".join(missing) or "none, all received"),
            "Watch: does SC2 react to any of them? Does the game stutter while voice plays?",
        ]
        if self.uipi_warned:
            lines.append("WARNING: SC2 runs elevated and this spike does not (see terminal).")
        self.banner(lines)

    def cleanup(self) -> None:
        for listener in (self.kb, self.mouse):
            if listener is not None:
                listener.stop()
        if self.speaking():
            assert self.proc is not None
            self.proc.terminate()

    def summary(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "platform": sys.platform,
            "voice": voice_description(),
            "listeners_alive_after_1s": self.listeners_alive,
            "target_keys_seen": {k: self.seen.get(k, 0) for k in TARGET_KEYS},
            "mouse_buttons_seen": {b: self.seen.get(b, 0) for b in BUTTON_NAMES.values()},
            "other_inputs_seen": {
                k: v
                for k, v in self.seen.items()
                if k not in TARGET_KEYS and k not in BUTTON_NAMES.values()
            },
            "queue_latency_ms": percentiles(self.queue_latency_ms),
            "say_popen_ms": percentiles(self.popen_ms),
            "voice_exits": self.voice_exits,
            "step_interval_ms_speaking": percentiles(self.interval_speaking),
            "step_interval_ms_silent": percentiles(self.interval_silent),
            "sc2_actions_within_0.5s_of_an_input": len(self.reactions),
            "verdict": VERDICT_HUMAN,
            "verdict_rule": "all six inputs seen; SC2 did nothing on them; say_popen_ms p95 "
            "well under 5 ms; speaking vs silent step intervals similar; no visible stutter",
        }
        if sys.platform == "win32":
            result.update(
                {
                    "spike_elevated": self.spike_elevated,
                    "sc2_elevated": self.sc2_elevated,
                    "uipi_risk": self.uipi_warned,
                    "foreground_when_input_seen": self.foreground_at_input,
                    "foreground_samples_1s": self.foreground_samples,
                    "verdict_rule": "all six inputs seen while the foreground was "
                    f"{SC2_EXE} (foreground_when_input_seen); SC2 did nothing on them; "
                    "say_popen_ms p95 under 10 ms (Popen of powershell.exe); voice_exits "
                    "only '0' or 'interrupted' and each line heard in Mandarin; speaking vs "
                    "silent step intervals similar; no visible stutter; uipi_risk false",
                }
            )
        return result


def main() -> int:
    return run_spike(
        S6InputVoice(), game_time_limit=DURATION_S, extra_preflight=check_input_and_voice
    )


if __name__ == "__main__":
    sys.exit(main())
