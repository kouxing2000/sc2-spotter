"""The simulated player's hands (deviation 165): how a person of each race makes what a build
step names, through the synthetic human (scenarios/synthetic_human.py: outside the ledger, so
the copilot takes it for the human). burnysc2's TRAIN_INFO and RESEARCH_INFO say who makes it:

  a worker      a building: a gas building on a free geyser at a finished base, a townhall at
                the next expansion (`at_home`: in the main, a macro hatchery), else near the
                main (Terran: with room for an add-on; Protoss: by a pylon, for the power;
                Zerg: on creep). A mining worker, nearest
                the spot; an SCV or a probe goes back to mining after (shift-queued). The order
                is kept (`sent`, `check`): shown once a new structure stands at its spot; not
                taken once its worker no longer has it, and then that spot is left for
                BAD_SPOT_S (another spot, geyser or expansion). 2026-11-27, zvtbane: the game
                refused the drone's Baneling Nest (CantBuildLocationInvalid) and the player
                took the step as done, no nest all game
  larva         a Zerg unit or an overlord, from the larva of the highest tag
  a building    a unit, an add-on or a morph (orbital, lair) at an idle finished one (powered;
                a tech lab where one is needed); a gateway unit also warps in at a warp gate
  research      at an idle finished building that researches it
  mining        idle workers to the minerals of the finished townhall nearest them; a
                townhall's worker rally onto its minerals; n workers mining at one base to
                another's minerals (one box-selected order each: the transfers, simtest)
Every one checks the money (with supply) and the required building first; False: not now.
The race parts are the placement and the warp-in; the rest is one path for every race.
Modeled on protoss_build.py and zerg_build.py, which stay as they are.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sc2.constants import EQUIVALENTS_FOR_TECH_PROGRESS
from sc2.data import Race
from sc2.dicts.unit_research_abilities import RESEARCH_INFO
from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from scenarios.zerg_common import baneling_morph

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot
    from scenarios.synthetic_human import SyntheticHuman

GATHER = {
    UnitTypeId.SCV: AbilityId.HARVEST_GATHER_SCV,
    UnitTypeId.PROBE: AbilityId.HARVEST_GATHER_PROBE,
    UnitTypeId.DRONE: AbilityId.HARVEST_GATHER_DRONE,
}
MINING = frozenset(
    a.value
    for a in (
        AbilityId.HARVEST_GATHER_SCV,
        AbilityId.HARVEST_RETURN_SCV,
        AbilityId.HARVEST_GATHER_PROBE,
        AbilityId.HARVEST_RETURN_PROBE,
        AbilityId.HARVEST_GATHER_DRONE,
        AbilityId.HARVEST_RETURN_DRONE,
    )
)
TOWNHALLS = frozenset({UnitTypeId.COMMANDCENTER, UnitTypeId.NEXUS, UnitTypeId.HATCHERY})
# a townhall's worker rally (burnysc2's unit_abilities: the CC's also on the orbital and the
# fortress, the hatchery's on the lair and the hive)
RALLY = {
    "terran": AbilityId.RALLY_COMMANDCENTER,
    "protoss": AbilityId.RALLY_NEXUS,
    "zerg": AbilityId.RALLY_HATCHERY_WORKERS,
}
BASE_RADIUS = 10.0  # a mineral field or a mining worker this close to a townhall: its base
GAS_BUILDINGS = frozenset({UnitTypeId.REFINERY, UnitTypeId.ASSIMILATOR, UnitTypeId.EXTRACTOR})
ADDON_MAKERS = frozenset({UnitTypeId.BARRACKS, UnitTypeId.FACTORY, UnitTypeId.STARPORT})
# add-ons: not in TRAIN_INFO; the building that makes each and its build order
ADDONS = {
    UnitTypeId.BARRACKSTECHLAB: (UnitTypeId.BARRACKS, AbilityId.BUILD_TECHLAB_BARRACKS),
    UnitTypeId.BARRACKSREACTOR: (UnitTypeId.BARRACKS, AbilityId.BUILD_REACTOR_BARRACKS),
    UnitTypeId.FACTORYTECHLAB: (UnitTypeId.FACTORY, AbilityId.BUILD_TECHLAB_FACTORY),
    UnitTypeId.FACTORYREACTOR: (UnitTypeId.FACTORY, AbilityId.BUILD_REACTOR_FACTORY),
    UnitTypeId.STARPORTTECHLAB: (UnitTypeId.STARPORT, AbilityId.BUILD_TECHLAB_STARPORT),
    UnitTypeId.STARPORTREACTOR: (UnitTypeId.STARPORT, AbilityId.BUILD_REACTOR_STARPORT),
}
SUPPLY = {
    "terran": UnitTypeId.SUPPLYDEPOT,
    "protoss": UnitTypeId.PYLON,
    "zerg": UnitTypeId.OVERLORD,
}
TECHLABS = frozenset(
    {UnitTypeId.BARRACKSTECHLAB, UnitTypeId.FACTORYTECHLAB, UnitTypeId.STARPORTTECHLAB}
)
LIFT = {
    UnitTypeId.BARRACKS: AbilityId.LIFT_BARRACKS,
    UnitTypeId.FACTORY: AbilityId.LIFT_FACTORY,
    UnitTypeId.STARPORT: AbilityId.LIFT_STARPORT,
}
LAND = {
    UnitTypeId.BARRACKS: AbilityId.LAND_BARRACKS,
    UnitTypeId.FACTORY: AbilityId.LAND_FACTORY,
    UnitTypeId.STARPORT: AbilityId.LAND_STARPORT,
}
SWAP_DONORS = (UnitTypeId.STARPORT, UnitTypeId.BARRACKS, UnitTypeId.FACTORY)  # whose tech lab first
SWAP_HOLD_S = 5.0  # the swap's two buildings get no other orders until this after its last look
REORDER_S = 5.0  # a unit or building given an order is not given another this soon
WARP_REORDER_S = 2.0  # a warp gate just ordered: its cooldown shows in a later observation
BUILD_SHOW_S = 2.0  # a build order not among its worker's orders this long after: not taken
BAD_SPOT_S = 60.0  # where a build order was not taken: no build ordered there this long
SPOT = 1.0  # a structure this close to where a build was ordered: that build
AROUND = ((6.0, 0.0), (0.0, 6.0), (-6.0, 0.0), (0.0, -6.0))  # where else to look for a spot
# what a race adds when its money floats (army.float_minerals for army.float_s)
PRODUCTION = {
    "terran": UnitTypeId.BARRACKS,
    "protoss": UnitTypeId.GATEWAY,
    "zerg": UnitTypeId.HATCHERY,
}
# Protoss buildings that need no power (SC2 still reports them is_powered False)
NEED_NO_POWER = frozenset(
    {UnitTypeId.NEXUS, UnitTypeId.PYLON, UnitTypeId.ASSIMILATOR, UnitTypeId.ASSIMILATORRICH}
)
WORKER = {"terran": UnitTypeId.SCV, "protoss": UnitTypeId.PROBE, "zerg": UnitTypeId.DRONE}


def has_ready(bot: CopilotBot, kind: UnitTypeId) -> bool:
    """A finished `kind`, or what it turns into (burnysc2's EQUIVALENTS_FOR_TECH_PROGRESS: an
    orbital or a planetary is a command center, a lowered depot a depot, a lair a hatchery).
    2026-11-27: minedrop's Engineering Bay (it needs a command center) was given up with both
    command centers turned orbital, "no maker free"."""
    kinds = {kind, *EQUIVALENTS_FOR_TECH_PROGRESS.get(kind, set())}
    return bool(bot.structures(kinds).ready)


def raw_orders(unit: Unit) -> list[int]:
    return [o.ability_id for o in unit._proto.orders]


def creation_id(bot: CopilotBot, item: UnitTypeId) -> int | None:
    """The raw id of the ability that makes `item`: the game data's first (rule 3), else
    burnysc2's table. A baneling: the morph by its name in the game data (4124 in 5.0.17;
    the BANELING's creation ability there, 80, and burnysc2's 4121 are answered NotSupported:
    scenarios/zerg_common.py `baneling_morph`, Z26). A cocoon carries it, so `pending` counts
    the morphing ones."""
    if item == UnitTypeId.BANELING:
        return int(baneling_morph(bot).value)
    data = bot.game_data.units.get(item.value)
    made = data.creation_ability if data is not None else None
    if made is not None:
        return int(made.exact_id.value)
    for table in TRAIN_INFO.values():
        ability = (table.get(item) or {}).get("ability")
        if isinstance(ability, AbilityId):
            return int(ability.value)
    return None


def pending(bot: CopilotBot, item: UnitTypeId) -> int:
    """burnysc2's `already_pending` from the raw orders: its own reads `Unit.orders`, which
    raises KeyError on an order burnysc2 does not know (a gateway's warpgate morph, 4115;
    deviation 77). Orders with the item's creation ability, plus unfinished ones of it (not
    Terran structures: their SCV's order already counts them)."""
    ability = creation_id(bot, item)
    n = 0
    if ability is not None:
        n = sum(raw_orders(u).count(ability) for u in bot.all_own_units)
    terran = bot.race == Race.Terran
    n += sum(
        1
        for u in bot.all_own_units
        if u.type_id == item and not u.is_ready and not (terran and u.is_structure)
    )
    return n


@dataclass
class Swap:
    """An add-on swap under way (`Hands.swap`): the step's building on a reactor (the taker)
    and another kind on a tech lab (the donor) trade places."""

    taker: int
    donor: int
    kind: UnitTypeId  # the taker's (landed) kind
    donor_kind: UnitTypeId
    taker_at: Point2
    donor_at: Point2
    seen: float  # the step's last look (the hold lapses SWAP_HOLD_S after)
    lifted: bool = False  # the lift orders are sent


@dataclass
class Sent:
    """A worker's build order (`Hands.build`), until it shows or is not taken (`Hands.check`)."""

    item: UnitTypeId
    worker: int
    ability: int  # raw id: the worker has it while on its way (and an SCV while building)
    spot: Point2
    at: float  # when it was sent
    before: frozenset[int]  # the structures at the spot already


def makers_of(item: UnitTypeId) -> list[UnitTypeId]:
    return sorted((m for m, made in TRAIN_INFO.items() if item in made), key=lambda m: m.value)


class Hands:
    def __init__(self, bot: CopilotBot, human: SyntheticHuman, race: str) -> None:
        self.bot = bot
        self.human = human
        self.race = race
        self.worker = WORKER[race]
        self.supply = SUPPLY[race]
        self._warp_tried: dict[int, float] = {}
        self._ready_loop = -1  # the game loop the warp gates' abilities were asked at
        self._ready: dict[int, set[AbilityId]] = {}
        self.actions = 0  # commands sent (the APM the profile allows is counted outside)
        self.why = ""  # why the last make / research could not be done (the report)
        self._ordered: dict[int, float] = {}  # maker -> when it was last given an order
        self._swap: Swap | None = None  # an add-on swap under way (swap)
        self._addon_sent: dict[int, tuple[UnitTypeId, float]] = {}  # building -> add-on, when
        self.addons_not_taken = 0  # add-on orders that never showed (ordered again)
        self.sent: Sent | None = None  # the worker build order the last make sent
        self._builds: list[Sent] = []  # worker build orders not shown yet
        self._bad: list[tuple[Point2, float]] = []  # spots of build orders not taken, when
        self.builds_not_taken = 0

    async def order(
        self, tags: list[int], ability: AbilityId, target: Any = None, queue: bool = False
    ) -> None:
        await self.human.order(tags, ability, target, queue=queue)
        self.actions += 1

    # ------------------------------------------------------------ what a step names

    async def make(self, item: UnitTypeId, at_home: bool = False) -> bool:
        """`at_home`: a townhall in the main, not at the next expansion (a macro hatchery).
        True: an order went out (a worker's build: `sent`, done once `check` says so)."""
        self.sent = None
        self.why = "not affordable" if not self.bot.can_afford(item) else "no maker free"
        if item in ADDONS:
            return await self.addon(item)
        makers = makers_of(item)
        if not makers:
            self.why = "nothing makes it"
            return False
        if self.worker in makers:
            return await self.build(item, at_home)
        if UnitTypeId.LARVA in makers:
            return await self.from_larva(item)
        return await self.at_maker(item, makers)

    async def research(self, upgrade: UpgradeId) -> bool:
        bot = self.bot
        self.sent = None
        self.why = "not affordable" if not bot.can_afford(upgrade) else "no researcher free"
        if not bot.can_afford(upgrade):
            return False
        for kind, table in RESEARCH_INFO.items():
            info = table.get(upgrade)
            if info is None:
                continue
            required = info.get("required_building")
            if isinstance(required, UnitTypeId) and not has_ready(bot, required):
                return False
            for b in bot.structures(kind).ready:
                if not raw_orders(b) and not self.unpowered(b):
                    ability = info["ability"]
                    assert isinstance(ability, AbilityId)
                    await self.order([b.tag], ability)
                    return True
        return False

    # ------------------------------------------------------------ a worker builds

    def mining_worker(self, near: Point2) -> Unit | None:
        bot = self.bot
        miners = [w for w in bot.workers if raw_orders(w)[:1] and raw_orders(w)[0] in MINING]
        empty = [w for w in miners if not w.is_carrying_resource]
        pool = empty or miners
        return min(pool, key=lambda w: w.distance_to(near)) if pool else None

    def home_mineral(self) -> int | None:
        bot = self.bot
        if not bot.townhalls or not bot.mineral_field:
            return None
        return bot.mineral_field.closest_to(bot.start_location).tag

    def mineral_at(self, hall: Unit) -> int | None:
        """The mineral field nearest this townhall, within BASE_RADIUS; None: mined out."""
        fields = self.bot.mineral_field.closer_than(BASE_RADIUS, hall)
        return fields.closest_to(hall).tag if fields else None

    def mining_halls(self) -> list[Unit]:
        """The finished townhalls with minerals left by them."""
        return [h for h in self.bot.townhalls.ready if self.mineral_at(h) is not None]

    def miners_at(self, hall: Unit) -> list[Unit]:
        """The workers mining minerals at this townhall (gathering from or returning to it;
        not the gas workers)."""
        fields = {m.tag for m in self.bot.mineral_field.closer_than(BASE_RADIUS, hall)}
        out = []
        for w in self.bot.workers:
            orders = w._proto.orders
            if not orders or orders[0].ability_id not in MINING:
                continue
            target = orders[0].target_unit_tag
            if target in fields or (target == hall.tag and w.distance_to(hall) < BASE_RADIUS):
                out.append(w)
        return out

    async def build(self, item: UnitTypeId, at_home: bool = False) -> bool:
        bot = self.bot
        info = TRAIN_INFO[self.worker].get(item)
        if info is None or not bot.can_afford(item):
            return False
        required = info.get("required_building")
        if isinstance(required, UnitTypeId) and not has_ready(bot, required):
            return False
        ability = info["ability"]
        assert isinstance(ability, AbilityId)
        self._sweep()
        target: Point2 | int
        if item in GAS_BUILDINGS:
            geyser = self.free_geyser()
            if geyser is None:
                return False
            target, spot = geyser.tag, geyser.position
        elif item in TOWNHALLS and not at_home:
            found = await bot.get_next_expansion()
            if found is not None and self.avoided(found):
                found = self.other_expansion()
            if found is None:
                return False
            target = spot = found
        else:
            placed = await self.place(item)
            if placed is None:
                return False
            target = spot = placed
        worker = self.mining_worker(spot)
        if worker is None:
            return False
        await self.order([worker.tag], ability, target)
        mineral = self.home_mineral()
        if self.race != "zerg" and mineral is not None:  # a drone becomes the building
            await self.order([worker.tag], GATHER[self.worker], mineral, queue=True)
        before = frozenset(s.tag for s in bot.structures.closer_than(SPOT, spot))
        self.sent = Sent(item, worker.tag, ability.value, Point2(spot), bot.time, before)
        self._builds.append(self.sent)
        return True

    def check(self, sent: Sent) -> bool | None:
        """A build order sent at an earlier look: True once a new structure stands at its spot,
        False while its worker still has it (or it was just sent), None when it never came (the
        game refused it, the worker died or was given another order): order it again, its spot
        is avoided for BAD_SPOT_S."""
        shown = self._state(sent)
        if shown is False:
            self.why = "build ordered"
        elif shown is None:
            self.why = f"build order not taken ({self.builds_not_taken}x)"
        return shown

    def _state(self, sent: Sent) -> bool | None:
        bot = self.bot
        if any(s.tag not in sent.before for s in bot.structures.closer_than(SPOT, sent.spot)):
            self._forget(sent)
            return True
        worker = bot.workers.find_by_tag(sent.worker)
        if bot.time - sent.at < BUILD_SHOW_S or (
            worker is not None and sent.ability in raw_orders(worker)
        ):
            return False
        if sent in self._builds:
            self._forget(sent)
            self._bad.append((sent.spot, bot.time))
            self.builds_not_taken += 1
        return None

    def _forget(self, sent: Sent) -> None:
        if sent in self._builds:
            self._builds.remove(sent)

    def _sweep(self) -> None:
        """The build orders sent: shown or not taken ones are forgotten (not taken: avoided)."""
        for sent in list(self._builds):
            self._state(sent)
        self._bad = [(p, at) for p, at in self._bad if self.bot.time - at < BAD_SPOT_S]

    def avoided(self, spot: Point2) -> bool:
        """A spot a build order was not taken at lately, or one a build order is on its way to."""
        spots = [p for p, _ in self._bad] + [s.spot for s in self._builds]
        return any(spot.distance_to(p) < SPOT for p in spots)

    def other_expansion(self) -> Point2 | None:
        """The nearest expansion to the main with no townhall and no enemy building by it, not
        avoided (the next one refused its townhall)."""
        bot = self.bot
        gap = bot.EXPANSION_GAP_THRESHOLD
        taken = [*bot.townhalls, *bot.enemy_structures]
        locations: list[Point2] = list(bot.expansion_locations_list)
        free = [
            p
            for p in locations
            if not self.avoided(p) and all(u.distance_to(p) >= gap for u in taken)
        ]
        return min(free, key=bot.start_location.distance_to) if free else None

    def free_geyser(self) -> Unit | None:
        bot = self.bot
        taken = [g.position for g in bot.gas_buildings]
        for hall in bot.townhalls.ready:
            for g in bot.vespene_geyser.closer_than(10, hall):
                if all(g.position.distance_to(p) > 1 for p in taken) and not self.avoided(
                    g.position
                ):
                    return g
        return None

    async def place(self, item: UnitTypeId) -> Point2 | None:
        """Near the main: Terran with room for an add-on, Protoss by a pylon, Zerg on creep."""
        bot = self.bot
        toward = bot.start_location.towards(bot.game_info.map_center, 7)
        if self.race == "protoss" and item != UnitTypeId.PYLON:
            pylons = bot.structures(UnitTypeId.PYLON).ready
            if not pylons:
                return None
            toward = pylons.closest_to(bot.start_location).position.towards(
                bot.game_info.map_center, 3
            )
        addon = self.race == "terran" and item in ADDON_MAKERS
        for near in (toward, *(toward.offset(d) for d in AROUND)):
            spot = await bot.find_placement(item, near=near, max_distance=20, addon_place=addon)
            if spot is None or not self.avoided(spot):
                return spot
        return None

    async def addon(self, item: UnitTypeId) -> bool:
        """A tech lab or reactor on an idle finished building without one; done once it shows
        (`_addon_shown`). A tech lab step with every such building on a reactor: the build's
        add-on swap (`swap`)."""
        bot = self.bot
        kind, ability = ADDONS[item]
        shown = self._addon_shown(item, ability)
        if shown is not None:
            return shown
        ready = bot.structures(kind).ready
        bare = [b for b in ready if not b.has_add_on and not b.is_flying]
        reactors = self._swap is not None or any(b.has_reactor for b in ready)
        if item in TECHLABS and not bare and reactors:
            return await self.swap(kind)
        if not bot.can_afford(item):
            return False
        for b in bare:
            if not raw_orders(b) and bot.time - self._ordered.get(b.tag, -99.0) >= REORDER_S:
                await self.order([b.tag], ability)
                self._ordered[b.tag] = bot.time  # production leaves it alone meanwhile
                self._addon_sent[b.tag] = (item, bot.time)
                self.why = "add-on ordered"
                return False
        return False

    def _addon_shown(self, item: UnitTypeId, ability: AbilityId) -> bool | None:
        """An add-on ordered at an earlier look: True once it shows (the add-on, or the order
        on its building), False while it may still show, None when it never came (ordered
        again). 2026-11-27: minedrop's Factory Tech Lab counted as done at the order, and the
        factory trained a widow mine instead (production's order a second later, before the
        add-on's order showed): no tech lab, so no tanks all game."""
        bot = self.bot
        for tag, (what, at) in list(self._addon_sent.items()):
            if what != item:
                continue
            b = bot.structures.find_by_tag(tag)
            if b is not None and (b.has_add_on or ability.value in raw_orders(b)):
                del self._addon_sent[tag]
                return True
            if b is not None and bot.time - at < REORDER_S:
                self.why = "add-on ordered"
                return False
            del self._addon_sent[tag]
            self.addons_not_taken += 1
            self.why = f"add-on order not taken ({self.addons_not_taken}x)"
        return None

    # ------------------------------------------------------------ the add-on swap

    def held(self, tag: int) -> bool:
        """One of the swap's two buildings: production leaves it alone, so it can lift once
        its current order is done."""
        s = self._swap
        return s is not None and tag in (s.taker, s.donor) and self.bot.time - s.seen < SWAP_HOLD_S

    def _addon_busy(self, building: Unit) -> bool:
        addon = self.bot.structures.find_by_tag(building.add_on_tag)
        return addon is not None and bool(raw_orders(addon))

    def _pick_swap(self, kind: UnitTypeId) -> Swap | None:
        bot = self.bot
        takers = [b for b in bot.structures(kind).ready if b.has_reactor and not b.is_flying]
        donors = [
            b
            for k in SWAP_DONORS
            if k != kind
            for b in bot.structures(k).ready
            if b.has_techlab and not b.is_flying
        ]
        if not takers or not donors:
            return None
        taker = min(takers, key=lambda b: len(raw_orders(b)))
        donor = min(donors, key=lambda b: (SWAP_DONORS.index(b.type_id), len(raw_orders(b))))
        return Swap(
            taker.tag, donor.tag, kind, donor.type_id, taker.position, donor.position, bot.time
        )

    async def swap(self, kind: UnitTypeId) -> bool:
        """The tech lab step of a build that swaps add-ons (tvtstd: the source's stim at 5:27
        with no barracks tech lab of its own): a `kind` on a reactor and a building of another
        kind on a tech lab lift off and each lands where the other stood. Driven by the step's
        looks: wait for both to be idle (`held` keeps production off them), lift, and once
        both fly, land; done when the land orders are sent, as a building step is when its
        worker is sent (the tracker counts the add-on as the `kind`'s tech lab once it lands).
        2026-11-27: the player gave tvtstd's swap step up ("no maker free")."""
        bot = self.bot
        self.why = "swapping add-ons"
        s = self._swap
        if s is not None and (bot.time - s.seen > SWAP_HOLD_S or s.kind != kind):
            s = None  # an old pick the step stopped looking at: pick again
        if s is None:
            s = self._swap = self._pick_swap(kind)
            if s is None:
                self.why = "no add-on to swap"
                return False
        s.seen = bot.time
        taker = bot.structures.find_by_tag(s.taker)
        donor = bot.structures.find_by_tag(s.donor)
        if taker is None or donor is None:
            self._swap = None  # one was destroyed
            return False
        if not s.lifted:
            if raw_orders(taker) or raw_orders(donor) or self._addon_busy(donor):
                return False
            await self.order([taker.tag], LIFT[s.kind])
            await self.order([donor.tag], LIFT[s.donor_kind])
            s.lifted = True
            return False
        if not (taker.is_flying and donor.is_flying) or raw_orders(taker) or raw_orders(donor):
            return False  # still lifting off
        await self.order([taker.tag], LAND[s.kind], s.donor_at)
        await self.order([donor.tag], LAND[s.donor_kind], s.taker_at)
        self._swap = None
        return True

    def ability(self, item: UnitTypeId, info: dict[str, Any]) -> AbilityId:
        """`creation_id` (the game data's creation ability, rule 3; the baneling morph by its
        name there), else burnysc2's table."""
        made = creation_id(self.bot, item)
        if made is not None:
            return AbilityId(made)
        ability = info["ability"]
        assert isinstance(ability, AbilityId)
        return ability

    # ------------------------------------------------------------ larva and buildings

    async def from_larva(self, item: UnitTypeId) -> bool:
        bot = self.bot
        info = TRAIN_INFO[UnitTypeId.LARVA].get(item)
        if info is None or not bot.larva or not bot.can_afford(item):
            return False
        required = info.get("required_building")
        if isinstance(required, UnitTypeId) and not has_ready(bot, required):
            return False
        larva = max(bot.larva, key=lambda u: u.tag)
        await self.order([larva.tag], self.ability(item, info))
        return True

    def drones_room(self) -> int:
        """Drones the money, the supply and the larva with no order allow at once (the money
        and the supply as this step's observation shows them: orders sent in it take none)."""
        bot = self.bot
        cost = max(1, bot.calculate_cost(UnitTypeId.DRONE).minerals)
        larva = sum(1 for u in bot.larva if not raw_orders(u))
        return max(0, min(int(bot.minerals) // cost, int(bot.supply_left), larva))

    async def drones(self, n: int) -> int:
        """Up to n drones, one larva and one order each (a person with the larva selected
        pressing D n times), the highest tags first as from_larva. Call with n from
        drones_room: the money is not checked again. The number ordered."""
        info = TRAIN_INFO[UnitTypeId.LARVA][UnitTypeId.DRONE]
        free = sorted((u for u in self.bot.larva if not raw_orders(u)), key=lambda u: -u.tag)
        for larva in free[: max(0, n)]:
            await self.order([larva.tag], self.ability(UnitTypeId.DRONE, info))
        return min(len(free), max(0, n))

    def unpowered(self, building: Any) -> bool:
        """A Protoss structure that needs power and has none. SC2 reports a nexus (and a
        pylon, a gas building) as not powered: they need none (2026-11-25: the simulated
        Protoss player in remind mode never trained a probe, 8 minutes on 12 workers)."""
        return (
            self.race == "protoss"
            and building.is_structure
            and building.type_id not in NEED_NO_POWER
            and not building.is_powered
        )

    async def at_maker(self, item: UnitTypeId, makers: list[UnitTypeId]) -> bool:
        bot = self.bot
        self.why = "not affordable" if not bot.can_afford(item) else "no maker free"
        if not bot.can_afford(item):
            return False
        for kind in makers:
            if kind == UnitTypeId.WARPGATE:
                continue  # warped in below
            info = TRAIN_INFO[kind][item]
            required = info.get("required_building")
            if isinstance(required, UnitTypeId) and not has_ready(bot, required):
                continue
            pool = bot.structures(kind).ready | bot.units(kind)
            for maker in pool:
                slots = 2 if maker.is_structure and maker.has_reactor else 1
                if len(raw_orders(maker)) >= slots or maker.is_flying or self.held(maker.tag):
                    continue
                if bot.time - self._ordered.get(maker.tag, -99.0) < REORDER_S:
                    continue  # just ordered (a morph shows a while later)
                if self.unpowered(maker):
                    continue
                if info.get("requires_techlab") and not maker.has_techlab:
                    continue
                await self.order([maker.tag], self.ability(item, info))
                self._ordered[maker.tag] = bot.time
                return True
        if UnitTypeId.WARPGATE in makers:
            return await self.warp_in(item)
        return False

    async def ready_gates(self, ability: AbilityId) -> list[Any]:
        """The warp gates that can warp this in now: the game's own answer (the button a
        person sees lit), asked once a game loop for all of them; one just ordered is left a
        moment (the next observation shows it cooling down). Before (2026-11-25): one try per
        gate every 15 s, whatever its cooldown."""
        bot = self.bot
        gates = list(bot.structures(UnitTypeId.WARPGATE).ready)
        loop = bot.state.game_loop
        if loop != self._ready_loop:
            answers = await bot.get_available_abilities(gates) if gates else []
            self._ready = {g.tag: set(a) for g, a in zip(gates, answers, strict=False)}
            self._ready_loop = loop
        t = bot.time
        return [
            g
            for g in gates
            if ability in self._ready.get(g.tag, set())
            and t - self._warp_tried.get(g.tag, -99.0) >= WARP_REORDER_S
        ]

    async def warp_in(self, item: UnitTypeId) -> bool:
        """At a ready warp gate, to an open powered spot by a pylon (the one nearest home
        first, then the next two)."""
        bot = self.bot
        info = TRAIN_INFO[UnitTypeId.WARPGATE].get(item)
        if info is None or not bot.can_afford(item):
            return False
        required = info.get("required_building")
        if isinstance(required, UnitTypeId) and not has_ready(bot, required):
            return False
        ability = info["ability"]
        assert isinstance(ability, AbilityId)
        gates = await self.ready_gates(ability)
        pylons = bot.structures(UnitTypeId.PYLON).ready
        if not gates or not pylons:
            return False
        for pylon in sorted(pylons, key=lambda p: p.distance_to(bot.start_location))[:3]:
            near = pylon.position
            points = [
                Point2((near.x + r * math.cos(a), near.y + r * math.sin(a)))
                for r in (3.0, 4.5, 6.0)
                for a in (2 * math.pi * i / 12 for i in range(12))
            ]
            points = [
                p for p in points if bot.in_pathing_grid(p) and bot.state.psionic_matrix.covers(p)
            ]
            if not points:
                continue
            fits = await bot.can_place(ability, points)
            open_points = [p for p, ok in zip(points, fits, strict=True) if ok]
            if not open_points:
                continue
            gate = gates[0]
            self._warp_tried[gate.tag] = bot.time
            await self.order([gate.tag], ability, open_points[0])
            return True
        return False

    # ------------------------------------------------------------ the copilot's jobs, by hand

    async def train_worker(self) -> bool:
        """At an idle townhall (Zerg: from a larva)."""
        if self.race == "zerg":
            return await self.from_larva(UnitTypeId.DRONE)
        return await self.at_maker(self.worker, makers_of(self.worker))

    async def supply_building(self) -> bool:
        return await self.make(self.supply)

    async def to_minerals(self, tags: list[int]) -> bool:
        """Each worker to the minerals of the finished townhall nearest it (a person clicks the
        patch by the base the worker stands at; 2026-11-25: every idle worker went to the
        main's, 28 mining there and 3 at the natural): one order per base."""
        halls = self.mining_halls()
        workers = self.bot.workers.tags_in(tags)
        if not workers or not halls:
            mineral = self.home_mineral()
            if not tags or mineral is None:
                return False
            await self.order(tags, GATHER[self.worker], mineral)
            return True
        groups: dict[int, list[int]] = {}
        for w in workers:
            hall = min(halls, key=lambda h: h.distance_to(w))
            mineral = self.mineral_at(hall)
            if mineral is not None:
                groups.setdefault(mineral, []).append(w.tag)
        for mineral, group in groups.items():
            await self.order(group, GATHER[self.worker], mineral)
        return bool(groups)

    async def rally(self, hall: Unit) -> bool:
        """The townhall's worker rally onto its minerals: workers made there go mining."""
        mineral = self.mineral_at(hall)
        if mineral is None:
            return False
        await self.order([hall.tag], RALLY[self.race], mineral)
        return True

    async def transfer(self, source: Unit, target: Unit, n: int) -> int:
        """Up to n workers mining at `source` onto `target`'s minerals (one box-selected
        order; empty-handed ones first). Returns how many were sent."""
        mineral = self.mineral_at(target)
        if mineral is None or n <= 0:
            return 0
        miners = self.miners_at(source)
        picked = sorted(miners, key=lambda w: (w.is_carrying_resource, w.distance_to(target)))
        tags = [w.tag for w in picked[:n]]
        if not tags:
            return 0
        await self.order(tags, GATHER[self.worker], mineral)
        return len(tags)

    async def fill_gas(self, gas: Unit, n: int) -> bool:
        """n mining workers nearest the gas building onto it (one group order)."""
        bot = self.bot
        miners = [w for w in bot.workers if raw_orders(w)[:1] and raw_orders(w)[0] in MINING]
        picked = sorted(miners, key=lambda w: w.distance_to(gas))[:n]
        if len(picked) < n or n <= 0:
            return False
        await self.human.right_click([w.tag for w in picked], gas.tag)
        self.actions += 1
        return True
