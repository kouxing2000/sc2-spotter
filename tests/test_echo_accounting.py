"""What the ledger expects back (deviation 84; Steven's game 2026-11-23: 182 of 634 commands
never echoed, with no way to tell whose): commands burnysc2 would drop are not waited for,
commands the game refused are counted as refused, and what is still missing names its behavior.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from fakes import FakeSink, Game, config
from s2clientprotocol import common_pb2, raw_pb2
from sc2.ids.ability_id import AbilityId

from copilot.lease.ledger import (
    PRUNE_SLACK_LOOPS,
    SAME_ORDER,
    BurnySink,
    CommandLedger,
    SendResult,
)
from copilot.lease.models import Command
from copilot.snapshot import ObservedError

GATHER = AbilityId.HARVEST_GATHER_SCV.value
MOVE = AbilityId.MOVE_MOVE.value
ATTACK = AbilityId.ATTACK_ATTACK.value
CHRONO = AbilityId.EFFECT_CHRONOBOOSTENERGYCOST.value


class SameOrderSink(FakeSink):
    def send(self, tag: int, command: Command) -> SendResult:
        return SAME_ORDER


def ledger(sink: Any = None) -> tuple[CommandLedger, list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    led = CommandLedger(
        sink or FakeSink(),
        lambda tag: True,
        match_loops=8,
        on_event=lambda kind, **f: events.append((kind, f)),
    )
    return led, events


def test_a_same_order_command_is_recorded_but_not_waited_for() -> None:
    led, events = ledger(SameOrderSink())
    record = led.issue(1, Command(GATHER, target_tag=900), 100, 10, behavior="idle_worker")
    assert record is not None and record.behavior == "idle_worker"  # the lease's last_issued
    led.begin_frame(100 + 8 + PRUNE_SLACK_LOOPS + 1)
    stats = led.stats.as_dict()
    assert stats["same_order"] == 1 and stats["issued"] == 0 and stats["echoes_missing"] == 0
    assert events == []


def test_a_command_the_game_refused_is_not_missing() -> None:
    led, events = ledger()
    led.issue(5, Command(CHRONO, target_tag=7), 100, 10, behavior="auto_chrono")
    led.issue(6, Command(MOVE, (3.0, 4.0)), 100, 10, behavior="low_hp_retreat")
    errors = [
        ObservedError(5, CHRONO, "NotEnoughEnergy"),
        ObservedError(99, MOVE, "Error"),  # the human's: no record, ignored
        ObservedError(5, CHRONO, "NotEnoughEnergy"),  # burnysc2 repeats a skipped frame's
    ]
    led.note_errors(errors, 102)
    led.begin_frame(100 + 8 + PRUNE_SLACK_LOOPS + 1)
    stats = led.stats.as_dict()
    assert stats["game_errors"] == {"NotEnoughEnergy": 1}
    assert stats["errors_by_behavior"] == {"auto_chrono": 1}
    # by behavior and result, for config/refusals.yaml (test audit, 2026-11-25)
    assert stats["refused_by_game"] == {"auto_chrono/NotEnoughEnergy": 1}
    assert stats["echoes_missing"] == 1 and stats["missing_by_behavior"] == {"low_hp_retreat": 1}
    kinds = [(k, f.get("behavior")) for k, f in events]
    assert kinds == [
        ("command_error", "auto_chrono"),
        ("action_error_unmatched", None),  # the human's
        ("action_error_unmatched", None),  # the repeat
        ("echo_missing", "low_hp_retreat"),
    ]
    assert stats["errors_unmatched"] == 2
    missing = events[3][1]
    assert missing["ability"] == MOVE and missing["target_point"] == (3.0, 4.0)


def test_the_pipeline_names_the_behavior_and_passes_the_errors() -> None:
    off = {"mode": "off"}
    game = Game(config({"macro": {"auto_supply": off, "auto_worker": off, "auto_repair": off}}))
    from fakes import unit

    game.mineral_fields = {900: (25.0, 30.0)}
    game.add(
        unit(100, "COMMANDCENTER", pos=(30.0, 30.0), is_structure=True, ideal_harvesters=16),
        unit(1, "SCV", pos=(31.0, 31.0)),
    )
    for _ in range(int(7 * 22.4 / 2)):
        game.tick()
    led = game.copilot.ledger
    assert led.stats.issued >= 1 and led.stats.echoes == led.stats.issued
    assert {e["behavior"] for e in game.telemetry.events if e.get("kind") == "lease"} == {
        "idle_worker"
    }


# ---------------------------------------------------------------- BurnySink mirrors burnysc2


def sink_for(orders: list[Any]) -> tuple[BurnySink, Any]:
    # MOVE_MOVE remaps to the generic MOVE; HARVEST_GATHER_SCV to HARVEST_GATHER
    remaps = {MOVE: AbilityId.MOVE.value, GATHER: AbilityId.HARVEST_GATHER.value}
    abilities = {
        a: SimpleNamespace(_proto=SimpleNamespace(remaps_to_ability_id=g))
        for a, g in remaps.items()
    }
    bot = SimpleNamespace(game_data=SimpleNamespace(abilities=abilities))
    unit = SimpleNamespace(_proto=raw_pb2.Unit(tag=1, orders=orders))
    return BurnySink(bot), unit  # type: ignore[arg-type]


def test_same_order_is_what_prevent_double_actions_drops() -> None:
    gather = raw_pb2.UnitOrder(ability_id=GATHER, target_unit_tag=900)
    sink, scv = sink_for([gather])
    assert sink._same_order(scv, Command(GATHER, target_tag=900))
    assert sink._same_order(scv, Command(AbilityId.HARVEST_GATHER.value, target_tag=900))
    assert not sink._same_order(scv, Command(GATHER, target_tag=901))  # another field
    assert not sink._same_order(scv, Command(GATHER, target_tag=900, queue=True))  # queued
    point = common_pb2.Point(x=31.5, y=40.25)
    sink, marine = sink_for([raw_pb2.UnitOrder(ability_id=MOVE, target_world_space_pos=point)])
    assert sink._same_order(marine, Command(MOVE, (31.5, 40.25)))
    assert not sink._same_order(marine, Command(MOVE, (31.5, 40.3)))
    assert not sink._same_order(marine, Command(ATTACK, (31.5, 40.25)))
    assert not sink._same_order(marine, Command(AbilityId.STOP_STOP.value))  # no target
    sink, idle = sink_for([])
    assert not sink._same_order(idle, Command(MOVE, (31.5, 40.25)))
    # round 2 (2026-11-25): the order's point is float32; the point we computed is not, and
    # an exact test sent a re-asserted move the unit already had (the game dropped it, no echo)
    computed = (39.312999157221114, 48.03314386374769)
    stored = common_pb2.Point(x=computed[0], y=computed[1])  # rounded to float32
    assert stored.x != computed[0]
    sink, retreating = sink_for([raw_pb2.UnitOrder(ability_id=MOVE, target_world_space_pos=stored)])
    assert sink._same_order(retreating, Command(MOVE, computed))


def test_the_bot_keeps_what_sc2_refused_when_the_actions_arrived() -> None:
    """burnysc2 drops SC2's answer to the step's actions; CopilotBot._do_actions keeps the
    refused ones for the next snapshot (zerg_build: larva morphs refused for minerals the
    human had just spent never echoed and never showed in action_errors)."""
    import asyncio

    from sc2.data import ActionResult
    from sc2.unit import Unit
    from sc2.unit_command import UnitCommand

    from copilot.bot import CopilotBot

    owner = SimpleNamespace(state=SimpleNamespace(game_loop=100))
    larva = [Unit(raw_pb2.Unit(tag=t, unit_type=151, alliance=1), owner) for t in (1, 2)]
    drone, overlord = AbilityId.LARVATRAIN_DRONE, AbilityId.LARVATRAIN_OVERLORD
    sent: list[Any] = []

    async def actions(commands: list[Any], return_successes: bool = False) -> list[Any]:
        sent.append((commands, return_successes))
        return [ActionResult.Success, ActionResult.NotEnoughMinerals]

    bot = CopilotBot(config())
    bot.client = SimpleNamespace(actions=actions)  # type: ignore[assignment]
    commands = [UnitCommand(drone, larva[0]), UnitCommand(overlord, larva[1])]
    errors = asyncio.run(bot._do_actions(commands))
    assert errors == [ActionResult.NotEnoughMinerals] and sent[0][1] is True
    assert bot._refused == [ObservedError(2, overlord.value, "NotEnoughMinerals")]
    assert asyncio.run(bot._do_actions([])) is None


def test_the_post_game_summary_says_whose() -> None:
    from copilot.telemetry.summary import format_summary

    led, _ = ledger()
    led.issue(5, Command(CHRONO, target_tag=7), 100, 10, behavior="auto_chrono")
    led.issue(6, Command(MOVE, (3.0, 4.0)), 100, 10, behavior="low_hp_retreat")
    led.note_errors([ObservedError(5, CHRONO, "NotEnoughEnergy")], 102)
    led.begin_frame(200)
    text = format_summary({"ledger": led.stats.as_dict()})
    assert "never echoed by behavior: low_hp_retreat 1" in text
    assert "refused by the game: NotEnoughEnergy 1 (auto_chrono 1)" in text
