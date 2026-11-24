"""The Protoss coach: the shared rules (copilot/coach/rules.py) with warp gates read right.

A warp gate never has a train order: a warp-in is a command to a point, then the gate waits out
its cooldown. The shared `_is_idle` (no orders) would call every warp gate idle all game, and
idle_production would nag about it. Here warp gates are idle as many as are off cooldown,
counted by a WarpTracker from the warp-ins the game shows (copilot/races/protoss_warpgates.py,
read through the race hook `bot_query`): the game cannot say which gate is the ready one, so
the lowest-tag powered gates are. A production building without power (its pylon died) is
never idle: it cannot make anything (P9). Then idle_production names the warp gate and the
unit to make, with the unit's hotkey, like a Terran barracks (reminders.idle_production with
unit_names.WARPGATE, protoss.zh.yaml).

The rest is shared and reads the race's names: worker_idle (probes from nexuses), supply_soon /
supply_blocked (pylons; the Pylon wording is in config/races/protoss.zh.yaml), the build
steps (a pylon step is left to auto_supply on auto). Nexus energy is auto_chrono's (its remind
mode), not energy_ready's: protoss.yaml has no `casters`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from copilot.coach.rules import Coach
from copilot.races.protoss_warpgates import DEFAULT_COOLDOWNS, WARPGATE, WarpTracker, unpowered
from copilot.snapshot import UnitView

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI


class ProtossCoach(Coach):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        cooldowns = getattr(self.settings, "warpgate_cooldowns", DEFAULT_COOLDOWNS)
        self.warps = WarpTracker(cooldowns)
        self.unpowered: set[int] = set()  # production without power (bot_query)

    def _is_idle(self, u: UnitView) -> bool:  # type: ignore[override]
        if u.tag in self.unpowered:
            return False  # no power: it cannot make anything (P9)
        if u.type_name == WARPGATE:
            return u.build_progress >= 1.0 and self.warps.is_ready(u.tag)
        return Coach._is_idle(u)

    async def bot_query(self, bot: BotAI) -> None:
        """Count warp-ins, only when idle_production watches warp gates, and note the
        production buildings without power (read-only)."""
        if self.race is None:
            return
        if WARPGATE in self.settings.suggest:
            await self.warps.query(bot)
        self.unpowered = unpowered(bot, self.settings.suggest)
