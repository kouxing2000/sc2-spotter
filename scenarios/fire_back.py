"""fire_back: a hurt unit fires on the way back (Steven, 2026-12-14: "让残血撤退的机枪兵边退边打";
copilot/micro/behaviors/low_hp_retreat.py `fire_back`, deviation 290).

One game, unattended, not realtime, in the arena. Each trial spawns our marines at the map's
middle and sets their life to the matchup's share of the maximum (debug; full: left alone);
once that reads back, the enemy spawns GAP away and attack-moves at the marines (re-sent every
RETARGET_LOOPS: the opponent's units, under debug_control_enemy). The fight is watched FIGHT_S
at most, or until one side is gone (then RESOLVE_S); what is left is removed. Matchups (a
trial's kind), fire_back on and off (off: the run alone, as before) unless said:

  hurt      6 marines at 0.30 vs 2 roaches: all under low_hp_retreat (hp_threshold 0.35) from
            the start, above run_below: on they fire on the way back, off they only run
  hurt_mm   6 marines at 0.30 vs 3 marines (the same range: whatever they shoot can shoot back)
  close     7 marines vs 3 roaches, full life (kite_amove's fight, one marine more: 6 lose it
            nearly always): the marines that get hurt fire back or not; does the change lose
            the fight?
  win       10 marines vs 2 roaches, full life: a clear win, hurt marines still saved?
  drop      4 marines at 0.30 vs 1 roach, on only: the first marine to fire on the way back is
            set to DROP_LIFE (debug) right after its shot, below run_below: from then on it must
            only run (its lease goes on, no shot); killed before that (a roach's hit kills a
            marine at 0.30), the next marine to fire
  run       6 marines at 0.10 vs 2 roaches, on only: below run_below, not one shot
  hurt18    6 marines at 0.18 vs 2 roaches, and lings18 vs 4 zerglings: the run_below
            measurement, not in the default plan (with run_below 0.15, on they fire at 0.18:
            does a shot at that life cost marines? 2026-12-14: no, docs/progress.md)
  hurt10    the same at 0.10, and lings10: with run_below 0 (a config file), on fire at that
            life and off only run (as below 0.15 by default); Steven 2026-12-14 ("drop it, try the
            small change"): should a unit below run_below fire on the way back too? Not in the plan

The plan: `--trials` rounds (default 1) of hurt, hurt_mm, close and win on and off, then drop
and run once; `--matchup a,b` plays only those. The rig sets on and off by swapping
low_hp_retreat's config for the trial (its switch stays on) and puts it back at the end.

Every low_hp_retreat command the ledger sends is noted with the unit's life then. Per trial:
marines lost, enemies killed, damage dealt and taken (health + shields), the fight's length
(the last death, or FIGHT_S), the shots on the way back (low_hp_retreat's attacks) and those
sent below run_below; the marines that went below hp_threshold and of those the ones alive at
the end (hurt saved).

Verdict: FAIL when a trial did not finish; when a shot went out below run_below (any trial);
when hurt on fired no shot; when run fired one; when drop's marine was not dropped, fired after
the drop, or was not under low_hp_retreat's lease after it; otherwise PASS. Who won is reported
(value rows: marines lost, damage dealt), not judged: one trial a side is a coin toss.

unseen_fire is off for the whole game (the debug hurt reads to it as fire from out of sight:
scenarios/lowhp.py); kite and auto_join play as configured, as in a game.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config, LowHpRetreatConfig
from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE
from scenarios.common import LIFE, acquires, player, spawn_spot
from scenarios.trials import ArenaSetup, Plan, Spec, Trial, TrialRig, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

BEHAVIOR = "low_hp_retreat"
ISOLATE = "unseen_fire"
MATCHUPS: dict[str, tuple[UnitTypeId, int, float, UnitTypeId, int]] = {
    # matchup -> (ours, how many, their life share, theirs, how many)
    "hurt": (UnitTypeId.MARINE, 6, 0.30, UnitTypeId.ROACH, 2),
    "hurt_mm": (UnitTypeId.MARINE, 6, 0.30, UnitTypeId.MARINE, 3),
    "close": (UnitTypeId.MARINE, 7, 1.0, UnitTypeId.ROACH, 3),
    "win": (UnitTypeId.MARINE, 10, 1.0, UnitTypeId.ROACH, 2),
    "drop": (UnitTypeId.MARINE, 4, 0.30, UnitTypeId.ROACH, 1),
    "run": (UnitTypeId.MARINE, 6, 0.10, UnitTypeId.ROACH, 2),
    "hurt18": (UnitTypeId.MARINE, 6, 0.18, UnitTypeId.ROACH, 2),
    "lings18": (UnitTypeId.MARINE, 6, 0.18, UnitTypeId.ZERGLING, 4),
    "hurt10": (UnitTypeId.MARINE, 6, 0.10, UnitTypeId.ROACH, 2),
    "lings10": (UnitTypeId.MARINE, 6, 0.10, UnitTypeId.ZERGLING, 4),
}
PAIRED = ("hurt", "hurt_mm", "close", "win")  # on and off, each round
ONCE = ("drop", "run")  # on only, once
DROP_LIFE = 0.1  # drop: the marine's life after its first shot (below run_below)
# drop and run test the run-only tier, off by default since 2026-12-14 (run_below 0, deviation
# 293): their trials set run_below to this when the config has none
TIER_RUN_BELOW = 0.15
GAP = 9.0
SETTLE_S = 1.0
FIGHT_S = 15.0
RESOLVE_S = 1.0
CLEANUP_S = 1.0
RETARGET_LOOPS = 8
STRAY_RADIUS = 25.0  # the computer's units this close to the arena die before a trial
HURT_SLACK = 1.0  # the debug life has read back: health within this of the share
NUMBERS = (
    "own_lost",
    "enemy_lost",
    "damage_dealt",
    "damage_taken",
    "fight_s",
    "shots",
    "shots_low",
    "hurt_seen",
    "hurt_saved",
)


@dataclass
class Sent:
    """One low_hp_retreat command the ledger sent: when, to whom, attack or move, its life."""

    loop: int
    tag: int
    kind: str  # attack | move | other
    life: float | None


@dataclass
class FireBackTrial(Trial):
    ours: list[int] = field(default_factory=list)
    theirs: list[int] = field(default_factory=list)
    hurt: bool = False  # the debug life was sent
    own_lost: int | None = None
    enemy_lost: int | None = None
    damage_dealt: float = 0.0
    damage_taken: float = 0.0
    fight_s: float = 0.0
    still_fighting: bool = False  # both sides there at FIGHT_S
    shots: int = 0  # low_hp_retreat's attacks sent from the enemy's spawn
    shots_low: int = 0  # ... of them below run_below
    moves: int = 0
    leases: int = 0
    # ours seen below hp_threshold during the fight (low_hp_retreat's), and of them alive at the end
    hurt_tags: list[int] = field(default_factory=list)
    hurt_seen: int = 0
    hurt_saved: int = 0
    # drop: the marine set below run_below after its first shot, the loop its low life was
    # seen, its shots and its low_hp_retreat lease seen after that
    dropped: int | None = None
    drop_tried: list[int] = field(default_factory=list)  # a roach killed it before the drop
    drop_seen_loop: int | None = None
    shots_after_drop: int = 0
    leased_after_drop: bool = False

    @property
    def matchup(self) -> str:
        return self.kind

    @property
    def state(self) -> str:
        return "on" if self.on else "off"


def fire_back_plan(names: list[str], trials: int) -> Plan:
    """`trials` rounds of the paired matchups on and off, then each ONCE matchup on, once."""
    plan: Plan = []
    for _ in range(trials):
        plan += [(on, name) for name in names if name not in ONCE for on in (True, False)]
    return plan + [(True, name) for name in names if name in ONCE]


def hit_points(u: Unit) -> float:
    return float(u.health + u.shield)


class FireBackSpec(Spec):
    """The fire_back trials (the module docstring) as a spec of scenarios/trials.py: a trial's
    kind is its matchup; the rig leaves low_hp_retreat's switch on and the spec
    swaps its config per trial."""

    name = "fire_back"
    behavior = BEHAVIOR
    race = "terran"
    trial_type = FireBackTrial
    settle_s = 0.0  # ready(): SETTLE_S, ours there and hurt
    cleanup_s = CLEANUP_S
    switch_at = "never"
    gap_style = "next"
    group_off = False
    seed = None
    micro_off = (ISOLATE,)
    # the whole map shown: every unit counted and cleared, seen or not (the roaches spawn at
    # the edge of the marines' sight: one of three was seen at first, the others never counted)
    arena = ArenaSetup(keep_map=True)

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.trials: list[Trial] = []
        self.sent: list[Sent] = []
        self.base: LowHpRetreatConfig | None = None  # the config as it was (put back at the end)
        self.enemy_spot = Point2((0, 0))
        self.known: set[int] = set()
        self.start_hp: dict[int, float] = {}  # at the fight's start (ours hurt already)
        self.last_hp: dict[int, float] = {}
        # every unit that died (the observation's dead units): a unit out of our sight is not
        # dead (with every marine gone the roaches were out of sight, counted killed and left
        # alive to shoot the next trial's marines: the first runs, 2026-12-14)
        self.dead: set[int] = set()
        self._leases_before = 0
        self._last_retarget = -RETARGET_LOOPS
        self._fight_loop = 0  # the enemy's spawn: sends from here count
        self._fight_t = 0.0  # ... and its game time
        self._drop_pending: int | None = None
        self.resolving_since: float | None = None
        self.over = False

    def game_limit_s(self) -> int:
        per_trial = SETTLE_S + 1.0 + FIGHT_S + RESOLVE_S + CLEANUP_S + 2
        return int(30 + per_trial * len(self.plan))

    # ------------------------------------------------------------ the rig

    def observe(self, rig: TrialRig, bot: CopilotBot) -> None:
        self.dead.update(bot.state.dead_units)

    def _retreat(self, bot: CopilotBot) -> Any:
        return bot.copilot.behaviors[BEHAVIOR]

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        assert rig.center is not None
        self.trials = rig.trials
        self.enemy_spot = spawn_spot(bot, rig.center, GAP)
        self.base = self._retreat(bot).retreat
        ledger = bot.copilot.ledger
        issue = ledger.issue

        def watched_issue(tag: int, command: Any, loop: int, step: int, *a: Any, **k: Any) -> Any:
            record = issue(tag, command, loop, step, *a, **k)
            if record is not None and k.get("behavior") == BEHAVIOR:
                unit = bot.units.find_by_tag(tag)
                life = unit.health / unit.health_max if unit and unit.health_max else None
                kind = {ATTACK_ATTACK: "attack", MOVE_MOVE: "move"}.get(command.ability_id, "other")
                self.sent.append(Sent(loop, tag, kind, life))
            return record

        ledger.issue = watched_issue  # type: ignore[method-assign]

    def _state(self, bot: CopilotBot, trial: FireBackTrial) -> None:
        """low_hp_retreat's config for the trial's state."""
        assert self.base is not None
        self._retreat(bot).retreat = self.base.model_copy(
            update={"fire_back": trial.on, "run_below": self._run_below(trial)}
        )

    def _run_below(self, trial: FireBackTrial) -> float:
        """The trial's run_below: the config's; drop and run (the run-only tier) TIER_RUN_BELOW
        when the config has none."""
        assert self.base is not None
        if trial.kind in ONCE and self.base.run_below <= 0.0:
            return TIER_RUN_BELOW
        return self.base.run_below

    def _mine(self, bot: CopilotBot, trial: FireBackTrial) -> list[Unit]:
        tags = set(trial.ours)
        return [u for u in bot.units if u.tag in tags]

    def _theirs(self, bot: CopilotBot, trial: FireBackTrial) -> list[Unit]:
        tags = set(trial.theirs)
        return [u for u in bot.enemy_units if u.tag in tags]

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, FireBackTrial) and rig.center is not None
        self._state(bot, trial)
        ours, n, _, _, _ = MATCHUPS[trial.matchup]
        strays = {u.tag for u in bot.enemy_units if u.distance_to(rig.center) < STRAY_RADIUS}
        if strays:  # the computer's own (its town hall makes a drone now and then)
            await bot.client.debug_kill_unit(strays)
        self.known = {u.tag for u in bot.all_units}
        self.over = False
        self._drop_pending = None
        await bot.client.debug_create_unit([(ours, n, rig.center, player(bot.player_id))])

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, FireBackTrial)
        if t - rig.since < SETTLE_S or not trial.hurt:
            return False
        share = MATCHUPS[trial.matchup][2]
        mine = self._mine(bot, trial)
        return bool(mine) and all(u.health <= share * u.health_max + HURT_SLACK for u in mine)

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, FireBackTrial)
        _, _, _, theirs_type, m = MATCHUPS[trial.matchup]
        self.known = {u.tag for u in bot.all_units}
        for u in self._mine(bot, trial):
            self.start_hp[u.tag] = hit_points(u)
        await bot.client.debug_create_unit(
            [(theirs_type, m, self.enemy_spot, player(3 - bot.player_id))]
        )
        self._leases_before = acquires(bot, BEHAVIOR)
        self._fight_loop = bot.state.game_loop
        self._fight_t = bot.time
        self.resolving_since = None

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, FireBackTrial)
        ours_type, _, share, theirs_type, _ = MATCHUPS[trial.matchup]
        if t < 0:  # the settle: find ours, hurt them once
            if not trial.ours:
                trial.ours = sorted(u.tag for u in bot.units(ours_type) if u.tag not in self.known)
            if trial.ours and not trial.hurt:
                mine = self._mine(bot, trial)
                if mine and share >= 1.0:
                    trial.hurt = True  # full life: nothing to set
                elif mine:
                    await bot.client.debug_set_unit_value(
                        trial.ours, LIFE, max(1.0, share * mine[0].health_max)
                    )
                    trial.hurt = True
            return
        seen = set(trial.theirs)
        trial.theirs += sorted(
            u.tag
            for u in bot.enemy_units(theirs_type)
            if u.tag not in self.known and u.tag not in seen
        )
        mine, theirs = self._mine(bot, trial), self._theirs(bot, trial)
        for u in mine + theirs:
            self.start_hp.setdefault(u.tag, float(u.health_max + u.shield_max))
            self.last_hp[u.tag] = hit_points(u)
        assert self.base is not None
        for u in mine:
            hurt = u.health_max > 0 and hit_points(u) < self.base.hp_threshold * u.health_max
            if hurt and u.tag not in trial.hurt_tags:
                trial.hurt_tags.append(u.tag)
        loop = bot.state.game_loop
        if theirs and mine and loop - self._last_retarget >= RETARGET_LOOPS:
            target = Point2.center([u.position for u in mine])
            for e in theirs:
                e.attack(target)  # the opponent's units, under debug_control_enemy
            self._last_retarget = loop
        if trial.matchup == "drop":
            await self._drop(bot, trial, mine)
        now = bot.time
        gone = self.dead
        m = MATCHUPS[trial.matchup][4]
        over = len(trial.theirs) >= m and (
            all(t in gone for t in trial.theirs) or all(t in gone for t in trial.ours)
        )
        if over and self.resolving_since is None:
            self.resolving_since = now
        trial.still_fighting = t > FIGHT_S and not over
        resolved = self.resolving_since is not None and now - self.resolving_since >= RESOLVE_S
        self.over = t > FIGHT_S or resolved

    async def _drop(self, bot: CopilotBot, trial: FireBackTrial, mine: list[Unit]) -> None:
        """drop: the first marine to fire back goes below run_below (debug); then its low life
        seen, and its lease watched. One killed before its low life was seen (a roach's hit
        kills a marine at 0.30): the next marine's shot."""
        if trial.dropped is None:
            tried = set(trial.drop_tried) | self.dead
            first = next(
                (
                    s
                    for s in self.sent
                    if s.loop >= self._fight_loop and s.kind == "attack" and s.tag not in tried
                ),
                None,
            )
            if first is not None:
                trial.dropped = first.tag
                trial.drop_tried.append(first.tag)
                self._drop_pending = first.tag
            return
        unit = next((u for u in mine if u.tag == trial.dropped), None)
        if self._drop_pending is not None:
            # one step after the attack went out: the shot has (most likely) left
            if unit is not None:
                await bot.client.debug_set_unit_value(
                    [unit.tag], LIFE, max(1.0, DROP_LIFE * unit.health_max)
                )
            self._drop_pending = None
            return
        if unit is None:
            if trial.drop_seen_loop is None:
                trial.dropped = None  # killed first: the next one to fire
            return
        assert self.base is not None
        low = unit.health < self._run_below(trial) * unit.health_max
        if trial.drop_seen_loop is None and low:
            trial.drop_seen_loop = bot.state.game_loop
        if trial.drop_seen_loop is not None:
            lease = bot.copilot.manager.leases.get(unit.tag)
            if lease is not None and lease.behavior == BEHAVIOR:
                trial.leased_after_drop = True

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.over

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, FireBackTrial) and self.base is not None
        dead = self.dead
        trial.own_lost = sum(1 for t in trial.ours if t in dead)
        trial.enemy_lost = sum(1 for t in trial.theirs if t in dead)

        def lost(tags: list[int]) -> float:
            return sum(
                self.start_hp.get(t, 0.0) - (0.0 if t in dead else self.last_hp.get(t, 0.0))
                for t in tags
            )

        trial.hurt_seen = len(trial.hurt_tags)
        trial.hurt_saved = sum(1 for t in trial.hurt_tags if t not in dead)
        trial.damage_dealt = round(lost(trial.theirs), 1)
        trial.damage_taken = round(lost(trial.ours), 1)
        end = self.resolving_since if self.resolving_since is not None else bot.time
        trial.fight_s = round(end - self._fight_t, 1)
        ours = set(trial.ours)
        sent = [s for s in self.sent if s.loop >= self._fight_loop and s.tag in ours]
        attacks = [s for s in sent if s.kind == "attack"]
        trial.shots = len(attacks)
        run_below = self._run_below(trial)
        trial.shots_low = sum(1 for s in attacks if s.life is not None and s.life < run_below)
        trial.moves = sum(1 for s in sent if s.kind == "move")
        if trial.drop_seen_loop is not None:
            trial.shots_after_drop = sum(
                1 for s in attacks if s.tag == trial.dropped and s.loop >= trial.drop_seen_loop
            )
        trial.leases = acquires(bot, BEHAVIOR) - self._leases_before
        print(
            f"[fire_back]   {trial.kind} {trial.state}: lost {trial.own_lost}/{len(trial.ours)}, "
            f"killed {trial.enemy_lost}/{len(trial.theirs)}, dealt {trial.damage_dealt:g}, "
            f"taken {trial.damage_taken:g}, {trial.fight_s:g} s, shots {trial.shots} "
            f"(low {trial.shots_low}), moves {trial.moves}, leases {trial.leases}, hurt saved "
            f"{trial.hurt_saved}/{trial.hurt_seen}"
            + (", still fighting" if trial.still_fighting else "")
            + (
                f", dropped {trial.dropped} (seen {trial.drop_seen_loop}, shots after "
                f"{trial.shots_after_drop}, leased after {trial.leased_after_drop})"
                if trial.matchup == "drop"
                else ""
            ),
            flush=True,
        )
        return {key: float(getattr(trial, key)) for key in NUMBERS}

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, FireBackTrial)
        left = set(trial.ours + trial.theirs) - self.dead  # seen or not
        left |= {u.tag for u in bot.all_units if u.tag not in self.known and not u.is_structure}
        if left:
            await bot.client.debug_kill_unit(left)

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        if self.base is not None:
            self._retreat(bot).retreat = self.base
        bot.copilot.queue_switch(ISOLATE, True)

    # ------------------------------------------------------------ the verdict

    def done_trials(self, trials: list[Trial]) -> list[FireBackTrial]:
        return [t for t in trials if isinstance(t, FireBackTrial) and t.own_lost is not None]

    def problems(self, trials: list[Trial]) -> list[str]:
        """The verdict's problems (also without a game: tests)."""
        done = self.done_trials(trials)
        out = []
        if len(done) != len(self.plan):
            out.append(f"{len(done)} of {len(self.plan)} trials finished")
        low = [t.index + 1 for t in done if t.shots_low]
        if low:
            out.append(f"trials {low}: a shot below run_below")
        hurt = [t for t in done if t.kind == "hurt" and t.on]
        if hurt and not any(t.shots for t in hurt):
            out.append("hurt: no shot on the way back")
        fired = [t.index + 1 for t in done if t.matchup == "run" and t.shots]
        if fired:
            out.append(f"trials {fired}: the run tier fired")
        for t in done:
            if t.matchup != "drop":
                continue
            if t.dropped is None or t.drop_seen_loop is None:
                out.append(f"trial {t.index + 1}: drop: no marine dropped below run_below")
            elif t.shots_after_drop:
                out.append(f"trial {t.index + 1}: drop: {t.shots_after_drop} shots after it")
            elif not t.leased_after_drop:
                out.append(f"trial {t.index + 1}: drop: not under low_hp_retreat after it")
        return out

    def summary(self, trials: list[Trial]) -> dict[str, dict[str, Any]]:
        """Per matchup and state, the means of the numbers."""
        done = self.done_trials(trials)
        per: dict[str, dict[str, Any]] = {}
        for name in dict.fromkeys(t.matchup for t in done):
            per[name] = {}
            for state in ("on", "off"):
                rows = [t for t in done if t.matchup == name and t.state == state]
                if not rows:
                    continue
                per[name][state] = {
                    key: round(sum(float(getattr(t, key)) for t in rows) / len(rows), 2)
                    for key in NUMBERS
                } | {"trials": len(rows)}
        return per

    def verdict(self, rig: TrialRig) -> list[str]:
        return self.problems(rig.trials)

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {"matchups": self.summary(rig.trials), "sent": len(self.sent)}

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        rows = []
        for name in dict.fromkeys(kind for on, kind in self.plan if not on):
            label = f"fire_back {name}"
            rows.append(rig.row("marines lost", "own_lost", "lower", name, label))
            rows.append(rig.row("damage dealt", "damage_dealt", "higher", name, label))
        return rows


def spec(
    cfg: Config,
    *,
    trials: int = 1,
    matchup: str | None = None,
    **_: object,
) -> FireBackSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    if matchup in (None, "all"):
        names = [*PAIRED, *ONCE]
    else:
        names = [n.strip() for n in matchup.split(",") if n.strip()]
    unknown = [n for n in names if n not in MATCHUPS]
    if unknown:
        raise ValueError(f"[fire_back] unknown matchup {unknown}; there are: {', '.join(MATCHUPS)}")
    return FireBackSpec(fire_back_plan(names, trials))


def run(
    cfg: Config,
    *,
    trials: int = 1,
    matchup: str | None = None,
    **_: object,
) -> int:
    try:
        played = spec(cfg, trials=trials, matchup=matchup)
    except ValueError as e:
        print(e, flush=True)
        return 2
    return run_trials(cfg, played)
