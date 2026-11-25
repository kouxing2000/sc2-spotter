"""auto_gas (copilot/macro/auto_gas.py): finished gas buildings get their workers, for every
race (Steven, 2026-11-23: "the miner/worker auto build/assign seems not works for gas")."""

from __future__ import annotations

from dataclasses import replace

from fakes import Game, config, observed, unit
from sc2.ids.ability_id import AbilityId

from copilot.config import seconds_to_loops
from copilot.lease.models import LeaseRequest
from copilot.macro.auto_gas import LOST_S, WARMUP_S, AutoGas
from copilot.races import get_race
from copilot.snapshot import OrderView, UnitView

GATHER = AbilityId.HARVEST_GATHER_SCV.value
RETURN = AbilityId.HARVEST_RETURN_SCV.value
# auto_gas alone (the other macro behaviors would take workers and lease slots too)
ONLY_GAS = {
    "macro": {
        "idle_worker": {"mode": "off"},
        "auto_repair": {"mode": "off"},
        "auto_supply": {"mode": "off"},
        "auto_worker": {"mode": "off"},
        # most tests start with the gas building long finished (test_..._waits_for_its_builder)
        "auto_gas": {"finished_grace_s": 0.0},
    }
}
CFG = config(ONLY_GAS)
HOLD_LOOPS = seconds_to_loops(CFG.macro.auto_gas.human_hold_s)
MAIN_FIELDS = {900: (25.0, 30.0), 901: (25.0, 32.0)}
FAR_FIELDS = {950: (75.0, 70.0)}
REFINERY = 300


def townhall(tag: int, pos: tuple[float, float], kind: str = "COMMANDCENTER") -> UnitView:
    return unit(tag, kind, pos=pos, is_structure=True, ideal_harvesters=16, assigned_harvesters=8)


def gas(
    tag: int = REFINERY,
    pos: tuple[float, float] = (37.0, 30.0),
    kind: str = "REFINERY",
    progress: float = 1.0,
    ideal: int = 3,
    assigned: int = 0,
) -> UnitView:
    return unit(
        tag,
        kind,
        pos=pos,
        is_structure=True,
        build_progress=progress,
        ideal_harvesters=ideal,
        assigned_harvesters=assigned,
    )


def miner(
    tag: int, field: int = 900, pos: tuple[float, float] = (28.0, 30.0), kind: str = "SCV"
) -> UnitView:
    ability = getattr(AbilityId, f"HARVEST_GATHER_{'SCV' if kind == 'SCV' else kind}").value
    return unit(tag, kind, pos=pos, orders=(OrderView(ability, target_tag=field),))


def base_game(cfg: object = CFG, **gas_kw: object) -> Game:
    """A Terran main (CC 100) with six miners, a far base (CC 200) with two, one refinery."""
    game = Game(cfg)  # type: ignore[arg-type]
    game.mineral_fields = {**MAIN_FIELDS, **FAR_FIELDS}
    game.add(townhall(100, (30.0, 30.0)), townhall(200, (72.0, 72.0)))
    game.add(*(miner(t, 900 + t % 2, (27.0 + t * 0.1, 30.0)) for t in range(1, 7)))
    game.add(miner(11, 950, (74.0, 70.0)), miner(12, 950, (74.0, 71.0)))
    game.add(gas(**gas_kw))  # type: ignore[arg-type]
    return game


def gas_orders(game: Game, target: int = REFINERY) -> list[int]:
    return [t for t, c in game.sink.sent if c.ability_id == GATHER and c.target_tag == target]


def test_a_finished_refinery_gets_three_from_its_own_base() -> None:
    game = base_game()
    for _ in range(4):
        game.tick()
    sent = gas_orders(game)
    assert len(sent) == 3 and set(sent) <= set(range(1, 7))  # the main's miners, not 11/12
    for _ in range(20):
        game.tick()
    assert len(gas_orders(game)) == 3  # and no more
    leases = [e for e in game.telemetry.events if e.get("kind") == "lease"]
    assert {e["behavior"] for e in leases} == {"auto_gas"}


def test_it_is_built_for_every_race_with_its_own_names() -> None:
    for race, building, worker in (
        ("terran", "REFINERY", "SCV"),
        ("protoss", "ASSIMILATOR", "PROBE"),
        ("zerg", "EXTRACTOR", "DRONE"),
    ):
        cfg = config({**ONLY_GAS, "game": {"race": race}})
        game = Game(cfg)
        behavior = game.copilot.behaviors["auto_gas"]
        assert isinstance(behavior, AutoGas) and behavior.gas_types == get_race(race).gas_buildings
        assert ("auto_gas", "auto") in game.copilot.switches.modes()
        hall = {"terran": "COMMANDCENTER", "protoss": "NEXUS", "zerg": "HATCHERY"}[race]
        game.mineral_fields = dict(MAIN_FIELDS)
        game.add(townhall(100, (30.0, 30.0), hall), gas(kind=building))
        game.add(*(miner(t, 900, (28.0, 30.0), kind=worker) for t in range(1, 5)))
        for _ in range(4):
            game.tick()
        gather = get_race(race).gather_id
        to_gas = [t for t, c in game.sink.sent if c.ability_id == gather]
        assert len(to_gas) == 3, race


def test_unfinished_far_or_mined_out_gas_gets_nobody() -> None:
    for kw in (
        {"progress": 0.5},
        {"pos": (50.0, 50.0)},  # no finished townhall within GAS_BASE_RADIUS
        {"ideal": 0},  # mined out
    ):
        game = base_game(**kw)  # type: ignore[arg-type]
        for _ in range(4):
            game.tick()
        assert gas_orders(game) == [], kw


def test_workers_already_on_it_count_and_the_game_count_too() -> None:
    game = base_game(assigned=3)  # SC2 says full (inside or returning): nobody sent
    for _ in range(4):
        game.tick()
    assert gas_orders(game) == []
    game = base_game()
    game.add(replace(game.own[1], orders=(OrderView(GATHER, target_tag=REFINERY),)))
    for _ in range(4):
        game.tick()
    assert len(gas_orders(game)) == 2 and 1 not in gas_orders(game)


def test_a_worker_inside_the_gas_building_still_counts() -> None:
    game = base_game()
    for _ in range(3):
        game.tick()
    on_gas = gas_orders(game)
    assert len(on_gas) == 3
    hidden = game.own.pop(on_gas[0])  # it went in: not in the observation
    for _ in range(seconds_to_loops(LOST_S - 1.0) // game.step_loops):
        game.tick()
    assert len(gas_orders(game)) == 3  # nobody replaced it
    game.add(replace(hidden, orders=(OrderView(RETURN, target_tag=100),), is_carrying=True))
    for _ in range(3):
        game.tick()
    assert len(gas_orders(game)) == 3  # back out, returning gas: still on gas


def test_you_take_a_worker_off_gas_and_it_is_left_alone_for_human_hold_s() -> None:
    game = base_game()
    for _ in range(3):
        game.tick()
    pulled = gas_orders(game)[0]
    game.human.append(observed(game.loop - 1, GATHER, (pulled,), target=900))
    game.own[pulled] = replace(game.own[pulled], orders=(OrderView(GATHER, target_tag=900),))
    for _ in range(HOLD_LOOPS // game.step_loops - 2):
        game.tick()
    assert len(gas_orders(game)) == 3  # no refill while you hold it
    for _ in range(4):
        game.tick()
    assert len(gas_orders(game)) == 4  # the hold is over: one more


def test_your_own_worker_to_gas_ends_the_hold() -> None:
    game = base_game()
    for _ in range(3):
        game.tick()
    on_gas = gas_orders(game)
    for tag in on_gas[:2]:  # you take two off
        game.human.append(observed(game.loop - 1, GATHER, (tag,), target=900))
        game.own[tag] = replace(game.own[tag], orders=(OrderView(GATHER, target_tag=900),))
    game.tick()
    behavior = game.copilot.behaviors["auto_gas"]
    assert isinstance(behavior, AutoGas) and REFINERY in behavior.held_until
    game.human.append(observed(game.loop - 1, GATHER, (on_gas[0],), target=REFINERY))
    game.own[on_gas[0]] = replace(
        game.own[on_gas[0]], orders=(OrderView(GATHER, target_tag=REFINERY),)
    )
    game.tick()
    assert REFINERY not in behavior.held_until
    for _ in range(4):
        game.tick()
    assert len(gas_orders(game)) == 4  # the third one back, by the copilot


def test_workers_per_gas_and_the_modes() -> None:
    game = base_game(
        config(
            {
                **ONLY_GAS,
                "macro": {
                    **ONLY_GAS["macro"],
                    "auto_gas": {"workers_per_gas": 2, "finished_grace_s": 0.0},
                },
            }
        )
    )
    for _ in range(4):
        game.tick()
    assert len(gas_orders(game)) == 2
    game = base_game()
    game.chat = ["!gas off"]
    for _ in range(4):
        game.tick()
    assert gas_orders(game) == [] and game.copilot.switches.mode("auto_gas") == "off"
    game.chat = ["!gas remind"]
    game.tick()
    game.tick()
    assert gas_orders(game) == []
    assert (game.copilot.messages.reminder("gas_short"), False) in game.speaker.lines
    assert game.copilot.messages.name("auto_gas") == "自动采气"


def test_more_than_three_on_one_gas_sends_the_extra_back_to_minerals() -> None:
    game = base_game()
    for t in range(1, 6):  # five on the refinery
        game.add(replace(game.own[t], orders=(OrderView(GATHER, target_tag=REFINERY),)))
    for _ in range(3):
        game.tick()
    back = [(t, c.target_tag) for t, c in game.sink.sent if c.ability_id == GATHER]
    assert len(back) == 2 and all(field in MAIN_FIELDS for _, field in back)
    off = config(
        {
            **ONLY_GAS,
            "macro": {
                **ONLY_GAS["macro"],
                "auto_gas": {"fix_overfill": False, "finished_grace_s": 0.0},
            },
        }
    )
    game = base_game(off)
    for t in range(1, 6):
        game.add(replace(game.own[t], orders=(OrderView(GATHER, target_tag=REFINERY),)))
    for _ in range(3):
        game.tick()
    assert game.sink.sent == []


def test_a_worker_the_lease_manager_refused_is_not_asked_for_again_at_once() -> None:
    behavior = Game(CFG).copilot.behaviors["auto_gas"]
    assert isinstance(behavior, AutoGas)
    request = LeaseRequest(1, "auto_gas", 15, 22, "keep")
    behavior.note_rejected(request, 3, 100)  # cooldown
    assert 1 in behavior.skip_until
    behavior.note_rejected(LeaseRequest(2, "auto_gas", 15, 22, "keep"), 5, 100)  # no slot
    assert 2 not in behavior.skip_until


def test_a_worker_you_just_ordered_is_not_taken() -> None:
    game = base_game()
    for tag in range(1, 7):
        if tag != 6:
            game.human.append(observed(game.loop - 1, GATHER, (tag,), target=900))
    for _ in range(3):
        game.tick()
    assert gas_orders(game) == [6]  # rule 4: the others for min_human_quiet_ms


def test_switched_back_on_it_watches_before_sending() -> None:
    game = base_game(progress=0.5)
    game.tick()  # watching (nothing to do yet)
    game.chat = ["!gas off"]
    for _ in range(20):
        game.tick()
    game.add(gas())  # finished while off
    game.chat = ["!gas auto"]
    for _ in range(seconds_to_loops(WARMUP_S - 1.0) // game.step_loops):
        game.tick()
    assert gas_orders(game) == []
    for _ in range(seconds_to_loops(2.0) // game.step_loops):
        game.tick()
    assert len(gas_orders(game)) == 3


def test_supply_and_repair_take_a_mineral_worker_before_a_gas_worker() -> None:
    from fakes import snapshot

    from copilot.macro.auto_supply import AutoSupply

    terran = get_race("terran")
    supply = AutoSupply(CFG.macro.auto_supply, terran)
    on_gas = unit(1, "SCV", pos=(36.0, 30.0), orders=(OrderView(GATHER, target_tag=REFINERY),))
    on_minerals = miner(2, 900, (27.0, 30.0))
    snap = snapshot([gas(), on_gas, on_minerals], mineral_fields=MAIN_FIELDS)
    builder = supply.builder(snap, (37.0, 33.0))  # the gas worker is nearer
    assert builder is not None and builder.tag == 2
    only_gas = snapshot([gas(), on_gas], mineral_fields=MAIN_FIELDS)
    builder = supply.builder(only_gas, (37.0, 33.0))
    assert builder is not None and builder.tag == 1  # nobody else: the gas worker


def test_a_gas_worker_you_send_to_build_is_replaced_at_once() -> None:
    game = base_game()
    for _ in range(3):
        game.tick()
    builder = gas_orders(game)[0]
    depot = AbilityId.TERRANBUILD_SUPPLYDEPOT.value
    game.human.append(observed(game.loop - 1, depot, (builder,), point=(40.0, 40.0)))
    game.own[builder] = replace(game.own[builder], orders=(OrderView(depot, None, (40.0, 40.0)),))
    for _ in range(4):
        game.tick()
    behavior = game.copilot.behaviors["auto_gas"]
    assert isinstance(behavior, AutoGas) and REFINERY not in behavior.held_until
    assert len(gas_orders(game)) == 4  # one more from the minerals


def test_a_just_finished_refinery_waits_for_its_builder() -> None:
    """The SCV that built a refinery mines it by itself: without the wait the copilot sent 3
    more in the same instant (expand scenario 2026-11-23: 4 on one refinery)."""
    grace = config({**ONLY_GAS, "macro": {**ONLY_GAS["macro"], "auto_gas": {}}})
    assert grace.macro.auto_gas.finished_grace_s == 1.0
    game = base_game(grace)
    for _ in range(seconds_to_loops(0.8) // game.step_loops):
        game.tick()
    assert gas_orders(game) == []
    builder = game.own[1]  # it starts mining its refinery
    game.add(replace(builder, orders=(OrderView(GATHER, target_tag=REFINERY),)))
    for _ in range(seconds_to_loops(0.5) // game.step_loops):
        game.tick()
    assert len(gas_orders(game)) == 2  # the builder counted: two more
