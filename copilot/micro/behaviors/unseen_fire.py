"""unseen_fire: pull our units back when something we cannot see is shooting them (Steven,
2026-11-25: "Yes, add it" to "Pull units back when unseen high ground shoots them?"). Kite
leaves such units alone (deviation 104: no attack on an enemy out of vision) and only
low_hp_retreat pulls out the ones about to die. Deviation 106.

  units    own ground army units that can move (not structures, workers, never-army, burrowed,
           `skip_types` such as a sieged tank)
  hit      the unit lost at least `min_damage` life + shields since the last step, and nothing
           we can see explains it: no enemy in vision (not in Snapshot.enemy_unseen) within its
           ground range + `explain_extra` of the unit (a visible defense structure counts too);
           no enemy seen in vision last step and gone now within `explain_gone_radius` (a
           baneling that blew up, a unit that just died or walked out of sight); no effect
           (storm, bile...) within `effect_radius`: those are effect_dodge's
  fire     the hits of one unit with less than `quiet_s` between them
  source   where the fire likely comes from: the nearest enemy in the observation whose spot we
           have no vision of, within its range + `source_extra` (a roach shooting down from
           high ground: SC2 shows it, deviation 104); else the high ground near the unit (the
           points within `scan_radius` at least `high_ground` above it), taken to shoot
           `guess_range`; else nothing known (a cloaked unit, a shot from out of sight)
  step     one move, worked out when the lease starts: straight away from the source to its
           range + `clear_margin` (at least `min_step`), never closer to it, on pathable ground;
           with no source, `back_step` toward the own army, else toward home. Never more than
           `leash` from where the unit stood
  group    own units within `group_radius` of a hurt one and within the source's reach come
           along (the next shot is theirs); with no source, only the hurt ones
  done     out of the source's reach and arrived, or no unexplained hit for `quiet_s`; beyond
           the leash; or you commanded the unit since its fire began
  you      a unit you commanded after its fire began is yours until that fire stops (you are
           sending it up the ramp). A command older than the fire is helped as everywhere (a
           group order of 3+ keeps the lease, Steven 2026-11-22 "No, keep helping"); one that
           comes during the lease ends it, and restore "keep" gives the unit your order back
  coach    one line when a fire begins, at most every `notice_cooldown_s` (spoken through the
           coach's queue, ASCII on screen): config/messages.zh.yaml `unseen_fire_high` (high
           ground: "there is an enemy we cannot see up there, pull back or get vision"), else
           `unseen_fire`
  default  priority 48 (below effect_dodge, baneling_split, blink_back and low_hp_retreat; above
           kite 45, which leaves these units alone), at most 3 s, restore "keep" (the unit stays
           where it was pulled to: its old order would walk it back into the fire). Not in rule
           5's army share by default (`army_share`): a group under fire comes back together
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from copilot.config import UnseenFireConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest, can_move
from copilot.micro.base import BehaviorBase
from copilot.micro.geometry import normalize, safe_point, sub
from copilot.snapshot import Point, Snapshot, UnitView, distance, self_inflicted

WORKERS = frozenset({"SCV", "MULE", "PROBE", "DRONE"})
SCAN_RINGS = 4  # rings out to scan_radius
SCAN_ANGLES = 16
ARRIVED = 0.75  # this close to the move target counts as there
STEPPED_LOOPS = 4  # stepped this recently: its lease is still on (steps are 2 loops apart)
BUNKER = 6.0  # a bunker shoots with its marines (no weapon in the data; kite's bunker_range)
NOTICE_HIGH = "unseen_fire_high"
NOTICE = "unseen_fire"
SCREEN = "Unseen enemy fire: pull back or get vision"


def edge(a: UnitView, b: UnitView) -> float:
    """Edge to edge, as SC2 measures weapon range."""
    return max(0.0, distance(a.position, b.position) - a.radius - b.radius)


def hit_points(u: UnitView) -> float:
    return u.health_percentage * u.health_max + u.shield


def centroid(points: list[Point]) -> Point:
    return (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))


@dataclass(frozen=True)
class Source:
    """Where the fire likely comes from."""

    spot: Point
    reach: float  # how far it shoots, edge to edge
    radius: float  # its radius (0 for a guessed spot)
    high: bool  # higher than the unit
    unit: str = ""  # the enemy's type, or "" for guessed high ground


@dataclass
class Fire:
    """One unit's unexplained hits."""

    since: int  # loop of the first hit
    last: int  # loop of the latest hit
    source: Source | None
    yours: bool = False  # you commanded the unit after it began: left to you
    why: str = ""  # the nearest enemy seen then: "STALKER 8.4/6" (edge distance / reach)


@dataclass
class Pull:
    """A leased unit's pull-back, fixed when its lease starts."""

    created: int  # the loop it was asked for (the lease's start)
    start: Point
    fire_since: int
    source: Source | None
    goal: Point | None = None


class UnseenFire(BehaviorBase):
    id = "unseen_fire"

    def __init__(self, cfg: UnseenFireConfig) -> None:
        super().__init__(cfg)
        self.fire_cfg = cfg
        self.in_army_share = cfg.army_share
        self.quiet_loops = seconds_to_loops(cfg.quiet_s)
        self.notice_loops = seconds_to_loops(cfg.notice_cooldown_s)
        self.skip = frozenset(cfg.skip_types)
        self.fires: dict[int, Fire] = {}
        self.pulls: dict[int, Pull] = {}
        self.last_human: dict[int, int] = {}  # unit -> loop of your latest command to it
        self.screen: str | None = None  # ASCII line for the screen with a notice
        self._hp: dict[int, float] = {}
        self._buffs: dict[int, frozenset[str]] = {}  # each unit's buffs at the last step
        self._loop = -1
        self._prev_unseen: frozenset[int] = frozenset()
        self._notice: str | None = None
        self._noticed_at: int | None = None
        self._stepped: dict[int, int] = {}  # unit -> the last loop its lease stepped
        self.memory_loops = seconds_to_loops(cfg.memory_s)
        # enemy -> (where, reach, radius, type, loop) while seen in vision, kept memory_s
        self._seen: dict[int, tuple[Point, float, float, str, int]] = {}
        self.stats = {"fires": 0, "pulled": 0, "yours": 0}

    # ------------------------------------------------------------ you

    def note_human_command(self, tag: int, observed: Any, loop: int) -> None:
        """Every command of yours to an own unit (the pipeline's hook; group orders too)."""
        self.last_human[tag] = loop
        fire = self.fires.get(tag)
        if fire is not None and not fire.yours:
            fire.yours = True
            self.stats["yours"] += 1

    def yours_since(self, tag: int, loop: int) -> bool:
        return self.last_human.get(tag, -1) >= loop

    # ------------------------------------------------------------ what hit us

    def eligible(self, u: UnitView, snap: Snapshot) -> bool:
        return (
            not u.is_structure
            and not u.is_flying
            and not u.is_burrowed
            and u.type_name not in WORKERS
            and u.type_name not in snap.non_army
            and u.type_name not in self.skip
            and u.speed > 0
            and can_move(u)  # not in stasis, not rooted (deviation 108)
            and snap.alive(u.tag)
        )

    def remember(self, snap: Snapshot) -> None:
        """The enemies in vision that shoot ground, kept `memory_s` after they were last seen:
        a shot still in flight lands after its shooter died or stepped out of sight (kite
        scenario 2026-11-25: stalkers against stalkers, all in vision, read as unseen fire)."""
        for e in (*snap.enemies, *snap.enemy_defense):
            if e.tag in snap.enemy_unseen:
                continue
            reach = e.ground_range if e.ground_range > 0 else (BUNKER if e.is_structure else 0.0)
            if reach > 0:
                self._seen[e.tag] = (e.position, reach, e.radius, e.type_name, snap.loop)
        self._seen = {t: v for t, v in self._seen.items() if snap.loop - v[4] <= self.memory_loops}

    def nearest_seen(self, u: UnitView) -> tuple[float, float, str] | None:
        """(edge distance, reach, type) of the closest enemy remembered as seen."""
        best = None
        for p, reach, radius, name, _ in self._seen.values():
            gap = max(0.0, distance(p, u.position) - radius - u.radius)
            if best is None or gap - reach < best[0] - best[1]:
                best = (gap, reach, name)
        return best

    def explained(self, u: UnitView, snap: Snapshot) -> bool:
        """Something we can see (or saw a moment ago) could have done it."""
        c = self.fire_cfg
        near = self.nearest_seen(u)
        if near is not None and near[0] <= near[1] + c.explain_extra:
            return True
        now = {e.tag for e in snap.enemies}
        for tag, p in snap.enemy_prev.items():
            if tag in now or tag in self._prev_unseen:
                continue  # still here (judged above), or was out of vision then too
            if distance(p, u.position) <= c.explain_gone_radius:
                return True
        for effect in snap.effects:
            if any(distance(p, u.position) <= c.effect_radius + u.radius for p in effect.positions):
                return True
        return False

    def source(self, u: UnitView, snap: Snapshot) -> Source | None:
        c = self.fire_cfg
        best: tuple[float, UnitView] | None = None
        for e in snap.enemies:
            if e.tag not in snap.enemy_unseen or e.ground_range <= 0:
                continue
            gap = edge(u, e)
            if gap <= e.ground_range + c.source_extra and (best is None or gap < best[0]):
                best = (gap, e)
        if best is not None:
            e = best[1]
            return Source(
                e.position, e.ground_range, e.radius, e.height > u.height + 0.5, e.type_name
            )
        spot = self.high_ground(u, snap)
        if spot is not None:
            return Source(spot, c.guess_range, 0.0, True)
        return None

    def high_ground(self, u: UnitView, snap: Snapshot) -> Point | None:
        """The middle of the ground within scan_radius at least high_ground above the unit."""
        height = getattr(snap.terrain, "height", None)
        if height is None:
            return None
        c = self.fire_cfg
        floor = height(u.position) + c.high_ground
        up: list[Point] = []
        for ring in range(1, SCAN_RINGS + 1):
            r = c.scan_radius * ring / SCAN_RINGS
            for i in range(SCAN_ANGLES):
                a = 2 * math.pi * i / SCAN_ANGLES
                p = (u.position[0] + r * math.cos(a), u.position[1] + r * math.sin(a))
                if height(p) >= floor:
                    up.append(p)
        return centroid(up) if up else None

    def observe(self, snap: Snapshot) -> None:
        """Hits since the last step (once per step), and the fires they belong to."""
        if snap.loop == self._loop:
            return
        self._loop = snap.loop
        c = self.fire_cfg
        self.remember(snap)
        now: dict[int, float] = {}
        buffs: dict[int, frozenset[str]] = {}
        for tag, u in snap.own.items():
            if not self.eligible(u, snap):
                continue
            value = now[tag] = hit_points(u)
            buffs[tag] = u.buffs
            before = self._hp.get(tag)
            if before is None or before - value < c.min_damage or self.explained(u, snap):
                continue
            if self_inflicted(self._buffs.get(tag), u.buffs):
                continue  # its own stim (2026-11-26)
            fire = self.fires.get(tag)
            source = self.source(u, snap)
            if fire is None or snap.loop - fire.last > self.quiet_loops:
                near = self.nearest_seen(u)
                why = f"{near[2]} {near[0]:.1f}/{near[1]:g}" if near is not None else "none"
                self.fires[tag] = fire = Fire(snap.loop, snap.loop, source, why=why)
                self.stats["fires"] += 1
                if not self.yours_since(tag, snap.loop):
                    self._want_notice(snap, source)
            else:
                fire.last = snap.loop
                fire.source = source or fire.source
        self._hp = now
        self._buffs = buffs
        self._prev_unseen = snap.enemy_unseen
        self.fires = {
            t: f
            for t, f in self.fires.items()
            if t in now and snap.loop - f.last <= self.quiet_loops
        }

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self.observe(snap)
        if not self.fires:
            return []
        asks: list[LeaseRequest] = []
        taken: set[int] = set()
        for tag, fire in sorted(self.fires.items(), key=lambda kv: kv[1].since):
            unit = snap.own.get(tag)
            if unit is None or fire.yours:
                continue
            if self.yours_since(tag, fire.since):
                fire.yours = True
                continue
            for member in [unit, *self.group(unit, fire, snap)]:
                if member.tag in taken or self.yours_since(member.tag, fire.since):
                    continue
                if snap.loop - self._stepped.get(member.tag, -STEPPED_LOOPS - 1) <= STEPPED_LOOPS:
                    continue  # its pull is running (a new one would replace it mid-lease)
                pull = Pull(snap.loop, member.position, fire.since, fire.source)
                pull.goal = self.goal(member, pull, snap)
                if pull.goal is None:
                    continue
                self.pulls[member.tag] = pull
                taken.add(member.tag)
                what = (fire.source.unit or "high ground") if fire.source else "unknown"
                hurt = "" if member.tag == tag else f", with {tag % 100000}"
                asks.append(
                    self.request(member.tag, reason=f"unseen fire ({what}; seen {fire.why}){hurt}")
                )
        return asks

    def group(self, unit: UnitView, fire: Fire, snap: Snapshot) -> list[UnitView]:
        """Own units near the hurt one that the source can reach too."""
        c, source = self.fire_cfg, fire.source
        if source is None or c.group_radius <= 0:
            return []
        out = []
        for u in snap.own.values():
            if u.tag == unit.tag or not self.eligible(u, snap):
                continue
            if distance(u.position, unit.position) > c.group_radius:
                continue
            gap = distance(u.position, source.spot) - u.radius - source.radius
            if gap <= source.reach + c.clear_margin:
                out.append(u)
        return out

    def goal(self, unit: UnitView, pull: Pull, snap: Snapshot) -> Point | None:
        """Where to: out of the source's reach, or toward the army / home when unknown."""
        c, source = self.fire_cfg, pull.source
        left = c.leash - distance(unit.position, pull.start)
        if left <= 0.5:
            return None
        if source is None:
            target = self.fallback(unit, snap)
            if target is None:
                return None
            step = min(c.back_step, distance(target, unit.position), left)
            if step < 1.0:
                return None
            return safe_point(unit.position, sub(target, unit.position), step, snap.terrain)
        away = normalize(sub(unit.position, source.spot))
        if away is None:
            return None
        here = distance(unit.position, source.spot)
        need = source.reach + source.radius + unit.radius + c.clear_margin - here
        step = min(max(c.min_step, need), left)

        def not_closer(p: Point) -> bool:
            return distance(p, source.spot) >= here

        return safe_point(unit.position, away, step, snap.terrain, accept=not_closer)

    def fallback(self, unit: UnitView, snap: Snapshot) -> Point | None:
        """No idea where from: the own army not under fire, else home."""
        calm = [
            u.position
            for u in snap.own.values()
            if u.tag not in self.fires
            and self.eligible(u, snap)
            and distance(u.position, unit.position) > 3.0
        ]
        if calm:
            return centroid(calm)
        return snap.base.start if snap.base is not None else None

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        self._stepped[unit.tag] = snap.loop
        pull = self.pulls.get(unit.tag)
        if pull is None or pull.created != lease.start_loop:
            return None
        if pull.goal is None or distance(unit.position, pull.goal) <= ARRIVED:
            if pull.goal is not None and self.out_of_reach(unit, pull):
                return None
            pull.goal = self.goal(unit, pull, snap)  # still in reach: one more step
        if pull.goal is None:
            return None
        if lease.last_issued is None:
            self.stats["pulled"] += 1
        return Command.move_to(pull.goal)

    def out_of_reach(self, unit: UnitView, pull: Pull) -> bool:
        source = pull.source
        if source is None:
            return True
        gap = distance(unit.position, source.spot) - unit.radius - source.radius
        return gap >= source.reach + self.fire_cfg.clear_margin - 0.25

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        pull = self.pulls.get(unit.tag)
        if pull is None or pull.created != lease.start_loop:
            return True
        if self.last_human.get(unit.tag, -1) > lease.start_loop:
            return True  # you commanded it during the lease (a group order): yours again
        if distance(unit.position, pull.start) > self.fire_cfg.leash:
            return True
        fire = self.fires.get(unit.tag)
        quiet = fire is None or snap.loop - fire.last > self.quiet_loops
        arrived = pull.goal is None or distance(unit.position, pull.goal) <= ARRIVED
        return (self.out_of_reach(unit, pull) and arrived) or (quiet and arrived)

    # ------------------------------------------------------------ the coach's line

    def _want_notice(self, snap: Snapshot, source: Source | None) -> None:
        at = self._noticed_at
        if at is not None and snap.loop - at < self.notice_loops:
            return
        self._noticed_at = snap.loop
        self._notice = NOTICE_HIGH if source is not None and source.high else NOTICE

    def notice(self, snap: Snapshot) -> str | None:
        """A reminder key once when a fire begins (the pipeline speaks it; deviation 106)."""
        key, self._notice = self._notice, None
        self.screen = SCREEN if key is not None else None
        return key

    def report(self) -> dict[str, Any]:
        s = self.stats
        return {
            **s,
            "line": f"unseen fire: {s['fires']} fires, {s['pulled']} units pulled back, "
            f"{s['yours']} left to you",
        }
