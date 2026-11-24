"""An exception inside one behavior (game.behavior_errors; 2026-11-23: an equal-surplus sort
crashed the Protoss session's protoss_build). When a person plays it is isolated: logged with
its traceback, that behavior switched off for the game (its leases end with their restore),
said once. In tests and scenarios it raises."""

from __future__ import annotations

from typing import Any

import pytest
from fakes import Game, config, enemy, unit


def boom(*_: Any, **__: Any) -> Any:
    raise TypeError("'<' not supported between instances of 'UnitView' and 'UnitView'")


def fight(isolate: bool) -> Game:
    """10 marines and a baneling: baneling_split leases some of them."""
    game = Game(isolate_errors=isolate)
    game.add(*[unit(i, pos=(50.0, 48.0 + i * 0.4)) for i in range(1, 11)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    return game


def test_without_isolation_a_behavior_error_raises() -> None:
    game = Game()  # tests and scenarios: isolate_errors off
    game.copilot.behaviors["auto_join"].find_triggers = boom  # type: ignore[method-assign]
    with pytest.raises(TypeError, match="UnitView"):
        game.tick()


def test_an_isolated_trigger_error_switches_that_behavior_off_and_is_said_once() -> None:
    game = Game(isolate_errors=True)
    game.copilot.behaviors["auto_join"].find_triggers = boom  # type: ignore[method-assign]
    game.tick()  # the game goes on
    (error,) = game.telemetry.of("behavior_error")
    assert error["behavior"] == "auto_join" and "TypeError" in error["error"]
    assert "Traceback" in error["traceback"] and "boom" in error["traceback"]
    assert not game.copilot.switches.enabled("auto_join")
    assert game.speaker.lines[-1] == ("参战出错了，这局先关掉", True)
    game.chat = ["!join on"]  # turned back on by hand: fails again, not said again
    game.tick()
    game.tick()
    assert game.copilot.behavior_errors == {"auto_join": 2}
    assert [line for line, _ in game.speaker.lines].count("参战出错了，这局先关掉") == 1
    assert game.copilot.summary()["behavior_errors"] == {"auto_join": 2}


def test_a_macro_behaviors_error_turns_its_mode_off() -> None:
    game = Game(isolate_errors=True)
    game.copilot.behaviors["idle_worker"].find_triggers = boom  # type: ignore[method-assign]
    game.tick()
    assert game.copilot.switches.mode("idle_worker") == "off"
    assert game.copilot.switches.mode("auto_supply") == "auto"  # the others go on


def test_a_step_error_ends_that_behaviors_leases_with_their_restore() -> None:
    game = fight(isolate=True)
    game.tick()
    leased = {
        t for t, lease in game.copilot.manager.leases.items() if lease.behavior == "baneling_split"
    }
    assert leased
    game.copilot.behaviors["baneling_split"].step = boom  # type: ignore[method-assign]
    game.move_enemy(900, (52.6, 50.0))
    game.tick()  # the error: switched off
    assert not game.copilot.switches.enabled("baneling_split")
    game.tick()  # its leases end, disabled, each with its restore
    ends = [e for e in game.telemetry.of("lease") if e.get("event") == "release"]
    assert {e["tag"] for e in ends if e["reason"] == "disabled"} == leased
    assert not set(game.copilot.manager.leases) & leased


def test_a_done_error_ends_that_lease_and_switches_the_behavior_off() -> None:
    game = fight(isolate=True)
    game.tick()
    assert game.copilot.manager.leases
    game.copilot.behaviors["baneling_split"].done = boom  # type: ignore[method-assign]
    game.tick()
    assert not game.copilot.switches.enabled("baneling_split")
    assert not [
        t for t, lease in game.copilot.manager.leases.items() if lease.behavior == "baneling_split"
    ]
    assert game.copilot.behavior_errors["baneling_split"] >= 1


@pytest.mark.parametrize(
    ("setting", "interactive", "isolate"),
    [
        ("play", True, True),
        ("play", False, False),
        ("isolate", False, True),
        ("raise", True, False),
    ],
)
def test_the_bot_isolates_when_a_person_plays(
    setting: str, interactive: bool, isolate: bool
) -> None:
    from copilot.bot import CopilotBot

    bot = CopilotBot(config({"game": {"behavior_errors": setting}}), interactive=interactive)
    assert bot.copilot.isolate_errors is isolate
    bot.close()
