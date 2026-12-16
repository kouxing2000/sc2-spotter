"""Each step's cost (Steven, 2026-12-14: "先做每帧耗时"; deviations 280-284): the speed-ups make
no decision differently. Each test keeps the code as it was before (the reference, copied here
verbatim) and checks the new code gives the same answers on many seeded late-game snapshots:
SCVs mining, building and repairing, machines hurt at home and out on the map, enemies near
them, money from none to Steven's bank (runs/20261210-134803: 7580 minerals at 13:35).

The time each one saved: scenario perf_late (docs/progress.md, 每帧耗时)."""

from __future__ import annotations

import math
import random
from dataclasses import FrozenInstanceError, replace
from dataclasses import fields as dataclass_fields
from typing import Any

import pytest
from fakes import GATHER_SCV, TERRAN, config, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import BuildOrder
from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.coach.plan import LOOK_S, GamePlan, parse_plan
from copilot.coach.rules import Coach
from copilot.config import RestoreMode, load_config
from copilot.lease.models import LeaseRequest
from copilot.macro.auto_repair import BUILDS, EFFECT_REPAIR_SCV, AutoRepair
from copilot.micro.home import HomeFights, enemy_army
from copilot.micro.strength import Strength
from copilot.snapshot import OrderView, Snapshot, UnitView, distance, make_view
from copilot.spatial import Near

RETURN_SCV = AbilityId.HARVEST_RETURN_SCV.value
BUILD_DEPOT = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
JUMP = AbilityId.EFFECT_TACTICALJUMP.value
TRAIN_SCV = AbilityId.COMMANDCENTERTRAIN_SCV.value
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
        jump = (OrderView(JUMP, target_point=HALLS[0]),) if jumping else ()
        hp = rng.choice((1.0, 0.95, 0.85, 0.6, 0.4, 0.27, 0.1))
        machines.append(
            unit(
                tag,
                name,
                pos=(x, y),
                orders=jump,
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
                is_constructing=any(o.ability_id in BUILDS for o in orders[:1]),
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


# ------------------------------------------------------------ Near (deviation 281)


def test_near_answers_as_a_scan_of_every_point() -> None:
    """Near.any_within gives what any(distance(q, p) <= r) over every point gives: random
    points, and the edge cases (exactly at the radius, on cell borders, negative spots)."""
    for seed in range(200):
        rng = random.Random(seed)
        radius = rng.choice((0.5, 6.0, 8.0, 10.0, 13.7))
        points = [(rng.uniform(-5, 150), rng.uniform(-5, 150)) for _ in range(rng.randint(0, 80))]
        near = Near(points, radius)
        for _ in range(60):
            q = (rng.uniform(-10, 160), rng.uniform(-10, 160))
            if points and rng.random() < 0.3:  # a point exactly at the radius from another
                p = rng.choice(points)
                a = rng.uniform(0, 2 * math.pi)
                q = (p[0] + radius * math.cos(a), p[1] + radius * math.sin(a))
            expected = any(distance(q, p) <= radius for p in points)
            assert near.any_within(q) == expected, (seed, q)
    edge = [(8.0, 8.0), (16.0, 0.0), (0.0, 16.0), (-8.0, -8.0)]
    near = Near(edge, 8.0)
    for q in ((0.0, 8.0), (8.0, 0.0), (16.0, 8.0), (24.0, 0.0), (0.0, 0.0), (24.0001, 0.0)):
        assert near.any_within(q) == any(distance(q, p) <= 8.0 for p in edge), q


class PlanBefore(GamePlan):
    """_weigh as it was: every enemy remembered and not here, measured to every unit of ours."""

    def _weigh(self, snap: Snapshot, strength: Strength) -> None:
        now = snap.time
        for e in snap.enemies:
            if strength.counts(e, snap.enemy_non_army):
                self._enemies[e.tag] = (e, now)
        keep = self.cfg.memory_s
        here = {e.tag for e in snap.enemies}
        eyes = [u.position for u in snap.own.values()]

        def gone(tag: int, u: UnitView) -> bool:
            if tag in here:
                return False
            return any(distance(u.position, p) <= LOOK_S for p in eyes)

        self._enemies = {
            t: (u, at)
            for t, (u, at) in self._enemies.items()
            if t not in snap.dead and now - at <= keep and not gone(t, u)
        }
        self.theirs = sum(strength.of(u) for u, _ in self._enemies.values())
        self.ours = strength.army_total(snap.own.values(), snap.non_army)
        self._weigh_home(snap, strength)


def test_the_plan_forgets_the_same_enemies_as_before() -> None:
    """The plan's memory of the enemy army (what is gone where we look), step after step: the
    same enemies kept and the same weights as the old scan, while both armies move about."""
    cfg = config().coach.plan
    messages = load_messages(race="terran")
    squads = [{"name": "main", "units": "rest", "target": "our_natural"}]
    raw = [{"posture": "defend", "label": "Hold", "say": "守", "squads": squads}]
    values = {"MARINE": 50.0, "STALKER": 175.0, "SIEGETANK": 275.0, "SCV": 50.0}
    strength = Strength()
    strength.value_of = values.get
    kinds = ("MARINE", "SIEGETANK", "SCV")
    remembered = forgot = 0
    for seed in range(40):
        rng = random.Random(seed)
        plans = [
            cls(parse_plan(raw, "t"), cfg, messages, str, str.title)
            for cls in (PlanBefore, GamePlan)
        ]
        ours = {i: (rng.uniform(10, 100), rng.uniform(10, 100)) for i in range(1, 60)}
        theirs = {i: (rng.uniform(10, 100), rng.uniform(10, 100)) for i in range(500, 540)}
        for step in range(30):
            for table in (ours, theirs):
                for tag, (x, y) in table.items():
                    table[tag] = (x + rng.uniform(-3, 3), y + rng.uniform(-3, 3))
            own = [unit(t, rng.choice(kinds), pos=p, ground_range=5.0) for t, p in ours.items()]
            seen = [
                unit(t, "STALKER", pos=p, ground_range=6.0)
                for t, p in theirs.items()
                if rng.random() < 0.5
            ]
            dead = {t for t in theirs if rng.random() < 0.01}
            snap = snapshot(own, seen, loop=22 * step, time=step * 1.0, dead=dead)
            kept = len(plans[0]._enemies)
            for plan in plans:
                plan._weigh(snap, strength)
            before, now = plans
            assert now._enemies.keys() == before._enemies.keys(), (seed, step)
            assert (now.theirs, now.ours) == (before.theirs, before.ours), (seed, step)
            remembered += len(before._enemies)
            forgot += max(0, kept + len(seen) - len(before._enemies))
    assert remembered > 10_000 and forgot > 1000  # it kept many, and forgot many


# ------------------------------------------------------------ the coach's army count (281)


class CoachBefore(Coach):
    """suggest and army_count as they were: worked out again for each idle building. suggest's
    choice is deviation 344's (the mix's unit whatever the money), without the memo."""

    def suggest(self, building: UnitView, snap: Snapshot) -> str | None:
        table = self.trains.get(building.type_name, {})
        have = {u.type_name for u in snap.own.values() if u.build_progress >= 1.0}

        def possible(unit: str) -> bool:
            t = table.get(unit)
            return (
                t is not None
                and (not t.techlab or building.addon == "TECHLAB")
                and (t.requires is None or t.requires in have)
            )

        mix = [u for u in self.army if u in table]
        if not mix:
            fallback = self.settings.suggest.get(building.type_name, [])
            return next((u for u in fallback if possible(u) and self._affordable(u, snap)), None)
        counts = {u: self.army_count(u, snap) for u in self.army}
        total, weight = sum(counts.values()), sum(self.army.values())

        def below(unit: str) -> float:
            return self.army[unit] / weight * (total + 1) - counts[unit]

        def short(unit: str) -> tuple[float, int]:
            cost = self.facts.costs.get(unit, (0, 0))
            return below(unit), -(cost[0] + cost[1])

        main = max(self.army[u] for u in mix)
        ranked = sorted(
            (u for u in mix if possible(u) and (below(u) > 0 or self.army[u] == main)),
            key=short,
            reverse=True,
        )
        if not ranked:
            return None
        if self._affordable(ranked[0], snap):
            return ranked[0]
        cost = self.facts.costs.get(ranked[0], (0, 0))
        lacking = [i for i, now in enumerate((snap.minerals, snap.vespene)) if now < cost[i]]
        for name in ranked[1:]:
            other = self.facts.costs.get(name)
            free = other is not None and all(other[i] == 0 for i in lacking)
            if free and self._affordable(name, snap):
                return name
        return None

    def army_count(self, unit: str, snap: Snapshot) -> int:
        names = {unit, *self.aliases.get(unit, [])}
        abilities = {self._train_ability.get(unit), self.facts.creation.get(unit)} - {None}
        count = 0
        for u in snap.own.values():
            if u.type_name in names:
                count += 1
            if abilities:
                count += sum(1 for o in u.orders if o.ability_id in abilities)
        return count


TRAINS = {
    "BARRACKS": (AbilityId.BARRACKSTRAIN_MARINE.value, AbilityId.BARRACKSTRAIN_MARAUDER.value),
    "FACTORY": (AbilityId.FACTORYTRAIN_HELLION.value, AbilityId.FACTORYTRAIN_SIEGETANK.value),
    "STARPORT": (
        AbilityId.STARPORTTRAIN_MEDIVAC.value,
        AbilityId.STARPORTTRAIN_VIKINGFIGHTER.value,
    ),
}
ARMY = {"MARINE": 12, "MARAUDER": 4, "SIEGETANK": 3, "HELLION": 2, "MEDIVAC": 2, "VIKINGFIGHTER": 1}
ARMY_FACTS = GameFacts(
    costs={
        "MARINE": (50, 0),
        "MARAUDER": (100, 25),
        "SIEGETANK": (150, 125),
        "HELLION": (100, 0),
        "MEDIVAC": (100, 100),
        "VIKINGFIGHTER": (150, 75),
        "SCV": (50, 0),
    },
    creation={"MARINE": AbilityId.BARRACKSTRAIN_MARINE.value, "SCV": TRAIN_SCV},
)


def army_snapshot(rng: random.Random, t: float) -> Snapshot:
    """Production buildings idle or making something (a tech lab at times), an army of the
    mix's units in any number, money from none to a bank."""
    own = [
        unit(100, "COMMANDCENTER", is_structure=True, orders=(OrderView(TRAIN_SCV),)),
        unit(101, "FACTORY" if rng.random() < 0.5 else "ARMORY", is_structure=True),
    ]
    tag = 200
    for name, abilities in TRAINS.items():
        for _ in range(rng.randint(0, 4)):
            tag += 1
            busy = rng.random() < 0.4
            orders = (OrderView(rng.choice(abilities)),) if busy else ()
            addon = rng.choice((None, "TECHLAB", "REACTOR"))
            own.append(unit(tag, name, is_structure=True, orders=orders, addon=addon))
    for name in (*ARMY, "SIEGETANKSIEGED"):
        for _ in range(rng.randint(0, 12)):
            tag += 1
            own.append(unit(tag, name))
    money = rng.choice(((0, 0), (120, 0), (400, 150), (2000, 900), (7580, 729)))
    return Snapshot(
        loop=round(t * 22.4),
        step=round(t * 11.2),
        time=t,
        own={u.tag: u for u in own},
        minerals=money[0],
        vespene=money[1],
        supply_used=120,
        supply_cap=150,
    )


def test_the_coach_suggests_the_same_units_as_before() -> None:
    """idle_production's lines (which unit at which building) and the Make: line, evaluation
    after evaluation, and each army count, as the old code gave them."""
    cfg = load_config()
    messages = load_messages(race="terran")
    build = BuildOrder("t", "terran", (), tuple(ARMY.items()))
    said = 0
    for seed in range(60):
        rng = random.Random(seed)
        coaches = [
            cls(cfg.coach, messages, TERRAN, cfg.race, ARMY_FACTS, build)
            for cls in (CoachBefore, Coach)
        ]
        for i in range(12):
            snap = army_snapshot(rng, 1.0 + 4.0 * i)
            lines = [[(r.rule, r.text, r.keys) for r in c.step(snap, "auto")] for c in coaches]
            assert lines[1] == lines[0], (seed, i)
            assert coaches[1].make_line == coaches[0].make_line, (seed, i)
            for name in (*ARMY, "SCV", "SIEGETANKSIEGED"):
                assert coaches[1].army_count(name, snap) == coaches[0].army_count(name, snap)
            said += sum(1 for line in lines[0] if line[0] == "idle_production")
    assert said > 50  # the snapshots did make it suggest, many times


# ------------------------------------------------------------ the snapshot (deviation 282)


def test_make_view_makes_the_dataclass_view() -> None:
    """make_view (the slots set directly) gives the object UnitView(...) gives: equal, the same
    hash, frozen, every field (a missing one is an error, as a new field must be added there)."""
    rng = random.Random(5)
    names = [f.name for f in dataclass_fields(UnitView)]
    for _ in range(200):
        values: dict[str, Any] = {
            "tag": rng.randint(1, 1 << 40),
            "type_name": rng.choice(("SCV", "MARINE", "BATTLECRUISER")),
            "position": (rng.uniform(0, 200), rng.uniform(0, 200)),
            "orders": (OrderView(GATHER_SCV, rng.randint(1, 99)),) if rng.random() < 0.5 else (),
            "buffs": frozenset({"STIMPACK"}) if rng.random() < 0.3 else frozenset(),
            "addon": rng.choice((None, "TECHLAB")),
        }
        reference = UnitView(**values)  # the rest at their defaults
        every = {name: getattr(reference, name) for name in names}
        for name in names:  # each field its own value, of its own kind
            if name not in values and isinstance(every[name], bool):
                every[name] = rng.random() < 0.5
            elif name not in values and isinstance(every[name], float):
                every[name] = rng.uniform(-1, 500)
        made = make_view(**every)
        assert made == UnitView(**every) and hash(made) == hash(UnitView(**every))
        assert type(made) is UnitView
    with pytest.raises(FrozenInstanceError):
        made.tag = 3  # type: ignore[misc]
    with pytest.raises(TypeError):
        make_view(tag=1)


def test_the_snapshot_reads_positions_minerals_and_structures_as_before() -> None:
    """positions, the mineral fields (snapshots, contents) and the enemy structures (in sight,
    remembered) from real burnysc2 Units, raw now: what burnysc2's properties gave."""
    from fakes_bot import fake_bot, game_data
    from s2clientprotocol import common_pb2, raw_pb2
    from sc2.unit import Unit

    from copilot.snapshot import OpenTerrain, SnapshotBuilder

    bot = fake_bot([])
    bot.game_data = game_data()
    rng = random.Random(3)

    def real_unit(bot: object, **fields: object) -> Unit:  # this SC2's build: display_type
        return Unit(raw_pb2.Unit(**fields), bot, base_build=98745)  # type: ignore[arg-type]

    minerals = [
        real_unit(
            bot,
            tag=900 + i,
            unit_type=341,  # MINERALFIELD
            alliance=3,
            display_type=rng.choice((1, 2)),  # Visible, Snapshot
            pos=common_pb2.Point(x=rng.uniform(0, 100), y=rng.uniform(0, 100), z=10.0),
            mineral_contents=rng.randint(0, 1800),
        )
        for i in range(12)
    ]
    structures = [
        real_unit(
            bot,
            tag=700 + i,
            unit_type=20,  # REFINERY (the fake game data's structure)
            alliance=4,
            display_type=rng.choice((1, 2)),
            pos=common_pb2.Point(x=rng.uniform(0, 100), y=rng.uniform(0, 100), z=10.0),
            health=500.0,
            health_max=500.0,
        )
        for i in range(6)
    ]
    marines = [
        real_unit(
            bot,
            tag=10 + i,
            unit_type=48,
            alliance=4,
            pos=common_pb2.Point(x=rng.uniform(0, 100), y=rng.uniform(0, 100), z=10.0),
            health=45.0,
            health_max=45.0,
        )
        for i in range(5)
    ]
    bot.mineral_field = minerals
    bot.enemy_structures = structures
    bot.all_units = [*minerals, *structures, *marines]
    snap = SnapshotBuilder().take(bot, 1, OpenTerrain())
    assert snap.positions == {u.tag: (u.position.x, u.position.y) for u in bot.all_units}
    assert snap.mineral_fields == {m.tag: (m.position.x, m.position.y) for m in minerals}
    assert snap.snapshot_minerals == {m.tag for m in minerals if m.is_snapshot}
    assert snap.mineral_left == {m.tag: m.mineral_contents for m in minerals if not m.is_snapshot}
    assert 0 < len(snap.snapshot_minerals) < len(minerals)
    assert [v.tag for v in snap.enemy_structures] == [
        s.tag for s in structures if not s.is_snapshot
    ]
    assert 0 < len(snap.enemy_structures) < len(structures)


# ------------------------------------------------------------ the fights at home (283)


class HomeFightsBefore(HomeFights):
    """fighting as it was: each enemy army unit measured to every unit of ours."""

    def fighting(self, snap: Snapshot) -> list[UnitView]:
        candidates = [
            e
            for e in snap.enemies
            if enemy_army(e, snap)
            and e.type_name not in self.avoid
            and e.tag not in snap.enemy_unseen
        ]
        ours = [u.position for u in snap.own.values()] if candidates else []
        reach = self.fight_range
        return [e for e in candidates if any(distance(e.position, p) <= reach for p in ours)]


def test_the_fights_at_home_are_the_same_as_before() -> None:
    """The enemies fighting (in fight_range of any of ours) and a fight at home: the old scan's
    answers, on the late-game snapshots with enemies about, banelings and unseen ones too."""
    fights = 0
    for seed in range(300):
        rng = random.Random(seed)
        snap = late_game(rng, 1000 + seed)
        extra = [
            unit(
                3000 + i,
                rng.choice(("ROACH", "BANELING", "HYDRALISK", "OVERLORD")),
                pos=(rng.uniform(0, 120), rng.uniform(0, 120)),
                ground_range=rng.choice((0.0, 4.0, 5.0)),
            )
            for i in range(rng.randint(0, 25))
        ]
        unseen = frozenset(e.tag for e in extra if rng.random() < 0.1)
        snap = replace(snap, enemies=(*snap.enemies, *extra), enemy_unseen=unseen)
        reach = rng.choice((6.0, 8.0, 12.0))
        now = HomeFights(reach, 18.0, avoid=("BANELING",))
        before = HomeFightsBefore(reach, 18.0, avoid=("BANELING",))
        assert [e.tag for e in now.fighting(snap)] == [e.tag for e in before.fighting(snap)]
        assert now.any(snap) == before.any(snap)
        fights += len(before.fighting(snap))
    assert fights > 300
