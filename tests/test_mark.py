"""`!bug <note>` / `!mark <note>` (Steven, 2026-11-24: mark the moment the copilot does
something wrong) and the `state` sample every telemetry.state_every_s: what goes in the event,
copilot.log's lines, the screen (ASCII only, S4), the voice and the post-game summary. No SC2."""

from __future__ import annotations

from typing import Any

from fakes import Game, config, enemy, unit

from copilot.coach.messages import load_messages
from copilot.control.chat import ControlAction, parse_chat
from copilot.overlay.draw import draw as draw_overlay
from copilot.telemetry.runlog import clock_text
from copilot.telemetry.state import mark_text
from copilot.telemetry.summary import RunStats, format_summary

MESSAGES = load_messages()


def fight(cfg: Any = None) -> Game:
    """Ten marines, a baneling coming: baneling_split leases them (test_controls.py's)."""
    game = Game(cfg)
    game.add(*[unit(i, pos=(50.0, 48.0 + i * 0.4)) for i in range(1, 11)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    game.tick()
    assert game.copilot.manager.leases
    return game


def test_parse_the_mark_words() -> None:
    assert parse_chat("!bug 气矿没人 派了4个") == ControlAction("mark", text="气矿没人 派了4个")
    assert parse_chat("  !MARK Split Too Early ") == ControlAction("mark", text="Split Too Early")
    assert parse_chat("!bug") == ControlAction("mark", text="")
    assert parse_chat("!bugs").kind == "unknown"  # type: ignore[union-attr]


def test_a_mark_keeps_the_state_then() -> None:
    game = fight()
    game.minerals, game.supply = 350, (23, 31)
    game.chat = ["!bug 散开太早 split too early"]
    snap, _ = game.tick()
    (mark,) = game.telemetry.of("mark")
    assert mark["n"] == 1 and mark["note"] == "散开太早 split too early"
    clock = clock_text(snap.time)
    assert mark["loop"] == snap.loop and mark["clock"] == clock and mark["source"] == "chat"
    assert mark["state"]["minerals"] == 350 and mark["state"]["supply"] == [23, 31]
    assert mark["state"]["leases"] == {"baneling_split": len(game.copilot.manager.leases)}
    lease = mark["leases"][0]
    assert lease["behavior"] == "baneling_split" and lease["unit"] == "MARINE"
    assert lease["reason"]  # what triggered it (LeaseRequest.reason)
    assert lease["last"] and lease["for_s"] >= 0
    command = mark["commands"][-1]  # the ledger's last ones, named
    assert command["behavior"] == "baneling_split" and command["ability"] == "MOVE_MOVE"
    assert command["unit"] == "MARINE" and isinstance(command["target"], list)
    assert len(mark["commands"]) <= config().telemetry.mark_commands
    assert mark["switches"]["master"] is True and mark["switches"]["coach"] is True
    assert "auto_gas" in mark["switches"]["modes"]
    assert game.telemetry.of("control")[-1]["action"] == "mark"


def test_the_screen_the_voice_and_the_log_say_so() -> None:
    game = fight()
    game.chat = ["!mark 采气不对"]
    snap, _ = game.tick()
    line = game.copilot.notice_line(snap.time)
    clock = clock_text(snap.time)
    assert line is not None and line.startswith(f"Marked {clock} (#1)") and line.isascii()
    assert game.copilot.notice_line(snap.time + 30) is None  # it goes away
    assert game.speaker.lines[-1] == (MESSAGES.reminder("marked"), True)
    text = mark_text(game.copilot.marks[0])
    assert text.startswith(f"[mark #1] {clock}") and "note: 采气不对" in text
    assert "lease baneling_split MARINE" in text and "sent 0:0" in text and "MOVE_MOVE" in text


def test_the_overlay_draws_the_notice() -> None:
    from test_overlay import FakeClient

    game = fight()
    game.chat = ["!bug"]
    snap, _ = game.tick()
    client = FakeClient()
    draw_overlay(client, snap, game.copilot, game.cfg.overlay)  # type: ignore[arg-type]
    texts = [args[0] for args, _ in client.of("debug_text_screen")]
    assert any(t.startswith(f"Marked {clock_text(snap.time)} (#1)") for t in texts)
    assert all(t.isascii() for t in texts)


def test_the_summary_lists_the_marks() -> None:
    game = fight()
    game.chat = ["!bug one"]
    game.tick()
    for _ in range(40):
        game.tick()
    game.chat = ["!bug 二"]
    game.tick()
    summary = game.copilot.summary()
    marks = summary["marks"]
    assert [m["n"] for m in marks] == [1, 2] and [m["note"] for m in marks] == ["one", "二"]
    assert marks[1]["t"] > marks[0]["t"]
    text = format_summary(summary)
    assert "marks (!bug): 2, at these game times in the replay:" in text
    assert f"#2 {marks[1]['clock']}  二" in text
    assert "marks" not in format_summary(fight().copilot.summary())  # none: no line


# ---------------------------------------------------------------- the `state` sample


def economy_game(every: float = 5.0) -> Game:
    game = Game(config({"telemetry": {"state_every_s": every}}))
    game.add(
        unit(100, "COMMANDCENTER", pos=(30.0, 30.0), is_structure=True, assigned_harvesters=14),
        unit(200, "COMMANDCENTER", pos=(70.0, 70.0), is_structure=True, build_progress=0.5),
        unit(300, "REFINERY", pos=(37.0, 30.0), is_structure=True, assigned_harvesters=3),
        unit(301, "REFINERY", pos=(37.0, 37.0), is_structure=True, build_progress=0.2),
    )
    game.minerals, game.supply = 420, (30, 38)
    return game


def test_state_every_few_game_seconds() -> None:
    game = economy_game()
    game.tick()
    (state,) = game.telemetry.of("state")
    assert state["minerals"] == 420 and state["vespene"] == 0
    assert state["supply"] == [30, 38]
    assert (state["on_minerals"], state["on_gas"]) == (14, 3)  # finished ones only
    assert state["income"] == [0, 0] and state["held"] >= 0 and state["leases"] == {}
    first = state["t"]
    snap, _ = game.tick()
    while snap.time < first + 4.9:  # under 5 s: no second sample
        assert len(game.telemetry.of("state")) == 1
        snap, _ = game.tick()
    while snap.time < first + 5.0:
        snap, _ = game.tick()
    assert len(game.telemetry.of("state")) == 2
    off = economy_game(every=0)
    off.tick()
    assert off.telemetry.of("state") == []


def test_the_summary_has_the_bank_line() -> None:
    stats = RunStats()
    for t, minerals in ((5.0, 100), (10.0, 500), (15.0, 300)):
        stats.emit(
            "state",
            t=t,
            minerals=minerals,
            vespene=50,
            supply=[20, 30],
            army_supply=4,
            on_minerals=16,
            on_gas=3,
            income=[700, 110],
        )
    summary = stats.summary()
    assert summary["economy"]["mean_bank"] == [300, 50]
    assert summary["economy"]["most_bank"] == [500, 50]
    assert (
        "bank: mean 300 minerals / 50 gas unspent (most 500 / 50); at the end income 700 / 110"
        in (format_summary(summary))
    )
