"""air_micro: flying units kite, pull back hurt and join fights (Steven, 2026-12-10, about
battlecruisers and the air units that fire on the move; deviations 240-242: kite, low_hp_retreat
and auto_join for flyers, copilot/micro/air.py).

One game, unattended, not realtime, in the arena (the map shown: keep_map), every micro behavior
off but the one a trial tests (switched trial by trial). Each trial spawns our units at the
arena and, after SETTLE_S, the enemy's GAP away (the opponent's units, under
debug_control_enemy: attack-moving at our units every RETARGET_LOOPS, or at the spot ours
started from). The kinds (`--matchup a,b`; default all of them):

  phoenix_muta    3 phoenixes vs 5 mutalisks (air range 5 vs 3, speed 5.95 vs 5.6): kite on, off
  viking_bc       3 vikings vs a battlecruiser (air range 9 vs 6, speed 3.85 vs 2.62): kite on,
                  off
  bc_retreat      a battlecruiser at HURT_BC of its life, 3 hydralisks chasing it: low_hp_retreat
                  on. A battlecruiser fires on a MOVE (scenario air_moving): it must be taken and
                  keep firing as it flies back (shots: its weapon cooldown going up while it
                  moves under the lease; the hydralisks' life lost meanwhile)
  viking_retreat  a viking at HURT_VIKING of its life, 2 hydralisks attack-moving to where it
                  was: low_hp_retreat on, off (lived?)
  join            8 marines in a fight with 2 mutalisks (even: 400 a side, so auto_join's reach is
                  even_join_radius); JOIN_BACK behind them 2 idle vikings,
                  an idle banshee and an idle medivac: auto_join on. The vikings must join (they
                  shoot the mutalisks), the banshee (no weapon against air) and the medivac (no
                  weapon) must not

Per trial: our units lost, theirs killed, damage taken and dealt (health + shields), the tested
behavior's leases of our units; bc_retreat its shots and damage under the lease; viking_retreat
lived; join who was taken. A fight ends when one side is gone (then RESOLVE_S), or at its kind's
longest. Verdict: FAIL when a trial did not finish; when the behavior never took a unit in an on
trial, or took one in an off trial; when kite on took more damage than off (the mean, per
matchup); bc_retreat without a shot or damage under the lease; viking_retreat on without the
viking alive; join with a viking left out or the banshee or the medivac taken.

Value rows: damage taken per kite matchup, and the hurt viking lived, on and off.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.common import LIFE, player, spawn_spot, vitality
from scenarios.trials import ArenaSetup, Plan, Spec, Trial, TrialRig, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

U = UnitTypeId
TESTED = ("kite", "low_hp_retreat", "auto_join")


@dataclass(frozen=True)
class Kind:
    behavior: str
    ours: tuple[tuple[UnitTypeId, int, float], ...]  # type, count, this far back from the arena
    theirs: tuple[UnitTypeId, int]
    gap: float  # the enemy spawns this far from the arena
    compare: bool  # on and off (else on only)
    longest_s: float  # the run's longest
    hurt: float = 0.0  # our first unit's life to this share of its most
    chase: bool = True  # the enemy attack-moves at our units (else at the arena)


HURT_BC = 0.33  # low_hp_retreat's hp_threshold is 0.35
HURT_VIKING = 0.3
JOIN_BACK = 11.0  # beyond a viking's reach of the fight (9 + radii), within auto_join's
NEVER_JOIN = frozenset({"BANSHEE", "MEDIVAC"})  # join: no weapon against the mutalisks, or none
KINDS: dict[str, Kind] = {
    "phoenix_muta": Kind("kite", ((U.PHOENIX, 3, 0.0),), (U.MUTALISK, 5), 10.0, True, 20.0),
    "viking_bc": Kind("kite", ((U.VIKINGFIGHTER, 3, 0.0),), (U.BATTLECRUISER, 1), 12.0, True, 30.0),
    "bc_retreat": Kind(
        "low_hp_retreat", ((U.BATTLECRUISER, 1, 0.0),), (U.HYDRALISK, 3), 9.0, False, 10.0, HURT_BC
    ),
    "viking_retreat": Kind(
        "low_hp_retreat",
        ((U.VIKINGFIGHTER, 1, 0.0),),
        (U.HYDRALISK, 2),
        9.0,
        True,
        6.0,
        HURT_VIKING,
        chase=False,
    ),
    "join": Kind(
        "auto_join",
        (
            (U.MARINE, 8, 0.0),
            (U.VIKINGFIGHTER, 2, JOIN_BACK),
            (U.BANSHEE, 1, JOIN_BACK),
            (U.MEDIVAC, 1, JOIN_BACK),
        ),
        (U.MUTALISK, 2),
        6.0,
        False,
        4.0,
    ),
}
KITE_SIDES = 2  # trials a side of each kite matchup (a viking against a BC: clear with one)
SIDES = {"phoenix_muta": KITE_SIDES, "viking_bc": 1, "viking_retreat": 1}
SETTLE_S = 1.0
RESOLVE_S = 1.0
CLEANUP_S = 1.0
RETARGET_LOOPS = 8
STRAY_RADIUS = 25.0  # the computer's own units this close to the arena are removed
MOVED_PER_LOOP = 0.05  # map units a game loop: moving
COOLDOWN_UP = 0.5  # game loops: the weapon cooldown went up this much, a shot
NUMBERS = ("own_lost", "enemy_lost", "damage_taken", "damage_dealt", "leases", "fight_s")


@dataclass
class AirTrial(Trial):
    types: dict[str, str] = field(default_factory=dict)  # our tag -> its type
    theirs: list[int] = field(default_factory=list)
    taken: list[str] = field(default_factory=list)  # "TYPE tag" of our units the behavior took
    lease_starts: list[str] = field(default_factory=list)  # "tag@loop" of its leases
    others: list[str] = field(default_factory=list)  # other behaviors' leases: "TYPE behavior"
    shots_retreating: int = 0
    dealt_retreating: float = 0.0
    retreat_s: float = 0.0
    lived: bool = False
    ok: bool = False


class AirSpec(Spec):
    name = "air_micro"
    behavior = "kite"  # the switches are the spec's own (switch_at never): TESTED, by kind
    race = "terran"
    trial_type = AirTrial
    settle_s = SETTLE_S
    cleanup_s = CLEANUP_S
    duration_s = None
    switch_at = "never"
    gap_style = "next"
    micro_only = True
    seed = None
    arena = ArenaSetup(keep_map=True)  # what each side's units see is not the test

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.known: set[int] = set()
        self.start_hp: dict[int, float] = {}
        self.last_hp: dict[int, float] = {}
        self.enemy_spot = Point2((0, 0))
        self.ours_at = Point2((0, 0))
        self.last_retarget = -RETARGET_LOOPS
        self.resolving_since: float | None = None
        self.over = False
        self.last: dict[str, float] = {}

    def game_limit_s(self) -> int:
        per = sum(SETTLE_S + KINDS[k].longest_s + RESOLVE_S + CLEANUP_S + 2 for _, k in self.plan)
        return int(30 + per)

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        for behavior_id, on in bot.copilot.switches.items():
            if on and behavior_id not in TESTED:
                bot.copilot.queue_switch(behavior_id, False)  # unseen_fire took a debug hurt

    # ------------------------------------------------------------ helpers

    def _mine(self, bot: CopilotBot, trial: AirTrial) -> list[Unit]:
        return [u for u in bot.units if str(u.tag) in trial.types]

    def _theirs(self, bot: CopilotBot, trial: AirTrial) -> list[Unit]:
        tags = set(trial.theirs)
        return [u for u in bot.enemy_units if u.tag in tags]

    def _track(self, trial: AirTrial, units: list[Unit]) -> None:
        """Life + shields of the trial's units now; one gone: 0."""
        for tag in [*trial.own, *trial.theirs]:
            if tag in self.last_hp:
                self.last_hp[tag] = 0.0
        for u in units:
            self.start_hp.setdefault(u.tag, float(u.health_max + u.shield_max))
            self.last_hp[u.tag] = vitality(u)

    async def _clear_strays(self, rig: TrialRig, bot: CopilotBot, keep: set[int]) -> None:
        """The computer's own units near the arena (its drones and overlords: kite and
        auto_join would rightly see them; scenarios/kite.py's)."""
        assert rig.center is not None
        strays = {
            u.tag
            for u in bot.enemy_units
            if u.tag not in keep and u.distance_to(rig.center) < STRAY_RADIUS
        }
        if strays:
            await bot.client.debug_kill_unit(strays)

    # ------------------------------------------------------------ the trial

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, AirTrial) and rig.center is not None
        kind = KINDS[trial.kind]
        for behavior_id in TESTED:
            if behavior_id in bot.copilot.behaviors:
                bot.copilot.queue_switch(behavior_id, trial.on and behavior_id == kind.behavior)
        await self._clear_strays(rig, bot, set())
        self.known = {u.tag for u in bot.all_units}
        self.start_hp, self.last_hp, self.last = {}, {}, {}
        self.over, self.resolving_since = False, None
        self.enemy_spot = spawn_spot(bot, rig.center, kind.gap)
        me = player(bot.player_id)
        spawns = []
        for type_id, n, back in kind.ours:
            spot = rig.center.towards(self.enemy_spot, -back) if back else rig.center
            spawns.append((type_id, n, spot, me))
        self.ours_at = rig.center
        await bot.client.debug_create_unit(spawns)

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, AirTrial)
        kind = KINDS[trial.kind]
        fresh = [u for u in bot.units if u.tag not in self.known]
        trial.types = {str(u.tag): u.type_id.name for u in fresh}
        return len(fresh) == sum(n for _, n, _ in kind.ours)

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, AirTrial)
        kind = KINDS[trial.kind]
        trial.own = sorted(int(tag) for tag in trial.types)
        self.known = {u.tag for u in bot.all_units}
        if kind.hurt:
            first = kind.ours[0][0]
            victim = next(u for u in bot.units if u.tag in trial.own and u.type_id == first)
            life = max(1.0, victim.health_max * kind.hurt)
            await bot.client.debug_set_unit_value([victim.tag], LIFE, life)
            self.start_hp[victim.tag] = life + victim.shield_max  # the hurt is not damage taken
        theirs, m = kind.theirs
        enemy = player(3 - bot.player_id)
        await bot.client.debug_create_unit([(theirs, m, self.enemy_spot, enemy)])
        self.last_retarget = -RETARGET_LOOPS

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, AirTrial)
        kind = KINDS[trial.kind]
        if t < 0:
            await self._clear_strays(rig, bot, set())
            return
        if not trial.theirs:
            trial.theirs = sorted(
                u.tag for u in bot.enemy_units(kind.theirs[0]) if u.tag not in self.known
            )
        await self._clear_strays(rig, bot, set(trial.theirs))
        mine, theirs = self._mine(bot, trial), self._theirs(bot, trial)
        before = sum(self.last_hp.get(tag, 0.0) for tag in trial.theirs)
        self._track(trial, mine + theirs)
        self._leases(bot, trial)
        loop = bot.state.game_loop
        if theirs and mine and loop - self.last_retarget >= RETARGET_LOOPS:
            target = Point2.center([u.position for u in mine]) if kind.chase else self.ours_at
            for e in theirs:
                e.attack(target)  # the opponent's units, under debug_control_enemy
            self.last_retarget = loop
        if trial.kind == "bc_retreat" and mine:
            dealt = max(0.0, before - sum(self.last_hp.get(tag, 0.0) for tag in trial.theirs))
            self._retreat_fire(bot, trial, mine[0], dealt)
        if trial.kind in ("bc_retreat", "viking_retreat"):
            self.over = not mine or t >= kind.longest_s
            return
        over = bool(trial.theirs) and (not theirs or not mine)
        if over and self.resolving_since is None:
            self.resolving_since = bot.time
        resolved = self.resolving_since is not None and bot.time - self.resolving_since >= RESOLVE_S
        self.over = resolved or t >= kind.longest_s

    def _leases(self, bot: CopilotBot, trial: AirTrial) -> None:
        behavior = KINDS[trial.kind].behavior
        for tag, lease in bot.copilot.manager.leases.items():
            name = trial.types.get(str(tag))
            if name is None:
                continue
            if lease.behavior == behavior:
                key = f"{tag}@{lease.start_loop}"
                if key not in trial.lease_starts:
                    trial.lease_starts.append(key)
                if f"{name} {tag}" not in trial.taken:
                    trial.taken.append(f"{name} {tag}")
            elif f"{name} {lease.behavior}" not in trial.others:
                trial.others.append(f"{name} {lease.behavior}")

    def _retreat_fire(self, bot: CopilotBot, trial: AirTrial, unit: Unit, dealt: float) -> None:
        """bc_retreat: a shot while the battlecruiser moves under low_hp_retreat's lease, and the
        hydralisks' life lost meanwhile (the only one shooting them)."""
        lease = bot.copilot.manager.leases.get(unit.tag)
        loop = float(bot.state.game_loop)
        cool = float(unit._proto.weapon_cooldown)
        x, y = unit.position.x, unit.position.y
        last = self.last
        if last and lease is not None and lease.behavior == "low_hp_retreat":
            dt = max(1.0, loop - last["loop"])
            moved = math.hypot(x - last["x"], y - last["y"]) / dt >= MOVED_PER_LOOP
            trial.retreat_s += dt / 22.4
            trial.dealt_retreating += dealt
            if moved and cool > last["cool"] + COOLDOWN_UP:
                trial.shots_retreating += 1
        self.last = {"loop": loop, "x": x, "y": y, "cool": cool}

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.over

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, AirTrial)
        kind = KINDS[trial.kind]
        mine, theirs = self._mine(bot, trial), self._theirs(bot, trial)
        alive = {u.tag for u in mine + theirs}

        def lost(tags: list[int]) -> float:
            return sum(
                self.start_hp.get(t, 0.0) - (self.last_hp.get(t, 0.0) if t in alive else 0.0)
                for t in tags
            )

        numbers = {
            "own_lost": float(len(trial.own) - len(mine)),
            "enemy_lost": float(len(trial.theirs) - len(theirs)),
            "damage_taken": round(lost(trial.own), 1),
            "damage_dealt": round(lost(trial.theirs), 1),
            "leases": float(len(trial.lease_starts)),
            "fight_s": round(bot.time - rig.since, 1),
        }
        taken = {int(item.split()[1]) for item in trial.taken}
        victim = next((u for u in mine if u.type_id == kind.ours[0][0]), None)
        trial.lived = victim is not None
        if trial.kind == "bc_retreat":
            trial.dealt_retreating = round(trial.dealt_retreating, 1)
            trial.retreat_s = round(trial.retreat_s, 2)
            numbers |= {
                "shots_retreating": float(trial.shots_retreating),
                "dealt_retreating": trial.dealt_retreating,
                "retreat_s": trial.retreat_s,
            }
            trial.ok = bool(taken) and trial.shots_retreating > 0 and trial.dealt_retreating > 0
        elif trial.kind == "viking_retreat":
            numbers["lived"] = float(trial.lived)
            trial.ok = (bool(taken) and trial.lived) if trial.on else not taken
        elif trial.kind == "join":
            want = {int(tag) for tag, name in trial.types.items() if name == "VIKINGFIGHTER"}
            never = {int(tag) for tag, name in trial.types.items() if name in NEVER_JOIN}
            numbers["vikings_joined"] = float(len(want & taken))
            numbers["never_joined"] = float(len(never & taken))
            trial.ok = want <= taken and not never & taken
        else:
            trial.ok = bool(taken) if trial.on else not taken
        line = ", ".join(f"{k} {v:g}" for k, v in numbers.items())
        print(
            f"[air_micro]   {trial.kind} {'on' if trial.on else 'off'}: {line}; taken "
            f"{', '.join(trial.taken) or 'none'}; others {', '.join(trial.others) or 'none'}"
            f"{'' if trial.ok else '; NOT OK'}",
            flush=True,
        )
        return numbers

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await rig.kill_new(bot)  # ours and theirs, what is left of them

    # ------------------------------------------------------------ the verdict

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        done = [t for t in rig.trials if isinstance(t, AirTrial) and t.measures]
        if len(done) != len(self.plan):
            problems.append(f"{len(done)} of {len(self.plan)} trials measured")
        for t in done:
            if not t.ok:
                problems.append(f"trial {t.index + 1} ({t.kind} {'on' if t.on else 'off'})")
        for name in dict.fromkeys(k for _, k in self.plan):
            if KINDS[name].behavior != "kite":
                continue
            on, off = rig.side("damage_taken", True, name), rig.side("damage_taken", False, name)
            if on is not None and off is not None and on >= off:
                problems.append(f"{name}: kite on took {on:g} damage, off {off:g}")
        return problems

    def report(self, rig: TrialRig) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name in dict.fromkeys(k for _, k in self.plan):
            keys = sorted({k for t in rig.of(kind=name) for k in t.measures})
            out[name] = {
                k: {"on": rig.side(k, True, name), "off": rig.side(k, False, name)} for k in keys
            }
        return {"kinds": out}

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        rows = []
        for name in ("phoenix_muta", "viking_bc"):
            rows.append(rig.row("damage taken", "damage_taken", "lower", name, f"air_micro {name}"))
        rows.append(rig.row("hurt viking lived", "lived", "higher", "viking_retreat"))
        return rows


def spec(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> AirSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py). `--trials N`:
    each kind's trials (a side: SIDES, else 1) N times over."""
    names = list(KINDS) if matchup in (None, "all") else matchup.split(",")
    unknown = [n for n in names if n not in KINDS]
    if unknown:
        raise ValueError(f"[air_micro] unknown {unknown}; there are: {', '.join(KINDS)}")
    plan: Plan = []
    for name in names:
        for _side in range(SIDES.get(name, 1) * max(1, trials)):
            plan.append((True, name))
            if KINDS[name].compare:
                plan.append((False, name))
    return AirSpec(plan)


def run(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> int:
    try:
        played = spec(cfg, trials=trials, matchup=matchup)
    except ValueError as e:
        print(e, flush=True)
        return 2
    return run_trials(cfg, played)
