"""config/default.yaml loads, matches the spec's defaults, and bad values fail at load time."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import write_yaml
from pydantic import ValidationError

from copilot.config import (
    Config,
    deep_merge,
    dump_yaml,
    load_config,
    seconds_to_loops,
    with_overrides,
)
from copilot.micro.registry import BEHAVIOR_IDS

# The shipped defaults the spec (section 10) or Steven chose, in one place: the behaviors' own
# tests check what a behavior does with its config and the values derived from it (max_loops),
# not these numbers (test audit, 2026-11-25). Changing a default on purpose: change it here.
SHIPPED = load_config()
SHIPPED_DEFAULTS: list[tuple[str, object]] = [
    ("game.race", "terran"),
    ("game.map", "Simple64"),
    ("game.opponent.race", "zerg"),
    ("game.opponent.difficulty", "Medium"),
    ("game.game_step", 2),  # S7
    ("lease.max_concurrent", 12),
    ("lease.max_fraction", 0.4),
    ("lease.cooldown_s", 1.0),
    ("lease.human_cooldown_s", 3.0),
    ("lease.ledger_match_loops", 8),
    ("lease.group_order_min_units", 3),
    # Steven, 2026-12-17, "Right-click gives back": only a group a-move keeps a lease (355)
    ("lease.group_order_keeps", ["ATTACK_ATTACK", "ATTACK"]),
    ("lease.macro_max_concurrent", 2),
    ("behaviors.effect_dodge.priority", 100),
    ("behaviors.effect_dodge.max_duration_s", 1.5),
    ("behaviors.effect_dodge.restore", "prior"),
    ("behaviors.effect_dodge.emergency", True),
    ("behaviors.effect_dodge.min_human_quiet_ms", 0),
    ("behaviors.effect_dodge.label", "AI-dodge"),
    ("behaviors.effect_dodge.air", True),  # Steven, 2026-12-14: flyers dodge too (296)
    ("behaviors.effect_dodge.capped", False),  # Steven, 2026-12-15: in no lease cap (298)
    ("behaviors.effect_dodge.free_spot", True),  # its way out on no unit standing there (298)
    ("behaviors.baneling_split.priority", 90),
    ("behaviors.baneling_split.max_duration_s", 1.2),
    ("behaviors.baneling_split.restore", "prior"),
    ("behaviors.baneling_split.emergency", False),
    ("behaviors.baneling_split.trigger_range", 4.0),
    ("behaviors.baneling_split.clear_range", 5.0),
    ("behaviors.low_hp_retreat.priority", 50),
    ("behaviors.low_hp_retreat.restore", "idle"),
    ("behaviors.low_hp_retreat.hp_threshold", 0.35),
    ("behaviors.low_hp_retreat.max_duration_s", 2.0),
    ("behaviors.low_hp_retreat.label", "AI-retreat"),
    ("behaviors.blink_back.priority", 80),
    ("behaviors.blink_back.max_duration_s", 0.3),
    ("behaviors.blink_back.restore", "idle"),
    ("behaviors.blink_back.label", "AI-blink"),
    ("behaviors.auto_join.priority", 40),
    ("behaviors.auto_join.restore", "keep"),
    ("behaviors.auto_join.label", "AI-join"),
    ("behaviors.auto_join.min_human_quiet_ms", 5000),
    ("threats.banelings", ["BANELING"]),
    (
        "threats.effects",
        {"PSISTORMPERSISTENT", "RAVAGERCORROSIVEBILECP", "NUKEPERSISTENT", "LURKERMP"},
    ),
    ("threats.air_effects", {"PSISTORMPERSISTENT", "RAVAGERCORROSIVEBILECP", "NUKEPERSISTENT"}),
    ("overlay.enabled", True),
    ("intent.signal_b_unleased", False),
    ("macro.idle_worker.idle_s", 6.0),  # Steven: 3 s was too short
    ("macro.idle_worker.human_park_s", 60.0),
    ("limits.max_wall_s", 240.0),  # Steven, 2026-11-27: 4 minutes a test is fine (was 3)
    ("limits.long_wall_s", 480.0),  # Steven, 2026-12-14: a one-off full simtest, 8 minutes
    ("limits.startup_s", 40.0),
]


def test_shipped_defaults() -> None:
    """Every default above that is not what it says is named, with its value."""
    wrong: dict[str, str] = {}
    for path, expected in SHIPPED_DEFAULTS:
        value: Any = SHIPPED
        for key in path.split("."):
            value = getattr(value, key, "<no such setting>")
        if isinstance(expected, set) and not isinstance(value, str):
            value = set(value)
        if value != expected:
            wrong[path] = f"{value!r}, not {expected!r}"
    assert wrong == {}


def test_default_rules() -> None:
    """What holds for every behavior, whatever its numbers."""
    cfg = SHIPPED
    assert list(cfg.behaviors.by_id()) == list(BEHAVIOR_IDS)
    for name, macro in cfg.macro.by_id().items():  # every shared macro behavior starts on auto
        # but auto_step, which Steven asked to be off until he turns it on (2026-11-27)
        assert macro.mode == ("off" if name == "auto_step" else "auto"), name
        assert macro.restore == "keep" and macro.label.isascii()
    # master and mute on Steven's mouse side buttons, and the scout key (Ctrl+E since
    # 2026-12-08, deviation 217)
    assert cfg.hotkeys.bindings() == {"mouse5": "master", "mouse4": "mute", "ctrl+e": "scout"}


def test_every_behavior_has_an_ascii_label_and_a_distinct_color() -> None:
    behaviors = SHIPPED.behaviors.by_id().values()
    assert all(b.label.isascii() and b.label for b in behaviors)
    assert len({b.color for b in behaviors}) == len(BEHAVIOR_IDS)


def test_loops() -> None:
    assert seconds_to_loops(1.2) == 27
    assert seconds_to_loops(1.5) == 34
    assert seconds_to_loops(3.0) == 67
    assert SHIPPED.behaviors.baneling_split.max_loops == 27


def test_override_file_is_deep_merged(tmp_path: Path) -> None:
    cfg = load_config(write_yaml(tmp_path, "behaviors:\n  baneling_split: { enabled: false }\n"))
    assert not cfg.behaviors.baneling_split.enabled
    assert cfg.behaviors.baneling_split.priority == 90  # untouched keys survive


@pytest.mark.parametrize(
    "text",
    [
        "behaviors:\n  baneling_split: { units: [MARINEE] }\n",  # rule 3: not a UnitTypeId
        "threats: { air_effects: [SCANNERSWEEPP] }\n",  # rule 3: not an EffectId
        "behaviors:\n  baneling_split: { clear_range: 3.0 }\n",
        "behaviors:\n  baneling_split: { restore: later }\n",
        "lease: { max_fraction: 1.5 }\n",
        "lease: { max_concurent: 3 }\n",  # typo: unknown keys are errors
        "lease: { group_order_keeps: [ATTACK_MOVE] }\n",  # rule 3: not an AbilityId
        "game: { opponent: { difficulty: Impossible } }\n",
        "game: { game_step: 0 }\n",
    ],
)
def test_bad_values_fail_at_load(tmp_path: Path, text: str) -> None:
    with pytest.raises(ValidationError):
        load_config(write_yaml(tmp_path, text))


def test_with_overrides_and_dump_round_trip() -> None:
    cfg = with_overrides(SHIPPED, {"game": {"opponent": {"difficulty": "VeryEasy"}}})
    assert cfg.game.opponent.difficulty == "VeryEasy" and cfg.game.opponent.race == "zerg"
    import yaml

    again = Config.model_validate(yaml.safe_load(dump_yaml(cfg)))
    assert again == cfg


def test_deep_merge() -> None:
    assert deep_merge({"a": {"b": 1, "c": 2}, "d": 1}, {"a": {"b": 3}}) == {
        "a": {"b": 3, "c": 2},
        "d": 1,
    }
