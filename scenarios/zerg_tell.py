"""zerg_tell: auto_queens tells you first and trains a queen only if you have not (Steven,
2026-11-24; copilot/races/zerg_tell.py, docs/races/zerg.md Z22), on Simple64, unattended.
About 30 s of wall time.

At POOL_AT_S a spawning pool and an overlord appear (debug; the overlord: a queen's supply, run
5 waited for the 13 overlord): one hatchery, 3 queens wanted, and the copilot cannot pay for
one (its drones spent the money). One hatchery first, so the refusal's occasion is its own (with
two, the other hatchery's line may already cover it: run 3). Then:

  told     "补女王" (reminders.queens_short) within SAID_BY_S of the pool; one line an occasion:
           the lines at the end are the occasions told
  refusal  once that first turn is over, whenever the copilot may order (no turn running, the
           hatchery idle) and the money is there, the synthetic human morphs drones from larva
           with it first, outside the ledger, in that step (both saw the same bank; the larva
           is there: the copilot saves for the inject queen, its drones wait). SC2 does not take
           the copilot's queen: it answers Success and drops it, no error (run 2), so
           auto_queens counts it "dropped" when the hatchery does not carry it (DROPPED_S).
           At most MAX_SPENDS (run 1's single try at the turn's end missed: the overlord's
           hold came first). A new occasion: the line within SAID_BY_S of the refusal
  copilot  you do nothing then: the copilot's queen is ordered tell_first_s after the money for
           it is back (no earlier than TURN_SLACK_S before, at most LATE_S after)
  yours    then a hatchery appears at the natural (debug): it cannot pay for its queen (it just
           paid for one), the line; the synthetic human trains that queen REACT_S after the
           money is there. The copilot orders none (AFTER_YOURS_S), the occasion ends as yours
  price    no queen order refused before the human spent, only the one refusal (175 from the
           game data, Z22)

remind_cooldown_s is 5 s here (30 s in the config) so that the occasions, a few seconds apart,
each get their line; the cooldown itself is in the unit tests (test_race_zerg_tell.py).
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
    from copilot.races.zerg_queens import AutoQueens

POOL_AT_S = 2.0
SAID_BY_S = 1.5
TURN_SLACK_S = 0.3
LATE_S = 2.0
REACT_S = 1.0  # your reaction to the money being there
AFTER_YOURS_S = 3.0  # watched after your queen: the copilot orders none
END_S = 130.0
COOLDOWN_S = 5.0
MAX_SPENDS = 8
STEP_S = 2 / 22.4  # an order is seen in the step after it was sent
TRAIN_QUEEN = AbilityId.TRAINQUEEN_QUEEN
MORPH_DRONE = AbilityId.LARVATRAIN_DRONE


@dataclass
class Results:
    pool_s: float | None = None
    lines_s: list[float] = field(default_factory=list)  # each 补女王 line
    occasions: list[dict[str, Any]] = field(default_factory=list)  # told, money, end
    spends: list[float] = field(default_factory=list)  # the human spent the money (each try)
    spent: int = 0  # drones morphed with it
    refused: dict[str, int] = field(default_factory=dict)
    refused_s: float | None = None  # the refusal showed
    copilot_s: float | None = None  # the copilot's queen after the refusal (sent)
    natural_s: float | None = None  # the second hatchery appeared
    yours_s: float | None = None  # you trained one in your turn
    copilot_orders: list[float] = field(default_factory=list)  # every queen order (sent)
    told_ok: bool = False
    refusal_ok: bool = False
    copilot_ok: bool = False
    yours_ok: bool = False
    price_ok: bool = False
    notes: list[str] = field(default_factory=list)


class ZergTellScenario:
    def __init__(self) -> None:
        self.results = Results()
        self.finished = False
        self.human: SyntheticHuman | None = None
        self._lines = 0
        self._sent = 0
        self._told_at: int | None = None
        self._open: dict[str, Any] | None = None  # the occasion being watched

    async def on_start(self, bot: CopilotBot) -> None:
        bot.telemetry.emit("scenario_start", scenario="zerg_tell")
        self.human = SyntheticHuman(bot)

    def _queens(self, bot: CopilotBot) -> AutoQueens:
        return bot.copilot.behaviors["auto_queens"]  # type: ignore[return-value]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        r, t = self.results, bot.time
        if r.pool_s is None:
            if t >= POOL_AT_S:
                await self._setup(bot)
            return
        q = self._queens(bot)
        self._watch(bot, q)
        if r.refused_s is None:
            await self._spend(bot, q)
        elif r.copilot_s is not None and r.natural_s is None:
            me = player(bot.player_id)
            await bot.client.debug_create_unit([(UnitTypeId.HATCHERY, 1, natural(bot), me)])
            r.natural_s = round(t, 2)
        elif r.natural_s is not None and r.yours_s is None:
            await self._yours(bot, q)
        done = r.yours_s is not None and t - r.yours_s >= AFTER_YOURS_S
        if done or t >= END_S:
            self._finish(bot)
            await bot.client.leave()

    async def _setup(self, bot: CopilotBot) -> None:
        start, center = bot.start_location, bot.game_info.map_center
        spot = await bot.find_placement(
            UnitTypeId.SPAWNINGPOOL, near=start.towards(center, -6), max_distance=12
        )
        me = player(bot.player_id)
        await bot.client.debug_create_unit(
            [
                (UnitTypeId.SPAWNINGPOOL, 1, spot or start.towards(center, -6), me),
                (UnitTypeId.OVERLORD, 1, start, me),
            ]
        )
        self.results.pool_s = round(bot.time, 2)

    def _watch(self, bot: CopilotBot, q: AutoQueens) -> None:
        """The lines, the occasions (told, money, how they ended), the copilot's orders and the
        refusal, as auto_queens shows them before this step's pipeline."""
        r, t, tell = self.results, round(bot.time, 2), q.tell
        lines = sum(bot.copilot.stats.coach_lines.get("queens_short", {}).values())
        if lines > self._lines:
            r.lines_s += [t] * (lines - self._lines)
            self._lines = lines
        if q.sent > self._sent:
            sent_s = round(t - STEP_S, 2)
            r.copilot_orders += [sent_s] * (q.sent - self._sent)
            if r.refused_s is not None and r.copilot_s is None:
                r.copilot_s = sent_s
            self._sent = q.sent
        if sum(q.refused.values()) > sum(r.refused.values()) and r.refused_s is None:
            r.refused_s = t
        r.refused = dict(q.refused)
        if self._open is not None and tell.told_at != self._told_at:
            done = tell.report()
            player0, copilot0 = self._open.pop("player0"), self._open.pop("copilot0")
            self._open["end"] = (
                "yours"
                if done["player"] > player0
                else "copilot"
                if done["copilot"] > copilot0
                else "ended"
            )
            self._open["end_s"] = t
            self._open = None
        if tell.told_at is not None and tell.told_at != self._told_at:
            report = tell.report()
            self._open = {
                "told_s": round(tell.told_at / 22.4, 2),
                "money_s": None,
                "end": None,
                "player0": report["player"],
                "copilot0": report["copilot"],
            }
            r.occasions.append(self._open)
        self._told_at = tell.told_at
        if self._open is not None and tell.money_at is not None and self._open["money_s"] is None:
            self._open["money_s"] = round(tell.money_at / 22.4, 2)

    def _idle_hall(self, bot: CopilotBot) -> int | None:
        idle = [h for h in bot.townhalls.ready if not order_ids(h)]
        return idle[0].tag if idle else None

    async def _spend(self, bot: CopilotBot, q: AutoQueens) -> None:
        """The copilot may order its queen in this step (no turn running, the hatchery idle,
        the money there): spend the money first (the copilot's snapshot still shows it)."""
        r, tell, loop = self.results, q.tell, bot.state.game_loop
        if self.human is None or len(r.spends) >= MAX_SPENDS or bot.minerals < q.cost:
            return
        if self._idle_hall(bot) is None:
            return
        if tell.told_at is not None and (
            tell.money_at is None or loop - max(tell.told_at, tell.money_at) < tell.wait_loops
        ):
            return  # its turn of waiting for you
        larva = [u.tag for u in bot.larva if not order_ids(u)]
        need = (int(bot.minerals) - q.cost) // 50 + 1  # below a queen's price
        if len(larva) < need:
            if not any(n.startswith("no larva") for n in r.notes):
                r.notes.append(f"no larva to spend with at {bot.time:.1f} s")
            return
        await self.human.order(larva[:need], MORPH_DRONE)
        r.spends.append(round(bot.time, 2))
        r.spent += need

    async def _yours(self, bot: CopilotBot, q: AutoQueens) -> None:
        """The natural's occasion: train its queen yourself REACT_S after the money is there."""
        tell, since = q.tell, self.results.natural_s or 0.0
        if tell.told_at is None or tell.money_at is None or self.human is None:
            return
        if tell.told_at / 22.4 < since - 0.1:
            return  # an occasion from before the natural
        if bot.state.game_loop - tell.money_at < round(REACT_S * 22.4):
            return
        hall = self._idle_hall(bot)
        if hall is None or bot.minerals < q.cost:
            return
        await self.human.order([hall], TRAIN_QUEEN)
        self.results.yours_s = round(bot.time, 2)

    def _finish(self, bot: CopilotBot) -> None:
        r, q = self.results, self._queens(bot)
        wait_s = q.queens_cfg.tell_first_s
        self._watch(bot, q)
        if r.pool_s is None:
            r.notes.append("no pool")
        first = r.lines_s[0] if r.lines_s else None
        r.told_ok = (
            first is not None
            and r.pool_s is not None
            and first - r.pool_s <= SAID_BY_S
            and len(r.lines_s) == len(r.occasions)
        )
        refusals, refused_s = sum(r.refused.values()), r.refused_s
        after = [s for s in r.lines_s if refused_s is not None and 0 <= s - refused_s <= SAID_BY_S]
        r.refusal_ok = bool(r.spends) and refusals == 1 and len(after) == 1
        again = next(
            (o for o in r.occasions if refused_s is not None and o["told_s"] >= refused_s - 0.2),
            None,
        )  # the refusal's occasion
        if again is not None and again["money_s"] is not None and r.copilot_s is not None:
            gap = r.copilot_s - again["money_s"]
            r.copilot_ok = again.get("end") == "copilot" and (
                wait_s - TURN_SLACK_S <= gap <= wait_s + LATE_S
            )
        natural_s = r.natural_s
        yours = next(
            (o for o in r.occasions if natural_s is not None and o["told_s"] >= natural_s - 0.1),
            None,
        )
        if r.yours_s is not None and yours is not None:
            during = [s for s in r.copilot_orders if s >= yours["told_s"]]
            r.yours_ok = yours.get("end") == "yours" and not during
        before = refused_s is not None and bool(r.spends) and refused_s < r.spends[0]
        r.price_ok = refusals <= 1 and not before and q.cost_from == "game data"
        if q.cost_from != "game data":
            r.notes.append(f"queen cost {q.cost} from {q.cost_from}")
        self.finished = True
        bot.telemetry.emit("zerg_tell_results", **asdict(r))

    def report(self) -> dict[str, Any]:
        r = self.results
        ok = r.told_ok and r.refusal_ok and r.copilot_ok and r.yours_ok and r.price_ok
        return {"scenario": "zerg_tell", "verdict": "PASS" if ok else "FAIL", **asdict(r)}


def run(cfg: Config, **_: object) -> int:
    changes: dict[str, Any] = {
        "game": {"race": "zerg", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
        "races": {"zerg": {"auto_queens": {"remind_cooldown_s": COOLDOWN_S}}},
    }
    scenario = ZergTellScenario()
    outcome = run_copilot_game(
        with_overrides(cfg, changes),
        realtime=False,
        run_prefix="scenario-zerg_tell",
        scenario=scenario,
        game_time_limit=int(END_S) + 30,
    )
    results = scenario.report()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[zerg_tell] result")
    for key, value in results.items():
        print(f"  {key}: {value}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
