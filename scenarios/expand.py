"""expand: idle_worker's base balancing (Steven, 2026-11-23: "I see there are 27/16 workers").

Unattended, not realtime, Terran:
   0 s   EXTRA_SCVS extra SCVs at the main; with no other base idle_worker sends them to mine
         there: about 28 on the main's 16 (SC2's own saturation counter, as Steven sees it)
   ~3 s  the synthetic human (as Steven would) has a miner build a refinery on the main's
         nearest geyser
  10 s   a finished command center at the natural (the nearest expansion location); the
         human then has a miner build a refinery at the natural's geyser too
         -> the balancing must bring the main down to ideal + balance_slack within BALANCE_S,
            the surplus mining at the natural, and never overfill the natural
         -> auto_gas (Steven, 2026-11-23: "not works for gas") must put 3 on each refinery
            within GAS_FILL_S of it finishing, never more
  END_S  leave
auto_supply, auto_worker and auto_repair are off, so the counts only change by balancing and
auto_gas. The game's `bases` telemetry (copilot/telemetry/bases.py) is printed with the result.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.telemetry.bases import format_bases
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

EXTRA_SCVS = 16  # 28 SCVs: 3 + 3 on gas, the main's 16, 6 for the natural
NATURAL_AT_S = 10.0
BALANCE_S = 30.0  # after the natural appears
GAS_FILL_S = 8.0  # a refinery finished -> 3 SCVs on it
END_S = 62.0
GATHER = AbilityId.HARVEST_GATHER_SCV


@dataclass
class Results:
    main_before: int | None = None  # assigned / ideal just before the natural appears
    main_ideal: int | None = None
    natural_tag: int | None = None
    balanced_after_s: float | None = None
    main_end: int | None = None
    natural_end: int | None = None
    natural_ideal: int | None = None
    natural_max: int = 0
    transfers: int = 0
    # the natural's mineral fields still snapshots when its CC first showed (the Protoss
    # session's retagged gathers): balancing must wait for them, the ledger must match
    natural_snapshot_fields: int | None = None
    echoes_missing: int | None = None
    retagged_targets: int | None = None
    refineries_ordered: int = 0
    gas_done_s: dict[int, float] = field(default_factory=dict)  # refinery tag -> finished at
    gas_filled_after_s: dict[int, float] = field(default_factory=dict)  # tag -> done -> 3
    gas_max: int = 0  # the most SCVs on one refinery (SC2's count)
    samples: list[tuple[float, int, int]] = field(default_factory=list)  # time, main, natural
    notes: list[str] = field(default_factory=list)


class ExpandScenario:
    def __init__(self, slack: int) -> None:
        self.slack = slack
        self.results = Results()
        self.finished = False
        self.natural_created = False
        self._next_sample = 0.0
        self.human: SyntheticHuman | None = None
        self._gas_ordered: set[int] = set()  # geysers the human ordered a refinery on

    async def on_start(self, bot: CopilotBot) -> None:
        start = bot.start_location
        near = start.towards(bot.game_info.map_center, 3)
        await bot.client.debug_create_unit(
            [(UnitTypeId.SCV, EXTRA_SCVS, near, player(bot.player_id))]
        )
        bot.telemetry.emit("scenario_start", scenario="expand")
        self.human = SyntheticHuman(bot)

    async def build_refinery(self, bot: CopilotBot, near: Point2) -> None:
        """The human's part: the nearest miner builds a refinery on the geyser nearest `near`,
        once there are 75 minerals (the SCV then mines it on its own)."""
        assert self.human is not None
        if bot.minerals < 75 or not bot.vespene_geyser:
            return
        geyser = bot.vespene_geyser.closest_to(near)
        if geyser.tag in self._gas_ordered or geyser.distance_to(near) > 12:
            return
        miners = [
            w
            for w in bot.workers
            if w._proto.orders and w._proto.orders[0].ability_id == GATHER.value
        ]
        if not miners:
            return
        worker = min(miners, key=lambda w: w.distance_to(geyser))
        await self.human.order([worker.tag], AbilityId.TERRANBUILD_REFINERY, geyser.tag)
        self._gas_ordered.add(geyser.tag)
        self.results.refineries_ordered += 1

    def watch_gas(self, bot: CopilotBot, t: float) -> None:
        r = self.results
        for g in bot.structures(UnitTypeId.REFINERY):
            if g.build_progress < 1:
                continue
            r.gas_done_s.setdefault(g.tag, round(t, 1))
            r.gas_max = max(r.gas_max, g.assigned_harvesters)
            if g.assigned_harvesters >= 3 and g.tag not in r.gas_filled_after_s:
                r.gas_filled_after_s[g.tag] = round(t - r.gas_done_s[g.tag], 1)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t, r = bot.time, self.results
        main = bot.townhalls.closest_to(bot.start_location) if bot.townhalls else None
        if main is None:
            r.notes.append("the main is gone")
            self.finished = True
            await bot.client.leave()
            return
        self.watch_gas(bot, t)
        if t >= 3.0 and len(self._gas_ordered) < 1:
            await self.build_refinery(bot, main.position)
        if not self.natural_created and t >= NATURAL_AT_S:
            self.natural_created = True
            r.main_before, r.main_ideal = main.assigned_harvesters, main.ideal_harvesters
            spots: list[Point2] = sorted(
                bot.expansion_locations_list, key=lambda p: p.distance_to(main)
            )
            spot = next((p for p in spots if p.distance_to(main) > 10), None)
            if spot is None:
                r.notes.append("no expansion location")
            else:
                await bot.client.debug_create_unit(
                    [(UnitTypeId.COMMANDCENTER, 1, spot, player(bot.player_id))]
                )
            return
        natural = next((h for h in bot.townhalls if h.tag != main.tag), None)
        if natural is not None and len(self._gas_ordered) < 2:
            await self.build_refinery(bot, natural.position)
        if natural is not None and r.natural_tag is None:
            r.natural_tag = natural.tag
            r.natural_snapshot_fields = sum(
                1 for m in bot.mineral_field if m.distance_to(natural) <= 10 and m.is_snapshot
            )
        if natural is not None:
            r.natural_max = max(r.natural_max, natural.assigned_harvesters)
            r.natural_ideal = natural.ideal_harvesters
            if t >= self._next_sample:
                self._next_sample = t + 2.0
                r.samples.append(
                    (round(t, 1), main.assigned_harvesters, natural.assigned_harvesters)
                )
            balanced = main.assigned_harvesters <= main.ideal_harvesters + self.slack
            if balanced and r.balanced_after_s is None and natural.assigned_harvesters > 0:
                r.balanced_after_s = round(t - NATURAL_AT_S, 1)
        if t >= END_S:
            r.main_end = main.assigned_harvesters
            r.natural_end = natural.assigned_harvesters if natural is not None else None
            self.finished = True
            await bot.client.leave()

    def report(self, transfers: int, ledger: dict[str, Any]) -> dict[str, Any]:
        r = self.results
        r.transfers = transfers
        r.echoes_missing = ledger.get("echoes_missing")
        r.retagged_targets = ledger.get("retagged_targets")
        ok = (
            r.balanced_after_s is not None
            and r.balanced_after_s <= BALANCE_S
            and r.main_end is not None
            and r.main_ideal is not None
            and r.main_end <= r.main_ideal + self.slack
            and r.natural_ideal is not None
            and r.natural_max <= r.natural_ideal + self.slack
            and r.main_before is not None
            and r.main_ideal is not None
            and r.main_before > r.main_ideal + self.slack  # the main really was oversaturated
            and r.echoes_missing == 0
            and not r.notes
            and r.refineries_ordered == 2
            and len(r.gas_done_s) == 2
            and len(r.gas_filled_after_s) == 2
            and all(s <= GAS_FILL_S for s in r.gas_filled_after_s.values())
            and r.gas_max <= 3
        )
        return {"scenario": "expand", "verdict": "PASS" if ok else "FAIL", **asdict(r)}


def run(cfg: Config, **_: object) -> int:
    off = {"mode": "off"}
    cfg = with_overrides(
        cfg,
        {
            "game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "macro": {"auto_supply": off, "auto_worker": off, "auto_repair": off},
        },
    )
    scenario = ExpandScenario(cfg.macro.idle_worker.balance_slack)
    outcome = run_copilot_game(
        cfg, realtime=False, run_prefix="scenario-expand", scenario=scenario, game_time_limit=80
    )
    balance_acquires = _balance_acquires(outcome.run_dir / "events.jsonl")
    results = scenario.report(balance_acquires, outcome.summary.get("ledger") or {})
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[expand] result")
    for key in (
        "main_before",
        "main_ideal",
        "balanced_after_s",
        "main_end",
        "natural_end",
        "natural_max",
        "transfers",
        "natural_snapshot_fields",
        "refineries_ordered",
        "gas_done_s",
        "gas_filled_after_s",
        "gas_max",
        "echoes_missing",
        "retagged_targets",
        "samples",
        "notes",
        "verdict",
    ):
        print(f"  {key}: {results[key]}")
    for line in format_bases(outcome.summary.get("bases") or {}):  # the game's own telemetry
        print(line)
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1


def _balance_acquires(events: Any) -> int:
    import json

    count = 0
    try:
        with open(events, encoding="utf-8") as f:
            for line in f:
                e = json.loads(line)
                reason = str(e.get("reason", ""))
                if (
                    e.get("kind") == "lease"
                    and e.get("event") == "acquire"
                    and reason.startswith("balance")
                ):
                    count += 1
    except OSError:
        return -1
    return count
