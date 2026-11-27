"""terran_siege: idle tanks are sieged before roaches reach them (auto_deploy, deviation 185;
first written for auto_siege, deviation 183). Plays Terran on Simple64, unattended, without
realtime; about half a minute of wall time.

Setup (debug): the map is shown (debug_show_map: the vision an army around the tanks would
give; a tank sees 11, less than it shoots sieged). Each trial: TANKS siege tanks at the map
center, idle; ROACHES roaches (the opponent's, under debug_control_enemy) ROACH_GAP away attack
them. A trial ends when one side is dead or after FIGHT_S.
  on    auto_deploy on auto: a tank must be sieged before the first roach gets within
        CONTACT of one (a roach shoots 4: the tanks shot first): stopped (settle_s) or as the
        roaches come into reach
  off   auto_deploy off (--compare): the control, mobile tanks
What auto_siege also did, unsiege when quiet and for your move, is auto_deploy's "on the way"
and "your order" now: scenario terran_deploy.
Rule 3: the game's own list of a tank's abilities has SIEGEMODE_SIEGEMODE (388) when mobile
and UNSIEGE_UNSIEGE (390) when sieged; the sieged tank's weapon range from the game data
(config reach 13, unverified) is recorded.
Checks: sieged_first, better (--compare: the tanks keep more life, or more roaches die),
abilities_listed, no_refusal. Value rows: the tanks' life left, the roaches killed.

A spec of scenarios/trials.py's rig (the code audit, 2026-11-26), in the arena with the map
left shown: a trial's setup spawns the tanks, the settle waits for them (SETTLE_S), the run is
the fight.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import available, mean, refusals, spawn, spawn_spot, weapon_range
from scenarios.terran_rig import TerranSpec
from scenarios.trials import ArenaSetup, Trial, TrialRig, alternating, failed, run_trials

if TYPE_CHECKING:
    from sc2.position import Point2
    from sc2.unit import Unit

    from copilot.bot import CopilotBot

SKILL = "auto_deploy"
MOST = 2  # trials a side
TANKS = 2
ROACHES = 4
ROACH_GAP = 20.0
CONTACT = 5.0  # a roach's range (4) + 1, edge to edge
FIGHT_S = 25.0
SETTLE_S = 1.5
SIEGE = AbilityId.SIEGEMODE_SIEGEMODE.value
UNSIEGE = AbilityId.UNSIEGE_UNSIEGE.value
TANK, SIEGED = UnitTypeId.SIEGETANK, UnitTypeId.SIEGETANKSIEGED


@dataclass
class SiegeTrial(Trial):
    tanks: list[int] = field(default_factory=list)
    sieged_at_contact: int | None = None  # tanks sieged when a roach first got within CONTACT
    contact_s: float | None = None
    roaches_killed: int = 0
    tanks_alive: int | None = None
    tank_life: float | None = None  # life left, all tanks together (dead ones 0)
    sieges: int = 0  # auto_deploy's sieges in this trial (stopped or on the way)


@dataclass
class Results:
    siege_range_data: float | None = None
    mobile_range_data: float | None = None
    siege_listed: bool | None = None
    unsiege_listed: bool | None = None
    stats: dict[str, int] = field(default_factory=dict)
    refusals: dict[str, int] = field(default_factory=dict)
    checks: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class SiegeSpec(TerranSpec):
    name = "terran_siege"
    behavior = SKILL
    trial_type = SiegeTrial
    arena = ArenaSetup(keep_map=True)  # a sieged tank shoots farther than it sees

    def __init__(self, trials: int, compare: bool) -> None:
        self.plan = alternating(trials, compare, "", MOST)
        self.r = Results()
        self.roach_spot: Point2 | None = None
        self.roach_tags: set[int] = set()
        self.dead: set[int] = set()
        self.base_sieges = 0
        self.mine: list[Unit] = []
        self.roaches_seen = True  # a roach of the trial was in this step's observation

    def game_limit_s(self) -> int:
        return int(20 + (FIGHT_S + 4) * len(self.plan) + 30)

    async def on_start(self, rig: TrialRig, bot: CopilotBot) -> None:
        assert rig.center is not None
        self.roach_spot = spawn_spot(bot, rig.center, ROACH_GAP)
        self.r.siege_range_data = weapon_range(bot, SIEGED)
        self.r.mobile_range_data = weapon_range(bot, TANK)

    async def begin(self, rig: TrialRig, bot: CopilotBot) -> bool:
        return bot.time > 1.0

    def observe(self, rig: TrialRig, bot: CopilotBot) -> None:
        self.dead |= set(bot.state.dead_units)

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        await spawn(bot, TANK, rig.center, TANKS)

    def ready(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        tanks = [u for u in bot.units if u.type_id in (TANK, SIEGED)]
        return len(tanks) >= TANKS and t - rig.since > SETTLE_S

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert isinstance(trial, SiegeTrial) and self.roach_spot is not None
        trial.tanks = [u.tag for u in bot.units if u.type_id in (TANK, SIEGED)]
        if self.r.siege_listed is None:
            abilities = await available(bot, trial.tanks[:1])
            self.r.siege_listed = SIEGE in abilities.get(trial.tanks[0], [])
        await spawn(bot, UnitTypeId.ROACH, self.roach_spot, ROACHES, own=False)
        self.roach_tags = set()
        self.base_sieges = self._sieges(bot)

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        if t < 0:
            return
        assert isinstance(trial, SiegeTrial)
        tanks = [u for u in bot.units if u.tag in trial.tanks]
        roaches = bot.enemy_units(UnitTypeId.ROACH)
        self.roach_tags |= {r.tag for r in roaches}
        for r in roaches:
            if tanks:
                r.attack(min(tanks, key=lambda m: m.distance_to(r)).position)
        if trial.sieged_at_contact is None and tanks and roaches:
            gap = min(r.distance_to(k) - r.radius - k.radius for r in roaches for k in tanks)
            if gap <= CONTACT:
                trial.sieged_at_contact = sum(1 for k in tanks if k.type_id == SIEGED)
                trial.contact_s = round(t, 2)
        if self.r.unsiege_listed is None:
            sieged = [k.tag for k in tanks if k.type_id == SIEGED]
            if sieged:
                abilities = await available(bot, sieged[:1])
                self.r.unsiege_listed = UNSIEGE in abilities.get(sieged[0], [])
        self.mine, self.roaches_seen = tanks, bool(roaches)

    def done(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> bool:
        return not self.mine or bool(self.roach_tags and not self.roaches_seen) or t > FIGHT_S

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        assert isinstance(trial, SiegeTrial)
        tanks = self.mine
        trial.roaches_killed = len(self.roach_tags & self.dead)
        trial.tanks_alive = len(tanks)
        trial.tank_life = round(sum(k.health for k in tanks), 1)
        trial.sieges = self._sieges(bot) - self.base_sieges
        return {
            "roaches_killed": float(trial.roaches_killed),
            "tank_life": trial.tank_life,
            "tanks_alive": float(trial.tanks_alive),
        }

    def _sieges(self, bot: CopilotBot) -> int:
        stats = getattr(bot.copilot.behaviors[SKILL], "stats", {})
        return int(stats.get("deploys", 0)) + int(stats.get("engaged", 0))

    async def cleanup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        tags = [u.tag for u in bot.units if u.type_id in (TANK, SIEGED)]
        tags += [u.tag for u in bot.enemy_units]
        if tags:
            await bot.client.debug_kill_unit(tags)

    async def finish(self, rig: TrialRig, bot: CopilotBot) -> None:
        r = self.r
        behavior = bot.copilot.behaviors[SKILL]
        r.stats = dict(getattr(behavior, "stats", {}))
        r.refusals = refusals(bot, SKILL)
        on, off = self.trials(rig, True), self.trials(rig, False)
        r.checks = {
            "sieged_first": bool(on) and all((x.sieged_at_contact or 0) >= 1 for x in on),
            "abilities_listed": bool(r.siege_listed) and bool(r.unsiege_listed),
            "no_refusal": not r.refusals,
        }
        if off:
            r.checks["no_siege_off"] = all(x.sieges == 0 for x in off)
            life = self.life_gain(rig)
            r.checks["better"] = (life is not None and life > 0) or (self.gain(rig) or 0) > 0
        trials = [asdict(t) for t in rig.trials]
        bot.telemetry.emit("terran_siege_results", **asdict(r), trials=trials)

    @staticmethod
    def trials(rig: TrialRig, on: bool) -> list[SiegeTrial]:
        return [t for t in rig.of(on) if isinstance(t, SiegeTrial)]

    def killed(self, rig: TrialRig, on: bool) -> float | None:
        return mean([x.roaches_killed for x in self.trials(rig, on)])

    def life(self, rig: TrialRig, on: bool) -> float | None:
        values = [x.tank_life for x in self.trials(rig, on) if x.tank_life is not None]
        return round(sum(values) / len(values), 1) if values else None

    def life_gain(self, rig: TrialRig) -> float | None:
        a, b = self.life(rig, True), self.life(rig, False)
        return None if a is None or b is None else round(a - b, 1)

    def gain(self, rig: TrialRig) -> float | None:
        a, b = self.killed(rig, True), self.killed(rig, False)
        return None if a is None or b is None else round(a - b, 2)

    def verdict(self, rig: TrialRig) -> list[str]:
        return failed(self.r.checks)

    def report(self, rig: TrialRig) -> dict[str, Any]:
        return {
            "roaches_killed_on": self.killed(rig, True),
            "roaches_killed_off": self.killed(rig, False),
            "gain": self.gain(rig),  # roaches more killed a fight
            "tank_life_on": self.life(rig, True),
            "tank_life_off": self.life(rig, False),
            "life_gain": self.life_gain(rig),  # tank life the siege saves a fight
            "tanks_alive_on": mean([x.tanks_alive or 0 for x in self.trials(rig, True)]),
            "tanks_alive_off": mean([x.tanks_alive or 0 for x in self.trials(rig, False)]),
            "tanks": TANKS,
            "roaches": ROACHES,
            **asdict(self.r),
        }

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        fight = f"{TANKS} idle tanks, {ROACHES} roaches attack"
        return [
            rig.row(f"tank life left ({fight})", "tank_life", "higher"),
            rig.row(f"roaches killed of {ROACHES} ({fight})", "roaches_killed", "higher"),
        ]


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> SiegeSpec:
    """The spec run() plays (also a part of a group: scenarios/together.py)."""
    return SiegeSpec(trials, compare)


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    return run_trials(cfg, spec(cfg, trials=trials, compare=compare))
