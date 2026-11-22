"""Configuration: `config/default.yaml`, optionally deep-merged with an override file, validated by
pydantic (docs/design.md section 10).

Unit type names are checked against the installed burnysc2 enums at load time (rule 3), so a typo
fails at start-up instead of silently never matching a unit.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sc2.data import Difficulty, Race
from sc2.ids.unit_typeid import UnitTypeId

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = REPO_ROOT / "config" / "default.yaml"
LOOPS_PER_SECOND = 22.4

RestoreMode = Literal["prior", "idle", "hold"]


def seconds_to_loops(seconds: float) -> int:
    return round(seconds * LOOPS_PER_SECOND)


def _check_unit_types(names: list[str]) -> list[str]:
    unknown = [n for n in names if n not in UnitTypeId.__members__]
    if unknown:
        raise ValueError(f"not a UnitTypeId name in the installed burnysc2: {unknown}")
    return names


def _check_ascii(text: str) -> str:
    # S4: SC2 debug text drops a whole string that contains any non-ASCII character.
    if not text.isascii():
        raise ValueError(f"overlay text must be ASCII (S4), got {text!r}")
    return text


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OpponentConfig(_Strict):
    race: str = "zerg"
    difficulty: str = "Medium"

    @field_validator("race")
    @classmethod
    def _race(cls, v: str) -> str:
        if v.capitalize() not in Race.__members__:
            raise ValueError(f"unknown race {v!r}")
        return v.lower()

    @field_validator("difficulty")
    @classmethod
    def _difficulty(cls, v: str) -> str:
        if v not in Difficulty.__members__:
            raise ValueError(f"unknown difficulty {v!r}; one of {list(Difficulty.__members__)}")
        return v


class GameConfig(_Strict):
    race: str = "terran"
    opponent: OpponentConfig = OpponentConfig()
    map: str = "Simple64"
    save_replays: bool = True
    game_step: int = Field(default=2, ge=1, le=8)

    @field_validator("race")
    @classmethod
    def _race(cls, v: str) -> str:
        if v.capitalize() not in Race.__members__:
            raise ValueError(f"unknown race {v!r}")
        return v.lower()


class LeaseConfig(_Strict):
    max_concurrent: int = Field(default=12, ge=0)
    max_fraction: float = Field(default=0.4, ge=0.0, le=1.0)
    cooldown_s: float = Field(default=1.0, ge=0.0)
    human_cooldown_s: float = Field(default=3.0, ge=0.0)
    ledger_match_loops: int = Field(default=8, ge=0)
    reissue_min_distance: float = Field(default=1.0, ge=0.0)
    group_order_min_units: int = Field(default=3, ge=0)  # 0 = every human command takes back


class IntentConfig(_Strict):
    order_grace_steps: int = Field(default=2, ge=0)
    point_tolerance: float = Field(default=0.75, ge=0.0)
    arrive_tolerance: float = Field(default=0.5, ge=0.0)
    signal_b_unleased: bool = False


class BehaviorConfig(_Strict):
    enabled: bool = True
    priority: int
    emergency: bool = False
    max_duration_s: float = Field(gt=0.0)
    min_human_quiet_ms: int = Field(default=400, ge=0)
    restore: RestoreMode = "prior"
    color: tuple[int, int, int] = (255, 255, 255)
    label: str = "AI"

    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        return _check_ascii(v)

    @field_validator("color")
    @classmethod
    def _color(cls, v: tuple[int, int, int]) -> tuple[int, int, int]:
        if not all(0 <= c <= 255 for c in v):
            raise ValueError(f"color channels must be 0-255, got {v}")
        return v

    @property
    def max_loops(self) -> int:
        return seconds_to_loops(self.max_duration_s)

    @property
    def min_human_quiet_loops(self) -> int:
        return seconds_to_loops(self.min_human_quiet_ms / 1000)


class BanelingSplitConfig(BehaviorConfig):
    units: list[str] = ["MARINE", "MARAUDER"]
    trigger_range: float = Field(default=4.0, gt=0.0)
    clear_range: float = Field(default=5.0, gt=0.0)
    flee_distance: float = Field(default=2.5, gt=0.0)
    split_radius: float = Field(default=2.2, ge=0.0)
    split_weight: float = Field(default=1.0, ge=0.0)
    approach_min_closing: float = Field(default=0.02, ge=0.0)

    @field_validator("units")
    @classmethod
    def _units(cls, v: list[str]) -> list[str]:
        return _check_unit_types(v)

    @model_validator(mode="after")
    def _ranges(self) -> BanelingSplitConfig:
        if self.clear_range < self.trigger_range:
            raise ValueError("clear_range must be >= trigger_range, or a lease ends as it starts")
        return self


class LowHpRetreatConfig(BehaviorConfig):
    hp_threshold: float = Field(default=0.35, gt=0.0, lt=1.0)


class BehaviorsConfig(_Strict):
    effect_dodge: BehaviorConfig
    baneling_split: BanelingSplitConfig
    low_hp_retreat: LowHpRetreatConfig
    blink_back: BehaviorConfig

    def by_id(self) -> dict[str, BehaviorConfig]:
        return {name: getattr(self, name) for name in type(self).model_fields}


class ThreatsConfig(_Strict):
    effects: dict[str, float] = {}
    banelings: list[str] = ["BANELING"]

    @field_validator("banelings")
    @classmethod
    def _banelings(cls, v: list[str]) -> list[str]:
        return _check_unit_types(v)


class OverlayConfig(_Strict):
    enabled: bool = True
    status_size: int = Field(default=16, ge=6, le=40)
    label_size: int = Field(default=12, ge=6, le=40)


class TelemetryConfig(_Strict):
    perf_every_steps: int = Field(default=100, ge=1)


class _Later(BaseModel):
    """Sections owned by later phases: kept and validated loosely until they are implemented."""

    model_config = ConfigDict(extra="allow", frozen=True)


class Config(_Strict):
    game: GameConfig = GameConfig()
    lease: LeaseConfig = LeaseConfig()
    intent: IntentConfig = IntentConfig()
    behaviors: BehaviorsConfig
    threats: ThreatsConfig = ThreatsConfig()
    hotkeys: _Later = _Later()
    voice: _Later = _Later()
    overlay: OverlayConfig = OverlayConfig()
    strategist: _Later = _Later()
    telemetry: TelemetryConfig = TelemetryConfig()


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Return base with override applied; nested mappings merge, everything else replaces."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top level must be a mapping")
    return data


def load_config(override: Path | None = None, default: Path = DEFAULT_CONFIG) -> Config:
    data = _read_yaml(default)
    if override is not None:
        data = deep_merge(data, _read_yaml(override))
    return Config.model_validate(data)


def with_overrides(config: Config, changes: dict[str, Any]) -> Config:
    """A copy of config with nested changes applied and re-validated (CLI flags, scenarios)."""
    return Config.model_validate(deep_merge(config.model_dump(), changes))


def dump_yaml(config: Config) -> str:
    return yaml.safe_dump(config.model_dump(mode="json"), sort_keys=False, allow_unicode=True)
