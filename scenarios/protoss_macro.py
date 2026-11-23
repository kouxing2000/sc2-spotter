"""protoss_macro: the Protoss auto-macro behaviors and coach in one game on Simple64, unattended
(rule 7's scenario for auto_chrono; docs/races/protoss.md). Plays Protoss.

  idle      spawn IDLE_PROBES idle probes next to the nexus; each must get a mining order
            (HARVEST_GATHER_PROBE) within idle_s + JOB_SLACK_S (idle_worker). They also fill
            the supply: 15/15.
  supply    the copilot must place a pylon (one at a time in the opening), and the probe that
            placed it must be mining again within JOB_SLACK_S of the pylon appearing (a probe
            is free once it places: auto_supply's lease ends, restore prior)
  probe     the idle nexus must start a probe within auto_worker's idle_s + JOB_SLACK_S of the
            moment one is possible (idle, 50 minerals, 1 supply left: after the pylon)
  chrono    the nexus trains with >= 50 energy: it must have the CHRONOBOOSTENERGYCOST buff
            within CHRONO_SLACK_S (the lease cooldown after auto_worker's lease is 1 s), and
            50 less energy
  gateway   a gateway (debug) next to the pylon; the synthetic human trains a zealot there and
            the nexus gets energy: the busy gateway must be boosted within CHRONO_SLACK_S
  warpgate  a warp gate (debug, with every upgrade) next to the pylon. The coach counts it
            ready (no warp-in yet, copilot/races/protoss_warpgates.py): it must say so on
            screen ("Make: ... at Warp Gate") within its idle_s + JOB_SLACK_S. Then the
            synthetic human warps in a zealot: auto_chrono must count the warp gate as cooling
            down within TRACK_SLACK_S and boost it within CHRONO_SLACK_S of that.
  morph     the gateway, done with its zealot after warp gate research, turns into a warp gate
            on its own: the game must go on (SC2 5.0.17 gives that morph ability 4115, which
            burnysc2 7.3.0 does not know: the snapshot raised KeyError on it, 2026-11-23).
            `unknown_orders` lists every order id burnysc2 does not know, by unit type.

The synthetic human (scenarios/synthetic_human.py) gives the two human orders, as Steven would;
the scenario itself never orders our units. Each part reports PASS / FAIL with its numbers.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from sc2.position import Point2
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

IDLE_PROBES = 3
JOB_SLACK_S = 2.0
SUPPLY_WAIT_S = 60.0  # minerals for the pylon, walking, 18 s of building
CHRONO_SLACK_S = 2.5  # 1 s lease cooldown after auto_worker's lease, a step or two
TRACK_SLACK_S = 0.5  # the warping zealot shows the next step or two
MORPH_WAIT_S = 40.0  # the gateway's zealot (27 s, part of it boosted), then its 7 s morph
PART_WAIT_S = 25.0
ENERGY = 1  # debug_set_unit_value
TRAIN_PROBE = AbilityId.NEXUSTRAIN_PROBE
GATHER = AbilityId.HARVEST_GATHER_PROBE
BUILD_PYLON = AbilityId.PROTOSSBUILD_PYLON
BOOSTED = BuffId.CHRONOBOOSTENERGYCOST


def abilities(unit: Unit) -> list[int]:
    """The unit's order ids from its raw proto: burnysc2's `Unit.orders` raises KeyError on
    ids newer than its enum (a gateway's own morph into a warp gate is 4115 in SC2 5.0.17)."""
    return [o.ability_id for o in unit._proto.orders]


def boosted(unit: Unit) -> bool:
    return BOOSTED.value in unit._proto.buff_ids  # raw too: `Unit.buffs` has the same problem


def gathering(unit: Unit) -> bool:
    return abilities(unit)[:1] == [GATHER.value]


@dataclass
class Results:
    idle_spawn_time: float | None = None
    idle_jobs_after_s: dict[str, float] = field(default_factory=dict)
    idle_ok: bool = False
    pylon_placed_time: float | None = None
    pylon_finished_time: float | None = None
    pylons_at_once_max: int = 0
    builder: int | None = None
    builder_job_after_s: float | None = None  # after the pylon appeared
    supply_ok: bool = False
    probe_after_s: float | None = None
    probe_ok: bool = False
    chrono_nexus_after_s: float | None = None
    chrono_nexus_energy: list[float] = field(default_factory=list)  # before, after
    chrono_nexus_ok: bool = False
    chrono_gate_after_s: float | None = None
    chrono_gate_ok: bool = False
    warpgate_ready_seen_s: float | None = None  # the coach counted it ready (game time)
    warpgate_line_after_s: float | None = None
    warpgate_line: str | None = None
    warpgate_line_ok: bool = False
    warp_in_time: float | None = None
    warp_in: dict[str, Any] = field(default_factory=dict)  # spot, units ordered
    warpgate_cooldown_seen_after_s: float | None = None
    chrono_warpgate_after_s: float | None = None
    chrono_warpgate_ok: bool = False
    morph_after_s: float | None = None
    morph_ok: bool = False
    acquires: dict[str, int] = field(default_factory=dict)
    unknown_orders: dict[str, float] = field(default_factory=dict)  # "TYPE:ability" -> first seen
    action_errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class ProtossMacroScenario:
    def __init__(self, idle_s: float, probe_idle_s: float, coach_idle_s: float) -> None:
        self.idle_s = idle_s
        self.probe_idle_s = probe_idle_s
        self.coach_idle_s = coach_idle_s
        self.results = Results()
        self.phase = "idle"
        self.since = 0.0
        self.known: set[int] = set()
        self.idle_tags: list[int] = []
        self.finished = False
        self.human: SyntheticHuman | None = None
        self._probe_possible_since: float | None = None
        self._chrono_possible_since: float | None = None
        self._gate: int | None = None
        self._wg_tag: int | None = None
        self._pylon: Point2 | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        self.known = {u.tag for u in bot.workers}
        th = bot.townhalls.first
        spot = th.position.towards(bot.game_info.map_center, 4)
        await bot.client.debug_create_unit(
            [(UnitTypeId.PROBE, IDLE_PROBES, spot, player(bot.player_id))]
        )
        self.results.idle_spawn_time = round(bot.time, 2)
        bot.telemetry.emit("scenario_start", scenario="protoss_macro")

    # ------------------------------------------------------------ every step

    def _watch_common(self, bot: CopilotBot) -> None:
        """Pylon and probe timings, whatever the phase."""
        t, r = bot.time, self.results
        pylons = [u for u in bot.structures if u.type_id == UnitTypeId.PYLON]
        building = [p for p in pylons if p.build_progress < 1.0]
        if r.pylon_finished_time is None:
            r.pylons_at_once_max = max(r.pylons_at_once_max, len(building))
        if building and r.pylon_placed_time is None:
            r.pylon_placed_time = round(t, 2)
            self._pylon = building[0].position
        if r.pylon_placed_time is not None and r.pylon_finished_time is None and not building:
            r.pylon_finished_time = round(t, 2)
        if r.builder is None:
            for u in bot.workers:
                if abilities(u)[:1] == [BUILD_PYLON.value]:
                    r.builder = u.tag
        if r.builder_job_after_s is None and r.pylon_placed_time is not None and r.builder:
            builder = bot.workers.find_by_tag(r.builder)
            if builder is not None and gathering(builder):
                r.builder_job_after_s = round(t - r.pylon_placed_time, 2)
        if not bot.townhalls:
            return
        nexus = bot.townhalls.first
        busy = TRAIN_PROBE.value in abilities(nexus)
        if r.chrono_nexus_after_s is None:  # the first chrono may come in any phase
            if self._chrono_possible_since is None:
                if busy and nexus.energy >= 50 and not boosted(nexus):
                    self._chrono_possible_since = t
                    r.chrono_nexus_energy = [round(nexus.energy, 1)]
            elif boosted(nexus):
                r.chrono_nexus_after_s = round(t - self._chrono_possible_since, 2)
                r.chrono_nexus_energy.append(round(nexus.energy, 1))
                dropped = r.chrono_nexus_energy[0] - nexus.energy
                r.chrono_nexus_ok = r.chrono_nexus_after_s <= CHRONO_SLACK_S and 45 <= dropped <= 52
        if r.probe_after_s is None:
            if busy:
                if self._probe_possible_since is not None:
                    r.probe_after_s = round(t - self._probe_possible_since, 2)
                    r.probe_ok = r.probe_after_s <= self.probe_idle_s + JOB_SLACK_S
            elif not abilities(nexus) and bot.supply_left >= 1 and bot.minerals >= 50:
                if self._probe_possible_since is None:
                    self._probe_possible_since = t
            else:
                self._probe_possible_since = None

    def _diagnose(self, bot: CopilotBot) -> None:
        """Orders with ability ids burnysc2 does not know (its Unit.orders raises KeyError on
        them), and the game's action errors, by unit type: read from the raw protos."""
        known = bot.game_data.abilities
        r = self.results
        for u in bot.all_own_units:
            for o in u._proto.orders:
                if o.ability_id not in known:
                    key = f"{u.type_id.name}:{o.ability_id}"
                    if key not in r.unknown_orders:
                        r.unknown_orders[key] = round(bot.time, 2)
                        bot.telemetry.emit(
                            "unknown_order", unit=u.type_id.name, ability=o.ability_id
                        )
        for e in bot.state.action_errors:
            text = f"{bot.time:.2f} ability {e.ability_id} result {e.result}"
            r.action_errors.append(text)
            bot.telemetry.emit("action_error", text=text)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self._diagnose(bot)
        self._watch_common(bot)
        t, r = bot.time, self.results
        step = getattr(self, f"_phase_{self.phase}")
        await step(bot, t, r)

    # ------------------------------------------------------------ the parts

    async def _phase_idle(self, bot: CopilotBot, t: float, r: Results) -> None:
        if not self.idle_tags:
            self.idle_tags = [u.tag for u in bot.workers if u.tag not in self.known]
        for u in bot.workers:
            if u.tag in self.idle_tags and str(u.tag) not in r.idle_jobs_after_s and gathering(u):
                r.idle_jobs_after_s[str(u.tag)] = round(t - (r.idle_spawn_time or 0), 2)
        limit = self.idle_s + JOB_SLACK_S
        if len(r.idle_jobs_after_s) == IDLE_PROBES or t - (r.idle_spawn_time or 0) > limit + 2:
            r.idle_ok = len(r.idle_jobs_after_s) == IDLE_PROBES and all(
                s <= limit for s in r.idle_jobs_after_s.values()
            )
            self.phase, self.since = "supply", t

    async def _phase_supply(self, bot: CopilotBot, t: float, r: Results) -> None:
        if r.pylon_finished_time is not None or t - self.since > SUPPLY_WAIT_S:
            if r.pylon_finished_time is None:
                r.notes.append("no pylon finished in time")
            r.supply_ok = (
                r.pylon_finished_time is not None
                and r.pylons_at_once_max == 1
                and r.builder_job_after_s is not None
                and r.builder_job_after_s <= JOB_SLACK_S
            )
            self.phase, self.since = "chrono", t

    async def _phase_chrono(self, bot: CopilotBot, t: float, r: Results) -> None:
        """The nexus chrono is watched from the start (_watch_common): wait for it here."""
        if r.chrono_nexus_after_s is not None:
            await self._start_gateway(bot)
        elif t - self.since > PART_WAIT_S + 40:  # 50 energy takes about 63 s from empty
            r.notes.append("the nexus was not boosted")
            await self._start_gateway(bot)

    async def _start_gateway(self, bot: CopilotBot) -> None:
        near = self._pylon or bot.start_location
        await bot.client.debug_all_resources()
        spot = await bot.find_placement(UnitTypeId.GATEWAY, near=near, max_distance=6)
        if spot is None:
            self.results.notes.append("no gateway spot")
            self.phase, self.since = "end", bot.time
            return
        await bot.client.debug_create_unit([(UnitTypeId.GATEWAY, 1, spot, player(bot.player_id))])
        self.phase, self.since = "gateway_wait", bot.time

    async def _phase_gateway_wait(self, bot: CopilotBot, t: float, r: Results) -> None:
        gates = [u for u in bot.structures if u.type_id == UnitTypeId.GATEWAY]
        if gates:
            gate = gates[0]
            self._gate = gate.tag
            assert self.human is not None
            await self.human.order([gate.tag], AbilityId.GATEWAYTRAIN_ZEALOT)
            await bot.client.debug_set_unit_value([bot.townhalls.first.tag], ENERGY, 150)
            self.phase, self.since = "gateway", t
        elif t - self.since > 5.0:
            r.notes.append("the gateway did not appear")
            self.phase, self.since = "end", t

    async def _phase_gateway(self, bot: CopilotBot, t: float, r: Results) -> None:
        gate = bot.structures.find_by_tag(self._gate) if self._gate else None
        if gate is not None and boosted(gate):
            r.chrono_gate_after_s = round(t - self.since, 2)
            r.chrono_gate_ok = r.chrono_gate_after_s <= CHRONO_SLACK_S + 0.5  # the order shows
            await self._start_warpgate(bot)
        elif t - self.since > PART_WAIT_S:
            r.notes.append("the gateway was not boosted")
            await self._start_warpgate(bot)

    async def _start_warpgate(self, bot: CopilotBot) -> None:
        await bot.client.debug_upgrade()  # warp gate research (and the rest) for the gate
        near = self._pylon or bot.start_location
        spot = await bot.find_placement(UnitTypeId.GATEWAY, near=near, max_distance=6)
        if spot is None:
            self.results.notes.append("no warp gate spot")
            self.phase, self.since = "end", bot.time
            return
        await bot.client.debug_create_unit([(UnitTypeId.WARPGATE, 1, spot, player(bot.player_id))])
        self.phase, self.since = "warpgate_ready", bot.time

    async def _phase_warpgate_ready(self, bot: CopilotBot, t: float, r: Results) -> None:
        coach = bot.copilot.coach
        warps = getattr(coach, "warps", None)
        gates = [u for u in bot.structures if u.type_id == UnitTypeId.WARPGATE and u.is_ready]
        if gates and self._wg_tag is None:
            self._wg_tag = gates[0].tag
        tag = self._wg_tag
        unseen = r.warpgate_ready_seen_s is None
        if tag is not None and warps is not None and unseen and warps.is_ready(tag):
            r.warpgate_ready_seen_s = round(t, 2)
        line = coach.make_line or ""
        if r.warpgate_ready_seen_s is not None and "Warp Gate" in line:
            r.warpgate_line = line
            r.warpgate_line_after_s = round(t - r.warpgate_ready_seen_s, 2)
            r.warpgate_line_ok = r.warpgate_line_after_s <= self.coach_idle_s + JOB_SLACK_S
            await self._warp_in(bot)
        elif t - self.since > PART_WAIT_S:
            r.notes.append("no warp gate line on screen" if tag else "no warp gate")
            await self._warp_in(bot)

    async def _warp_in(self, bot: CopilotBot) -> None:
        r = self.results
        if self._wg_tag is None or self._pylon is None:
            self.phase, self.since = "end", bot.time
            return
        spot = await self._warp_spot(bot, self._pylon)
        if spot is None:
            r.notes.append("no warp-in spot in the pylon's power field")
            self.phase, self.since = "end", bot.time
            return
        await bot.client.debug_set_unit_value([bot.townhalls.first.tag], ENERGY, 200)
        assert self.human is not None
        ordered = await self.human.order([self._wg_tag], AbilityId.WARPGATETRAIN_ZEALOT, spot)
        r.warp_in_time = round(bot.time, 2)
        r.warp_in = {"spot": (round(spot.x, 1), round(spot.y, 1)), "ordered": ordered}
        self.phase, self.since = "warpgate", bot.time

    @staticmethod
    async def _warp_spot(bot: CopilotBot, pylon: Point2) -> Point2 | None:
        """Open, pathable ground inside the pylon's power field (burnysc2's psionic matrix),
        on rings around it, checked with the game's placement query for the warp-in."""
        from sc2.position import Point2 as P

        for radius in (3.0, 4.0, 5.0):
            for i in range(16):
                a = 2 * math.pi * i / 16
                p = P((pylon.x + radius * math.cos(a), pylon.y + radius * math.sin(a)))
                if not (bot.in_map_bounds(p) and bot.in_pathing_grid(p)):
                    continue
                if not bot.state.psionic_matrix.covers(p):
                    continue
                if await bot.can_place_single(AbilityId.WARPGATETRAIN_ZEALOT, p):
                    return p
        return None

    async def _phase_warpgate(self, bot: CopilotBot, t: float, r: Results) -> None:
        chrono = bot.copilot.behaviors.get("auto_chrono")
        warps = getattr(chrono, "warps", None)
        tag = self._wg_tag
        unseen = r.warpgate_cooldown_seen_after_s is None
        if warps is not None and tag is not None and unseen and warps.all_cooling():
            r.warpgate_cooldown_seen_after_s = round(t - self.since, 2)
        gate = bot.structures.find_by_tag(tag) if tag else None
        if gate is not None and boosted(gate):
            r.chrono_warpgate_after_s = round(t - self.since, 2)
            seen = r.warpgate_cooldown_seen_after_s
            r.chrono_warpgate_ok = (
                seen is not None
                and seen <= TRACK_SLACK_S
                and r.chrono_warpgate_after_s <= seen + CHRONO_SLACK_S
            )
            self.phase, self.since = "morph", t
        elif t - self.since > PART_WAIT_S:
            r.notes.append("the warp gate was not boosted")
            self.phase, self.since = "morph", t

    async def _phase_morph(self, bot: CopilotBot, t: float, r: Results) -> None:
        """The game goes on through the gateway's own morph into a warp gate (ability 4115)."""
        gate = bot.structures.find_by_tag(self._gate) if self._gate else None
        if gate is not None and gate.type_id == UnitTypeId.WARPGATE and gate.is_ready:
            r.morph_after_s = round(t - self.since, 2)
            r.morph_ok = True
            self.phase, self.since = "end", t
        elif gate is None or t - self.since > MORPH_WAIT_S:
            r.notes.append("the gateway did not turn into a warp gate")
            self.phase, self.since = "end", t

    async def _phase_end(self, bot: CopilotBot, t: float, r: Results) -> None:
        stats = bot.copilot.stats
        r.acquires = {k: stats.acquires[k] for k in sorted(stats.acquires)}
        self.finished = True
        bot.telemetry.emit("protoss_macro_results", **asdict(r))
        await bot.client.leave()

    def report(self) -> dict[str, Any]:
        r = self.results
        parts = (
            r.idle_ok,
            r.supply_ok,
            r.probe_ok,
            r.chrono_nexus_ok,
            r.chrono_gate_ok,
            r.warpgate_line_ok,
            r.chrono_warpgate_ok,
            r.morph_ok,
        )
        verdict = "PASS" if all(parts) and self.finished else "FAIL"
        return {"scenario": "protoss_macro", "verdict": verdict, **asdict(r)}


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    cfg = with_overrides(
        cfg,
        {"game": {"race": "protoss", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}},
    )
    played = cfg.for_race()
    scenario = ProtossMacroScenario(
        played.macro.idle_worker.idle_s,
        played.macro.auto_worker.idle_s,
        played.coach.idle_production.idle_s,
    )
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-protoss_macro",
        scenario=scenario,
        game_time_limit=300,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[protoss_macro] result")
    for key, value in results.items():
        if key not in ("scenario",):
            print(f"  {key}: {value}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
