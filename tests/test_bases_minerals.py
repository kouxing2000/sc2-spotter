"""Bases running dry (Steven, 2026-11-24: "主矿矿快干了, 就把农民拖到副矿, 不用补过多的农民" and
"考虑到每个矿的资源情况, 需要一些农民调度"; deviations 98 and 99): what each base has left, the
expand line, a drying base's extra moving on, workers sent ahead to a townhall being built, no
workers trained for a base running dry, and the post-game numbers. No SC2: snapshots and the
fake game."""

from __future__ import annotations

import asyncio
import math
from dataclasses import replace

import fakes
import pytest
from fakes import (
    FIELDS,
    MAIN,
    MAIN_FIELDS,
    NATURAL,
    NATURAL_FIELDS,
    Game,
    config,
    expand,
    hall,
    left,
    observed,
    snapshot,
    unit,
)
from fakes import bases_coach as coach
from sc2.ids.ability_id import AbilityId

from copilot.coach.rules import Coach
from copilot.lease.models import Lease, LeaseRequest
from copilot.macro.auto_worker import AutoWorker
from copilot.macro.bases import BaseMinerals, base_fields, minerals_left
from copilot.macro.idle_worker import IdleWorker
from copilot.races import get_race
from copilot.snapshot import OrderView, Snapshot, UnitView
from copilot.telemetry.bases import base_sample, bases_summary, format_bases
from copilot.telemetry.summary import format_summary

CFG = config()
TERRAN = get_race("terran")
GATHER = AbilityId.HARVEST_GATHER_SCV.value
MOVE = AbilityId.MOVE_MOVE.value
CC_LOOPS = 1590  # a command center's build time in loops (71 s at faster)
# the walk x pre_transfer_path, without asking the game each worker's path (deviation 363)
ASK_OFF = CFG.macro.idle_worker.model_copy(update={"pre_transfer_ask_path": False})


def lease(tag: int) -> Lease:
    return fakes.lease("idle_worker", tag, priority=20, max_loops=22, restore="keep")


def miners(fields: dict[int, tuple[float, float]], first: int, n: int, x: float) -> list[UnitView]:
    tags = sorted(fields)
    return [
        unit(
            first + i,
            "SCV",
            pos=(x, 30.0 + i * 0.1),
            orders=(OrderView(GATHER, target_tag=tags[i % len(tags)]),),
        )
        for i in range(n)
    ]


def snap(own: list[UnitView], loop: int = 200, contents: dict[int, int] | None = None) -> Snapshot:
    return snapshot(
        own,
        loop=loop,
        mineral_fields=FIELDS,
        mineral_left=left(1500) if contents is None else contents,
    )


def shared(
    worker: IdleWorker | AutoWorker,
    per_worker: int = 250,
    lookahead_s: float = 0.0,
    moves: bool = False,
) -> BaseMinerals:
    worker.bases = BaseMinerals(TERRAN.townhalls, per_worker, lookahead_s, lookahead_moves=moves)
    return worker.bases


# ---------------------------------------------------------------- minerals left and need


def test_each_base_has_its_fields_and_what_they_have_left() -> None:
    own = [hall(MAIN, (30.0, 30.0), 16), hall(NATURAL, (60.0, 60.0), progress=0.4)]
    s = snap(own, contents=left(300))
    fields = base_fields(s, TERRAN.townhalls)
    assert sorted(fields[MAIN]) == sorted(MAIN_FIELDS)
    assert sorted(fields[NATURAL]) == sorted(NATURAL_FIELDS)  # one being built has its own
    assert minerals_left(s, fields[MAIN]) == 2400
    assert minerals_left(s, []) is None
    unseen = snapshot(own, mineral_fields=FIELDS, mineral_left={900: 300})
    assert minerals_left(unseen, fields[MAIN]) is None  # a field out of sight: no number
    bases = BaseMinerals(TERRAN.townhalls, 250)
    main, natural = own
    assert bases.need(s, main) == 10  # 2400 left: one worker per 250, not SC2's 16
    assert bases.need(snap(own), main) == 16  # 12000 left: SC2's ideal
    assert bases.need(unseen, main) == 16  # unknown: SC2's ideal
    assert BaseMinerals(TERRAN.townhalls, 0).need(s, main) == 16  # 0: off
    assert bases.future_ideal(s, natural) == 16  # 8 fields, 12000 left
    # an in-base command center by the main's fields takes none of them
    in_base = [hall(MAIN, (30.0, 30.0), 16), hall(NATURAL, (34.0, 30.0), progress=0.4)]
    assert base_fields(snap(in_base), TERRAN.townhalls)[NATURAL] == []


def test_auto_worker_trains_none_for_a_base_running_dry() -> None:
    """SC2 says 16 for a base however little its fields have left: the target counts the
    need (2400 left: 10), so 12 SCVs are enough there."""
    own = [hall(MAIN, (30.0, 30.0), 12), *miners(MAIN_FIELDS, 1, 12, 28.0)]
    plain = AutoWorker(CFG.macro.auto_worker, TERRAN)
    shared(plain, 0)
    dry = AutoWorker(CFG.macro.auto_worker, TERRAN)
    shared(dry)
    s = snapshot(
        own,
        loop=200,
        minerals=200,
        supply=(12, 23),
        mineral_fields=FIELDS,
        mineral_left=left(300),
    )
    assert plain.target(s) == 16 and dry.target(s) == 10
    for w in (plain, dry):
        w.find_triggers(s)
    later = snapshot(
        own, loop=230, minerals=200, supply=(12, 23), mineral_fields=FIELDS, mineral_left=left(300)
    )
    assert len(plain.find_triggers(later)) == 1  # 4 short of 16
    assert dry.find_triggers(later) == []  # 12 >= 10: nothing to train
    full = snapshot(
        own, loop=260, minerals=200, supply=(12, 23), mineral_fields=FIELDS, mineral_left=left(1500)
    )
    assert dry.target(full) == 16


def test_mined_out_bases_count_no_workers_and_never_fall_back_to_16() -> None:
    """The per_base fallback (16 a townhall) is for a game that reports nothing (tests).
    A mined-out base counts 0 whether SC2 still says 16 (fields with nothing left) or 0
    (fields gone): no workers trained for it (Zerg session, its deviation 131)."""
    worker = AutoWorker(CFG.macro.auto_worker, TERRAN)
    shared(worker)
    own = [hall(MAIN, (30.0, 30.0), 12), *miners(MAIN_FIELDS, 1, 12, 28.0)]

    def at(loop: int, contents: dict[int, int], fields: dict[int, tuple[float, float]]) -> Snapshot:
        return snapshot(
            own,
            loop=loop,
            minerals=200,
            supply=(12, 23),
            mineral_fields=fields,
            mineral_left=contents,
        )

    empty = at(200, left(0, 1500), FIELDS)  # SC2 still says 16, nothing left
    assert worker.bases.need(empty, own[0]) == 0
    assert worker.target(empty) == 0
    worker.find_triggers(empty)
    assert worker.find_triggers(at(230, left(0, 1500), FIELDS)) == []
    gone = [replace(own[0], ideal_harvesters=0), *own[1:]]  # SC2: 0, the fields are gone
    s = snapshot(gone, loop=260, mineral_fields=NATURAL_FIELDS, mineral_left=left(0, 1500))
    assert worker.target(s) == 0
    refinery = unit(500, "REFINERY", pos=(36.0, 30.0), is_structure=True, ideal_harvesters=3)
    with_gas = snapshot([*gone, refinery], loop=262, mineral_fields=NATURAL_FIELDS)
    assert worker.target(with_gas) == 3  # its gas still counts
    # a game that reports nothing at all (no ideal, no field known): 16 a townhall
    bare = snapshot([replace(own[0], ideal_harvesters=0)], loop=264)
    assert worker.target(bare) == 16


def test_a_drying_base_sends_its_extra_to_a_base_with_room() -> None:
    own = [
        hall(MAIN, (30.0, 30.0), 16),
        hall(NATURAL, (60.0, 60.0), 8),
        *miners(MAIN_FIELDS, 1, 16, 28.0),
        *miners(NATURAL_FIELDS, 300, 8, 62.0),
    ]
    plain = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(plain, 0)
    assert plain.find_triggers(snap(own, contents=left(250))) == []  # 16/16: SC2's full
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(worker)
    requests = worker.find_triggers(snap(own, contents=left(250)))  # 2000 left: needs 8
    assert len(requests) == 4  # balance_per_step
    assert all(f"base {MAIN} 16/16 (needs 8) to base {NATURAL}" in r.reason for r in requests)


# ---------------------------------------------------------------- pre-transfer


def ahead(progress: float, main_workers: int = 20) -> list[UnitView]:
    return [
        hall(MAIN, (30.0, 30.0), main_workers),
        hall(NATURAL, (60.0, 60.0), progress=progress),
        *miners(MAIN_FIELDS, 1, main_workers, 28.0),
    ]


def look(
    worker: IdleWorker, progress: float, loop: int, main_workers: int = 20
) -> list[LeaseRequest]:
    """Two looks a second apart, so the townhall's build rate is known (71 s)."""
    before = ahead(progress - 24 / CC_LOOPS, main_workers)
    worker.find_triggers(snap(before, loop=loop - 24))
    return worker.find_triggers(snap(ahead(progress, main_workers), loop=loop))


def test_the_extra_goes_ahead_as_the_new_base_is_about_to_finish() -> None:
    """20 SCVs on the main's 16: the 4 extra walk to the natural's fields when their walk
    (45 map units, 13.7 s) is as long as what is left of its command center."""
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(worker)
    assert worker.time_left_s(ahead(0.5)[1]) is None  # no rate yet
    assert look(worker, 0.5, 200) == []  # 35 s left: more than pre_transfer_s (30)
    assert round(worker.time_left_s(ahead(0.5)[1]) or 0) == 35
    assert look(worker, 0.75, 400) == []  # 17.7 s left: the walk is 13.7 s, not yet
    requests = look(worker, 0.85, 600)  # 10.6 s left
    assert len(requests) == 4
    assert all(f"pre-transfer: base {MAIN} to new base {NATURAL}" in r.reason for r in requests)
    s = snap(ahead(0.85), loop=600)
    commands = [worker.step(s.own[r.tag], lease(r.tag), s) for r in requests]
    assert all(c is not None and c.ability_id == MOVE for c in commands)
    assert all(c is not None and c.target_point in NATURAL_FIELDS.values() for c in commands)
    assert worker.report()["pre_transfer"] == 4
    assert worker.moved_to == {r.tag: NATURAL for r in requests}

    # they walk: the main is at its 16 now, nothing more goes
    sent = {r.tag for r in requests}
    walking = [
        unit(u.tag, "SCV", pos=(50.0, 50.0), orders=(OrderView(MOVE, (65.0, 56.0)),))
        if u.tag in sent
        else u
        for u in ahead(0.9)
    ]
    assert worker.find_triggers(snap(walking, loop=680)) == []
    # early: they wait there, not idle (no gather that would carry back to the main)
    waiting = [unit(u.tag, "SCV", pos=(64.0, 58.0)) if u.tag in sent else u for u in ahead(0.95)]
    assert worker.find_triggers(snap(waiting, loop=720)) == []
    assert worker.idle_workers(snap(waiting, loop=900)) == []
    # finished: each gets its gather there at once
    done = [hall(NATURAL, (60.0, 60.0), 0) if u.tag == NATURAL else u for u in waiting]
    s = snap(done, loop=760)
    arrived = worker.find_triggers(s)
    assert {r.tag for r in arrived} == sent
    for r in arrived:
        command = worker.step(s.own[r.tag], lease(r.tag), s)
        assert command is not None and command.ability_id == GATHER
        assert command.target_tag in NATURAL_FIELDS
    assert worker.report() == {
        "moved": 4,
        "balance": 0,
        "pre_transfer": 4,
        "line": "workers moved to another base: 4 (0 balancing, 4 ahead of a new base)",
    }


class Paths:
    """The game's side of the pathing query: each route's path is `ratio` x its straight line
    (0: no path). `asked`: the pairs it was asked about."""

    def __init__(self, ratio: float) -> None:
        self.ratio = ratio
        self.asked: list[tuple[tuple[float, float], tuple[float, float]]] = []
        self.client = self

    async def query_pathings(
        self, pairs: list[tuple[tuple[float, float], tuple[float, float]]]
    ) -> list[float]:
        self.asked += [(tuple(a), tuple(b)) for a, b in pairs]  # type: ignore[misc]
        return [self.ratio * math.dist(a, b) for a, b in pairs]


def answer(worker: IdleWorker, ratio: float) -> Paths:
    paths = Paths(ratio)
    asyncio.run(worker.bot_query(paths))  # type: ignore[arg-type]
    return paths


def test_each_worker_s_path_from_the_game_times_its_walk() -> None:
    """Deviation 363 (zerg_build since 2026-12-15: 8 drones from the natural to the third
    came 2-3 s early on a near-straight route and stood with no order, about 18
    drone-seconds a game). The first time a worker could go (17.7 s left), the game is asked
    how long its path is; then its walk is that path (here the straight line: 43.7 map units
    to 1.5 short of the field, 11.1 s), not the straight line x 1.2 (13.7 s). With 12.8 s
    left none go yet (x 1.2 sent all 4, to stand about 1.4 s idle); with 10.6 s left they
    go."""
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(worker)
    assert look(worker, 0.75, 400) == []  # 17.7 s left: each worker's path is asked
    assert len(worker._ask) == 20 and {new for _, new in worker._ask} == {NATURAL}
    paths = answer(worker, 1.0)
    assert len(paths.asked) == 20 and worker._ask == {}
    start, end = paths.asked[0]
    # from where it mines to 1.5 short of a field of the natural, towards the townhall
    assert start[0] == 28.0 and any(
        math.dist(end, f) == pytest.approx(1.5)
        and math.dist(f, (60.0, 60.0)) - math.dist(end, (60.0, 60.0)) == pytest.approx(1.5)
        for f in NATURAL_FIELDS.values()
    )
    assert all(
        p is not None and p[2] == pytest.approx(math.dist(p[0], p[1]))
        for p in worker._path.values()
    )
    assert answer(worker, 1.0).asked == []  # asked once while they stand where they were
    assert look(worker, 0.82, 600) == []  # 12.8 s left: the walk is 11.1 s
    requests = look(worker, 0.85, 660)  # 10.6 s left: they go
    assert len(requests) == 4
    assert all(r.reason.endswith("(11 s left, a 11 s walk)") for r in requests)
    # finished: the paths are forgotten with the townhall being built
    done = [hall(NATURAL, (60.0, 60.0), 0) if u.tag == NATURAL else u for u in ahead(0.85)]
    worker.find_triggers(snap(done, loop=700))
    assert worker._path == {} and worker._asked_at == {}


def test_a_path_around_a_cliff_goes_earlier_and_no_answer_keeps_the_1_2() -> None:
    """A path 1.7 x the straight line (down a ramp, 18.9 s): the 4 go with 17.7 s left (x
    1.2: only with 13.7 s left, 5 s late). A worker that has moved since: its path less how
    far it moved (a path is never shorter), and it is asked again. Not sent in the step its
    path is first asked, even when x 1.2 would; no answer by the next step (no bot_query),
    or no path in it (0): pre_transfer_path. Asking off (pre_transfer_ask_path false): never
    asked, as before."""
    around = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(around)
    assert look(around, 0.6, 300) == []  # 28.4 s left: within pre_transfer_s, asked
    answer(around, 1.7)
    assert len(look(around, 0.75, 400)) == 4  # 17.7 s left: the walk is 18.9 s
    one = next(u for u in ahead(0.75) if u.tag in {t for t, _ in around._path})
    path = around._path[(one.tag, NATURAL)]
    assert path is not None
    moved = replace(one, position=(one.position[0] + 3.0, one.position[1]))
    s = snap([moved], loop=410)
    spot = min(NATURAL_FIELDS.values(), key=lambda f: math.dist(f, moved.position))
    assert around.known_path(s, moved, spot, ahead(0.75)[1]) == (True, path)
    assert around.walk_s(moved, spot, path) == pytest.approx((path[2] - 3.0) / 3.94)
    assert list(around._ask) == [(one.tag, NATURAL)]  # asked again from where it is now
    waits = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(waits)
    assert look(waits, 0.82, 600) == []  # 12.8 s left: asked now, x 1.2 would send 4
    later = snap(ahead(0.82 + 24 / CC_LOOPS), loop=624)  # no answer came
    assert len(waits.find_triggers(later)) == 4 and set(waits._path.values()) == {None}
    none = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(none)
    assert look(none, 0.75, 400) == []
    answer(none, 0.0)
    assert set(none._path.values()) == {None}
    assert len(look(none, 0.82, 600)) == 4  # 12.8 s left: 13.7 s at 1.2
    off = IdleWorker(
        CFG.macro.idle_worker.model_copy(update={"pre_transfer_ask_path": False}), TERRAN
    )
    shared(off)
    assert len(look(off, 0.82, 600)) == 4
    assert answer(off, 1.0).asked == [] and off._path == {}


def test_a_far_worker_goes_before_a_near_one() -> None:
    worker = IdleWorker(ASK_OFF, TERRAN)  # the 1.2 (each worker's path: the tests above)
    shared(worker)
    near_tag, far_tag = 1, 2
    own = ahead(0.0, main_workers=16)
    own += [
        unit(near_tag + 500, "SCV", pos=(45.0, 45.0), orders=(OrderView(GATHER, target_tag=900),)),
        unit(far_tag + 500, "SCV", pos=(20.0, 20.0), orders=(OrderView(GATHER, target_tag=901),)),
    ]
    p = 0.80  # 14.2 s left: the far one walks 17.5 s, the main's 13.8 s, the near one 7.0 s
    for loop, progress in ((176, p - 24 / CC_LOOPS), (200, p)):
        building = hall(NATURAL, (60.0, 60.0), progress=progress)
        requests = worker.find_triggers(snap([own[0], building, *own[2:]], loop=loop))
    assert [r.tag for r in requests] == [far_tag + 500]


def test_your_order_or_a_stalled_build_lets_a_sent_worker_go() -> None:
    worker = IdleWorker(ASK_OFF, TERRAN)  # sent at once, as with the 1.2
    shared(worker)
    requests = look(worker, 0.85, 600)
    s = snap(ahead(0.85), loop=600)
    for r in requests:
        worker.step(s.own[r.tag], lease(r.tag), s)
    first, second, *_ = sorted(r.tag for r in requests)
    worker.note_human_command(first, observed(610, MOVE, [first], (40.0, 40.0)), 610)
    assert first not in worker._arriving and second in worker._arriving
    # the SCV building the command center was pulled off: no progress over a second
    stalled = [unit(u.tag, "SCV", pos=(64.0, 58.0)) if u.tag == second else u for u in ahead(0.9)]
    worker.find_triggers(snap(stalled, loop=700))
    worker.find_triggers(snap(stalled, loop=730))
    assert worker.time_left_s(stalled[1]) is None and second not in worker._arriving


def test_nothing_goes_ahead_without_extra_or_when_off() -> None:
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(worker)
    assert look(worker, 0.85, 600, main_workers=16) == []  # 16/16: nothing extra
    off = IdleWorker(CFG.macro.idle_worker.model_copy(update={"pre_transfer_s": 0.0}), TERRAN)
    shared(off)
    assert look(off, 0.85, 600) == []
    # a command center built in the main by its fields: it has none of its own
    inside = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(inside)
    own = [hall(MAIN, (30.0, 30.0), 20), *miners(MAIN_FIELDS, 1, 20, 28.0)]
    for loop, p in ((576, 0.85 - 24 / CC_LOOPS), (600, 0.85)):
        requests = inside.find_triggers(
            snap([*own, hall(NATURAL, (34.0, 36.0), progress=p)], loop=loop)
        )
    assert requests == []


# ---------------------------------------------------------------- the expand line


def said(c: Coach, own: list[UnitView], contents: dict[int, int], t: float) -> list[str]:
    s = snapshot(own, loop=int(t * 22.4), time=t, mineral_fields=FIELDS, mineral_left=contents)
    return [r.said for r in c.step(s, "auto", "auto") if r.rule == "expand_soon"]


def test_the_coach_says_expand_once_when_the_main_runs_low() -> None:
    c = coach()
    main = [hall(MAIN, (30.0, 30.0), 16)]
    assert said(c, main, left(1500), 1.0) == []  # 12000: the most it had
    assert said(c, main, left(700), 2.0) == []  # 5600: 47%
    lines = said(c, main, left(600), 3.0)  # 4800: 40%
    assert lines == [expand("expand_main", "B C")]
    assert c.make_line == "Expand: main 4800 minerals left [B C]"
    for i in range(40):  # once per base
        assert said(c, main, left(500), 4.0 + i) == []
    # a second base running low later is "分矿"
    two = [*main, hall(NATURAL, (60.0, 60.0), 16)]
    assert said(c, two, left(500, 1500), 50.0) == []
    assert said(c, two, left(500, 500), 51.0) == [expand("expand_other", "B C")]


def test_no_expand_line_while_you_are_expanding() -> None:
    c = coach()
    main = [hall(MAIN, (30.0, 30.0), 16)]
    assert said(c, main, left(1500), 1.0) == []
    building = [*main, hall(NATURAL, (60.0, 60.0), progress=0.3)]
    assert said(c, building, left(500), 2.0) == []  # a command center on the way
    finished = [*main, hall(NATURAL, (60.0, 60.0), 16)]
    assert said(c, finished, left(400), 80.0) == []  # the main stays told
    # a fixed amount instead of the share
    fixed = coach(low_share=0.0, low_minerals=5000)
    assert said(fixed, main, left(1500), 1.0) == []
    assert said(fixed, main, left(620), 2.0) == [expand("expand_main", "B C")]  # 4960


def test_each_race_says_its_townhall_hotkeys() -> None:
    for race, name, keys in (("protoss", "NEXUS", "B N"), ("zerg", "HATCHERY", "B H")):
        c = coach(race)
        assert c.expansion == name
        main = [hall(MAIN, (30.0, 30.0), 16, name=name)]
        assert said(c, main, left(1500), 1.0) == []
        assert said(c, main, left(500), 2.0) == [expand("expand_main", keys, race)]
    assert coach("terran").expansion == "COMMANDCENTER"


# ---------------------------------------------------------------- the post-game summary


def test_the_summary_has_the_minerals_left_and_the_workers_moved() -> None:
    own = [hall(MAIN, (30.0, 30.0), 16), hall(NATURAL, (60.0, 60.0), 4)]
    s = snapshot(own, loop=224, mineral_fields=FIELDS, mineral_left=left(500, 1400))
    sample = base_sample(s, TERRAN)
    assert [b[-1] for b in sample["bases"]] == [4000, 11200]
    first = snapshot(own, loop=0, mineral_fields=FIELDS, mineral_left=left(1500, 1500))
    out = bases_summary([{**base_sample(first, TERRAN), "t": 0.0}, {**sample, "t": 300.0}])
    assert [(b["minerals_left"], b["minerals_most"]) for b in out["bases"]] == [
        (4000, 12000),
        (11200, 12000),
    ]
    assert "  minerals left at the end: #1 4000 of 12000 (33%), #2 11200 of 12000 (93%)" in (
        format_bases(out)
    )

    off = {"mode": "off"}
    game = Game(config({"macro": {"auto_supply": off, "auto_repair": off, "auto_worker": off}}))
    game.add(
        hall(MAIN, (30.0, 30.0), 22),
        hall(NATURAL, (60.0, 60.0), 4),
        *miners(MAIN_FIELDS, 1, 22, 28.0),
        *miners(NATURAL_FIELDS, 300, 4, 62.0),
    )
    game.mineral_fields = FIELDS
    game.mineral_left = left(1500)
    for _ in range(3):
        game.tick()
    summary = game.copilot.summary()
    report = summary["reports"]["idle_worker"]
    assert report["moved"] == report["balance"] >= 4 and report["pre_transfer"] == 0
    assert "  idle_worker: workers moved to another base:" in format_summary(summary)
    assert summary["bases"]["bases"][0]["minerals_left"] == 12000


# ---------------------------------------------------------------- the look-ahead (deviation 162)

THIRD = 300
THIRD_FIELDS = {980 + i: (105.0, 26.0 + i) for i in range(8)}
ALL_FIELDS = {**FIELDS, **THIRD_FIELDS}


def contents(
    main: int, natural: int = 1500, third: int = 1500, small: int | None = None
) -> dict[int, int]:
    """Each base's fields; `small`: the main's last four fields have this instead."""
    out = {**left(main, natural), **{t: third for t in THIRD_FIELDS}}
    if small is not None:
        out.update({t: small for t in sorted(MAIN_FIELDS)[4:]})
    return out


def three(main_workers: int, natural_workers: int, third_workers: int) -> list[UnitView]:
    return [
        hall(MAIN, (30.0, 30.0), main_workers),
        hall(NATURAL, (60.0, 60.0), natural_workers),
        hall(THIRD, (100.0, 30.0), third_workers),
        *miners(MAIN_FIELDS, 1, main_workers, 28.0),
        *miners(NATURAL_FIELDS, 400, natural_workers, 62.0),
        *miners(THIRD_FIELDS, 600, third_workers, 102.0),
    ]


def test_a_field_that_will_run_out_counts_0() -> None:
    """Four of the main's fields have 200 left: two workers empty one in 112 s. With a
    look-ahead of 120 s the main counts as half a base (8) for training; 60 s is not far
    enough. What it can use now (balancing) stays 16 unless lookahead_moves."""
    main = hall(MAIN, (30.0, 30.0), 16)
    s = snapshot([main], mineral_fields=ALL_FIELDS, mineral_left=contents(1500, small=200))
    assert BaseMinerals(TERRAN.townhalls, 250, 0.0).need_ahead(s, main) == 16
    assert BaseMinerals(TERRAN.townhalls, 250, 60.0).need_ahead(s, main) == 16
    ahead = BaseMinerals(TERRAN.townhalls, 250, 120.0)
    assert ahead.ahead(s, main) == (4, 4 * 1500 - math.floor(4 * 1.79 * 120))
    assert ahead.need_ahead(s, main) == 8
    assert ahead.need(s, main) == 16  # its workers stay until the fields are done
    moves = BaseMinerals(TERRAN.townhalls, 250, 120.0, lookahead_moves=True)
    assert moves.need(s, main) == 8
    # what is left then is capped too: 4 fields with 300 now, 85 then: one worker
    s = snapshot([main], mineral_fields=ALL_FIELDS, mineral_left=contents(300, small=0))
    assert ahead.need_ahead(s, main) == 2
    # every field empty by then: none to train for it
    s = snapshot([main], mineral_fields=ALL_FIELDS, mineral_left=contents(150))
    assert ahead.need_ahead(s, main) == 0
    assert ahead.need(s, main) == 5  # now: 1200 / 250


def test_the_third_gets_only_what_the_drying_main_will_not_free() -> None:
    """The main's fields have 200 left each (empty within 120 s), the natural is full, the
    third is new: the target is the natural and the third (32), the 32 workers there are
    enough. The main's extra over what it can use now (7) moves to the third, 4 a step."""
    own = three(16, 16, 0)
    s = snapshot(
        own,
        loop=200,
        minerals=500,
        supply=(32, 60),
        mineral_fields=ALL_FIELDS,
        mineral_left=contents(200),
    )
    plain, ahead = (
        AutoWorker(CFG.macro.auto_worker, TERRAN),
        AutoWorker(CFG.macro.auto_worker, TERRAN),
    )
    shared(plain)
    shared(ahead, lookahead_s=120.0)
    assert plain.target(s) == 16 + 16 + 7  # now: the main needs 7 (1600 / 250)
    assert ahead.target(s) == 32
    later = snapshot(
        own,
        loop=230,
        minerals=500,
        supply=(32, 60),
        mineral_fields=ALL_FIELDS,
        mineral_left=contents(200),
    )
    for w in (plain, ahead):
        w.find_triggers(s)
    assert len(plain.find_triggers(later)) == 3  # trains for the third
    assert ahead.find_triggers(later) == []  # the main's workers will do
    worker = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(worker, lookahead_s=120.0)
    requests = worker.find_triggers(s)  # the need now: 1600 left, 7
    assert len(requests) == 4
    assert all(f"base {MAIN} 16/16 (needs 7) to base {THIRD}" in r.reason for r in requests)
    command = worker.step(s.own[requests[0].tag], lease(requests[0].tag), s)
    assert command is not None and command.target_tag in THIRD_FIELDS
    moving = IdleWorker(CFG.macro.idle_worker, TERRAN)
    shared(moving, lookahead_s=120.0, moves=True)  # lookahead_moves: by the need then
    requests = moving.find_triggers(s)
    assert all(f"base {MAIN} 16/16 (needs 0) to base {THIRD}" in r.reason for r in requests)


def test_three_fresh_bases_still_saturate() -> None:
    own = three(0, 0, 0)
    s = snapshot(own, loop=200, mineral_fields=ALL_FIELDS, mineral_left=contents(1500))
    for lookahead in (0.0, 120.0, 240.0, 360.0):
        w = AutoWorker(CFG.macro.auto_worker, TERRAN)
        shared(w, lookahead_s=lookahead)
        assert w.target(s) == 48
    # a base just taken (its fields not in sight yet): SC2's ideal
    unseen = snapshot(own, loop=200, mineral_fields=ALL_FIELDS)
    w = AutoWorker(CFG.macro.auto_worker, TERRAN)
    shared(w, lookahead_s=240.0)
    assert w.target(unseen) == 48
