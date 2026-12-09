"""Global hotkeys (section 7) with pynput: the listener threads only put action names on a queue;
the pipeline's Controls stage drains it each step (rule 5: nothing blocks on_step).

Steven, 2026-11-22: side buttons + chat. mouse5 = master switch (kill switch), mouse4 = voice
mute; behaviors are switched by chat. Any action can be bound to a keyboard key instead.

S6 (Windows): pynput reports the side buttons as Button.x1 (mouse4) and Button.x2 (mouse5), and
SC2 does not react to them. macOS reports every extra button as Button.middle (deviation 4); the
event-tap listener that tells them apart lives only in spikes/s6_input_voice.py so far, so on
macOS side-button bindings are not started (a message says so) and chat commands remain.

Combos (Steven, 2026-12-07: F9 alone opens SC2's achievements panel, "加组合键 Ctrl+F9";
deviation 214; SC2 opens it for Ctrl+F9 too, so the scout key is Ctrl+E since 2026-12-08,
deviation 217): a keyboard key may be bound with modifiers, `ctrl+e` (copilot/config.py
hotkey_name). The keyboard listener follows which of ctrl, shift, alt are held from their
presses and releases (left and right alike: KeyChords) and names each press with them; a
binding fires only for exactly its name, so `e` does not fire while ctrl is held and
`ctrl+e` not without it. A held key fires once: Windows repeats a held key's press, and a
press of the key pressed last that has not been let go since is a repeat (only the key pressed
last repeats). Mouse buttons fire whatever is held (the kill switch must always work). Ctrl
with a letter or digit: pynput's char is then a control character (ctrl+a is chr(1)), so on
Windows letters and digits are named by their virtual key. A release the listener never sees
(Ctrl+Alt+Del switches to the secure desktop before Ctrl and Alt come up) leaves that modifier
held here until it is pressed and let go again.
"""

from __future__ import annotations

import queue
import sys
from collections.abc import Iterable
from typing import Any

from copilot.config import HOTKEY_MODIFIERS, HotkeysConfig

MOUSE_NAMES = {"x1": "mouse4", "x2": "mouse5", "middle": "middle"}
MOUSE_KEYS = frozenset(MOUSE_NAMES.values())
# pynput's names of the modifier keys -> the modifier (on Windows `shift` is the left one)
MODIFIER_KEYS = {
    **dict.fromkeys(("ctrl", "ctrl_l", "ctrl_r"), "ctrl"),
    **dict.fromkeys(("shift", "shift_l", "shift_r"), "shift"),
    **dict.fromkeys(("alt", "alt_l", "alt_r", "alt_gr"), "alt"),
}
# Windows' virtual key codes of 0-9 and A-Z are their ASCII codes
DIGIT_KEYS, LETTER_KEYS = range(0x30, 0x3A), range(0x41, 0x5B)


def mouse_button_name(button: Any) -> str | None:
    """Our name for a pynput mouse button; None for left and right clicks."""
    return MOUSE_NAMES.get(str(getattr(button, "name", button)))


def keyboard_key_name(key: Any, windows: bool = sys.platform == "win32") -> str | None:
    """Our name for a pynput key: 'f13', 'a', '5', 'ctrl_l'; None for keys we do not bind. On
    Windows a letter or digit by its virtual key (with ctrl held its char is a control one)."""
    name = getattr(key, "name", None)
    if isinstance(name, str):
        return name.lower()
    vk = getattr(key, "vk", None)
    if windows and isinstance(vk, int) and (vk in DIGIT_KEYS or vk in LETTER_KEYS):
        return chr(vk).lower()
    char = getattr(key, "char", None)
    return char.lower() if isinstance(char, str) and len(char) == 1 else None


def combo_name(modifiers: Iterable[str], key: str) -> str:
    """A key pressed with these modifiers held, as bindings name it: 'ctrl+e'; 'e' alone."""
    held = set(modifiers)
    return "+".join([*(m for m in HOTKEY_MODIFIERS if m in held), key])


class KeyChords:
    """The keyboard as the listener thread sees it: the modifier keys held and the key pressed
    last, while it is down (module docstring). `press` names a press with the modifiers held
    ('ctrl+e'); None for a modifier itself, a key we have no name for, and a repeat."""

    def __init__(self) -> None:
        self.held: set[str] = set()  # the modifier keys down: ctrl_l, shift_r...
        self.last: str | None = None

    def modifiers(self) -> frozenset[str]:
        return frozenset(MODIFIER_KEYS[k] for k in self.held)

    def press(self, name: str | None) -> str | None:
        if name is None:
            return None
        if name in MODIFIER_KEYS:
            self.held.add(name)
            return None
        if name == self.last:  # held down: Windows repeats its press
            return None
        self.last = name
        return combo_name(self.modifiers(), name)

    def release(self, name: str | None) -> None:
        if name is None:
            return
        self.held.discard(name)
        if name == self.last:
            self.last = None


class HotkeyListener:
    def __init__(self, cfg: HotkeysConfig) -> None:
        self.bindings = cfg.bindings() if cfg.enabled else {}
        self.events: queue.SimpleQueue[str] = queue.SimpleQueue()
        self.chords = KeyChords()
        self._listeners: list[Any] = []

    def handle(self, name: str | None) -> None:
        """Queue the action bound to `name`, if any: a mouse button, or a key with the
        modifiers held ('ctrl+e'). Called from a listener thread (a scenario: from its own)."""
        if name is not None and name in self.bindings:
            self.events.put(self.bindings[name])

    def key_pressed(self, name: str | None) -> None:
        """A keyboard press (keyboard_key_name): the action bound to it with the modifiers held,
        once however long it is held."""
        self.handle(self.chords.press(name))

    def key_released(self, name: str | None) -> None:
        self.chords.release(name)

    def press_combo(self, combo: str) -> None:
        """What the keyboard listener hears when `combo` ('ctrl+e') is pressed and let go:
        its modifiers down, the key down and up, the modifiers up. A scenario's key press (no
        OS input)."""
        *modifiers, key = combo.split("+")
        for name in (*modifiers, key):
            self.key_pressed(name)
        for name in (key, *reversed(modifiers)):
            self.key_released(name)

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
                self.key_pressed(keyboard_key_name(key))

            def on_release(key: Any, *_: Any) -> None:
                self.key_released(keyboard_key_name(key))

            self._listeners.append(keyboard.Listener(on_press=on_press, on_release=on_release))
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


def keytest_line(
    chords: KeyChords, name: str | None, raw: str, bindings: dict[str, str]
) -> str | None:
    """The keytest's line for a keyboard press: a modifier once when it goes down, a key with
    the modifiers held (ctrl+e: bound to scout); None for a repeat (a key or modifier held)."""
    if name in MODIFIER_KEYS:
        if name in chords.held:
            return None
        chords.press(name)
        return f"{name}: {MODIFIER_KEYS[name]}, a modifier: hold it and press a key (ctrl+e)"
    if name is not None and name == chords.last:
        return None
    return describe_press(chords.press(name), raw, bindings)


def run_keytest(cfg: HotkeysConfig, seconds: float, out: Any = print) -> int:
    """Print every mouse button and key press as the copilot names it, for `seconds`.

    Not used during a game (that is HotkeyListener); left and right clicks are ignored.
    """
    import time

    from pynput import keyboard, mouse

    presses: queue.SimpleQueue[str] = queue.SimpleQueue()
    bindings = cfg.bindings()
    chords = KeyChords()

    def on_click(_x: int, _y: int, button: Any, pressed: bool, *_: Any) -> None:
        raw = str(getattr(button, "name", button))
        if pressed and raw not in ("left", "right"):
            presses.put(describe_press(mouse_button_name(button), f"mouse button {raw}", bindings))

    def on_press(key: Any, *_: Any) -> None:
        line = keytest_line(chords, keyboard_key_name(key), f"key {key}", bindings)
        if line is not None:
            presses.put(line)

    def on_release(key: Any, *_: Any) -> None:
        chords.release(keyboard_key_name(key))

    listeners = [
        mouse.Listener(on_click=on_click),
        keyboard.Listener(on_press=on_press, on_release=on_release),
    ]
    for listener in listeners:
        listener.start()
    out(f"Press each side button (G4-G9...) and key or combo (ctrl+e) to check; {seconds:.0f} s.")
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
