"""auto_step: the copilot makes the build's current step for you when it is left behind (Steven,
2026-11-27: "先知 is critical? 想我肯定是漏过了, 我一直没有听到他说这个 如果我听不到, 可不可以让他
自己给我造一个?"; he chose "加, 可开关"; docs/design.md's non-goals, 2c4c40d). Off by default
(macro.auto_step.mode); `!step auto` / `!step off` in game.

On auto, the build's current step (copilot.pipeline `_build_step`, NextStep) is made once:
  - it has been due for wait_s (30 s), and for at most late_s (90 s): past that its moment is
    gone (an oracle meant for a 4:00 harass, at 9:00); the coach then skips it as it does with
    this behavior off (copilot/coach/rules_skip.py)
  - its money is there after what the other macro behaviors hold this step (Budget), and its
    supply
  - what it needs is there: the building it requires finished, and who makes it: an idle
    finished building (research, a unit, a building's morph such as a lair or an orbital; a tech
    lab when the unit needs one), a larva, a warp gate whose warp-in is ready (the bot asks the
    game), a mining worker for a building
Only that step, nothing of its own choosing. Where: research and units at the building, a
warp-in at a spot by a pylon, a building at a spot from copilot/macro/placement.py (the bot
answers `wanted` after the pipeline, as it does for auto_supply: the grid with lanes near the
main, a Protoss one by a pylon), a gas building on a free geyser at a finished base, a townhall
at the next expansion. Not made (the coach skips them as before): the supply building
(auto_supply's), an add-on, a unit morphed from a unit (a baneling, an archon).
At most max_tries orders a step (one the game refused: once more), RETRY_S apart. Through a
lease and the
CommandLedger (rule 4): a unit the human ordered within min_human_quiet_ms is left alone (the
lease manager), and the human takes a lease back as usual. The coach says "帮你造了先知" once the
step is done after its order (Coach.helpers), and "Spotter made: Oracle" on screen.
remind: nothing of its own; the coach's build lines are the reminders.

Its own half-built buildings (Steven, 2026-12-15, asked whether a half-built barracks whose SCV
died should be finished: "Only the copilot's"; deviation 303; `finish_abandoned`), Terran only.
A building whose SCV died stood half-built; the coach's build tracker counts it as there (an
unfinished one is a unit: the step is done, and stays done), so auto_step never made it again
and nobody finished it. Which buildings are its own: when it sends an SCV to build (a building,
a gas building, a townhall), it notes the item and the spot (a gas building's: its geyser's);
a structure of that type, being built, that stands within SAME_SPOT of that spot within
PLACED_WAIT_S of the order is its own from then on, by its tag, until it is finished or gone. A
building the human placed is never one (no order of auto_step's names its spot), nor one of
auto_supply's. One of its own is abandoned and safe or not as in copilot/macro/abandoned.py
(auto_supply's depots, deviation 299; its `abandoned_after_s`, 3 s):
  safe     the nearest mining SCV (not carrying, if one is) right-clicks it (SMART) and builds
           it on; the lease ends once the SCV builds. Not a try of the step and no "帮你造了"
           again: the step was made when the building was placed
  unsafe   left as it is, no other one placed (a barracks costs more than a depot), and
           finished once it is safe again. Destroyed meanwhile (auto_cancel cancels one that is
           dying): the build tracker keeps its step done (a destroyed building does not reopen
           a step), so auto_step makes no other one, as for any building lost
An SCV the human ordered within min_human_quiet_ms is not taken (the lease manager's rule 4).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

from sc2.dicts.unit_research_abilities import RESEARCH_INFO
from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

from copilot.config import AutoStepConfig, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.abandoned import SAME_SPOT, TERRAN_WORKER, Finisher, safe_to_finish
from copilot.macro.base import MacroBase, NextStep
from copilot.macro.danger import Danger
from copilot.micro.base import Services
from copilot.races.base import RaceProfile
from copilot.snapshot import Point, Snapshot, UnitView, distance

ORDER_SETTLE_S = 2.0  # a builder's order that never shows within this long is gone
ASK_AGAIN_S = 3.0  # the bot found no spot: ask again this much later
# after an order for a step, not that step again for this long: the build's step it reads is
# the coach's last update (up to coach.interval_s old), and an SCV's lease ends as soon as it
# has the order (the Terran scenario, 2026-11-27: two engineering bays, then +1 twice)
RETRY_S = 5.0
LARVA = "LARVA"
WARPGATE = "WARPGATE"
GAS_BASE_RADIUS = 10.0  # a geyser this near a finished townhall is that base's
# its own buildings (deviation 303): a structure placed at a spot it sent an SCV to within this
# long of the order (the walk: a townhall at the next base is the farthest) is its own
PLACED_WAIT_S = 45.0


@dataclass(frozen=True)
class Want:
    """What the bot is asked to find for a step (placement.answer_step): a building's spot
    ("build"), the next expansion ("expand"), or a warp-in spot and a ready warp gate ("warp")."""

    index: int  # the build step
    item: str
    how: str
    ability: int


class AutoStep(MacroBase):
    id = "auto_step"

    def __init__(self, cfg: AutoStepConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.step_cfg = cfg
        self.lease_types = frozenset({race.worker, LARVA})
        self.build_step: Any = None  # wire(): the build's current step
        self.wanted: Want | None = None  # the bot finds a spot for it (placement.answer_step)
        self.spot: Point | None = None  # its answer
        self.spot_unit: int | None = None  # a warp gate with its warp-in ready (warp)
        self.tries: dict[int, int] = {}  # step index -> orders sent
        self._ordered_at: dict[int, int] = {}  # step index -> loop of its last order
        # (step index, item, game seconds) ordered: the coach says "帮你造了..." once it is done
        self.helped: list[tuple[int, str, float]] = []
        self.made = 0  # orders sent (the summary)
        self._commands: dict[int, Command] = {}  # leased tag -> the order for it
        self._asked_at: dict[int, int] = {}  # leased tag -> loop asked (an old one is dropped)
        self._for_step: dict[int, tuple[int, str]] = {}  # leased tag -> (step index, item)
        self._order_seen: set[int] = set()
        self.settle_loops = seconds_to_loops(ORDER_SETTLE_S)
        self.ask_after = 0  # the loop from which a spot may be asked for again (no_spot)
        self._loop = 0
        # its own buildings (deviation 303): builder tag -> (the item's names, the spot, the loop
        # of the order) until a structure stands there; then the structures' tags, unfinished
        self._placing: dict[int, tuple[frozenset[str], Point, int]] = {}
        self.placed: set[int] = set()
        self.finisher = Finisher(TERRAN_WORKER)  # those abandoned, the SCVs sent to finish them
        self.danger: Callable[[], Danger] | None = None  # wire(): Copilot.danger

    def wire(self, services: Services) -> None:
        super().wire(services)
        self.build_step = services.build_step
        self.danger = services.danger

    # ------------------------------------------------------------ what the step needs

    def finished(self, name: str, snap: Snapshot) -> bool:
        names = self.race.same_as(name)
        return any(u.type_name in names and u.build_progress >= 1.0 for u in snap.own.values())

    def idle(self, maker: str, snap: Snapshot) -> list[UnitView]:
        """Finished buildings of this type with nothing to do, landed."""
        return sorted(
            (
                u
                for u in snap.own.values()
                if u.type_name == maker
                and u.is_structure
                and u.build_progress >= 1.0
                and not u.is_flying
                and not u.orders
                and u.tag not in self._commands
            ),
            key=lambda u: u.tag,
        )

    def builder(
        self, snap: Snapshot, spot: Point, taken: set[int] | frozenset[int] = frozenset()
    ) -> UnitView | None:
        """A mining worker (not carrying, when one is) nearest the spot, not one in `taken`, nor
        one he has selected (the next one then; deviation 348)."""
        mining = [
            u
            for u in self.workers(snap)
            if u.order and u.order.ability_id in self.race.mining_ids and u.tag not in taken
        ]
        mining = self.off_gas(mining, snap)
        ranked = sorted(mining, key=lambda u: (u.is_carrying, distance(u.position, spot)))
        return next(iter(self.first_free(ranked, snap)), None)

    def free_geyser(self, snap: Snapshot) -> tuple[int, Point] | None:
        halls = [u.position for u in self.townhalls(snap)]
        taken = [u.position for u in snap.own.values() if u.type_name in self.race.gas_buildings]
        free = [
            (tag, p)
            for tag, p in sorted(snap.geysers.items())
            if any(distance(p, h) <= GAS_BASE_RADIUS for h in halls)
            and all(distance(p, g) > 1.0 for g in taken)
        ]
        return free[0] if free else None

    # ------------------------------------------------------------ the step

    def next_step(self) -> NextStep | None:
        return self.build_step() if self.build_step is not None else None

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        """SCVs to finish its own abandoned buildings (deviation 303), then the build's step."""
        self._loop = snap.loop
        self.claim(snap)
        resume = self.resume_requests(snap) if self.finishes() else []
        found = self.step_requests(snap, frozenset(r.tag for r in resume))
        for request in found:  # an old resume's SCV (its lease ended otherwise) builds a step
            self.finisher.resume_for.pop(request.tag, None)
        return resume + found

    def step_requests(self, snap: Snapshot, taken: frozenset[int]) -> list[LeaseRequest]:
        """The build's step (the module docstring); not by a worker in `taken` (sent to finish a
        building in this step)."""
        step = self.next_step()
        c = self.step_cfg
        stale = seconds_to_loops(c.max_duration_s) + self.settle_loops
        for tag, at in list(self._asked_at.items()):  # its lease ended some other way
            if snap.loop - at > stale or tag not in snap.own:
                self._end(tag)
        if step is None or step.index < 0 or self._commands:
            return []
        if self.wanted is not None and self.wanted.index != step.index:
            self.wanted, self.spot, self.spot_unit = None, None, None
        if not c.wait_s <= step.due_for_s <= c.late_s:
            return []  # not behind yet, or its moment is gone
        if self.tries.get(step.index, 0) >= c.max_tries:
            return []
        last = self._ordered_at.get(step.index)
        if last is not None and snap.loop - last < seconds_to_loops(RETRY_S):
            return []  # just ordered: the step is done, or the order failed (then once more)
        minerals, gas = self.budget.left(snap, self.id)
        if minerals < step.minerals or gas < step.vespene or step.supply_cost > snap.supply_left:
            return []
        plan = self.plan(step, snap, taken)
        if plan is None:
            return []
        tag, command, structure, restore = plan
        self.budget.take(snap, self.id, step.minerals, step.vespene)
        self._commands[tag] = command
        self._for_step[tag] = (step.index, step.item)
        self._asked_at[tag] = snap.loop
        request = self.request(tag, reason=f"the build's {step.item}, due {step.due_for_s:.0f} s")
        return [replace(request, structure=structure, restore=restore)]

    def plan(
        self, step: NextStep, snap: Snapshot, taken: frozenset[int] = frozenset()
    ) -> tuple[int, Command, bool, Any] | None:
        """(the tag to lease, its order, a building?, the restore) for the step, or None (not
        now: nothing makes it, or the bot is still finding a spot). A builder is not one in
        `taken`."""
        item = step.item
        if item in UpgradeId.__members__:
            return self.research_plan(item, snap)
        if item not in UnitTypeId.__members__ or item == self.race.supply_item:
            return None
        if item.endswith(("TECHLAB", "REACTOR")):
            return None  # an add-on: not made (module docstring)
        unit = UnitTypeId[item]
        warp: tuple[int, Command, bool, Any] | None = None
        for maker, products in TRAIN_INFO.items():
            info = products.get(unit)
            if info is None:
                continue
            need = info.get("required_building")
            if need is not None and not self.finished(need.name, snap):  # type: ignore[union-attr]
                continue
            ability = info["ability"].value  # type: ignore[union-attr]
            m = maker.name
            if m == self.race.worker:
                return self.building_plan(step, item, ability, snap, taken)
            if m == LARVA:
                free = self._commands
                larva = sorted(
                    (u for u in snap.own.values() if u.type_name == LARVA and u.tag not in free),
                    key=lambda u: u.tag,
                )
                if larva:
                    return larva[0].tag, Command(ability), False, "keep"
                continue
            if m == WARPGATE:
                warp = warp or self.warp_plan(step, item, ability)
                continue
            for u in self.idle(m, snap):
                if info.get("requires_techlab") and u.addon != "TECHLAB":
                    continue
                return u.tag, Command(ability), True, "keep"
        return warp

    def research_plan(self, item: str, snap: Snapshot) -> tuple[int, Command, bool, Any] | None:
        upgrade = UpgradeId[item]
        for maker, upgrades in RESEARCH_INFO.items():
            info = upgrades.get(upgrade)
            if info is None:
                continue
            need = info.get("required_building")
            if need is not None and not self.finished(need.name, snap):  # type: ignore[union-attr]
                continue
            for u in self.idle(maker.name, snap):
                return u.tag, Command(info["ability"].value), True, "keep"  # type: ignore[union-attr]
        return None

    def building_plan(
        self,
        step: NextStep,
        item: str,
        ability: int,
        snap: Snapshot,
        taken: frozenset[int] = frozenset(),
    ) -> tuple[int, Command, bool, Any] | None:
        restore = "keep" if self.race.builder_stays else "prior"
        if item in self.race.gas_buildings:
            geyser = self.free_geyser(snap)
            unit = self.builder(snap, geyser[1], taken) if geyser is not None else None
            if geyser is None or unit is None:
                return None
            return unit.tag, Command(ability, target_tag=geyser[0]), False, restore
        how = "expand" if item in self.race.townhalls else "build"
        spot = self.answered(step, item, how, ability)
        if spot is None:
            return None
        unit = self.builder(snap, spot, taken)
        if unit is None:
            return None
        self.spot = None  # used once
        return unit.tag, Command(ability, target_point=spot), False, restore

    def warp_plan(
        self, step: NextStep, item: str, ability: int
    ) -> tuple[int, Command, bool, Any] | None:
        spot = self.answered(step, item, "warp", ability)
        gate = self.spot_unit
        if spot is None or gate is None:
            return None
        self.spot, self.spot_unit = None, None
        return gate, Command(ability, target_point=spot), True, "keep"

    def answered(self, step: NextStep, item: str, how: str, ability: int) -> Point | None:
        """The bot's spot for this step, or ask for one (it answers after the pipeline)."""
        want = Want(step.index, item, how, ability)
        if self.wanted != want:
            if self._loop < self.ask_after:
                return None  # no spot a moment ago
            self.wanted, self.spot, self.spot_unit = want, None, None
            return None
        return self.spot

    def no_spot(self, loop: int) -> None:
        """The bot found none: ask again ASK_AGAIN_S later."""
        self.wanted = None
        self.ask_after = loop + seconds_to_loops(ASK_AGAIN_S)

    # ------------------------------------------------------------ its own buildings (303)

    def finishes(self) -> bool:
        """finish_abandoned is on and the race's worker builds all along (Terran's SCV)."""
        return self.step_cfg.finish_abandoned and self.race.worker == TERRAN_WORKER

    def note_placing(self, unit: UnitView, command: Command, item: str, snap: Snapshot) -> None:
        """An SCV is sent to build `item` (Terran): the structure that stands at the order's
        spot (a gas building's: its geyser's) will be auto_step's own."""
        if unit.type_name != TERRAN_WORKER or item not in UnitTypeId.__members__:
            return
        spot = command.target_point
        if spot is None and command.target_tag is not None:
            spot = snap.geysers.get(command.target_tag)
        if spot is not None:
            self._placing[unit.tag] = (self.race.same_as(item), spot, snap.loop)

    def claim(self, snap: Snapshot) -> None:
        """A structure of a noted item, being built, within SAME_SPOT of its spot (within
        PLACED_WAIT_S of the order) is auto_step's own from now on (`placed`), until it is
        finished or gone. A noted order that placed nothing in that time is forgotten."""
        wait = seconds_to_loops(PLACED_WAIT_S)
        for builder, (names, spot, at) in list(self._placing.items()):
            found = next(
                (
                    u
                    for u in snap.own.values()
                    if u.is_structure
                    and u.type_name in names
                    and u.build_progress < 1.0
                    and distance(u.position, spot) < SAME_SPOT
                ),
                None,
            )
            if found is not None:
                self.placed.add(found.tag)
                del self._placing[builder]
            elif snap.loop - at > wait:
                del self._placing[builder]
        own = snap.own
        self.placed = {t for t in self.placed if t in own and own[t].build_progress < 1.0}

    def abandoned(self, snap: Snapshot) -> list[UnitView]:
        """This step's abandoned buildings of its own (copilot/macro/abandoned.py); which of
        them are not safe is the finisher's `unsafe`. None while finishes() is off."""
        f = self.finisher
        if snap.loop == f.loop:
            return f.abandoned
        building = (
            [snap.own[t] for t in sorted(self.placed) if snap.alive(t)] if self.finishes() else []
        )
        wait = self.step_cfg.abandoned_after_s
        return f.scan(snap, building, wait, lambda u: self.safe(u, snap))

    def safe(self, structure: UnitView, snap: Snapshot) -> bool:
        """macro.placement's checks on its spot and not hit lately (abandoned.safe_to_finish),
        for a building as wide as its radius (SC2 measures range from it; a little more than
        half its side); safe when not wired (a test)."""
        danger = self.danger() if self.danger is not None else None
        return safe_to_finish(structure, snap, danger, structure.radius)

    def resume_requests(self, snap: Snapshot) -> list[LeaseRequest]:
        """A lease for the nearest mining SCV to each of its own safe abandoned buildings no SCV
        was sent to within abandoned.RESUME_RETRY_S."""
        self.abandoned(snap)
        return self.finisher.requests(
            snap,
            lambda spot, taken: self.builder(snap, spot, taken),
            lambda tag, reason: self.request(tag, reason=reason),
        )

    # ------------------------------------------------------------ the lease

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if unit.tag in self.finisher.resume_for:  # sent to finish its own building: SMART once,
            return self.finisher.command(unit, lease)  # no try, no "帮你造了" (made already)
        if lease.last_issued is not None:
            return None
        command = self._commands.get(unit.tag)
        if command is None:
            return None
        index, item = self._for_step.get(unit.tag, (-1, ""))
        self.tries[index] = self.tries.get(index, 0) + 1
        self._ordered_at[index] = snap.loop
        self.helped.append((index, item, snap.time))
        self.made += 1
        self.wanted = None
        self.note_placing(unit, command, item, snap)
        return command

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        if unit.tag in self.finisher.resume_for:  # sent to finish its own building
            return self.finisher.done(unit, lease, snap)
        issued = lease.last_issued
        if issued is None:
            return unit.tag not in self._commands  # nothing to send (cleared)
        if snap.step <= issued.step:
            return False
        if unit.type_name not in self.worker_types:
            return self._end(unit.tag)  # a building or a larva: one order, done next step
        if self.race.builder_stays and unit.is_constructing:
            return self._end(unit.tag)  # an SCV builds for the whole build time
        if any(o.ability_id == issued.command.ability_id for o in unit.orders):
            self._order_seen.add(unit.tag)
            return False
        if unit.tag in self._order_seen or snap.loop - issued.loop >= self.settle_loops:
            return self._end(unit.tag)
        return False

    def _end(self, tag: int) -> bool:
        self._commands.pop(tag, None)
        self._for_step.pop(tag, None)
        self._asked_at.pop(tag, None)
        self._order_seen.discard(tag)
        return True

    def note_rejected(self, request: LeaseRequest, rule: int, loop: int) -> None:
        """The lease manager refused the unit (the human ordered it just now, it is leased...):
        forget the order; the step is looked at again next time. One sent to finish a building:
        another SCV is picked next step (abandoned.Finisher.rejected)."""
        if self.finisher.rejected(request.tag, loop):
            return
        self._end(request.tag)

    def report(self) -> dict[str, Any]:
        resumed = self.finisher.resumes
        return {
            "line": f"auto_step: {self.made} build steps made for you "
            f"({len(self.tries)} steps tried)"
            + (f", {resumed} SCVs sent to finish its half-built ones" if resumed else ""),
            "made": self.made,
            "steps": len(self.tries),
            "resumes": resumed,
        }
