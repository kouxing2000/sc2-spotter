"""auto_stim: marines and marauders stim together as a fight starts (Steven, 2026-11-26, the
first Terran batch; deviation 182).

Mode off / remind / auto, default auto; `!stim off|remind|auto`. Every step:

  ready     Stimpack researched (UpgradeId STIMPACK); a finished MARINE or MARAUDER without its
            stim buff (STIMPACK, STIMPACKMARAUDER), not one we stimmed within `pending_s` (the
            buff shows a step later), with at least `min_life` (marine 35, marauder 60: a stim
            costs 10 / 20), or `min_life_medivac` (25 / 45) with a medivac within
            `medivac_radius` (6)
  engaged   a visible enemy army unit or defense structure within the unit's ground range +
            `engage_margin` (1.5), edge to edge (a marauder does not count flying ones), or the
            unit lost life within `hit_window_s` (1)
  group     the marines and marauders linked to an engaged one, each within `group_radius` (8)
            of the next, stimmed or not: at least `min_group` (3), else nobody stims (a lone
            scout poking at a zergling keeps its life). All the ready ones in it stim in the
            same step
  losing    auto_join's weighing (its `weigh`, by unit value and life) says a fight of the
            group's enemies is losing: nobody stims, the stim is kept for the retreat
            (`hold_when_losing`)

The lease is a cast (LeaseRequest.cast, deviation 182): one EFFECT_STIM_MARINE /
EFFECT_STIM_MARAUDER, done the next step (InstantCast, copilot/races/terran_cast.py, on the shared
CastBehavior), restore "keep" (a stim does not change the order). It
is in no lease cap (a group of 20 stims at once), leaves no cooldown, and a lease below priority
47 (kite 45, auto_join 40) is put aside and given back after it: a kited marine goes on being
kited, stimmed. Above it (unseen_fire, low_hp_retreat, blink, splits, dodges) the unit is left
alone. A unit you commanded within `min_human_quiet_ms` (0.5 s) is left alone: maybe you
stimmed it yourself.
remind: "打兴奋剂" (reminders.stim_now) when a group would stim.
The hits are copilot/micro/damage.py's DamageWatch with `skip_self` (refactor batch 2,
2026-11-27): the life a stim costs is not a hit (deviation 184). Before, it was: a unit you
stimmed counted as engaged for `hit_window_s`, and could make its group stim with no enemy near.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from pydantic import Field
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

from copilot.config import MacroBehaviorConfig, seconds_to_loops
from copilot.lease.models import Command
from copilot.micro.base import Services
from copilot.micro.behaviors.auto_join import LOSING, AutoJoin
from copilot.micro.damage import DamageWatch, enemy_army
from copilot.micro.geometry import gap
from copilot.races.base import RaceProfile
from copilot.races.terran_cast import InstantCast
from copilot.snapshot import Snapshot, UnitView, distance, hidden

MARINE = UnitTypeId.MARINE.name
MARAUDER = UnitTypeId.MARAUDER.name
MEDIVAC = UnitTypeId.MEDIVAC.name
STIM_ABILITY = {
    MARINE: AbilityId.EFFECT_STIM_MARINE.value,
    MARAUDER: AbilityId.EFFECT_STIM_MARAUDER.value,
}
STIM_BUFF = {MARINE: BuffId.STIMPACK.name, MARAUDER: BuffId.STIMPACKMARAUDER.name}
STIM_UPGRADE = UpgradeId.STIMPACK.name
AIR_TOO = frozenset({MARINE})  # marauders shoot ground only


class AutoStimConfig(MacroBehaviorConfig):
    """config/races/terran.yaml `auto_stim:` (copilot.races.terran.TerranConfig)."""

    priority: int = 47  # rides on kite (45) and auto_join (40); below unseen_fire (48)
    max_duration_s: float = 0.5  # one stim, done the next step
    min_human_quiet_ms: int = 500
    color: tuple[int, int, int] = (255, 80, 80)
    label: str = "AI-stim"
    remind_cooldown_s: float = Field(default=15.0, ge=0.0)
    min_life: dict[str, float] = Field(default_factory=lambda: {MARINE: 35.0, MARAUDER: 60.0})
    min_life_medivac: dict[str, float] = Field(
        default_factory=lambda: {MARINE: 25.0, MARAUDER: 45.0}
    )
    medivac_radius: float = Field(default=6.0, ge=0.0)
    engage_margin: float = Field(default=1.5, ge=0.0)  # enemy within our range + this
    hit_window_s: float = Field(default=1.0, ge=0.0)  # ... or hit this recently
    group_radius: float = Field(default=8.0, gt=0.0)
    min_group: int = Field(default=3, ge=1)
    pending_s: float = Field(default=1.0, ge=0.0)  # stimmed: no second stim before the buff shows
    hold_when_losing: bool = True  # auto_join's weighing says losing: no stim


class AutoStim(InstantCast):
    id = "auto_stim"
    cast_lease = True  # one-step casts in no lease cap (deviation 182)

    def __init__(self, cfg: AutoStimConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.stim = cfg
        self.unit_types = frozenset(STIM_ABILITY)
        self.watch = DamageWatch(skip_self=True)  # a stim's own cost is not a hit
        self.hit_loops = seconds_to_loops(cfg.hit_window_s)
        self.pending_loops = seconds_to_loops(cfg.pending_s)
        # enemy tag -> its fight's odds (auto_join.weigh; wire())
        self.fight_odds: Callable[[Snapshot], Mapping[int, Any]] | None = None
        self._stimmed: dict[int, int] = {}  # tag -> loop we stimmed it
        self.groups = 0  # steps it stimmed in (a group stims in one step)
        self.held = 0  # steps a group did not stim: the fight was losing
        self._stim_step = -1

    def wire(self, services: Services) -> None:
        """The stim is kept when auto_join's weighing says losing (deviation 182)."""
        join = services.behavior("auto_join")
        if isinstance(join, AutoJoin):
            self.fight_odds = join.weigh

    @property
    def stims(self) -> int:
        """Units stimmed this game (the summary's report): the casts sent."""
        return self.cast

    # ------------------------------------------------------------ who

    def bio(self, snap: Snapshot) -> list[UnitView]:
        return [
            u
            for u in snap.own.values()
            if u.type_name in STIM_ABILITY and u.build_progress >= 1.0 and snap.alive(u.tag)
        ]

    def ready(self, u: UnitView, snap: Snapshot) -> bool:
        if STIM_BUFF[u.type_name] in u.buffs:
            return False
        at = self._stimmed.get(u.tag)
        if at is not None and snap.loop - at < self.pending_loops:
            return False
        c = self.stim
        medivac = any(
            m.type_name == MEDIVAC and distance(m.position, u.position) <= c.medivac_radius
            for m in snap.own.values()
        )
        need = (c.min_life_medivac if medivac else c.min_life).get(u.type_name, 0.0)
        return u.life >= need

    def targets(self, u: UnitView, snap: Snapshot) -> list[UnitView]:
        """Visible enemies (army, defense) within its range + engage_margin, edge to edge."""
        reach = u.ground_range + self.stim.engage_margin
        out = []
        for e in (*enemy_army(snap), *snap.enemy_defense):
            if e.tag in snap.enemy_unseen or hidden(e):
                continue
            if e.is_flying and u.type_name not in AIR_TOO:
                continue
            if gap(e.position, e.radius, u.position, u.radius) <= reach:
                out.append(e)
        return out

    def groups_now(self, snap: Snapshot) -> list[tuple[list[UnitView], set[int]]]:
        """(the group, the enemies its engaged units face) for each engaged group."""
        bio = self.bio(snap)
        since = snap.loop - self.hit_loops
        facing: dict[int, set[int]] = {}
        for u in bio:
            enemies = {e.tag for e in self.targets(u, snap)}
            if enemies or self.watch.hit_since(u.tag, since):
                facing[u.tag] = enemies
        groups: list[tuple[list[UnitView], set[int]]] = []
        placed: set[int] = set()
        r = self.stim.group_radius
        for seed in bio:
            if seed.tag not in facing or seed.tag in placed:
                continue
            group, todo = [seed], [seed]
            placed.add(seed.tag)
            while todo:
                at = todo.pop()
                for u in bio:
                    if u.tag not in placed and distance(u.position, at.position) <= r:
                        placed.add(u.tag)
                        group.append(u)
                        todo.append(u)
            faced = set().union(*(facing.get(u.tag, set()) for u in group))
            groups.append((group, faced))
        return groups

    def losing(self, enemies: set[int], snap: Snapshot) -> bool:
        if not self.stim.hold_when_losing or self.fight_odds is None or not enemies:
            return False
        odds = self.fight_odds(snap)
        return any(getattr(odds.get(t), "state", None) == LOSING for t in enemies)

    def wanted(self, snap: Snapshot) -> list[UnitView]:
        """The units to stim now (one list for all groups)."""
        self.watch.observe(snap)
        if STIM_UPGRADE not in snap.upgrades:
            return []
        self._stimmed = {
            t: at for t, at in self._stimmed.items() if snap.loop - at < self.pending_loops
        }
        out: list[UnitView] = []
        for group, enemies in self.groups_now(snap):
            if len(group) < self.stim.min_group:
                continue
            ready = [u for u in group if self.ready(u, snap)]
            if not ready:
                continue
            if self.losing(enemies, snap):
                self.held += 1
                continue
            out += ready
        return out

    # ------------------------------------------------------------ the cast

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        return {u.tag: Command(STIM_ABILITY[u.type_name]) for u in self.wanted(snap)}

    def why(self, tag: int, command: Command, snap: Snapshot) -> str:
        return f"stim ({len(self._commands)} at once)"

    def sent(self, unit: UnitView, command: Command, snap: Snapshot) -> None:
        self._stimmed[unit.tag] = snap.loop
        if snap.step != self._stim_step:
            self._stim_step = snap.step
            self.groups += 1

    def report(self) -> dict[str, Any]:
        """The summary's line (Copilot.reports)."""
        return {
            "stims": self.stims,
            "groups": self.groups,
            "held_losing": self.held,
            "line": f"stims: {self.stims} units in {self.groups} steps, "
            f"{self.held} steps held (losing)",
        }

    def remind(self, snap: Snapshot) -> str | None:
        return self.reminder("stim_now", snap) if self.wanted(snap) else None
