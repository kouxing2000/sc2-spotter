"""kite: does stutter-stepping help? (Steven, 2026-11-23; copilot/micro/behaviors/kite.py)

One game, unattended, not realtime, near the map center. Each trial spawns our units (they stay
idle: no human, so with kite off they stand and shoot, as an idle army does) and, after
SETTLE_S, the enemy GAP away, attack-moving at our units (re-sent every RETARGET_LOOPS: the
opponent's units, under debug_control_enemy). A trial ends when one side is gone (then
RESOLVE_S) or after TIMEOUT_S; what is left is removed. With --compare the trials alternate
kite on, off, on, off... per matchup (`--matchup NAME`, default all of them):

  stalkers_lings      4 stalkers vs 8 zerglings      melee, as fast as us: kite
  marines_zealots     6 marines vs 3 zealots         melee, as fast (no charge): kite
  hellions_lings      2 hellions vs 6 zerglings      melee, slower than hellions: kite
  stalkers_stalkers   4 stalkers vs 8 stalkers       same range, outnumbered: no kite at all

Per trial: our units lost, enemy units killed, damage dealt and taken (health + shields), the
kite leases. Per matchup: the means with kite on and off. Verdict: FAIL when a trial did not
finish, when kite leased a unit in stalkers_stalkers (it must leave that alone), or when kite on
lost clearly more units than off (MAX_WORSE); otherwise PASS, with "helped" per matchup.
Several matchups x trials fit the 3-minute limit for one test (limits.max_wall_s).

In the arena (scenarios/arena.py): no bases, no macro, only the copilot's micro.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, with_overrides
from copilot.runner import run_copilot_game, write_json
from scenarios.arena import arena
from scenarios.common import find_pathable, player, spawn_spot

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

BEHAVIOR = "kite"
MATCHUPS: dict[str, tuple[UnitTypeId, int, UnitTypeId, int]] = {
    "stalkers_lings": (UnitTypeId.STALKER, 4, UnitTypeId.ZERGLING, 8),
    "marines_zealots": (UnitTypeId.MARINE, 6, UnitTypeId.ZEALOT, 3),
    "hellions_lings": (UnitTypeId.HELLION, 2, UnitTypeId.ZERGLING, 6),
    "stalkers_stalkers": (UnitTypeId.STALKER, 4, UnitTypeId.STALKER, 8),
}
NOT_KITED = {"stalkers_stalkers"}  # out-ranged or the same range: kite must stay out
GAP = 9.0
SETTLE_S = 1.5
TIMEOUT_S = 30.0
RESOLVE_S = 1.5
CLEANUP_S = 1.5
RETARGET_LOOPS = 8
STRAY_RADIUS = 25.0  # the computer's units this close to the arena are removed before a trial
MAX_WORSE = 1.0  # units: kite on losing more than this many more, on average, is worse


@dataclass
class Trial:
    index: int
    matchup: str
    kite_on: bool
    ours: list[int] = field(default_factory=list)
    theirs: list[int] = field(default_factory=list)
    own_lost: int | None = None
    enemy_lost: int | None = None
    damage_dealt: float = 0.0
    damage_taken: float = 0.0
    leases: int = 0
    timed_out: bool = False
    fight_s: float = 0.0


def hit_points(u: Unit) -> float:
    return float(u.health + u.shield)


class KiteScenario:
    def __init__(self, plan: list[tuple[str, bool]]) -> None:
        self.plan = plan
        self.trials: list[Trial] = []
        self.phase = "setup"
        self.since = 0.0
        self.resolving_since: float | None = None
        self.center = Point2((0, 0))
        self.enemy_spot = Point2((0, 0))
        self.finished = False
        self.known: set[int] = set()
        self.start_hp: dict[int, float] = {}
        self.last_hp: dict[int, float] = {}
        self._leases_before = 0
        self._last_retarget = -RETARGET_LOOPS

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_control_enemy()
        self.center = find_pathable(bot, bot.game_info.map_center)
        self.enemy_spot = spawn_spot(bot, self.center, GAP)
        bot.telemetry.emit("scenario_start", scenario="kite", plan=self.plan)

    def _mine(self, bot: CopilotBot, trial: Trial) -> list[Unit]:
        tags = set(trial.ours)
        return [u for u in bot.units if u.tag in tags]

    def _theirs(self, bot: CopilotBot, trial: Trial) -> list[Unit]:
        tags = set(trial.theirs)
        return [u for u in bot.enemy_units if u.tag in tags]

    def _track_hp(self, units: list[Unit]) -> None:
        for u in units:
            self.start_hp.setdefault(u.tag, float(u.health_max + u.shield_max))
            self.last_hp[u.tag] = hit_points(u)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "setup":
            await self._clear_strays(bot)
            matchup, on = self.plan[len(self.trials)]
            trial = Trial(len(self.trials), matchup, on)
            self.trials.append(trial)
            bot.copilot.queue_switch(BEHAVIOR, on)
            ours, n, _, _ = MATCHUPS[matchup]
            self.known = {u.tag for u in bot.all_units}
            await bot.client.debug_create_unit([(ours, n, self.center, player(bot.player_id))])
            print(
                f"[kite] trial {trial.index + 1}/{len(self.plan)}: {matchup}, kite "
                f"{'ON' if on else 'off'}",
                flush=True,
            )
            self.phase, self.since = "settle", t
            return
        trial = self.trials[-1]
        ours_type, _, theirs_type, m = MATCHUPS[trial.matchup]
        if self.phase == "settle":
            await self._clear_strays(bot)
            if not trial.ours:
                trial.ours = sorted(u.tag for u in bot.units(ours_type) if u.tag not in self.known)
            if t - self.since >= SETTLE_S and trial.ours:
                self.known = {u.tag for u in bot.all_units}
                enemy = player(3 - bot.player_id)
                await bot.client.debug_create_unit([(theirs_type, m, self.enemy_spot, enemy)])
                self._leases_before = bot.copilot.stats.acquires[BEHAVIOR]
                self.resolving_since = None
                self.phase, self.since = "fight", t
            return
        if self.phase == "fight":
            if not trial.theirs:
                trial.theirs = sorted(
                    u.tag for u in bot.enemy_units(theirs_type) if u.tag not in self.known
                )
            if trial.theirs:  # (not before the trial's own have appeared: they would go too)
                await self._clear_strays(bot, keep=frozenset(trial.theirs))
            mine, theirs = self._mine(bot, trial), self._theirs(bot, trial)
            self._track_hp(mine + theirs)
            loop = bot.state.game_loop
            if theirs and mine and loop - self._last_retarget >= RETARGET_LOOPS:
                target = Point2.center([u.position for u in mine])
                for e in theirs:
                    e.attack(target)  # the opponent's units, under debug_control_enemy
                self._last_retarget = loop
            over = bool(trial.theirs) and (not theirs or not mine)
            if over and self.resolving_since is None:
                self.resolving_since = t
            timed_out = t - self.since > TIMEOUT_S
            resolved = self.resolving_since is not None and t - self.resolving_since >= RESOLVE_S
            if timed_out or resolved:
                await self._finish(bot, trial, timed_out)
            return
        if self.phase == "cleanup" and t - self.since >= CLEANUP_S:
            if len(self.trials) < len(self.plan):
                self.phase = "setup"
            else:
                self.finished = True
                bot.copilot.queue_switch(BEHAVIOR, True)
                await bot.client.leave()

    async def _clear_strays(self, bot: CopilotBot, keep: frozenset[int] = frozenset()) -> None:
        """The computer's own units near the arena (a VeryEasy Zerg's zerglings wandered in:
        kite then rightly kited them in a stalkers_stalkers trial, 2026-11-24). Before each
        trial, and during it too, all but the trial's own enemies (`keep`): its roaches came in
        at 7.5 minutes, in the middle of a stalkers_stalkers trial (2026-11-24, later)."""
        strays = {
            u.tag
            for u in bot.enemy_units
            if u.tag not in keep and u.distance_to(self.center) < STRAY_RADIUS
        }
        if strays:
            await bot.client.debug_kill_unit(strays)

    async def _finish(self, bot: CopilotBot, trial: Trial, timed_out: bool) -> None:
        mine, theirs = self._mine(bot, trial), self._theirs(bot, trial)
        alive = {u.tag for u in mine + theirs}
        trial.own_lost = len(trial.ours) - len(mine)
        trial.enemy_lost = len(trial.theirs) - len(theirs)

        def lost(tags: list[int]) -> float:
            return sum(
                self.start_hp.get(t, 0.0) - (self.last_hp.get(t, 0.0) if t in alive else 0.0)
                for t in tags
            )

        trial.damage_dealt = round(lost(trial.theirs), 1)
        trial.damage_taken = round(lost(trial.ours), 1)
        trial.leases = bot.copilot.stats.acquires[BEHAVIOR] - self._leases_before
        trial.timed_out = timed_out
        trial.fight_s = round(bot.time - self.since, 1)
        bot.telemetry.emit("kite_trial", **asdict(trial))
        print(
            f"[kite]   lost {trial.own_lost}/{len(trial.ours)}, killed "
            f"{trial.enemy_lost}/{len(trial.theirs)}, dealt {trial.damage_dealt:g}, taken "
            f"{trial.damage_taken:g}, kite leases {trial.leases}, {trial.fight_s:g} s"
            + (", TIMED OUT" if timed_out else ""),
            flush=True,
        )
        if alive:
            await bot.client.debug_kill_unit(alive)
        self.phase, self.since = "cleanup", bot.time

    def results(self) -> dict[str, Any]:
        done = [t for t in self.trials if t.own_lost is not None]
        per: dict[str, dict[str, Any]] = {}
        problems = []
        for name in dict.fromkeys(m for m, _ in self.plan):
            rows = {
                on: [t for t in done if t.matchup == name and t.kite_on == on]
                for on in (True, False)
            }

            def avg(trials: list[Trial], key: str) -> float | None:
                values = [float(getattr(t, key)) for t in trials]
                return round(sum(values) / len(values), 2) if values else None

            row: dict[str, Any] = {}
            for key in ("own_lost", "enemy_lost", "damage_dealt", "damage_taken", "fight_s"):
                row[key] = {"on": avg(rows[True], key), "off": avg(rows[False], key)}
            row["kite_leases_on"] = sum(t.leases for t in rows[True])
            on_lost, off_lost = row["own_lost"]["on"], row["own_lost"]["off"]
            if on_lost is not None and off_lost is not None:
                better = (on_lost, row["damage_taken"]["on"] or 0.0) < (
                    off_lost,
                    row["damage_taken"]["off"] or 0.0,
                )
                row["helped"] = better
                if name not in NOT_KITED and on_lost > off_lost + MAX_WORSE:
                    problems.append(f"{name}: kite on lost {on_lost} vs {off_lost} off")
            if name in NOT_KITED and row["kite_leases_on"]:
                problems.append(f"{name}: kite leased {row['kite_leases_on']} units")
            if name not in NOT_KITED and rows[True] and not row["kite_leases_on"]:
                # kite never moved: on and off would come out alike, and the comparison passed
                # with kite broken (test audit, 2026-11-25)
                problems.append(f"{name}: kite on, but it never leased a unit")
            per[name] = row
        if len(done) != len(self.plan):
            problems.append(f"{len(done)} of {len(self.plan)} trials finished")
        if any(t.timed_out for t in done):
            problems.append("a trial timed out")
        return {
            "scenario": "kite",
            "verdict": "PASS" if not problems else "FAIL: " + "; ".join(problems),
            "matchups": per,
            "trials": [asdict(t) for t in self.trials],
        }


def run(
    cfg: Config,
    *,
    compare: bool = False,
    trials: int = 1,
    matchup: str | None = None,
    **_: object,
) -> int:
    names = list(MATCHUPS) if matchup in (None, "all") else [matchup]
    unknown = [n for n in names if n not in MATCHUPS]
    if unknown:
        print(f"[kite] unknown matchup {unknown}; there are: {', '.join(MATCHUPS)}, all")
        return 2
    plan = [
        (name, on)
        for name in names
        for _ in range(trials)
        for on in ((True, False) if compare else (True,))
    ]
    off = {"mode": "off"}
    cfg = with_overrides(
        cfg,
        {
            "game": {"opponent": {"race": "zerg", "difficulty": "VeryEasy"}},
            # no SCVs walking in to "repair" the (mechanical) stalkers, nothing but the fight
            "macro": {k: off for k in ("auto_repair", "auto_supply", "auto_worker", "idle_worker")},
        },
    )
    scenario = KiteScenario(plan)
    per_trial = SETTLE_S + TIMEOUT_S + RESOLVE_S + CLEANUP_S + 2
    outcome = run_copilot_game(
        cfg,
        realtime=False,
        run_prefix="scenario-kite",
        scenario=arena(scenario),
        game_time_limit=int(30 + per_trial * len(plan)),
    )
    results = scenario.results()
    results["game_error"] = outcome.error
    write_json(outcome.run_dir / "scenario.json", results)
    print("\n[kite] per matchup (kite on / off; means per trial)")
    for name, row in results["matchups"].items():
        cells = ", ".join(
            f"{key} {row[key]['on']}/{row[key]['off']}"
            for key in ("own_lost", "enemy_lost", "damage_dealt", "damage_taken", "fight_s")
        )
        print(
            f"  {name:18} {cells}, kite leases {row['kite_leases_on']}, helped {row.get('helped')}"
        )
    print(f"[kite] result: {results['verdict']}")
    print(f"  details: {outcome.run_dir / 'scenario.json'}", flush=True)
    if outcome.error:
        return 1
    return 0 if results["verdict"] == "PASS" else 1
