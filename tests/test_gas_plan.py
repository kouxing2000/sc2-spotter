"""auto_gas's plan: how many workers on gas from how the gas is used (Steven,
2026-11-24: "根据现在剩余气的情况, 你来决定安排多少个农民. 哪怕我把他拖走了,
但是你发现气不够了, 你就把他拖进去", then "如果发现气矿总是不够用的, 就多拖;
如果发现气满了用不了了, 就少拖"; deviation 163). No SC2: the fake game, a hand-made
build and game data."""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise
from typing import Any

from fakes import GATHER_SCV as GATHER
from fakes import (
    ONLY_GAS,
    REFINERY,
    base_game,
    config,
    gas,
    gas_orders,
    observed,
    snapshot,
    unit,
    wanting,
    watching,
)
from fakes import build_step as step
from fakes import gas_coach as coach

from copilot.coach.build_tracker import BuildOrder, BuildStatus
from copilot.coach.facts import GameFacts
from copilot.config import deep_merge, seconds_to_loops
from copilot.macro.auto_gas import AutoGas
from copilot.snapshot import OrderView

# The plan's rules are in game time (watch_s, min_change_s...), and its tests run a minute or
# more of it: a step of 8 loops (0.36 s, game.game_step's most) is a quarter of the steps of
# the default 2, well inside the 1 s the timings below allow.
COARSE = deep_merge(ONLY_GAS, {"game": {"game_step": 8}})
CFG = config(COARSE)
GAS = CFG.macro.auto_gas
MINERAL_FIELDS = {900, 901, 950}


def nothing_to_watch(snap: object) -> tuple[bool, None]:
    return False, None


def auto_gas(game: Any) -> AutoGas:
    behavior = game.copilot.behaviors["auto_gas"]
    assert isinstance(behavior, AutoGas)
    return behavior


def to_minerals(game: Any) -> list[int]:
    sent = game.sink.sent
    return [t for t, c in sent if c.ability_id == GATHER and c.target_tag in MINERAL_FIELDS]


def run(game: Any, seconds: float) -> None:
    """Steps for `seconds` of game time. A step of 8 loops does not divide a second (22.4):
    the part of a step left over is carried to the next run (game.due_loop), so a run of
    one-second calls (spend, the flapping test) keeps to the clock."""
    due = getattr(game, "due_loop", float(game.loop))
    if abs(due - game.loop) > game.step_loops:  # stepped by game.tick() since: start afresh
        due = float(game.loop)
    due += seconds * 22.4
    while game.loop + game.step_loops / 2 <= due:
        game.tick()
    game.due_loop = due


def filled(what: str | None = None, cfg: object = CFG) -> Any:
    """Three on the refinery, watched (`what` waits on gas), no hint."""
    game = base_game(cfg)
    auto = auto_gas(game)
    auto.watch, auto.demand = watching(what), wanting(0)
    run(game, 2.0)
    assert len(gas_orders(game)) == 3
    return game


def targets(game: Any, seconds: float) -> list[tuple[float, int]]:
    """(game time, target) each time the refinery's target changes over `seconds`."""
    auto, out = auto_gas(game), []
    for _ in range(int(seconds * 22.4 / game.step_loops)):
        game.tick()
        now = auto.target.get(REFINERY)
        if now is not None and (not out or out[-1][1] != now):
            out.append((round(game.loop / 22.4, 1), now))
    return out


# ---------------------------------------------------------------- the coach's signal


def test_what_waits_on_gas() -> None:
    """The build's due step, affordable in minerals and not in gas, waits; so does an army
    unit a finished producer could make now (its required building there). Nothing that
    costs gas left to want: nothing to watch."""
    order = BuildOrder("t", "zerg", (step(0, "LAIR", supply=20),), army=(("ROACH", 1.0),))
    facts = GameFacts(costs={"LAIR": (150, 100), "ROACH": (75, 25)})
    c = coach("zerg", order, facts)
    hatch = unit(1, "HATCHERY", is_structure=True)
    s = snapshot([hatch], minerals=200, vespene=40, time=60.0, supply=(22, 30))
    c.status = BuildStatus(order.steps[0], True, True, 3.0, ())
    assert c.gas_wait(s) == (True, "Lair")
    s = snapshot([hatch], minerals=200, vespene=120, time=60.0, supply=(22, 30))
    assert c.gas_wait(s) == (True, None)  # the gas is there
    c.status = BuildStatus(order.steps[0], True, False, 0.0, ())  # not due yet
    larva = unit(2, "LARVA")
    s = snapshot([hatch, larva], minerals=200, vespene=10, time=60.0, supply=(22, 30))
    assert c.gas_wait(s) == (True, None)  # roaches need a roach warren
    warren = unit(3, "ROACHWARREN", is_structure=True)
    s = snapshot([hatch, larva, warren], minerals=200, vespene=10, time=60.0, supply=(22, 30))
    assert c.gas_wait(s) == (True, "Roach")
    s = snapshot([hatch, larva, warren], minerals=50, vespene=10, time=60.0, supply=(22, 30))
    assert c.gas_wait(s) == (True, None)  # short of minerals: not gas's fault
    assert c.tracker is not None
    c.tracker.done.add(0)
    c.army = {"ZERGLING": 1.0}
    assert c.gas_wait(s) == (False, None)  # nothing left that costs gas


def test_the_build_hint_is_its_gas_in_the_window() -> None:
    """Ling speed (100) at 0:30 is in a 75 s window at 0:00, the baneling nest (50) at 3:00
    only from 1:45; a step by supply when the supply pace gets there; nothing after the end."""
    order = BuildOrder(
        "t",
        "zerg",
        (
            step(0, "ZERGLINGMOVEMENTSPEED", time_s=30.0),
            step(1, "BANELINGNEST", time_s=180.0),
            step(2, "LAIR", supply=30),
        ),
    )
    costs = {"ZERGLINGMOVEMENTSPEED": (100, 100), "BANELINGNEST": (100, 50), "LAIR": (150, 100)}
    c = coach("zerg", order, GameFacts(costs=costs))
    assert c.tracker is not None
    soon = c.gas_soon(snapshot([], time=0.0, supply=(14, 22)), 75.0, 0.1)
    assert soon is not None and soon.items == ((30.0, 100, "Zerglingmovementspeed"),)
    c.tracker.done.add(0)
    later = c.gas_soon(snapshot([], time=100.0, supply=(14, 22)), 75.0, 0.1)
    assert later is not None and later.gas == 0  # the nest in 80 s, the Lair in 160 s
    s = snapshot([], time=110.0, supply=(24, 30))
    soon = c.gas_soon(s, 75.0, 0.1)
    assert soon is not None and [(w, g) for w, g, _ in soon.items] == [(60.0, 100), (70.0, 50)]
    c.tracker.done |= {1, 2}
    assert c.gas_soon(s, 75.0, 0.1) is None
    assert coach("zerg", None, GameFacts(costs=costs)).gas_soon(s, 75.0, 0.1) is None


def test_the_army_mix_counts_its_production_buildings() -> None:
    order = BuildOrder("t", "protoss", (step(0, "GATEWAY", supply=99),), army=(("STALKER", 1.0),))
    facts = GameFacts(costs={"STALKER": (125, 50), "GATEWAY": (150, 0)}, times={"STALKER": 27.0})
    c = coach("protoss", order, facts)
    gates = [
        unit(1, "GATEWAY", is_structure=True),
        unit(2, "GATEWAY", is_structure=True),
        unit(3, "GATEWAY", is_structure=True, build_progress=0.5),
    ]
    soon = c.gas_soon(snapshot(gates, time=60.0, supply=(30, 39)), 75.0, 0.1)
    assert soon is not None and soon.items == ()
    assert abs(soon.army_per_s - 2 * 50 / 27) < 1e-9


# ---------------------------------------------------------------- the plan


def test_gas_piling_up_takes_one_off_at_a_time_and_waiting_puts_one_back_at_a_time() -> None:
    """Steven: "如果发现气满了用不了了, 就少拖": the bank stays at bank_high or more, unspent,
    nothing waits, minerals are short: one worker less each min_change_s, down to 0, and
    auto_worker no longer counts those places.

    Then Steven: "如果发现气矿总是不够用的, 就多拖": after a pile-up took them all off, something
    waits on gas: one more each min_change_up_s (5 s; round 2, 2026-11-25: a Lair waited with
    an extractor empty at one a 15 s), back to 3; the first not within min_change_s of the
    last one taken off."""
    game = filled()
    auto = auto_gas(game)
    game.vespene, game.minerals = GAS.bank_high + 100, 50
    changes = targets(game, GAS.watch_s + 3 * GAS.min_change_s + 5.0)
    assert [n for _, n in changes] == [3, 2, 1, 0]
    assert changes[1][0] >= GAS.watch_s  # watched a whole window first
    assert all(b - a >= GAS.min_change_s - 1.0 for (a, _), (b, _) in pairwise(changes[1:]))
    assert len(to_minerals(game)) == 3
    snap = game.copilot.last_snapshot
    assert auto.slots(snap.own[REFINERY], snap) == 0
    auto.watch = watching("Stalker")
    game.vespene = 10
    changes = targets(game, 3 * GAS.min_change_s + 15.0)
    assert [n for _, n in changes] == [0, 1, 2, 3]
    ups = [a for a, _ in changes[1:]]
    assert all(b - a >= GAS.min_change_up_s - 1.0 for a, b in pairwise(ups))
    assert ups[-1] - ups[0] < 2 * GAS.min_change_s  # faster than one a min_change_s
    assert auto.gas_short and len(gas_orders(game)) == 6


def test_no_pile_up_when_spent_minerals_plenty_or_the_build_wants_it() -> None:
    game = filled()
    game.vespene, game.minerals = GAS.bank_high + 100, 900  # minerals plenty
    run(game, GAS.watch_s + 5.0)
    assert auto_gas(game).target == {REFINERY: 3}
    game = filled()
    game.minerals = 50
    for i in range(int(GAS.watch_s) + 5):  # the bank goes down: it is being spent
        game.vespene = 600 - 10 * i
        run(game, 1.0)
    assert auto_gas(game).target == {REFINERY: 3}
    game = filled()
    auto_gas(game).demand = wanting(400)  # the build's next 75 s want more than the bank
    game.vespene, game.minerals = GAS.bank_high + 100, 50
    run(game, GAS.watch_s + 5.0)
    assert auto_gas(game).target == {REFINERY: 3}


def test_a_worker_you_take_off_stays_off_while_gas_is_enough() -> None:
    """Nothing waits on gas: your take-off stays, past the 60 s hold too (nothing to watch:
    one comes back after it, test_auto_gas)."""
    game = filled()
    pulled = gas_orders(game)[0]
    game.human.append(observed(game.loop - 1, GATHER, (pulled,), target=900))
    game.own[pulled] = replace(game.own[pulled], orders=(OrderView(GATHER, target_tag=900),))
    run(game, GAS.human_hold_s + 10.0)
    assert len(gas_orders(game)) == 3  # nobody sent back
    assert auto_gas(game).target == {REFINERY: 2}


def test_gas_short_puts_your_worker_back_after_short_hold_s() -> None:
    """Steven: "哪怕我把他拖走了, 但是你发现气不够了, 你就把他拖进去"."""
    game = filled("Stalker")
    run(game, 12.0)  # watched long enough: short
    assert auto_gas(game).gas_short
    pulled = gas_orders(game)[0]
    game.human.append(observed(game.loop - 1, GATHER, (pulled,), target=900))
    game.own[pulled] = replace(game.own[pulled], orders=(OrderView(GATHER, target_tag=900),))
    run(game, GAS.short_hold_s - 1.0)
    assert len(gas_orders(game)) == 3  # your click is respected for a moment
    run(game, 3.0)
    assert len(gas_orders(game)) == 4  # then filled again


def test_gas_short_long_after_you_took_them_off_puts_them_all_back_at_once() -> None:
    """simtest 2026-11-24 (deviation 166): you took two off while gas was enough, the 60 s
    hold ran out, and much later a Siege Tank waited on gas with the refinery at 1/3. Steven:
    "哪怕我把他拖走了, 但是你发现气不够了, 你就把他拖进去": both back at once, not one a
    min_change_s."""
    game = filled()
    auto = auto_gas(game)
    for pulled in gas_orders(game)[:2]:
        game.human.append(observed(game.loop - 1, GATHER, (pulled,), target=900))
        game.own[pulled] = replace(game.own[pulled], orders=(OrderView(GATHER, target_tag=900),))
    run(game, GAS.human_hold_s + 10.0)  # the hold is over
    assert auto.target == {REFINERY: 1} and len(gas_orders(game)) == 3
    auto.watch = watching("Siege Tank")
    game.vespene = 10
    changes = targets(game, 14.0)
    assert auto.gas_short and [n for _, n in changes] == [1, 3]
    run(game, 2.0)
    assert len(gas_orders(game)) == 5  # both sent again


def test_it_does_not_flap() -> None:
    """Waiting and piling up turn on and off each second: one change at most every
    min_change_s."""
    game = filled()
    auto = auto_gas(game)
    game.minerals = 50
    changed = []
    for i in range(int(GAS.watch_s + 4 * GAS.min_change_s)):
        waiting = i % 2 == 0
        auto.watch = watching("Stalker" if waiting else None)
        game.vespene = 10 if waiting else GAS.bank_high + 100
        before = dict(auto.target)
        run(game, 1.0)
        if auto.target != before:
            changed.append(i)
    assert all(b - a >= GAS.min_change_s - 1 for a, b in pairwise(changed))


def test_with_nothing_to_watch_a_pile_up_takes_one_off_and_low_gas_puts_it_back() -> None:
    game = filled()
    auto = auto_gas(game)
    auto.watch = nothing_to_watch
    game.vespene, game.minerals = GAS.bank_high + 100, 50
    run(game, GAS.watch_s + 2.0)
    assert auto.target == {REFINERY: 2}
    game.vespene = GAS.bank_low - 50
    run(game, GAS.min_change_s + 2.0)
    assert auto.target == {REFINERY: 3}


def test_off_is_the_old_way() -> None:
    gas_cfg = {"finished_grace_s": 0.0, "plan": False}
    game = filled(cfg=config(deep_merge(COARSE, {"macro": {"auto_gas": gas_cfg}})))
    game.vespene, game.minerals = 900, 0
    run(game, GAS.watch_s + 20.0)
    assert to_minerals(game) == [] and auto_gas(game).wanted(game.own[REFINERY]) == 3


def test_auto_worker_counts_the_gas_places_the_plan_wants() -> None:
    game = filled()
    auto = auto_gas(game)
    snap = game.copilot.last_snapshot
    refinery = snap.own[REFINERY]
    assert auto.slots(refinery, snap) == 3
    worker = game.copilot.behaviors["auto_worker"]
    assert worker.gas_slots is not None  # build_behaviors gave it auto_gas's count
    auto.target[REFINERY] = 1
    assert worker.gas_count(refinery, snap) == 1
    later = replace(snap, loop=snap.loop + seconds_to_loops(5.0))
    assert worker.gas_count(refinery, later) == 3  # auto_gas not acting lately: SC2's ideal


def test_a_gas_building_being_built_counts_at_what_the_plan_will_give_it() -> None:
    """Deviation 212: SC2 says 0 for a gas building being built; auto_worker counts it at what
    the plan gives a new one once done (workers_per_gas, here 2) while auto_gas acts, else the
    game's ideal then (3)."""
    two = config(deep_merge(COARSE, {"macro": {"auto_gas": {"workers_per_gas": 2}}}))
    game = base_game(two, progress=0.5, ideal=0)
    game.tick()
    auto, worker = auto_gas(game), game.copilot.behaviors["auto_worker"]
    snap = game.copilot.last_snapshot
    building = snap.own[REFINERY]
    assert auto.slots(building, snap) == 2
    assert worker.gas_count(building, snap) == 2
    later = replace(snap, loop=snap.loop + seconds_to_loops(5.0))
    assert worker.gas_count(building, later) == 3  # auto_gas not acting lately
    worker.gas_slots = None  # no auto_gas at all
    assert worker.gas_count(building, snap) == 3


def test_remind_says_it_both_ways_with_the_numbers_on_screen() -> None:
    gas_cfg = {"finished_grace_s": 0.0, "mode": "remind"}
    game = base_game(config(deep_merge(COARSE, {"macro": {"auto_gas": gas_cfg}})))
    auto = auto_gas(game)
    auto.watch, auto.demand = watching("Stalker"), wanting(0)
    run(game, 12.0)
    said = [text for text, _ in game.speaker.lines]
    assert gas_orders(game) == []  # remind: it only talks
    assert "气不够了，派农民去采气" in said  # gas_needed
    assert game.copilot.coach.make_line == "Gas: bank 0, waiting for Stalker, 0 on gas, short -> 3"
    # three on gas (you put them there), the bank piles up
    game.own.update(
        {
            t: replace(game.own[t], orders=(OrderView(GATHER, target_tag=REFINERY),))
            for t in (1, 2, 3)
        }
    )
    auto.watch = watching(None)
    game.vespene, game.minerals = GAS.bank_high + 100, 50
    run(game, GAS.watch_s + GAS.remind_cooldown_s + 2.0)
    said = [text for text, _ in game.speaker.lines]
    assert "气太多了，可以拉几个去采矿" in said  # gas_plenty


# ---------------------------------------------------------------- spending (deviation 176)

PER_WORKER = 160.0 / 3  # gas a minute one worker brings in (a saturated geyser: ~160)


def on_gas(game: Any) -> int:
    return auto_gas(game).count(game.own[REFINERY])


def spend(game: Any, seconds: float, per_s: float) -> list[tuple[float, int]]:
    """Run `seconds`, the bank spent at `per_s` a second and filled by the workers on gas
    (each PER_WORKER a minute, the game's income); the refinery's target changes."""
    auto, out = auto_gas(game), []
    bank = float(game.vespene)
    for _ in range(int(seconds)):
        game.income_vespene = PER_WORKER * on_gas(game)
        bank = max(0.0, bank + game.income_vespene / 60.0 - per_s)
        game.vespene = int(bank)
        run(game, 1.0)
        now = auto.target.get(REFINERY)
        if now is not None and (not out or out[-1][1] != now):
            out.append((round(game.loop / 22.4, 1), now))
    return out


def test_gas_that_is_being_spent_is_not_taken_off() -> None:
    """Protoss 1v1 and Zerg 2v2 value runs 2026-11-25: the copilot waited on gas longer than
    the player alone (35 s against 20 a 10 minutes; Zerg 73 against 0). The bank sat at
    ~300, unspent for 30 s and minerals short, so workers came off; then the build and the
    army spent it and everything waited. Now the spending is measured (the game's income
    less what the bank grew): one comes off only if the bank still lasts keep_s at that
    pace with one fewer. Spending all three bring in (160 a minute) from a 300 bank: one
    may come off, not two, and none comes back before the bank runs low."""
    game = filled()
    game.vespene, game.minerals = 300, 50
    changes = spend(game, GAS.watch_s + 4 * GAS.min_change_s, PER_WORKER * 3 / 60.0)
    assert min(n for _, n in changes) == 2
    assert not auto_gas(game).gas_short


def test_unused_gas_still_comes_off_and_a_burst_of_spending_brings_them_back() -> None:
    """Not back to hoarding (Steven: "如果发现气满了用不了了, 就少拖"): nothing spent, the
    bank grows, minerals short: all three come off, one a min_change_s.

    Then Zerg 2v2 2026-11-25: a roach wave spent 300 gas in 25 s with the extractor at 0/3,
    and the plan waited for 30 % of 30 s of waiting. The bank would not last window_s at
    the recent pace (the last 30 s): one more, before it is empty and nothing waits yet."""
    game = filled()
    auto = auto_gas(game)
    game.vespene, game.minerals = 600, 50
    changes = spend(game, GAS.watch_s + 3 * GAS.min_change_s + 5.0, 0.0)
    assert [n for _, n in changes] == [3, 2, 1, 0]
    assert auto.target == {REFINERY: 0}
    run(game, GAS.min_change_s)  # the last change long ago
    bank_at_first_up = None
    for _ in range(40):
        before = auto.target[REFINERY]
        spend(game, 1.0, 15.0)  # a burst: 15 a second, nothing waits
        if auto.target[REFINERY] > before and bank_at_first_up is None:
            bank_at_first_up = game.vespene
    assert bank_at_first_up is not None and bank_at_first_up >= 150
    assert auto.target[REFINERY] >= 2 and auto.waiting_for is None


def test_waiting_brings_one_back_within_seconds_and_no_one_less_soon_after() -> None:
    """Something waits on gas: one more once it waited waiting_share of the last
    short_watch_s, not of the whole watch_s. Hysteresis: after one more, the bank piling up
    again takes none off for up_hold_s."""
    game = filled()
    auto = auto_gas(game)
    game.vespene, game.minerals = GAS.bank_high + 100, 50
    run(game, GAS.watch_s + 3 * GAS.min_change_s + 5.0)
    assert auto.target == {REFINERY: 0}
    run(game, GAS.min_change_s)  # the last change long ago
    auto.watch = watching("Stalker")
    game.vespene = 10
    start = game.loop / 22.4
    changes = targets(game, 6.0)
    assert changes and changes[0][1] == 0 and len(changes) >= 2
    assert changes[1][0] - start <= GAS.short_watch_s * GAS.waiting_share + 2.0
    assert auto.target[REFINERY] >= 1
    up = auto._up_at  # the loop of the last one more
    auto.watch = watching(None)  # nothing waits; the bank piles up again
    game.vespene = GAS.bank_high + 300
    while game.loop < up + seconds_to_loops(GAS.up_hold_s) - game.step_loops:
        game.tick()
    assert auto._down_at < up  # nothing came off within up_hold_s of one more
    run(game, GAS.min_change_s + 5.0)
    assert auto._down_at > up  # then it may


def test_the_plan_needs_finished_gas() -> None:
    game = base_game(CFG, progress=0.5)
    auto = auto_gas(game)
    auto.watch = watching("Stalker")
    run(game, 12.0)
    assert gas_orders(game) == [] and auto.target == {}
    assert gas().ideal_harvesters == 3
