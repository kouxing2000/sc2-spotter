"""Which behaviors exist, built from the config in priority order."""

from __future__ import annotations

from copilot.config import Config
from copilot.micro.base import Behavior
from copilot.micro.behaviors.baneling_split import BanelingSplit

# Config sections (docs/design.md section 10) in display order, and whether code exists yet.
BEHAVIOR_IDS: tuple[str, ...] = ("effect_dodge", "baneling_split", "low_hp_retreat", "blink_back")
IMPLEMENTED: frozenset[str] = frozenset({"baneling_split"})


def build_behaviors(cfg: Config) -> dict[str, Behavior]:
    """Implemented behaviors by id, highest priority first. A behavior whose config says
    `enabled: false` is still built: the switch decides, so it can be turned on mid-game."""
    behaviors: list[Behavior] = [BanelingSplit(cfg.behaviors.baneling_split, cfg.threats)]
    behaviors.sort(key=lambda b: -b.priority)
    return {b.id: b for b in behaviors}
