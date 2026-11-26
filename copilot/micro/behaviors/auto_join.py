"""auto_join: idle army units near a fight join it (Steven, 2026-11-22: "let them join more 积极").

Not in the design (deviation 51). A fight is a visible enemy army unit that can shoot ground
(not a worker or structure; an overlord scouting near us is no fight) within `fight_range` of
one of our units. An idle own army unit that can shoot ground, within `join_radius` of such an
enemy, gets one ATTACK_ATTACK (attack-move) to that enemy's position; the lease ends the next
step with restore "keep", so the unit carries on fighting on its own.

The fight is weighed first (Steven, 2026-11-25: "auto join can be flexible, sometimes, if
there are too many enemies, then avoid battle, but if this is an even or winning trend then can
join battle soon"; deviation 109). The fighting enemies are grouped (within `weigh_radius` of
each other); for each group, ours is our army and our allies' within `weigh_radius` of its
center plus the idle units that would join (within `join_radius`), theirs the enemy army and
defenses within it; each unit counts its minerals + gas (the game data) times what is left of
its health and shields. The same for every race (Steven: "this can be a common practice for
all races"): `counts` says which units add to a side (healers, casters and burrowed mines do,
via `support_types`; workers only when sent to attack), `strength` how much.
  - even or winning (ours / theirs at least `join_at`): idle units join from
    `even_join_radius`, and rule 4 holds a unit you ordered only `even_quiet_ms`
  - losing (below `hold_below`): nobody joins, and the coach says "too many enemies" once
    (at most every `notice_cooldown_s`) when that holds idle units back
  - in between: as before (join_radius, min_human_quiet_ms)
A group keeps its odds until the ratio is `hysteresis` past the line (matched to the last
step's group within weigh_radius; one not seen for `forget_s` is forgotten).

Never moved:
  - units the human put on hold position (until his next order to them)
  - units the human gave any order within `min_human_quiet_ms` (rule 4): placed on purpose
  - units the human moved away from a fight (a move, a right-click on the ground, taking it
    farther from the nearest enemy army unit) within `moved_hold_s`, a group order too: rule
    4's quiet time leaves group orders out, so a retreat ended with the units idle at home,
    the enemy following, and auto_join attack-moving them straight back in (Protoss 2v2
    simtests, 2026-11-25: the copilot side killed 350 to the 2250 it killed with the copilot
    off). A move toward the fight is a plain order (rule 4).
  - `skip_types` (sieged tanks, burrowed widow mines, sieged liberators)
  - units below `min_health` (low_hp_retreat just pulled them out; do not send them back)
  - workers, structures, flying units, and units that cannot shoot ground
Priority 40: every other micro behavior (retreat 50 and up) wins over it.

Banelings (`threats.banelings`) are never a reason to join or a place to run to: attack-moving
at them undid baneling_split (banelings scenario 2026-11-22: gain 3.8 -> 2.2 with auto_join);
units in range shoot them anyway. They count in the weighing.

Nor is an enemy whose spot we have no vision of (Snapshot.enemy_unseen: a roach shooting down
from high ground): our units cannot shoot it, and attack-moving at it walked the marines that
unseen_fire had just pulled out of its reach straight back in (kite_amove cliff, 2026-11-25:
lost 3.5 with unseen_fire, 3.0 without; deviation 106). It counts in the weighing.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoJoinConfig, ThreatsConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.base import BehaviorBase
from copilot.snapshot import (
    NON_ARMY_TYPES,
    ObservedCommand,
    Point,
    Snapshot,
    UnitView,
    distance,
)

HOLDPOSITION_HOLD = AbilityId.HOLDPOSITION_HOLD.value
MOVE_MOVE = AbilityId.MOVE_MOVE.value
SMART = AbilityId.SMART.value  # a right-click: on the ground, a move
ATTACKS = frozenset({AbilityId.ATTACK.value, AbilityId.ATTACK_ATTACK.value})  # a worker sent in

EVEN, BETWEEN, LOSING = "even", "between", "losing"
NOTICE = "join_outnumbered"  # config/messages.zh.yaml reminders
SCREEN = "Too many enemies: not joining"  # ASCII (S4)


@dataclass
class Move:
    """Your move to a unit: where to, where the unit stood (the next snapshot), and whether
    it was away from the fight: None until an enemy army unit is in reach of that spot."""

    loop: int
    to: Point
    start: Point | None = None
    away: bool | None = None


@dataclass
class Odds:
    """One fight's weighing, kept for the next step (hysteresis)."""

    center: Point
    ours: float
    theirs: float
    state: str
    loop: int

    @property
    def ratio(self) -> float:
        return self.ours / self.theirs if self.theirs > 0 else float("inf")


class AutoJoin(BehaviorBase):
    id = "auto_join"

    def __init__(self, cfg: AutoJoinConfig, threats: ThreatsConfig | None = None) -> None:
        super().__init__(cfg)
        self.join = cfg
        self.avoid = frozenset(threats.banelings if threats is not None else ())
        self.skip = frozenset(cfg.skip_types)
        self.support = frozenset(cfg.support_types)
        self.uncounted = frozenset(cfg.uncounted_types)
        self.holding: set[int] = set()  # the human's last order to these was hold position
        self.moves: dict[int, Move] = {}  # unit -> your last order to it, when a move
        self.moved_hold_loops = seconds_to_loops(cfg.moved_hold_s)
        self.even_quiet_loops = seconds_to_loops(cfg.even_quiet_ms / 1000.0)
        self.forget_loops = seconds_to_loops(cfg.forget_s)
        self.notice_loops = seconds_to_loops(cfg.notice_cooldown_s)
        # the pipeline: a unit type's minerals + gas (GameFacts.values); None in tests
        self.value_of: Callable[[str], float | None] | None = None
        self.odds: list[Odds] = []  # the last step's fights, weighed
        self.screen: str | None = None
        self._notice: str | None = None
        self._noticed_at: int | None = None
        self.stats = {"even": 0, "losing": 0, "held": 0, "far": 0, "retreats": 0}
        self.held_tags: set[int] = set()  # units a losing fight kept out (stats: how many)
        self._fights: tuple[Snapshot, list[UnitView]] | None = None  # this step's
        self._weighed: tuple[Snapshot, dict[int, Odds]] | None = None  # this step's

    # ------------------------------------------------------------ your orders

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        if observed.ability_id == HOLDPOSITION_HOLD:
            self.holding.add(tag)
        else:
            self.holding.discard(tag)
        to = observed.target_point if observed.ability_id in (MOVE_MOVE, SMART) else None
        if to is not None:  # a group order too: rule 4's quiet time leaves those out
            self.moves[tag] = Move(loop, to)
        else:
            self.moves.pop(tag, None)

    def _note_moves(self, snap: Snapshot) -> None:
        """Each move: away from the fight if it takes the unit farther from the nearest enemy
        army unit than the spot it stood on just after your order. Decided at the first step
        an enemy is in reach of that spot (join scenario 2026-11-25: the enemy was not in the
        observation yet the step your order was; the move counted as none, and auto_join took
        2 of the 3 units back in)."""
        for tag, move in list(self.moves.items()):
            if snap.loop - move.loop > self.moved_hold_loops:
                del self.moves[tag]
                continue
            unit = snap.own.get(tag)
            if move.away is not None or unit is None:
                continue
            if move.start is None:
                move.start = unit.position
            near = self._nearest_enemy(move.start, snap)
            if near is None:
                continue
            move.away = distance(move.to, near) > distance(move.start, near)
            if move.away:
                self.stats["retreats"] += 1

    def _nearest_enemy(self, p: Point, snap: Snapshot) -> Point | None:
        army = [e.position for e in snap.enemies if self._enemy_army(e, snap)]
        reach = self.join.join_radius + self.join.fight_range
        close = [e for e in army if distance(e, p) <= reach]
        return min(close, key=lambda e: distance(e, p)) if close else None

    def moved_recently(self, tag: int, loop: int) -> bool:
        """You moved this unit away from a fight (a retreat) within moved_hold_s."""
        move = self.moves.get(tag)
        return move is not None and bool(move.away) and loop - move.loop <= self.moved_hold_loops

    # ------------------------------------------------------------ who and where

    def eligible(self, unit: UnitView, snap: Snapshot) -> bool:
        return (
            not self.moved_recently(unit.tag, snap.loop)
            and unit.is_idle
            and not unit.is_structure
            and not unit.is_flying
            and unit.ground_range > 0
            and unit.type_name not in snap.non_army
            and unit.type_name not in self.skip
            and unit.health_percentage >= self.join.min_health
            and unit.tag not in self.holding
            and snap.alive(unit.tag)
        )

    def _enemy_army(self, e: UnitView, snap: Snapshot) -> bool:
        return not e.is_structure and e.type_name not in snap.enemy_non_army and e.ground_range > 0

    def fighting_enemies(self, snap: Snapshot) -> list[UnitView]:
        """Visible enemy army units within fight_range of any of our units. Once per step:
        step() asks again for every leased unit (enemies x own units each time)."""
        if self._fights is not None and self._fights[0] is snap:
            return self._fights[1]
        candidates = [
            e
            for e in snap.enemies
            if self._enemy_army(e, snap)
            and e.type_name not in self.avoid
            and e.tag not in snap.enemy_unseen
        ]
        ours = [u.position for u in snap.own.values()] if candidates else []
        reach = self.join.fight_range
        fights = [e for e in candidates if any(distance(e.position, p) <= reach for p in ours)]
        self._fights = (snap, fights)
        return fights

    # ------------------------------------------------------------ the weighing

    def strength(self, unit: UnitView) -> float:
        """Minerals + gas (the game data; free units free_value, types it lacks
        unknown_value) times what is left of its health and shields."""
        value = self.value_of(unit.type_name) if self.value_of is not None else None
        if value is None:
            value = self.join.unknown_value
        elif value <= 0:
            value = self.join.free_value
        full = unit.health_max + unit.shield_max
        if full <= 0:
            return value * max(unit.health_percentage, 0.0)
        left = unit.health_percentage * unit.health_max + min(unit.shield, unit.shield_max)
        return value * max(left / full, 0.0)

    def counts(self, unit: UnitView, non_army: frozenset[str]) -> bool:
        """A unit that adds to its side in a fight, for every race: one that can shoot ground
        (a sieged tank, a burrowed lurker; not a burrowed roach: no weapon while burrowed) or
        a support unit (support_types: medivac, high templar, infestor, a burrowed mine...);
        a worker only when it was sent to attack (our own: enemy orders are not seen); never
        a structure (enemy defenses are counted apart) or uncounted_types."""
        if unit.is_structure or unit.type_name in self.uncounted:
            return False
        if unit.type_name in non_army:
            order = unit.order
            return order is not None and order.ability_id in ATTACKS
        return unit.ground_range > 0 or unit.type_name in self.support

    def weigh(self, snap: Snapshot) -> dict[int, Odds]:
        """Fighting enemy tag -> its fight's odds, once per step."""
        if self._weighed is not None and self._weighed[0] is snap:
            return self._weighed[1]
        fights = self.fighting_enemies(snap)
        r = self.join.weigh_radius
        groups: list[list[UnitView]] = []
        for e in fights:
            home = next((g for g in groups if distance(g[0].position, e.position) <= r), None)
            if home is None:
                groups.append([e])
            else:
                home.append(e)
        theirs_all = [e for e in snap.enemies if self.counts(e, snap.enemy_non_army)]
        theirs_all += list(snap.enemy_defense)
        ours_all = [
            u for u in snap.own.values() if self.counts(u, snap.non_army) and snap.alive(u.tag)
        ]
        allies = [a for a in snap.allies if self.counts(a, NON_ARMY_TYPES)]
        idle = [u for u in ours_all if self.eligible(u, snap)]
        before = [o for o in self.odds if snap.loop - o.loop <= self.forget_loops]
        weighed: dict[int, Odds] = {}
        now: list[Odds] = []
        for group in groups:
            cx = sum(e.position[0] for e in group) / len(group)
            cy = sum(e.position[1] for e in group) / len(group)
            center = (cx, cy)
            theirs = sum(self.strength(e) for e in theirs_all if distance(e.position, center) <= r)
            near = {u.tag: u for u in [*ours_all, *allies] if distance(u.position, center) <= r}
            for u in idle:  # the ones that would join
                if distance(u.position, center) <= self.join.join_radius:
                    near.setdefault(u.tag, u)
            ours = sum(self.strength(u) for u in near.values())
            last = min(before, key=lambda o: distance(o.center, center), default=None)
            if last is not None and distance(last.center, center) > r:
                last = None
            if last is not None:
                before.remove(last)
            odds = Odds(center, ours, theirs, BETWEEN, snap.loop)
            odds.state = self._state(odds.ratio, last.state if last is not None else BETWEEN)
            if odds.state != (last.state if last is not None else None):
                if odds.state == EVEN:
                    self.stats["even"] += 1
                elif odds.state == LOSING:
                    self.stats["losing"] += 1
            now.append(odds)
            for e in group:
                weighed[e.tag] = odds
        self.odds = now + before  # the ones not seen this step wait forget_s
        self._weighed = (snap, weighed)
        return weighed

    def _state(self, ratio: float, before: str) -> str:
        """Even at join_at (until hysteresis below it), losing below hold_below (until
        hysteresis above it), else between."""
        j = self.join
        if ratio >= (j.join_at - j.hysteresis if before == EVEN else j.join_at):
            return EVEN
        if ratio < (j.hold_below + j.hysteresis if before == LOSING else j.hold_below):
            return LOSING
        return BETWEEN

    def target(self, unit: UnitView, snap: Snapshot) -> tuple[Point, Odds] | None:
        """The closest fighting enemy this unit should join, and its fight's odds; not in a
        fight we are losing; from even_join_radius in one even or winning."""
        weighed = self.weigh(snap)
        best: tuple[float, Point, Odds] | None = None
        for e in self.fighting_enemies(snap):
            odds = weighed[e.tag]
            if odds.state == LOSING:
                continue
            reach = self.join.even_join_radius if odds.state == EVEN else self.join.join_radius
            d = distance(e.position, unit.position)
            if d <= reach and (best is None or d < best[0]):
                best = (d, e.position, odds)
        return (best[1], best[2]) if best is not None else None

    def _held_back(self, unit: UnitView, snap: Snapshot) -> bool:
        """An idle unit within join_radius of a fight we are losing."""
        weighed = self.weigh(snap)
        return any(
            weighed[e.tag].state == LOSING
            and distance(e.position, unit.position) <= self.join.join_radius
            for e in self.fighting_enemies(snap)
        )

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        if self.moves:
            self._note_moves(snap)
        self.odds = [o for o in self.odds if snap.loop - o.loop <= self.forget_loops]
        idle = [u for u in snap.own.values() if self.eligible(u, snap)]
        fights = self.fighting_enemies(snap) if idle else []
        if not fights:
            return []
        found: list[tuple[float, LeaseRequest]] = []
        held = False
        for unit in idle:
            aim = self.target(unit, snap)
            if aim is None:
                if self._held_back(unit, snap):
                    held = True
                    self.held_tags.add(unit.tag)
                continue
            spot, odds = aim
            d = distance(spot, unit.position)
            why = f"fight {d:.1f} away, {odds.state} {odds.ours:.0f} vs {odds.theirs:.0f}"
            request = self.request(unit.tag, reason=why)
            if odds.state == EVEN:
                request = replace(request, min_human_quiet_loops=self.even_quiet_loops)
                self.stats["far"] += d > self.join.join_radius
            found.append((d, request))
        if held:
            self.stats["held"] = len(self.held_tags)
            self._want_notice(snap)
        found.sort(key=lambda item: item[0])  # closest to the fight first
        return [request for _, request in found]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        aim = self.target(unit, snap)
        return Command.attack_move_to(aim[0]) if aim is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    # ------------------------------------------------------------ the coach's line

    def _want_notice(self, snap: Snapshot) -> None:
        at = self._noticed_at
        if at is not None and snap.loop - at < self.notice_loops:
            return
        self._noticed_at = snap.loop
        self._notice = NOTICE

    def notice(self, snap: Snapshot) -> str | None:
        """A reminder key when a losing fight holds idle units back (the pipeline speaks it)."""
        key, self._notice = self._notice, None
        self.screen = SCREEN if key is not None else None
        return key

    def report(self) -> dict[str, Any]:
        s = self.stats
        return {
            **s,
            "line": f"auto_join: {s['even']} even fights, {s['losing']} losing ones, "
            f"{s['held']} held back, {s['far']} joined from farther, "
            f"{s['retreats']} of your retreats left alone",
        }
