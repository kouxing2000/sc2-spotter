"""Global hotkeys (section 7) with pynput: the listener threads only put action names on a queue;
the pipeline's Controls stage drains it each step (rule 5: nothing blocks on_step).

Steven, 2026-11-22: side buttons + chat. mouse5 = master switch (kill switch), mouse4 = voice
mute; behaviors are switched by chat. Any action can be bound to a keyboard key instead.

S6 (Windows): pynput reports the side buttons as Button.x1 (mouse4) and Button.x2 (mouse5), and
SC2 does not react to them. macOS reports every extra button as Button.middle (deviation 4); the
event-tap listener that tells them apart lives only in spikes/s6_input_voice.py so far, so on
macOS side-button bindings are not started (a message says so) and chat commands remain.
"""

from __future__ import annotations

import queue
import sys
from typing import Any

from copilot.config import HotkeysConfig

MOUSE_NAMES = {"x1": "mouse4", "x2": "mouse5", "middle": "middle"}
MOUSE_KEYS = frozenset(MOUSE_NAMES.values())


def mouse_button_name(button: Any) -> str | None:
    """Our name for a pynput mouse button; None for left and right clicks."""
    return MOUSE_NAMES.get(str(getattr(button, "name", button)))


def keyboard_key_name(key: Any) -> str | None:
    """Our name for a pynput key: 'f13', 'a', '5'; None for keys we do not bind."""
    name = getattr(key, "name", None)
    if isinstance(name, str):
        return name.lower()
    char = getattr(key, "char", None)
    return char.lower() if isinstance(char, str) and len(char) == 1 else None


class HotkeyListener:
    def __init__(self, cfg: HotkeysConfig) -> None:
        self.bindings = cfg.bindings() if cfg.enabled else {}
        self.events: queue.SimpleQueue[str] = queue.SimpleQueue()
        self._listeners: list[Any] = []

    def handle(self, name: str | None) -> None:
        """Called from a listener thread: queue the bound action, if any."""
        if name is not None and name in self.bindings:
            self.events.put(self.bindings[name])

    def start(self) -> list[str]:
        """Start the listeners the bindings need; returns problems (empty when all is well)."""
        problems: list[str] = []
        mouse_keys = [k for k in self.bindings if k in MOUSE_KEYS]
        board_keys = [k for k in self.bindings if k not in MOUSE_KEYS]
        if mouse_keys and sys.platform == "darwin":
            problems.append(
                f"hotkeys {mouse_keys}: macOS side buttons need S6's event tap (not ported); "
                "use chat commands"
            )
        elif mouse_keys:
            from pynput import mouse

            def on_click(_x: int, _y: int, button: Any, pressed: bool, *_: Any) -> None:
                if pressed:
                    self.handle(mouse_button_name(button))

            self._listeners.append(mouse.Listener(on_click=on_click))
        if board_keys:
            from pynput import keyboard

            def on_press(key: Any, *_: Any) -> None:
                self.handle(keyboard_key_name(key))

            self._listeners.append(keyboard.Listener(on_press=on_press))
        for listener in self._listeners:
            try:
                listener.start()
            except Exception as e:  # a listener that cannot start must not stop the game
                problems.append(f"hotkey listener did not start: {type(e).__name__}: {e}")
        return problems

    def drain(self) -> list[str]:
        actions = []
        while True:
            try:
                actions.append(self.events.get_nowait())
            except queue.Empty:
                return actions

    def shutdown(self) -> None:
        for listener in self._listeners:
            listener.stop()
        self._listeners = []


# ---------------------------------------------------------------- copilot keytest


def describe_press(name: str | None, raw: str, bindings: dict[str, str]) -> str:
    """One keytest line: what the copilot calls this press and what it is bound to."""
    if name is None:
        return f"{raw}: not usable as a hotkey"
    action = bindings.get(name)
    bound = f"bound to {action}" if action else "not bound"
    return f"{name}: {bound}  (in config/default.yaml: hotkeys.<action>: {name})"


def run_keytest(cfg: HotkeysConfig, seconds: float, out: Any = print) -> int:
    """Print every mouse button and key press as the copilot names it, for `seconds`.

    Not used during a game (that is HotkeyListener); left and right clicks are ignored.
    """
    import time

    from pynput import keyboard, mouse

    presses: queue.SimpleQueue[str] = queue.SimpleQueue()
    bindings = cfg.bindings()

    def on_click(_x: int, _y: int, button: Any, pressed: bool, *_: Any) -> None:
        raw = str(getattr(button, "name", button))
        if pressed and raw not in ("left", "right"):
            presses.put(describe_press(mouse_button_name(button), f"mouse button {raw}", bindings))

    def on_press(key: Any, *_: Any) -> None:
        presses.put(describe_press(keyboard_key_name(key), f"key {key}", bindings))

    listeners = [mouse.Listener(on_click=on_click), keyboard.Listener(on_press=on_press)]
    for listener in listeners:
        listener.start()
    out(f"Press each side button (G4-G9...) and key you want to check; {seconds:.0f} s.")
    out(f"Bound now: {bindings or 'nothing'}")
    deadline = time.monotonic() + seconds
    try:
        while (left := deadline - time.monotonic()) > 0:
            try:
                out("  " + presses.get(timeout=left))
            except queue.Empty:
                break
    except KeyboardInterrupt:
        pass
    finally:
        for listener in listeners:
            listener.stop()
    out("Done.")
    return 0
