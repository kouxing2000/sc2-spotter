"""armed_first: a unit of ours hitting something harmless switches to an enemy that can hurt
(Steven, 2026-12-15, after his carrier game runs/20261215-204223: "我觉得有时候好像我们的航母优先
攻击那些没有杀伤力的建筑。比如说他们的炮台，应该更优先攻击吧，哪怕它们不能对空；当然，对空的更优先。",
then "照这个改" to: anti-air first, then anything armed, then harmless buildings; then "这种打击
顺序有可能不光是航母，可能稍微 common 一点": every army unit, ground or air). Deviation 312.

The order: (1) a flyer among ours all in the air shoots anti-air first (air_focus, priority 44:
it takes the flyer, also from this behavior); (2) this behavior; (3) otherwise the game's choice
is left alone: a unit on an armed enemy is never sent at another.

  units     own army units with a weapon (the game data's, or `threats.weapon_ranges`: a
            carrier's interceptors, a void ray's beam, copilot/micro/air.py), ground or air,
            not `skip_types` (a sieged liberator: it shoots only in its zone), not an interceptor
  when      your last order to it was an a-move, or you gave it none (note_human_command, as
            air_focus: never when you sent it at an enemy yourself, or moved it); its current
            target is a harmless enemy, or it has none for `no_target_s` (SC2 picks a target in
            range within a few loops on its own: a unit still without one is not fighting); and
            an armed enemy it can shoot is within its range + `range_slack` (edge to edge)
  target    its attack order's target tag: the enemy an a-moving unit picked shows there (scenario
            air_focus, 2026-12-15: a carrier on an a-move showed the zealot it picked; scenario
            armed_first measures it for carriers and stalkers). A target tag that is no enemy in
            sight (a memory, ours, a mineral) is left alone
  harmless  an enemy unit or structure in sight with no weapon (the data's, weapon_ranges) and
            not in `armed_types` (casters, mines, banelings: dangerous without a weapon in the
            data), or a structure not finished: an evolution chamber, an extractor, a hatchery,
            a pylon, an overlord, larvae, eggs, an observer, a medivac
  armed     an enemy with a weapon (or of `armed_types`), finished, not a worker (snap's
            enemy_non_army: a drone has a weapon, but it is not what Steven meant), and one an
            attack can be ordered on: not burrowed, not cloaked, not invulnerable, in our vision,
            not refused by the game within `refused_target_s`. A worker with a weapon and an
            enemy interceptor (its carrier's) are neither: never sent at, never sent from
  step      attack an armed enemy it can shoot within its range + `keep_slack`: one that can
            shoot it first (a ground unit: one that shoots ground; a flyer: anti-air), then one
            in range + `range_slack`, then the least life + shields; kept while it lives and
            stays within range + `keep_slack` (and none of a better kind came)
  done      no armed enemy it can shoot within its range + `keep_slack` (3: an armed enemy just
            past range + range_slack held it no longer, and your a-move went back to the harmless
            one: scenario armed_first, 2026-12-16, a stalker on the evolution chamber for 3 s, the
            spine dead at 10.2 s on against 7.3 s off; deviation 342, as air_focus's 341); your
            a-move goes on (restore "prior")
  kite      kite's shot (and low_hp_retreat's on the way back, kite's target_in_range) takes an
            armed enemy before a harmless one while this behavior is on (`kite_too`)
  default   priority 43 (below kite 45 and air_focus 44, which take the unit over; above
            auto_join 40 and march 20), at most 8 s, in no lease cap (`capped`: false, as
            effect_dodge: a whole army may switch at once, and its leases take no room from the
            behaviors in the caps, kite, low_hp_retreat or march)
  cost      one pass over our units a step, only while an armed enemy is in sight; a unit on an
            armed target, leased by a behavior above it, or not on your a-move costs a few dict
            lookups; the armed enemies are in a grid (CELL), so a unit looks only at those near it
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import math
from collections.abc import Callable

from sc2.ids.ability_id import AbilityId

from copilot.config import ArmedFirstConfig, ThreatsConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.micro.air import Air
from copilot.micro.base import BehaviorBase, Services
from copilot.micro.geometry import edge
from copilot.micro.strength import ATTACKS
from copilot.snapshot import ObservedCommand, Snapshot, UnitView

ATTACK = AbilityId.ATTACK_ATTACK.value
INTERCEPTOR = "INTERCEPTOR"  # a carrier's: flies, fights on its own, never leased
CELL = 8.0  # the armed enemies' grid (map units)


def attack_target(unit: UnitView) -> int | None:
    """The enemy its attack order is on (the first attack among its orders: a carrier's may
    come after its interceptors' build), None when it has no attack order on a unit."""
    for o in unit.orders:
        if o.ability_id in ATTACKS:
            return o.target_tag
    return None


class Enemies:
    """One step's enemies in sight: the harmless ones' tags, the armed ones in a grid."""

    def __init__(self, armed: list[UnitView], harmless: set[int]) -> None:
        self.armed = armed
        self.harmless = harmless
        self.widest = max((e.radius for e in armed), default=0.0)
        self.cells: dict[tuple[int, int], list[UnitView]] = {}
        for e in armed:
            key = (math.floor(e.position[0] / CELL), math.floor(e.position[1] / CELL))
            self.cells.setdefault(key, []).append(e)

    def near(self, unit: UnitView, reach: float) -> list[UnitView]:
        """Armed enemies whose center may be within `reach` + its radius + theirs of it."""
        r = reach + unit.radius + self.widest
        x, y = unit.position
        out: list[UnitView] = []
        cells = self.cells
        for i in range(math.floor((x - r) / CELL), math.floor((x + r) / CELL) + 1):
            for j in range(math.floor((y - r) / CELL), math.floor((y + r) / CELL) + 1):
                out.extend(cells.get((i, j), ()))
        return out


class ArmedFirst(BehaviorBase):
    id = "armed_first"

    def __init__(self, cfg: ArmedFirstConfig, threats: ThreatsConfig | None = None) -> None:
        super().__init__(cfg)
        self.first = cfg
        self.in_lease_caps = cfg.capped  # false: in no lease cap (the module docstring)
        self.air = Air.of_config(threats)
        self.skip = frozenset(cfg.skip_types)
        self.armed_types = frozenset(cfg.armed_types)
        self.no_target_loops = seconds_to_loops(cfg.no_target_s)
        self.target: dict[int, int] = {}  # unit -> the enemy it was sent at
        self.refused: dict[int, int] = {}  # enemy -> loop: refused as a target until then
        self.refused_loops = seconds_to_loops(cfg.refused_target_s)
        # unit -> your last order to it was an a-move (True) or another (False): note_human_command
        self.amoved: dict[int, bool] = {}
        self.no_target_since: dict[
            int, int
        ] = {}  # unit -> the loop it was first seen idle near armed
        self.lease_of: Callable[[int], Lease | None] | None = None
        self._seen: tuple[Snapshot, Enemies] | None = None

    def wire(self, services: Services) -> None:
        self.lease_of = services.lease_of

    # ------------------------------------------------------------ the enemies

    def has_weapon(self, e: UnitView) -> bool:
        return self.air.armed(e) or e.type_name in self.armed_types

    def harmless(self, e: UnitView) -> bool:
        """No weapon and not of armed_types, or a structure not finished."""
        return not self.has_weapon(e) or (e.is_structure and e.build_progress < 1.0)

    def targetable(self, e: UnitView, snap: Snapshot) -> bool:
        return (
            not e.is_burrowed
            and not e.cloaked
            and not e.invulnerable
            and e.tag not in snap.enemy_unseen
            and self.refused.get(e.tag, -1) < snap.loop
        )

    def enemies(self, snap: Snapshot) -> Enemies:
        """The enemies in sight, sorted once a step: units and the structures in sight."""
        if self._seen is not None and self._seen[0] is snap:
            return self._seen[1]
        armed: list[UnitView] = []
        harmless: set[int] = set()
        workers = snap.enemy_non_army
        for e in (*snap.enemies, *snap.enemy_structures):
            if e.type_name == INTERCEPTOR:
                continue  # its carrier's: neither
            if self.harmless(e):
                harmless.add(e.tag)
            elif e.type_name not in workers and self.targetable(e, snap):
                armed.append(e)
        seen = Enemies(armed, harmless)
        self._seen = (snap, seen)
        return seen

    def keep_slack(self) -> float:
        """While it has the unit: keep_slack, never less than range_slack (what started it)."""
        return max(self.first.keep_slack, self.first.range_slack)

    def armed_in_range(
        self, unit: UnitView, snap: Snapshot, slack: float | None = None
    ) -> list[UnitView]:
        """Armed enemies it can shoot, within its range + `slack` (default range_slack)."""
        slack = self.first.range_slack if slack is None else slack
        reach = self.air.best(unit) + slack
        out = []
        for e in self.enemies(snap).near(unit, reach):
            ours = self.air.against(unit, e)
            if ours > 0 and edge(unit, e) <= ours + slack:
                out.append(e)
        return out

    def threat(self, e: UnitView, unit: UnitView) -> bool:
        """It can shoot this unit of ours (a flyer: anti-air)."""
        return self.air.against(e, unit) > 0

    def pick(self, unit: UnitView, snap: Snapshot) -> UnitView | None:
        """Within its range + keep_slack: one that can shoot it first, then one in range +
        range_slack, then the least life + shields left. The one it was sent at is kept while it
        is still within range + keep_slack and no better kind is."""
        close = self.armed_in_range(unit, snap, self.keep_slack())
        if not close:
            return None
        near = self.first.range_slack

        def far(e: UnitView) -> bool:
            return edge(unit, e) > self.air.against(unit, e) + near

        best = min(
            close,
            key=lambda e: (not self.threat(e, unit), far(e), e.hit_points, edge(unit, e), e.tag),
        )
        kept = self.target.get(unit.tag)
        for e in close:
            if e.tag == kept and self.threat(e, unit) == self.threat(best, unit):
                return e
        return best

    # ------------------------------------------------------------ whose and which

    def ours(self, unit: UnitView, snap: Snapshot) -> bool:
        """One it may send: an army unit of ours with a weapon."""
        return (
            not unit.is_structure
            and unit.build_progress >= 1.0
            and not unit.warping
            and unit.type_name not in snap.non_army
            and unit.type_name not in self.skip
            and unit.type_name != INTERCEPTOR
            and unit.tag not in snap.dead
            and self.air.armed(unit)
        )

    def your_amove(self, unit: UnitView) -> bool:
        """Your last order to it was an a-move; none given: it attacks (an a-move the bot gave,
        a target the game picked) or stands. Not sent at an enemy by you, not moved."""
        yours = self.amoved.get(unit.tag)
        if yours is not None:
            return yours
        order = unit.order
        return order is None or order.ability_id in ATTACKS

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """Each of your orders to an own unit (the pipeline's hook): an a-move, or not."""
        self.amoved[tag] = observed.ability_id in ATTACKS and observed.target_tag is None

    def held_above(self, tag: int) -> bool:
        """Leased by a behavior of a higher priority, or by this one: nothing to ask for."""
        if self.lease_of is None:
            return False
        lease = self.lease_of(tag)
        return lease is not None and (lease.behavior == self.id or lease.priority > self.priority)

    # ------------------------------------------------------------ the behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        if len(self.amoved) > len(snap.own) + 200:  # your orders to units that died
            self.amoved = {t: v for t, v in self.amoved.items() if t in snap.own}
            self.target = {t: e for t, e in self.target.items() if t in snap.own}
        seen = self.enemies(snap)
        if not seen.armed:
            self.no_target_since = {}
            return []  # nothing armed in sight (most steps of a game)
        harmless = seen.harmless
        waited: dict[int, int] = {}
        found: list[LeaseRequest] = []
        for unit in snap.own.values():
            target = attack_target(unit)
            if target is not None and target not in harmless:
                continue  # on an armed enemy (the game's choice), or on no enemy in sight
            if not self.ours(unit, snap) or not self.your_amove(unit):
                continue
            if self.held_above(unit.tag):
                continue
            close = self.armed_in_range(unit, snap)
            if not close:
                continue
            if target is None:  # none yet: SC2 picks one within a few loops on its own
                since = self.no_target_since.get(unit.tag, snap.loop)
                waited[unit.tag] = since
                if snap.loop - since < self.no_target_loops:
                    continue
                reason = f"armed_first: no target, {close[0].type_name} in range"
            else:
                reason = f"armed_first: on a harmless enemy, {close[0].type_name} in range"
            found.append(self.request(unit.tag, reason=reason))
        self.no_target_since = waited
        return found

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        target = self.pick(unit, snap)
        if target is None:
            self.target.pop(unit.tag, None)
            return None
        self.target[unit.tag] = target.tag
        return Command(ATTACK, target_tag=target.tag)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        if not self.armed_in_range(unit, snap, self.keep_slack()):
            self.target.pop(unit.tag, None)
            return True
        return False

    def note_refused_target(self, target: int, result: str, loop: int) -> None:
        """The game refused an attack on `target` (the pipeline's hook): not sent at it again
        for a while."""
        self.refused[target] = loop + self.refused_loops
        self.refused = {t: until for t, until in self.refused.items() if until >= loop}

    # ------------------------------------------------------------ kite's shot

    def ranks_last(self, e: UnitView) -> bool:
        """Kite's target_in_range: a harmless enemy after an armed one (`kite_too`)."""
        return self.first.kite_too and self.harmless(e)
