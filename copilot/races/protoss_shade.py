"""auto_shade: a safe shade. When you shade adepts (Psionic Transfer) into a fight they clearly
lose, the copilot cancels the shift before it ends and the adepts stay where they are (Steven,
2026-11-26: "比如说神族的使徒？", the first batch of Protoss casts).

Your ADEPTPHASESHIFT_ADEPTPHASESHIFT makes a shade (an own ADEPTPHASESHIFT unit) at the adept;
after `shade_s` (7, unverified: the scenario measures it) the adept is moved to it. A new shade is
paired with the nearest adept within `pair_radius` that has none. While a shade lives, the
copilot weighs the fight there with auto_join's own numbers (its `strength`: minerals + gas
times what is left of health and shields; its `counts`: what fights), within `danger_radius`
(auto_join's weigh_radius, 10) of the shade:
  theirs  every enemy that counts there, and their defenses
  ours    the adepts whose shades are there, and own units that count there already
and cancels when theirs >= `cancel_ratio` (2: clearly lost, a conservative line) x ours and
theirs >= `min_enemy_value` (200), with more than `last_s` of the shade left (the cancel must
come before the move), the shade at least `min_away` (3) from its adept, and the fight where
the adept stands not clearly lost as well (the scenario's first run: roaches near both the
adepts and the shade's start, the shade cancelled at 0.09 s, and the adepts died where they
stood: cancelling helps only where the shade is worse than here). The cancel is
CANCEL_ADEPTPHASESHIFT on the adept (the adept's own cancel button: the shade goes, the adept
stays), once per shade. The lease is one step, restore keep.
priority 60: above low_hp_retreat (50) and blink_back; min_human_quiet_ms 0 (your shade order
is what it looks after). remind: "影子那边危险". !shade (or !adept) off|remind|auto.

On the shared CastBehavior (copilot/micro/cast.py; refactor batch 2, 2026-11-27): `choose`
says who casts what, and the base sends each cast once, counts it and gives the summary its
line. A macro lease as before (`macro`, a class attribute).
The summary's line adds the shades seen.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

from typing import Any

from pydantic import Field
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import MacroBehaviorConfig, seconds_to_loops
from copilot.lease.models import Command
from copilot.micro.base import Services
from copilot.micro.behaviors.auto_join import AutoJoin
from copilot.micro.cast import CastBehavior
from copilot.races.base import RaceProfile
from copilot.snapshot import Snapshot, UnitView, distance

CANCEL_SHIFT = AbilityId.CANCEL_ADEPTPHASESHIFT.value
ADEPT = UnitTypeId.ADEPT.name
SHADE = UnitTypeId.ADEPTPHASESHIFT.name


class AutoShadeConfig(MacroBehaviorConfig):
    """config/races/protoss.yaml `auto_shade:` (copilot.races.protoss.ProtossConfig)."""

    priority: int = 60  # above low_hp_retreat (50) and blink_back: one step
    max_duration_s: float = 0.3
    min_human_quiet_ms: int = 0  # your shade order is the reason it looks
    color: tuple[int, int, int] = (255, 140, 200)
    label: str = "AI-shade"
    remind_cooldown_s: float = Field(default=5.0, ge=0.0)
    shade_s: float = Field(default=7.0, gt=0.0)  # the shade's life, unverified
    pair_radius: float = Field(default=1.5, gt=0.0)  # a new shade this close is the adept's
    danger_radius: float = Field(default=10.0, gt=0.0)  # auto_join's weigh_radius
    cancel_ratio: float = Field(default=2.0, gt=0.0)  # theirs this many times ours: lost
    min_enemy_value: float = Field(default=200.0, ge=0.0)
    last_s: float = Field(default=0.4, ge=0.0)  # less of the shade left: too late to cancel
    min_away: float = Field(default=3.0, ge=0.0)  # the shade this far from its adept at least


class Shade:
    def __init__(self, adept: int, born: int) -> None:
        self.adept = adept
        self.born = born
        self.cancelled = False


class AutoShade(CastBehavior):
    id = "auto_shade"
    macro = True  # a macro lease, as before (copilot/micro/cast.py)
    cast_id = CANCEL_SHIFT

    def __init__(self, cfg: AutoShadeConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.shade = cfg
        self.unit_types = frozenset({ADEPT})
        self.shade_loops = seconds_to_loops(cfg.shade_s)
        self.last_loops = seconds_to_loops(cfg.last_s)
        # the auto_join behavior (wire()): its strength and counts. Not `join`: that is
        # AutoJoin's own config (code audit, 2026-11-26)
        self.auto_join: AutoJoin | None = None
        self.shades: dict[int, Shade] = {}  # shade tag -> its adept and when it appeared
        self._shade_of: dict[int, int] = {}  # adept -> its shade to cancel (the last choose)
        self._loop = -1
        self.seen = 0  # shades paired with an adept this game

    def wire(self, services: Services) -> None:
        """A fight weighed as auto_join weighs it (2026-11-26)."""
        join = services.behavior("auto_join")
        if isinstance(join, AutoJoin):
            self.auto_join = join

    def observe(self, snap: Snapshot) -> None:
        """Pair new shades with their adepts; forget the shades gone (once per loop)."""
        if snap.loop == self._loop:
            return
        self._loop = snap.loop
        alive = {u.tag: u for u in snap.own.values() if u.type_name == SHADE}
        self.shades = {t: s for t, s in self.shades.items() if t in alive}
        paired = {s.adept for s in self.shades.values()}
        adepts = [u for u in snap.own.values() if u.type_name == ADEPT and snap.alive(u.tag)]
        for tag, shade in sorted(alive.items()):
            if tag in self.shades:
                continue
            free = [
                a
                for a in adepts
                if a.tag not in paired
                and distance(a.position, shade.position) <= self.shade.pair_radius
            ]
            if free:
                adept = min(free, key=lambda a: (distance(a.position, shade.position), a.tag))
                self.shades[tag] = Shade(adept.tag, snap.loop)
                paired.add(adept.tag)
                self.seen += 1

    def strength(self, unit: UnitView) -> float:
        if self.auto_join is not None:
            return float(self.auto_join.strength(unit))
        full = unit.health_max + unit.shield_max
        left = unit.health_percentage * unit.health_max + unit.shield
        return 100.0 * (left / full if full > 0 else 1.0)

    def counts(self, unit: UnitView, non_army: frozenset[str]) -> bool:
        if self.auto_join is not None:
            return bool(self.auto_join.counts(unit, non_army))
        return not unit.is_structure and unit.ground_range > 0

    def odds(self, snap: Snapshot, at: tuple[float, float]) -> tuple[float, float]:
        """(ours, theirs) at a shade: auto_join's weighing within danger_radius."""
        r = self.shade.danger_radius
        fighting = [e for e in snap.enemies if self.counts(e, snap.enemy_non_army)]
        theirs = sum(
            self.strength(e)
            for e in [*fighting, *snap.enemy_defense]
            if distance(e.position, at) <= r
        )
        coming = {  # the adepts whose shades are there too
            s.adept
            for t, s in self.shades.items()
            if not s.cancelled and t in snap.own and distance(snap.own[t].position, at) <= r
        }
        ours = 0.0
        for u in snap.own.values():
            if not snap.alive(u.tag) or u.type_name == SHADE:
                continue
            arriving = u.tag in coming
            there = distance(u.position, at) <= r and self.counts(u, snap.non_army)
            if arriving or there:
                ours += self.strength(u)
        return ours, theirs

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        """Adept -> the cancel of its shift, for the shades to cancel now."""
        self.observe(snap)
        c = self.shade
        out = []
        for tag, s in sorted(self.shades.items()):
            if s.cancelled or s.adept not in snap.own or tag not in snap.own:
                continue
            if snap.loop - s.born > self.shade_loops - self.last_loops:
                continue  # too late: the adept is about to be there
            there = snap.own[tag].position
            here = snap.own[s.adept].position
            if distance(there, here) < c.min_away:
                continue  # the shade is still at its adept: here is there
            if self.lost(*self.odds(snap, there)) and not self.lost(*self.odds(snap, here)):
                out.append((tag, s.adept))
        self._shade_of = {adept: shade for shade, adept in out}
        return {adept: Command(CANCEL_SHIFT) for _, adept in out}

    def lost(self, ours: float, theirs: float) -> bool:
        c = self.shade
        return theirs >= c.min_enemy_value and theirs >= c.cancel_ratio * ours

    def why(self, tag: int, command: Command, snap: Snapshot) -> str:
        shade = self._shade_of[tag]
        ours, theirs = self.odds(snap, snap.own[shade].position)
        return f"shade {shade}: {theirs:.0f} against {ours:.0f}"

    def sent(self, unit: UnitView, command: Command, snap: Snapshot) -> None:
        """Its shade is cancelled: once a shade."""
        for s in self.shades.values():
            if s.adept == unit.tag and not s.cancelled:
                s.cancelled = True
                return

    def landed(self, unit: UnitView, snap: Snapshot) -> bool:
        """Instant, and the adept keeps its order: done the step after the cancel."""
        return True

    def report(self) -> dict[str, Any]:
        """The shared line and the shades seen (Copilot.reports)."""
        out = super().report()
        out["shades"] = self.seen
        out["line"] = f"{out['line']}; {self.seen} shades"
        return out

    def remind(self, snap: Snapshot) -> str | None:
        if not self.choose(snap):
            return None
        return self.reminder("shade_danger", snap)
