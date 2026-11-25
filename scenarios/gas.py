"""gas: auto_gas for every race (Steven, 2026-11-23: "the miner/worker auto build/assign seems
not works for gas").

Unattended, not realtime, one game per race (`--race` for one), on Simple64 vs a VeryEasy Zerg.
auto_supply and auto_worker are off, so worker counts change only by auto_gas (and idle_worker
sending a builder back); human_hold_s is HOLD_S here.
   ~3 s  the synthetic human (as Steven would) has a mining worker build the gas building on the
         main's nearest geyser (refinery, assimilator, extractor), with a queued order back to
         the minerals; the copilot does nothing about the building itself
   built the copilot fills it to 3 within FILL_S (SC2's assigned_harvesters), never more
   +5 s  the human takes two workers off it (gather a mineral field): the copilot leaves it
         at 1 for HOLD_S (no auto_gas lease for it), then fills it to 3 again within FILL_S
   +5 s  the human puts two more workers on it (5 on one gas): the copilot sends two back to
         minerals (fix_overfill; not the two you just ordered: rule 4) within OVERFILL_S
Checks: those times, never over 3 except the human's own overfill, ledger refused 0 and no
echoes missing.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config, with_overrides
from copilot.races import get_race
from copilot.runner import run_copilot_game, write_json
from copilot.telemetry.refusals import unexpected
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

RACES = ("terran", "protoss", "zerg")
GAS = {
    "terran": UnitTypeId.REFINERY,
    "protoss": UnitTypeId.ASSIMILATOR,
    "zerg": UnitTypeId.EXTRACTOR,
}
BUILD = {
    "terran": AbilityId.TERRANBUILD_REFINERY,
    "protoss": AbilityId.PROTOSSBUILD_ASSIMILATOR,
    "zerg": AbilityId.ZERGBUILD_EXTRACTOR,
}
HOLD_S = 15.0  # human_hold_s for this run (60 s by default)
FILL_S = 8.0  # from the building finishing (or the hold ending) to 3 on it
OVERFILL_S = 12.0  # from the human's overfill to 3 again (rule 4: 5 s quiet first)
PULL_AFTER_S = 5.0
END_GRACE_S = 4.0
TIME_LIMIT_S = 150


@dataclass
class Results:
    race: str = ""
    ordered_at: float | None = None
    finished_at: float | None = None
    filled_after_s: float | None = None  # finished -> 3 on it
    max_before_overfill: int = 0
    pulled_at: float | None = None
    leases_during_hold: int = 0
    refilled_after_hold_s: float | None = None  # hold over -> 3 again
    overfilled_at: float | None = None
    overfill_max: int = 0
    overfill_fixed_after_s: float | None = None
    auto_gas_acquires: int = 0
    ledger: dict[str, Any] = field(default_factory=dict)
    samples: list[tuple[float, int]] = field(default_factory=list)  # (time, assigned)
    notes: list[str] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)


class GasScenario:
    def __init__(self, race: str) -> None:
        self.race = race
        self.results = Results(race=race)
        self.human: SyntheticHuman | None = None
        self.finished = False
        self.gas_tag: int | None = None
        self.phase = "build"
        self._next_sample = 0.0
        self._acquires_at_pull = 0
        self._acquires_at_overfill = 0
        self._overfill_due = 0.0
        self._end_at = 0.0

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        bot.telemetry.emit("scenario_start", scenario="gas", race=self.race)

    def miners(self, bot: CopilotBot) -> list[Unit]:
        gather = get_race(self.race).gather_id
        fields = {m.tag for m in bot.mineral_field}
        return [
            w
            for w in bot.workers
            if w._proto.orders
            and w._proto.orders[0].ability_id == gather
            and w._proto.orders[0].target_unit_tag in fields
        ]

    def gas(self, bot: CopilotBot) -> Unit | None:
        return next((u for u in bot.structures if u.tag == self.gas_tag), None)

    def on_gas(self, bot: CopilotBot) -> list[Unit]:
        gather = get_race(self.race).gather_id
        return [
            w
            for w in bot.workers
            if w._proto.orders
            and w._proto.orders[0].ability_id == gather
            and w._proto.orders[0].target_unit_tag == self.gas_tag
        ]

    def acquires(self, bot: CopilotBot) -> int:
        return int(bot.copilot.stats.acquires.get("auto_gas", 0))

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        t, r = bot.time, self.results
        if t > TIME_LIMIT_S - 10:
            r.notes.append(f"time is up in phase {self.phase}")
            await self._end(bot)
            return
        if self.phase == "build":
            await self._build(bot)
            return
        gas = self.gas(bot)
        if gas is None:
            if self.gas_tag is None:
                kind = GAS[self.race]
                gas = next((u for u in bot.structures(kind)), None)
                if gas is not None:
                    self.gas_tag = gas.tag
            if gas is None:
                return
        assigned = gas.assigned_harvesters
        if t >= self._next_sample:
            self._next_sample = t + 1.0
            r.samples.append((round(t, 1), assigned))
        if gas.build_progress < 1:
            return
        if r.finished_at is None:
            r.finished_at = round(t, 1)
            self.phase = "fill"
        if self.phase == "fill":
            r.max_before_overfill = max(r.max_before_overfill, assigned)
            if assigned >= 3 and r.filled_after_s is None:
                r.filled_after_s = round(t - r.finished_at, 1)
            filled = r.filled_after_s
            if filled is not None and t - r.finished_at - filled >= PULL_AFTER_S:
                pulled = [w.tag for w in self.on_gas(bot)][:2]
                minerals = bot.mineral_field.closest_to(bot.start_location)
                if len(pulled) < 2:
                    return  # wait for two visible ones (the others are inside)
                await self.human.order(pulled, AbilityId[get_race(self.race).gather], minerals.tag)
                r.pulled_at = round(t, 1)
                self._acquires_at_pull = self.acquires(bot)
                self.phase = "hold"
            elif r.filled_after_s is None and t - r.finished_at > FILL_S + 10:
                r.notes.append("never filled")
                await self._end(bot)
            return
        if self.phase == "hold":
            assert r.pulled_at is not None
            r.max_before_overfill = max(r.max_before_overfill, assigned)
            if t - r.pulled_at < HOLD_S - 0.5:
                r.leases_during_hold = self.acquires(bot) - self._acquires_at_pull
                return
            if assigned >= 3:
                r.refilled_after_hold_s = round(t - r.pulled_at - HOLD_S, 1)
                self.phase = "overfill_wait"
                self._overfill_due = t + PULL_AFTER_S
            elif t - r.pulled_at > HOLD_S + FILL_S + 10:
                r.notes.append("never refilled after the hold")
                await self._end(bot)
            return
        if self.phase == "overfill_wait":
            if t < self._overfill_due:
                return
            extra = [w.tag for w in self.miners(bot)][:2]
            await self.human.order(extra, AbilityId[get_race(self.race).gather], gas.tag)
            r.overfilled_at = round(t, 1)
            self._acquires_at_overfill = self.acquires(bot)
            self.phase = "overfill"
            return
        if self.phase == "overfill":
            assert r.overfilled_at is not None
            r.overfill_max = max(r.overfill_max, assigned)
            sent_back = self.acquires(bot) - self._acquires_at_overfill
            if sent_back >= 2 and r.overfill_fixed_after_s is None:
                r.overfill_fixed_after_s = round(t - r.overfilled_at, 1)
            if r.overfill_fixed_after_s is not None and t - r.overfilled_at > 6 and assigned <= 3:
                self._end_at = t + END_GRACE_S
                self.phase = "end"
            elif t - r.overfilled_at > OVERFILL_S + 10:
                r.notes.append("the overfill was never fixed")
                await self._end(bot)
            return
        if self.phase == "end" and t >= self._end_at:
            await self._end(bot)

    async def _build(self, bot: CopilotBot) -> None:
        """The human's part: a mining worker builds the gas building on the nearest geyser."""
        assert self.human is not None
        if bot.minerals < 75 or bot.time < 3.0:
            return
        geyser = bot.vespene_geyser.closest_to(bot.start_location)
        miners = sorted(self.miners(bot), key=lambda w: w.distance_to(geyser))
        if not miners:
            return
        worker = miners[0]
        minerals = bot.mineral_field.closest_to(bot.start_location)
        await self.human.order([worker.tag], BUILD[self.race], geyser.tag)
        if self.race != "zerg":  # a drone becomes the extractor
            gather = AbilityId[get_race(self.race).gather]
            await self.human.order([worker.tag], gather, minerals.tag, queue=True)
        self.results.ordered_at = round(bot.time, 1)
        self.phase = "wait"

    async def _end(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self.finished = True
        self.results.auto_gas_acquires = self.acquires(bot)
        bot.telemetry.emit("gas_results", **asdict(self.results))
        await bot.client.leave()

    def report(self, error: str | None, ledger: dict[str, Any]) -> dict[str, Any]:
        r = self.results
        r.ledger = ledger
        r.checks = {
            "no_error": error is None and not r.notes,
            "filled": r.filled_after_s is not None and r.filled_after_s <= FILL_S,
            "never_over_3": r.max_before_overfill <= 3,
            "hold_respected": r.pulled_at is not None and r.leases_during_hold == 0,
            "refilled": r.refilled_after_hold_s is not None and r.refilled_after_hold_s <= FILL_S,
            "overfill_fixed": r.overfill_fixed_after_s is not None
            and r.overfill_fixed_after_s <= OVERFILL_S
            and self.phase == "end",
            "ledger_refused_0": ledger.get("refused", 0) == 0,
            "game_refused_allowed": not unexpected(ledger, "scenario-gas"),
            "echoes_missing_0": ledger.get("echoes_missing", 0) == 0,
        }
        verdict = "PASS" if all(r.checks.values()) else "FAIL"
        return {"scenario": "gas", "verdict": verdict, **asdict(r)}


def run(cfg: Config, *, race: str | None = None, **_: object) -> int:
    races = (race,) if race else RACES
    verdicts = {}
    for name in races:
        verdicts[name] = _one(cfg, name)
    print("\n[gas] " + ", ".join(f"{k}: {v}" for k, v in verdicts.items()), flush=True)
    return 0 if all(v == "PASS" for v in verdicts.values()) else 1


def _one(cfg: Config, race: str) -> str:
    off = {"mode": "off"}
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "macro": {
                "auto_supply": off,
                "auto_worker": off,
                "auto_repair": off,
                "auto_gas": {"human_hold_s": HOLD_S},
            },
        },
    )
    scenario = GasScenario(race)
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix=f"scenario-gas-{race}",
        scenario=scenario,
        game_time_limit=TIME_LIMIT_S,
    )
    results = scenario.report(outcome.error, outcome.summary.get("ledger") or {})
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[gas] {race} result")
    for key in (
        "finished_at",
        "filled_after_s",
        "max_before_overfill",
        "leases_during_hold",
        "refilled_after_hold_s",
        "overfill_max",
        "overfill_fixed_after_s",
        "auto_gas_acquires",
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
