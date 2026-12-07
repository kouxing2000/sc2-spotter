"""zerg_group: auto_group played as Zerg, and what SC2's "select army" itself puts in group 2.

auto_group can only group what select_army (F2) selects (copilot/control/auto_group.py). The
copilot counts queens and overseers as never army (copilot/races/zerg.py `non_army`), but the
game decides what F2 takes: docs/progress.md asked to check it in a game. Unattended:

  0.5 s  the rig clicks our hatchery (the stand-in for the human's selection; an idle drone
         until 2026-12-06: a worker selected now holds every update, deviation 204)
  2 s    4 zerglings          -> 5 s:    group 2 must hold 4 (the update 3 s after the click:
                                         auto_group's pause rule, quiet_s)
  6 s    1 roach, 2 queens    -> 7.5 s:  group 2 holds 5, or 7 if F2 takes queens
  9 s    1 roach, 1 overseer  -> 10.5 s: 6 (+2 with the queens), +1 if F2 takes the overseer
  12 s   leave
(a roach comes with each: auto_group only acts when new army appears, and queens and overseers
are not army to the copilot.)

PASS: every check holds at least the copilot's army (4, 5, 6) and the hatchery is selected
again.
What F2 took is reported (`queens_in_group`, `overseer_in_group`), not judged. The game and
scenario.json's fixed fields are scenarios/trials.py's run_scenario (seed 1).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import player
from scenarios.group import ui_view
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import run_scenario, versus

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

# (spawn time, what to spawn) and (check time, the copilot's army then)
SPAWNS: list[tuple[float, list[tuple[UnitTypeId, int]]]] = [
    (2.0, [(UnitTypeId.ZERGLING, 4)]),
    (6.0, [(UnitTypeId.ROACH, 1), (UnitTypeId.QUEEN, 2)]),
    (9.0, [(UnitTypeId.ROACH, 1), (UnitTypeId.OVERSEER, 1)]),
]
LEAVE_S = 12.0


@dataclass
class Check:
    at_s: float
    army: int
    group: int | None = None
    selection: list[str] = field(default_factory=list)
    ok: bool = False


class ZergGroupScenario:
    def __init__(self, group: int) -> None:
        self.group = group
        self.checks = [Check(5.0, 4), Check(7.5, 5), Check(10.5, 6)]
        self.spawned = 0
        self.selected = False
        self.finished = False
        self.human: SyntheticHuman | None = None

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        await bot.client.move_camera(bot.start_location)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t, me = bot.time, player(bot.player_id)
        spot = bot.start_location.towards(bot.game_info.map_center, 10)
        if not self.selected and t >= 0.5 and self.human is not None:
            self.selected = await self.human.click(UnitTypeId.HATCHERY)  # on the screen: now
        if self.spawned < len(SPAWNS) and t >= SPAWNS[self.spawned][0]:
            units = SPAWNS[self.spawned][1]
            await bot.client.debug_create_unit([(kind, n, spot, me) for kind, n in units])
            self.spawned += 1
        for check in self.checks:
            if check.group is None and t >= check.at_s:
                check.group, check.selection = ui_view(bot, self.group)
                held = check.group is not None and check.group >= check.army
                check.ok = held and check.selection == ["HATCHERY"]
                print(
                    f"[zerg_group] {check.at_s:g} s: group {self.group} holds {check.group} "
                    f"(army {check.army}), selected {check.selection}",
                    flush=True,
                )
        if t >= LEAVE_S:
            self.finished = True
            await bot.client.leave()

    def found(self) -> dict[str, Any]:
        lings, queens, overseer = self.checks
        if None in (lings.group, queens.group, overseer.group):
            return {}
        queens_extra = (queens.group or 0) - queens.army
        overseer_extra = (overseer.group or 0) - overseer.army - queens_extra
        return {
            "group_1": [c.group for c in self.checks],
            "queens_in_group": queens_extra >= 2,
            "overseer_in_group": overseer_extra >= 1,
        }

    def report(self, error: str | None) -> dict[str, Any]:
        first_ok = self.checks[0].group == self.checks[0].army
        ok = first_ok and all(c.ok for c in self.checks)
        return {
            "scenario": "zerg_group",
            "verdict": "PASS" if ok and error is None else "FAIL",
            "checks": [asdict(c) for c in self.checks],
            "select_army_took": self.found(),
        }


def run(cfg: Config, **_: object) -> int:
    changes = {
        **versus("zerg"),
        "auto_group": {"enabled": True},
    }
    scenario = ZergGroupScenario(cfg.auto_group.group)
    return run_scenario(cfg, "zerg_group", scenario, 30, changes)
