"""air_moving: which flying units fire while they move? (Steven, 2026-12-10: "我们的大和炮这样的兵
种是放风筝的吗？有些空中的单位，因为它们可以边跑边打"; deviation 240.) A measurement, in the
investigate suite: kite and low_hp_retreat send a flyer a MOVE, and whether it keeps shooting
on that MOVE decides how they treat it (`behaviors.kite.air_fire_moving`).

One game, unattended, not realtime, in the arena, every micro behavior off (nothing of the
copilot moves a unit). Each trial is one of our flying units and one enemy target that cannot
shoot air (an ultralisk on the ground, an overlord in the air), held in place
(debug_control_enemy, hold position every HOLD_S):

  move   the synthetic human gives one MOVE and queues the rest: an octagon round the target
         (LAPS laps) whose corners are RING_EDGE inside the unit's range against it, edge to
         edge (the game data's range, burnysc2's ground_range or air_range), so the unit is in
         range all the way round and never stops; MOVE_S long
  away   (the kind NAME/away) a MOVE straight out to the range's end and a queued one back
         in, again and again (AWAY_LEGS legs): shots fired on the legs out are firing while
         retreating
  stand  then an attack on the target (an A-click on it), STAND_S: the unit can shoot it

Each step: the unit's position, its weapon_cooldown (game loops; the observation's, own units
only) and the target's life + shields. A shot is a step where the cooldown went up; a shot
while moving is one where the unit moved at least MOVED_PER_LOOP a loop since the last step
(it did not stop to fire), and on the legs out (away) one where it got farther from the target.
Per trial: shots and damage moving, shots and damage standing, distance flown. A measurement:
the numbers are the result (`fire_moving`: the kinds that hit the target on the move). Verdict:
FAIL when a trial was not measured or a unit never fired standing (the test did not test),
else PASS. `--matchup a,b`: only these kinds (default: every subject, ring and away).

The game data of every flyer tried is in the report too (`data`): its weapons (target type,
range, cooldown in game seconds at "faster", damage x attacks) and speed (rule 3).
"""  # noqa: RUF002 (his words, with their full-width punctuation)

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.config import Config
from scenarios.common import ENERGY, spawn, vitality
from scenarios.trials import ArenaSetup, Plan, Spec, Trial, TrialRig, run_trials

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

U = UnitTypeId
# kind -> (our flyer, the enemy target): ground targets for a ground weapon, air for air only
SUBJECTS: dict[str, tuple[UnitTypeId, UnitTypeId]] = {
    "battlecruiser": (U.BATTLECRUISER, U.ULTRALISK),
    "battlecruiser_air": (U.BATTLECRUISER, U.OVERLORD),
    "phoenix": (U.PHOENIX, U.OVERLORD),
    "viking": (U.VIKINGFIGHTER, U.OVERLORD),
    "mutalisk": (U.MUTALISK, U.ULTRALISK),
    "banshee": (U.BANSHEE, U.ULTRALISK),
    "voidray": (U.VOIDRAY, U.ULTRALISK),
    "corruptor": (U.CORRUPTOR, U.OVERLORD),
    "liberator": (U.LIBERATOR, U.OVERLORD),
    "tempest": (U.TEMPEST, U.ULTRALISK),
    "carrier": (U.CARRIER, U.ULTRALISK),
    "oracle": (U.ORACLE, U.ULTRALISK),
    "broodlord": (U.BROODLORD, U.ULTRALISK),
}
BEAM_ON = AbilityId.BEHAVIOR_PULSARBEAMON  # the oracle's weapon needs it (2375)
FAR = 14.0  # the target this far east of the middle: room for the ring
RING_EDGE = 1.0  # the ring's corners this far inside the range (edge to edge)
LAPS = 2
AWAY_LEGS = 10
AWAY = "/away"  # a kind NAME/away: the legs out and in
AWAY_IN = 0.8  # away: the legs in end this far from the target, edge to edge
SETTLE_S = 1.0
MOVE_S = 5.0
STAND_S = 2.5
HOLD_S = 1.0
MOVED_PER_LOOP = 0.05  # map units a game loop: moving (a stopped unit drifts less)
COOLDOWN_UP = 0.5  # game loops: the cooldown went up this much, a shot


@dataclass
class MovingTrial(Trial):
    subject: str = ""
    weapon_range: float = 0.0
    shots_moving: int = 0
    shots_out: int = 0  # away: on the legs out
    shots_stopped: int = 0  # during the move phase, while it was not moving
    damage_moving: float = 0.0
    shots_standing: int = 0
    damage_standing: float = 0.0
    flown: float = 0.0
    samples: list[list[float]] = field(default_factory=list)  # loop, x, y, cooldown, target


def weapons(bot: CopilotBot, kind: UnitTypeId) -> dict[str, Any]:
    """The game data's weapons and speed of a unit type, and burnysc2's reading of them."""
    data = bot.game_data.units[kind.value]
    rows = []
    for w in data._proto.weapons:
        rows.append(
            {
                "target": {1: "ground", 2: "air", 3: "any"}.get(int(w.type), int(w.type)),
                "range": round(w.range, 2),
                "cooldown_s": round(w.speed / 1.4, 3),  # the data's is at "normal" speed
                "damage": round(w.damage, 1),
                "attacks": int(w.attacks),
            }
        )
    return {
        "weapons": rows,
        "speed": round(data._proto.movement_speed * 1.4, 2),
    }


class MovingSpec(Spec):
    name = "air_moving"
    behavior = "kite"  # not switched (switch_at never): every micro behavior is off
    race = "terran"
    trial_type = MovingTrial
    settle_s = SETTLE_S
    duration_s = MOVE_S + STAND_S
    switch_at = "never"
    gap_style = "next"
    micro_only = True
    arena = ArenaSetup(keep_map=True)  # the target in sight from the start (a phoenix sees 10)

    def __init__(self, plan: Plan) -> None:
        self.plan = plan
        self.data: dict[str, Any] = {}
        self.held_at = -10.0
        self.last: dict[str, float] = {}
        self.attacked = False

    def game_limit_s(self) -> int:
        return int(30 + (SETTLE_S + MOVE_S + STAND_S + 1.0 + 2.0) * len(self.plan))

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        for behavior_id, on in bot.copilot.switches.items():
            if on:
                bot.copilot.queue_switch(behavior_id, False)
        for _, kind in self.plan:
            ours = SUBJECTS[subject(kind)][0]
            self.data[ours.name] = weapons(bot, ours)

    def target_spot(self, rig: TrialRig) -> Point2:
        assert rig.center is not None
        return Point2((rig.center.x + FAR / 2, rig.center.y))

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, MovingTrial)
        ours, theirs = SUBJECTS[subject(trial.kind)]
        trial.subject = ours.name
        spot = self.target_spot(rig)
        await spawn(bot, theirs, spot, own=False)
        await spawn(bot, ours, Point2((spot.x - 12.0, spot.y)))
        self.last = {}
        self.attacked = False

    def pair(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> tuple[Unit | None, Unit | None]:
        """The trial's flyer and target, by type (the computer's hatchery makes larvae and a
        drone meanwhile: new enemy units too)."""
        ours, theirs = SUBJECTS[subject(trial.kind)]
        mine = rig.own_new(bot, ours)
        target = rig.enemy_new(bot, theirs)
        return (mine[0] if mine else None, target[0] if target else None)

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        unit, target = self.pair(rig, bot, trial)
        return unit is not None and target is not None

    def reach(self, unit: Unit, target: Unit) -> float:
        """The unit's range against the target (game data), center to center."""
        weapon = unit.air_range if target.is_flying else unit.ground_range
        return weapon + unit.radius + target.radius

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, MovingTrial) and rig.human is not None
        unit, target = self.pair(rig, bot, trial)
        assert unit is not None and target is not None
        trial.own, trial.enemies = [unit.tag], [target.tag]
        trial.weapon_range = unit.air_range if target.is_flying else unit.ground_range
        if unit.type_id == U.ORACLE:
            await bot.client.debug_set_unit_value([unit.tag], ENERGY, 200)
            await rig.human.order([unit.tag], BEAM_ON)
        reach = self.reach(unit, target)
        c = target.position
        points: list[Point2] = []
        if trial.kind.endswith(AWAY):
            near = AWAY_IN + unit.radius + target.radius
            out = Point2((c.x - reach + 0.3, c.y))
            back = Point2((c.x - near, c.y))
            points = [out if i % 2 == 0 else back for i in range(AWAY_LEGS)]
        else:
            ring = max(reach - RING_EDGE, unit.radius + target.radius + 0.5)
            start = math.atan2(unit.position.y - c.y, unit.position.x - c.x)
            for i in range(1, 8 * LAPS + 1):
                a = start + i * math.pi / 4
                points.append(Point2((c.x + ring * math.cos(a), c.y + ring * math.sin(a))))
        queue = unit.type_id == U.ORACLE  # after the beam
        for i, p in enumerate(points):
            await rig.human.order([unit.tag], AbilityId.MOVE_MOVE, p, queue=queue or i > 0)

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert isinstance(trial, MovingTrial) and rig.human is not None
        if bot.time - self.held_at >= HOLD_S:
            self.held_at = bot.time
            for e in bot.enemy_units:
                if e.tag not in rig.enemy_known:
                    e.hold_position()  # the opponent's unit, under debug_control_enemy
        if t < 0 or not trial.own:
            return
        unit = bot.units.find_by_tag(trial.own[0])
        target = bot.enemy_units.find_by_tag(trial.enemies[0])
        if unit is None or target is None:
            return
        loop = float(bot.state.game_loop)
        cool = float(unit._proto.weapon_cooldown)
        life = vitality(target)
        x, y = unit.position.x, unit.position.y
        moving_phase = t < MOVE_S
        if not moving_phase and not self.attacked:
            self.attacked = True
            await rig.human.order([unit.tag], AbilityId.ATTACK_ATTACK, target.tag)
        trial.samples.append([loop, round(x, 2), round(y, 2), round(cool, 1), round(life, 1)])
        last = self.last
        if last:
            dt = max(1.0, loop - last["loop"])
            moved = math.hypot(x - last["x"], y - last["y"])
            fired = cool > last["cool"] + COOLDOWN_UP
            lost = max(0.0, last["life"] - life)
            out = target.distance_to(Point2((x, y))) > target.distance_to(
                Point2((last["x"], last["y"]))
            )
            if moving_phase:
                trial.flown += moved
                trial.damage_moving += lost
                on_the_move = moved / dt >= MOVED_PER_LOOP
                if fired and on_the_move:
                    trial.shots_moving += 1
                    trial.shots_out += out
                elif fired:
                    trial.shots_stopped += 1
            else:
                trial.damage_standing += lost
                trial.shots_standing += fired
        self.last = {"loop": loop, "x": x, "y": y, "cool": cool, "life": life}

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, MovingTrial)
        trial.damage_moving = round(trial.damage_moving, 1)
        trial.damage_standing = round(trial.damage_standing, 1)
        trial.flown = round(trial.flown, 1)
        print(
            f"[air_moving]   {trial.subject} ({trial.kind}): moving "
            f"{trial.shots_moving} shots ({trial.shots_out} out, {trial.shots_stopped} stopped) "
            f"{trial.damage_moving:g} damage, flew {trial.flown:g}; standing "
            f"{trial.shots_standing} shots {trial.damage_standing:g} damage",
            flush=True,
        )
        return {
            "shots_moving": float(trial.shots_moving),
            "shots_out": float(trial.shots_out),
            "damage_moving": trial.damage_moving,
            "shots_standing": float(trial.shots_standing),
            "damage_standing": trial.damage_standing,
            "flown": trial.flown,
        }

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        done = [t for t in rig.trials if isinstance(t, MovingTrial) and t.measures]
        if len(done) != len(self.plan):
            problems.append(f"{len(done)} of {len(self.plan)} trials measured")
        for t in done:
            if not t.damage_standing and not t.shots_standing:
                problems.append(f"{t.kind}: never fired standing (the test did not test)")
        return problems

    def report(self, rig: TrialRig) -> dict[str, Any]:
        rows = {}
        for t in rig.trials:
            if isinstance(t, MovingTrial) and t.measures:
                rows[t.kind] = {**t.measures, "range": t.weapon_range}
                t.samples = t.samples[:: max(1, len(t.samples) // 60)]  # the report stays small
        fires = sorted(k for k, m in rows.items() if m["damage_moving"] > 0 and m["shots_moving"])
        return {"data": self.data, "results": rows, "fire_moving": fires}


def subject(kind: str) -> str:
    return kind.removesuffix(AWAY)


def spec(cfg: Config, *, trials: int = 1, matchup: str | None = None, **_: object) -> MovingSpec:
    every = [n for name in SUBJECTS for n in (name, name + AWAY)]
    names = every if matchup in (None, "all") else matchup.split(",")
    unknown = [n for n in names if subject(n) not in SUBJECTS]
    if unknown:
        raise ValueError(f"[air_moving] unknown {unknown}; there are: {', '.join(every)}")
    return MovingSpec([(True, name) for name in names for _ in range(max(1, trials))])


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
