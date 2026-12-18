"""armed_first: a unit of ours hitting a harmless enemy switches to an armed one in range
(Steven, 2026-12-15, after his carrier game: "我觉得有时候好像我们的航母优先攻击那些没有杀伤力的
建筑。比如说他们的炮台，应该更优先攻击吧", "照这个改", then "这种打击顺序有可能不光是航母，可能稍微
common 一点"; deviation 312).

One game, unattended, not realtime, in the arena, every micro behavior off but armed_first
(switched trial by trial). The bot plays Protoss and gets 5000 minerals and fast building
(debug) at the start, so a carrier fills its hangar at once. Zerg structures need creep (SC2
made no debug evolution chamber off it, the first run): the trials are at the edge of the
creep of the enemy's main (the arena keeps its hatchery), on the side toward the map's middle.
The spine crawler's spot is SPINE_IN deeper in the creep than the chamber's and SPINE_SIDE to
the side (the side with creep). Each trial spawns our units GAP from the chamber's spot, outside
the creep, side by side (SPACING) and shifted toward the spine's side (SHIFT), so that each is in
range of both; then the enemy evolution chamber (no weapon), and the synthetic human
attack-moves them at the chamber's spot: they stop and hit the chamber, the only enemy there
(the hatchery is out of their range). Once every one of them shows the chamber as its target
(at most ENGAGE_S), the spine crawler is spawned.

  carriers  CARRIERS carriers, on and off: the spine cannot shoot them (Steven's case: it
            shoots the ground army beside them)
  ground    STALKERS stalkers, on and off: the spine shoots them

SC2 itself turns an a-moved unit from the chamber to an armed enemy in its range, after a
while (the runs of 2026-12-15: a carrier about 2 s, a stalker the spine shoots about 0.5 s; a
carrier just out of the spine's range stayed on the chamber 25 s), so off switches too, later.
(A third kind, stalkers with a held zealot of ours nearer the spine as its bait, came out the
same as ground to the hit point: the spine shot the stalkers. Not kept.)

Per trial, from the spine's spawn: `switch_s` (every unit of ours showing the spine as its
target: its attack order's target tag; LONGEST_S when never), `on_harmless_s` (the time each
spent with the chamber as its target, the mean), `chamber_lost` (the chamber's life lost meanwhile),
`spine_dead_s` (LONGEST_S when it lived), `damage_taken` (ours), the leases; and, for the
reliability of a carrier's target tag (its interceptors fight on their own),
`chamber_lost_after_switch`: the chamber's life lost in AFTER_SWITCH_S after every carrier showed
the spine. A trial ends RESOLVE_S after the spine or our units are gone, LONGEST_S at most.

Also `spine_edge_max`: the farthest of ours from the spine when it came (edge to edge; in
range: carriers 8, stalkers 6).

Verdict: FAIL when a trial did not finish; off with a lease; on with no lease or not switched
within SWITCH_MAX_S; carriers: on not killing the spine sooner than off; ground: on killing it
more than GROUND_SLACK_S later than off (the game is quick there itself). `--matchup carriers`
or `ground`.

The report also lists the `armed_types` the game data gives no weapon (rule 3; 2026-12-15: all
but HIGHTEMPLAR).

Value row: seconds until the spine died, on and off, each kind.
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from copilot.micro.strength import ATTACKS
from scenarios.common import spawn, vitality
from scenarios.trials import ArenaSetup, Plan, Spec, Trial, TrialRig, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

U = UnitTypeId
BEHAVIOR = "armed_first"
KINDS = ("carriers", "ground")
SETTLE_S = 1.0
CLEANUP_S = 1.0
FILL_S = 2.0  # carriers: after the spawn, the hangars fill (fast build)
CARRIERS = 2
STALKERS = 4
OURS = {
    "carriers": (U.CARRIER, CARRIERS),
    "ground": (U.STALKER, STALKERS),
}
GAP = {"carriers": 6.0, "ground": 3.5}  # ours this far out from the chamber
SPACING = {"carriers": 2.5, "ground": 1.3}  # ours side by side, this far apart
SHIFT = 1.0  # ...their middle this far toward the spine's side
CHAMBER_IN = 2.0  # the chamber this far inside the creep's edge, toward the hatchery
SPINE_IN = 1.5  # the spine this much deeper in the creep than the chamber...
SPINE_SIDE = 3.5  # ...and this far to the side (clear of the chamber's 3x3)
CREEP_STEP = 0.5  # the creep's edge looked for in these steps, out from the hatchery
ENGAGE_S = 4.0  # the spine comes once every unit shows the chamber, or this long after the a-move
LONGEST_S = 25.0  # after the spine
RESOLVE_S = 1.0
AFTER_SWITCH_S = 3.0
SWITCH_MAX_S = 3.0
GROUND_SLACK_S = 2.0
STRAY_RADIUS = 30.0  # the computer's own units this close to the chamber's spot are removed
TRIAL_STRUCTURES = frozenset({U.EVOLUTIONCHAMBER, U.SPINECRAWLER})


@dataclass
class ArmedTrial(Trial):
    ours: list[int] = field(default_factory=list)
    chamber: int | None = None
    spine: int | None = None
    spine_edge_max: float = 0.0
    a_moved_at: float | None = None
    spine_asked_at: float | None = None
    spine_at: float | None = None  # game time the spine was seen
    life_at_spine: float = 0.0  # ours
    chamber_at_spine: float = 0.0
    chamber_now: float = 0.0
    switched_at: float | None = None
    chamber_at_switch: float | None = None
    chamber_after_switch: float | None = None
    spine_dead_at: float | None = None
    on_harmless: float = 0.0  # unit-seconds with the chamber as the target
    last_t: float | None = None
    lease_starts: list[str] = field(default_factory=list)
    ok: bool = False


class ArmedSpec(Spec):
    name = "armed_first"
    behavior = BEHAVIOR
    race = "protoss"
    trial_type = ArmedTrial
    settle_s = SETTLE_S
    cleanup_s = CLEANUP_S
    duration_s = None
    switch_at = "never"  # armed_first is switched in setup
    gap_style = "next"
    micro_only = True
    seed = None
    arena = ArenaSetup(keep_map=True)  # what each side sees is not the test
    no_refusals = True  # its carriers' restore was refused, NotSupported (deviation 362)

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.over = False
        self.resolving_since: float | None = None
        self.no_weapon: list[str] = []  # armed_types the game data gives no weapon
        # the chamber's spot, the way out of the creep (unit vector) and to the side; the spine's
        self.spot: Point2 | None = None
        self.out = Point2((1.0, 0.0))
        self.side = Point2((0.0, 1.0))
        self.spine_spot: Point2 | None = None
        self.sign = 1.0  # the spine's side

    def game_limit_s(self) -> int:
        per = SETTLE_S + FILL_S + ENGAGE_S + LONGEST_S + RESOLVE_S + CLEANUP_S + 3
        return int(40 + per * len(self.plan))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        for behavior_id, on in bot.copilot.switches.items():
            if on and behavior_id != BEHAVIOR:
                bot.copilot.queue_switch(behavior_id, False)
        await bot.client.debug_all_resources()  # interceptors cost 15 minerals each
        await bot.client.debug_fast_build()  # the hangars fill at once
        units = bot.game_data.units
        for name in bot.copilot.cfg.behaviors.armed_first.armed_types:
            data = units.get(UnitTypeId.__members__[name].value)
            if data is not None and not data._proto.weapons:
                self.no_weapon.append(name)
        print(f"[armed_first] armed_types with no weapon in the data: {self.no_weapon}", flush=True)

    # ------------------------------------------------------------ helpers

    @staticmethod
    def _own(bot: CopilotBot, tags: list[int]) -> list[Unit]:
        wanted = set(tags)
        return [u for u in bot.units if u.tag in wanted]

    @staticmethod
    def _structure(bot: CopilotBot, tag: int | None) -> Unit | None:
        if tag is None:
            return None
        return next((s for s in bot.enemy_structures if s.tag == tag), None)

    @staticmethod
    def _target(unit: Unit) -> int | None:
        """Its attack order's target tag (as copilot/micro/behaviors/armed_first.py reads it)."""
        for o in unit._proto.orders:
            if o.ability_id in ATTACKS:
                return o.target_unit_tag or None
        return None

    async def _clear_strays(self, bot: CopilotBot) -> None:
        """The computer's own units near the trials (its larvae, drones, overlords...)."""
        assert self.spot is not None
        strays = {u.tag for u in bot.enemy_units if u.distance_to(self.spot) < STRAY_RADIUS}
        if strays:
            await bot.client.debug_kill_unit(strays)

    def _place(self, rig: TrialRig, bot: CopilotBot) -> Point2:
        """The chamber's spot: CHAMBER_IN inside the edge of the hatchery's creep, on the line
        from the hatchery to the map's middle (once)."""
        if self.spot is not None:
            return self.spot
        assert rig.center is not None
        halls = bot.enemy_structures(U.HATCHERY)
        hall = halls.closest_to(rig.center).position if halls else bot.enemy_start_locations[0]
        dx, dy = rig.center.x - hall.x, rig.center.y - hall.y
        n = math.hypot(dx, dy) or 1.0
        self.out = Point2((dx / n, dy / n))
        self.side = Point2((-self.out.y, self.out.x))
        r = 3.0
        while r < 25.0 and bot.has_creep(hall + self.out * (r + CREEP_STEP)):
            r += CREEP_STEP
        self.spot = hall + self.out * (r - CHAMBER_IN)
        self.spine_spot = self._spine_spot(bot)
        print(
            f"[armed_first] creep to {r:g} from the hatchery at {hall}: chamber at "
            f"{self.spot.rounded}, spine at {self.spine_spot.rounded}",
            flush=True,
        )
        return self.spot

    def _spine_spot(self, bot: CopilotBot) -> Point2:
        """SPINE_IN deeper and SPINE_SIDE to the side of the chamber: the side with creep."""
        assert self.spot is not None
        deeper = self.spot - self.out * SPINE_IN
        for sign in (1.0, -1.0):
            at = deeper + self.side * (SPINE_SIDE * sign)
            corners = [at + Point2((x, y)) for x in (-0.9, 0.9) for y in (-0.9, 0.9)]
            if all(bot.has_creep(c) for c in corners):
                self.sign = sign
                return at
        return deeper + self.side * SPINE_SIDE

    def _ours_spots(self, kind: str) -> list[Point2]:
        """Side by side GAP out from the chamber, shifted toward the spine's side."""
        assert self.spot is not None
        _, count = OURS[kind]
        middle = self.spot + self.out * GAP[kind] + self.side * (SHIFT * self.sign)
        return [middle + self.side * (SPACING[kind] * (i - (count - 1) / 2)) for i in range(count)]

    # ------------------------------------------------------------ the trial

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, ArmedTrial)
        if BEHAVIOR in bot.copilot.behaviors:
            bot.copilot.queue_switch(BEHAVIOR, trial.on)
        spot = self._place(rig, bot)
        await self._clear_strays(bot)
        self.over, self.resolving_since = False, None
        assert spot is not None
        kind, _ = OURS[trial.kind]
        for at in self._ours_spots(trial.kind):
            await spawn(bot, kind, at)

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        assert isinstance(trial, ArmedTrial)
        kind, count = OURS[trial.kind]
        ours = rig.own_new(bot, kind)
        if len(ours) < count:
            return False
        trial.ours = sorted(u.tag for u in ours)
        # t is game time: FILL_S from the setup (the test review, 2026-12-16: t >= FILL_S waited
        # only in a game's first 2 s; a part after others fought with hangars still filling)
        return t - trial.start >= (FILL_S if trial.kind == "carriers" else 0.0)

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, ArmedTrial) and rig.human is not None
        assert self.spot is not None
        await spawn(bot, U.EVOLUTIONCHAMBER, self.spot, own=False)
        trial.own = list(trial.ours)
        await rig.human.order(trial.ours, AbilityId.ATTACK_ATTACK, self.spot)
        trial.a_moved_at = bot.time

    async def _spawn_spine(self, bot: CopilotBot, trial: ArmedTrial) -> None:
        assert self.spine_spot is not None
        await spawn(bot, U.SPINECRAWLER, self.spine_spot, own=False)
        trial.spine_asked_at = bot.time

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, ArmedTrial)
        await self._clear_strays(bot)
        if t < 0:
            return
        self._leases(bot, trial)
        new = [s for s in bot.enemy_structures if s.tag not in rig.enemy_known]
        if trial.chamber is None:
            chambers = [s for s in new if s.type_id == U.EVOLUTIONCHAMBER]
            if not chambers:
                return
            trial.chamber = chambers[0].tag
        chamber = self._structure(bot, trial.chamber)
        ours = self._own(bot, trial.ours)
        if trial.spine_asked_at is None:
            on_it = bool(ours) and all(self._target(u) == trial.chamber for u in ours)
            waited = trial.a_moved_at is not None and bot.time - trial.a_moved_at >= ENGAGE_S
            if chamber is not None and (on_it or waited):
                await self._spawn_spine(bot, trial)
            return
        if trial.spine is None:
            spines = [s for s in new if s.type_id == U.SPINECRAWLER]
            if not spines:
                return
            trial.spine = spines[0].tag
            trial.spine_at = bot.time
            trial.last_t = bot.time
            trial.life_at_spine = sum(vitality(u) for u in ours)
            trial.chamber_at_spine = vitality(chamber) if chamber is not None else 0.0
            trial.spine_edge_max = max(
                (u.distance_to(spines[0]) - u.radius - spines[0].radius for u in ours),
                default=0.0,
            )
        assert trial.spine_at is not None and trial.last_t is not None
        spine = self._structure(bot, trial.spine)
        trial.chamber_now = vitality(chamber) if chamber is not None else 0.0
        if trial.spine_dead_at is None:
            dt = bot.time - trial.last_t
            on_chamber = sum(1 for u in ours if self._target(u) == trial.chamber)
            trial.on_harmless += dt * on_chamber / max(1, len(trial.ours))
        trial.last_t = bot.time
        if spine is None and trial.spine_dead_at is None:
            trial.spine_dead_at = bot.time
        if (
            trial.switched_at is None
            and spine is not None
            and ours
            and all(self._target(u) == trial.spine for u in ours)
        ):
            trial.switched_at = bot.time
            trial.chamber_at_switch = trial.chamber_now
        if (
            trial.switched_at is not None
            and trial.chamber_after_switch is None
            and (bot.time - trial.switched_at >= AFTER_SWITCH_S or chamber is None)
        ):
            trial.chamber_after_switch = trial.chamber_now
        over = not ours or spine is None
        if over and self.resolving_since is None:
            self.resolving_since = bot.time
        resolved = self.resolving_since is not None and bot.time - self.resolving_since >= RESOLVE_S
        self.over = resolved or bot.time - trial.spine_at >= LONGEST_S

    def _leases(self, bot: CopilotBot, trial: ArmedTrial) -> None:
        for tag in trial.ours:
            lease = bot.copilot.manager.leases.get(tag)
            if lease is not None and lease.behavior == BEHAVIOR:
                key = f"{tag}@{lease.start_loop}"
                if key not in trial.lease_starts:
                    trial.lease_starts.append(key)

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return self.over or t >= ENGAGE_S + LONGEST_S + 5.0  # no chamber or spine came

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, ArmedTrial)
        if trial.spine_at is None:
            print(f"[armed_first]   {trial.kind}: the spine never came; NOT OK", flush=True)
            return {}
        ours = self._own(bot, trial.ours)
        left = sum(vitality(u) for u in ours)
        since = trial.spine_at

        def seconds(at: float | None) -> float:
            return round(at - since, 1) if at is not None else LONGEST_S

        numbers: dict[str, float] = {
            "switch_s": seconds(trial.switched_at),
            "on_harmless_s": round(trial.on_harmless, 1),
            "chamber_lost": round(trial.chamber_at_spine - trial.chamber_now, 1),
            "spine_dead_s": seconds(trial.spine_dead_at),
            "damage_taken": round(trial.life_at_spine - left, 1),
            "spine_edge_max": round(trial.spine_edge_max, 1),
            "lived": float(len(ours)),
            "leases": float(len(trial.lease_starts)),
        }
        if trial.chamber_at_switch is not None and trial.chamber_after_switch is not None:
            lost = trial.chamber_at_switch - trial.chamber_after_switch
            numbers["chamber_lost_after_switch"] = round(lost, 1)
        taken = bool(trial.lease_starts)
        if trial.on:
            trial.ok = taken and numbers["switch_s"] <= SWITCH_MAX_S
        else:
            trial.ok = not taken
        line = ", ".join(f"{k} {v:g}" for k, v in numbers.items())
        print(
            f"[armed_first]   {trial.kind} {'on' if trial.on else 'off'}: {line}"
            f"{'' if trial.ok else '; NOT OK'}",
            flush=True,
        )
        return numbers

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, ArmedTrial)
        await rig.kill_new(bot)  # ours and theirs, what is left of them
        left = {
            s.tag
            for s in bot.enemy_structures
            if s.tag not in rig.enemy_known and s.type_id in TRIAL_STRUCTURES
        }
        if left:
            await bot.client.debug_kill_unit(left)

    # ------------------------------------------------------------ the verdict

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        done = [t for t in rig.trials if isinstance(t, ArmedTrial) and t.measures]
        if len(done) != len(self.plan):
            problems.append(f"{len(done)} of {len(self.plan)} trials measured")
        for t in done:
            if not t.ok:
                problems.append(f"trial {t.index + 1} ({t.kind} {'on' if t.on else 'off'})")
        for kind in KINDS:
            on = rig.side("spine_dead_s", True, kind)
            off = rig.side("spine_dead_s", False, kind)
            if on is None or off is None:
                continue
            late = on >= off if kind == "carriers" else on > off + GROUND_SLACK_S
            if late:
                problems.append(f"{kind}: the spine died at {on:g} s on, {off:g} s off")
        return problems

    def report(self, rig: TrialRig) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for t in rig.trials:
            if isinstance(t, ArmedTrial) and t.measures:
                out[f"{t.kind} {'on' if t.on else 'off'}"] = dict(t.measures)
        return {"trials": out, "armed_types_without_weapon": list(self.no_weapon)}

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [
            rig.row(f"{kind}: seconds until the spine died", "spine_dead_s", "lower", kind)
            for kind in KINDS
            if rig.of(True, kind) and rig.of(False, kind)
        ]


def spec(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> ArmedSpec:
    """`--trials N`: each kind N times over, on and off each time."""
    names = list(KINDS) if matchup in (None, "all") else matchup.split(",")
    unknown = [n for n in names if n not in KINDS]
    if unknown:
        raise ValueError(f"[armed_first] unknown {unknown}; there are: {', '.join(KINDS)}")
    plan: Plan = []
    for name in names:
        for _round in range(max(1, trials)):
            plan.append((True, name))
            plan.append((False, name))
    return ArmedSpec(plan)


def run(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> int:
    try:
        played = spec(cfg, trials=trials, matchup=matchup)
    except ValueError as e:
        print(e, flush=True)
        return 2
    return run_trials(cfg, played)
