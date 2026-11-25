"""The voice queue (section 8): one line at a time, priorities, interrupting, the 3-line queue,
the global gap, stale lines, mute. A fake Popen and a fake clock; nothing is spoken."""

from __future__ import annotations

from typing import Any

import pytest

from copilot.coach.voice import URGENT, Outcome, Voice
from copilot.config import VoiceConfig


class FakeProc:
    def __init__(self, text: str) -> None:
        self.text = text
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


def make_voice(**cfg: Any) -> tuple[Voice, list[FakeProc], Clock]:
    procs: list[FakeProc] = []
    clock = Clock()

    def popen(argv: list[str], env: dict[str, str] | None = None, **_: Any) -> FakeProc:
        text = env["COPILOT_VOICE_TEXT"] if env and "COPILOT_VOICE_TEXT" in env else argv[-1]
        procs.append(FakeProc(text))
        return procs[-1]

    return Voice(VoiceConfig(**cfg), popen=popen, clock=clock), procs, clock


def finish(procs: list[FakeProc]) -> None:
    procs[-1].running = False


def spoken(procs: list[FakeProc]) -> list[str]:
    return [p.text for p in procs]


def test_one_line_at_a_time_then_the_gap() -> None:
    voice, procs, clock = make_voice(min_gap_s=2.5)
    assert voice.say("a", rule="r1")
    assert voice.say("b", rule="r2")  # waits: something is playing
    voice.pump()
    assert spoken(procs) == ["a"] and voice.waiting() == ["b"]
    finish(procs)
    clock.now += 1.0
    voice.pump()
    assert spoken(procs) == ["a"]  # 1 s after "a" started: inside min_gap_s
    clock.now += 1.5
    voice.pump()
    assert spoken(procs) == ["a", "b"] and voice.waiting() == []


def test_a_new_line_waits_for_the_gap_even_when_nothing_plays() -> None:
    voice, procs, clock = make_voice(min_gap_s=2.5)
    voice.say("a")
    finish(procs)
    clock.now += 1.0
    assert voice.say("b") and spoken(procs) == ["a"]
    clock.now += 2.0
    voice.pump()
    assert spoken(procs) == ["a", "b"]


def test_higher_priority_interrupts_lower_does_not() -> None:
    voice, procs, _ = make_voice()
    voice.say("idle", priority=50, rule="idle_production")
    voice.say("other", priority=50, rule="bank_minerals")  # equal: waits
    assert len(procs) == 1 and not procs[0].terminated
    voice.say("blocked", priority=90, rule="supply_blocked")
    assert procs[0].terminated and spoken(procs) == ["idle", "blocked"]
    voice.say("soon", priority=70, rule="supply_soon")  # lower than what plays now: waits
    assert len(procs) == 2 and voice.waiting() == ["other", "soon"]
    outcomes = voice.drain_outcomes()
    assert [(o.rule, o.why) for o in outcomes] == [
        ("idle_production", "started"),
        ("supply_blocked", "interrupting"),
    ]


def test_urgent_interrupts_everything_and_ignores_the_gap() -> None:
    voice, procs, clock = make_voice(min_gap_s=2.5)
    voice.say("blocked", priority=99, rule="supply_blocked")
    assert voice.say("copilot off", urgent=True)
    assert procs[0].terminated and spoken(procs) == ["blocked", "copilot off"]
    finish(procs)
    clock.now += 0.1
    assert voice.say("copilot on", urgent=True) and len(procs) == 3
    assert URGENT > 99


def test_the_best_waiting_line_goes_first_and_old_low_ones_are_dropped() -> None:
    voice, procs, _ = make_voice(queue_max=3, min_gap_s=0.0)
    voice.say("playing", priority=95)
    voice.say("low old", priority=50, rule="a")
    voice.say("high", priority=90, rule="b")
    voice.say("low new", priority=50, rule="c")
    voice.say("mid", priority=70, rule="d")  # a 4th waiting line: the oldest low one goes
    assert voice.waiting() == ["high", "low new", "mid"]
    dropped = [o for o in voice.drain_outcomes() if not o.spoken]
    assert dropped == [Outcome("a", "low old", False, "queue_full")]
    for expected in ["high", "mid", "low new"]:
        finish(procs)
        voice.pump()
        assert procs[-1].text == expected


def test_a_full_queue_refuses_a_new_line_lower_than_all_waiting() -> None:
    voice, _, _ = make_voice(queue_max=2)
    voice.say("playing", priority=95)
    voice.say("x", priority=80, rule="a")
    voice.say("y", priority=80, rule="b")
    assert not voice.say("z", priority=50, rule="c")
    assert voice.waiting() == ["x", "y"]


def test_stale_lines_expire_and_a_rule_replaces_its_own_waiting_line() -> None:
    voice, procs, clock = make_voice(max_queue_age_s=5.0)
    voice.say("long line", priority=95)
    voice.say("next: barracks", rule="build_next")
    voice.say("next: refinery", rule="build_next")  # replaces, does not pile up
    assert voice.waiting() == ["next: refinery"]
    clock.now += 6.0
    voice.pump()
    assert voice.waiting() == [] and len(procs) == 1
    whys = [(o.text, o.why) for o in voice.drain_outcomes() if not o.spoken]
    assert whys == [("next: barracks", "replaced"), ("next: refinery", "expired")]


def test_mute_stops_the_line_and_empties_the_queue() -> None:
    voice, procs, _ = make_voice()
    voice.say("a")
    voice.say("b", rule="r")
    voice.muted = True
    voice.pump()
    assert procs[0].terminated and voice.waiting() == []
    assert not voice.say("c", urgent=True)
    whys = [o.why for o in voice.drain_outcomes() if not o.spoken]
    assert whys == ["muted", "muted"]


def test_popen_error_loses_only_that_line() -> None:
    calls = 0

    def broken(*_: Any, **__: Any) -> Any:
        nonlocal calls
        calls += 1
        raise OSError("Access is denied")

    voice = Voice(VoiceConfig(), popen=broken)
    assert not voice.say("a", rule="r") and voice.errors == 1
    assert voice.drain_outcomes() == [Outcome("r", "a", False, "error")]
    assert not voice.speaking()


def test_a_waiting_line_no_longer_true_is_dropped_when_it_could_start() -> None:
    """simtest 2026-11-24 (deviation 166): the lair's next line waited behind another line and
    was said 0.4 s after you started the lair. A line with `still` is asked again just before
    it starts from the queue."""
    voice, procs, clock = make_voice(min_gap_s=1.0)
    true = {"lair": True, "pool": True}
    voice.say("long line", priority=95)
    voice.say("next: lair", rule="build_next", still=lambda: true["lair"])
    voice.say("behind: pool", rule="build_behind", still=lambda: true["pool"])
    true["lair"] = False  # you started the lair while they waited
    voice.pump()  # still playing: nothing asked, nothing dropped
    assert voice.waiting() == ["next: lair", "behind: pool"]
    finish(procs)
    clock.now += 2.0
    voice.pump()
    assert spoken(procs) == ["long line", "behind: pool"] and voice.waiting() == []
    whys = [(o.text, o.why) for o in voice.drain_outcomes() if not o.spoken]
    assert whys == [("next: lair", "stale")]
    clock.now += 2.0
    finish(procs)
    # nothing playing, nothing waiting: a new line starts at once (it is fresh, not asked)
    assert voice.say("next: x", rule="build_next", still=lambda: False) is True
    assert spoken(procs)[-1] == "next: x"


# ---------------------------------------------------------------- the command line (S6)


def test_the_voice_command_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """Windows: one fixed command line (-EncodedCommand, S6); the words and the hotkeys travel
    in the environment, the keys said slowly in the Chinese voice. The Mac: `say` with the
    keys after the words."""
    import copilot.coach.voice as voice_module
    from copilot.coach.voice import KEYS_ENV, TEXT_ENV, sapi_script, voice_argv

    cfg = VoiceConfig()
    monkeypatch.setattr(voice_module.sys, "platform", "win32")
    argv1, env1 = voice_argv(cfg, "下一步：兵营", "B B")
    argv2, env2 = voice_argv(cfg, "拉散关")
    assert argv1 == argv2 and "-EncodedCommand" in argv1  # never the text
    assert env1 is not None and env2 is not None
    assert (env1[TEXT_ENV], env1[KEYS_ENV]) == ("下一步：兵营", "B B")
    assert (env2[TEXT_ENV], env2[KEYS_ENV]) == ("拉散关", "")
    script = sapi_script(cfg)
    assert "PromptRate]::Slow" in script and "$keys.Split(' ')" in script
    assert "PromptBuilder($v.VoiceInfo.Culture)" in script  # keep the Chinese voice
    monkeypatch.setattr(voice_module.sys, "platform", "darwin")
    argv, env = voice_argv(cfg, "下一步：兵营", "B B")
    assert argv[:3] == ["say", "-v", "Tingting"] and env is None
    assert argv[-1] == "下一步：兵营，B B"
