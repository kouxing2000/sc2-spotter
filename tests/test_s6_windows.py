"""S6 on Windows, runnable on any OS: sys.platform, pynput and PowerShell are stubbed."""

from __future__ import annotations

import base64
import enum
import queue
import subprocess
import sys
from typing import Any, ClassVar

import pytest

from spikes import s6_input_voice as s6

HUIHUI = "Microsoft Huihui Desktop"
EN_ONLY = "en-US|True|Microsoft David Desktop\r\nen-US|True|Microsoft Zira Desktop\r\n"
WITH_ZH = EN_ONLY + f"zh-CN|True|{HUIHUI}\r\n"


class FakeButton(enum.Enum):
    """Stands in for pynput.mouse._win32.Button (members checked in test_real_pynput_names)."""

    unknown = 0
    left = 1
    middle = 2
    right = 3
    x1 = 4
    x2 = 5


class FakeListener:
    alive: ClassVar[bool] = True
    instances: ClassVar[list[FakeListener]] = []

    def __init__(self, **callbacks: Any) -> None:
        self.callbacks = callbacks
        self.started = self.stopped = False
        FakeListener.instances.append(self)

    def start(self) -> None:
        self.started = True

    def stop(self) -> None:
        self.stopped = True

    def is_alive(self) -> bool:
        return self.alive and self.started and not self.stopped


def decoded_script(argv: list[str]) -> str:
    assert argv[-2] == "-EncodedCommand"
    return base64.b64decode(argv[-1]).decode("utf-16-le")


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(s6, "LISTENER_GRACE_S", 0.0)
    monkeypatch.setattr(s6.keyboard, "Listener", FakeListener)
    monkeypatch.setattr(s6.mouse, "Listener", FakeListener)
    monkeypatch.setattr(s6, "spike_elevated", lambda: False)
    monkeypatch.setattr(s6, "onecore_zh_voices", lambda: [])
    monkeypatch.setattr(FakeListener, "alive", True)
    monkeypatch.setattr(FakeListener, "instances", [])
    return monkeypatch


class FakePowerShell:
    """subprocess.run stand-in: answers the voice-list script and the silent test line."""

    def __init__(self, voices: str, speak_code: int = 0) -> None:
        self.voices = voices
        self.speak_code = speak_code
        self.calls: list[tuple[str, dict[str, str] | None]] = []

    def __call__(self, argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        script = decoded_script(argv)
        self.calls.append((script, kwargs.get("env")))
        if script == s6.SAPI_LIST_SCRIPT:
            return subprocess.CompletedProcess(argv, 0, self.voices.encode("utf-8"), b"")
        assert script == s6.SAPI_SPEAK_SCRIPT
        return subprocess.CompletedProcess(argv, self.speak_code, b"", b"some error")


# Mouse buttons -------------------------------------------------------------


@pytest.mark.parametrize(
    ("button", "expected"),
    [
        (FakeButton.x1, "mouse4"),
        (FakeButton.x2, "mouse5"),
        (FakeButton.middle, "middle"),
        (FakeButton.left, None),
        (FakeButton.right, None),
        (FakeButton.unknown, "button_unknown"),
    ],
)
def test_windows_button_name(button: FakeButton, expected: str | None) -> None:
    assert s6.windows_button_name(button) == expected


def test_windows_listener_queues_presses_only(windows: pytest.MonkeyPatch) -> None:
    sink: queue.SimpleQueue[s6.InputEvent] = queue.SimpleQueue()
    listener = s6.side_button_listener(sink)
    assert isinstance(listener, FakeListener)
    on_click = listener.callbacks["on_click"]

    on_click(10, 20, FakeButton.x1, True, False)
    on_click(10, 20, FakeButton.x1, False, False)  # release
    on_click(10, 20, FakeButton.left, True, False)
    on_click(10, 20, FakeButton.x2, True, True)
    on_click(10, 20, FakeButton.middle, True)  # backends that omit `injected`

    events = []
    while not sink.empty():
        events.append(sink.get_nowait()[1:])
    assert events == [
        ("mouse", "mouse4", False),
        ("mouse", "mouse5", True),
        ("mouse", "middle", False),
    ]


@pytest.mark.skipif(sys.platform != "win32", reason="pynput's win32 backend loads only there")
def test_real_pynput_names() -> None:
    from pynput import keyboard, mouse

    assert {"middle", "x1", "x2"} <= {b.name for b in mouse.Button}
    assert set(s6.WIN_BUTTON_NAMES) <= {b.name for b in mouse.Button}
    for name in s6.TARGET_KEYS:
        assert s6.key_name(getattr(keyboard.Key, name)) == name


# Voice command line ---------------------------------------------------------


def test_voice_command_on_windows_keeps_text_out_of_the_command_line(
    windows: pytest.MonkeyPatch,
) -> None:
    windows.setenv(s6.VOICE_SILENT_ENV, "1")  # an inherited value must not mute the game
    text = '收到 侧键四 \' ‘x’ "q" $env:PATH `n; & |'
    argv, env = s6.voice_command(text)
    other_argv, _ = s6.voice_command("语音测试")

    assert argv[0].lower().endswith(r"\system32\windowspowershell\v1.0\powershell.exe")
    assert argv[1:4] == ["-NoProfile", "-NonInteractive", "-EncodedCommand"]
    assert argv == other_argv  # one fixed command line for every text
    assert decoded_script(argv) == s6.SAPI_SPEAK_SCRIPT
    assert env is not None
    assert env[s6.VOICE_TEXT_ENV] == text
    assert s6.VOICE_SILENT_ENV not in {k.upper() for k in env}
    assert "侧键" not in " ".join(argv)


def test_speak_script_selects_zh_cn_and_mutes_only_on_request() -> None:
    script = s6.SAPI_SPEAK_SCRIPT
    assert "Add-Type -AssemblyName System.Speech" in script
    assert "$_.VoiceInfo.Culture.Name -eq 'zh-CN'" in script
    assert f"exit {s6.EXIT_NO_VOICE}" in script
    assert f"$s.Rate = {s6.WIN_RATE}" in script
    mute = f"if ($env:{s6.VOICE_SILENT_ENV}) {{ $s.SetOutputToNull() }}"
    speak = f"$s.Speak($env:{s6.VOICE_TEXT_ENV})"
    assert script.index(mute) < script.index(speak)


def test_powershell_command_roundtrips_any_script() -> None:
    script = "Write-Output '中文'\n$x = \"quotes\""
    assert decoded_script(s6.powershell_command(script)) == script


def test_voice_command_on_macos_is_say(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "darwin")
    assert s6.voice_command("收到 F13") == (
        ["say", "-v", "Tingting", "-r", "220", "收到 F13"],
        None,
    )


# Voice list -----------------------------------------------------------------


def test_parse_sapi_voices() -> None:
    out = "\r\n" + WITH_ZH + "zh-TW|False|Microsoft Hanhan Desktop\r\ngarbage line\r\n"
    assert s6.parse_sapi_voices(out) == [
        s6.SapiVoice("en-US", True, "Microsoft David Desktop"),
        s6.SapiVoice("en-US", True, "Microsoft Zira Desktop"),
        s6.SapiVoice("zh-CN", True, HUIHUI),
        s6.SapiVoice("zh-TW", False, "Microsoft Hanhan Desktop"),
    ]


# Windows preflight ----------------------------------------------------------


def test_preflight_passes_with_a_zh_cn_desktop_voice(windows: pytest.MonkeyPatch) -> None:
    fake = FakePowerShell(WITH_ZH)
    windows.setattr(s6.subprocess, "run", fake)

    assert s6.check_input_and_voice() is None
    assert s6.PREFLIGHT_NOTES == {"spike_elevated": False, "voice": HUIHUI}
    assert len(FakeListener.instances) == 2  # keyboard and mouse hooks, started and stopped
    assert all(lst.started and lst.stopped for lst in FakeListener.instances)
    (list_script, _), (speak_script, env) = fake.calls
    assert list_script == s6.SAPI_LIST_SCRIPT
    assert speak_script == s6.SAPI_SPEAK_SCRIPT
    assert env is not None and env[s6.VOICE_SILENT_ENV] == "1"  # the test line is silent


@pytest.mark.parametrize("voices", [EN_ONLY, EN_ONLY + f"zh-CN|False|{HUIHUI}\r\n", ""])
def test_preflight_fails_without_a_usable_zh_cn_voice(
    windows: pytest.MonkeyPatch, voices: str
) -> None:
    fake = FakePowerShell(voices)
    windows.setattr(s6.subprocess, "run", fake)

    problem = s6.check_input_and_voice()
    assert problem is not None
    assert "Time & Language > Language" in problem
    assert "Text-to-speech" in problem
    assert "display language" in problem
    if voices == EN_ONLY:
        assert "Microsoft David Desktop (en-US)" in problem
    assert [script for script, _ in fake.calls] == [s6.SAPI_LIST_SCRIPT]  # nothing spoken


def test_preflight_explains_a_onecore_only_chinese_voice(windows: pytest.MonkeyPatch) -> None:
    windows.setattr(s6.subprocess, "run", FakePowerShell(EN_ONLY))
    windows.setattr(
        s6, "onecore_zh_voices", lambda: ["Microsoft Huihui - Chinese (Simplified, PRC)"]
    )

    problem = s6.check_input_and_voice()
    assert problem is not None
    assert "OneCore" in problem
    assert "Microsoft Huihui - Chinese (Simplified, PRC)" in problem
    assert "SAPI5" in problem


def test_preflight_fails_when_a_hook_dies(windows: pytest.MonkeyPatch) -> None:
    windows.setattr(FakeListener, "alive", False)

    def no_powershell(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("voices are checked only after the hooks")

    windows.setattr(s6.subprocess, "run", no_powershell)
    problem = s6.check_input_and_voice()
    assert problem is not None
    assert "hooks did not stay running" in problem


def test_preflight_reports_a_refused_powershell(windows: pytest.MonkeyPatch) -> None:
    def refused(*_args: Any, **_kwargs: Any) -> None:
        raise PermissionError(13, "Access is denied")

    windows.setattr(s6.subprocess, "run", refused)
    problem = s6.check_input_and_voice()
    assert problem is not None
    assert "Access is denied" in problem
    assert "Protection history" in problem


def test_preflight_fails_when_the_silent_line_fails(windows: pytest.MonkeyPatch) -> None:
    windows.setattr(s6.subprocess, "run", FakePowerShell(WITH_ZH, speak_code=3))
    problem = s6.check_input_and_voice()
    assert problem is not None
    assert "exited with code 3" in problem


# The bot's voice and foreground bookkeeping ---------------------------------


class FakeProc:
    def __init__(self, code: int | None = None) -> None:
        self.returncode = code
        self.terminated = False

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True


def test_speak_survives_a_refused_popen(windows: pytest.MonkeyPatch) -> None:
    def refused(*_args: Any, **_kwargs: Any) -> None:
        raise PermissionError(13, "Access is denied")

    windows.setattr(s6.subprocess, "Popen", refused)
    bot = s6.S6InputVoice()
    bot.speak("收到 F13")
    assert bot.voice_exits == {"popen_error": 1}
    assert bot.proc is None and bot.popen_ms == []


def test_speak_passes_the_text_in_the_environment(windows: pytest.MonkeyPatch) -> None:
    started: list[dict[str, Any]] = []

    def popen(argv: list[str], **kwargs: Any) -> FakeProc:
        started.append({"argv": argv, **kwargs})
        return FakeProc()

    windows.setattr(s6.subprocess, "Popen", popen)
    bot = s6.S6InputVoice()
    bot.speak("收到 侧键五")
    (call,) = started
    assert decoded_script(call["argv"]) == s6.SAPI_SPEAK_SCRIPT
    assert call["env"][s6.VOICE_TEXT_ENV] == "收到 侧键五"
    assert call["stdin"] == call["stdout"] == call["stderr"] == subprocess.DEVNULL
    assert call["creationflags"] == s6.NO_WINDOW
    assert len(bot.popen_ms) == 1


def test_voice_exits_count_finished_and_interrupted_lines(windows: pytest.MonkeyPatch) -> None:
    procs = [FakeProc(), FakeProc()]
    windows.setattr(s6.subprocess, "Popen", lambda *_a, **_k: procs.pop(0))
    bot = s6.S6InputVoice()
    bot.proc = FakeProc(0)  # a line that finished by itself
    bot.reap_voice()
    assert bot.voice_exits == {"0": 1} and bot.proc is None
    bot.speak("一")
    first = bot.proc
    bot.speak("二")  # the first line is still playing
    assert isinstance(first, FakeProc) and first.terminated
    assert bot.voice_exits == {"0": 1, "interrupted": 1}


@pytest.mark.parametrize(
    ("app", "uipi"),
    [
        (("SC2_x64.exe", False), False),
        (("SC2_x64.exe", True), True),
        (("SC2_x64.exe", None), True),  # token not readable from here: treat as elevated
        (("WindowsTerminal.exe", True), False),
    ],
)
def test_foreground_sampling_flags_an_elevated_sc2(
    windows: pytest.MonkeyPatch, app: tuple[str, bool | None], uipi: bool
) -> None:
    windows.setattr(s6, "foreground_app", lambda: app)
    bot = s6.S6InputVoice()
    bot.spike_elevated = False
    counts: dict[str, int] = {}
    assert bot.sample_foreground(counts) == app[0]
    assert counts == {app[0]: 1}
    assert bot.uipi_warned is uipi


def test_foreground_sampling_is_off_without_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(s6, "foreground_app", lambda: None)
    bot = s6.S6InputVoice()
    counts: dict[str, int] = {}
    assert bot.sample_foreground(counts) is None
    assert counts == {} and not bot.uipi_warned


def test_summary_fields_per_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    bot = s6.S6InputVoice()
    monkeypatch.setattr(sys, "platform", "darwin")
    mac = bot.summary()
    assert "uipi_risk" not in mac
    assert mac["voice"] == "say -v Tingting -r 220"
    monkeypatch.setattr(sys, "platform", "win32")
    win = bot.summary()
    assert win["uipi_risk"] is False
    assert {"spike_elevated", "sc2_elevated", "foreground_when_input_seen"} <= set(win)
    assert s6.SC2_EXE in win["verdict_rule"]
    assert win["voice"].startswith("System.Speech (SAPI5)")
