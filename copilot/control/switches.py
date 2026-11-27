"""On/off state: the master switch and one switch per behavior (section 7).

Phase 1 has no hotkeys or chat commands yet (Phase 2); switches start from the config and
scenarios flip them (e.g. `scenario banelings --compare` turns baneling_split off for the
control runs).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from copilot.config import CoachConfig, Config, MacroMode

# Micro behaviors (on/off) and auto-macro behaviors (off/remind/auto), in display order.
BEHAVIOR_IDS: tuple[str, ...] = (
    "effect_dodge",
    "baneling_split",
    "low_hp_retreat",
    "blink_back",
    "auto_join",
    "kite",
    "unseen_fire",
    "march",
    "support_safety",
)
MACRO_IDS: tuple[str, ...] = (
    "idle_worker",
    "auto_repair",
    "auto_supply",
    "auto_worker",
    "auto_gas",
    "auto_cancel",
    "auto_deploy",  # shared micro with a mode (deviation 185)
)
# The coach's rules switched on their own (2026-11-26, for Steven's test: the plan, the scout,
# "钱够了" and the two hints of deviation 187; deviation 190): id -> its section of CoachConfig,
# whose `enabled` is the switch. In the start window, the menu and --assist (copilot/assists.py);
# in game !plan|!scout|!afford|!more|!gasmore on|off (copilot/control/chat.py).
COACH_SWITCHES: dict[str, tuple[str, ...]] = {
    "plan": ("plan",),
    "scout": ("scout",),
    "build_afford": ("build_afford",),
    "production_more": ("idle_production", "more"),
    "gas_more": ("gas_more",),
}


def coach_rule_applies(rule_id: str, suggest: Mapping[str, Sequence[str]]) -> bool:
    """Does a race's coach have the rule? production_more watches the production buildings
    (Coach._production: the race's `suggest` but larva), so Zerg has none (its form is
    larva_short); every race has the others."""
    if rule_id == "production_more":
        return any(name != "LARVA" for name in suggest)
    return True


def coach_rule_on(cfg: CoachConfig, rule_id: str) -> bool:
    node: Any = cfg
    for key in COACH_SWITCHES[rule_id]:
        node = getattr(node, key)
    return bool(node.enabled)


def with_coach_rule(cfg: CoachConfig, rule_id: str, on: bool) -> CoachConfig:
    """The coach's config with one rule switched (the config is frozen: copies down the path)."""

    def switched(node: Any, path: Sequence[str]) -> Any:
        if not path:
            return node.model_copy(update={"enabled": on})
        return node.model_copy(update={path[0]: switched(getattr(node, path[0]), path[1:])})

    out: CoachConfig = switched(cfg, COACH_SWITCHES[rule_id])
    return out


class SwitchBoard:
    def __init__(self, cfg: Config, macro_modes: dict[str, MacroMode] | None = None) -> None:
        """`macro_modes`: the race's macro behaviors and their starting modes (the pipeline
        passes those it built: Protoss has no auto_repair, and may have its own); None: the
        shared MACRO_IDS from `cfg.macro`."""
        self.master = True
        by_id = cfg.behaviors.by_id()
        self._enabled = {bid: by_id[bid].enabled for bid in BEHAVIOR_IDS}
        if macro_modes is None:
            macro = cfg.macro.by_id()
            macro_modes = {mid: macro[mid].mode for mid in MACRO_IDS}
        self._modes: dict[str, MacroMode] = dict(macro_modes)

    def has_mode(self, behavior_id: str) -> bool:
        return behavior_id in self._modes

    def enabled(self, behavior_id: str) -> bool:
        """May the behavior take leases? Micro: its switch; macro: mode auto."""
        if behavior_id in self._modes:
            return self._modes[behavior_id] == "auto"
        return self._enabled.get(behavior_id, False)

    def mode(self, behavior_id: str) -> MacroMode:
        """The mode; "off" for a macro behavior the race does not have."""
        return self._modes.get(behavior_id, "off")

    def set_mode(self, behavior_id: str, mode: MacroMode) -> None:
        if behavior_id not in self._modes:
            raise KeyError(f"unknown macro behavior {behavior_id!r}")
        self._modes[behavior_id] = mode

    def modes(self) -> list[tuple[str, MacroMode]]:
        return list(self._modes.items())

    def set(self, behavior_id: str, on: bool) -> None:
        if behavior_id not in self._enabled:
            raise KeyError(f"unknown behavior {behavior_id!r}")
        self._enabled[behavior_id] = on

    def set_master(self, on: bool) -> None:
        self.master = on

    def items(self) -> list[tuple[str, bool]]:
        return list(self._enabled.items())
