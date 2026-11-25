"""BurnySink, the ledger's one exit to the game (rule 4), against a stand-in BotAI (no SC2):
what each Command becomes in burnysc2, what is not sent, and what flush() sends at the end of
the step (autocast toggles, auto_group's UI actions)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from s2clientprotocol import common_pb2, error_pb2, raw_pb2, ui_pb2
from s2clientprotocol import sc2api_pb2 as sc_pb
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2
from sc2.unit import Unit
from sc2.unit_command import UnitCommand

from copilot.lease.ledger import SAME_ORDER, BurnySink
from copilot.lease.models import Command, GroupAction
from copilot.telemetry.log import MemoryTelemetry

MOVE = AbilityId.MOVE_MOVE.value
ATTACK = AbilityId.ATTACK_ATTACK.value
STOP = AbilityId.STOP_STOP.value
REPAIR_SCV = AbilityId.EFFECT_REPAIR_SCV.value
REPAIR_MULE = AbilityId.EFFECT_REPAIR_MULE.value
MARINE, ZERGLING = UnitTypeId.MARINE.value, UnitTypeId.ZERGLING.value
SCV, MULE = UnitTypeId.SCV.value, UnitTypeId.MULE.value


Results = tuple[error_pb2.ActionResult.ValueType, ...]


class FakeClient:
    """What the sink awaits: toggle_autocast and _execute (one RequestAction)."""

    def __init__(self, results: Results | None = None) -> None:
        self.results = results  # None: every action succeeds
        self.toggles: list[tuple[list[int], AbilityId]] = []
        self.requests: list[sc_pb.RequestAction] = []

    async def toggle_autocast(self, units: list[Unit], ability: AbilityId) -> None:
        self.toggles.append(([u.tag for u in units], ability))

    async def _execute(self, **request: Any) -> sc_pb.Response:
        action = request["action"]
        self.requests.append(action)
        results = self.results or (error_pb2.Success,) * len(action.actions)
        return sc_pb.Response(action=sc_pb.ResponseAction(result=results))


class FakeBot:
    """The part of BotAI the sink touches."""

    def __init__(self, accept: bool = True, results: Results | None = None) -> None:
        self.state = SimpleNamespace(game_loop=100)  # burnysc2's Unit reads it
        self.all_units: list[Unit] = []
        self.game_data = SimpleNamespace(abilities={})
        self.client = FakeClient(results)
        self.telemetry = MemoryTelemetry()
        self.accept = accept  # what BotAI.do answers
        self.done: list[UnitCommand] = []

    def do(self, action: UnitCommand) -> bool:
        self.done.append(action)
        return self.accept

    def add(
        self, tag: int, unit_type: int = MARINE, mine: bool = True, orders: tuple[Any, ...] = ()
    ) -> Unit:
        alliance = raw_pb2.Self if mine else raw_pb2.Enemy  # what burnysc2's is_mine reads
        proto = raw_pb2.Unit(tag=tag, unit_type=unit_type, alliance=alliance, orders=orders)
        unit = Unit(proto, self)  # type: ignore[arg-type]
        self.all_units.append(unit)
        return unit


def sink_for(bot: FakeBot) -> BurnySink:
    return BurnySink(bot)  # type: ignore[arg-type]


def test_a_point_command_becomes_that_unit_command() -> None:
    bot = FakeBot()
    marine = bot.add(1)
    assert sink_for(bot).send(1, Command(MOVE, (31.5, 40.25))) is True
    (sent,) = bot.done
    assert sent.ability == AbilityId.MOVE_MOVE and sent.unit is marine
    assert sent.target == Point2((31.5, 40.25)) and sent.queue is False


def test_a_unit_target_no_target_and_the_queue_flag() -> None:
    bot = FakeBot()
    bot.add(1)
    ling = bot.add(500, ZERGLING, mine=False)
    sink = sink_for(bot)
    assert sink.send(1, Command(ATTACK, target_tag=500, queue=True)) is True
    assert sink.send(1, Command(STOP)) is True
    attack, stop = bot.done
    assert attack.ability == AbilityId.ATTACK_ATTACK and attack.target is ling
    assert attack.queue is True  # shift: after the unit's current orders
    assert stop.ability == AbilityId.STOP_STOP and stop.target is None and stop.queue is False


def test_what_cannot_be_sent_returns_false() -> None:
    bot = FakeBot()
    bot.add(1)
    bot.add(500, ZERGLING, mine=False)
    sink = sink_for(bot)
    assert sink.send(2, Command(MOVE, (1.0, 1.0))) is False  # the unit is gone
    assert sink.send(500, Command(MOVE, (1.0, 1.0))) is False  # not ours
    assert sink.send(1, Command(ATTACK, target_tag=501)) is False  # the target is gone
    assert bot.done == []
    bot.accept = False  # burnysc2 refused it
    assert sink.send(1, Command(MOVE, (1.0, 1.0))) is False
    assert len(bot.done) == 1


def test_the_units_are_read_once_a_frame() -> None:
    bot = FakeBot()
    bot.add(1)
    sink = sink_for(bot)
    assert sink.send(1, Command(STOP)) is True
    bot.add(2)  # appears in the next observation
    assert sink.send(2, Command(STOP)) is False
    sink.begin_frame()
    assert sink.send(2, Command(STOP)) is True


def test_an_order_the_unit_already_has_is_not_sent() -> None:
    """burnysc2's prevent_double_actions would drop it (no echo comes): SAME_ORDER. Queued, it
    is a new order and goes out."""
    point = common_pb2.Point(x=31.5, y=40.25)
    bot = FakeBot()
    bot.add(1, orders=(raw_pb2.UnitOrder(ability_id=MOVE, target_world_space_pos=point),))
    sink = sink_for(bot)
    assert sink.send(1, Command(MOVE, (31.5, 40.25))) == SAME_ORDER
    assert bot.done == []
    assert sink.send(1, Command(MOVE, (31.5, 40.25), queue=True)) is True
    assert sink.send(1, Command(MOVE, (35.0, 40.25))) is True  # another point
    assert [c.queue for c in bot.done] == [True, False]


def test_autocast_toggles_go_out_at_flush_by_ability() -> None:
    bot = FakeBot()
    for tag in (1, 2):
        bot.add(tag, SCV)
    bot.add(3, MULE)
    sink = sink_for(bot)
    for tag in (1, 2):
        assert sink.send(tag, Command.toggle_autocast(REPAIR_SCV)) is True
    assert sink.send(3, Command.toggle_autocast(REPAIR_MULE)) is True
    assert sink.send(9, Command.toggle_autocast(REPAIR_SCV)) is False  # gone
    assert bot.done == [] and bot.client.toggles == []  # not a UnitCommand; nothing yet
    asyncio.run(sink.flush())
    assert bot.client.toggles == [
        ([1, 2], AbilityId.EFFECT_REPAIR_SCV),
        ([3], AbilityId.EFFECT_REPAIR_MULE),
    ]
    asyncio.run(sink.flush())
    assert len(bot.client.toggles) == 2  # sent once


def test_ui_actions_go_out_at_flush_as_one_request() -> None:
    bot = FakeBot()
    sink = sink_for(bot)
    actions = [GroupAction("select_army"), GroupAction("set", 1), GroupAction("recall", 2)]
    assert sink.send_ui(actions[:1]) is True and sink.send_ui(actions[1:]) is True
    assert bot.client.requests == []
    asyncio.run(sink.flush())
    (request,) = bot.client.requests
    army, group_set, recall = (a.action_ui for a in request.actions)
    assert army.HasField("select_army") and not army.select_army.selection_add
    group = ui_pb2.ActionControlGroup
    assert (group_set.control_group.action, group_set.control_group.control_group_index) == (
        group.Set,
        1,
    )
    assert (recall.control_group.action, recall.control_group.control_group_index) == (
        group.Recall,
        2,
    )
    asyncio.run(sink.flush())
    assert len(bot.client.requests) == 1 and sink.ui_errors == 0
    assert bot.telemetry.of("ui_error") == []


def test_a_refused_ui_request_is_counted_and_reported() -> None:
    """Without the feature layer SC2 answers every UI action with Error (deviation 66)."""
    bot = FakeBot(results=(error_pb2.Success, error_pb2.Error))
    sink = sink_for(bot)
    sink.send_ui([GroupAction("set", 1), GroupAction("recall", 1)])
    asyncio.run(sink.flush())
    assert sink.ui_errors == 1
    (event,) = bot.telemetry.of("ui_error")
    assert event["results"] == [error_pb2.Success, error_pb2.Error]
    assert event["actions"] == ["set", "recall"]
    del bot.telemetry  # a bot without telemetry still counts it
    sink.send_ui([GroupAction("select_army")])
    bot.client.results = (error_pb2.Error,)
    asyncio.run(sink.flush())
    assert sink.ui_errors == 2
