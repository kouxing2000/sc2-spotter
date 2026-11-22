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
from sc2.constants import FakeEffectID
from sc2.data import Difficulty, Race
from sc2.ids.effect_id import EffectId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = REPO_ROOT / "config" / "default.yaml"
LOOPS_PER_SECOND = 22.4

# keep (Phase 2, macro behaviors): send nothing at the end, the unit carries on (mining, building).
RestoreMode = Literal["prior", "idle", "hold", "keep"]


def seconds_to_loops(seconds: float) -> int:
    return round(seconds * LOOPS_PER_SECOND)


def _check_unit_types(names: list[str]) -> list[str]:
    unknown = [n for n in names if n not in UnitTypeId.__members__]
    if unknown:
        raise ValueError(f"not a UnitTypeId name in the installed burnysc2: {unknown}")
    return names


def _check_effect_names(names: list[str]) -> list[str]:
    # EffectId names, plus the strings burnysc2 uses for unit-based effects (e.g. KD8CHARGE).
    known = set(EffectId.__members__) | set(FakeEffectID.values())
    unknown = [n for n in names if n not in known]
    if unknown:
        raise ValueError(f"not an EffectId name in the installed burnysc2: {unknown}")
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
    # Macro leases (SCVs: idle_worker, auto_repair, auto_supply) have their own cap; rule 5's
    # army share counts only micro leases (workers are not army, so it would block them all).
    macro_max_concurrent: int = Field(default=2, ge=0)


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


class EffectDodgeConfig(BehaviorConfig):
    margin: float = Field(default=0.5, ge=0.0)  # section 6: effect radius + unit radius + 0.5
    done_extra: float = Field(default=0.5, ge=0.0)  # done this far beyond the trigger edge
    min_flee: float = Field(default=1.0, gt=0.0)  # shortest move target


class LowHpRetreatConfig(BehaviorConfig):
    hp_threshold: float = Field(default=0.35, gt=0.0, lt=1.0)
    min_range: float = Field(default=4.0, ge=0.0)  # section 6: ranged units, ground_range >= 4
    trigger_extra: float = Field(default=1.0, ge=0.0)  # an enemy within own range + this
    clear_extra: float = Field(default=2.0, ge=0.0)  # done: every enemy beyond its range + this
    behind_distance: float = Field(default=2.0, gt=0.0)  # how far behind the army centroid
    prefer_medivac: bool = True  # head for the nearest own MEDIVAC when there is one


class BlinkBackConfig(BehaviorConfig):
    units: list[str] = ["STALKER"]
    hp_threshold: float = Field(default=0.5, gt=0.0, lt=1.0)
    shield_below: float = Field(default=1.0, gt=0.0)  # shields under this count as 0
    distance: float = Field(default=8.0, gt=0.0)  # blink range, unverified
    cooldown_s: float = Field(default=7.0, gt=0.0)  # blink cooldown, unverified
    enemy_range: float = Field(default=12.0, gt=0.0)  # "back" = away from enemies this close
    upgrade: str = "BLINKTECH"

    @field_validator("units")
    @classmethod
    def _units(cls, v: list[str]) -> list[str]:
        return _check_unit_types(v)

    @field_validator("upgrade")
    @classmethod
    def _upgrade(cls, v: str) -> str:
        if v not in UpgradeId.__members__:
            raise ValueError(f"not an UpgradeId name in the installed burnysc2: {v}")
        return v


MacroMode = Literal["off", "remind", "auto"]


class MacroBehaviorConfig(BehaviorConfig):
    """An auto-macro behavior (deviation 36). `mode` decides, not `enabled`: off does nothing,
    remind only speaks (voice), auto acts through leases."""

    mode: MacroMode = "auto"
    restore: RestoreMode = "keep"
    remind_cooldown_s: float = Field(default=10.0, ge=0.0)
    units: list[str] = ["SCV"]

    @field_validator("units")
    @classmethod
    def _units(cls, v: list[str]) -> list[str]:
        return _check_unit_types(v)


class IdleWorkerConfig(MacroBehaviorConfig):
    idle_s: float = Field(default=6.0, ge=0.0)  # idle this long before it gets a job
    # Steven's game 2026-11-22: SCVs he moved to a build spot were pulled to mine before he
    # placed the building. An SCV whose last human order parked it (move or right-click to the
    # ground, stop, hold, patrol, attack-move) is left alone this long after that order.
    human_park_s: float = Field(default=60.0, ge=0.0)
    # Steven, 2026-11-22: SCVs pulled out with tanks and other machines are on repair duty,
    # not idle. An idle SCV this close to an own mechanical army unit is left alone.
    escort_radius: float = Field(default=6.0, ge=0.0)


class AutoRepairConfig(MacroBehaviorConfig):
    damaged_below: float = Field(default=0.9, gt=0.0, le=1.0)  # repair / remind below this
    # Steven, 2026-11-22: "Pull a miner to repair" (SC2's autocast only uses idle SCVs).
    pull_miner: bool = True
    repaired_above: float = Field(default=0.99, gt=0.0, le=1.0)  # stop repairing at this
    repair_min_minerals: int = Field(default=50, ge=0)  # stop spending below this
    repair_max_s: float = Field(default=30.0, gt=0.0)  # one repair lease; re-checks after
    repairers_per_target: int = Field(default=1, ge=1)
    # Repairers: an escort SCV (not mining) within escort_radius of the target first, and it
    # stays with the army afterwards; else a miner, only for targets within home_radius of a
    # finished townhall (never pull a miner across the map), and it goes back to mining.
    escort_radius: float = Field(default=6.0, ge=0.0)
    home_radius: float = Field(default=20.0, gt=0.0)


class AutoSupplyConfig(MacroBehaviorConfig):
    early_supply_left: int = Field(default=3, ge=0)  # section 8 supply_soon: 3 early
    late_supply_left: int = Field(default=6, ge=0)  # ... 6 later
    late_from_cap: int = Field(default=31, ge=0)  # "later" from this supply_cap on, unverified
    min_minerals: int = Field(default=100, ge=0)
    base_offset: float = Field(default=7.0, gt=0.0)  # search near here, away from ramp+minerals
    placement_distance: int = Field(default=12, ge=1)
    blocked_cooldown_s: float = Field(default=5.0, ge=0.0)  # remind: section 8 supply_blocked


class MacroConfig(_Strict):
    idle_worker: IdleWorkerConfig
    auto_repair: AutoRepairConfig
    auto_supply: AutoSupplyConfig

    def by_id(self) -> dict[str, MacroBehaviorConfig]:
        return {name: getattr(self, name) for name in type(self).model_fields}


class AutoJoinConfig(BehaviorConfig):
    """Steven, 2026-11-22: idle army units near a fight should join it (deviation 51)."""

    fight_range: float = Field(default=8.0, gt=0.0)  # an enemy this close to us is a fight
    join_radius: float = Field(default=12.0, gt=0.0)  # idle units this close to it join
    min_health: float = Field(default=0.35, ge=0.0, le=1.0)  # hurt units stay out
    skip_types: list[str] = ["SIEGETANKSIEGED", "WIDOWMINEBURROWED", "LIBERATORAG"]

    @field_validator("skip_types")
    @classmethod
    def _skip(cls, v: list[str]) -> list[str]:
        return _check_unit_types(v)


class BehaviorsConfig(_Strict):
    effect_dodge: EffectDodgeConfig
    baneling_split: BanelingSplitConfig
    low_hp_retreat: LowHpRetreatConfig
    blink_back: BlinkBackConfig
    auto_join: AutoJoinConfig

    def by_id(self) -> dict[str, BehaviorConfig]:
        return {name: getattr(self, name) for name in type(self).model_fields}


class ThreatsConfig(_Strict):
    # Effect name -> radius used when the observation reports none (radius 0). Observed radius
    # wins otherwise: game data first (rule 3).
    effects: dict[str, float] = {}
    banelings: list[str] = ["BANELING"]

    @field_validator("effects")
    @classmethod
    def _effects(cls, v: dict[str, float]) -> dict[str, float]:
        _check_effect_names(list(v))
        return v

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


HOTKEY_NAMES = frozenset(
    {"mouse4", "mouse5", "middle"}
    | {f"f{i}" for i in range(1, 25)}
    | set("abcdefghijklmnopqrstuvwxyz0123456789")
)


class HotkeysConfig(_Strict):
    enabled: bool = True
    master: str | None = "mouse5"
    mute: str | None = "mouse4"
    dodge: str | None = None
    split: str | None = None
    retreat: str | None = None
    blink: str | None = None
    join: str | None = None

    @model_validator(mode="after")
    def _names(self) -> HotkeysConfig:
        bound = self.bindings()
        unknown = sorted(k for k in bound if k not in HOTKEY_NAMES)
        if unknown:
            raise ValueError(
                f"unknown hotkey names {unknown}; use mouse4, mouse5, f1-f24, a-z, 0-9"
            )
        if len(bound) != len([v for v in self.action_keys().values() if v]):
            raise ValueError("two actions share one hotkey")
        return self

    def action_keys(self) -> dict[str, str | None]:
        return {
            "master": self.master,
            "mute": self.mute,
            "dodge": self.dodge,
            "split": self.split,
            "retreat": self.retreat,
            "blink": self.blink,
            "join": self.join,
        }

    def bindings(self) -> dict[str, str]:
        """key name -> action, for the keys that are bound."""
        return {key: action for action, key in self.action_keys().items() if key}


class VoiceConfig(_Strict):
    enabled: bool = True
    voice: str = "Tingting"
    rate: int = 220
    windows_culture: str = "zh-CN"
    windows_rate: int = Field(default=2, ge=-10, le=10)
    min_gap_s: float = Field(default=2.5, ge=0.0)
    lang: Literal["zh"] = "zh"


class _Later(BaseModel):
    """Sections owned by later phases: kept and validated loosely until they are implemented."""

    model_config = ConfigDict(extra="allow", frozen=True)


class Config(_Strict):
    game: GameConfig = GameConfig()
    lease: LeaseConfig = LeaseConfig()
    intent: IntentConfig = IntentConfig()
    behaviors: BehaviorsConfig
    macro: MacroConfig
    threats: ThreatsConfig = ThreatsConfig()
    hotkeys: HotkeysConfig = HotkeysConfig()
    voice: VoiceConfig = VoiceConfig()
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
