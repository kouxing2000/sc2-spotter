"""What differs by the teammate's race (deviation 331): its worker, town hall, supply and gas
buildings, what it builds and trains and with what ability, what each needs first. Protoss is
T1's teammate; Terran is the defender of 2v3 and 2v4 (Steven, 2026-12-15: "人族架坦克好防守",
"我用航母": tanks sieged behind a bunker hold the front while he attacks with carriers).

copilot/teammate/teammate.py reads everything race-specific from its kit; copilot/teammate/
plan.py decides what to build after the opening for each race (`after_opening`,
`after_opening_terran`). Every id below is checked against the installed burnysc2 (rule 3,
tests/test_teammate.py).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId


@dataclass(frozen=True)
class Kit:
    race: str
    worker: UnitTypeId
    hall: str  # the town hall it builds (an item name: UnitTypeId's)
    halls: frozenset[UnitTypeId]  # counted as its town halls
    train_worker: AbilityId
    supply: str  # the supply building
    supply_types: frozenset[UnitTypeId]  # finished ones count (a lowered depot too)
    gas: str  # the gas building
    gas_types: frozenset[UnitTypeId]
    gas_carry: BuffId  # a worker carrying gas from its gas building
    gather: AbilityId  # a worker to a mineral field or a gas building
    build: Mapping[str, AbilityId]  # buildings a worker places
    train: Mapping[str, tuple[str, AbilityId]]  # unit -> (the building that trains it, ability)
    # an item -> a finished building it needs first (a unit, or a building a worker places)
    needs: Mapping[str, str] = field(default_factory=dict)
    # add-ons: item -> (the building it is built on, ability); a unit that needs one
    addons: Mapping[str, tuple[str, AbilityId]] = field(default_factory=dict)
    needs_addon: Mapping[str, str] = field(default_factory=dict)
    powered: frozenset[str] = frozenset()  # placed next to a finished pylon (Protoss)
    with_addon: frozenset[str] = frozenset()  # placed with room for an add-on on its right
    chrono: bool = False  # chrono boost (Protoss)

    @property
    def worker_item(self) -> str:
        return self.worker.name

    @property
    def hall_types(self) -> frozenset[UnitTypeId]:
        return self.halls

    @property
    def producers(self) -> frozenset[str]:
        """The buildings that train its army."""
        return frozenset(producer for producer, _ in self.train.values())

    def is_hall(self, kind: UnitTypeId) -> bool:
        return kind in self.halls


PROTOSS = Kit(
    race="protoss",
    worker=UnitTypeId.PROBE,
    hall="NEXUS",
    halls=frozenset({UnitTypeId.NEXUS}),
    train_worker=AbilityId.NEXUSTRAIN_PROBE,
    supply="PYLON",
    supply_types=frozenset({UnitTypeId.PYLON}),
    gas="ASSIMILATOR",
    gas_types=frozenset({UnitTypeId.ASSIMILATOR, UnitTypeId.ASSIMILATORRICH}),
    gas_carry=BuffId.CARRYHARVESTABLEVESPENEGEYSERGASPROTOSS,
    gather=AbilityId.HARVEST_GATHER_PROBE,
    build={
        "PYLON": AbilityId.PROTOSSBUILD_PYLON,
        "GATEWAY": AbilityId.PROTOSSBUILD_GATEWAY,
        "CYBERNETICSCORE": AbilityId.PROTOSSBUILD_CYBERNETICSCORE,
        "NEXUS": AbilityId.PROTOSSBUILD_NEXUS,
        "ASSIMILATOR": AbilityId.PROTOSSBUILD_ASSIMILATOR,
    },
    train={
        "ZEALOT": ("GATEWAY", AbilityId.GATEWAYTRAIN_ZEALOT),
        "STALKER": ("GATEWAY", AbilityId.GATEWAYTRAIN_STALKER),
    },
    needs={"STALKER": "CYBERNETICSCORE"},
    powered=frozenset({"GATEWAY", "CYBERNETICSCORE"}),
    chrono=True,
)

TERRAN = Kit(
    race="terran",
    worker=UnitTypeId.SCV,
    hall="COMMANDCENTER",
    halls=frozenset(
        {UnitTypeId.COMMANDCENTER, UnitTypeId.ORBITALCOMMAND, UnitTypeId.PLANETARYFORTRESS}
    ),
    train_worker=AbilityId.COMMANDCENTERTRAIN_SCV,
    supply="SUPPLYDEPOT",
    supply_types=frozenset({UnitTypeId.SUPPLYDEPOT, UnitTypeId.SUPPLYDEPOTLOWERED}),
    gas="REFINERY",
    gas_types=frozenset({UnitTypeId.REFINERY, UnitTypeId.REFINERYRICH}),
    gas_carry=BuffId.CARRYHARVESTABLEVESPENEGEYSERGAS,
    gather=AbilityId.HARVEST_GATHER_SCV,
    build={
        "SUPPLYDEPOT": AbilityId.TERRANBUILD_SUPPLYDEPOT,
        "BARRACKS": AbilityId.TERRANBUILD_BARRACKS,
        "REFINERY": AbilityId.TERRANBUILD_REFINERY,
        "COMMANDCENTER": AbilityId.TERRANBUILD_COMMANDCENTER,
        "FACTORY": AbilityId.TERRANBUILD_FACTORY,
        "BUNKER": AbilityId.TERRANBUILD_BUNKER,
        "ENGINEERINGBAY": AbilityId.TERRANBUILD_ENGINEERINGBAY,
        "MISSILETURRET": AbilityId.TERRANBUILD_MISSILETURRET,
    },
    train={
        "MARINE": ("BARRACKS", AbilityId.BARRACKSTRAIN_MARINE),
        "SIEGETANK": ("FACTORY", AbilityId.FACTORYTRAIN_SIEGETANK),
    },
    needs={
        "BARRACKS": "SUPPLYDEPOT",
        "FACTORY": "BARRACKS",
        "BUNKER": "BARRACKS",
        "MISSILETURRET": "ENGINEERINGBAY",
        "FACTORYTECHLAB": "FACTORY",
    },
    addons={"FACTORYTECHLAB": ("FACTORY", AbilityId.BUILD_TECHLAB_FACTORY)},
    needs_addon={"SIEGETANK": "FACTORYTECHLAB"},
    with_addon=frozenset({"BARRACKS", "FACTORY"}),
)

KITS = {"protoss": PROTOSS, "terran": TERRAN}
# an add-on's center from its building's center (a 3x3 building, the 2x2 add-on on its right)
ADDON_OFFSET = (2.5, -0.5)
