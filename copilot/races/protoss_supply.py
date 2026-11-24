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
"""

from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from copilot.config import AutoSupplyConfig
from copilot.lease.models import LeaseRequest
from copilot.macro.auto_supply import AutoSupply
from copilot.races.base import RaceProfile
from copilot.races.protoss_placement import (
    Cell,
    PylonPlacementConfig,
    any_pylon,
    find_pylon_spot,
    main_area,
    pairwise_min,
    snap_center,
)
from copilot.snapshot import Point, Snapshot

if TYPE_CHECKING:
    from copilot.bot import CopilotBot


class ProtossSupply(AutoSupply):
    def __init__(
        self,
        cfg: AutoSupplyConfig,
        race: RaceProfile,
        save_supply_left: int,
        placement: PylonPlacementConfig | None = None,
    ) -> None:
        super().__init__(cfg, race)
        self.save_supply_left = save_supply_left  # 0: never save
        self.placement_cfg = placement or PylonPlacementConfig()
        self.spots: list[dict[str, Any]] = []  # each `pylon_spot` answer (spot, tier, gap...)
        self._tries: dict[Point, int] = {}  # spot -> times given (a built one is never again)
        self._area: frozenset[Cell] | None = None  # the main's plateau, read on first use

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
        found = super().find_triggers(snap)
        if not found and self.saving(snap):
            have = max(0, min(snap.minerals, self.supply.min_minerals))
            self.budget.take(snap, self.id, have)  # nothing left for a probe this step
            if self.placement is None:
                self.placement_wanted = True  # the spot is ready when the money is
        return found

    async def find_spot(self, bot: CopilotBot, near: Point) -> Point | None:
        """The bot's placement hook (copilot/bot.py `_answer_placement`): a spread-out spot
        (protoss_placement.py), else the shared placement. Read-only queries."""
        cfg = self.placement_cfg
        spot: Point | None = None
        info: dict[str, Any] = {}
        if cfg.enabled and cfg.shared_first and not any_pylon(bot, self.depots, self.reserved()):
            spot = await bot.default_supply_spot(self, near)  # the first: P10's opening
            info.update(spot=spot, tier="first")
        elif cfg.enabled:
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
