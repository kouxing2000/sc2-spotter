"""drain: a main running dry and a new base (Steven, 2026-11-24: "主矿矿快干了, 就把农民拖到副矿,
不用补过多的农民" and "考虑到每个矿的资源情况, 需要一些农民调度"; deviations 98 and 99).

Unattended, not realtime, one game per race (`--race` for one), on Simple64 vs a VeryEasy Zerg;
auto_supply, auto_worker and idle_worker on auto, the coach into a fake voice:
  1 s   debug: the main's mineral fields but the KEEP smallest are removed (mined out), so it
        has well under expand_soon.low_share of what it had; 5000 minerals
        -> the coach says "主矿快挖完了, 该开分矿了" once, "Expand: main ..." on screen
        -> SC2's ideal for the main drops to 2 a field left; auto_worker trains no worker for
           it (more workers than it can use): none until the new townhall is placed
  2 s   the synthetic human (as Steven would) sends the worker nearest the natural to build
        the race's townhall there (a command center, a nexus, a hatchery: about 71 s)
        -> pre-transfer: the main's extra workers (more than its need) walk to the natural's
           fields as it is about to finish, none earlier than pre_transfer_s before; they
           mine there within ARRIVE_S of it finishing
        Arrival is counted by where the moved workers are (within NEAR of the new townhall):
        SC2's assigned count goes up as soon as a worker has the gather order, wherever it is.
        -> while it is built, auto_worker trains for it (a townhall being built counts in the
           target, every race since 2026-11-26, deviation 188): at most the main's need and 2 a
           field at the new base, the main's extra workers counted first (they move there)
  done + END_AFTER_S  leave; the summary has the minerals left per base and the workers moved
`--compare`: the same game again with pre_transfer_s 0 (the balancing alone, after it is done).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.coach.voice import KEYS_ENV, TEXT_ENV, Voice, full_text
from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from copilot.telemetry.bases import format_bases
from copilot.telemetry.refusals import unexpected
from scenarios.coach_steps import FakeSay
from scenarios.synthetic_human import SyntheticHuman

if TYPE_CHECKING:
    from copilot.bot import CopilotBot
    from copilot.macro.idle_worker import IdleWorker

RACES = ("terran", "protoss", "zerg")
TOWNHALL = {"terran": "COMMANDCENTER", "protoss": "NEXUS", "zerg": "HATCHERY"}
BUILD = {
    "terran": AbilityId.TERRANBUILD_COMMANDCENTER,
    "protoss": AbilityId.PROTOSSBUILD_NEXUS,
    "zerg": AbilityId.ZERGBUILD_HATCHERY,
}
KEEP = 3  # mineral fields left at the main
WORDS = "主矿快挖完了，该开分矿了"
DRAIN_AT_S = 1.0
BUILD_AT_S = 2.0
ARRIVE_S = 4.0  # the workers sent ahead are at the natural within this long after it is done
END_AFTER_S = 16.0  # long enough to see the balancing alone (--compare) arrive
TIME_LIMIT_S = 130
SAMPLE_S = 1.0
NEAR = 9.0  # a moved worker this close to the new townhall is there


@dataclass
class Results:
    race: str = ""
    pre_transfer_s: float = 0.0
    main_fields_before: int = 0
    main_minerals_before: int = 0
    main_minerals_after: int = 0  # after the drain
    main_ideal_after: int | None = None  # SC2's, a step after the drain
    workers_start: int = 0
    workers_most_before_done: int = 0  # the most workers (alive + training) until it is done
    workers_most_before_placed: int = 0  # ...until the new townhall is placed (the main alone)
    natural_fields: int = 0  # mineral fields at the new base
    expand_lines: list[str] = field(default_factory=list)  # the spoken expand_soon lines
    expand_screen: str | None = None  # the "Expand: ..." line on screen
    ordered_at: float | None = None
    placed_at: float | None = None
    done_at: float | None = None
    first_sent_at: float | None = None  # the first worker sent ahead
    sent: int = 0  # workers sent ahead (idle_worker's count)
    main_extra_at_send: int | None = None  # the main's assigned - ideal (SC2's) then
    natural_assigned: list[tuple[float, int]] = field(default_factory=list)  # SC2's, after done
    # (s from done, moved workers there, moved there): from the first one sent
    natural_present: list[tuple[float, int, int]] = field(default_factory=list)
    arrived_after_s: float | None = None  # done -> every worker moved there is there
    summary_bases: list[dict[str, Any]] = field(default_factory=list)
    moved: dict[str, Any] = field(default_factory=dict)
    summary_lines: list[str] = field(default_factory=list)
    spoken: list[tuple[float, str]] = field(default_factory=list)
    ledger: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)


class DrainScenario:
    def __init__(self, race: str, pre_transfer_s: float) -> None:
        self.race = race
        self.results = Results(race=race, pre_transfer_s=pre_transfer_s)
        self.human: SyntheticHuman | None = None
        self.finished = False
        self.phase = "start"
        self.natural: Point2 | None = None
        self._next_sample = 0.0
        self._main_tag: int | None = None
        self._samples: list[tuple[float, int, int]] = []  # (game time, there, moved)

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)

        def popen(argv: list[str], env: dict[str, str] | None = None, **_: Any) -> FakeSay:
            if env and TEXT_ENV in env:
                text = full_text(env[TEXT_ENV], env.get(KEYS_ENV) or None)
            else:
                text = argv[-1]
            self.results.spoken.append((round(bot.time, 1), text))
            return FakeSay(bot, text)

        bot.copilot.speaker = Voice(bot.cfg.voice, popen=popen, clock=lambda: bot.time)
        bot.telemetry.emit("scenario_start", scenario="drain", race=self.race)

    def idle_worker(self, bot: CopilotBot) -> IdleWorker:
        from copilot.macro.idle_worker import IdleWorker

        behavior = bot.copilot.behaviors["idle_worker"]
        assert isinstance(behavior, IdleWorker)
        return behavior

    def workers(self, bot: CopilotBot) -> int:
        """Alive plus in production (a larva's egg, a townhall's queue)."""
        worker = UnitTypeId[bot.copilot.race.worker] if bot.copilot.race else UnitTypeId.SCV
        return int(bot.units(worker).amount + bot.already_pending(worker))

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.human is None:
            return
        t, r = bot.time, self.results
        if t > TIME_LIMIT_S - 5:
            r.notes.append(f"time is up in phase {self.phase}")
            await self._end(bot)
            return
        line = bot.copilot.coach.make_line
        if line and line.startswith("Expand:") and r.expand_screen is None:
            r.expand_screen = line
        if self.phase == "start":
            if t >= DRAIN_AT_S:
                await self._drain(bot)
                self.phase = "drained"
            return
        main = bot.townhalls.find_by_tag(self._main_tag) if self._main_tag else None
        if main is None:
            r.notes.append("the main is gone")
            await self._end(bot)
            return
        if r.main_ideal_after is None:
            r.main_ideal_after = main.ideal_harvesters
        if self.phase == "drained":
            r.workers_most_before_done = max(r.workers_most_before_done, self.workers(bot))
            r.workers_most_before_placed = max(r.workers_most_before_placed, self.workers(bot))
            if t >= BUILD_AT_S and await self._build(bot):
                self.phase = "building"
            return
        hall = self._new_hall(bot, main.tag)
        if self.phase == "building":
            r.workers_most_before_done = max(r.workers_most_before_done, self.workers(bot))
            if hall is None and r.placed_at is None:
                r.workers_most_before_placed = max(r.workers_most_before_placed, self.workers(bot))
            if hall is not None and r.placed_at is None:
                r.placed_at = round(t, 1)
                r.natural_fields = len(bot.mineral_field.closer_than(10, hall))
            worker = self.idle_worker(bot)
            if worker.moved["pre_transfer"] > 0 and r.first_sent_at is None:
                r.first_sent_at = round(t, 1)
                r.main_extra_at_send = main.assigned_harvesters - main.ideal_harvesters
            if hall is not None and r.first_sent_at is not None:
                self._present(bot, hall)  # before it is done too
            if hall is not None and hall.build_progress >= 1.0:
                r.done_at = round(t, 1)
                self.phase = "done"
            return
        if self.phase == "done":
            assert r.done_at is not None and hall is not None
            r.sent = self.idle_worker(bot).moved["pre_transfer"]
            if t >= self._next_sample:
                r.natural_assigned.append((round(t - r.done_at, 1), hall.assigned_harvesters))
            there, moved = self._present(bot, hall)
            if r.arrived_after_s is None and moved and there >= moved:
                r.arrived_after_s = round(t - r.done_at, 1)
            if t >= r.done_at + END_AFTER_S:
                await self._end(bot)

    def _present(self, bot: CopilotBot, hall: Any) -> tuple[int, int]:
        """The workers the copilot moved to this townhall, and how many of them are there;
        sampled every SAMPLE_S (before it is done: times are fixed up at the end)."""
        moved = [tag for tag, base in self.idle_worker(bot).moved_to.items() if base == hall.tag]
        there = sum(1 for w in bot.workers if w.tag in moved and w.distance_to(hall) <= NEAR)
        if bot.time >= self._next_sample:
            self._next_sample = bot.time + SAMPLE_S
            self._samples.append((bot.time, there, len(moved)))
        return there, len(moved)

    async def _drain(self, bot: CopilotBot) -> None:
        """The main's fields but the KEEP smallest go (as if mined out); 5000 minerals."""
        r = self.results
        main = bot.townhalls.closest_to(bot.start_location)
        self._main_tag = main.tag
        fields = sorted(
            bot.mineral_field.closer_than(10, main), key=lambda m: (m.mineral_contents, m.tag)
        )
        r.main_fields_before = len(fields)
        r.main_minerals_before = sum(m.mineral_contents for m in fields)
        r.main_minerals_after = sum(m.mineral_contents for m in fields[:KEEP])
        r.workers_start = self.workers(bot)
        await bot.client.debug_kill_unit([m.tag for m in fields[KEEP:]])
        await bot.client.debug_minerals()
        spots: list[Point2] = sorted(
            bot.expansion_locations_list, key=lambda p: p.distance_to(main)
        )
        self.natural = next((p for p in spots if p.distance_to(main) > 10), None)
        if self.natural is None:
            r.notes.append("no expansion location")

    async def _build(self, bot: CopilotBot) -> bool:
        """The human's part: the worker nearest the natural builds the townhall there."""
        assert self.human is not None
        r = self.results
        if self.natural is None or bot.minerals < 400 or not bot.workers:
            return False
        worker = bot.workers.closest_to(self.natural)
        await self.human.order([worker.tag], BUILD[self.race], self.natural)
        r.ordered_at = round(bot.time, 1)
        return True

    def _new_hall(self, bot: CopilotBot, main_tag: int) -> Any:
        name = UnitTypeId[TOWNHALL[self.race]]
        halls = [s for s in bot.structures(name) if s.tag != main_tag]
        natural = self.natural
        if not halls or natural is None:
            return None
        return min(halls, key=lambda s: s.distance_to(natural))

    async def _end(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        self.finished = True
        bot.telemetry.emit("drain_results", **asdict(self.results))
        await bot.client.leave()

    def report(self, error: str | None, summary: dict[str, Any]) -> dict[str, Any]:
        r = self.results
        r.ledger = summary.get("ledger") or {}
        r.summary_bases = (summary.get("bases") or {}).get("bases", [])
        r.moved = (summary.get("reports") or {}).get("idle_worker") or {}
        r.summary_lines = [
            line for line in format_bases(summary.get("bases") or {}) if "minerals left" in line
        ]
        r.expand_lines = [text for _, text in r.spoken if text.startswith(WORDS)]
        r.sent = int(r.moved.get("pre_transfer", r.sent))
        if r.done_at is not None:
            r.natural_present = [
                (round(at - r.done_at, 1), there, moved) for at, there, moved in self._samples
            ]
        ahead = r.pre_transfer_s > 0
        early = (
            r.first_sent_at is not None
            and r.done_at is not None
            and r.done_at - r.first_sent_at <= r.pre_transfer_s + 1.0
        )
        main_left = next((b for b in r.summary_bases if b.get("base") == 1), {})
        r.checks = {
            "no_error": error is None and not r.notes,
            "expand_said_once": len(r.expand_lines) == 1,
            "expand_on_screen": bool(r.expand_screen),
            "main_ideal_is_2_a_field": r.main_ideal_after == 2 * KEEP,
            # nothing for the main alone: no worker until the new townhall is there
            "no_workers_for_the_drained_main": r.workers_most_before_placed <= r.workers_start,
            # then for the new base, within the two bases' need (the main's extra count first)
            "workers_within_the_new_bases_need": r.workers_most_before_done
            <= max(r.workers_start, (r.main_ideal_after or 0) + 2 * r.natural_fields),
            "built": r.done_at is not None,
            "sent_ahead": (r.sent > 0 and early) if ahead else r.sent == 0,
            "arrived_in_time": (
                r.arrived_after_s is not None and r.arrived_after_s <= ARRIVE_S if ahead else True
            ),
            "summary_minerals_left": bool(r.summary_lines)
            and main_left.get("minerals_left") is not None,
            "summary_workers_moved": int(r.moved.get("moved", 0)) >= r.sent,
            "ledger_refused_0": r.ledger.get("refused", 0) == 0,
            "game_refused_allowed": not unexpected(r.ledger, "scenario-drain"),
        }
        verdict = "PASS" if all(r.checks.values()) else "FAIL"
        return {"scenario": "drain", "verdict": verdict, **asdict(r)}


def run(cfg: Config, *, race: str | None = None, compare: bool = False, **_: object) -> int:
    races = (race,) if race else RACES
    verdicts = {}
    for name in races:
        verdicts[name] = _one(cfg, name, None)
        if compare:
            verdicts[f"{name} without pre-transfer"] = _one(cfg, name, 0.0)
    print("\n[drain] " + ", ".join(f"{k}: {v}" for k, v in verdicts.items()), flush=True)
    return 0 if all(v == "PASS" for v in verdicts.values()) else 1


def _one(cfg: Config, race: str, pre_transfer_s: float | None) -> str:
    if race not in RACES:
        print(f"[drain] {race}: not a race ({', '.join(RACES)})")
        return "ERROR"
    on = {"mode": "auto"}
    idle: dict[str, Any] = {"mode": "auto"}
    if pre_transfer_s is not None:
        idle["pre_transfer_s"] = pre_transfer_s
    cfg = with_overrides(
        cfg,
        {
            "game": {"race": race, "opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            "coach": {"chat_next": False},
            "macro": {
                "auto_supply": on,
                "auto_worker": on,
                "idle_worker": idle,
                "auto_repair": {"mode": "off"},
            },
        },
    )
    scenario = DrainScenario(race, cfg.macro.idle_worker.pre_transfer_s)
    label = "" if pre_transfer_s is None else "-nopre"
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix=f"scenario-drain-{race}{label}",
        scenario=scenario,
        game_time_limit=TIME_LIMIT_S,
    )
    results = scenario.report(outcome.error, outcome.summary)
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print(f"\n[drain] {race} result (pre_transfer_s {results['pre_transfer_s']})")
    for key in (
        "main_fields_before",
        "main_minerals_before",
        "main_minerals_after",
        "main_ideal_after",
        "workers_start",
        "workers_most_before_placed",
        "workers_most_before_done",
        "natural_fields",
        "expand_lines",
        "expand_screen",
        "ordered_at",
        "placed_at",
        "first_sent_at",
        "done_at",
        "sent",
        "main_extra_at_send",
        "arrived_after_s",
        "natural_present",
        "moved",
        "summary_lines",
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
