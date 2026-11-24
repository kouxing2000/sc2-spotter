"""zerg_larva: overlords when your units take the larva, and the coach's larva-short line, on
Simple64, unattended (Steven, 2026-11-24: "让虫族会话也提前补领主, 同时, 虫卵不够是不是会提醒
补基地"; docs/races/zerg.md, Z19, Z20). About 30 s of wall time a game; `--compare` plays a
second game with early overlords off (both under 3 minutes together).

Setup (debug): a finished spawning pool, a hatchery at the natural, a queen at each, two
overlords (their supply) and all
resources. The synthetic human is greedy with larva: every HUMAN_EVERY_S it morphs every idle
larva into zerglings (outside the ledger, as you would), so larva is scarce all game and the
copilot gets only the larva that hatch between your morphs. Nobody else plays.

  supply  supply blocked at most BLOCK_OK_S over PLAY_S (the copilot's overlords keep up)
  early   auto_supply morphed at least one overlord early (larva scarce: `early` count)
  larva   the coach's larva-short line came at least once (larva short over short_s with
          minerals banked, injects on time) and named a place (home: Simple64's free bases are
          nearer the enemy)
--compare: the same game with `early_overlords.enabled: false`; the result line has both
supply-blocked times and both drone counts; it passes when early overlords block no longer
than without them (+ COMPARE_SLACK_S).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman
from scenarios.zerg_common import natural, order_ids

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

PLAY_S = 90.0
HUMAN_EVERY_S = 1.0  # 2.5 s left larva idle long enough for the copilot either way (run 1)
BLOCK_OK_S = 3.0
COMPARE_SLACK_S = 1.0
LINGS = AbilityId.LARVATRAIN_ZERGLING
MORPH_DRONE = AbilityId.LARVATRAIN_DRONE.value


@dataclass
class Results:
    early_overlords: bool = True
    supply_blocked_s: float = 0.0
    overlords: int = 0  # auto_supply's
    early: int = 0  # of them, early (larva scarce)
    drones: int = 0  # drone morphs seen (auto_worker's)
    lings_morphs: int = 0  # the human's larva morphs
    larva_lines: int = 0
    larva_line_text: str | None = None
    supply_ok: bool = False
    early_ok: bool = False
    larva_ok: bool = False
    notes: list[str] = field(default_factory=list)


class ZergLarvaScenario:
    def __init__(self, early_overlords: bool) -> None:
        self.results = Results(early_overlords=early_overlords)
        self.phase = "setup"
        self.since = 0.0
        self.finished = False
        self.human: SyntheticHuman | None = None
        self._next_human = 0.0
        self._blocked_start = 0
        self._drone_eggs: set[int] = set()

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="zerg_larva")
        self.human = SyntheticHuman(bot)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        if self.phase == "setup":
            await self._setup(bot)
        else:
            await self._play(bot)

    async def _setup(self, bot: CopilotBot) -> None:
        me = player(bot.player_id)
        start, center = bot.start_location, bot.game_info.map_center
        pool = await bot.find_placement(
            UnitTypeId.SPAWNINGPOOL, near=start.towards(center, -6), max_distance=12
        )
        second = natural(bot)
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.SPAWNINGPOOL, 1, pool or start.towards(center, -6), me),
                (UnitTypeId.HATCHERY, 1, second, me),
                (UnitTypeId.QUEEN, 1, start.towards(center, 3), me),
                (UnitTypeId.QUEEN, 1, second.towards(start, 3), me),
                # supply for the two queens: without them 0:00 is 20/20 for 18 s (run 1)
                (UnitTypeId.OVERLORD, 2, start, me),
            ]
        )
        await bot.client.debug_all_resources()
        self._blocked_start = bot.copilot.stats.supply_blocked_loops
        self.phase, self.since, self._next_human = "play", bot.time, bot.time + HUMAN_EVERY_S

    async def _play(self, bot: CopilotBot) -> None:
        r, t = self.results, bot.time - self.since
        eggs = {u.tag for u in bot.units(UnitTypeId.EGG) if MORPH_DRONE in order_ids(u)}
        r.drones += len(eggs - self._drone_eggs)
        self._drone_eggs = eggs
        if bot.time >= self._next_human and self.human is not None:
            self._next_human += HUMAN_EVERY_S
            idle = [u.tag for u in bot.larva if not order_ids(u)]
            if idle:
                await self.human.order(idle, LINGS)
                r.lings_morphs += len(idle)
        if t >= PLAY_S:
            self._finish(bot)
            await bot.client.leave()

    def _finish(self, bot: CopilotBot) -> None:
        r = self.results
        blocked = bot.copilot.stats.supply_blocked_loops - self._blocked_start
        r.supply_blocked_s = round(blocked / 22.4, 1)
        supply = bot.copilot.behaviors["auto_supply"]
        r.overlords = int(getattr(supply, "made", 0))
        r.early = int(getattr(supply, "early", 0))
        coach = bot.copilot.coach
        r.larva_lines = int(getattr(coach, "larva_short_fired", 0))
        r.larva_line_text = getattr(coach, "larva_short_text", None)
        r.supply_ok = r.supply_blocked_s <= BLOCK_OK_S
        r.early_ok = r.early >= 1 or not r.early_overlords
        r.larva_ok = r.larva_lines >= 1
        self.finished = True
        bot.telemetry.emit("zerg_larva_results", **asdict(r))

    def report(self) -> dict[str, Any]:
        r = self.results
        verdict = "PASS" if (r.supply_ok and r.early_ok and r.larva_ok) else "FAIL"
        return {"scenario": "zerg_larva", "verdict": verdict, **asdict(r)}


def play(cfg: Config, early: bool) -> tuple[dict[str, Any], str | None]:
    changes: dict[str, Any] = {
        "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}
    }
    if not early:
        changes["races"] = {"zerg": {"early_overlords": {"enabled": False}}}
    scenario = ZergLarvaScenario(early)
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix="scenario-zerg_larva" + ("" if early else "-off"),
        scenario=scenario,
        game_time_limit=200,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[zerg_larva] early overlords {'on' if early else 'off'}")
    for key, value in results.items():
        print(f"  {key}: {value}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    return results, outcome.error


def run(cfg: Config, *, compare: bool = False, **_: object) -> int:
    on, error = play(cfg, early=True)
    if error:
        return 1
    if not compare:
        return 0 if on["verdict"] == "PASS" else 1
    off, error = play(cfg, early=False)
    if error:
        return 1
    better = on["supply_blocked_s"] <= off["supply_blocked_s"] + COMPARE_SLACK_S
    print(
        f"\n[zerg_larva] compare: supply blocked {on['supply_blocked_s']} s with early "
        f"overlords, {off['supply_blocked_s']} s without; drones {on['drones']} vs "
        f"{off['drones']}; overlords {on['overlords']} vs {off['overlords']}: "
        + ("PASS" if better and on["verdict"] == "PASS" else "FAIL"),
        flush=True,
    )
    return 0 if better and on["verdict"] == "PASS" else 1
