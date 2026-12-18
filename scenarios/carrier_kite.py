"""carrier_kite: a carrier's interceptors and kite's carrier rule (Steven, 2026-12-14: "我觉得航母才
是最适合做放风筝的呀，打完就跑一下，防止母舰被打", then "按这个做"; deviation 301).

One game, unattended, not realtime, in the arena, every micro behavior off but kite (switched
trial by trial). The bot plays Protoss and gets 5000 minerals and fast building (debug) at the
start, so a carrier fills its hangar at once. Each trial spawns one carrier, waits FILL_S, then:

  leash   (a measurement, kite off) an ultralisk (no anti-air) LEASH_GAP east of the carrier,
          held in place. The synthetic human attacks it with the carrier; once it has lost
          MOVE_AFTER of its life, a MOVE straight west, FAR away. Each step: the carrier's
          distance to it (center to center), its life + shields, our interceptors out (units
          in the observation). Measured: `launch` (the carrier's distance when the first
          interceptor was out), `leash` (its distance at the last life lost after the MOVE),
          `out_most` (the most interceptors out at once), `hangar` (cargo used / max at the
          spawn and before the attack: whether docked interceptors show as cargo)
  turrets an ultralisk held in place, the carrier TURRETS_GAP west (out of the turret's range
          while its hangar fills: 14 was in it, 7.2 away); a missile turret (air
          range 7, radius 1.125, it never moves) TURRET_SIDE south of where the carrier stops to
          launch at the ultralisk (LAUNCH, center to center, measured: 8 + 1.25 + 1.0) and 12
          from the ultralisk: the carrier in its range (edge 3.6), the interceptors fighting
          out of it. The human attacks the ultralisk. Kite on must back the carrier out (the
          interceptors fight on), off it stays. Kite on, off. (Until deviation 341 the turret
          stood 2 in front of the ultralisk and 2 aside: held where it was spawned, it shot the
          interceptors, rebuilt at once by fast build, and the carrier 8.5 from it lost 8 on
          and off; the runs that passed had the ultralisk walk about 1.5 before it was held, the
          carrier 0.5 closer to the turret)
  hydras  HYDRAS hydralisks HYDRA_GAP east, attack-moving at the carrier every RETARGET_LOOPS;
          the human attack-moves the carrier at where they started. Kite on only: hydralisks
          are faster than a carrier (3.15 to 2.62), so kite must leave it alone (Steven,
          2026-12-15: "只躲比它慢的防空"; the first run, before that rule: backing off it took
          154 damage and killed two in 25 s, standing 41 and all four in 14 s)
Per trial: damage the carrier took, damage dealt, enemies killed, kite's leases of the carrier.
LONGEST_S at most; over when one side is gone.

The ultralisk is held in place from its spawn on, every step until the trial starts (then
every HOLD_S): the computer gives a new unit an order of its own, and the ultralisk walked up
to 5 map units in the 2 s the hangar fills, toward the carrier or away by the side we started
on (deviation 341: starting top left, it came within the carrier's launch range with the turret
behind it, out of the carrier's reach: 0 damage on and off; the leash's MOVE, 40 west of a
carrier that had not moved, was off the map and refused). `drift`: how far it stood from where
it was first seen when the trial started; over DRIFT_MAX, the trial is not OK (the setup did
not hold). The leash's MOVE stays EDGE inside the playable area; one the game refused is not OK
either.

Verdict: FAIL when a trial did not finish; leash with no interceptor out, no damage or no
leash measured (the test did not test); turrets when kite on never took the carrier, off took
it, or on took as much damage as off; hydras when kite took the carrier; any trial whose
ultralisk drifted, or whose MOVE the game refused. `--matchup leash`, `turrets` or `hydras`:
only those kinds.

Value row: the carrier's damage taken next to the turret, on and off.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.common import find_pathable, spawn, vitality
from scenarios.trials import ArenaSetup, Plan, Spec, Trial, TrialRig, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

U = UnitTypeId
KINDS = ("leash", "turrets", "hydras")
COMPARED = ("turrets",)  # on and off; the others one trial (leash: kite off, hydras: on)
SETTLE_S = 1.0
CLEANUP_S = 1.0
FILL_S = 2.0  # after the spawn: the hangar fills (fast build)
LEASH_GAP = 12.0  # the ultralisk this far east of the carrier (center to center)
MOVE_AFTER = 60.0  # the ultralisk's life + shields lost before the MOVE away
FAR = 40.0  # the MOVE goes this far west (EDGE inside the playable area at most)
EDGE = 2.0
DRIFT_MAX = 1.0  # the ultralisk this far from its spot when the trial starts: not OK
QUIET_S = 3.0  # leash: no life lost this long after the MOVE, beyond QUIET_DISTANCE: over
QUIET_DISTANCE = 18.0
LEASH_LONGEST_S = 30.0
HOLD_S = 0.5
TURRETS_GAP = 19.0  # the carrier this far west of the ultralisk: edge 8.4 from the turret
LAUNCH = 10.25  # where a carrier stops to launch at the ultralisk (center to center, measured)
TURRET_SIDE = 6.0  # the turret this far south of that spot (edge 3.6 of its range 7)
HYDRAS = 4
HYDRA_GAP = 14.0
RETARGET_LOOPS = 8
LONGEST_S = 25.0
RESOLVE_S = 1.0
STRAY_RADIUS = 30.0  # the computer's own units this close to the arena are removed
TRIAL_ENEMIES = frozenset({U.ULTRALISK, U.HYDRALISK})
ULTRALISK_LIFE = 500.0  # life + shields at the spawn (the dealt damage of leash and turrets)


@dataclass
class CarrierTrial(Trial):
    carrier: int = 0
    start_life: float = 0.0
    theirs_life: dict[int, float] = field(default_factory=dict)
    hangar: list[str] = field(default_factory=list)  # "cargo used/max" at the spawn, at the attack
    launch: float = 0.0
    leash: float = 0.0
    out_most: int = 0
    moved_at: float | None = None
    last_damage_at: float | None = None
    last_life: float | None = None
    lease_starts: list[str] = field(default_factory=list)
    samples: list[list[float]] = field(default_factory=list)  # [loop, distance, life, out]
    spot: tuple[float, float] | None = None  # where the ultralisk was first seen
    drift: float = 0.0  # its distance from there when the trial started
    move_result: list[str] = field(default_factory=list)  # the game's answer to the leash MOVE
    ok: bool = False


class CarrierSpec(Spec):
    name = "carrier_kite"
    behavior = "kite"
    race = "protoss"
    trial_type = CarrierTrial
    settle_s = SETTLE_S
    cleanup_s = CLEANUP_S
    duration_s = None
    switch_at = "never"  # kite is switched by kind in setup (leash: off)
    gap_style = "next"
    micro_only = True
    seed = None
    arena = ArenaSetup(keep_map=True)  # what each side sees is not the test
    no_refusals = True  # kite's carrier leases restored the interceptor build too (deviation 362)

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.held_at = -10.0
        self.retarget_at = -RETARGET_LOOPS
        self.over = False
        self.resolving_since: float | None = None
        self.hydra_spot = Point2((0, 0))

    def game_limit_s(self) -> int:
        per = SETTLE_S + FILL_S + max(LEASH_LONGEST_S, LONGEST_S) + RESOLVE_S + CLEANUP_S + 2
        return int(40 + per * len(self.plan))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        for behavior_id, on in bot.copilot.switches.items():
            if on and behavior_id != "kite":
                bot.copilot.queue_switch(behavior_id, False)
        await bot.client.debug_all_resources()  # interceptors cost 15 minerals each
        await bot.client.debug_fast_build()  # the hangar fills at once

    # ------------------------------------------------------------ helpers

    async def _clear_strays(self, rig: TrialRig, bot: CopilotBot) -> None:
        """The computer's own units near the arena (its drones, overlords, larvae): every enemy
        there but the trials' ultralisk and hydralisks (a VeryEasy Zerg makes neither)."""
        assert rig.center is not None
        strays = {
            u.tag
            for u in bot.enemy_units
            if u.type_id not in TRIAL_ENEMIES and u.distance_to(rig.center) < STRAY_RADIUS
        }
        if strays:
            await bot.client.debug_kill_unit(strays)

    def _carrier(self, bot: CopilotBot, trial: CarrierTrial) -> Unit | None:
        return bot.units.find_by_tag(trial.carrier) if trial.carrier else None

    def _theirs(self, bot: CopilotBot, trial: CarrierTrial) -> list[Unit]:
        tags = set(trial.enemies)
        return [u for u in bot.enemy_units if u.tag in tags]

    @staticmethod
    def _cargo(unit: Unit) -> str:
        return f"{unit.cargo_used}/{unit.cargo_max}"

    # ------------------------------------------------------------ the trial

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, CarrierTrial) and rig.center is not None
        if "kite" in bot.copilot.behaviors:
            bot.copilot.queue_switch("kite", trial.on and trial.kind != "leash")
        await self._clear_strays(rig, bot)
        self.over, self.resolving_since = False, None
        here = rig.center
        if trial.kind == "leash":
            await spawn(bot, U.ULTRALISK, Point2((here.x + LEASH_GAP / 2, here.y)), own=False)
            await spawn(bot, U.CARRIER, Point2((here.x - LEASH_GAP / 2, here.y)))
        elif trial.kind == "turrets":
            await spawn(bot, U.ULTRALISK, here, own=False)
            turret = find_pathable(bot, Point2((here.x - LAUNCH, here.y - TURRET_SIDE)))
            await spawn(bot, U.MISSILETURRET, turret, own=False)
            await spawn(bot, U.CARRIER, Point2((here.x - TURRETS_GAP, here.y)))
        else:
            await spawn(bot, U.CARRIER, Point2((here.x - HYDRA_GAP / 2, here.y)))
            self.hydra_spot = Point2((here.x + HYDRA_GAP / 2, here.y))

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, CarrierTrial)
        carriers = rig.own_new(bot, U.CARRIER)
        if not carriers:
            return False
        if not trial.carrier:
            trial.carrier = carriers[0].tag
            trial.hangar.append(self._cargo(carriers[0]))
        if trial.kind != "hydras" and not rig.enemy_new(bot, U.ULTRALISK):
            return False
        # t is game time: FILL_S from the setup (the test review, 2026-12-16: t >= FILL_S waited
        # only in a game's first 2 s; a part after others fought with hangars still filling)
        return t - trial.start >= FILL_S

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, CarrierTrial) and rig.human is not None
        carrier = self._carrier(bot, trial)
        assert carrier is not None
        trial.own = [carrier.tag]
        trial.start_life = vitality(carrier)
        trial.hangar.append(self._cargo(carrier))
        if trial.kind != "hydras":
            target = rig.enemy_new(bot, U.ULTRALISK)[0]
            if trial.spot is not None:
                trial.drift = round(target.position.distance_to(Point2(trial.spot)), 2)
            trial.enemies = [target.tag]
            trial.theirs_life = {target.tag: vitality(target)}
            await rig.human.order([carrier.tag], AbilityId.ATTACK_ATTACK, target.tag)
        else:
            await spawn(bot, U.HYDRALISK, self.hydra_spot, count=HYDRAS, own=False)
            await rig.human.order([carrier.tag], AbilityId.ATTACK_ATTACK, self.hydra_spot)
        self.retarget_at = -RETARGET_LOOPS

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, CarrierTrial)
        if t < 0:
            await self._clear_strays(rig, bot)
            for e in rig.enemy_new(bot, U.ULTRALISK):
                if trial.spot is None:
                    trial.spot = (e.position.x, e.position.y)  # the game's spot for it
                e.hold_position()  # every step from the spawn: the computer's order never lands
            return
        if trial.kind == "hydras" and not trial.enemies:
            fresh = rig.enemy_new(bot, U.HYDRALISK)
            if len(fresh) < HYDRAS:
                return
            trial.enemies = sorted(u.tag for u in fresh)
            trial.theirs_life = {u.tag: vitality(u) for u in fresh}
        await self._clear_strays(rig, bot)
        carrier, theirs = self._carrier(bot, trial), self._theirs(bot, trial)
        for e in theirs:
            trial.theirs_life[e.tag] = vitality(e)
        for tag in trial.enemies:
            if tag not in {e.tag for e in theirs}:
                trial.theirs_life[tag] = 0.0
        self._leases(bot, trial)
        out = len(bot.units(U.INTERCEPTOR))
        trial.out_most = max(trial.out_most, out)
        if trial.kind == "leash":
            await self._leash(rig, bot, trial, carrier, theirs, out, t)
        elif trial.kind == "turrets":
            self._turrets(bot, trial, carrier, theirs, t)
        else:
            self._hydras(bot, trial, carrier, theirs, t)

    async def _leash(
        self,
        rig: TrialRig,
        bot: CopilotBot,
        trial: CarrierTrial,
        carrier: Unit | None,
        theirs: list[Unit],
        out: int,
        t: float,
    ) -> None:
        if bot.time - self.held_at >= HOLD_S:
            self.held_at = bot.time
            for e in theirs:
                e.hold_position()  # the opponent's unit, under debug_control_enemy
        if carrier is None or not theirs:
            self.over = True
            return
        target = theirs[0]
        d = carrier.distance_to(target)
        life = vitality(target)
        trial.samples.append([float(bot.state.game_loop), round(d, 2), round(life, 1), out])
        if out and not trial.launch:
            trial.launch = round(d, 2)
        lost_now = trial.last_life is not None and life < trial.last_life - 0.01
        trial.last_life = life
        if trial.moved_at is None:
            first = trial.samples[0][2]
            if first - life >= MOVE_AFTER and rig.human is not None:
                trial.moved_at = bot.time
                area = bot.game_info.playable_area
                west = Point2((max(carrier.position.x - FAR, area.x + EDGE), carrier.position.y))
                await rig.human.order([carrier.tag], AbilityId.MOVE_MOVE, west)
                trial.move_result = list(rig.human.last_result)
        elif lost_now:
            trial.leash = round(d, 2)
            trial.last_damage_at = bot.time
        quiet_since = trial.last_damage_at or trial.moved_at
        quiet = quiet_since is not None and bot.time - quiet_since >= QUIET_S
        self.over = (quiet and d >= QUIET_DISTANCE) or t >= LEASH_LONGEST_S

    def _turrets(
        self,
        bot: CopilotBot,
        trial: CarrierTrial,
        carrier: Unit | None,
        theirs: list[Unit],
        t: float,
    ) -> None:
        if bot.time - self.held_at >= HOLD_S:
            self.held_at = bot.time
            for e in theirs:
                e.hold_position()  # the opponent's unit, under debug_control_enemy
        self._resolve(bot, carrier is None or not theirs, t)

    def _resolve(self, bot: CopilotBot, over: bool, t: float) -> None:
        if over and self.resolving_since is None:
            self.resolving_since = bot.time
        resolved = self.resolving_since is not None and bot.time - self.resolving_since >= RESOLVE_S
        self.over = resolved or t >= LONGEST_S

    def _hydras(
        self,
        bot: CopilotBot,
        trial: CarrierTrial,
        carrier: Unit | None,
        theirs: list[Unit],
        t: float,
    ) -> None:
        loop = bot.state.game_loop
        if carrier is not None and theirs and loop - self.retarget_at >= RETARGET_LOOPS:
            for e in theirs:
                e.attack(carrier.position)  # the opponent's units, under debug_control_enemy
            self.retarget_at = loop
        self._resolve(bot, carrier is None or not theirs, t)

    def _leases(self, bot: CopilotBot, trial: CarrierTrial) -> None:
        lease = bot.copilot.manager.leases.get(trial.carrier)
        if lease is not None and lease.behavior == "kite":
            key = f"{trial.carrier}@{lease.start_loop}"
            if key not in trial.lease_starts:
                trial.lease_starts.append(key)

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.over

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, CarrierTrial)
        carrier = self._carrier(bot, trial)
        left = vitality(carrier) if carrier is not None else 0.0
        first = 90.0 if trial.kind == "hydras" else ULTRALISK_LIFE  # a hydralisk: 90, no shields
        dealt = sum(first - trial.theirs_life.get(tag, 0.0) for tag in trial.enemies)
        numbers: dict[str, float] = {
            "damage_taken": round(trial.start_life - left, 1),
            "lived": float(carrier is not None),
            "leases": float(len(trial.lease_starts)),
            "out_most": float(trial.out_most),
            "fight_s": round(bot.time - rig.since, 1),
        }
        killed = sum(1 for tag in trial.enemies if trial.theirs_life.get(tag, 0.0) <= 0.0)
        numbers |= {"damage_dealt": round(dealt, 1), "killed": float(killed)}
        taken = bool(trial.lease_starts)
        if trial.kind == "leash":
            numbers |= {"launch": trial.launch, "leash": trial.leash, "drift": trial.drift}
            trial.ok = bool(trial.out_most and trial.launch and trial.leash)
            trial.samples = trial.samples[:: max(1, len(trial.samples) // 80)]
        elif trial.kind == "turrets":
            numbers["drift"] = trial.drift
            trial.ok = taken if trial.on else not taken
        else:
            trial.ok = not taken  # faster than the carrier: it stands and fights
        if trial.drift > DRIFT_MAX:
            trial.notes.append(f"the ultralisk stood {trial.drift:g} from its spot: not held")
            trial.ok = False
        if trial.move_result and any(r != "Success" for r in trial.move_result):
            trial.notes.append(f"the leash MOVE was refused: {trial.move_result}")
            trial.ok = False
        line = ", ".join(f"{k} {v:g}" for k, v in numbers.items())
        print(
            f"[carrier_kite]   {trial.kind} {'on' if trial.on else 'off'}: {line}; hangar "
            f"{' -> '.join(trial.hangar)}{'' if trial.ok else '; NOT OK'}",
            flush=True,
        )
        return numbers

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        await rig.kill_new(bot)  # ours and theirs, what is left of them (no structure)
        turrets = {u.tag for u in bot.enemy_structures(U.MISSILETURRET)}
        if turrets:
            await bot.client.debug_kill_unit(turrets)

    # ------------------------------------------------------------ the verdict

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        done = [t for t in rig.trials if isinstance(t, CarrierTrial) and t.measures]
        if len(done) != len(self.plan):
            problems.append(f"{len(done)} of {len(self.plan)} trials measured")
        for t in done:
            if not t.ok:
                problems.append(f"trial {t.index + 1} ({t.kind} {'on' if t.on else 'off'})")
        on = rig.side("damage_taken", True, "turrets")
        off = rig.side("damage_taken", False, "turrets")
        if on is not None and off is not None and on >= off:
            problems.append(f"turrets: kite on took {on:g} damage, off {off:g}")
        return problems

    def report(self, rig: TrialRig) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for t in rig.trials:
            if isinstance(t, CarrierTrial) and t.measures:
                key = f"{t.kind} {'on' if t.on else 'off'}"
                out[key] = {**t.measures, "hangar": t.hangar}
                if t.kind == "leash":
                    out[key]["samples"] = t.samples
        return {"trials": out}

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [rig.row("carrier damage taken", "damage_taken", "lower", "turrets")]


def spec(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> CarrierSpec:
    """`--trials N`: each kind N times over (turrets: on and off each time)."""
    names = list(KINDS) if matchup in (None, "all") else matchup.split(",")
    unknown = [n for n in names if n not in KINDS]
    if unknown:
        raise ValueError(f"[carrier_kite] unknown {unknown}; there are: {', '.join(KINDS)}")
    plan: Plan = []
    for name in names:
        for _round in range(max(1, trials)):
            plan.append((name != "leash", name))
            if name in COMPARED:
                plan.append((False, name))
    return CarrierSpec(plan)


def run(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> int:
    try:
        played = spec(cfg, trials=trials, matchup=matchup)
    except ValueError as e:
        print(e, flush=True)
        return 2
    return run_trials(cfg, played)
