"""terran_repair: SCVs by the health missing, and no repair for a Battlecruiser in the middle of
its Tactical Jump (Steven, 2026-12-13, "照建议改"; deviations 250-252). Plays Terran on Simple64
at the usual start (the SCVs mine), unattended, without realtime; about a minute of wall time.

His game (runs/20261210-134803): a BC at 27% took 31 s to reach 74% with one SCV, and
auto_repair sent miners at BCs in the middle of their jump home: the game refused the repair
(NotSupported) 12 times. Three trials, a fresh Battlecruiser each (debug), money by debug:

  facts  (auto_repair off) rule 3: the game data's build time of a BC, and whether the game
         lists Tactical Jump (EFFECT_TACTICALJUMP, 2358) for a fresh BC, no research. The BC, at
         FACTS_HP far from home (more than home_radius from the command center), is jumped home
         by the synthetic human, as Steven did; from that order on, every PROBE_EVERY_S, the
         synthetic human orders one miner to repair it and notes the game's answer, until it is
         taken after the jump order went. Each step: the BC's first order and how far it is from
         where it lands (the jump's timeline). Then that one SCV's repair rate over RATE_S from
         the first rise in life, and what it cost: the minerals collected less the bank's
         change, the gas the bank's change (no refinery)
  fast   (on) a BC at FAST_HP next to home: auto_repair must send repairers_max SCVs (4) and
         have it at repaired_above within FAST_MAX_S; the time is the report's
  jump   (on) a BC at JUMP_HP far from home: no repair there for QUIET_S (no miner leaves home,
         no escort near); then the synthetic human jumps it home. No repair (an assignment or
         an SCV's order on it) while its order is the jump; after the order went, a repair
         lease within START_MAX_S and the BC at repaired_above within REPAIR_MAX_S
Checks: listed, one_scv_rate (one SCV repairs a whole BC in its build time, within RATE_SLACK),
refused_while_jumping (the game refused a probe during the jump), order_covers_refusals (no
probe refused after the jump order went: what auto_repair looks at covers the refusals), crew,
fast, quiet_far, no_repair_jumping, repaired_after_landing, no_refusal (none of auto_repair's
commands refused by the game, the whole game).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import AutoRepairConfig, Config
from copilot.unit_forms import base_form
from scenarios.common import available, refusals, spawn
from scenarios.terran_rig import TerranSpec
from scenarios.trials import Trial, TrialRig, failed, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SKILL = "auto_repair"
BC = UnitTypeId.BATTLECRUISER
JUMP = AbilityId.EFFECT_TACTICALJUMP  # 2358
REPAIR = AbilityId.EFFECT_REPAIR_SCV  # 316
LIFE = 2  # debug_set_unit_value: life
FACTS, FAST, JUMPS = "facts", "fast", "jump"
FACTS_HP, FAST_HP, JUMP_HP = 0.5, 0.25, 0.3
HOME_GAP = 8.0  # where a BC lands or is put: this far from the command center, to the middle
FAR_MIN = 8.0  # far from home: at least home_radius + this from the command center
PROBE_EVERY_S = 0.25
RATE_S = 10.0
RATE_SLACK = 0.15  # one SCV: a whole BC in its build time, within 15%
JUMP_MAX_S = 12.0  # the jump order gone within this of it
FACTS_MAX_S = 45.0
FAST_MAX_S = 25.0  # "about 15 s": the walk, then 0.75 x 64 s / 4 = 12 s of repair
QUIET_S = 2.0
START_MAX_S = 2.0
REPAIR_MAX_S = 30.0
SAMPLE_S = 0.25  # the jump's timeline: one sample this often
# the build times noted in the report (the copilot's GameFacts: game seconds), forms with them
NOTED = (
    "BATTLECRUISER",
    "SIEGETANK",
    "SIEGETANKSIEGED",
    "THOR",
    "THORAP",
    "HELLION",
    "HELLIONTANK",
    "VIKINGFIGHTER",
    "VIKINGASSAULT",
    "LIBERATOR",
    "LIBERATORAG",
    "WIDOWMINE",
    "WIDOWMINEBURROWED",
    "CYCLONE",
    "MEDIVAC",
    "RAVEN",
    "BANSHEE",
    "COMMANDCENTER",
    "ORBITALCOMMAND",
    "PLANETARYFORTRESS",
)


@dataclass
class RepairTrial(Trial):
    bc: int = 0
    damaged_at: float | None = None  # run time: the BC first seen at its trial's life
    jump_at: float | None = None  # run time: the synthetic human's jump order
    order_gone_s: float | None = None  # after jump_at: the BC's first order no longer the jump
    home_s: float | None = None  # after jump_at: the BC within 2 of where it lands
    timeline: list[str] = field(default_factory=list)  # "t distance first-order"
    probes: list[str] = field(default_factory=list)  # facts: "t result"
    first_lease_s: float | None = None  # after damaged_at (fast) or order_gone_s (jump)
    rise_s: float | None = None  # the same: the BC's life first rose
    repaired_s: float | None = None  # the same: at repaired_above
    crew_max: int = 0  # SCVs with a repair order on the BC at once (most)
    assigned_max: int = 0  # auto_repair's repair assignments on it at once (most)
    quiet_far: int = 0  # jump: steps with a repair on it while it waited far from home
    while_jumping: int = 0  # jump: steps with a repair on it while its order was the jump
    rate: float | None = None  # facts: life a second, one SCV
    window: dict[str, float] = field(default_factory=dict)  # facts: the rate window's numbers


@dataclass
class Results:
    build_time_s: float | None = None  # the game data's: cost.time / 22.4
    life_max: float | None = None
    cost: list[int] = field(default_factory=list)  # minerals, gas
    listed: bool | None = None  # Tactical Jump listed for a fresh BC
    times: dict[str, float | None] = field(default_factory=dict)  # the copilot's GameFacts
    one_scv_rate: float | None = None  # life a second
    full_s: float | None = None  # life_max / rate: a whole BC by one SCV
    cost_share: list[float] = field(default_factory=list)  # a whole repair: share of the cost
    refused_s: list[float] = field(default_factory=list)  # facts: first and last refused probe
    accepted_s: float | None = None  # facts: the first probe taken after the refusals
    order_s: float | None = None  # facts: the jump order on this long
    home_s: float | None = None  # facts: the BC at its landing spot this long after the order
    fast_s: float | None = None  # fast: damaged to repaired_above
    fast_crew: int = 0
    jump_start_s: float | None = None  # jump: the first repair lease after the order went
    jump_repaired_s: float | None = None
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def first_order(unit: Unit) -> int:
    """The unit's first order's exact ability id (raw: burnysc2's names fail on newer ids)."""
    orders = unit._proto.orders
    return int(orders[0].ability_id) if orders else 0


def repairs_on(bot: CopilotBot, tag: int) -> int:
    """Our SCVs whose first order is a repair of `tag`."""
    n = 0
    for u in bot.workers:
        orders = u._proto.orders
        if orders and orders[0].ability_id == REPAIR.value and orders[0].target_unit_tag == tag:
            n += 1
    return n


class RepairSpec(TerranSpec):
    name = "terran_repair"
    behavior = SKILL
    trial_type = RepairTrial
    duration_s = None  # done() ends each run
    arena = None  # the usual start: miners at home are the repairers
    needs_start = True
    # nothing else moves the BCs (a hurt one would pull back or join a fight)
    micro_off = ("auto_join", "march", "kite", "low_hp_retreat", "support_safety")

    def __init__(self, cfg: AutoRepairConfig) -> None:
        self.repair = cfg
        self.plan = [(False, FACTS), (True, FAST), (True, JUMPS)]
        self.r = Results()
        self.home: Point2 | None = None
        self.far: Point2 | None = None
        self.probe: int | None = None  # facts: the miner the synthetic human sends
        self._probed_at = -10.0
        self._probe_done = False
        self._sampled_at = -10.0
        self._window: tuple[float, float, int, int, int] | None = None  # t, life, m, gas, mined
        self._lowest = 0.0

    def game_limit_s(self) -> int:
        return int(30 + FACTS_MAX_S + FAST_MAX_S + QUIET_S + JUMP_MAX_S + REPAIR_MAX_S + 20)

    # ------------------------------------------------------------ setup

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        if bot.time < 2.0 or not bot.townhalls:
            return False
        if self.home is None:
            cc = bot.townhalls.first.position
            self.home = cc.towards(bot.game_info.map_center, HOME_GAP)
            self.far = self._far_spot(bot, cc)
            await bot.client.debug_all_resources()  # repairing a BC costs gas
            self._facts(bot)
            return False
        return bot.minerals >= 1000 and bot.vespene >= 1000

    def _far_spot(self, bot: CopilotBot, cc: Point2) -> Point2:
        """A spot home_radius + FAR_MIN (to + 6) from the command center, the farthest such
        from the enemy's start (nothing of theirs comes near)."""
        area = bot.game_info.playable_area
        enemy = bot.enemy_start_locations[0]
        low = self.repair.home_radius + FAR_MIN
        best: tuple[float, Point2] | None = None
        for x in range(int(area.x) + 3, int(area.right) - 3, 2):
            for y in range(int(area.y) + 3, int(area.top) - 3, 2):
                p = Point2((x, y))
                if low <= p.distance_to(cc) <= low + 6.0:
                    score = p.distance_to(enemy)
                    if best is None or score > best[0]:
                        best = (score, p)
        return best[1] if best is not None else cc.towards(bot.game_info.map_center, low + 2.0)

    def _facts(self, bot: CopilotBot) -> None:
        r = self.r
        data = bot.game_data.units.get(BC.value)
        if data is not None:
            r.build_time_s = round(data.cost.time / 22.4, 2) if data.cost.time else None
            r.cost = [data.cost.minerals, data.cost.vespene]
        times = bot.copilot.facts.times
        r.times = {n: (round(times[n], 2) if n in times else None) for n in NOTED}
        r.times |= {
            f"{n}>{base_form(n)}": round(times[base_form(n)], 2)
            for n in NOTED
            if base_form(n) != n and base_form(n) in times
        }

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert self.home is not None and self.far is not None
        self._probed_at, self._sampled_at, self._probe_done = -10.0, -10.0, False
        self._window = None
        home = self.home
        await spawn(bot, BC, home if trial.kind == FAST else self.far)
        if trial.kind == FACTS:
            miners = [w for w in bot.workers if w.is_gathering] or list(bot.workers)
            self.probe = min(miners, key=lambda w: w.distance_to(home)).tag

    def _bc(self, rig: TrialRig, bot: CopilotBot, trial: RepairTrial) -> Unit | None:
        if trial.bc:
            return bot.units.find_by_tag(trial.bc)
        found = rig.own_new(bot, BC)
        if found:
            trial.bc = found[0].tag
            trial.own = [trial.bc]
            return found[0]
        return None

    # ------------------------------------------------------------ the run

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, RepairTrial)
        if t < 0:
            return
        bc = self._bc(rig, bot, trial)
        if bc is None:
            if t > 5.0:
                rig.abort(trial, "no Battlecruiser")
            return
        if trial.damaged_at is None:
            hp = {FACTS: FACTS_HP, FAST: FAST_HP, JUMPS: JUMP_HP}[trial.kind]
            if bc.health <= hp * bc.health_max + 1.0:
                trial.damaged_at, self._lowest = t, bc.health
                self.r.life_max = bc.health_max
            elif bc.health >= bc.health_max - 1.0:
                await bot.client.debug_set_unit_value([bc.tag], LIFE, hp * bc.health_max)
            return
        self._sample(bot, trial, bc, t)
        if trial.kind == FACTS:
            await self._act_facts(rig, bot, trial, bc, t)
        elif trial.kind == FAST:
            self._act_fast(bot, trial, bc, t)
        else:
            await self._act_jump(rig, bot, trial, bc, t)

    def _assigned(self, bot: CopilotBot, tag: int) -> int:
        """auto_repair's repair assignments on `tag` (leased, or asked for this step)."""
        behavior = bot.copilot.behaviors[SKILL]
        given = {**getattr(behavior, "_planned", {}), **getattr(behavior, "repairing", {})}
        return sum(1 for target in given.values() if target == tag)

    def _sample(self, bot: CopilotBot, trial: RepairTrial, bc: Unit, t: float) -> None:
        """The jump's timeline, and when the order went and the BC was home."""
        if trial.jump_at is None or self.home is None:
            return
        since = t - trial.jump_at
        order = first_order(bc)
        away = bc.position.distance_to(self.home)
        if trial.order_gone_s is None and order != JUMP.value and since > 0:
            trial.order_gone_s = round(since, 2)
        if trial.home_s is None and away <= 2.0:
            trial.home_s = round(since, 2)
        if t - self._sampled_at >= SAMPLE_S and since <= JUMP_MAX_S:
            self._sampled_at = t
            trial.timeline.append(f"{since:.2f} {away:.1f} {order}")

    async def _act_facts(
        self, rig: TrialRig, bot: CopilotBot, trial: RepairTrial, bc: Unit, t: float
    ) -> None:
        assert rig.human is not None and self.home is not None and self.probe is not None
        if trial.jump_at is None:
            found = await available(bot, [bc.tag])
            self.r.listed = JUMP.value in found.get(bc.tag, [])
            await rig.human.order([bc.tag], JUMP, self.home)
            trial.notes.append(f"jump order: {rig.human.last_result}")
            trial.jump_at = t
            return
        since = t - trial.jump_at
        if not self._probe_done and t - self._probed_at >= PROBE_EVERY_S:
            self._probed_at = t
            await rig.human.order([self.probe], REPAIR, bc.tag)
            answer = rig.human.last_result[0] if rig.human.last_result else "?"
            trial.probes.append(f"{since:.2f} {answer}")
            gone = trial.order_gone_s is not None
            self._probe_done = (answer == "Success" and gone) or since > JUMP_MAX_S + 3.0
        self._lowest = min(self._lowest, bc.health)
        if trial.rise_s is None and bc.health > self._lowest + 0.5:
            trial.rise_s = round(t - trial.damaged_at, 2) if trial.damaged_at is not None else None
            self._window = (
                bot.time,
                bc.health,
                bot.minerals,
                bot.vespene,
                int(bot.state.score.collected_minerals),
            )
        if self._window is not None:
            trial.crew_max = max(trial.crew_max, repairs_on(bot, bc.tag))
            t0, life0, m0, g0, mined0 = self._window
            if bot.time - t0 >= RATE_S and trial.rate is None:
                span = bot.time - t0
                mined = int(bot.state.score.collected_minerals) - mined0
                trial.rate = round((bc.health - life0) / span, 3)
                trial.window = {
                    "s": round(span, 2),
                    "life": round(bc.health - life0, 1),
                    "minerals": float(mined - (bot.minerals - m0)),
                    "gas": float(g0 - bot.vespene),
                }

    def _act_fast(self, bot: CopilotBot, trial: RepairTrial, bc: Unit, t: float) -> None:
        assert trial.damaged_at is not None
        self._watch(bot, trial, bc, t - trial.damaged_at)

    def _watch(self, bot: CopilotBot, trial: RepairTrial, bc: Unit, since: float) -> None:
        """The repair from `since` 0: the crew, the first lease, the rise, the end."""
        trial.crew_max = max(trial.crew_max, repairs_on(bot, bc.tag))
        assigned = self._assigned(bot, bc.tag)
        trial.assigned_max = max(trial.assigned_max, assigned)
        if trial.first_lease_s is None and assigned:
            trial.first_lease_s = round(since, 2)
        self._lowest = min(self._lowest, bc.health)
        if trial.rise_s is None and bc.health > self._lowest + 0.5:
            trial.rise_s = round(since, 2)
        if trial.repaired_s is None and bc.health_percentage >= self.repair.repaired_above:
            trial.repaired_s = round(since, 2)

    async def _act_jump(
        self, rig: TrialRig, bot: CopilotBot, trial: RepairTrial, bc: Unit, t: float
    ) -> None:
        assert rig.human is not None and self.home is not None and trial.damaged_at is not None
        on_it = self._assigned(bot, bc.tag) + repairs_on(bot, bc.tag)
        if trial.jump_at is None:
            if on_it:
                trial.quiet_far += 1
            if t - trial.damaged_at >= QUIET_S:
                await rig.human.order([bc.tag], JUMP, self.home)
                trial.notes.append(f"jump order: {rig.human.last_result}")
                trial.jump_at = t
            return
        if trial.order_gone_s is None:
            if on_it:
                trial.while_jumping += 1
            self._lowest = bc.health
            return
        self._watch(bot, trial, bc, t - trial.jump_at - trial.order_gone_s)

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, RepairTrial)
        if trial.kind == FACTS:
            return trial.rate is not None or t > FACTS_MAX_S
        if trial.kind == FAST:
            return trial.repaired_s is not None or (
                trial.damaged_at is not None and t - trial.damaged_at > FAST_MAX_S
            )
        if trial.jump_at is None:
            return t > QUIET_S + 10.0
        if trial.order_gone_s is None:
            return t - trial.jump_at > JUMP_MAX_S
        return trial.repaired_s is not None or t - trial.jump_at > JUMP_MAX_S + REPAIR_MAX_S

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await rig.kill_new(bot)  # the BC: SCVs on it go back to mining (restore prior)
        if trial.kind == FACTS and self.probe is not None and rig.human is not None:
            mineral = bot.mineral_field.closest_to(bot.townhalls.first)
            await rig.human.right_click([self.probe], mineral.tag)  # idle, it would autocast

    # ------------------------------------------------------------ the end

    def _trial(self, rig: TrialRig, kind: str) -> RepairTrial | None:
        found = [t for t in rig.of(None, kind) if isinstance(t, RepairTrial)]
        return found[0] if found else None

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        r = self.r
        r.refusals = refusals(bot, SKILL)
        facts, fast, jump = (self._trial(rig, k) for k in (FACTS, FAST, JUMPS))
        if facts is not None:
            self._facts_numbers(facts)
        if fast is not None:
            r.fast_s, r.fast_crew = fast.repaired_s, fast.crew_max
        if jump is not None:
            r.jump_start_s, r.jump_repaired_s = jump.first_lease_s, jump.repaired_s
        build = r.build_time_s
        wanted = self.repair.repairers_max
        r.checks = {
            "listed": bool(r.listed),
            "one_scv_rate": r.full_s is not None
            and build is not None
            and abs(r.full_s - build) <= RATE_SLACK * build,
            "refused_while_jumping": bool(r.refused_s),
            "order_covers_refusals": facts is not None
            and facts.order_gone_s is not None
            and all(s <= facts.order_gone_s for s in r.refused_s),
            "crew": fast is not None and fast.assigned_max == wanted and fast.crew_max == wanted,
            "fast": r.fast_s is not None and r.fast_s <= FAST_MAX_S,
            "quiet_far": jump is not None and jump.quiet_far == 0,
            "no_repair_jumping": jump is not None
            and jump.order_gone_s is not None
            and jump.while_jumping == 0,
            "repaired_after_landing": r.jump_start_s is not None
            and r.jump_start_s <= START_MAX_S
            and r.jump_repaired_s is not None,
            "no_refusal": not r.refusals,
        }
        trials = [asdict(t) for t in rig.trials]
        bot.telemetry.emit("terran_repair_results", **asdict(r), trials=trials)

    def _facts_numbers(self, facts: RepairTrial) -> None:
        r = self.r
        r.order_s, r.home_s = facts.order_gone_s, facts.home_s
        refused = [float(p.split()[0]) for p in facts.probes if not p.endswith("Success")]
        if refused:
            r.refused_s = [min(refused), max(refused)]
            after = [
                float(p.split()[0])
                for p in facts.probes
                if p.endswith("Success") and float(p.split()[0]) > max(refused)
            ]
            r.accepted_s = after[0] if after else None
        if facts.rate and r.life_max:
            r.one_scv_rate = facts.rate
            r.full_s = round(r.life_max / facts.rate, 1)
            life = facts.window.get("life", 0.0)
            if life > 0 and len(r.cost) == 2:
                share = life / r.life_max
                r.cost_share = [
                    round(facts.window["minerals"] / (share * r.cost[0]), 3) if r.cost[0] else 0,
                    round(facts.window["gas"] / (share * r.cost[1]), 3) if r.cost[1] else 0,
                ]
        if facts.crew_max != 1:
            r.notes.append(f"the rate window had {facts.crew_max} SCVs on the BC, not 1")

    def verdict(self, rig: TrialRig) -> list[str]:
        return failed(self.r.checks)

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return asdict(self.r)


def spec(cfg: Config, **_: object) -> RepairSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return RepairSpec(cfg.macro.auto_repair)


def run(cfg: Config, **_: object) -> int:
    return run_trials(cfg, spec(cfg))
