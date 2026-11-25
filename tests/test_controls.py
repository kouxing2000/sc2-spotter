"""Control surface (section 7): chat commands, hotkeys, the kill switch, the minimal voice."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fakes import config, fight, releases
from pydantic import ValidationError

from copilot.coach.messages import load_messages
from copilot.config import HotkeysConfig
from copilot.control.chat import ControlAction, hotkey_action, parse_chat
from copilot.control.hotkeys import HotkeyListener, keyboard_key_name, mouse_button_name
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
    assert MESSAGES.status_line(True, [("effect_dodge", True)]) == "副驾开：躲技能开"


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


def test_keytest_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    import copilot.control.hotkeys as hotkeys
    from copilot import main as cli

    seen: dict[str, Any] = {}

    def fake(cfg: HotkeysConfig, seconds: float, out: Any = print) -> int:
        seen.update(bindings=cfg.bindings(), seconds=seconds)
        return 0

    monkeypatch.setattr(hotkeys, "run_keytest", fake)
    assert cli.main(["keytest", "--seconds", "5"]) == 0
    assert seen == {"bindings": {"mouse5": "master", "mouse4": "mute"}, "seconds": 5.0}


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
