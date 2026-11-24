"""Zerg's coach (RaceProfile.coach, docs/races/zerg.md): the shared Coach, with three rules said
the Zerg way. The others (build steps, supply, banked minerals) are the shared ones.

  idle_production  Zerg's production is larva, not buildings: larva piling up. A finished
                   hatchery (lair, hive) with `larva.full` (3) larva for idle_s has stopped
                   making larva; the coach then names what to make from it: the build's army
                   shares, else the first of `suggest.LARVA` you can make and afford, as for a
                   Terran barracks ("幼虫攒满了", then the unit). A larva counts for its nearest
                   hatchery.
  worker_idle      no townhall trains drones: a larva has waited idle_s while drones (alive, and
                   in eggs) are below the target and a drone is affordable. As for Terran, only
                   while auto_worker is not on auto.
  energy_ready     a queen's energy is for injects: "注卵" when a finished hatchery near a queen
                   with `casters.QUEEN` energy (within auto_inject's max_distance) has had no
                   inject (QUEENSPAWNLARVATIMER), and none on the way, for auto_inject's late_s.
                   In every mode: in auto only when the copilot could not inject (a queen busy
                   with your orders, no lease slot). Other casters: the shared rule.
supply_soon / supply_blocked are the shared rules; an overlord egg is one on the way (it carries
LARVATRAIN_OVERLORD, the overlord's creation ability), and zerg.zh.yaml says "领主".
"""

from __future__ import annotations

from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import BuildOrder
from copilot.coach.facts import GameFacts
from copilot.coach.messages import Messages
from copilot.coach.rules import Coach, Line
from copilot.config import CoachConfig, RaceConfig
from copilot.races.base import RaceProfile
from copilot.races.zerg_macro import DRONES, INJECT, INJECT_BUFF, LARVA, QUEEN, finished
from copilot.races.zerg_settings import ZergSettings
from copilot.snapshot import Snapshot, UnitView, distance

MORPH_DRONE = AbilityId.LARVATRAIN_DRONE.value


class ZergCoach(Coach):
    def __init__(
        self,
        cfg: CoachConfig,
        messages: Messages,
        race: RaceProfile | None,
        settings: RaceConfig,
        facts: GameFacts | None = None,
        build: BuildOrder | None = None,
    ) -> None:
        super().__init__(cfg, messages, race, settings, facts=facts, build=build)
        zerg = settings if isinstance(settings, ZergSettings) else ZergSettings()
        self.larva_cfg = zerg.larva
        self.inject_cfg = zerg.auto_inject
        self._larva_since: dict[int, float] = {}  # larva tag -> since when it has waited
        self._full_since: dict[int, float] = {}  # hatchery tag -> since when it has been full
        self._late_since: dict[int, float] = {}  # hatchery tag -> since when an inject is due

    # ------------------------------------------------------------ state (every evaluation)

    def halls(self, snap: Snapshot) -> list[UnitView]:
        return finished(snap, self.race.townhalls) if self.race is not None else []

    def larva_per_hall(self, snap: Snapshot) -> dict[int, int]:
        """Hatchery tag -> the larva nearest to it."""
        halls = self.halls(snap)
        counts = {h.tag: 0 for h in halls}
        if not halls:
            return counts
        for u in snap.own.values():
            if u.type_name == LARVA:
                home = min(halls, key=lambda h: distance(h.position, u.position))
                counts[home.tag] += 1
        return counts

    def inject_due(self, snap: Snapshot) -> list[UnitView]:
        """Finished hatcheries with no inject running or on the way, near a queen that has the
        energy for one (any queen: also one busy with your orders)."""
        energy = self.settings.casters.get(QUEEN, self.inject_cfg.min_energy)
        reach = self.inject_cfg.max_distance
        queens = [
            u.position
            for u in snap.own.values()
            if u.type_name == QUEEN and snap.alive(u.tag) and u.energy >= energy
        ]
        if not queens:
            return []
        coming = {
            o.target_tag for u in snap.own.values() for o in u.orders if o.ability_id == INJECT
        }
        return [
            h
            for h in self.halls(snap)
            if INJECT_BUFF not in h.buffs
            and h.tag not in coming
            and any(distance(q, h.position) <= reach for q in queens)
        ]

    def _track_idle(self, snap: Snapshot) -> None:
        super()._track_idle(snap)
        now = snap.time
        larva = {u.tag for u in snap.own.values() if u.type_name == LARVA and self._is_idle(u)}
        self._larva_since = {t: self._larva_since.get(t, now) for t in larva}
        full = {t for t, n in self.larva_per_hall(snap).items() if n >= self.larva_cfg.full}
        self._full_since = {t: self._full_since.get(t, now) for t in full}
        due = {h.tag for h in self.inject_due(snap)}
        self._late_since = {t: self._late_since.get(t, now) for t in due}

    def wanted_units(self) -> set[str]:
        """Not LARVA (the `suggest` key): it is made by no ability, and burnysc2's calculate_cost
        logs an error for it (autotest 2026-11-23). The rules need no fact about larva."""
        return super().wanted_units() - {LARVA}

    # ------------------------------------------------------------ rules

    def _idle_production(self, snap: Snapshot) -> Line | None:
        c = self.cfg.idle_production
        if snap.supply_left < 1:
            return None  # blocked: supply_blocked says it
        if not any(snap.time - since >= c.idle_s for since in self._full_since.values()):
            return None
        larva = next((u for u in snap.own.values() if u.type_name == LARVA), None)
        unit = self.suggest(larva, snap) if larva is not None else None
        if unit is None:
            return None
        self._suggested = (unit, LARVA)
        text = self.messages.reminder("idle_production").format(
            name=self.messages.unit_name(LARVA), unit=self.messages.unit_name(unit)
        )
        return text, self.hotkeys.get(unit)

    def _worker_idle(self, snap: Snapshot) -> Line | None:
        c, race = self.cfg.worker_idle, self.race
        if race is None:
            return None
        halls = self.halls(snap)
        waited = [since for since in self._larva_since.values() if snap.time - since >= c.idle_s]
        if not halls or not waited:
            return None
        gases = finished(snap, race.gas_buildings)
        target = min(c.max_workers, c.per_base * len(halls) + c.per_gas * len(gases))
        drones = sum(1 for u in snap.own.values() if u.type_name in DRONES and snap.alive(u.tag))
        eggs = sum(1 for u in snap.own.values() for o in u.orders if o.ability_id == MORPH_DRONE)
        if drones + eggs >= target:
            return None
        if race.worker in self.facts.costs and not self._affordable(race.worker, snap):
            return None
        return self.messages.reminder("worker_idle"), self.hotkeys.get(race.worker)

    def _energy_ready(self, snap: Snapshot) -> Line | None:
        casters = self.settings.casters
        if QUEEN in casters:
            late = self.inject_cfg.late_s
            if any(snap.time - since >= late for since in self._late_since.values()):
                return self.messages.energy_line(QUEEN), None
        ready = sorted(
            u.type_name
            for u in snap.own.values()
            if u.type_name in casters
            and u.type_name != QUEEN
            and u.build_progress >= 1.0
            and u.energy >= casters[u.type_name]
        )
        return (self.messages.energy_line(ready[0]), None) if ready else None
