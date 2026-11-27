"""Could something we see have done a hit? (code audit, 2026-11-26: from unseen_fire, for every
behavior that looks for fire from out of sight: unseen_fire, Terran's auto_scan later).

`FireExplainer` remembers the enemies in vision that shoot ground for `memory_s` after they
were last seen: a shot still in flight lands after its shooter died or stepped out of sight
(kite scenario 2026-11-25: stalkers against stalkers, all in vision, read as unseen fire). A hit
is explained when
  - such an enemy has the unit within its ground range + `explain_extra` (a visible defense
    structure counts too: a bunker shoots with its marines, BUNKER);
  - an enemy seen in vision last step is gone now within `explain_gone_radius` (a baneling);
  - an effect (storm, bile...) is within `effect_radius` of it: those are effect_dodge's.
Call `remember` once each step before asking `explained`.
"""

from __future__ import annotations

from copilot.config import seconds_to_loops
from copilot.micro.geometry import gap
from copilot.snapshot import Point, Snapshot, UnitView, distance

__all__ = ["BUNKER", "FireExplainer"]

BUNKER = 6.0  # a bunker shoots with its marines (no weapon in the data; kite's bunker_range)


class FireExplainer:
    def __init__(
        self,
        memory_s: float,
        explain_extra: float,
        explain_gone_radius: float,
        effect_radius: float,
    ) -> None:
        self.memory_loops = seconds_to_loops(memory_s)
        self.explain_extra = explain_extra
        self.explain_gone_radius = explain_gone_radius
        self.effect_radius = effect_radius
        # enemy -> (where, reach, radius, type, loop) while seen in vision, kept memory_s
        self.seen: dict[int, tuple[Point, float, float, str, int]] = {}
        self._unseen_before: frozenset[int] = frozenset()  # enemy_unseen of the step before
        self._unseen_now: frozenset[int] = frozenset()

    def remember(self, snap: Snapshot) -> None:
        """The enemies in vision that shoot ground (once a step, before `explained`)."""
        self._unseen_before, self._unseen_now = self._unseen_now, snap.enemy_unseen
        for e in (*snap.enemies, *snap.enemy_defense):
            if e.tag in snap.enemy_unseen:
                continue
            reach = e.ground_range if e.ground_range > 0 else (BUNKER if e.is_structure else 0.0)
            if reach > 0:
                self.seen[e.tag] = (e.position, reach, e.radius, e.type_name, snap.loop)
        self.seen = {t: v for t, v in self.seen.items() if snap.loop - v[4] <= self.memory_loops}

    def nearest_seen(self, u: UnitView) -> tuple[float, float, str] | None:
        """(edge distance, reach, type) of the closest enemy remembered as seen."""
        best = None
        for p, reach, radius, name, _ in self.seen.values():
            edge = max(0.0, gap(p, radius, u.position, u.radius))
            if best is None or edge - reach < best[0] - best[1]:
                best = (edge, reach, name)
        return best

    def explained(self, u: UnitView, snap: Snapshot) -> bool:
        """Something we can see (or saw a moment ago) could have done it."""
        near = self.nearest_seen(u)
        if near is not None and near[0] <= near[1] + self.explain_extra:
            return True
        now = {e.tag for e in snap.enemies}
        for tag, p in snap.enemy_prev.items():
            if tag in now or tag in self._unseen_before:
                continue  # still here (judged above), or was out of vision then too
            if distance(p, u.position) <= self.explain_gone_radius:
                return True
        reach = self.effect_radius + u.radius
        for effect in snap.effects:
            if any(distance(p, u.position) <= reach for p in effect.positions):
                return True
        return False
