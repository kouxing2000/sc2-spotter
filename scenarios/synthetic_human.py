"""A synthetic human for unattended co-control tests (2026-11-22, Steven away for the night: the
【需人工】 take-back drills become scripted scenarios; docs/progress.md deviation 72).

It orders OUR units the way the human does, and is the one documented exception to rule 4 ("only
the CommandLedger sends commands"): the copilot's own code never imports it, and its commands
deliberately bypass the ledger. S3: the bot's raw commands and the human's look the same in the
observation's actions; only the ledger tells them apart. So a command sent here, outside the
ledger, comes back unmatched and the IntentDetector takes it for a human command, exactly as it
would take Steven's. That is what the scenarios test (scenarios/cocontrol.py).

  order(tags, ability, target, queue)  a unit command, the same as the human's: one raw
                                       action for all tags (as a box selection sends it), so
                                       three or more tags at once are a group order; units or
                                       structures (train at a gateway, warp in, a queen)
  move / right_click                   MOVE_MOVE to a point / SMART on a unit or a point
  select_army / recall_group / select_idle_worker / deselect   selection only (UI actions, no
                                       command)
  set_group                            Ctrl+number (Ctrl+Alt+number with `steal`)

Guards: it refuses to exist outside a scenario run (`bot.scenario` set, not `interactive`), it
lives in scenarios/ (the test rig, never imported by copilot/: tests/test_rules_static.py), and
it uses no OS input (rule 6): only the API, like the rest of the rig.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.position import Point2

if TYPE_CHECKING:
    from copilot.bot import CopilotBot


class NotATestRun(RuntimeError):
    """The synthetic human was asked for outside a scenario run."""


class SyntheticHuman:
    def __init__(self, bot: CopilotBot) -> None:
        if bot.scenario is None or bot.interactive:
            raise NotATestRun(
                "the synthetic human only runs inside an unattended scenario (copilot scenario)"
            )
        self.bot = bot
        self.sent: list[dict[str, Any]] = []  # what it did, for the scenario's report

    # ------------------------------------------------------------ unit commands

    async def order(
        self,
        tags: Iterable[int],
        ability: AbilityId,
        target: Point2 | int | None = None,
        queue: bool = False,
    ) -> int:
        """One raw command for all these own units, outside the ledger, the way a box-selected
        human order arrives: one ActionRawUnitCommand with every tag and `queue_command`.
        (burnysc2's own combining splits MOVE into one action per unit: cocontrol run 1.)
        Returns how many units were ordered."""
        from s2clientprotocol import raw_pb2 as raw_pb
        from s2clientprotocol import sc2api_pb2 as sc_pb

        bot = self.bot
        wanted = set(tags)
        # all own units, structures too: a human also trains at a gateway, warps in at a
        # warpgate, queues a queen at a hatchery (bot.units leaves structures out)
        units = sorted(u.tag for u in bot.all_own_units if u.tag in wanted)
        if not units:
            return 0
        cmd = raw_pb.ActionRawUnitCommand(
            ability_id=ability.value, unit_tags=units, queue_command=queue
        )
        if isinstance(target, int):
            cmd.target_unit_tag = target
        elif target is not None:
            cmd.target_world_space_pos.x, cmd.target_world_space_pos.y = target.x, target.y
        # Deliberately not the ledger (module docstring): this is the human's hand.
        action = sc_pb.Action(action_raw=raw_pb.ActionRaw(unit_command=cmd))  # rule 4 exception
        await bot.client._execute(action=sc_pb.RequestAction(actions=[action]))
        self.sent.append(
            {
                "loop": bot.state.game_loop,
                "ability": ability.name,
                "tags": units,
                "target": target if isinstance(target, int) else _point(target),
                "queue": queue,
            }
        )
        return len(units)

    async def move(self, tags: Iterable[int], point: Point2) -> int:
        return await self.order(tags, AbilityId.MOVE_MOVE, point)

    async def right_click(self, tags: Iterable[int], target: Point2 | int) -> int:
        return await self.order(tags, AbilityId.SMART, target)

    # ------------------------------------------------------------ selection only

    async def select_army(self) -> None:
        from s2clientprotocol import ui_pb2

        await self._ui(ui_pb2.ActionUI(select_army=ui_pb2.ActionSelectArmy(selection_add=False)))

    async def recall_group(self, index: int) -> None:
        from s2clientprotocol import ui_pb2

        group = ui_pb2.ActionControlGroup
        await self._ui(
            ui_pb2.ActionUI(control_group=group(action=group.Recall, control_group_index=index))
        )

    async def set_group(self, index: int, steal: bool = False) -> None:
        """Ctrl+number (or Ctrl+Alt+number, `steal`): the group := the selection."""
        from s2clientprotocol import ui_pb2

        group = ui_pb2.ActionControlGroup
        kind = group.SetAndSteal if steal else group.Set
        await self._ui(ui_pb2.ActionUI(control_group=group(action=kind, control_group_index=index)))

    async def append_group(self, index: int) -> None:
        """Shift+number: the selection is added to the group (what was in it stays)."""
        from s2clientprotocol import ui_pb2

        group = ui_pb2.ActionControlGroup
        await self._ui(
            ui_pb2.ActionUI(control_group=group(action=group.Append, control_group_index=index))
        )

    async def deselect(self, panel_index: int) -> None:
        """Shift+click on one unit of the selection panel: it leaves the selection."""
        from s2clientprotocol import ui_pb2

        panel = ui_pb2.ActionMultiPanel
        await self._ui(
            ui_pb2.ActionUI(multi_panel=panel(type=panel.DeselectUnit, unit_index=panel_index))
        )

    async def select_units(self, tags: Iterable[int]) -> None:
        """A click on these units (one type; any owner's): a raw autocast toggle of SMART,
        which selects them only when the game started with raw_affects_selection on (auto_group
        buildings; spike S9) and changes nothing else."""
        from s2clientprotocol import raw_pb2 as raw_pb
        from s2clientprotocol import sc2api_pb2 as sc_pb

        toggle = raw_pb.ActionRawToggleAutocast(ability_id=AbilityId.SMART.value, unit_tags=tags)
        action = sc_pb.Action(action_raw=raw_pb.ActionRaw(toggle_autocast=toggle))
        await self.bot.client._execute(action=sc_pb.RequestAction(actions=[action]))
        self.sent.append({"loop": self.bot.state.game_loop, "ui": "select_units"})

    async def select_idle_worker(self) -> None:
        from s2clientprotocol import ui_pb2

        idle = ui_pb2.ActionSelectIdleWorker
        await self._ui(ui_pb2.ActionUI(select_idle_worker=idle(type=idle.All)))

    async def _ui(self, action: Any) -> None:
        from s2clientprotocol import sc2api_pb2 as sc_pb

        await self.bot.client._execute(
            action=sc_pb.RequestAction(actions=[sc_pb.Action(action_ui=action)])
        )
        kind = action.WhichOneof("action")
        self.sent.append({"loop": self.bot.state.game_loop, "ui": kind})


def _point(p: Point2 | None) -> tuple[float, float] | None:
    return (round(p.x, 2), round(p.y, 2)) if p is not None else None
