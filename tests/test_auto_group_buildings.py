"""auto_group's production buildings into group 4 (Steven, 2026-11-29; spike S9), and the
ledger sink's SelectionWrap: with raw_affects_selection on, every step's raw commands,
autocast toggles and selecting UI actions go in one request between a save and a give-back of
the human's selection (no SC2)."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any

import pytest
from fakes import Game, config, snapshot, unit
from fakes_bot import SinkBot
from pydantic import ValidationError
from s2clientprotocol import error_pb2
from sc2.ids.ability_id import AbilityId

from copilot.bot import CopilotBot
from copilot.config import LOOPS_PER_SECOND
from copilot.control.auto_group import NOT_SEEN, PAUSE, TAB, WORKER, AutoGroup
from copilot.lease.ledger import NO_UNIT, SELECT_TOGGLE, BurnySink, Restore, restore_for
from copilot.lease.models import Command, GroupAction
from copilot.snapshot import ObservedToggle, UnitView

ON = config({"auto_group": {"buildings": True}})
APPEND4 = GroupAction("append", 4)
MOVE = AbilityId.MOVE_MOVE.value
HEAL = AbilityId.MEDIVACHEAL_HEAL.value
ENEMY = 4  # UnitInfo.player_relative


def building(tag: int, kind: str, done: bool = True) -> UnitView:
    return unit(tag, kind, is_structure=True, build_progress=1.0 if done else 0.5)


def select(*tags: int) -> GroupAction:
    return GroupAction("select", tags=tags)


# ---------------------------------------------------------------- the switch


def test_off_by_default_and_on_only_with_auto_group_and_a_group() -> None:
    cfg = config().auto_group
    assert not cfg.buildings and cfg.buildings_group == 4 and not cfg.wraps_selection
    assert ON.auto_group.wraps_selection
    for change in ({"buildings_group": None}, {"enabled": False}):
        assert not config({"auto_group": {"buildings": True, **change}}).auto_group.wraps_selection
    off = AutoGroup(cfg)
    assert off.buildings(snapshot([building(1, "BARRACKS")], time=5.0)) == ([], None)


@pytest.mark.parametrize("taken", [1, 2, 9])
def test_buildings_group_must_differ_from_the_others(taken: int) -> None:
    with pytest.raises(ValidationError, match="buildings_group must differ"):
        config({"auto_group": {"buildings_group": taken}})


def test_another_group_and_its_label() -> None:
    """The start window's buildings_group (2026-11-29): they go there, labelled with it."""
    cfg = config({"auto_group": {"buildings": True, "buildings_group": 6}}).auto_group
    assert config().auto_group.building_label == "G4" and cfg.building_label == "G6"
    actions, _ = AutoGroup(cfg).buildings(snapshot([building(1, "BARRACKS")], time=5.0))
    assert actions == [select(1), GroupAction("append", 6)]
    fixed = config({"auto_group": {"buildings_label": "PROD"}}).auto_group
    assert fixed.building_label == "PROD"  # no {group}: as it is


def test_the_bot_starts_the_game_with_raw_affects_selection_only_for_buildings() -> None:
    off = CopilotBot(config())
    assert off.raw_affects_selection is False and not off.sink.wraps
    on = CopilotBot(ON)
    assert on.raw_affects_selection is True and on.sink.wrap_group == ON.auto_group.temp_group
    assert on.copilot.auto_group.wrapped is on.sink.wrapped  # the summary reads the sink's


# ---------------------------------------------------------------- which buildings, how


def test_each_type_of_the_three_races_selected_and_appended_once() -> None:
    group = AutoGroup(ON.auto_group)
    own = [
        building(1, "BARRACKS"),
        building(2, "BARRACKS"),
        building(3, "GATEWAY"),
        building(4, "HATCHERY"),
        building(5, "STARPORT", done=False),  # not finished: later
        building(6, "SUPPLYDEPOT"),  # not production
        unit(7, "MARINE"),
        building(8, "ROBOTICSFACILITY"),
        building(9, "LAIR"),
    ]
    actions, record = group.buildings(snapshot(own, time=10.0, selection=(1,), selected=(7,)))
    # one select a type: a raw selection keeps one type (S9 round 3)
    assert actions == [
        *(select(1, 2), APPEND4),
        *(select(3), APPEND4),
        *(select(4), APPEND4),
        *(select(8), APPEND4),
        *(select(9), APPEND4),
    ]
    assert record == {
        "buildings": 6,
        "types": {"BARRACKS": 2, "GATEWAY": 1, "HATCHERY": 1, "ROBOTICSFACILITY": 1, "LAIR": 1},
        "group_before": 0,
        "selected": 1,
        "selected_types": {"MARINE": 1},
        "moment": "first",  # no action of his seen yet
        "waited_s": 0.0,
        "waited_for": [],
    }
    assert set(group.marked) == {1, 2, 3, 4, 8, 9}
    assert group.buildings(snapshot(own, time=11.0)) == ([], None)  # once each
    own[4] = building(5, "STARPORT")
    actions, _ = group.buildings(snapshot(own, time=12.0))
    assert actions == [select(5), APPEND4] and group.buildings_added == 7
    group.buildings(snapshot(own, time=13.5))
    assert set(group.marked) == {5}  # the labels go after buildings_label_s (3 s)


def test_waits_while_someone_elses_unit_is_selected_and_its_tag_is_not_seen() -> None:
    group = AutoGroup(ON.auto_group)
    snap = snapshot([building(1, "BARRACKS")], time=10.0, selection=(ENEMY,))
    assert group.buildings(snap) == ([], None)
    assert group.buildings_due.skipped == {NOT_SEEN: 1} and group.skipped == {}
    actions, record = group.buildings(replace(snap, selected_other=(77,)))
    assert actions == [select(1), APPEND4]
    assert record is not None and record["waited_for"] == [NOT_SEEN]


def test_the_pipeline_sends_them_and_skips_the_select_toggles_echo() -> None:
    game = Game(ON)
    game.add(building(1, "FACTORY"))
    game.tick()
    assert game.sink.ui == [[select(1), APPEND4]]
    [event] = game.telemetry.of("auto_group_buildings")
    assert event["buildings"] == 1 and event["types"] == {"FACTORY": 1}
    game.chat = ["!group off"]  # the grouping stops (the wrap does not: the sink's)
    game.add(building(2, "FACTORY"))
    game.tick()
    assert game.sink.ui == [[select(1), APPEND4]]
    # the select toggle's echo is not one of his autocast toggles (auto_repair listens)
    toggle = ObservedToggle(game.loop, SELECT_TOGGLE, (1,))
    copilot = game.copilot
    copilot.step(snapshot([building(1, "FACTORY")], loop=game.loop, toggles=[toggle]), [])
    assert game.telemetry.of("human_toggle") == []


# ------------------------------------------------- when (2026-12-09, deviation 235)
# The wrap's Recall 9 puts the command card back to its root, as the army update's give-back
# does (deviation 204): the buildings' update waits by the same rules (AutoGroup._busy).

SCV, CC, MARAUDER = 60, 70, 80


def frame(group: AutoGroup, time: float, selected: tuple[int, ...]) -> tuple[list[Any], Any]:
    """One step as the pipeline runs it (the army update first, then the buildings'): an SCV,
    a command center, a marine (7), a marauder and finished barracks 1; `selected`: his."""
    own = [
        building(1, "BARRACKS"),
        building(CC, "COMMANDCENTER"),
        unit(SCV, "SCV"),
        unit(7, "MARINE"),
        unit(MARAUDER, "MARAUDER"),
    ]
    s = snapshot(
        own,
        time=time,
        loop=round(time * LOOPS_PER_SECOND),
        selection=(1,) * len(selected),
        selected=selected,
    )
    group.step(s)
    return group.buildings(s)


def test_the_buildings_wait_while_a_worker_is_selected_then_for_a_pause() -> None:
    group = AutoGroup(ON.auto_group)
    for t in (10.0, 15.0, 20.0):  # he keeps an SCV selected (its build menu may be open)
        assert frame(group, t, (SCV,)) == ([], None)
    assert frame(group, 21.0, (CC,)) == ([], None)  # he just selected the CC: a hotkey may come
    assert frame(group, 23.9, (CC,)) == ([], None)
    actions, record = frame(group, 24.1, (CC,))  # 3 s with nothing more of his
    assert actions == [select(1), APPEND4]
    assert record["waited_for"] == [PAUSE, WORKER] and record["waited_s"] == 14.1
    assert record["moment"] == "quiet" and record["selected_types"] == {"COMMANDCENTER": 1}
    assert group.buildings_due.skipped == {WORKER: 3, PAUSE: 2}
    assert group.buildings_due.waited == {WORKER: 1, PAUSE: 1}


def test_the_buildings_wait_while_more_than_one_unit_type_is_selected() -> None:
    """His Tab subgroup (deviation 236): marines and a marauder selected, nothing; the marine
    alone (one subgroup), it goes."""
    on = config({"auto_group": {"buildings": True, "quiet_s": 0}}).auto_group
    group = AutoGroup(on)
    assert frame(group, 10.0, (7, MARAUDER)) == ([], None)
    assert group.buildings_due.skipped == {TAB: 1}
    actions, record = frame(group, 11.0, (7,))
    assert actions == [select(1), APPEND4] and record["waited_for"] == [TAB]
    off = config({"auto_group": {"buildings": True, "quiet_s": 0, "wait_while_mixed": False}})
    assert frame(AutoGroup(off.auto_group), 10.0, (7, MARAUDER))[0] == [select(1), APPEND4]


def test_the_buildings_go_right_after_his_command() -> None:
    group = AutoGroup(ON.auto_group)
    assert frame(group, 10.0, (7,))[0]  # barracks 1, at the first step (nothing of his yet)
    assert frame(group, 11.0, (CC,)) == ([], None)  # he selects the CC
    group.note_human(round(11.4 * LOOPS_PER_SECOND))  # and his command (a lift, a rally) lands
    own = [building(1, "BARRACKS"), building(2, "FACTORY"), building(CC, "COMMANDCENTER")]
    s = snapshot(
        own, time=11.5, loop=round(11.5 * LOOPS_PER_SECOND), selection=(1,), selected=(CC,)
    )
    group.step(s)
    actions, record = group.buildings(s)
    assert actions == [select(2), APPEND4] and record["moment"] == "after_command"


def test_the_summary_line_says_which_building_updates_waited() -> None:
    from copilot.telemetry.summary import RunStats, format_summary

    extra = {
        "auto_group": {
            "buildings_added": 5,
            "buildings_waited_updates": {WORKER: 2, TAB: 1},
            "wrapped": {"saved": 40},
        }
    }
    text = format_summary(RunStats().summary(extra))
    assert (
        "auto group: 5 production buildings put in their group (updates that waited: mixed "
        "selection 1, worker selected 2); 40 requests gave your selection back (saved 40)"
    ) in text


# ---------------------------------------------------------------- restore_for


def test_how_the_snapshot_says_to_give_the_selection_back() -> None:
    assert restore_for((), ()) == Restore("clear")
    assert restore_for((1, 1), ()) == Restore("saved")
    assert restore_for((ENEMY,), (77,)) == Restore("units", (77,))
    assert restore_for((ENEMY,), ()) == Restore("clear")  # its tag unseen


# ---------------------------------------------------------------- the sink's wrap


def describe(action: Any) -> str:
    if action.HasField("action_ui"):
        ui = action.action_ui
        if ui.HasField("select_army"):
            return "army"
        names = {1: "recall", 2: "set", 3: "append", 4: "set_steal"}  # ActionControlGroup
        return f"{names[ui.control_group.action]}{ui.control_group.control_group_index}"
    raw = action.action_raw
    if raw.HasField("toggle_autocast"):
        t = raw.toggle_autocast
        return f"toggle{t.ability_id}:{','.join(str(x) for x in t.unit_tags)}"
    return (
        f"raw{raw.unit_command.ability_id}:{','.join(str(x) for x in raw.unit_command.unit_tags)}"
    )


def wrap_sink(results: tuple[error_pb2.ActionResult.ValueType, ...] | None = None) -> Any:
    bot = SinkBot(results=results)
    bot.actions = []  # type: ignore[attr-defined]  # BotAI's queue: flush looks at it
    sink = BurnySink(bot, wrap_group=9)  # type: ignore[arg-type]
    bot.add(1)
    bot.add(2)
    return bot, sink


def queue(sink: BurnySink, bot: Any) -> None:
    """A move for 1, an autocast toggle for 2, auto_group's army update and a building."""
    sink.begin_frame(Restore("saved"))
    sink.send(1, Command(MOVE, target_point=(10.0, 10.0)))
    sink.send(2, Command.toggle_autocast(HEAL))
    army = [GroupAction("set", 9), GroupAction("select_army"), GroupAction("set", 2)]
    sink.send_ui([*army, GroupAction("recall", 9)])
    sink.send_ui([select(5, 6), APPEND4])


def test_one_request_the_army_update_first_then_the_wrap() -> None:
    bot, sink = wrap_sink()
    queue(sink, bot)
    raws, results = asyncio.run(sink.send_wrapped(bot.done))
    (request,) = bot.client.requests
    assert [describe(a) for a in request.actions] == [
        *("set9", "army", "set2", "recall9"),  # gives the selection back itself
        "set9",  # save
        f"raw{MOVE}:1",
        f"toggle{HEAL}:2",
        f"toggle{SELECT_TOGGLE}:5,6",  # select the buildings
        "append4",
        "recall9",  # give it back
    ]
    assert len(raws) == 1 and results == [error_pb2.Success]
    assert sink.wrapped == {"saved": 1} and sink.ui_errors == 0


@pytest.mark.parametrize(
    ("restore", "last"),
    [
        (Restore("clear"), f"toggle{SELECT_TOGGLE}:{NO_UNIT}"),
        (Restore("units", (77,)), f"toggle{SELECT_TOGGLE}:77"),
    ],
)
def test_nothing_or_someone_elses_unit_comes_back_by_a_select_toggle(
    restore: Restore, last: str
) -> None:
    bot, sink = wrap_sink()
    sink.begin_frame(restore)
    sink.send(1, Command(MOVE, target_point=(10.0, 10.0)))
    asyncio.run(sink.send_wrapped(bot.done))
    (request,) = bot.client.requests
    assert [describe(a) for a in request.actions] == [f"raw{MOVE}:1", last]
    assert sink.wrapped == {restore.kind: 1}


def test_no_save_without_anything_that_selects_and_no_request_for_nothing() -> None:
    bot, sink = wrap_sink()
    sink.send_ui([GroupAction("select_army"), GroupAction("set", 2)])
    asyncio.run(sink.send_wrapped([]))
    (request,) = bot.client.requests
    assert [describe(a) for a in request.actions] == ["army", "set2"]
    assert asyncio.run(sink.send_wrapped([])) == ([], [])
    assert len(bot.client.requests) == 1 and sink.wrapped == {}


def test_the_raw_results_are_the_raw_commands_and_ui_errors_count_only_ui_actions() -> None:
    # set9, move (refused), select toggle, append (refused), recall9
    results = (
        error_pb2.Success,
        error_pb2.Error,
        error_pb2.Success,
        error_pb2.Error,
        error_pb2.Success,
    )
    bot, sink = wrap_sink(results)
    sink.send(1, Command(MOVE, target_point=(10.0, 10.0)))
    sink.send_ui([select(5), APPEND4])
    raws, codes = asyncio.run(sink.send_wrapped(bot.done))
    assert len(raws) == 1 and codes == [error_pb2.Error]
    assert sink.ui_errors == 1
    [event] = bot.telemetry.of("ui_error")
    assert event["actions"] == ["save", "append", "restore"]


def test_flush_leaves_it_to_do_actions_when_raw_commands_are_queued() -> None:
    bot, sink = wrap_sink()
    queue(sink, bot)
    bot.actions.append(object())  # burnysc2's queue holds a command: _do_actions sends all
    asyncio.run(sink.flush())
    assert bot.client.requests == [] and bot.client.toggles == []
    bot.actions.clear()
    asyncio.run(sink.flush())  # none: flush sends the toggles and UI actions, wrapped
    (request,) = bot.client.requests
    assert describe(request.actions[-1]) == "recall9" and bot.client.toggles == []
