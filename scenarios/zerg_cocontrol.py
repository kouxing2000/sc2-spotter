"""zerg_cocontrol: the take-back drills played as Zerg, unattended, with the synthetic human
(scenarios/synthetic_human.py, deviation 72), as `scenario cocontrol` does for Terran. The rig
and the first four tasks are scenarios/takeback.py's.

The lease is auto_inject's: a queen with full energy (debug) stands QUEEN_OFFSET from the main
hatchery and walks to it to inject. While she walks, the synthetic human does one thing per trial:

  single  moves the queen away.
  group   moves the queen and two zerglings at once: hers at once, as single (deviation 355:
          human_override, the 3 s cooldown, group_order_takebacks +1, nothing kept).
  amove   attack-moves the queen and two zerglings to the same point. The lease must stay
          (group_orders_kept +1, no override; or it ended done: the re-sent inject landed
          within the check), the bot must re-send the inject (group_order_reasserts +1), and
          then the lease must restore the a-move: the queen heads for the human's point.
  select  selection only. The lease must stay; no override, no group order.
  larva   (no queen lease) morphs a larva into zerglings. auto_worker must not morph a drone for
          larva.human_pause_s (3 s, Z4) after the game shows the human's morph, and must morph
          again within RESUME_S after it (a second hatchery keeps drones below the target, and
          in the step of the human's morph the rig removes drones to DRONE_ROOM below it: work
          auto_worker must hold for the pause, then do).

The inject lands in amove and select, so the next trial waits for the hatchery's inject to end
(about 29 s) before the queen is leased again. Each trial prints the counters cocontrol prints.

auto_creep is off here: since 2026-11-24 it spends an inject queen's spare energy on tumors
(her 200 from the debug) and walks her home after, so the next inject was cast at once at the
hatchery, the lease done in 0.18 s, before the human's act_after_s (lean regression run,
2026-11-25: trial 3 "the inject lease ended before the human acted"). The drill is the inject
lease's; tumors have their own scenarios.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, seconds_to_loops
from scenarios.common import player
from scenarios.takeback import LOOPS_PER_S, NO_BACKOFF, TakebackDrill, Trial, run_drill
from scenarios.zerg_common import natural, order_ids

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

ENERGY = 1  # debug_set_unit_value
QUEEN_OFFSET = 11.0  # from the main hatchery: a walk of a few seconds
REACH = 14.0  # auto_inject.max_distance for the drill (the queen stands 11 away)
RESUME_S = 15.0  # larva: auto_worker morphs again within this after the pause
# larva: drones this far below the target from the human's morph on. Made with the morph, not
# before it: run 2 (room 4 before) and 2026-12-17 (room 12 before, 16 larvae after the amove
# trial's extra inject; deviation 355) the copilot filled the gap before the human acted, and
# had nothing left to resume
DRONE_ROOM = 12


class ZergCoControlScenario(TakebackDrill):
    name = "zerg_cocontrol"
    behavior = "auto_inject"
    lease = "inject"
    fourth = "larva"
    lease_wait_s = 45.0  # an inject lasts about 29 s (unverified), then the queen walks again
    act_after_s = 0.3
    check_s: ClassVar[dict[str, float]] = {
        "single": 4.0,
        "group": 4.0,  # as single: the 3 s cooldown ends within it
        "amove": 2.0,
        "select": 1.5,
    }
    point_offset = 12.0  # where the human sends the queen: back out, within REACH
    restore = True
    # amove: the inject lands, the lease ends, the queen heads for the point
    lease_end_wait_s = 12.0
    not_ended_note = "the inject lease did not end"

    def __init__(self, cycles: int, pause_s: float) -> None:
        super().__init__(cycles)
        self.pause_s = pause_s
        self.post = Point2((0, 0))  # where the queen waits between trials
        self.queen: int | None = None
        self.lings: list[int] = []
        self._energy_set = False
        self._larva_base: int | None = None
        self._pause_end_loop = 0

    def holder(self, bot: CopilotBot, since_loop: int = -1) -> int | None:
        """The queen, while auto_inject leases her."""
        lease = bot.copilot.manager.leases.get(self.queen or -1)
        return self.queen if lease is not None and lease.behavior == "auto_inject" else None

    def still_leased(self, bot: CopilotBot, tag: int) -> bool:
        return self.holder(bot) is not None

    def extra_counters(self, bot: CopilotBot) -> dict[str, int]:
        stats = bot.copilot.stats
        return {
            "drone_leases": stats.acquires["auto_worker"],
            "inject_done": stats.releases["auto_inject"]["done"],
        }

    async def setup(self, bot: CopilotBot) -> None:
        me = player(bot.player_id)
        start, center = bot.start_location, bot.game_info.map_center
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

    async def ready(self, bot: CopilotBot, t: float) -> bool:
        """The queen and the lings are there, then her energy is set: the step after, go."""
        queens = bot.units(UnitTypeId.QUEEN)
        if not queens or len(bot.units(UnitTypeId.ZERGLING)) < 2:
            return False
        if not self._energy_set:
            self.queen = queens.first.tag
            self.lings = sorted(u.tag for u in bot.units(UnitTypeId.ZERGLING))[:2]
            await bot.client.debug_set_unit_value([self.queen], ENERGY, 200.0)
            self._energy_set = True
            return False
        return True

    async def start_trial(self, bot: CopilotBot, trial: Trial) -> str:
        self._larva_base = None
        if trial.task == "larva":
            return "act"  # the room for drones comes with the human's morph (DRONE_ROOM)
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
        return "wait_lease"

    async def _room_for_drones(self, bot: CopilotBot) -> None:
        """The larva trial needs auto_worker to have work in and after the pause: with the
        drones at the target (5000 minerals make that quick; run 1, trial 8) the rig removes a
        few."""
        target = sum(h.ideal_harvesters for h in bot.townhalls if h.is_ready)
        drone = AbilityId.LARVATRAIN_DRONE.value
        eggs = sum(order_ids(e).count(drone) for e in bot.units(UnitTypeId.EGG))
        extra = bot.workers.amount + eggs - (target - DRONE_ROOM)
        if extra > 0:
            await bot.client.debug_kill_unit([w.tag for w in bot.workers][:extra])

    def lease_started(self, bot: CopilotBot) -> None:
        self._base = self.counters(bot)  # after the walk back out (it may take back)

    async def take_back(self, bot: CopilotBot, tag: int) -> None:
        assert self.human is not None
        await self.human.move([tag], self.point)

    def group_others(self, bot: CopilotBot, tag: int) -> list[int]:
        return list(self.lings)

    async def act_other(self, bot: CopilotBot, trial: Trial) -> bool:
        """larva: the human morphs a larva into zerglings (waits for one, at most
        lease_wait_s)."""
        human = self.human
        assert human is not None
        trial.order_loop = bot.state.game_loop
        larva = sorted(u.tag for u in bot.larva)
        if not larva:
            if bot.time - self.since > self.lease_wait_s:
                trial.notes.append("no larva to morph")
                await self._end_trial(bot, trial)
            return True
        await human.order(larva[:1], AbilityId.LARVATRAIN_ZERGLING)
        await self._room_for_drones(bot)  # the copilot sees both in the same step
        trial.others = larva[:1]
        pause = seconds_to_loops(self.pause_s)
        # the copilot sees the order in the next observation: the pause runs from there
        self._pause_end_loop = trial.order_loop + bot.cfg.game.game_step + pause
        self.phase, self.since = "larva", bot.time
        return True

    async def check_task(self, bot: CopilotBot, trial: Trial, delta: dict[str, int]) -> None:
        c, still = trial.checks, self.holder(bot) is not None
        if trial.task == "amove":
            # kept: still held, or held until the re-sent inject landed (run 2: it lands within
            # the 2 s check when the queen is close)
            kept = still or delta["inject_done"] >= 1
            c["lease_kept"] = kept and delta["human_overrides"] == 0
            c["group_order_kept"] = delta["group_orders_kept"] >= 1
            c["bot_resent"] = delta["group_order_reasserts"] >= 1
        else:  # select
            c["lease_kept"] = still
            c["no_override"] = delta["human_overrides"] == 0
            c["no_group_order"] = delta["group_orders_kept"] == 0

    def lease_ended(self, bot: CopilotBot, trial: Trial) -> None:
        hatch = bot.townhalls.closest_to(bot.start_location)
        trial.values["inject_landed"] = hatch.has_buff(BuffId.QUEENSPAWNLARVATIMER)

    async def other_phase(self, bot: CopilotBot, trial: Trial) -> None:
        if self.phase == "larva":
            await self._watch_larva(bot, trial)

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
            after = (loop - self._pause_end_loop) / LOOPS_PER_S
            trial.values["resumed_after_pause_s"] = round(after, 2)
            trial.checks["resumed"] = True
            await self._end_trial(bot, trial)
        elif (loop - self._pause_end_loop) / LOOPS_PER_S > RESUME_S:
            trial.checks["resumed"] = False
            trial.values["larva"] = len(bot.larva)
            await self._end_trial(bot, trial)


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    """`--trials N`: N rounds of the five tasks."""
    overrides = {
        "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "races": {
            "zerg": {
                "auto_inject": {"max_distance": REACH},
                "auto_creep": {"mode": "off"},  # it walks the inject queen home (docstring)
            }
        },
        **NO_BACKOFF,
    }
    zerg = cfg.races["zerg"]
    pause = float(getattr(getattr(zerg, "larva", None), "human_pause_s", 3.0))
    drill = ZergCoControlScenario(max(1, trials), pause)
    return run_drill(cfg, drill, overrides, int(60 + 60 * len(drill.plan)))
