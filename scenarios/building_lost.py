"""building_lost: the coach's lost-building line, every race (Steven, 2026-12-15: "如果发现是
一个关键建筑会影响我们出兵什么的, 那我们需要 Copilot 提醒我们去把它 rebuild 出来呀";
copilot/coach/rules_lost.py, deviation 304; rule 7). `--race terran` (default), `protoss`,
`zerg`. On Simple64 vs a VeryEasy
Zerg, nobody plays but the synthetic human, not realtime; auto_worker, auto_supply and auto_gas off
(nothing else builds; auto_step is off by default).

Setup (debug, at the start): minerals; two of the race's key building (two barracks, two
cybernetics cores with a gateway, two spawning pools) and its never-key building (two supply
depots, two pylons, an extractor on the main's nearest geyser). The build: one step far off
(supply 190) and the army mix the key building stops (Protoss stalkers, Zerg zerglings; Terran
marines, but a barracks is production: its line names no unit). Timeline, game seconds:
  KILL_ONE_S        every never-key building and one key building die (debug): nothing said
  KILL_LAST_S       the other key building dies: "兵营没了, 补一个" ("控制核心没了, 追猎者
                    出不来, 补一个", "血池没了, 跳虫出不来, 补一个") within LINE_WITHIN_S,
                    "Rebuild: ..." on screen
  first + repeat_s  said again (coach.building_lost.repeat_s)
  + NEEDS_AFTER_S   what the game needs before a worker may build one, by debug (Terran a depot,
                    Protoss a pylon for power); + PLACE_AFTER_S the synthetic human sends a
                    worker to build a new one
  first + 2 x repeat_s + END_AFTER_S   the end: the third line (it would come at first + 2 x
                    repeat_s) was not said
Checks: quiet (nothing said before the last one died), first (one line, the race's words,
within LINE_WITHIN_S, Rebuild: on screen), repeat (the second at first + repeat_s, within
TOLERANCE_S), placed (a new one seen, being built or done), stopped (two lines in all).
Pass: all of them. About 110 game seconds.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import RUNS_DIR
from scenarios.common import find_pathable, player
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from sc2.position import Point2

    from copilot.bot import CopilotBot

U = UnitTypeId
KILL_ONE_S = 4.0
KILL_LAST_S = 12.0
LINE_WITHIN_S = 3.0  # the first line this soon after the last one died
TOLERANCE_S = 1.5  # the repeat this close to first + repeat_s (evaluations every 0.5 s)
NEEDS_AFTER_S = 3.0  # after the repeat: what the game needs to build one
PLACE_AFTER_S = 5.0  # after the repeat: the worker sent
END_AFTER_S = 6.0  # after first + 2 x repeat_s: the end
GIVE_UP_S = 140.0  # no first line by then: the end (it fails)


@dataclass(frozen=True)
class Case:
    key: UnitTypeId  # two of these: one dies while the other stands, then the other
    never: UnitTypeId  # never key: all of them die with the first key building
    never_count: int
    build: AbilityId  # the worker's order for a new key building
    needs: UnitTypeId | None  # made by debug before the worker goes (the game's requirement)
    army: str  # the build's army mix
    blocks: str | None  # the unit the line names (None: production, no unit)
    stays: UnitTypeId | None = None  # made at the start, left standing (its maker's requirement)


RACES = {
    "terran": Case(
        U.BARRACKS, U.SUPPLYDEPOT, 2, AbilityId.TERRANBUILD_BARRACKS, U.SUPPLYDEPOT, "MARINE", None
    ),
    "protoss": Case(
        U.CYBERNETICSCORE,
        U.PYLON,
        2,
        AbilityId.PROTOSSBUILD_CYBERNETICSCORE,
        U.PYLON,
        "STALKER",
        "STALKER",
        stays=U.GATEWAY,
    ),
    "zerg": Case(
        U.SPAWNINGPOOL,
        U.EXTRACTOR,
        1,
        AbilityId.ZERGBUILD_SPAWNINGPOOL,
        None,
        "ZERGLING",
        "ZERGLING",
    ),
}
LATE = {"terran": "ENGINEERINGBAY", "protoss": "FORGE", "zerg": "EVOLUTIONCHAMBER"}


def expected(race: str, language: str = "zh") -> str:
    """The line the race's case should say, in game.language."""
    from copilot.coach.messages import load_messages

    words = load_messages(race=race, language=language)
    case = RACES[race]
    name = words.unit_name(case.key.name)
    if case.blocks is None:
        return words.reminder("building_lost").format(name=name)
    return words.reminder("building_lost_blocks").format(
        name=name, unit=words.unit_name(case.blocks)
    )


def build_file(race: str) -> str:
    path = RUNS_DIR / f"building-lost-build-{race}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    late = LATE[race]
    path.write_text(
        "\n".join(
            [
                f"name: building lost test ({race})",
                f"key: buildinglosttest{race}",
                f"race: {race}",
                "steps:",
                f"  - {{ supply: 190, item: {late}, say: 后面, label: Later }}",
                "army:",
                f"  {RACES[race].army}: 1",
                "",
            ]
        ),
        encoding="utf-8",
    )
    return str(path)


class BuildingLostScenario:
    def __init__(self, race: str, language: str, repeat_s: float, max_repeats: int) -> None:
        self.race = race
        self.case = RACES[race]
        self.words = expected(race, language)
        self.repeat_s, self.max_repeats = repeat_s, max_repeats
        self.heard: list[dict[str, Any]] = []
        self.human: SyntheticHuman | None = None
        self.key_tags: list[int] = []  # the two made at the start
        self.killed: dict[str, float] = {}  # "one", "last": when
        self.needs_at: float | None = None
        self.sent: dict[str, Any] | None = None  # the worker's order
        self.placed_at: float | None = None  # a new key building first seen
        self.spot: Point2 | None = None  # where the new one goes
        self.finished = False

    async def on_start(self, bot: CopilotBot) -> None:
        coach = bot.copilot.coach
        step = coach.step

        def recording(snap: Any, *args: Any) -> Any:
            out = step(snap, *args)
            for r in out:
                if r.rule == "building_lost":
                    self.heard.append(
                        {
                            "t": round(snap.time, 1),
                            "text": r.text,
                            "keys": r.keys,
                            "shown": coach.make_line,
                        }
                    )
            return out

        coach.step = recording  # type: ignore[method-assign]
        self.human = SyntheticHuman(bot)
        c, me = self.case, player(bot.player_id)
        await bot.client.debug_minerals()
        start, middle = bot.start_location, bot.game_info.map_center
        units: list[tuple[UnitTypeId, int, Any, Any]] = []
        spots = []
        for i, d in enumerate((7, 10)):
            spot = find_pathable(bot, start.towards(middle, d).offset((0, 3 * i - 1.5)))
            units.append((c.key, 1, spot, me))
            spots.append(spot)
        if c.stays is not None:
            spot = find_pathable(bot, start.towards(middle, 13).offset((0, -1.5)))
            units.append((c.stays, 1, spot, me))
        if c.never == U.EXTRACTOR:
            geyser = min(bot.vespene_geyser, key=lambda g: g.distance_to(start))
            units.append((c.never, 1, geyser.position, me))
        else:
            for spot in spots[: c.never_count]:
                units.append((c.never, 1, find_pathable(bot, spot.offset((0, 3.5))), me))
        await bot.client.debug_create_unit(units)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        c, t = self.case, bot.time
        if "one" not in self.killed:
            if t < KILL_ONE_S:
                return
            keys = bot.structures(c.key).ready
            never = bot.structures(c.never)
            if len(keys) < 2 or len(never) < c.never_count:
                return  # not all there yet
            self.key_tags = sorted(u.tag for u in keys)
            await bot.client.debug_kill_unit([self.key_tags[0], *(u.tag for u in never)])
            self.killed["one"] = round(t, 1)
            return
        if "last" not in self.killed:
            if t >= KILL_LAST_S:
                await bot.client.debug_kill_unit([self.key_tags[1]])
                self.killed["last"] = round(t, 1)
            return
        self._watch_new(bot, t)
        first = self.heard[0]["t"] if self.heard else None
        if first is None:
            if t >= GIVE_UP_S:
                await self._end(bot)
            return
        repeat_at = first + self.repeat_s
        if self.needs_at is None and t >= repeat_at + NEEDS_AFTER_S:
            await self._needs(bot)
        elif self.sent is None and self.needs_at is not None and t >= repeat_at + PLACE_AFTER_S:
            await self._send(bot)
        if t >= first + 2 * self.repeat_s + END_AFTER_S:
            await self._end(bot)

    def _watch_new(self, bot: CopilotBot, t: float) -> None:
        if self.placed_at is not None:
            return
        if any(u.tag not in self.key_tags for u in bot.structures(self.case.key)):
            self.placed_at = round(t, 1)

    async def _needs(self, bot: CopilotBot) -> None:
        """The spot for the new one, and what the game needs first there (a depot, a pylon)."""
        c, start, middle = self.case, bot.start_location, bot.game_info.map_center
        self.needs_at = round(bot.time, 1)
        near = start.towards(middle, 6)
        if c.needs is None:
            self.spot = await bot.find_placement(c.key, near=near, max_distance=10)
            return
        at = await bot.find_placement(c.needs, near=near, max_distance=10)
        if at is None:
            return
        await bot.client.debug_create_unit([(c.needs, 1, at, player(bot.player_id))])
        self.spot = at.offset((3, 0))  # next to it (in a pylon's power), found when sent

    async def _send(self, bot: CopilotBot) -> None:
        """The synthetic human sends the nearest worker to build one (outside the ledger)."""
        assert self.human is not None
        c = self.case
        self.sent = {"t": round(bot.time, 1)}
        near = self.spot
        if near is None:
            self.sent["error"] = "no spot"
            return
        # next to what it needs (within a pylon's 6.5 of power); Zerg's spot was found already
        at = await bot.find_placement(c.key, near=near, max_distance=2 if c.needs else 0)
        workers = list(bot.workers)
        if at is None or not workers:
            self.sent["error"] = f"no spot ({at}) or no worker ({len(workers)})"
            return
        worker = min(workers, key=lambda w: w.distance_to(at))
        await self.human.order([worker.tag], c.build, at)
        self.sent.update(
            {
                "worker": worker.tag,
                "spot": (round(at.x, 1), round(at.y, 1)),
                "result": self.human.last_result,
            }
        )

    async def _end(self, bot: CopilotBot) -> None:
        self.finished = True
        await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        """run_scenario's: the results (a game error fails them there)."""
        return self.results()

    def results(self) -> dict[str, Any]:
        heard = self.heard
        last = self.killed.get("last")
        first = heard[0] if heard else None
        sent_at = self.sent.get("t") if self.sent is not None else None
        checks = {
            "quiet": last is not None and all(h["t"] >= last for h in heard),
            "first": first is not None
            and last is not None
            and first["t"] - last <= LINE_WITHIN_S
            and first["text"] == self.words
            and str(first["shown"]).startswith("Rebuild: "),
            "repeat": len(heard) >= 2
            and first is not None
            and abs(heard[1]["t"] - first["t"] - self.repeat_s) <= TOLERANCE_S
            and heard[1]["text"] == self.words,
            "placed": self.placed_at is not None and sent_at is not None,
            # the third (first + 2 x repeat_s) not said: a new one was on its way
            "stopped": len(heard) == 2 and self.max_repeats >= 2,
        }
        return {
            "scenario": "building_lost",
            "race": self.race,
            "verdict": "PASS" if all(checks.values()) else "FAIL",
            "checks": checks,
            "heard": heard,
            "expected": self.words,
            "killed": self.killed,
            "needs_at": self.needs_at,
            "sent": self.sent,
            "placed_at": self.placed_at,
        }


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    race = race or "terran"
    if race not in RACES:
        print(f"[building_lost] --race: one of {', '.join(RACES)}, not {race!r}", flush=True)
        return 2
    off = {"mode": "off"}
    changes = {
        "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "coach": {"build": build_file(race)},
        "macro": {k: off for k in ("auto_worker", "auto_supply", "auto_gas", "auto_step")},
    }
    cfg = with_overrides(cfg, changes)
    lost = cfg.coach.building_lost
    scenario = BuildingLostScenario(race, cfg.game.language, lost.repeat_s, lost.max_repeats)
    prefix = f"scenario-building_lost-{race}"
    limit = int(GIVE_UP_S + 2 * lost.repeat_s + 30)
    return run_scenario(cfg, "building_lost", scenario, limit, run_prefix=prefix, show=show)


def show(results: dict[str, Any]) -> list[str]:
    """Printed before the fixed fields: what was said when, the setup's times, the checks."""
    rows = [f"{h['t']:5.1f}s {h['text']}  [{h['keys']}]  {h['shown']}" for h in results["heard"]]
    rows.append(f"expected: {results.get('expected')}")
    rows.append(
        f"killed {results.get('killed')}, needs at {results.get('needs_at')}, "
        f"sent {results.get('sent')}, placed at {results.get('placed_at')}"
    )
    rows.append(f"checks: {results.get('checks')}")
    return rows
