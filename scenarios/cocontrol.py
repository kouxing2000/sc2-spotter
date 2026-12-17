"""cocontrol: the take-back drills as Terran, unattended, with the synthetic human (deviation 72;
Steven away for the night, 2026-11-22: scripted instead of 【需人工】, his own drill still in the
morning). The rig and the five tasks are scenarios/takeback.py's.

The lease is auto_repair's repair lease: the scenario sets the command center to half health and
the copilot pulls a mining SCV to repair it (a lease of up to repair_max_s, 30 s). While it
runs, the synthetic human:

  single    right-clicks the repairing SCV onto a mineral field.
  group     moves the repairing SCV and two miners: his at once, as single (deviation 355:
            human_override, the 3 s cooldown, group_order_takebacks +1, nothing kept).
  amove     attack-moves the repairing SCV and two miners to the same point. The lease must
            stay (no override, group_orders_kept +1) and the bot re-send its repair
            (group_order_reasserts +1). The scenario then heals the CC; the lease ends done and
            must restore the a-move: the SCV heads for the human's point.
  select    selection only. The lease must stay; no override, no group order.
  unleased  moves a miner nobody leases. No lease may change, and that SCV must not be leased
            for idle_worker's min_human_quiet_ms (5 s; rule 4).

After each trial the CC is healed, the human sends the SCVs he moved back to mining (idle SCVs
with repair autocast fix the next damage themselves and no repair lease starts: cocontrol run 1,
trial 4), and the rig waits for the repair lease to end.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import player
from scenarios.takeback import NO_BACKOFF, TakebackDrill, Trial, run_drill

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

LIFE = 2  # debug_set_unit_value
DAMAGE_FRACTION = 0.5


class CoControlScenario(TakebackDrill):
    name = "cocontrol"
    behavior = "auto_repair"
    lease = "repair"
    word = "scv"
    gather = AbilityId.HARVEST_GATHER_SCV
    lease_wait_s = 10.0  # for the repair lease to start
    act_after_s = 0.5  # let the SCV get going before the human acts
    check_s: ClassVar[dict[str, float]] = {
        "single": 4.0,
        "group": 4.0,  # as single: the 3 s cooldown ends within it
        "amove": 2.0,
        "select": 1.5,
        "unleased": 5.5,
    }
    point_offset = 7.0
    restore = True
    not_ended_note = "the repair lease did not end after the heal"
    wait_lease_end = True

    def holder(self, bot: CopilotBot, since_loop: int = -1) -> int | None:
        """The SCV holding auto_repair's repair lease (not one of its one-step autocast
        leases)."""
        repairing = getattr(bot.copilot.behaviors.get("auto_repair"), "repairing", {})
        for tag, lease in bot.copilot.manager.leases.items():
            if lease.behavior == "auto_repair" and tag in repairing:
                return tag
        return None

    async def heal(self, bot: CopilotBot) -> None:
        if bot.townhalls:
            cc = bot.townhalls.first
            await bot.client.debug_set_unit_value([cc.tag], LIFE, cc.health_max)

    async def setup(self, bot: CopilotBot) -> None:
        near = bot.start_location.towards(bot.game_info.map_center, 4)
        await bot.client.debug_create_unit([(UnitTypeId.MARINE, 3, near, player(bot.player_id))])

    async def ready(self, bot: CopilotBot, t: float) -> bool:
        return t - self.since >= 2.0  # the copilot has seen the game for a moment

    async def start_trial(self, bot: CopilotBot, trial: Trial) -> str:
        cc = bot.townhalls.first
        await bot.client.debug_set_unit_value([cc.tag], LIFE, cc.health_max * DAMAGE_FRACTION)
        return "wait_lease"

    async def take_back(self, bot: CopilotBot, tag: int) -> None:
        assert self.human is not None
        mineral = bot.mineral_field.closest_to(bot.townhalls.first)
        await self.human.right_click([tag], mineral.tag)

    async def check_task(self, bot: CopilotBot, trial: Trial, delta: dict[str, int]) -> None:
        c, still = trial.checks, self.kept_by_lease(bot, trial)
        if trial.task == "amove":
            c["lease_kept"] = still and delta["human_overrides"] == 0
            c["group_order_kept"] = delta["group_orders_kept"] >= 1
            c["bot_resent"] = delta["group_order_reasserts"] >= 1
        elif trial.task == "select":
            c["lease_kept"] = still and self.holder(bot) == trial.unit
            c["no_override"] = delta["human_overrides"] == 0
            c["no_group_order"] = delta["group_orders_kept"] == 0
        else:
            kept = {"lease_kept": still and delta["human_overrides"] == 0}
            self.unleased_checks(bot, trial, kept)

    async def checked(self, bot: CopilotBot, trial: Trial) -> None:
        await self.heal(bot)  # the repair lease ends done (amove: then the restore)

    async def trial_ended(self, bot: CopilotBot, trial: Trial) -> None:
        await self.heal(bot)
        await self.back_to_mining(bot, trial)


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    """`--trials N`: N rounds of the five tasks. auto_supply and auto_worker are off: their
    leases fill the two macro slots (lease rule 5) and the repair lease would wait for one
    (cocontrol run 2: 30 rule-5 rejections, two trials without a repair lease)."""
    drill = CoControlScenario(max(1, trials))
    overrides = {
        "game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "macro": {"auto_supply": {"mode": "off"}, "auto_worker": {"mode": "off"}},
        **NO_BACKOFF,
    }
    return run_drill(cfg, drill, overrides, int(30 + 30 * len(drill.plan)))
