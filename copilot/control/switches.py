"""On/off state: the master switch and one switch per behavior (section 7).

Phase 1 has no hotkeys or chat commands yet (Phase 2); switches start from the config and
scenarios flip them (e.g. `scenario banelings --compare` turns baneling_split off for the
control runs).
"""

from __future__ import annotations

from copilot.config import Config, MacroMode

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
