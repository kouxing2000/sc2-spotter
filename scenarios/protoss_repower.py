"""protoss_repower: a pylon dies under two gateways; the coach says so, and auto_supply places
one pylon that powers both again (P17). Plays Protoss on Simple64, unattended, without
realtime (debug_fast_build: a pylon stands the moment it is placed); about 30 s of wall time.

Setup (debug): a pylon toward the map center and two gateways in its field; auto_worker off
(fewer pylons for supply that could muddle the count). Once both gateways are powered the
rig kills the pylon (debug_kill_unit). Checks:
  alert       the coach's `unpowered` line within ALERT_SLACK_S of the kill
  repowered   both gateways powered again within REPOWER_SLACK_S
  one_pylon   exactly one new pylon whose field covers a gateway (no second one for them),
              and it stands at the copilot's repower spot. The kill waits for auto_supply's
              own first pylon (the game starts at 12/15) so that one cannot be counted.
  no_refusal  the ledger has no refused command
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.config import Config
from copilot.races.protoss_coach import ProtossCoach
from scenarios.common import spawn
from scenarios.trials import run_scenario, versus

if TYPE_CHECKING:
    from sc2.position import Point2

    from copilot.bot import CopilotBot

GATEWAYS = 2
PYLON_BUILD = AbilityId.PROTOSSBUILD_PYLON.value
SUPPLY_WAIT_S = 2.0
ALERT_SLACK_S = 3.0  # after_s (1) and the coach's interval
REPOWER_SLACK_S = 12.0  # after_s, the 100 minerals, a probe's walk
AFTER_S = 3.0
DARK_S = 30.0
COVER = 6.5


@dataclass
class Results:
    gateways: list[tuple[float, float]] = field(default_factory=list)
    killed_at_s: float | None = None
    alert_after_s: float | None = None
    alert_text: str | None = None
    repowered_after_s: float | None = None
    new_pylons: list[tuple[float, float]] = field(default_factory=list)
    covering_pylons: int = 0
    repower_answers: int = 0
    repower_built: int = 0  # pylons standing at a repower answer's spot
    checks: dict[str, bool] = field(default_factory=dict)
    ledger: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


async def building_spot(
    bot: CopilotBot, type_id: UnitTypeId, near: Point2, max_distance: int = 10
) -> Point2 | None:
    return await bot.find_placement(
        type_id, near=near, max_distance=max_distance, random_alternative=False
    )


class RepowerScenario:
    def __init__(self) -> None:
        self.r = Results()
        self.phase = "pylon"
        self.since = 0.0
        self.finished = False
        self.pylon_spot: Point2 | None = None
        self.old_pylons: set[int] = set()
        self.gate_tags: list[int] = []

    async def on_start(self, bot: CopilotBot) -> None:
        await bot.client.debug_fast_build()
        await bot.client.debug_all_resources()
        start, center = bot.start_location, bot.game_info.map_center
        self.pylon_spot = await building_spot(bot, UnitTypeId.PYLON, start.towards(center, 10))
        if self.pylon_spot is not None:
            await spawn(bot, UnitTypeId.PYLON, self.pylon_spot)

    async def on_step(self, bot: CopilotBot) -> None:
        if self.finished:
            return
        t = bot.time
        if self.phase == "pylon":
            near = [
                p
                for p in bot.structures(UnitTypeId.PYLON).ready
                if self.pylon_spot and p.distance_to(self.pylon_spot) < 1.5
            ]
            if near:
                if len(bot.structures(UnitTypeId.GATEWAY)) >= GATEWAYS:
                    self.phase, self.since = "power", t
                    return
                spot = await building_spot(bot, UnitTypeId.GATEWAY, near[0].position, 6)
                if spot is not None:
                    await spawn(bot, UnitTypeId.GATEWAY, spot)
            if t > 15:
                self.r.notes.append("setup failed")
                await self._end(bot)
            return
        gates = list(bot.structures(UnitTypeId.GATEWAY))
        if self.phase == "power":
            # auto_supply's own first pylon (12/15 at the start) stands first: placed after the
            # kill it could cover a gateway and muddle the count (the second run: it did)
            building = any(
                o.ability_id == PYLON_BUILD for w in bot.workers for o in w._proto.orders
            )
            supply = bot.copilot.behaviors.get("auto_supply")
            two_pylons = len(bot.structures(UnitTypeId.PYLON)) >= 2
            settled = (two_pylons or t - self.since > SUPPLY_WAIT_S) and not building
            settled = settled and not getattr(supply, "reserved", list)()
            powered = len(gates) >= GATEWAYS and all(g.is_powered for g in gates)
            if powered and settled and t - self.since > 2.0:
                self.gate_tags = [g.tag for g in gates]
                self.r.gateways = [(g.position.x, g.position.y) for g in gates]
                pylons = bot.structures(UnitTypeId.PYLON)
                self.old_pylons = {p.tag for p in pylons}
                await bot.client.debug_kill_unit(
                    [
                        p.tag
                        for p in pylons
                        if self.pylon_spot and p.distance_to(self.pylon_spot) < 1.5
                    ]
                )
                self.r.killed_at_s = round(t, 2)
                self.phase, self.since = "dark", t
            elif t - self.since > 10:
                self.r.notes.append("gateways never powered")
                await self._end(bot)
            return
        if self.phase == "dark":
            coach = bot.copilot.coach
            if (
                self.r.alert_after_s is None
                and isinstance(coach, ProtossCoach)
                and coach._alert_last is not None
            ):
                self.r.alert_after_s = round(t - self.since, 2)
                self.r.alert_text = coach.make_line  # the on-screen line (ASCII)
            mine = [g for g in gates if g.tag in self.gate_tags]
            if (
                self.r.repowered_after_s is None
                and t - self.since > 0.5
                and len(mine) == GATEWAYS
                and all(g.is_powered for g in mine)
            ):
                self.r.repowered_after_s = round(t - self.since, 2)
                self.phase, self.since = "after", t
            elif t - self.since > DARK_S:
                await self._end(bot)
            return
        if self.phase == "after" and t - self.since > AFTER_S:
            await self._end(bot)

    async def _end(self, bot: CopilotBot) -> None:
        r = self.r
        new = [p for p in bot.structures(UnitTypeId.PYLON) if p.tag not in self.old_pylons]
        r.new_pylons = [(p.position.x, p.position.y) for p in new]
        r.covering_pylons = sum(
            1 for p in r.new_pylons if any(math.dist(p, g) <= COVER for g in r.gateways)
        )
        supply = bot.copilot.behaviors.get("auto_supply")
        spots = getattr(supply, "spots", [])
        r.repower_answers = sum(1 for i in spots if i.get("tier") == "repower")
        repower_spots = [i["spot"] for i in spots if i.get("tier") == "repower"]
        r.repower_built = sum(
            1 for p in r.new_pylons if any(math.dist(p, q) < 1.0 for q in repower_spots)
        )
        r.ledger = bot.copilot.ledger.stats.as_dict()
        r.checks = {
            "alert": r.alert_after_s is not None and r.alert_after_s <= ALERT_SLACK_S,
            "repowered": r.repowered_after_s is not None and r.repowered_after_s <= REPOWER_SLACK_S,
            "one_pylon": r.covering_pylons == 1 and r.repower_built == 1,
            "no_refusal": r.ledger.get("refused", 0) == 0,
        }
        bot.telemetry.emit("protoss_repower_results", **asdict(r))
        self.finished = True
        await bot.client.leave()

    def report(self, error: str | None) -> dict[str, Any]:
        checks = {**self.r.checks, "finished": self.finished, "no_error": error is None}
        verdict = "PASS" if all(checks.values()) else "FAIL"
        return {
            "scenario": "protoss_repower",
            "verdict": verdict,
            **asdict(self.r),
            "checks": checks,
            "game_error": error,
        }


def run(cfg: Config, **_: object) -> int:
    changes = versus("protoss")
    changes["races"] = {"protoss": {"macro": {"auto_worker": {"mode": "off"}}}}
    return run_scenario(cfg, "protoss_repower", RepowerScenario(), 90, changes)
