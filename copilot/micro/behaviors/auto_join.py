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
    (at most every `notice_cooldown_s`) when that holds idle units back; not at home (below)
  - in between: as before (join_radius, min_human_quiet_ms)
A group keeps its odds until the ratio is `hysteresis` past the line (matched to the last
step's group within weigh_radius; one not seen for `forget_s` is forgotten).

Never moved:
  - units the human put on hold position (until his next order to them)
  - units the human gave any order within `min_human_quiet_ms` (rule 4): placed on purpose
  - units the human moved away from a fight (a move, a right-click on the ground, taking it
    farther from the nearest enemy army unit) within `moved_hold_s`, a group order too: rule
    4's quiet time left group orders out (since deviation 355 only a group a-move), so a
    retreat ended with the units idle at home,
    the enemy following, and auto_join attack-moving them straight back in (Protoss 2v2
    simtests, 2026-11-25: the copilot side killed 350 to the 2250 it killed with the copilot
    off). A move toward the fight is a plain order (rule 4).
  - `skip_types` (sieged tanks, burrowed widow mines, sieged liberators)
  - units below `min_health` (low_hp_retreat just pulled them out; do not send them back)
  - workers, structures, ground units that cannot shoot ground, flying units without a weapon
    (all of them with `air` off: below); the race's other non-army units (overlords,
    changelings...), queens away from home (below)
Priority 40: every other micro behavior (retreat 50 and up) wins over it. Zerg's auto_inject
(35) takes only idle queens: one auto_join sent is on an attack-move, so an inject waits until
her fight is over (or she is walked back, below); when both want an idle queen in the same
step, auto_join asks first.

Banelings (`threats.banelings`) are never a reason to join or a place to run to: attack-moving
at them undid baneling_split (banelings scenario 2026-11-22: gain 3.8 -> 2.2 with auto_join);
units in range shoot them anyway. They count in the weighing.

Nor is an enemy whose spot we have no vision of (Snapshot.enemy_unseen: a roach shooting down
from high ground): our units cannot shoot it, and attack-moving at it walked the marines that
unseen_fire had just pulled out of its reach straight back in (kite_amove cliff, 2026-11-25:
lost 3.5 with unseen_fire, 3.0 without; deviation 106). It counts in the weighing.

At home (Steven, 2026-12-08: "我的虫族女王离得很近都不主动参加战斗", "附近兵自动加入附近战斗……
女王应该也属于其中一种兵种啊"; copilot/micro/home.py, shared with Zerg's auto_creep):
  - a fight is at home when one of its enemies is within `home_radius` of a finished town hall
    of ours. Losing there holds nobody back: idle units join as in between, and the coach says
    nothing (deviation 221)
  - `home_types` (queens) are not army (RaceProfile.non_army) but join a fight at home: the
    unit and the enemy it would attack-move to within `home_types_radius` of the same finished
    town hall, and, with `home_types_creep`, both standing on creep (Snapshot.ground, the
    game's creep grid this step: one lookup per queen and per fighting enemy), so a queen is
    never sent off creep, nor across the map along a creep highway (Steven, 2026-12-08: "她和
    敌人都在菌毯上"; deviation 231). Their leases are outside rule 5's
    army share (the army count leaves them out too). With `home_types_return`, once nothing is
    left for one to join, it walks back to where it stood (a MOVE; on creep: when the creep
    there is gone, to beside the town hall nearest it): an inject queen is back in
    reach of her hatchery (deviation 220). Not alone into a losing fight at home (Steven,
    2026-12-08: "落单就别去"; deviation 224): with `home_types_alone` off, one goes only when
    another of ours is in that fight or would join it (a unit, an ally's, another queen
    going) or a defense of ours there can shoot it
  - the weighing counts home_types units on our side wherever they are, and, with
    `count_defenses`, our finished defenses that can shoot the group's enemies: ground_range
    for a ground enemy, air_range for a flying one (a spine, a spore against air, a cannon, a
    planetary fortress), a bunker when loaded (its cargo counted as marines: the units inside
    are not in the observation) (deviation 222). The counting is copilot/micro/strength.py's
    (`defends`, `defenses`, `defense`), shared with the coach's plan (deviation 230)

Flying units (Steven, 2026-12-10; deviation 242), with `air`:
  - an idle flying army unit with a weapon (copilot/micro/air.py: the game data's ranges, or
    `threats.weapon_ranges` for a void ray or a carrier, which the data gives none) is
    eligible as a ground one is (quiet time, hold position, moved away, min_health,
    skip_types: an oracle's beam needs switching on). Workers, overlords, overseers,
    observers (non-army), medivacs, warp prisms, ravens, vipers (no weapon) never are
  - it joins only a fight it can shoot into: the enemy it goes for is one its weapon hits (a
    viking: air units; a banshee: ground ones). Besides the fights above, enemy army units
    that shoot only air or have no weapon in the data (a viking, a corruptor, a phoenix; a void
    ray, a carrier) are a fight for our flyers when within fight_range of one of ours they can
    shoot (`air_fights`); ground units never join those (as before). Such an enemy within
    weigh_radius of a fight above is weighed with it; the others make fights of their own
  - not into anti-air that out-ranges it (an enemy unit or structure within weigh_radius of
    the fight whose air range is longer than the flyer's longer range: thors, turrets and
    spores against banshees; vikings against a battlecruiser) unless the fight weighs even
    or winning
  - the weighing: on our side our units that shoot only air count (the shared Strength
    leaves them out: it counts ground weapons) when they can shoot an enemy within
    weigh_radius, idle flyers that would join too; on theirs such enemy units when they can
    shoot one of ours counted there. Without such units the weighing is as before. A void ray
    and a carrier (no weapon in the data) were weighed this way too until deviation 300; now
    the shared Strength counts them by threats.weapon_ranges' ground range, as any ground
    shooter
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoJoinConfig, ThreatsConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.air import Air
from copilot.micro.base import BehaviorBase, Services
from copilot.micro.home import HomeFights, enemy_army
from copilot.micro.strength import Strength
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

EVEN, BETWEEN, LOSING = "even", "between", "losing"
NOTICE = "join_outnumbered"  # config/messages.zh.yaml reminders
SCREEN = "Too many enemies: not joining"  # ASCII (S4)
AT_POST = 2.0  # a home_types unit this close to where it stood is back
BESIDE_HALL = 1.5  # ...its post's creep gone: back to this far beyond the town hall's edge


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
    home: bool = False  # one of its enemies within home_radius of a finished town hall of ours
    near: frozenset[int] = frozenset()  # ours and allies' in it, and the idle ones that would join
    defended: bool = False  # a defense of ours counts in it (can shoot its enemies)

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
        self.home = HomeFights.of_config(cfg, threats)  # the fights, and which are at home
        self.home_types = frozenset(cfg.home_types)
        # a home_types unit sent to a fight -> where it stood (it walks back: home_types_return)
        self.posts: dict[int, Point] = {}
        self._back: dict[int, Point] = {}  # this step's: units sent back to their post
        self._weights = Strength.of_config(cfg, threats)  # how much a unit adds (shared)
        self.holding: set[int] = set()  # the human's last order to these was hold position
        self.moves: dict[int, Move] = {}  # unit -> your last order to it, when a move
        self.moved_hold_loops = seconds_to_loops(cfg.moved_hold_s)
        self.even_quiet_loops = seconds_to_loops(cfg.even_quiet_ms / 1000.0)
        self.forget_loops = seconds_to_loops(cfg.forget_s)
        self.notice_loops = seconds_to_loops(cfg.notice_cooldown_s)
        self.odds: list[Odds] = []  # the last step's fights, weighed
        self.screen: str | None = None
        self._notice: str | None = None
        self._noticed_at: int | None = None
        self.stats = {
            "even": 0,
            "losing": 0,
            "held": 0,
            "far": 0,
            "retreats": 0,
            "home": 0,  # units sent into a losing fight at home (deviation 221)
            "queens": 0,  # home_types units sent into a fight at home (deviation 220)
            "back": 0,  # ...and walked back to where they stood afterwards
            "alone": 0,  # home_types units kept out of a losing fight at home: alone (224)
            "off_creep": 0,  # home_types units an enemy off creep did not draw out (231)
            "air": 0,  # flying units sent into a fight (deviation 242)
            "outranged": 0,  # ...and flyers kept out of one by anti-air that out-ranges them
        }
        self.held_tags: set[int] = set()  # units a losing fight kept out (stats: how many)
        self.off_creep_tags: set[int] = set()  # ...and home_types units an enemy off creep
        self._off_creep_now: set[int] = set()  # this step's: an enemy in reach was off creep
        self.outranged_tags: set[int] = set()  # flyers out-ranging anti-air kept out
        self._outranged_now: set[int] = set()  # this step's
        self._weighed: tuple[Snapshot, dict[int, Odds]] | None = None  # this step's
        self._creep: tuple[Snapshot, dict[int, bool]] | None = None  # this step's: enemy on creep
        self.air = Air.of_config(threats)  # flyers' ranges and the enemy's anti-air (242)
        self._air_fights: tuple[Snapshot, list[UnitView]] | None = None  # this step's

    def wire(self, services: Services) -> None:
        """A fight is weighed by the game data's unit values (deviation 109)."""
        self.value_of = services.value_of

    # ------------------------------------------------------------ your orders

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        if observed.ability_id == HOLDPOSITION_HOLD:
            self.holding.add(tag)
        else:
            self.holding.discard(tag)
        self.posts.pop(tag, None)  # yours now: it stays where you put it
        to = observed.target_point if observed.ability_id in (MOVE_MOVE, SMART) else None
        if to is not None:  # a group order too: rule 4's quiet time is shorter than the hold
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
        if unit.type_name in self.home_types:  # a queen: at home (220), on creep (231)
            if self.post_hall(unit, snap) is None or not self.on_creep(unit.position, snap):
                return False
        elif unit.type_name in snap.non_army:
            return False
        # a ground unit that shoots ground; a flyer with a weapon (deviation 242)
        armed = (
            (self.join.air and self.air.armed(unit)) if unit.is_flying else unit.ground_range > 0
        )
        return (
            not self.moved_recently(unit.tag, snap.loop)
            and unit.is_idle
            and not unit.is_structure
            and armed
            and unit.type_name not in self.skip
            and unit.health_percentage >= self.join.min_health
            and unit.tag not in self.holding
            and snap.alive(unit.tag)
        )

    def post_hall(self, unit: UnitView, snap: Snapshot) -> UnitView | None:
        """The finished town hall of ours a home_types unit is at (within home_types_radius):
        it joins fights at that base only."""
        return self.home.hall_near(unit.position, snap, self.join.home_types_radius)

    def on_creep(self, p: Point, snap: Snapshot) -> bool:
        """Creep there this step (Snapshot.ground: one lookup); always, without
        home_types_creep."""
        return not self.join.home_types_creep or snap.ground.creep(p)

    def enemy_on_creep(self, e: UnitView, snap: Snapshot) -> bool:
        """on_creep for a fighting enemy, looked up once a step (every queen asks)."""
        if not self.join.home_types_creep:
            return True
        if self._creep is None or self._creep[0] is not snap:
            self._creep = (snap, {})
        seen = self._creep[1]
        on = seen.get(e.tag)
        if on is None:
            on = seen[e.tag] = snap.ground.creep(e.position)
        return on

    def _goes_for(self, e: UnitView, hall: UnitView, snap: Snapshot) -> bool:
        """A home_types unit at this town hall may attack-move to this enemy: within
        home_types_radius of the hall, on creep."""
        near = distance(e.position, hall.position) <= self.join.home_types_radius
        return near and self.enemy_on_creep(e, snap)

    def _enemy_army(self, e: UnitView, snap: Snapshot) -> bool:
        return enemy_army(e, snap)

    def fighting_enemies(self, snap: Snapshot) -> list[UnitView]:
        """Visible enemy army units within fight_range of any of our units (copilot/micro/
        home.py). Once per step: step() asks again for every leased unit."""
        return self.home.fighting(snap)

    def air_fights(self, snap: Snapshot) -> list[UnitView]:
        """The fights of our flyers alone (deviation 242): visible enemy army units that
        fighting_enemies leaves out, as they have no ground weapon in the game data, but that
        shoot (air only: a viking, a corruptor, a phoenix; or by threats.weapon_ranges: a void
        ray, a carrier), within fight_range of one of ours they can shoot. Once per step."""
        if not self.join.air:
            return []
        if self._air_fights is not None and self._air_fights[0] is snap:
            return self._air_fights[1]
        candidates = [
            e
            for e in snap.enemies
            if not e.is_structure
            and e.type_name not in snap.enemy_non_army
            and not self._enemy_army(e, snap)
            and self.air.armed(e)
            and e.type_name not in self.avoid
            and e.tag not in snap.enemy_unseen
        ]
        reach = self.join.fight_range
        ours = list(snap.own.values()) if candidates else []
        out = [
            e
            for e in candidates
            if any(
                distance(e.position, u.position) <= reach and self.air.against(e, u) > 0
                for u in ours
            )
        ]
        self._air_fights = (snap, out)
        return out

    def fights_for(self, unit: UnitView, snap: Snapshot) -> list[UnitView]:
        """The fighting enemies this unit may go for: a ground unit every one (as before); a
        flyer those its weapon hits, of both kinds of fight."""
        if not unit.is_flying:
            return self.fighting_enemies(snap)
        return [
            e
            for e in (*self.fighting_enemies(snap), *self.air_fights(snap))
            if self.air.against(unit, e) > 0
        ]

    def outranged(self, unit: UnitView, odds: Odds, snap: Snapshot) -> bool:
        """Enemy anti-air within weigh_radius of the fight shoots farther than this flyer's
        longer range (deviation 242)."""
        mine = self.air.best(unit)
        r = self.join.weigh_radius
        return any(
            self.air.air(a) > mine and distance(a.position, odds.center) <= r
            for a in self.air.anti_air(snap)
        )

    # ------------------------------------------------------------ the weighing

    @property
    def value_of(self) -> Callable[[str], float | None] | None:
        """wire(): a unit type's minerals + gas (GameFacts.values); None in tests. The shared
        weighing's (copilot/micro/strength.py)."""
        return self._weights.value_of

    @value_of.setter
    def value_of(self, value_of: Callable[[str], float | None] | None) -> None:
        self._weights.value_of = value_of

    def strength(self, unit: UnitView) -> float:
        """Minerals + gas times what is left of its health and shields (copilot/micro/
        strength.py, shared with the coach's plan)."""
        return self._weights.of(unit)

    def counts(self, unit: UnitView, non_army: frozenset[str]) -> bool:
        """A unit that adds to its side in a fight, for every race (Strength.counts)."""
        return self._weights.counts(unit, non_army)

    def ours_counts(self, unit: UnitView, snap: Snapshot) -> bool:
        """One of ours that adds to our side: as counts(), and home_types units (queens) that
        can shoot ground, wherever they are (Strength.defends; deviation 222)."""
        return snap.alive(unit.tag) and self._weights.defends(unit, snap.non_army)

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
        # our flyers' own fights (deviation 242): weighed with a fight above within weigh_radius
        # of it (its odds as they are), else fights of their own, after those above
        with_group: dict[int, int] = {}  # enemy tag -> the index of the group it goes with
        main = len(groups)
        for e in self.air_fights(snap):
            at = next(
                (i for i in range(main) if distance(groups[i][0].position, e.position) <= r), None
            )
            if at is not None:
                with_group[e.tag] = at
                continue
            home = next(
                (g for g in groups[main:] if distance(g[0].position, e.position) <= r), None
            )
            if home is None:
                groups.append([e])
            else:
                home.append(e)
        theirs_all = [e for e in snap.enemies if self.counts(e, snap.enemy_non_army)]
        theirs_all += list(snap.enemy_defense)
        ours_all = [u for u in snap.own.values() if self.ours_counts(u, snap)]
        defenses = self._weights.defenses(snap) if groups else []
        allies = [a for a in snap.allies if self.counts(a, NON_ARMY_TYPES)]
        # units the shared counting leaves out (no ground weapon in the data) that shoot: ours,
        # theirs (deviation 242); none without air units of that kind: the weighing as before
        air_ours = [u for u in snap.own.values() if self._air_only(u, snap.non_army, snap)]
        air_theirs = [e for e in snap.enemies if self._air_only(e, snap.enemy_non_army)]
        idle = [u for u in [*ours_all, *air_ours] if self.eligible(u, snap)]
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
                if distance(u.position, center) <= self.join.join_radius and self._may_go(
                    u, group, snap
                ):
                    near.setdefault(u.tag, u)
            if air_ours or air_theirs:
                theirs += self._air_weigh(center, near, air_ours, air_theirs, snap)
            ours = sum(self.strength(u) for u in near.values())
            guard = [
                self._weights.defense(d, group)
                for d in defenses
                if distance(d.position, center) <= r
            ]
            ours += sum(guard)
            last = min(before, key=lambda o: distance(o.center, center), default=None)
            if last is not None and distance(last.center, center) > r:
                last = None
            if last is not None:
                before.remove(last)
            at_home = any(self.home.at_home(e.position, snap) for e in group)
            odds = Odds(center, ours, theirs, BETWEEN, snap.loop, at_home)
            odds.near, odds.defended = frozenset(near), any(g > 0 for g in guard)
            odds.state = self._state(odds.ratio, last.state if last is not None else BETWEEN)
            if odds.state != (last.state if last is not None else None):
                if odds.state == EVEN:
                    self.stats["even"] += 1
                elif odds.state == LOSING:
                    self.stats["losing"] += 1
            now.append(odds)
            for e in group:
                weighed[e.tag] = odds
        for tag, at in with_group.items():
            weighed[tag] = weighed[groups[at][0].tag]
        self.odds = now + before  # the ones not seen this step wait forget_s
        self._weighed = (snap, weighed)
        return weighed

    def _air_only(
        self, u: UnitView, non_army: frozenset[str], snap: Snapshot | None = None
    ) -> bool:
        """A unit that shoots but the shared counting leaves out: army, with a weapon by the
        game data or threats.weapon_ranges, but none against ground in the data (a viking, a
        corruptor, a phoenix); never an uncounted_types one (an interceptor). A void ray and a
        carrier are counted by the shared Strength since deviation 300 (counts: not here).
        `snap`: one of ours, alive in it."""
        if not self.join.air or u.is_structure or u.type_name in non_army or u.ground_range > 0:
            return False
        if u.type_name in self._weights.uncounted or (snap is not None and not snap.alive(u.tag)):
            return False
        return not self.counts(u, non_army) and self.air.armed(u)

    def _air_weigh(
        self,
        center: Point,
        near: dict[int, UnitView],
        air_ours: list[UnitView],
        air_theirs: list[UnitView],
        snap: Snapshot,
    ) -> float:
        """A fight's _air_only units (deviation 242): ours within weigh_radius that can shoot an
        enemy within it go into `near`; theirs within it that can shoot one of `near` are
        returned (their strength, for their side)."""
        r = self.join.weigh_radius
        there = [e for e in snap.enemies if distance(e.position, center) <= r]
        for u in air_ours:
            if distance(u.position, center) <= r and any(self.air.against(u, e) > 0 for e in there):
                near.setdefault(u.tag, u)
        ours = list(near.values())
        return sum(
            self.strength(e)
            for e in air_theirs
            if distance(e.position, center) <= r and any(self.air.against(e, u) > 0 for u in ours)
        )

    def _state(self, ratio: float, before: str) -> str:
        """Even at join_at (until hysteresis below it), losing below hold_below (until
        hysteresis above it), else between."""
        j = self.join
        if ratio >= (j.join_at - j.hysteresis if before == EVEN else j.join_at):
            return EVEN
        if ratio < (j.hold_below + j.hysteresis if before == LOSING else j.hold_below):
            return LOSING
        return BETWEEN

    def _may_go(self, unit: UnitView, group: list[UnitView], snap: Snapshot) -> bool:
        """A home_types unit goes only for an enemy at its own base (post_hall), on creep; a
        flyer only for one its weapon hits (deviation 242); others: any."""
        if unit.is_flying:
            return any(self.air.against(unit, e) > 0 for e in group)
        if unit.type_name not in self.home_types:
            return True
        hall = self.post_hall(unit, snap)
        return hall is not None and any(self._goes_for(e, hall, snap) for e in group)

    def target(self, unit: UnitView, snap: Snapshot) -> tuple[Point, Odds] | None:
        """The closest fighting enemy this unit should join, and its fight's odds; not in a
        fight we are losing away from home; from even_join_radius in one even or winning. A
        home_types unit (a queen) only an enemy within home_types_radius of its own base, on
        creep (home_types_creep). A flyer only an enemy its weapon hits, and not in a fight
        with anti-air that out-ranges it unless even or winning (deviation 242)."""
        weighed = self.weigh(snap)
        hall: UnitView | None = None
        if unit.type_name in self.home_types:
            hall = self.post_hall(unit, snap)
            if hall is None:
                return None
        best: tuple[float, Point, Odds] | None = None
        for e in self.fights_for(unit, snap):
            odds = weighed[e.tag]
            if odds.state == LOSING and not odds.home:
                continue
            if hall is not None and self._alone(unit, odds):
                continue  # a queen alone into a losing fight at home: not (deviation 224)
            if hall is not None and distance(e.position, hall.position) > (
                self.join.home_types_radius
            ):
                continue  # off her base: never chased there
            reach = self.join.even_join_radius if odds.state == EVEN else self.join.join_radius
            d = distance(e.position, unit.position)
            if d > reach:
                continue
            if hall is not None and not self.enemy_on_creep(e, snap):
                self._off_creep_now.add(unit.tag)  # off creep: never chased there (231)
                continue
            if unit.is_flying and odds.state != EVEN and self.outranged(unit, odds, snap):
                self._outranged_now.add(unit.tag)  # anti-air out-ranges it there (242)
                continue
            if best is None or d < best[0]:
                best = (d, e.position, odds)
        return (best[1], best[2]) if best is not None else None

    def _alone(self, unit: UnitView, odds: Odds) -> bool:
        """A losing fight at home where nobody else of ours is or would be (no unit, no ally's,
        no other queen going, no defense that can shoot it): a home_types unit stays out
        unless `home_types_alone` (Steven, 2026-12-08: "落单就别去")."""
        return (
            odds.state == LOSING
            and odds.home
            and not self.join.home_types_alone
            and not odds.defended
            and odds.near <= {unit.tag}
        )

    def _held_back(self, unit: UnitView, snap: Snapshot) -> bool:
        """An idle unit within join_radius of a fight we are losing away from home."""
        weighed = self.weigh(snap)
        return any(
            weighed[e.tag].state == LOSING
            and not weighed[e.tag].home
            and distance(e.position, unit.position) <= self.join.join_radius
            for e in self.fights_for(unit, snap)
        )

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        if self.moves:
            self._note_moves(snap)
        self.odds = [o for o in self.odds if snap.loop - o.loop <= self.forget_loops]
        self._back = {}
        self._off_creep_now = set()
        self._outranged_now = set()
        idle = [u for u in snap.own.values() if self.eligible(u, snap)]
        fights = self.fighting_enemies(snap) if idle else []
        if not fights and any(u.is_flying for u in idle):
            fights = self.air_fights(snap)  # our flyers' own fights (deviation 242)
        found: list[tuple[float, LeaseRequest]] = []
        held = False
        for unit in idle if fights else ():
            aim = self.target(unit, snap)
            if aim is None:
                alone = unit.type_name in self.home_types and any(
                    self._alone(unit, o) for o in self.odds
                )
                self.stats["alone"] += alone
                if unit.tag in self._off_creep_now:  # an enemy in reach, off creep (231)
                    self.off_creep_tags.add(unit.tag)
                    self.stats["off_creep"] = len(self.off_creep_tags)
                if unit.tag in self._outranged_now:  # anti-air out-ranges it there (242)
                    self.outranged_tags.add(unit.tag)
                    self.stats["outranged"] = len(self.outranged_tags)
                if self._held_back(unit, snap):
                    held = True
                    self.held_tags.add(unit.tag)
                continue
            spot, odds = aim
            d = distance(spot, unit.position)
            why = f"fight {d:.1f} away, {odds.state} {odds.ours:.0f} vs {odds.theirs:.0f}"
            if odds.home:
                why += " at home"
            request = self.request(unit.tag, reason=why)
            if odds.state == EVEN:
                request = replace(request, min_human_quiet_loops=self.even_quiet_loops)
                self.stats["far"] += d > self.join.join_radius
            if unit.type_name in self.home_types:  # not army: outside rule 5's army share
                request = replace(request, share=False)
            found.append((d, request))
        if held:
            self.stats["held"] = len(self.held_tags)
            self._want_notice(snap)
        found.sort(key=lambda item: item[0])  # closest to the fight first
        joining = {request.tag for _, request in found}
        return [request for _, request in found] + self._returns(snap, joining)

    def _returns(self, snap: Snapshot, joining: set[int]) -> list[LeaseRequest]:
        """home_types units auto_join sent that are idle with nothing left to join: back to
        where they stood (home_types_return). One already there, gone, or yours: forgotten."""
        out: list[LeaseRequest] = []
        for tag, post in list(self.posts.items()):
            unit = snap.own.get(tag)
            if unit is None or not snap.alive(tag) or not self.join.home_types_return:
                del self.posts[tag]
                continue
            if not unit.is_idle or tag in joining or tag in self.holding:
                continue
            spot = self._on_creep_post(post, snap)
            if spot is None or distance(unit.position, spot) <= AT_POST:
                del self.posts[tag]
                continue
            self.posts[tag] = post = spot
            self._back[tag] = post
            request = self.request(tag, reason=f"back to {post[0]:.1f}, {post[1]:.1f}")
            out.append(replace(request, share=False))
        return out

    def _on_creep_post(self, post: Point, snap: Snapshot) -> Point | None:
        """Where a home_types unit walks back to: where it stood, on creep (it stood on creep
        when sent). The creep there gone (its tumor killed): beside the finished town hall
        nearest it (BESIDE_HALL beyond its edge; a hatchery's own creep); none left: None."""
        if self.on_creep(post, snap):
            return post
        hall = self.home.hall_near(post, snap, self.join.home_types_radius)
        if hall is None:
            return None
        hx, hy = hall.position
        dx, dy = post[0] - hx, post[1] - hy
        gap = math.hypot(dx, dy) or 1.0
        out = hall.radius + BESIDE_HALL
        return (hx + dx / gap * out, hy + dy / gap * out)

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        post = self._back.get(unit.tag)
        if post is not None:
            self.posts.pop(unit.tag, None)
            self.stats["back"] += 1
            return Command(MOVE_MOVE, target_point=post)
        aim = self.target(unit, snap)
        if aim is None:
            return None
        spot, odds = aim
        if unit.type_name in self.home_types:
            self.stats["queens"] += 1
            if self.join.home_types_return:
                self.posts.setdefault(unit.tag, unit.position)  # where it stood first
        if odds.state == LOSING and odds.home:
            self.stats["home"] += 1
        self.stats["air"] += unit.is_flying
        return Command.attack_move_to(spot)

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
            f"{s['retreats']} of your retreats left alone; at home {s['home']} sent into "
            f"losing fights, queens sent {s['queens']} times ({s['back']} walked back, "
            f"{s['alone']} kept out alone, {s['off_creep']} not drawn off creep); flyers "
            f"sent {s['air']} times ({s['outranged']} kept off anti-air that out-ranges them)",
        }
