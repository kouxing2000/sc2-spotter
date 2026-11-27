"""The arena (scenarios/arena.py) without SC2: what it switches off, the keepers, when it clears
the field and what it kills, when the scenario's own hooks run, the camera."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from scenarios.arena import (
    CLEAR_TIMEOUT_STEPS,
    FOLLOW_DISTANCE,
    FOLLOW_S,
    KEEPER,
    KEEPER_BEHIND,
    Clearing,
    arena,
)

U = UnitTypeId


@dataclass
class FakeUnit:
    tag: int
    type_id: UnitTypeId
    position: Point2

    def distance_to(self, p: Point2) -> float:
        return float(self.position.distance_to(p))


class FakeSwitches:
    def __init__(self) -> None:
        self.mode = {"auto_worker": "auto", "auto_supply": "auto", "auto_shield": "auto"}

    def modes(self) -> list[tuple[str, str]]:
        return list(self.mode.items())

    def set_mode(self, behavior_id: str, mode: str) -> None:
        self.mode[behavior_id] = mode


@dataclass
class FakeClient:
    calls: list[tuple[str, Any]] = field(default_factory=list)

    async def debug_create_unit(self, rows: Any) -> None:
        self.calls.append(("create", rows))

    async def debug_show_map(self) -> None:
        self.calls.append(("show_map", None))

    async def debug_kill_unit(self, tags: Any) -> None:
        self.calls.append(("kill", sorted(tags)))

    async def move_camera(self, at: Point2) -> None:
        self.calls.append(("camera", at))

    def named(self, name: str) -> list[Any]:
        return [arg for n, arg in self.calls if n == name]


class FakeBot:
    def __init__(self) -> None:
        self.player_id = 1
        self.start_location = Point2((10.0, 10.0))
        self.enemy_start_locations = [Point2((54.0, 54.0))]
        self.game_info = SimpleNamespace(
            playable_area=SimpleNamespace(x=2, y=2, width=60, height=60),
            map_center=Point2((32.0, 32.0)),
        )
        self.copilot = SimpleNamespace(switches=FakeSwitches(), coach=SimpleNamespace(enabled=True))
        self.client = FakeClient()
        self.telemetry = SimpleNamespace(emit=lambda *a, **k: None)
        self.time = 0.0
        self.units: list[FakeUnit] = [FakeUnit(1, U.SCV, Point2((11.0, 11.0)))]
        self.structures: list[FakeUnit] = [FakeUnit(2, U.COMMANDCENTER, self.start_location)]
        self.enemy_units: list[FakeUnit] = [FakeUnit(3, U.DRONE, Point2((53.0, 53.0)))]
        self.enemy_structures: list[FakeUnit] = []

        self.creep: set[Point2] = set()

    def in_pathing_grid(self, p: Point2) -> bool:
        return True

    def has_creep(self, p: Point2) -> bool:
        return p in self.creep

    def add_keepers(self) -> None:
        """What the arena spawned, as the next observation shows it."""
        rows = [row for call in self.client.named("create") for row in call]
        for n, (kind, _, at, owner) in enumerate(rows):
            mine = owner == self.player_id
            (self.structures if mine else self.enemy_structures).append(FakeUnit(100 + n, kind, at))


class Inner:
    def __init__(self) -> None:
        self.micro_only = True
        self.started_at: int | None = None  # how many arena kills had happened by then
        self.steps = 0
        self.bot: FakeBot | None = None

    async def on_start(self, bot: Any) -> None:
        self.started_at = len(bot.client.named("kill"))

    async def on_step(self, bot: Any) -> None:
        self.steps += 1

    def results(self) -> str:
        return "mine"


def new_bot() -> Any:
    """A FakeBot, typed as the CopilotBot the hooks take."""
    return FakeBot()


def run(coro: Any) -> None:
    asyncio.run(coro)


def test_on_start_switches_macro_off_but_keep_and_places_our_keeper() -> None:
    bot, inner = new_bot(), Inner()
    a = arena(inner, keep=("auto_shield",))
    run(a.on_start(bot))
    assert bot.copilot.switches.mode == {
        "auto_worker": "off",
        "auto_supply": "off",
        "auto_shield": "auto",
    }
    assert bot.copilot.coach.enabled is False
    made = bot.client.named("create")
    assert [rows[0][0] for rows in made] == [KEEPER]
    (_, _, at, owner) = made[0][0]
    assert owner == 1 and abs(at.distance_to(bot.start_location) - KEEPER_BEHIND) < 0.01
    assert at.distance_to(bot.game_info.map_center) > bot.start_location.distance_to(
        bot.game_info.map_center
    )  # behind our start, away from the middle
    assert len(bot.client.named("show_map")) == 1
    assert inner.started_at is None  # the scenario starts on a clear field, not now


def test_clears_once_the_enemy_start_is_seen_then_runs_the_scenario() -> None:
    bot, inner = new_bot(), Inner()
    a = arena(inner)
    run(a.on_start(bot))
    bot.add_keepers()
    run(a.on_step(bot))  # the enemy's start not in this observation yet
    assert not a.field.cleared and not bot.client.named("kill") and inner.steps == 0
    bot.enemy_structures.append(FakeUnit(4, U.HATCHERY, Point2((54.0, 54.0))))
    bot.enemy_structures.append(FakeUnit(5, U.HATCHERY, Point2((40.0, 54.0))))  # not its start
    bot.time = 0.2
    run(a.on_step(bot))
    assert a.field.cleared and a.field.cleared_at == 0.2 and a.field.waited_steps == 2
    # all but our keeper (100) and the enemy's town hall at its start (4)
    assert bot.client.named("kill") == [[1, 2, 3, 5]]
    assert len(bot.client.named("show_map")) == 2  # the map shown, then the fog back
    assert bot.client.named("camera") == [Point2((32.0, 32.0))]
    assert inner.started_at == 1 and inner.steps == 0  # on_start after the kill, this step
    run(a.on_step(bot))
    assert inner.steps == 1 and len(bot.client.named("kill")) == 1


def test_clears_after_the_timeout_without_seeing_the_enemy() -> None:
    bot, inner = new_bot(), Inner()
    a = arena(inner, look_at=Point2((20.0, 30.0)))
    run(a.on_start(bot))
    for _ in range(CLEAR_TIMEOUT_STEPS - 1):
        run(a.on_step(bot))
    assert not a.field.cleared
    run(a.on_step(bot))
    assert a.field.cleared and bot.client.named("camera") == [Point2((20.0, 30.0))]


def test_the_scenarios_own_attributes_show_through() -> None:
    inner = Inner()
    a = arena(inner)
    assert a.micro_only is True and a.results() == "mine"
    assert a.inner is inner
    try:
        _ = a.no_such_thing
    except AttributeError:
        pass
    else:
        raise AssertionError("an attribute neither has must raise")


def test_the_camera_follows_our_units_now_and_then() -> None:
    bot, inner = new_bot(), Inner()
    a = arena(inner)
    run(a.on_start(bot))
    bot.add_keepers()
    bot.units = []
    bot.structures = [u for u in bot.structures if u.type_id == KEEPER]
    bot.enemy_structures.append(FakeUnit(4, U.HATCHERY, Point2((54.0, 54.0))))
    run(a.on_step(bot))  # cleared at 0.0, camera on the middle
    far = Point2((32.0 + FOLLOW_DISTANCE + 2, 32.0))
    bot.units = [FakeUnit(10, U.MARINE, far)]
    bot.time = FOLLOW_S / 2
    run(a.on_step(bot))
    assert len(bot.client.named("camera")) == 1  # not that soon
    bot.time = FOLLOW_S
    run(a.on_step(bot))
    assert bot.client.named("camera")[-1] == far
    bot.units = [FakeUnit(10, U.MARINE, far.offset((1.0, 0.0)))]
    bot.time = 3 * FOLLOW_S
    run(a.on_step(bot))
    assert len(bot.client.named("camera")) == 2  # close to where it looks: stays


# ------------------------------------------------------------ Clearing, for a scenario's own phases


def hatchery(bot: FakeBot) -> FakeUnit:
    return FakeUnit(4, U.HATCHERY, bot.enemy_start_locations[0])


def test_clearing_as_the_terran_rig_calls_it() -> None:
    """Arena(), start(bot), step(bot, camera) -> bool: terran_rig's Arena's shape; no switch
    is touched (the scenario sets its own)."""
    bot = new_bot()
    field = Clearing()
    run(field.start(bot))
    assert bot.copilot.switches.mode["auto_worker"] == "auto" and bot.copilot.coach.enabled
    bot.add_keepers()
    assert asyncio.run(field.step(bot, Point2((40.0, 40.0)))) is False  # not seen yet
    bot.enemy_structures.append(hatchery(bot))
    assert asyncio.run(field.step(bot, Point2((40.0, 40.0)))) is True
    assert field.ready and bot.client.named("kill") == [[1, 2, 3]]  # all but the keepers
    assert bot.client.named("camera") == [Point2((40.0, 40.0))]
    assert len(bot.client.named("show_map")) == 2  # shown, then the fog back
    assert asyncio.run(field.step(bot)) is True and len(bot.client.named("kill")) == 1


def test_clearing_keep_map_leaves_the_map_shown() -> None:
    bot = new_bot()
    field = Clearing(keep_map=True)
    run(field.start(bot))
    bot.enemy_structures.append(hatchery(bot))
    run(field.step(bot))
    assert field.ready and len(bot.client.named("show_map")) == 1


def test_clearing_with_creep_keeps_the_tumors_and_waits_for_the_creep() -> None:
    bot = new_bot()
    spots = [Point2((32.0, 32.0)), Point2((36.0, 32.0))]
    field = Clearing(creep=spots, creep_wait_s=10.0)
    run(field.start(bot))
    made = bot.client.named("create")[0]
    assert [row[0] for row in made] == [KEEPER, U.CREEPTUMORBURROWED, U.CREEPTUMORBURROWED]
    bot.add_keepers()
    bot.enemy_structures.append(hatchery(bot))
    assert asyncio.run(field.step(bot)) is False  # cleared, no creep yet
    assert field.cleared and bot.client.named("kill") == [[1, 2, 3]]  # the tumors stay
    bot.creep = set(spots)
    bot.time = 3.0
    assert asyncio.run(field.step(bot)) is True and not field.note


def test_clearing_goes_on_without_creep_after_the_wait_and_says_so() -> None:
    bot = new_bot()
    field = Clearing(creep=[Point2((32.0, 32.0))], creep_wait_s=5.0)
    run(field.start(bot))
    bot.enemy_structures.append(hatchery(bot))
    run(field.step(bot))
    bot.time = 5.0
    assert asyncio.run(field.step(bot)) is True and "no creep" in field.note


def test_clearing_without_the_enemy_base_keeps_an_enemy_depot_instead() -> None:
    bot = new_bot()
    field = Clearing(enemy_home=False)
    run(field.start(bot))
    made = bot.client.named("create")[0]
    assert [(row[0], row[3]) for row in made] == [(KEEPER, 1), (KEEPER, 2)]
    bot.add_keepers()
    bot.enemy_structures.append(hatchery(bot))
    run(field.step(bot))
    assert bot.client.named("kill") == [[1, 2, 3, 4]]  # their hatchery too; both depots stay


def test_the_wrapper_passes_keep_map_and_creep_on() -> None:
    bot = new_bot()
    a = arena(Inner(), keep_map=True, creep=[Point2((32.0, 32.0))])
    assert a.field.keep_map and a.field.creep == (Point2((32.0, 32.0)),)
    run(a.on_start(bot))
    assert len(bot.client.named("show_map")) == 1
