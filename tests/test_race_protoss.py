"""Protoss's own files (docs/races/protoss.md): copilot/races/protoss.py and protoss_*.py,
config/races/protoss.yaml and protoss.zh.yaml, builds/protoss/. tests/test_races.py checks the
shared contract by itself; this file checks the Protoss values, auto_chrono, the warp gate watch
and the Protoss coach. Run: uv run pytest tests/test_race_protoss.py tests/test_races.py
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import Game, config, snapshot, unit, write_yaml
from pydantic import ValidationError
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.coach.rules import Reminder
from copilot.config import load_config, seconds_to_loops
from copilot.control.chat import MODES
from copilot.lease.models import Command, IssuedCommand, Lease, OrderSnapshot
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.base import MacroBase
from copilot.micro.cast import CastBehavior
from copilot.micro.registry import build_behaviors
from copilot.races import get_race, non_army_types
from copilot.races.protoss import ProtossConfig
from copilot.races.protoss_chrono import CHRONO, AutoChrono
from copilot.races.protoss_coach import ProtossCoach
from copilot.races.protoss_supply import ProtossSupply
from copilot.races.protoss_warpgates import DEFAULT_COOLDOWNS, WarpTracker, unpowered
from copilot.snapshot import OrderView, Snapshot, UnitView

PROTOSS = get_race("protoss")
CFG = config({"game": {"race": "protoss"}})
PLAYED = CFG.for_race()
SETTINGS = CFG.races["protoss"]
MSG = load_messages(race="protoss")
GATHER = AbilityId.HARVEST_GATHER_PROBE.value
BUILD_PYLON = AbilityId.PROTOSSBUILD_PYLON.value
TRAIN_PROBE = AbilityId.NEXUSTRAIN_PROBE.value
RESEARCH_WARPGATE = AbilityId.RESEARCH_WARPGATE.value
TRAIN_ZEALOT = AbilityId.GATEWAYTRAIN_ZEALOT.value
TRAIN_IMMORTAL = AbilityId.ROBOTICSFACILITYTRAIN_IMMORTAL.value
MINERALS = {900: (25.0, 30.0), 901: (25.0, 32.0)}


def idle_line(building: str, unit: str) -> str:
    """idle_production's words for this building and unit (the message files)."""
    template = MSG.reminder("idle_production")
    return template.format(name=MSG.unit_name(building), unit=MSG.unit_name(unit))


def nexus(tag: int = 100, energy: float = 50.0, **kw: Any) -> UnitView:
    return unit(
        tag,
        "NEXUS",
        pos=(30.0, 30.0),
        is_structure=True,
        energy=energy,
        assigned_harvesters=12,
        ideal_harvesters=16,
        radius=2.75,
        **kw,
    )


def building(tag: int, type_name: str, *orders: int, **kw: Any) -> UnitView:
    return unit(tag, type_name, is_structure=True, orders=[OrderView(a) for a in orders], **kw)


def probe(tag: int, pos: tuple[float, float] = (32.0, 32.0), mining: bool = True) -> UnitView:
    orders = (OrderView(GATHER, target_tag=900),) if mining else ()
    return unit(tag, "PROBE", pos=pos, orders=orders)


def chrono(**changes: Any) -> AutoChrono:
    return AutoChrono(SETTINGS.auto_chrono.model_copy(update=changes), PROTOSS)


def chrono_lease(tag: int = 100) -> Lease:
    return Lease(tag, "auto_chrono", 15, 100, 11, OrderSnapshot(None), "keep")


def protoss_game(**changes: Any) -> Game:
    return Game(config({"game": {"race": "protoss"}, **changes}))


# ---------------------------------------------------------------- the profile and settings


def test_the_protoss_facts() -> None:
    assert PROTOSS.problems() == []
    assert (PROTOSS.worker, PROTOSS.townhalls, PROTOSS.worker_trainers) == (
        "PROBE",
        {"NEXUS"},
        {"NEXUS"},
    )
    assert PROTOSS.gather_id == GATHER
    assert PROTOSS.mining_ids == {GATHER, AbilityId.HARVEST_RETURN_PROBE.value}
    assert PROTOSS.gas_buildings == {"ASSIMILATOR", "ASSIMILATORRICH"}
    assert (PROTOSS.supply_item, PROTOSS.supply_build_id, PROTOSS.supply_footprint) == (
        "PYLON",
        BUILD_PYLON,
        2.0,
    )
    assert PROTOSS.supply_providers == {"PYLON"}  # no nexus (71 s)
    assert PROTOSS.quick_return_ids == {BUILD_PYLON}
    assert PROTOSS.same_as("GATEWAY") == {"GATEWAY", "WARPGATE"}
    assert not PROTOSS.builder_stays and not PROTOSS.escorts
    assert PROTOSS.coach is ProtossCoach
    assert dict(PROTOSS.chat_words) == {
        "chrono": "auto_chrono",
        "probe": "auto_worker",
        "pylon": "auto_supply",
        "shield": "auto_shield",
        "guardian": "auto_shield",
        "feedback": "auto_feedback",
        "beam": "auto_beam",
        "oracle": "auto_beam",
        "shade": "auto_shade",
        "adept": "auto_shade",
        "prismatic": "auto_prismatic",
        "align": "auto_prismatic",
        "voidray": "auto_prismatic",
    }


def test_never_army_protoss_units() -> None:
    assert {"ADEPTPHASESHIFT", "INTERCEPTOR", "DISRUPTORPHASED", "OBSERVER"} <= PROTOSS.non_army
    assert {"STALKER", "WARPPRISM", "ARCHON"}.isdisjoint(PROTOSS.non_army)
    assert PROTOSS.non_army <= non_army_types("protoss") <= non_army_types("random")
    game = protoss_game()
    shade = unit(10, "ADEPTPHASESHIFT")
    stalker = unit(11, "STALKER", ground_range=6.0)
    game.add(shade, stalker, unit(12, "OBSERVER"))
    snap, _ = game.tick()
    assert snap.army_count == 1  # the stalker only (rule 5's share)


def test_protoss_macro_behaviors_and_modes() -> None:
    game = protoss_game()
    built = game.copilot.behaviors
    macro = {k: b for k, b in built.items() if isinstance(b, MacroBase)}
    assert set(macro) == {
        "idle_worker",
        "auto_supply",
        "auto_worker",
        "auto_chrono",
        "auto_gas",
        "auto_cancel",
        "auto_deploy",  # shared: no Protoss unit in its table yet
        "auto_step",  # shared, off by default
    }
    # the casts: copilot/micro/cast.py's CastBehavior (refactor batch 2, 2026-11-27)
    casts = {k for k, b in built.items() if isinstance(b, CastBehavior)}
    assert casts == {"auto_shield", "auto_feedback", "auto_beam", "auto_shade", "auto_prismatic"}
    assert "auto_repair" not in built  # probes cannot repair
    # !status order: the shared ones as for Terran, then the race's own
    assert game.copilot.switches.modes() == [
        ("idle_worker", "auto"),
        ("auto_supply", "auto"),
        ("auto_worker", "auto"),
        ("auto_gas", "auto"),  # shared (copilot/macro/auto_gas.py)
        ("auto_cancel", "auto"),  # shared (copilot/macro/auto_cancel.py)
        ("auto_deploy", "auto"),  # shared (copilot/micro/behaviors/auto_deploy.py)
        ("auto_step", "off"),  # shared, off by default (copilot/macro/auto_step.py)
        ("auto_shade", "auto"),  # the race's own, highest priority first
        ("auto_feedback", "auto"),
        ("auto_prismatic", "auto"),  # 47, as feedback: after it (the order they are built)
        ("auto_shield", "auto"),
        ("auto_beam", "auto"),
        ("auto_chrono", "auto"),
    ]
    assert isinstance(game.copilot.coach, ProtossCoach)
    supply = built["auto_supply"]
    assert isinstance(supply, AutoSupply) and supply.restore == "prior"
    assert supply.supply.lead_s == 22.0  # an 18 s pylon + walking
    labels = {k: b.label for k, b in built.items() if k in macro or k in casts}
    assert labels == {
        "idle_worker": "AI-work",
        "auto_supply": "AI-pylon",
        "auto_worker": "AI-probe",
        "auto_chrono": "AI-chrono",
        "auto_gas": "AI-gas",
        "auto_shield": "AI-shield",
        "auto_cancel": "AI-cancel",
        "auto_feedback": "AI-feedback",
        "auto_beam": "AI-beam",
        "auto_shade": "AI-shade",
        "auto_prismatic": "AI-prism",
        "auto_deploy": "AI-deploy",
        "auto_step": "AI-step",
    }
    assert all(label.isascii() for label in labels.values())
    assert built["auto_chrono"].color == (160, 120, 255)
    budgets = {id(b.budget) for b in macro.values()}
    assert len(budgets) == 1  # one shared Budget (the pylon's 100 before a probe's 50)


def test_protoss_settings() -> None:
    """Rules, not the shipped values (test_races checks that the builds and lines exist)."""
    assert isinstance(SETTINGS, ProtossConfig)
    # every opponent race, and 2v2's own (Steven 2026-11-25: no new base in a small 2v2); you
    # alone against two or three: the late-game carriers (deviation 302)
    races = {"zerg", "terran", "protoss", "random"}
    assert set(SETTINGS.default_builds) == races | {"2v2", "1v2", "1v3", "2v3", "2v4"}
    assert SETTINGS.default_builds["1v3"] == SETTINGS.default_builds["1v2"] == "masscarrier"
    assert "NEXUS" not in SETTINGS.casters  # a nexus's energy is auto_chrono's
    assert {"WARPGATE", "GATEWAY"} <= set(SETTINGS.suggest)
    assert {"PYLON", "STALKER"} <= set(SETTINGS.hotkeys) and SETTINGS.labels["WARPGATE"].isascii()
    c = SETTINGS.auto_chrono
    assert c.mode in MODES and c.label.isascii() and c.label.startswith("AI-")
    assert c.energy > c.keep_energy >= 0 and {"NEXUS", "CYBERNETICSCORE"} <= set(c.targets)
    built = build_behaviors(PLAYED, get_race("protoss"))
    minimums = PLAYED.autotest.min_acquires  # its own behaviors, chrono among them
    assert "auto_chrono" in minimums and set(minimums) <= set(built)
    assert PLAYED.lease.macro_max_concurrent > CFG.lease.macro_max_concurrent  # chrono too


def test_pylon_wording_and_chrono_voice() -> None:
    assert MSG.reminder("supply_soon") == "快卡人口了，造水晶塔"
    assert MSG.reminder("supply_blocked") == "卡人口！造水晶塔"
    assert MSG.reminder("chrono_target") == "星空加速{building}：{item}"  # deviation 340
    assert MSG.name("auto_chrono") == "星空加速" and MSG.name("auto_supply") == "自动水晶塔"
    assert MSG.unit_name("WARPGATE") == "折跃门"
    terran = load_messages(race="terran")  # the shared words stay for Terran
    assert terran.reminder("supply_soon") == "快卡人口了"
    assert "chrono_target" not in terran.reminders


def test_auto_chrono_config_from_an_override_and_bad_names(tmp_path: Path) -> None:
    text = (
        "game: { race: protoss }\n"
        "races:\n  protoss:\n    auto_chrono: { mode: remind, keep_energy: 50 }\n"
    )
    cfg = load_config(write_yaml(tmp_path, text))
    game = Game(cfg)
    assert game.copilot.switches.mode("auto_chrono") == "remind"
    behavior = game.copilot.behaviors["auto_chrono"]
    assert isinstance(behavior, AutoChrono) and behavior.chrono.keep_energy == 50
    for bad in (
        "races:\n  protoss:\n    auto_chrono: { targets: [NEXUSS] }\n",
        "races:\n  protoss:\n    auto_chrono: { label: 星空 }\n",  # ASCII only (S4)
        "races:\n  protoss:\n    auto_chrono: { energy: 0 }\n",
        "races:\n  protoss:\n    auto_chrono: { chrono: 1 }\n",
    ):
        with pytest.raises(ValidationError):
            load_config(write_yaml(tmp_path, bad))


# ---------------------------------------------------------------- auto_chrono


def test_chrono_picks_the_most_wanted_busy_building() -> None:
    c = chrono()
    researching = building(300, "CYBERNETICSCORE", RESEARCH_WARPGATE)
    training = nexus(orders=[OrderView(TRAIN_PROBE)])
    own = [training, researching, building(301, "GATEWAY")]  # an idle gateway is no target
    assert [u.tag for u in c.targets(snapshot(own))] == [300, 100]
    boosted = replace(researching, buffs=frozenset({"CHRONOBOOSTENERGYCOST"}))
    assert [u.tag for u in c.targets(snapshot([training, boosted]))] == [100]
    unfinished = replace(researching, build_progress=0.5)
    assert [u.tag for u in c.targets(snapshot([training, unfinished]))] == [100]
    assert c.targets(snapshot([nexus(), building(302, "PYLON", BUILD_PYLON)])) == []  # not listed


def test_chrono_casts_from_a_nexus_with_energy_onto_the_target() -> None:
    c = chrono()
    target = building(300, "ROBOTICSFACILITY", TRAIN_IMMORTAL)
    busy_nexus = nexus(orders=[OrderView(TRAIN_PROBE)], energy=49.0)
    assert c.find_triggers(snapshot([busy_nexus, target])) == []  # 50 energy needed
    rich = replace(busy_nexus, energy=50.0)
    (request,) = c.find_triggers(snapshot([rich, target], loop=200))
    assert request.tag == 100 and request.behavior == "auto_chrono" and request.structure
    assert request.macro and request.restore == "keep"
    command = c.step(rich, chrono_lease(), snapshot([rich, target], loop=200))
    assert command == Command(CHRONO, target_tag=300)  # the robotics facility: above the nexus
    # until its buff shows (pending_s), the same target is not boosted again
    assert [u.tag for u in c.targets(snapshot([rich, target], loop=202))] == [100]
    later = seconds_to_loops(SETTINGS.auto_chrono.pending_s) + 201
    assert [u.tag for u in c.targets(snapshot([rich, target], loop=later))] == [300, 100]


def test_chrono_keeps_energy_and_two_nexuses_boost_two_targets() -> None:
    gate, forge = building(300, "GATEWAY", TRAIN_ZEALOT), building(301, "FORGE", 1)
    first, second = nexus(100, energy=60.0), nexus(101, energy=120.0)
    c = chrono()
    c.casters(snapshot([first, second], loop=10))  # both seen idle long enough (not auto_worker's)
    requests = c.find_triggers(snapshot([first, second, gate, forge], loop=200))
    assert [r.tag for r in requests] == [101, 100]  # most energy first
    assert c._plan == {101: 301, 100: 300}  # the forge (research) first, a different one each
    keeping = chrono(keep_energy=50.0)
    keeping.casters(snapshot([first, second], loop=10))
    assert [n.tag for n in keeping.casters(snapshot([first, second], loop=200))] == [101]


def test_a_nexus_whose_probe_is_about_done_is_left_to_auto_worker() -> None:
    """protoss_build 2026-11-23: a chrono lease just before the probe finished held the next
    probe back by the lease cooldown (1 s). The guard reads the raw order progress."""
    c = chrono()
    gate = building(300, "FORGE", 1)
    busy = nexus(orders=[OrderView(TRAIN_PROBE)])
    guard = SETTINGS.auto_chrono.finish_guard_s
    left = 1.0 - (guard - 0.2) * 22.4 / 272  # done in guard - 0.2 s
    early = 1.0 - (guard + 0.5) * 22.4 / 272
    c._probe_loops = 272.0
    assert c.about_done([(100, left, False), (101, early, False)]) == {100}
    later = 1.0 - (guard + 0.3) * 22.4 / 272  # guard + 0.3 s unboosted, 1.5x as fast boosted
    assert c.about_done([(102, later, True), (103, later, False)]) == {102}
    c.finishing = {100}
    assert c.find_triggers(snapshot([busy, gate])) == []
    c.finishing = set()
    assert len(c.find_triggers(snapshot([busy, gate]))) == 1
    raw = SimpleNamespace(
        tag=100,
        build_progress=1.0,
        _proto=SimpleNamespace(
            orders=[SimpleNamespace(ability_id=TRAIN_PROBE, progress=left)], buff_ids=[]
        ),
    )
    asyncio.run(c.bot_query(FakeBot([], nexuses=[raw])))  # type: ignore[arg-type]
    assert c.finishing == {100}


def test_a_nexus_that_just_went_idle_is_left_to_auto_worker() -> None:
    c = chrono()
    gate = building(300, "GATEWAY", TRAIN_ZEALOT)
    idle = nexus()
    assert c.find_triggers(snapshot([idle, gate], loop=100)) == []  # idle just now
    fresh = seconds_to_loops(SETTINGS.auto_chrono.fresh_idle_s)
    assert c.find_triggers(snapshot([idle, gate], loop=100 + fresh - 2)) == []
    assert len(c.find_triggers(snapshot([idle, gate], loop=100 + fresh))) == 1
    busy = nexus(orders=[OrderView(TRAIN_PROBE)])  # a training nexus casts at once
    assert len(chrono().find_triggers(snapshot([busy, gate], loop=100))) == 1


def test_chrono_warp_gates_only_while_every_one_cools_down() -> None:
    c = chrono()
    gates = [building(300, "WARPGATE"), building(301, "WARPGATE")]
    busy_nexus = nexus(orders=[OrderView(TRAIN_PROBE)])
    own = [busy_nexus, *gates]
    c.warps.observe(100, [300, 301], [])
    assert [u.tag for u in c.targets(snapshot(own))] == [100]  # both can warp in
    c.warps.observe(102, [300, 301], [(50, "ZEALOT")])
    assert [u.tag for u in c.targets(snapshot(own))] == [100]  # one ready: which one is unknown
    c.warps.observe(104, [300, 301], [(50, "ZEALOT"), (51, "STALKER")])
    assert [u.tag for u in c.targets(snapshot(own))] == [100, 300, 301]  # NEXUS first
    c.warps.observe(106, [300], [(50, "ZEALOT"), (51, "STALKER")])  # 301 lost its power
    assert [u.tag for u in c.targets(snapshot(own))] == [100, 300]


def test_chrono_step_retargets_or_waits_and_is_done_next_step() -> None:
    c = chrono()
    rich = nexus(orders=[OrderView(TRAIN_PROBE)])
    gate = building(300, "GATEWAY", TRAIN_ZEALOT)
    c.find_triggers(snapshot([rich, gate], loop=100))
    held = chrono_lease()
    gone = snapshot([rich], loop=100)  # the planned gateway is gone: the nexus itself
    assert c.step(rich, held, gone) == Command(CHRONO, target_tag=100)
    held.last_issued = IssuedCommand(100, Command(CHRONO, target_tag=100), 100, 10)
    assert c.step(rich, held, gone) is None  # one cast per lease
    assert not c.done(rich, held, replace(gone, step=10))
    assert c.done(rich, held, replace(gone, step=11))
    nothing = chrono()
    assert nothing.step(nexus(), chrono_lease(), snapshot([nexus()])) is None


def test_chrono_remind_once_per_cooldown() -> None:
    c = chrono()
    own = [nexus(orders=[OrderView(TRAIN_PROBE)])]
    assert c.remind(snapshot(own, loop=100)) == "chrono_target"
    assert c.words == "星空加速星灵枢纽：探机"  # the building and what for (deviation 340)
    assert c.remind(snapshot(own, loop=120)) is None  # within remind_cooldown_s (20 s)
    later = 100 + seconds_to_loops(SETTINGS.auto_chrono.remind_cooldown_s)
    assert c.remind(snapshot(own, loop=later)) == "chrono_target"
    assert chrono().remind(snapshot([nexus()], loop=100)) is None  # nothing busy


# ---------------------------------------------------------------- the opening pylon first


def supply_and_worker(**settings: Any) -> tuple[ProtossSupply, Any]:
    from copilot.micro.registry import build_behaviors

    cfg = config({"game": {"race": "protoss"}, "races": {"protoss": settings}}).for_race()
    built = build_behaviors(cfg, PROTOSS)
    supply, worker = built["auto_supply"], built["auto_worker"]
    assert isinstance(supply, ProtossSupply) and supply.budget is worker.budget
    return supply, worker


def both(  # type: ignore[no-untyped-def]
    supply: ProtossSupply,
    worker: Any,
    minerals: int,
    used: int,
    cap: int,
    loop: int,
    probes: int = 0,
):
    own = [nexus(), *(probe(i) for i in range(1, (probes or used) + 1))]
    snap = snapshot(own, loop=loop, minerals=minerals, supply=(used, cap))
    return len(supply.find_triggers(snap)), len(worker.find_triggers(snap))


def test_the_opening_pylon_gets_its_minerals_first() -> None:
    """Steven: "supply block should be avoided as much as possible". From 13/15 the second
    probe waits until the pylon is paid; at 12/15 the first probe still goes at once."""
    supply, worker = supply_and_worker()
    assert supply.save_supply_left == 2
    both(supply, worker, 60, 12, 15, 100)  # the nexus starts idling
    assert both(supply, worker, 60, 12, 15, 112) == (0, 1)  # 3 left: the first probe goes
    supply, worker = supply_and_worker()
    both(supply, worker, 60, 13, 15, 100)
    assert both(supply, worker, 60, 13, 15, 112) == (0, 0)  # 2 left: saved for the pylon
    assert supply.placement_wanted  # the spot is ready when the money is
    assert supply.budget.left(snapshot([], loop=112, minerals=60), "auto_worker") == (0, 0)
    supply.placement = (36.0, 36.0)
    assert both(supply, worker, 110, 13, 15, 114) == (1, 0)  # 100 for the pylon, 10 left


def test_saving_is_only_for_the_opening_and_can_be_off() -> None:
    off, worker = supply_and_worker(pylon_save_supply_left=0)
    both(off, worker, 60, 13, 15, 100)
    assert both(off, worker, 60, 13, 15, 112) == (0, 1)  # the shared rule: the probe first
    later, worker = supply_and_worker()
    both(later, worker, 60, 29, 31, 100, probes=14)  # past late_from_cap: the shared rule
    assert both(later, worker, 60, 29, 31, 112, probes=14) == (0, 1)
    with pytest.raises(ValidationError):
        config({"races": {"protoss": {"pylon_save_supply_left": -1}}})


# ---------------------------------------------------------------- in the pipeline


def opening(game: Game) -> None:
    game.add(nexus(), *(probe(i, (32.0 + i * 0.1, 32.0)) for i in range(1, 13)))
    game.mineral_fields = dict(MINERALS)
    game.supply = (12, 15)
    game.minerals = 150


def test_the_opening_probe_chrono_and_pylon_through_the_ledger() -> None:
    game = protoss_game()
    opening(game)
    supply = game.copilot.behaviors["auto_supply"]
    assert isinstance(supply, AutoSupply)
    sent: list[tuple[int, Command]] = []
    for _ in range(8):  # the nexus idles 0.5 s, then trains; auto_supply asks for a spot
        sent += game.tick()[1]
    assert (100, Command(TRAIN_PROBE)) in sent
    assert supply.placement_wanted
    supply.placement = (36.0, 36.0)
    for _ in range(3):
        sent += game.tick()[1]
    builders = [t for t, c in sent if c.ability_id == BUILD_PYLON]
    assert len(builders) == 1 and game.sink.to(builders[0])[-1].target_point == (36.0, 36.0)
    for _ in range(20):  # the nexus is busy (its order): chrono once its cooldown is over
        sent += game.tick()[1]
    assert (100, Command(CHRONO, target_tag=100)) in sent
    # the probe places the pylon and is free: back to mining at once (restore prior)
    builder = builders[0]
    game.own[builder] = replace(game.own[builder], orders=())
    game.add(unit(500, "PYLON", pos=(36.0, 36.0), is_structure=True, build_progress=0.05))
    game.tick()
    assert game.sink.to(builder)[-1] == Command(GATHER, target_tag=900)
    assert "auto_supply" not in {lease.behavior for lease in game.copilot.manager.active()}
    assert game.telemetry.of("lease")  # every step went through leases


def test_a_nexus_the_human_ordered_is_left_alone_for_three_seconds() -> None:
    game = protoss_game()
    game.add(nexus(orders=[OrderView(TRAIN_PROBE)]), building(300, "FORGE", 1))
    game.human_command(TRAIN_PROBE, [100])
    quiet = seconds_to_loops(SETTINGS.auto_chrono.min_human_quiet_ms / 1000)
    sent = []
    while game.loop < 100 + quiet - 4:
        sent += game.tick()[1]
    assert not [c for _, c in sent if c.ability_id == CHRONO]
    for _ in range(4):
        sent += game.tick()[1]
    assert (100, Command(CHRONO, target_tag=300)) in sent


def test_chrono_remind_mode_speaks_and_off_is_silent() -> None:
    game = protoss_game()
    game.add(nexus(orders=[OrderView(TRAIN_PROBE)]))
    game.chat = ["!chrono remind"]
    game.tick()
    assert game.copilot.switches.mode("auto_chrono") == "remind"
    assert (MSG.mode_changed("auto_chrono", "remind"), True) in game.speaker.lines
    for _ in range(3):
        _, sent = game.tick()
        assert not [c for _, c in sent if c.ability_id == CHRONO]
    assert ("星空加速星灵枢纽：探机", False) in game.speaker.lines  # deviation 340
    game.chat = ["!chrono off"]
    game.tick()
    before = len(game.speaker.lines)
    for _ in range(30):
        _, sent = game.tick()
        assert not sent
    assert len(game.speaker.lines) == before
    game.chat = ["!probe off", "!pylon remind", "!repair auto"]
    game.tick()
    assert game.copilot.switches.mode("auto_worker") == "off"
    assert game.copilot.switches.mode("auto_supply") == "remind"
    no_repair = MSG.reminder("not_for_race").format(name=MSG.name("auto_repair"))
    assert game.speaker.lines[-1] == (no_repair, True)


# ---------------------------------------------------------------- warp gates


class FakeUnits(list[Any]):
    @property
    def ready(self) -> FakeUnits:
        return FakeUnits(u for u in self if u.build_progress >= 1.0)

    def __call__(self, type_id: Any) -> FakeUnits:  # bot.structures(UnitTypeId.WARPGATE)
        return FakeUnits(u for u in self if u.type_id.name == type_id.name)


class FakeBot:
    """Just what the bot_query hooks read: own warp gates, units and nexuses, the game loop,
    the probe's build time."""

    def __init__(
        self,
        gates: list[Any],
        units: list[Any] = (),  # type: ignore[assignment]
        nexuses: list[Any] = (),  # type: ignore[assignment]
    ) -> None:
        self.structures = FakeUnits(gates)
        self.units = FakeUnits(units)
        self.townhalls = FakeUnits(nexuses)
        self.state = SimpleNamespace(game_loop=100)
        probe = SimpleNamespace(cost=SimpleNamespace(time=272))
        self.game_data = SimpleNamespace(units={UnitTypeId.PROBE.value: probe})


def gate_unit(
    tag: int, progress: float = 1.0, powered: bool = True, name: str = "WARPGATE"
) -> SimpleNamespace:
    return SimpleNamespace(
        tag=tag, build_progress=progress, is_powered=powered, type_id=SimpleNamespace(name=name)
    )


def warping(tag: int, name: str, progress: float = 0.1) -> SimpleNamespace:
    return SimpleNamespace(tag=tag, build_progress=progress, type_id=SimpleNamespace(name=name))


def test_the_warp_tracker_counts_warp_ins_against_the_gates() -> None:
    """SC2 5.0.17 shows no warp gate cooldown (probe 2026-11-23, P2): count the warp-ins."""
    warps = WarpTracker(DEFAULT_COOLDOWNS)
    zealot = seconds_to_loops(20.0)
    warps.observe(100, [2, 1], [])
    assert warps.gates == [1, 2] and warps.ready_count() == 2 and not warps.all_cooling()
    warps.observe(102, [1, 2], [(50, "ZEALOT"), (60, "PROBE")])  # a probe is no warp-in
    assert warps.ready_count() == 1 and warps.is_ready(1) and not warps.is_ready(2)
    warps.observe(104, [1, 2], [(50, "ZEALOT")])  # still warping: counted once
    assert warps.warp_ins == 1
    warps.observe(106, [1, 2], [(50, "ZEALOT"), (51, "STALKER")])
    assert warps.ready_count() == 0 and warps.all_cooling()
    warps.observe(102 + zealot, [1, 2], [])  # the zealot's 20 s are over, the stalker's 23 not
    assert warps.ready_count() == 1 and warps.is_ready(1)
    warps.observe(106 + seconds_to_loops(23.0), [1, 2], [])
    assert warps.ready_count() == 2
    assert not WarpTracker(DEFAULT_COOLDOWNS).all_cooling()  # no gates: nothing cools


def test_the_warp_tracker_reads_the_bot_without_requests() -> None:
    warps = WarpTracker(DEFAULT_COOLDOWNS)
    gates = [gate_unit(1), gate_unit(2, powered=False), gate_unit(3, progress=0.5)]
    bot = FakeBot(gates, [warping(50, "ZEALOT"), warping(51, "ZEALOT", progress=1.0)])
    asyncio.run(warps.query(bot))  # type: ignore[arg-type]
    assert warps.gates == [1] and warps.warp_ins == 1 and warps.all_cooling()
    asyncio.run(warps.query(FakeBot([])))  # type: ignore[arg-type]
    assert warps.gates == [1]  # same loop: nothing new
    empty = FakeBot([])
    empty.state.game_loop = 200
    asyncio.run(WarpTracker(DEFAULT_COOLDOWNS).query(empty))  # type: ignore[arg-type]


def test_bot_query_hooks_count_warp_ins_and_never_command() -> None:
    game = protoss_game()
    bot = FakeBot([gate_unit(7)], [warping(50, "STALKER")])
    coach = game.copilot.coach
    behavior = game.copilot.behaviors["auto_chrono"]
    assert isinstance(coach, ProtossCoach) and isinstance(behavior, AutoChrono)
    asyncio.run(coach.bot_query(bot))  # type: ignore[arg-type]
    asyncio.run(behavior.bot_query(bot))  # type: ignore[arg-type]
    assert coach.warps.all_cooling() and behavior.warps.all_cooling()
    assert coach.warps.cooldown_loops["STALKER"] == seconds_to_loops(23.0)  # from protoss.yaml
    assert game.sink.sent == []


def make_coach() -> ProtossCoach:
    facts = GameFacts(costs={"STALKER": (125, 50), "ZEALOT": (100, 0), "PROBE": (50, 0)})
    coach = ProtossCoach(PLAYED.coach, MSG, PROTOSS, SETTINGS, facts=facts)
    assert type(coach) is ProtossCoach
    return coach


def coach_snap(own: list[UnitView], t: float, minerals: int = 300) -> Snapshot:
    return Snapshot(
        loop=round(t * 22.4),
        step=round(t * 11.2),
        time=t,
        own={u.tag: u for u in own},
        minerals=minerals,
        vespene=100,
        supply_used=20,
        supply_cap=31,
    )


def lines(coach: ProtossCoach, snap: Snapshot) -> list[Reminder]:
    return [r for r in coach.step(snap, "auto", "auto") if r.rule == "idle_production"]


def test_a_warp_gate_is_idle_only_when_it_can_warp_in() -> None:
    gate = building(300, "WARPGATE")
    base = [nexus(orders=[OrderView(TRAIN_PROBE)]), building(301, "CYBERNETICSCORE"), gate]
    coach = make_coach()
    assert lines(coach, coach_snap(base, 1.0)) == []
    assert lines(coach, coach_snap(base, 5.0)) == []  # not read: not idle (no orders ever)
    coach.warps.observe(round(9.0 * 22.4), [300], [(50, "ZEALOT")])
    assert lines(coach, coach_snap(base, 9.0)) == []  # on cooldown
    coach.warps.observe(round(29.5 * 22.4), [300], [])
    assert lines(coach, coach_snap(base, 29.5)) == []  # ready just now: idle_s (3 s) first
    (line,) = lines(coach, coach_snap(base, 32.6))
    assert line == Reminder("idle_production", idle_line("WARPGATE", "STALKER"), 50, "S")
    assert coach.make_line == "Make: Stalker [S] at Warp Gate"
    poor = make_coach()
    poor.warps.observe(10, [300], [])
    poor.step(coach_snap(base, 1.0, minerals=90), "auto", "auto")
    assert lines(poor, coach_snap(base, 5.0, minerals=90)) == []  # a zealot is 100


def test_an_idle_gateway_and_nexus_use_the_shared_rules() -> None:
    coach = make_coach()
    gate = building(300, "GATEWAY")
    base = [nexus(orders=[OrderView(TRAIN_PROBE)]), gate]
    coach.step(coach_snap(base, 1.0), "auto", "auto")
    (line,) = lines(coach, coach_snap(base, 4.5))
    assert line.text == idle_line("GATEWAY", "ZEALOT")  # no cybernetics core: no stalker
    idle_nexus = [nexus(), *(probe(i) for i in range(1, 13))]
    worker = make_coach()
    worker.step(coach_snap(idle_nexus, 1.0), "off", "off")
    said = [r for r in worker.step(coach_snap(idle_nexus, 5.0), "off", "off")]
    assert Reminder("worker_idle", "补农民", 50, "E") in said


def test_the_coach_supply_lines_say_pylon() -> None:
    coach = make_coach()
    own = [nexus(orders=[OrderView(TRAIN_PROBE)])]
    soon = replace(coach_snap(own, 2.0), supply_used=13, supply_cap=15)
    assert [r.text for r in coach.step(soon, "off", "auto")] == [MSG.reminder("supply_soon")]
    walking = probe(1, mining=False)
    walking = replace(walking, orders=(OrderView(BUILD_PYLON, None, (36.0, 36.0)),))
    coach.set_facts(GameFacts(creation={"PYLON": BUILD_PYLON}))
    later = replace(coach_snap([*own, walking], 20.0), supply_used=13, supply_cap=15)
    assert coach.step(later, "off", "auto") == []  # a pylon on the way
    blocked = replace(coach_snap(own, 40.0), supply_used=15, supply_cap=15)
    supply_blocked = MSG.reminder("supply_blocked")
    assert [r.text for r in coach.step(blocked, "off", "auto")] == [supply_blocked]
    assert make_coach().step(blocked, "auto", "auto") == []  # auto_supply's on auto


# ---------------------------------------------------------------- power (P9)


def test_buildings_without_power_are_read_from_the_bot() -> None:
    bot = FakeBot(
        [
            gate_unit(1, powered=False),
            gate_unit(2, powered=False, name="CYBERNETICSCORE"),
            gate_unit(3, name="GATEWAY"),
            gate_unit(4, powered=False, name="NEXUS"),  # needs no power
            gate_unit(5, progress=0.5, powered=False, name="GATEWAY"),  # not finished
        ]
    )
    names = ["WARPGATE", "CYBERNETICSCORE", "GATEWAY", "NEXUS"]
    assert unpowered(bot, names) == {1, 2}  # type: ignore[arg-type]
    assert unpowered(bot, ["NEXUS", "PYLON"]) == set()  # type: ignore[arg-type]


def test_chrono_skips_a_building_whose_pylon_died() -> None:
    c = chrono()
    core = building(300, "CYBERNETICSCORE", RESEARCH_WARPGATE)
    training = nexus(orders=[OrderView(TRAIN_PROBE)])
    bot = FakeBot([gate_unit(300, powered=False, name="CYBERNETICSCORE")])
    asyncio.run(c.bot_query(bot))  # type: ignore[arg-type]
    assert c.unpowered == {300}
    assert [u.tag for u in c.targets(snapshot([training, core]))] == [100]
    bot.structures[0].is_powered = True
    asyncio.run(c.bot_query(bot))  # type: ignore[arg-type]
    assert [u.tag for u in c.targets(snapshot([training, core]))] == [300, 100]


def test_the_coach_does_not_call_an_unpowered_gateway_idle() -> None:
    coach = make_coach()
    gate = building(300, "GATEWAY")
    base = [nexus(orders=[OrderView(TRAIN_PROBE)]), gate]
    bot = FakeBot([gate_unit(300, powered=False, name="GATEWAY")])
    asyncio.run(coach.bot_query(bot))  # type: ignore[arg-type]
    assert coach.unpowered == {300}
    coach.step(coach_snap(base, 1.0), "auto", "auto")
    assert lines(coach, coach_snap(base, 4.5)) == []
    bot.structures[0].is_powered = True
    asyncio.run(coach.bot_query(bot))  # type: ignore[arg-type]
    coach.step(coach_snap(base, 5.0), "auto", "auto")
    (line,) = lines(coach, coach_snap(base, 8.5))
    assert line.text == idle_line("GATEWAY", "ZEALOT")


# ------------------------------------------------------------ one warp-gate count (2026-11-27)


def test_a_warp_gate_is_busy_while_it_cools_down() -> None:
    """production_more's "every production building busy": a warp gate is busy while the
    WarpTracker counts it cooling, one with no power is not (it makes nothing either way)."""
    coach = make_coach()
    gates = [building(300, "WARPGATE"), building(301, "WARPGATE"), building(302, "WARPGATE")]
    coach.warps.observe(10, [300, 301], [(900, "ZEALOT")])  # 302 has no power
    busy = {u.tag for u in gates if coach._busy(u, 1.0)}
    assert busy == {301}  # one warp-in cooling: the lowest-tag gate is the ready one
    coach.warps.observe(10 + coach.warps.cooldown_loops["ZEALOT"], [300, 301], [])
    assert not any(coach._busy(u, 30.0) for u in gates)
    assert coach._busy(building(400, "GATEWAY", TRAIN_ZEALOT), 1.0)  # a gateway: its order


def test_the_power_check_uses_the_one_no_power_set() -> None:
    """A building that needs no power is makeable without a pylon: unpowered()'s set, with the
    overcharged pylon the shared coach's own set was missing."""
    from copilot.coach.build_tracker import BuildStep
    from copilot.coach.requirements import Needs
    from copilot.races.protoss_warpgates import NO_POWER_NEEDED

    coach = make_coach()
    probe = Needs(by=("PROBE",))
    kinds = {"NEXUS", "PROBE"}
    for item in sorted(NO_POWER_NEEDED):
        step = BuildStep(index=0, item=item, kind="unit", say=item, label=item, supply=12)
        assert coach._race_can_make(step, probe, kinds, coach_snap([], 1.0)), item
    forge = BuildStep(index=0, item="FORGE", kind="unit", say="FORGE", label="Forge", supply=12)
    assert not coach._race_can_make(forge, probe, kinds, coach_snap([], 1.0))
    assert coach._race_can_make(forge, probe, kinds | {"PYLON"}, coach_snap([], 1.0))


def test_the_warp_cooldowns_are_one_table() -> None:
    """protoss.yaml's warpgate_cooldowns is the code default (DEFAULT_COOLDOWNS) and what the
    coach and auto_chrono count with; the coach config has no table of its own."""
    from copilot.config import BuildAffordConfig

    assert dict(SETTINGS.warpgate_cooldowns) == DEFAULT_COOLDOWNS
    assert make_coach().warps.cooldown_loops == WarpTracker(DEFAULT_COOLDOWNS).cooldown_loops
    assert "warp_cooldown_s" not in BuildAffordConfig.model_fields


def test_canonical_counts_a_form_as_its_type() -> None:
    from copilot.races import canonical
    from copilot.races.terran import PROFILE as TERRAN
    from copilot.races.zerg import PROFILE as ZERG

    assert PROTOSS.canonical("WARPGATE") == "GATEWAY"
    assert PROTOSS.canonical("STALKER") == "STALKER"
    assert (
        ZERG.canonical("HIVE") == "HATCHERY"
        and TERRAN.canonical("ORBITALCOMMAND") == "COMMANDCENTER"
    )
    assert canonical("WARPGATE") == "GATEWAY" and canonical("BARRACKS") == "BARRACKS"
