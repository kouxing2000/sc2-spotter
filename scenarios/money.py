"""money: the money the copilot holds for the supply building (Steven, 2026-11-24: "如果前面想
预留的钱, 结果被我不小心花掉了怎么办? 有没有一种办法可以避免这种情况"; deviation 97).

SC2 takes a building's money when the worker gets the build order (this scenario's first runs:
100 -> 0 minerals in one step, the building placed 2.5 s later), so what the copilot holds is
the saving up before it (Protoss: the opening pylon) and the step it is paid in.

Unattended, not realtime, one short game per race (`--race` for one), on Simple64 vs a VeryEasy
Zerg. auto_supply and auto_worker are on auto; the coach speaks into a fake voice
(scenarios/coach_steps.py's).
  protoss  the copilot saves for the opening pylon ("Save 100: Pylon" on screen, at most
           max_hold_s ahead); while it saves, the synthetic human (as Steven might, by
           accident) trains a probe with it. Supply will block soon, so the coach says
           "钱被用了, 先补水晶塔", at most twice (on auto). The copilot saves again and builds
           the pylon; then no Save line.
  terran   the human trains an SCV while the depot is wanted but not paid for and nothing is
           held: that money was not held, nothing is said. The copilot then saves for the
           depot ("Save 100: Supply Depot"), at most max_hold_s: the opening's supply building
           gets its minerals first for every race since 2026-11-26 (P10; before, Terran held
           nothing, and this check allowed 1 s: the nightly of 2026-12-01 held 3.9 s).
Checks: those lines, the human's spending took money, the building placed afterwards, the
summary's hold lengths (short), no error and ledger refused 0.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.overlay.draw import save_line
from copilot.races import get_race
from copilot.runner import run_copilot_game, write_json
from copilot.telemetry.refusals import unexpected
from scenarios.recording import silent_voice
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

RACES = ("protoss", "terran")
SUPPLY = {"terran": UnitTypeId.SUPPLYDEPOT, "protoss": UnitTypeId.PYLON}
TRAIN = {"terran": AbilityId.COMMANDCENTERTRAIN_SCV, "protoss": AbilityId.NEXUSTRAIN_PROBE}
WORDS = {"terran": "钱被用了，先补补给站", "protoss": "钱被用了，先补水晶塔"}
SAVE = {"terran": "Save 100: Supply Depot", "protoss": "Save 100: Pylon"}
SAID = {"terran": (0, 0), "protoss": (1, 2)}  # how many times the line may be said
# the longest hold allowed. Terran: P10 holds for the opening's depot too (every race since
# 2026-11-26), at most max_hold_s once it can be paid (None: the config's, and HOLD_SLACK_S)
MAX_HOLD_S: dict[str, float | None] = {"terran": None, "protoss": 10.0}
HOLD_SLACK_S = 0.25  # a few steps
WORKER_COST = 50
END_GRACE_S = 3.0  # after the building is placed: the line is not said again
TIME_LIMIT_S = 90


@dataclass
class Results:
    race: str = ""
    save_lines: list[str] = field(default_factory=list)  # distinct Save lines before placing
    held_when_spent: int = 0  # what the copilot held for the building when the human spent
    spent_at: float | None = None
    minerals_before: int = 0
    minerals_after: int | None = None
    placed_at: float | None = None  # the supply building placed (after the spending)
    save_at_end: str | None = None
    spoken: list[tuple[float, str]] = field(default_factory=list)
    said: int = 0  # the money_taken line
    holds: dict[str, Any] = field(default_factory=dict)  # the summary's hold lengths
    ledger: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)


class MoneyScenario:
    def __init__(self, race: str, max_hold_s: float = 4.0) -> None:
        self.race = race
        limit = MAX_HOLD_S[race]
        self.max_hold_s = limit if limit is not None else max_hold_s + HOLD_SLACK_S
        self.results = Results(race=race)
        self.human: SyntheticHuman | None = None
        self.finished = False
        self.phase = "wait"
        self._end_at = 0.0

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)

        heard = self.results.spoken
        bot.copilot.speaker = silent_voice(bot, lambda t, text: heard.append((t, text)))
        bot.telemetry.emit("scenario_start", scenario="money", race=self.race)

    def held(self, bot: CopilotBot) -> int:
        """What the copilot held for the supply building in its last step."""
        return sum(h.held for h in bot.copilot.holds if h.who == "auto_supply")

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        t, r = bot.time, self.results
        if t > TIME_LIMIT_S - 10:
            r.notes.append(f"time is up in phase {self.phase}")
            await self._end(bot)
            return
        line = save_line(bot.copilot)  # the copilot's last step (it runs after this)
        built = len(bot.structures(SUPPLY[self.race]))
        if built == 0 and line and line not in r.save_lines:
            r.save_lines.append(line)
        if self.phase == "wait":
            if built:
                r.notes.append("placed before the human spent")
                await self._end(bot)
            elif self._spend_now(bot):
                await self._spend(bot)
                self.phase = "spent"
            return
        if self.phase == "spent":
            if r.minerals_after is None:
                r.minerals_after = bot.minerals  # the step after the order
            if built:
                r.placed_at = round(t, 1)
                self._end_at = t + END_GRACE_S
                self.phase = "end"
            return
        if self.phase == "end" and t >= self._end_at:
            r.save_at_end = line
            await self._end(bot)

    def _spend_now(self, bot: CopilotBot) -> bool:
        if bot.minerals < WORKER_COST or bot.time < 2.0:
            return False
        held = self.held(bot)
        if self.race == "protoss":  # while it saves up: the money it holds
            return WORKER_COST <= held < 100
        return held == 0 and bot.minerals < 100 and bot.supply_left <= 3  # wanted, not held

    async def _spend(self, bot: CopilotBot) -> None:
        """The human's part: one worker at the main base."""
        assert self.human is not None
        r = self.results
        hall = bot.townhalls.ready.first
        r.held_when_spent = self.held(bot)
        r.minerals_before = bot.minerals
        await self.human.order([hall.tag], TRAIN[self.race], queue=True)
        r.spent_at = round(bot.time, 1)

    async def _end(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self.finished = True
        bot.telemetry.emit("money_results", **asdict(self.results))
        await bot.client.leave()

    def report(self, error: str | None, summary: dict[str, Any]) -> dict[str, Any]:
        r = self.results
        r.ledger = summary.get("ledger") or {}
        r.holds = summary.get("holds") or {}
        r.said = sum(1 for _, text in r.spoken if text.startswith(WORDS[self.race]))
        lengths = r.holds.get(get_race(self.race).supply_item) or {}
        low, high = SAID[self.race]
        r.checks = {
            "no_error": error is None and not r.notes,
            "save_line_seen": SAVE[self.race] in r.save_lines,
            "human_spent": r.minerals_after is not None and r.minerals_after < r.minerals_before,
            "said_as_expected": low <= r.said <= high,
            "placed_afterwards": r.placed_at is not None,
            "no_save_line_at_end": r.save_at_end is None,
            "holds_short": bool(lengths) and lengths.get("max_s", 99) <= self.max_hold_s,
            "ledger_refused_0": r.ledger.get("refused", 0) == 0,
            "game_refused_allowed": not unexpected(r.ledger, "scenario-money"),
        }
        verdict = "PASS" if all(r.checks.values()) else "FAIL"
        return {"scenario": "money", "verdict": verdict, **asdict(r)}


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    races = (race,) if race else RACES
    verdicts = {name: _one(cfg, name) for name in races}
    print("\n[money] " + ", ".join(f"{k}: {v}" for k, v in verdicts.items()), flush=True)
    return 0 if all(v == "PASS" for v in verdicts.values()) else 1


def _one(cfg: Config, race: str) -> str:
    if race not in RACES:
        print(f"[money] {race}: not covered (Protoss and Terran; Zerg folds in later)")
        return "ERROR"
    on = {"mode": "auto"}
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "coach": {"chat_next": False},
            "macro": {"auto_supply": on, "auto_worker": on, "auto_repair": {"mode": "off"}},
        },
    )
    scenario = MoneyScenario(race, cfg.macro.auto_supply.max_hold_s)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix=f"scenario-money-{race}",
        scenario=scenario,
        game_time_limit=TIME_LIMIT_S,
    )
    results = scenario.report(outcome.error, outcome.summary)
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[money] {race} result")
    for key in (
        "save_lines",
        "held_when_spent",
        "spent_at",
        "minerals_before",
        "minerals_after",
        "placed_at",
        "said",
        "spoken",
        "holds",
        "save_at_end",
        "notes",
        "checks",
        "verdict",
    ):
        print(f"  {key}: {results[key]}")
    led = results["ledger"]
    print(
        f"  ledger: {led.get('issued')} sent, {led.get('echoes')} echoes, "
        f"{led.get('echoes_missing')} missing, {led.get('refused')} refused, "
        f"game errors {led.get('game_errors')}"
    )
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    return "ERROR" if outcome.error else str(results["verdict"])
