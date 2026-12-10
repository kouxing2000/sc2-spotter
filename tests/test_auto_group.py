"""auto_group (Steven, 2026-11-25): new army into control group 2, and group 2 never holds what
is in group 1 (his); through one UI request that saves and gives back the human's selection
(deviation 66; copilot/control/auto_group.py). When (2026-12-06, deviation 204): not while a
worker is selected, and at a pause in his actions (the tests at the end).

The tests of what is sent and how the selection comes back run with the pause rule off (`CFG`):
there his selection changes from one step to the next, which is the middle of something for it."""

from __future__ import annotations

import pytest
from fakes import Game, config, snapshot, unit
from pydantic import ValidationError

from copilot.compat import FEATURE_LAYER, feature_layer_interface
from copilot.config import LOOPS_PER_SECOND, AutoGroupConfig, load_config
from copilot.control.auto_group import MIXED, PAUSE, TAB, WORKER, AutoGroup
from copilot.lease.models import MOVE_MOVE, GroupAction
from copilot.snapshot import Snapshot

CFG = config({"auto_group": {"quiet_s": 0}})  # the plan alone (the pause rule: at the end)
SAVE = GroupAction("set", 9)
ARMY = GroupAction("select_army")
SET2 = GroupAction("set", 2)
BACK = GroupAction("recall", 9)
STEAL = [GroupAction("recall", 1), GroupAction("steal", 1)]
PLAIN = [SAVE, ARMY, SET2, BACK]  # group 1 empty: nothing to take out
SAVED = [SAVE, ARMY, SET2, *STEAL, BACK]
BY_F2 = [ARMY, SET2, *STEAL, ARMY]
MINE = (1,)
RAX = 50  # a barracks: what he has selected most (95 of his 585 commands trained a marine)
SCV = 60


def marines(*tags: int) -> list:  # type: ignore[type-arg]
    return [unit(t, "MARINE") for t in tags]


def snap(
    *tags: int, time: float, selected: tuple[int, ...] = (RAX,), g1: int = 0, g2: int = 0
) -> Snapshot:
    """Marines `tags`, a barracks and an SCV; `selected`: his selection; g1, g2: the groups'
    counts. The game loop goes with the time."""
    groups = {k: v for k, v in ((1, g1), (2, g2)) if v}
    return snapshot(
        [*marines(*tags), unit(RAX, "BARRACKS", is_structure=True), unit(SCV, "SCV")],
        time=time,
        loop=round(time * LOOPS_PER_SECOND),
        selection=(1,) * len(selected) or (),
        selected=selected,
        ui_groups=groups,
        ui_group_leaders={1: "MARINE"} if g1 else {},
    )


def test_new_army_goes_into_group_2_and_nothing_is_stolen_while_group_1_is_empty() -> None:
    group = AutoGroup(CFG.auto_group)
    actions, record = group.step(snap(1, 2, time=10.0))
    assert actions == PLAIN
    assert record == {
        "army": 2,
        "new": 2,
        "group_before": 0,
        "excluded": 0,
        "steal": False,
        "restore": "saved",
        "selected": 1,
        "selected_types": {"BARRACKS": 1},
        "moment": "any",  # the pause rule off (CFG)
        "waited_s": 0.0,
        "waited_for": [],
    }
    assert group.step(snap(1, 2, time=13.0)) == ([], None)
    actions, record = group.step(snap(1, 2, 3, time=16.0))
    assert actions == PLAIN and record is not None and record["new"] == 1


def test_group_1_units_are_taken_out_of_group_2() -> None:
    group = AutoGroup(CFG.auto_group)
    assert group.step(snap(1, 2, 3, time=10.0))[0] == PLAIN
    assert group.step(snap(1, 2, 3, time=12.5, g2=3)) == ([], None)  # nothing changed
    # he puts 1 and 2 in group 1 by hand: the group changed, so group 2 is set again
    actions, record = group.step(snap(1, 2, 3, time=13.0, g1=2, g2=3))
    assert actions == SAVED and record is not None and record["steal"] is True
    assert group.steals == 1


def test_how_the_selection_is_given_back() -> None:
    def plan(selected: tuple[int, ...], g1: int = 2, g2: int = 1) -> list[GroupAction]:
        group = AutoGroup(CFG.auto_group)
        group.step(snap(1, 2, 3, time=10.0))  # 1, 2, 3 grouped once
        return group.step(snap(1, 2, 3, 4, time=13.0, selected=selected, g1=g1, g2=g2))[0]

    assert plan((RAX,)) == SAVED  # no army selected (a barracks): none of group 1 in it
    assert plan((1, 2)) == SAVED  # as many as group 1 (he pressed 1)
    assert plan((3,)) == SAVED  # as many as group 2 (he pressed 2)
    assert plan((1, 2, 3)) == BY_F2  # every unit of the last update (F2; 4 is new)
    assert plan((1, 2, 3, 4)) == BY_F2
    assert plan((2, 3, 4), g1=2, g2=5) == []  # may mix group 1 with others: wait


def test_a_mixed_selection_waits_until_it_changes() -> None:
    group = AutoGroup(CFG.auto_group)
    group.step(snap(1, 2, 3, time=10.0))
    mixed = (2, 3, 4)
    assert group.step(snap(1, 2, 3, 4, time=13.0, selected=mixed, g1=2, g2=5)) == ([], None)
    assert group.step(snap(1, 2, 3, 4, time=14.0, selected=mixed, g1=2, g2=5)) == ([], None)
    assert group.skipped == {MIXED: 2}
    assert group.step(snap(1, 2, 3, 4, time=15.0, g1=2, g2=5))[0] == SAVED  # the barracks again


def test_a_selected_worker_of_the_kind_group_1_leads_is_not_taken_as_safe() -> None:
    # (with the worker rule off: on, a selected SCV waits anyway)
    off = {"quiet_s": 0, "wait_while_selected": []}
    group = AutoGroup(config({"auto_group": off}).auto_group)
    group.step(snap(1, 2, time=10.0))
    s = snapshot(
        [*marines(1, 2, 3), unit(SCV, "SCV"), unit(51, "SCV"), unit(52, "SCV")],
        time=13.0,
        selection=(1, 1, 1),
        selected=(SCV, 51, 52),
        ui_groups={1: 2, 2: 5},
        ui_group_leaders={1: "SCV"},  # he put SCVs in group 1
    )
    assert group.step(s) == ([], None) and group.skipped == {MIXED: 1}


def test_off_when_exclude_group_is_null() -> None:
    group = AutoGroup(config({"auto_group": {"exclude_group": None, "quiet_s": 0}}).auto_group)
    assert group.step(snap(1, 2, time=10.0, g1=2))[0] == PLAIN
    assert group.step(snap(1, 2, 3, time=13.0, selected=(1, 3), g1=2))[0] == PLAIN


def test_the_next_step_checks_the_selection_came_back() -> None:
    group = AutoGroup(CFG.auto_group)
    group.step(snap(1, 2, time=10.0))
    group.step(snap(1, 2, time=10.5))
    assert (group.selection_kept, group.selection_changed, group.outcome) == (1, 0, None)
    group.step(snap(1, 2, 3, time=13.0, g1=1))
    group.step(snap(1, 2, 3, time=13.5, selected=(1,)))  # the barracks lost, a marine added
    assert group.selection_changed == 1
    assert group.outcome == {"selection_changed": True, "lost": 1, "added": 1}


def test_at_most_every_min_interval_new_units_wait() -> None:
    group = AutoGroup(CFG.auto_group)
    group.step(snap(1, time=10.0))
    assert group.step(snap(1, 2, time=11.0))[0] == []  # 1 s later
    assert group.step(snap(1, 2, time=12.1))[0] == PLAIN


def test_skipped_while_the_selection_cannot_be_given_back() -> None:
    group = AutoGroup(CFG.auto_group)
    marine = marines(1)
    assert group.step(snapshot(marine, time=10.0, selection=()))[0] == []
    assert group.step(snapshot(marine, time=12.0, selection=(1, 4)))[0] == []  # an enemy
    assert group.skipped == {"nothing selected": 1, "not our unit selected": 1}
    assert group.step(snapshot(marine, time=14.0, selection=(1, 1)))[0] == PLAIN


def test_workers_and_structures_do_not_count() -> None:
    group = AutoGroup(CFG.auto_group)
    others = [unit(1, "SCV"), unit(2, "MULE"), unit(3, "BARRACKS", is_structure=True)]
    assert group.step(snapshot(others, time=10.0, selection=MINE))[0] == []
    assert group.step(snapshot([*others, unit(5, "SIEGETANK")], time=13.0, selection=MINE))[0]


def test_pipeline_sends_it_once_through_the_ledger_and_logs_it() -> None:
    game = Game()
    game.add(*marines(1, 2))
    game.tick()
    assert game.sink.ui == [PLAIN]
    assert game.copilot.ledger.stats.ui_requests == 1
    [event] = game.telemetry.of("auto_group")
    assert event["army"] == 2 and event["new"] == 2 and event["steal"] is False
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
    assert game.sink.ui == [PLAIN]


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


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"group": 9, "temp_group": 9}, "group and temp_group must differ"),
        ({"exclude_group": 2}, "exclude_group must differ"),
        ({"exclude_group": 9}, "exclude_group must differ"),
    ],
)
def test_the_groups_must_differ(change: dict[str, int], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        config({"auto_group": change})


def test_the_defaults_are_his() -> None:
    cfg = CFG.auto_group
    assert (cfg.group, cfg.exclude_group, cfg.temp_group) == (2, 1, 9)
    assert config({"auto_group": {"exclude_group": 0}}).auto_group.exclude_group == 0  # the 0 key


def test_summary_line() -> None:
    from copilot.telemetry.summary import RunStats, format_summary

    extra = {
        "auto_group": {
            "done": 12,
            "skipped_steps": {"nothing selected": 40},
            "selection_changed": 2,
        }
    }
    text = format_summary(RunStats().summary(extra))
    assert (
        "auto group: army put in the group 12 times; steps waited (nothing selected 40); "
        "your selection changed 2 times"
    ) in text


def test_group_on_is_refused_when_the_game_has_no_feature_layer() -> None:
    game = Game(config({"auto_group": {"enabled": False}}))
    game.chat = ["!group on"]
    game.add(*marines(1, 2))
    game.tick()
    assert not game.copilot.auto_group.enabled and game.sink.ui == []
    assert "这局没开自动编队" in game.speaker.lines[-1][0]


MERGED = [ARMY, SET2, *STEAL]  # Shift+1: no save, no give-back; group 1 stays selected


def test_group_2_merged_into_group_1_leaves_group_2_at_once() -> None:
    """Steven, 2026-11-26: "如果我把 group 2 的兵合到 group 1 里面，能不能自动从 group 2 里面把
    所有在 group 1 里面的兵都去掉？" Whole (2, then Shift+1) or a part of it."""  # noqa: RUF002
    group = AutoGroup(CFG.auto_group)
    group.step(snap(1, 2, 3, 4, 5, 6, time=10.0))
    assert group.step(snap(1, 2, 3, 4, 5, 6, time=13.0, g1=2, g2=6))[0] == SAVED  # 1, 2 in 1
    group.step(snap(1, 2, 3, 4, 5, 6, time=13.1, g1=2, g2=4))  # the barracks came back: kept
    # he presses 2 (3-6) and Shift+1: group 1 grew by the selection's 4
    whole = snap(1, 2, 3, 4, 5, 6, time=16.0, selected=(3, 4, 5, 6), g1=6, g2=4)
    actions, record = group.step(whole)
    assert actions == MERGED and record is not None and record["restore"] == "excluded"
    assert group.merges == 1
    # the next step: group 1 selected (all six): the selection counts as given back
    group.step(snap(1, 2, 3, 4, 5, 6, time=16.1, selected=(1, 2, 3, 4, 5, 6), g1=6))
    assert group.selection_kept == 3 and group.selection_changed == 0
    # a part: 7, 8, 9 come into group 2; he selects 7 and 8 of them and appends
    group.step(snap(1, 2, 3, 4, 5, 6, 7, 8, 9, time=19.0, g1=6, g2=3))
    part = snap(1, 2, 3, 4, 5, 6, 7, 8, 9, time=22.0, selected=(7, 8), g1=8, g2=3)
    assert group.step(part)[0] == MERGED  # not "wait until he selects something else"
    assert group.merges == 2


def test_after_a_merge_of_the_whole_army_group_1_stays_selected_without_the_new_units() -> None:
    group = AutoGroup(CFG.auto_group)
    group.step(snap(1, 2, 3, 4, time=10.0))
    group.step(snap(1, 2, 3, 4, time=13.0, g1=2, g2=4))  # 1, 2 in group 1
    whole = snap(1, 2, 3, 4, time=16.0, selected=(3, 4), g1=4, g2=2)
    assert group.step(whole)[0] == MERGED  # group 1 is the whole army now, and selected
    # a new marine: group 1 (all four) is selected; it stays so, 5 is not added (not F2)
    assert group.step(snap(1, 2, 3, 4, 5, time=19.0, selected=(1, 2, 3, 4), g1=4))[0] == SAVED


def test_a_new_group_1_by_ctrl_1_is_no_merge() -> None:
    group = AutoGroup(CFG.auto_group)
    group.step(snap(1, 2, 3, time=10.0))
    # Ctrl+1 on 1, 2 (they stay selected): group 1 is the selection, as before
    assert group.step(snap(1, 2, 3, time=13.0, selected=(1, 2), g1=2, g2=3))[0] == SAVED
    assert group.merges == 0


# ---------------------------------------------------------------- when (2026-12-06, deviation 204)
# Steven: "我选了scv，还在看要选哪个建筑造的时候，那个菜单就已经没了"  # noqa: RUF003
# (giving his selection back puts the command card back to its root)

WHEN = config().auto_group  # the defaults: workers wait, and the pause rule
NO_PAUSE = config({"auto_group": {"quiet_s": 0}}).auto_group


def loop_at(time: float) -> int:
    return round(time * LOOPS_PER_SECOND)


def started(cfg: AutoGroupConfig = WHEN) -> AutoGroup:
    """Marine 1 grouped at 10 s with the barracks selected (his first update: no action of his
    seen yet)."""
    group = AutoGroup(cfg)
    actions, record = group.step(snap(1, time=10.0))
    assert actions == PLAIN and record is not None and record["moment"] in ("first", "any")
    group.step(snap(1, time=10.1))  # the update's outcome, and his selection seen again
    return group


def test_no_update_while_a_worker_is_selected_and_one_once_the_selection_changes() -> None:
    group = started(NO_PAUSE)
    for t in (12.5, 13.0, 20.0, 40.0):  # a marine comes; he keeps an SCV selected
        assert group.step(snap(1, 2, time=t, selected=(SCV,))) == ([], None)
    assert group.skipped == {WORKER: 4} and group.waited == {}
    actions, record = group.step(snap(1, 2, time=41.0))  # the barracks: it goes
    assert actions == PLAIN and record is not None
    assert record["waited_for"] == [WORKER] and record["waited_s"] == 28.5
    assert record["selected_types"] == {"BARRACKS": 1}
    assert group.waited == {WORKER: 1}


def test_with_the_pause_rule_the_new_selection_then_waits_for_a_pause() -> None:
    group = started()
    assert group.step(snap(1, 2, time=12.5, selected=(SCV,))) == ([], None)
    assert group.step(snap(1, 2, time=13.0)) == ([], None)  # the barracks: he just selected it
    actions, record = group.step(snap(1, 2, time=16.1))  # 3 s with nothing more of his
    assert actions == PLAIN and record is not None and record["moment"] == "quiet"
    assert record["waited_for"] == [PAUSE, WORKER]
    assert group.skipped == {WORKER: 1, PAUSE: 1}


def test_every_worker_that_builds_waits_and_the_mule_does_not() -> None:
    for kind, waits in (("SCV", True), ("PROBE", True), ("DRONE", True), ("MULE", False)):
        group = started(NO_PAUSE)
        s = snapshot(
            [*marines(1, 2), unit(70, kind)],
            time=12.5,
            loop=loop_at(12.5),
            selection=MINE,
            selected=(70,),
        )
        assert (group.step(s)[0] == []) is waits, kind
    # a box of marines and an SCV: a worker selected too
    group = started(NO_PAUSE)
    assert group.step(snap(1, 2, time=12.5, selected=(1, SCV))) == ([], None)
    assert group.skipped == {WORKER: 1}


def test_wait_while_selected_empty_is_the_old_way() -> None:
    off = config({"auto_group": {"quiet_s": 0, "wait_while_selected": []}}).auto_group
    group = started(off)
    assert group.step(snap(1, 2, time=12.5, selected=(SCV,)))[0] == PLAIN


def test_a_new_selection_waits_for_his_command_and_goes_right_after_it() -> None:
    group = started()
    # he selects marine 1 (a hotkey may follow: A, a cursor) as marine 2 comes
    assert group.step(snap(1, 2, time=12.5, selected=(1,))) == ([], None)
    assert group.step(snap(1, 2, time=12.6, selected=(1,))) == ([], None)
    assert group.skipped == {PAUSE: 2}
    group.note_human(loop_at(12.65))  # his command lands: that action is done
    actions, record = group.step(snap(1, 2, time=12.7, selected=(1,)))
    assert actions and record is not None
    assert record["moment"] == "after_command" and record["waited_for"] == [PAUSE]
    assert group.waited == {PAUSE: 1}


def test_right_after_means_within_after_command_s() -> None:
    group = started()
    group.step(snap(1, time=11.0, selected=(1,)))  # he selects marine 1
    group.note_human(loop_at(11.5))  # and commands it
    # marine 2 comes 0.7 s after the command (after_command_s 0.5): a hotkey may follow
    assert group.step(snap(1, 2, time=12.2, selected=(1,))) == ([], None)
    assert group.skipped == {PAUSE: 1}
    # nothing more of his: quiet_s (3) after the command it goes
    assert group.step(snap(1, 2, time=14.4, selected=(1,)))[0] == []
    actions, record = group.step(snap(1, 2, time=14.6, selected=(1,)))
    assert actions and record is not None and record["moment"] == "quiet"


def test_after_quiet_s_with_no_action_of_his_it_goes() -> None:
    group = started()
    assert group.step(snap(1, 2, time=12.5, selected=(1,))) == ([], None)  # he selects
    assert group.step(snap(1, 2, time=15.4, selected=(1,))) == ([], None)  # 2.9 s
    actions, record = group.step(snap(1, 2, time=15.6, selected=(1,)))  # 3.1 s
    assert actions and record is not None and record["moment"] == "quiet"
    assert record["waited_s"] == 3.1 and record["waited_for"] == [PAUSE]


def test_a_queued_command_is_not_the_end_of_his_action() -> None:
    group = started()
    group.step(snap(1, time=11.0, selected=(1,)))
    group.note_human(loop_at(11.9), queued=True)  # Shift: a waypoint, more may follow
    assert group.step(snap(1, 2, time=12.0, selected=(1,))) == ([], None)
    group.note_human(loop_at(12.1))  # the last one without Shift: done
    assert group.step(snap(1, 2, time=12.2, selected=(1,)))[0]


def test_a_selection_and_a_command_in_one_step_is_a_command() -> None:
    group = started()
    group.step(snap(1, time=11.0))
    group.note_human(loop_at(12.45))  # he clicked marine 1 and right-clicked, in one step
    actions, record = group.step(snap(1, 2, time=12.5, selected=(1,)))
    assert actions and record is not None and record["moment"] == "after_command"


def test_deaths_and_the_update_itself_are_no_action_of_his() -> None:
    group = started()
    group.step(snap(1, 2, 3, time=10.2, selected=(1, 2)))  # he selects 1 and 2 (an action)
    activity = group.activity
    group.step(snap(1, 3, time=11.0, selected=(1,)))  # 2 died: no action of his
    assert group.activity == activity
    # he presses F2 at 14 s, his command lands, a marine comes: the update selects the army
    # again (restore "army", marine 4 with them); the next step's selection is the update's
    group.step(snap(1, 3, time=14.0, selected=(1, 3), g1=1, g2=2))
    group.note_human(loop_at(14.05))
    actions, record = group.step(snap(1, 3, 4, time=14.1, selected=(1, 3), g1=1, g2=2))
    assert actions and record is not None and record["restore"] == "army"
    activity = group.activity
    group.step(snap(1, 3, 4, time=14.2, selected=(1, 3, 4), g1=1, g2=2))
    assert group.activity == activity


def test_his_command_through_the_pipeline_is_his_action() -> None:
    game = Game()
    game.add(*marines(1, 2))
    game.tick()
    assert len(game.sink.ui) == 1
    game.human_command(MOVE_MOVE, [1], (60.0, 60.0))
    game.tick()
    assert game.copilot.auto_group.activity == (game.loop - game.step_loops - 1, "command")
    [event] = game.telemetry.of("auto_group")
    assert event["moment"] == "first" and event["waited_for"] == []


def test_the_pause_rule_off_updates_at_any_step() -> None:
    group = started(NO_PAUSE)
    actions, record = group.step(snap(1, 2, time=12.5, selected=(1,)))
    assert actions and record is not None and record["moment"] == "any"


def test_the_when_defaults_are_the_yaml_s() -> None:
    yaml = load_config().auto_group
    for cfg in (yaml, AutoGroupConfig()):
        assert cfg.wait_while_selected == ("SCV", "PROBE", "DRONE")
        assert (cfg.quiet_s, cfg.after_command_s, cfg.min_interval_s) == (3.0, 0.5, 2.0)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"wait_while_selected": ["SCVV"]}, "SCVV"),
        ({"wait_while_selected": ["SCV", "SCV"]}, "names a type twice"),
        ({"quiet_s": 1.0, "after_command_s": 1.0}, "after_command_s must be shorter"),
        ({"quiet_s": -1.0}, "greater than or equal"),
    ],
)
def test_the_when_settings_are_checked(change: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        config({"auto_group": change})
    config({"auto_group": {"quiet_s": 0, "after_command_s": 2.0}})  # no pause rule: any


# ------------------------------------------------- his Tab subgroup (2026-12-09, deviation 236)
# Giving his selection back puts the Tab subgroup back to the first; the API neither shows nor
# sets it, so no update while his selection holds more than one unit type.

MARAUDER = 80


def mixed_snap(time: float, selected: tuple[int, ...], g1: int = 0) -> Snapshot:
    """Marines 1-3, a marauder, the barracks; `selected`: his."""
    return snapshot(
        [*marines(1, 2, 3), unit(MARAUDER, "MARAUDER"), unit(RAX, "BARRACKS", is_structure=True)],
        time=time,
        loop=loop_at(time),
        selection=(1,) * len(selected),
        selected=selected,
        ui_groups={1: g1} if g1 else {},
        ui_group_leaders={1: "MARINE"} if g1 else {},
    )


def test_no_update_while_more_than_one_unit_type_is_selected() -> None:
    group = AutoGroup(NO_PAUSE)
    for t in (10.0, 13.0, 30.0):  # marines and the marauder (he may have pressed Tab)
        assert group.step(mixed_snap(t, (1, 2, MARAUDER))) == ([], None)
    # F2 the same: every unit of the army, of two types
    assert group.step(mixed_snap(31.0, (1, 2, 3, MARAUDER))) == ([], None)
    assert group.skipped == {TAB: 4}
    actions, record = group.step(mixed_snap(32.0, (1, 2)))  # marines only: one subgroup
    assert actions == PLAIN and record is not None
    assert record["waited_for"] == [TAB] and record["selected_types"] == {"MARINE": 2}
    assert group.waited == {TAB: 1}


def test_one_type_or_a_building_is_no_mixed_selection_and_the_worker_comes_first() -> None:
    group = AutoGroup(NO_PAUSE)
    assert group.step(mixed_snap(10.0, (MARAUDER,)))[0] == PLAIN  # one marauder
    group = AutoGroup(NO_PAUSE)
    assert group.step(mixed_snap(10.0, (RAX,)))[0] == PLAIN
    group = AutoGroup(NO_PAUSE)  # an SCV with a marine: the worker's reason, not the Tab's
    assert group.step(snap(1, 2, time=10.0, selected=(1, SCV))) == ([], None)
    assert group.skipped == {WORKER: 1}


def test_wait_while_mixed_off_is_the_old_way() -> None:
    off = config({"auto_group": {"quiet_s": 0, "wait_while_mixed": False}}).auto_group
    group = AutoGroup(off)
    assert group.step(mixed_snap(10.0, (1, 2, 3, MARAUDER)))[0] == PLAIN
    # the switch a scenario turns (scenarios/group.py): read each step
    group = AutoGroup(NO_PAUSE)
    group.wait_mixed = False
    assert group.step(mixed_snap(10.0, (1, 2, 3, MARAUDER)))[0] == PLAIN


def test_the_mixed_default_is_on_in_the_yaml_too() -> None:
    assert load_config().auto_group.wait_while_mixed is True
    assert AutoGroupConfig().wait_while_mixed is True


def test_summary_line_says_which_updates_waited() -> None:
    from copilot.telemetry.summary import RunStats, format_summary

    extra = {
        "auto_group": {
            "done": 9,
            "skipped_steps": {WORKER: 40, PAUSE: 12},
            "waited_updates": {WORKER: 2, PAUSE: 5},
        }
    }
    text = format_summary(RunStats().summary(extra))
    assert (
        "auto group: army put in the group 9 times; updates that waited (waiting for a pause 5, "
        "worker selected 2); steps waited (waiting for a pause 12, worker selected 40)"
    ) in text
