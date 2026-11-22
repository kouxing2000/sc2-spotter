"""S6 input and voice [needs human]: global hotkeys while SC2 has focus, and non-blocking `say`.

Checks, with the game window in front:
  1. pynput receives F13-F16 and the mouse side buttons (mouse4 / mouse5);
  2. those inputs do not trigger anything in SC2 (the human watches; the spike also logs any
     action SC2 reports within ~0.5 s after an input);
  3. `say -v Tingting` started with Popen returns at once and the game does not stutter while
     it speaks (step-interval percentiles while speaking vs silent).

macOS detail: pynput 1.8 reports every non-left/right mouse button as ``Button.middle``
(pynput/mouse/_darwin.py), so a listen-only tap subclass reads the raw button number
(2 = middle, 3 = mouse4, 4 = mouse5). Printable keys are counted, never logged by content.
Steps: docs/manual-test.md.

macOS only so far: Quartz (pyobjc) is installed only on macOS, so it is imported inside a
platform check, and on other systems the S6 preflight stops before SC2 starts. The Windows
port (pynput's Button.x1/x2, a SAPI voice instead of `say`) is in docs/progress.md.
"""

from __future__ import annotations

import queue
import subprocess
import sys
import time
from typing import Any

from pynput import keyboard, mouse

from spikes._harness import VERDICT_HUMAN, SpikeBot, percentiles, raw_actions, run_spike

DURATION_S = 120
VOICE = "Tingting"
RATE = "220"
SPEECH_TEST_EVERY_S = 15.0
SPEECH_TEST_TEXT = "语音测试：这句话用来检查播放时游戏是否卡顿。"
REACTION_WINDOW_LOOPS = 12
LISTENER_GRACE_S = 0.5
TARGET_KEYS = ["f13", "f14", "f15", "f16"]
BUTTON_NAMES = {2: "middle", 3: "mouse4", 4: "mouse5"}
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
    "S6 is written for macOS (Quartz event tap, `say -v Tingting`, macOS privacy settings); "
    "its Windows port is still to do (docs/progress.md, Windows resume plan: hotkeys and voice)"
)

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


def side_button_listener(sink: queue.SimpleQueue[InputEvent]) -> mouse.Listener:
    if sys.platform == "darwin":
        return SideButtonListener(sink)
    raise RuntimeError(NOT_PORTED)


def key_name(key: keyboard.Key | keyboard.KeyCode | None) -> str:
    if isinstance(key, keyboard.Key):
        return key.name
    if isinstance(key, keyboard.KeyCode):
        return "printable" if key.char else f"vk{key.vk}"
    return "unknown"


def check_input_and_voice() -> str | None:
    """Before SC2 launches: fail if the terminal lacks input permission or the voice is missing."""
    if sys.platform != "darwin":
        return NOT_PORTED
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

    async def on_start(self) -> None:
        await super().on_start()

        def on_press(key: keyboard.Key | keyboard.KeyCode | None) -> None:
            self.events.put((time.perf_counter(), "key", key_name(key), False))

        self.kb = keyboard.Listener(on_press=on_press)
        self.mouse = side_button_listener(self.events)
        # Not wait(): it can block forever, and on_start runs inside the game loop.
        self.kb.start()
        self.mouse.start()
        self.log.emit("listeners_started")

    def speaking(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def speak(self, text: str) -> None:
        if self.speaking():
            assert self.proc is not None
            self.proc.terminate()
        t0 = time.perf_counter()
        self.proc = subprocess.Popen(
            ["say", "-v", VOICE, "-r", RATE, text],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.popen_ms.append((time.perf_counter() - t0) * 1000)

    async def spike_step(self, iteration: int) -> None:
        now = time.perf_counter()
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

        while True:
            try:
                t, kind, name, injected = self.events.get_nowait()
            except queue.Empty:
                break
            latency = (now - t) * 1000
            self.queue_latency_ms.append(latency)
            self.seen[name] = self.seen.get(name, 0) + 1
            self.log.emit(
                "input",
                kind=kind,
                name=name,
                injected=injected,
                loop=loop,
                queue_latency_ms=round(latency, 2),
            )
            if name != "printable":
                print(f"[s6] {kind} {name} (seen in on_step after {latency:.0f} ms)", flush=True)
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
        self.banner(
            [
                "S6: game window in front. Press each slowly: F13 F14 F15 F16, mouse4, mouse5.",
                "Not seen yet: " + (" ".join(missing) or "none, all received"),
                "Watch: does SC2 react to any of them? Does the game stutter while voice plays?",
            ]
        )

    def cleanup(self) -> None:
        for listener in (self.kb, self.mouse):
            if listener is not None:
                listener.stop()
        if self.speaking():
            assert self.proc is not None
            self.proc.terminate()

    def summary(self) -> dict[str, Any]:
        return {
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
            "step_interval_ms_speaking": percentiles(self.interval_speaking),
            "step_interval_ms_silent": percentiles(self.interval_silent),
            "sc2_actions_within_0.5s_of_an_input": len(self.reactions),
            "verdict": VERDICT_HUMAN,
            "verdict_rule": "all six inputs seen; SC2 did nothing on them; say_popen_ms p95 "
            "well under 5 ms; speaking vs silent step intervals similar; no visible stutter",
        }


def main() -> int:
    return run_spike(
        S6InputVoice(), game_time_limit=DURATION_S, extra_preflight=check_input_and_voice
    )


if __name__ == "__main__":
    sys.exit(main())
