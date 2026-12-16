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
   within `fight_radius`), a townhall under attack, the rest. Not a Battlecruiser in the middle
   of its Tactical Jump (its first order is the jump): the game refuses a repair on it from
   about 1.2 s after the order until the order goes (5.5 s), and takes one in the step it goes
   (scenario terran_repair; Steven's game 2026-12-10: 12 refusals; deviation 251).
   How many SCVs (Steven, 2026-12-13: a BC at 27% took 31 s to reach 74% with one SCV;
   deviation 250): enough to finish in about `repair_target_s`. One SCV repairs a whole unit
   in its build time (the game data's; scenario terran_repair: a BC's 550 life in 64.4 s, its
   build time 64.3 s), so n = ceil(missing share x build time / repair_target_s), at least 1,
   at most `repairers_max`; a form by its unit's time (a sieged tank's own is the siege, 3 s).
   One, as before, when the type has no build time, or while the bank does not pay for the
   rest of the repair above `repair_stop_minerals` (a whole repair costs `repair_cost_share` of
   the unit: several SCVs spend it faster, would all stop at the floor at once, then start
   again). The SCVs already on it count: those whose order is to repair it (autocast too) and
   ours. All targets together get at most `repairers_total` repair leases (the macro lease cap
   keeps room for a depot, an SCV, gas). While minerals >= `repair_min_minerals` (it stops
   below `repair_stop_minerals`), for each target short of its n:
     - escort SCVs first: those not mining and not on their way to build, within
       `escort_radius` of the target (pulled out with the tanks, Steven), nearest first;
       restore "keep", so they stay with the army
     - then, only if the target is within `home_radius` of a finished townhall, the nearest
       mining SCVs (not carrying first); restore "prior": back to mining. Never pull a miner
       across the map.
   The lease sends EFFECT_REPAIR_SCV on the target and ends when the target is at
   `repaired_above`, gone, jumping, or minerals drop below the floor; a pulled miner's also
   when the target is no longer within `home_radius` (the army moved out: the miner went after
   a hellion across the map until repair_max_s, four of them at once, and took every macro
   lease slot; value run 2026-11-25, v-t-1v1-on-s1 8:40); at most `repair_max_s`, after which
   it re-checks and continues.

Switching auto_repair off later leaves the autocast it already turned on.
remind mode: the "repair" line when such a target (the same ones) has nobody repairing it.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable

from sc2.ids.ability_id import AbilityId

from copilot.config import AutoRepairConfig, RestoreMode, seconds_to_loops
from copilot.lease.models import Command, Lease, LeaseRequest
from copilot.macro.base import WORKERS, MacroBase
from copilot.micro.base import Services
from copilot.races.base import RaceProfile
from copilot.snapshot import Snapshot, UnitView, distance
from copilot.unit_forms import base_form

EFFECT_REPAIR_SCV = AbilityId.EFFECT_REPAIR_SCV.value  # Terran only (copilot/races/terran.py)
# A unit whose first order is one of these is not repaired while it lasts: the game refuses
# (NotSupported). Tactical Jump (2358): from ~1.2 s after the order until the order goes, 5.5 s
# (scenario terran_repair, deviation 251)
NO_REPAIR_ORDERS = frozenset({AbilityId.EFFECT_TACTICALJUMP.value})
# An SCV on its way to build is no escort, however near (up to four are taken now: 250)
BUILDS = frozenset(a.value for a in AbilityId if a.name.startswith("TERRANBUILD_"))
# repair_structures: townhalls+defense adds these (UnitTypeId names, checked in tests)
DEFENSE_STRUCTURES = frozenset({"BUNKER", "MISSILETURRET"})
IN_FIGHT, TOWNHALL_ATTACKED, THE_REST = 0, 1, 2  # the order targets are repaired in
STEP_SEEN_LOOPS = 6  # a repair assignment not stepped for this long has lost its lease


def out_of_reach(unit: UnitView) -> bool:
    """Its first order makes the game refuse a repair on it (NO_REPAIR_ORDERS)."""
    order = unit.order
    return order is not None and order.ability_id in NO_REPAIR_ORDERS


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
        # wire(): a unit type's (minerals, gas) and build time (game seconds) from the game
        # data (GameFacts.costs, .times)
        self.costs: Callable[[str], tuple[int, int] | None] | None = None
        self.build_time: Callable[[str], float | None] | None = None

    def wire(self, services: Services) -> None:
        """No repair that costs gas while there is none (test audit, 2026-11-25); how many SCVs
        by the build time (deviation 250)."""
        super().wire(services)
        self.costs = services.cost_of
        self.build_time = services.build_time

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
        """The finished repair targets (`wanted`) below damaged_below that the game would let
        an SCV repair now (not jumping): machines in a fight first, then a townhall under
        attack, then the rest; worst first within each."""
        hurt = [
            u
            for u in snap.own.values()
            if self.wanted(u)
            and u.build_progress >= 1.0
            and u.health_percentage < self.repair.damaged_below
            and snap.alive(u.tag)
            and not out_of_reach(u)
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

    def _data(self, name: str, read: Callable[[str], object] | None) -> object:
        """The game data for a type, by its unit first (a sieged tank's build time is the
        siege's, 3 s; unit_forms.base_form), else its own."""
        if read is None:
            return None
        base = base_form(name)
        found = read(base) if base != name else None
        return found if found else read(name)

    def crew_size(self, target: UnitView, snap: Snapshot) -> int:
        """SCVs for `target` (the module docstring, deviation 250): enough to finish in about
        repair_target_s, at least 1, at most repairers_max; 1 without a build time, or while
        the bank does not pay for the rest of the repair above repair_stop_minerals."""
        cfg = self.repair
        seconds = self._data(target.type_name, self.build_time)
        if not isinstance(seconds, (int, float)) or seconds <= 0:
            return 1
        missing = max(0.0, 1.0 - target.health_percentage)
        n = math.ceil(missing * seconds / cfg.repair_target_s - 1e-6)
        n = max(1, min(cfg.repairers_max, n))
        return n if n == 1 or self.bank_pays(target, missing, snap) else 1

    def bank_pays(self, target: UnitView, missing: float, snap: Snapshot) -> bool:
        """The minerals above repair_stop_minerals, and the gas, pay for the rest of the
        repair: `missing` x repair_cost_share of the unit's cost (a type without one: yes)."""
        cost = self._data(target.type_name, self.costs)
        if not isinstance(cost, tuple):
            return True
        share = missing * self.repair.repair_cost_share
        minerals, gas = share * cost[0], share * cost[1]
        return snap.minerals - self.repair.repair_stop_minerals >= minerals and (
            snap.vespene >= gas
        )

    def crews(self, snap: Snapshot) -> dict[int, set[int]]:
        """Target tag -> the SCVs on it: those whose order is to repair it (autocast, the
        human's) and ours (repair leases, and this step's requests)."""
        out: dict[int, set[int]] = {}
        for u in snap.own.values():
            order = u.order
            if order is not None and order.ability_id == EFFECT_REPAIR_SCV and order.target_tag:
                out.setdefault(order.target_tag, set()).add(u.tag)
        for given in (self.repairing, self._planned):
            for scv, target in given.items():
                out.setdefault(target, set()).add(scv)
        return out

    def repairers_of(self, target: int, snap: Snapshot) -> int:
        return len(self.crews(snap).get(target, ()))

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
        cfg = self.repair
        if not cfg.pull_miner or snap.minerals < cfg.repair_min_minerals:
            return []
        crews = self.crews(snap)
        busy = set(self.repairing).union(*crews.values())  # ours, and those repairing already
        scvs = [u for u in self.workers(snap) if u.tag not in busy]
        # the miners by tag, once a step (deviation 280: `u not in mining`, a list of frozen
        # dataclasses compared field by field, was 5 ms a target in Steven's late game)
        mining_tags = {
            u.tag for u in scvs if u.order is not None and u.order.ability_id in self.mining
        }
        found = []
        for target in self.damaged(snap):
            room = cfg.repairers_total - len(self.repairing) - len(self._planned)
            need = min(room, self.crew_size(target, snap) - len(crews.get(target.tag, ())))
            if room <= 0:
                break
            if need <= 0:
                continue
            free = [u for u in scvs if u.tag not in self._planned]
            mining = [u for u in free if u.tag in mining_tags]
            escorts = sorted(
                (
                    u
                    for u in free
                    if u.tag not in mining_tags
                    and (u.order is None or u.order.ability_id not in BUILDS)
                    and distance(u.position, target.position) <= cfg.escort_radius
                ),
                key=lambda u: distance(u.position, target.position),
            )
            # an SCV he has selected is passed over for the next one (deviation 348)
            picked: list[tuple[UnitView, RestoreMode]] = [
                (u, "keep") for u in self.first_free(escorts, snap, need)
            ]
            if len(picked) < need and mining and self.near_home(target, snap):
                miners = sorted(
                    self.off_gas(mining, snap),
                    key=lambda u: (u.is_carrying, distance(u.position, target.position)),
                )
                picked += [(u, "prior") for u in self.first_free(miners, snap, need - len(picked))]
            reason = f"repair {target.type_name} {target.tag} at {target.health_percentage:.2f}"
            for scv, restore in picked:
                self._planned[scv.tag] = target.tag
                found.append(
                    self.request(
                        scv.tag, reason=reason, restore=restore, max_loops=self.repair_loops
                    )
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
            if u.tag not in skip and not self.left_alone(u, snap)  # selected: later (348)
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
                # the player jumped it away: the game refuses the repair (deviation 251)
                or out_of_reach(target)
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
        crews = self.crews(snap)
        return [u for u in self.damaged(snap) if not crews.get(u.tag)]

    def remind(self, snap: Snapshot) -> str | None:
        return self.reminder("repair", snap) if self.unrepaired(snap) else None
