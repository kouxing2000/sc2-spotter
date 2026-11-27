"""The parts refactor batch 2 took out of copilot/pipeline.py and copilot/bot.py (code audit,
2026-11-27): the step's stages in their order, ControlHandler (copilot/control/commands.py),
StepRecorder (copilot/telemetry/recorder.py) and the shared supply placement
(copilot/macro/placement.py)."""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from fakes import Game, config, snapshot

from copilot.coach.voice import Outcome, RecordingSpeaker
from copilot.control.commands import ControlHandler
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.placement import (
    ADDON_OFFSET,
    MINING_REACH,
    default_supply_spot,
    footprints,
    mining_lines,
    search_point,
    spaced_spots,
)
from copilot.races import get_race
from copilot.snapshot import BaseInfo, Point
from copilot.telemetry.log import MemoryTelemetry
from copilot.telemetry.recorder import COACH_LINES_KEPT, StepRecorder
from copilot.telemetry.summary import RunStats

CFG = config()
TERRAN = get_race("terran")

# ------------------------------------------------------------------ the step's stages

STAGES = [
    "supply",  # the recorder's supply count
    "_answers",
    "_intent",
    "controls",
    "_tick",
    "_acquire",
    "_end_holds",
    "_remind",
    "_notices",
    "_auto_group",
    "_coach",
    "_issue",
    "_after",
]


def test_the_step_runs_its_stages_in_order() -> None:
    """The order of section 3 as the code has it (the coach before the behaviors' commands)."""
    game = Game()
    copilot = game.copilot
    ran: list[str] = []

    def spy(name: str, call: Callable[..., Any]) -> Callable[..., Any]:
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            ran.append(name)
            return call(*args, **kwargs)

        return wrapped

    for name in STAGES:
        if name == "supply":
            copilot.recorder.supply = spy(name, copilot.recorder.supply)  # type: ignore[method-assign]
        elif name == "controls":
            copilot.controls.step = spy(name, copilot.controls.step)  # type: ignore[method-assign]
        else:
            setattr(copilot, name, spy(name, getattr(copilot, name)))
    game.tick()
    assert ran == STAGES
    ran.clear()
    copilot.queue_switch(None, False)  # master off: no takeovers, no remind or notices
    game.tick()
    assert ran == [s for s in STAGES if s not in ("_remind", "_notices")]


# ------------------------------------------------------------------ the commands


def test_the_commands_go_to_the_speaker_the_copilot_has_now() -> None:
    """The bot (and some scenarios) give the copilot its voice after it is built."""
    game = Game()
    assert isinstance(game.copilot.controls, ControlHandler)
    later = RecordingSpeaker()
    game.copilot.speaker = later
    game.chat = ["!split off"]
    game.tick()
    words = game.copilot.messages
    assert later.lines[-1] == (words.switched("baneling_split", False), True)
    assert not game.speaker.lines  # the one it was built with heard nothing
    game.chat = ["!voice off"]
    game.tick()
    assert later.muted and not game.speaker.muted


def test_status_lines_go_to_the_game_chat_and_a_control_event() -> None:
    game = Game()
    game.chat = ["!status"]
    game.tick()
    chat = game.copilot.drain_chat()
    assert chat and (chat[0], True) in game.speaker.lines  # the first line also said
    (control,) = game.telemetry.of("control")
    assert control["action"] == "status" and control["source"] == "chat"


# ------------------------------------------------------------------ the recorder


def recorder(race: Any = TERRAN, **telemetry: Any) -> tuple[StepRecorder, list[str]]:
    kinds: list[str] = []
    cfg = config({"telemetry": telemetry}).telemetry
    stats = RunStats()
    event = lambda kind, /, **f: kinds.append(kind)  # noqa: E731
    return StepRecorder(cfg, race, MemoryTelemetry(), stats, event), kinds


def test_the_samples_come_every_period_and_not_without_a_race() -> None:
    rec, kinds = recorder(bases_every_s=5.0, state_every_s=10.0)
    for t in (0.0, 1.0, 5.0, 10.0):
        rec.sample(snapshot(time=t), [], [])
    assert kinds == ["bases", "state", "bases", "bases", "state"]
    micro, none = recorder(race=None)
    micro.sample(snapshot(time=0.0), [], [])
    assert none == []


def test_the_voice_s_lines_with_a_rule_are_recorded_and_the_last_ones_kept() -> None:
    rec, kinds = recorder()
    lines = [Outcome(f"rule{i}", f"line {i}", True, "started") for i in range(7)]
    rec.voice([Outcome(None, "a copilot line", True, "started"), *lines], snapshot(time=3.0))
    assert kinds == ["coach"] * 7
    assert len(rec.coach_said) == COACH_LINES_KEPT and rec.coach_said[-1]["rule"] == "rule6"


def test_a_supply_block_is_an_event_of_its_own() -> None:
    rec, kinds = recorder()
    telemetry = rec.telemetry
    assert isinstance(telemetry, MemoryTelemetry)
    rec.supply(snapshot(supply=(15, 15), loop=100))
    rec.supply(snapshot(supply=(15, 23), loop=110))
    assert [e["event"] for e in telemetry.of("supply_block")] == ["start", "end"]
    assert kinds == []  # RunStats counted it: not through the copilot's event


# ------------------------------------------------------------------ the placement


def test_the_search_point_is_away_from_the_minerals_and_the_ramp() -> None:
    base = BaseInfo((50.0, 50.0), ramp=(50.0, 40.0), minerals=(40.0, 50.0))
    x, y = search_point(base, (100.0, 100.0), 6.0)
    assert math.isclose(x, 50.0 + 6.0 / math.sqrt(2)) and math.isclose(x, y)
    across = BaseInfo((50.0, 50.0), ramp=(60.0, 50.0), minerals=(40.0, 50.0))  # cancel out
    assert search_point(across, (50.0, 80.0), 6.0) == (50.0, 56.0)  # toward the center


class Thing:
    def __init__(self, name: str, x: float, y: float, radius: float | None = 1.5) -> None:
        self.type_id = SimpleNamespace(name=name)
        self.position = SimpleNamespace(x=x, y=y)
        self.footprint_radius = radius
        self.is_flying = False
        self.has_add_on = False

    def distance_to(self, other: Thing) -> float:
        return math.dist((self.position.x, self.position.y), (other.position.x, other.position.y))


class PlacementBot:
    def __init__(self, refuse: int = 0) -> None:
        hall = Thing("COMMANDCENTER", 30.0, 30.0, 2.5)
        self.townhalls = [hall]
        self.structures = [hall, Thing("BARRACKS", 40.0, 30.0)]
        self.mineral_field = [Thing("MINERALFIELD", 30.0, 38.0, None)]
        self.vespene_geyser = [Thing("VESPENEGEYSER", 30.0 + MINING_REACH + 1, 30.0, None)]
        self.refuse = refuse
        self.asked: list[list[Any]] = []

    async def can_place(self, building: Any, positions: list[Any]) -> list[bool]:
        self.asked.append(positions)
        return [i >= self.refuse for i in range(len(positions))]


def test_footprints_keep_the_add_on_spot_and_mining_lines_reach_the_base_only() -> None:
    bot = PlacementBot()
    taken = footprints(bot)  # type: ignore[arg-type]
    addon = (40.0 + ADDON_OFFSET[0], 30.0 + ADDON_OFFSET[1], 1.0)
    assert (30.0, 30.0, 2.5) in taken and (40.0, 30.0, 1.5) in taken and addon in taken
    assert (30.0, 38.0, 1.0) in taken and (30.0 + MINING_REACH + 1, 30.0, 1.5) in taken
    assert mining_lines(bot) == [((30.0, 30.0), (30.0, 38.0))]  # type: ignore[arg-type]  # not the far geyser


def test_the_shared_spot_is_the_nearest_one_the_game_accepts() -> None:
    bot = PlacementBot(refuse=1)
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    near: Point = (36.0, 22.0)
    spot = asyncio.run(default_supply_spot(bot, supply, near))  # type: ignore[arg-type]
    size = TERRAN.supply_footprint
    expected = spaced_spots(
        near,
        size,
        supply.supply.placement_distance,
        footprints(bot),  # type: ignore[arg-type]
        mining_lines(bot),  # type: ignore[arg-type]
    )
    assert len(bot.asked) == 1 and spot == expected[1]  # the first was refused
