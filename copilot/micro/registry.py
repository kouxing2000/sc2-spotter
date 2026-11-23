"""Which behaviors exist, built from the config in priority order."""

from __future__ import annotations

from copilot.config import Config
from copilot.control.switches import BEHAVIOR_IDS, MACRO_IDS
from copilot.macro.auto_repair import AutoRepair
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.auto_worker import AutoWorker
from copilot.macro.idle_worker import IdleWorker
from copilot.micro.base import Behavior
from copilot.micro.behaviors.auto_join import AutoJoin
from copilot.micro.behaviors.baneling_split import BanelingSplit
from copilot.micro.behaviors.blink_back import BlinkBack
from copilot.micro.behaviors.effect_dodge import EffectDodge
from copilot.micro.behaviors.low_hp_retreat import LowHpRetreat

__all__ = ["BEHAVIOR_IDS", "IMPLEMENTED", "MACRO_IDS", "build_behaviors"]

IMPLEMENTED: frozenset[str] = frozenset(BEHAVIOR_IDS)


def build_behaviors(cfg: Config) -> dict[str, Behavior]:
    """Implemented behaviors by id, highest priority first. A behavior whose config says
    `enabled: false` is still built: the switch decides, so it can be turned on mid-game."""
    behaviors: list[Behavior] = [
        EffectDodge(cfg.behaviors.effect_dodge, cfg.threats),
        BanelingSplit(cfg.behaviors.baneling_split, cfg.threats),
        LowHpRetreat(cfg.behaviors.low_hp_retreat),
        BlinkBack(cfg.behaviors.blink_back),
        AutoJoin(cfg.behaviors.auto_join, cfg.threats),
        AutoSupply(cfg.macro.auto_supply),
        IdleWorker(cfg.macro.idle_worker),
        AutoRepair(cfg.macro.auto_repair),
        AutoWorker(cfg.macro.auto_worker),
    ]
    behaviors.sort(key=lambda b: -b.priority)
    return {b.id: b for b in behaviors}
