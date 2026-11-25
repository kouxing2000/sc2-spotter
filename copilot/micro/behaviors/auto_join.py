"""auto_join: idle army units near a fight join it (Steven, 2026-11-22: "let them join more 积极").

Not in the design (deviation 51). A fight is a visible enemy army unit that can shoot ground
(not a worker or structure; an overlord scouting near us is no fight) within `fight_range` of
one of our units. An idle own army unit that can shoot ground, within
`join_radius` of such an enemy, gets one ATTACK_ATTACK (attack-move) to that enemy's position; the
lease ends the next step with restore "keep", so the unit carries on fighting on its own.

Never moved:
  - units the human put on hold position (until his next order to them)
  - units the human gave any order within `min_human_quiet_ms` (rule 4): placed on purpose
  - `skip_types` (sieged tanks, burrowed widow mines, sieged liberators)
  - units below `min_health` (low_hp_retreat just pulled them out; do not send them back)
  - workers, structures, flying units, and units that cannot shoot ground
Priority 40: every other micro behavior (retreat 50 and up) wins over it.

Banelings (`threats.banelings`) are never a reason to join or a place to run to: attack-moving
at them undid baneling_split (banelings scenario 2026-11-22: gain 3.8 -> 2.2 with auto_join);
units in range shoot them anyway.

Nor is an enemy whose spot we have no vision of (Snapshot.enemy_unseen: a roach shooting down
from high ground): our units cannot shoot it, and attack-moving at it walked the marines that
unseen_fire had just pulled out of its reach straight back in (kite_amove cliff, 2026-11-25:
lost 3.5 with unseen_fire, 3.0 without; deviation 106).
"""

from __future__ import annotations

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoJoinConfig, ThreatsConfig
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.base import BehaviorBase
from copilot.snapshot import ObservedCommand, Point, Snapshot, UnitView, distance

HOLDPOSITION_HOLD = AbilityId.HOLDPOSITION_HOLD.value


class AutoJoin(BehaviorBase):
    id = "auto_join"

    def __init__(self, cfg: AutoJoinConfig, threats: ThreatsConfig | None = None) -> None:
        super().__init__(cfg)
        self.join = cfg
        self.avoid = frozenset(threats.banelings if threats is not None else ())
        self.skip = frozenset(cfg.skip_types)
        self.holding: set[int] = set()  # the human's last order to these was hold position
        self._fights: tuple[Snapshot, list[UnitView]] | None = None  # this step's

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        if observed.ability_id == HOLDPOSITION_HOLD:
            self.holding.add(tag)
        else:
            self.holding.discard(tag)

    def eligible(self, unit: UnitView, snap: Snapshot) -> bool:
        return (
            unit.is_idle
            and not unit.is_structure
            and not unit.is_flying
            and unit.ground_range > 0
            and unit.type_name not in snap.non_army
            and unit.type_name not in self.skip
            and unit.health_percentage >= self.join.min_health
            and unit.tag not in self.holding
            and snap.alive(unit.tag)
        )

    def fighting_enemies(self, snap: Snapshot) -> list[UnitView]:
        """Visible enemy army units within fight_range of any of our units. Once per step:
        step() asks again for every leased unit (enemies x own units each time)."""
        if self._fights is not None and self._fights[0] is snap:
            return self._fights[1]
        candidates = [
            e
            for e in snap.enemies
            if not e.is_structure
            and e.type_name not in snap.enemy_non_army
            and e.type_name not in self.avoid
            and e.ground_range > 0
            and e.tag not in snap.enemy_unseen
        ]
        ours = [u.position for u in snap.own.values()] if candidates else []
        reach = self.join.fight_range
        fights = [e for e in candidates if any(distance(e.position, p) <= reach for p in ours)]
        self._fights = (snap, fights)
        return fights

    def target(self, unit: UnitView, fights: list[UnitView]) -> Point | None:
        close = [e for e in fights if distance(e.position, unit.position) <= self.join.join_radius]
        if not close:
            return None
        return min(close, key=lambda e: distance(e.position, unit.position)).position

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        idle = [u for u in snap.own.values() if self.eligible(u, snap)]
        fights = self.fighting_enemies(snap) if idle else []
        if not fights:
            return []
        found: list[tuple[float, LeaseRequest]] = []
        for unit in idle:
            spot = self.target(unit, fights)
            if spot is None:
                continue
            d = distance(spot, unit.position)
            found.append((d, self.request(unit.tag, reason=f"fight {d:.1f} away")))
        found.sort(key=lambda item: item[0])  # closest to the fight first
        return [request for _, request in found]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        spot = self.target(unit, self.fighting_enemies(snap))
        return Command.attack_move_to(spot) if spot is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step
