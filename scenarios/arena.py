"""The arena: a micro scenario's game with nothing on the map but the fight (Steven,
2026-11-26: "我们关于 Copilot 操作兵种的这些测试, 能不能不要每次都从基地采矿重新开始? 能不能
直接把兵种做好, 设置好两军交战这样的场景? 因为这些都跟那些 building 没有关系啊").

`arena(scenario, keep=...)` wraps a scenario's hooks (on_start / on_step); every other attribute
is the scenario's (its `micro_only`, its results). On the game's usual map (Simple64), it:
  1. at the start: puts our KEEPER (a supply depot) KEEPER_BEHIND behind our start (away from
     the map's middle, a pathable spot), so we have not lost when our base is gone (melee: a
     side with no structure left loses); no side starts with a depot, so ours is the keeper. (A
     corner of the playable area was tried first: as Zerg the depot did not stand there and the
     clear ended the game, join --race zerg 2026-11-26.) Shows the whole map (debug), so the
     enemy's start is in the observation; switches every macro assist off but `keep` (the one
     under test, e.g. auto_shield) and the coach off: the copilot plays only its micro
  2. once the enemy's start is seen (at most CLEAR_TIMEOUT_STEPS): kills every unit of both
     sides (town hall, workers, larva, the overlord) but the keepers: ours, and the enemy's
     town hall at its start. It keeps that one (the first arena runs, 2026-11-26): with no
     base the computer AI moves its army on its own, and it walked kite_amove's roaches off
     the cliff before we ever saw them (so nothing could hold them there). With its town hall
     it keeps them home, as before; its 50 minerals make it a drone or so in a test's time,
     out of sight. Then the
     map goes back to normal (fog: what the scenario sees is its own vision again) and the
     camera to `look_at` (the map's middle: where the micro scenarios fight)
  3. then the scenario's own on_start, and from the next step on its on_step, as before (each
     trial clears up after itself, as before); the camera follows our units (their middle,
     at most once every FOLLOW_S, when it is FOLLOW_DISTANCE off): a trial away from the
     middle (group by our start, kite_amove's cliff) is on screen too
The scenario starts only once the field is clear (its on_start too: group spawns its SCV
there), so nothing it spawns is killed with the bases. It starts about 4 loops (0.2 s) later
than without the arena: a check that hangs on the exact timing can flip (protoss_shield's one
Guardian Shield casts two, with the arena and also without it started 4 loops late: not
moved, 2026-11-26).

Why not an empty map of our own (copilot/mpq.py): burnysc2 sets the start location from our
town hall in the first step (BotAI._prepare_first_step) and works out the expansions then; a
map whose script places no start units leaves both unset, and the scenarios use them.

The computer AI still runs, with its town hall and nothing else. Every scenario that needs the
enemy to move orders its units itself (debug_control_enemy), as before; none waits for the
computer to come.

Writing a new micro scenario: write it as before (hooks, debug units, the synthetic human for
your orders), then in run(): `outcome = run_copilot_game(cfg, ..., scenario=arena(mine,
keep=("auto_shield",)))`, and read the results from `mine`. Fight near the map's middle (the
camera is there); do not count on a worker, a town hall or the opponent's base being there.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from scenarios.common import find_pathable, player

if TYPE_CHECKING:
    from copilot.bot import CopilotBot, ScenarioHooks

KEEPER = UnitTypeId.SUPPLYDEPOT  # any race may own one (debug): no creep or power needed
KEEPER_BEHIND = 7.0
CLEAR_TIMEOUT_STEPS = 12  # the map shown since on_start: the enemy's start is seen by then
FOLLOW_S = 1.0
FOLLOW_DISTANCE = 8.0
ENEMY_START_TYPES = frozenset({UnitTypeId.COMMANDCENTER, UnitTypeId.NEXUS, UnitTypeId.HATCHERY})


class Arena:
    def __init__(
        self,
        inner: ScenarioHooks,
        keep: Iterable[str] = (),
        look_at: Point2 | None = None,
    ) -> None:
        self.inner = inner
        self.keep = frozenset(keep)  # macro assists left as they are (the one under test)
        self.look_at = look_at  # None: the map's middle
        self.cleared = False
        self.keepers: list[Point2] = []  # our depot
        self.enemy_start: Point2 | None = None  # its town hall there stays
        self.killed = 0
        self.waited_steps = 0
        self.cleared_at: float | None = None  # game seconds
        self.camera: Point2 | None = None
        self._camera_at = -FOLLOW_S

    def __getattr__(self, name: str) -> Any:
        # only for what Arena does not have itself (the scenario's micro_only, results...)
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)

    async def on_start(self, bot: CopilotBot) -> None:
        for behavior_id, _ in bot.copilot.switches.modes():
            if behavior_id not in self.keep:
                bot.copilot.switches.set_mode(behavior_id, "off")
        bot.copilot.coach.enabled = False
        if bot.enemy_start_locations:
            self.enemy_start = bot.enemy_start_locations[0]
        await self._place_keeper(bot)
        await bot.client.debug_show_map()  # the enemy's start in the next observation

    async def _place_keeper(self, bot: CopilotBot) -> None:
        behind = bot.start_location.towards(bot.game_info.map_center, -KEEPER_BEHIND)
        at = find_pathable(bot, behind)
        await bot.client.debug_create_unit([(KEEPER, 1, at, player(bot.player_id))])
        self.keepers.append(at)

    def _is_keeper(self, unit: Any) -> bool:
        return bool(unit.type_id == KEEPER)  # ours: nobody starts with a depot

    def _is_enemy_home(self, unit: Any) -> bool:
        start = self.enemy_start
        return (
            start is not None and unit.type_id in ENEMY_START_TYPES and unit.distance_to(start) < 3
        )

    async def on_step(self, bot: CopilotBot) -> None:
        if self.cleared:
            await self.inner.on_step(bot)
            await self._follow(bot)
            return
        self.waited_steps += 1
        seen = any(s.type_id in ENEMY_START_TYPES for s in bot.enemy_structures)
        if not seen and self.waited_steps < CLEAR_TIMEOUT_STEPS:
            return
        doomed = [u.tag for u in (*bot.units, *bot.structures) if not self._is_keeper(u)]
        doomed += [
            u.tag for u in (*bot.enemy_units, *bot.enemy_structures) if not self._is_enemy_home(u)
        ]
        if not any(self._is_keeper(s) for s in bot.structures):
            print(
                "[arena] WARNING: our keeper is not there: the clear may end the game", flush=True
            )
        if doomed:
            await bot.client.debug_kill_unit(doomed)
        self.killed = len(doomed)
        await bot.client.debug_show_map()  # back to the fog: a toggle
        self.camera = self.look_at or bot.game_info.map_center
        await bot.client.move_camera(self.camera)
        self.cleared, self.cleared_at = True, round(bot.time, 2)
        self._camera_at = bot.time
        print(
            f"[arena] cleared {self.killed} units at {bot.time:.1f}s; our keeper {self.keepers}, "
            f"the enemy's town hall at {self.enemy_start}",
            flush=True,
        )
        bot.telemetry.emit(
            "arena", killed=self.killed, at=self.cleared_at, waited=self.waited_steps
        )
        await self.inner.on_start(bot)  # the scenario begins on a clear field

    async def _follow(self, bot: CopilotBot) -> None:
        if bot.time - self._camera_at < FOLLOW_S:
            return
        ours = [u.position for u in bot.units if not self._is_keeper(u)]
        if not ours:
            return
        middle = Point2.center(ours)
        if self.camera is not None and middle.distance_to(self.camera) < FOLLOW_DISTANCE:
            return
        await bot.client.move_camera(middle)
        self.camera, self._camera_at = middle, bot.time


def arena(inner: ScenarioHooks, keep: Iterable[str] = (), look_at: Point2 | None = None) -> Arena:
    """`inner` played in the arena (the module docstring)."""
    return Arena(inner, keep, look_at)
