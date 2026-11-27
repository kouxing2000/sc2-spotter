"""The Protoss coach: the shared rules (copilot/coach/rules.py) with warp gates read right.

A warp gate never has a train order: a warp-in is a command to a point, then the gate waits out
its cooldown. The shared `_is_idle` (no orders) would call every warp gate idle all game, and
idle_production would nag about it. Here warp gates are idle as many as are off cooldown,
counted by a WarpTracker from the warp-ins the game shows (copilot/races/protoss_warpgates.py,
read through the race hook `bot_query`): the game cannot say which gate is the ready one, so
the lowest-tag powered gates are. The same count says which are busy (production_more: every
production building busy) and whether a step only warp gates make can start now (build_afford,
`_race_can_make`, with power for a building: the code audit's second batch, 2026-11-27; the
shared coach counted warp-in commands by its own table before). A production building without
power (its pylon died) is never idle: it cannot make anything (P9). Then idle_production names
the warp gate and the unit to make, with the unit's hotkey, like a Terran barracks
(reminders.idle_production with unit_names.WARPGATE, protoss.zh.yaml).

The rest is shared and reads the race's names: worker_idle (probes from nexuses), supply_soon /
supply_blocked (pylons; the Pylon wording is in config/races/protoss.zh.yaml), the build
steps (a pylon step is left to auto_supply on auto). Nexus energy is auto_chrono's (its remind
mode), not energy_ready's: protoss.yaml has no `casters`.

Unpowered buildings (Steven approved it 2026-11-24; P17): when finished buildings lose
their power (their pylon died) the coach says so, after `unpowered_alert.after_s` (1), then at
most every `cooldown_s` (20) while they stay unpowered, and at once when more lose it. With
auto_supply on auto: the reminder `unpowered_auto` (auto_supply places the pylon,
protoss_supply.py); otherwise `unpowered` and the pylon's keys (protoss.zh.yaml). On screen:
"No power: N buildings". The shared rules cannot take a new rule without the shared coach
config, so this one is the Protoss coach's own, after them (settings in protoss.yaml).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from copilot.coach.build_tracker import BuildStep
from copilot.coach.requirements import Needs
from copilot.coach.rules import Coach, Reminder
from copilot.races.protoss_warpgates import (
    DEFAULT_COOLDOWNS,
    NO_POWER_NEEDED,
    POWER_FIELDS,
    WARPGATE,
    WarpTracker,
    unpowered,
)
from copilot.snapshot import Snapshot, UnitView

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI


class UnpoweredAlertConfig(BaseModel):
    """config/races/protoss.yaml `unpowered_alert:`."""

    enabled: bool = True
    after_s: float = Field(default=1.0, ge=0.0)  # unpowered this long before the line
    cooldown_s: float = Field(default=20.0, ge=0.0)  # again while they stay unpowered
    priority: int = 70  # like idle_production: below supply_blocked (90) and the build lines


class ProtossCoach(Coach):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        cooldowns = getattr(self.settings, "warpgate_cooldowns", DEFAULT_COOLDOWNS)
        self.warps = WarpTracker(cooldowns)
        self.unpowered: set[int] = set()  # production without power (bot_query)
        self.unpowered_all: set[int] = set()  # every building without power (bot_query)
        self.alert = getattr(self.settings, "unpowered_alert", None) or UnpoweredAlertConfig()
        self._dark_since: dict[int, float] = {}  # tag -> game time first seen unpowered
        self._alert_last: tuple[float, frozenset[int]] | None = None  # (time, tags said)

    def step(
        self, snap: Snapshot, auto_supply_mode: str = "auto", auto_worker_mode: str = "off"
    ) -> list[Reminder]:
        out = super().step(snap, auto_supply_mode, auto_worker_mode)
        line = self._unpowered_line(snap, auto_supply_mode)
        if line is None:
            return out
        return sorted([*out, line], key=lambda r: -r.priority)

    def _unpowered_line(self, snap: Snapshot, auto_supply_mode: str) -> Reminder | None:
        a = self.alert
        if not (self.enabled and a.enabled):
            return None
        dark = {
            t
            for t in self.unpowered_all
            if t in snap.own and snap.own[t].build_progress >= 1.0 and snap.alive(t)
        }
        self._dark_since = {t: self._dark_since.get(t, snap.time) for t in dark}
        ready = frozenset(t for t, at in self._dark_since.items() if snap.time - at >= a.after_s)
        if not ready:
            self._alert_last = None
            return None
        last = self._alert_last
        if last is not None and snap.time - last[0] < a.cooldown_s and ready <= last[1]:
            return None
        self._alert_last = (snap.time, ready)
        self.show(f"No power: {len(ready)} buildings", snap.time)
        repower = getattr(self.settings, "repower", None)
        if auto_supply_mode == "auto" and (repower is None or repower.enabled):
            return Reminder("unpowered", self.messages.reminder("unpowered_auto"), a.priority)
        pylon = self.race.supply_item if self.race is not None else "PYLON"
        keys = self.hotkeys.get(pylon)
        return Reminder("unpowered", self.messages.reminder("unpowered"), a.priority, keys)

    def _is_idle(self, u: UnitView) -> bool:  # type: ignore[override]
        if u.tag in self.unpowered:
            return False  # no power: it cannot make anything (P9)
        if u.type_name == WARPGATE:
            return u.build_progress >= 1.0 and self.warps.is_ready(u.tag)
        return Coach._is_idle(u)

    def _busy(self, u: UnitView, now: float) -> bool:
        """A warp gate is busy while on its cooldown: a powered one not among the ready."""
        if u.type_name == WARPGATE:
            return u.tag in self.warps.gates and not self.warps.is_ready(u.tag)
        return super()._busy(u, now)

    def _race_can_make(self, step: BuildStep, n: Needs, kinds: set[str], snap: Snapshot) -> bool:
        """A building a probe makes needs a finished pylon (power) but those that need none; a
        unit only warp gates make (every gateway became one) needs a powered warp gate off its
        cooldown (the WarpTracker, a step behind) and a power field to warp into (a pylon, a
        phasing warp prism)."""
        if "PROBE" in n.by and step.item not in NO_POWER_NEEDED and "PYLON" not in kinds:
            return False
        if WARPGATE in n.makers and "GATEWAY" not in kinds and WARPGATE in kinds:
            return self.warps.ready_count() > 0 and bool(kinds & POWER_FIELDS)
        return True

    async def bot_query(self, bot: BotAI) -> None:
        """Count warp-ins, only when idle_production watches warp gates, and note the
        production buildings without power (read-only)."""
        if self.race is None:
            return
        if WARPGATE in self.settings.suggest:
            await self.warps.query(bot)
        self.unpowered = unpowered(bot, self.settings.suggest)
        if self.alert.enabled:
            self.unpowered_all = unpowered(bot, {s.type_id.name for s in bot.structures})
