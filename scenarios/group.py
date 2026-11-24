"""group: auto_group puts all army into control group 1 and gives the selection back (unattended).

  0 s   an idle SCV; the rig selects it (select_idle_worker): the stand-in for the human's
        selection (the rig's own UI action, not the copilot's)
  2 s   4 marines        -> group 1 must hold 4, the SCV must still be the selection
  5 s   2 marauders + 1 siege tank -> group 1 must hold 7, the selection still the SCV
 10 s   leave

Checks read ObservationUI (the feature layer the runner turns on for auto_group): group 1's
count, and what is selected. The SCVs never go into group 1.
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

if TYPE_CHECKING:
    from copilot.bot import CopilotBot


@dataclass
class Check:
    at_s: float
    want_group: int
    group: int | None = None
    selection: list[str] = field(default_factory=list)
    ok: bool = False


def ui_view(bot: CopilotBot, group: int) -> tuple[int | None, list[str]]:
    ui = bot.state.observation.ui_data
    count = next((g.count for g in ui.groups if g.control_group_index == group), None)
    panel = ui.WhichOneof("panel")
    if panel == "multi":
        selected = [UnitTypeId(u.unit_type).name for u in ui.multi.units]
    elif panel is not None:
        selected = [UnitTypeId(getattr(ui, panel).unit.unit_type).name]
    else:
        selected = []
    return count, selected


class GroupScenario:
    def __init__(self, group: int) -> None:
        self.group = group
        self.checks = [Check(4.0, 4), Check(8.5, 7)]
        self.stage = 0
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        spot = bot.start_location.towards(bot.game_info.map_center, 8)
        await bot.client.debug_create_unit([(UnitTypeId.SCV, 1, spot, player(bot.player_id))])

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        me = player(bot.player_id)
        spot = bot.start_location.towards(bot.game_info.map_center, 10)
        if self.stage == 0 and t >= 0.5:
            select = ui_pb2.ActionSelectIdleWorker(type=ui_pb2.ActionSelectIdleWorker.Set)
            action = sc_pb.Action(action_ui=ui_pb2.ActionUI(select_idle_worker=select))
            await bot.client._execute(action=sc_pb.RequestAction(actions=[action]))
            self.stage = 1
        elif self.stage == 1 and t >= 2.0:
            await bot.client.debug_create_unit([(UnitTypeId.MARINE, 4, spot, me)])
            self.stage = 2
        elif self.stage == 3 and t >= 5.0:
            await bot.client.debug_create_unit(
                [(UnitTypeId.MARAUDER, 2, spot, me), (UnitTypeId.SIEGETANK, 1, spot, me)]
            )
            self.stage = 4
        for i, check in enumerate(self.checks):
            if check.group is None and t >= check.at_s:
                check.group, check.selection = ui_view(bot, self.group)
                check.ok = check.group == check.want_group and check.selection == ["SCV"]
                print(
                    f"[group] {check.at_s:.0f} s: group {self.group} holds {check.group} "
                    f"(want {check.want_group}), selected {check.selection}",
                    flush=True,
                )
                self.stage = max(self.stage, 3 if i == 0 else 5)
        if t >= 10.0:
            self.finished = True
            await bot.client.leave()

    def results(self) -> dict[str, Any]:
        ok = all(c.ok for c in self.checks)
        return {
            "scenario": "group",
            "verdict": "PASS" if ok else "FAIL",
            "checks": [asdict(c) for c in self.checks],
        }


def run(cfg: Config, **_: object) -> int:
    cfg = with_overrides(
        cfg,
        {
            "game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "auto_group": {"enabled": True},
            "macro": {"idle_worker": {"mode": "off"}},  # the stand-in SCV stays idle
        },
    )
    scenario = GroupScenario(cfg.auto_group.group)
    outcome = run_copilot_game(
        cfg, realtime=False, run_prefix="scenario-group", scenario=scenario, game_time_limit=30
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[group] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 1 if results["verdict"] != "PASS" else 0
