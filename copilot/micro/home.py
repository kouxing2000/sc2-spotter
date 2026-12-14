"""A fight at our own base (Steven, 2026-12-08: "我的虫族女王离得很近都不主动参加战斗", "附近兵
自动加入附近战斗……女王应该也属于其中一种兵种啊"; deviations 220-223).

One test, shared by auto_join (copilot/micro/behaviors/auto_join.py: a losing fight at home is
still defended, queens join there) and Zerg's auto_creep (copilot/races/zerg_creep.py: no queen
goes to place a tumor while it lasts, a walk home is an attack-move):

  fighting   a visible enemy army unit (not a structure, not one of the opponent's non-army
             types, one that can shoot ground; not a baneling, `threats.banelings`, and not one
             we have no vision of, Snapshot.enemy_unseen) within auto_join's `fight_range` of a
             unit or building of ours
  at home    within auto_join's `home_radius` of one of our finished town halls on the ground
             (any race's: copilot.teams.TOWNHALLS)

The numbers are auto_join's (behaviors.auto_join), so both see the same fights, also with
auto_join switched off. Each instance keeps this step's answers (a call per unit is cheap).
"""

from __future__ import annotations

from collections.abc import Iterable

from copilot.config import AutoJoinConfig, ThreatsConfig
from copilot.snapshot import Point, Snapshot, UnitView, distance
from copilot.spatial import Near
from copilot.teams import TOWNHALLS

__all__ = ["HALLS", "HomeFights", "enemy_army"]

HALLS = TOWNHALLS - {"COMMANDCENTERFLYING", "ORBITALCOMMANDFLYING"}  # on the ground


def enemy_army(e: UnitView, snap: Snapshot) -> bool:
    """An enemy unit that fights: no structure, not the opponent's non-army, shoots ground."""
    return not e.is_structure and e.type_name not in snap.enemy_non_army and e.ground_range > 0


class HomeFights:
    def __init__(self, fight_range: float, home_radius: float, avoid: Iterable[str] = ()) -> None:
        self.fight_range = fight_range
        self.home_radius = home_radius
        self.avoid = frozenset(avoid)  # never a reason for a fight (banelings)
        self._fights: tuple[Snapshot, list[UnitView]] | None = None
        self._halls: tuple[Snapshot, list[UnitView]] | None = None

    @classmethod
    def of_config(cls, cfg: AutoJoinConfig, threats: ThreatsConfig | None = None) -> HomeFights:
        """auto_join's numbers (behaviors.auto_join) and the banelings of `threats`."""
        avoid = threats.banelings if threats is not None else ()
        return cls(cfg.fight_range, cfg.home_radius, avoid)

    def fighting(self, snap: Snapshot) -> list[UnitView]:
        """The visible enemy army units within fight_range of any of ours (module docstring)."""
        if self._fights is not None and self._fights[0] is snap:
            return self._fights[1]
        candidates = [
            e
            for e in snap.enemies
            if enemy_army(e, snap)
            and e.type_name not in self.avoid
            and e.tag not in snap.enemy_unseen
        ]
        if not candidates:
            self._fights = (snap, [])
            return []
        # ours by grid cell: only those near an enemy are measured (deviation 283)
        ours = Near((u.position for u in snap.own.values()), self.fight_range)
        fights = [e for e in candidates if ours.any_within(e.position)]
        self._fights = (snap, fights)
        return fights

    def halls(self, snap: Snapshot) -> list[UnitView]:
        """Our finished town halls on the ground."""
        if self._halls is not None and self._halls[0] is snap:
            return self._halls[1]
        halls = [
            u
            for u in snap.own.values()
            if u.type_name in HALLS and u.build_progress >= 1.0 and snap.alive(u.tag)
        ]
        self._halls = (snap, halls)
        return halls

    def hall_near(self, p: Point, snap: Snapshot, radius: float | None = None) -> UnitView | None:
        """The nearest of our finished town halls within `radius` (home_radius) of p."""
        reach = self.home_radius if radius is None else radius
        near = [(distance(h.position, p), h.tag, h) for h in self.halls(snap)]
        best = min((x for x in near if x[0] <= reach), default=None)
        return best[2] if best is not None else None

    def at_home(self, p: Point, snap: Snapshot) -> bool:
        return self.hall_near(p, snap) is not None

    def any(self, snap: Snapshot) -> bool:
        """A fight at home now: one of the fighting enemies is at home."""
        if not self.halls(snap):
            return False
        return any(self.at_home(e.position, snap) for e in self.fighting(snap))
