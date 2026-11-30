"""auto_prismatic: void rays turn on Prismatic Alignment as they fight armored targets (Steven,
2026-11-29: "可以加自动开启"; deviation 197). Protoss only: no other
race has the cast.

Prismatic Alignment (EFFECT_VOIDRAYPRISMATICALIGNMENT, no target, instant) gives a void ray
bonus damage against armored targets for a while and slows it; it shows as the
VOIDRAYSWARMDAMAGEBOOST buff. The game data has no duration or cooldown: `duration_s` and
`cooldown_s` are the config's, unverified (scenario protoss_prismatic measures the buff).

Mode off / remind / auto, default auto (Steven asked for it on, as blink_back is);
`!prismatic` (or `!align`, `!voidray`) off|remind|auto. Every step:

  stance    a finished VOIDRAY, alive, without the buff, not one we cast for within
            `pending_s` (the buff shows a step later), whose order is an attack, a hold, a
            patrol or none: it fights where it is. Not a move (you are pulling it out or
            flying it somewhere: the slowdown would cost it); a void ray under a higher lease
            (low_hp_retreat, support_safety) is left to that one by the lease manager
  engaged   a visible armored enemy (the game data's Armored attribute, read once in
            `bot_query`: roach, stalker, tank, thor, carrier...; a unit or a defense structure,
            not other buildings) within its weapon range + `engage_margin`, edge to edge. The
            game data gives the void ray no weapon (the snapshot's ranges are 0: the scenario's
            first run), so its range is the config's `range` (6, unverified)
  worth     the void rays linked within `group_radius` of each other are a group; the armored
            enemies its engaged ones face have at least `min_armored_hp` life + shields
            together (250: two roaches; not a lone stalker): a big cooldown is not spent on
            one small target
  ready     the game lists the cast for it now (get_available_abilities in `bot_query`, asked
            only for the void rays above, at most every `ask_every_s`; an answer older than
            `answer_s` does not count). On cooldown the game does not list it, a hallucination
            never has it.
Every engaged, ready void ray of a group worth it casts in the same step; the others of the
group cast once they are in range themselves. No armored enemy near: nobody casts.

The lease is a cast (LeaseRequest.cast, as Terran's stim): one step, in no lease cap (a fleet
of 8 aligns at once), no cooldown after it; a lease below priority 47 (kite 45, auto_join 40)
is put aside and given back after it. restore keep: the cast does not change the void ray's
order (the scenario checks the attack goes on, at the same target). A void ray you commanded
within `min_human_quiet_ms` (0.5 s) is left alone: maybe you aligned it yourself.
remind: "开棱光校准" (reminders.prismatic_ready). auto: "棱光校准" once when it casts, at most
every `notice_cooldown_s` (reminders.prismatic_on, the notice hook), ASCII on screen.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import Field
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import MacroBehaviorConfig, seconds_to_loops
from copilot.lease.models import Command
from copilot.micro.cast import CastBehavior
from copilot.micro.damage import enemy_army
from copilot.micro.geometry import gap
from copilot.races.base import RaceProfile
from copilot.snapshot import Snapshot, UnitView, distance, hidden

if TYPE_CHECKING:
    from collections.abc import Iterable

VOIDRAY = UnitTypeId.VOIDRAY.name
ALIGN = AbilityId.EFFECT_VOIDRAYPRISMATICALIGNMENT.value
ALIGN_NAME = AbilityId.EFFECT_VOIDRAYPRISMATICALIGNMENT.name
ALIGNED = BuffId.VOIDRAYSWARMDAMAGEBOOST.name
# a void ray going somewhere, not fighting where it is (a right-click on the ground is a move)
MOVES = frozenset({AbilityId.MOVE_MOVE.value, AbilityId.MOVE.value})
SMART = AbilityId.SMART.value
NOTICE = "prismatic_on"
REMIND = "prismatic_ready"


class AutoPrismaticConfig(MacroBehaviorConfig):
    """config/races/protoss.yaml `auto_prismatic:` (copilot.races.protoss.ProtossConfig)."""

    priority: int = 47  # rides on kite (45) and auto_join (40); below low_hp_retreat (50)
    max_duration_s: float = 0.5  # one cast, done the next step
    min_human_quiet_ms: int = 500
    color: tuple[int, int, int] = (150, 110, 255)
    label: str = "AI-prism"
    remind_cooldown_s: float = Field(default=15.0, ge=0.0)
    duration_s: float = Field(default=14.3, gt=0.0)  # the buff's length, unverified
    cooldown_s: float = Field(default=43.0, gt=0.0)  # cast to cast, unverified
    range: float = Field(default=6.0, gt=0.0)  # the beam's (the game data has none), unverified
    engage_margin: float = Field(default=1.0, ge=0.0)  # an armored enemy within range + this
    group_radius: float = Field(default=8.0, gt=0.0)  # void rays linked within this
    min_armored_hp: float = Field(default=250.0, ge=0.0)  # armored life + shields a group faces
    pending_s: float = Field(default=1.0, ge=0.0)  # cast: no second one before the buff shows
    ask_every_s: float = Field(default=0.5, ge=0.0)  # the game is asked at most this often
    answer_s: float = Field(default=1.0, gt=0.0)  # its answer counts this long
    notice_cooldown_s: float = Field(default=20.0, ge=0.0)  # the auto line, at most this often


def armored_types(bot: Any) -> frozenset[str]:
    """The unit types the game data marks Armored (structures too)."""
    from sc2.data import Attribute

    out = set()
    for i, data in bot.game_data.units.items():
        if i in UnitTypeId._value2member_map_ and Attribute.Armored in data.attributes:
            out.add(UnitTypeId(i).name)
    return frozenset(out)


class AutoPrismatic(CastBehavior):
    id = "auto_prismatic"
    macro = True  # as the other Protoss casts (copilot/micro/cast.py)
    cast_lease = True  # one-step casts in no lease cap: a fleet aligns at once (as the stim)
    cast_id = ALIGN

    def __init__(self, cfg: AutoPrismaticConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.prism = cfg
        self.unit_types = frozenset({VOIDRAY})
        self.pending_loops = seconds_to_loops(cfg.pending_s)
        self.ask_loops = seconds_to_loops(cfg.ask_every_s)
        self.answer_loops = seconds_to_loops(cfg.answer_s)
        self.notice_loops = seconds_to_loops(cfg.notice_cooldown_s)
        self.armored: frozenset[str] | None = None  # the game data's (bot_query); None: unread
        self.asking: set[int] = set()  # void rays to ask the game about (choose -> bot_query)
        self.available: dict[int, tuple[int, bool]] = {}  # tag -> (loop asked, cast listed)
        self._asked_loop = -(10**9)
        self._loop = 0  # the last snapshot's loop (bot_query stamps its answers with it)
        self._cast_at: dict[int, int] = {}  # tag -> loop we cast for it
        self._cast_step = -1
        self.groups = 0  # steps it cast in (a group casts in one step)
        self._notice: str | None = None
        self._noticed_at: int | None = None
        self._cast_now = 0  # void rays cast for in the step of the notice
        self.screen: str | None = None  # ASCII line with the notice (the hooks' `screen`)

    # ------------------------------------------------------------ who

    @staticmethod
    def fighting(u: UnitView) -> bool:
        """Its order fights where it is: an attack, a hold, a patrol, or none."""
        order = u.order
        if order is None:
            return True
        if order.ability_id in MOVES:
            return False
        return not (order.ability_id == SMART and order.target_tag is None)

    def void_rays(self, snap: Snapshot) -> list[UnitView]:
        return [
            u
            for u in snap.own.values()
            if u.type_name == VOIDRAY
            and u.build_progress >= 1.0
            and not u.warping
            and snap.alive(u.tag)
        ]

    def armored_near(self, u: UnitView, enemies: Iterable[UnitView]) -> list[UnitView]:
        """The armored enemies within its weapon range + engage_margin, edge to edge."""
        reach = max(u.ground_range, u.air_range) or self.prism.range  # the data's: none
        reach += self.prism.engage_margin
        return [e for e in enemies if gap(e.position, e.radius, u.position, u.radius) <= reach]

    def targets(self, snap: Snapshot) -> list[UnitView]:
        """Visible armored enemies that fight (army units, defense structures)."""
        armored = self.armored or frozenset()
        return [
            e
            for e in (*enemy_army(snap), *snap.enemy_defense)
            if e.type_name in armored and e.tag not in snap.enemy_unseen and not hidden(e)
        ]

    def groups_now(self, rays: list[UnitView]) -> list[list[UnitView]]:
        """The void rays linked within group_radius of each other."""
        groups, placed = [], set()
        r = self.prism.group_radius
        for seed in rays:
            if seed.tag in placed:
                continue
            group, todo = [seed], [seed]
            placed.add(seed.tag)
            while todo:
                at = todo.pop()
                for u in rays:
                    if u.tag not in placed and distance(u.position, at.position) <= r:
                        placed.add(u.tag)
                        group.append(u)
                        todo.append(u)
            groups.append(group)
        return groups

    def candidates(self, snap: Snapshot) -> list[UnitView]:
        """The void rays that would cast now if the game lists the cast for them."""
        if self.armored is None:
            return []  # the game data is not read yet
        targets = self.targets(snap)
        if not targets:
            return []
        self._cast_at = {
            t: at for t, at in self._cast_at.items() if snap.loop - at < self.pending_loops
        }
        out: list[UnitView] = []
        for group in self.groups_now(self.void_rays(snap)):
            facing = {u.tag: self.armored_near(u, targets) for u in group}
            faced = {e.tag: e for near in facing.values() for e in near}
            if not faced or sum(e.hit_points for e in faced.values()) < self.prism.min_armored_hp:
                continue
            for u in group:
                if not facing[u.tag] or ALIGNED in u.buffs or u.tag in self._cast_at:
                    continue
                if self.fighting(u):
                    out.append(u)
        return out

    def listed(self, tag: int, snap: Snapshot) -> bool:
        """The game listed the cast for it, recently enough."""
        answer = self.available.get(tag)
        return answer is not None and answer[1] and snap.loop - answer[0] <= self.answer_loops

    def wanted(self, snap: Snapshot) -> list[UnitView]:
        """The void rays to cast for now (and the ones to ask the game about)."""
        self._loop = snap.loop
        found = self.candidates(snap)
        self.asking = {u.tag for u in found}
        return [u for u in found if self.listed(u.tag, snap)]

    # ------------------------------------------------------------ the game's answers

    async def bot_query(self, bot: Any) -> None:
        """The armored types (once), and whether the cast is listed for the void rays that
        would cast (at most every ask_every_s; a void ray not asked before at once)."""
        if self.armored is None:
            try:
                self.armored = armored_types(bot)
            except Exception as error:  # a game without the data: nothing is armored
                print(f"[copilot] auto_prismatic: armored types: {error}", flush=True)
                self.armored = frozenset()
        if not self.asking:
            return
        fresh = any(t not in self.available for t in self.asking)
        if not fresh and self._loop - self._asked_loop < self.ask_loops:
            return
        rays = [u for u in bot.units if u.tag in self.asking]
        if not rays:
            return
        self._asked_loop = self._loop
        try:
            found = await bot.get_available_abilities(rays)
        except Exception as error:  # no answer: nobody casts on it (asked again later)
            print(f"[copilot] auto_prismatic: available abilities: {error}", flush=True)
            return
        for u, abilities in zip(rays, found, strict=False):
            self.available[u.tag] = (self._loop, any(a.value == ALIGN for a in abilities))
        alive = {u.tag for u in bot.units}
        self.available = {t: a for t, a in self.available.items() if t in alive}

    # ------------------------------------------------------------ the cast

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        return {u.tag: Command(ALIGN) for u in self.wanted(snap)}

    def why(self, tag: int, command: Command, snap: Snapshot) -> str:
        return f"armored in range ({len(self._commands)} at once)"

    def sent(self, unit: UnitView, command: Command, snap: Snapshot) -> None:
        self._cast_at[unit.tag] = snap.loop
        self.available.pop(unit.tag, None)  # on cooldown now: ask again after the buff
        if snap.step != self._cast_step:
            self._cast_step = snap.step
            self._cast_now = 0
            self.groups += 1
        self._cast_now += 1
        at = self._noticed_at
        if at is None or snap.loop - at >= self.notice_loops or self._notice is not None:
            self._noticed_at = snap.loop
            self._notice = NOTICE

    def landed(self, unit: UnitView, snap: Snapshot) -> bool:
        """Instant, the void ray keeps its order: done the step after the cast."""
        return True

    def notice(self, snap: Snapshot) -> str | None:
        """On auto: "棱光校准" once when it casts (the pipeline speaks it)."""
        key, self._notice = self._notice, None
        self.screen = f"AI-prism: {self._cast_now} void rays aligned" if key else None
        return key

    def remind(self, snap: Snapshot) -> str | None:
        return self.reminder(REMIND, snap) if self.wanted(snap) else None

    def report(self) -> dict[str, Any]:
        """The summary's line (Copilot.reports)."""
        return {
            "cast": self.cast,
            "groups": self.groups,
            "lines": self.lines,
            "line": f"auto_prismatic: {self.cast} void rays aligned in {self.groups} steps; "
            f"{self.lines} remind lines",
        }
