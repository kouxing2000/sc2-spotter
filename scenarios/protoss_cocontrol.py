"""protoss_cocontrol: the take-back drills of `scenario cocontrol`, as Protoss, unattended, with
the synthetic human (deviation 72; docs/races/protoss.md). Plays Protoss with a few stalkers. The
rig and the five tasks are scenarios/takeback.py's.

Protoss has no repair lease; the lease here is auto_supply's: a probe walking to place a pylon.
It is short (the probe places it and is free: the lease ends once the order is taken, restore
prior), so the human acts act_after_s into it, while the probe walks. Each trial, the scenario
removes the unfinished pylons of the trial before (debug kill), so supply is low again and the
copilot sends the next probe. The synthetic human:

  single    right-clicks the walking probe onto a mineral field.
  group     moves the walking probe and two miners: his at once, as single (deviation 355:
            human_override, the 3 s cooldown, group_order_takebacks +1, nothing kept).
  amove     attack-moves the walking probe and two miners to the same point. No override,
            group_orders_kept +1, the bot re-sends the pylon order (group_order_reasserts +1);
            the probe must place the pylon, and when the lease ends it must get the a-move back
            (restore) within RESTORE_WAIT_S of the lease's end, inside the check: it heads for
            the human's point, not back to mining.
  select    selection only (select army: the stalkers, recall group 2, select idle workers).
            No override, no group order; the probe places the pylon.
  unleased  moves a miner nobody leases. No override of the walking probe, and that miner must
            not be leased for idle_worker's min_human_quiet_ms (5 s; rule 4).

auto_worker and auto_chrono are off (the supply stays put and the two macro lease slots stay
free, as `scenario cocontrol` turns auto_worker off). After each trial the human sends the
probes he moved back to mining.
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

RESTORE_WAIT_S = 3.0


class ProtossCoControlScenario(TakebackDrill):
    name = "protoss_cocontrol"
    behavior = "auto_supply"
    lease = "pylon"
    word = "probe"
    gather = AbilityId.HARVEST_GATHER_PROBE
    lease_wait_s = 12.0  # for a pylon lease to start (minerals are given)
    act_after_s = 0.4  # into the lease: the probe is still walking
    check_s: ClassVar[dict[str, float]] = {
        "single": 4.0,
        "group": 4.0,  # as single: the 3 s cooldown ends within it
        "amove": 6.0,
        "select": 4.0,
        "unleased": 5.5,
    }
    point_offset = 7.0

    def __init__(self, cycles: int) -> None:
        super().__init__(cycles)
        self._old: set[int] = set()  # the last trial's pylons, removed
        self._pylons_before: set[int] = set()

    def holder(self, bot: CopilotBot, since_loop: int = -1) -> int | None:
        """The probe on auto_supply's lease (one that started at or after `since_loop`)."""
        for tag, lease in bot.copilot.manager.leases.items():
            if lease.behavior == "auto_supply" and lease.start_loop >= since_loop:
                return tag
        return None

    @staticmethod
    def unfinished_pylons(bot: CopilotBot) -> set[int]:
        return {
            u.tag
            for u in bot.structures
            if u.type_id == UnitTypeId.PYLON and u.build_progress < 1.0
        }

    async def setup(self, bot: CopilotBot) -> None:
        near = bot.start_location.towards(bot.game_info.map_center, 4)
        await bot.client.debug_create_unit([(UnitTypeId.STALKER, 3, near, player(bot.player_id))])
        await bot.client.debug_all_resources()

    async def ready(self, bot: CopilotBot, t: float) -> bool:
        # The game's first pylon lease starts at once (12/15, minerals given): let it end and
        # its pylon be placed, so trial 1 removes it and waits for a fresh lease.
        return t - self.since >= 1.0 and self.holder(bot) is None

    async def before_next(self, bot: CopilotBot) -> None:
        self._old = self.unfinished_pylons(bot)
        if self._old:
            await bot.client.debug_kill_unit(self._old)  # supply low again, nothing on the way

    async def start_trial(self, bot: CopilotBot, trial: Trial) -> str:
        self._pylons_before = self.unfinished_pylons(bot) - self._old
        return "wait_lease"

    async def take_back(self, bot: CopilotBot, tag: int) -> None:
        assert self.human is not None
        mineral = bot.mineral_field.closest_to(bot.townhalls.first)
        await self.human.right_click([tag], mineral.tag)

    def watch_more(self, bot: CopilotBot, trial: Trial) -> None:
        """amove: once the lease went, how soon the probe heads for the human's point."""
        released = self._release_time
        if trial.task != "amove" or released is None or "heading_after_s" in trial.values:
            return
        if bot.units.find_by_tag(trial.unit or -1) is not None and self.heading(bot, trial.unit):
            trial.values["heading_after_s"] = round(bot.time - released, 2)

    def measure(self, bot: CopilotBot, trial: Trial) -> None:
        trial.values["pylon_placed"] = bool(self.unfinished_pylons(bot) - self._pylons_before)

    async def check_task(self, bot: CopilotBot, trial: Trial, delta: dict[str, int]) -> None:
        c, placed = trial.checks, bool(trial.values.get("pylon_placed"))
        if trial.task == "amove":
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
            self.unleased_checks(bot, trial, {"no_override": delta["human_overrides"] == 0})

    async def trial_ended(self, bot: CopilotBot, trial: Trial) -> None:
        await self.back_to_mining(bot, trial)


def run(cfg: Config, *, trials: int = 1, **_: object) -> int:
    """`--trials N`: N rounds of the five tasks. The ledger is reported, not a pass check: a kept
    group order is re-sent twice and SC2 does not echo the second (shared, reported 2026-11-23;
    docs/races/protoss.md)."""
    drill = ProtossCoControlScenario(max(1, trials))
    overrides = {
        "game": {"race": "protoss", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "macro": {"auto_worker": {"mode": "off"}},
        "races": {"protoss": {"auto_chrono": {"mode": "off"}}},
        **NO_BACKOFF,
    }
    limit = int(30 + 25 * len(drill.plan))
    return run_drill(cfg, drill, overrides, limit, extra={"ledger": "ledger"})
