"""kite: stutter-step (Steven, 2026-11-23: ranged units "打一下就退一下" and "别人退了你就往上打";
best "在我方兵少对方兵多的情况下" or against "近程的"). Deviation 93; flyers deviation 240.

  units    own ground army units with a ground weapon of at least `min_range` (game data); with
           `air`, own flying army units whose longer range is at least `min_range` (not
           `air_skip`: a sieged liberator, an oracle, a brood lord; a void ray and a carrier
           have no weapon in the data, so no cooldown: out)
  when     every enemy that can hit it within `engage_radius` is one this unit can kite:
           our range against it beats its range against us by `range_margin` (a ground unit:
           both ground ranges, as before; a flyer: ours against that enemy, air or ground, and
           its air range: copilot/micro/air.py), and it is not faster than us
           (its speed: the game data's, or the fastest that type was seen moving in the last
           `speed_memory_s`: speedlings, creep, stim). So: melee units and shorter-ranged ones
           that cannot catch up; nothing is written per unit. An enemy that out-ranges us, or
           one as fast as... faster than us, ends it: low_hp_retreat and blink_back look after
           the rest. Starts once the nearest enemy is within our range + `start_extra` (3: before
           auto_join a-moves the unit and holds it for the lease cooldown).
  step     the weapon cooling down (`weapon_cooldown` above `ready_loops`) and the nearest enemy
           closer than our range - `keep_distance`: a move `back_step` away from the enemies,
           leaning toward the own army (`toward_army`), never closer to any enemy, on pathable
           ground (a flyer: inside the playable area, entering no enemy anti-air's range +
           `air_margin`, units and structures, that it is not in now). A flyer that fires on a
           MOVE (`air_fire_moving`: a battlecruiser, a phoenix; scenario air_moving) steps back
           whenever the nearest is that close, whatever its cooldown: its weapon fires on its
           own. The weapon ready: attack the enemy in range with the least health left, or,
           with none in range (they backed off), follow up: attack the nearest, unless that is
           beyond `leash` from where the fight started, within enemy static defense range +
           `defense_margin` (a bunker counts `bunker_range`; a flyer: anti-air structures'
           air range), or into enemies with more than `force_ratio` times the health we have
           near us. A flyer among ours all in the air, with air_focus on: an enemy that can
           shoot air first, then the least health (deviation 306). With armed_first on (its
           `kite_too`): an enemy with no weapon (larvae, eggs, an overlord) after an armed one
           (deviation 312).
  done     no enemy near, or one that cannot be kited (it out-ranges or outruns us), or beyond
           the leash with nothing in range, or none near that we can shoot
  targets  only enemies we can shoot: not burrowed, not invulnerable (UnitView.invulnerable:
           a stasis ward, the Nexus's; and one the game refused as a target, CantTarget*,
           for `refused_target_s`), and on a spot we have vision of
           (`snap.enemy_unseen`). A roach shooting down from high ground we cannot see is in
           the observation, but SC2 does not carry out an attack ordered on it (it turns it
           into an attack on a point, with no echo: simtest 2026-11-24, deviation 104). It
           still counts as a threat (we step back from it), it is never attacked, and with
           only such enemies near, kite does not start (nothing to trade with). A ground unit
           attacks ground units; a flyer what its weapon can hit (a viking: air)
  default  priority 45 (below every other micro behavior), at most 12 s, restore "prior" (the
           order the human gave goes on: an a-move)

Carriers (Steven, 2026-12-14: "我觉得航母才是最适合做放风筝的呀，打完就跑一下，防止母舰被打", then
"按这个做"; deviation 301), with `carrier`: a carrier has no weapon in the data (no cooldown to
time a step by), but its interceptors fight on while it stays within `carrier_leash` of their
target (measured: scenario carrier_kite). Its own rule, for `carrier_types`:
  when     its interceptors are out (ours within carrier_leash of it) and an enemy it can shoot
           within its range (8) + LAUNCH_SLACK, both for `carrier_launch_s` without a break
           (it launches them one at a time, eight in 1.9 s, and a MOVE stops the launching:
           scenario carrier_kite, one out when kite took it at once), an enemy it can shoot is
           within carrier_leash (the fight; `targetable`, no interceptor), and an enemy anti-air
           (copilot/micro/air.py: units, cannons, turrets, spores) is within its air range +
           `carrier_margin` of it, edge to edge, and none of those is faster than it (the speed
           rule above: its speed, data or seen, at most ours + speed_margin; Steven,
           2026-12-15: "只躲比它慢的防空", after scenario carrier_kite: backing off from four
           hydralisks, 3.15 to the carrier's 2.62, it took 154 damage and killed two in 25 s,
           standing 41 and all four in 14 s; its interceptors hit less while it moves)
  step     while one is: a move `back_step` away from those (back_point: never closer to one,
           a clear flight), never farther than carrier_leash - `carrier_leash_margin` from the
           nearest enemy it can shoot (center to center); none that far: no step. Otherwise no
           command: it stays where it backed off to and the interceptors keep fighting
  done     no anti-air within air range + carrier_margin + `carrier_release`, a faster one
           there, its interceptors back (none within the leash), or no enemy it can shoot within
           the leash; your order then goes on (restore prior)

One command when the cycle turns (fired: back; ready: attack); a repeated one is not re-sent
(the pipeline's reissue rule), so a unit gets about two commands per weapon cooldown. Leases do
not count in rule 5's army share by default (`army_share`): kiting keeps the human's attack
going, and four stalkers could not kite together otherwise. A human group a-move on the ground
(3+ units) keeps the lease and is restored at the end; any other order takes them back, a group
right-click or move too (the lease rules; deviation 355).
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

from sc2.ids.ability_id import AbilityId

from copilot.config import LOOPS_PER_SECOND, KiteConfig, ThreatsConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.air import Air
from copilot.micro.base import BehaviorBase, Services
from copilot.micro.behaviors.air_focus import AirFocus
from copilot.micro.behaviors.armed_first import ArmedFirst
from copilot.micro.geometry import add, away_from, edge, normalize, safe_point, scale, sub
from copilot.snapshot import Point, Snapshot, UnitView, distance

ATTACK_ATTACK = AbilityId.ATTACK_ATTACK.value
INTERCEPTOR = "INTERCEPTOR"  # a carrier's: ours out means it is fighting; never a leash target
LAUNCH_SLACK = 0.5  # a carrier launches at an enemy within its range + this (edge to edge)
LAUNCH_GAP_LOOPS = 8  # a carrier's launching seen again after this many loops: it starts over
IMPLAUSIBLE = 2.5  # a "speed" over this times the data's is a blink or a teleport: not a speed
IN_RANGE_SLACK = 0.1


class Kite(BehaviorBase):
    id = "kite"

    def __init__(self, cfg: KiteConfig, threats: ThreatsConfig | None = None) -> None:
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
        self.air = Air.of_config(threats)  # flyers' ranges and the enemy's anti-air
        self.fire_moving = frozenset(cfg.air_fire_moving)
        self.air_skip = frozenset(cfg.air_skip)
        self.carrier_types = frozenset(cfg.carrier_types)
        self.launch_loops = seconds_to_loops(cfg.carrier_launch_s)
        # carrier -> (the loop it began launching, the loop it was last seen launching)
        self.launching: dict[int, tuple[int, int]] = {}
        # air_focus (deviation 306): a flyer among ours all in the air shoots anti-air first
        self.focus: AirFocus | None = None
        # armed_first (deviation 312): an armed enemy before a harmless one
        self.armed: ArmedFirst | None = None
        self.enabled = lambda behavior_id: True

    def wire(self, services: Services) -> None:
        focus = services.behavior(AirFocus.id)
        self.focus = focus if isinstance(focus, AirFocus) else None
        armed = services.behavior(ArmedFirst.id)
        self.armed = armed if isinstance(armed, ArmedFirst) else None
        if services.enabled is not None:
            self.enabled = services.enabled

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
        """Enemies that can hit this unit near it (a flyer: those with an air range)."""
        reach = self.kite.engage_radius
        if unit.is_flying:
            return [
                e
                for e in snap.enemies
                if self.air.air(e) > 0 and distance(e.position, unit.position) <= reach
            ]
        return [
            e
            for e in snap.enemies
            if e.ground_range > 0 and distance(e.position, unit.position) <= reach
        ]

    def range_against(self, unit: UnitView, e: UnitView) -> float:
        """Our range against this enemy: a ground unit's ground range (as before), a flyer's
        air or ground range as the enemy flies or not."""
        return self.air.against(unit, e) if unit.is_flying else unit.ground_range

    def their_range(self, unit: UnitView, e: UnitView) -> float:
        """The enemy's range against this unit."""
        return self.air.air(e) if unit.is_flying else e.ground_range

    def can_kite(self, unit: UnitView, e: UnitView, snap: Snapshot) -> bool:
        c = self.kite
        return (
            self.range_against(unit, e) >= self.their_range(unit, e) + c.range_margin
            and self.enemy_speed(e, snap) <= unit.speed + c.speed_margin
        )

    def eligible(self, unit: UnitView, snap: Snapshot) -> bool:
        if (
            unit.is_structure
            or unit.is_burrowed
            or unit.type_name in snap.non_army
            or unit.weapon_cooldown < 0
            or not snap.alive(unit.tag)
        ):
            return False
        if unit.is_flying:
            return (
                self.kite.air
                and unit.type_name not in self.air_skip
                and self.air.best(unit) >= self.kite.min_range
            )
        return unit.ground_range >= self.kite.min_range

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self.observe(snap)
        if not any(e.ground_range > 0 or self.air.air(e) > 0 for e in snap.enemies):
            return []  # no fight anywhere (most steps of a game): nothing to look at
        found: list[tuple[float, LeaseRequest]] = []
        for unit in snap.own.values():
            if self.is_carrier(unit, snap):
                pressed = self.carrier_trigger(unit, snap)
                if pressed is not None:
                    found.append(pressed)
                continue
            if not self.eligible(unit, snap):
                continue
            threats = self.threats(unit, snap)
            if not threats or not all(self.can_kite(unit, e, snap) for e in threats):
                continue
            seen = [e for e in threats if self.targetable(e, snap)]
            if not seen:
                continue  # nothing near we can shoot: no trade to make
            nearest = min(seen, key=lambda e: edge(unit, e))
            gap = edge(unit, nearest)
            ours = self.range_against(unit, nearest)
            if gap > ours + self.kite.start_extra:
                continue  # not in the fight yet
            reason = (
                f"kite {len(threats)} near, {nearest.type_name} range "
                f"{self.their_range(unit, nearest):g} vs {ours:g}"
            )
            found.append((gap, self.request(unit.tag, reason=reason)))
        found.sort(key=lambda item: item[0])  # the most pressed first
        return [request for _, request in found]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if self.is_carrier(unit, snap):
            return self.carrier_step(unit, snap)
        anchor = self.anchor.get(unit.tag)
        if anchor is None or anchor[1] != lease.start_loop:
            self.anchor[unit.tag] = (unit.position, lease.start_loop)
        threats = self.threats(unit, snap)
        if not threats:
            return None
        nearest = min(threats, key=lambda e: edge(unit, e))
        pressed = edge(unit, nearest) < self.range_against(unit, nearest) - self.kite.keep_distance
        on_the_move = unit.is_flying and unit.type_name in self.fire_moving
        if on_the_move and pressed:  # it fires on a MOVE: back off, the weapon goes on
            back = self.back_point(unit, threats, snap)
            return Command.move_to(back) if back is not None else None
        if unit.weapon_cooldown > self.kite.ready_loops:  # it just fired
            if pressed:
                back = self.back_point(unit, threats, snap)
                return Command.move_to(back) if back is not None else None
            return None  # far enough: let the weapon cool where it stands
        target = self.target_in_range(unit, snap)
        if target is None:
            target = self.follow_up(unit, threats, snap)
        return Command(ATTACK_ATTACK, target_tag=target.tag) if target is not None else None

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        if self.is_carrier(unit, snap):
            return self.carrier_done(unit, snap)
        threats = self.threats(unit, snap)
        if not threats or not all(self.can_kite(unit, e, snap) for e in threats):
            return True
        if not any(self.targetable(e, snap) for e in threats):
            return True
        return self.beyond_leash(unit) and self.target_in_range(unit, snap) is None

    # ------------------------------------------------------------ carriers (deviation 301)

    def is_carrier(self, unit: UnitView, snap: Snapshot) -> bool:
        return (
            self.kite.carrier
            and unit.type_name in self.carrier_types
            and not unit.is_structure
            and unit.build_progress >= 1.0
            and snap.alive(unit.tag)
        )

    def interceptors_out(self, unit: UnitView, snap: Snapshot) -> bool:
        reach = self.kite.carrier_leash
        return any(
            u.type_name == INTERCEPTOR and distance(u.position, unit.position) <= reach
            for u in snap.own.values()
        )

    def carrier_target(self, unit: UnitView, snap: Snapshot) -> UnitView | None:
        """The nearest enemy it can shoot within the leash: its interceptors' fight."""
        reach = self.kite.carrier_leash
        close = [
            e
            for e in snap.enemies
            if e.type_name != INTERCEPTOR
            and self.targetable(e, snap)
            and self.air.against(unit, e) > 0
            and distance(e.position, unit.position) <= reach
        ]
        return min(close, key=lambda e: distance(e.position, unit.position), default=None)

    def carrier_pressed(self, unit: UnitView, snap: Snapshot, extra: float = 0.0) -> list[UnitView]:
        """Enemy anti-air within its air range + carrier_margin + extra of the carrier."""
        reach = self.kite.carrier_margin + extra
        return [a for a in self.air.anti_air(snap) if edge(unit, a) < self.air.air(a) + reach]

    def outruns(self, unit: UnitView, e: UnitView, snap: Snapshot) -> bool:
        """Faster than our unit (kite's speed rule: the data's or a seen speed)."""
        return self.enemy_speed(e, snap) > unit.speed + self.kite.speed_margin

    def launched(self, unit: UnitView, snap: Snapshot) -> bool:
        """Interceptors out and an enemy it can shoot within its range + LAUNCH_SLACK, both for
        carrier_launch_s without a break (a gap of LAUNCH_GAP_LOOPS: over again)."""
        launching = self.interceptors_out(unit, snap) and any(
            e.type_name != INTERCEPTOR
            and self.targetable(e, snap)
            and edge(unit, e) <= self.air.against(unit, e) + LAUNCH_SLACK
            for e in snap.enemies
            if self.air.against(unit, e) > 0
        )
        if not launching:
            self.launching.pop(unit.tag, None)
            return False
        began, last = self.launching.get(unit.tag, (snap.loop, snap.loop))
        if snap.loop - last > LAUNCH_GAP_LOOPS:
            began = snap.loop
        self.launching[unit.tag] = (began, snap.loop)
        return snap.loop - began >= self.launch_loops

    def carrier_trigger(self, unit: UnitView, snap: Snapshot) -> tuple[float, LeaseRequest] | None:
        if not self.launched(unit, snap) or self.carrier_target(unit, snap) is None:
            return None
        pressed = self.carrier_pressed(unit, snap)
        if not pressed or any(self.outruns(unit, a, snap) for a in pressed):
            return None  # nothing near, or it cannot get away from one: it stands and fights
        nearest = min(pressed, key=lambda a: edge(unit, a) - self.air.air(a))
        reach = self.air.air(nearest)
        reason = f"kite carrier: {nearest.type_name} air range {reach:g}, interceptors out"
        return edge(unit, nearest) - reach, self.request(unit.tag, reason=reason)

    def carrier_step(self, unit: UnitView, snap: Snapshot) -> Command | None:
        target = self.carrier_target(unit, snap)
        pressed = self.carrier_pressed(unit, snap)
        if target is None or not pressed or any(self.outruns(unit, a, snap) for a in pressed):
            return None  # it stays where it backed off to; the interceptors fight on
        c = self.kite
        within = (target.position, c.carrier_leash - c.carrier_leash_margin)
        back = self.back_point(unit, pressed, snap, within=within)
        return Command.move_to(back) if back is not None else None

    def carrier_done(self, unit: UnitView, snap: Snapshot) -> bool:
        if not self.interceptors_out(unit, snap) or self.carrier_target(unit, snap) is None:
            return True
        near = self.carrier_pressed(unit, snap, self.kite.carrier_release)
        return not near or any(self.outruns(unit, a, snap) for a in near)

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

    def shoots(self, unit: UnitView, e: UnitView) -> bool:
        """Kite attacks this enemy: a ground unit ground units only (a siege tank told to chase
        a viking was refused, MustTargetGroundUnits; test audit, 2026-11-25), a flyer what its
        weapon hits (a viking air units, a banshee ground units)."""
        return self.air.against(unit, e) > 0 if unit.is_flying else not e.is_flying

    def target_in_range(
        self, unit: UnitView, snap: Snapshot, slack: float = IN_RANGE_SLACK
    ) -> UnitView | None:
        """The enemy within our range + `slack` with the least health left (low_hp_retreat's
        shot on the way back: a negative slack, well inside, so it takes no step toward it)."""
        close = [
            e
            for e in snap.enemies
            if self.shoots(unit, e)
            and self.targetable(e, snap)
            and edge(unit, e) <= self.range_against(unit, e) + slack
        ]
        if not close:
            return None
        aa = self.anti_air_first(unit, snap)  # air_focus on, ours near all air (306)
        armed = self.armed if self.armed is not None and self.enabled(self.armed.id) else None
        return min(
            close,
            key=lambda e: (
                aa and self.air.air(e) <= 0,
                armed is not None and armed.ranks_last(e),  # armed_first on: harmless last (312)
                e.hit_points,
                edge(unit, e),
                e.tag,
            ),
        )

    def anti_air_first(self, unit: UnitView, snap: Snapshot) -> bool:
        focus = self.focus
        return focus is not None and self.enabled(focus.id) and focus.prefers(unit, snap)

    def beyond_leash(self, unit: UnitView) -> bool:
        anchor = self.anchor.get(unit.tag)
        return anchor is not None and distance(anchor[0], unit.position) > self.kite.leash

    def follow_up(self, unit: UnitView, threats: list[UnitView], snap: Snapshot) -> UnitView | None:
        """The nearest enemy to chase after it backed off, unless that goes too far."""
        if self.beyond_leash(unit):
            return None
        seen = [e for e in threats if self.targetable(e, snap) and self.shoots(unit, e)]
        if not seen:
            return None
        target = min(seen, key=lambda e: distance(e.position, unit.position))
        if self.near_defense(target.position, snap, unit.is_flying):
            return None
        c = self.kite
        theirs = sum(
            e.hit_points
            for e in snap.enemies
            if e.type_name not in snap.enemy_non_army
            and distance(e.position, target.position) <= c.force_radius
        )
        ours = sum(
            u.hit_points
            for u in snap.own.values()
            if not u.is_structure
            and u.type_name not in snap.non_army
            and distance(u.position, unit.position) <= c.force_radius
        )
        if theirs > c.force_ratio * ours:
            return None
        return target

    def near_defense(self, p: Point, snap: Snapshot, flying: bool = False) -> bool:
        """p is within an enemy defense's range + defense_margin: its ground range (a bunker
        `bunker_range`), or for a flyer an anti-air structure's air range (a turret, a spore,
        a cannon, a bunker: copilot/micro/air.py)."""
        c = self.kite
        if flying:
            return any(
                distance(d.position, p) <= self.air.air(d) + d.radius + c.defense_margin
                for d in self.air.anti_air(snap)
                if d.is_structure
            )
        for d in snap.enemy_defense:
            reach = d.ground_range if d.ground_range > 0 else c.bunker_range
            if distance(d.position, p) <= reach + d.radius + c.defense_margin:
                return True
        return False

    def back_point(
        self,
        unit: UnitView,
        threats: list[UnitView],
        snap: Snapshot,
        within: tuple[Point, float] | None = None,
    ) -> Point | None:
        """A step away from the enemies (the closest count most), leaning toward the own army,
        never closer to any enemy than now; on pathable ground, or for a flyer a clear flight
        (inside the map, into no anti-air's reach: copilot/micro/air.py). `within`: (a point,
        a distance) the step may not end farther from (a carrier's leash)."""
        away = (0.0, 0.0)
        for e in threats:
            v = normalize(sub(unit.position, e.position))
            if v is not None:
                away = add(away, scale(v, 1.0 / max(0.5, edge(unit, e))))
        nearest = min(threats, key=lambda e: distance(e.position, unit.position))
        direction = normalize(away) or away_from(unit.position, nearest.position, unit.facing)
        army = [
            u.position
            for u in snap.own.values()
            if u.tag != unit.tag
            and not u.is_structure
            and (unit.is_flying or not u.is_flying)  # a flyer leans toward flyers too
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
            if within is not None and distance(p, within[0]) > within[1]:
                return False
            return all(distance(e.position, p) >= now[e.tag] - 0.25 for e in threats)

        if unit.is_flying:
            c = self.kite
            return self.air.fly_point(unit, direction, c.back_step, snap, c.air_margin, accept)
        return safe_point(
            unit.position, direction, self.kite.back_step, snap.terrain, accept=accept
        )
