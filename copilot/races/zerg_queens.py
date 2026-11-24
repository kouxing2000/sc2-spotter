"""auto_queens: enough queens, for injects and for creep (Steven, 2026-11-23: "虫族女王有没有记得
多造几个", some "负责注卵", some "负责去铺军毯"). Mode off / remind / auto, default auto; `!queens`.

Target: `per_hatchery` (1) inject queen per finished hatchery (lair, hive) plus `creep_queens`
(2), at most `max_queens`; 0 until a spawning pool is finished. Queens: alive (burrowed too),
training (a hatchery carrying TRAINQUEEN_QUEEN) and just ordered (ORDER_SETTLE_S, before the
observation shows the order). While below the target, an idle finished hatchery trains one: a
hatchery with no inject queen first (she hatches next to it: QueenRoles makes her its inject
queen), then one that is not your main (you morph your main into a lair; a hatchery training a
queen cannot), then by tag. One queen per hatchery at a time, nothing queued.

Minerals: through the shared Budget, after auto_supply (priority 30) and before auto_worker's
drones (25). A missing inject queen is saved for, as an overlord is (Z3: `save_for_inject`); a
creep queen only comes from minerals nobody else holds this step. Supply: a queen's 2, claimed
for the step (zerg_macro.Larva), so auto_worker's drones only count the supply left after it.

You: a hatchery you commanded (a cancel, a rally, a lair) trains no queen for `human_hold_s`
(20 s), beyond rule 4's min_human_quiet_ms; your own queens count like the copilot's.
remind mode: "补女王" (reminders.queens_short) when below the target, a hatchery is idle and a
queen is affordable, at most every remind_cooldown_s (30 s).
Summary (`report`): queens at the end by role, the most at once, the target, how many the
copilot trained.

Names (rule 3, burnysc2 7.3.0): TRAINQUEEN_QUEEN (HATCHERY, LAIR and HIVE in TRAIN_INFO), QUEEN,
QUEENBURROWED, SPAWNINGPOOL.
"""

from __future__ import annotations

from typing import Any

from sc2.ids.ability_id import AbilityId

from copilot.config import seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import MacroBase
from copilot.races.base import RaceProfile
from copilot.races.zerg_macro import (
    ORDER_SETTLE_S,
    QUEENS,
    SPAWNING_POOL,
    Larva,
    QueenRoles,
    finished,
    own_count,
)
from copilot.races.zerg_settings import AutoQueensConfig
from copilot.snapshot import ObservedCommand, Snapshot, UnitView, distance

TRAIN_QUEEN = AbilityId.TRAINQUEEN_QUEEN.value
POOL = frozenset({SPAWNING_POOL})


class AutoQueens(MacroBase):
    id = "auto_queens"
    structures = True  # it leases hatcheries

    def __init__(
        self,
        cfg: AutoQueensConfig,
        race: RaceProfile,
        roles: QueenRoles,
        larva: Larva | None = None,
    ) -> None:
        """`larva`: the step's claims shared with auto_worker (the supply a queen takes)."""
        super().__init__(cfg, race)
        self.queens_cfg = cfg
        self.roles = roles
        self.larva = larva or Larva()
        self.unit_types = race.townhalls
        self.hold_loops = seconds_to_loops(cfg.human_hold_s)
        self._sent: dict[int, int] = {}  # hatchery tag -> loop a queen was ordered there
        self._human: dict[int, int] = {}  # unit tag -> loop of your last command to it
        self.trained = 0  # queens the copilot ordered (the summary)
        self.last_target = 0

    # ------------------------------------------------------------ counts

    def target(self, snap: Snapshot) -> int:
        c = self.queens_cfg
        if not finished(snap, POOL):
            return 0
        halls = len(finished(snap, self.race.townhalls))
        return min(c.max_queens, c.per_hatchery * halls + c.creep_queens)

    def training(self, snap: Snapshot) -> int:
        """Queens in training, and ordered within ORDER_SETTLE_S but not shown yet."""
        settle = seconds_to_loops(ORDER_SETTLE_S)
        shown = {u.tag for u in snap.own.values() for o in u.orders if o.ability_id == TRAIN_QUEEN}
        self._sent = {
            h: at
            for h, at in self._sent.items()
            if h in snap.own and h not in shown and snap.loop - at <= settle
        }
        ordered = sum(1 for u in snap.own.values() for o in u.orders if o.ability_id == TRAIN_QUEEN)
        return ordered + len(self._sent)

    def count(self, snap: Snapshot) -> int:
        return own_count(snap, QUEENS) + self.training(snap)

    def trainers(self, snap: Snapshot) -> list[UnitView]:
        """Idle finished hatcheries you have not commanded within human_hold_s: one without an
        inject queen first, then not your main, then by tag."""
        roles = self.roles.update(snap)
        self._human = {t: at for t, at in self._human.items() if snap.loop - at <= self.hold_loops}
        start = snap.base.start if snap.base is not None else None
        halls = [
            h
            for h in finished(snap, self.race.townhalls)
            if snap.alive(h.tag) and not h.orders and h.tag not in self._human
        ]
        main = (
            min(halls, key=lambda h: distance(h.position, start)).tag
            if halls and start is not None
            else None
        )
        return sorted(halls, key=lambda h: (h.tag in roles.inject, h.tag == main, h.tag))

    # ------------------------------------------------------------ the behavior

    def note_human_command(self, tag: int, observed: ObservedCommand, loop: int) -> None:
        self._human[tag] = loop  # trimmed to human_hold_s in trainers()

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        c = self.queens_cfg
        target = self.last_target = self.target(snap)
        count = self.count(snap)
        missing = target - count
        supply = self.larva.supply_left(snap)
        if missing <= 0 or supply < c.supply:
            return []
        trainers = self.trainers(snap)
        if not trainers:
            return []
        have = self.budget.left(snap, self.id)[0]
        halls = len(finished(snap, self.race.townhalls))
        if c.save_for_inject and count < c.per_hatchery * halls:
            self.budget.take(snap, self.id, max(0, min(c.cost, have)))  # saved for (Z3)
        by_supply = int(supply // c.supply) if c.supply > 0 else missing
        n = max(0, min(missing, have // c.cost, by_supply, len(trainers)))
        if n == 0:
            return []
        self.budget.take(snap, self.id, n * c.cost)
        self.larva.claim_supply(snap, n * c.supply)  # drones get what is left (Larva)
        reason = f"{count} queens of {target}"
        return [self.request(h.tag, reason=reason) for h in trainers[:n]]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        self._sent[unit.tag] = snap.loop
        self.trained += 1
        return Command(TRAIN_QUEEN)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def remind(self, snap: Snapshot) -> str | None:
        target = self.last_target = self.target(snap)
        if self.count(snap) >= target or snap.minerals < self.queens_cfg.cost:
            return None
        if not self.trainers(snap):
            return None
        return self.reminder("queens_short", snap)

    def report(self) -> dict[str, Any]:
        """The post-game summary's line and numbers (copilot.pipeline: behaviors' `report`)."""
        r = self.roles
        inject, creep = len(r.inject), len(r.creep)
        return {
            "line": (
                f"queens {r.total} at the end (inject {inject}, creep {creep}), most {r.peak}, "
                f"target {self.last_target}; {self.trained} trained by the copilot"
            ),
            "queens": r.total,
            "inject_queens": inject,
            "creep_queens": creep,
            "most": r.peak,
            "target": self.last_target,
            "trained": self.trained,
        }
