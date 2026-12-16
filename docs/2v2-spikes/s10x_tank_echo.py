"""Spike S10x (2v3 with the teammate, 2026-12-16): which of the teammate's tank orders get no
echo?

Steven's 2v3 game (runs/20261216-105245): `teammate_echo_missing` 193, of them 185 tank
MOVE_MOVE and 5 UNSIEGE_UNSIEGE, often 9 to 20 in one loop. A guess: a tank changes type only
when its siege or unsiege is done, so the teammate (copilot/teammate/teammate.py `_tanks`)
sends a move to a tank still sieging, or an unsiege to one still unsieging, and the game takes
neither (no echo) yet reports no error.

One fast game on Maps/Teams/Flat64_2v2_teammate, game_step 2. At 2 s debug_create_unit gives
player 2 five siege tanks by its start (S11b: such units are their owner's). Then per case,
the result of the request (client.actions), whether an echo (state.actions_unit_commands)
names the tank within 8 loops, the errors (state.action_errors), and the tank's type then:
  A  MOVE to an unsieged tank                                     (control)
  B  SIEGEMODE; next step MOVE (sieging)
  C  SIEGEMODE; sieged; MOVE (a sieged tank)
  D  SIEGEMODE; sieged; UNSIEGE; next step UNSIEGE again (unsieging)
  E  SIEGEMODE; sieged; UNSIEGE; next step MOVE (unsieging)
Second game (`ai`): eight tanks of player 2 and ten zerglings of player 3 eight cells away
(debug_create_unit), the lings put back to full life each step; we order nothing for 5 s and
note each tank's type, then send a MOVE to each tank every 10 loops for 4 s and note the
result, the echo and the type.
Results:
- `-115433`: A and B (a move to a tank still sieging) Success and echoed; C and E (a move to
  a sieged or unsieging tank) NotSupported in the request's answer, no echo (the bot takes
  that answer as refused); D (unsiege twice) Success, echoed. Not the 185 missing moves.
- `-120207` (`ai`): with no order of ours the tanks stayed in tank mode 5 s; once moving
  near the lings, one was sieged that no order of ours sieged: player 2's campaign AI
  (AIStart, S10b) sieges tanks itself. Our later moves to it: NotSupported.
- `-121144`, `-121229` (`ai`, eight tanks): the AI sieged all 8, none while we gave no
  order; 72 and 73 of our moves NotSupported. `-121206`, `-121251` (`ai-script`): none
  sieged, none refused; the lings died in all four, and the map's 4 bank markers show its
  script ran. `-121557`: the regenerated Flat64_2v2_teammate (team_maps.ARMY_SCRIPT): none
  sieged, none refused.
- Sims (2v3, seed 1, 6 min): `runs/simtest-protoss-20261216-115636` 8 tank moves missing and
  2 unsieges CantQueueThatOrder; `-121623` (the AI out of the army) 10 missing, no refusal:
  each new tank's move went missing twice, 6 s apart, and the tank drove there all the same.
- `-122437` (`repeat`): the same move again to a tank on its way: Success, no echo (twice);
  one cell off: echoed. The game drops a move a unit already has; the copilot skips those for
  its own units (BurnySink SAME_ORDER) but cannot see the teammate's orders, and `_tanks`
  sent the move again every TANK_REORDER_S. With the move sent again only once the tank stops
  coming nearer, `-122657`: none missing, one move per tank.
Third game (`ai-script`): the `ai` game on a variant of the map (Maps/Spikes/S10x_script,
removed after) whose trigger calls AISetGroupScriptControlled on all of player 2's units
every 0.5 s: does the campaign AI leave them alone then?
Fourth game (`repeat`): two tanks of player 2; each gets a MOVE 25 cells away, then 3 s
later the same MOVE again (tank A: still on its way) or a MOVE 1 cell beside it (tank B).
Run from the worktree (MODE: ai, ai-script or repeat):
  .venv\\Scripts\\python.exe docs\\2v2-spikes\\s10x_tank_echo.py [MODE]
Evidence: runs/spikes/s10x-tank-echo-<time>/result.json.
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

from sc2 import maps
from sc2.bot_ai import BotAI
from sc2.data import ActionResult, AIBuild, Alliance, Difficulty, Race
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.main import _host_game
from sc2.player import Bot, Computer
from sc2.position import Point2
from sc2.unit_command import UnitCommand

MAP = "Flat64_2v2_teammate"
SCRIPT_ANCHOR = "bool gt_CopilotGate_Func"
SCRIPT_INIT = 'trigger g = TriggerCreate("gt_CopilotGate_Func");'
SCRIPT_FUNC = """bool gt_CopilotScript_Func (bool testConds, bool runActions) {
    AISetGroupScriptControlled(UnitGroup(null, 2, RegionEntireMap(), null, 0), true);
    return true;
}

"""


def make_script_map(maps_dir: Path) -> Path:
    from copilot import mpq

    files = mpq.read_all(maps_dir / "Teams" / f"{MAP}.SC2Map")
    script = files["MapScript.galaxy"].decode("utf-8")
    nl = "\r\n" if "\r\n" in script else "\n"
    assert script.count(SCRIPT_ANCHOR) == 1 and script.count(SCRIPT_INIT) == 1
    script = script.replace(SCRIPT_ANCHOR, SCRIPT_FUNC.replace("\n", nl) + SCRIPT_ANCHOR)
    script = script.replace(
        SCRIPT_INIT,
        f'{SCRIPT_INIT}{nl}    trigger sc = TriggerCreate("gt_CopilotScript_Func");'
        f"{nl}    TriggerAddEventTimePeriodic(sc, 0.5, c_timeGame);",
    )
    files["MapScript.galaxy"] = script.encode("utf-8")
    target = maps_dir / "Spikes" / "S10x_script.SC2Map"
    target.parent.mkdir(exist_ok=True)
    mpq.write(target, files)
    return target


ECHO_LOOPS = 8
TANKS = (UnitTypeId.SIEGETANK, UnitTypeId.SIEGETANKSIEGED)
SIEGE, UNSIEGE, MOVE = AbilityId.SIEGEMODE_SIEGEMODE, AbilityId.UNSIEGE_UNSIEGE, AbilityId.MOVE_MOVE
# case -> the steps: (wait for, what to send); "next" waits one step, "sieged" for the type
CASES: dict[str, list[tuple[str, AbilityId]]] = {
    "A move unsieged": [("now", MOVE)],
    "B move while sieging": [("now", SIEGE), ("next", MOVE)],
    "C move sieged": [("now", SIEGE), ("sieged", MOVE)],
    "D unsiege while unsieging": [("now", SIEGE), ("sieged", UNSIEGE), ("next", UNSIEGE)],
    "E move while unsieging": [("now", SIEGE), ("sieged", UNSIEGE), ("next", MOVE)],
}


class Tanks(BotAI):
    def __init__(self) -> None:
        super().__init__()
        self.log: dict[str, Any] = {"sent": [], "errors": [], "notes": []}
        self.created = False
        self.tags: dict[str, int] = {}  # case -> its tank
        self.at: dict[str, int] = {}  # case -> the next step index
        self.sent: list[dict[str, Any]] = []
        self.done_at: int | None = None

    async def on_start(self) -> None:
        self.client.game_step = 2

    def tanks(self) -> dict[int, Any]:
        return {
            u.tag: u
            for u in self.all_units
            if u.alliance == Alliance.Ally.value and u.type_id in TANKS
        }

    async def on_step(self, iteration: int) -> None:
        try:
            await self._step()
        except Exception as e:
            self.log["errors"].append(f"{self.time:.1f}s {type(e).__name__}: {e}")

    def _watch(self) -> None:
        loop = self.state.game_loop
        for c in self.state.actions_unit_commands:
            for s in self.sent:
                if (
                    s["tag"] in c.unit_tags
                    and c.ability_id == s["ability_id"]
                    and c.game_loop >= s["loop"]
                ):
                    s.setdefault("echo_loop", c.game_loop)
        for e in self.state.action_errors:
            for s in self.sent:
                if s["tag"] == e.unit_tag and e.ability_id == s["ability_id"]:
                    s.setdefault("error", str(e.result))
        for s in self.sent:
            if "echo" not in s and loop - s["loop"] >= ECHO_LOOPS:
                s["echo"] = "echo_loop" in s

    async def _step(self) -> None:
        loop = self.state.game_loop
        self._watch()
        tanks = self.tanks()
        if not self.created:
            if self.time >= 2.0:
                halls = {UnitTypeId.NEXUS, UnitTypeId.COMMANDCENTER, UnitTypeId.HATCHERY}
                nexus = [
                    u
                    for u in self.all_units
                    if u.alliance == Alliance.Ally.value and u.type_id in halls
                ]
                if nexus:
                    at = nexus[0].position.towards(self.game_info.map_center, 8)
                    await self.client.debug_create_unit([[UnitTypeId.SIEGETANK, len(CASES), at, 2]])
                    self.created = True
            return
        if not self.tags:
            if len(tanks) >= len(CASES):
                self.tags = dict(zip(CASES, sorted(tanks), strict=False))
                self.at = dict.fromkeys(CASES, 0)
            return
        for case, steps in CASES.items():
            i = self.at[case]
            if i >= len(steps):
                continue
            tank = tanks.get(self.tags[case])
            if tank is None:
                continue
            wait, ability = steps[i]
            if wait == "sieged" and tank.type_id != UnitTypeId.SIEGETANKSIEGED:
                continue
            if wait == "next" and not any(
                s["case"] == case and s["loop"] < loop for s in self.sent
            ):
                continue
            target = Point2((tank.position.x + 6, tank.position.y)) if ability == MOVE else None
            command = UnitCommand(ability, tank, target)
            r = await self.client.actions([command], return_successes=True)
            self.sent.append(
                {
                    "case": case,
                    "step": i,
                    "ability": ability.name,
                    "ability_id": ability.value,
                    "tag": tank.tag,
                    "loop": loop,
                    "type": tank.type_id.name,
                    "result": ActionResult(r[0]).name if r else None,
                }
            )
            self.at[case] = i + 1
        if all(self.at[c] >= len(s) for c, s in CASES.items()):
            if self.done_at is None:
                self.done_at = loop
            elif loop - self.done_at > ECHO_LOOPS + 2:
                self.log["sent"] = self.sent
                await self.client.leave()


class AiTanks(Tanks):
    """The `ai` game: does player 2's campaign AI siege its tanks near enemies, and what
    becomes of our moves then?"""

    def __init__(self) -> None:
        super().__init__()
        self.start: int | None = None
        self.types: list[tuple[int, list[str]]] = []
        self.last_move = 0
        self.sieged: set[int] = set()  # tanks seen sieged (we never siege them here)
        self.sieged_idle: set[int] = set()

    async def _step(self) -> None:
        loop = self.state.game_loop
        self._watch()
        tanks = self.tanks()
        if not self.created:
            if self.time >= 2.0:
                halls = {UnitTypeId.NEXUS, UnitTypeId.COMMANDCENTER, UnitTypeId.HATCHERY}
                hall = [
                    u
                    for u in self.all_units
                    if u.alliance == Alliance.Ally.value and u.type_id in halls
                ]
                if hall:
                    at = hall[0].position.towards(self.game_info.map_center, 8)
                    lings = at.towards(self.game_info.map_center, 8)
                    await self.client.debug_create_unit(
                        [[UnitTypeId.SIEGETANK, 8, at, 2], [UnitTypeId.ZERGLING, 10, lings, 3]]
                    )
                    self.created = True
            return
        if len(tanks) < 8:
            return
        if self.start is None:
            self.start = loop
        lings = [u for u in self.all_units if u.type_id == UnitTypeId.ZERGLING]
        if lings:
            await self.client.debug_set_unit_value([u.tag for u in lings], 2, 35.0)
        self.types.append((loop, sorted(t.type_id.name for t in tanks.values())))
        sieged = {t.tag for t in tanks.values() if t.type_id == UnitTypeId.SIEGETANKSIEGED}
        if loop - self.start < 112:
            self.sieged_idle |= sieged  # while we had given them no order at all
        self.sieged |= sieged
        if loop - self.start < 112:  # 5 s: no orders of ours
            return
        if loop - self.start > 112 + 90:
            self.log["types"] = self.types
            self.log["lings"] = len(lings)
            self.log["sieged"] = len(self.sieged)
            self.log["sieged_idle"] = len(self.sieged_idle)
            # the map script ran (a script that does not compile runs nothing, AIStart included)
            self.log["markers"] = sum(1 for u in self.all_units if u.health_max >= 100000)
            await self.client.leave()
            return
        if loop - self.last_move >= 10:
            self.last_move = loop
            for tank in tanks.values():
                target = Point2((tank.position.x + 6, tank.position.y))
                r = await self.client.actions(
                    [UnitCommand(MOVE, tank, target)], return_successes=True
                )
                self.sent.append(
                    {
                        "case": "ai",
                        "step": 0,
                        "ability": "MOVE_MOVE",
                        "ability_id": MOVE.value,
                        "tag": tank.tag,
                        "loop": loop,
                        "type": tank.type_id.name,
                        "result": ActionResult(r[0]).name if r else None,
                    }
                )


class RepeatTanks(Tanks):
    """The `repeat` game: is a MOVE a tank already has dropped without an echo?"""

    def __init__(self) -> None:
        super().__init__()
        self.plan: list[tuple[int, str, int, Point2]] = []  # (loop, case, tag, target)

    async def _step(self) -> None:
        loop = self.state.game_loop
        self._watch()
        tanks = self.tanks()
        if not self.created:
            if self.time >= 2.0:
                halls = {UnitTypeId.NEXUS, UnitTypeId.COMMANDCENTER, UnitTypeId.HATCHERY}
                hall = [
                    u
                    for u in self.all_units
                    if u.alliance == Alliance.Ally.value and u.type_id in halls
                ]
                if hall:
                    at = hall[0].position.towards(self.game_info.map_center, 6)
                    await self.client.debug_create_unit([[UnitTypeId.SIEGETANK, 2, at, 2]])
                    self.created = True
            return
        if len(tanks) < 2 and not self.plan:
            return
        if not self.plan:
            a, b = sorted(tanks)[:2]
            far = self.game_info.map_center
            ta = tanks[a].position.towards(far, 25)
            tb = tanks[b].position.towards(far, 25)
            self.plan = [
                (loop, "first move A", a, ta),
                (loop, "first move B", b, tb),
                (loop + 68, "same move A", a, ta),
                (loop + 68, "move B 1 cell off", b, Point2((tb.x + 1, tb.y))),
                (loop + 136, "same move A again", a, ta),
            ]
        due = [x for x in self.plan if x[0] <= loop and x[1] not in {s["case"] for s in self.sent}]
        for _, case, tag, target in due:
            tank = tanks.get(tag)
            if tank is None:
                continue
            r = await self.client.actions([UnitCommand(MOVE, tank, target)], return_successes=True)
            self.sent.append(
                {
                    "case": case,
                    "step": 0,
                    "ability": "MOVE_MOVE",
                    "ability_id": MOVE.value,
                    "tag": tag,
                    "loop": loop,
                    "type": tank.type_id.name,
                    "result": ActionResult(r[0]).name if r else None,
                }
            )
        if self.plan and loop > self.plan[-1][0] + 20:
            await self.client.leave()


def main() -> int:
    sys.path.insert(0, str(Path.cwd()))
    from copilot.game_lock import game_lock

    run_dir = Path.cwd() / "runs" / "spikes" / time.strftime("s10x-tank-echo-%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True, exist_ok=True)
    mode = sys.argv[1] if sys.argv[1:] else ""
    bot = (
        AiTanks() if mode in ("ai", "ai-script") else RepeatTanks() if mode == "repeat" else Tanks()
    )
    map_name = MAP
    made: Path | None = None
    if mode == "ai-script":
        from copilot.preflight import require

        made = make_script_map(Path(require(MAP).map_path).parents[1])
        map_name = made.stem
    with game_lock(exclusive=False, label="s10x tank echo (teammate)"):
        players = [
            Bot(Race.Terran, bot, name="us"),
            Computer(Race.Terran, Difficulty.VeryEasy, AIBuild.Macro),
            Computer(Race.Zerg, Difficulty.VeryEasy, AIBuild.Macro),
            Computer(Race.Protoss, Difficulty.VeryEasy, AIBuild.Macro),
        ]
        try:
            asyncio.run(_host_game(maps.get(map_name), players, realtime=False, game_time_limit=60))
        except Exception as e:
            bot.log["error"] = f"{type(e).__name__}: {e}"
        finally:
            if made is not None:
                made.unlink(missing_ok=True)
                if not any(made.parent.iterdir()):
                    made.parent.rmdir()
    bot.log["sent"] = bot.sent
    (run_dir / "result.json").write_text(json.dumps(bot.log, indent=1), encoding="utf-8")
    for loop, types in bot.log.get("types", [])[::10]:
        print("types", loop, types)
    for s in bot.sent:
        print(
            s["case"].ljust(28), s["ability"].ljust(22), s["type"].ljust(16),
            s["result"], "echo", s.get("echo_loop", "-"), "error", s.get("error", "-"),
        )  # fmt: skip
    print(
        "[s10x]", mode, "sieged by the AI:", bot.log.get("sieged"), "markers:",
        bot.log.get("markers"), run_dir, bot.log.get("error"),
    )  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
