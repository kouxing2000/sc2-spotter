"""Protoss auto_supply: the shared AutoSupply (copilot/macro/auto_supply.py), plus the opening
pylon gets its minerals first (Steven, 2026-11-23: "supply block should be avoided as much as
possible"; he left the trade-off to the copilot session: "you decide for me").

Why: the shared Budget holds the pylon's 100 only once it can be paid. In the opening a nexus
with chrono'd probes spends every 50 first, so the first pylon went down at about 17-19 s and
was done at about 37 s; supply sat at 15/15 from about 21 s (autotests 2026-11-23: 15.1-15.5 s
blocked, all of it the opening).

So in the opening (supply cap below auto_supply's late_from_cap) once supply left is at most
`save_supply_left` (2: the second probe is the one that waits) and a pylon is wanted but not
affordable yet, this behavior holds every mineral there is (up to the pylon's cost) in the
shared Budget: auto_worker, which runs after it, trains nothing until the pylon is paid. It also
asks the bot for the spot meanwhile, so the probe goes the step the money is there. After the
opening the shared rule (keep ahead of the supply rate) decides alone.

Where the pylon goes (Steven, 2026-11-23: spread them out so gateways fit): `find_spot`, the
bot's placement hook, uses copilot/races/protoss_placement.py, and the shared placement when
that finds nothing or `pylon_placement.enabled` is off. The first pylon (none standing or
planned, the human's included) goes where the shared placement puts it (`shared_first`): there
is nothing to spread from, and the opening above was tuned with that spot (a spot 0.4 cells off
took another probe, 0.45 s more walking, and 0.8 s more supply block in every fast autotest).
`spots` keeps each answer, for the scenario and the summary.

Repower (Steven approved it 2026-11-24; P17, deviation 103): when a pylon dies and
finished buildings lose their power, auto_supply on auto places a pylon that powers them again.
`bot_query` reads which own buildings are unpowered (`is_powered`; nexuses, pylons and gas
buildings need none). Those unpowered for `repower.after_s` (0: at once) are the targets, less any a
pylon on the way already covers (unfinished, ordered, or a worker's pylon order, the human's
too): no second pylon for the same buildings. While enemy army is within `repower.safe_radius`
(8) of a target the probe is not sent (the coach still says it). The pylon's 100 is held in the
shared Budget; the spot is protoss_placement.repower_spot: as many targets as possible within
the power radius - `margin` (0.5). A pylon wanted for supply at the same time goes there too.
remind and off: nothing here; the Protoss coach says it (`unpowered_alert`).
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from copilot.config import AutoSupplyConfig, seconds_to_loops
from copilot.lease.models import LeaseRequest
from copilot.macro.auto_supply import AutoSupply
from copilot.races.base import RaceProfile
from copilot.races.protoss_combat import enemy_army, near
from copilot.races.protoss_placement import (
    Cell,
    PylonPlacementConfig,
    any_pylon,
    find_pylon_spot,
    main_area,
    pairwise_min,
    power_radius,
    repower_spot,
    snap_center,
)
from copilot.races.protoss_warpgates import unpowered
from copilot.snapshot import Point, Snapshot, distance

if TYPE_CHECKING:
    from copilot.bot import CopilotBot


class RepowerConfig(BaseModel):
    """config/races/protoss.yaml `repower:`."""

    enabled: bool = True  # auto_supply on auto: a pylon for buildings that lost their power
    # unpowered this long before the pylon; 0: at once, so that a pylon wanted for supply in the
    # same step (the dead pylon's 8) goes to the repower spot too (protoss_repower: with 1 s the
    # supply pylon went elsewhere first and a second pylon was needed)
    after_s: float = Field(default=0.0, ge=0.0)
    safe_radius: float = Field(default=8.0, ge=0.0)  # enemy army this close: the probe waits
    margin: float = Field(default=0.5, ge=0.0)  # a building's center this far inside the field


class ProtossSupply(AutoSupply):
    def __init__(
        self,
        cfg: AutoSupplyConfig,
        race: RaceProfile,
        save_supply_left: int,
        placement: PylonPlacementConfig | None = None,
        repower: RepowerConfig | None = None,
    ) -> None:
        super().__init__(cfg, race)
        self.save_supply_left = save_supply_left  # 0: never save
        self.placement_cfg = placement or PylonPlacementConfig()
        self.spots: list[dict[str, Any]] = []  # each `pylon_spot` answer (spot, tier, gap...)
        self._tries: dict[Point, int] = {}  # spot -> times given (a built one is never again)
        self._area: frozenset[Cell] | None = None  # the main's plateau, read on first use
        self.repower = repower or RepowerConfig()
        self.unpowered_now: set[int] = set()  # own buildings without power (bot_query)
        self._unpowered_since: dict[int, int] = {}  # tag -> loop first seen unpowered
        self.repower_targets: list[Point] = []  # this step's
        self._repower_placement = False  # self.placement is a repower spot
        self._radius = self.placement_cfg.power_radius  # the API's once a pylon stands

    def saving(self, snap: Snapshot) -> bool:
        """The opening, supply nearly out, a pylon wanted and not affordable yet."""
        s = self.supply
        return (
            self.save_supply_left > 0
            and snap.supply_cap < s.late_from_cap
            and snap.supply_left <= self.save_supply_left
            and self.budget.left(snap, self.id)[0] < s.min_minerals
            and self.needed(snap)
        )

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self.repower_targets = self.targets(snap) if self.repower.enabled else []
        found = super().find_triggers(snap)
        if found:
            return found
        if self.saving(snap):
            have = max(0, min(snap.minerals, self.supply.min_minerals))
            self.budget.take(snap, self.id, have)  # nothing left for a probe this step
            if self.placement is None:
                self.placement_wanted = True  # the spot is ready when the money is
            return found
        if self.repower_targets and not self.enemy_near(snap):
            return self.repower_request(snap)
        return found

    # ------------------------------------------------------------ repower

    def targets(self, snap: Snapshot) -> list[Point]:
        """Centers of finished buildings unpowered for after_s that no pylon on the way covers."""
        here = {
            t
            for t in self.unpowered_now
            if t in snap.own and snap.own[t].build_progress >= 1.0 and snap.alive(t)
        }
        self._unpowered_since = {t: self._unpowered_since.get(t, snap.loop) for t in here}
        wait = seconds_to_loops(self.repower.after_s)
        found = [
            snap.own[t].position
            for t, at in self._unpowered_since.items()
            if snap.loop - at >= wait
        ]
        if not found:
            return []
        # any pylon of ours, finished or not: a building in a standing pylon's field is powered,
        # whatever the last reading said (the power shows a step after a pylon finishes:
        # protoss_repower, the first game, asked for a third pylon then)
        coming = [u.position for u in snap.own.values() if u.type_name in self.depots]
        coming += self.reserved()
        coming += [
            o.target_point
            for u in snap.own.values()
            for o in u.orders
            if o.ability_id == self.build_ability and o.target_point is not None
        ]
        reach = self._radius - self.repower.margin
        return [b for b in found if not any(distance(b, p) <= reach for p in coming)]

    def enemy_near(self, snap: Snapshot) -> bool:
        enemies = enemy_army(snap)
        return any(near(enemies, b, self.repower.safe_radius) for b in self.repower_targets)

    def repower_request(self, snap: Snapshot) -> list[LeaseRequest]:
        if not self.budget.take(snap, self.id, self.supply.min_minerals):
            return []
        if self.placement is None or not self._repower_placement:
            self.placement = None  # a supply spot from before: the pylon goes to the buildings
            self.placement_wanted = True
            return []
        unit = self.builder(snap, self.placement)
        if unit is None:
            return []
        n = len(self.repower_targets)
        return [self.request(unit.tag, reason=f"repower {n} buildings, pylon at {self.placement}")]

    def targets_now(self, bot: CopilotBot) -> list[Point]:
        """The targets read from the bot itself, for the spot (find_spot runs before
        bot_query in a step: a pylon that just died drops supply in the same step, and the
        supply pylon's spot must already know which buildings went dark; protoss_repower: it
        went to the usual spot and a second pylon was needed). after_s is not waited here."""
        names = {s.type_id.name for s in bot.structures}
        self.unpowered_now = unpowered(bot, names)
        dark = [
            (s.position.x, s.position.y)
            for s in bot.structures
            if s.tag in self.unpowered_now and s.build_progress >= 1.0
        ]
        if not dark:
            return []
        coming = [
            (u.position.x, u.position.y) for u in bot.structures if u.type_id.name in self.depots
        ]
        coming += self.reserved()
        for worker in bot.workers:
            for order in worker._proto.orders:
                if order.ability_id == self.build_ability and order.HasField(
                    "target_world_space_pos"
                ):
                    coming.append((order.target_world_space_pos.x, order.target_world_space_pos.y))
        reach = self._radius - self.repower.margin
        return [b for b in dark if not any(distance(b, p) <= reach for p in coming)]

    async def bot_query(self, bot: CopilotBot) -> None:
        """Read-only, no request: own buildings without power; the API's power radius."""
        if not self.repower.enabled:
            return
        names = {s.type_id.name for s in bot.structures}
        self.unpowered_now = unpowered(bot, names)
        self._radius = power_radius(bot, self.placement_cfg, self.depots)

    async def find_spot(self, bot: CopilotBot, near: Point) -> Point | None:
        """The bot's placement hook (copilot/bot.py `_answer_placement`): a repower spot when
        buildings lost their power, else a spread-out one (protoss_placement.py), else the
        shared placement. Read-only queries."""
        cfg = self.placement_cfg
        spot: Point | None = None
        info: dict[str, Any] = {}
        targets = self.repower_targets
        if self.repower.enabled and not targets and self.repower.after_s <= 0:
            targets = self.targets_now(bot)
        if self.repower.enabled and targets:
            spot, info = await repower_spot(
                bot, targets, cfg, self.repower.margin, self.depots, self.reserved()
            )
        self._repower_placement = spot is not None
        first = cfg.enabled and cfg.shared_first
        if spot is None and first and not any_pylon(bot, self.depots, self.reserved()):
            spot = await bot.default_supply_spot(self, near)  # the first: P10's opening
            info.update(spot=spot, tier="first")
        elif spot is None and cfg.enabled:
            if self._area is None:
                self._area = main_area(bot)  # static: once a game
            avoid = [p for p, n in self._tries.items() if n >= cfg.spot_tries]
            spot, info = await find_pylon_spot(
                bot, near, cfg, self.depots, self.reserved(), self._area, avoid
            )
            info.update(area_cells=len(self._area), avoided=len(avoid))
        if spot is None:
            spot = await bot.default_supply_spot(self, near)
            info.update(spot=spot, tier="shared" if cfg.enabled else "off")
        if spot is not None:
            key = (float(spot[0]), float(spot[1]))
            self._tries[key] = self._tries.get(key, 0) + 1
        self.spots.append(info)
        bot.telemetry.emit("pylon_spot", loop=bot.state.game_loop, **info)
        return spot

    def placement_summary(self) -> dict[str, Any]:
        """Where the copilot's pylon spots went: answers by tier, and the smallest distance
        between any two spots chosen (built or not), each where the game puts it: on the grid
        (the shared placement answers off it: (26.66, 53.75) stands at (27, 54))."""
        half = self.race.supply_footprint / 2
        chosen = [snap_center(i["spot"], half) for i in self.spots if i.get("spot") is not None]
        closest = pairwise_min(chosen)
        return {
            "spots": len(chosen),
            "tiers": dict(Counter(str(i.get("tier")) for i in self.spots)),
            "min_gap": None if closest is None else round(closest, 2),
            "min_spacing": self.placement_cfg.min_spacing,
        }
