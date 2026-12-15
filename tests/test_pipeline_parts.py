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
from copilot.config import seconds_to_loops
from copilot.control.commands import ControlHandler
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.placement import (
    ADDON_OFFSET,
    ASK_AGAIN_S,
    MINING_REACH,
    RAMP_CLEAR,
    WIDER_SPOTS,
    answer_supply,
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
    "_danger",  # buildings lost (copilot/macro/danger.py)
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


class RingBot(PlacementBot):
    """Every spot within `inner` of `near` refused (the first ring full), the rest placeable;
    the ground west of `cliff_x` one level lower than the main (the start at 30, 30); the main
    ramp's top at `ramp`."""

    def __init__(self, near: Point, inner: float, cliff_x: float, ramp: Point) -> None:
        super().__init__()
        self.near, self.inner, self.cliff_x = near, inner, cliff_x
        self.start_location = SimpleNamespace(x=30.0, y=30.0)
        self.main_base_ramp = SimpleNamespace(top_center=SimpleNamespace(x=ramp[0], y=ramp[1]))

    def get_terrain_z_height(self, p: Any) -> float:
        return 8.0 if p.x < self.cliff_x else 10.0

    async def can_place(self, building: Any, positions: list[Any]) -> list[bool]:
        self.asked.append(positions)
        return [math.dist((p.x, p.y), self.near) > self.inner for p in positions]


def test_a_full_first_ring_sends_the_depot_to_the_wider_ring_in_the_main() -> None:
    """r3-terran-111, 2026-12-14 (deviation 285): 12 depots filled the grid within 12 and no
    depot came for the rest of the game. Then the ring out to placement_distance_max, one more
    query: the main's level only, clear of the ramp's top, the nearest placeable."""
    near: Point = (36.0, 22.0)
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    reach, widest = supply.supply.placement_distance, supply.supply.placement_distance_max
    assert widest > reach
    cliff, ramp = near[0] - reach - 1, (near[0] + reach + 2, near[1])
    bot = RingBot(near, reach, cliff, ramp)
    spot = asyncio.run(default_supply_spot(bot, supply, near))  # type: ignore[arg-type]
    assert spot is not None and len(bot.asked) == 2  # the first ring, then the wider one
    asked = [(p.x, p.y) for p in bot.asked[1]]
    assert spot == asked[0] and reach < math.dist(spot, near) <= widest  # the nearest
    assert all(math.dist(p, near) > reach for p in asked)  # the first ring not asked again
    assert all(p[0] >= cliff for p in asked)  # none below the main's cliff
    assert all(math.dist(p, ramp) >= RAMP_CLEAR for p in asked)  # none by the ramp's top
    taken = footprints(bot)  # type: ignore[arg-type]
    grid = spaced_spots(near, 2, widest, taken, mining_lines(bot), beyond=reach, most=WIDER_SPOTS)  # type: ignore[arg-type]
    assert any(p[0] < cliff for p in grid) and any(math.dist(p, ramp) < RAMP_CLEAR for p in grid)
    assert len(grid) > len(asked) and len(grid) > 64  # more than one query of the first ring

    narrow = CFG.macro.auto_supply.model_copy(update={"placement_distance_max": reach})
    bot = RingBot(near, reach, cliff, ramp)
    none = asyncio.run(default_supply_spot(bot, AutoSupply(narrow, TERRAN), near))  # type: ignore[arg-type]
    assert none is None and len(bot.asked) == 1  # max not beyond the reach: no wider ring


def test_no_supply_spot_anywhere_is_asked_again_a_moment_later() -> None:
    """The same game asked 544 times in 49 s, every step, and found none each time."""
    supply = AutoSupply(CFG.macro.auto_supply, TERRAN)
    answers: list[Point | None] = [None, (60.0, 40.0)]
    asked: list[Point] = []
    events: list[dict[str, Any]] = []

    async def shared(s: Any, near: Point) -> Point | None:
        asked.append(near)
        return answers[len(asked) - 1]

    fake = SimpleNamespace(
        copilot=SimpleNamespace(behaviors={"auto_supply": supply}),
        depot_search_point=lambda s: (40.0, 40.0),
        default_supply_spot=shared,
        telemetry=SimpleNamespace(emit=lambda kind, **f: events.append(f)),
        state=SimpleNamespace(game_loop=100),
    )
    supply.placement_wanted = True
    asyncio.run(answer_supply(fake))  # type: ignore[arg-type]
    wait = seconds_to_loops(ASK_AGAIN_S)
    assert len(asked) == 1 and supply.placement is None and supply.ask_after == 100 + wait
    for loop in (102, 100 + wait - 1):  # auto_supply still wants one: not asked meanwhile
        fake.state.game_loop, supply.placement_wanted = loop, True
        asyncio.run(answer_supply(fake))  # type: ignore[arg-type]
    assert len(asked) == 1 and supply.placement_wanted
    fake.state.game_loop = 100 + wait
    asyncio.run(answer_supply(fake))  # type: ignore[arg-type]
    assert len(asked) == 2 and supply.placement == (60.0, 40.0)
    assert [e["spot"] for e in events] == [None, (60.0, 40.0)]
    assert [e["wider"] for e in events] == [False, True]  # 20 from the search point: beyond 12
