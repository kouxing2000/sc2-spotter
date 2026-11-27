"""auto_scan: an orbital command scans where something we cannot see or detect is hurting us
(Steven, 2026-11-26, the first Terran batch; deviation 181).

Mode off / remind / auto, default auto; `!scan off|remind|auto`.

What it looks for, every step (each own unit's and building's life + shields, kept for
`hit_window_s`, 2 s):
  cloaked   an enemy in the observation that is cloaked and not detected (Snapshot `cloaked`:
            a dark templar, a cloaked banshee, a ghost) or burrowed (a lurker, a widow mine: the
            raw data says NotCloaked for a burrowed mine, so `is_burrowed` counts too;
            snapshot.hidden) within `cloak_reach` (7) of one of ours that lost life: scan on it
  unseen    ground units and buildings of ours (workers too: a dark templar in the mineral line)
            lost at least `min_damage` (20) together, and nothing we can see explains it, by
            unseen_fire's rules: no enemy in vision (not Snapshot.enemy_unseen) within its
            ground range + `explain_extra` (2), also one seen there within `memory_s` (1.5: a
            shot in flight); no enemy seen last step and gone now within `explain_gone_radius`
            (7: a baneling); no effect within `effect_radius` (3: storm, bile). Scan on the hurt
            ones' middle: a shooter on high ground is shown too (kite, auto_join can shoot it).
            Not flying units (no air range in the snapshot: a viking would not explain the hit)
            nor a building burning in the red (below a third)
Not when: a detector of ours (a missile turret, a raven: `detectors`) is within `detect_radius`
(11, unverified) of the spot; a scan of ours went down within `scan_radius` (13, unverified) of
it less than `scan_lasts_s` (12.3 s, unverified) ago; less than `min_gap_s` (4 s) since our
last scan anywhere. The caster: the orbital with the most energy, at least `energy` (50).

The lease is on the orbital (`structures`); one SCANNERSWEEP_SCAN at the point, done the next
step (InstantCast, copilot/races/terran_cast.py, on the shared CastBehavior), restore "keep".
priority 35: above auto_worker (25) and auto_mule (15), so a scan can take an orbital one of them
holds. An orbital you ordered within `min_human_quiet_ms` (1 s) is left alone: maybe you scanned
yourself.
remind: reminders.scan_needed ("there is an enemy we cannot see, scan") when it would scan.
unseen_fire still pulls the units back from fire it cannot explain; once the scan shows the
shooter, the hit is explained and the army can fight it.

The hits are copilot/micro/damage.py's DamageWatch (`skip_self`: a stim is not a hit, deviation
184) and "explained" is copilot/micro/fire.py's FireExplainer, as unseen_fire's (refactor batch
2, 2026-11-27), with one difference kept from before: an enemy we see but cannot hit without
detection (snapshot.hidden: cloaked, burrowed) is not a seen shooter here (SeenOnly). auto_scan
is there to show it; unseen_fire counts it. The four settings stay auto_scan's own (the same
values as unseen_fire's today): a scan wasted costs 50 energy, a retreat a few steps.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import MacroBehaviorConfig, seconds_to_loops
from copilot.lease.models import Command
from copilot.micro.damage import DamageWatch
from copilot.micro.fire import FireExplainer
from copilot.micro.geometry import centroid
from copilot.races.base import RaceProfile
from copilot.races.terran_cast import InstantCast
from copilot.snapshot import Point, Snapshot, UnitView, distance, hidden

SCAN = AbilityId.SCANNERSWEEP_SCAN.value
ORBITAL = UnitTypeId.ORBITALCOMMAND.name
DEFAULT_DETECTORS = ["MISSILETURRET", "RAVEN"]
BURNING = 1 / 3  # a Terran building below this burns down by itself


class AutoScanConfig(MacroBehaviorConfig):
    """config/races/terran.yaml `auto_scan:` (copilot.races.terran.TerranConfig)."""

    priority: int = 35  # above auto_worker (25) and auto_mule (15)
    max_duration_s: float = 0.5  # one scan, done the next step
    min_human_quiet_ms: int = 1000
    color: tuple[int, int, int] = (120, 200, 255)
    label: str = "AI-scan"
    remind_cooldown_s: float = Field(default=10.0, ge=0.0)
    energy: float = Field(default=50.0, gt=0.0)  # one scan (unverified: the game data has none)
    hit_window_s: float = Field(default=2.0, gt=0.0)  # hits this recent count
    min_damage: float = Field(default=20.0, ge=0.0)  # unexplained life lost, all units together
    cloak_reach: float = Field(default=7.0, gt=0.0)  # a hidden enemy this close to a hurt unit
    explain_extra: float = Field(default=2.0, ge=0.0)  # a seen enemy within range + this: seen
    memory_s: float = Field(default=1.5, ge=0.0)  # ... also one seen there this recently
    explain_gone_radius: float = Field(default=7.0, ge=0.0)  # ... one gone since last step
    effect_radius: float = Field(default=3.0, ge=0.0)  # ... an effect this close
    detectors: list[str] = Field(default_factory=lambda: list(DEFAULT_DETECTORS))
    detect_radius: float = Field(default=11.0, gt=0.0)  # turret / raven detection (unverified)
    scan_radius: float = Field(default=13.0, gt=0.0)  # a scan shows this far (unverified)
    scan_lasts_s: float = Field(default=12.3, gt=0.0)  # how long it shows (unverified)
    min_gap_s: float = Field(default=4.0, ge=0.0)  # between two scans anywhere


class SeenOnly(FireExplainer):
    """FireExplainer, where an enemy we see but cannot hit without detection (hidden: cloaked,
    burrowed) is not a seen shooter (module docstring). Such an enemy keeps what was remembered
    of it while it was not hidden, for memory_s."""

    def remember(self, snap: Snapshot) -> None:
        before = dict(self.seen)
        super().remember(snap)
        for e in (*snap.enemies, *snap.enemy_defense):
            if e.tag in snap.enemy_unseen or not hidden(e):
                continue
            old = before.get(e.tag)
            if old is not None and snap.loop - old[4] <= self.memory_loops:
                self.seen[e.tag] = old
            else:
                self.seen.pop(e.tag, None)


class AutoScan(InstantCast):
    id = "auto_scan"
    structures = True  # it leases orbital commands

    def __init__(self, cfg: AutoScanConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.scan = cfg
        self.unit_types = frozenset({ORBITAL})
        self.detectors = frozenset(cfg.detectors)
        self.hit_loops = seconds_to_loops(cfg.hit_window_s)
        self.lasts_loops = seconds_to_loops(cfg.scan_lasts_s)
        self.gap_loops = seconds_to_loops(cfg.min_gap_s)
        self.watch = DamageWatch(skip_self=True)  # a stim is not a hit
        self.explainer = SeenOnly(
            cfg.memory_s, cfg.explain_extra, cfg.explain_gone_radius, cfg.effect_radius
        )
        self._scans: list[tuple[int, Point]] = []  # (loop, point) of our scans
        self._reason = ""  # this step's lease reason
        self._recent: dict[int, list[tuple[int, float]]] = {}  # tag -> (loop, life lost)
        self._unexplained: dict[int, list[tuple[int, float]]] = {}  # the same, nothing seen
        self._loop = -1
        # scans asked for, by why (the summary's "why"; not `why`, CastBehavior's lease reason)
        self.found: dict[str, int] = {"cloaked": 0, "unseen": 0}

    @property
    def scans(self) -> int:
        """Scans sent this game (the summary's report): the casts sent."""
        return self.cast

    # ------------------------------------------------------------ what hurts us

    def observe(self, snap: Snapshot) -> None:
        """Life + shields each own unit lost this step (once per step), kept for hit_window_s;
        the unexplained hits apart."""
        if snap.loop == self._loop:
            return
        self._loop = snap.loop
        self.explainer.remember(snap)
        self.watch.observe(snap)
        since = snap.loop - self.hit_loops
        for tag, lost in self.watch.drops.items():
            if not self.watch.hit_since(tag, snap.loop):
                continue  # rounding, or its own stim (skip_self)
            u = snap.own[tag]
            hit = (snap.loop, lost)
            self._recent.setdefault(tag, []).append(hit)
            if self.counts(u) and not self.explainer.explained(u, snap):
                self._unexplained.setdefault(tag, []).append(hit)
        for hits in (self._recent, self._unexplained):
            kept = {t: [h for h in v if h[0] >= since] for t, v in hits.items() if t in snap.own}
            hits.clear()
            hits.update({t: v for t, v in kept.items() if v})

    def counts(self, u: UnitView) -> bool:
        """An unexplained hit on it may be unseen fire (module docstring)."""
        if u.is_flying:
            return False
        return not (u.is_structure and u.health_percentage < BURNING)

    def spot(self, snap: Snapshot) -> tuple[Point, str] | None:
        """Where to scan now, and why ("cloaked" / "unseen"), or None."""
        hurt = [snap.own[t] for t in self._recent if t in snap.own]
        if not hurt:
            return None
        near = [
            e
            for e in snap.enemies
            if hidden(e)
            and any(distance(e.position, u.position) <= self.scan.cloak_reach for u in hurt)
        ]
        if near:
            e = min(near, key=lambda h: min(distance(h.position, u.position) for u in hurt))
            return e.position, "cloaked"
        unexplained = [snap.own[t] for t in self._unexplained if t in snap.own]
        lost = sum(d for hits in self._unexplained.values() for _, d in hits)
        if not unexplained or lost < self.scan.min_damage:
            return None
        return centroid([u.position for u in unexplained]), "unseen"

    def covered(self, p: Point, snap: Snapshot) -> bool:
        """A detector of ours sees there, or our scan there is still up."""
        if any(
            u.type_name in self.detectors and distance(u.position, p) <= self.scan.detect_radius
            for u in snap.own.values()
        ):
            return True
        return any(
            snap.loop - at < self.lasts_loops and distance(q, p) <= self.scan.scan_radius
            for at, q in self._scans
        )

    def caster(self, snap: Snapshot) -> UnitView | None:
        orbitals = [
            u
            for u in snap.own.values()
            if u.type_name == ORBITAL and u.build_progress >= 1.0 and u.energy >= self.scan.energy
        ]
        return max(orbitals, key=lambda o: (o.energy, -o.tag), default=None)

    def wanted(self, snap: Snapshot) -> tuple[UnitView, Point, str] | None:
        """(the orbital, the point, why) when a scan should go down now."""
        self.observe(snap)
        last = max((at for at, _ in self._scans), default=None)
        if last is not None and snap.loop - last < self.gap_loops:
            return None
        found = self.spot(snap)
        if found is None or self.covered(found[0], snap):
            return None
        orbital = self.caster(snap)
        if orbital is None:
            return None
        return orbital, found[0], found[1]

    # ------------------------------------------------------------ the cast

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        self._reason = ""
        found = self.wanted(snap)
        if found is None:
            return {}
        orbital, point, why = found
        self.found[why] += 1
        self._reason = f"scan ({why}) at {point[0]:.0f},{point[1]:.0f}"
        return {orbital.tag: Command(SCAN, target_point=(float(point[0]), float(point[1])))}

    def why(self, tag: int, command: Command, snap: Snapshot) -> str:
        return self._reason

    def sent(self, unit: UnitView, command: Command, snap: Snapshot) -> None:
        point = command.target_point
        self._scans = [(at, p) for at, p in self._scans if snap.loop - at < self.lasts_loops]
        if point is not None:
            self._scans.append((snap.loop, point))

    def report(self) -> dict[str, Any]:
        """The summary's line (Copilot.reports)."""
        why = ", ".join(f"{k} {v}" for k, v in self.found.items())
        return {
            "scans": self.scans,
            "why": dict(self.found),
            "line": f"scans: {self.scans} ({why})",
        }

    def remind(self, snap: Snapshot) -> str | None:
        found = self.wanted(snap)
        return self.reminder("scan_needed", snap) if found is not None else None
