"""air_focus: an army all in the air shoots the enemy's anti-air first (Steven, 2026-12-15:
"我觉得如果我们都是空军的话，那我们应该优先打那些能防空的单位啊", then
"新行为：全空军时自动点防空"; deviation 306).

One game, unattended, not realtime, in the arena, every micro behavior off but air_focus
(switched trial by trial). The bot plays Protoss and gets 5000 minerals and fast building
(debug) at the start, so a carrier fills its hangar at once. Each trial spawns CARRIERS
carriers, waits FILL_S, then spawns the enemy east of them, all held in place and in the
carriers' range (8): ZEALOTS zealots ZEALOT_GAP away (no anti-air, the nearest: what an a-move
shoots first) and MARINES marines MARINE_GAP away, behind them. The synthetic human
attack-moves the carriers FAR east, past them all. (The first run had the marines attack-move
at the carriers: they stopped to shoot the interceptors out of the carriers' range and came in
range only once the zealots were dead, on and off alike.)

  carriers  air_focus on and off: on, the interceptors go for the marines as they come in
            range; off, the zealots in front first
  mixed     with an immortal of ours beside the carriers (a ground unit in the fight: not all
            air; it lives through the marines' fire), air_focus on: it must not take a carrier

Per trial: when the last marine died (`marines_dead_s`, LONGEST_S when some lived), marines
and zealots killed, the damage the carriers took, air_focus's leases. LONGEST_S at most; over
RESOLVE_S after the marines or the carriers are gone.

Verdict: FAIL when a trial did not finish; carriers on with no lease, off with one, or on not
faster to kill the marines than off; mixed with a lease. `--matchup carriers` or `mixed`.

Value row: seconds until the marines were dead, on and off.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.common import spawn, vitality
from scenarios.trials import ArenaSetup, Plan, Spec, Trial, TrialRig, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

U = UnitTypeId
BEHAVIOR = "air_focus"
KINDS = ("carriers", "mixed")
COMPARED = ("carriers",)  # on and off; mixed on only
SETTLE_S = 1.0
CLEANUP_S = 1.0
FILL_S = 2.0  # after the spawn: the hangars fill (fast build)
CARRIERS = 2
ZEALOTS = 4
MARINES = 4
ZEALOT_GAP = 7.0  # east of the carriers (center to center): in their launch range 8
MARINE_GAP = 9.0  # the marines this far east, behind the zealots: in range too (edge 7.4)
FAR = 30.0  # the a-move goes this far east of the carriers
IMMORTAL_SIDE = 2.0  # mixed: our immortal this far south of the carriers
HOLD_S = 0.5
LONGEST_S = 25.0
MIXED_LONGEST_S = 10.0  # long enough for the marines to be in range: a lease would be taken
RESOLVE_S = 1.0
STRAY_RADIUS = 30.0  # the computer's own units this close to the arena are removed
TRIAL_ENEMIES = frozenset({U.ZEALOT, U.MARINE})


@dataclass
class FocusTrial(Trial):
    carriers: list[int] = field(default_factory=list)
    marines: list[int] = field(default_factory=list)
    zealots: list[int] = field(default_factory=list)
    start_life: float = 0.0
    marines_dead_at: float | None = None
    lease_starts: list[str] = field(default_factory=list)
    ok: bool = False


class FocusSpec(Spec):
    name = "air_focus"
    behavior = BEHAVIOR
    race = "protoss"
    trial_type = FocusTrial
    settle_s = SETTLE_S
    cleanup_s = CLEANUP_S
    duration_s = None
    switch_at = "never"  # air_focus is switched in setup
    gap_style = "next"
    micro_only = True
    seed = None
    arena = ArenaSetup(keep_map=True)  # what each side sees is not the test

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.held_at = -10.0
        self.spawned = False
        self.over = False
        self.resolving_since: float | None = None

    def game_limit_s(self) -> int:
        per = SETTLE_S + FILL_S + LONGEST_S + RESOLVE_S + CLEANUP_S + 3
        return int(40 + per * len(self.plan))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        for behavior_id, on in bot.copilot.switches.items():
            if on and behavior_id != BEHAVIOR:
                bot.copilot.queue_switch(behavior_id, False)
        await bot.client.debug_all_resources()  # interceptors cost 15 minerals each
        await bot.client.debug_fast_build()  # the hangars fill at once

    # ------------------------------------------------------------ helpers

    async def _clear_strays(self, rig: TrialRig, bot: CopilotBot) -> None:
        """The computer's own units near the arena (its probes...): every enemy there but the
        trials' zealots and marines."""
        assert rig.center is not None
        strays = {
            u.tag
            for u in bot.enemy_units
            if u.type_id not in TRIAL_ENEMIES and u.distance_to(rig.center) < STRAY_RADIUS
        }
        if strays:
            await bot.client.debug_kill_unit(strays)

    @staticmethod
    def _alive(bot: CopilotBot, tags: list[int], own: bool) -> list[Unit]:
        group = bot.units if own else bot.enemy_units
        wanted = set(tags)
        return [u for u in group if u.tag in wanted]

    # ------------------------------------------------------------ the trial

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, FocusTrial) and rig.center is not None
        if BEHAVIOR in bot.copilot.behaviors:
            bot.copilot.queue_switch(BEHAVIOR, trial.on)
        await self._clear_strays(rig, bot)
        self.over, self.resolving_since, self.spawned = False, None, False
        here = rig.center
        west = Point2((here.x - ZEALOT_GAP / 2, here.y))
        await spawn(bot, U.CARRIER, west, count=CARRIERS)
        if trial.kind == "mixed":
            await spawn(bot, U.IMMORTAL, Point2((west.x, west.y - IMMORTAL_SIDE)))

    def _east(self, rig: TrialRig, gap: float) -> Point2:
        assert rig.center is not None
        return Point2((rig.center.x - ZEALOT_GAP / 2 + gap, rig.center.y))

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, FocusTrial)
        carriers = rig.own_new(bot, U.CARRIER)
        if len(carriers) < CARRIERS:
            return False
        if trial.kind == "mixed" and not rig.own_new(bot, U.IMMORTAL):
            return False
        trial.carriers = sorted(u.tag for u in carriers)
        # t is game time: FILL_S from the setup (the test review, 2026-12-16: t >= FILL_S waited
        # only in a game's first 2 s; a part after others fought with hangars still filling)
        return t - trial.start >= FILL_S

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, FocusTrial) and rig.human is not None
        await spawn(bot, U.ZEALOT, self._east(rig, ZEALOT_GAP), count=ZEALOTS, own=False)
        await spawn(bot, U.MARINE, self._east(rig, MARINE_GAP), count=MARINES, own=False)
        carriers = self._alive(bot, trial.carriers, own=True)
        trial.start_life = sum(vitality(c) for c in carriers)
        ours = [*trial.carriers, *(u.tag for u in rig.own_new(bot, U.IMMORTAL))]
        trial.own = ours
        far = self._east(rig, FAR)
        await rig.human.order(ours, AbilityId.ATTACK_ATTACK, far)

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, FocusTrial)
        await self._clear_strays(rig, bot)
        if t < 0:
            return
        if not self.spawned:
            marines, zealots = rig.enemy_new(bot, U.MARINE), rig.enemy_new(bot, U.ZEALOT)
            if len(marines) < MARINES or len(zealots) < ZEALOTS:
                return
            trial.marines = sorted(u.tag for u in marines)
            trial.zealots = sorted(u.tag for u in zealots)
            trial.enemies = [*trial.marines, *trial.zealots]
            self.spawned = True
        self._leases(bot, trial)
        carriers = self._alive(bot, trial.carriers, own=True)
        marines = self._alive(bot, trial.marines, own=False)
        zealots = self._alive(bot, trial.zealots, own=False)
        if bot.time - self.held_at >= HOLD_S:
            self.held_at = bot.time
            for e in (*zealots, *marines):
                e.hold_position()  # the opponent's units, under debug_control_enemy
        if not marines and trial.marines_dead_at is None:
            trial.marines_dead_at = bot.time
        longest = MIXED_LONGEST_S if trial.kind == "mixed" else LONGEST_S
        over = not carriers or not marines
        if over and self.resolving_since is None:
            self.resolving_since = bot.time
        resolved = self.resolving_since is not None and bot.time - self.resolving_since >= RESOLVE_S
        self.over = resolved or t >= longest

    def _leases(self, bot: CopilotBot, trial: FocusTrial) -> None:
        for tag in trial.carriers:
            lease = bot.copilot.manager.leases.get(tag)
            if lease is not None and lease.behavior == BEHAVIOR:
                key = f"{tag}@{lease.start_loop}"
                if key not in trial.lease_starts:
                    trial.lease_starts.append(key)

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.over

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, FocusTrial)
        carriers = self._alive(bot, trial.carriers, own=True)
        left = sum(vitality(c) for c in carriers)
        marines_left = len(self._alive(bot, trial.marines, own=False))
        zealots_left = len(self._alive(bot, trial.zealots, own=False))
        dead_s = (
            round(trial.marines_dead_at - rig.since, 1)
            if trial.marines_dead_at is not None
            else LONGEST_S
        )
        numbers: dict[str, float] = {
            "marines_dead_s": dead_s,
            "marines_killed": float(len(trial.marines) - marines_left),
            "zealots_killed": float(len(trial.zealots) - zealots_left),
            "damage_taken": round(trial.start_life - left, 1),
            "carriers_lived": float(len(carriers)),
            "leases": float(len(trial.lease_starts)),
            "fight_s": round(bot.time - rig.since, 1),
        }
        taken = bool(trial.lease_starts)
        if trial.kind == "carriers":
            trial.ok = taken if trial.on else not taken
        else:
            trial.ok = not taken  # an immortal in the fight: not all air
        line = ", ".join(f"{k} {v:g}" for k, v in numbers.items())
        print(
            f"[air_focus]   {trial.kind} {'on' if trial.on else 'off'}: {line}"
            f"{'' if trial.ok else '; NOT OK'}",
            flush=True,
        )
        return numbers

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await rig.kill_new(bot)  # ours and theirs, what is left of them

    # ------------------------------------------------------------ the verdict

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        done = [t for t in rig.trials if isinstance(t, FocusTrial) and t.measures]
        if len(done) != len(self.plan):
            problems.append(f"{len(done)} of {len(self.plan)} trials measured")
        for t in done:
            if not t.ok:
                problems.append(f"trial {t.index + 1} ({t.kind} {'on' if t.on else 'off'})")
        on = rig.side("marines_dead_s", True, "carriers")
        off = rig.side("marines_dead_s", False, "carriers")
        if on is not None and off is not None and on >= off:
            problems.append(f"carriers: the marines died at {on:g} s on, {off:g} s off")
        return problems

    def report(self, rig: TrialRig) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for t in rig.trials:
            if isinstance(t, FocusTrial) and t.measures:
                out[f"{t.kind} {'on' if t.on else 'off'}"] = dict(t.measures)
        return {"trials": out}

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [rig.row("seconds until the marines died", "marines_dead_s", "lower", "carriers")]


def spec(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> FocusSpec:
    """`--trials N`: each kind N times over (carriers: on and off each time)."""
    names = list(KINDS) if matchup in (None, "all") else matchup.split(",")
    unknown = [n for n in names if n not in KINDS]
    if unknown:
        raise ValueError(f"[air_focus] unknown {unknown}; there are: {', '.join(KINDS)}")
    plan: Plan = []
    for name in names:
        for _round in range(max(1, trials)):
            plan.append((True, name))
            if name in COMPARED:
                plan.append((False, name))
    return FocusSpec(plan)


def run(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> int:
    try:
        played = spec(cfg, trials=trials, matchup=matchup)
    except ValueError as e:
        print(e, flush=True)
        return 2
    return run_trials(cfg, played)
