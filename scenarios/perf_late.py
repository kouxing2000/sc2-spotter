"""perf_late: where on_step's time goes in a late game (Steven, 2026-12-14: "先做每帧耗时";
deviation 280). Terran on Simple96 (his game's map) against a VeryEasy Zerg, not realtime,
nobody plays; the copilot as in his game: every assist at its default, the coach on fastbc.

His game (runs/20261210-134803, fastbc vs Zerg Harder, 13:37): on_step p95 21.14 ms, over the
20 ms budget; auto_repair the costliest part from 11:00 on (up to 13.7 ms a step: damaged
battlecruisers out on the map, 7000 minerals in the bank), then the snapshot (about 4 ms).
This lays out such a game with debug in its first seconds, the same every time (SEED):

  home    a command center at the natural, SCVS idle SCVs at the two (idle_worker sends them
          mining), refineries on the geysers there, STRUCTURES (depots, production, turrets, a
          bunker) round the main, 5000 minerals and gas more (debug; his bank: without gas
          the game refuses a BC's repair, NotEnoughVespene)
  army    ARMY in the map's middle with ESCORTS idle SCVs; HOME_BCS battlecruisers by the main
  waves   every WAVE_EVERY_S from WAVE_AT_S a Zerg wave (WAVE) next to the army: the units
          fight on their own (our auto_join, kite... as in a game)
  damage  every DAMAGE_EVERY_S each battlecruiser (out and at home), one thor and one tank set
          to DAMAGE_LIFE when above it, and the natural's command center every CC_EVERY_S:
          auto_repair always has targets, some near home (miners pulled), some far (escorts
          only, and there are none once idle_worker took them home)

From MEASURE_FROM_S to RUN_S (game seconds): each step's time (Copilot.record_step_ms: the
snapshot, the copilot's step and the overlay, the summary's on_step_ms) and each part's
(Copilot.part_ms, the summary's step_parts_ms, a step at a time: the awaited requests of the
step before and this step's scenario hook included) -> `on_step_ms` (p50, p95, max) and `parts`
(mean, p95, max ms a step; the costliest first). `commands`: how many commands the ledger sent
the whole game, by behavior, and `digest`, the sha256 of each one (loop, unit, behavior,
command): SC2 without realtime plays the same seed the same way, so a change that makes no
decision differently keeps the digest (a speed-up's check). `--matchup profile`: also cProfile
over the snapshot and the copilot's step, the top functions in the run folder's profile.txt.

Verdict: PASS when the measured p95 is under the 20 ms budget (copilot/telemetry/summary.py).
A measurement (scenarios.INVESTIGATE): config/suites.yaml's investigate suite.
"""

from __future__ import annotations

import cProfile
import hashlib
import io
import pstats
from collections import Counter
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from copilot.telemetry.summary import ON_STEP_P95_BUDGET_MS, percentiles
from scenarios.common import LIFE, find_pathable, spawn
from scenarios.trials import run_scenario

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from copilot.bot import CopilotBot
    from copilot.runner import GameOutcome

U = UnitTypeId
SEED = 7
SCVS = 40  # idle at the two command centers (half each); 12 already mine
ESCORTS = 4  # idle with the army
HOME_BCS = 2
ARMY = (
    (U.BATTLECRUISER, 5),
    (U.THOR, 2),
    (U.SIEGETANK, 4),
    (U.MARINE, 12),
    (U.MARAUDER, 4),
    (U.MEDIVAC, 2),
    (U.VIKINGFIGHTER, 3),
    (U.HELLION, 4),
)  # 92 supply; with the SCVs and the home BCs about 160 of 166
STRUCTURES = (
    (U.SUPPLYDEPOT, 17),
    (U.BARRACKS, 3),
    (U.FACTORY, 2),
    (U.STARPORT, 3),
    (U.ENGINEERINGBAY, 1),
    (U.ARMORY, 1),
    (U.MISSILETURRET, 3),
    (U.BUNKER, 1),
)
WAVE = (
    (U.ZERGLING, 24),
    (U.ROACH, 8),
    (U.HYDRALISK, 6),
    (U.RAVAGER, 2),
    (U.MUTALISK, 4),
    (U.CORRUPTOR, 3),
)  # 60 supply, 47 units
WAVE_GAP = 7.0  # a wave: this far from the army, toward the enemy's start
WAVE_AT_S = 6.0
WAVE_EVERY_S = 30.0
DAMAGE_EVERY_S = 6.0
CC_EVERY_S = 30.0
DAMAGE_LIFE = 0.4
MEASURE_FROM_S = 8.0
RUN_S = 150.0
GAME_LIMIT_S = 200
PROFILE_TOP = 60
OVERRIDES: dict[str, Any] = {
    "game": {
        "race": "terran",
        "map": "Simple96",
        "opponent": {"race": "zerg", "difficulty": "VeryEasy"},
    },
    "coach": {"build": "fastbc"},
}


def footprint(center: Point2, size: int) -> list[tuple[int, int]]:
    """The grid cells a size x size building at `center` covers."""
    x0, y0 = round(center.x - size / 2), round(center.y - size / 2)
    return [(x0 + dx, y0 + dy) for dx in range(size) for dy in range(size)]


def building_spots(
    bot: CopilotBot, around: Point2, keep_clear: list[Point2], sizes: list[int]
) -> list[Point2]:
    """A spot for each size (2: a depot, 3: the rest), on the placement grid round `around`,
    nearest first, none on another's cells, none within 7 of a point in `keep_clear` (the
    command centers' mineral lines and the ramp)."""
    taken: set[tuple[int, int]] = set()
    grid = bot.game_info.placement_grid
    out: list[Point2] = []
    for size in sizes:
        shift = (size / 2) % 1  # a 3x3's middle is half a cell off the grid
        x0, y0 = round(around.x) + shift, round(around.y) + shift
        found = None
        for r in range(6, 30):
            ring = []
            for dx in range(-r, r + 1):
                for dy in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) == r:
                        ring.append(Point2((x0 + dx, y0 + dy)))
            ring.sort(key=lambda p: (p.distance_to(around), p.x, p.y))
            for p in ring:
                cells = footprint(p, size)
                halo = {(x + i, y + j) for x, y in cells for i in (-1, 0, 1) for j in (-1, 0, 1)}
                if taken & halo or any(p.distance_to(k) < 7 for k in keep_clear):
                    continue
                if all(
                    0 <= x < grid.width and 0 <= y < grid.height and grid[(x, y)] for x, y in cells
                ):
                    found = p
                    break
            if found is not None:
                break
        if found is None:
            continue
        taken.update(footprint(found, size))
        out.append(found)
    return out


class PerfLate:
    def __init__(self, profile: bool) -> None:
        self.finished = False
        self.profile = cProfile.Profile() if profile else None
        self.step_ms: list[float] = []
        self.part_steps: list[dict[str, float]] = []  # each measured step's parts (ms)
        self._parts_before: dict[str, float] = {}
        self.commands: list[str] = []  # each command the ledger sent, as text
        self.by_behavior: Counter[str] = Counter()
        self.next_wave = WAVE_AT_S
        self.next_damage = WAVE_AT_S
        self.next_cc = WAVE_AT_S
        self.waves = 0
        self.damaged = 0
        self.set_up = False
        self.most: dict[str, int] = {}  # the most units at once, by kind
        self.notes: list[str] = []
        self.army_at: Point2 | None = None
        self.natural: Point2 | None = None

    # ------------------------------------------------------------ hooks

    async def on_start(self, bot: CopilotBot) -> None:
        copilot = bot.copilot
        record = copilot.record_step_ms
        issue = copilot.ledger.issue

        def recording(ms: float, loop: int) -> None:
            self._step(bot, ms, copilot.part_ms)
            record(ms, loop)

        def issuing(*args: Any, **kwargs: Any) -> Any:
            sent = issue(*args, **kwargs)
            if sent is not None:
                behavior = kwargs.get("behavior", "")
                self.by_behavior[behavior] += 1
                self.commands.append(f"{sent.loop} {sent.tag} {behavior} {sent.command!r}")
            return sent

        copilot.record_step_ms = recording  # type: ignore[method-assign]
        copilot.ledger.issue = issuing  # type: ignore[method-assign]
        if self.profile is not None:
            self._profiled(copilot, "step")
            self._profiled(bot._builder, "take")
        bot.telemetry.emit("scenario_start", scenario="perf_late", seed=SEED)

    def _profiled(self, owner: object, name: str) -> None:
        call: Callable[..., Any] = getattr(owner, name)
        profile = self.profile
        assert profile is not None

        def profiled(*args: Any, **kwargs: Any) -> Any:
            profile.enable()
            try:
                return call(*args, **kwargs)
            finally:
                profile.disable()

        setattr(owner, name, profiled)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        now = bot.time
        if not self.set_up:
            await self._set_up(bot)
            self.set_up = True
            return
        if now >= RUN_S:
            self.finished = True
            await bot.client.leave()
            return
        if now >= self.next_wave and self.army_at is not None:
            self.next_wave += WAVE_EVERY_S
            enemy = bot.enemy_start_locations[0]
            at = find_pathable(bot, self.army_at.towards(enemy, WAVE_GAP))
            for type_id, count in WAVE:
                await spawn(bot, type_id, at, count, own=False)
            self.waves += 1
        if now >= self.next_damage:
            self.next_damage += DAMAGE_EVERY_S
            await self._damage(bot)
        if now >= self.next_cc and self.natural is not None:
            self.next_cc += CC_EVERY_S
            halls = [h for h in bot.townhalls if h.distance_to(self.natural) < 3]
            await self._hurt(bot, halls)
        if now >= MEASURE_FROM_S:
            counts = {
                "own": len(bot.all_own_units),
                "own_structures": len(bot.structures),
                "workers": len(bot.workers),
                "enemies": len(bot.enemy_units),
            }
            for kind, n in counts.items():
                self.most[kind] = max(self.most.get(kind, 0), n)

    async def _set_up(self, bot: CopilotBot) -> None:
        """Everything of the late game at once (debug), in the first step."""
        start = bot.start_location
        center = bot.game_info.map_center
        spots: list[Point2] = sorted(
            bot.expansion_locations_list, key=lambda p: p.distance_to(start)
        )
        natural = spots[1]
        self.natural = natural
        self.army_at = find_pathable(bot, center)
        await spawn(bot, U.COMMANDCENTER, natural)
        for hall in (start, natural):
            await spawn(bot, U.SCV, find_pathable(bot, hall.towards(center, 4)), SCVS // 2)
            for geyser in bot.vespene_geyser.closer_than(10, hall):
                await spawn(bot, U.REFINERY, geyser.position)
        minerals = [m.position for m in bot.mineral_field.closer_than(12, start)]
        clear = [start, natural, bot.main_base_ramp.top_center]
        if minerals:
            clear.append(Point2.center(minerals))
        sizes = [2 if t == U.SUPPLYDEPOT else 3 for t, n in STRUCTURES for _ in range(n)]
        sizes.sort()  # the depots first, nearest the main
        types = sorted(
            (t for t, n in STRUCTURES for _ in range(n)), key=lambda t: t != U.SUPPLYDEPOT
        )
        placed = building_spots(bot, start, clear, sizes)
        for type_id, at in zip(types, placed, strict=False):
            await spawn(bot, type_id, at)
        if len(placed) < len(types):
            self.notes.append(f"placed {len(placed)} of {len(types)} structures")
        for type_id, count in ARMY:
            await spawn(bot, type_id, self.army_at, count)
        await spawn(bot, U.SCV, self.army_at, ESCORTS)
        await spawn(bot, U.BATTLECRUISER, start.towards(center, 8), HOME_BCS)
        await bot.client.debug_all_resources()

    async def _damage(self, bot: CopilotBot) -> None:
        """Each battlecruiser, one thor and one tank to DAMAGE_LIFE (when above it)."""
        targets = list(bot.units(U.BATTLECRUISER))
        for type_id in (U.THOR, U.SIEGETANK, U.SIEGETANKSIEGED):
            targets += list(bot.units(type_id))[:1]
        await self._hurt(bot, targets)

    async def _hurt(self, bot: CopilotBot, units: list[Any]) -> None:
        for u in units:
            if u.health_percentage > DAMAGE_LIFE + 0.05:
                await bot.client.debug_set_unit_value([u.tag], LIFE, u.health_max * DAMAGE_LIFE)
                self.damaged += 1

    # ------------------------------------------------------------ the measurement

    def _step(self, bot: CopilotBot, ms: float, part_ms: Mapping[str, float]) -> None:
        before, self._parts_before = self._parts_before, dict(part_ms)
        if bot.time < MEASURE_FROM_S:
            return
        self.step_ms.append(ms)
        self.part_steps.append(
            {k: v - before.get(k, 0.0) for k, v in part_ms.items() if v != before.get(k, 0.0)}
        )

    def parts(self) -> list[dict[str, Any]]:
        """Each part's mean, p95 and max ms a step over the measured steps, the costliest
        first; a step the part took no time in counts as 0. `slow`: its mean over the slowest
        steps (on_step at its p95 or more): what makes the p95."""
        n = len(self.part_steps)
        names = {k for step in self.part_steps for k in step}
        line = percentiles(self.step_ms).get("p95", 0.0)
        slow = [p for p, ms in zip(self.part_steps, self.step_ms, strict=True) if ms >= line]
        rows = []
        for name in names:
            values = [step.get(name, 0.0) for step in self.part_steps]
            p = percentiles(values)
            rows.append(
                {
                    "part": name,
                    "mean": round(sum(values) / n, 3),
                    "p95": p["p95"],
                    "max": p["max"],
                    "slow": round(sum(s.get(name, 0.0) for s in slow) / max(1, len(slow)), 3),
                }
            )
        return sorted(rows, key=lambda r: -r["mean"])

    def digest(self) -> str:
        text = "\n".join(self.commands)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]

    def report(self, error: str | None) -> dict[str, Any]:
        step = percentiles(self.step_ms)
        p95 = step.get("p95")
        over = p95 is None or p95 >= ON_STEP_P95_BUDGET_MS
        verdict = f"FAIL: p95 {p95} ms, the budget {ON_STEP_P95_BUDGET_MS}" if over else "PASS"
        if not self.step_ms:
            verdict = "FAIL: no step measured"
        return {
            "scenario": "perf_late",
            "verdict": verdict,
            "seed": SEED,
            "measured_s": [MEASURE_FROM_S, RUN_S],
            "on_step_ms": step,
            "parts": self.parts(),
            "commands": {"sent": len(self.commands), "by_behavior": dict(self.by_behavior)},
            "digest": self.digest(),
            "waves": self.waves,
            "damaged": self.damaged,
            "most": self.most,
            "notes": self.notes,
        }

    def write_profile(self, outcome: GameOutcome) -> None:
        """run_scenario's `after` (`--matchup profile`): profile.txt, the functions by their own
        time, then by their time with what they call; profile.prof, the raw stats (pstats)."""
        if self.profile is None:
            return
        out = io.StringIO()
        for order in ("tottime", "cumulative"):
            stats = pstats.Stats(self.profile, stream=out)
            stats.sort_stats(order).print_stats(PROFILE_TOP)
        (outcome.run_dir / "profile.txt").write_text(out.getvalue(), encoding="utf-8")
        self.profile.dump_stats(str(outcome.run_dir / "profile.prof"))


def show(results: dict[str, Any]) -> list[str]:
    rows = [f"on_step_ms: {results.get('on_step_ms')}"]
    rows.append("parts (ms a step: mean, p95, max; mean in the slowest 5% of steps):")
    for r in results.get("parts", [])[:20]:
        numbers = "".join(f" {r[k]:>7.3f}" for k in ("mean", "p95", "max", "slow"))
        rows.append(f"  {r['part']:<24}{numbers}")
    rows.append(f"commands: {results.get('commands')}")
    rows.append(f"digest: {results.get('digest')}")
    for key in ("waves", "damaged", "most", "notes"):
        rows.append(f"{key}: {results.get(key)}")
    return rows


def run(cfg: Config, *, matchup: str | None = None, **_: object) -> int:
    rig = PerfLate(profile=matchup == "profile")
    return run_scenario(
        cfg,
        "perf_late",
        rig,
        GAME_LIMIT_S,
        OVERRIDES,
        after=rig.write_profile,
        seed=SEED,
        show=show,
    )
