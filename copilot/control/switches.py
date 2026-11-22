"""On/off state: the master switch and one switch per behavior (section 7).

Phase 1 has no hotkeys or chat commands yet (Phase 2); switches start from the config and
scenarios flip them (e.g. `scenario banelings --compare` turns baneling_split off for the
control runs).
"""

from __future__ import annotations

from copilot.config import Config
from copilot.micro.registry import BEHAVIOR_IDS


class SwitchBoard:
    def __init__(self, cfg: Config) -> None:
        self.master = True
        by_id = cfg.behaviors.by_id()
        self._enabled = {bid: by_id[bid].enabled for bid in BEHAVIOR_IDS}

    def enabled(self, behavior_id: str) -> bool:
        return self._enabled.get(behavior_id, False)

    def set(self, behavior_id: str, on: bool) -> None:
        if behavior_id not in self._enabled:
            raise KeyError(f"unknown behavior {behavior_id!r}")
        self._enabled[behavior_id] = on

    def set_master(self, on: bool) -> None:
        self.master = on

    def items(self) -> list[tuple[str, bool]]:
        return list(self._enabled.items())
