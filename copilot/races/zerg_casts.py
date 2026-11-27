"""Two Zerg casts (Steven, 2026-11-26: "再帮我想一下, 还有哪些兵种的哪些技能是可以自动释放的?",
then "交给会话做第一批吧"; docs/races/zerg.md Z40, Z41, deviations 155, 156; the lurker's burrow,
Z42, goes into the shared deploy behavior). Each is a race behavior with off / remind / auto
(default auto), its own config in config/races/zerg.yaml.

  auto_transfuse  a queen transfuses (TRANSFUSION_TRANSFUSION, 1664) an own unit or building hurt
                  in a fight and worth it: at most `below` of its life, missing at least the
                  heal, worth `min_value`, hit within `hit_window_s`, no transfusion on it (buff)
                  nor one sent within `target_cooldown_s`. The queen keeps the energy of her job
                  (QueenRoles: an inject queen her next inject, a creep queen her next tumor),
                  and stands on creep (SC2 refuses the cast off creep: NotSupported); the
                  nearest that can wins, one target a queen. `!transfuse`
  auto_bile       a ravager throws Corrosive Bile (EFFECT_CORROSIVEBILE, 2338) only at what
                  cannot move away, so it hits: a sieged tank, a landed liberator, a burrowed
                  widow mine or lurker, a force field, an enemy building that shoots ground or a
                  bunker (the snapshot's enemy_defense). As many as it takes: ceil(life +
                  shields / damage), less the biles already in the air at it (ours and yours,
                  within `land_s`). A ravager within `cast_range`, not within `cooldown_s` of its
                  last bile; the most valuable target first. Moving units are yours. `!bile`

Each is a CastBehavior (copilot/micro/cast.py): `choose` gives the casts of the step, `why` each
lease's reason; the shared base sends them and tells when they are done. Who was hit lately is
copilot/micro/damage.py's DamageWatch.

Measured in this SC2 (scenario zerg_casts, rule 3; the ids in burnysc2 and stableid-98745):
transfusion 50 energy, 75 life at once, the TRANSFUSION buff 7.14 s, cast range 7, the queen on
creep (the target need not be); bile 60 damage (armor 1: 60), lands 2.23 s after the order, cast
range 9. The ranges are read from the game data (bot_query) when there is one; the energy, damage
and times are config. Rule 4: every cast is a lease's command.
"""

from __future__ import annotations

import math
from typing import Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import seconds_to_loops
from copilot.lease.models import Command
from copilot.micro.cast import CastBehavior, cast_range, costs_of
from copilot.micro.damage import DamageWatch
from copilot.micro.geometry import gap
from copilot.races.base import RaceProfile
from copilot.races.zerg_macro import QueenRoles
from copilot.races.zerg_settings import AutoBileConfig, AutoTransfuseConfig
from copilot.snapshot import ObservedCommand, Point, Snapshot, UnitView, distance

TRANSFUSE = AbilityId.TRANSFUSION_TRANSFUSION.value  # 1664
BILE = AbilityId.EFFECT_CORROSIVEBILE.value  # 2338
TRANSFUSED = BuffId.TRANSFUSION.name
QUEEN = UnitTypeId.QUEEN.name
RAVAGER = UnitTypeId.RAVAGER.name
# what cannot move away from a bile (the snapshot's enemy_defense adds the buildings)
STILL = frozenset(
    {
        UnitTypeId.SIEGETANKSIEGED.name,
        UnitTypeId.LIBERATORAG.name,
        UnitTypeId.WIDOWMINEBURROWED.name,
        UnitTypeId.LURKERMPBURROWED.name,
        UnitTypeId.FORCEFIELD.name,
    }
)


class OneCast(CastBehavior):
    """Zerg's casts on the shared CastBehavior (copilot/micro/cast.py, its steps and `done`):
    not macro leases (each sets macro False) and not in rule 5's army share, as before."""

    in_army_share = False  # one step: rule 5's army share is for moves that last


# ------------------------------------------------------------------ auto_transfuse


class AutoTransfuse(OneCast):
    """auto_transfuse (module docstring)."""

    id = "auto_transfuse"
    macro = False  # a cast in a fight: not behind the macro leases' cap (drones, overlords)
    cast_id = TRANSFUSE

    def __init__(self, cfg: AutoTransfuseConfig, race: RaceProfile, roles: QueenRoles) -> None:
        super().__init__(cfg, race)
        self.t_cfg = cfg
        self.roles = roles
        self.unit_types = frozenset({QUEEN})
        self.cast_range = cfg.cast_range
        self.hit_loops = seconds_to_loops(cfg.hit_window_s)
        self.cooldown_loops = seconds_to_loops(cfg.target_cooldown_s)
        self.values: dict[str, int] = {}  # type -> minerals + gas (game data)
        self.damage = DamageWatch()  # who lost life lately: in a fight
        self._given: dict[int, int] = {}  # target tag -> loop a transfusion was sent at it
        self._pending: dict[int, tuple[int, float]] = {}  # queen -> (target, energy then)
        # queens on creep (bot_query, a step old; None: not read yet, as in the tests): SC2
        # refuses a transfusion from a queen off creep (NotSupported; scenario zerg_casts: on
        # creep at a roach off it, Success; off creep at one on it, NotSupported)
        self.on_creep: set[int] | None = None
        self._loop = -1
        self.saved: list[str] = []  # "m:ss TYPE" (the summary)

    async def bot_query(self, bot: Any) -> None:
        """The cast range (once), the own types' values from the game data, and which queens
        stand on creep (the game's creep grid)."""
        self.on_creep = {q.tag for q in bot.units(UnitTypeId.QUEEN) if bot.has_creep(q.position)}
        if not self._read:
            self._read = True
            self.cast_range = cast_range(bot, TRANSFUSE) or self.t_cfg.cast_range
        names = {u.type_id.name for u in bot.all_own_units}
        costs_of(bot, names, self.values)

    def watch(self, snap: Snapshot) -> None:
        """Who lost life this step, and the targets' cooldowns (once a step)."""
        if snap.loop == self._loop:
            return
        self._loop = snap.loop
        self.damage.observe(snap, [u for u in snap.own.values() if u.health_max > 0])
        self._given = {
            t: at for t, at in self._given.items() if snap.loop - at <= self.cooldown_loops
        }

    def keep(self, queen: UnitView) -> float:
        """The energy her job keeps: an inject queen's next inject, a creep queen's tumor."""
        if queen.tag in self.roles.inject.values():
            return self.t_cfg.inject_keep
        if queen.tag in self.roles.creep:
            return self.t_cfg.creep_keep
        return 0.0

    def hurt(self, snap: Snapshot) -> list[UnitView]:
        """Own units and buildings worth a transfusion now, the most valuable first."""
        c = self.t_cfg
        since = snap.loop - self.hit_loops
        out = []
        for u in snap.own.values():
            if not snap.alive(u.tag) or u.health_max <= 0 or u.build_progress < 1.0:
                continue
            if not self.damage.hit_since(u.tag, since):
                continue
            if u.tag in self._given or TRANSFUSED in u.buffs:
                continue
            missing = u.health_max - u.life
            if u.health_percentage > c.below or missing < c.min_missing:
                continue
            if self.values.get(u.type_name, 0) < c.min_value:
                continue
            out.append(u)
        return sorted(out, key=lambda u: (-self.values.get(u.type_name, 0), u.tag))

    def pairs(self, snap: Snapshot) -> list[tuple[UnitView, UnitView]]:
        """(queen, target): the nearest queen with the energy past her job's for each target."""
        self.roles.update(snap)
        self.watch(snap)
        reach = self.cast_range + self.t_cfg.walk
        queens = [
            q
            for q in snap.own.values()
            if q.type_name == QUEEN
            and snap.alive(q.tag)
            and not q.is_burrowed
            and q.energy >= self.t_cfg.energy + self.keep(q)
            and not any(o.ability_id == TRANSFUSE for o in q.orders)
            and (self.on_creep is None or q.tag in self.on_creep)
        ]
        out: list[tuple[UnitView, UnitView]] = []
        for target in self.hurt(snap):
            near = [  # the queen's middle to the target's edge
                q
                for q in queens
                if q.tag != target.tag
                and gap(q.position, 0.0, target.position, target.radius) <= reach
            ]
            if not near:
                continue
            queen = min(near, key=lambda q: distance(q.position, target.position))
            queens.remove(queen)
            out.append((queen, target))
        return out

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        return {q.tag: Command(TRANSFUSE, target_tag=t.tag) for q, t in self.pairs(snap)}

    def why(self, tag: int, command: Command, snap: Snapshot) -> str:
        queen = snap.own.get(tag)
        target = snap.own.get(command.target_tag) if command.target_tag is not None else None
        if queen is None or target is None:
            return super().why(tag, command, snap)
        away = distance(queen.position, target.position)
        return (
            f"transfuse {target.type_name} at {target.health_percentage:.0%}, {away:.1f} away, "
            f"energy {queen.energy:.0f}"
        )

    def landed(self, unit: UnitView, snap: Snapshot) -> bool:
        """The target carries the transfusion, or her energy went down by most of a cast."""
        target_tag, energy = self._pending.get(unit.tag, (0, 0.0))
        target = snap.own.get(target_tag)
        if target is not None and TRANSFUSED in target.buffs:
            return True
        return unit.energy <= energy - 0.8 * self.t_cfg.energy

    def sent(self, unit: UnitView, command: Command, snap: Snapshot) -> None:
        if command.target_tag is not None:
            self._pending[unit.tag] = (command.target_tag, unit.energy)
            self._given[command.target_tag] = snap.loop
            target = snap.own.get(command.target_tag)
            t = snap.time
            name = target.type_name if target is not None else "?"
            self.saved.append(f"{int(t // 60)}:{int(t % 60):02d} {name}")

    def remind(self, snap: Snapshot) -> str | None:
        return self.say("transfuse", snap) if self.pairs(snap) else None

    def report(self) -> dict[str, Any]:
        return {
            "line": f"transfusions: {self.cast} ({', '.join(self.saved[:8])}); "
            f"{self.lines} remind lines",
            "cast": self.cast,
            "items": list(self.saved),
            "lines": self.lines,
        }


# ------------------------------------------------------------------ auto_bile


class AutoBile(OneCast):
    """auto_bile (module docstring)."""

    id = "auto_bile"
    macro = False  # a cast in a fight: not behind the macro leases' cap
    cast_id = BILE

    def __init__(self, cfg: AutoBileConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.b_cfg = cfg
        self.unit_types = frozenset({RAVAGER})
        self.cast_range = cfg.cast_range
        self.land_loops = seconds_to_loops(cfg.land_s)
        self.cooldown_loops = seconds_to_loops(cfg.cooldown_s)
        self.values: dict[str, int] = {}  # enemy type -> minerals + gas (game data)
        self._thrown: dict[int, int] = {}  # ravager tag -> loop of its last bile (ours, yours)
        self._air: list[tuple[int, Point]] = []  # (loop, where) biles in the air
        self._aims: dict[int, UnitView] = {}  # this step: ravager tag -> its target
        self.hits: list[str] = []  # "m:ss TYPE" (the summary)

    async def bot_query(self, bot: Any) -> None:
        if not self._read:
            self._read = True
            self.cast_range = cast_range(bot, BILE) or self.b_cfg.cast_range
        names = {u.type_id.name for u in (*bot.enemy_units, *bot.enemy_structures)}
        costs_of(bot, names, self.values)

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """Your bile: that ravager's cooldown, and a bile in the air at the point."""
        if observed.ability_id == BILE:
            self._thrown[tag] = loop
            if observed.target_point is not None:
                self._air.append((loop, observed.target_point))

    def targets(self, snap: Snapshot) -> list[UnitView]:
        """What cannot move away: STILL enemy units and enemy_defense, not invulnerable."""
        found = [u for u in snap.enemies if u.type_name in STILL]
        found += list(snap.enemy_defense)
        seen: set[int] = set()
        out = []
        for u in found:
            if u.tag in seen or u.invulnerable or u.tag in snap.dead:  # alive: own units
                continue
            seen.add(u.tag)
            out.append(u)
        return sorted(out, key=lambda u: (-self.values.get(u.type_name, 0), u.tag))

    def needed(self, target: UnitView, snap: Snapshot) -> int:
        """Biles it takes, less those in the air at it."""
        total = target.hit_points
        want = max(1, math.ceil(total / self.b_cfg.damage - 1e-9))
        near = target.radius + 0.5
        flying = sum(1 for _, p in self._air if distance(p, target.position) <= near)
        return max(0, want - flying)

    def pairs(self, snap: Snapshot) -> list[tuple[UnitView, UnitView]]:
        self._air = [(at, p) for at, p in self._air if snap.loop - at <= self.land_loops]
        self._thrown = {
            t: at for t, at in self._thrown.items() if snap.loop - at <= self.cooldown_loops
        }
        ravagers = [
            r
            for r in snap.own.values()
            if r.type_name == RAVAGER and snap.alive(r.tag) and r.tag not in self._thrown
        ]
        out: list[tuple[UnitView, UnitView]] = []
        for target in self.targets(snap):
            for _ in range(self.needed(target, snap)):
                near = [
                    r for r in ravagers if distance(r.position, target.position) <= self.cast_range
                ]
                if not near:
                    break
                ravager = min(near, key=lambda r: distance(r.position, target.position))
                ravagers.remove(ravager)
                out.append((ravager, target))
        return out

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        self._aims = {r.tag: target for r, target in self.pairs(snap)}
        return {tag: Command(BILE, target_point=t.position) for tag, t in self._aims.items()}

    def why(self, tag: int, command: Command, snap: Snapshot) -> str:
        target = self._aims.get(tag)
        return (
            f"bile at {target.type_name}" if target is not None else super().why(tag, command, snap)
        )

    def sent(self, unit: UnitView, command: Command, snap: Snapshot) -> None:
        self._thrown[unit.tag] = snap.loop
        if command.target_point is not None:
            self._air.append((snap.loop, command.target_point))
            at = command.target_point
            hit = min(
                self.targets(snap),
                key=lambda u: distance(u.position, at),
                default=None,
            )
            t = snap.time
            name = hit.type_name if hit is not None else "?"
            self.hits.append(f"{int(t // 60)}:{int(t % 60):02d} {name}")

    def remind(self, snap: Snapshot) -> str | None:
        return self.say("bile", snap) if self.pairs(snap) else None

    def report(self) -> dict[str, Any]:
        return {
            "line": f"biles: {self.cast} ({', '.join(self.hits[:8])}); {self.lines} remind lines",
            "cast": self.cast,
            "items": list(self.hits),
            "lines": self.lines,
        }
