"""scenarios/recording.py: the one silent voice the scenarios record what the copilot says with
(code audit, 2026-11-26: seven copies before)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fakes import config

from copilot.coach.voice import KEYS_ENV, TEXT_ENV
from scenarios.recording import FakeSay, silent_voice, spoken_text

SCENARIOS = Path(__file__).resolve().parents[1] / "scenarios"


def test_the_line_is_found_wherever_the_voice_put_it() -> None:
    # macOS: the last word
    assert spoken_text(["say", "-v", "Tingting", "补给站"], None) == "补给站"
    windows = {TEXT_ENV: "下一步：兵营", KEYS_ENV: "B B", "PATH": "x"}
    assert spoken_text(["powershell.exe"], windows) == "下一步：兵营，B B"
    assert spoken_text(["powershell.exe"], {TEXT_ENV: "好", KEYS_ENV: ""}) == "好"
    # an environment without the line (three copies raised KeyError here): the argument
    assert spoken_text(["say", "补给站"], {"PATH": "x"}) == "补给站"


def test_the_silent_voice_records_each_line_and_speaks_in_game_time() -> None:
    bot = SimpleNamespace(time=10.0, cfg=config())
    heard: list[tuple[float, str]] = []
    voice = silent_voice(bot, lambda t, text: heard.append((t, text)))  # type: ignore[arg-type]
    assert voice.say("下一步：兵营", keys="B B")
    assert heard == [(10.0, "下一步：兵营，B B")] and voice.speaking()
    bot.time = 10.0 + 0.6 + 0.15 * len("下一步：兵营，B B")  # as long as FakeSay speaks
    assert not voice.speaking()
    quiet = silent_voice(bot)  # type: ignore[arg-type]
    assert quiet.say("好") and quiet.speaking()  # nothing to record into: still a voice


def test_fake_say_stops_when_told() -> None:
    bot = SimpleNamespace(time=5.0)
    say = FakeSay(bot, "abc")  # type: ignore[arg-type]
    assert say.poll() is None
    say.terminate()
    assert say.poll() == 0


def test_no_scenario_has_its_own_copy() -> None:
    copies = [
        p.name
        for p in sorted(SCENARIOS.glob("*.py"))
        if p.name != "recording.py"
        and ("class FakeSay" in (text := p.read_text(encoding="utf-8")) or "popen=popen" in text)
    ]
    assert copies == []
