"""protoss_build: a load test. The synthetic human plays the default PvZ build while the copilot
does the macro on auto, unattended and fast (no realtime), GAME_S of game time vs a VeryEasy
Zerg on Simple64 (docs/races/protoss.md). It replaces most of what a 5-minute "nobody plays"
autotest shows (Steven, 2026-11-23: "keep mining, what is the test point"), with real load.

The synthetic human (scenarios/synthetic_human.py, outside the ledger, as Steven would):
  - follows builds/protoss/stargate.yaml step by step (pylon steps are the copilot's), each when
    the coach would say "next" (within coach.build_next.supply_ahead of its supply): a mining
    probe places each building near a pylon (the nexus at the next expansion, assimilators on
    a free geyser) with a shift-queued order back to the minerals; research and units are
    ordered at their building. A step it cannot do within STEP_GIVE_UP_S of being due is
    skipped (in the notes).
  - puts three probes on each finished assimilator at once (a group order)
  - from the cybernetics core on, keeps every idle gateway, stargate and warp gate making the
    build's army (warp-ins at an open, powered spot), so supply climbs as in a real game
The copilot meanwhile: pylons (auto_supply), probes from every nexus (auto_worker), idle probes
(idle_worker), Chrono Boost (auto_chrono), the coach.

Checks (read from the game each step, before the pipeline; raw protos for orders and buffs):
  supply      supply-blocked seconds after the opening (OPENING_S) <= BLOCK_OK_S, and in the
              opening <= OPENING_BLOCK_OK_S (the first pylon gets its minerals first:
              copilot/races/protoss_supply.py; before that, 15.1-15.5 s)
  probes      a finished nexus idle while short of the copilot's own worker target (auto_worker's,
              on the pipeline's last snapshot: each base's need ahead, each assimilator at
              auto_gas's plan) with the minerals and supply for a probe; probes counted with
              the ones inside an assimilator (SC2's worker supply: they are not in the
              observation). Until 2026-11-24 SC2's ideal (16 + 3 a gas) and the probes seen:
              short whenever two were inside, while the plan wanted one fewer on gas (FAIL,
              25 s "late" with the copilot rightly idle; deviation 105). auto_worker waits its
              idle_s (0.5 s) by design, so only the
              part of each idle stretch beyond idle_s + GAP_SLACK_S counts ("late"), after the
              opening <= NEXUS_LATE_OK_S (in the opening the second probe waits for the pylon
              on purpose: reported as nexus_late_opening_s); every stretch: nexus_idle_short_s.
              Not late either: the build's due step keeping its minerals (Z39, every race since
              deviation 188: auto_worker's own step_hold, as zerg_build reads it), reported as
              nexus_build_wait_s (2026-11-27: the 3:12 gap of 2.7 s was the oracle's 150 kept
              for build_react_s, auto_worker "waited 2 s for the build's next step")
  probes_not_over  no probe started while the probes (with those inside assimilators) plus
              the ones in production already met that target (<= OVER_TARGET_OK)
  saturation  at 3, 5 and 6 min no nexus more than SATURATION_SLACK over its ideal while
              another nexus has room (Steven, 2026-11-23: "I see there are 27/16 workers")
  idle        idle probe-seconds <= WORKER_IDLE_OK_S
  chrono      Chrono Boost on something besides nexuses (research, production), and some of
              it on the key path (deviation 340: the build's warp gate research, oracle, +1,
              charge; auto_chrono's own count)
  build       >= STEPS_OK of the build's non-pylon steps done
  ledger      refused 0 (echoes missing are reported: a kept group order is re-sent twice
              and SC2 does not echo the second, shared, reported 2026-11-23)
  error       none
"""

from __future__ import annotations

import math
from collections import Counter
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
from copilot.micro.hooks import Reports
from copilot.runner import run_copilot_game, write_json
from copilot.telemetry.refusals import unexpected
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

BUILD_KEY = "stargate"
GAME_S = 360.0
# A fixed SC2 seed, as the autotest's: without one each run is another game (start side,
# mining) and the opening block moved 4.6-5.6 s from run to run with the same code.
SEED = 1
OPENING_S = 60.0  # the first pylon's block is the opening's (autotest calibration)
BLOCK_OK_S = 3.0
OPENING_BLOCK_OK_S = 8.0  # the shared autotest limit (Terran's opening: 5.5-6.8 s)
NEXUS_LATE_OK_S = 3.0
OVER_TARGET_OK = 0  # probes started past the copilot's target
SATURATION_SLACK = 2  # a base this far over its ideal while another has room: oversaturated
GAP_SLACK_S = 0.5  # a step or two past idle_s
WORKER_IDLE_OK_S = 20.0
STEPS_OK = 0.8
STEP_GIVE_UP_S = 60.0
PRODUCE_EVERY_S = 2.0
GATHER = AbilityId.HARVEST_GATHER_PROBE.value
MINING = {GATHER, AbilityId.HARVEST_RETURN_PROBE.value}
BOOSTED = BuffId.CHRONOBOOSTENERGYCOST.value
PRODUCTION = (UnitTypeId.GATEWAY, UnitTypeId.WARPGATE, UnitTypeId.STARGATE)
WARP_TYPES = {"ZEALOT", "STALKER", "SENTRY", "ADEPT", "HIGHTEMPLAR", "DARKTEMPLAR"}


def orders(unit: Unit) -> list[int]:
    """Order ids from the raw proto (burnysc2's Unit.orders raises on ids newer than it)."""
    return [o.ability_id for o in unit._proto.orders]


@dataclass
class Results:
    steps_done: list[str] = field(default_factory=list)  # "m:ss ITEM"
    steps_skipped: list[str] = field(default_factory=list)
    steps_total: int = 0
    gas_assigned: int = 0
    units_ordered: dict[str, int] = field(default_factory=dict)
    warp_ins_tried: int = 0
    supply_blocked_opening_s: float = 0.0
    supply_blocked_after_opening_s: float = 0.0
    first_pylon_s: float | None = None  # when the first pylon was placed
    nexus_idle_short_s: float = 0.0  # every idle stretch, the designed 0.5 s waits included
    nexus_build_wait_s: float = 0.0  # idle while the build's due step kept its minerals (Z39)
    nexus_late_opening_s: float = 0.0  # in the opening: the probe that waits for the pylon
    nexus_late_s: float = 0.0  # after the opening, beyond idle_s + GAP_SLACK_S
    saturation: dict[str, list[str]] = field(default_factory=dict)  # "5m" -> ["27/16", ...]
    oversaturated: list[str] = field(default_factory=list)  # a base over while another short
    nexus_late_gaps: list[str] = field(default_factory=list)  # "m:ss +s" of each late one
    # probes started while the probes there (in assimilators too) plus in production already
    # met the copilot's target (deviation 105: 43 for a target of 41)
    probes_over_target: int = 0
    worker_target_end: int = 0  # the copilot's target and the probes at the end
    workers_end: int = 0
    worker_idle_s: float = 0.0
    workers_at: dict[str, int] = field(default_factory=dict)
    nexuses: int = 0
    army_supply: float = 0.0
    chrono_types: dict[str, int] = field(default_factory=dict)  # type -> boosts seen
    # auto_chrono's own count: its casts on the key path, by why (deviation 340)
    chrono_key_path: dict[str, int] = field(default_factory=dict)
    acquires: dict[str, int] = field(default_factory=dict)
    human_overrides: dict[str, int] = field(default_factory=dict)
    group_orders_kept: int = 0
    ledger: dict[str, Any] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class ProtossBuildScenario:
    def __init__(self, steps: list[BuildStep], army: dict[str, float], ahead: int = 2) -> None:
        self.steps = [s for s in steps if s.item != "PYLON"]  # the copilot's
        self.army = army
        self.ahead = ahead  # coach.build_next.supply_ahead
        self.results = Results(steps_total=len(self.steps))
        self.human: SyntheticHuman | None = None
        self.index = 0
        self.due_since: float | None = None
        self.finished = False
        self._last_t = 0.0
        self._next_produce = 0.0
        self._gassed: set[int] = set()
        self._boosted_seen: set[int] = set()
        self._warp_tried: dict[int, float] = {}
        self._idle_run: dict[int, float] = {}  # nexus -> seconds idle so far (while short)
        self._last_total: int | None = None  # probes there + in production, the last step
        self.idle_s = 0.5  # auto_worker's, set by run()

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        bot.telemetry.emit("scenario_start", scenario="protoss_build", build=BUILD_KEY)

    # ------------------------------------------------------------ measuring

    def _measure(self, bot: CopilotBot) -> None:
        t, r = bot.time, self.results
        dt, self._last_t = max(0.0, t - self._last_t), t
        if bot.supply_cap < 200 and bot.supply_left <= 0:
            if t >= OPENING_S:
                r.supply_blocked_after_opening_s += dt
            else:
                r.supply_blocked_opening_s += dt
        if r.first_pylon_s is None and bot.structures(UnitTypeId.PYLON):
            r.first_pylon_s = round(t, 2)
        r.worker_idle_s += dt * sum(1 for w in bot.workers if not w._proto.orders)
        target = self.worker_target(bot)
        training = sum(orders(n).count(AbilityId.NEXUSTRAIN_PROBE.value) for n in bot.townhalls)
        # a probe inside an assimilator is not in the observation; SC2's worker supply
        # (without the ones in production) counts it
        total = max(bot.workers.amount, int(bot.supply_workers)) + training
        if self._last_total is not None and total > self._last_total:
            r.probes_over_target += max(0, total - max(self._last_total, target))
        self._last_total = total
        r.worker_target_end, r.workers_end = target, total
        short = total < target
        able = bot.supply_left >= 1 and bot.minerals >= 50
        kept = short and able and self.build_keeps(bot)
        for n in bot.townhalls.ready:
            if short and able and not n._proto.orders and kept:
                r.nexus_build_wait_s += dt  # waits for the build's step on purpose: not late
                self._close_run(n.tag, t)
            elif short and able and not n._proto.orders:
                r.nexus_idle_short_s += dt
                self._idle_run[n.tag] = self._idle_run.get(n.tag, 0.0) + dt
            else:
                self._close_run(n.tag, t)
        for s in bot.structures:
            if BOOSTED in s._proto.buff_ids and s.tag not in self._boosted_seen:
                self._boosted_seen.add(s.tag)
                r.chrono_types[s.type_id.name] = r.chrono_types.get(s.type_id.name, 0) + 1
            elif BOOSTED not in s._proto.buff_ids:
                self._boosted_seen.discard(s.tag)
        for minute in (3, 5, 6):
            key = f"{minute}m"
            if key not in r.workers_at and t >= minute * 60:
                r.workers_at[key] = bot.workers.amount
                self._saturation(bot, key)

    @staticmethod
    def build_keeps(bot: CopilotBot) -> bool:
        """auto_worker leaves the build's due step its minerals and has none above them for a
        probe (Z39: its own step_hold on the pipeline's last snapshot, as zerg_build asks it).
        step_hold notes when the step's money came (its build_react_s count from then): that
        note is put back, so the rig asking cannot change when the copilot goes on."""
        worker = bot.copilot.behaviors.get("auto_worker")
        hold = getattr(worker, "step_hold", None)
        snap = bot.copilot.last_snapshot
        if not callable(hold) or snap is None:
            return False
        noted = dict(getattr(worker, "_affordable", {}))
        held = hold(snap)
        worker._affordable = noted  # type: ignore[union-attr]
        return held is not None and held[0] <= 0 and bot.minerals - held[1] < 50

    @staticmethod
    def worker_target(bot: CopilotBot) -> int:
        """The copilot's own worker target (auto_worker, on the pipeline's last snapshot: the
        step before this one): each base's need ahead, each assimilator at auto_gas's plan
        (fewer when gas piles up). Before the pipeline's first step, SC2's ideal."""
        snap = bot.copilot.last_snapshot
        target = getattr(bot.copilot.behaviors.get("auto_worker"), "target", None)
        if snap is not None and callable(target):
            return int(target(snap))
        sites = [*bot.townhalls.ready, *bot.gas_buildings.ready]
        return min(70, sum(s.ideal_harvesters for s in sites))

    # ------------------------------------------------------------ the human

    def _saturation(self, bot: CopilotBot, key: str) -> None:
        """Mineral workers per nexus (assigned/ideal); a base more than SATURATION_SLACK over
        its ideal while another has room is an oversaturation (nobody moved the extra probes)."""
        bases = [(n.assigned_harvesters, n.ideal_harvesters) for n in bot.townhalls.ready]
        self.results.saturation[key] = [f"{a}/{i}" for a, i in bases]
        room = any(a < i for a, i in bases)
        if room and any(a > i + SATURATION_SLACK for a, i in bases):
            self.results.oversaturated.append(f"{key} " + " ".join(self.results.saturation[key]))

    def _close_run(self, tag: int, t: float) -> None:
        run = self._idle_run.pop(tag, 0.0)
        over = run - self.idle_s - GAP_SLACK_S
        if over > 0 and t < OPENING_S:
            self.results.nexus_late_opening_s += run - self.idle_s
            self.results.nexus_late_gaps.append(f"{int(t // 60)}:{int(t % 60):02d} +{run:.1f}s")
        elif over > 0:
            self.results.nexus_late_s += run - self.idle_s
            self.results.nexus_late_gaps.append(f"{int(t // 60)}:{int(t % 60):02d} +{run:.1f}s")

    def mining_probe(self, bot: CopilotBot, near: Point2) -> Unit | None:
        miners = [w for w in bot.workers if orders(w)[:1] and orders(w)[0] in MINING]
        empty = [w for w in miners if not w.is_carrying_resource]
        pool = empty or miners
        return min(pool, key=lambda w: w.distance_to(near)) if pool else None

    def home_mineral(self, bot: CopilotBot) -> int | None:
        if not bot.townhalls or not bot.mineral_field:
            return None
        return bot.mineral_field.closest_to(bot.townhalls.first).tag

    def pylon_near(self, bot: CopilotBot) -> Point2 | None:
        pylons = bot.structures(UnitTypeId.PYLON).ready
        return pylons.closest_to(bot.start_location).position if pylons else None

    async def build(self, bot: CopilotBot, item: UnitTypeId) -> bool:
        """A probe places `item` and goes back to mining (shift-queued); False: not now."""
        human = self.human
        assert human is not None
        info = TRAIN_INFO[UnitTypeId.PROBE].get(item)
        if info is None or not bot.can_afford(item):
            return False
        required = info.get("required_building")
        if isinstance(required, UnitTypeId) and not bot.structures(required).ready:
            return False
        ability = info["ability"]
        assert isinstance(ability, AbilityId)
        target: Point2 | int
        if item == UnitTypeId.ASSIMILATOR:
            taken = [g.position for g in bot.gas_buildings]
            free = [
                g
                for n in bot.townhalls.ready
                for g in bot.vespene_geyser.closer_than(10, n)
                if all(g.position.distance_to(p) > 1 for p in taken)
            ]
            if not free:
                return False
            target, spot = free[0].tag, free[0].position
        elif item == UnitTypeId.NEXUS:
            found = await bot.get_next_expansion()
            if found is None:
                return False
            target = spot = found
        else:
            near = self.pylon_near(bot)
            if near is None:
                return False
            placed = await bot.find_placement(
                item, near=near.towards(bot.game_info.map_center, 3), max_distance=12
            )
            if placed is None:
                return False
            target = spot = placed
        probe = self.mining_probe(bot, spot)
        mineral = self.home_mineral(bot)
        if probe is None or mineral is None:
            return False
        await human.order([probe.tag], ability, target)
        await human.order([probe.tag], AbilityId.HARVEST_GATHER_PROBE, mineral, queue=True)
        return True

    def source(self, bot: CopilotBot, unit: UnitTypeId) -> Unit | None:
        """An idle finished building that trains `unit` (not a warp gate: see warp_in)."""
        for kind in PRODUCTION:
            if kind == UnitTypeId.WARPGATE or unit not in TRAIN_INFO.get(kind, {}):
                continue
            for b in bot.structures(kind).ready:
                if not b._proto.orders and b.is_powered:
                    return b
        return None

    async def train(self, bot: CopilotBot, unit: UnitTypeId) -> bool:
        human = self.human
        assert human is not None
        if not bot.can_afford(unit):
            return False
        building = self.source(bot, unit)
        if building is not None:
            info = TRAIN_INFO[building.type_id][unit]
            required = info.get("required_building")
            if isinstance(required, UnitTypeId) and not bot.structures(required).ready:
                return False
            ability = info["ability"]
            assert isinstance(ability, AbilityId)
            await human.order([building.tag], ability)
            self._count(unit)
            return True
        return await self.warp_in(bot, unit)

    async def warp_in(self, bot: CopilotBot, unit: UnitTypeId) -> bool:
        """At a warp gate the human has not tried in PRODUCE_EVERY_S, to an open powered spot
        (a gate still cooling down refuses it; the human does not know which one is ready)."""
        human = self.human
        assert human is not None
        info = TRAIN_INFO[UnitTypeId.WARPGATE].get(unit)
        if info is None:
            return False
        required = info.get("required_building")
        if isinstance(required, UnitTypeId) and not bot.structures(required).ready:
            return False
        t = bot.time
        gates = [
            g
            for g in bot.structures(UnitTypeId.WARPGATE).ready
            if t - self._warp_tried.get(g.tag, -99.0) >= PRODUCE_EVERY_S * 3
        ]
        near = self.pylon_near(bot)
        if not gates or near is None:
            return False
        ability = info["ability"]
        assert isinstance(ability, AbilityId)
        points = [
            Point2((near.x + r * math.cos(a), near.y + r * math.sin(a)))
            for r in (3.0, 4.5, 6.0)
            for a in (2 * math.pi * i / 12 for i in range(12))
        ]
        points = [
            p for p in points if bot.in_pathing_grid(p) and bot.state.psionic_matrix.covers(p)
        ]
        if not points:
            return False
        ok = await bot.can_place(ability, points)
        open_points = [p for p, fits in zip(points, ok, strict=True) if fits]
        if not open_points:
            return False
        gate = gates[0]
        self._warp_tried[gate.tag] = t
        await human.order([gate.tag], ability, open_points[0])
        self.results.warp_ins_tried += 1
        self._count(unit)
        return True

    async def research(self, bot: CopilotBot, upgrade: UpgradeId) -> bool:
        human = self.human
        assert human is not None
        if not bot.can_afford(upgrade):
            return False
        for kind, table in RESEARCH_INFO.items():
            if upgrade not in table:
                continue
            for b in bot.structures(kind).ready:
                if not b._proto.orders and b.is_powered:
                    ability = table[upgrade]["ability"]
                    assert isinstance(ability, AbilityId)
                    await human.order([b.tag], ability)
                    return True
        return False

    def _count(self, unit: UnitTypeId) -> None:
        u = self.results.units_ordered
        u[unit.name] = u.get(unit.name, 0) + 1

    async def follow_build(self, bot: CopilotBot) -> bool:
        """The current step when it is due; True when the human spent money this step."""
        if self.index >= len(self.steps):
            return False
        step, t, r = self.steps[self.index], bot.time, self.results
        # as Steven would: on the coach's "next" line, within supply_ahead of the step's supply
        # (auto_worker stops at 16 per base before gas is taken, so supply alone may stall)
        due = (step.supply is not None and bot.supply_used + self.ahead >= step.supply) or (
            step.time_s is not None and t >= step.time_s
        )
        if not due:
            return False
        if self.due_since is None:
            self.due_since = t
        if step.kind == "upgrade":
            done = await self.research(bot, UpgradeId[step.item])
        elif UnitTypeId[step.item] in TRAIN_INFO[UnitTypeId.PROBE]:
            done = await self.build(bot, UnitTypeId[step.item])
        else:
            done = await self.train(bot, UnitTypeId[step.item])
        stamp = f"{int(t // 60)}:{int(t % 60):02d} {step.item}"
        if done:
            r.steps_done.append(stamp)
        elif t - self.due_since > STEP_GIVE_UP_S:
            r.steps_skipped.append(stamp)
            r.notes.append(f"step {step.index} {step.item} skipped: not possible in time")
        else:
            return True  # saving for it: no army this step
        self.index, self.due_since = self.index + 1, None
        return done

    async def gas(self, bot: CopilotBot) -> None:
        human = self.human
        assert human is not None
        for a in bot.gas_buildings.ready:
            if a.tag in self._gassed:
                continue
            miners = [w for w in bot.workers if orders(w)[:1] and orders(w)[0] in MINING]
            picked = sorted(miners, key=lambda w: w.distance_to(a))[:3]
            if len(picked) < 3:
                return
            await human.right_click([w.tag for w in picked], a.tag)  # a group order
            self._gassed.add(a.tag)
            self.results.gas_assigned += 3

    async def produce(self, bot: CopilotBot) -> None:
        """Army from idle production, by the build's shares (the unit furthest below)."""
        if bot.time < self._next_produce or not bot.structures(UnitTypeId.CYBERNETICSCORE).ready:
            return
        self._next_produce = bot.time + PRODUCE_EVERY_S
        have = Counter(u.type_id.name for u in bot.units)
        weight = sum(self.army.values()) or 1.0
        total = sum(have[u] for u in self.army) + 1
        wanted = sorted(self.army, key=lambda u: have[u] - self.army[u] / weight * total)
        for name in wanted:
            await self.train(bot, UnitTypeId[name])

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self._measure(bot)
        if bot.time >= GAME_S:
            await self._end(bot)
            return
        saving = await self.follow_build(bot)
        await self.gas(bot)
        if not saving:
            await self.produce(bot)

    async def _end(self, bot: CopilotBot) -> None:
        r, stats = self.results, bot.copilot.stats
        for tag in list(self._idle_run):
            self._close_run(tag, bot.time)
        r.acquires = dict(sorted(stats.acquires.items()))
        r.human_overrides = {
            b: c["human_override"] for b, c in stats.releases.items() if c["human_override"]
        }
        r.group_orders_kept = stats.group_orders_kept
        r.nexuses = bot.townhalls.ready.amount
        chrono = bot.copilot.behaviors.get("auto_chrono")
        report: dict[str, Any] = chrono.report() if isinstance(chrono, Reports) else {}
        r.chrono_key_path = dict(report.get("key_path", {}))
        r.army_supply = bot.supply_army
        r.steps_skipped += [f"- {s.item}" for s in self.steps[self.index :]]
        self.finished = True
        bot.telemetry.emit("protoss_build_results", **asdict(r))
        await bot.client.leave()

    def report(self, error: str | None, ledger: dict[str, Any]) -> dict[str, Any]:
        r = self.results
        r.ledger = ledger
        done = len(r.steps_done) / max(1, r.steps_total)
        r.checks = {
            "finished": self.finished,
            "no_error": error is None,
            "ledger_refused_0": ledger.get("refused", 0) == 0,
            "game_refused_allowed": not unexpected(ledger, "scenario-protoss_build"),
            "supply": r.supply_blocked_after_opening_s <= BLOCK_OK_S,
            "supply_opening": r.supply_blocked_opening_s <= OPENING_BLOCK_OK_S,
            "probes": r.nexus_late_s <= NEXUS_LATE_OK_S,
            "probes_not_over": r.probes_over_target <= OVER_TARGET_OK,
            "saturation": not r.oversaturated,
            "idle": r.worker_idle_s <= WORKER_IDLE_OK_S,
            "chrono_beyond_nexus": any(k != "NEXUS" for k in r.chrono_types),
            "chrono_key_path": sum(r.chrono_key_path.values()) > 0,
            "build": done >= STEPS_OK,
        }
        r.supply_blocked_after_opening_s = round(r.supply_blocked_after_opening_s, 1)
        r.supply_blocked_opening_s = round(r.supply_blocked_opening_s, 1)
        r.nexus_idle_short_s = round(r.nexus_idle_short_s, 1)
        r.nexus_build_wait_s = round(r.nexus_build_wait_s, 1)
        r.nexus_late_s = round(r.nexus_late_s, 1)
        r.nexus_late_opening_s = round(r.nexus_late_opening_s, 1)
        r.worker_idle_s = round(r.worker_idle_s, 1)
        verdict = "PASS" if all(r.checks.values()) else "FAIL"
        return {"scenario": "protoss_build", "verdict": verdict, **asdict(r)}


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": "protoss", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "coach": {"build": BUILD_KEY},
        },
    )
    build = load_library().find(BUILD_KEY, "protoss")
    if build is None:
        print(f"[protoss_build] no protoss build {BUILD_KEY!r}")
        return 1
    ahead = cfg.coach.build_next.supply_ahead
    scenario = ProtossBuildScenario(list(build.steps), dict(build.army), ahead)
    scenario.idle_s = cfg.for_race().macro.auto_worker.idle_s
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-protoss_build",
        scenario=scenario,
        game_time_limit=int(GAME_S + 60),
        random_seed=SEED,
    )
    results = scenario.report(outcome.error, outcome.summary.get("ledger") or {})
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[protoss_build] result")
    for key, value in results.items():
        print(f"  {key}: {value}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
