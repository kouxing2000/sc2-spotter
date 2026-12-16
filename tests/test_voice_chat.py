"""voice.chat (Steven, 2026-11-29: "有些时候我听不清楚"): each line the voice says also goes to the
game chat as it starts, in the voice's language; a line the queue dropped does not; a build step
(coach.chat_next) is in the chat once, not twice. Every race (docs/agents.md)."""

from __future__ import annotations

from typing import Any

import pytest
from fakes import Game, config, unit

from copilot.coach.voice import Voice
from scenarios.recording import said_form

RACES = ("terran", "protoss", "zerg")
HALL = {"terran": "COMMANDCENTER", "protoss": "NEXUS", "zerg": "HATCHERY"}
BUILD = {
    "terran": "builds/terran/211.yaml",
    "protoss": "builds/protoss/3gateblink.yaml",
    "zerg": "builds/zerg/hgp.yaml",
}


def opening(race: str, language: str = "zh", **changes: Any) -> Game:
    """The race's build at 12/15 supply: the first tick says its first step and supply_soon
    (Zerg also its overlord scout); the test speaker says every line."""
    game = Game(
        config(
            {
                "game": {"race": race, "language": language},
                "coach": {"build": BUILD[race]},
                "macro": {"auto_supply": {"mode": "remind"}},
                **changes,
            }
        )
    )
    game.add(unit(100, HALL[race], is_structure=True))
    game.supply = (12, 15)
    return game


def build_steps(game: Game) -> list[str]:
    return [e["text"] for e in game.telemetry.of("coach_chat")]


@pytest.mark.parametrize("language", ["zh", "en"])
@pytest.mark.parametrize("race", RACES)
def test_every_line_said_is_in_the_chat_once_in_its_language(race: str, language: str) -> None:
    game = opening(race, language)
    game.tick()
    said = [text for text, _ in game.speaker.lines]
    chat = game.copilot.drain_chat()
    (step,) = build_steps(game)  # the build step: coach.chat_next's, once
    assert len(said) >= 2 and chat.count(step) == 1
    assert sorted(said_form(line) for line in chat) == sorted(said)  # each said line, once
    assert all(line.isascii() for line in chat) == (language == "en")
    assert [e["text"] for e in game.telemetry.of("voice_chat")] == [c for c in chat if c != step]
    game.tick()
    assert game.copilot.drain_chat() == []  # nothing new said: nothing sent


@pytest.mark.parametrize("race", RACES)
def test_off_only_the_build_steps_and_chat_next_off_the_said_step_once(race: str) -> None:
    off = opening(race, voice={"chat": False})
    off.tick()
    assert off.copilot.drain_chat() == build_steps(off) and len(off.speaker.lines) >= 2
    no_steps = opening(race, coach={"build": BUILD[race], "chat_next": False})
    no_steps.tick()
    said = [text for text, _ in no_steps.speaker.lines]
    chat = no_steps.copilot.drain_chat()
    assert build_steps(no_steps) == [] and [said_form(line) for line in chat] == said


class FakeProc:
    def __init__(self) -> None:
        self.running = True

    def poll(self) -> int | None:
        return None if self.running else 0

    def terminate(self) -> None:
        self.running = False


class Queue:
    """The game's voice: the real queue, a process that speaks until `finish`, a clock."""

    def __init__(self, game: Game, refuse_at: int | None = None) -> None:
        self.procs: list[FakeProc] = []
        self.now = 100.0
        self.refuse_at = refuse_at  # this process could not start (OSError)
        self.voice = Voice(game.cfg.voice, popen=self.popen, clock=lambda: self.now)
        game.copilot.speaker = self.voice

    def popen(self, argv: list[str], **_: Any) -> FakeProc:
        if len(self.procs) == self.refuse_at:
            raise OSError("refused")
        self.procs.append(FakeProc())
        return self.procs[-1]

    def finish(self, seconds: float) -> None:
        self.procs[-1].running = False
        self.now += seconds


def test_a_line_the_queue_drops_is_not_in_the_chat() -> None:
    """The real queue (min_gap 2.5 s, 3 waiting, 5 s old): what starts is in the chat as it
    starts; queue_full, expired, muted and a process that could not start are not. The queue
    and its lines are the same whatever the race: one race here."""
    game = Game(config())
    queue = Queue(game, refuse_at=2)
    voice, chat = queue.voice, game.copilot.drain_chat

    voice.say("钱够了：兵营", priority=50, rule="a", keys="B B")  # starts now
    for rule, priority in (("b", 10), ("c", 20), ("d", 30), ("e", 40)):
        voice.say(f"line {rule}", priority=priority, rule=rule)  # b: queue_full
    game.tick()
    assert chat() == ["钱够了：兵营 [B B]"]
    queue.finish(3.0)
    game.tick()  # e (the best waiting) starts
    assert chat() == ["line e"]
    queue.finish(3.0)
    game.tick()  # c and d waited past 5 s: expired
    assert chat() == []
    voice.say("refused", priority=50, rule="f")  # the process could not start: error
    voice.muted = True
    voice.say("muted", priority=50, rule="g")
    game.tick()
    assert chat() == []
    why = {e["rule"]: e["why"] for e in game.telemetry.of("coach")}
    assert why == {
        "a": "started",
        "b": "queue_full",
        "c": "expired",
        "d": "expired",
        "e": "started",
        "f": "error",
        "g": "muted",
    }
    assert [e["text"] for e in game.telemetry.of("voice_chat")] == ["钱够了：兵营 [B B]", "line e"]


@pytest.mark.parametrize("race", RACES)
def test_a_build_step_the_voice_says_later_is_not_sent_again(race: str) -> None:
    """chat_next sent the step when the coach said it; the voice starts it steps later, after
    supply_soon (priority 70 over 50; Zerg's scout 64 too): not in the chat again then."""
    game = opening(race, voice={"max_queue_age_s": 30.0})
    queue = Queue(game)
    game.tick()
    (step,) = build_steps(game)
    first = game.copilot.drain_chat()
    assert first[0] == step and said_form(step) in queue.voice.waiting()
    later: list[str] = []
    for _ in range(4):
        queue.finish(3.0)
        game.tick()
        later += game.copilot.drain_chat()
    started = [e for e in game.telemetry.of("coach") if e["rule"] == "build_next" and e["spoken"]]
    assert [e["text"] for e in started] == [said_form(step)]
    assert step not in later and build_steps(game) == [step]
