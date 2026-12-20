"""building_group: auto_group puts each new production building into group 4 and gives the
human's selection back every step, while the copilot's other commands go on (unattended;
Steven 2026-11-29, spike S9, copilot/control/auto_group.py `buildings`).

With `auto_group.buildings` on the game starts with raw_affects_selection, so every command the
copilot sends would select its units; the ledger's sink wraps each step's commands to give the
selection back (SelectionWrap). A normal start (macro on: workers, supply, the build's steps;
2 idle workers come each stage for idle_worker), plus a debug army. The synthetic human
(scenarios/synthetic_human.py) holds a selection in each stage, then production buildings of
the race played appear; every step until the stage ends, everything selected (raw
`is_selected`, any owner) must be what it was:

  units     3 army units                              (Set 9 / Recall 9)
  townhall  his townhall, a building                  (Set 9 / Recall 9)
  nothing   a selected unit killed: nothing           (a select toggle on no unit)
  neutral   a mineral field (an enemy's unit the same way: S9) (a select toggle on it)
  group1    his group 1 (2 units), and a new army unit: auto_group's army update and its
            steal in the same steps                    (Set 9 / Recall 9)
  mixed     an army unit and a building at once (his group 6): one raw command cannot select
            that, the group can                        (Set 9 / Recall 9)
  worker    an SCV of his                              (Set 9 / Recall 9)
  release   his townhall again, no new building

and at each stage's end group 4 holds every finished production building, but in `mixed` and
`worker`: there the buildings' update waits (2026-12-09, deviation 235: giving the selection
back resets his command card, an SCV's build menu, and his Tab subgroup; the army update's
rules, copilot/control/auto_group.py `_busy`), so group 4 holds what it had before them and
the copilot's record says why it waited ("mixed selection", "worker selected"); `release` puts
them in. A selection of his is the middle of something, so the update comes quiet_s (3) after
his last act: each stage's check ends 4 s after it. Group 9 (the wrap's) had 3 of his units:
measured, not judged (its old content is lost: the config says so).
`--race`: the race played (its production buildings; default terran). `--realtime`: in real
time (each request is one game loop there too).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.control.auto_group import TAB
from copilot.control.auto_group import WORKER as WORKER_SELECTED
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

STAGE_S = 3.5  # each stage: the human acts, buildings appear, checked until the end
ACT_GAP_S = 0.4  # between the human's acts (the panel shows each before the next)
SETTLE_S = 0.5  # after the last act: what is selected now is what must stay
ARMY_N = 8
PRODUCTION = {
    "terran": [
        "BARRACKS",
        "BARRACKS",
        "FACTORY",
        "STARPORT",
        "BARRACKS",
        "FACTORY",
        "STARPORT",
        "BARRACKS",
    ],
    "protoss": [
        "GATEWAY",
        "GATEWAY",
        "ROBOTICSFACILITY",
        "STARGATE",
        "GATEWAY",
        "ROBOTICSFACILITY",
        "STARGATE",
        "GATEWAY",
    ],
    "zerg": ["HATCHERY", "HATCHERY", "LAIR", "HIVE", "HATCHERY", "LAIR", "HATCHERY", "HATCHERY"],
}
ARMY = {"terran": UnitTypeId.MARINE, "protoss": UnitTypeId.ZEALOT, "zerg": UnitTypeId.ROACH}
WORKER = {"terran": UnitTypeId.SCV, "protoss": UnitTypeId.PROBE, "zerg": UnitTypeId.DRONE}
IDLE_WORKERS = 2  # each stage: idle_worker sends them to mine while the selection is held


@dataclass
class Stage:
    name: str
    acts: tuple[str, ...]
    buildings: int  # how many appear
    army: int = 0  # army units that appear with them
    waits: str = ""  # the buildings' update waits for this ("": it goes)


STAGES = [
    Stage("units", ("select_three",), 2),
    Stage("townhall", ("select_townhall",), 1),
    Stage("nothing", ("select_last", "kill_last"), 1),
    Stage("neutral", ("select_mineral",), 1),
    Stage("group1", ("recall1",), 1, army=1),
    Stage(
        "mixed", ("select_one", "append6", "select_building", "append6", "recall6"), 1, waits=TAB
    ),
    Stage("worker", ("select_worker",), 1, waits=WORKER_SELECTED),
    Stage("release", ("select_townhall",), 0),
]


@dataclass
class Check:
    stage: str
    want: list[int] = field(default_factory=list)  # what was selected once the acts settled
    act_ok: bool = False  # and it is what the stage meant to select
    steps: int = 0  # steps checked
    changed: int = 0  # of them, with another selection
    first_change: dict[str, Any] | None = None
    group4: int = 0
    want_group4: int = 0
    waits: str = ""  # the reason the buildings' update must wait for ("": none)
    waited_steps: int = 0  # the steps it waited for that reason while checking
    commands: int = 0  # the copilot's commands sent while checking
    ok: bool = False


def selected_any(bot: CopilotBot) -> frozenset[int]:
    return frozenset(u.tag for u in bot.all_units if u.is_selected)


def free_spots(bot: CopilotBot, n: int) -> list[Point2]:
    """n spots near the base, 7 apart, each with a 5 x 5 footprint in the placement grid and
    nothing within 6 (a hatchery fits; debug_create_unit puts it there)."""
    start = bot.start_location
    center = start.towards(bot.game_info.map_center, 9)
    cx, cy = round(center.x) + 0.5, round(center.y) + 0.5
    grid = sorted(
        (Point2((cx + dx, cy + dy)) for dx in range(-21, 22, 7) for dy in range(-21, 22, 7)),
        key=lambda p: p.distance_to(center),
    )
    near = [u.position for u in bot.all_units]
    out: list[Point2] = []
    for p in grid:
        if p.distance_to(start) < 8 or any(q.distance_to(p) < 6 for q in [*near, *out]):
            continue
        cells = [Point2((p.x + i, p.y + j)) for i in range(-2, 3) for j in range(-2, 3)]
        if all(bot.in_placement_grid(c) for c in cells):
            out.append(p)
        if len(out) == n:
            break
    return out


class BuildingGroupScenario:
    def __init__(self, race: str) -> None:
        self.race = race
        self.human: SyntheticHuman | None = None
        self.checks: list[Check] = []
        self.index = 0
        self.phase = "setup"
        self.since = 0.0
        self.acted = 0
        self.army: list[int] = []
        self.mineral = 0  # the neutral stage's
        self.spots: list[Point2] = []
        self.spawned_buildings = 0
        self.check: Check | None = None
        self.commands_at = 0
        self.finished = False
        self.setup_acts = 0
        self.stats: dict[str, Any] = {}
        self.known: set[int] = set()
        self.worker = 0  # the worker stage's
        self.settled = 0  # group 4's count at the end of the last stage that did not wait
        self.skips_at = 0  # the waiting reason's skipped steps when the check began

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        self.known = {u.tag for u in bot.all_units}
        me = player(bot.player_id)
        spot = bot.start_location.towards(bot.game_info.map_center, 5)
        await bot.client.debug_create_unit([(ARMY[self.race], ARMY_N, spot, me)])
        self.mineral = bot.mineral_field.closest_to(bot.start_location).tag
        await bot.client.debug_minerals()  # the copilot's macro spends: commands every step
        self.spots = free_spots(bot, sum(s.buildings for s in STAGES))

    def production(self, bot: CopilotBot) -> int:
        types = set(bot.cfg.auto_group.building_types)
        return sum(1 for u in bot.structures if u.type_id.name in types and u.build_progress >= 1.0)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        t = bot.time
        if self.phase == "setup":
            await self._setup(bot, t)
            return
        if self.index >= len(STAGES):
            await self._finish(bot)
            return
        stage = STAGES[self.index]
        if self.phase == "act" and t - self.since >= ACT_GAP_S * (self.acted + 1):
            await self._act(bot, stage.acts[self.acted])
            self.acted += 1
            if self.acted == len(stage.acts):
                self.phase, self.since = "settle", t
        elif self.phase == "settle" and t - self.since >= SETTLE_S:
            self.check = Check(stage.name, want=sorted(selected_any(bot)), waits=stage.waits)
            self.check.act_ok = set(self.check.want) == self._meant(bot, stage)
            self.commands_at = bot.copilot.ledger.stats.issued
            self.skips_at = bot.copilot.auto_group.buildings_due.skipped.get(stage.waits, 0)
            await self._spawn(bot, stage)
            self.phase, self.since = "check", t
        elif self.phase == "check" and self.check is not None:
            self._check_step(bot)
            if t - self.since >= STAGE_S:
                self._end_stage(bot)
                self.index += 1
                self.phase, self.since, self.acted = "act", t, 0

    async def _setup(self, bot: CopilotBot, t: float) -> None:
        """His group 1 (2 army units) and group 9 (3 more), once the army is there."""
        human = self.human
        assert human is not None
        if not self.army:
            kind = ARMY[self.race]
            army = sorted(u.tag for u in bot.units(kind) if u.tag not in self.known)
            if len(army) < ARMY_N:
                return
            self.army, self.since = army, t
            return
        if t - self.since < ACT_GAP_S * (self.setup_acts + 1):
            return
        steps: list[Callable[[], Awaitable[None]]] = [
            lambda: human.select_units(self.army[0:2]),
            lambda: human.set_group(1),
            lambda: human.select_units(self.army[2:5]),
            lambda: human.set_group(9),
        ]
        if self.setup_acts < len(steps):
            await steps[self.setup_acts]()
            self.setup_acts += 1
            return
        self.phase, self.since = "act", t

    def _meant(self, bot: CopilotBot, stage: Stage) -> set[int]:
        townhall = min((u.tag for u in bot.townhalls), default=0)
        building = self._first_building(bot)
        meant: dict[str, set[int]] = {
            "units": set(self.army[2:5]),
            "townhall": {townhall},
            "nothing": set(),
            "neutral": {self.mineral},
            "group1": set(self.army[0:2]),
            "mixed": {self.army[5], building} if building else set(),
            "worker": {self.worker},
            "release": {townhall},
        }
        return meant[stage.name]

    def _first_building(self, bot: CopilotBot) -> int:
        types = set(PRODUCTION[self.race])
        return min((u.tag for u in bot.structures if u.type_id.name in types), default=0)

    async def _act(self, bot: CopilotBot, act: str) -> None:
        human = self.human
        assert human is not None
        townhall = min((u.tag for u in bot.townhalls), default=0)
        if act == "select_worker":  # one on minerals (one on gas goes into the refinery)
            fields = {m.tag for m in bot.mineral_field}
            miners = [
                u.tag
                for u in bot.workers
                if u._proto.orders and u._proto.orders[0].target_unit_tag in fields
            ]
            self.worker = min(miners or [u.tag for u in bot.workers], default=0)
        steps: dict[str, Callable[[], Awaitable[None]]] = {
            "select_three": lambda: human.select_units(self.army[2:5]),
            "select_townhall": lambda: human.select_units([townhall]),
            "select_last": lambda: human.select_units([self.army[ARMY_N - 1]]),
            "kill_last": lambda: bot.client.debug_kill_unit([self.army[ARMY_N - 1]]),
            "select_mineral": lambda: human.select_units([self.mineral]),
            "recall1": lambda: human.recall_group(1),
            "select_one": lambda: human.select_units([self.army[5]]),
            "select_building": lambda: human.select_units([self._first_building(bot)]),
            "append6": lambda: human.append_group(6),
            "recall6": lambda: human.recall_group(6),
            "select_worker": lambda: human.select_units([self.worker]),
        }
        await steps[act]()

    async def _spawn(self, bot: CopilotBot, stage: Stage) -> None:
        me = player(bot.player_id)
        out: list[tuple[UnitTypeId, int, Point2, Any]] = []
        for _ in range(stage.buildings):
            n = self.spawned_buildings
            if n < len(self.spots):
                kind = UnitTypeId[PRODUCTION[self.race][n]]
                out.append((kind, 1, self.spots[n], me))
            self.spawned_buildings += 1
        if stage.army:
            spot = bot.start_location.towards(bot.game_info.map_center, 5)
            out.append((ARMY[self.race], stage.army, spot, me))
        idle = bot.start_location.towards(bot.game_info.map_center, 3)
        out.append((WORKER[self.race], IDLE_WORKERS, idle, me))
        if out:
            await bot.client.debug_create_unit(out)

    def _check_step(self, bot: CopilotBot) -> None:
        check = self.check
        assert check is not None
        now = selected_any(bot)
        check.steps += 1
        if now != set(check.want):
            check.changed += 1
            if check.first_change is None:
                check.first_change = {"loop": bot.state.game_loop, "selected": sorted(now)}

    def _end_stage(self, bot: CopilotBot) -> None:
        check = self.check
        assert check is not None
        groups = {g.control_group_index: g.count for g in bot.state.observation.ui_data.groups}
        check.group4 = groups.get(bot.cfg.auto_group.buildings_group or 4, 0)
        skipped = bot.copilot.auto_group.buildings_due.skipped
        if check.waits:  # what it had before: the new ones wait (deviation 235)
            check.want_group4 = self.settled
            check.waited_steps = skipped.get(check.waits, 0) - self.skips_at
        else:
            check.want_group4 = self.settled = self.production(bot)
        check.commands = bot.copilot.ledger.stats.issued - self.commands_at
        check.ok = (
            check.act_ok
            and check.steps > 0
            and check.changed == 0
            and check.group4 == check.want_group4
            and (not check.waits or check.waited_steps > 0)
        )
        self.checks.append(check)
        waited = f", waited {check.waited_steps} steps ({check.waits})" if check.waits else ""
        print(
            f"[building_group] {check.stage}: selected {len(check.want)} "
            f"({'as meant' if check.act_ok else 'NOT as meant'}), {check.changed}/{check.steps} "
            f"steps changed, group 4 {check.group4} (want {check.want_group4}){waited}, "
            f"{check.commands} spotter commands: {'PASS' if check.ok else 'FAIL'}",
            flush=True,
        )
        self.check = None

    async def _finish(self, bot: CopilotBot) -> None:
        groups = {g.control_group_index: g.count for g in bot.state.observation.ui_data.groups}
        group = bot.copilot.auto_group
        self.stats = {
            "wrapped": dict(bot.sink.wrapped),
            "buildings_added": group.buildings_added,
            "army_updates": group.done,
            "steals": group.steals,
            "skipped": dict(group.skipped),
            "buildings_skipped": dict(group.buildings_due.skipped),
            "buildings_waited": dict(group.buildings_due.waited),
            "ui_errors": bot.sink.ui_errors,
            "group1_end": groups.get(1, 0),
            "group9_end": groups.get(9, 0),  # it had 3 of his: the wrap's now
            "raw_affects_selection": bot.client.raw_affects_selection,
        }
        self.finished = True
        await bot.client.leave()

    def results(self) -> dict[str, Any]:
        commands = sum(c.commands for c in self.checks)
        ok = (
            len(self.checks) == len(STAGES)
            and all(c.ok for c in self.checks)
            and commands > 0
            and sum(self.stats.get("wrapped", {}).values()) > 0
            and self.stats.get("ui_errors") == 0
        )
        return {
            "scenario": "building_group",
            "race": self.race,
            "verdict": "PASS" if ok else "FAIL",
            "checks": [asdict(c) for c in self.checks],
            "commands_while_checked": commands,
            "auto_group": self.stats,
        }


def run(cfg: Config, race: str | None = None, realtime: bool = False, **_: object) -> int:
    race = race or "terran"
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "auto_group": {"enabled": True, "buildings": True},
        },
    )
    scenario = BuildingGroupScenario(race)
    outcome = run_copilot_game(
        cfg,
        realtime=realtime,
        run_prefix=f"scenario-building-group-{race}" + ("-realtime" if realtime else ""),
        scenario=scenario,
        game_time_limit=60,  # 8 stages of 4.4-6 s and the setup: about 41 s (2026-12-09)
    )
    results = scenario.results()
    results["realtime"] = realtime
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[building_group] auto_group: {scenario.stats}")
    print(f"[building_group] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 1 if results["verdict"] != "PASS" else 0
