"""Terran's first skills (Steven, 2026-11-26): auto_mule, auto_scan, auto_stim, auto_siege
(copilot/races/terran_*.py) and the cast lease they use (copilot/lease/manager.py, deviation
180). No SC2: snapshots by hand, the pipeline through tests/fakes.Game."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from fakes import FakeSink, FakeSwitches, Game, config, marine, observed, order, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.coach.messages import load_messages
from copilot.config import seconds_to_loops
from copilot.lease.ledger import CommandLedger
from copilot.lease.manager import LeaseManager
from copilot.lease.models import (
    ATTACK_ATTACK,
    MOVE_MOVE,
    Command,
    EndReason,
    IssuedCommand,
    Lease,
    LeaseRequest,
    OrderSnapshot,
    TagState,
)
from copilot.overlay.draw import SHORT_NAMES
from copilot.races import get_race
from copilot.races.terran import TerranConfig
from copilot.races.terran_mule import CALLDOWN_MULE, AutoMule
from copilot.races.terran_scan import SCAN, AutoScan
from copilot.races.terran_siege import SIEGE, SIEGED, TANK, UNSIEGE, AutoSiege
from copilot.races.terran_stim import AutoStim
from copilot.snapshot import Point, Snapshot, UnitView

TERRAN = get_race("terran")
CFG = config()
_TERRAN_SETTINGS = CFG.races["terran"]
assert isinstance(_TERRAN_SETTINGS, TerranConfig)
SETTINGS: TerranConfig = _TERRAN_SETTINGS
MSG = load_messages(race="terran")
STIM_MARINE = AbilityId.EFFECT_STIM_MARINE.value
STIM_MARAUDER = AbilityId.EFFECT_STIM_MARAUDER.value
SKILLS = ("auto_mule", "auto_scan", "auto_stim", "auto_siege")


def orbital(tag: int = 100, energy: float = 50.0, pos: Point = (50.0, 50.0), **kw: Any) -> UnitView:
    values: dict[str, Any] = {
        "is_structure": True,
        "radius": 2.75,
        "energy": energy,
        "ideal_harvesters": 16,
        "assigned_harvesters": 12,
        "health_max": 1500.0,
        **kw,
    }
    return unit(tag, "ORBITALCOMMAND", pos=pos, **values)


def done_lease(behavior: str, tag: int, step: int) -> Lease:
    item = Lease(tag, behavior, 15, 100, 11, OrderSnapshot(None), "keep")
    item.last_issued = IssuedCommand(tag, Command(1), 100, step)
    return item


# ---------------------------------------------------------------- the race's files


def test_the_skills_are_built_configured_named_and_switchable() -> None:
    built = Game().copilot.behaviors
    assert set(SKILLS) <= set(built)
    for skill in SKILLS:
        section = getattr(SETTINGS, skill)
        assert section.mode == "auto" and section.restore == "keep" and section.label.isascii()
        assert MSG.names[skill] and SHORT_NAMES[skill].isascii()
    assert built["auto_mule"].priority < built["auto_worker"].priority < built["auto_scan"].priority
    assert built["auto_siege"].priority < built["auto_join"].priority  # never takes a micro lease
    assert built["kite"].priority < built["auto_stim"].priority < built["unseen_fire"].priority
    for key in ("mule_ready", "scan_needed", "stim_now", "siege_now"):
        assert MSG.reminder(key)
    game = Game()
    game.chat = ["!stim remind", "!siege off", "!mule remind", "!scan off"]
    game.tick()
    modes = dict(game.copilot.switches.modes())
    assert [modes[s] for s in SKILLS] == ["remind", "off", "remind", "off"]


# ---------------------------------------------------------------- auto_mule


def mule_snap(
    *own: UnitView, time: float = 100.0, enemies: tuple[UnitView, ...] = (), **kw: Any
) -> Snapshot:
    fields = {900: (56.0, 50.0), 901: (56.0, 52.0), 902: (56.0, 54.0)}
    left = {900: 1500, 901: 1800, 902: 300}
    return snapshot(own, enemies, mineral_fields=fields, mineral_left=left, time=time, **kw)


def test_mule_on_the_richest_field_until_a_scan_must_be_kept() -> None:
    mule = AutoMule(SETTINGS.auto_mule, TERRAN)
    s = mule_snap(orbital(energy=50.0))
    (ask,) = mule.find_triggers(s)
    assert ask.tag == 100 and ask.structure and ask.macro and ask.restore == "keep"
    assert mule.step(
        s.own[100], Lease(100, "auto_mule", 15, 100, 11, OrderSnapshot(None), "keep"), s
    ) == Command(CALLDOWN_MULE, target_tag=901)
    assert mule.calls == 1
    # just cast: the energy drops a step later, no second MULE meanwhile
    assert mule.find_triggers(mule_snap(orbital(energy=50.0), loop=102)) == []
    assert not mule.find_triggers(mule_snap(orbital(energy=49.0), loop=400))
    late = AutoMule(SETTINGS.auto_mule, TERRAN)  # from 5:30 one scan is kept
    assert late.find_triggers(mule_snap(orbital(energy=50.0), time=330.0)) == []
    assert [a.tag for a in late.find_triggers(mule_snap(orbital(energy=100.0), time=330.0))] == [
        100
    ]
    cloak = AutoMule(SETTINGS.auto_mule, TERRAN)  # the enemy showed a banshee: kept from then on
    banshee = unit(800, "BANSHEE", pos=(90.0, 90.0))
    assert cloak.find_triggers(mule_snap(orbital(energy=50.0), enemies=(banshee,))) == []
    assert cloak.find_triggers(mule_snap(orbital(energy=50.0))) == [] and cloak.cloak_seen


def test_mule_goes_to_the_base_short_of_workers_and_not_on_a_poor_field() -> None:
    mule = AutoMule(SETTINGS.auto_mule, TERRAN)
    full = orbital(100, energy=50.0, assigned_harvesters=16)  # saturated; fields 901 1800
    short = orbital(101, energy=0.0, pos=(100.0, 50.0), assigned_harvesters=6)
    fields = {901: (56.0, 50.0), 910: (106.0, 50.0), 911: (106.0, 52.0)}
    s = snapshot(
        [full, short],
        mineral_fields=fields,
        mineral_left={901: 1800, 910: 900, 911: 350},
        time=100.0,
    )
    assert mule.field(s) == 910  # the base below its ideal, its richest field (911 < 400)
    poor = snapshot([full], mineral_fields={901: (56.0, 50.0)}, mineral_left={901: 399}, time=100.0)
    assert mule.field(poor) is None and mule.find_triggers(poor) == []


def test_mule_remind_and_done() -> None:
    mule = AutoMule(SETTINGS.auto_mule, TERRAN)
    s = mule_snap(orbital(energy=50.0))
    assert (
        mule.remind(s) == "mule_ready"
        and mule.remind(mule_snap(orbital(energy=50.0), loop=110)) is None
    )
    assert not mule.done(s.own[100], done_lease("auto_mule", 100, step=10), s)  # sent this step
    assert mule.done(s.own[100], done_lease("auto_mule", 100, step=9), s)
    assert MSG.reminder("mule_ready") == MSG.energy_line("ORBITALCOMMAND")  # the same words


# ---------------------------------------------------------------- auto_scan


def scan_pair(
    hurt: UnitView,
    *,
    life_after: float,
    enemies: tuple[UnitView, ...] = (),
    others: tuple[UnitView, ...] = (),
    loop: int = 200,
    **kw: Any,
) -> tuple[Snapshot, Snapshot]:
    """Two steps: `hurt` at full life, then at life_after (a fraction)."""
    first = snapshot([orbital(), hurt, *others], enemies, loop=loop, **kw)
    after = replace(hurt, health_percentage=life_after)
    second = snapshot([orbital(), after, *others], enemies, loop=loop + 2, **kw)
    return first, second


def scans_at(scan: AutoScan, *snaps: Snapshot) -> list[Point]:
    """Where it scans, stepping through the snapshots (each scan goes down at once)."""
    points = []
    for s in snaps:
        for ask in scan.find_triggers(s):
            lease = Lease(ask.tag, "auto_scan", 35, s.loop, 11, OrderSnapshot(None), "keep")
            command = scan.step(s.own[ask.tag], lease, s)
            assert command is not None and command.ability_id == SCAN
            assert command.target_point is not None
            points.append(command.target_point)
    return points


def test_scan_on_a_cloaked_enemy_hitting_us() -> None:
    scan = AutoScan(SETTINGS.auto_scan, TERRAN)
    dt = unit(800, "DARKTEMPLAR", pos=(52.0, 60.0), cloaked=True, ground_range=0.1)
    scv = unit(1, "SCV", pos=(52.0, 59.0), health_max=45.0)
    assert scans_at(scan, *scan_pair(scv, life_after=0.6, enemies=(dt,))) == [(52.0, 60.0)]
    assert scan.why["cloaked"] == 1 and scan.scans == 1


def test_scan_on_unseen_fire_but_not_on_fire_we_can_see() -> None:
    hurt = marine(1, (70.0, 70.0))
    # nothing in sight: scan on the hurt units' middle
    assert scans_at(AutoScan(SETTINGS.auto_scan, TERRAN), *scan_pair(hurt, life_after=0.4)) == [
        (70.0, 70.0)
    ]
    # too little (20 needed): no scan
    assert scans_at(AutoScan(SETTINGS.auto_scan, TERRAN), *scan_pair(hurt, life_after=0.7)) == []
    # a roach in sight, in range: explained
    roach = unit(800, "ROACH", pos=(74.0, 70.0), ground_range=4.0, radius=0.625)
    assert (
        scans_at(
            AutoScan(SETTINGS.auto_scan, TERRAN), *scan_pair(hurt, life_after=0.4, enemies=(roach,))
        )
        == []
    )
    # the same roach out of our vision (high ground): it does not explain the hit
    unseen = scan_pair(hurt, life_after=0.4, enemies=(roach,), enemy_unseen=(800,))
    assert scans_at(AutoScan(SETTINGS.auto_scan, TERRAN), *unseen) == [(70.0, 70.0)]
    # a baneling seen last step, gone now: explained
    gone = scan_pair(hurt, life_after=0.4, enemy_prev={801: (71.0, 70.0)})
    assert scans_at(AutoScan(SETTINGS.auto_scan, TERRAN), *gone) == []


def test_no_scan_with_a_detector_near_a_flying_unit_hurt_or_no_energy() -> None:
    hurt = marine(1, (70.0, 70.0))
    turret = unit(5, "MISSILETURRET", pos=(75.0, 70.0), is_structure=True)
    assert (
        scans_at(
            AutoScan(SETTINGS.auto_scan, TERRAN), *scan_pair(hurt, life_after=0.4, others=(turret,))
        )
        == []
    )
    medivac = unit(2, "MEDIVAC", pos=(70.0, 70.0), is_flying=True, health_max=150.0)
    assert scans_at(AutoScan(SETTINGS.auto_scan, TERRAN), *scan_pair(medivac, life_after=0.5)) == []
    poor = AutoScan(SETTINGS.auto_scan, TERRAN)
    first, second = scan_pair(hurt, life_after=0.4)
    second = replace(second, own={**second.own, 100: orbital(energy=49.0)})
    assert scans_at(poor, first, second) == []


def test_a_scan_covers_its_spot_and_scans_are_spaced() -> None:
    scan = AutoScan(SETTINGS.auto_scan, TERRAN)
    hurt = marine(1, (70.0, 70.0))
    assert scans_at(scan, *scan_pair(hurt, life_after=0.4, loop=200)) == [(70.0, 70.0)]
    gap = seconds_to_loops(SETTINGS.auto_scan.min_gap_s)
    far = marine(2, (100.0, 70.0))
    assert scans_at(scan, *scan_pair(far, life_after=0.4, loop=204)) == []  # within min_gap_s
    later = 202 + gap
    # past the gap: the first spot is still shown (scan_lasts_s), a far one is not
    assert scans_at(scan, *scan_pair(replace(hurt, tag=3), life_after=0.4, loop=later)) == []
    assert scans_at(scan, *scan_pair(far, life_after=0.4, loop=later + 10)) == [(100.0, 70.0)]


# ---------------------------------------------------------------- auto_stim


def stim_snap(
    *own: UnitView, enemies: tuple[UnitView, ...] = (), stim: bool = True, loop: int = 100
) -> Snapshot:
    return snapshot(own, enemies, loop=loop, upgrades=("STIMPACK",) if stim else ())


def lings(*positions: Point) -> tuple[UnitView, ...]:
    return tuple(
        unit(700 + i, "ZERGLING", pos=p, ground_range=0.1, radius=0.375)
        for i, p in enumerate(positions)
    )


def bio(n: int = 3, x: float = 50.0, **kw: Any) -> list[UnitView]:
    return [marine(i, (x, 50.0 + i), **kw) for i in range(1, n + 1)]


def test_a_group_in_a_fight_stims_together() -> None:
    stim = AutoStim(SETTINGS.auto_stim, TERRAN)
    near = lings((56.0, 51.0))  # within 5 + 1.5 of marine 1 (edge to edge)
    s = stim_snap(*bio(3), enemies=near)
    asks = stim.find_triggers(s)
    assert sorted(a.tag for a in asks) == [1, 2, 3]
    assert all(a.cast and a.macro and a.restore == "keep" for a in asks)
    lease = Lease(1, "auto_stim", 47, 100, 11, OrderSnapshot(None), "keep")
    assert stim.step(s.own[1], lease, s) == Command(STIM_MARINE)
    assert stim.find_triggers(stim_snap(*bio(3), enemies=near, loop=102)) != []  # 2 and 3 not yet
    assert 1 not in {a.tag for a in stim.find_triggers(stim_snap(*bio(3), enemies=near, loop=102))}
    # no Stimpack yet, too few, or no enemy near: nobody
    assert (
        AutoStim(SETTINGS.auto_stim, TERRAN).find_triggers(
            stim_snap(*bio(3), enemies=near, stim=False)
        )
        == []
    )
    assert (
        AutoStim(SETTINGS.auto_stim, TERRAN).find_triggers(stim_snap(*bio(2), enemies=near)) == []
    )
    far = lings((70.0, 51.0))
    assert AutoStim(SETTINGS.auto_stim, TERRAN).find_triggers(stim_snap(*bio(3), enemies=far)) == []


def test_stim_needs_life_or_a_medivac_and_no_buff() -> None:
    near = lings((56.0, 51.0))
    hurt = marine(4, (50.0, 54.0), hp=0.7)  # 31.5 < 35
    buffed = marine(5, (50.0, 55.0), buffs=frozenset({"STIMPACK"}))
    s = stim_snap(*bio(3), hurt, buffed, enemies=near)
    assert sorted(a.tag for a in AutoStim(SETTINGS.auto_stim, TERRAN).find_triggers(s)) == [1, 2, 3]
    medivac = unit(9, "MEDIVAC", pos=(50.0, 56.0), is_flying=True)
    s = stim_snap(*bio(3), hurt, buffed, medivac, enemies=near)
    assert sorted(a.tag for a in AutoStim(SETTINGS.auto_stim, TERRAN).find_triggers(s)) == [
        1,
        2,
        3,
        4,
    ]
    # a marauder: its own ability and buff, and it does not count a flying enemy
    marauder = unit(
        6, "MARAUDER", pos=(50.0, 50.0), ground_range=6.0, health_max=125.0, radius=0.5625
    )
    group = [marauder, marine(7, (50.0, 52.0), hp=0.5), marine(8, (50.0, 53.0), hp=0.5)]
    muta = (unit(710, "MUTALISK", pos=(57.0, 50.0), is_flying=True, ground_range=3.0),)
    assert AutoStim(SETTINGS.auto_stim, TERRAN).find_triggers(stim_snap(*group, enemies=muta)) == []
    roach = (unit(711, "ROACH", pos=(57.0, 50.0), ground_range=4.0, radius=0.625),)
    stim = AutoStim(SETTINGS.auto_stim, TERRAN)
    s = stim_snap(*group, enemies=roach)
    assert [a.tag for a in stim.find_triggers(s)] == [6]  # the marines are below 35
    lease = Lease(6, "auto_stim", 47, 100, 11, OrderSnapshot(None), "keep")
    assert stim.step(s.own[6], lease, s) == Command(STIM_MARAUDER)


def test_no_stim_in_a_losing_fight() -> None:
    stim = AutoStim(SETTINGS.auto_stim, TERRAN)
    near = lings((56.0, 51.0))
    stim.fight_odds = lambda snap: {700: SimpleNamespace(state="losing")}
    assert stim.find_triggers(stim_snap(*bio(3), enemies=near)) == [] and stim.held == 1
    stim.fight_odds = lambda snap: {700: SimpleNamespace(state="between")}
    assert len(stim.find_triggers(stim_snap(*bio(3), enemies=near, loop=104))) == 3
    assert stim.remind(stim_snap(*bio(3), enemies=near, loop=106)) == "stim_now"


def test_stim_through_the_pipeline_and_its_switch() -> None:
    game = Game()
    game.upgrades = {"STIMPACK"}
    a_move = order(ATTACK_ATTACK, (80.0, 50.0))
    game.add(*[replace(m, orders=(a_move,)) for m in bio(4)])
    game.add_enemy(*lings((56.0, 51.0), (56.5, 52.0)))
    _, sent = game.tick()
    stims = sorted(t for t, c in sent if c.ability_id == STIM_MARINE)
    assert stims == [1, 2, 3, 4]  # one step, all of them
    assert all(game.own[t].orders == (a_move,) for t in stims)  # their attack goes on
    game.tick()
    leases = game.copilot.manager.leases
    assert "auto_stim" not in {lease.behavior for lease in leases.values()}  # done next step
    # no cooldown left behind (deviation 180): kite takes them the very next step
    assert {leases[t].behavior for t in stims if t in leases} == {"kite"}
    off = Game()
    off.upgrades = {"STIMPACK"}
    off.add(*bio(4))
    off.add_enemy(*lings((56.0, 51.0)))
    off.chat = ["!stim off"]
    _, sent = off.tick()
    assert not [c for _, c in sent if c.ability_id == STIM_MARINE]


# ---------------------------------------------------------------- the cast lease


def make() -> tuple[LeaseManager, CommandLedger, FakeSink, list[dict[str, Any]]]:
    events: list[dict[str, Any]] = []
    manager = LeaseManager(
        CFG.lease, step_loops=2, on_event=lambda kind, **f: events.append({"kind": kind, **f})
    )
    sink = FakeSink()
    return manager, CommandLedger(sink, manager.is_leased, 8), sink, events


def cast_req(tag: int, priority: int = 47) -> LeaseRequest:
    return LeaseRequest(tag, "auto_stim", priority, 11, "keep", macro=True, cast=True)


def kite_req(tag: int) -> LeaseRequest:
    return LeaseRequest(tag, "kite", 45, 260, "prior", share=False)


class Done:
    def __init__(self, *ids: str) -> None:
        self.ids = set(ids)

    def done(self, unit: UnitView, lease: Lease, snap: Snapshot) -> bool:
        return lease.behavior in self.ids


def test_a_cast_rides_on_a_lease_and_gives_it_back() -> None:
    m, ledger, sink, events = make()
    a_move = order(ATTACK_ATTACK, (80.0, 50.0))
    s = snapshot([marine(1, orders=(a_move,))])
    assert m.try_acquire(kite_req(1), s, FakeSwitches()).accepted
    kite = m.leases[1]
    assert m.try_acquire(cast_req(1), s, FakeSwitches()).accepted
    assert m.leases[1].behavior == "auto_stim" and m.leases[1].prior == kite.prior
    assert not [e for e in events if e.get("event") == "release"]  # kite's was put aside
    later = snapshot([marine(1, orders=(a_move,))], loop=102, step=11)
    ended = m.tick(later, {"auto_stim": Done("auto_stim"), "kite": Done()}, FakeSwitches(), ledger)
    assert [e.reason for e in ended] == [EndReason.DONE] and m.leases[1] is kite
    assert sink.sent == []  # no restore: kite's lease restores when it ends
    assert m.state(1, 104) is TagState.LEASED
    assert [e["behavior"] for e in events if e.get("event") == "given_back"] == ["kite"]


def test_casts_are_in_no_cap_and_leave_no_cooldown() -> None:
    m, ledger, _, _ = make()
    units = bio(12)
    s = snapshot(units)
    cap = CFG.lease.macro_max_concurrent
    held = [LeaseRequest(50 + i, "idle_worker", 20, 50, "keep", macro=True) for i in range(cap)]
    s = snapshot([*units, *(unit(50 + i, "SCV") for i in range(cap + 1))])
    assert all(m.try_acquire(r, s, FakeSwitches()).accepted for r in held)  # the macro cap
    extra = LeaseRequest(50 + cap, "idle_worker", 20, 50, "keep", macro=True)
    assert not m.try_acquire(extra, s, FakeSwitches()).accepted
    assert all(m.try_acquire(cast_req(u.tag), s, FakeSwitches()).accepted for u in units)
    later = replace(s, loop=102, step=11)
    m.tick(later, {"auto_stim": Done("auto_stim"), "idle_worker": Done()}, FakeSwitches(), ledger)
    assert all(m.state(u.tag, 104) is TagState.FREE for u in units)
    assert m.try_acquire(cast_req(1), later, FakeSwitches()).accepted
    assert not m.try_acquire(
        replace(cast_req(1), behavior="auto_siege"), later, FakeSwitches()
    ).accepted


def test_a_cast_and_the_lease_below_end_together() -> None:
    for how in ("human", "kill_switch", "preempted"):
        m, ledger, _, _ = make()
        s = snapshot([marine(1)])
        m.try_acquire(kite_req(1), s, FakeSwitches())
        m.try_acquire(cast_req(1), s, FakeSwitches())
        if how == "human":
            ended = m.human_override([1], s)
            assert [e.lease.behavior for e in ended] == ["auto_stim", "kite"]
        elif how == "kill_switch":
            behaviors = {"auto_stim": Done(), "kite": Done()}
            ended = m.tick(s, behaviors, FakeSwitches(master=False), ledger)  # G2: none survives
            assert sorted(e.lease.behavior for e in ended) == ["auto_stim", "kite"]
        else:
            dodge = LeaseRequest(1, "effect_dodge", 100, 20, "prior", emergency=True)
            assert m.try_acquire(dodge, s, FakeSwitches()).accepted
            later = replace(s, loop=130, step=20)
            m.tick(later, {"effect_dodge": Done("effect_dodge")}, FakeSwitches(), ledger)
        assert not m.leases, how


# ---------------------------------------------------------------- auto_siege


def tank(tag: int = 1, pos: Point = (50.0, 50.0), type_name: str = TANK, **kw: Any) -> UnitView:
    values: dict[str, Any] = {"radius": 0.875, "ground_range": 7.0, "health_max": 175.0, **kw}
    return unit(tag, type_name, pos=pos, **values)


def roach(x: float, y: float = 50.0, tag: int = 800) -> UnitView:
    return unit(tag, "ROACH", pos=(x, y), ground_range=4.0, radius=0.625)


def plan(siege: AutoSiege, s: Snapshot) -> dict[int, Command]:
    """Its commands this step, stepped (as the leases would)."""
    out = {}
    for ask in siege.find_triggers(s):
        lease = Lease(ask.tag, "auto_siege", 38, s.loop, 11, OrderSnapshot(None), "keep")
        command = siege.step(s.own[ask.tag], lease, s)
        if command is not None:
            out[ask.tag] = command
    return out


def test_a_tank_sieges_as_enemies_come_into_reach() -> None:
    a_move = order(ATTACK_ATTACK, (90.0, 50.0))
    reach = SETTINGS.auto_siege.siege_range + SETTINGS.auto_siege.approach_margin
    edge = 0.875 + 0.625
    assert (
        plan(
            AutoSiege(SETTINGS.auto_siege, TERRAN),
            snapshot([tank(orders=(a_move,))], [roach(50.0 + reach + edge + 0.5)]),
        )
        == {}
    )
    assert plan(
        AutoSiege(SETTINGS.auto_siege, TERRAN),
        snapshot([tank(orders=(a_move,))], [roach(50.0 + reach + edge - 0.5)]),
    ) == {1: Command(SIEGE)}
    assert plan(AutoSiege(SETTINGS.auto_siege, TERRAN), snapshot([tank()], [roach(62.0)])) == {
        1: Command(SIEGE)
    }  # idle
    moving = tank(orders=(order(MOVE_MOVE, (90.0, 50.0)),))
    assert (
        plan(AutoSiege(SETTINGS.auto_siege, TERRAN), snapshot([moving], [roach(62.0)])) == {}
    )  # you place it
    assert (
        plan(AutoSiege(SETTINGS.auto_siege, TERRAN), snapshot([tank()], [roach(54.0)])) == {}
    )  # at its side
    flier = unit(801, "MUTALISK", pos=(60.0, 50.0), is_flying=True, ground_range=3.0)
    assert plan(AutoSiege(SETTINGS.auto_siege, TERRAN), snapshot([tank()], [flier])) == {}


def test_a_tank_the_copilot_sieged_unsieges_when_quiet_and_goes_on() -> None:
    siege = AutoSiege(SETTINGS.auto_siege, TERRAN)
    a_move = order(ATTACK_ATTACK, (90.0, 50.0))
    assert plan(siege, snapshot([tank(orders=(a_move,))], [roach(62.0)], loop=100)) == {
        1: Command(SIEGE)
    }
    sieging = tank(orders=(a_move,))  # the order shows a step later: no second siege
    assert plan(siege, snapshot([sieging], [roach(62.0)], loop=102)) == {}
    sieged = tank(type_name=SIEGED, ground_range=13.0)
    assert plan(siege, snapshot([sieged], [roach(62.0)], loop=200)) == {}  # enemy in reach
    quiet = seconds_to_loops(SETTINGS.auto_siege.quiet_s)
    assert plan(siege, snapshot([sieged], loop=200 + quiet - 2)) == {}
    assert plan(siege, snapshot([sieged], loop=200 + quiet)) == {1: Command(UNSIEGE)}
    unsieging = tank(type_name=SIEGED, ground_range=13.0, orders=(order(UNSIEGE),))
    assert plan(siege, snapshot([unsieging], loop=200 + quiet + 40)) == {}
    mobile = tank()
    assert plan(siege, snapshot([mobile], loop=200 + quiet + 80)) == {
        1: Command(ATTACK_ATTACK, target_point=(90.0, 50.0))
    }
    assert siege.stats == {"sieges": 1, "unsieges": 1, "your_moves": 0, "resumed": 1}
    yours = AutoSiege(SETTINGS.auto_siege, TERRAN)  # one you sieged stays sieged
    assert plan(yours, snapshot([sieged], loop=200 + quiet)) == {}


def test_your_move_unsieges_a_sieged_tank_and_it_goes_there() -> None:
    siege = AutoSiege(SETTINGS.auto_siege, TERRAN)
    sieged = tank(type_name=SIEGED, ground_range=13.0)
    assert plan(siege, snapshot([sieged], [roach(62.0)], loop=100)) == {}  # yours: it stays
    move = observed(101, MOVE_MOVE, [1], point=(30.0, 50.0))
    siege.note_human_command(1, move, 101)
    asks = siege.find_triggers(snapshot([sieged], [roach(62.0)], loop=102))
    assert [a.min_human_quiet_loops for a in asks] == [0]  # your command, carried out
    s = snapshot([sieged], [roach(62.0)], loop=102)
    assert siege.step(
        sieged, Lease(1, "auto_siege", 38, 102, 11, OrderSnapshot(None), "keep"), s
    ) == Command(UNSIEGE)
    assert plan(siege, snapshot([tank()], [roach(62.0)], loop=160)) == {
        1: Command(MOVE_MOVE, target_point=(30.0, 50.0))
    }
    assert siege.stats["your_moves"] == 1 and not siege.moves
    # you unsieged it yourself: not sieged again for a while
    siege.note_human_command(1, observed(170, UNSIEGE, [1]), 170)
    assert plan(siege, snapshot([tank()], [roach(62.0)], loop=172)) == {}
    after = 170 + seconds_to_loops(SETTINGS.auto_siege.after_your_unsiege_s)
    assert plan(siege, snapshot([tank()], [roach(62.0)], loop=after)) == {1: Command(SIEGE)}
    assert siege.remind(snapshot([tank()], [roach(62.0)], loop=after + 100)) == "siege_now"


# ---------------------------------------------------------------- a stim is not a hit


def test_a_stim_is_not_unseen_fire_nor_a_reason_to_scan() -> None:
    """scenario terran_stim, 2026-11-26: the 10 life a stim costs, with the roaches beyond
    their range + 2, read as unseen fire, and unseen_fire pulled the stimmed marines back."""
    from copilot.micro.behaviors.unseen_fire import UnseenFire

    for stimmed, fires in ((True, 0), (False, 1)):
        fire = UnseenFire(CFG.behaviors.unseen_fire)
        scan = AutoScan(SETTINGS.auto_scan, TERRAN)
        before = [orbital(), *(marine(i, (70.0, 70.0 + i)) for i in (1, 2, 3))]
        buffs = frozenset({"STIMPACK"}) if stimmed else frozenset()
        after = [
            orbital(),
            *(marine(i, (70.0, 70.0 + i), hp=35 / 45, buffs=buffs) for i in (1, 2, 3)),
        ]
        for s in (snapshot(before, loop=200), snapshot(after, loop=202)):
            fire.observe(s)
            asks = scan.find_triggers(s)
        assert fire.stats["fires"] == fires * 3
        assert len(asks) == fires  # 30 lost together: a scan, unless it was the stim


def test_a_burrowed_enemy_counts_as_hidden() -> None:
    """A burrowed widow mine reads CloakState NotCloaked (scenario terran_scan, 2026-11-26):
    `is_burrowed` makes it hidden for auto_scan (scan on it, it explains no hit) and auto_mule
    (burrow tech: keep a scan)."""
    mine = unit(800, "WIDOWMINEBURROWED", pos=(72.0, 70.0), is_burrowed=True, ground_range=5.0)
    scan = AutoScan(SETTINGS.auto_scan, TERRAN)
    assert scans_at(scan, *scan_pair(marine(1, (70.0, 70.0)), life_after=0.4, enemies=(mine,))) == [
        (72.0, 70.0)
    ]
    roach = unit(801, "ROACHBURROWED", pos=(90.0, 90.0), is_burrowed=True)
    keeps = AutoMule(SETTINGS.auto_mule, TERRAN)
    assert keeps.find_triggers(mule_snap(orbital(energy=50.0), enemies=(roach,))) == []
