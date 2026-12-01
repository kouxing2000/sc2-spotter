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
finish, when kite leased a unit in stalkers_stalkers (it must leave that alone; a trial one of
the computer's own units strayed into does not count: kite rightly kites a drone), or when kite on
lost clearly more units than off (MAX_WORSE); otherwise PASS, with "helped" per matchup.
Several matchups x trials fit the 3-minute limit for one test (limits.max_wall_s).

In the arena (scenarios/arena.py): no bases, no macro, only the copilot's micro.

A spec of scenarios/trials.py's rig (the code audit's second batch, 2026-11-27), each step as
its own loop ran it (gap_style "next", auto_group on, no fixed seed); a trial's kind is its
matchup. Value rows, per matchup: units lost, damage taken, on and off.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.common import acquires, player, spawn_spot
from scenarios.trials import Plan, Spec, Trial, TrialRig, run_trials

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
NUMBERS = ("own_lost", "enemy_lost", "damage_dealt", "damage_taken", "fight_s")


@dataclass
class KiteTrial(Trial):
    ours: list[int] = field(default_factory=list)
    theirs: list[int] = field(default_factory=list)
    own_lost: int | None = None
    enemy_lost: int | None = None
    damage_dealt: float = 0.0
    damage_taken: float = 0.0
    leases: int = 0  # kite's leases from the enemy's spawn
    strays: list[str] = field(default_factory=list)  # the computer's units removed meanwhile
    timed_out: bool = False
    fight_s: float = 0.0

    @property
    def matchup(self) -> str:
        return self.kind

    @property
    def kite_on(self) -> bool:
        return self.on


def hit_points(u: Unit) -> float:
    return float(u.health + u.shield)


def kite_plan(names: list[str], trials: int, compare: bool) -> Plan:
    """Per matchup, `trials` of on (and off with --compare), one after the other."""
    sides = (True, False) if compare else (True,)
    return [(on, name) for name in names for _ in range(trials) for on in sides]


class KiteSpec(Spec):
    """The kite trials (the module docstring) as a spec of scenarios/trials.py: a trial's kind is
    its matchup; the setup spawns ours, the settle waits SETTLE_S, the run is the fight."""

    name = "kite"
    behavior = BEHAVIOR
    race = None  # the configured one
    trial_type = KiteTrial
    settle_s = 0.0  # ready(): SETTLE_S and ours there
    cleanup_s = CLEANUP_S
    switch_at = "setup"
    gap_style = "next"
    group_off = False
    seed = None

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.resolving_since: float | None = None
        self.enemy_spot = Point2((0, 0))
        self.known: set[int] = set()
        self.start_hp: dict[int, float] = {}
        self.last_hp: dict[int, float] = {}
        self._leases_before = 0
        self._last_retarget = -RETARGET_LOOPS
        self.over = False
        self.timed_out = False

    def game_limit_s(self) -> int:
        per_trial = SETTLE_S + TIMEOUT_S + RESOLVE_S + CLEANUP_S + 2
        return int(30 + per_trial * len(self.plan))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        assert rig.center is not None
        self.enemy_spot = spawn_spot(bot, rig.center, GAP)

    def _mine(self, bot: CopilotBot, trial: KiteTrial) -> list[Unit]:
        tags = set(trial.ours)
        return [u for u in bot.units if u.tag in tags]

    def _theirs(self, bot: CopilotBot, trial: KiteTrial) -> list[Unit]:
        tags = set(trial.theirs)
        return [u for u in bot.enemy_units if u.tag in tags]

    def _track_hp(self, units: list[Unit]) -> None:
        for u in units:
            self.start_hp.setdefault(u.tag, float(u.health_max + u.shield_max))
            self.last_hp[u.tag] = hit_points(u)

    async def _clear_strays(
        self, rig: TrialRig, bot: CopilotBot, keep: frozenset[int] = frozenset()
    ) -> list[str]:
        """The computer's own units near the arena (a VeryEasy Zerg's zerglings wandered in:
        kite then rightly kited them in a stalkers_stalkers trial, 2026-11-24). Before each
        trial, and during it too, all but the trial's own enemies (`keep`): its roaches came in
        at 7.5 minutes, in the middle of a stalkers_stalkers trial (2026-11-24, later).

        Seen only once in our units' sight (10 for stalkers): kite can see one in the same
        step as this (the nightly of 2026-12-01: a drone, 2 steps into a stalkers_stalkers
        trial). The removed ones' types, for the trial's `strays`."""
        assert rig.center is not None
        center = rig.center
        strays = [
            u for u in bot.enemy_units if u.tag not in keep and u.distance_to(center) < STRAY_RADIUS
        ]
        if strays:
            await bot.client.debug_kill_unit({u.tag for u in strays})
        return [u.type_id.name for u in strays]

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        await self._clear_strays(rig, bot)
        ours, n, _, _ = MATCHUPS[trial.kind]
        self.known = {u.tag for u in bot.all_units}
        self.over = self.timed_out = False
        await bot.client.debug_create_unit([(ours, n, rig.center, player(bot.player_id))])

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, KiteTrial)
        return t - rig.since >= SETTLE_S and bool(trial.ours)

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        _, _, theirs_type, m = MATCHUPS[trial.kind]
        self.known = {u.tag for u in bot.all_units}
        enemy = player(3 - bot.player_id)
        await bot.client.debug_create_unit([(theirs_type, m, self.enemy_spot, enemy)])
        self._leases_before = acquires(bot, BEHAVIOR)
        self.resolving_since = None

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, KiteTrial)
        ours_type, _, theirs_type, _ = MATCHUPS[trial.kind]
        if t < 0:  # the settle
            await self._clear_strays(rig, bot)
            if not trial.ours:
                trial.ours = sorted(u.tag for u in bot.units(ours_type) if u.tag not in self.known)
            return
        now = bot.time
        if not trial.theirs:
            trial.theirs = sorted(
                u.tag for u in bot.enemy_units(theirs_type) if u.tag not in self.known
            )
        # also before the trial's own have appeared: once they have, the line above has them
        trial.strays += await self._clear_strays(rig, bot, keep=frozenset(trial.theirs))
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
            self.resolving_since = now
        self.timed_out = t > TIMEOUT_S
        resolved = self.resolving_since is not None and now - self.resolving_since >= RESOLVE_S
        self.over = self.timed_out or resolved

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.over

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, KiteTrial)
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
        trial.leases = acquires(bot, BEHAVIOR) - self._leases_before
        trial.timed_out = self.timed_out
        trial.fight_s = round(bot.time - rig.since, 1)
        print(
            f"[kite]   lost {trial.own_lost}/{len(trial.ours)}, killed "
            f"{trial.enemy_lost}/{len(trial.theirs)}, dealt {trial.damage_dealt:g}, taken "
            f"{trial.damage_taken:g}, kite leases {trial.leases}, {trial.fight_s:g} s"
            + (", TIMED OUT" if trial.timed_out else ""),
            flush=True,
        )
        return {key: float(getattr(trial, key)) for key in NUMBERS}

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, KiteTrial)
        alive = {u.tag for u in self._mine(bot, trial) + self._theirs(bot, trial)}
        if alive:
            await bot.client.debug_kill_unit(alive)

    # ------------------------------------------------------------ the verdict

    def matchups(self, trials: list[Trial]) -> tuple[dict[str, dict[str, Any]], list[str]]:
        """Per matchup the means on and off, and the problems (also without a game: tests)."""
        done = [t for t in trials if isinstance(t, KiteTrial) and t.own_lost is not None]
        per: dict[str, dict[str, Any]] = {}
        problems = []
        for name in dict.fromkeys(kind for _, kind in self.plan):
            rows = {on: [t for t in done if t.kind == name and t.on == on] for on in (True, False)}

            def avg(trials: list[KiteTrial], key: str) -> float | None:
                values = [float(getattr(t, key)) for t in trials]
                return round(sum(values) / len(values), 2) if values else None

            row: dict[str, Any] = {}
            for key in NUMBERS:
                row[key] = {"on": avg(rows[True], key), "off": avg(rows[False], key)}
            row["kite_leases_on"] = sum(t.leases for t in rows[True])
            # of them in a trial a stray came into: they may be the stray's (kite rightly kites
            # a drone; 10 of 40 trials had one in the rerun of 2026-12-01, most of them late)
            row["kite_leases_strays"] = sum(t.leases for t in rows[True] if t.strays)
            on_lost, off_lost = row["own_lost"]["on"], row["own_lost"]["off"]
            if on_lost is not None and off_lost is not None:
                better = (on_lost, row["damage_taken"]["on"] or 0.0) < (
                    off_lost,
                    row["damage_taken"]["off"] or 0.0,
                )
                row["helped"] = better
                if name not in NOT_KITED and on_lost > off_lost + MAX_WORSE:
                    problems.append(f"{name}: kite on lost {on_lost} vs {off_lost} off")
            leased_alone = row["kite_leases_on"] - row["kite_leases_strays"]
            if name in NOT_KITED and leased_alone:
                problems.append(f"{name}: kite leased {leased_alone} units")
            if name not in NOT_KITED and rows[True] and not row["kite_leases_on"]:
                # kite never moved: on and off would come out alike, and the comparison passed
                # with kite broken (test audit, 2026-11-25)
                problems.append(f"{name}: kite on, but it never leased a unit")
            per[name] = row
        if len(done) != len(self.plan):
            problems.append(f"{len(done)} of {len(self.plan)} trials finished")
        if any(t.timed_out for t in done):
            problems.append("a trial timed out")
        return per, problems

    def verdict(self, rig: TrialRig) -> list[str]:
        return self.matchups(rig.trials)[1]

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {"matchups": self.matchups(rig.trials)[0]}

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        rows = []
        for name in dict.fromkeys(kind for _, kind in self.plan):
            label = f"kite {name}"
            rows.append(rig.row("units lost", "own_lost", "lower", name, label))
            rows.append(rig.row("damage taken", "damage_taken", "lower", name, label))
        return rows


def spec(
    cfg: Config,
    *,
    compare: bool = False,
    trials: int = 1,
    matchup: str | None = None,
    **_: object,
) -> KiteSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    names = list(MATCHUPS) if matchup in (None, "all") else [matchup]
    unknown = [n for n in names if n not in MATCHUPS]
    if unknown:
        raise ValueError(f"[kite] unknown matchup {unknown}; there are: {', '.join(MATCHUPS)}, all")
    played = KiteSpec(kite_plan(names, trials, compare))
    off = {"mode": "off"}
    # no SCVs walking in to "repair" the (mechanical) stalkers, nothing but the fight
    played.overrides = {
        "macro": {k: off for k in ("auto_repair", "auto_supply", "auto_worker", "idle_worker")}
    }
    return played


def run(
    cfg: Config,
    *,
    compare: bool = False,
    trials: int = 1,
    matchup: str | None = None,
    **_: object,
) -> int:
    try:
        played = spec(cfg, compare=compare, trials=trials, matchup=matchup)
    except ValueError as e:
        print(e, flush=True)
        return 2
    return run_trials(cfg, played)
