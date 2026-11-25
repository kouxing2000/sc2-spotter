"""cocontrol: the take-back drills, unattended, with the synthetic human (deviation 72; Steven
away for the night, 2026-11-22: scripted instead of 【需人工】, his own drill still in the morning).

The lease is auto_repair's repair lease: the scenario sets the command center to half health and
the copilot pulls a mining SCV to repair it (a lease of up to repair_max_s, 30 s). While that
lease runs, the synthetic human (scenarios/synthetic_human.py) does one thing per trial:

  single    right-clicks the repairing SCV onto a mineral field. The lease must end at once (a
            human_override within RELEASE_STEPS steps of the order), the SCV must stay in
            HUMAN_COOLDOWN for lease.human_cooldown_s (3 s), and nothing may lease it before.
  group     moves the repairing SCV and two miners at once (>= lease.group_order_min_units, 3).
            The lease must stay (group_orders_kept +1, no override) and the bot re-send its
            repair (group_order_reasserts +1). The scenario then heals the CC; the lease ends
            done and must restore the group order: the SCV heads for the human's point.
  select    selection only (UI): select army, recall group 2 (auto_group's), select idle workers.
            The lease must stay; no override, no group order.
  unleased  moves a miner nobody leases. No lease may change, and that SCV must not be leased
            for idle_worker's min_human_quiet_ms (5 s; rule 4).

Each trial reports the counters the banelings drill prints (human overrides, group orders kept)
plus group re-sends and superseded human commands, as deltas over the trial.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.lease.models import TagState
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

TASKS = ("single", "group", "select", "unleased")
LIFE = 2  # debug_set_unit_value
DAMAGE_FRACTION = 0.5
LEASE_WAIT_S = 10.0  # for the repair lease to start
ACT_AFTER_S = 0.5  # let the SCV get going before the human acts
RELEASE_STEPS = 3  # the order's echo comes back the next step; a little slack
CHECK_S = {"single": 4.0, "group": 2.0, "select": 1.5, "unleased": 5.5}
RESTORE_WAIT_S = 2.5  # group: after the lease ends, the SCV heads for the human's point
END_WAIT_S = 5.0  # after healing: the repair leases end
SETTLE_S = 3.5  # cooldowns clear before the next trial
POINT_OFFSET = 7.0
COOLDOWN_SLACK_S = 0.3


@dataclass
class Trial:
    index: int
    task: str
    ok: bool = False
    scv: int | None = None  # the repairing SCV
    others: list[int] = field(default_factory=list)  # the other SCVs the human ordered
    order_loop: int | None = None
    checks: dict[str, bool] = field(default_factory=dict)
    values: dict[str, Any] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)  # deltas over the trial
    notes: list[str] = field(default_factory=list)


class CoControlScenario:
    def __init__(self, cycles: int) -> None:
        self.plan = [TASKS[i % len(TASKS)] for i in range(cycles * len(TASKS))]
        self.trials: list[Trial] = []
        self.phase = "start"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.point = Point2((0, 0))
        self._base: dict[str, int] = {}
        self._steps_since_order = 0
        self._release_loop: int | None = None
        self._leased_again_early = False
        self._cooldown_end_loop: int | None = None
        self._lease_start: int | None = None
        self._lease_end_time: float | None = None

    # ------------------------------------------------------------ helpers

    @staticmethod
    def counters(bot: CopilotBot) -> dict[str, int]:
        stats = bot.copilot.stats
        return {
            "human_overrides": stats.releases["auto_repair"]["human_override"],
            "group_orders_kept": stats.group_orders_kept,
            "group_order_reasserts": stats.group_order_reasserts,
            "superseded": stats.superseded,
        }

    @staticmethod
    def repair_lease(bot: CopilotBot) -> int | None:
        """The SCV holding auto_repair's repair lease (not one of its one-step autocast leases)."""
        repairing = getattr(bot.copilot.behaviors.get("auto_repair"), "repairing", {})
        for tag, lease in bot.copilot.manager.leases.items():
            if lease.behavior == "auto_repair" and tag in repairing:
                return tag
        return None

    @staticmethod
    def miners(bot: CopilotBot, exclude: set[int]) -> list[int]:
        leased = set(bot.copilot.manager.leases)
        gather = AbilityId.HARVEST_GATHER_SCV
        out = [
            w.tag
            for w in bot.workers
            if w.tag not in exclude
            and w.tag not in leased
            and w.orders
            and w.orders[0].ability.exact_id == gather
        ]
        return sorted(out)

    async def heal(self, bot: CopilotBot) -> None:
        if bot.townhalls:
            cc = bot.townhalls.first
            await bot.client.debug_set_unit_value([cc.tag], LIFE, cc.health_max)

    # ------------------------------------------------------------ the game

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        start = bot.start_location
        self.point = start.towards(bot.game_info.map_center, POINT_OFFSET)
        near = start.towards(bot.game_info.map_center, 4)
        await bot.client.debug_create_unit([(UnitTypeId.MARINE, 3, near, player(bot.player_id))])
        bot.telemetry.emit("scenario_start", scenario="cocontrol", tasks=self.plan)
        self.since = bot.time

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "start":
            if t - self.since >= 2.0:  # the copilot has seen the game for a moment
                await self._next_trial(bot)
            return
        trial = self.trials[-1]
        if self.phase == "wait_lease":
            tag = self.repair_lease(bot)
            if tag is not None:
                trial.scv = tag
                self._lease_start = bot.copilot.manager.leases[tag].start_loop
                self.phase, self.since = "act", t
            elif t - self.since > LEASE_WAIT_S:
                trial.notes.append("no repair lease started")
                await self._end_trial(bot, trial)
            return
        if self.phase == "act":
            if t - self.since >= ACT_AFTER_S:
                await self._act(bot, trial)
            return
        if self.phase == "check":
            self._watch(bot, trial)
            if t - self.since >= CHECK_S[trial.task]:
                await self._check(bot, trial)
            return
        if self.phase == "restore":  # group: the lease ends after the heal, then the order
            await self._watch_restore(bot, trial)
            return
        if self.phase == "end":
            if self.repair_lease(bot) is None or t - self.since > END_WAIT_S:
                self.phase, self.since = "settle", t
            return
        if self.phase == "settle" and t - self.since >= SETTLE_S:
            await self._next_trial(bot)

    async def _next_trial(self, bot: CopilotBot) -> None:
        if len(self.trials) >= len(self.plan):
            self.finished = True
            await bot.client.leave()
            return
        trial = Trial(len(self.trials) + 1, self.plan[len(self.trials)])
        self.trials.append(trial)
        self._base = self.counters(bot)
        self._release_loop = self._cooldown_end_loop = None
        self._leased_again_early = False
        self._lease_end_time = None
        self._steps_since_order = 0
        cc = bot.townhalls.first
        await bot.client.debug_set_unit_value([cc.tag], LIFE, cc.health_max * DAMAGE_FRACTION)
        self.phase, self.since = "wait_lease", bot.time
        print(f"[cocontrol] trial {trial.index}: {trial.task}", flush=True)

    async def _act(self, bot: CopilotBot, trial: Trial) -> None:
        human = self.human
        assert human is not None
        scv = trial.scv
        if scv is None or self.repair_lease(bot) != scv:
            trial.notes.append("the repair lease ended before the human acted")
            await self._end_trial(bot, trial)
            return
        trial.order_loop = bot.state.game_loop
        if trial.task == "single":
            mineral = bot.mineral_field.closest_to(bot.townhalls.first)
            await human.right_click([scv], mineral.tag)
        elif trial.task == "group":
            trial.others = self.miners(bot, {scv})[:2]
            await human.move([scv, *trial.others], self.point)
        elif trial.task == "select":
            await human.select_army()
            await human.recall_group(bot.cfg.auto_group.group)
            await human.select_idle_worker()
        else:  # unleased
            trial.others = self.miners(bot, {scv})[:1]
            far = bot.start_location.towards(bot.game_info.map_center, -POINT_OFFSET)
            await human.move(trial.others, far)
        self.phase, self.since = "check", bot.time

    def _watch(self, bot: CopilotBot, trial: Trial) -> None:
        """Every step of the check: when the lease went, cooldown, leases it should not get."""
        manager, loop = bot.copilot.manager, bot.state.game_loop
        self._steps_since_order += 1
        scv = trial.scv
        if scv is None:
            return
        if self._release_loop is None and scv not in manager.leases:
            self._release_loop = loop
            trial.values["release_steps"] = self._steps_since_order
        if trial.task == "single" and self._release_loop is not None:
            cooling = manager.state(scv, loop) is TagState.HUMAN_COOLDOWN
            if cooling and scv in manager.leases:
                self._leased_again_early = True
            if not cooling and self._cooldown_end_loop is None:
                self._cooldown_end_loop = loop
        if trial.task == "unleased" and any(t in manager.leases for t in trial.others):
            trial.values["other_leased"] = True

    async def _check(self, bot: CopilotBot, trial: Trial) -> None:
        delta = {k: v - self._base[k] for k, v in self.counters(bot).items()}
        trial.counters = delta
        manager, cfg = bot.copilot.manager, bot.copilot.cfg
        still = trial.scv is not None and trial.scv in manager.leases
        c = trial.checks
        if trial.task == "single":
            steps = trial.values.get("release_steps")
            c["released_at_once"] = steps is not None and steps <= RELEASE_STEPS
            c["one_override"] = delta["human_overrides"] == 1
            if self._release_loop is not None and self._cooldown_end_loop is not None:
                cooldown = (self._cooldown_end_loop - self._release_loop) / 22.4
                trial.values["cooldown_s"] = round(cooldown, 2)
                want = cfg.lease.human_cooldown_s
                c["human_cooldown_3s"] = abs(cooldown - want) <= COOLDOWN_SLACK_S
            else:
                c["human_cooldown_3s"] = False
            c["not_leased_in_cooldown"] = not self._leased_again_early
        elif trial.task == "group":
            c["lease_kept"] = still and delta["human_overrides"] == 0
            c["group_order_kept"] = delta["group_orders_kept"] >= 1
            c["bot_resent"] = delta["group_order_reasserts"] >= 1
        elif trial.task == "select":
            c["lease_kept"] = still and self.repair_lease(bot) == trial.scv
            c["no_override"] = delta["human_overrides"] == 0
            c["no_group_order"] = delta["group_orders_kept"] == 0
        else:
            other = trial.others[0] if trial.others else None
            c["ordered_a_free_scv"] = other is not None
            c["lease_kept"] = still and delta["human_overrides"] == 0
            c["free_scv_left_alone"] = not trial.values.get("other_leased", False)
            seen = manager.last_human_loop.get(other, -1) if other is not None else -1
            c["seen_as_human"] = trial.order_loop is not None and seen >= trial.order_loop
        await self.heal(bot)
        if trial.task == "group" and c.get("lease_kept"):
            self.phase, self.since = "restore", bot.time
            return
        await self._end_trial(bot, trial)

    async def _watch_restore(self, bot: CopilotBot, trial: Trial) -> None:
        t = bot.time
        scv = trial.scv
        if self._lease_end_time is None:
            if scv not in bot.copilot.manager.leases:
                self._lease_end_time = t
            elif t - self.since > END_WAIT_S:
                trial.checks["group_order_restored"] = False
                trial.notes.append("the repair lease did not end after the heal")
                await self._end_trial(bot, trial)
            return
        unit = bot.units.find_by_tag(scv) if scv is not None else None
        heading = False
        if unit is not None:
            order = unit.orders[0] if unit.orders else None
            target = order.target if order is not None else None
            if (
                order is not None
                and order.ability.exact_id == AbilityId.MOVE_MOVE
                and target is not None
                and not isinstance(target, int)
            ):
                heading = Point2((target.x, target.y)).distance_to(self.point) < 1.5
            heading = heading or unit.distance_to(self.point) < 2.5
        if heading or t - self._lease_end_time > RESTORE_WAIT_S:
            trial.checks["group_order_restored"] = heading
            trial.values["restored_after_s"] = round(t - self._lease_end_time, 2)
            await self._end_trial(bot, trial)

    async def _end_trial(self, bot: CopilotBot, trial: Trial) -> None:
        if not trial.counters:
            trial.counters = {k: v - self._base[k] for k, v in self.counters(bot).items()}
        trial.ok = bool(trial.checks) and all(trial.checks.values()) and not trial.notes
        await self.heal(bot)
        # The human sends the SCVs he moved back to mining: idle SCVs with repair autocast fix
        # the next damage themselves and no repair lease starts (cocontrol run 1, trial 4).
        ordered = [t for t in (trial.scv, *trial.others) if t is not None]
        if ordered and self.human is not None and bot.townhalls and bot.mineral_field:
            mineral = bot.mineral_field.closest_to(bot.townhalls.first)
            await self.human.right_click(ordered, mineral.tag)
        failed = [k for k, v in trial.checks.items() if not v] + trial.notes
        c = trial.counters
        print(
            f"[cocontrol] trial {trial.index} {trial.task}: {'PASS' if trial.ok else 'FAIL'}"
            f" {failed or ''} human overrides {c['human_overrides']}, group orders kept "
            f"{c['group_orders_kept']}, bot re-sends {c['group_order_reasserts']}, "
            f"superseded {c['superseded']} {trial.values}",
            flush=True,
        )
        self.phase, self.since = "end", bot.time

    def results(self) -> dict[str, Any]:
        done = len(self.trials) == len(self.plan)
        ok = done and all(t.ok for t in self.trials)
        return {
            "scenario": "cocontrol",
            "verdict": "PASS" if ok else "FAIL",
            "trials_planned": len(self.plan),
            "trials_done": len(self.trials),
            "trials": [asdict(t) for t in self.trials],
            "synthetic_human": self.human.sent if self.human is not None else [],
        }


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    """`--trials N`: N rounds of the four tasks. auto_supply and auto_worker are off: their
    leases fill the two macro slots (lease rule 5) and the repair lease would wait for one
    (cocontrol run 2: 30 rule-5 rejections, two trials without a repair lease)."""
    cfg = with_overrides(
        cfg,
        {
            "game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "macro": {"auto_supply": {"mode": "off"}, "auto_worker": {"mode": "off"}},
        },
    )
    scenario = CoControlScenario(max(1, trials))
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-cocontrol",
        scenario=scenario,
        game_time_limit=int(30 + 30 * len(scenario.plan)),
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[cocontrol] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
