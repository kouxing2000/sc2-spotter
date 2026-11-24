"""Zerg's own settings (config/races/zerg.yaml), beyond the shared RaceConfig: what only Zerg has.

  larva        the rules for larva, which drones, overlords and the army all come from:
               how much of it auto_worker may turn into drones (`share`, `opening_share`),
               how long it waits after you morph larva yourself (`human_pause_s`), and when
               the coach calls larva "piling up" (`full` at one hatchery)
  auto_inject  the race-only macro behavior (Steven, 2026-11-22: "Yes, both"): its mode,
               priority, label and color like the shared ones, plus its own numbers

The shared behaviors' numbers for Zerg (an overlord's lead time, the labels) are zerg.yaml's
`macro:` overrides; those keys are the shared ones (copilot.config.MacroConfig).
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from copilot.config import MacroBehaviorConfig, RaceConfig


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class LarvaConfig(_Strict):
    """Larva is shared: a drone, an overlord and a zergling all take one. auto_worker keeps a
    share of it for you (docs/races/zerg.md, Z2)."""

    # auto_worker morphs a drone only while the drone eggs, the new one included, are at most
    # this share of all larva and eggs: the rest of your larva production stays yours
    share: float = Field(default=0.5, ge=0.0, le=1.0)
    # before a spawning pool is finished, larva can only be drones or overlords: this share
    opening_share: float = Field(default=1.0, ge=0.0, le=1.0)
    # you morphed larva yourself (zerglings, a drone...): auto_worker leaves larva alone this long
    human_pause_s: float = Field(default=3.0, ge=0.0)
    # the coach (idle production): a finished hatchery with this many larva (each larva counts
    # for its nearest hatchery) has stopped making larva: 3 is SC2's natural cap (unverified)
    full: int = Field(default=3, ge=1)


class AutoInjectConfig(MacroBehaviorConfig):
    """auto_inject: an idle queen with the energy injects the nearest hatchery that has no inject
    running (EFFECT_INJECTLARVA; the hatchery's QUEENSPAWNLARVATIMER buff). Every key has a
    default, so zerg.yaml or an override file may give only the ones it changes."""

    priority: int = 35
    max_duration_s: float = Field(default=8.0, gt=0.0)  # walk to the hatchery (on creep) + cast
    min_human_quiet_ms: int = Field(default=3000, ge=0)  # a queen you ordered is left alone
    color: tuple[int, int, int] = (200, 255, 80)
    label: str = "AI-inject"
    min_energy: float = Field(default=25.0, ge=0.0)  # an inject's cost (unverified)
    max_distance: float = Field(default=10.0, gt=0.0)  # a queen injects a hatchery this close
    # the coach's energy_ready says "注卵" when a hatchery near a queen with the energy has gone
    # this long without an inject and none on the way (auto: only when the copilot could not)
    late_s: float = Field(default=4.0, ge=0.0)


class ZergSettings(RaceConfig):
    """`SETTINGS` of copilot/races/zerg.py: config/races/zerg.yaml is validated with this."""

    larva: LarvaConfig = LarvaConfig()
    auto_inject: AutoInjectConfig = AutoInjectConfig()
