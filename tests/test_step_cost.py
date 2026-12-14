"""Each step's cost (Steven, 2026-12-14: "先做每帧耗时"; deviations 280-284): the speed-ups make
no decision differently. Each test keeps the code as it was before (the reference, copied here
verbatim) and checks the new code gives the same answers on many seeded late-game snapshots:
SCVs mining, building and repairing, machines hurt at home and out on the map, enemies near
them, money from none to Steven's bank (runs/20261210-134803: 7580 minerals at 13:35).

The time each one saved: scenario perf_late (docs/progress.md, 每帧耗时)."""

from __future__ import annotations

import random

from fakes import GATHER_SCV, TERRAN, config, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.coach.facts import GameFacts
from copilot.config import RestoreMode
from copilot.lease.models import LeaseRequest
from copilot.macro.auto_repair import BUILDS, EFFECT_REPAIR_SCV, AutoRepair
from copilot.snapshot import OrderView, Snapshot, UnitView, distance

RETURN_SCV = AbilityId.HARVEST_RETURN_SCV.value
BUILD_DEPOT = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
JUMP = AbilityId.EFFECT_TACTICALJUMP.value
HALLS = ((30.0, 30.0), (60.0, 30.0))
FIELDS = {900 + i: (24.0, 26.0 + i) for i in range(8)} | {
    950 + i: (66.0, 26.0 + i) for i in range(8)
}
GAS = {800: (26.0, 37.0), 801: (64.0, 37.0)}
MACHINES = ("BATTLECRUISER", "SIEGETANK", "SIEGETANKSIEGED", "THOR", "HELLION", "MEDIVAC")
FACTS = GameFacts(
    times={"BATTLECRUISER": 64.29, "SIEGETANK": 32.14, "THOR": 42.86, "HELLION": 21.43},
    costs={"BATTLECRUISER": (400, 300), "SIEGETANK": (150, 125), "HELLION": (100, 0)},
)
SEEDS = range(300)


def late_game(rng: random.Random, loop: int = 2000) -> Snapshot:
    """A seeded late-game snapshot: two command centers (one hurt at times), refineries, 20-60
    SCVs (mining, returning cargo, on gas, building, repairing, idle; some with the army),
    hurt and whole machines at home and far out (a battlecruiser at times jumping), zerglings
    near the army, money from none to Steven's bank."""
    own: list[UnitView] = []
    tag = 1000
    for i, at in enumerate(HALLS):
        hp = rng.choice((1.0, 1.0, 0.95, 0.6, 0.3))
        own.append(unit(100 + i, "COMMANDCENTER", pos=at, is_structure=True, health_percentage=hp))
    for gas, at in GAS.items():
        own.append(unit(gas, "REFINERY", pos=at, is_structure=True))
    machines: list[UnitView] = []
    for _ in range(rng.randint(0, 14)):
        tag += 1
        home = rng.random() < 0.4
        x, y = (
            (rng.uniform(25, 70), rng.uniform(30, 50))
            if home
            else (
                rng.uniform(70, 110),
                rng.uniform(60, 110),
            )
        )
        name = rng.choice(MACHINES)
        jumping = name == "BATTLECRUISER" and rng.random() < 0.15
        orders = (OrderView(JUMP, target_point=HALLS[0]),) if jumping else ()
        hp = rng.choice((1.0, 0.95, 0.85, 0.6, 0.4, 0.27, 0.1))
        machines.append(
            unit(
                tag,
                name,
                pos=(x, y),
                orders=orders,
                is_mechanical=True,
                is_flying=name in ("BATTLECRUISER", "MEDIVAC"),
                health_percentage=hp,
                build_progress=1.0,
            )
        )
    own += machines
    for _ in range(rng.randint(20, 60)):
        tag += 1
        kind = rng.random()
        hall = rng.choice(HALLS)
        pos = (hall[0] + rng.uniform(-7, 7), hall[1] + rng.uniform(-7, 7))
        orders: tuple[OrderView, ...] = ()
        carrying = False
        if kind < 0.55:
            orders = (OrderView(GATHER_SCV, target_tag=rng.choice(list(FIELDS))),)
        elif kind < 0.7:
            orders = (OrderView(RETURN_SCV, target_tag=rng.choice((100, 101))),)
            carrying = True
        elif kind < 0.8:
            orders = (OrderView(GATHER_SCV, target_tag=rng.choice(list(GAS))),)
        elif kind < 0.85:
            orders = (OrderView(BUILD_DEPOT, target_point=pos),)
        elif kind < 0.9 and machines:
            target = rng.choice(machines)
            orders = (OrderView(EFFECT_REPAIR_SCV, target_tag=target.tag),)
            pos = (target.position[0] + rng.uniform(-3, 3), target.position[1] + rng.uniform(-3, 3))
        elif machines:  # idle, with the army at times (an escort)
            target = rng.choice(machines)
            pos = (target.position[0] + rng.uniform(-8, 8), target.position[1] + rng.uniform(-8, 8))
        own.append(
            unit(
                tag,
                "SCV",
                pos=pos,
                orders=orders,
                is_carrying=carrying,
                is_constructing=bool(orders) and orders[0].ability_id in BUILDS,
                is_mechanical=True,
            )
        )
    enemies = []
    for _ in range(rng.randint(0, 30)):
        tag += 1
        at = (rng.uniform(60, 115), rng.uniform(55, 115))
        enemies.append(unit(tag, "ZERGLING", pos=at))
    dead = {u.tag for u in own if rng.random() < 0.02}
    return snapshot(
        own,
        enemies,
        loop=loop,
        minerals=rng.choice((0, 30, 60, 300, 1500, 7580)),
        vespene=rng.choice((0, 0, 40, 729, 3000)),
        mineral_fields=FIELDS,
        dead=dead,
    )


# ------------------------------------------------------------ auto_repair (deviation 280)


class AutoRepairBefore(AutoRepair):
    """repair_requests as it was (deviation 250), `u not in mining` over a list."""

    def repair_requests(self, snap: Snapshot) -> list[LeaseRequest]:
        self._planned = {}
        cfg = self.repair
        if not cfg.pull_miner or snap.minerals < cfg.repair_min_minerals:
            return []
        crews = self.crews(snap)
        busy = set(self.repairing).union(*crews.values())  # ours, and those repairing already
        scvs = [u for u in self.workers(snap) if u.tag not in busy]
        found = []
        for target in self.damaged(snap):
            room = cfg.repairers_total - len(self.repairing) - len(self._planned)
            need = min(room, self.crew_size(target, snap) - len(crews.get(target.tag, ())))
            if room <= 0:
                break
            if need <= 0:
                continue
            free = [u for u in scvs if u.tag not in self._planned]
            mining = [u for u in free if u.order is not None and u.order.ability_id in self.mining]
            escorts = sorted(
                (
                    u
                    for u in free
                    if u not in mining
                    and (u.order is None or u.order.ability_id not in BUILDS)
                    and distance(u.position, target.position) <= cfg.escort_radius
                ),
                key=lambda u: distance(u.position, target.position),
            )
            picked: list[tuple[UnitView, RestoreMode]] = [(u, "keep") for u in escorts[:need]]
            if len(picked) < need and mining and self.near_home(target, snap):
                miners = sorted(
                    self.off_gas(mining, snap),
                    key=lambda u: (u.is_carrying, distance(u.position, target.position)),
                )
                picked += [(u, "prior") for u in miners[: need - len(picked)]]
            reason = f"repair {target.type_name} {target.tag} at {target.health_percentage:.2f}"
            for scv, restore in picked:
                self._planned[scv.tag] = target.tag
                found.append(
                    self.request(
                        scv.tag, reason=reason, restore=restore, max_loops=self.repair_loops
                    )
                )
        return found


def repairers(cls: type[AutoRepair], **changes: object) -> AutoRepair:
    cfg = config({"macro": {"auto_repair": changes}}) if changes else config()
    repair = cls(cfg.macro.auto_repair, TERRAN)
    repair.build_time = FACTS.times.get
    repair.costs = FACTS.costs.get
    return repair


def test_auto_repair_picks_the_same_scvs_as_before() -> None:
    """The same requests (SCV, reason, restore) and assignments as before, on 300 snapshots,
    with repair leases already out and with the room for more nearly used up."""
    picked = 0
    for seed in SEEDS:
        rng = random.Random(seed)
        snap = late_game(rng)
        changes = rng.choice(({}, {"repairers_total": 8}, {"escort_radius": 12.0}))
        before, now = repairers(AutoRepairBefore, **changes), repairers(AutoRepair, **changes)
        scvs = [u.tag for u in snap.own.values() if u.type_name == "SCV"]
        hurt = [u.tag for u in snap.own.values() if u.health_percentage < 0.9]
        for _ in range(rng.randint(0, 3)):  # repair leases already out
            if scvs and hurt:
                scv, target = rng.choice(scvs), rng.choice(hurt)
                for r in (before, now):
                    r.repairing[scv] = target
                    r._stepped[scv] = snap.loop
        expected = before.find_triggers(snap)
        assert now.find_triggers(snap) == expected, seed
        assert now._planned == before._planned, seed
        assert now.unrepaired(snap) == before.unrepaired(snap), seed
        picked += len(before._planned)
    assert picked > 100  # the snapshots did make it pick, many times


def test_late_game_snapshots_are_varied() -> None:
    """The generator makes what the tests need: escorts, miners, far and near targets."""
    snaps = [late_game(random.Random(seed)) for seed in range(50)]
    hurt_far = sum(
        1
        for s in snaps
        for u in s.own.values()
        if u.is_mechanical
        and u.type_name != "SCV"
        and u.health_percentage < 0.9
        and u.position[0] > 70
    )
    jumping = sum(
        1 for s in snaps for u in s.own.values() if u.order and u.order.ability_id == JUMP
    )
    escorts = sum(
        1 for s in snaps for u in s.own.values() if u.type_name == "SCV" and u.position[0] > 75
    )
    assert hurt_far > 20 and jumping > 2 and escorts > 20
