"""group: auto_group puts new army into control group 2, keeps group 1's units out of it, and
gives the human's selection back (unattended; Steven 2026-11-25, copilot/control/auto_group.py),
at a moment that closes no menu of his (2026-12-06, deviation 204).

The synthetic human (scenarios/synthetic_human.py) plays the human's part: what it selects and
the group 1 it makes. Each stage is what it does, the units that appear, then a check of the
groups (ObservationUI counts; the feature layer the runner turns on for auto_group) and of its
selection (the selected tags, raw `is_selected`). Its "nothing of the army" selection is a
barracks, clicked on the screen (a feature-layer click; an SCV until 2026-12-06: now an SCV
selected holds every update, `worker` below):

  idle     the barracks selected; 4 marines (A)      -> group 2 = 4, group 1 empty, the barracks
  group1   it puts A in group 1 and in group 3 (F2, Ctrl+1, Ctrl+3), clicks the barracks again
                                                     -> group 2 = 0 (A stolen), group 1 = 4
  new      3 marines (B)                             -> group 2 = 3 (B), the barracks
  press1   it selects group 1 (A); 2 marauders (C)   -> group 2 = 5, A still selected (group 9
                                                        is empty after the steal: the Recall
                                                        must leave group 1 selected)
  press2   it selects group 2 (B, C); 1 siege tank   -> group 2 = 6, B and C still selected
  f2       it selects all army (F2); 1 marine (E)    -> group 2 = 7, all army selected
  mixed    all army but one (F2, then a deselect); 1 marine (F)
                                                     -> the copilot waits: group 2 still 7,
                                                        the same 10 selected
  after    the barracks again                        -> group 2 = 8, the barracks
  worker   an idle SCV (Steven, 2026-12-06: his build menu closed); 2 marines (W), checked
           4.5 s later (past the pause rule's 3)     -> the copilot waits: group 2 still 8,
                                                        the SCV still selected
  release  the barracks again                        -> group 2 = 10 (W too), the barracks
  command  F2; 1 marine (K); 0.5 s later it orders the army to move, checked 1 s after that
                                                     -> group 2 = 11 before the pause rule's
                                                        3 s: right after his command, all
                                                        army selected
  merge    it selects group 2 (11) and appends it to group 1 (2, then Shift+1); 1 marine (G)
                                                     -> group 2 = 1 (G), group 1 = 15, group 1
                                                        selected, without G, though group 1 is
                                                        now the whole army (Steven 2026-11-26)
  refill   the barracks; 3 marines (H)               -> group 2 = 4, the barracks
  partial  it selects group 2 (4), Shift-clicks 2 out (one a step), appends the other 2 to
           group 1
                                                     -> group 2 = 2, group 1 = 17, group 1
                                                        selected
  tab      the Tab rule on (below); F2: marines, marauders and the tank (he may have pressed
           Tab); 1 marine (T), checked 4.5 s later (past the pause rule's 3)
                                                     -> the copilot waits: group 2 still 2, the
                                                        same 19 selected
  untab    the barracks again                        -> group 2 = 3 (T), the barracks

When: a selection of his with no command yet is the middle of something, so after one the
update comes `quiet_s` (3) later; the checks are 3.5 s after the units appear (WAIT_S), the
human's last act 0.5 s before them. `command` checks the other way: right after his command.
Tab (2026-12-09, deviation 236): giving the selection back puts his Tab subgroup back to the
first, so no update while more than one unit type is selected (`wait_while_mixed`). The stages
before `tab` measure how each selection comes back, most of them of several types, so they run
with that rule off (as before); `tab` turns it on.

Group 1 must hold what the human put in it: A (4) from `group1` on, and what it appends
(merge, partial); the copilot never changes it. After a merge the selection is group 1: the
units he appended are in it, and the steal takes them out of group 9 too, so the copilot
leaves the group he just added to selected (copilot/control/auto_group.py, `restore`
"excluded"). Group 3 is measured, not judged: the steal takes group 1's units out of every
other group, so it is expected to empty.

The numbers are the config's (2026-11-29: chosen in the start window, or `copilot scenario
group --assist army_group=3`): "group 2" above is auto_group.group, "group 1" its
exclude_group, and "group 3" the first of OTHER_GROUPS none of auto_group's has (5 when the
copilot's is 3). scenario.json keeps the three (`groups`), and auto_group's counts: updates,
the steps and updates that waited and why.

In the arena (scenarios/arena.py): no bases, no macro; the stand-in barracks, SCV and army come
where our base was (the start location), the camera on them.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.control.auto_group import TAB, WORKER
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import ArenaSetup, run_scenario

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

# the human's other group (Ctrl+3 above): the first of these auto_group does not use
OTHER_GROUPS = (3, 5, 6, 7, 8, 0, 4, 2, 1)
GAP_S = 0.5  # between the stage's steps: its acts (one at a time: the panel), the units
WAIT_S = 3.5  # after the units, the check: auto_group's pause (quiet_s 3) and a little
CLICK_TRIES = 40  # steps a click waits for the barracks on the screen (the camera moved to it)


@dataclass
class Check:
    stage: str
    want_group: int  # units in the copilot's group (2)
    want_selected: str  # "rax", "scv", "group1", "before", "army", "same"
    group: int | None = None
    group1: int | None = None
    group3: int | None = None
    selected: int = 0
    selection_ok: bool = False
    ok: bool = False
    note: str = ""


@dataclass
class Stage:
    name: str
    spawn: list[tuple[UnitTypeId, int]]
    want_group: int
    want_selected: str
    act: str  # what the human does first
    more: tuple[str, ...] = ()  # and then, each GAP_S after the last
    after: tuple[str, ...] = ()  # once the units came, each GAP_S after the last
    wait_s: float = WAIT_S  # from the units (or the last act after them) to the check


STAGES = [
    Stage("idle", [(UnitTypeId.MARINE, 4)], 4, "rax", "click_rax"),
    Stage("group1", [], 0, "rax", "make_group1"),
    Stage("new", [(UnitTypeId.MARINE, 3)], 3, "rax", "none"),
    Stage("press1", [(UnitTypeId.MARAUDER, 2)], 5, "group1", "recall1"),
    Stage("press2", [(UnitTypeId.SIEGETANK, 1)], 6, "before", "recall2"),
    Stage("f2", [(UnitTypeId.MARINE, 1)], 7, "army", "select_army"),
    Stage("mixed", [(UnitTypeId.MARINE, 1)], 7, "same", "mixed"),
    Stage("after", [], 8, "rax", "click_rax"),
    # Steven, 2026-12-06: an SCV selected (his build menu may be open): nothing until it changes
    Stage("worker", [(UnitTypeId.MARINE, 2)], 8, "scv", "select_scv", wait_s=4.5),
    Stage("release", [], 10, "rax", "click_rax"),
    # right after his command (1 s after it, 2 s after his F2: before quiet_s)
    Stage("command", [(UnitTypeId.MARINE, 1)], 11, "army", "select_army", (), ("move",), 1.0),
    Stage("merge", [(UnitTypeId.MARINE, 1)], 1, "group1", "recall2", ("append1",)),
    Stage("refill", [(UnitTypeId.MARINE, 3)], 4, "rax", "click_rax"),
    Stage("partial", [], 2, "group1", "recall2", ("deselect", "deselect", "append1")),
    # Tab (2026-12-09): several types selected, nothing until one type (or a building) is
    Stage("tab", [(UnitTypeId.MARINE, 1)], 2, "before", "tab_on", wait_s=4.5),
    Stage("untab", [], 3, "rax", "click_rax"),
]


def ui_counts(bot: CopilotBot) -> dict[int, int]:
    return {g.control_group_index: g.count for g in bot.state.observation.ui_data.groups}


def ui_view(bot: CopilotBot, group: int) -> tuple[int | None, list[str]]:
    """Group `group`'s count and the selected unit types (zerg_group uses it)."""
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


def selected_tags(bot: CopilotBot) -> frozenset[int]:
    return frozenset(u.tag for u in bot.all_own_units if u.is_selected)


class GroupScenario:
    def __init__(self, group: int, exclude: int, other: int = 3) -> None:
        self.group = group
        self.exclude = exclude
        self.other = other  # the human's other group, to see what the steal leaves of it
        self.checks: list[Check] = []
        self.index = 0
        self.plan: list[str] = []  # the stage's steps left: acts, "spawn", acts, "check"
        self.since = 0.0  # when the last step was done
        self.tries = 0  # the steps the current act has waited (a click)
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.scv: int | None = None
        self.rax: int | None = None
        self.group1: frozenset[int] = frozenset()
        self.before: frozenset[int] = frozenset()  # the selection when the units came
        self.known: set[int] = set()
        self.stats: dict[str, Any] = {}  # the copilot's auto_group counters at the end
        self.notes: list[str] = []

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        me = player(bot.player_id)
        start, middle = bot.start_location, bot.game_info.map_center
        self.known = {u.tag for u in bot.all_own_units}
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.SCV, 1, start.towards(middle, 8), me),
                (UnitTypeId.BARRACKS, 1, start.towards(middle, 4), me),
            ]
        )
        await bot.client.move_camera(start.towards(middle, 7))

    def army(self, bot: CopilotBot) -> frozenset[int]:
        return frozenset(
            u.tag
            for u in bot.units
            if u.type_id in {UnitTypeId.MARINE, UnitTypeId.MARAUDER, UnitTypeId.SIEGETANK}
        )

    def _stage_plan(self, stage: Stage) -> list[str]:
        return [stage.act, *stage.more, "spawn", *stage.after, "check"]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        t = bot.time
        if self.scv is None or self.rax is None:
            new = [u for u in bot.all_own_units if u.tag not in self.known]
            self.scv = next((u.tag for u in new if u.type_id == UnitTypeId.SCV), None)
            self.rax = next((u.tag for u in new if u.type_id == UnitTypeId.BARRACKS), None)
            self.since = t
            return
        if self.index >= len(STAGES):
            await self._finish(bot)
            return
        stage = STAGES[self.index]
        if not self.plan:
            self.plan = self._stage_plan(stage)
        step = self.plan[0]
        gap = stage.wait_s if step == "check" else GAP_S
        if t - self.since < gap:
            return
        if step == "spawn":
            self.before = selected_tags(bot)  # what the acts selected (seen a step later)
            if stage.spawn:
                spot = bot.start_location.towards(bot.game_info.map_center, 10)
                me = player(bot.player_id)
                await bot.client.debug_create_unit([(k, n, spot, me) for k, n in stage.spawn])
        elif step == "check":
            self._check(bot, stage)
            self.index += 1
        elif not await self._act(bot, step):
            return  # not yet (the barracks not on the screen): again next step
        self.plan.pop(0)
        self.since, self.tries = t, 0

    async def _finish(self, bot: CopilotBot) -> None:
        g = bot.copilot.auto_group
        self.stats = {
            "done": g.done,
            "steals": g.steals,
            "skipped": dict(g.skipped),
            "waited": dict(g.waited),
            "selection_kept": g.selection_kept,
            "selection_changed": g.selection_changed,
            "merges": g.merges,
        }
        self.finished = True
        await bot.client.leave()

    async def _act(self, bot: CopilotBot, act: str) -> bool:
        """Do it; False: not now (try again next step)."""
        human = self.human
        assert human is not None
        steps: dict[str, Callable[[], Awaitable[None]]] = {
            "select_scv": human.select_idle_worker,
            "recall1": lambda: human.recall_group(self.exclude),
            "recall2": lambda: human.recall_group(self.group),
            "select_army": human.select_army,
        }
        if act in ("click_rax", "make_group1"):
            return await self._click_rax(bot, act)
        if act == "mixed":
            await human.select_army()
            await human.deselect(0)
        elif act == "tab_on":  # the Tab rule on (the default; off for the stages before), F2
            bot.copilot.auto_group.wait_mixed = True
            await human.select_army()
        elif act == "deselect":  # Shift-click one out (two in one step: only one goes)
            await human.deselect(0)
        elif act == "append1":  # Shift+1: what it selected (seen now) joins group 1
            await human.append_group(self.exclude)
            self.group1 = self.group1 | selected_tags(bot)
        elif act == "move":  # a command of his: the army it selected, a few steps on
            point = bot.start_location.towards(bot.game_info.map_center, 12)
            await human.move(selected_tags(bot), point)
        elif act in steps:
            await steps[act]()
        return True

    async def _click_rax(self, bot: CopilotBot, act: str) -> bool:
        """Click the barracks (make_group1: first F2, Ctrl+1, Ctrl+3; all in one step, so the
        selection seen next is the barracks again). Not on the screen: the camera to it."""
        human = self.human
        assert human is not None
        if human.on_screen(UnitTypeId.BARRACKS) is None:
            rax = bot.structures.find_by_tag(self.rax) if self.rax is not None else None
            if self.tries == 0 and rax is not None:
                await bot.client.move_camera(rax.position)
            self.tries += 1
            if self.tries < CLICK_TRIES:
                return False
            self.notes.append(f"{act}: the barracks was not on the screen")
            return True
        if act == "make_group1":
            await human.select_army()
            await human.set_group(self.exclude)
            await human.set_group(self.other)
            self.group1 = self.army(bot)
        await human.click(UnitTypeId.BARRACKS)
        return True

    def _check(self, bot: CopilotBot, stage: Stage) -> None:
        counts = ui_counts(bot)
        now = selected_tags(bot)
        check = Check(stage.name, stage.want_group, stage.want_selected)
        check.group = counts.get(self.group, 0)
        check.group1 = counts.get(self.exclude, 0)
        check.group3 = counts.get(self.other, 0)
        check.selected = len(now)
        alive = {t for t in self.before if t in {u.tag for u in bot.all_own_units}}
        wants: dict[str, set[int]] = {
            "rax": {self.rax} if self.rax is not None else set(),
            # the idle workers it selected (select_idle_worker All): the SCV, and any other
            # idle one
            "scv": alive if self.scv in alive else {self.scv} if self.scv is not None else set(),
            "group1": set(self.group1),
            "before": alive,
            "same": alive,
            "army": set(self.army(bot)),
        }
        want = wants[stage.want_selected]
        check.selection_ok = set(now) == want
        # group 1 is empty until the human makes it, then always A
        group1_ok = check.group1 == (0 if stage.name == "idle" else len(self.group1))
        check.ok = check.group == stage.want_group and check.selection_ok and group1_ok
        if not check.selection_ok:
            check.note = f"selected {sorted(now)}, want {sorted(want)}"
        if stage.name == "worker" and not bot.copilot.auto_group.skipped.get(WORKER):
            check.ok, check.note = False, "no step waited for the worker"
        if stage.name == "tab" and not bot.copilot.auto_group.skipped.get(TAB):
            check.ok, check.note = False, "no step waited for the mixed selection"
        self.checks.append(check)
        print(
            f"[group] {stage.name} ({bot.time:.1f}s): group {self.group} {check.group} (want "
            f"{stage.want_group}), group {self.exclude} {check.group1}, group {self.other} "
            f"{check.group3}, selected {check.selected} "
            f"({'ok' if check.selection_ok else 'WRONG'}): {'PASS' if check.ok else 'FAIL'}",
            flush=True,
        )

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the results (a game error fails them there)."""
        return self.results()

    def results(self) -> dict[str, Any]:
        ok = len(self.checks) == len(STAGES) and all(c.ok for c in self.checks)
        group3 = next((c.group3 for c in self.checks if c.stage == "group1"), None)
        return {
            "scenario": "group",
            "verdict": "PASS" if ok else "FAIL",
            "checks": [asdict(c) for c in self.checks],
            "group3_after_the_steal": group3,  # 4 at Ctrl+3: what the steal left of it
            "groups": {"group": self.group, "exclude": self.exclude, "other": self.other},
            "auto_group": self.stats,
            "notes": self.notes,
        }


def run(cfg: Config, **_: object) -> int:
    cfg = with_overrides(
        cfg,
        {
            "game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            # the Tab rule off until the `tab` stage (the docstring), as before 2026-12-09
            "auto_group": {"enabled": True, "wait_while_mixed": False},
            "macro": {"idle_worker": {"mode": "off"}},  # the stand-in SCV stays idle
        },
    )
    groups = cfg.auto_group
    exclude = 1 if groups.exclude_group is None else groups.exclude_group
    used = {groups.group, exclude, groups.temp_group, groups.buildings_group}
    other = next(g for g in OTHER_GROUPS if g not in used)
    print(f"[group] groups: spotter {groups.group}, yours {exclude}, other {other}", flush=True)
    scenario = GroupScenario(groups.group, exclude, other)
    # 120 s: 16 stages of 4.5-6 s each (the pause rule's waits, 2026-12-06) in the arena
    return run_scenario(cfg, "group", scenario, 120, arena=ArenaSetup(), show=show)


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields: auto_group's counts, the other group after the steal."""
    other = results.get("groups", {}).get("other")
    after = results.get("group3_after_the_steal")
    lines = [f"auto_group: {results.get('auto_group')}", f"group {other} after the steal: {after}"]
    return lines + [f"note: {n}" for n in results.get("notes", [])]
