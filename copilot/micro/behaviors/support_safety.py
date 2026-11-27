"""support_safety: a support unit that cannot fight gets out of fire (Steven, 2026-11-26:
"我发现有时候没有战斗力的运输机就在那瞎被别人打，他们怎么不知道躲一点啊？").

Units  own `support_types` (medivac, warp prism and its phasing mode, observer and overseer and
       their siege modes, raven, a transport overlord), alive.
When   it is hit (life or shields dropped within `hit_window_s`), or an enemy that can shoot it
       (air range for a flier: the game data's, rule 3; ground range otherwise; defenses too)
       has it within that range + `reach_margin` (1), edge to edge as low_hp_retreat measures;
       and it has no job there. Its job:
         a medivac  healing (its order is MEDIVACHEAL_HEAL)
         a prism    phasing (WARPPRISMPHASING) with own units warping in within `phase_radius`
         a detector an observer or overseer by own units in a fight (an enemy within
                    `fight_radius` of them) with an enemy of `hidden_types` (cloaked or burrowed
                    ones) within `detect_radius`
       A job is left anyway when its health is below `job_hp` (0.5) or `many` (4) enemies can
       shoot it. A transport carrying units is left alone: that is your drop.
Where  behind the own army: from the army's center away from the threats' center, `behind`
       (4) on, pushed further until every threat's range + `margin` (2) is clear; with no army,
       straight away from the threats. Units in it stay in (no unload).
Fixed  one in a fixed form (an observer's surveillance, an overseer's oversight, a phasing
       prism: they cannot move) is turned mobile first (MORPH_OBSERVERMODE 3739,
       MORPH_OVERSEERMODE 3745, MORPH_WARPPRISMTRANSPORTMODE 1530), then moved. auto_deploy
       waits until it is safe to deploy it again (`exposed`, its wait_safe rows: "挨打时先躲，部署
       等它安全", 2026-11-26).
Done   out of every threat's range + `margin` and not hit for `hit_window_s`: it then moves to
       where the nearest own fighter stands (with the army, not back into the fire), restore
       keep. A move on the unit itself (follow) the game refused, NotSupported, every time for
       a medivac on a move order (the lean run, 2026-11-26); a right-click on it would load it.
       A unit that is not army (an observer, an overseer: RaceProfile.non_army) is outside
       rule 5's army share (deviation 190): it is not in the army count, so a lone observer (0)
       was refused every time ("max_fraction of the army reached", deploy_observer
       2026-11-26). A medivac still counts.
       One lease per unit (rule 6): low_hp_retreat is for ground ranged units, march only
       paces; support_safety's priority 55 is above both.
`!safety on|off`.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import math
from dataclasses import replace

from sc2.ids.ability_id import AbilityId

from copilot.config import SupportSafetyConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.base import BehaviorBase
from copilot.snapshot import Point, Snapshot, UnitView, distance
from copilot.unit_forms import expand

HEAL = AbilityId.MEDIVACHEAL_HEAL.value
# a fixed form -> the morph that makes it mobile again (rule 3: burnysc2, data/stableid-98745)
MOBILE_AGAIN = {
    "OBSERVERSIEGEMODE": AbilityId.MORPH_OBSERVERMODE.value,  # 3739
    "OVERSEERSIEGEMODE": AbilityId.MORPH_OVERSEERMODE.value,  # 3745
    "WARPPRISMPHASING": AbilityId.MORPH_WARPPRISMTRANSPORTMODE.value,  # 1530
}
DETECTORS = frozenset({"OBSERVER", "OBSERVERSIEGEMODE", "OVERSEER", "OVERSEERSIEGEMODE"})
WORKERS = frozenset({"SCV", "PROBE", "DRONE", "MULE"})
PUSH_STEPS = 5  # the safe spot is pushed back this many times at most


def edge(a: UnitView, b: UnitView) -> float:
    return max(0.0, distance(a.position, b.position) - a.radius - b.radius)


def reach_of(enemy: UnitView, target: UnitView) -> float:
    """The enemy's range against this target: air or ground (0: it cannot shoot it)."""
    return enemy.air_range if target.is_flying else enemy.ground_range


class SupportSafety(BehaviorBase):
    id = "support_safety"

    def __init__(self, cfg: SupportSafetyConfig) -> None:
        super().__init__(cfg)
        self.safety = cfg
        self.support = frozenset(cfg.support_types)
        # a base name stands for every form (an observer in surveillance mode is cloaked too;
        # WIDOWMINEBURROWED only the burrowed mine): copilot/unit_forms.py
        self.hidden = expand(cfg.hidden_types)
        self.hit_loops = max(1, seconds_to_loops(cfg.hit_window_s))
        self._life: dict[int, float] = {}
        self._hit: dict[int, int] = {}
        self._loop = -1
        self._following: set[int] = set()
        self.moved = 0  # times a support unit was taken out of fire (the summary's report)

    # ------------------------------------------------------------ what it sees

    def observe(self, snap: Snapshot) -> None:
        if snap.loop == self._loop:
            return
        self._loop = snap.loop
        now = {}
        for u in self.units(snap):
            value = u.health_percentage * u.health_max + u.shield
            before = self._life.get(u.tag)
            if before is not None and value < before - 0.5:
                self._hit[u.tag] = snap.loop
            now[u.tag] = value
        self._life = now
        self._hit = {t: at for t, at in self._hit.items() if t in now}

    def units(self, snap: Snapshot) -> list[UnitView]:
        return [
            u
            for u in snap.own.values()
            if u.type_name in self.support and not u.is_structure and snap.alive(u.tag)
        ]

    def threats(self, u: UnitView, snap: Snapshot, extra: float) -> list[UnitView]:
        """Enemies (and defenses) with `u` within their range against it + extra."""
        return [
            e
            for e in [*snap.enemies, *snap.enemy_defense]
            if reach_of(e, u) > 0 and edge(e, u) <= reach_of(e, u) + extra
        ]

    def hit(self, u: UnitView, snap: Snapshot) -> bool:
        at = self._hit.get(u.tag)
        return at is not None and snap.loop - at <= self.hit_loops

    def fighters(self, snap: Snapshot) -> list[UnitView]:
        return [
            u
            for u in snap.own.values()
            if not u.is_structure
            and u.type_name not in self.support
            and u.type_name not in snap.non_army
            and u.type_name not in WORKERS
            and (u.ground_range > 0 or u.air_range > 0)
            and snap.alive(u.tag)
        ]

    def has_job(self, u: UnitView, snap: Snapshot) -> bool:
        c = self.safety
        if u.type_name == "MEDIVAC":
            return any(o.ability_id == HEAL for o in u.orders)
        if u.type_name == "WARPPRISMPHASING":
            return any(
                v.warping and distance(v.position, u.position) <= c.phase_radius
                for v in snap.own.values()
            )
        if u.type_name in DETECTORS:
            near = [
                f for f in self.fighters(snap) if distance(f.position, u.position) <= c.fight_radius
            ]
            fighting = any(
                distance(e.position, f.position) <= c.fight_radius
                for e in snap.enemies
                for f in near
            )
            hidden = any(
                e.type_name in self.hidden and distance(e.position, u.position) <= c.detect_radius
                for e in snap.enemies
            )
            return fighting and hidden
        return False

    def endangered(self, u: UnitView, snap: Snapshot) -> bool:
        c = self.safety
        if u.cargo > 0:
            return False  # a drop: yours
        threats = self.threats(u, snap, c.reach_margin)
        if not threats and not self.hit(u, snap):
            return False
        if not self.has_job(u, snap):
            return True
        return u.health_percentage < c.job_hp or len(threats) >= c.many

    def safe(self, u: UnitView, snap: Snapshot) -> bool:
        return not self.threats(u, snap, self.safety.margin) and not self.hit(u, snap)

    def exposed(self, u: UnitView, snap: Snapshot) -> bool:
        """In danger whatever its job: an enemy has it within its range + reach_margin, or it
        was just hit. auto_deploy does not deploy a wait_safe unit then (it gets away first)."""
        self.observe(snap)
        return bool(self.threats(u, snap, self.safety.reach_margin)) or self.hit(u, snap)

    # ------------------------------------------------------------ where to

    def refuge(self, u: UnitView, snap: Snapshot) -> Point | None:
        c = self.safety
        threats = self.threats(u, snap, c.margin + c.behind * PUSH_STEPS) or [
            e for e in [*snap.enemies, *snap.enemy_defense] if reach_of(e, u) > 0
        ]
        if not threats:
            return None
        tx = sum(e.position[0] for e in threats) / len(threats)
        ty = sum(e.position[1] for e in threats) / len(threats)
        army = self.fighters(snap)
        if army:
            ax = sum(f.position[0] for f in army) / len(army)
            ay = sum(f.position[1] for f in army) / len(army)
        else:
            ax, ay = u.position
        dx, dy = ax - tx, ay - ty
        n = math.hypot(dx, dy)
        if n < 1e-6:
            dx, dy = u.position[0] - tx, u.position[1] - ty
            n = math.hypot(dx, dy) or 1.0
        dx, dy = dx / n, dy / n
        spot = (ax + dx * c.behind, ay + dy * c.behind)
        for _ in range(PUSH_STEPS):
            clear = all(
                distance(e.position, spot) - e.radius - u.radius > reach_of(e, u) + c.margin
                for e in threats
            )
            if clear:
                break
            spot = (spot[0] + dx * c.behind, spot[1] + dy * c.behind)
        if not u.is_flying and not snap.terrain.is_pathable(spot):
            return None
        return spot

    # ------------------------------------------------------------ Behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self.observe(snap)
        self._following &= {u.tag for u in self.units(snap)}
        out = []
        for u in self.units(snap):
            if self.endangered(u, snap) and self.refuge(u, snap) is not None:
                n = len(self.threats(u, snap, self.safety.reach_margin))
                ask = self.request(u.tag, reason=f"{u.type_name} under fire ({n} in range)")
                if u.type_name in snap.non_army:  # not in the army count: not in its share
                    ask = replace(ask, share=False)
                out.append(ask)
        return out

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        self.observe(snap)
        back = MOBILE_AGAIN.get(unit.type_name)
        if back is not None:  # fixed: it cannot move; mobile first (the morph shows a step on)
            if self.safe(unit, snap) or any(o.ability_id == back for o in unit.orders):
                return None
            issued = lease.last_issued
            if issued is not None and issued.command.ability_id == back:
                return None if snap.step <= issued.step + 1 else Command(back)
            self.moved += 1
            return Command(back)
        if self.safe(unit, snap):
            army = self.fighters(snap)
            if unit.tag not in self._following and army:
                self._following.add(unit.tag)  # with the army now, not back into the fire
                near = min(army, key=lambda f: distance(f.position, unit.position))
                return Command.move_to(near.position)
            return None
        self._following.discard(unit.tag)
        spot = self.refuge(unit, snap)
        if spot is None:
            return None
        if lease.last_issued is None:
            self.moved += 1  # (a fixed one counted at its morph)
        return Command.move_to(spot)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        if not self.safe(unit, snap):
            return False
        if unit.type_name in MOBILE_AGAIN:
            return True  # safe where it stands: nothing to follow
        following = unit.tag in self._following or not self.fighters(snap)
        return following and (issued is None or snap.step > issued.step)

    def report(self) -> dict[str, int | str]:
        """The summary's line (Copilot.reports)."""
        return {"moved": self.moved, "line": f"support safety: {self.moved} out of fire"}
