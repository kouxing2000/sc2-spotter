"""Control surface (section 7): chat commands, hotkeys, the kill switch, the minimal voice."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fakes import Game, config, enemy, unit
from pydantic import ValidationError

from copilot.coach.messages import load_messages
from copilot.coach.voice import TEXT_ENV, Voice, voice_argv
from copilot.config import HotkeysConfig, VoiceConfig
from copilot.control.chat import ControlAction, hotkey_action, parse_chat
from copilot.control.hotkeys import HotkeyListener, keyboard_key_name, mouse_button_name
from copilot.overlay.draw import status_line

MESSAGES = load_messages()


def fight() -> Game:
    game = Game()
    game.add(*[unit(i, pos=(50.0, 48.0 + i * 0.4)) for i in range(1, 11)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    game.tick()
    assert game.copilot.manager.leases
    return game


def releases(game: Game, reason: str) -> list[dict[str, Any]]:
    return [
        e for e in game.telemetry.of("lease") if e["event"] == "release" and e["reason"] == reason
    ]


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


def test_hotkey_defaults_are_stevens_choice() -> None:
    cfg = config().hotkeys
    assert cfg.bindings() == {"mouse5": "master", "mouse4": "mute"}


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
    game = fight()
    game.chat = ["!off"]
    _, sent = game.tick()
    assert not game.copilot.manager.leases  # the same frame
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


def test_hotkey_master_toggles_off_and_on() -> None:
    game = fight()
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
    game = fight()
    game.chat = ["!split off"]
    game.tick()
    assert not game.copilot.switches.enabled("baneling_split") and game.copilot.switches.master
    assert not game.copilot.manager.leases
    assert game.speaker.lines[-1] == ("拉散关", True)


def test_voice_mute_and_status_and_unknown() -> None:
    game = fight()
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


def test_status_line_shows_mute() -> None:
    line = status_line(True, {"baneling_split": True}, {"baneling_split"}, 0, muted=True)
    assert line.endswith("| voice:off") and line.isascii()


# ---------------------------------------------------------------- minimal voice


class FakeProc:
    def __init__(self) -> None:
        self.running = True
        self.terminated = False

    def poll(self) -> int | None:
        return None if self.running else 0

    def terminate(self) -> None:
        self.terminated = True
        self.running = False


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


def make_voice() -> tuple[
    Voice, list[FakeProc], list[tuple[list[str], dict[str, str] | None]], Clock
]:
    procs: list[FakeProc] = []
    calls: list[tuple[list[str], dict[str, str] | None]] = []
    clock = Clock()

    def popen(argv: list[str], env: dict[str, str] | None = None, **_: Any) -> FakeProc:
        calls.append((argv, env))
        procs.append(FakeProc())
        return procs[-1]

    return Voice(VoiceConfig(min_gap_s=2.5), popen=popen, clock=clock), procs, calls, clock


def test_voice_one_line_at_a_time_and_urgent_interrupts() -> None:
    voice, procs, _, clock = make_voice()
    assert voice.say("一")
    assert not voice.say("二")  # still speaking: dropped
    assert voice.say("副驾关闭", urgent=True) and procs[0].terminated
    procs[-1].running = False
    clock.now += 1.0
    assert not voice.say("三")  # within min_gap_s
    clock.now += 2.0
    assert voice.say("四")
    assert voice.started == 3 and voice.dropped == 2


def test_voice_mute_and_popen_errors() -> None:
    voice, _, _, _ = make_voice()
    voice.muted = True
    assert not voice.say("一", urgent=True)

    def broken(*_: Any, **__: Any) -> Any:
        raise OSError("Access is denied")

    v = Voice(VoiceConfig(), popen=broken)
    assert not v.say("一") and v.errors == 1


def test_windows_command_line_never_carries_the_text(monkeypatch: pytest.MonkeyPatch) -> None:
    import copilot.coach.voice as voice_module

    monkeypatch.setattr(voice_module.sys, "platform", "win32")
    argv1, env1 = voice_argv(VoiceConfig(), "副驾开启")
    argv2, env2 = voice_argv(VoiceConfig(), "拉散关")
    assert argv1 == argv2 and "-EncodedCommand" in argv1  # S6: a fixed command line
    assert env1 is not None and env2 is not None
    assert env1[TEXT_ENV] == "副驾开启" and env2[TEXT_ENV] == "拉散关"
    monkeypatch.setattr(voice_module.sys, "platform", "darwin")
    argv, env = voice_argv(VoiceConfig(), "副驾开启")
    assert argv[:3] == ["say", "-v", "Tingting"] and env is None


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
