"""group: auto_group puts new army into control group 2, keeps group 1's units out of it, and
gives the human's selection back (unattended; Steven 2026-11-25, copilot/control/auto_group.py).

The synthetic human (scenarios/synthetic_human.py) plays the human's part: what it selects and
the group 1 it makes. Each stage is one thing it does, then the units that appear, then a check
of the groups (ObservationUI counts; the feature layer the runner turns on for auto_group) and
of its selection (the selected tags, raw `is_selected`):

  idle     an idle SCV selected; 4 marines (A)       -> group 2 = 4, group 1 empty, the SCV
  group1   it puts A in group 1 and in group 3 (Ctrl+1, Ctrl+3), selects the SCV again
                                                     -> group 2 = 0 (A stolen), group 1 = 4
  new      3 marines (B)                             -> group 2 = 3 (B), the SCV
  press1   it selects group 1 (A); 2 marauders (C)   -> group 2 = 5, A still selected (group 9
                                                        is empty after the steal: the Recall
                                                        must leave group 1 selected)
  press2   it selects group 2 (B, C); 1 siege tank   -> group 2 = 6, B and C still selected
  f2       it selects all army (F2); 1 marine (E)    -> group 2 = 7, all army selected
  mixed    all army but one (F2, then a deselect); 1 marine (F)
                                                     -> the copilot waits: group 2 still 7,
                                                        the same 10 selected
  after    the SCV again                             -> group 2 = 8, the SCV
  merge    it selects group 2 (8) and appends it to group 1 (2, then Shift+1); 1 marine (G)
                                                     -> group 2 = 1 (G), group 1 = 12, group 1
                                                        selected, without G, though group 1 is
                                                        now the whole army (Steven 2026-11-26)
  refill   the SCV; 3 marines (H)                    -> group 2 = 4, the SCV
  partial  it selects group 2 (4), Shift-clicks 2 out (one a step), appends the other 2 to
           group 1
                                                     -> group 2 = 2, group 1 = 14, group 1
                                                        selected

Group 1 must hold what the human put in it: A (4) from `group1` on, and what it appends
(merge, partial); the copilot never changes it. After a merge the selection is group 1: the
units he appended are in it, and the steal takes them out of group 9 too, so the copilot
leaves the group he just added to selected (copilot/control/auto_group.py, `restore`
"excluded"). Group 3 is measured, not
judged: the steal takes group 1's units out of every other group, so it is expected to empty.

The numbers are the config's (2026-11-29: chosen in the start window, or `copilot scenario
group --assist army_group=3`): "group 2" above is auto_group.group, "group 1" its
exclude_group, and "group 3" the first of OTHER_GROUPS none of auto_group's has (5 when the
copilot's is 3). scenario.json keeps the three (`groups`).

In the arena (scenarios/arena.py): no bases, no macro; the stand-in SCV and the army come where
our base was (the start location), and the camera follows them.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.arena import arena
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

# the human's other group (Ctrl+3 above): the first of these auto_group does not use
OTHER_GROUPS = (3, 5, 6, 7, 8, 0, 4, 2, 1)
STAGE_S = 3.5  # each stage: the human acts, units appear 0.5 s later, the check at the end
SPAWN_AFTER_S = 0.5


@dataclass
class Check:
    stage: str
    want_group: int  # units in the copilot's group (2)
    want_selected: str  # "scv", "group1", "before", "army", "same"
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
    more: tuple[str, ...] = ()  # and then, each once the last one's selection shows


STAGES = [
    Stage("idle", [(UnitTypeId.MARINE, 4)], 4, "scv", "select_scv"),
    Stage("group1", [], 0, "scv", "make_group1"),
    Stage("new", [(UnitTypeId.MARINE, 3)], 3, "scv", "none"),
    Stage("press1", [(UnitTypeId.MARAUDER, 2)], 5, "group1", "recall1"),
    Stage("press2", [(UnitTypeId.SIEGETANK, 1)], 6, "before", "recall2"),
    Stage("f2", [(UnitTypeId.MARINE, 1)], 7, "army", "select_army"),
    Stage("mixed", [(UnitTypeId.MARINE, 1)], 7, "same", "mixed"),
    Stage("after", [], 8, "scv", "select_scv"),
    Stage("merge", [(UnitTypeId.MARINE, 1)], 1, "group1", "recall2", ("append1",)),
    Stage("refill", [(UnitTypeId.MARINE, 3)], 4, "scv", "select_scv"),
    Stage("partial", [], 2, "group1", "recall2", ("deselect", "deselect", "append1")),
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
        self.phase = "act"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self.scv: int | None = None
        self.group1: frozenset[int] = frozenset()
        self.before: frozenset[int] = frozenset()  # the selection when the stage acted
        self.more = 0  # the stage's follow-up acts done
        self.known: set[int] = set()
        self.stats: dict[str, Any] = {}  # the copilot's auto_group counters at the end

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        spot = bot.start_location.towards(bot.game_info.map_center, 8)
        self.known = {u.tag for u in bot.all_own_units}
        await bot.client.debug_create_unit([(UnitTypeId.SCV, 1, spot, player(bot.player_id))])

    def army(self, bot: CopilotBot) -> frozenset[int]:
        return frozenset(
            u.tag
            for u in bot.units
            if u.type_id in {UnitTypeId.MARINE, UnitTypeId.MARAUDER, UnitTypeId.SIEGETANK}
        )

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        t = bot.time
        if self.scv is None:
            new = [u for u in bot.units(UnitTypeId.SCV) if u.tag not in self.known]
            if not new:
                return
            self.scv = new[0].tag
            self.since = t
        if self.index >= len(STAGES):
            g = bot.copilot.auto_group
            self.stats = {
                "done": g.done,
                "steals": g.steals,
                "skipped": dict(g.skipped),
                "selection_kept": g.selection_kept,
                "selection_changed": g.selection_changed,
                "merges": g.merges,
            }
            self.finished = True
            await bot.client.leave()
            return
        stage = STAGES[self.index]
        if self.phase == "act" and t - self.since >= 0.5:
            await self._act(bot, stage.act)
            self.phase, self.since = "spawn", t
        elif self.phase == "spawn" and self.more < len(stage.more):
            if t - self.since >= SPAWN_AFTER_S * (self.more + 1):
                await self._act(bot, stage.more[self.more])  # one at a time: the panel
                self.more += 1
        elif self.phase == "spawn" and t - self.since >= SPAWN_AFTER_S * (len(stage.more) + 1):
            self.before = selected_tags(bot)  # what the act selected (seen a step later)
            if stage.spawn:
                spot = bot.start_location.towards(bot.game_info.map_center, 10)
                me = player(bot.player_id)
                await bot.client.debug_create_unit([(k, n, spot, me) for k, n in stage.spawn])
            self.phase = "wait"
        elif self.phase == "wait" and t - self.since >= STAGE_S:
            self._check(bot, stage)
            self.index += 1
            self.phase, self.since, self.more = "act", t, 0

    async def _act(self, bot: CopilotBot, act: str) -> None:
        human = self.human
        assert human is not None
        steps: dict[str, Callable[[], Awaitable[None]]] = {
            "select_scv": human.select_idle_worker,
            "recall1": lambda: human.recall_group(self.exclude),
            "recall2": lambda: human.recall_group(self.group),
            "select_army": human.select_army,
        }
        if act == "make_group1":
            await human.select_army()
            await human.set_group(self.exclude)
            await human.set_group(self.other)
            await human.select_idle_worker()
            self.group1 = self.army(bot)
        elif act == "mixed":
            await human.select_army()
            await human.deselect(0)
        elif act == "deselect":  # Shift-click one out (two in one step: only one goes)
            await human.deselect(0)
        elif act == "append1":  # Shift+1: what it selected (seen now) joins group 1
            await human.append_group(self.exclude)
            self.group1 = self.group1 | selected_tags(bot)
        elif act in steps:
            await steps[act]()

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
            # the idle workers it selected (select_idle_worker All): the SCV, and any other
            # idle one (the one that built a depot stays idle: idle_worker is off)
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
        self.checks.append(check)
        print(
            f"[group] {stage.name}: group {self.group} {check.group} (want {stage.want_group}), "
            f"group {self.exclude} {check.group1}, group {self.other} {check.group3}, selected "
            f"{check.selected} ({'ok' if check.selection_ok else 'WRONG'}): "
            f"{'PASS' if check.ok else 'FAIL'}",
            flush=True,
        )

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
    groups = cfg.auto_group
    exclude = 1 if groups.exclude_group is None else groups.exclude_group
    used = {groups.group, exclude, groups.temp_group, groups.buildings_group}
    other = next(g for g in OTHER_GROUPS if g not in used)
    print(f"[group] groups: copilot {groups.group}, yours {exclude}, other {other}", flush=True)
    scenario = GroupScenario(groups.group, exclude, other)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-group",
        scenario=arena(scenario),
        game_time_limit=75,  # the merge stages (2026-11-26) in the arena
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[group] auto_group: {scenario.stats}")
    print(f"[group] group {other} after the steal: {results['group3_after_the_steal']} (was 4)")
    print(f"[group] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 1 if results["verdict"] != "PASS" else 0
