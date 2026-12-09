"""Control surface (section 7): chat commands, hotkeys, the kill switch, the minimal voice."""

from __future__ import annotations

import re
import sys
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import config, fight, releases
from pydantic import ValidationError

from copilot.coach.messages import load_messages
from copilot.config import HotkeysConfig, hotkey_label, hotkey_name
from copilot.control.chat import ControlAction, hotkey_action, parse_chat
from copilot.control.hotkeys import (
    HotkeyListener,
    KeyChords,
    keyboard_key_name,
    keytest_line,
    mouse_button_name,
)
from copilot.telemetry.summary import format_summary

MESSAGES = load_messages()


# ---------------------------------------------------------------- chat parsing


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("!on", ControlAction("master", on=True)),
        ("  !OFF ", ControlAction("master", on=False)),
        ("!split off", ControlAction("behavior", target="baneling_split", on=False)),
        ("!dodge on", ControlAction("behavior", target="effect_dodge", on=True)),
        ("!retreat off", ControlAction("behavior", target="low_hp_retreat", on=False)),
        ("!blink on", ControlAction("behavior", target="blink_back", on=True)),
        ("!voice off", ControlAction("voice", on=False)),
        ("!status", ControlAction("status")),
        ("!split maybe", ControlAction("unknown", text="!split maybe")),
        ("!", ControlAction("unknown", text="!")),
    ],
)
def test_parse_chat(message: str, expected: ControlAction) -> None:
    assert parse_chat(message) == expected


def test_ordinary_chat_is_not_a_command() -> None:
    assert parse_chat("gg") is None and parse_chat(" 你好") is None


def test_hotkey_actions_toggle() -> None:
    assert hotkey_action("master") == ControlAction("master")
    assert hotkey_action("mute") == ControlAction("voice")
    assert hotkey_action("split") == ControlAction("behavior", target="baneling_split")


# ---------------------------------------------------------------- hotkey config and listener


def test_hotkey_config_rejects_unknown_and_shared_keys() -> None:
    with pytest.raises(ValidationError):
        HotkeysConfig(master="mouse9")
    with pytest.raises(ValidationError):
        HotkeysConfig(master="mouse5", mute="mouse5")
    assert HotkeysConfig(split="f8").bindings()["f8"] == "split"


def test_button_and_key_names() -> None:
    assert mouse_button_name(SimpleNamespace(name="x2")) == "mouse5"
    assert mouse_button_name(SimpleNamespace(name="x1")) == "mouse4"
    assert mouse_button_name(SimpleNamespace(name="left")) is None
    assert keyboard_key_name(SimpleNamespace(name="f13")) == "f13"
    assert keyboard_key_name(SimpleNamespace(name=None, char="A")) == "a"
    assert keyboard_key_name(SimpleNamespace(name=None, char=None)) is None


def test_listener_queues_bound_actions_only() -> None:
    listener = HotkeyListener(config().hotkeys)
    for name in ("mouse5", "left", None, "mouse4", "mouse5"):
        listener.handle(name)
    assert listener.drain() == ["master", "mute", "master"]
    assert listener.drain() == []
    off = HotkeyListener(HotkeysConfig(enabled=False))
    off.handle("mouse5")
    assert off.drain() == []


# ---------------------------------------------------------------- combos (deviation 214)


@pytest.mark.parametrize(
    ("written", "kept"),
    [
        ("ctrl+f9", "ctrl+f9"),
        ("Ctrl+F9", "ctrl+f9"),
        (" ctrl + f9 ", "ctrl+f9"),
        ("alt+ctrl+a", "ctrl+alt+a"),
        ("shift+alt+ctrl+5", "ctrl+shift+alt+5"),
        ("F13", "f13"),
        ("MIDDLE", "middle"),
    ],
)
def test_hotkey_names_are_kept_in_one_form(written: str, kept: str) -> None:
    """Steven, 2026-12-07 ("加组合键 Ctrl+F9"): a combo in any case and modifier order."""
    assert hotkey_name(written) == kept
    assert HotkeysConfig(scout=written).scout == kept


@pytest.mark.parametrize(
    ("written", "says"),
    [
        ("ctrl", "a modifier alone is no hotkey"),
        ("ctrl+", "an empty part"),
        ("ctrl++f9", "an empty part"),
        ("", "an empty part"),
        ("win+f9", "'win' is not a modifier; before the key only ctrl, shift, alt"),
        ("f9+ctrl", "'f9' is not a modifier"),
        ("ctrl+ctrl+f9", "a modifier written twice"),
        ("ctrl+f99", "unknown key 'f99'"),
        ("ctrl+mouse4", "ctrl, shift, alt go with a keyboard key, not mouse4"),
        ("space", "unknown key 'space'; use mouse4, mouse5, middle, f1-f24"),
    ],
)
def test_wrong_hotkeys_say_what_is_wrong(written: str, says: str) -> None:
    with pytest.raises(ValueError, match=r"^hotkey ") as e:
        hotkey_name(written)
    assert says in str(e.value)
    with pytest.raises(ValidationError, match=re.escape(says)):
        HotkeysConfig(scout=written)


def test_a_combo_and_its_key_alone_are_two_hotkeys() -> None:
    both = HotkeysConfig(split="f9", scout="ctrl+f9")
    assert both.bindings() == {
        "mouse5": "master",
        "mouse4": "mute",
        "f9": "split",
        "ctrl+f9": "scout",
    }
    with pytest.raises(ValidationError, match="two actions share one hotkey"):
        HotkeysConfig(split="alt+ctrl+f9", scout="ctrl+alt+f9")
    assert [hotkey_label(k) for k in ("ctrl+f9", "f13", "ctrl+shift+a")] == [
        "Ctrl+F9",
        "F13",
        "Ctrl+Shift+A",
    ]


def keys(listener: HotkeyListener, *events: str) -> list[str]:
    """`+name` presses a key, `-name` lets it go (pynput's names: ctrl_l, f9); the actions."""
    for event in events:
        if event[0] == "+":
            listener.key_pressed(event[1:])
        else:
            listener.key_released(event[1:])
    return listener.drain()


def test_a_combo_fires_only_with_exactly_its_modifiers() -> None:
    listener = HotkeyListener(HotkeysConfig(split="f9", scout="ctrl+f9", join="ctrl+shift+f9"))
    assert keys(listener, "+f9", "-f9") == ["split"]
    assert keys(listener, "+ctrl_l", "+f9", "-f9", "-ctrl_l") == ["scout"]
    assert keys(listener, "+ctrl_r", "+f9", "-f9", "-ctrl_r") == ["scout"]  # right one alike
    assert keys(listener, "+ctrl_l", "+shift", "+f9", "-f9", "-shift", "-ctrl_l") == ["join"]
    assert keys(listener, "+alt_l", "+f9", "-f9", "-alt_l") == []  # alt+f9: not bound
    assert keys(listener, "+ctrl_l", "+alt_l", "+f9", "-f9", "-alt_l", "-ctrl_l") == []
    # ctrl let go before f9 is pressed again: the key alone
    assert keys(listener, "+ctrl_l", "+f9", "-f9", "-ctrl_l", "+f9", "-f9") == ["scout", "split"]
    # one ctrl let go while the other is still held: still ctrl
    assert keys(listener, "+ctrl_l", "+ctrl_r", "-ctrl_l", "+f9", "-f9", "-ctrl_r") == ["scout"]
    assert keys(listener, "+ctrl_l") == [] and listener.drain() == []  # a modifier fires nothing
    assert keys(listener, "+ctrl_l", "-ctrl_l") == []


def test_a_held_key_fires_once() -> None:
    """Windows repeats a held key's press (and a held modifier's): one action per press."""
    listener = HotkeyListener(HotkeysConfig(split="f9", scout="ctrl+f9"))
    held = ["+ctrl_l", "+ctrl_l", "+f9", "+ctrl_l", "+f9", "+f9", "+f9"]
    assert keys(listener, *held, "-f9", "-ctrl_l") == ["scout"]
    assert keys(listener, "+f9", "+f9", "+f9", "-f9", "+f9", "-f9") == ["split", "split"]
    # f9 held, then ctrl: f9's repeats are not a new ctrl+f9 press
    assert keys(listener, "+f9", "+ctrl_l", "+f9", "+f9", "-f9", "-ctrl_l") == ["split"]
    # another key pressed while f9 is held: f9 repeats no more, and when it is pressed again
    # after a release the listener did not see, it still fires
    assert keys(listener, "+f9", "+a", "-a", "+f9") == ["split", "split"]


def test_mouse_buttons_fire_whatever_is_held() -> None:
    """The kill switch must always work: mouse5 with ctrl held is still mouse5."""
    listener = HotkeyListener(config().hotkeys)
    listener.key_pressed("ctrl_l")
    listener.handle("mouse5")
    assert listener.drain() == ["master"]
    listener.press_combo("ctrl+e")
    assert listener.drain() == ["scout"]


def test_ctrl_with_a_letter_is_named_by_its_virtual_key() -> None:
    """On Windows ctrl+a's char is chr(1): the letter comes from its virtual key."""
    ctrl_a = SimpleNamespace(name=None, vk=0x41, char="\x01")
    assert keyboard_key_name(ctrl_a, windows=True) == "a"
    assert keyboard_key_name(SimpleNamespace(name=None, vk=0x35, char="%"), windows=True) == "5"
    assert keyboard_key_name(SimpleNamespace(name=None, vk=0xBA, char=";"), windows=True) == ";"
    assert keyboard_key_name(SimpleNamespace(name=None, vk=0x41, char="A"), windows=False) == "a"


@pytest.mark.skipif(sys.platform != "win32", reason="pynput's Windows key objects (vk names)")
def test_the_listener_hears_pynputs_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """The keyboard listener as started: pynput's own Key and KeyCode objects in its press and
    release callbacks (a fake Listener class: no hook, no OS input)."""
    from pynput import keyboard

    made: list[dict[str, Any]] = []

    class FakeListener:
        def __init__(self, **callbacks: Any) -> None:
            made.append(callbacks)

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

    monkeypatch.setattr(keyboard, "Listener", FakeListener)
    listener = HotkeyListener(HotkeysConfig(master=None, mute=None, split="a", scout="ctrl+f9"))
    assert listener.start() == []
    (callbacks,) = made
    press, release = callbacks["on_press"], callbacks["on_release"]
    ctrl_a = keyboard.KeyCode(vk=0x41, char="\x01")  # as pynput reports it on Windows
    for key in (keyboard.Key.ctrl_l, keyboard.Key.f9, keyboard.Key.f9):
        press(key, False)
    release(keyboard.Key.f9, False)
    press(ctrl_a, False)  # ctrl+a: not bound
    release(ctrl_a, False)
    release(keyboard.Key.ctrl_l, False)
    press(keyboard.Key.f9, False)  # f9 alone: not bound
    press(keyboard.KeyCode(vk=0x41, char="a"), False)
    assert listener.drain() == ["scout", "split"]
    listener.shutdown()


@pytest.mark.skipif(sys.platform != "win32", reason="pynput's Windows key objects (vk names)")
def test_the_default_scout_key_ctrl_e_fires_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default scout key, Ctrl+E (2026-12-08, deviation 217), as pynput reports it on
    Windows: E's virtual key 0x45 with the control character chr(5). Held, Windows repeats
    both ctrl's and E's presses: one scout. E alone, or E still held after ctrl is let go,
    sends none (E is SC2's: the MULE, a build key)."""
    from pynput import keyboard

    made: list[dict[str, Any]] = []

    class FakeListener:
        def __init__(self, **callbacks: Any) -> None:
            made.append(callbacks)

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

    monkeypatch.setattr(keyboard, "Listener", FakeListener)
    listener = HotkeyListener(config().hotkeys)
    assert listener.bindings["ctrl+e"] == "scout"
    assert listener.start() == []
    (callbacks,) = made
    press, release = callbacks["on_press"], callbacks["on_release"]
    ctrl_e = keyboard.KeyCode(vk=0x45, char="\x05")
    assert keyboard_key_name(ctrl_e, windows=True) == "e"
    press(keyboard.Key.ctrl_l, False)
    for _ in range(5):  # held: the first press and four repeats
        press(ctrl_e, False)
    press(keyboard.Key.ctrl_l, False)  # ctrl's own repeat
    release(ctrl_e, False)
    release(keyboard.Key.ctrl_l, False)
    assert listener.drain() == ["scout"]
    plain_e = keyboard.KeyCode(vk=0x45, char="e")
    press(plain_e, False)  # E alone
    release(plain_e, False)
    press(keyboard.Key.ctrl_l, False)
    press(ctrl_e, False)
    release(keyboard.Key.ctrl_l, False)
    press(plain_e, False)  # E still held after ctrl came up: a repeat, and E alone anyway
    release(plain_e, False)
    assert listener.drain() == ["scout"]
    listener.shutdown()


# ---------------------------------------------------------------- the kill switch (gate G2)


def test_kill_switch_ends_every_lease_in_the_same_frame() -> None:
    """Gate G2, by chat (!off) and through the pipeline's Controls stage (queue_switch)."""
    game = fight(started=True)
    game.chat = ["!off"]
    _, sent = game.tick()
    assert not game.copilot.manager.leases and sent == []  # the same frame; prior was idle
    assert {e["tag"] for e in releases(game, "disabled")} == {
        e["tag"] for e in game.telemetry.of("lease") if e["event"] == "acquire"
    }
    assert game.speaker.lines[-1] == (MESSAGES.copilot_off, True)
    for _ in range(5):
        game.move_enemy(900, (game.enemies[900].position[0] - 0.1, 50.0))
        _, sent = game.tick()
        assert sent == [] and not game.copilot.manager.leases
    game.chat = ["!on"]
    game.move_enemy(900, (game.enemies[900].position[0] - 0.1, 50.0))
    game.tick()
    assert game.copilot.manager.leases
    assert game.speaker.lines[-1] == (MESSAGES.copilot_on, True)
    game.copilot.queue_switch(None, False)
    game.tick()
    assert not game.copilot.manager.leases
    assert game.telemetry.of("switch")[-1]["behavior"] == "master"


def test_hotkey_master_toggles_off_and_on() -> None:
    game = fight(started=True)
    game.hotkeys = ["master"]
    game.tick()
    assert not game.copilot.switches.master and not game.copilot.manager.leases
    game.hotkeys = ["master"]
    game.tick()
    assert game.copilot.switches.master
    controls = game.telemetry.of("control")
    assert [(c["source"], c["action"], c["on"]) for c in controls] == [
        ("hotkey", "master", False),
        ("hotkey", "master", True),
    ]


def test_behavior_switch_by_chat_ends_only_that_behavior() -> None:
    """By chat (!split off / on) and through queue_switch: only that behavior's leases end, and
    it takes units again once it is back on."""
    game = fight(started=True)
    game.chat = ["!split off"]
    _, sent = game.tick()
    assert not game.copilot.switches.enabled("baneling_split") and game.copilot.switches.master
    assert not game.copilot.manager.leases and sent == []
    assert game.speaker.lines[-1] == (MESSAGES.switched("baneling_split", False), True)
    game.chat = ["!split on"]
    game.move_enemy(900, (52.8, 50.0))
    game.tick()
    assert game.copilot.manager.leases
    game.copilot.queue_switch("baneling_split", False)
    game.tick()
    assert not game.copilot.manager.leases
    last = game.telemetry.of("switch")[-1]
    assert (last["behavior"], last["on"]) == ("baneling_split", False)


def test_voice_mute_and_status_and_unknown() -> None:
    game = fight(started=True)
    game.chat = ["!status"]
    game.tick()
    assert game.speaker.lines[-1][0].startswith("副驾开")
    game.chat = ["!voice off"]
    game.tick()
    assert game.speaker.muted
    game.chat = ["!split off"]
    game.tick()
    assert game.speaker.lines[-1][0] != "拉散关"  # muted: nothing said
    game.chat = ["!voice on"]
    game.tick()
    assert not game.speaker.muted and game.speaker.lines[-1] == (MESSAGES.voice_on, True)
    game.chat = ["!dance"]
    game.tick()
    assert game.speaker.lines[-1] == (MESSAGES.unknown_command, False)
    assert game.telemetry.of("control")[-1]["action"] == "unknown"


# ---------------------------------------------------------------- minimal voice


# The voice queue's tests are in tests/test_voice.py.


def test_messages_file_loads_and_on_off_stay_strings() -> None:
    assert MESSAGES.on == "开" and MESSAGES.off == "关"  # YAML 1.1 turns bare on/off into bools
    assert MESSAGES.switched("baneling_split", False) == "拉散关"


# ---------------------------------------------------------------- copilot keytest


def test_keytest_lines_say_what_a_press_is_bound_to() -> None:
    from copilot.control.hotkeys import describe_press

    bindings = {"mouse5": "master", "mouse4": "mute"}
    assert describe_press("mouse5", "mouse button x2", bindings).startswith(
        "mouse5: bound to master"
    )
    assert describe_press("f8", "key Key.f8", bindings).startswith("f8: not bound")
    assert "hotkeys.<action>: f8" in describe_press("f8", "key Key.f8", bindings)
    assert (
        describe_press(None, "key Key.ctrl_l", bindings) == "key Key.ctrl_l: not usable as a hotkey"
    )


def test_keytest_names_combos_once_per_press() -> None:
    chords, bindings = KeyChords(), {"ctrl+f9": "scout"}
    line = keytest_line(chords, "ctrl_l", "key Key.ctrl_l", bindings)
    assert line == "ctrl_l: ctrl, a modifier: hold it and press a key (ctrl+e)"
    assert keytest_line(chords, "ctrl_l", "key Key.ctrl_l", bindings) is None  # held: repeats
    line = keytest_line(chords, "f9", "key Key.f9", bindings)
    assert line is not None and line.startswith("ctrl+f9: bound to scout")
    assert keytest_line(chords, "f9", "key Key.f9", bindings) is None
    chords.release("f9")
    chords.release("ctrl_l")
    line = keytest_line(chords, "f9", "key Key.f9", bindings)
    assert line is not None and line.startswith("f9: not bound")
    assert keytest_line(chords, None, "key Key.media_play", bindings) == (
        "key Key.media_play: not usable as a hotkey"
    )


def test_keytest_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    import copilot.control.hotkeys as hotkeys
    from copilot import main as cli

    seen: dict[str, Any] = {}

    def fake(cfg: HotkeysConfig, seconds: float, out: Any = print) -> int:
        seen.update(bindings=cfg.bindings(), seconds=seconds)
        return 0

    monkeypatch.setattr(hotkeys, "run_keytest", fake)
    assert cli.main(["keytest", "--seconds", "5"]) == 0
    bindings = {"mouse5": "master", "mouse4": "mute", "ctrl+e": "scout"}
    assert seen == {"bindings": bindings, "seconds": 5.0}


def test_kill_switch_is_measured_for_the_summary() -> None:
    game = fight(started=True)
    game.hotkeys = ["master"]
    game.tick()
    game.hotkeys = ["master"]
    game.tick()  # back on: not counted
    assert [e["leases_left"] for e in game.telemetry.of("kill_switch")] == [0]
    summary = game.copilot.stats.summary()
    assert summary["kill_switch_offs"] == 1 and summary["kill_switch_leases_left"] == 0
    text = format_summary(summary)
    assert "kill switch: turned off 1 times, leases left in that frame: 0" in text
    assert "G2 FAIL" not in text
