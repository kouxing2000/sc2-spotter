"""Where a building should not go now (Steven, 2026-12-14: "如果我们的建筑能被敌人轻易打到, 我们的
农民却一直孜孜不倦地在同一个位置修房子", then "三个都改"; deviation 295). copilot/macro/placement.py
asks it about every spot it hands out: auto_supply's supply building, auto_step's buildings and
townhall, Protoss's pylons (copilot/races/protoss_supply.py).

His game (runs/20261214-204641, Terran vs Zerg): from 8:32 to 12:00 auto_supply sent depots to
the same few spots again and again ((27, 54) 10 times, (27, 51) 9, (24, 54) 6); each was shot
while being built and auto_cancel cancelled it ("SUPPLYDEPOT dies in 0.9 s; cancel keeps 75"),
and the next one went to the same spot, more than 15 times.

Two rules (macro.placement; `safe: false` turns both off):
  lost   a building of ours lost in the last `avoid_lost_s` (60 s): no new one within
         `avoid_radius` (6) of where it stood. Lost: a structure gone from the observation
         (destroyed or cancelled: the lease manager sees both as "unit_died", and SC2 removes a
         cancelled one as it removes a destroyed one) that lost hit points within HURT_S before
         it went. auto_cancel cancels only a building that is losing them fast (dying), so its
         cancels count; one you cancel yourself in peace does not. `watch` each step (the
         pipeline), which emits a `building_lost` event for each.
  enemy  a visible enemy that hits ground (not a worker): no building whose center is within
         its range + its radius + the building's half (SC2 measures range edge to edge) +
         `threat_margin` (2). Its range: the game data's ground weapon (UnitView.ground_range),
         threats.weapon_ranges for one the data gives none (a bunker), and for a ravager its
         Corrosive Bile (the game data's cast range once read; BILE_RANGE until then): a bile
         kills a depot being built from 9 away, beyond its weapon's 6.
A spot either rule turns away is not asked of the game; the placement event counts them
(`unsafe`). No safe spot: auto_supply's wider ring, else nothing (the behavior asks again a
moment later): never an unsafe spot.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from copilot.config import PlacementConfig
from copilot.snapshot import WORKERS, Point, Snapshot

__all__ = ["BILE_RANGE", "GROUND_CASTS", "HURT_S", "Danger", "Lost", "SpotCheck", "Threat"]

HURT_S = 5.0  # a structure gone this soon after it lost hit points was lost, not cancelled in peace
BILE_RANGE = 9.0  # Corrosive Bile's cast range until the game data's is read (auto_bile's 9.0)
# an enemy whose reach on a building is a cast beyond its weapon: type -> the AbilityId's name
# (rule 3: checked against burnysc2 in tests/test_danger.py)
GROUND_CASTS = {"RAVAGER": "EFFECT_CORROSIVEBILE"}  # 2338
# spread on purpose and lost anywhere (a scan, a detector): not a danger to a building's spot
NOT_LOST = frozenset({"CREEPTUMOR", "CREEPTUMORQUEEN", "CREEPTUMORBURROWED"})


@dataclass(frozen=True)
class Lost:
    """A building of ours lost: when (game seconds), where it stood, what it was."""

    at: float
    spot: Point
    type_name: str


@dataclass(frozen=True)
class Threat:
    """A visible enemy that hits ground: a building's center within `reach` + its half is in
    range (`reach`: its range + its radius + threat_margin)."""

    position: Point
    reach: float
    type_name: str


class SpotCheck:
    """One placement query's judge, for a building `half` wide: `why` a spot is not safe
    ("lost", "enemy") or None. Calling it says whether a spot is safe and counts what it turns
    away (`counts`, shared with its Danger for the placement event)."""

    def __init__(
        self,
        lost: list[Point],
        radius: float,
        threats: list[Threat],
        half: float,
        counts: Counter[str] | None = None,
    ) -> None:
        self.lost, self.radius, self.threats, self.half = lost, radius, threats, half
        self.counts: Counter[str] = counts if counts is not None else Counter()

    def why(self, spot: Point) -> str | None:
        if any(math.dist(spot, p) < self.radius for p in self.lost):
            return "lost"
        if any(math.dist(spot, t.position) <= t.reach + self.half for t in self.threats):
            return "enemy"
        return None

    def __call__(self, spot: Point) -> bool:
        reason = self.why(spot)
        if reason is not None:
            self.counts[reason] += 1
        return reason is None

    def keep(self, spots: Iterable[Point]) -> list[Point]:
        """The safe ones, in their order."""
        return [p for p in spots if self(p)]


class Danger:
    """The copilot's memory of buildings lost, and the enemies in reach now (module docstring).
    One per game (the pipeline's `danger`)."""

    def __init__(
        self, cfg: PlacementConfig, weapon_ranges: Mapping[str, tuple[float, float]] | None = None
    ) -> None:
        self.cfg = cfg
        self.weapon_ranges = dict(weapon_ranges or {})
        # type -> a cast's range on the ground (placement reads the game data's once: read_casts)
        self.casts: dict[str, float] = dict.fromkeys(GROUND_CASTS, BILE_RANGE)
        self.casts_read = False
        self.lost: list[Lost] = []  # within avoid_lost_s, oldest first
        self.lost_total = 0  # this game (the summary's numbers are the events')
        # tag -> (where, type, hit points, game seconds it last lost some): own structures now
        self._seen: dict[int, tuple[Point, str, float, float]] = {}
        self.counts: Counter[str] = Counter()  # spots turned away since `fresh_counts`

    def watch(self, snap: Snapshot) -> list[Lost]:
        """Each step: the own structures and their hit points; one gone (not in the observation,
        or dead) that lost hit points within HURT_S before is lost. The new ones."""
        now = snap.time
        seen: dict[int, tuple[Point, str, float, float]] = {}
        for u in snap.own.values():
            if not u.is_structure or u.tag in snap.dead or u.type_name in NOT_LOST:
                continue
            hp = u.hit_points
            before = self._seen.get(u.tag)
            hurt = -math.inf if before is None else before[3]
            if before is not None and hp < before[2] - 1e-6:
                hurt = now
            seen[u.tag] = (u.position, u.type_name, hp, hurt)
        new = [
            Lost(now, where, name)
            for tag, (where, name, _, hurt) in self._seen.items()
            if tag not in seen
            and (tag not in snap.own or tag in snap.dead)  # gone, not turned into a unit
            and now - hurt <= HURT_S
        ]
        self._seen = seen
        keep = self.cfg.avoid_lost_s
        self.lost = [x for x in self.lost if now - x.at <= keep] + new
        self.lost_total += len(new)
        return new

    def hurt_lately(self, tag: int, now: float) -> bool:
        """An own structure lost hit points within HURT_S (auto_supply's half-built depot with
        no SCV: not finished while something hits it, seen or not; deviation 299)."""
        seen = self._seen.get(tag)
        return seen is not None and now - seen[3] <= HURT_S

    def reach(self, type_name: str, ground_range: float) -> float:
        """How far an enemy of this type hits ground (0: it does not)."""
        listed = self.weapon_ranges.get(type_name, (0.0, 0.0))[0]
        return max(ground_range, listed, self.casts.get(type_name, 0.0))

    def threats(self, snap: Snapshot) -> list[Threat]:
        """The visible enemies that hit ground (units and defenses; not workers)."""
        margin = self.cfg.threat_margin
        out = []
        for e in (*snap.enemies, *snap.enemy_defense):
            if e.type_name in WORKERS:
                continue  # a worker's hits do not stop a building
            reach = self.reach(e.type_name, e.ground_range)
            if reach > 0:
                out.append(Threat(e.position, reach + e.radius + margin, e.type_name))
        return out

    def check(self, snap: Snapshot | None, half: float) -> SpotCheck:
        """The judge for one query: the lost spots (the lost rule off when avoid_lost_s or
        avoid_radius is 0) and the threats in `snap` (none without one)."""
        c = self.cfg
        on = c.avoid_lost_s > 0 and c.avoid_radius > 0
        lost = [x.spot for x in self.lost] if on else []
        threats = self.threats(snap) if snap is not None else []
        return SpotCheck(lost, c.avoid_radius, threats, half, self.counts)

    def fresh_counts(self) -> None:
        """A new placement query: its counts start from none."""
        self.counts.clear()
