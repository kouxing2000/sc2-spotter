"""gas_plan: auto_gas puts workers on gas by how the gas is used (Steven, 2026-11-24:
"根据现在剩余气的情况, 你来决定安排多少个农民. 哪怕我把他拖走了, 但是你发现气不够了,
你就把他拖进去", then "如果发现气矿总是不够用的, 就多拖; 如果发现气满了用不了了, 就少拖";
deviation 163). Unattended, not realtime, on Simple64 vs a VeryEasy Zerg; the copilot's
macro on auto, the coach into a fake voice. `--race` for one part:

  zerg     a short build of the scenario's own (an extractor, a Lair at 15:00 that never
           comes: something to watch), a finished spawning pool (debug). 3 drones mine.
           -> the human takes 2 off while nothing waits on gas: they stay off, past the
              human_hold_s too
           -> more: a roach warren and 8 more drones (debug: the roaches wait on gas, not on
              minerals), the army mix roaches; the human morphs a roach
              whenever there is gas for one, so roaches wait on gas: the two the human took
              off come back at once, to 3 (gas short puts your take-off back, also after
              the hold; deviation 166. One more each min_change_s when nothing was taken
              off: tests/test_gas_plan.py)
           -> the human takes 2 off while gas is clearly short (PULL_SHARE of the window):
              put back after short_hold_s
           -> fewer: no more roaches; the human spends the minerals on zerglings and queens
              (no gas); the bank piles up unspent past bank_high: one drone off each
              min_change_s, down to 0
  terran   nothing to watch (no build, marines only): 3 on the refinery; the synthetic human
           queues marines two deep at four barracks (debug) whenever minerals allow (minerals
           short to the end);
           the bank passes bank_high (TERRAN_BANK_HIGH here: SC2's debug gas command gives
           nothing, burnysc2 says so too): one fewer every min_change_s, down to 0
Also measured: gas a second per gas worker (the bank while 3 mine and nothing is spent).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.build_tracker import BuildOrder, BuildStep
from copilot.coach.voice import KEYS_ENV, TEXT_ENV, Voice, full_text
from copilot.config import AutoGasConfig, Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.telemetry.refusals import unexpected
from scenarios.coach_steps import FakeSay
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot
    from copilot.macro.auto_gas import AutoGas

RACES = ("zerg", "terran")
GAS_BUILD = {"zerg": AbilityId.ZERGBUILD_EXTRACTOR, "terran": AbilityId.TERRANBUILD_REFINERY}
GATHER = {"zerg": AbilityId.HARVEST_GATHER_DRONE, "terran": AbilityId.HARVEST_GATHER_SCV}
TERRAN_BANK_HIGH = 100  # terran: macro.auto_gas.bank_high for this test (bank_low 40)
END_S = {"zerg": 380.0, "terran": 150.0}  # zerg: room for the third step off
PULL_AFTER_S = 8.0  # zerg: the human takes 2 off this long after the drones are back at 3
# zerg: and only while the copilot sees gas short in at least this share of its window, so
# that it does not turn to "enough" right after (larva come and go: so does the waiting)
PULL_SHARE = 0.6
EXTRA_DRONES = 8  # zerg: added when the roach phase begins (minerals not the bottleneck)
BARRACKS = 4  # terran: marines queued two deep at each keep the minerals short to the end
SAMPLE_S = 1.0


def zerg_build() -> BuildOrder:
    def step(i: int, item: str, t: float) -> BuildStep:
        return BuildStep(i, item, "unit", item, item.title(), time_s=t)

    return BuildOrder(
        "gas plan test",
        "zerg",
        (
            step(0, "EXTRACTOR", 2.0),
            step(1, "LAIR", 900.0),  # far off: something to watch, never in the hint
        ),
        key="gastest",
    )


@dataclass
class Results:
    race: str = ""
    samples: list[dict[str, Any]] = field(default_factory=list)  # every SAMPLE_S
    counts: list[tuple[float, int]] = field(default_factory=list)  # (t, on gas) when it changed
    gas_done_at: float | None = None
    early_pull_at: float | None = None  # zerg: the human took 2 off, nothing waiting
    early_refilled: bool = False  # zerg: put back while gas was enough (it should not be)
    piled_at: float | None = None  # the bank first at bank_high
    down_at: list[float] = field(default_factory=list)  # each drop in the plan's target
    down_from: list[int] = field(default_factory=list)  # the target before each drop
    down_to: list[int] = field(default_factory=list)  # and after it
    ended_at: float | None = None  # the game time the scenario ended
    zero_at: float | None = None
    roach_at: float | None = None  # the roach phase began
    up_at: list[float] = field(default_factory=list)  # each rise in the plan's target
    up_to: list[int] = field(default_factory=list)  # the target after each rise
    roaches: int = 0
    lings: int = 0  # zerglings the human made (minerals short while the bank piles up)
    queens: int = 0  # and queens
    pulled_at: float | None = None
    refilled_at: float | None = None
    marines: int = 0
    rate_per_worker_s: float | None = None
    spoken: list[tuple[float, str]] = field(default_factory=list)
    ledger: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)


class GasPlanScenario:
    def __init__(self, race: str) -> None:
        self.race = race
        self.results = Results(race=race)
        self.human: SyntheticHuman | None = None
        self.finished = False
        self.gas_ordered = False
        self.phase = "speed"
        self._next_sample = 0.0
        self._last_count = -1
        self._last_target: int | None = None
        self._back_at: float | None = None
        self._end_at = 0.0

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)

        def popen(argv: list[str], env: dict[str, str] | None = None, **_: Any) -> FakeSay:
            text = full_text(env[TEXT_ENV], env.get(KEYS_ENV) or None) if env else argv[-1]
            self.results.spoken.append((round(bot.time, 1), text))
            return FakeSay(bot, text)

        bot.copilot.speaker = Voice(bot.cfg.voice, popen=popen, clock=lambda: bot.time)
        near = bot.start_location.towards(bot.game_info.map_center, 7)
        if self.race == "zerg":
            bot.copilot.coach.set_build(zerg_build())
            building = UnitTypeId.SPAWNINGPOOL
        else:
            building = UnitTypeId.BARRACKS
        count = 1 if self.race == "zerg" else BARRACKS
        await bot.client.debug_create_unit([(building, count, near, player(bot.player_id))])
        bot.telemetry.emit("scenario_start", scenario="gas_plan", race=self.race)

    def auto_gas(self, bot: CopilotBot) -> AutoGas:
        from copilot.macro.auto_gas import AutoGas

        behavior = bot.copilot.behaviors["auto_gas"]
        assert isinstance(behavior, AutoGas)
        return behavior

    def gas_building(self, bot: CopilotBot) -> Any:
        name = UnitTypeId.EXTRACTOR if self.race == "zerg" else UnitTypeId.REFINERY
        done = [g for g in bot.gas_buildings if g.type_id == name and g.build_progress >= 1]
        return done[0] if done else None

    def on_gas(self, bot: CopilotBot, gas: Any) -> list[int]:
        """Workers whose order targets it (those inside it: SC2's count, `count`)."""
        return [
            w.tag
            for w in bot.workers
            if w._proto.orders and w._proto.orders[0].target_unit_tag == gas.tag
        ]

    def count(self, bot: CopilotBot, gas: Any) -> int:
        return max(len(self.on_gas(bot, gas)), gas.assigned_harvesters)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        t, r = bot.time, self.results
        if t >= END_S[self.race]:
            await self._end(bot)
            return
        if not self.gas_ordered and t >= 2.0:
            await self._order_gas(bot)
        gas = self.gas_building(bot)
        if gas is None:
            return
        if r.gas_done_at is None:
            r.gas_done_at = round(t, 1)
        n = self.count(bot, gas)
        if n != self._last_count:
            self._last_count = n
            r.counts.append((round(t, 1), n))
        auto = self.auto_gas(bot)
        target = auto.target.get(gas.tag)
        if target is not None and self._last_target is not None:
            if target < self._last_target:
                r.down_at.append(round(t, 1))
                r.down_from.append(self._last_target)
                r.down_to.append(target)
            elif target > self._last_target:
                r.up_at.append(round(t, 1))
                r.up_to.append(target)
        self._last_target = target
        if t >= self._next_sample:
            self._next_sample = t + SAMPLE_S
            r.samples.append(
                {
                    "t": round(t, 1),
                    "bank": bot.vespene,
                    "minerals": bot.minerals,
                    "on_gas": n,
                    "target": target,
                    "waiting": auto.waiting_for,
                    "short": auto.gas_short,
                    "piling": auto.gas_plenty,
                }
            )
        terran_piled = self.race == "terran" and bot.vespene >= auto.gas_cfg.bank_high
        if terran_piled and r.piled_at is None:
            r.piled_at = round(t, 1)
        if self.race == "zerg":
            await self._zerg(bot, gas, n, target)
        else:
            await self._terran(bot)

    async def _order_gas(self, bot: CopilotBot) -> None:
        assert self.human is not None
        if bot.minerals < (25 if self.race == "zerg" else 75) or not bot.workers:
            return
        geyser = bot.vespene_geyser.closest_to(bot.start_location)
        worker = bot.workers.closest_to(geyser)
        await self.human.order([worker.tag], GAS_BUILD[self.race], geyser.tag)
        self.gas_ordered = True

    async def _zerg(self, bot: CopilotBot, gas: Any, n: int, target: int | None) -> None:
        assert self.human is not None
        t, r = bot.time, self.results
        hold = self.auto_gas(bot).gas_cfg.human_hold_s
        if self.phase == "speed" and n >= 3:  # full: take 2 off while nothing needs gas
            if await self._take_two(bot, gas):
                r.early_pull_at = round(t, 1)
                self.phase = "early"
            return
        if self.phase == "early":
            if n > 1:
                r.early_refilled = True  # gas was enough: it should have stayed
            if t >= (r.early_pull_at or t) + hold + 5.0:  # past the hold: still 1
                bot.copilot.coach.army = {"ROACH": 1.0}
                near = bot.start_location.towards(bot.game_info.map_center, -6)
                # more drones (and an overlord for them), so the roaches wait on gas, not on
                # minerals: with 12 drones the minerals ran out first in 1 of 3 runs, nothing
                # waited on gas, and the scenario never got to the pull (2026-11-25)
                await bot.client.debug_create_unit(
                    [
                        (UnitTypeId.ROACHWARREN, 1, near, player(bot.player_id)),
                        (UnitTypeId.DRONE, EXTRA_DRONES, bot.start_location, player(bot.player_id)),
                        (UnitTypeId.OVERLORD, 1, bot.start_location, player(bot.player_id)),
                    ]
                )
                r.roach_at = round(t, 1)
                self.phase = "roach"
            return
        if self.phase in ("roach", "back", "pulled"):  # roaches whenever there is gas for one
            larva = bot.larva
            warren = bot.structures(UnitTypeId.ROACHWARREN).ready
            affordable = bot.vespene >= 25 and bot.minerals >= 75 and bot.supply_left >= 2
            if larva and warren and affordable:
                await self.human.order([larva.first.tag], AbilityId.LARVATRAIN_ROACH)
                r.roaches += 1
        if self.phase == "roach" and target == 3:
            self._back_at = t
            self.phase = "back"
        elif self.phase == "back" and t >= (self._back_at or t) + PULL_AFTER_S:
            auto = self.auto_gas(bot)
            seen = list(auto._seen)
            share = sum(1 for *_, w in seen if w) / len(seen) if seen else 0.0
            if not (auto.gas_short and share >= PULL_SHARE):
                return  # wait until gas is clearly short
            if await self._take_two(bot, gas):
                r.pulled_at = round(t, 1)
                self.phase = "pulled"
        elif self.phase == "pulled" and t > (r.pulled_at or t) + 1.0 and n >= 3:
            r.refilled_at = round(t, 1)
            bot.copilot.coach.army = {}  # no more roaches: the gas will pile up
            self.phase = "pile"
        elif self.phase == "pile":  # lings with the minerals (minerals short)
            if r.piled_at is None and bot.vespene >= self.auto_gas(bot).gas_cfg.bank_high:
                r.piled_at = round(t, 1)
            if bot.larva and bot.minerals >= 50 and bot.supply_left >= 1:
                await self.human.order([bot.larva.first.tag], AbilityId.LARVATRAIN_ZERGLING)
                r.lings += 1
            hatch = bot.townhalls.ready.first if bot.townhalls.ready else None
            # queens too: larva alone cannot spend it all
            room = bot.minerals >= 150 and bot.supply_left >= 2
            if hatch is not None and len(hatch.orders) < 5 and room:
                await self.human.order([hatch.tag], AbilityId.TRAINQUEEN_QUEEN, queue=True)
                r.queens += 1
            if target == 0 and r.zero_at is None:
                r.zero_at = round(t, 1)
                self._end_at = t + 3.0
            if r.zero_at is not None and t >= self._end_at:
                await self._end(bot)

    async def _take_two(self, bot: CopilotBot, gas: Any) -> bool:
        """The human's part: two of the gas workers (visible ones) to the minerals."""
        assert self.human is not None
        take = self.on_gas(bot, gas)[:2]
        fields = bot.mineral_field.closer_than(10, bot.start_location)
        if len(take) < 2 or not fields:
            return False
        await self.human.order(take, GATHER["zerg"], fields.first.tag)
        return True

    async def _terran(self, bot: CopilotBot) -> None:
        assert self.human is not None
        for rax in bot.structures(UnitTypeId.BARRACKS).ready:
            if len(rax.orders) < 2 and bot.minerals >= 50 and bot.supply_left >= 1:
                await self.human.order([rax.tag], AbilityId.BARRACKSTRAIN_MARINE, queue=True)
                self.results.marines += 1

    async def _end(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self.finished = True
        self.results.ended_at = round(bot.time, 1)
        bot.telemetry.emit("gas_plan_results", **asdict(self.results))
        await bot.client.leave()

    def rate(self) -> float | None:
        """Gas a second per worker: the bank's rise while 3 were on gas for 10 s or more and
        nothing was spent (zerg: before the research; terran: before the bank piled up)."""
        r = self.results
        stop = r.early_pull_at if self.race == "zerg" else r.piled_at
        if r.gas_done_at is None or stop is None:
            return None
        three = [s for s in r.samples if s["on_gas"] >= 3 and s["t"] < stop - 1.0]
        if len(three) < 10:
            return None
        a, b = three[0], three[-1]
        if b["t"] - a["t"] < 9.0 or b["bank"] <= a["bank"]:
            return None
        return round((b["bank"] - a["bank"]) / (b["t"] - a["t"]) / 3, 3)

    def report(self, error: str | None, summary: dict[str, Any], cfg: Config) -> dict[str, Any]:
        r = self.results
        r.ledger = summary.get("ledger") or {}
        r.rate_per_worker_s = self.rate()
        g = cfg.macro.auto_gas
        r.checks = zerg_checks(r, g) if self.race == "zerg" else terran_checks(r, g)
        r.checks["no_error"] = error is None and not r.notes
        r.checks["ledger_refused_0"] = r.ledger.get("refused", 0) == 0
        r.checks["game_refused_allowed"] = not unexpected(r.ledger, "scenario-gas_plan")
        verdict = "PASS" if all(r.checks.values()) else "FAIL"
        return {"scenario": "gas_plan", "verdict": verdict, **asdict(r)}


def _spaced(times: list[float], min_change_s: float) -> bool:
    return all(b - a >= min_change_s - 1.0 for a, b in pairwise(times))


def _pile_drops(r: Results) -> list[float]:
    piled = r.piled_at if r.piled_at is not None else 1e9
    return [t for t in r.down_at if t >= piled]  # the pile-up's (not following you)


def fewer_one_at_a_time(r: Results, g: AutoGasConfig) -> bool:
    """The pile-up's steps off, by the rule rather than the clock: at least two, each exactly
    one, down to 0, or the game ended before the next one was due (min_change_s after the
    last). The pile-up starts a little earlier or later each run: ending at a fixed time
    sometimes cut the third step (2 failures in 6, 2026-11-25)."""
    piled = r.piled_at
    if piled is None:
        return False
    steps = [
        (at, a - b)
        for at, a, b in zip(r.down_at, r.down_from, r.down_to, strict=False)
        if at >= piled
    ]
    if len(steps) < 2 or any(by != 1 for _, by in steps):
        return False
    if r.zero_at is not None:
        return True
    last = steps[-1][0]
    return r.ended_at is not None and r.ended_at - last < g.min_change_s + 1.0


def zerg_checks(r: Results, g: AutoGasConfig) -> dict[str, bool]:
    counts = [c for _, c in r.counts]
    drops = _pile_drops(r)
    return {
        "three_at_first": 3 in counts,
        "your_take_off_stays_while_enough": r.early_pull_at is not None and not r.early_refilled,
        "fewer_one_at_a_time": fewer_one_at_a_time(r, g),
        "fewer_after_a_full_window": bool(drops)
        and r.piled_at is not None
        and drops[0] - r.piled_at >= g.watch_s - 2.0,
        "your_take_off_back_when_short": your_take_off_back(r),  # 1 -> 3
        "steady": _spaced(drops, g.min_change_s) and _spaced(r.up_at, g.min_change_up_s),
        "your_take_off_put_back": refill_ok(r, g),
    }


def your_take_off_back(r: Results) -> bool:
    """Roaches wait on gas long after the human's early take-off (its hold over): the first
    rise after the roach warren puts both back at once, to 3 (deviation 166)."""
    if r.roach_at is None:
        return False
    rises = [n for at, n in zip(r.up_at, r.up_to, strict=False) if at >= r.roach_at]
    return bool(rises) and rises[0] == 3


def refill_ok(r: Results, g: AutoGasConfig) -> bool:
    """Your take-off while gas was short is put back within short_hold_s (+ the walk), or, if
    gas stopped being short right after it (the rule: then it waits), once it is short again."""
    if r.pulled_at is None or r.refilled_at is None:
        return False
    quick = r.pulled_at + g.short_hold_s + 6.0
    if r.refilled_at <= quick:
        return True
    return any(not sample["short"] for sample in r.samples if r.pulled_at <= sample["t"] <= quick)


def terran_checks(r: Results, g: AutoGasConfig) -> dict[str, bool]:
    """Nothing to watch: one off at a time while the bank piles up and minerals are short,
    down to 0, or stopped where the rule says to: minerals not short any more."""
    counts = [c for _, c in r.counts]
    drops = _pile_drops(r)
    after = r.samples if not drops else [s for s in r.samples if s["t"] >= drops[-1]]
    stopped_right = any(s["minerals"] >= g.minerals_short for s in after)
    return {
        "three_on_the_refinery": 3 in counts,
        "the_bank_piled_up": r.piled_at is not None,
        "taken_off_one_at_a_time": len(drops) >= 2
        and bool(counts)
        and (counts[-1] == 0 or stopped_right),
        "steady": _spaced(drops, g.min_change_s),
    }


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    races = (race,) if race else RACES
    verdicts = {name: _one(cfg, name) for name in races}
    print("\n[gas_plan] " + ", ".join(f"{k}: {v}" for k, v in verdicts.items()), flush=True)
    return 0 if all(v == "PASS" for v in verdicts.values()) else 1


def _one(cfg: Config, race: str) -> str:
    if race not in RACES:
        print(f"[gas_plan] {race}: not covered ({', '.join(RACES)})")
        return "ERROR"
    on = {"mode": "auto"}
    gas: dict[str, Any] = {"mode": "auto"}
    if race == "terran":
        gas |= {"bank_high": TERRAN_BANK_HIGH, "bank_low": 40}
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "coach": {"chat_next": False},
            "macro": {"auto_supply": on, "auto_worker": on, "auto_gas": gas},
        },
    )
    scenario = GasPlanScenario(race)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix=f"scenario-gas_plan-{race}",
        scenario=scenario,
        game_time_limit=int(END_S[race]) + 20,
        print_summary=False,
    )
    results = scenario.report(outcome.error, outcome.summary, cfg)
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    r = scenario.results
    print(f"\n[gas_plan] {race} result")
    for s in r.samples[::10]:
        print(f"  {s}")
    for key in (
        "gas_done_at",
        "early_pull_at",
        "early_refilled",
        "piled_at",
        "down_at",
        "down_to",
        "ended_at",
        "zero_at",
        "roach_at",
        "up_at",
        "up_to",
        "roaches",
        "lings",
        "queens",
        "pulled_at",
        "refilled_at",
        "marines",
        "counts",
        "rate_per_worker_s",
        "notes",
        "checks",
    ):
        print(f"  {key}: {getattr(r, key)}")
    print(f"  verdict: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    return "ERROR" if outcome.error else str(results["verdict"])
