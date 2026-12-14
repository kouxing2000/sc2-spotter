"""auto_yamato: a Battlecruiser fires its Yamato Cannon at an enemy worth it (Steven, 2026-12-10,
"三项都做"; deviations 245-249; the bar for a cheap target and the kills, 2026-12-13: 253, 254).

Mode off / remind / auto, default auto; `!yamato off|remind|auto`. Measured in this SC2
(5.0.17, scenario terran_yamato, rule 3; runs/scenario-terran_yamato-20261210-120322):
  - YAMATO_YAMATOGUN (401) needs the Weapon Refit research at a Fusion Core
    (BATTLECRUISERENABLESPECIALIZATIONS): the game does not list it for a Battlecruiser
    before, and does after
  - cast range 10 (the game data's), edge to edge: a BC 9.75 from an ultralisk's edge casts
    where it stands, one 10.25 away flies 0.43 in first
  - 240 damage, armor does not lower it (an ultralisk, armor 2, lost 240; a Carrier and a
    Tempest lost 240 of life + shields)
  - a BC in range carries the order 2.3 s (the channel; the game lists Yamato all that time),
    then fires: the order goes, and the game gives the BC an attack on the target
    (ATTACK_BATTLECRUISER, 3771). The shot flies 0.36 s (7.25 edge to edge) to 0.53 s (8.47):
    the hit 2.7 s after the order. The cooldown, 71.8 s, starts as it fires
  - your order during the channel does not stop it: a move and a stop sent 0.27 s after the
    Yamato were queued behind it (orders [401, move]), the Yamato fired and was spent
  - the BC has no weapons in the game data (its guns are not there: the snapshot's ranges are
    0) and no energy

Every step, the pairs (BC, target):
  ready     a finished BATTLECRUISER, alive, with the research (`research`), not carrying a
            Yamato or a Tactical Jump already (yours or ours: never sent over one), with no shot
            of its own on the way, not within `cooldown_s` of its last hit, not yours
            (`cancelled_s`), and the game lists Yamato for it: get_available_abilities in
            `bot_query`, asked only for the BCs that would cast, at most every `ask_every_s`;
            an answer counts for `answer_s`, and only one asked after the BC was last seen
            carrying the order (the game lists it then)
  targets   visible enemies (units and the defense structures: a planetary fortress), in
            vision (not Snapshot.enemy_unseen), not cloaked or burrowed (snapshot.hidden), not
            invulnerable; a type of `prefer`, or worth `min_value` (minerals + gas, the game
            data's: 250, so a corruptor or an immortal, not a ravager's 200; deviation 253) or
            more. In `prefer`'s order (the enemy's capital ships, Thors, ultralisks, brood lords,
            sieged tanks, planetary fortresses, casters), then the most valuable, then the least
            life left (a kill), then the tag
  worth it  its life + shields, less `damage` for each Yamato on the way at it (ours and
            yours), must be at least `min_left` x `damage` (72: not one the guns finish anyway)
            for the first Yamato at a type of `prefer` (an infestor at 90 is one), and
            `min_left_other` x `damage` (120) at any other type (a hurt corruptor at 110 is not;
            Steven's game 20261210-134803: 12 casts, at ravagers with 116-120 left, overseers,
            infestors; deviation 253); `again_left` x `damage` (240: another one is used whole)
            with one on the way or one landed within `again_s`. So two BCs never fire at a Thor
            (400: 160 left after one), a Carrier (450: 210) or a Tempest (350), but may at an
            enemy BC (550: 310) or an ultralisk (500: 260)
  reach     the BC's edge within `cast_range` (the game data's) + `walk` of the target's edge;
            the nearest ready BC gets it, one target a BC
A shot is on the way from the order (ours: `sent`; yours: the BC's order, or your command seen
in `note_human_command`) until its target is hit (it lost `hit_share` of a Yamato in one step,
`hit_after_s` or more after the order: two shots at one target, one drop, one hit, the oldest
first) or died, or its BC no longer carries the order for `land_s` (the shot's flight). A target
that died is a hit too, "killed" (deviation 254: a Yamato that kills leaves no drop to see, and
Steven's game said "0 hits seen" for 12 casts), when the shot is `hit_after_s` old and its BC
had fired: seen without the order, in a step before, while the target lived (the order goes as
it fires, 0.36 s or more before the hit). So guns that kill the target during the channel are
not a hit; guns that kill it while the shot flies are (no way to tell). A shot that hit starts
the BC's local cooldown (it is not asked about meanwhile).

The lease (deviation 246): not macro, not in rule 5's army share (Zerg's casts' flags),
priority 47 (above kite 45 and auto_join 40, which it takes the BC from; below unseen_fire 48,
low_hp_retreat 50 and support_safety 55), restore prior (the BC's own order back, say your
attack-move: the game queues it behind its attack at the target, 2.1 s in the thor trial, more
than 3 s at a Carrier); done once the order is gone (fired). A BC you ordered
within `min_human_quiet_ms` is yours; your command during the cast ends the lease (rule 4; the
game queues it behind the Yamato), and the BC is yours for `cancelled_s`. A BC carrying a
Yamato, yours or ours, is taken by no other behavior meanwhile (lease.keep_channels,
copilot/lease/manager.py: deviation 247). The game's attack after the shot is not your
take-back (the detector reads a BC's own orders as the general ones: `general` in
copilot/lease/models.py, deviation 248).
remind: "可以放大和炮" (reminders.yamato_ready) with the targets' names on the screen.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from pydantic import Field
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

from copilot.config import MacroBehaviorConfig, RestoreMode, seconds_to_loops
from copilot.lease.models import Command, LeaseRequest
from copilot.micro.base import Services
from copilot.micro.cast import CastBehavior, cast_range
from copilot.micro.geometry import gap
from copilot.races.base import RaceProfile
from copilot.snapshot import ObservedCommand, Snapshot, UnitView, distance, hidden

YAMATO = AbilityId.YAMATO_YAMATOGUN.value  # 401
JUMP = AbilityId.EFFECT_TACTICALJUMP.value  # a BC jumping is left alone
BUSY = frozenset({YAMATO, JUMP})
BATTLECRUISER = UnitTypeId.BATTLECRUISER.name
REFIT = UpgradeId.BATTLECRUISERENABLESPECIALIZATIONS.name
REMIND = "yamato_ready"
# what hurts us most, in this order (Steven's list, 2026-12-10)
PREFER = (
    "BATTLECRUISER",
    "CARRIER",
    "TEMPEST",
    "MOTHERSHIP",
    "THOR",
    "THORAP",
    "ULTRALISK",
    "BROODLORD",
    "SIEGETANKSIEGED",
    "LIBERATORAG",
    "PLANETARYFORTRESS",
    "INFESTOR",
    "HIGHTEMPLAR",
    "VIPER",
    "RAVEN",
    "DISRUPTOR",
)


class AutoYamatoConfig(MacroBehaviorConfig):
    """config/races/terran.yaml `auto_yamato:` (copilot.races.terran.TerranConfig)."""

    priority: int = 47  # above kite (45) and auto_join (40); below unseen_fire (48)
    # the 2.3 s channel and a short flight in (1 beyond the range: about 1 s more); the lease
    # ends as the BC fires
    max_duration_s: float = Field(default=5.0, gt=0.0)
    min_human_quiet_ms: int = 500  # a BC you just ordered (maybe your own Yamato) is yours
    restore: RestoreMode = "prior"  # the BC goes back to what it was doing
    color: tuple[int, int, int] = (255, 60, 160)
    label: str = "AI-yamato"
    remind_cooldown_s: float = Field(default=15.0, ge=0.0)
    research: str | None = REFIT  # null: the game's list alone decides
    damage: float = Field(default=240.0, gt=0.0)  # measured: 240, armor does not lower it
    cast_range: float = Field(default=10.0, gt=0.0)  # the game data's when it is read
    walk: float = Field(default=1.0, ge=0.0)  # a target this far beyond the range: it flies in
    min_value: int = Field(default=250, ge=0)  # minerals + gas, for a type not in `prefer`
    prefer: tuple[str, ...] = PREFER
    min_left: float = Field(default=0.3, ge=0.0)  # the first Yamato: life + shields x damage
    min_left_other: float = Field(default=0.5, ge=0.0)  # ... at a type not in `prefer`
    again_left: float = Field(default=1.0, ge=0.0)  # each further one: what the others leave
    again_s: float = Field(default=10.0, ge=0.0)  # a target hit this recently: again_left
    land_s: float = Field(default=1.0, ge=0.0)  # a shot counts this long after the order went
    pending_max_s: float = Field(default=8.0, gt=0.0)  # and no longer than this in all
    cooldown_s: float = Field(default=71.0, ge=0.0)  # measured: 71.8 from the fire
    ask_every_s: float = Field(default=0.5, ge=0.0)  # the game is asked at most this often
    answer_s: float = Field(default=1.0, gt=0.0)  # its answer counts this long
    # the hit: the target lost at least this share of `damage` from one step to the next
    hit_share: float = Field(default=0.5, gt=0.0, le=1.0)
    hit_after_s: float = Field(default=2.0, ge=0.0)  # no hit sooner (measured: 2.7 s in range)
    refused_s: float = Field(default=1.0, ge=0.0)  # a BC the lease manager refused: another
    refused_target_s: float = Field(default=10.0, ge=0.0)  # a target the game refused
    # your command to a BC while our Yamato is on (rule 4 ended the lease): that BC is
    # yours this long, beyond lease.human_cooldown_s
    cancelled_s: float = Field(default=5.0, ge=0.0)


@dataclass
class Shot:
    """A Yamato on the way: whose, at what, since when."""

    bc: int
    target: int
    loop: int  # sent or first seen
    seen: int  # the last loop the BC carried the order (or the send)
    carried: bool = False  # the BC was seen carrying it
    fired: int | None = None  # the first loop it no longer did, its target alive: it fired


class AutoYamato(CastBehavior):
    """auto_yamato (module docstring)."""

    id = "auto_yamato"
    macro = False  # a cast in a fight: not behind the macro leases' cap
    in_army_share = False  # one cast: rule 5's army share is for moves that last
    cast_id = YAMATO

    def __init__(self, cfg: AutoYamatoConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.y = cfg
        self.unit_types = frozenset({BATTLECRUISER})
        self.cast_range = cfg.cast_range
        self.prefer = {name: i for i, name in enumerate(cfg.prefer)}
        self.land_loops = seconds_to_loops(cfg.land_s)
        self.again_loops = seconds_to_loops(cfg.again_s)
        self.pending_loops = seconds_to_loops(cfg.pending_max_s)
        self.cooldown_loops = seconds_to_loops(cfg.cooldown_s)
        self.ask_loops = seconds_to_loops(cfg.ask_every_s)
        self.answer_loops = seconds_to_loops(cfg.answer_s)
        self.refused_loops = seconds_to_loops(cfg.refused_s)
        self.hit_after_loops = seconds_to_loops(cfg.hit_after_s)
        self.refused_target_loops = seconds_to_loops(cfg.refused_target_s)
        self.cancelled_loops = seconds_to_loops(cfg.cancelled_s)
        self.lease_loops = seconds_to_loops(cfg.max_duration_s)
        self.value_of: Any = None  # name -> minerals + gas (wire(): the game data's)
        self.shots: dict[int, Shot] = {}  # BC tag -> its shot on the way
        self.cooling: dict[int, int] = {}  # BC tag -> loop its shot hit
        self.busy_seen: dict[int, int] = {}  # BC tag -> last loop it carried a Yamato
        self.available: dict[int, tuple[int, bool]] = {}  # BC tag -> (loop asked, listed)
        self.asking: set[int] = set()  # BCs to ask the game about (wanted -> bot_query)
        self._asking_loop = -(10**9)
        self._asked_loop = -(10**9)
        self._loop = 0  # the last snapshot's loop (bot_query stamps its answers with it)
        self._watched = -1
        self._refused: dict[int, int] = {}  # BC tag -> loop the lease manager refused it
        self._refused_targets: dict[int, int] = {}  # target tag -> loop the game refused it
        self._cancelled: dict[int, int] = {}  # BC tag -> loop you ordered it in our cast
        self._life: dict[int, float] = {}  # a shot's target -> its life + shields last step
        self._aims: dict[int, UnitView] = {}  # this step's choice: BC tag -> target
        self.aimed: list[str] = []  # "m:ss TYPE" for each cast (the summary)
        self.landed_shots = 0
        self.killed = 0  # of landed_shots: the target died (deviation 254)
        self.recent: dict[int, int] = {}  # target tag -> loop a Yamato hit it
        self.screen: str | None = None  # ASCII line with the remind (the hooks' `screen`)

    def wire(self, services: Services) -> None:
        """Targets weighed by the game data's unit values."""
        self.value_of = services.value_of

    # ------------------------------------------------------------ the game's answers

    async def bot_query(self, bot: Any) -> None:
        """The cast range (once), and whether the game lists Yamato for the BCs that would
        cast (at most every ask_every_s; a BC without a fresh answer at once)."""
        if not self._read:
            self._read = True
            self.cast_range = cast_range(bot, YAMATO) or self.y.cast_range
        if not self.asking or self._loop - self._asking_loop > 2 * self.ask_loops + 4:
            return  # nobody would cast lately (off, or nothing worth it)
        fresh = any(not self._answered(t) for t in self.asking)
        if not fresh and self._loop - self._asked_loop < self.ask_loops:
            return
        bcs = [u for u in bot.units if u.tag in self.asking]
        if not bcs:
            return
        self._asked_loop = self._loop
        try:
            found = await bot.get_available_abilities(bcs)
        except Exception as error:  # no answer: nobody casts (asked again later)
            print(f"[copilot] auto_yamato: available abilities: {error}", flush=True)
            return
        for u, abilities in zip(bcs, found, strict=False):
            self.available[u.tag] = (self._loop, any(a.value == YAMATO for a in abilities))
        alive = {u.tag for u in bot.units}
        self.available = {t: a for t, a in self.available.items() if t in alive}

    def _answered(self, tag: int) -> bool:
        """An answer for it, newer than the last time it carried a Yamato."""
        answer = self.available.get(tag)
        if answer is None or self._loop - answer[0] > self.answer_loops:
            return False
        return answer[0] > self.busy_seen.get(tag, -(10**9))

    def listed(self, tag: int) -> bool:
        answer = self.available.get(tag)
        return self._answered(tag) and answer is not None and answer[1]

    # ------------------------------------------------------------ the shots on the way

    def watch(self, snap: Snapshot) -> None:
        """Once a step: the BCs carrying a Yamato (yours too) and the shots that landed."""
        if snap.loop == self._watched:
            return
        self._watched = snap.loop
        self._loop = snap.loop
        enemies = self.enemies_by_tag(snap)
        self.cooling = {
            t: at for t, at in self.cooling.items() if snap.loop - at < self.cooldown_loops
        }
        for u in snap.own.values():
            if u.type_name != BATTLECRUISER:
                continue
            for o in u.orders:
                if o.ability_id in BUSY:
                    self.busy_seen[u.tag] = snap.loop
                # a BC that has hit carries the order a second longer: no new shot
                if o.ability_id == YAMATO and o.target_tag is not None:
                    if u.tag not in self.cooling:
                        self._note_shot(u.tag, o.target_tag, snap.loop)
                    if u.tag in self.shots:
                        self.shots[u.tag].seen = snap.loop
                        self.shots[u.tag].carried = True
        for shot in self.shots.values():  # its BC dropped the order, the target alive: fired
            fired = shot.carried and shot.seen < snap.loop and shot.target not in snap.dead
            if fired and shot.fired is None:
                shot.fired = snap.loop
        hits = self.hits_now(enemies, snap.loop, snap.dead)
        kills = self.kills_now(snap.dead, snap.loop)
        for bc in (*hits, *kills):
            del self.shots[bc]
            self.cooling[bc] = snap.loop
            self.landed_shots += 1
        self.killed += len(kills)
        for bc, shot in list(self.shots.items()):
            dead = shot.target in snap.dead
            gone = snap.loop - shot.seen > self.land_loops
            if dead or gone or snap.loop - shot.loop > self.pending_loops:
                del self.shots[bc]
        # each shot's target's life + shields this step: a Yamato is one step's big drop
        targets = {s.target for s in self.shots.values()}
        self._life = {t: enemies[t].hit_points for t in targets if t in enemies}
        self._refused = {
            t: at for t, at in self._refused.items() if snap.loop - at < self.refused_loops
        }
        self.recent = {t: at for t, at in self.recent.items() if snap.loop - at < self.again_loops}
        self.waiting = {t: s for t, s in self.waiting.items() if self.casting(t, snap.loop)}

    def by_target(self) -> dict[int, list[Shot]]:
        out: dict[int, list[Shot]] = {}
        for shot in self.shots.values():
            out.setdefault(shot.target, []).append(shot)
        return out

    def hits_now(
        self, enemies: dict[int, UnitView], loop: int, dead: frozenset[int] = frozenset()
    ) -> list[int]:
        """The BCs whose shot hit this step: a target that lost hit_share x damage or more
        since the last step took round(lost / damage) Yamatos (at least one), the oldest shots
        at it that are at least `hit_after_s` old (two BCs at one BC: one drop, one hit). A
        target that died: kills_now."""
        out: list[int] = []
        for target, shots in self.by_target().items():
            seen, before = enemies.get(target), self._life.get(target)
            if seen is None or before is None or target in dead:
                continue
            lost = before - seen.hit_points
            if lost < self.y.hit_share * self.y.damage:
                continue
            count = max(1, round(lost / self.y.damage))
            old = sorted(
                (s for s in shots if loop - s.loop >= self.hit_after_loops),
                key=lambda s: (s.loop, s.bc),
            )
            out += [s.bc for s in old[:count]]
            self.recent[target] = loop
        return out

    def kills_now(self, dead: frozenset[int], loop: int) -> list[int]:
        """The BCs whose shot killed its target this step (deviation 254): the target died,
        the shot is `hit_after_s` old or more and its BC had fired (Shot.fired, an earlier
        step). Its life + shields last step over damage, rounded up (at least one), of those
        shots, the oldest first."""
        out: list[int] = []
        for target, shots in self.by_target().items():
            if target not in dead:
                continue
            fired = sorted(
                (
                    s
                    for s in shots
                    if s.fired is not None
                    and s.fired < loop
                    and loop - s.loop >= self.hit_after_loops
                ),
                key=lambda s: (s.loop, s.bc),
            )
            if not fired:
                continue
            before = self._life.get(target)
            count = 1 if before is None else max(1, math.ceil(before / self.y.damage - 1e-6))
            out += [s.bc for s in fired[:count]]
            self.recent[target] = loop
        return out

    def _note_shot(self, bc: int, target: int, loop: int) -> None:
        shot = self.shots.get(bc)
        if shot is None or shot.target != target:
            self.shots[bc] = Shot(bc, target, loop, loop)

    def on_the_way(self, target: int) -> int:
        return sum(1 for s in self.shots.values() if s.target == target)

    @staticmethod
    def enemies_by_tag(snap: Snapshot) -> dict[int, UnitView]:
        return {e.tag: e for e in (*snap.enemies, *snap.enemy_defense)}

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        """Your Yamato: a shot on the way at its target (the BC's order shows it too).
        Another command to a BC in our cast: it is yours for `cancelled_s`."""
        if observed.ability_id == YAMATO and observed.target_tag is not None:
            self.busy_seen[tag] = max(loop, self.busy_seen.get(tag, loop))
            self._note_shot(tag, observed.target_tag, loop)
        elif self.casting(tag, loop):
            self._cancelled[tag] = loop

    def casting(self, tag: int, loop: int) -> bool:
        """A cast of ours sent to it within its lease's time (`waiting` keeps one whose
        lease your command ended: no hook says so)."""
        sent = self.waiting.get(tag)
        return sent is not None and loop - sent.loop <= self.lease_loops

    def note_rejected(self, request: LeaseRequest, rule: int, loop: int) -> None:
        """The lease manager refused this BC (yours just now, another lease...): the target
        goes to another BC for a while."""
        self._refused[request.tag] = loop

    def note_refused_target(self, target: int, result: str, loop: int) -> None:
        """The game refused a Yamato at this target: not aimed at again for a while."""
        self._refused_targets[target] = loop

    # ------------------------------------------------------------ who, at what

    def worth(self, enemy: UnitView) -> float:
        value = self.value_of(enemy.type_name) if self.value_of is not None else None
        return float(value or 0.0)

    def targets(self, snap: Snapshot) -> list[UnitView]:
        """Visible enemies worth a Yamato, the most hurtful first (module docstring)."""
        c = self.y
        out: dict[int, UnitView] = {}
        for e in (*snap.enemies, *snap.enemy_defense):
            if e.tag in out or e.tag in snap.dead or e.tag in snap.enemy_unseen:
                continue
            if hidden(e) or e.invulnerable or e.hit_points <= 0:
                continue
            refused = self._refused_targets.get(e.tag)
            if refused is not None and snap.loop - refused < self.refused_target_loops:
                continue
            if e.type_name not in self.prefer and self.worth(e) < c.min_value:
                continue
            out[e.tag] = e
        last = len(self.prefer)
        return sorted(
            out.values(),
            key=lambda e: (self.prefer.get(e.type_name, last), -self.worth(e), e.hit_points, e.tag),
        )

    def ready(self, snap: Snapshot) -> list[UnitView]:
        """BCs that may cast now but for the game's answer (and those it is asked about)."""
        c = self.y
        if c.research and c.research not in snap.upgrades:
            return []
        out = []
        for u in snap.own.values():
            if u.type_name != BATTLECRUISER or not snap.alive(u.tag) or u.build_progress < 1.0:
                continue
            if any(o.ability_id in BUSY for o in u.orders) or u.tag in self.shots:
                continue
            if u.tag in self.cooling:
                continue
            refused = self._refused.get(u.tag)
            if refused is not None and snap.loop - refused < self.refused_loops:
                continue
            cancelled = self._cancelled.get(u.tag)
            if cancelled is not None and snap.loop - cancelled < self.cancelled_loops:
                continue
            out.append(u)
        return out

    def in_reach(self, bc: UnitView, target: UnitView) -> bool:
        edge_gap = gap(bc.position, bc.radius, target.position, target.radius)
        return edge_gap <= self.cast_range + self.y.walk

    def left_enough(self, target: UnitView, shots: int, loop: int) -> bool:
        """Its life + shields, less `shots` Yamatos, still worth one more: min_left x
        damage for the first at a type of `prefer`, min_left_other x damage at another type,
        again_left x damage with one on the way or one landed within again_s (a Thor at 160
        after a hit: the guns finish it)."""
        c = self.y
        hit_at = self.recent.get(target.tag)
        again = shots > 0 or (hit_at is not None and loop - hit_at < self.again_loops)
        first = c.min_left if target.type_name in self.prefer else c.min_left_other
        share = c.again_left if again else first
        return target.hit_points - shots * c.damage >= share * c.damage - 1e-6

    def pairs(self, snap: Snapshot) -> list[tuple[UnitView, UnitView]]:
        """(BC, target) to cast now; also which BCs to ask the game about."""
        self.watch(snap)
        bcs = self.ready(snap)
        if not bcs:
            self.asking = set()
            return []
        asking: set[int] = set()
        out: list[tuple[UnitView, UnitView]] = []
        for target in self.targets(snap):
            shots = self.on_the_way(target.tag)
            while bcs and self.left_enough(target, shots, snap.loop):
                near = [b for b in bcs if self.in_reach(b, target)]
                if not near:
                    break
                asking |= {b.tag for b in near}
                listed = [b for b in near if self.listed(b.tag)]
                if not listed:
                    break
                bc = min(listed, key=lambda b: (distance(b.position, target.position), b.tag))
                bcs.remove(bc)
                out.append((bc, target))
                shots += 1
        self.asking = asking
        if asking:
            self._asking_loop = snap.loop
        return out

    # ------------------------------------------------------------ the cast

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        self._aims = {bc.tag: target for bc, target in self.pairs(snap)}
        return {tag: Command(YAMATO, target_tag=t.tag) for tag, t in self._aims.items()}

    def why(self, tag: int, command: Command, snap: Snapshot) -> str:
        target = self._aims.get(tag)
        if target is None:
            return super().why(tag, command, snap)
        return (
            f"yamato {target.type_name} ({target.hit_points:.0f} left, "
            f"{self.on_the_way(target.tag)} on the way)"
        )

    def sent(self, unit: UnitView, command: Command, snap: Snapshot) -> None:
        if command.target_tag is None:
            return
        target = self.enemies_by_tag(snap).get(command.target_tag)
        self.shots[unit.tag] = Shot(unit.tag, command.target_tag, snap.loop, snap.loop)
        self.available.pop(unit.tag, None)  # asked again after this cast
        t = snap.time
        name = target.type_name if target is not None else "?"
        self.aimed.append(f"{int(t // 60)}:{int(t % 60):02d} {name}")

    def landed(self, unit: UnitView, snap: Snapshot) -> bool:
        """The shot hit (or its target died): the BC is free, the order's tail is nothing."""
        self.watch(snap)
        return unit.tag not in self.shots or unit.tag in self.cooling

    def remind(self, snap: Snapshot) -> str | None:
        found = self.pairs(snap)
        if not found:
            return None
        key = self.say(REMIND, snap)
        if key is not None:
            names = sorted({t.type_name.title() for _, t in found})
            self.screen = f"AI-yamato: {', '.join(names)} in range"
        return key

    def report(self) -> dict[str, Any]:
        return {
            "line": f"yamato: {self.cast} cast ({', '.join(self.aimed[:8])}), "
            f"{self.landed_shots} hits seen ({self.killed} killed); {self.lines} remind lines",
            "cast": self.cast,
            "items": list(self.aimed),
            "hits_seen": self.landed_shots,
            "killed": self.killed,
            "lines": self.lines,
        }
