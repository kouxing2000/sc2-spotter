"""`copilot autotest`: unattended full games, each one's summary checked against thresholds
(2026-11-22: Steven away for the night, "you have to figure out the testing strategy yourself").

  copilot autotest --race terran --vs zerg --difficulty Medium [--build KEY] --games N [--fast]
  copilot autotest --vs zerg,terran,protoss ...     the opponents back to back, under one
                                                    acquisition of the machine's game lock

Nobody plays: the copilot's auto behaviors run on their own (idle workers, supply, workers,
repair; a race's own, such as chrono or inject) against the computer, for `autotest.minutes`
of game time (5: Medium destroys an armyless base at 6-8 min), then the bot leaves. Realtime by
default, as in a real game; `--fast` runs without realtime for quick smoke runs (on_step time
is not checked then: steps do not wait).

A probe (it never commands a unit) samples what the summary has not: the worker count at the
minutes in `min_workers` (and at 4 / 6 / 8 min when the game lasts, reported only) and the
idle worker-seconds. Test-only help, `autotest.spawn` (Zerg: no spawning pool, so never a
queen for auto_inject): at the start of each autotest game, and nowhere else, the probe
creates those own units with debug_create_unit; structures on valid ground near the main, units
next to the townhall. The result line says what was spawned. Each game is checked (`check`):
  no error | on_step p95 < max_step_p95_ms (realtime) | ledger refused, echoes missing
  | idle worker-seconds | supply-blocked seconds | workers at 4 / 6 / 8 min | acquires per
  behavior (min_acquires; a race adds its own, e.g. auto_chrono, auto_inject) | every spawn
  showed up (SPAWN_CHECK_S into the game)
min_workers minutes later than `autotest.minutes` are skipped (noted in the result), not failed:
a race's file can shorten the game but not remove a shared checkpoint (overrides merge keys).
Game N of a run plays with SC2's random seed `autotest.seed` + N - 1 (`--seed`), recorded in
its result line, so reruns can be compared directly.
`--race random`: SC2 picks the copilot's race each game; the probe takes that race's thresholds
and spawn (race_limits) at on_start, after the bot has taken its race, and the result line says
which race it was. `--ai-build` sets the computer's style (default RandomBuild).
Results: runs/autotest/<time>/ (one opponent) or runs/autotest/<time>/vs-<race>/ (a list), one
folder per game, `results.jsonl` (one line per game) and `results.txt` (the one-line
summaries); a list also writes `total.txt`. Exit code 0 when every game passed.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast

from copilot.config import RACE_NAMES, RANDOM, AutotestConfig, Config, with_overrides
from copilot.wall_limit import wall_limit

if TYPE_CHECKING:
    from copilot.bot import CopilotBot

AUTOTEST_DIR = "autotest"  # under runs/
SPAWN_STRUCTURE_AT = 9.0  # first structure spot: this far from the start toward the map center
SPAWN_STRUCTURE_STEP = 4.0  # each next one this much further
SPAWN_UNIT_AT = 4.0  # units: this far from the start (next to the townhall)
SPAWN_CHECK_S = 3.0  # spawned units are counted this long into the game


def race_limits(cfg: Config, minutes: float | None = None) -> AutotestConfig:
    """The autotest thresholds of cfg's race (its config/races/<race>.yaml autotest: merged
    over the shared ones), with `--minutes` applied."""
    limits = cfg.for_race().autotest
    return limits.model_copy(update={"minutes": minutes}) if minutes is not None else limits


def sample_minutes(limits: AutotestConfig) -> tuple[float, ...]:
    """4 / 6 / 8 min are reported when the game lasts that long; min_workers are checked."""
    return tuple(sorted(set(limits.min_workers) | {4.0, 6.0, 8.0}))


@dataclass
class Probe:
    """Reads the game every step (outside the timed pipeline); never commands a unit. At the
    start it may create the test-only `spawn` units (debug_create_unit, autotest only).
    A game with game.race random: at on_start the probe takes the thresholds of the race SC2
    gave (`limits`, from the bot's config by then; `minutes_override`: --minutes)."""

    minutes: float
    sample_minutes: tuple[float, ...]
    spawn: dict[str, int] = field(default_factory=dict)  # autotest.spawn
    limits: AutotestConfig | None = None  # what this game is checked against
    minutes_override: float | None = None
    workers_at: dict[float, int] = field(default_factory=dict)
    idle_worker_s: float = 0.0
    max_idle_workers: int = 0
    left_at_s: float | None = None
    spawned: dict[str, int] = field(default_factory=dict)  # created at the start
    spawn_seen: dict[str, int] | None = None  # own units of those types SPAWN_CHECK_S in
    spawn_problems: list[str] = field(default_factory=list)
    _last_t: float = 0.0

    def use_limits(self, limits: AutotestConfig) -> None:
        self.limits = limits
        self.minutes = limits.minutes
        self.sample_minutes = sample_minutes(limits)
        self.spawn = dict(limits.spawn)

    async def on_start(self, bot: CopilotBot) -> None:
        if bot.requested_race == RANDOM:  # the bot has taken its race (CopilotBot.on_start)
            self.use_limits(race_limits(bot.cfg, self.minutes_override))
        bot.telemetry.emit("autotest_start", minutes=self.minutes, spawn=dict(self.spawn))
        if self.spawn:
            await self._spawn(bot)
            bot.telemetry.emit(
                "autotest_spawn", spawned=dict(self.spawned), problems=self.spawn_problems
            )

    async def _spawn(self, bot: CopilotBot) -> None:
        """Structures on valid ground near the main (find_placement: creep for Zerg), each
        further out; units next to the townhall."""
        from sc2.data import Attribute
        from sc2.ids.unit_typeid import UnitTypeId

        start, center = bot.start_location, bot.game_info.map_center
        me = cast(Literal[1, 2], bot.player_id)
        placed = 0
        for name, count in sorted(self.spawn.items()):
            type_id = UnitTypeId[name]
            data = bot.game_data.units.get(type_id.value)
            if data is not None and Attribute.Structure in data.attributes:
                for _ in range(count):
                    near = start.towards(center, SPAWN_STRUCTURE_AT + SPAWN_STRUCTURE_STEP * placed)
                    spot = await bot.find_placement(
                        type_id, near=near, max_distance=20, random_alternative=False
                    )
                    if spot is None:
                        self.spawn_problems.append(f"no spot for {name}")
                        continue
                    await bot.client.debug_create_unit([(type_id, 1, spot, me)])
                    self.spawned[name] = self.spawned.get(name, 0) + 1
                    placed += 1
            else:
                near = start.towards(center, SPAWN_UNIT_AT)
                await bot.client.debug_create_unit([(type_id, count, near, me)])
                self.spawned[name] = count

    async def on_step(self, bot: CopilotBot) -> None:
        t = bot.time
        if self.spawn and self.spawn_seen is None and t >= SPAWN_CHECK_S:
            names = [u.type_id.name for u in bot.all_own_units]
            self.spawn_seen = {name: names.count(name) for name in self.spawn}
        dt, self._last_t = max(0.0, t - self._last_t), t
        idle = bot.workers.idle.amount
        self.idle_worker_s += idle * dt
        self.max_idle_workers = max(self.max_idle_workers, idle)
        for m in self.sample_minutes:
            if m not in self.workers_at and t >= m * 60:
                self.workers_at[m] = bot.workers.amount
        if self.left_at_s is None and t >= self.minutes * 60:
            self.left_at_s = round(t, 1)
            await bot.client.leave()


@dataclass
class GameReport:
    index: int
    ok: bool
    failures: list[str]
    values: dict[str, Any]
    run_dir: str

    def line(self) -> str:
        v = self.values
        workers = " ".join(f"{m:g}m {n}" for m, n in sorted(v["workers_at"].items()))
        acquires = " ".join(f"{b} {n}" for b, n in sorted(v["acquires"].items()))
        p95 = v["step_p95_ms"]
        spawned = " ".join(f"{u} {n}" for u, n in sorted(v.get("spawned", {}).items()))
        skipped = ", ".join(f"{m:g}m" for m in v.get("skipped_minutes", []))
        given = v.get("race") if v.get("race_requested") == RANDOM else None
        return (
            f"game {self.index}: {'PASS' if self.ok else 'FAIL'}"
            + (f" {self.failures}" if self.failures else "")
            + (f" | random: {given}" if given else "")
            + f" | {v['result']} at {v['game_s']} s | p95 {p95} ms | refused {v['refused']},"
            f" missing {v['echoes_missing']} | idle {v['worker_idle_s']} worker-s | blocked"
            f" {v['supply_blocked_s']} s | workers {workers or '-'} | acquires {acquires or '-'}"
            + (f" (skipped {skipped}: after the game)" if skipped else "")
            + (f" | spawned {spawned} (test help)" if spawned else "")
            + (f" | seed {v['seed']}" if v.get("seed") is not None else "")
        )


def values_of(summary: dict[str, Any], probe: Probe) -> dict[str, Any]:
    behaviors = summary.get("behaviors") or {}
    ledger = summary.get("ledger") or {}
    return {
        "race": summary.get("race"),
        "race_requested": summary.get("race_requested"),
        "result": summary.get("result"),
        "error": summary.get("error"),
        "game_s": summary.get("game_seconds"),
        "step_p95_ms": (summary.get("on_step_ms") or {}).get("p95"),
        "refused": ledger.get("refused", 0),
        "echoes_missing": ledger.get("echoes_missing", 0),
        "worker_idle_s": round(probe.idle_worker_s, 1),
        "max_idle_workers": probe.max_idle_workers,
        "supply_blocked_s": summary.get("supply_blocked_s", 0.0),
        "workers_at": dict(probe.workers_at),
        "acquires": {b: s.get("acquires", 0) for b, s in behaviors.items()},
        "releases": {b: s.get("releases", {}) for b, s in behaviors.items()},
        "spawned": dict(probe.spawned),  # test-only help (autotest.spawn)
        "spawn_seen": dict(probe.spawn_seen or {}),
        "spawn_problems": list(probe.spawn_problems),
    }


# No real game ends this early: SC2 ends one at once when a side has no building from the start,
# i.e. the map has no player slot or start location for someone (OldSunTempleLE_2v2, 2026-11-27:
# a 1v1 map with 4 spawns made into a 2v2; "Victory at 0.0 s" and only "too few leases").
EARLY_END_S = 30.0


def early_end(result: str, game_s: float) -> str:
    empty = {"Victory": "the opponents", "Defeat": "our side"}.get(result, "a side")
    return (
        f"the game ended at {game_s} s ({result}): {empty} had nothing on the map from the start;"
        " the map's player slots or start locations do not fit this mode (copilot maps make-team"
        " checks both)"
    )


def check(
    values: dict[str, Any], limits: AutotestConfig, realtime: bool, team: bool = False
) -> list[str]:
    """The thresholds this game missed (empty: it passed). `team` (2v2): nobody plays the
    army, so two Computers take the undefended base (2026-11-25, 4:35 against two Medium):
    the economy (idle workers, supply blocked, the worker curve) is not judged, only what the
    copilot does regardless (errors, on_step time, the ledger, its leases)."""
    out: list[str] = []
    if values["error"]:
        out.append(f"error: {values['error']}")
    game_s = values.get("game_s")
    if values.get("result") and game_s is not None and game_s < EARLY_END_S:
        # nothing else is worth judging in such a game (its leases, its workers)
        return [*out, early_end(values["result"], game_s)]
    p95 = values["step_p95_ms"]
    if realtime and (p95 is None or p95 >= limits.max_step_p95_ms):
        out.append(f"on_step p95 {p95} ms >= {limits.max_step_p95_ms}")
    if values["refused"] > limits.max_ledger_refused:
        out.append(f"ledger refused {values['refused']}")
    if values["echoes_missing"] > limits.max_echoes_missing:
        out.append(f"echoes missing {values['echoes_missing']}")
    if not team and values["worker_idle_s"] > limits.max_worker_idle_s:
        out.append(f"idle {values['worker_idle_s']} worker-s > {limits.max_worker_idle_s}")
    if not team and values["supply_blocked_s"] > limits.max_supply_blocked_s:
        out.append(f"supply blocked {values['supply_blocked_s']} s > {limits.max_supply_blocked_s}")
    for minute, want in sorted(limits.min_workers.items()) if not team else ():
        if minute > limits.minutes:
            continue  # after the game: skipped (skipped_minutes), not failed
        have = values["workers_at"].get(minute)
        if have is None:
            out.append(f"no worker count at {minute:g} min (game over at {values['game_s']} s)")
        elif have < want:
            out.append(f"{have} workers at {minute:g} min < {want}")
    for behavior, want in sorted(limits.min_acquires.items()):
        have = values["acquires"].get(behavior, 0)
        if have < want:
            out.append(f"{behavior} took {have} leases < {want}")
    out += [f"spawn: {p}" for p in values.get("spawn_problems", [])]
    for name, want in sorted(limits.spawn.items()):
        seen = values.get("spawn_seen", {}).get(name, 0)
        if seen < want:
            out.append(f"spawn {name}: {seen} of {want} in the game")
    return out


def new_folder() -> Path:
    """runs/autotest/<time>/ for one run (of one opponent or a list of them)."""
    from copilot import runner

    base = runner.RUNS_DIR / AUTOTEST_DIR / f"{datetime.now():%Y%m%d-%H%M%S}"
    folder, n = base, 1
    while True:  # two runs in the same second get -2, -3...
        try:
            folder.mkdir(parents=True, exist_ok=False)
            return folder
        except FileExistsError:
            n += 1
            folder = base.with_name(f"{base.name}-{n}")


def run_autotest(
    cfg: Config,
    games: int,
    realtime: bool,
    minutes: float | None = None,
    seed: int | None = None,
    folder: Path | None = None,
) -> list[GameReport]:
    """`games` games against cfg's opponent; their reports (each one printed and written to
    `folder`, a new runs/autotest/<time>/ when None)."""
    from copilot import runner
    from copilot.runner import write_json

    minutes = fit_minutes(cfg, minutes, realtime)  # Steven: no test longer than 3 min
    limits = race_limits(cfg, minutes)  # the race's autotest thresholds
    # random: each game's race (and thresholds) is known at its on_start; the time limit fits
    # the longest of the races' games
    random_race = cfg.game.race == RANDOM
    longest = max(
        race_limits(with_overrides(cfg, {"game": {"race": r}}), minutes).minutes
        for r in (RACE_NAMES if random_race else (cfg.game.race,))
    )
    cfg = cfg.for_race()
    first_seed = limits.seed if seed is None else seed
    if folder is None:
        folder = new_folder()
    else:
        folder.mkdir(parents=True, exist_ok=True)
    prefix = folder.relative_to(runner.RUNS_DIR).as_posix()
    g = cfg.game
    if random_race:  # coach.build: None (the matchup's, once the race is known) or "none"
        build = "none" if cfg.coach.build else "the matchup's"
    else:
        build = cfg.coach.build or "none"
    if g.mode != "1v1":
        from copilot.teams import describe

        vs = describe(g)
    else:
        vs = f"vs {g.opponent.race} {g.opponent.difficulty} ({g.opponent.ai_build})"
    title = (
        f"{g.race} {vs} on {g.map}, build {build}, "
        + ("each race's minutes" if random_race else f"{limits.minutes:g} min")
        + f", {'realtime' if realtime else 'fast (no realtime)'}"
        + (f", spawn {dict(limits.spawn)} (test help)" if limits.spawn and not random_race else "")
    )
    print(f"[autotest] {games} games: {title}", flush=True)
    reports: list[GameReport] = []
    for index in range(1, games + 1):
        probe = Probe(limits.minutes, sample_minutes(limits), minutes_override=minutes)
        probe.use_limits(limits)
        game_seed = first_seed + index - 1
        with wall_limit(cfg.limits.max_wall_s, f"autotest game {index}"):  # one game: one test
            outcome = runner.run_copilot_game(
                cfg,
                realtime=realtime,
                run_prefix=f"{prefix}/game{index}",
                scenario=probe,
                game_time_limit=int(longest * 60 + 60),
                print_summary=False,
                random_seed=game_seed,
            )
        played = probe.limits or limits  # random: the given race's, from on_start
        values = values_of(outcome.summary, probe)
        values["seed"] = game_seed
        values["skipped_minutes"] = sorted(m for m in played.min_workers if m > played.minutes)
        failures = check(values, played, realtime, team=cfg.game.mode != "1v1")
        report = GameReport(index, not failures, failures, values, str(outcome.run_dir))
        reports.append(report)
        print(f"[autotest] {report.line()}", flush=True)
        with (folder / "results.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(report), ensure_ascii=False, default=str) + "\n")
    passed = sum(r.ok for r in reports)
    lines = [f"autotest {folder.name}: {title}", *(r.line() for r in reports)]
    lines.append(f"{passed} of {len(reports)} games passed; thresholds: {limits.model_dump()}")
    (folder / "results.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    write_json(folder / "thresholds.json", {"realtime": realtime, **limits.model_dump()})
    print(f"[autotest] {passed} of {len(reports)} passed; {folder}", flush=True)
    return reports


def fit_minutes(cfg: Config, minutes: float | None, realtime: bool) -> float | None:
    """Realtime, a game takes its minutes plus limits.startup_s of wall time: more than
    limits.max_wall_s (Steven: no test longer than 3 min) cuts the minutes to fit, said once
    (2.3 min with the defaults; the worker checkpoints after it are skipped, not failed).
    Without realtime a 5-minute game takes about 36 s: nothing to cut."""
    cap, startup = cfg.limits.max_wall_s, cfg.limits.startup_s
    if not realtime or cap <= 0:
        return minutes
    races = RACE_NAMES if cfg.game.race == RANDOM else (cfg.game.race,)
    longest = max(
        race_limits(with_overrides(cfg, {"game": {"race": r}}), minutes).minutes for r in races
    )
    fits = max(0.5, math.floor((cap - startup) / 6.0) / 10.0)  # whole tenths of a minute
    if longest <= fits:
        return minutes
    print(
        f"[autotest] realtime: {longest:g} min would take over {cap:g} s of wall time; "
        f"playing {fits:g} min (limits.max_wall_s, Steven: no test longer than 3 min)",
        flush=True,
    )
    return fits


def total_line(results: list[tuple[str, list[GameReport]]]) -> str:
    """One line over a list of opponents: "5 of 6 games passed (vs zerg 2/2, vs ...)"."""
    games = [r for _, reports in results for r in reports]
    parts = ", ".join(f"vs {opp} {sum(r.ok for r in rs)}/{len(rs)}" for opp, rs in results)
    return f"total: {sum(r.ok for r in games)} of {len(games)} games passed ({parts})"
