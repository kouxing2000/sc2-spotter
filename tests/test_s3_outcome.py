"""S3's suggested outcome from per-window counts (the logic behind the G0 a/b/c call)."""

from __future__ import annotations

from spikes.s3_actions import COMMAND_WINDOWS, OUTCOME_A, OUTCOME_B, OUTCOME_C, suggest_outcome

TAGGED = {"actions": 2, "raw_unit_commands": 1, "raw_unit_commands_with_tags": 1}
UNTAGGED = {"actions": 1, "raw_unit_commands": 1, "raw_unit_commands_without_tags": 1}
MIXED = {
    "actions": 2,
    "raw_unit_commands": 2,
    "raw_unit_commands_with_tags": 1,
    "raw_unit_commands_without_tags": 1,
}
UI_ONLY = {"actions": 1, "kind:action_ui": 1}


def test_no_unit_commands_is_c_even_with_ui_actions() -> None:
    per_window = {"quiet": {"actions": 3}, "h_group": UI_ONLY, "h_move_one": UI_ONLY}
    result = suggest_outcome(per_window)
    assert result["suggested_outcome"] == OUTCOME_C
    assert result["command_windows_without_unit_commands"] == COMMAND_WINDOWS
    assert result["command_windows_with_other_actions_only"] == ["h_move_one", "h_group"]


def test_tagged_commands_everywhere_is_a() -> None:
    result = suggest_outcome({w: TAGGED for w in COMMAND_WINDOWS})
    assert result["suggested_outcome"] == OUTCOME_A
    assert result["command_windows_without_unit_commands"] == []


def test_one_untagged_command_makes_it_b() -> None:
    per_window = {w: TAGGED for w in COMMAND_WINDOWS}
    per_window["h_stop"] = UNTAGGED
    result = suggest_outcome(per_window)
    assert result["suggested_outcome"] == OUTCOME_B
    assert result["command_windows_with_untagged_commands"] == ["h_stop"]


def test_tagged_and_untagged_in_one_window_is_b() -> None:
    per_window = {w: TAGGED for w in COMMAND_WINDOWS}
    per_window["h_stop"] = MIXED
    assert suggest_outcome(per_window)["suggested_outcome"] == OUTCOME_B


def test_a_window_without_unit_commands_is_named() -> None:
    per_window = {w: TAGGED for w in COMMAND_WINDOWS}
    per_window["h_queue"] = UI_ONLY
    result = suggest_outcome(per_window)
    assert result["suggested_outcome"].startswith(OUTCOME_A)
    assert "h_queue" in result["suggested_outcome"]
    assert result["command_windows_without_unit_commands"] == ["h_queue"]
    assert result["command_windows_with_other_actions_only"] == ["h_queue"]
