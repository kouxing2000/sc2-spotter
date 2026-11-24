"""config/default.yaml loads, matches the spec's defaults, and bad values fail at load time."""

from __future__ import annotations

from pathlib import Path

import pytest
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


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "override.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_defaults_follow_section_10() -> None:
    cfg = load_config()
    assert cfg.game.race == "terran" and cfg.game.map == "Simple64"
    assert cfg.game.opponent.race == "zerg" and cfg.game.opponent.difficulty == "Medium"
    assert cfg.game.game_step == 2  # S7
    lease = cfg.lease
    assert (lease.max_concurrent, lease.max_fraction, lease.cooldown_s, lease.human_cooldown_s) == (
        12,
        0.4,
        1.0,
        3.0,
    )
    assert lease.ledger_match_loops == 8
    b = cfg.behaviors
    assert (b.effect_dodge.priority, b.effect_dodge.max_duration_s, b.effect_dodge.restore) == (
        100,
        1.5,
        "prior",
    )
    assert b.effect_dodge.emergency and b.effect_dodge.min_human_quiet_ms == 0
    assert (b.baneling_split.priority, b.baneling_split.max_duration_s) == (90, 1.2)
    assert (b.low_hp_retreat.priority, b.low_hp_retreat.restore, b.low_hp_retreat.hp_threshold) == (
        50,
        "idle",
        0.35,
    )
    assert (b.blink_back.priority, b.blink_back.max_duration_s) == (80, 0.3)
    assert list(b.by_id()) == list(BEHAVIOR_IDS)
    assert cfg.threats.banelings == ["BANELING"]
    assert cfg.overlay.enabled and not cfg.intent.signal_b_unleased


def test_every_behavior_has_an_ascii_label_and_a_distinct_color() -> None:
    behaviors = load_config().behaviors.by_id().values()
    assert all(b.label.isascii() and b.label for b in behaviors)
    assert len({b.color for b in behaviors}) == len(BEHAVIOR_IDS)


def test_loops() -> None:
    assert seconds_to_loops(1.2) == 27
    assert seconds_to_loops(1.5) == 34
    assert seconds_to_loops(3.0) == 67
    assert load_config().behaviors.baneling_split.max_loops == 27


def test_override_file_is_deep_merged(tmp_path: Path) -> None:
    cfg = load_config(write(tmp_path, "behaviors:\n  baneling_split: { enabled: false }\n"))
    assert not cfg.behaviors.baneling_split.enabled
    assert cfg.behaviors.baneling_split.priority == 90  # untouched keys survive


@pytest.mark.parametrize(
    "text",
    [
        "behaviors:\n  baneling_split: { units: [MARINEE] }\n",  # rule 3: not a UnitTypeId
        "threats: { banelings: [BANELINGG] }\n",
        "behaviors:\n  baneling_split: { label: 'AI·散' }\n",  # S4: non-ASCII is not drawn
        "behaviors:\n  baneling_split: { clear_range: 3.0 }\n",
        "behaviors:\n  baneling_split: { restore: later }\n",
        "lease: { max_fraction: 1.5 }\n",
        "lease: { max_concurent: 3 }\n",  # typo: unknown keys are errors
        "game: { opponent: { difficulty: Impossible } }\n",
        "game: { game_step: 0 }\n",
    ],
)
def test_bad_values_fail_at_load(tmp_path: Path, text: str) -> None:
    with pytest.raises(ValidationError):
        load_config(write(tmp_path, text))


def test_with_overrides_and_dump_round_trip() -> None:
    cfg = with_overrides(load_config(), {"game": {"opponent": {"difficulty": "VeryEasy"}}})
    assert cfg.game.opponent.difficulty == "VeryEasy" and cfg.game.opponent.race == "zerg"
    import yaml

    again = Config.model_validate(yaml.safe_load(dump_yaml(cfg)))
    assert again == cfg


def test_deep_merge() -> None:
    assert deep_merge({"a": {"b": 1, "c": 2}, "d": 1}, {"a": {"b": 3}}) == {
        "a": {"b": 3, "c": 2},
        "d": 1,
    }
