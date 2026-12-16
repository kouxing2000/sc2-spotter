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
                a tech lab where one is needed); a gateway unit also warps in at a warp gate.
                A build step's add-on that is a swap ("Swap Factory to Reactor": `is_swap`)
                lifts the step's building and another's and lands each on the other's spot
                (`swap`); a step's unit or research that needs a tech lab none of its buildings
                has gets one first (`fit_techlab`: hellbanshee's stim, tvpstd's tank)
  research      at an idle finished building that researches it
  mining        idle workers to the minerals of the finished townhall nearest them; a
                townhall's worker rally onto its minerals; n workers mining at one base to
                another's minerals (one box-selected order each: the transfers, simtest)
Every one checks the money (with supply) and the required building first; False: not now.
The race parts are the placement and the warp-in; the rest is one path for every race.
Terran placement keeps free the add-on spot of every barracks, factory and starport without one
and the spots of build orders on their way (`kept_free`): find_placement's spot when it keeps
them, else the copilot's grid (copilot/macro/placement.py), noted. 2026-12-04, libpractice: the
add-on orders after the 3rd barracks and the engineering bay never came.
Modeled on protoss_build.py and zerg_build.py, which stay as they are.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, NamedTuple

from sc2.constants import EQUIVALENTS_FOR_TECH_PROGRESS
from sc2.data import Race
from sc2.dicts.unit_research_abilities import RESEARCH_INFO
from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId
from sc2.position import Point2

from copilot.macro.placement import ADDON_OFFSET, footprints, mining_lines, spaced_spots
from scenarios.zerg_common import baneling_morph

if TYPE_CHECKING:
    from sc2.unit import Unit

    from copilot.bot import CopilotBot
    from copilot.coach.build_tracker import BuildStep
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
TOWNHALL_NAMES = frozenset(t.name for t in TOWNHALLS)
GAS_NAMES = frozenset(g.name for g in GAS_BUILDINGS)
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
FLYING = {
    UnitTypeId.BARRACKS: UnitTypeId.BARRACKSFLYING,
    UnitTypeId.FACTORY: UnitTypeId.FACTORYFLYING,
    UnitTypeId.STARPORT: UnitTypeId.STARPORTFLYING,
}
TECHLAB_OF = {kind: lab for lab, (kind, _) in ADDONS.items() if lab in TECHLABS}
ADDON_NAMES = frozenset(a.name for a in ADDONS)
# a swap step's words (builds/terran/README.md: a swap is a step on the new owner's add-on type,
# "Swap Factory to Reactor", "重工厂换到反应堆上"); an add-on step's words for whom it is
ZH_NAME = {UnitTypeId.BARRACKS: "兵营", UnitTypeId.FACTORY: "重工厂", UnitTypeId.STARPORT: "星港"}
SWAP_WORDS = ("换到", "交换")
SWAP_DONORS = (UnitTypeId.STARPORT, UnitTypeId.BARRACKS, UnitTypeId.FACTORY)  # whose tech lab first
SWAP_HOLD_S = 5.0  # the swap's two buildings get no other orders until this after its last look
PLACE_REACH = 20  # find_placement's max_distance; the grid's reach when its spot is in the way
REORDER_S = 5.0  # a unit or building given an order is not given another this soon
WARP_REORDER_S = 2.0  # a warp gate just ordered: its cooldown shows in a later observation
WARP_GAP = 1.5  # a warp-in spot this close to one a warp-in went to lately: taken (warp_points)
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
# where a Protoss step's words put its building (base_of): 1 the natural, 2 the third (our town
# halls by distance from the main; the main is 0)
BASE_WORDS = ((1, ("分矿", "二矿")), (2, ("三矿",)))
BASE_WORDS_EN = re.compile(r"\b(?:at|by|on|in front of) the (natural|third)\b")
BASE_EN = {"natural": 1, "third": 2}
BASE_FRONT = 6  # its pylon this far from the town hall, away from the minerals
BASE_POWER_REACH = 4  # a building at a base: this close to that pylon (power radius 6.5)
POWER_REACH = 6  # then anywhere that pylon powers (radius 6.5)
CHOKE_BACK = 4  # the natural's pylon this far inside its choke (a map with one)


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


# ------------------------------------------------------------ a build's add-on swaps (pure)


def is_swap(step: BuildStep) -> bool:
    """An add-on step that moves its building onto another one's add-on: its label says "Swap"
    or its words 换到 / 交换 (hellbanshee's "Swap Factory to Reactor", tvtstd's 兵营和星港交换挂件).
    Before (2026-12-04): the player built the factory a reactor of its own, the barracks kept
    its reactor, and the barracks tech lab step had nothing to swap with ("no add-on to swap"):
    no stim all game (hellbanshee, libpractice)."""
    if step.item not in ADDON_NAMES:
        return False
    return step.label.lower().startswith("swap") or any(w in step.say for w in SWAP_WORDS)


def base_of(step: BuildStep) -> int | None:
    """Which of our bases a Protoss step's words put its building at, as Steven reads them:
    1 the natural (分矿, 二矿, "at the natural"), 2 the third (三矿, "at the third"); None: the
    main, as before. Town halls and gas buildings have their own place (the next expansion, a
    free geyser). 2026-12-15, the 1v3 carrier turtle (`carrierturtle`): its cannons and
    batteries are "分矿光子炮"; the player put every Protoss building by the main's pylon, so
    the natural, where three computers come at 3:00, had none."""
    if step.item in TOWNHALL_NAMES or step.item in GAS_NAMES:
        return None
    for base, words in BASE_WORDS:
        if any(w in step.say for w in words):
            return base
    found = BASE_WORDS_EN.search(step.say_en.lower())
    return BASE_EN[found.group(1)] if found else None


def swap_donor(steps: Sequence[BuildStep], step: BuildStep) -> UnitTypeId | None:
    """Whose add-on a swap step takes, from the build: an earlier step of the same add-on
    (reactor, tech lab) on another building whose words say it is for this one (tvtmech's
    兵营科技挂件 "给星港用", a factory tech lab ordered after it), else the latest such step
    (tvt211's starport takes the factory reactor of 30 supply, not the barracks' of 21); None:
    the build has none."""
    item = UnitTypeId[step.item]
    taker = ADDONS[item][0]
    techlab = item in TECHLABS
    earlier: list[tuple[BuildStep, UnitTypeId]] = []
    for s in steps:
        if s.index >= step.index or s.item not in ADDON_NAMES:
            continue
        other = UnitTypeId[s.item]
        kind = ADDONS[other][0]
        if kind != taker and (other in TECHLABS) == techlab:
            earlier.append((s, kind))
    zh, en = f"给{ZH_NAME[taker]}用", f"for the {taker.name.lower()}"
    meant = [k for s, k in earlier if zh in s.say or en in s.say_en.lower()]
    if meant:
        return meant[-1]
    return earlier[-1][1] if earlier else None


# ------------------------------------------------------------ Terran placement (pure)


class Keep(NamedTuple):
    """A square a new building must not stand on: its center, half its side, what it is."""

    x: float
    y: float
    half: float
    what: str


def addon_spot(at: Point2) -> Point2:
    """Where a barracks, factory or starport at `at` has its add-on (burnysc2's
    Unit.add_on_position; copilot/macro/placement.py ADDON_OFFSET)."""
    return Point2((at.x + ADDON_OFFSET[0], at.y + ADDON_OFFSET[1]))


def overlaps(at: Point2, half: float, keep: Keep) -> bool:
    """A square of `half` at `at` and `keep` share ground (touching is not)."""
    reach = half + keep.half - 1e-6
    return abs(at.x - keep.x) < reach and abs(at.y - keep.y) < reach


def warp_points(points: Sequence[Point2], warped: Sequence[Point2]) -> list[Point2]:
    """The points no warp-in went to lately (WARP_GAP from each). The game answers can_place
    from this observation, before the warp-ins sent in it: each later one of a production look
    went to the first one's spot and was refused (2026-12-04, adept: 23 of 74 warp-in orders
    came; the refused ones counted as adepts that never came, and adepts were left 60 s)."""
    return [p for p in points if all(p.distance_to(q) >= WARP_GAP for q in warped)]


def in_the_way(item: UnitTypeId, at: Point2, half: float, keep: Sequence[Keep]) -> str | None:
    """What a building of `item` at `at` (and its add-on, for a barracks, factory or starport)
    would stand on among `keep`; None: nothing."""
    squares = [(at, half)]
    if item in ADDON_MAKERS:
        squares.append((addon_spot(at), 1.0))
    for k in keep:
        if any(overlaps(p, h, k) for p, h in squares):
            return k.what
    return None


class Hands:
    def __init__(
        self, bot: CopilotBot, human: SyntheticHuman, race: str, notes: list[str] | None = None
    ) -> None:
        self.bot = bot
        self.notes = notes if notes is not None else []  # for the report (simtest's notes)
        self._refused: dict[int, str] = {}  # building -> what stood on its add-on's spot
        self.human = human
        self.race = race
        self.worker = WORKER[race]
        self.supply = SUPPLY[race]
        self._warp_tried: dict[int, float] = {}
        self._warped: list[tuple[Point2, float]] = []  # where warp-ins went lately, when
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
        self._choke: tuple[Point2, ...] | None = None  # our natural's choke (natural_choke)

    async def order(
        self, tags: list[int], ability: AbilityId, target: Any = None, queue: bool = False
    ) -> None:
        await self.human.order(tags, ability, target, queue=queue)
        self.actions += 1

    # ------------------------------------------------------------ what a step names

    async def make(
        self,
        item: UnitTypeId,
        at_home: bool = False,
        *,
        swap: bool = False,
        donor: UnitTypeId | None = None,
        fit: bool = False,
        base: int | None = None,
    ) -> bool:
        """`at_home`: a townhall in the main, not at the next expansion (a macro hatchery).
        `base`: a Protoss building at our natural or third (base_of, the step's words).
        A build step's: `swap`, an add-on step that is a swap (`is_swap`; `donor`: whose
        add-on, `swap_donor`); `fit`, a unit that needs a tech lab gets one first.
        True: an order went out (a worker's build: `sent`, done once `check` says so)."""
        self.sent = None
        self.why = "not affordable" if not self.bot.can_afford(item) else "no maker free"
        if item in ADDONS:
            return await self.addon(item, swap, donor)
        makers = makers_of(item)
        if not makers:
            self.why = "nothing makes it"
            return False
        if self.worker in makers:
            return await self.build(item, at_home, base)
        if UnitTypeId.LARVA in makers:
            return await self.from_larva(item)
        return await self.at_maker(item, makers, fit)

    async def research(self, upgrade: UpgradeId) -> bool:
        """At an idle finished researcher; one researched at a tech lab none of its buildings
        has gets one first (`fit_techlab`; a research is always a build step's)."""
        bot = self.bot
        self.sent = None
        self.why = "not affordable" if not bot.can_afford(upgrade) else "no researcher free"
        for kind, table in RESEARCH_INFO.items():
            info = table.get(upgrade)
            if info is None:
                continue
            required = info.get("required_building")
            if isinstance(required, UnitTypeId) and not has_ready(bot, required):
                return False
            if kind in TECHLABS and await self.fit_techlab(kind):
                return False
            if not bot.can_afford(upgrade):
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

    async def build(self, item: UnitTypeId, at_home: bool = False, base: int | None = None) -> bool:
        """`base` (base_of): a Protoss building at our natural or third, by a pylon in front of
        it; with none there yet, that pylon is ordered first (False: the step is not done)."""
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
            hall = self.base_hall(base) if base is not None and self.race == "protoss" else None
            placed = await (self.place(item) if hall is None else self.at_base(item, hall))
            if placed is None:
                return False
            if hall is not None and item not in NEED_NO_POWER and not self.powered_at(hall):
                return await self.base_pylon(placed)  # placed: the pylon's spot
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
        """Near the main: Terran with room for an add-on, Protoss by a pylon, Zerg on creep.
        Terran: not on a spot `kept_free` (find_placement keeps only this building's own add-on
        spot): then the grid's spot (`grid_spot`), noted."""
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
        keep = self.kept_free() if self.race == "terran" else []
        half = self.half_size(item) if keep else 0.0
        for near in (toward, *(toward.offset(d) for d in AROUND)):
            spot = await bot.find_placement(
                item, near=near, max_distance=PLACE_REACH, addon_place=addon
            )
            if spot is None:
                return None
            if self.avoided(spot):
                continue
            what = in_the_way(item, spot, half, keep)
            if what is None:
                return spot
            found = await self.grid_spot(item, near, half, keep)
            instead = f"({found.x:.1f}, {found.y:.1f})" if found is not None else "no spot"
            self.note(f"{item.name} at ({spot.x:.1f}, {spot.y:.1f}) on {what}: {instead}")
            return found
        return None

    def base_hall(self, base: int) -> Unit | None:
        """Our town hall `base` (base_of): 1 the nearest to the main but the main's own, 2 the
        next; None while we have none there (then the main, as before)."""
        bot = self.bot
        start = bot.start_location
        halls = sorted(
            (h for h in bot.townhalls if h.distance_to(start) > SPOT * 5),
            key=lambda h: h.distance_to(start),
        )
        return halls[base - 1] if len(halls) >= base else None

    def front(self, hall: Unit) -> Point2:
        """Where a base's pylon goes: the natural of a map with a choke there
        (config/map_terrain.yaml, deviation 315): CHOKE_BACK inside the choke, so the cannons
        hold it; else in front of the town hall, away from its minerals (toward the map center
        without any)."""
        choke = self.natural_choke(hall)
        if choke is not None:
            return choke.towards(hall.position, CHOKE_BACK)
        return hall.position.towards(self.facing(hall), BASE_FRONT)

    def facing(self, hall: Unit) -> Point2:
        """Where a base's buildings face: its choke, else away from its minerals."""
        bot = self.bot
        choke = self.natural_choke(hall)
        if choke is not None:
            return choke
        fields = bot.mineral_field.closer_than(BASE_RADIUS, hall)
        if fields:
            away = hall.position + (hall.position - fields.center)
            if away.distance_to(hall.position) > 0.1:
                return hall.position.towards(away, 2 * BASE_FRONT)
        return hall.position.towards(bot.game_info.map_center, 2 * BASE_FRONT)

    def natural_choke(self, hall: Unit) -> Point2 | None:
        """Our natural's choke, when `hall` is the natural and the map has one there."""
        if self._choke is None:
            from copilot.map_terrain import read_table

            name = str(getattr(getattr(getattr(self.bot, "cfg", None), "game", None), "map", ""))
            start = self.bot.start_location
            at = read_table().choke(name, (start.x, start.y)) if name else None
            self._choke = (Point2(at),) if at is not None else ()
        if not self._choke or self.base_hall(1) is not hall:
            return None
        return self._choke[0]

    def base_pylons(self, hall: Unit) -> list[Point2]:
        """The pylons by a base's front (any progress), and the ones ordered there."""
        front = self.front(hall)
        near = BASE_FRONT + BASE_POWER_REACH
        stood = [p.position for p in self.bot.structures(UnitTypeId.PYLON).closer_than(near, front)]
        ordered = [
            s.spot
            for s in self._builds
            if s.item == UnitTypeId.PYLON and s.spot.distance_to(front) < near
        ]
        return stood + ordered

    def powered_at(self, hall: Unit) -> bool:
        """A finished pylon by the base's front."""
        front = self.front(hall)
        near = BASE_FRONT + BASE_POWER_REACH
        return bool(self.bot.structures(UnitTypeId.PYLON).ready.closer_than(near, front))

    async def at_base(self, item: UnitTypeId, hall: Unit) -> Point2 | None:
        """Where at a base: by its finished pylon (within BASE_POWER_REACH: powered); none: the
        pylon's own spot in front of it (build orders it then), None while one is on its way."""
        bot = self.bot
        pylons = bot.structures(UnitTypeId.PYLON).ready
        front = self.front(hall)
        near = BASE_FRONT + BASE_POWER_REACH
        if item in NEED_NO_POWER or not self.powered_at(hall):
            if item not in NEED_NO_POWER and self.base_pylons(hall):
                self.why = "waiting for the pylon there"
                return None
            spot = await bot.find_placement(UnitTypeId.PYLON, near=front, max_distance=BASE_FRONT)
            return spot if spot is not None and not self.avoided(spot) else None
        pylon = pylons.closer_than(near, front).closest_to(front)
        tries = (
            (pylon.position.towards(self.facing(hall), 2), BASE_POWER_REACH),
            (pylon.position, POWER_REACH),  # a narrow choke: anywhere the pylon powers
        )
        for near_at, reach in tries:
            spot = await bot.find_placement(item, near=near_at, max_distance=reach)
            if spot is not None and not self.avoided(spot):
                return spot
        self.why = "no room by the pylon there"
        return None

    async def base_pylon(self, spot: Point2) -> bool:
        """The pylon a building at a base waits for, ordered by a mining worker; False either
        way: the step is done only once its own building stands."""
        bot = self.bot
        info = TRAIN_INFO[self.worker][UnitTypeId.PYLON]
        worker = self.mining_worker(spot)
        if worker is None or not bot.can_afford(UnitTypeId.PYLON):
            return False
        ability = info["ability"]
        assert isinstance(ability, AbilityId)
        await self.order([worker.tag], ability, spot)
        mineral = self.home_mineral()
        if mineral is not None:
            await self.order([worker.tag], GATHER[self.worker], mineral, queue=True)
        before = frozenset(s.tag for s in bot.structures.closer_than(SPOT, spot))
        self._builds.append(
            Sent(UnitTypeId.PYLON, worker.tag, ability.value, spot, bot.time, before)
        )
        self.why = "a pylon there first"
        self.note(f"a pylon at ({spot.x:.1f}, {spot.y:.1f}) for a building at a base")
        return False

    def half_size(self, item: UnitTypeId) -> float:
        """Half the side of `item`'s footprint: the game data's (rule 3), else a 3x3's."""
        units = getattr(getattr(self.bot, "game_data", None), "units", None) or {}
        data = units.get(item.value)
        radius = getattr(data, "footprint_radius", None) if data is not None else None
        return float(radius) if radius else 1.5

    def kept_free(self) -> list[Keep]:
        """What a new Terran building must not stand on: the add-on spot of every barracks,
        factory and starport on the ground without an add-on (finished or not), and the build
        orders on their way (their spots; a production building's add-on spot too)."""
        keep: list[Keep] = []
        for s in self.bot.structures:
            if s.type_id in ADDON_MAKERS and not getattr(s, "has_add_on", False):
                p = addon_spot(s.position)
                keep.append(Keep(p.x, p.y, 1.0, f"the add-on spot of a {s.type_id.name}"))
        for sent in self._builds:
            at = sent.spot
            keep.append(
                Keep(at.x, at.y, self.half_size(sent.item), f"the {sent.item.name} ordered")
            )
            if sent.item in ADDON_MAKERS:
                p = addon_spot(at)
                keep.append(Keep(p.x, p.y, 1.0, f"the add-on spot of the {sent.item.name} ordered"))
        return keep

    async def grid_spot(
        self, item: UnitTypeId, near: Point2, half: float, keep: list[Keep]
    ) -> Point2 | None:
        """The copilot's grid around `near` (copilot/macro/placement.py: a lane around every
        structure, mineral field and geyser, production buildings' add-on spots kept, out of
        the mining paths), nothing on `keep`: the nearest spot the game says can be placed
        (with its add-on spot, for a barracks, factory or starport)."""
        bot = self.bot
        taken = footprints(bot) + [(k.x, k.y, k.half) for k in keep]
        grid = spaced_spots((near.x, near.y), 2 * half, PLACE_REACH, taken, mining_lines(bot))
        spots = [Point2(p) for p in grid]
        spots = [p for p in spots if not (in_the_way(item, p, half, keep) or self.avoided(p))]
        if not spots:
            return None
        fits = await bot.can_place(item, spots)
        spots = [p for p, ok in zip(spots, fits, strict=True) if ok]
        if item in ADDON_MAKERS and spots:
            free = await bot.can_place(UnitTypeId.SUPPLYDEPOT, [addon_spot(p) for p in spots])
            spots = [p for p, ok in zip(spots, free, strict=True) if ok]  # a 2x2, as burnysc2
        return spots[0] if spots else None

    def note(self, text: str) -> None:
        t = self.bot.time
        self.notes.append(f"{int(t // 60)}:{int(t % 60):02d} {text}")

    async def addon(
        self, item: UnitTypeId, swap: bool = False, donor: UnitTypeId | None = None
    ) -> bool:
        """A tech lab or reactor on an idle finished building without one; done once it shows
        (`_addon_shown`). The build's add-on swap (`swap`): a swap step (`is_swap`) with
        another building on that add-on (`donor`'s kind if the build says; one still building
        it is waited for), or a tech lab step with every such building on a reactor and none
        coming (tvtstd's before its words were read)."""
        bot = self.bot
        kind, ability = ADDONS[item]
        shown = self._addon_shown(item, ability)
        if shown is not None:
            return shown
        techlab = item in TECHLABS
        ready = bot.structures(kind).ready
        bare = [b for b in ready if not b.has_add_on and not b.is_flying]
        under_way = self._swap is not None and self._swap.kind == kind
        coming = len(bot.structures(kind)) > len(ready)  # one under construction: bare
        on_reactors = techlab and not bare and not coming and any(b.has_reactor for b in ready)
        if under_way or on_reactors or (swap and self._pick_swap(kind, techlab, donor)):
            return await self.swap(kind, techlab, donor)
        donors = [donor] if donor is not None else [k for k in SWAP_DONORS if k != kind]
        if swap and self._building_addon(donors, techlab):
            self.why = "waiting for the add-on to swap"  # tvpstd: the factory's still building
            return False
        await self._order_addon(item, bare)
        return False  # done once it shows

    def _building_addon(self, kinds: list[UnitTypeId], techlab: bool) -> bool:
        """A building of these kinds has that add-on (a tech lab, a reactor) ordered or under
        construction. 2026-12-04, tvpstd: the starport's swap step came while the factory's
        tech lab "给星港用" was 14 s into its construction, and the starport built its own."""
        return any(
            build.value in raw_orders(b)
            for addon, (k, build) in ADDONS.items()
            if k in kinds and (addon in TECHLABS) == techlab
            for b in self.bot.structures(k)
        )

    async def _order_addon(self, item: UnitTypeId, bare: list[Unit]) -> bool:
        """The add-on at the first idle one of `bare`, not ordered lately. True: ordered."""
        bot = self.bot
        _, ability = ADDONS[item]
        if not bot.can_afford(item):
            return False
        for b in bare:
            if not raw_orders(b) and bot.time - self._ordered.get(b.tag, -99.0) >= REORDER_S:
                await self.order([b.tag], ability)
                self._ordered[b.tag] = bot.time  # production leaves it alone meanwhile
                self._addon_sent[b.tag] = (item, bot.time)
                self.why = "add-on ordered"
                if b.tag in self._refused:  # the step's reason, if it gives up
                    self.why = f"add-on ordered again ({self._refused[b.tag]} on its spot)"
                return True
        return False

    async def fit_techlab(self, lab: UnitTypeId) -> bool:
        """A step's unit or research needs this tech lab and none of its buildings has one
        (hellbanshee's stim, "兵营挂科技" then "研究兴奋剂", after the starport took the
        barracks' tech lab; tvpstd's tank, "重工厂再挂科技" then "出坦克"): one on an idle bare
        building of its kind, as an add-on step (never a swap). True: ordered, or an order not
        shown yet; False: one is there or coming (the caller waits for it as for a busy one), a
        swap is landing, or no bare one is idle."""
        bot = self.bot
        kind, ability = ADDONS[lab]
        shown = self._addon_shown(lab, ability)
        if shown is False:
            return True
        if bot.structures(lab) or bot.structures(FLYING[kind]):
            return False
        if any(ability.value in raw_orders(b) for b in bot.structures(kind)):
            return False
        bare = [b for b in bot.structures(kind).ready if not b.has_add_on and not b.is_flying]
        if not await self._order_addon(lab, bare):
            return False
        self.why = f"{lab.name} ordered for it"
        return True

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
            if b is not None and tag not in self._refused:  # noted once a building
                on_it = self._refused[tag] = self._on_addon_spot(b) or "no structure"
                self.note(f"{item.name} order not taken; on its spot: {on_it}")
        return None

    def _on_addon_spot(self, building: Unit) -> str:
        """The structures standing on this building's add-on spot (what refused its add-on)."""
        spot = addon_spot(building.position)
        square = Keep(spot.x, spot.y, 1.0, "")
        names = {
            s.type_id.name
            for s in self.bot.structures
            if s.tag != building.tag
            and (radius := getattr(s, "footprint_radius", None))
            and overlaps(s.position, float(radius), square)
        }
        return ", ".join(sorted(names))

    # ------------------------------------------------------------ the add-on swap

    def held(self, tag: int) -> bool:
        """One of the swap's two buildings: production leaves it alone, so it can lift once
        its current order is done."""
        s = self._swap
        return s is not None and tag in (s.taker, s.donor) and self.bot.time - s.seen < SWAP_HOLD_S

    def _addon_busy(self, building: Unit) -> bool:
        if not building.has_add_on:
            return False
        addon = self.bot.structures.find_by_tag(building.add_on_tag)
        return addon is not None and bool(raw_orders(addon))

    def _pick_swap(
        self, kind: UnitTypeId, techlab: bool = True, donor_kind: UnitTypeId | None = None
    ) -> Swap | None:
        """A `kind` without that add-on (bare, or on the other one) and a building of another
        kind on it (`donor_kind`'s only, when the build says whose; else the starport's tech
        lab first)."""
        bot = self.bot

        def has(b: Unit) -> bool:
            return bool(b.has_techlab if techlab else b.has_reactor)

        takers = [b for b in bot.structures(kind).ready if not has(b) and not b.is_flying]
        kinds = [donor_kind] if donor_kind is not None else [k for k in SWAP_DONORS if k != kind]
        donors = [b for k in kinds for b in bot.structures(k).ready if has(b) and not b.is_flying]
        if not takers or not donors:
            return None
        taker = min(takers, key=lambda b: (len(raw_orders(b)), b.has_add_on))
        donor = min(donors, key=lambda b: (kinds.index(b.type_id), len(raw_orders(b))))
        return Swap(
            taker.tag, donor.tag, kind, donor.type_id, taker.position, donor.position, bot.time
        )

    async def swap(
        self, kind: UnitTypeId, techlab: bool = True, donor_kind: UnitTypeId | None = None
    ) -> bool:
        """The build's add-on swap: a `kind` without the add-on (bare, or on the other one)
        and a building of another kind on it lift off and each lands where the other stood
        (hellbanshee: the factory onto the barracks reactor, the barracks to the factory's
        spot; tvtstd: the barracks and the starport trade a reactor and a tech lab, the source's
        stim at 5:27 with no barracks tech lab of its own). Driven by the step's looks: wait
        for both to be idle (`held` keeps production off them), lift, and once both fly, land;
        done when the land orders are sent, as a building step is when its worker is sent (the
        tracker counts the add-on as the `kind`'s once it lands). 2026-11-27: the player gave
        tvtstd's swap step up ("no maker free")."""
        bot = self.bot
        self.why = "swapping add-ons"
        s = self._swap
        if s is not None and (bot.time - s.seen > SWAP_HOLD_S or s.kind != kind):
            s = None  # an old pick the step stopped looking at: pick again
        if s is None:
            s = self._swap = self._pick_swap(kind, techlab, donor_kind)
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
            busy = self._addon_busy(donor) or self._addon_busy(taker)
            if raw_orders(taker) or raw_orders(donor) or busy:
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

    async def at_maker(self, item: UnitTypeId, makers: list[UnitTypeId], fit: bool = False) -> bool:
        """`fit`: a unit that needs a tech lab none of its makers has gets one first
        (`fit_techlab`)."""
        bot = self.bot
        self.why = "not affordable" if not bot.can_afford(item) else "no maker free"
        for kind in makers if fit else ():
            lab = TECHLAB_OF.get(kind)
            needs = TRAIN_INFO[kind][item].get("requires_techlab")
            if lab is None or not needs or any(b.has_techlab for b in bot.structures(kind)):
                continue
            if await self.fit_techlab(lab):
                return False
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

    def could_make(self, item: UnitTypeId) -> bool:
        """Money aside: its required building finished and a maker of it there (with a tech
        lab, if it needs one; larva for a Zerg unit), busy or not. Production waits for the
        minerals of such a unit only (simtest._produce_one)."""
        bot = self.bot
        for kind in makers_of(item):
            info = TRAIN_INFO[kind][item]
            required = info.get("required_building")
            if isinstance(required, UnitTypeId) and not has_ready(bot, required):
                continue
            if kind == UnitTypeId.LARVA:
                if bot.larva:
                    return True
                continue
            pool = list(bot.structures(kind).ready) + list(bot.units(kind))
            needs = bool(info.get("requires_techlab"))
            if any(not needs or m.has_techlab for m in pool):
                return True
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
        first, then the next two), not one a warp-in went to lately (`warp_points`)."""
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
        t = bot.time
        self._warped = [(p, at) for p, at in self._warped if t - at < WARP_REORDER_S]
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
            points = warp_points(points, [p for p, _ in self._warped])
            if not points:
                continue
            fits = await bot.can_place(ability, points)
            open_points = [p for p, ok in zip(points, fits, strict=True) if ok]
            if not open_points:
                continue
            gate = gates[0]
            self._warp_tried[gate.tag] = t
            self._warped.append((open_points[0], t))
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
