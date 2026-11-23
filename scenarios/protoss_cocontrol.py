"""protoss_cocontrol: the take-back drills of `scenario cocontrol`, as Protoss, unattended, with the
synthetic human (deviation 72; docs/races/protoss.md). Plays Protoss with a few stalkers.

Protoss has no repair lease; the lease here is auto_supply's: a probe walking to place a pylon.
It is short (the probe places it and is free: the lease ends once the order is taken, restore
prior), so the human acts ACT_AFTER_S into it, while the probe walks. Each trial, the scenario
removes the unfinished pylons of the trial before (debug kill), so supply is low again and the
copilot sends the next probe. Each trial the synthetic human (scenarios/synthetic_human.py)
does one thing:

  single    right-clicks the walking probe onto a mineral field. The lease must end at once
            (human_override within RELEASE_STEPS steps), the probe stay in HUMAN_COOLDOWN for
            lease.human_cooldown_s (3 s), and nothing may lease it before.
  group     moves the walking probe and two miners at once (>= lease.group_order_min_units,
            3). The lease must stay (no override, group_orders_kept +1) and the bot re-send the
            pylon order (group_order_reasserts +1); the probe must place the pylon, and when the
            lease ends it must get the group order back (restore): it heads for the human's
            point, not back to mining.
  select    selection only (select army: the stalkers, recall group 1, select idle workers).
            No override, no group order; the probe places the pylon.
  unleased  moves a miner nobody leases. No override of the walking probe, and that miner must
            not be leased for idle_worker's min_human_quiet_ms (5 s; rule 4).

auto_worker and auto_chrono are off (the supply stays put and the two macro lease slots stay
free, as `scenario cocontrol` turns auto_worker off). After each trial the human sends the
probes he moved back to mining.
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
LEASE_WAIT_S = 12.0  # for a pylon lease to start (minerals are given)
ACT_AFTER_S = 0.4  # into the lease: the probe is still walking
RELEASE_STEPS = 3
CHECK_S = {"single": 4.0, "group": 6.0, "select": 4.0, "unleased": 5.5}
RESTORE_WAIT_S = 3.0
SETTLE_S = 3.5
POINT_OFFSET = 7.0
COOLDOWN_SLACK_S = 0.3
GATHER = AbilityId.HARVEST_GATHER_PROBE
BUILD_PYLON = AbilityId.PROTOSSBUILD_PYLON


@dataclass
class Trial:
    index: int
    task: str
    ok: bool = False
    probe: int | None = None
    others: list[int] = field(default_factory=list)
    order_loop: int | None = None
    checks: dict[str, bool] = field(default_factory=dict)
    values: dict[str, Any] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class ProtossCoControlScenario:
    def __init__(self, cycles: int) -> None:
        self.plan = [TASKS[i % len(TASKS)] for i in range(cycles * len(TASKS))]
        self.trials: list[Trial] = []
        self.phase = "start"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.point = Point2((0, 0))
        self._base: dict[str, int] = {}
        self._steps = 0
        self._release_loop: int | None = None
        self._release_reason: str | None = None
        self._cooldown_end_loop: int | None = None
        self._leased_early = False
        self._lease_end_time: float | None = None
        self._pylons_before: set[int] = set()
        self._trial_loop = -1  # a trial takes only a lease that started after it began

    # ------------------------------------------------------------ helpers

    @staticmethod
    def counters(bot: CopilotBot) -> dict[str, int]:
        stats = bot.copilot.stats
        return {
            "human_overrides": stats.releases["auto_supply"]["human_override"],
            "group_orders_kept": stats.group_orders_kept,
            "group_order_reasserts": stats.group_order_reasserts,
            "superseded": stats.superseded,
        }

    @staticmethod
    def pylon_lease(bot: CopilotBot, since_loop: int = -1) -> int | None:
        """The probe on auto_supply's lease (one that started at or after `since_loop`)."""
        for tag, lease in bot.copilot.manager.leases.items():
            if lease.behavior == "auto_supply" and lease.start_loop >= since_loop:
                return tag
        return None

    @staticmethod
    def miners(bot: CopilotBot, exclude: set[int]) -> list[int]:
        leased = set(bot.copilot.manager.leases)
        out = [
            w.tag
            for w in bot.workers
            if w.tag not in exclude
            and w.tag not in leased
            and [o.ability_id for o in w._proto.orders][:1] == [GATHER.value]
        ]
        return sorted(out)

    @staticmethod
    def unfinished_pylons(bot: CopilotBot) -> set[int]:
        return {
            u.tag
            for u in bot.structures
            if u.type_id == UnitTypeId.PYLON and u.build_progress < 1.0
        }

    # ------------------------------------------------------------ the game

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        start = bot.start_location
        self.point = start.towards(bot.game_info.map_center, POINT_OFFSET)
        near = start.towards(bot.game_info.map_center, 4)
        await bot.client.debug_create_unit([(UnitTypeId.STALKER, 3, near, player(bot.player_id))])
        await bot.client.debug_all_resources()
        bot.telemetry.emit("scenario_start", scenario="protoss_cocontrol", tasks=self.plan)
        self.since = bot.time

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "start":
            # The game's first pylon lease starts at once (12/15, minerals given): let it end
            # and its pylon be placed, so trial 1 removes it and waits for a fresh lease.
            if t - self.since >= 1.0 and self.pylon_lease(bot) is None:
                await self._next_trial(bot)
            return
        trial = self.trials[-1]
        if self.phase == "wait_lease":
            tag = self.pylon_lease(bot, self._trial_loop)
            if tag is not None:
                trial.probe = tag
                self.phase, self.since = "act", t
            elif t - self.since > LEASE_WAIT_S:
                trial.notes.append("no pylon lease started")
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
        if self.phase == "settle" and t - self.since >= SETTLE_S:
            await self._next_trial(bot)

    async def _next_trial(self, bot: CopilotBot) -> None:
        old = self.unfinished_pylons(bot)
        if old:
            await bot.client.debug_kill_unit(old)  # supply low again, nothing on the way
        if len(self.trials) >= len(self.plan):
            self.finished = True
            await bot.client.leave()
            return
        trial = Trial(len(self.trials) + 1, self.plan[len(self.trials)])
        self.trials.append(trial)
        self._base = self.counters(bot)
        self._steps = 0
        self._release_loop = self._cooldown_end_loop = None
        self._release_reason = None
        self._leased_early = False
        self._lease_end_time = None
        self._pylons_before = self.unfinished_pylons(bot) - old
        self._trial_loop = bot.state.game_loop
        self.phase, self.since = "wait_lease", bot.time
        print(f"[protoss_cocontrol] trial {trial.index}: {trial.task}", flush=True)

    async def _act(self, bot: CopilotBot, trial: Trial) -> None:
        human = self.human
        assert human is not None
        probe = trial.probe
        if probe is None or self.pylon_lease(bot) != probe:
            trial.notes.append("the pylon lease ended before the human acted")
            await self._end_trial(bot, trial)
            return
        trial.order_loop = bot.state.game_loop
        if trial.task == "single":
            mineral = bot.mineral_field.closest_to(bot.townhalls.first)
            await human.right_click([probe], mineral.tag)
        elif trial.task == "group":
            trial.others = self.miners(bot, {probe})[:2]
            await human.move([probe, *trial.others], self.point)
        elif trial.task == "select":
            await human.select_army()
            await human.recall_group(bot.cfg.auto_group.group)
            await human.select_idle_worker()
        else:
            trial.others = self.miners(bot, {probe})[:1]
            far = bot.start_location.towards(bot.game_info.map_center, -POINT_OFFSET)
            await human.move(trial.others, far)
        self.phase, self.since = "check", bot.time

    def _watch(self, bot: CopilotBot, trial: Trial) -> None:
        manager, loop, t = bot.copilot.manager, bot.state.game_loop, bot.time
        self._steps += 1
        probe = trial.probe
        if probe is None:
            return
        if self._release_loop is None and probe not in manager.leases:
            self._release_loop = loop
            self._lease_end_time = t
            trial.values["release_steps"] = self._steps
        if trial.task == "single" and self._release_loop is not None:
            cooling = manager.state(probe, loop) is TagState.HUMAN_COOLDOWN
            if cooling and probe in manager.leases:
                self._leased_early = True
            if not cooling and self._cooldown_end_loop is None:
                self._cooldown_end_loop = loop
        if trial.task == "unleased" and any(o in manager.leases for o in trial.others):
            trial.values["other_leased"] = True
        if trial.task == "group" and self._lease_end_time is not None:
            unit = bot.units.find_by_tag(probe)
            if unit is not None and "heading_after_s" not in trial.values:
                raw = unit._proto.orders  # raw: burnysc2's Unit.orders can raise on new ids
                order = raw[0] if raw else None
                heading = (
                    order is not None
                    and order.ability_id == AbilityId.MOVE_MOVE.value
                    and order.HasField("target_world_space_pos")
                    and Point2.from_proto(order.target_world_space_pos).distance_to(self.point)
                    < 1.5
                ) or unit.distance_to(self.point) < 2.5
                if heading:
                    trial.values["heading_after_s"] = round(t - self._lease_end_time, 2)

    async def _check(self, bot: CopilotBot, trial: Trial) -> None:
        delta = {k: v - self._base[k] for k, v in self.counters(bot).items()}
        trial.counters = delta
        cfg = bot.copilot.cfg
        placed = bool(self.unfinished_pylons(bot) - self._pylons_before)
        trial.values["pylon_placed"] = placed
        c = trial.checks
        if trial.task == "single":
            steps = trial.values.get("release_steps")
            c["released_at_once"] = steps is not None and steps <= RELEASE_STEPS
            c["one_override"] = delta["human_overrides"] == 1
            if self._release_loop is not None and self._cooldown_end_loop is not None:
                cooldown = (self._cooldown_end_loop - self._release_loop) / 22.4
                trial.values["cooldown_s"] = round(cooldown, 2)
                c["human_cooldown_3s"] = abs(cooldown - cfg.lease.human_cooldown_s) <= (
                    COOLDOWN_SLACK_S
                )
            else:
                c["human_cooldown_3s"] = False
            c["not_leased_in_cooldown"] = not self._leased_early
        elif trial.task == "group":
            c["no_override"] = delta["human_overrides"] == 0
            c["group_order_kept"] = delta["group_orders_kept"] >= 1
            c["bot_resent"] = delta["group_order_reasserts"] >= 1
            c["pylon_placed"] = placed
            after = trial.values.get("heading_after_s")
            c["group_order_restored"] = after is not None and after <= RESTORE_WAIT_S
        elif trial.task == "select":
            c["no_override"] = delta["human_overrides"] == 0
            c["no_group_order"] = delta["group_orders_kept"] == 0
            c["pylon_placed"] = placed
        else:
            other = trial.others[0] if trial.others else None
            c["ordered_a_free_probe"] = other is not None
            c["no_override"] = delta["human_overrides"] == 0
            c["free_probe_left_alone"] = not trial.values.get("other_leased", False)
            seen = bot.copilot.manager.last_human_loop.get(other, -1) if other is not None else -1
            c["seen_as_human"] = trial.order_loop is not None and seen >= trial.order_loop
        await self._end_trial(bot, trial)

    async def _end_trial(self, bot: CopilotBot, trial: Trial) -> None:
        if not trial.counters:
            trial.counters = {k: v - self._base[k] for k, v in self.counters(bot).items()}
        trial.ok = bool(trial.checks) and all(trial.checks.values()) and not trial.notes
        ordered = [t for t in (trial.probe, *trial.others) if t is not None]
        if ordered and self.human is not None and bot.townhalls and bot.mineral_field:
            mineral = bot.mineral_field.closest_to(bot.townhalls.first)
            await self.human.right_click(ordered, mineral.tag)
        failed = [k for k, v in trial.checks.items() if not v] + trial.notes
        c = trial.counters
        print(
            f"[protoss_cocontrol] trial {trial.index} {trial.task}: "
            f"{'PASS' if trial.ok else 'FAIL'} {failed or ''} human overrides "
            f"{c['human_overrides']}, group orders kept {c['group_orders_kept']}, bot re-sends "
            f"{c['group_order_reasserts']}, superseded {c['superseded']} {trial.values}",
            flush=True,
        )
        self.phase, self.since = "settle", bot.time

    def results(self) -> dict[str, Any]:
        done = len(self.trials) == len(self.plan)
        ok = done and all(t.ok for t in self.trials)
        return {
            "scenario": "protoss_cocontrol",
            "verdict": "PASS" if ok else "FAIL",
            "trials_planned": len(self.plan),
            "trials_done": len(self.trials),
            "trials": [asdict(t) for t in self.trials],
            "synthetic_human": self.human.sent if self.human is not None else [],
        }


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    """`--trials N`: N rounds of the four tasks."""
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": "protoss", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "macro": {"auto_worker": {"mode": "off"}},
            "races": {"protoss": {"auto_chrono": {"mode": "off"}}},
        },
    )
    scenario = ProtossCoControlScenario(max(1, trials))
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-protoss_cocontrol",
        scenario=scenario,
        game_time_limit=int(30 + 25 * len(scenario.plan)),
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    # reported, not a pass check: a kept group order is re-sent twice and SC2 does not echo the
    # second (shared, reported 2026-11-23; docs/races/protoss.md)
    results["ledger"] = outcome.summary.get("ledger")
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[protoss_cocontrol] result: {results['verdict']}  ledger: {results['ledger']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
