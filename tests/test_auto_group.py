"""auto_group (Steven, 2026-11-22): all army in control group 1, new units added; through one UI
request that saves and gives back the human's selection (deviation 66)."""

from __future__ import annotations

import pytest
from fakes import Game, config, snapshot, unit
from pydantic import ValidationError

from copilot.control.auto_group import AutoGroup
from copilot.lease.models import GroupAction
from copilot.runner import FEATURE_LAYER, feature_layer_interface

CFG = config()
SEQUENCE = [
    GroupAction("set", 9),
    GroupAction("select_army"),
    GroupAction("set", 1),
    GroupAction("recall", 9),
]
MINE = (1,)


def marines(*tags: int) -> list:  # type: ignore[type-arg]
    return [unit(t, "MARINE") for t in tags]


def test_a_new_army_unit_puts_the_whole_army_in_group_1() -> None:
    group = AutoGroup(CFG.auto_group)
    actions, record = group.step(snapshot(marines(1, 2), time=10.0, selection=MINE))
    assert actions == SEQUENCE
    assert record == {"army": 2, "new": 2, "group_before": 0, "selected": 1}
    assert group.step(snapshot(marines(1, 2), time=13.0, selection=MINE)) == ([], None)
    actions, record = group.step(snapshot(marines(1, 2, 3), time=16.0, selection=MINE))
    assert actions == SEQUENCE and record is not None and record["new"] == 1


def test_at_most_every_min_interval_new_units_wait() -> None:
    group = AutoGroup(CFG.auto_group)
    group.step(snapshot(marines(1), time=10.0, selection=MINE))
    assert group.step(snapshot(marines(1, 2), time=11.0, selection=MINE))[0] == []  # 1 s later
    assert group.step(snapshot(marines(1, 2), time=12.1, selection=MINE))[0] == SEQUENCE


def test_skipped_while_the_selection_cannot_be_given_back() -> None:
    group = AutoGroup(CFG.auto_group)
    assert group.step(snapshot(marines(1), time=10.0, selection=()))[0] == []
    assert group.step(snapshot(marines(1), time=12.0, selection=(1, 4)))[0] == []  # an enemy
    assert group.skipped == {"nothing selected": 1, "not our unit selected": 1}
    assert group.step(snapshot(marines(1), time=14.0, selection=(1, 1)))[0] == SEQUENCE


def test_workers_and_structures_do_not_count() -> None:
    group = AutoGroup(CFG.auto_group)
    others = [unit(1, "SCV"), unit(2, "MULE"), unit(3, "BARRACKS", is_structure=True)]
    assert group.step(snapshot(others, time=10.0, selection=MINE))[0] == []
    assert group.step(snapshot([*others, unit(5, "SIEGETANK")], time=13.0, selection=MINE))[0]


def test_pipeline_sends_it_once_through_the_ledger_and_logs_it() -> None:
    game = Game()
    game.add(*marines(1, 2))
    game.tick()
    assert game.sink.ui == [SEQUENCE]
    assert game.copilot.ledger.stats.ui_requests == 1
    [event] = game.telemetry.of("auto_group")
    assert event["army"] == 2 and event["new"] == 2
    game.tick()
    assert len(game.sink.ui) == 1


def test_master_switch_and_group_switch_stop_it() -> None:
    game = Game()
    game.hotkeys = ["master"]
    game.add(*marines(1, 2))
    game.tick()
    assert game.sink.ui == []
    game = Game()
    game.chat = ["!group off"]
    game.add(*marines(1, 2))
    game.tick()
    assert game.sink.ui == [] and not game.copilot.auto_group.enabled
    assert game.speaker.lines[-1] == (game.copilot.messages.switched("auto_group", False), True)
    game.chat = ["!group on"]
    game.loop += 60
    game.tick()
    assert game.sink.ui == [SEQUENCE]


def test_feature_layer_is_added_to_the_join_options_only_while_starting() -> None:
    import sc2.client as client_module

    real = client_module.sc_pb.InterfaceOptions
    with feature_layer_interface(True):
        opts = client_module.sc_pb.InterfaceOptions(raw=True)
        assert opts.raw and opts.feature_layer.width == FEATURE_LAYER["width"]
        assert opts.feature_layer.resolution.x == FEATURE_LAYER["screen"]
    assert client_module.sc_pb.InterfaceOptions is real
    with feature_layer_interface(False):
        assert not client_module.sc_pb.InterfaceOptions(raw=True).HasField("feature_layer")


def test_group_and_temp_group_must_differ() -> None:
    with pytest.raises(ValidationError, match="must differ"):
        config({"auto_group": {"group": 9, "temp_group": 9}})


def test_summary_line() -> None:
    from copilot.telemetry.summary import RunStats, format_summary

    extra = {"auto_group": {"done": 12, "skipped_steps": {"nothing selected": 40}}}
    text = format_summary(RunStats().summary(extra))
    assert "auto group: army put in the group 12 times; steps waited (nothing selected 40)" in text


def test_group_on_is_refused_when_the_game_has_no_feature_layer() -> None:
    game = Game(config({"auto_group": {"enabled": False}}))
    game.chat = ["!group on"]
    game.add(*marines(1, 2))
    game.tick()
    assert not game.copilot.auto_group.enabled and game.sink.ui == []
    assert "这局没开自动编队" in game.speaker.lines[-1][0]
