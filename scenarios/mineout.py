"""mineout: a base mined all the way down, to check two numbers of the worker scheduling
(Steven, 2026-11-24: "can you verify the miner count required in a long test run, use fast
mode"; deviation 161). SC2 has no debug command that sets a field's minerals, so the fields are
mined. Unattended, not realtime, Terran on Simple64 vs a VeryEasy Zerg (its units that come
near are removed, so no worker is lost); two parts, each its own command (3-minute rule):

  mineout        SC2 alone (the copilot's workers, supply and coach off; it only counts):
                 the main keeps KEEP of its 900 fields, the rest are removed; FIRST_WORKERS
                 SCVs, one per field; PHASE_S later one more per field, then a third. Each
                 phase's mining rate per field and per worker; every step, SC2's ideal and the
                 fields left (does a nearly empty field count 2, does ideal drop the step it
                 goes); every SAMPLE_S: each field's minerals, ideal, assigned, the copilot's
                 need and auto_worker target, the workers mining there, minerals collected.
  mineout_moves  the copilot on auto (idle_worker, auto_worker, auto_supply): the same
                 main fields, its 12 SCVs, and a finished command center at the natural;
                 THIRD_AT_S a third one (as you would expand). As the main dries, its need
                 falls: auto_worker trains none for it (its target counts the main at its
                 need), and its extra move to a base with room; with no room anywhere they
                 stay (the copilot never removes workers). It ends at MOVES_END_S, so runs
                 with another idle_worker.lookahead_s (`--config`) compare at the same time:
                 the most workers, the extra at the end, minerals collected, when the third
                 was full (deviation 162).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from itertools import pairwise
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.coach.voice import KEYS_ENV, TEXT_ENV, Voice, full_text
from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.coach_steps import FakeSay
from scenarios.common import player
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot
    from copilot.macro.auto_worker import AutoWorker
    from copilot.macro.idle_worker import IdleWorker

KEEP = 3  # 900 fields left at the main
SMALL = 900  # Simple64's main: 4 x 1800 + 4 x 900
FIRST_WORKERS = 1  # per field in the first phase
PHASE_S = 60.0  # each phase but the last (that one runs until a field is gone)
SETTLE_S = 6.0  # a phase's first seconds are left out of its rate (workers walking)
SAMPLE_S = 2.0
AFTER_S = 8.0  # after the last field is gone
NEAR_HOME = 12.0  # a mining worker this close to the main is mining there
ENEMY_RADIUS = 45.0  # enemy units this close to our bases are removed (no worker lost)
THIRD_AT_S = 370.0  # mineout_moves: a third base, before the main's first field is gone
MOVES_END_S = 660.0  # mineout_moves ends here (the same time for each lookahead_s)
GATHER = AbilityId.HARVEST_GATHER_SCV.value
RETURN = AbilityId.HARVEST_RETURN_SCV.value


@dataclass
class Results:
    part: str = ""
    kept: list[dict[str, Any]] = field(default_factory=list)  # tag, minerals, distance
    samples: list[dict[str, Any]] = field(default_factory=list)
    ideal_changes: list[dict[str, Any]] = field(default_factory=list)  # every step it changed
    gone: list[dict[str, Any]] = field(default_factory=list)  # a field gone: when, ideal then
    near_empty: list[dict[str, Any]] = field(default_factory=list)  # a field < 100: ideal
    phases: list[dict[str, Any]] = field(default_factory=list)
    trained: int = 0  # SCVs trained (mineout_moves)
    moved: int = 0  # SCVs moved to another base (mineout_moves)
    third_at: float | None = None  # mineout_moves: when the third base was made
    third_spot: list[float] | None = None
    # mineout_moves, to compare idle_worker.lookahead_s (deviation 162)
    lookahead_s: float = 0.0
    third_full_at: float | None = None  # the third first had its ideal (SC2's)
    most_workers: int = 0  # alive and training
    collected_end: int = 0  # minerals collected by MOVES_END_S
    extra_end: int = 0  # workers beyond what the bases can use at the end (SC2's ideal)
    main_left_end: int = 0  # minerals the main still had at the end
    enemies_removed: int = 0
    end_s: float | None = None
    notes: list[str] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)


class MineoutScenario:
    def __init__(self, part: str) -> None:
        self.part = part
        self.results = Results(part=part)
        self.human: SyntheticHuman | None = None
        self.finished = False
        self.main_tag: int | None = None
        self.natural_tag: int | None = None
        self.fields: list[int] = []  # the kept fields
        self.phase = -1
        self.phase_at = 0.0
        self._next_sample = 0.0
        self._last_ideal: int | None = None
        self._last_seen: dict[int, int] = {}  # field -> minerals at the last step seen
        self._near_logged: set[int] = set()
        self._settled: dict[int, float] = {}  # field -> minerals at phase start + SETTLE_S
        self._settled_at: float | None = None
        self._ordered: set[int] = set()  # SCVs the human gave a field
        self._wanted = 0  # SCVs per field in this phase
        self._all_gone_at: float | None = None
        self._workers_seen: set[int] = set()
        self._spawned_natural = False
        self._measured = False
        self.third_tag: int | None = None
        self._third_done = False

    # ------------------------------------------------------------ the copilot's numbers

    def idle_worker(self, bot: CopilotBot) -> IdleWorker:
        from copilot.macro.idle_worker import IdleWorker

        behavior = bot.copilot.behaviors["idle_worker"]
        assert isinstance(behavior, IdleWorker)
        return behavior

    def auto_worker(self, bot: CopilotBot) -> AutoWorker:
        from copilot.macro.auto_worker import AutoWorker

        behavior = bot.copilot.behaviors["auto_worker"]
        assert isinstance(behavior, AutoWorker)
        return behavior

    def copilot_numbers(self, bot: CopilotBot, tag: int | None) -> tuple[int | None, int | None]:
        """The copilot's need for this base and auto_worker's target, from its last step."""
        snap = bot.copilot.last_snapshot
        if snap is None or tag is None or tag not in snap.own:
            return None, None
        need = self.idle_worker(bot).bases.need(snap, snap.own[tag])
        return need, self.auto_worker(bot).target(snap)

    # ------------------------------------------------------------ the game

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)

        def popen(argv: list[str], env: dict[str, str] | None = None, **_: Any) -> FakeSay:
            text = full_text(env[TEXT_ENV], env.get(KEYS_ENV) or None) if env else argv[-1]
            return FakeSay(bot, text)

        bot.copilot.speaker = Voice(bot.cfg.voice, popen=popen, clock=lambda: bot.time)
        bot.telemetry.emit("scenario_start", scenario=self.part)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.main_tag is None:
            if t >= 1.0:
                await self._setup(bot)
            return
        main = bot.townhalls.find_by_tag(self.main_tag)
        if main is None:
            self.results.notes.append("the main is gone")
            await self._end(bot)
            return
        await self._guard(bot)
        self._watch_fields(bot, main)
        if self.part == "mineout":
            await self._phases(bot, main)
        elif not self._third_done and bot.time >= THIRD_AT_S:
            self._third_done = True
            await self._third(bot, main)
        if t >= self._next_sample:
            self._next_sample = t + SAMPLE_S
            self._sample(bot, main)
        if self.part == "mineout" and self._all_gone_at is not None:
            if t >= self._all_gone_at + AFTER_S:
                await self._end(bot)
        elif self.part == "mineout_moves" and t >= MOVES_END_S:
            self._sample(bot, main)
            await self._end(bot)

    async def _setup(self, bot: CopilotBot) -> None:
        r = self.results
        main = bot.townhalls.closest_to(bot.start_location)
        self.main_tag = main.tag
        fields = sorted(
            bot.mineral_field.closer_than(10, main), key=lambda m: (m.mineral_contents, m.tag)
        )
        small = [m for m in fields if m.mineral_contents <= SMALL]
        if len(small) < KEEP:
            r.notes.append(f"only {len(small)} fields of {SMALL} or less at the main")
        kept = sorted(small[:KEEP], key=lambda m: m.distance_to(main))
        self.fields = [m.tag for m in kept]
        r.kept = [
            {
                "tag": m.tag,
                "minerals": m.mineral_contents,
                "distance": round(m.distance_to(main), 2),
            }
            for m in kept
        ]
        await bot.client.debug_kill_unit([m.tag for m in fields if m.tag not in self.fields])
        self._last_seen = {m.tag: m.mineral_contents for m in kept}
        if self.part == "mineout":
            scvs = sorted(bot.workers, key=lambda w: w.distance_to(main))
            keep = scvs[: FIRST_WORKERS * KEEP]
            await bot.client.debug_kill_unit([w.tag for w in scvs if w not in keep])
            self._wanted = FIRST_WORKERS
            self.phase, self.phase_at = 0, bot.time
            await self._assign(bot, keep)
        else:
            spots: list[Point2] = sorted(
                bot.expansion_locations_list, key=lambda p: p.distance_to(main)
            )
            natural = next((p for p in spots if p.distance_to(main) > 10), None)
            if natural is None:
                r.notes.append("no expansion location")
            else:
                await bot.client.debug_create_unit(
                    [(UnitTypeId.COMMANDCENTER, 1, natural, player(bot.player_id))]
                )
                self._spawned_natural = True
        self._workers_seen = {w.tag for w in bot.workers}

    async def _assign(self, bot: CopilotBot, workers: list[Unit]) -> None:
        """The human's part: each new SCV to the field with the fewest of them."""
        assert self.human is not None
        load = {tag: 0 for tag in self.fields}
        for w in bot.workers:
            orders = w._proto.orders
            if w.tag in self._ordered and orders and orders[0].target_unit_tag in load:
                load[orders[0].target_unit_tag] += 1
        alive = {m.tag for m in bot.mineral_field}
        for w in workers:
            open_fields = [tag for tag in self.fields if tag in alive]
            if not open_fields:
                return
            tag = min(open_fields, key=lambda f: (load[f], self.fields.index(f)))
            load[tag] += 1
            await self.human.order([w.tag], AbilityId.HARVEST_GATHER_SCV, tag)
            self._ordered.add(w.tag)

    async def _phases(self, bot: CopilotBot, main: Unit) -> None:
        """One more SCV per field every PHASE_S, up to three; each phase's mining rate."""
        t = bot.time
        new = [w for w in bot.workers if w.tag not in self._workers_seen]
        if new:
            self._workers_seen |= {w.tag for w in new}
            await self._assign(bot, new)
        if self._measured:
            return
        alive = {m.tag: m.mineral_contents for m in bot.mineral_field if m.tag in self.fields}
        if self._settled_at is None and t >= self.phase_at + SETTLE_S:
            self._settled_at, self._settled = t, dict(alive)
        last = self._wanted >= 3
        ends = (not last and t >= self.phase_at + PHASE_S) or (
            last and len(alive) < len(self.fields)
        )
        if not ends or self._settled_at is None:
            return
        span = t - self._settled_at
        mined = {tag: self._settled[tag] - alive.get(tag, 0) for tag in self._settled}
        per_field = sum(mined.values()) / max(1, len(mined))
        self.results.phases.append(
            {
                "workers_per_field": self._wanted,
                "from_s": round(self._settled_at, 1),
                "to_s": round(t, 1),
                "mined": mined,
                "per_field_per_min": round(per_field / span * 60, 1),
                "per_worker_per_min": round(per_field / span * 60 / self._wanted, 1),
            }
        )
        if last:
            self._measured = True  # the first field is gone: no more phases
            return
        self._wanted += 1
        self.phase, self.phase_at, self._settled_at = self.phase + 1, t, None
        await bot.client.debug_create_unit(
            [
                (
                    UnitTypeId.SCV,
                    KEEP,
                    main.position.towards(bot.game_info.map_center, 3),
                    player(bot.player_id),
                )
            ]
        )

    def _watch_fields(self, bot: CopilotBot, main: Unit) -> None:
        """Every step: SC2's ideal when it changes, a field gone, a field nearly empty."""
        r, t = self.results, round(bot.time, 2)
        alive = {m.tag: m.mineral_contents for m in bot.mineral_field if m.tag in self.fields}
        ideal = main.ideal_harvesters
        if ideal != self._last_ideal:
            r.ideal_changes.append(
                {"t": t, "loop": bot.state.game_loop, "ideal": ideal, "fields": len(alive)}
            )
            self._last_ideal = ideal
        for tag, left in self._last_seen.items():
            if tag not in alive:
                r.gone.append(
                    {
                        "t": t,
                        "loop": bot.state.game_loop,
                        "field": tag,
                        "last_seen": left,
                        "ideal_now": ideal,
                        "fields_now": len(alive),
                    }
                )
        for tag, left in alive.items():
            if left < 100 and tag not in self._near_logged:
                self._near_logged.add(tag)
                r.near_empty.append(
                    {"t": t, "field": tag, "minerals": left, "ideal": ideal, "fields": len(alive)}
                )
        self._last_seen = alive
        if not alive and self._all_gone_at is None:
            self._all_gone_at = bot.time

    def _sample(self, bot: CopilotBot, main: Unit) -> None:
        r = self.results
        alive = {m.tag: m.mineral_contents for m in bot.mineral_field if m.tag in self.fields}
        mining = 0
        on_field = {tag: 0 for tag in self.fields}
        for w in bot.workers:
            orders = w._proto.orders  # the exact ability (Unit.orders gives HARVEST_GATHER)
            if not orders:
                continue
            ability, target = orders[0].ability_id, orders[0].target_unit_tag
            if ability == GATHER and target in on_field:
                on_field[target] += 1
                mining += 1
            elif ability == RETURN and w.distance_to(main) <= NEAR_HOME:
                mining += 1
        workers = len(bot.workers) + int(bot.already_pending(UnitTypeId.SCV))
        need, target = self.copilot_numbers(bot, main.tag)
        sample: dict[str, Any] = {
            "t": round(bot.time, 1),
            "fields": [alive.get(tag) for tag in self.fields],
            "left": sum(alive.values()),
            "ideal": main.ideal_harvesters,
            "assigned": main.assigned_harvesters,
            "need": need,
            "target": target,
            "mining": mining,
            "on_field": [on_field[tag] for tag in self.fields],
            "workers": workers,
            "collected": int(bot.state.score.collected_minerals),
        }
        natural = self._natural(bot)
        if natural is not None:
            others = [h for h in bot.townhalls if h.tag != main.tag and h.build_progress >= 1]
            sample["natural"] = [natural.assigned_harvesters, natural.ideal_harvesters]
            third = [h for h in others if h.tag != natural.tag]
            if third:
                sample["third"] = [third[0].assigned_harvesters, third[0].ideal_harvesters]
            # room elsewhere (SC2's counts): where the main's extra could go
            sample["room"] = sum(max(0, h.ideal_harvesters - h.assigned_harvesters) for h in others)
            moved = self.idle_worker(bot).moved_to
            sample["moved"] = sum(1 for base in moved.values() if base != main.tag)
            r.moved = sample["moved"]
            halls = [main, natural, *third]
            sample["needs"] = [self.copilot_numbers(bot, h.tag)[0] for h in halls]
            ideal = sum(h.ideal_harvesters for h in halls)
            sample["ideal_total"] = ideal
            r.most_workers = max(r.most_workers, workers)
            r.collected_end = sample["collected"]
            r.extra_end = max(0, workers - ideal)
            r.main_left_end = sample["left"]
            full = bool(third) and 0 < third[0].ideal_harvesters <= third[0].assigned_harvesters
            if full and r.third_full_at is None:
                r.third_full_at = sample["t"]
        r.samples.append(sample)

    async def _third(self, bot: CopilotBot, main: Unit) -> None:
        """A finished command center at the nearest free expansion (enemy buildings there
        are removed first: the test rig, VeryEasy may have taken it)."""
        r = self.results
        own = [h.position for h in bot.townhalls]
        enemy_start = bot.enemy_start_locations[0]
        locations: list[Point2] = list(bot.expansion_locations_list)
        free = [
            loc
            for loc in locations
            if all(loc.distance_to(h) > 12 for h in own) and loc.distance_to(enemy_start) > 12
        ]
        spots = sorted(free, key=lambda loc: loc.distance_to(main))
        if not spots:
            r.notes.append("no free expansion for a third base")
            return
        spot = spots[0]
        there = [s.tag for s in bot.enemy_structures if s.distance_to(spot) <= 12]
        if there:
            await bot.client.debug_kill_unit(there)
        await bot.client.debug_create_unit(
            [(UnitTypeId.COMMANDCENTER, 1, spot, player(bot.player_id))]
        )
        r.third_at = round(bot.time, 1)
        r.third_spot = [round(spot.x, 1), round(spot.y, 1)]

    def _natural(self, bot: CopilotBot) -> Unit | None:
        if not self._spawned_natural:
            return None
        if self.natural_tag is None:
            others = [h for h in bot.townhalls if h.tag != self.main_tag]
            if not others:
                return None
            self.natural_tag = others[0].tag
        return bot.townhalls.find_by_tag(self.natural_tag)

    async def _guard(self, bot: CopilotBot) -> None:
        """Enemy units near our bases are removed (the test is about mining, not fighting)."""
        homes = [h.position for h in bot.townhalls]
        near = [
            e.tag for e in bot.enemy_units if any(e.distance_to(p) <= ENEMY_RADIUS for p in homes)
        ]
        if near:
            self.results.enemies_removed += len(near)
            await bot.client.debug_kill_unit(near)

    async def _end(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self.finished = True
        self.results.end_s = round(bot.time, 1)
        bot.telemetry.emit("mineout_results", **asdict(self.results))
        await bot.client.leave()

    # ------------------------------------------------------------ the verdict

    def report(self, error: str | None, summary: dict[str, Any]) -> dict[str, Any]:
        r = self.results
        acquires = (summary.get("behaviors") or {}).get("auto_worker", {}).get("acquires", 0)
        r.trained = int(acquires)
        if self.part == "mineout":
            r.checks = rate_checks(r)
        else:
            r.checks = move_checks(r)
        r.checks["no_error"] = error is None and not r.notes
        verdict = "PASS" if all(r.checks.values()) else "FAIL"
        return {"scenario": self.part, "verdict": verdict, **asdict(r)}


def rate_checks(r: Results) -> dict[str, bool]:
    """mineout: three phases measured, every field mined out, ideal 2 a field while there."""
    fields = len(r.kept)
    while_there = [s for s in r.samples if s["ideal"] is not None]
    two_a_field = all(
        s["ideal"] == 2 * sum(1 for f in s["fields"] if f is not None) for s in while_there
    )
    return {
        "three_phases": [p["workers_per_field"] for p in r.phases] == [1, 2, 3],
        "all_mined_out": len(r.gone) == fields,
        "near_empty_seen": len(r.near_empty) == fields,
        "ideal_2_a_field": two_a_field,
    }


def move_checks(r: Results, slack: int = 2, min_room: int = 4) -> dict[str, bool]:
    """mineout_moves: while another base has room, the main's mining workers are down to
    its need (+ balance_slack when that room is under balance_min_room) within a sample;
    a new SCV is only started while the workers (alive and training) are below
    auto_worker's target, which counts the main at its need."""
    looked = [s for s in r.samples if s["need"] is not None and s["t"] >= 15.0]

    def stuck(s: dict[str, Any]) -> bool:
        room = s.get("room", 0)
        return room >= 1 and s["mining"] > s["need"] + (0 if room >= min_room else slack)

    over = [b for a, b in pairwise(looked) if stuck(a) and stuck(b)]  # two samples running
    too_many = [
        b
        for a, b in pairwise(looked)
        if b["workers"] > a["workers"] and a["workers"] >= max(a["target"], b["target"])
    ]
    first, last = (looked[0], looked[-1]) if looked else ({}, {})
    return {
        "sampled": len(looked) >= 20,
        "need_fell": bool(looked) and last.get("need", 99) < first.get("need", 0),
        "moved_off": r.moved > 0,
        "third_base": r.third_at is not None,
        "main_at_its_need_when_there_is_room": not over,
        "no_worker_over_target": not too_many,
    }


# ------------------------------------------------------------ running it


def run_part(cfg: Config, part: str, time_limit: int) -> int:
    on, off = {"mode": "auto"}, {"mode": "off"}
    macro = (
        {"idle_worker": off, "auto_worker": off, "auto_supply": off}
        if part == "mineout"
        else {"idle_worker": on, "auto_worker": on, "auto_supply": on}
    )
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": "terran", "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "coach": {"chat_next": False},
            "macro": {**macro, "auto_repair": off, "auto_gas": off},
        },
    )
    scenario = MineoutScenario(part)
    scenario.results.lookahead_s = cfg.macro.idle_worker.lookahead_s
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix=f"scenario-{part}",
        scenario=scenario,
        game_time_limit=time_limit,
        print_summary=False,
    )
    results = scenario.report(outcome.error, outcome.summary)
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    r = scenario.results
    print(f"\n[{part}] result (game {r.end_s} s)")
    print(f"  kept: {r.kept}")
    for p in r.phases:
        print(
            f"  {p['workers_per_field']} a field, {p['from_s']}-{p['to_s']} s: "
            f"{p['per_field_per_min']} a field a minute, {p['per_worker_per_min']} a worker"
        )
    print(f"  ideal changes: {r.ideal_changes}")
    print(f"  near empty: {r.near_empty}")
    print(f"  gone: {r.gone}")
    for s in r.samples[:: max(1, math.ceil(len(r.samples) / 25))]:
        print(f"  {s}")
    print(f"  trained {r.trained}, moved {r.moved}, enemies removed {r.enemies_removed}")
    if part == "mineout_moves":
        print(
            f"  lookahead_s {r.lookahead_s}: most workers {r.most_workers}, extra at the end "
            f"{r.extra_end}, collected {r.collected_end}, third full at {r.third_full_at}, "
            f"main left {r.main_left_end}"
        )
    print(f"  notes: {r.notes}")
    print(f"  checks: {r.checks}")
    print(f"  verdict: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1


def run(cfg: Config, **_: object) -> int:
    return run_part(cfg, "mineout", time_limit=620)
