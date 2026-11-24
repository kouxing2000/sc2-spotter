"""zerg_money: the money the copilot holds for an overlord, and you spending it, on Simple64,
unattended (Steven, 2026-11-24: "如果前面想预留的钱, 结果被我不小心花掉了怎么办"; the shared
hold, copilot/macro/base.py; docs/races/zerg.md, Z21). About 20 s of wall time.

The game's own opening: 12 drones, 12/14. The copilot morphs a drone (13/14) and saves for the
13 overlord. Once it holds at least SPEND_AT minerals (and not yet 100), the synthetic human
morphs a drone from a larva with them (outside the ledger, as you would). Then:

  said     the coach's money_taken (the 先补领主 line) comes within SAID_BY_S, at most
           1 + max_repeats times in the occasion
  once     none of Zerg's own auto-mode supply lines (supply_warn) in the same occasion: one
           occasion, one line
  hold     "Save ...: Overlord" was on screen (the pipeline's holds), and no hold lasted longer
           than Zerg's max_hold_s + SPENT_BACK_S (your spending sets it back) + HOLD_SLACK_S
  overlord the copilot still orders the overlord by OVERLORD_BY_S
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.synthetic_human import SyntheticHuman
from scenarios.zerg_common import order_ids

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

SPEND_AT = 60  # held for the overlord when the human spends 50 (a drone; at 40 the game refused it)
SAID_BY_S = 3.0
HOLD_SLACK_S = 1.0
# the hold goes on while the money you spent comes back: 50 at about 11 a second (12 drones);
# max_hold_s limits when saving may start, not how long one hold lasts (run 2: 12.1 s)
SPENT_BACK_S = 5.0
OVERLORD_BY_S = 40.0
END_S = 45.0
MORPH_DRONE = AbilityId.LARVATRAIN_DRONE
MORPH_OVERLORD = AbilityId.LARVATRAIN_OVERLORD.value
SUPPLY_LINES = ("supply_blocked", "supply_soon")


@dataclass
class Results:
    spent_at_s: float | None = None
    held_when_spent: int = 0
    money_lines: int = 0
    said_after_s: float | None = None
    supply_lines: int = 0  # Zerg's own auto-mode supply lines in the occasion
    save_seen: str | None = None  # a "Save ..." line the pipeline showed
    holds: list[tuple[str, float]] = field(default_factory=list)  # (item, seconds) ended
    overlord_s: float | None = None
    said_ok: bool = False
    once_ok: bool = False
    hold_ok: bool = False
    overlord_ok: bool = False
    notes: list[str] = field(default_factory=list)


class ZergMoneyScenario:
    def __init__(self, max_hold_s: float, max_said: int) -> None:
        self.max_hold_s = max_hold_s
        self.max_said = max_said
        self.results = Results()
        self.finished = False
        self.human: SyntheticHuman | None = None
        self._before = 0  # supply lines before the spending

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="zerg_money")
        self.human = SyntheticHuman(bot)

    def _lines(self, bot: CopilotBot, rules: tuple[str, ...]) -> int:
        lines = bot.copilot.stats.coach_lines
        return sum(sum(lines[r].values()) for r in rules if r in lines)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        r, t = self.results, bot.time
        for hold in bot.copilot.holds:
            if hold.who == "auto_supply" and r.save_seen is None:
                r.save_seen = f"Save {hold.held}: {hold.item}"
        budget = bot.copilot.budget
        held = budget.last.get("auto_supply", 0) if budget is not None else 0
        if r.spent_at_s is None and SPEND_AT <= held < 100 and self.human is not None:
            larva = [u.tag for u in bot.larva if not order_ids(u)]
            if larva:
                await self.human.order(larva[:1], MORPH_DRONE)
                r.spent_at_s, r.held_when_spent = round(t, 2), held
                self._before = self._lines(bot, SUPPLY_LINES)
        if r.spent_at_s is not None and r.overlord_s is None:
            r.money_lines = self._lines(bot, ("money_taken",))
            if r.money_lines and r.said_after_s is None:
                r.said_after_s = round(t - r.spent_at_s, 2)
            r.supply_lines = self._lines(bot, SUPPLY_LINES) - self._before
        if r.overlord_s is None and any(
            MORPH_OVERLORD in order_ids(u) for u in bot.units.of_type({UnitTypeId.EGG})
        ):
            r.overlord_s = round(t, 2)
        if t >= END_S:
            self._finish(bot)
            await bot.client.leave()

    def _finish(self, bot: CopilotBot) -> None:
        r = self.results
        r.holds = [
            (item, s)
            for who, item, s in (bot.copilot.budget.finished if bot.copilot.budget else [])
            if who == "auto_supply"
        ]
        r.said_ok = (
            r.said_after_s is not None
            and r.said_after_s <= SAID_BY_S
            and 1 <= r.money_lines <= self.max_said
        )
        r.once_ok = r.spent_at_s is not None and r.supply_lines == 0
        longest = max((s for _, s in r.holds), default=0.0)
        limit = self.max_hold_s + SPENT_BACK_S + HOLD_SLACK_S
        r.hold_ok = r.save_seen is not None and longest <= limit
        r.overlord_ok = r.overlord_s is not None and r.overlord_s <= OVERLORD_BY_S
        if r.spent_at_s is None:
            r.notes.append(f"the copilot never held {SPEND_AT}+ for the overlord")
        self.finished = True
        bot.telemetry.emit("zerg_money_results", **asdict(r))

    def report(self) -> dict[str, Any]:
        r = self.results
        verdict = "PASS" if (r.said_ok and r.once_ok and r.hold_ok and r.overlord_ok) else "FAIL"
        return {"scenario": "zerg_money", "verdict": verdict, **asdict(r)}


def run(cfg: Config, **_: object) -> int:
    cfg = with_overrides(
        cfg, {"game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}}}
    )
    played = cfg.for_race()
    said = 1 + played.coach.money_taken.max_repeats
    scenario = ZergMoneyScenario(played.macro.auto_supply.max_hold_s, said)
    outcome = run_copilot_game(
        cfg, realtime=False, run_prefix="scenario-zerg_money", scenario=scenario, game_time_limit=90
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[zerg_money] result")
    for key, value in results.items():
        print(f"  {key}: {value}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
