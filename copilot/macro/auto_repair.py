"""auto_repair: SCVs repair damaged machines, and townhalls (Steven: "auto fix").

Two parts:

1. Autocast. Each SCV gets one short macro lease whose only command turns on SC2's repair
   autocast (raw `toggle_autocast`, ability EFFECT_REPAIR_SCV 316); it does not interrupt
   mining. The CommandLedger records it and BurnySink.flush sends it. SC2 then lets idle SCVs
   repair on their own (macro scenario 2026-11-22: an idle SCV started within 3.6 s), which is
   what escort SCVs near the tanks need. The game picks what an autocasting SCV repairs (any
   damaged machine or building near it); the copilot cannot filter those targets. An SCV the
   human toggled himself is never touched again.

2. Repair leases (Steven, 2026-11-22: "Pull a miner to repair"; autocast never uses mining SCVs).
   What gets one (Steven, 2026-11-25: buildings are not urgent unless it is a base; what he
   means by auto repair is our machines. His words: config/default.yaml): a machine (the game
   data's Mechanical attribute: tanks, thors, cyclones, hellions, mines, vikings, medivacs,
   ravens, liberators, banshees, battlecruisers... not a structure), and of the buildings only
   what `repair_structures` names: `townhalls` (the default: command center, orbital, planetary
   fortress), `townhalls+defense` (also bunkers and missile turrets), `all`, or `none`. Worst
   first within each group, the groups in this order: a machine in or near a fight (an enemy
   within `fight_radius`), a townhall under attack, the rest.
   For each such target, finished and below `damaged_below`, that has fewer
   than `repairers_per_target` SCVs repairing it, while minerals >= `repair_min_minerals` (it
   stops below `repair_stop_minerals`):
     - an escort SCV first: one that is not mining, within `escort_radius` of the target (pulled
       out with the tanks, Steven); restore "keep", so it stays with the army
     - else, only if the target is within `home_radius` of a finished townhall, the nearest mining
       SCV (not carrying, if possible); restore "prior": back to mining. Never pull a miner
       across the map.
   The lease sends EFFECT_REPAIR_SCV on the target and ends when the target is at
   `repaired_above`, gone, or minerals drop below the floor; a pulled miner's also when the
   target is no longer within `home_radius` (the army moved out: the miner went after a
   hellion across the map until repair_max_s, four of them at once, and took every macro
   lease slot; value run 2026-11-25, v-t-1v1-on-s1 8:40); at most `repair_max_s`, after which
   it re-checks and continues.

Switching auto_repair off later leaves the autocast it already turned on.
remind mode: the "repair" line when such a target (the same ones) has nobody repairing it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoRepairConfig, RestoreMode, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import WORKERS, MacroBase
from copilot.micro.base import Services
from copilot.races.base import RaceProfile
from copilot.snapshot import Snapshot, UnitView, distance

EFFECT_REPAIR_SCV = AbilityId.EFFECT_REPAIR_SCV.value  # Terran only (copilot/races/terran.py)
# repair_structures: townhalls+defense adds these (UnitTypeId names, checked in tests)
DEFENSE_STRUCTURES = frozenset({"BUNKER", "MISSILETURRET"})
IN_FIGHT, TOWNHALL_ATTACKED, THE_REST = 0, 1, 2  # the order targets are repaired in
STEP_SEEN_LOOPS = 6  # a repair assignment not stepped for this long has lost its lease


class AutoRepair(MacroBase):
    id = "auto_repair"

    def __init__(self, cfg: AutoRepairConfig, race: RaceProfile) -> None:
        super().__init__(cfg, race)
        self.repair = cfg
        self.mining = race.mining_ids
        self.toggled: set[int] = set()  # SCVs we turned repair autocast on for
        self.human_toggled: set[int] = set()  # never touch these
        self.repairing: dict[int, int] = {}  # SCV tag -> target tag, for active repair leases
        self._planned: dict[int, int] = {}  # this step's requests: SCV tag -> target tag
        self._stepped: dict[int, int] = {}  # SCV tag -> last loop its repair lease stepped
        self.repair_loops = seconds_to_loops(cfg.repair_max_s)
        # wire(): a unit type's (minerals, gas) from the game data (GameFacts.costs)
        self.costs: Callable[[str], tuple[int, int] | None] | None = None

    def wire(self, services: Services) -> None:
        """No repair that costs gas while there is none (test audit, 2026-11-25)."""
        self.costs = services.cost_of

    def note_human_toggles(self, ability_id: int, tags: Iterable[int]) -> None:
        if ability_id == EFFECT_REPAIR_SCV:
            self.human_toggled.update(tags)

    # ------------------------------------------------------------ targets and repairers

    def wanted(self, unit: UnitView) -> bool:
        """A repair target: a machine (Mechanical, not a structure, not a worker), or a
        structure `repair_structures` names."""
        if unit.type_name in WORKERS:
            return False
        if not unit.is_structure:
            return unit.is_mechanical
        which = self.repair.repair_structures
        if which == "all":
            return True
        if which == "none":
            return False
        townhall = unit.type_name in self.race.townhalls
        return townhall or (which == "townhalls+defense" and unit.type_name in DEFENSE_STRUCTURES)

    def urgency(self, unit: UnitView, snap: Snapshot) -> int:
        """IN_FIGHT (a machine with an enemy within fight_radius), TOWNHALL_ATTACKED, else
        THE_REST."""
        radius = self.repair.fight_radius
        near = any(distance(e.position, unit.position) <= radius for e in snap.enemies)
        if near and not unit.is_structure:
            return IN_FIGHT
        if near and unit.type_name in self.race.townhalls:
            return TOWNHALL_ATTACKED
        return THE_REST

    def damaged(self, snap: Snapshot) -> list[UnitView]:
        """The finished repair targets (`wanted`) below damaged_below: machines in a fight
        first, then a townhall under attack, then the rest; worst first within each."""
        hurt = [
            u
            for u in snap.own.values()
            if self.wanted(u)
            and u.build_progress >= 1.0
            and u.health_percentage < self.repair.damaged_below
            and snap.alive(u.tag)
            and self.payable(u, snap)
        ]
        return sorted(hurt, key=lambda u: (self.urgency(u, snap), u.health_percentage))

    def payable(self, target: UnitView, snap: Snapshot) -> bool:
        """With no gas, only what costs no gas (the game data): repairing a machine that cost
        gas takes gas, and the game refused it (NotEnoughVespene, 36 times: stalkers in the
        kite scenario, a siege tank; test audit, 2026-11-25). The bot reads every machine's
        cost (copilot/bot.py); a type without one is repaired as before."""
        if snap.vespene > 0 or self.costs is None:
            return True
        cost = self.costs(target.type_name)
        return cost is None or cost[1] == 0

    def repairers_of(self, target: int, snap: Snapshot) -> int:
        ordered = sum(
            1
            for u in snap.own.values()
            if u.order is not None
            and u.order.ability_id == EFFECT_REPAIR_SCV
            and u.order.target_tag == target
        )
        assigned = sum(1 for t in self.repairing.values() if t == target)
        return max(ordered, assigned)

    def near_home(self, target: UnitView, snap: Snapshot) -> bool:
        return any(
            distance(h.position, target.position) <= self.repair.home_radius
            for h in self.townhalls(snap)
        )

    def _prune(self, snap: Snapshot) -> None:
        """Forget repair assignments whose lease ended without `done` (override, death...)."""
        for tag in list(self.repairing):
            if snap.loop - self._stepped.get(tag, snap.loop) > STEP_SEEN_LOOPS:
                self.repairing.pop(tag, None)
                self._stepped.pop(tag, None)

    def repair_requests(self, snap: Snapshot) -> list[LeaseRequest]:
        self._planned = {}
        if not self.repair.pull_miner or snap.minerals < self.repair.repair_min_minerals:
            return []
        busy = set(self.repairing)
        scvs = [u for u in self.workers(snap) if u.tag not in busy]
        found = []
        for target in self.damaged(snap):
            if self.repairers_of(target.tag, snap) >= self.repair.repairers_per_target:
                continue
            free = [u for u in scvs if u.tag not in self._planned]
            mining = [u for u in free if u.order is not None and u.order.ability_id in self.mining]
            escorts = [
                u
                for u in free
                if u not in mining
                and distance(u.position, target.position) <= self.repair.escort_radius
            ]
            restore: RestoreMode
            if escorts:
                scv = min(escorts, key=lambda u: distance(u.position, target.position))
                restore = "keep"
            elif mining and self.near_home(target, snap):
                miners = self.off_gas(mining, snap)
                pool = [u for u in miners if not u.is_carrying] or miners
                scv = min(pool, key=lambda u: distance(u.position, target.position))
                restore = "prior"
            else:
                continue
            self._planned[scv.tag] = target.tag
            reason = f"repair {target.type_name} {target.tag} at {target.health_percentage:.2f}"
            found.append(
                self.request(scv.tag, reason=reason, restore=restore, max_loops=self.repair_loops)
            )
        return found

    # ------------------------------------------------------------ Behavior

    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]:
        self._prune(snap)
        requests = self.repair_requests(snap)
        skip = set(self.repairing) | set(self._planned) | self.toggled | self.human_toggled
        requests += [
            self.request(u.tag, reason="turn on repair autocast")
            for u in self.workers(snap)
            if u.tag not in skip
        ]
        return requests

    def step(self, unit: UnitView, lease: Lease, snap: Snapshot) -> Command | None:
        if lease.last_issued is None and unit.tag in self._planned:
            self.repairing[unit.tag] = self._planned.pop(unit.tag)
        target = self.repairing.get(unit.tag)
        if target is not None:
            self._stepped[unit.tag] = snap.loop
            return Command(EFFECT_REPAIR_SCV, target_tag=target)
        if lease.last_issued is not None or unit.tag in self.toggled:
            return None
        self.toggled.add(unit.tag)
        return Command.toggle_autocast(EFFECT_REPAIR_SCV)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        target_tag = self.repairing.get(unit.tag)
        if target_tag is not None:
            target = snap.own.get(target_tag)
            finished = (
                target is None
                or target.health_percentage >= self.repair.repaired_above
                or snap.minerals < self.repair.repair_stop_minerals
                # a pulled miner (back to mining after) stays at home: never across the map
                or (lease.restore == "prior" and not self.near_home(target, snap))
            )
            if finished:
                self.repairing.pop(unit.tag, None)
                self._stepped.pop(unit.tag, None)
            return finished
        issued = lease.last_issued
        return unit.tag in self.toggled and (issued is None or snap.step > issued.step)

    def unrepaired(self, snap: Snapshot) -> list[UnitView]:
        return [u for u in self.damaged(snap) if self.repairers_of(u.tag, snap) == 0]

    def remind(self, snap: Snapshot) -> str | None:
        return self.reminder("repair", snap) if self.unrepaired(snap) else None
