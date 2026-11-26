"""kite: stutter-step (Steven, 2026-11-23: ranged units "打一下就退一下" and "别人退了你就往上打";
best "在我方兵少对方兵多的情况下" or against "近程的"). Deviation 93.

  units    own ground army units with a ground weapon of at least `min_range` (game data)
  when     every enemy that can hit ground within `engage_radius` is one this unit can kite:
           our ground range beats its range by `range_margin`, and it is not faster than us
           (its speed: the game data's, or the fastest that type was seen moving in the last
           `speed_memory_s`: speedlings, creep, stim). So: melee units and shorter-ranged ones
           that cannot catch up; nothing is written per unit. An enemy that out-ranges us, or
           one as fast as... faster than us, ends it: low_hp_retreat and blink_back look after
           the rest. Starts once the nearest enemy is within our range + `start_extra` (3: before
           auto_join a-moves the unit and holds it for the lease cooldown).
  step     the weapon cooling down (`weapon_cooldown` above `ready_loops`) and the nearest enemy
           closer than our range - `keep_distance`: a move `back_step` away from the enemies,
           leaning toward the own army (`toward_army`), never closer to any enemy, on pathable
           ground. The weapon ready: attack the enemy in range with the least health left, or,
           with none in range (they backed off), follow up: attack the nearest, unless that is
           beyond `leash` from where the fight started, within enemy static defense range +
           `defense_margin` (a bunker counts `bunker_range`), or into enemies with more than
           `force_ratio` times the health we have near us.
  done     no enemy near, or one that cannot be kited (it out-ranges or outruns us), or beyond
           the leash with nothing in range, or none near that we can shoot
  targets  only enemies we can shoot: not burrowed, not invulnerable (UnitView.invulnerable:
           a stasis ward, the Nexus's; and one the game refused as a target, CantTarget*,
           for `refused_target_s`), and on a spot we have vision of
           (`snap.enemy_unseen`). A roach shooting down from high ground we cannot see is in
           the observation, but SC2 does not carry out an attack ordered on it (it turns it
           into an attack on a point, with no echo: simtest 2026-11-24, deviation 104). It
           still counts as a threat (we step back from it), it is never attacked, and with
           only such enemies near, kite does not start (nothing to trade with).
  default  priority 45 (below every other micro behavior), at most 12 s, restore "prior" (the
           order the human gave goes on: an a-move)

One command when the cycle turns (fired: back; ready: attack); a repeated one is not re-sent
(the pipeline's reissue rule), so a unit gets about two commands per weapon cooldown. Leases do
not count in rule 5's army share by default (`army_share`): kiting keeps the human's attack
going, and four stalkers could not kite together otherwise. A human group order (3+ units) keeps
the lease and is restored at the end; an order to 1-2 units takes them back (the lease rules).
"""

from __future__ import annotations

from sc2.ids.ability_id import AbilityId

from copilot.config import KiteConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.base import BehaviorBase
from copilot.micro.geometry import add, away_from, normalize, safe_point, scale, sub
from copilot.snapshot import Point, Snapshot, UnitView, distance

ATTACK_ATTACK = AbilityId.ATTACK_ATTACK.value
LOOPS_PER_SECOND = 22.4
IMPLAUSIBLE = 2.5  # a "speed" over this times the data's is a blink or a teleport: not a speed
IN_RANGE_SLACK = 0.1


def edge_distance(a: UnitView, b: UnitView) -> float:
    """Edge to edge, as SC2 measures weapon range."""
    return max(0.0, distance(a.position, b.position) - a.radius - b.radius)


def hit_points(u: UnitView) -> float:
    return u.health_percentage * u.health_max + u.shield


class Kite(BehaviorBase):
    id = "kite"

    def __init__(self, cfg: KiteConfig) -> None:
        super().__init__(cfg)
        self.kite = cfg
        self.in_army_share = cfg.army_share
        self.memory_loops = seconds_to_loops(cfg.speed_memory_s)
        self.seen_speed: dict[str, tuple[float, int]] = {}  # enemy type -> (fastest, loop)
        self.anchor: dict[int, tuple[Point, int]] = {}  # unit -> (where its lease began, start)
        self._observed = -1
        self._last_loop: int | None = None
        self.refused: dict[int, int] = {}  # enemy -> loop: refused as a target until then
        self.refused_loops = seconds_to_loops(cfg.refused_target_s)

    # ------------------------------------------------------------ what the enemy can do

    def observe(self, snap: Snapshot) -> None:
        """How fast each enemy type was seen moving (once per step)."""
        if snap.loop == self._observed:
            return
        last, self._observed = self._last_loop, snap.loop
        self._last_loop = snap.loop
        if last is None or snap.loop <= last:
            return
        dt = (snap.loop - last) / LOOPS_PER_SECOND
        for e in snap.enemies:
            before = snap.enemy_prev.get(e.tag)
            if before is None:
                continue
            v = distance(before, e.position) / dt
            if v > IMPLAUSIBLE * max(e.speed, 1.0):
                continue
            fastest, at = self.seen_speed.get(e.type_name, (0.0, snap.loop))
            if snap.loop - at > self.memory_loops:
                fastest = 0.0
            if v >= fastest:
                self.seen_speed[e.type_name] = (v, snap.loop)

    def enemy_speed(self, e: UnitView, snap: Snapshot) -> float:
        seen, at = self.seen_speed.get(e.type_name, (0.0, -1))
        fresh = at >= 0 and snap.loop - at <= self.memory_loops
        return max(e.speed, seen if fresh else 0.0)

    def threats(self, unit: UnitView, snap: Snapshot) -> list[UnitView]:
        """Enemies that can hit ground near this unit."""
        reach = self.kite.engage_radius
        return [
            e
            for e in snap.enemies
            if e.ground_range > 0 and distance(e.position, unit.position) <= reach
        ]

    def can_kite(self, unit: UnitView, e: UnitView, snap: Snapshot) -> bool:
        c = self.kite
        return (
            unit.ground_range >= e.ground_range + c.range_margin
            and self.enemy_speed(e, snap) <= unit.speed + c.speed_margin
        )

    def eligible(self, unit: UnitView, snap: Snapshot) -> bool:
        return (
            not unit.is_structure
            and not unit.is_flying
            and not unit.is_burrowed
            and unit.type_name not in snap.non_army
            and unit.ground_range >= self.kite.min_range
            and unit.weapon_cooldown >= 0
            and snap.alive(unit.tag)
        )

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self.observe(snap)
        if not any(e.ground_range > 0 for e in snap.enemies):
            return []  # no fight anywhere (most steps of a game): nothing to look at
        found: list[tuple[float, LeaseRequest]] = []
        for unit in snap.own.values():
            if not self.eligible(unit, snap):
                continue
            threats = self.threats(unit, snap)
            if not threats or not all(self.can_kite(unit, e, snap) for e in threats):
                continue
            seen = [e for e in threats if self.targetable(e, snap)]
            if not seen:
                continue  # nothing near we can shoot: no trade to make
            nearest = min(seen, key=lambda e: edge_distance(unit, e))
            gap = edge_distance(unit, nearest)
            if gap > unit.ground_range + self.kite.start_extra:
                continue  # not in the fight yet
            reason = (
                f"kite {len(threats)} near, {nearest.type_name} range "
                f"{nearest.ground_range:g} vs {unit.ground_range:g}"
            )
            found.append((gap, self.request(unit.tag, reason=reason)))
        found.sort(key=lambda item: item[0])  # the most pressed first
        return [request for _, request in found]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        anchor = self.anchor.get(unit.tag)
        if anchor is None or anchor[1] != lease.start_loop:
            self.anchor[unit.tag] = (unit.position, lease.start_loop)
        threats = self.threats(unit, snap)
        if not threats:
            return None
        nearest = min(threats, key=lambda e: edge_distance(unit, e))
        if unit.weapon_cooldown > self.kite.ready_loops:  # it just fired
            if edge_distance(unit, nearest) < unit.ground_range - self.kite.keep_distance:
                back = self.back_point(unit, threats, snap)
                return Command.move_to(back) if back is not None else None
            return None  # far enough: let the weapon cool where it stands
        target = self.target_in_range(unit, snap)
        if target is None:
            target = self.follow_up(unit, threats, snap)
        return Command(ATTACK_ATTACK, target_tag=target.tag) if target is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        threats = self.threats(unit, snap)
        if not threats or not all(self.can_kite(unit, e, snap) for e in threats):
            return True
        if not any(self.targetable(e, snap) for e in threats):
            return True
        return self.beyond_leash(unit) and self.target_in_range(unit, snap) is None

    # ------------------------------------------------------------ helpers

    def targetable(self, e: UnitView, snap: Snapshot) -> bool:
        """An enemy an attack can be ordered on: not burrowed, not invulnerable (a stasis or
        Nexus buff: CantTargetInvulnerableUnits, Zerg 2v2 value run 2026-11-25), its spot in
        our vision, and not one the game refused as a target within `refused_target_s`."""
        return (
            not e.is_burrowed
            and not e.invulnerable
            and e.tag not in snap.enemy_unseen
            and self.refused.get(e.tag, -1) < snap.loop
        )

    def note_refused_target(self, target: int, result: str, loop: int) -> None:
        """The game refused an attack on `target` (the pipeline's hook, CantTarget* results):
        not targeted again for a while, whatever the reason we could not see."""
        self.refused[target] = loop + self.refused_loops
        self.refused = {t: until for t, until in self.refused.items() if until >= loop}

    def target_in_range(self, unit: UnitView, snap: Snapshot) -> UnitView | None:
        reach = unit.ground_range + IN_RANGE_SLACK
        close = [
            e
            for e in snap.enemies
            if not e.is_flying and self.targetable(e, snap) and edge_distance(unit, e) <= reach
        ]
        if not close:
            return None
        return min(close, key=lambda e: (hit_points(e), edge_distance(unit, e), e.tag))

    def beyond_leash(self, unit: UnitView) -> bool:
        anchor = self.anchor.get(unit.tag)
        return anchor is not None and distance(anchor[0], unit.position) > self.kite.leash

    def follow_up(self, unit: UnitView, threats: list[UnitView], snap: Snapshot) -> UnitView | None:
        """The nearest enemy to chase after it backed off, unless that goes too far."""
        if self.beyond_leash(unit):
            return None
        # kite attacks ground only: a siege tank told to chase a viking was refused
        # (MustTargetGroundUnits; test audit, 2026-11-25)
        seen = [e for e in threats if self.targetable(e, snap) and not e.is_flying]
        if not seen:
            return None
        target = min(seen, key=lambda e: distance(e.position, unit.position))
        if self.near_defense(target.position, snap):
            return None
        c = self.kite
        theirs = sum(
            hit_points(e)
            for e in snap.enemies
            if e.type_name not in snap.enemy_non_army
            and distance(e.position, target.position) <= c.force_radius
        )
        ours = sum(
            hit_points(u)
            for u in snap.own.values()
            if not u.is_structure
            and u.type_name not in snap.non_army
            and distance(u.position, unit.position) <= c.force_radius
        )
        if theirs > c.force_ratio * ours:
            return None
        return target

    def near_defense(self, p: Point, snap: Snapshot) -> bool:
        c = self.kite
        for d in snap.enemy_defense:
            reach = d.ground_range if d.ground_range > 0 else c.bunker_range
            if distance(d.position, p) <= reach + d.radius + c.defense_margin:
                return True
        return False

    def back_point(self, unit: UnitView, threats: list[UnitView], snap: Snapshot) -> Point | None:
        """A step away from the enemies (the closest count most), leaning toward the own army,
        never closer to any enemy than now, on pathable ground."""
        away = (0.0, 0.0)
        for e in threats:
            v = normalize(sub(unit.position, e.position))
            if v is not None:
                away = add(away, scale(v, 1.0 / max(0.5, edge_distance(unit, e))))
        nearest = min(threats, key=lambda e: distance(e.position, unit.position))
        direction = normalize(away) or away_from(unit.position, nearest.position, unit.facing)
        army = [
            u.position
            for u in snap.own.values()
            if u.tag != unit.tag
            and not u.is_structure
            and not u.is_flying
            and u.type_name not in snap.non_army
            and distance(u.position, unit.position) <= 15.0
        ]
        if army and self.kite.toward_army > 0:
            center = (sum(p[0] for p in army) / len(army), sum(p[1] for p in army) / len(army))
            to_army = normalize(sub(center, unit.position))
            if (
                to_army is not None
                and distance(center, unit.position) > 1.5
                and to_army[0] * direction[0] + to_army[1] * direction[1] > -0.2
            ):
                direction = normalize(add(direction, scale(to_army, self.kite.toward_army))) or (
                    direction
                )
        now = {e.tag: distance(e.position, unit.position) for e in threats}

        def accept(p: Point) -> bool:
            return all(distance(e.position, p) >= now[e.tag] - 0.25 for e in threats)

        return safe_point(
            unit.position, direction, self.kite.back_step, snap.terrain, accept=accept
        )
