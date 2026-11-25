"""zerg_cocontrol: the take-back drills played as Zerg, unattended, with the synthetic human
(scenarios/synthetic_human.py, deviation 72), as `scenario cocontrol` does for Terran.

The lease is auto_inject's: a queen with full energy (debug) stands QUEEN_OFFSET from the main
hatchery and walks to it to inject. While she walks, the synthetic human does one thing per trial:

  single  moves the queen away. The lease must end at once (a human_override within
          RELEASE_STEPS steps of the order), the queen must stay in HUMAN_COOLDOWN for
          lease.human_cooldown_s (3 s), and nothing may lease her before.
  group   moves the queen and two zerglings at once (>= lease.group_order_min_units, 3). The lease
          must stay (group_orders_kept +1, no override; or it ended done: the re-sent inject
          landed within the check), the bot must re-send the inject (group_order_reasserts
          +1), and then the lease must restore the group order: the queen heads for the
          human's point.
  select  selection only (select army, recall group 1, select idle workers). The lease must stay;
          no override, no group order.
  larva   (no queen lease) morphs a larva into zerglings. auto_worker must not morph a drone for
          larva.human_pause_s (3 s, Z4) after the game shows the human's morph, and must morph
          again within RESUME_S after it (a second hatchery keeps drones below the target, and
          the rig removes a few drones first when they are within DRONE_ROOM of it).

The inject lands in group and select, so the next trial waits for the hatchery's inject to end
(about 29 s) before the queen is leased again. Each trial prints the counters cocontrol prints.

auto_creep is off here: since 2026-11-24 it spends an inject queen's spare energy on tumors
(her 200 from the debug) and walks her home after, so the next inject was cast at once at the
hatchery, the lease done in 0.18 s, before the human's ACT_AFTER_S (lean regression run,
2026-11-25: trial 3 "the inject lease ended before the human acted"). The drill is the inject
lease's; tumors have their own scenarios.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, seconds_to_loops, with_overrides
from copilot.lease.models import TagState
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman
from scenarios.zerg_common import first_target_point, natural, order_ids

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

TASKS = ("single", "group", "select", "larva")
ENERGY = 1  # debug_set_unit_value
QUEEN_OFFSET = 11.0  # from the main hatchery: a walk of a few seconds
REACH = 14.0  # auto_inject.max_distance for the drill (the queen stands 11 away)
POINT_OFFSET = 12.0  # where the human sends the queen: back out, within REACH
LEASE_WAIT_S = 45.0  # an inject lasts about 29 s (unverified), then the queen walks again
ACT_AFTER_S = 0.3
RELEASE_STEPS = 3
CHECK_S = {"single": 4.0, "group": 2.0, "select": 1.5}
RESTORE_WAIT_S = 12.0  # group: the inject lands, the lease ends, the queen heads for the point
RESUME_S = 15.0  # larva: auto_worker morphs again within this after the pause
# larva: drones at least this far below the target when the trial starts (run 2: with 4 the
# copilot filled the gap in the 0.3 s before the human acted, and had nothing left to resume)
DRONE_ROOM = 12
SETTLE_S = 3.5
COOLDOWN_SLACK_S = 0.3


@dataclass
class Trial:
    index: int
    task: str
    ok: bool = False
    queen: int | None = None
    others: list[int] = field(default_factory=list)
    order_loop: int | None = None
    checks: dict[str, bool] = field(default_factory=dict)
    values: dict[str, Any] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class ZergCoControlScenario:
    def __init__(self, cycles: int, pause_s: float) -> None:
        self.plan = [TASKS[i % len(TASKS)] for i in range(cycles * len(TASKS))]
        self.pause_s = pause_s
        self.trials: list[Trial] = []
        self.phase = "start"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.point = Point2((0, 0))
        self.post = Point2((0, 0))  # where the queen waits between trials
        self.queen: int | None = None
        self.lings: list[int] = []
        self._energy_set = False
        self._base: dict[str, int] = {}
        self._steps_since_order = 0
        self._release_loop: int | None = None
        self._cooldown_end_loop: int | None = None
        self._leased_again_early = False
        self._lease_end_time: float | None = None
        self._larva_base: int | None = None
        self._pause_end_loop = 0

    # ------------------------------------------------------------ helpers

    @staticmethod
    def counters(bot: CopilotBot) -> dict[str, int]:
        stats = bot.copilot.stats
        return {
            "human_overrides": stats.releases["auto_inject"]["human_override"],
            "group_orders_kept": stats.group_orders_kept,
            "group_order_reasserts": stats.group_order_reasserts,
            "superseded": stats.superseded,
            "drone_leases": stats.acquires["auto_worker"],
            "inject_done": stats.releases["auto_inject"]["done"],
        }

    def inject_lease(self, bot: CopilotBot) -> bool:
        lease = bot.copilot.manager.leases.get(self.queen or -1)
        return lease is not None and lease.behavior == "auto_inject"

    # ------------------------------------------------------------ the game

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        me = player(bot.player_id)
        start, center = bot.start_location, bot.game_info.map_center
        self.point = start.towards(center, POINT_OFFSET)
        self.post = start.towards(center, QUEEN_OFFSET)
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.SPAWNINGPOOL, 1, start.towards(center, -7), me),
                (UnitTypeId.HATCHERY, 1, natural(bot), me),  # drones stay below the target
                (UnitTypeId.QUEEN, 1, self.post, me),
                (UnitTypeId.ZERGLING, 2, start.towards(center, QUEEN_OFFSET + 1), me),
            ]
        )
        await bot.client.debug_all_resources()
        bot.telemetry.emit("scenario_start", scenario="zerg_cocontrol", tasks=self.plan)
        self.since = bot.time

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "start":
            await self._setup(bot)
            return
        trial = self.trials[-1]
        if self.phase == "wait_lease":
            if self.inject_lease(bot):
                trial.queen = self.queen
                self._base = self.counters(bot)  # after the walk back out (it may take back)
                self.phase, self.since = "act", t
            elif t - self.since > LEASE_WAIT_S:
                trial.notes.append("no inject lease started")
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
        if self.phase == "larva":
            await self._watch_larva(bot, trial)
            return
        if self.phase == "restore":
            await self._watch_restore(bot, trial)
            return
        if self.phase == "settle" and t - self.since >= SETTLE_S:
            await self._next_trial(bot)

    async def _setup(self, bot: CopilotBot) -> None:
        queens = bot.units(UnitTypeId.QUEEN)
        if not queens or len(bot.units(UnitTypeId.ZERGLING)) < 2:
            return
        if not self._energy_set:
            self.queen = queens.first.tag
            self.lings = sorted(u.tag for u in bot.units(UnitTypeId.ZERGLING))[:2]
            await bot.client.debug_set_unit_value([self.queen], ENERGY, 200.0)
            self._energy_set = True
            return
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
        self._larva_base = None
        print(f"[zerg_cocontrol] trial {trial.index}: {trial.task}", flush=True)
        if trial.task == "larva":
            await self._room_for_drones(bot)
            self.phase, self.since = "act", bot.time
            return
        # An inject leaves the queen at the hatchery (restore keep): the next one would be cast
        # at once, with no walk to act in. The human sends her back out first, as cocontrol's
        # human sends his SCVs back to mining.
        queen = bot.units.find_by_tag(self.queen) if self.queen is not None else None
        hatch = bot.townhalls.closest_to(bot.start_location) if bot.townhalls else None
        at_home = (
            queen is not None and hatch is not None and queen.distance_to(hatch) < QUEEN_OFFSET - 2
        )
        if at_home and queen is not None and self.human is not None:
            await self.human.move([queen.tag], self.post)
        self.phase, self.since = "wait_lease", bot.time

    async def _room_for_drones(self, bot: CopilotBot) -> None:
        """The larva trial needs auto_worker to have work after the pause: with the drones at
        the target (5000 minerals make that quick; run 1, trial 8) the rig removes a few."""
        target = sum(h.ideal_harvesters for h in bot.townhalls if h.is_ready)
        drone = AbilityId.LARVATRAIN_DRONE.value
        eggs = sum(order_ids(e).count(drone) for e in bot.units(UnitTypeId.EGG))
        extra = bot.workers.amount + eggs - (target - DRONE_ROOM)
        if extra > 0:
            await bot.client.debug_kill_unit([w.tag for w in bot.workers][:extra])

    async def _act(self, bot: CopilotBot, trial: Trial) -> None:
        human = self.human
        assert human is not None
        trial.order_loop = bot.state.game_loop
        if trial.task == "larva":
            larva = sorted(u.tag for u in bot.larva)
            if not larva:
                if bot.time - self.since > LEASE_WAIT_S:
                    trial.notes.append("no larva to morph")
                    await self._end_trial(bot, trial)
                return
            await human.order(larva[:1], AbilityId.LARVATRAIN_ZERGLING)
            trial.others = larva[:1]
            pause = seconds_to_loops(self.pause_s)
            # the copilot sees the order in the next observation: the pause runs from there
            self._pause_end_loop = trial.order_loop + bot.cfg.game.game_step + pause
            self.phase, self.since = "larva", bot.time
            return
        queen = trial.queen
        if queen is None or not self.inject_lease(bot):
            trial.notes.append("the inject lease ended before the human acted")
            await self._end_trial(bot, trial)
            return
        if trial.task == "single":
            await human.move([queen], self.point)
        elif trial.task == "group":
            trial.others = list(self.lings)
            await human.move([queen, *trial.others], self.point)
        else:  # select
            await human.select_army()
            await human.recall_group(bot.cfg.auto_group.group)
            await human.select_idle_worker()
        self.phase, self.since = "check", bot.time

    def _watch(self, bot: CopilotBot, trial: Trial) -> None:
        manager, loop = bot.copilot.manager, bot.state.game_loop
        self._steps_since_order += 1
        queen = trial.queen
        if queen is None:
            return
        if self._release_loop is None and queen not in manager.leases:
            self._release_loop = loop
            trial.values["release_steps"] = self._steps_since_order
        if trial.task == "single" and self._release_loop is not None:
            cooling = manager.state(queen, loop) is TagState.HUMAN_COOLDOWN
            if cooling and queen in manager.leases:
                self._leased_again_early = True
            if not cooling and self._cooldown_end_loop is None:
                self._cooldown_end_loop = loop

    async def _check(self, bot: CopilotBot, trial: Trial) -> None:
        delta = {k: v - self._base[k] for k, v in self.counters(bot).items()}
        trial.counters = delta
        cfg, c = bot.copilot.cfg, trial.checks
        still = self.inject_lease(bot)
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
            c["not_leased_in_cooldown"] = not self._leased_again_early
        elif trial.task == "group":
            # kept: still held, or held until the re-sent inject landed (run 2: it lands within
            # the 2 s check when the queen is close)
            kept = still or delta["inject_done"] >= 1
            c["lease_kept"] = kept and delta["human_overrides"] == 0
            c["group_order_kept"] = delta["group_orders_kept"] >= 1
            c["bot_resent"] = delta["group_order_reasserts"] >= 1
            if c["lease_kept"]:
                self.phase, self.since = "restore", bot.time
                return
        else:
            c["lease_kept"] = still
            c["no_override"] = delta["human_overrides"] == 0
            c["no_group_order"] = delta["group_orders_kept"] == 0
        await self._end_trial(bot, trial)

    async def _watch_larva(self, bot: CopilotBot, trial: Trial) -> None:
        loop, drones = bot.state.game_loop, self.counters(bot)["drone_leases"]
        if self._larva_base is None:  # the step after the order: what the copilot did before
            self._larva_base = drones
            return
        if loop < self._pause_end_loop - bot.cfg.game.game_step:
            if drones != self._larva_base:
                trial.checks["no_drone_in_pause"] = False
            return
        trial.checks.setdefault("no_drone_in_pause", True)
        if drones > self._larva_base:
            trial.values["resumed_after_pause_s"] = round((loop - self._pause_end_loop) / 22.4, 2)
            trial.checks["resumed"] = True
            await self._end_trial(bot, trial)
        elif (loop - self._pause_end_loop) / 22.4 > RESUME_S:
            trial.checks["resumed"] = False
            trial.values["larva"] = len(bot.larva)
            await self._end_trial(bot, trial)

    async def _watch_restore(self, bot: CopilotBot, trial: Trial) -> None:
        t, queen = bot.time, trial.queen
        if self._lease_end_time is None:
            if not self.inject_lease(bot):
                self._lease_end_time = t
                hatch = bot.townhalls.closest_to(bot.start_location)
                trial.values["inject_landed"] = hatch.has_buff(BuffId.QUEENSPAWNLARVATIMER)
            elif t - self.since > RESTORE_WAIT_S:
                trial.checks["group_order_restored"] = False
                trial.notes.append("the inject lease did not end")
                await self._end_trial(bot, trial)
            return
        unit = bot.units.find_by_tag(queen) if queen is not None else None
        heading = False
        if unit is not None:
            target = first_target_point(unit)
            if order_ids(unit)[:1] == [AbilityId.MOVE_MOVE.value] and target is not None:
                heading = target.distance_to(self.point) < 1.5
            heading = heading or unit.distance_to(self.point) < 2.5
        if heading or t - self._lease_end_time > 2.5:
            trial.checks["group_order_restored"] = heading
            trial.values["restored_after_s"] = round(t - self._lease_end_time, 2)
            await self._end_trial(bot, trial)

    async def _end_trial(self, bot: CopilotBot, trial: Trial) -> None:
        if not trial.counters:
            trial.counters = {k: v - self._base[k] for k, v in self.counters(bot).items()}
        trial.ok = bool(trial.checks) and all(trial.checks.values()) and not trial.notes
        failed = [k for k, v in trial.checks.items() if not v] + trial.notes
        c = trial.counters
        print(
            f"[zerg_cocontrol] trial {trial.index} {trial.task}: "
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
            "scenario": "zerg_cocontrol",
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
            "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "races": {
                "zerg": {
                    "auto_inject": {"max_distance": REACH},
                    "auto_creep": {"mode": "off"},  # it walks the inject queen home (docstring)
                }
            },
        },
    )
    zerg = cfg.races["zerg"]
    pause = float(getattr(getattr(zerg, "larva", None), "human_pause_s", 3.0))
    scenario = ZergCoControlScenario(max(1, trials), pause)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-zerg_cocontrol",
        scenario=scenario,
        game_time_limit=int(60 + 60 * len(scenario.plan)),
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[zerg_cocontrol] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
