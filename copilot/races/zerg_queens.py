"""auto_queens: enough queens, for injects and for creep (Steven, 2026-11-23: "虫族女王有没有记得
多造几个", some "负责注卵", some "负责去铺军毯"). Mode off / remind / auto, default auto; `!queens`.

Target: `per_hatchery` (1) inject queen per finished hatchery (lair, hive) plus `creep_queens`
(2), at most `max_queens`; 0 until a spawning pool is finished. Queens: alive (burrowed too),
training (a hatchery carrying TRAINQUEEN_QUEEN) and just ordered (ORDER_SETTLE_S, before the
observation shows the order; an order the game refused, or dropped, is no longer counted).
While below the target, an idle finished hatchery trains one: a hatchery with no inject queen
first (she hatches next to it: QueenRoles makes her its inject queen), then one that is not
your main (you morph your main into a lair; a hatchery training a queen cannot), then by tag.
One queen per hatchery at a time, nothing queued, none at a hatchery whose order has not
shown yet.

Minerals: through the shared Budget, after auto_supply (priority 30) and before auto_worker's
drones (25), at the game data's price (`bot_query`: 175 in 5.0.17; the config's `cost` only
without data. Z22: the old 150 had SC2 refuse the order with 150 to 174 in the bank). A missing
inject queen is saved for, as an overlord is (Z3: `save_for_inject`); a creep queen only comes
from minerals nobody else holds this step. The screen shows the hold ("Save N: Queen"). Supply:
a queen's 2, claimed for the step (zerg_macro.Larva), so auto_worker's drones only count the
supply left after it.

The build (`follow_build`, Z45; the hgp, zvpmacro and zvtbane games of 2026-11-27 gave up
their third hatchery: queens the build lists after it took its 300):
  yield   while the build's current step keeps its minerals from the drones (auto_worker's
          `step_hold`, Z39: from its time, or its supply, for build_yield_s; its gas there;
          build_react_s once its money is there), a queen only from the minerals above them,
          the inject queen's saving too; a step by supply from the supply a queen would take
          it past. No tell-first then: the money is the build's, not short
  queen   the build's current step is a queen and its supply or time has come: the copilot
          makes it (Z39 leaves it to auto_queens), so it is saved for as an inject queen is,
          and wanted even with the target met (none in training: the step is a step old)

Tell you first (Steven, 2026-11-24; copilot/coach/tell.py's TellFirst, Z22): when it wants a
queen and cannot pay, or the game refused its order for money, the coach says "补女王"
(reminders.queens_short) once, at most every remind_cooldown_s. Your turn then lasts until
`tell_first_s` (5 s) after the money for it is there; meanwhile it trains none and keeps that
money from its drones. A queen started in your turn (yours) ends it; otherwise it trains one
after your turn.

You: a hatchery you commanded (a cancel, a rally, a lair) trains no queen for `human_hold_s`
(20 s), beyond rule 4's min_human_quiet_ms; your own queens count like the copilot's.
remind mode: "补女王" (reminders.queens_short) when below the target, a hatchery is idle and a
queen is affordable, at most every remind_cooldown_s (30 s).
Summary (`report`): queens at the end by role, the most at once, the target, how many the
copilot trained and the game refused, the cost and where it came from, the tell-first turns,
the seconds a queen it could pay for waited for the build's step, the build's queens it made.

Names (rule 3, burnysc2 7.3.0): TRAINQUEEN_QUEEN (HATCHERY, LAIR and HIVE in TRAIN_INFO), QUEEN,
QUEENBURROWED, SPAWNINGPOOL; ActionResult NotEnoughMinerals, NotEnoughVespene.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.tell import TellFirst
from copilot.config import LOOPS_PER_SECOND, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.auto_worker import AutoWorker
from copilot.macro.base import MacroBase, NextStep
from copilot.micro.base import Services
from copilot.races.base import RaceProfile
from copilot.races.zerg_macro import (
    ORDER_SETTLE_S,
    QUEEN,
    QUEENS,
    SPAWNING_POOL,
    Larva,
    QueenRoles,
    finished,
    own_count,
)
from copilot.races.zerg_settings import AutoQueensConfig
from copilot.snapshot import ObservedCommand, Snapshot, UnitView, distance

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI

TRAIN_QUEEN = AbilityId.TRAINQUEEN_QUEEN.value
POOL = frozenset({SPAWNING_POOL})
MONEY = frozenset({"NotEnoughMinerals", "NotEnoughVespene"})  # refused for money
DROPPED_S = 1.0  # an order its hatchery does not carry this long was dropped (it shows in a step)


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
        self.cost, self.supply_cost = cfg.cost, cfg.supply  # the game data's (bot_query)
        self.cost_from = "config"
        self.tell = TellFirst("queens_short", cfg.tell_first_s, cfg.remind_cooldown_s)
        self._sent: dict[int, int] = {}  # hatchery tag -> loop a queen was ordered there
        self._human: dict[int, int] = {}  # unit tag -> loop of your last command to it
        self.sent = 0  # queen orders the copilot sent (the summary)
        self.refused: dict[str, int] = {}  # of them the game refused, by its reason
        self.last_target = 0
        # wire(): the build's current step; auto_worker, whose Z39 says what it keeps
        self.build_step: Callable[[], NextStep | None] | None = None
        self.drones: AutoWorker | None = None
        self.yielded_s = 0.0  # a queen it could pay for waited for the build's step (summary)
        self._yield_at: int | None = None
        self.for_build = 0  # queens it ordered while the build's step was a queen (summary)

    def wire(self, services: Services) -> None:
        """follow_build (Z45): the build's current step, and auto_worker's rule for how long
        it keeps its minerals (Z39)."""
        super().wire(services)
        self.build_step = services.build_step
        drones = services.behavior("auto_worker")
        self.drones = drones if isinstance(drones, AutoWorker) else None

    # ------------------------------------------------------------ the build (Z45)

    def next_step(self) -> NextStep | None:
        return self.build_step() if self.build_step is not None else None

    def build_queen(self, snap: Snapshot) -> bool:
        """The build's current step is a queen and its supply or time has come (follow_build):
        the copilot's to make."""
        step = self.next_step() if self.queens_cfg.follow_build else None
        if step is None or step.item not in QUEENS:
            return False
        if step.supply is not None:
            return snap.supply_used >= step.supply
        return snap.time >= (step.time_s or 0.0)

    def step_keeps(self, snap: Snapshot) -> int:
        """The minerals the build's current step keeps from the queens (follow_build): those
        auto_worker keeps from the drones (Z39), for a step by supply once a queen would take
        the supply past it (the drones before it are the build's); 0: none."""
        if not self.queens_cfg.follow_build or self.drones is None:
            return 0
        held = self.drones.step_hold(snap)
        if held is None:
            return 0
        before, keep = held
        return keep if before < max(1.0, self.supply_cost) else 0

    def _note_yield(self, snap: Snapshot, waited: bool) -> None:
        if waited and self._yield_at is not None:
            self.yielded_s += (snap.loop - self._yield_at) / LOOPS_PER_SECOND
        self._yield_at = snap.loop if waited else None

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
        """Idle finished hatcheries you have not commanded within human_hold_s, and not just
        ordered (an order not shown yet): one without an inject queen first, then not your
        main, then by tag."""
        roles = self.roles.update(snap)
        self._human = {t: at for t, at in self._human.items() if snap.loop - at <= self.hold_loops}
        start = snap.base.start if snap.base is not None else None
        halls = [
            h
            for h in finished(snap, self.race.townhalls)
            if snap.alive(h.tag)
            and not h.orders
            and h.tag not in self._human
            and h.tag not in self._sent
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

    def _refusals(self, snap: Snapshot) -> bool:
        """Our queen orders the game refused (never trained: no longer counted as coming).
        True when one was for money, or dropped, the tell-first occasion (Z22): when you spend
        the money in the same step, SC2 answers the order Success and drops it, with no error
        (zerg_tell run 2: 6 never echoed, 0 refused), so an order a hatchery does not carry
        within DROPPED_S is "dropped", unless you commanded that hatchery since."""
        money = False
        for error in snap.errors:
            if error.ability_id != TRAIN_QUEEN or error.unit_tag not in self._sent:
                continue  # not one the copilot just ordered (yours are not counted here)
            del self._sent[error.unit_tag]
            self.refused[error.result] = self.refused.get(error.result, 0) + 1
            money = money or error.result in MONEY
        shown = {u.tag for u in snap.own.values() for o in u.orders if o.ability_id == TRAIN_QUEEN}
        dropped = seconds_to_loops(DROPPED_S)
        for hall, at in list(self._sent.items()):
            if hall in shown or hall not in snap.own or snap.loop - at < dropped:
                continue
            del self._sent[hall]
            if self._human.get(hall, -1) >= at:
                continue  # you commanded it meanwhile (a lair, a cancel): yours, not money
            self.refused["dropped"] = self.refused.get("dropped", 0) + 1
            money = True
        return money

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        c, cost = self.queens_cfg, self.cost
        self.budget.describe(self.id, QUEEN, cost)  # the screen: "Save N: Queen"
        refused = self._refusals(snap)
        target = self.last_target = self.target(snap)
        count = self.count(snap)
        # a hatchery with no inject queen and none to fetch (QueenRoles.uncovered, Z31): one
        # for it even when the total is met (queens in training are on their way to them)
        uncovered = len(self.roles.update(snap).uncovered) - self.training(snap)
        if target <= 0:
            uncovered = 0  # no spawning pool yet (or max_queens 0): no queen at all
        missing = max(target - count, min(uncovered, c.max_queens - count))
        # the build's step is a queen (Z45): wanted beyond the target, unless one is on the
        # way (the step is a step old: the one just ordered is not counted in it yet)
        build_queen = target > 0 and self.build_queen(snap)
        if build_queen and self.training(snap) == 0:
            missing = max(missing, min(1, c.max_queens - count))
        supply = self.larva.supply_left(snap)
        # an occasion lasts while one is missing, through a moment with no hatchery or supply
        self.tell.update(snap, count, missing > 0)
        trainers = self.trainers(snap) if missing > 0 and supply >= self.supply_cost else []
        if not trainers:
            self._note_yield(snap, False)
            return []
        # the build's current step keeps its minerals (Z45, as from the drones: Z39)
        free = self.budget.left(snap, self.id)[0]
        keep = 0 if build_queen else self.step_keeps(snap)
        have = max(0, free - keep)
        self._note_yield(snap, keep > 0 and have < cost <= free)
        halls = len(finished(snap, self.race.townhalls))
        # a missing inject queen is saved for (Z3), and the build's queen (Z45), what there
        # is of its cost
        short = count < c.per_hatchery * halls or uncovered > 0
        hold = min(cost, have) if (c.save_for_inject and short) or build_queen else 0
        if keep == 0 and (refused or have < cost):
            self.tell.short(snap, count)  # tell you first (Z22); not the build's money (Z45)
        if self.tell.turn(snap, have >= cost):
            # your turn: the money it covers is yours to train it with, not the drones'
            self.budget.take(snap, self.id, max(0, min(cost, have) if have >= cost else hold))
            return []
        by_supply = int(supply // self.supply_cost) if self.supply_cost > 0 else missing
        n = max(0, min(missing, have // cost, by_supply, len(trainers)))
        if n == 0:
            self.budget.take(snap, self.id, max(0, hold))
            return []
        self.budget.take(snap, self.id, n * cost)
        self.larva.claim_supply(snap, n * self.supply_cost)  # drones get what is left (Larva)
        if build_queen:
            self.for_build += 1
        reason = f"{count} queens of {target}; {have} of {snap.minerals} minerals free"
        if keep:
            reason += f", {keep} kept for the build's step"
        elif build_queen:
            reason += "; the build's step"
        return [self.request(h.tag, reason=reason) for h in trainers[:n]]

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is not None:
            return None
        self._sent[unit.tag] = snap.loop
        self.sent += 1
        self.tell.ordered()
        return Command(TRAIN_QUEEN)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        issued = lease.last_issued
        return issued is not None and snap.step > issued.step

    def remind(self, snap: Snapshot) -> str | None:
        target = self.last_target = self.target(snap)
        if self.count(snap) >= target or snap.minerals - self.step_keeps(snap) < self.cost:
            return None  # the build's step keeps its money from the line too (Z45)
        if not self.trainers(snap):
            return None
        return self.reminder("queens_short", snap)

    async def bot_query(self, bot: BotAI) -> None:
        """Race hook (copilot/bot.py): a queen's minerals and supply from the game data, once
        (rule 3: 175 in 5.0.17, where the config's old 150 had SC2 refuse orders between 150
        and 174; Z22). Read-only, no request."""
        if self.cost_from != "config":
            return
        self.cost_from = "config (no game data)"
        try:
            cost = bot.calculate_cost(UnitTypeId.QUEEN)
            supply = bot.calculate_supply_cost(UnitTypeId.QUEEN)
        except Exception:  # no data for it: the config's numbers stay
            return
        if cost.minerals > 0:
            self.cost, self.cost_from = int(cost.minerals), "game data"
        if supply > 0:
            self.supply_cost = float(supply)

    def report(self) -> dict[str, Any]:
        """The post-game summary's line and numbers (copilot.pipeline: behaviors' `report`)."""
        r, t = self.roles, self.tell
        inject, creep = len(r.inject), len(r.creep)
        refused = sum(self.refused.values())
        trained = self.sent - refused
        return {
            "line": (
                f"queens {r.total} at the end (inject {inject}, creep {creep}), most {r.peak}, "
                f"target {self.last_target}; {trained} trained by the spotter, {refused} "
                f"refused by the game; cost {self.cost} ({self.cost_from}); told you first "
                f"{t.told} times: you made it {t.player}, the spotter after your turn {t.copilot}"
                f"; {r.fetched} fetched to a base without one, {len(r.uncovered)} bases without"
                f" one at the end; waited {self.yielded_s:.1f} s for the build's step, made"
                f" {self.for_build} of its queens"
            ),
            "queens": r.total,
            "inject_queens": inject,
            "creep_queens": creep,
            "most": r.peak,
            "fetched": r.fetched,
            "uncovered_end": len(r.uncovered),
            "target": self.last_target,
            "trained": trained,
            "refused": dict(self.refused),
            "cost": self.cost,
            "cost_from": self.cost_from,
            "tell_first": t.report(),
            "yielded_s": round(self.yielded_s, 1),
            "for_build": self.for_build,
        }
