"""protoss_shield: Guardian Shield when the army is shot by ranged units, never for melee, and one
sentry per spot (auto_shield, P16). Plays Protoss on Simple64, unattended, without realtime;
about 30 s of wall time.

Setup (debug): two sentries (100 energy) and four stalkers in the middle of the map.
  melee   four zerglings (the opponent's, under debug_control_enemy) attack them for MELEE_S:
          no sentry may cast (zerglings are melee: the shield does nothing against them).
  ranged  the leftovers are removed; the synthetic human attack-moves the army toward six
          marines that open fire. Exactly one sentry must cast (GUARDIANSHIELD on our units)
          within SHIELD_SLACK_S of the first hit, the other must not cast within ONE_CAST_S,
          and the sentry that cast must still carry the human's order (the cast is instant
          and keeps it: restore keep is right).
Checks: melee_none, shielded, once, order_kept, no_refusal.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from scenarios.common import find_pathable
from scenarios.protoss_rig import ENERGY, HitWatch, acquires, has_buff, run_scenario, spawn
from scenarios.synthetic_human import SyntheticHuman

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
                self.phase, self.since = "ranged", t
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
            done = self.r.shielded_after_s is not None and t - self.since > ONE_CAST_S
            if done or t - self.since > RANGED_S or not army:
                await self._end(bot)
            return

    async def _end(self, bot: CopilotBot) -> None:
        r = self.r
        r.ranged_casts = acquires(bot, "auto_shield") - self.base_casts
        r.ledger = bot.copilot.ledger.stats.as_dict()
        attack = ATTACK.value
        r.checks = {
            "melee_none": r.melee_casts == 0 and not r.melee_buff_seen,
            "shielded": r.shielded_after_s is not None and r.shielded_after_s <= SHIELD_SLACK_S,
            "once": r.ranged_casts == 1,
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


def run(cfg: Config, **_: object) -> int:
    return run_scenario(cfg, "protoss_shield", ShieldScenario(), game_limit_s=90)
