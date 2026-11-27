"""protoss_shield: Guardian Shield when the army is shot by ranged units, never for melee, and one
sentry per spot (auto_shield, P16). Plays Protoss on Simple64, unattended, without realtime;
about 30 s of wall time.

Setup (debug): two sentries (100 energy) and four stalkers in the middle of the map.
  melee   four zerglings (the opponent's, under debug_control_enemy) attack them for MELEE_S:
          no sentry may cast (zerglings are melee: the shield does nothing against them).
  ranged  the leftovers are removed; the synthetic human attack-moves the army toward six
          marines that open fire. One sentry must cast (GUARDIANSHIELD on our units) within
          SHIELD_SLACK_S of the first hit; the other may cast within ONE_CAST_S only for
          other units (one shield per spot: auto_shield's rule): farther than RADIUS from
          every sentry that cast before, at its cast. The sentry that cast first must still
          carry the human's order (the cast is instant and keeps it: restore keep is right).
Checks: melee_none, shielded, one_per_spot, order_kept, no_refusal. In the shared arena
(scenarios/arena.py, 2026-11-26) the second sentry cast too, 4.4 s after the first: "exactly
one", the check before, flipped with the timing (the arena's how-to says so). `casts` records
each cast, the earlier casters still alive (a dead sentry's shield is gone with it) and the
distance to the nearest of them: a second shield for the same units fails.

--compare (the value suite, 2026-11-26; the rig: scenarios/trials.py, with protoss_casts.py's
CastSpec): instead, trials with
auto_shield on and off alternating. Each: SENTRIES sentries (100 energy) and STALKERS stalkers hold
position at the center, MARINES marines attack-move at them from COMPARE_GAP for COMPARE_S. The
measure: the life and shields our units lost, and how many died. Checks: the sentry can cast
GUARDIANSHIELD_GUARDIANSHIELD (rule 3, asked in the game); with it on we lose clearly less.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import ENERGY, HitWatch, acquires, find_pathable, has_buff, spawn
from scenarios.protoss_casts import HOLD, CastSpec, life, offset
from scenarios.synthetic_human import SyntheticHuman
from scenarios.trials import (
    ArenaSetup,
    Trial,
    TrialRig,
    alternating,
    run_scenario,
    run_trials,
    versus,
)

if TYPE_CHECKING:
    from sc2.position import Point2

    from copilot.bot import CopilotBot

SENTRIES = 2
STALKERS = 4
ZERGLINGS = 4
MARINES = 6
ENEMY_GAP = 9.0
MELEE_S = 6.0
SHIELD_SLACK_S = 2.5
ONE_CAST_S = 6.0
RADIUS = 4.5  # the shield's (auto_shield's radius, unverified)
RANGED_S = 20.0
SHIELDED = BuffId.GUARDIANSHIELD.value
ATTACK = AbilityId.ATTACK_ATTACK


@dataclass
class Results:
    melee_casts: int = 0
    melee_buff_seen: bool = False
    first_hit_s: float | None = None
    shielded_after_s: float | None = None
    ranged_casts: int = 0
    # each cast in the ranged phase: when (s after the marines came), which sentry, how many
    # that cast before it are alive, and how far it stood from the nearest of them (None: none)
    casts: list[dict[str, Any]] = field(default_factory=list)
    caster: int | None = None
    caster_orders_before: list[int] = field(default_factory=list)
    caster_orders_after: list[int] = field(default_factory=list)
    checks: dict[str, bool] = field(default_factory=dict)
    ledger: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class ShieldScenario:
    def __init__(self) -> None:
        self.r = Results()
        self.phase = "settle"
        self.since = 0.0
        self.finished = False
        self.center: Point2 | None = None
        self.human: SyntheticHuman | None = None
        self.watch = HitWatch()
        self.base_casts = 0
        self.orders: dict[int, list[int]] = {}  # sentry tag -> its order ids last step
        self.energy: dict[int, float] = {}  # sentry tag -> its energy last step
        self.ranged_at = 0.0

    async def on_start(self, bot: CopilotBot) -> None:
        self.human = SyntheticHuman(bot)
        await bot.client.debug_control_enemy()
        self.center = find_pathable(bot, bot.game_info.map_center)
        await spawn(bot, UnitTypeId.SENTRY, self.center, SENTRIES)
        await spawn(bot, UnitTypeId.STALKER, self.center, STALKERS)

    def army(self, bot: CopilotBot) -> list[Any]:
        return [u for u in bot.units if u.type_id in (UnitTypeId.SENTRY, UnitTypeId.STALKER)]

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished or self.center is None:
            return
        t = bot.time
        army = self.army(bot)
        sentries = [u for u in army if u.type_id == UnitTypeId.SENTRY]
        enemy_at = self.center.towards(bot.game_info.map_center.offset((20, 0)), ENEMY_GAP)
        if self.phase == "settle":
            if len(sentries) == SENTRIES and t > 1.0:
                await bot.client.debug_set_unit_value([s.tag for s in sentries], ENERGY, 100)
                await spawn(bot, UnitTypeId.ZERGLING, enemy_at, ZERGLINGS, own=False)
                self.base_casts = acquires(bot, "auto_shield")
                self.phase, self.since = "melee", t
            return
        if self.phase == "melee":
            for ling in bot.enemy_units(UnitTypeId.ZERGLING):
                ling.attack(self.center)
            if any(has_buff(u, SHIELDED) for u in army):
                self.r.melee_buff_seen = True
            if t - self.since > MELEE_S:
                self.r.melee_casts = acquires(bot, "auto_shield") - self.base_casts
                leftovers = [u.tag for u in bot.enemy_units]
                if leftovers:
                    await bot.client.debug_kill_unit(leftovers)
                await bot.client.debug_set_unit_value([s.tag for s in sentries], ENERGY, 100)
                self.phase, self.since = "pause", t
            return
        if self.phase == "pause":
            if t - self.since > 2.0:  # the copilot's hit window (1.5 s) runs out
                await spawn(bot, UnitTypeId.MARINE, enemy_at, MARINES, own=False)
                assert self.human is not None
                await self.human.order(
                    [u.tag for u in army], ATTACK, enemy_at.towards(self.center, -4)
                )
                self.base_casts = acquires(bot, "auto_shield")
                self.watch = HitWatch()
                self.phase, self.since, self.ranged_at = "ranged", t, t
            return
        if self.phase == "ranged":
            for m in bot.enemy_units(UnitTypeId.MARINE):
                m.attack(self.center)
            marines = bot.enemy_units(UnitTypeId.MARINE)
            self.watch.observe(
                army, t, lambda u: bool(marines) and marines.closest_distance_to(u) <= 8
            )
            if self.watch.first_hit is not None and self.r.first_hit_s is None:
                self.r.first_hit_s = round(self.watch.first_hit - self.since, 2)
            if self.r.shielded_after_s is None and any(has_buff(u, SHIELDED) for u in army):
                hit = self.watch.first_hit if self.watch.first_hit is not None else t
                self.r.shielded_after_s = round(t - hit, 2)
                cast = [s for s in sentries if s.energy < 90]
                if cast:
                    self.r.caster = cast[0].tag
                    self.r.caster_orders_before = self.orders.get(cast[0].tag, [])
                self.since = t
            if self.r.caster is not None:
                caster = bot.units.find_by_tag(self.r.caster)
                if caster is not None and t - self.since < 1.0:
                    self.r.caster_orders_after = [o.ability_id for o in caster._proto.orders]
            self.orders = {s.tag: [o.ability_id for o in s._proto.orders] for s in sentries}
            self._casts(sentries, t)
            done = self.r.shielded_after_s is not None and t - self.since > ONE_CAST_S
            if done or t - self.since > RANGED_S or not army:
                await self._end(bot)
            return

    def _casts(self, sentries: list[Any], t: float) -> None:
        """A sentry whose energy dropped by a cast's worth cast: where, from the earlier ones."""
        by_tag = {s.tag: s for s in sentries}
        for s in sentries:
            before = self.energy.get(s.tag)
            if before is not None and before - s.energy >= 50:
                earlier = [by_tag[c["tag"]] for c in self.r.casts if c["tag"] in by_tag]
                gap = min((s.distance_to(e) for e in earlier), default=None)
                self.r.casts.append(
                    {
                        "t": round(t - self.ranged_at, 2),
                        "tag": s.tag,
                        "first": not self.r.casts,
                        "earlier_alive": len(earlier),  # a dead one's shield is gone with it
                        "from_earlier": None if gap is None else round(float(gap), 2),
                    }
                )
        self.energy = {s.tag: s.energy for s in sentries}

    async def _end(self, bot: CopilotBot) -> None:
        r = self.r
        r.ranged_casts = acquires(bot, "auto_shield") - self.base_casts
        r.ledger = bot.copilot.ledger.stats.as_dict()
        attack = ATTACK.value
        r.checks = {
            "melee_none": r.melee_casts == 0 and not r.melee_buff_seen,
            "shielded": r.shielded_after_s is not None and r.shielded_after_s <= SHIELD_SLACK_S,
            "one_per_spot": r.ranged_casts >= 1
            and all(c["from_earlier"] is None or c["from_earlier"] > RADIUS for c in r.casts),
            "order_kept": attack in r.caster_orders_after,  # the human's attack-move, still there
            "no_refusal": r.ledger.get("refused", 0) == 0,
        }
        bot.telemetry.emit("protoss_shield_results", **asdict(r))
        self.finished = True
        await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        checks = {**self.r.checks, "finished": self.finished, "no_error": error is None}
        verdict = "PASS" if all(checks.values()) else "FAIL"
        return {
            "scenario": "protoss_shield",
            "verdict": verdict,
            **asdict(self.r),
            "checks": checks,
            "game_error": error,
        }


COMPARE_GAP = 8.0
COMPARE_S = 6.0
MARINE_AGAIN_S = 1.0  # the marines' attack-move is sent again this often


class ShieldCompare(CastSpec):
    """auto_shield on and off (the rig: scenarios/trials.py)."""

    name = "protoss_shield"
    behavior = "auto_shield"
    duration_s = COMPARE_S

    def __init__(self, plan: list[tuple[bool, str]]) -> None:
        super().__init__(plan)
        self.start_life: dict[int, float] = {}
        self.sent_at = -10.0

    async def setup(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        assert rig.center is not None
        await spawn(bot, UnitTypeId.SENTRY, rig.center, SENTRIES)
        await spawn(bot, UnitTypeId.STALKER, rig.center, STALKERS)
        await spawn(bot, UnitTypeId.MARINE, offset(rig.center, COMPARE_GAP), MARINES, own=False)

    async def start(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> None:
        """The run's first step, as auto_shield's mode is set and before the copilot can cast
        (the old rig's first act): the life our units start with, and rule 3's question."""
        if trial.own:
            await self._note_start(bot, trial)

    async def _note_start(self, bot: CopilotBot, trial: Trial) -> None:
        own = [u for u in bot.units if u.tag in set(trial.own)]
        self.start_life[trial.index] = life(own)
        await self.ask_abilities(bot, [u for u in own if u.type_id == UnitTypeId.SENTRY][:1])

    async def act(self, rig: TrialRig, bot: CopilotBot, trial: Trial, t: float) -> None:
        assert rig.center is not None and rig.human is not None
        if not trial.own:
            ours = self.own_new(rig, bot, UnitTypeId.SENTRY) + self.own_new(
                rig, bot, UnitTypeId.STALKER
            )
            marines = self.enemy_new(rig, bot, UnitTypeId.MARINE)
            if len(ours) == SENTRIES + STALKERS and len(marines) == MARINES:
                trial.own = [u.tag for u in ours]
                trial.enemies = [u.tag for u in marines]
                sentries = [u.tag for u in ours if u.type_id == UnitTypeId.SENTRY]
                await self.set_energy(bot, sentries, 100.0)
                await rig.human.order(trial.own, HOLD)
            return
        if t < 0:
            return
        own = [u for u in bot.units if u.tag in set(trial.own)]
        if trial.index not in self.start_life:
            await self._note_start(bot, trial)
        if bot.time - self.sent_at >= MARINE_AGAIN_S and own:
            self.sent_at = bot.time
            for m in bot.enemy_units(UnitTypeId.MARINE):
                if m.tag in set(trial.enemies):
                    m.attack(rig.center)  # the opponent's unit, under debug_control_enemy

    def measure(self, rig: TrialRig, bot: CopilotBot, trial: Trial) -> dict[str, float]:
        own = [u for u in bot.units if u.tag in set(trial.own)]
        start = self.start_life.get(trial.index, life(own))
        return {
            "damage_taken": round(start - life(own), 1),
            "own_lost": float(SENTRIES + STALKERS - len(own)),
        }

    def verdict(self, rig: TrialRig) -> list[str]:
        problems = []
        if "GUARDIANSHIELD_GUARDIANSHIELD" not in self.abilities.get("SENTRY", []):
            problems.append("the sentry could not cast GUARDIANSHIELD_GUARDIANSHIELD (rule 3)")
        on, off = rig.side("damage_taken", True), rig.side("damage_taken", False)
        if off is not None and (on is None or on >= off):
            problems.append(f"damage taken {on} with it on vs {off} off: no less")
        return problems

    def value_rows(self, rig: TrialRig) -> list[dict[str, Any]]:
        return [
            rig.row("damage taken", "damage_taken", "lower"),
            rig.row("units lost (of 6)", "own_lost", "lower"),
        ]


def spec(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> ShieldCompare:
    """The spec `copilot scenario protoss_shield --compare` plays (also a part of a group:
    scenarios/together.py); without --compare it plays its own scenario, not a spec."""
    if not compare:
        raise ValueError("protoss_shield plays a trials spec only with --compare")
    return ShieldCompare(alternating(trials, True))


def run(cfg: Config, *, trials: int = 1, compare: bool = False, **_: object) -> int:
    if compare:
        return run_trials(cfg, spec(cfg, trials=trials, compare=compare))
    scenario, keep = ShieldScenario(), ("auto_shield",)
    changes = versus("protoss")
    return run_scenario(cfg, "protoss_shield", scenario, 90, changes, arena=ArenaSetup(), keep=keep)
