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
     out of sight. Then the map goes back to normal (fog: what the scenario sees is its own
     vision again; `keep_map=True` leaves it shown) and the camera to `look_at` (the map's
     middle: where the micro scenarios fight)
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

Two ways to use it (every race):
  - the wrapper, for a scenario written as hooks: in run(), `scenario=arena(mine,
    keep=("auto_stim",))`, and read the results from `mine`. It also switches the macro
    assists off but `keep` and the coach off, and follows the fight with the camera.
  - Clearing, for a scenario that runs its own phases and sets its own switches (the Terran
    rig's Arena and the Zerg fights had this shape): `field = Clearing(keep_map=..., creep=...)`,
    `await field.start(bot)` in on_start, `if not await field.step(bot, camera=spot): return`
    in on_step. `from scenarios.arena import Clearing as Arena` replaces scenarios/terran_rig.py's
    Arena (Arena(), Arena(keep_map=True), start, step(bot, camera)) as it is.
Options: `keep_map` (the map stays shown: a fight that orders or counts units out of our
sight), `creep` (creep tumors of ours at these points, kept; the field is ready once there is
creep under them: a queen transfuses only on creep), Clearing's `enemy_home=False` (no enemy
base at all, an enemy depot behind its start keeps it in the game) and `our_home=True` (our
town hall at our start stays, with its creep: debug tumors spread little).
Fight near the map's middle (the camera is there); spawn what you need once the field is clear
(nothing is killed after); do not count on a worker, a town hall or the opponent's base; order
the enemy yourself (debug_control_enemy) and re-send now and then (the computer still gives
its own orders).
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
CLEAR_TIMEOUT_STEPS = 12  # the map shown since start: the enemy's start is seen by then
CREEP_WAIT_S = 20.0  # at most, for the tumors' creep (then on anyway, noted)
FOLLOW_S = 1.0
FOLLOW_DISTANCE = 8.0
ENEMY_START_TYPES = frozenset({UnitTypeId.COMMANDCENTER, UnitTypeId.NEXUS, UnitTypeId.HATCHERY})
TUMORS = frozenset({UnitTypeId.CREEPTUMORBURROWED, UnitTypeId.CREEPTUMOR})


class Clearing:
    """Only the clearing, for a scenario that runs its own phases (the Terran rig's and the
    Zerg fights' own versions have this shape; `from scenarios.arena import Clearing as Arena`
    replaces scenarios/terran_rig.py's Arena as it is):

        self.field = Clearing(keep_map=True, creep=[spot])  # in __init__
        await self.field.start(bot)                          # in on_start
        if not await self.field.step(bot, camera=spot):      # in on_step: False until clear
            return

    `keep_map`: the map stays shown after the clear (a fight that orders or counts units out
    of our sight: terran_siege, the Zerg fights). `creep`: creep tumors of ours at these points,
    kept, and step() waits for creep at `creep_check` (default: the tumors' points; at most
    creep_wait_s; a queen transfuses only on creep). A debug tumor spreads little: the first
    run, a tumor in the middle and one 4 east, had creep under the first only after 20 s; the
    Zerg fights check 2 around the middle (their CREEP_CHECK). `enemy_home`: the enemy's town
    hall at its start stays (the module docstring); False: an enemy depot behind its start
    instead, and everything else dies. `our_home`: our town hall at our start stays too, with
    its creep (the Zerg session's zerg_deploy, 2026-11-26: crawlers root only on creep, and a
    debug tumor's creep did not reach 2 cells in 30 s). Macro switches are not touched: the
    scenario sets its own (arena() does it for you)."""

    def __init__(
        self,
        keep_map: bool = False,
        creep: Iterable[Point2] = (),
        creep_wait_s: float = CREEP_WAIT_S,
        enemy_home: bool = True,
        creep_check: Iterable[Point2] | None = None,
        our_home: bool = False,
    ) -> None:
        self.keep_map = keep_map
        self.creep = tuple(creep)
        self.creep_check = tuple(creep_check) if creep_check is not None else self.creep
        self.creep_wait_s = creep_wait_s
        self.enemy_home = enemy_home
        self.our_home = our_home
        self.our_start: Point2 | None = None
        self.ready = False  # clear, and the creep there
        self.cleared = False
        self.keepers: list[Point2] = []  # ours, and the enemy's when enemy_home is False
        self.enemy_start: Point2 | None = None
        self.killed = 0
        self.waited_steps = 0
        self.cleared_at: float | None = None  # game seconds
        self.note = ""  # what did not go as planned (scenario.json can carry it)

    async def start(self, bot: CopilotBot) -> None:
        """The keepers (and tumors), the map shown: call it in on_start."""
        if bot.enemy_start_locations:
            self.enemy_start = bot.enemy_start_locations[0]
        self.our_start = bot.start_location
        middle = bot.game_info.map_center
        me, foe = player(bot.player_id), player(3 - bot.player_id)
        ours = find_pathable(bot, bot.start_location.towards(middle, -KEEPER_BEHIND))
        units = [(KEEPER, 1, ours, me)]
        self.keepers.append(ours)
        if not self.enemy_home and self.enemy_start is not None:
            theirs = find_pathable(bot, self.enemy_start.towards(middle, -KEEPER_BEHIND))
            units.append((KEEPER, 1, theirs, foe))
            self.keepers.append(theirs)
        units += [(UnitTypeId.CREEPTUMORBURROWED, 1, p, me) for p in self.creep]
        await bot.client.debug_create_unit(units)
        await bot.client.debug_show_map()  # the enemy's start in the next observation

    def is_keeper(self, unit: Any) -> bool:
        """Ours that stay: the depot (nobody starts with one) and the tumors; with our_home our
        town hall at our start too."""
        if unit.type_id == KEEPER or unit.type_id in TUMORS:
            return True
        start = self.our_start
        return bool(
            self.our_home
            and start is not None
            and unit.type_id in ENEMY_START_TYPES
            and unit.distance_to(start) < 3
        )

    def is_enemy_keeper(self, unit: Any) -> bool:
        if not self.enemy_home:
            return bool(unit.type_id == KEEPER)
        start = self.enemy_start
        return bool(
            start is not None and unit.type_id in ENEMY_START_TYPES and unit.distance_to(start) < 3
        )

    async def step(self, bot: CopilotBot, camera: Point2 | None = None) -> bool:
        """True once the field is clear (and the creep there). Call it every step until then;
        the step it turns True the scenario may spawn at once. `camera`: where to look then
        (None: the map's middle)."""
        if self.ready:
            return True
        if not self.cleared:
            self.waited_steps += 1
            seen = any(s.type_id in ENEMY_START_TYPES for s in bot.enemy_structures)
            if not seen and self.waited_steps < CLEAR_TIMEOUT_STEPS:
                return False
            if not seen:
                self.note = "the enemy's start never showed: cleared without it"
            await self._clear(bot, camera)
        if self.creep_check and not all(bot.has_creep(p) for p in self.creep_check):
            if bot.time - (self.cleared_at or 0.0) < self.creep_wait_s:
                return False
            self.note = f"no creep under the tumors after {self.creep_wait_s:.0f} s"
        self.ready = True
        return True

    async def _clear(self, bot: CopilotBot, camera: Point2 | None) -> None:
        doomed = [u.tag for u in (*bot.units, *bot.structures) if not self.is_keeper(u)]
        doomed += [
            u.tag for u in (*bot.enemy_units, *bot.enemy_structures) if not self.is_enemy_keeper(u)
        ]
        if not any(u.type_id == KEEPER for u in bot.structures):
            print(
                "[arena] WARNING: our keeper is not there: the clear may end the game", flush=True
            )
        if doomed:
            await bot.client.debug_kill_unit(doomed)
        self.killed = len(doomed)
        if not self.keep_map:
            await bot.client.debug_show_map()  # back to the fog: a toggle
        await bot.client.move_camera(camera or bot.game_info.map_center)
        self.cleared, self.cleared_at = True, round(bot.time, 2)
        home = f"the enemy's town hall at {self.enemy_start}" if self.enemy_home else "no base"
        print(
            f"[arena] cleared {self.killed} units at {bot.time:.1f}s; keepers {self.keepers}, "
            + home,
            flush=True,
        )
        bot.telemetry.emit(
            "arena", killed=self.killed, at=self.cleared_at, waited=self.waited_steps
        )


class Arena:
    """A scenario's hooks played in the arena (arena(); the module docstring)."""

    def __init__(
        self,
        inner: ScenarioHooks,
        keep: Iterable[str] = (),
        look_at: Point2 | None = None,
        keep_map: bool = False,
        creep: Iterable[Point2] = (),
        our_home: bool = False,
    ) -> None:
        self.inner = inner
        self.keep = frozenset(keep)  # macro assists left as they are (the one under test)
        self.look_at = look_at  # None: the map's middle
        self.field = Clearing(keep_map=keep_map, creep=creep, our_home=our_home)
        self.camera: Point2 | None = None
        self._camera_at = -FOLLOW_S

    def __getattr__(self, name: str) -> Any:
        # only for what Arena does not have itself (the scenario's micro_only, results...)
        if name in ("inner", "field"):
            raise AttributeError(name)
        return getattr(self.inner, name)

    async def on_start(self, bot: CopilotBot) -> None:
        for behavior_id, _ in bot.copilot.switches.modes():
            if behavior_id not in self.keep:
                bot.copilot.switches.set_mode(behavior_id, "off")
        bot.copilot.coach.enabled = False
        await self.field.start(bot)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.field.ready:
            await self.inner.on_step(bot)
            await self._follow(bot)
            return
        if await self.field.step(bot, self.look_at):
            self.camera = self.look_at or bot.game_info.map_center
            self._camera_at = bot.time
            await self.inner.on_start(bot)  # the scenario begins on a clear field

    async def _follow(self, bot: CopilotBot) -> None:
        if bot.time - self._camera_at < FOLLOW_S:
            return
        ours = [u.position for u in bot.units if not self.field.is_keeper(u)]
        if not ours:
            return
        middle = Point2.center(ours)
        if self.camera is not None and middle.distance_to(self.camera) < FOLLOW_DISTANCE:
            return
        await bot.client.move_camera(middle)
        self.camera, self._camera_at = middle, bot.time


def arena(
    inner: ScenarioHooks,
    keep: Iterable[str] = (),
    look_at: Point2 | None = None,
    keep_map: bool = False,
    creep: Iterable[Point2] = (),
    our_home: bool = False,
) -> Arena:
    """`inner` played in the arena (the module docstring); keep_map, creep, our_home: as
    Clearing's."""
    return Arena(inner, keep, look_at, keep_map, creep, our_home)
