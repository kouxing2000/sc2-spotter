"""auto_siege: siege tanks siege up as enemy ground units come into reach, and unsiege when
the fight is over or you move them (Steven, 2026-11-26, the first Terran batch; deviation 181).

Mode off / remind / auto, default auto; `!siege off|remind|auto`. Every step:

  siege     a finished SIEGETANK that is idle, attack-moving or attacking, or holding position
            (not moving: you are placing it), with the nearest enemy ground army unit or ground
            defense structure in the observation, edge to edge, beyond `too_close` (4: one at
            its side, the mobile tank fights it better) and within `siege_range` (13,
            unverified: the scenario reads the sieged tank's weapon from the game data) +
            `approach_margin` (2): it gets there while the tank sieges. SIEGEMODE_SIEGEMODE
  unsiege   a tank the copilot sieged, when no enemy ground unit or defense came within
            `siege_range` + `quiet_margin` (2) for `quiet_s` (5): UNSIEGE_UNSIEGE, and once it
            is mobile again, the order it had before the siege (your attack-move goes on).
            Tanks you sieged yourself stay sieged
  your move a move (MOVE, or a right-click) you give a sieged tank, any tank
            (`unsiege_on_move`): it unsieges and then goes where you said, within `move_wait_s`
            (6). SC2 does not move a sieged tank, so the copilot carries out your order (the
            lease takes it although you commanded it just now: it is your command)
  yours     a tank you unsieged yourself is not sieged again for `after_your_unsiege_s` (10)
No second command to a tank within `pending_s` (1) of the last: the game shows the new order a
step or two later.

Every lease is a cast (LeaseRequest.cast, deviation 180): one command, done the next step,
restore "keep", in no lease cap. priority 38: below every micro behavior (auto_join 40, kite
45...), so a tank one of them moves is left to it. A tank you commanded within
`min_human_quiet_ms` (2 s) is not sieged (the lease rule), except to carry out your move.
remind: "架起坦克" (reminders.siege_now) when a tank would siege.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from pydantic import Field
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import MacroBehaviorConfig, seconds_to_loops
from copilot.lease.models import (
    ATTACK_ATTACK,
    HOLDPOSITION_HOLD,
    MOVE_MOVE,
    Command,
    Lease,
    LeaseRequest,
)
from copilot.macro.base import MacroBase
from copilot.races.base import RaceProfile
from copilot.races.protoss_combat import enemy_army
from copilot.snapshot import Point, Snapshot, UnitView, distance

TANK = UnitTypeId.SIEGETANK.name
SIEGED = UnitTypeId.SIEGETANKSIEGED.name
SIEGE = AbilityId.SIEGEMODE_SIEGEMODE.value
UNSIEGE = AbilityId.UNSIEGE_UNSIEGE.value
SMART = AbilityId.SMART.value
# orders a tank may have and still siege: idle, attack (a-move or a target), hold position
SIEGE_FROM = frozenset({ATTACK_ATTACK, HOLDPOSITION_HOLD, AbilityId.STOP_STOP.value})
MOVES = frozenset({MOVE_MOVE, SMART})


@dataclass
class Order:
    """An order to give a tank once it is mobile again."""

    ability_id: int
    target_point: Point | None = None
    target_tag: int | None = None

    def command(self) -> Command:
        return Command(self.ability_id, target_point=self.target_point, target_tag=self.target_tag)


@dataclass
class Sieged:
    """A tank the copilot sieged (or unsieges for your move)."""

    since: int  # loop of the siege command
    before: Order | None  # its order then (given back after the unsiege)
    last_enemy: int  # loop an enemy was last in reach
    unsieging: bool = False


class AutoSiegeConfig(MacroBehaviorConfig):
    """config/races/terran.yaml `auto_siege:` (copilot.races.terran.TerranConfig)."""

    priority: int = 38  # below every micro behavior (auto_join 40)
    max_duration_s: float = 0.5  # one command, done the next step
    min_human_quiet_ms: int = 2000
    color: tuple[int, int, int] = (200, 160, 255)
    label: str = "AI-siege"
    remind_cooldown_s: float = Field(default=15.0, ge=0.0)
    siege_range: float = Field(default=13.0, gt=0.0)  # sieged weapon range (unverified)
    approach_margin: float = Field(default=2.0, ge=0.0)  # siege when it is this much beyond
    too_close: float = Field(default=4.0, ge=0.0)  # nearest enemy closer: no siege
    quiet_s: float = Field(default=5.0, gt=0.0)  # no enemy in reach this long: unsiege
    quiet_margin: float = Field(default=2.0, ge=0.0)
    unsiege_on_move: bool = True  # your move to a sieged tank unsieges it, then it goes
    move_wait_s: float = Field(default=6.0, gt=0.0)  # your move is carried out this long after
    after_your_unsiege_s: float = Field(default=10.0, ge=0.0)  # you unsieged it: not sieged again
    pending_s: float = Field(default=1.0, ge=0.0)  # no second command before the first shows


class AutoSiege(MacroBase):
    id = "auto_siege"
    cast = True  # one-step commands in no lease cap (deviation 180)

    def __init__(self, cfg: AutoSiegeConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.siege = cfg
        self.unit_types = frozenset({TANK, SIEGED})
        self.quiet_loops = seconds_to_loops(cfg.quiet_s)
        self.move_loops = seconds_to_loops(cfg.move_wait_s)
        self.yours_loops = seconds_to_loops(cfg.after_your_unsiege_s)
        self.pending_loops = seconds_to_loops(cfg.pending_s)
        self._types: dict[int, str] = {}  # tank tag -> its type at the last plan
        self._sent: dict[int, int] = {}  # tank tag -> loop of our last command
        self._yours: dict[int, int] = {}  # tank tag -> loop you unsieged it
        self.sieged: dict[int, Sieged] = {}  # tag -> the copilot's siege
        self.moves: dict[int, tuple[int, Order]] = {}  # tag -> (loop, your move) to carry out
        self._plan: dict[int, Command] = {}  # this step's command per tank
        self.stats = {"sieges": 0, "unsieges": 0, "your_moves": 0, "resumed": 0}

    # ------------------------------------------------------------ what is near

    def threats(self, snap: Snapshot) -> list[UnitView]:
        """Enemy ground army units and ground defense structures in the observation."""
        ground = [e for e in enemy_army(snap) if not e.is_flying]
        return [*ground, *(d for d in snap.enemy_defense if d.ground_range > 0)]

    def nearest(self, tank: UnitView, threats: list[UnitView]) -> float | None:
        gaps = [distance(e.position, tank.position) - e.radius - tank.radius for e in threats]
        return min(gaps, default=None)

    def may_siege(self, tank: UnitView) -> bool:
        order = tank.order
        return order is None or order.ability_id in SIEGE_FROM

    # ------------------------------------------------------------ you

    def note_human_command(self, tag: int, observed: Any, loop: int) -> None:
        """Your move to a sieged tank: carried out once it has unsieged. Your unsiege: the
        tank is yours for after_your_unsiege_s."""
        kind = self._types.get(tag)
        if kind is None:
            return
        if observed.ability_id == UNSIEGE:
            self._yours[tag] = loop
            self.sieged.pop(tag, None)
            return
        if kind != SIEGED or not self.siege.unsiege_on_move or observed.ability_id not in MOVES:
            return
        if observed.target_point is None and observed.target_tag is None:
            return
        point = observed.target_point
        self.moves[tag] = (loop, Order(MOVE_MOVE, point, None if point else observed.target_tag))
        self.sieged.pop(tag, None)  # yours now: no unsiege-when-quiet, no resume of ours

    # ------------------------------------------------------------ plan

    def plan(self, snap: Snapshot) -> dict[int, Command]:
        """The command for each tank this step (siege, unsiege or resume)."""
        threats = self.threats(snap)
        reach = self.siege.siege_range
        out: dict[int, Command] = {}
        self.sieged = {t: s for t, s in self.sieged.items() if snap.alive(t)}
        self.moves = {
            t: m
            for t, m in self.moves.items()
            if snap.alive(t) and snap.loop - m[0] < self.move_loops
        }
        self._yours = {t: at for t, at in self._yours.items() if snap.loop - at < self.yours_loops}
        self._sent = {t: at for t, at in self._sent.items() if snap.loop - at < self.pending_loops}
        self._types = {}
        for tag, tank in snap.own.items():
            if tank.type_name not in self.unit_types or tank.build_progress < 1.0:
                continue
            if not snap.alive(tag):
                continue
            self._types[tag] = tank.type_name
            if tag in self._sent:
                continue  # our last command has not shown yet
            gap = self.nearest(tank, threats)
            mine = self.sieged.get(tag)
            if tank.type_name == SIEGED:
                if tag in self.moves:
                    if not self._unsieging(tank):
                        out[tag] = Command(UNSIEGE)
                    continue
                if mine is None:
                    continue  # you sieged it: yours
                if gap is not None and gap <= reach + self.siege.quiet_margin:
                    mine.last_enemy = snap.loop
                elif snap.loop - mine.last_enemy >= self.quiet_loops and not self._unsieging(tank):
                    out[tag] = Command(UNSIEGE)
                continue
            # mobile
            if tag in self.moves:
                if not self._unsieging(tank):
                    out[tag] = self.moves[tag][1].command()
                continue
            if mine is not None and mine.unsieging:
                if self._unsieging(tank) or self._sieging(tank):
                    continue
                if mine.before is None:  # it had no order: nothing to give back
                    self.sieged.pop(tag)
                else:
                    out[tag] = mine.before.command()
                continue
            if self._sieging(tank) or not self.may_siege(tank) or gap is None:
                continue
            if tag in self._yours:
                continue
            if self.siege.too_close < gap <= reach + self.siege.approach_margin:
                out[tag] = Command(SIEGE)
        return out

    @staticmethod
    def _unsieging(tank: UnitView) -> bool:
        return tank.order is not None and tank.order.ability_id == UNSIEGE

    @staticmethod
    def _sieging(tank: UnitView) -> bool:
        return tank.order is not None and tank.order.ability_id == SIEGE

    # ------------------------------------------------------------ Behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._plan = self.plan(snap)
        asks = []
        for tag, command in self._plan.items():
            if command.ability_id == SIEGE:
                why = "siege: enemy ground units near"
            elif command.ability_id == UNSIEGE:
                why = "unsiege: your move" if tag in self.moves else "unsiege: no enemy near"
            else:
                why = "your move" if tag in self.moves else "back to its order"
            ask = self.request(tag, reason=why)
            if tag in self.moves:  # your own command, carried out: no quiet time for it
                ask = replace(ask, min_human_quiet_loops=0)
            asks.append(ask)
        return asks

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        command = self._plan.pop(unit.tag, None)
        if command is None:
            return None
        tag = unit.tag
        self._sent[tag] = snap.loop
        if command.ability_id == SIEGE:
            before = unit.order
            kept = (
                Order(before.ability_id, before.target_point, before.target_tag)
                if before is not None and before.ability_id == ATTACK_ATTACK
                else None
            )
            self.sieged[tag] = Sieged(snap.loop, kept, snap.loop)
            self.stats["sieges"] += 1
        elif command.ability_id == UNSIEGE:
            if tag in self.moves:
                self.stats["your_moves"] += 1
            elif tag in self.sieged:
                self.sieged[tag].unsieging = True
                self.stats["unsieges"] += 1
        elif tag in self.moves:
            self.moves.pop(tag)
        else:
            self.sieged.pop(tag, None)
            self.stats["resumed"] += 1
        return command

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def report(self) -> dict[str, Any]:
        """The summary's line (Copilot.reports)."""
        s = self.stats
        return {
            **s,
            "line": f"tanks: {s['sieges']} sieged, {s['unsieges']} unsieged (quiet), "
            f"{s['your_moves']} for your move",
        }

    def remind(self, snap: Snapshot) -> str | None:
        wants = any(c.ability_id == SIEGE for c in self.plan(snap).values())
        return self.reminder("siege_now", snap) if wants else None
