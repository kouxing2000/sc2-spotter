"""The simulated player's army: it fights (2026-11-25, step 3 of the simulated player; Steven
on the 2v2 losses: "要么就是我们模拟主控的 AI 太弱了").

Before, the army only gathered at the natural and attack-moved onto enemies near our bases, so
a game the copilot cannot win alone (2v2 against two Medium AIs) was lost with 6-12 army
supply. `ArmyBrain.decide` is one decision a look (every army.every_s), pure, so it is tested
without SC2 (tests/test_sim_army.py); scenarios/simtest.py turns it into the player's orders
through the SyntheticHuman (attack-move, move), so the copilot's micro (kite, dodge, blink,
low_hp_retreat, unseen_fire) gets real fights:

  retreat  attacking, in a fight (enemy army within engage_radius of any of ours) while our
           units near them are worth less than retreat_below of theirs (minerals + gas): move
           back to the rally, and stay out for regroup_s. Not while defending a base: the rally
           is at home, and a Protoss 2v2 army that retreated from its own base 8 times let it
           die (2026-11-25); an attack on a base ends the regroup too
  defend   enemy army within defend_radius of a base of ours or of the ally's (2v2): attack-move
           onto it
  attack   army supply at attack_supply, or attack_time_s passed with attack_min_supply: attack-
           move to the enemy base nearest the ally's army when it is out (together, 2v2), else
           nearest our army; a known enemy town hall first, else an enemy start; a target
           reached with nothing left there: the next one
  gather   else: idle army to the rally (the natural, toward the map center)

Orders go to every army unit when the plan changes (a new phase or target); otherwise only to
idle units, so a unit the copilot is micro-managing in a fight is not taken back every look.
"""

from __future__ import annotations

from dataclasses import dataclass

from scenarios.sim_profile import ArmyConfig

Point = tuple[float, float]


@dataclass(frozen=True)
class Seen:
    """A unit as the brain sees it."""

    position: Point
    value: float  # minerals + gas
    supply: float = 0.0
    idle: bool = False


@dataclass(frozen=True)
class Plan:
    kind: str  # "attack" (attack-move), "move", or "" (no order)
    target: Point | None
    phase: str
    reason: str
    everyone: bool  # order every army unit (a new plan), else only the idle ones


def distance(a: Point, b: Point) -> float:
    return float(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5)


def center(units: list[Seen]) -> Point | None:
    weight = sum(max(u.value, 1.0) for u in units)
    if not units or weight <= 0:
        return None
    x = sum(u.position[0] * max(u.value, 1.0) for u in units) / weight
    y = sum(u.position[1] * max(u.value, 1.0) for u in units) / weight
    return (x, y)


class ArmyBrain:
    def __init__(self, cfg: ArmyConfig) -> None:
        self.cfg = cfg
        self.phase = "gather"
        self.since = 0.0
        self.target: Point | None = None
        self._last: tuple[str, Point | None] = ("", None)
        self.attacks = 0
        self.retreats = 0
        self.defends = 0

    def decide(
        self,
        t: float,
        ours: list[Seen],
        enemies: list[Seen],
        homes: list[Point],
        rally: Point,
        targets: list[Point],
        ally_homes: list[Point] = (),  # type: ignore[assignment]
        ally_army: Point | None = None,
    ) -> Plan:
        """What the army does now. `targets`: where the enemy may be (known town halls first,
        then the enemy starts); `ally_army`: the ally's army's center when it is out."""
        c = self.cfg
        here = center(ours)
        if here is None:
            return self._plan("", None, "gather", "no army")
        # the fight: enemy army near any of ours, and ours near those (a split army's center
        # can be empty ground: a first run retreated "0 vs 200")
        near_them = [
            e
            for e in enemies
            if any(distance(e.position, u.position) <= c.engage_radius for u in ours)
        ]
        near_us = [
            u
            for u in ours
            if any(distance(u.position, e.position) <= c.engage_radius for e in near_them)
        ]
        ours_value = sum(u.value for u in near_us)
        theirs_value = sum(e.value for e in near_them)
        if (
            self.phase == "attack"
            and theirs_value > 0
            and ours_value < c.retreat_below * theirs_value
        ):
            self.phase, self.since, self.target = "retreat", t, None
            self.retreats += 1
            why = f"losing: {ours_value:.0f} vs {theirs_value:.0f}"
            return self._plan("move", rally, "retreat", why)
        threats = [
            e
            for e in enemies
            if any(distance(e.position, h) <= c.defend_radius for h in [*homes, *ally_homes])
        ]
        if self.phase == "retreat":
            if t - self.since < c.regroup_s and not threats:
                return self._plan("move", rally, "retreat", "regrouping")
            self.phase = "gather"
        if threats:
            spot = min((e.position for e in threats), key=lambda p: distance(p, here))
            if self.phase != "defend":
                self.defends += 1
            self.phase = "defend"
            return self._plan("attack", spot, "defend", f"{len(threats)} enemies at a base")
        if self.phase == "defend":
            self.phase = "gather"
        supply = sum(u.supply for u in ours)
        ready = supply >= c.attack_supply or (
            c.attack_time_s is not None and t >= c.attack_time_s and supply >= c.attack_min_supply
        )
        if self.phase == "gather" and ready and targets:
            self.phase, self.since = "attack", t
            self.target = self._pick(targets, ally_army or here)
            self.attacks += 1
        if self.phase == "attack":
            if self.target is None or not targets:
                self.phase = "gather"
            else:
                if distance(here, self.target) <= c.arrive_radius and not near_them:
                    rest = [p for p in targets if distance(p, self.target) > c.arrive_radius]
                    if not rest:
                        self.phase, self.target = "gather", None
                        return self._plan("attack", rally, "gather", "nothing left to attack")
                    self.target = self._pick(rest, here)
                return self._plan("attack", self.target, "attack", f"army supply {supply:.0f}")
        return self._plan("attack", rally, "gather", "gather at the natural")

    def _pick(self, targets: list[Point], near: Point) -> Point:
        return min(targets, key=lambda p: distance(p, near))

    def _plan(self, kind: str, target: Point | None, phase: str, reason: str) -> Plan:
        everyone = (kind, target) != self._last and phase != "gather"
        self._last = (kind, target)
        return Plan(kind, target, phase, reason, everyone)
