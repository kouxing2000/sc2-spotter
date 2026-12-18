"""zerg_build: a load test. The synthetic human plays the default ZvT build while the copilot
does the macro on auto, unattended and fast (no realtime), GAME_S of game time vs a VeryEasy
Terran on Simple64 (docs/races/zerg.md). Modeled on the Protoss session's protoss_build.py, the
plan Steven approved for faster tests: one realtime autotest per race for on_step time, and real
load instead of a 5-minute "nobody plays" soak ("keep mining, what is the test point").

The synthetic human (scenarios/synthetic_human.py, outside the ledger, as Steven would):
  - follows builds/zerg/hgp.yaml step by step (the overlord steps are the copilot's), each when
    the coach would say "next" (within coach.build_next.supply_ahead of its supply), the third
    hatchery too, on purpose, though the coach skips it on Simple64 (the `coach` check): a
    player who goes past the coach's plan; that late third is what showed drones sent ahead
    arriving early and standing idle (deviation 363). A mining
    drone becomes each building (the hatchery at the next expansion, an extractor on a free
    geyser, the rest on creep in the main); queens and the lair at an idle hatchery; zerglings
    from a larva; research at its building. A step it cannot do within STEP_GIVE_UP_S of being
    due is skipped (in the notes).
  - puts three drones on each finished extractor at once (a group order)
  - from the spawning pool on, every PRODUCE_EVERY_S, makes up to PRODUCE_LARVA units of the
    build's army from larva (one larva per command, the highest tag: the game picks it for a
    real player) and morphs idle zerglings into banelings once the nest stands, so larva is
    shared with the copilot as in a real game. The army leaves RESERVE_FOR_COPILOT minerals:
    a player who leaves drones and overlords to the copilot (spending every mineral starved
    the overlords in run 2; that is a finding in docs/races/zerg.md, not something to test)
The copilot meanwhile: overlords and drones from larva (auto_supply, auto_worker, with the larva
share), idle drones (idle_worker), injects (auto_inject), the coach.

Checks (read from the game each step, before the pipeline; raw protos for orders and buffs):
  supply    supply-blocked seconds after the opening (OPENING_S) <= BLOCK_OK_S
  overlords supply within NEAR_CAP, no overlord on the way, 100 minerals and a free larva: the
            copilot could make one. Beyond LATE_SLACK_S of each such stretch, in all
            <= OVERLORD_LATE_OK_S. Reported besides: the time it had no money or no larva
            (`overlord_no_money_s`, `overlord_no_larva_s`): the human had spent them
  drones    drones (with eggs) below the copilot's own target (auto_worker's, on the pipeline's
            last snapshot: each base's need ahead, each extractor at auto_gas's plan) while
            auto_worker could morph one (minerals, supply, a larva, its share, not in its pause
            after your morph): beyond LATE_SLACK_S of each such stretch, in all <=
            DRONE_LATE_OK_S. Drones counted with the ones inside an extractor (SC2's worker
            supply: they are not in the observation; Z28). Until 2026-11-25 SC2's ideal and the
            drones seen (protoss_build's probes check had the same two faults, ec2ffe8). Not
            while auto_queens holds the money in the Budget (auto_worker only spends what is
            left: Z3's inject queen, Z22's turn, Z45's build queen): those seconds are
            `drone_queen_wait_s`, reported. Until 2026-11-27 they counted as late; the game
            had no third hatchery until then (the human gave it up), so the queens hardly held
  drones_not_over  no drone egg started while the drones (inside extractors too) plus the
            eggs already met that target (<= OVER_TARGET_OK; Z28: the copilot counted only the
            drones seen and morphed one more for each drone inside an extractor)
  inject    every finished hatchery that had a queen auto_inject could use (within
            auto_inject.max_distance, idle, auto_inject.min_energy) injected at least once, and
            auto_inject leases >= MIN_INJECTS. Not counted in the last INJECT_LAST_S (the inject
            shows a step or two later). Until 2026-11-27 any queen within reach counted: on
            Simple64 the third hatchery is at the Terran's natural, and the queen fetched to it
            sometimes met its marines there, fought back (never idle) and died before injecting
            (3 of the last 25 runs; `queen_near_hatcheries` and `queens_lost` report it). Since
            2026-12-08 auto_join takes an idle queen into a fight at home, before auto_inject
            in the same step (deviation 220): a ready moment followed within JOIN_GRACE_S by
            auto_join's lease on that queen is not judged (lean 2026-12-08: the queen made at
            the third went for the marines there, 175 against 225, and died before her first
            inject; `queen_joined_hatcheries` reports it)
  idle      idle drone-seconds <= WORKER_IDLE_OK_S
  coach     the coach marks the build's third hatchery, and nothing else, as a base the map does
            not give us (Simple64 gives us two; deviation 313), while the human takes it anyway
  build     >= STEPS_OK of the build's non-overlord steps done
  ledger    refused 0; every command the game did not echo explained (`missing_echoes`): the
            human's command reached that unit then (a take-back), or the human spent minerals
            in that very step (the copilot decided on minerals the human had just spent: the
            rig's human acts right after the observation, a real player only now and then)
  error     none
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.dicts.unit_research_abilities import RESEARCH_INFO
from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from copilot.coach.build_tracker import BuildStep
from copilot.coach.library import load_library
from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.telemetry.refusals import unexpected
from scenarios.synthetic_human import SyntheticHuman
from scenarios.zerg_common import baneling_morph, order_ids

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

BUILD_KEY = "hgp"
GAME_S = 360.0
OPENING_S = 35.0  # the 13 overlord lands at ~31 s; 14/14 until then is the opening (Z3)
BLOCK_OK_S = 3.0
LATE_SLACK_S = 1.0  # a step or two, and the share counted on eggs that just hatched
DRONE_LATE_OK_S = 5.0
OVER_TARGET_OK = 0  # drone eggs started past the copilot's target
OVERLORD_LATE_OK_S = 2.0
MIN_INJECTS = 6
WORKER_IDLE_OK_S = 20.0
STEPS_OK = 0.8
STEP_GIVE_UP_S = 60.0
PRODUCE_EVERY_S = 3.0
PRODUCE_LARVA = 2  # larva the human morphs into army each time
# the human's army leaves this much for the copilot (an overlord and a drone): a player who
# trusts it with drones and overlords and spends the rest on army (run 2, spending everything:
# the copilot could not afford an overlord for 30 s and the game was blocked 13 s at 44/44)
RESERVE_FOR_COPILOT = 150
INJECT_REACH = 10.0  # auto_inject.max_distance (run() reads the real one)
INJECT_ENERGY = 25.0  # auto_inject.min_energy (run() reads the real one)
INJECT_LAST_S = 2.0  # a queen ready this close to GAME_S: her inject may not show yet
# a queen auto_join took into a fight at home this soon after she was ready: not judged there
# (auto_join asks before auto_inject in a step; docs/progress.md deviation 220)
JOIN_GRACE_S = 2.0
GATHER = AbilityId.HARVEST_GATHER_DRONE.value
MINING = {GATHER, AbilityId.HARVEST_RETURN_DRONE.value}
MORPH_DRONE = AbilityId.LARVATRAIN_DRONE.value
MORPH_OVERLORD = AbilityId.LARVATRAIN_OVERLORD.value
NEAR_CAP = 4  # supply left: an overlord is due
INJECTED = BuffId.QUEENSPAWNLARVATIMER.value
HATCHERIES = (UnitTypeId.HATCHERY, UnitTypeId.LAIR, UnitTypeId.HIVE)


@dataclass
class Results:
    steps_done: list[str] = field(default_factory=list)  # "m:ss ITEM"
    steps_skipped: list[str] = field(default_factory=list)
    steps_total: int = 0
    gas_assigned: int = 0
    units_ordered: dict[str, int] = field(default_factory=dict)
    # zerglings seen as a cocoon or a baneling (by tag): the morphs that worked (Z26: before,
    # 4121 was answered NotSupported and units_ordered counted 12 that never came)
    banelings_made: int = 0
    supply_blocked_after_opening_s: float = 0.0
    drone_short_s: float = 0.0  # below the target while auto_worker could act, all of it
    drone_late_s: float = 0.0  # beyond LATE_SLACK_S of each stretch
    drone_late_gaps: list[str] = field(default_factory=list)  # "m:ss +s"
    # a drone it could morph but for the minerals auto_queens holds in the Budget (reported)
    drone_queen_wait_s: float = 0.0
    # drones started while the drones (inside extractors too) plus eggs met the target (Z28)
    drones_over_target: int = 0
    drones_over_at: list[str] = field(default_factory=list)  # "m:ss total/target"
    drone_target_end: int = 0  # the copilot's target and the drones (with eggs) at the end
    drones_end: int = 0
    # supply within NEAR_CAP and no overlord on the way, split by why (seconds):
    overlord_could_s: float = 0.0  # 100 minerals and a free larva: the copilot can make one
    overlord_late_s: float = 0.0  # ... beyond LATE_SLACK_S of each such stretch (judged)
    overlord_no_money_s: float = 0.0  # under 100 minerals: the human spent them (reported)
    overlord_no_larva_s: float = 0.0  # no free larva: the human used them (reported)
    larva_takebacks: int = 0  # the human's morph on a larva the copilot had just leased
    missing_echoes: list[str] = field(default_factory=list)  # "m:ss ability A tag T: why"
    worker_idle_s: float = 0.0
    # the build's steps the coach marked as for a base the map does not give us ("9 HATCHERY")
    coach_off_map: list[str] = field(default_factory=list)
    workers_at: dict[str, int] = field(default_factory=dict)
    larva_at: dict[str, int] = field(default_factory=dict)
    hatcheries: int = 0
    injected_hatcheries: list[int] = field(default_factory=list)
    # with a queen auto_inject could use (in reach, idle, the energy), at some point (judged)
    queen_hatcheries: list[int] = field(default_factory=list)
    # with any queen in reach at some point: walking there, fighting, passing (reported)
    queen_near_hatcheries: list[int] = field(default_factory=list)
    # whose ready queens auto_join each took into a fight at home at once (reported, not judged)
    queen_joined_hatcheries: list[int] = field(default_factory=list)
    queens_lost: int = 0  # queens seen that died (reported)
    army_supply: float = 0.0
    acquires: dict[str, int] = field(default_factory=dict)
    human_overrides: dict[str, int] = field(default_factory=dict)
    group_orders_kept: int = 0
    ledger: dict[str, Any] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class ZergBuildScenario:
    def __init__(
        self,
        steps: list[BuildStep],
        army: dict[str, float],
        ahead: int = 2,
        share: float = 0.5,
        reach: float = INJECT_REACH,
        energy: float = INJECT_ENERGY,
    ) -> None:
        self.steps = [s for s in steps if s.item != "OVERLORD"]  # the copilot's
        halls = [s for s in steps if s.item == "HATCHERY"]
        # the build's third base: Simple64 gives us two, so the coach skips it (deviation 313)
        self.third = f"{halls[1].index} {halls[1].item}" if len(halls) > 1 else None
        self.army = army
        self.ahead = ahead  # coach.build_next.supply_ahead
        self.share = share  # larva.share (the pool stands from 17 supply on)
        self.reach = reach
        self.energy = energy
        self.results = Results(steps_total=len(self.steps))
        self.human: SyntheticHuman | None = None
        self.index = 0
        self.due_since: float | None = None
        self.finished = False
        self._last_t = 0.0
        self._next_produce = 0.0
        self._gassed: set[int] = set()
        self._late_run = 0.0
        self._overlord_run = 0.0
        self._pending_prev: set[tuple[int, int, int]] = set()
        self._human_spent: set[int] = set()  # loops the human spent minerals at
        self._human_tags: dict[int, list[int]] = {}  # unit tag -> loops the human ordered it
        self._injected: set[int] = set()
        # (hatchery, queen) -> the times a queen auto_inject could use was there (judged)
        self._ready: dict[tuple[int, int], list[float]] = {}
        self._joined: dict[int, list[float]] = {}  # queen -> times auto_join had her leased
        self._queen_near: set[int] = set()  # any queen was in reach
        self._queens: set[int] = set()  # every queen seen
        self._banes: set[int] = set()  # tags seen as a BANELINGCOCOON or a BANELING
        self._last_drones: int | None = None  # drones there + eggs, the last step

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        bot.telemetry.emit("scenario_start", scenario="zerg_build", build=BUILD_KEY)

    # ------------------------------------------------------------ measuring

    def could_drone(self, bot: CopilotBot) -> bool:
        return self.drone_state(bot) == "could"

    def drone_state(self, bot: CopilotBot) -> str:
        """auto_worker's own rule would morph a drone now ("could"): short of the target, a
        drone's cost, supply, a free larva, within its share, not paused after the human's
        morph; "queens": all that but for the minerals auto_queens holds; else "no"."""
        target = self.drone_target(bot)
        eggs = list(bot.units(UnitTypeId.EGG))
        drone_eggs = sum(order_ids(e).count(MORPH_DRONE) for e in eggs)
        if self.drones_there(bot) + drone_eggs >= target or bot.supply_left < 1:
            return "no"
        larva = list(bot.larva)
        free = [u for u in larva if not u._proto.orders]
        if not free or drone_eggs + 1 > self.share * (len(larva) + len(eggs)):
            return "no"
        if bot.state.game_loop < getattr(
            bot.copilot.behaviors.get("auto_worker"), "paused_until", -1
        ):
            return "no"
        worker = bot.copilot.behaviors.get("auto_worker")
        # Z39: the build's due step keeps its minerals (the behavior's own rule, last snapshot)
        hold = getattr(worker, "step_hold", None)
        snap = bot.copilot.last_snapshot
        held = hold(snap) if callable(hold) and snap is not None else None
        return self.drone_money(bot.minerals, held, self.queens_hold(bot))

    @staticmethod
    def drone_money(minerals: int, step: tuple[int, int] | None, queens: int) -> str:
        """The money part of drone_state: a drone plus an overlord (auto_supply may be saving
        its 100 first: Z3; run 1 counted the 13 overlord's wait as late drones), after what
        the build's due step keeps (Z39), then after what auto_queens holds ("queens")."""
        if minerals < 150:
            return "no"
        if step is not None and step[0] <= 0 and minerals - step[1] < 150:
            return "no"
        return "queens" if queens > 0 and minerals - queens < 150 else "could"

    @staticmethod
    def queens_hold(bot: CopilotBot) -> int:
        """The minerals auto_queens held in the Budget when the pipeline's last step ended."""
        budget = getattr(bot.copilot.behaviors.get("auto_queens"), "budget", None)
        last = getattr(budget, "last", None)
        return int(last.get("auto_queens", 0)) if isinstance(last, dict) else 0

    @staticmethod
    def drone_target(bot: CopilotBot) -> int:
        """The copilot's own drone target (auto_worker, on the pipeline's last snapshot: the
        step before this one): each base's need ahead, each extractor at auto_gas's plan.
        Before the pipeline's first step, SC2's ideal."""
        snap = bot.copilot.last_snapshot
        target = getattr(bot.copilot.behaviors.get("auto_worker"), "target", None)
        if snap is not None and callable(target):
            return int(target(snap))
        sites = [*bot.townhalls.ready, *bot.gas_buildings.ready]
        return min(70, sum(s.ideal_harvesters for s in sites))

    @staticmethod
    def drones_there(bot: CopilotBot) -> int:
        """The drones seen, or SC2's worker supply when more: a drone inside an extractor is
        not in the observation (scenario drone_count; Z28)."""
        return max(bot.workers.amount, int(bot.supply_workers))

    def _drones_over(self, bot: CopilotBot) -> None:
        r = self.results
        target = self.drone_target(bot)
        eggs = sum(order_ids(e).count(MORPH_DRONE) for e in bot.units(UnitTypeId.EGG))
        total = self.drones_there(bot) + eggs
        last = self._last_drones
        if last is not None and total > last:
            over = max(0, total - max(last, target))
            if over:
                r.drones_over_target += over
                t = bot.time
                r.drones_over_at.append(f"{int(t // 60)}:{int(t % 60):02d} {total}/{target}")
        self._last_drones = total
        r.drone_target_end, r.drones_end = target, total

    def _measure(self, bot: CopilotBot) -> None:
        t, r = bot.time, self.results
        dt, self._last_t = max(0.0, t - self._last_t), t
        banes = (UnitTypeId.BANELINGCOCOON, UnitTypeId.BANELING)
        self._banes |= {u.tag for u in bot.units.of_type(banes)}
        r.banelings_made = len(self._banes)
        free_larva = any(not u._proto.orders for u in bot.larva)
        eggs = list(bot.units(UnitTypeId.EGG))
        overlords = sum(order_ids(e).count(MORPH_OVERLORD) for e in eggs)
        if t >= OPENING_S and bot.supply_cap < 200 and bot.supply_left <= 0:
            r.supply_blocked_after_opening_s += dt
        tight = t >= OPENING_S and bot.supply_cap < 200 and bot.supply_left <= NEAR_CAP
        tight = tight and not overlords
        if tight and bot.minerals < 100:
            r.overlord_no_money_s += dt
        if tight and bot.minerals >= 100 and not free_larva:
            r.overlord_no_larva_s += dt
        if tight and bot.minerals >= 100 and free_larva:
            r.overlord_could_s += dt
            self._overlord_run += dt
        else:
            self._close_overlord_run()
        r.worker_idle_s += dt * sum(1 for w in bot.workers if not w._proto.orders)
        self._drones_over(bot)
        self.count_drones(self.drone_state(bot), dt, t)
        halls = bot.structures.filter(lambda s: s.type_id in HATCHERIES and s.is_ready)
        queens = list(bot.units(UnitTypeId.QUEEN))
        tags = {q.tag for q in queens}
        joined = {  # leased last step (auto_join's leases end the step after)
            tag
            for tag, lease in bot.copilot.manager.leases.items()
            if lease.behavior == "auto_join" and tag in tags
        }
        self.watch_injects(t, list(halls), queens, joined)
        for minute in (2, 3, 4, 5, 6):
            key = f"{minute}m"
            if key not in r.workers_at and t >= minute * 60:
                r.workers_at[key] = bot.workers.amount
                r.larva_at[key] = bot.larva.amount

    def watch_injects(
        self, t: float, halls: list[Unit], queens: list[Unit], joined: Iterable[int] = ()
    ) -> None:
        """The finished hatcheries injected, with any queen in reach, and with a queen
        auto_inject could use (its ready(): idle, the energy; a fighting queen is not idle),
        that last one not in the final INJECT_LAST_S. `joined`: the queens auto_join has
        leased (a fight at home)."""
        self._queens |= {q.tag for q in queens}
        for tag in joined:
            self._joined.setdefault(tag, []).append(t)
        judged = t <= GAME_S - INJECT_LAST_S
        for h in halls:
            if INJECTED in h._proto.buff_ids:
                self._injected.add(h.tag)
            near = [q for q in queens if q.distance_to(h) <= self.reach]
            if near:
                self._queen_near.add(h.tag)
            if not judged:
                continue
            for q in near:
                if not q._proto.orders and q.energy >= self.energy:
                    self._ready.setdefault((h.tag, q.tag), []).append(t)

    def _taken(self, queen: int, t: float) -> bool:
        """auto_join leased the queen within JOIN_GRACE_S after t (she went to a fight)."""
        return any(t <= j <= t + JOIN_GRACE_S for j in self._joined.get(queen, ()))

    @property
    def _with_queen(self) -> set[int]:
        """The hatcheries judged: a queen auto_inject could use was there, and auto_join did
        not take her into a fight at home at once."""
        return {
            hall
            for (hall, queen), times in self._ready.items()
            if any(not self._taken(queen, t) for t in times)
        }

    @property
    def _joined_only(self) -> set[int]:
        """The hatcheries whose ready queens auto_join all took at once (reported)."""
        return {hall for hall, _ in self._ready} - self._with_queen

    def count_drones(self, state: str, dt: float, t: float) -> None:
        """One step of the drones check (drone_state's answer for `dt` seconds up to `t`)."""
        r = self.results
        if state == "could":
            r.drone_short_s += dt
            self._late_run += dt
            return
        if state == "queens":
            r.drone_queen_wait_s += dt
        self._close_run(t)

    def _close_overlord_run(self) -> None:
        run, self._overlord_run = self._overlord_run, 0.0
        if run > LATE_SLACK_S:
            self.results.overlord_late_s += run - LATE_SLACK_S

    def _close_run(self, t: float) -> None:
        run, self._late_run = self._late_run, 0.0
        if run > LATE_SLACK_S:
            self.results.drone_late_s += run - LATE_SLACK_S
            self.results.drone_late_gaps.append(f"{int(t // 60)}:{int(t % 60):02d} +{run:.1f}s")

    def _track_echoes(self, bot: CopilotBot) -> None:
        """The copilot's commands the game never echoed (the ledger drops them unechoed after
        match_loops + slack), each with why: the human's command reached that unit then, or
        the human spent minerals in that very step. The human's commands go out after the
        observation the copilot decides on; a real player's rarely land in that window."""
        ledger = bot.copilot.ledger
        loop = bot.state.game_loop
        now = {(r.tag, r.loop, r.command.ability_id) for r in ledger._pending}
        for tag, at, ability in sorted(self._pending_prev - now):
            if loop - at <= ledger.match_loops:
                continue  # echoed
            ordered = any(abs(at - h) <= 4 for h in self._human_tags.get(tag, []))
            why = "takeback" if ordered else "spend" if at in self._human_spent else "unexplained"
            stamp = f"{int(at / 22.4 // 60)}:{int(at / 22.4 % 60):02d}"
            self.results.missing_echoes.append(f"{stamp} ability {ability} tag {tag}: {why}")
        self._pending_prev = now

    async def _order(
        self,
        bot: CopilotBot,
        tags: list[int],
        ability: AbilityId,
        target: Point2 | int | None = None,
    ) -> None:
        """A human order that spends: noted for _track_echoes."""
        human = self.human
        assert human is not None
        loop = bot.state.game_loop
        self._human_spent.add(loop)
        for tag in tags:
            self._human_tags.setdefault(tag, []).append(loop)
        await human.order(tags, ability, target)

    # ------------------------------------------------------------ the human

    def mining_drone(self, bot: CopilotBot, near: Point2) -> Unit | None:
        miners = [w for w in bot.workers if order_ids(w)[:1] and order_ids(w)[0] in MINING]
        empty = [w for w in miners if not w.is_carrying_resource]
        pool = empty or miners
        return min(pool, key=lambda w: w.distance_to(near)) if pool else None

    def ready(self, bot: CopilotBot, kind: UnitTypeId | None) -> bool:
        if kind is None:
            return True
        names = {kind, *((UnitTypeId.LAIR, UnitTypeId.HIVE) if kind == UnitTypeId.HATCHERY else ())}
        return bool(bot.structures.filter(lambda s: s.type_id in names and s.is_ready))

    async def build(self, bot: CopilotBot, item: UnitTypeId) -> bool:
        """A mining drone becomes `item`; False: not now."""
        human = self.human
        assert human is not None
        info = TRAIN_INFO[UnitTypeId.DRONE].get(item)
        if info is None or not bot.can_afford(item):
            return False
        required = info.get("required_building")
        if isinstance(required, UnitTypeId) and not self.ready(bot, required):
            return False
        ability = info["ability"]
        assert isinstance(ability, AbilityId)
        target: Point2 | int
        if item == UnitTypeId.EXTRACTOR:
            taken = [g.position for g in bot.gas_buildings]
            free = [
                g
                for h in bot.townhalls.ready
                for g in bot.vespene_geyser.closer_than(10, h)
                if all(g.position.distance_to(p) > 1 for p in taken)
            ]
            if not free:
                return False
            target, spot = free[0].tag, free[0].position
        elif item == UnitTypeId.HATCHERY:
            found = await bot.get_next_expansion()
            if found is None:
                return False
            target = spot = found
        else:
            main = bot.start_location
            placed = await bot.find_placement(
                item, near=main.towards(bot.game_info.map_center, 6), max_distance=12
            )
            if placed is None:
                return False
            target = spot = placed
        drone = self.mining_drone(bot, spot)
        if drone is None:
            return False
        await self._order(bot, [drone.tag], ability, target)
        return True

    async def at_hatchery(self, bot: CopilotBot, item: UnitTypeId) -> bool:
        """A queen or the lair, at an idle finished hatchery."""
        human = self.human
        assert human is not None
        if not bot.can_afford(item):
            return False
        for h in bot.townhalls.ready:
            info = TRAIN_INFO.get(h.type_id, {}).get(item)
            if info is None or h._proto.orders:
                continue
            required = info.get("required_building")
            if isinstance(required, UnitTypeId) and not self.ready(bot, required):
                return False
            ability = info["ability"]
            assert isinstance(ability, AbilityId)
            await self._order(bot, [h.tag], ability)
            return True
        return False

    @staticmethod
    def _cost(bot: CopilotBot, item: UnitTypeId) -> int:
        return int(bot.calculate_cost(item).minerals)

    async def from_larva(self, bot: CopilotBot, item: UnitTypeId, army: bool = False) -> bool:
        """One larva, one command (as a human with one larva selected). `army`: from the
        human's production, which leaves RESERVE_FOR_COPILOT minerals for the copilot."""
        human = self.human
        assert human is not None
        info = TRAIN_INFO[UnitTypeId.LARVA].get(item)
        if info is None or not bot.can_afford(item) or bot.supply_left < 1:
            return False
        if army and bot.minerals < self._cost(bot, item) + RESERVE_FOR_COPILOT:
            return False  # run 2: spending every mineral on army starved the overlords
        required = info.get("required_building")
        if isinstance(required, UnitTypeId) and not self.ready(bot, required):
            return False
        # the highest tag: in a real game SC2 picks the larva for you; the copilot takes the
        # lowest first, and the same pick every time made collisions only the rig has (run 1:
        # 2 echoes missing, the human's morph first on the copilot's larva)
        free = sorted((u for u in bot.larva if not u._proto.orders), key=lambda u: -u.tag)
        if not free:
            return False
        ability = info["ability"]
        assert isinstance(ability, AbilityId)
        await self._order(bot, [free[0].tag], ability)
        self._count(item)
        return True

    async def banelings(self, bot: CopilotBot) -> None:
        human = self.human
        assert human is not None
        if "BANELING" not in self.army or not self.ready(bot, UnitTypeId.BANELINGNEST):
            return
        idle = [u for u in bot.units(UnitTypeId.ZERGLING) if not u._proto.orders]
        cost = self._cost(bot, UnitTypeId.BANELING)
        if not idle or not bot.can_afford(UnitTypeId.BANELING):
            return
        if bot.minerals < cost + RESERVE_FOR_COPILOT:
            return
        have = Counter(u.type_id.name for u in bot.units)
        banes = have["BANELING"] + have["BANELINGCOCOON"]  # morphing ones count (14 s)
        if banes * self.army["ZERGLING"] >= have["ZERGLING"] * self.army["BANELING"]:
            return
        # 4124 in 5.0.17, not burnysc2's 4121 (SC2 answered NotSupported: no baneling ever)
        await self._order(bot, [idle[0].tag], baneling_morph(bot))
        self._count(UnitTypeId.BANELING)

    async def research(self, bot: CopilotBot, upgrade: UpgradeId) -> bool:
        human = self.human
        assert human is not None
        if not bot.can_afford(upgrade):
            return False
        for kind, table in RESEARCH_INFO.items():
            if upgrade not in table:
                continue
            required = table[upgrade].get("required_building")
            if isinstance(required, UnitTypeId) and not self.ready(bot, required):
                return False
            for b in bot.structures(kind).ready:
                if not b._proto.orders:
                    ability = table[upgrade]["ability"]
                    assert isinstance(ability, AbilityId)
                    await self._order(bot, [b.tag], ability)
                    return True
        return False

    def _count(self, unit: UnitTypeId) -> None:
        u = self.results.units_ordered
        u[unit.name] = u.get(unit.name, 0) + 1

    async def follow_build(self, bot: CopilotBot) -> bool:
        """The current step when it is due; True while the human saves for it."""
        if self.index >= len(self.steps):
            return False
        step, t, r = self.steps[self.index], bot.time, self.results
        due = (step.supply is not None and bot.supply_used + self.ahead >= step.supply) or (
            step.time_s is not None and t >= step.time_s
        )
        if not due:
            return False
        if self.due_since is None:
            self.due_since = t
        if step.kind == "upgrade":
            done = await self.research(bot, UpgradeId[step.item])
        else:
            item = UnitTypeId[step.item]
            if item in TRAIN_INFO[UnitTypeId.DRONE]:
                done = await self.build(bot, item)
            elif item in (UnitTypeId.QUEEN, UnitTypeId.LAIR):
                done = await self.at_hatchery(bot, item)
            else:
                done = await self.from_larva(bot, item)
        stamp = f"{int(t // 60)}:{int(t % 60):02d} {step.item}"
        if done:
            r.steps_done.append(stamp)
        elif t - self.due_since > STEP_GIVE_UP_S:
            r.steps_skipped.append(stamp)
            r.notes.append(f"step {step.index} {step.item} skipped: not possible in time")
        else:
            return True  # saving for it: no army this step
        self.index, self.due_since = self.index + 1, None
        return False

    async def gas(self, bot: CopilotBot) -> None:
        human = self.human
        assert human is not None
        for a in bot.gas_buildings.ready:
            if a.tag in self._gassed:
                continue
            miners = [w for w in bot.workers if order_ids(w)[:1] and order_ids(w)[0] in MINING]
            picked = sorted(miners, key=lambda w: w.distance_to(a))[:3]
            if len(picked) < 3:
                return
            tags = [w.tag for w in picked]
            loop = bot.state.game_loop  # noted for _track_echoes, like the spending orders
            for tag in tags:
                self._human_tags.setdefault(tag, []).append(loop)
            await human.right_click(tags, a.tag)  # a group order
            self._gassed.add(a.tag)
            self.results.gas_assigned += 3

    async def produce(self, bot: CopilotBot) -> None:
        """Army from larva by the build's shares (the unit furthest below), then banelings."""
        if bot.time < self._next_produce or not self.ready(bot, UnitTypeId.SPAWNINGPOOL):
            return
        self._next_produce = bot.time + PRODUCE_EVERY_S
        have = Counter(u.type_id.name for u in bot.units)
        weight = sum(self.army.values()) or 1.0
        total = sum(have[u] for u in self.army) + 1
        wanted = sorted(self.army, key=lambda u: have[u] - self.army[u] / weight * total)
        made = 0
        for name in wanted:
            while made < PRODUCE_LARVA and await self.from_larva(bot, UnitTypeId[name], True):
                made += 1
        await self.banelings(bot)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self._measure(bot)
        self._track_echoes(bot)
        if bot.time >= GAME_S:
            await self._end(bot)
            return
        saving = await self.follow_build(bot)
        await self.gas(bot)
        if not saving:
            await self.produce(bot)

    async def _end(self, bot: CopilotBot) -> None:
        r, stats = self.results, bot.copilot.stats
        self._close_run(bot.time)
        self._close_overlord_run()
        r.larva_takebacks = sum(
            stats.releases[b]["human_override"] for b in ("auto_worker", "auto_supply")
        )
        r.acquires = dict(sorted(stats.acquires.items()))
        r.human_overrides = {
            b: c["human_override"] for b, c in stats.releases.items() if c["human_override"]
        }
        r.group_orders_kept = stats.group_orders_kept
        r.hatcheries = bot.townhalls.ready.amount
        r.injected_hatcheries = sorted(self._injected)
        r.queen_hatcheries = sorted(self._with_queen)
        r.queen_near_hatcheries = sorted(self._queen_near)
        r.queen_joined_hatcheries = sorted(self._joined_only)
        r.queens_lost = len(self._queens - {q.tag for q in bot.units(UnitTypeId.QUEEN)})
        joined_only = self._joined_only - self._injected
        for tag in sorted(self._queen_near - self._with_queen - self._injected - joined_only):
            r.notes.append(f"hatchery {tag}: a queen in reach, never idle with the energy")
        for tag in sorted(joined_only):
            r.notes.append(f"hatchery {tag}: its ready queen went to a fight at home (auto_join)")
        r.army_supply = bot.supply_army
        coach = bot.copilot.coach
        if coach.tracker is not None:
            steps = coach.tracker.order.steps
            r.coach_off_map = [f"{steps[i].index} {steps[i].item}" for i in sorted(coach._off_map)]
        r.steps_skipped += [f"- {s.item}" for s in self.steps[self.index :]]
        self.finished = True
        bot.telemetry.emit("zerg_build_results", **asdict(r))
        await bot.client.leave()

    def report(self, error: str | None, ledger: dict[str, Any]) -> dict[str, Any]:
        r = self.results
        r.ledger = ledger
        done = len(r.steps_done) / max(1, r.steps_total)
        r.checks = {
            "finished": self.finished,
            "no_error": error is None,
            "ledger_refused_0": ledger.get("refused", 0) == 0,
            "game_refused_allowed": not unexpected(ledger, "scenario-zerg_build"),
            # every command the game did not echo has a cause from the rig (_track_echoes)
            "ledger_missing": not [m for m in r.missing_echoes if m.endswith("unexplained")],
            "supply": r.supply_blocked_after_opening_s <= BLOCK_OK_S,
            "overlords": r.overlord_late_s <= OVERLORD_LATE_OK_S,
            "drones": r.drone_late_s <= DRONE_LATE_OK_S,
            "drones_not_over": r.drones_over_target <= OVER_TARGET_OK,
            "inject": bool(r.queen_hatcheries)
            and set(r.queen_hatcheries) <= set(r.injected_hatcheries)
            and r.acquires.get("auto_inject", 0) >= MIN_INJECTS,
            "idle": r.worker_idle_s <= WORKER_IDLE_OK_S,
            "coach": r.coach_off_map == ([self.third] if self.third else []),
            "build": done >= STEPS_OK,
            # an ordered morph shows as a cocoon (Z26)
            "banelings": r.banelings_made >= min(1, r.units_ordered.get("BANELING", 0)),
        }
        r.supply_blocked_after_opening_s = round(r.supply_blocked_after_opening_s, 1)
        for name in ("overlord_could_s", "overlord_late_s", "overlord_no_money_s"):
            setattr(r, name, round(getattr(r, name), 1))
        r.overlord_no_larva_s = round(r.overlord_no_larva_s, 1)
        r.drone_short_s = round(r.drone_short_s, 1)
        r.drone_late_s = round(r.drone_late_s, 1)
        r.drone_queen_wait_s = round(r.drone_queen_wait_s, 1)
        r.worker_idle_s = round(r.worker_idle_s, 1)
        verdict = "PASS" if all(r.checks.values()) else "FAIL"
        return {"scenario": "zerg_build", "verdict": verdict, **asdict(r)}


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": "zerg", "opponent": {"race": "terran", "difficulty": "VeryEasy"}},
            "coach": {"build": BUILD_KEY},
        },
    )
    build = load_library().find(BUILD_KEY, "zerg")
    if build is None:
        print(f"[zerg_build] no zerg build {BUILD_KEY!r}")
        return 1
    zerg = cfg.races["zerg"]
    share = float(getattr(getattr(zerg, "larva", None), "share", 0.5))
    inject = getattr(zerg, "auto_inject", None)
    reach = float(getattr(inject, "max_distance", INJECT_REACH))
    energy = float(getattr(inject, "min_energy", INJECT_ENERGY))
    ahead = cfg.coach.build_next.supply_ahead
    scenario = ZergBuildScenario(list(build.steps), dict(build.army), ahead, share, reach, energy)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-zerg_build",
        scenario=scenario,
        game_time_limit=int(GAME_S + 60),
    )
    results = scenario.report(outcome.error, outcome.summary.get("ledger") or {})
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[zerg_build] result")
    for key, value in results.items():
        print(f"  {key}: {value}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
