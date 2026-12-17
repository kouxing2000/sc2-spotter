"""The army's brain, shared by the simulated player (scenarios/simtest.py) and the copilot's 2v2
teammate (copilot/teammate/; moved here from scenarios/sim_army.py on 2026-12-13, so
copilot/ never imports the test rig). The simulated player's description follows.

The simulated player's army: it fights (2026-11-25, step 3 of the simulated player; Steven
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
           nearest our army; a known enemy town hall first, else an enemy start. A building
           target is attacked until it is gone; a place is done once our nearest unit is within
           arrive_radius and no enemy army is left there. Then the next: the nearest known
           enemy building, else an enemy start not looked at yet, else a base of the map not
           looked at yet (`hunt`). Steven, 2026-12-14: "why did we stop attacking? the medivacs
           and the marines are stuck together": the army stood at the enemy main 7 minutes while the
           Computer kept a hatchery and 6 buildings (replay): the army's center, pulled back by
           tanks the copilot sieged at home, never came within arrive_radius, and nothing told
           it where the rest was
  gather   else: idle army to the rally (the natural, toward the map center)
  hold     (the teammate as defender, `hold`; deviation 332) it attacks only while `join`
           (the ally's army is out and winning, copilot/teammate/teammate.py), toward the enemy
           base nearest the ally's army, or while `push` (near max supply, `pushing`; deviation
           351, Steven 2026-12-16: "跟我打+满人口自己推"), with attack_min_supply or more, and
           comes back to the rally once neither holds. Defending a base still comes first

Orders go to every army unit when the plan changes (a new phase or target); otherwise only to
idle units, so a unit the copilot is micro-managing in a fight is not taken back every look.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol


class ArmyConfig(Protocol):
    """What ArmyBrain reads: scenarios/sim_profile.py's ArmyConfig (the simulated player) and
    copilot.config.TeammateArmyConfig (the teammate) both have these."""

    @property
    def defend_radius(self) -> float: ...
    @property
    def attack_supply(self) -> float: ...
    @property
    def attack_time_s(self) -> float | None: ...
    @property
    def attack_min_supply(self) -> float: ...
    @property
    def engage_radius(self) -> float: ...
    @property
    def retreat_below(self) -> float: ...
    @property
    def regroup_s(self) -> float: ...
    @property
    def arrive_radius(self) -> float: ...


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


GATHER_NEAR = 8.0  # gather: idle units this close to the rally are left where they are
# an attack target this close to a known enemy building is that building: attacked until gone
BUILDING_HERE = 1.5


@dataclass(frozen=True)
class Order:
    kind: str  # "attack" (attack-move) or "move"
    target: Point
    units: list[int]  # indexes into the army the plan was made for


def army_orders(plan: Plan, ours: list[Seen], support: list[bool]) -> list[Order]:
    """The plan as orders: every army unit when the plan is new, else the idle ones (gather:
    only those beyond GATHER_NEAR of the rally). In an attack the support units (`support`:
    copilot.config.SUPPORT_TYPES, medivacs, prisms, observers...) are not attack-moved at the
    target; they move to the fighters' center, and the next look moves the idle ones again
    (Steven, 2026-12-01: "运输机自己一个人冲到了敌方阵营里, 没有跟着自己的兵种一起走": a
    medivac flies straight and was first at the enemy base every time). No fighters: no order
    for them."""
    if not plan.kind or plan.target is None:
        return []
    far = GATHER_NEAR if plan.phase == "gather" else 0.0
    chosen = [
        i
        for i, s in enumerate(ours)
        if plan.everyone or (s.idle and distance(s.position, plan.target) > far)
    ]
    if plan.kind != "attack":
        return [Order(plan.kind, plan.target, chosen)] if chosen else []
    out = []
    fighters = [i for i in chosen if not support[i]]
    if fighters:
        out.append(Order("attack", plan.target, fighters))
    helpers = [i for i in chosen if support[i]]
    body = front(ours, support, plan.target)
    if helpers and body is not None:
        out.append(Order("move", body, helpers))
    return out


def front(ours: list[Seen], support: list[bool], target: Point) -> Point | None:
    """Where the support units go in an attack: the center of the half of the fighters nearest
    the target (None: no fighters). Not all of them: tanks the copilot sieged at home and units
    just made at home pulled the center back, and the medivacs stayed at home the whole attack
    (Steven, 2026-12-14: "运输机从来都不动", "就躲在家里 躲在后方")."""
    fighters = [s for s, sup in zip(ours, support, strict=True) if not sup]
    fighters.sort(key=lambda s: distance(s.position, target))
    return center(fighters[: (len(fighters) + 1) // 2])


def support_lead(plan: Plan, ours: list[Seen], support: list[bool]) -> float:
    """In an attack: how much nearer the target the support unit nearest it is than the
    fighters' front (`front`; 0: none ahead, or not an attack). A measure, not a decision."""
    if plan.kind != "attack" or plan.target is None:
        return 0.0
    body = front(ours, support, plan.target)
    helpers = [s for s, sup in zip(ours, support, strict=True) if sup]
    if body is None or not helpers:
        return 0.0
    behind = distance(body, plan.target)
    return max(0.0, max(behind - distance(s.position, plan.target) for s in helpers))


def produce_order(
    mix: Mapping[str, float], have: Mapping[str, float], total: float, support: frozenset[str]
) -> list[str]:
    """The mix's types to try, the one furthest below its share of `total` first. A support
    unit (`support`: observers, prisms, medivacs...) only while below its share, at least one:
    the player makes the first type it can, so while warp-ins never came and colossi waited for
    the robotics bay an idle robotics facility made observer after observer (2026-12-01:
    blinkcolossus, 4 with the count fixed; the mix has 1 of 20)."""
    weight = sum(mix.values()) or 1.0
    share = {name: mix[name] / weight * total for name in mix}
    names = [
        name for name in mix if name not in support or have.get(name, 0.0) < max(1.0, share[name])
    ]
    return sorted(names, key=lambda name: have.get(name, 0.0) - share[name])


def count_mix(
    types: list[str], mix: list[str], same_as: Callable[[str], frozenset[str]]
) -> defaultdict[str, float]:
    """Our units by type; each of the army mix's types with its aliases (the race's same_as:
    a sieged tank is a SIEGETANK, an observer in surveillance mode an OBSERVER). Before, the
    simulated player counted OBSERVERSIEGEMODE apart and made another observer each time
    auto_deploy switched one (2026-12-01: 6 in blinkcolossus, 7 in robo; the mix has 1)."""
    each = Counter(types)
    have: defaultdict[str, float] = defaultdict(float, {k: float(n) for k, n in each.items()})
    for name in mix:
        have[name] = float(sum(each[k] for k in same_as(name)))
    return have


def pushing(
    was: bool, supply_used: float, army_supply: float, push_supply: float, push_until: float
) -> bool:
    """(the defender; deviation 351) Whether it attacks on its own: from push_supply of supply
    used (near max: Steven's 2v4 of 2026-12-16 ended at 200/200 with 47 tanks trained and every
    one sieged at home) until its army out is below push_until supply (home to rebuild)."""
    if was:
        return army_supply >= push_until
    return supply_used >= push_supply and army_supply >= push_until


class ArmyBrain:
    def __init__(self, cfg: ArmyConfig) -> None:
        self.cfg = cfg
        self.phase = "gather"
        self.since = 0.0
        self.target: Point | None = None
        self._last: tuple[str, Point | None] = ("", None)
        self.visited: list[Point] = []  # places this attack has looked at (starts, hunt)
        self.attacks = 0
        self.retreats = 0
        self.defends = 0
        self.why_out = ""  # (hold) why it attacks: "with the ally" or "push near max"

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
        buildings: Sequence[Point] = (),
        hunt: Sequence[Point] = (),
        hold: bool = False,
        join: bool = False,
        push: bool = False,
    ) -> Plan:
        """What the army does now. `targets`: where the enemy may be (known town halls first,
        then the enemy starts); `ally_army`: the ally's army's center when it is out;
        `buildings`: every known enemy building (town halls too); `hunt`: the map's other
        bases (not ours, not the ally's), looked at once nothing known is left."""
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
        if hold:  # the defender: with the ally's winning army (deviation 332), or near max (351)
            ready = (join or push) and supply >= c.attack_min_supply
            if self.phase == "attack" and not (join or push):
                why = "the ally went home" if self.why_out == "with the ally" else "rebuild"
                self.phase, self.target, self.why_out = "gather", None, ""
                return self._plan("attack", rally, "gather", f"back to hold: {why}")
            if join or push:
                self.why_out = "with the ally" if join else "push near max"
        if self.phase == "gather" and ready and targets:
            self.phase, self.since = "attack", t
            self.target = self._pick(targets, ally_army or here)
            self.visited = []
            self.attacks += 1
        if self.phase == "attack":
            if self.target is None or not targets:
                self.phase = "gather"
            else:
                if self._done(ours, enemies, buildings):
                    self.visited.append(self.target)
                    rest = list(buildings) or self._unvisited(targets) or self._unvisited(hunt)
                    if not rest:
                        self.phase, self.target = "gather", None
                        return self._plan("attack", rally, "gather", "nothing left to attack")
                    self.target = self._pick(rest, here)
                why = f"army supply {supply:.0f}"
                if hold:
                    why = f"{self.why_out}, {why}"
                if not buildings and not self._unvisited(targets):
                    why = "looking for their other bases"
                return self._plan("attack", self.target, "attack", why)
        return self._plan("attack", rally, "gather", "gather at the natural")

    def _done(self, ours: list[Seen], enemies: list[Seen], buildings: Sequence[Point]) -> bool:
        """The attack's target is done: a building there is gone, our nearest unit is within
        arrive_radius, and no enemy army (worth anything: not broodlings or larvae) is left
        within engage_radius of it. The nearest unit, not the army's center: tanks sieged at
        home kept the center out of reach (2026-12-14)."""
        c, target = self.cfg, self.target
        if target is None:
            return True
        if any(distance(b, target) <= BUILDING_HERE for b in buildings):
            return False
        if min(distance(u.position, target) for u in ours) > c.arrive_radius:
            return False
        return not any(
            e.value > 0 and distance(e.position, target) <= c.engage_radius for e in enemies
        )

    def _unvisited(self, places: Sequence[Point]) -> list[Point]:
        r = self.cfg.arrive_radius
        return [p for p in places if all(distance(p, v) > r for v in self.visited)]

    def _pick(self, targets: list[Point], near: Point) -> Point:
        return min(targets, key=lambda p: distance(p, near))

    def _plan(self, kind: str, target: Point | None, phase: str, reason: str) -> Plan:
        everyone = (kind, target) != self._last and phase != "gather"
        self._last = (kind, target)
        return Plan(kind, target, phase, reason, everyone)
