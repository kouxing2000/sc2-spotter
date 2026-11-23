"""zerg_group: auto_group played as Zerg, and what SC2's "select army" itself puts in group 1.

auto_group can only group what select_army (F2) selects (copilot/control/auto_group.py). The
copilot counts queens and overseers as never army (copilot/races/zerg.py `non_army`), but the
game decides what F2 takes: docs/progress.md asked to check it in a game. Unattended:

  0 s    an idle drone; the rig selects it (the stand-in for the human's selection)
  2 s    4 zerglings          -> 4 s:   group 1 must hold 4
  5 s    1 roach, 2 queens    -> 6.5 s: group 1 holds 5, or 7 if F2 takes queens
  7 s    1 roach, 1 overseer  -> 9.5 s: 6 (+2 with the queens), +1 if F2 takes the overseer
  11 s   leave
(a roach comes with each: auto_group only acts when new army appears, and queens and overseers
are not army to the copilot.)

PASS: every check holds at least the copilot's army (4, 5, 6) and the drone is selected again.
What F2 took is reported (`queens_in_group`, `overseer_in_group`), not judged.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from s2clientprotocol import sc2api_pb2 as sc_pb
from s2clientprotocol import ui_pb2
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.group import ui_view

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

# (spawn time, what to spawn) and (check time, the copilot's army then)
SPAWNS: list[tuple[float, list[tuple[UnitTypeId, int]]]] = [
    (2.0, [(UnitTypeId.ZERGLING, 4)]),
    (5.0, [(UnitTypeId.ROACH, 1), (UnitTypeId.QUEEN, 2)]),
    (7.0, [(UnitTypeId.ROACH, 1), (UnitTypeId.OVERSEER, 1)]),
]
LEAVE_S = 11.0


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
        self.checks = [Check(4.0, 4), Check(6.5, 5), Check(9.5, 6)]
        self.spawned = 0
        self.selected = False
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        spot = bot.start_location.towards(bot.game_info.map_center, 8)
        await bot.client.debug_create_unit([(UnitTypeId.DRONE, 1, spot, player(bot.player_id))])

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t, me = bot.time, player(bot.player_id)
        spot = bot.start_location.towards(bot.game_info.map_center, 10)
        if not self.selected and t >= 0.5:
            select = ui_pb2.ActionSelectIdleWorker(type=ui_pb2.ActionSelectIdleWorker.Set)
            action = sc_pb.Action(action_ui=ui_pb2.ActionUI(select_idle_worker=select))
            await bot.client._execute(action=sc_pb.RequestAction(actions=[action]))
            self.selected = True
        if self.spawned < len(SPAWNS) and t >= SPAWNS[self.spawned][0]:
            units = SPAWNS[self.spawned][1]
            await bot.client.debug_create_unit([(kind, n, spot, me) for kind, n in units])
            self.spawned += 1
        for check in self.checks:
            if check.group is None and t >= check.at_s:
                check.group, check.selection = ui_view(bot, self.group)
                held = check.group is not None and check.group >= check.army
                check.ok = held and check.selection == ["DRONE"]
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

    def results(self) -> dict[str, Any]:
        first_ok = self.checks[0].group == self.checks[0].army
        ok = first_ok and all(c.ok for c in self.checks)
        return {
            "scenario": "zerg_group",
            "verdict": "PASS" if ok else "FAIL",
            "checks": [asdict(c) for c in self.checks],
            "select_army_took": self.found(),
        }


def run(cfg: Config, **_: object) -> int:
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "auto_group": {"enabled": True},
            "macro": {"idle_worker": {"mode": "off"}},  # the stand-in drone stays idle
        },
    )
    scenario = ZergGroupScenario(cfg.auto_group.group)
    outcome = run_copilot_game(
        cfg, realtime=False, run_prefix="scenario-zerg_group", scenario=scenario, game_time_limit=30
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[zerg_group] result: {results['verdict']}  select army took: {scenario.found()}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 1 if results["verdict"] != "PASS" else 0
