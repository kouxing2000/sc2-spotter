"""auto_yamato (copilot/races/terran_yamato.py; Steven, 2026-12-10, deviations 245-249) in the fake
game, played as Terran, and the lease manager's channel rule (lease.keep_channels, deviation
247). The fake game has no game data and no get_available_abilities: each step the test says
which BCs the game lists Yamato for (`step`), and the behavior gets the units' values.
"""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

from fakes import (
    FakeSink,
    FakeSwitches,
    Game,
    config,
    observed,
    order,
    releases,
    snapshot,
    unit,
)
from sc2.ids.ability_id import AbilityId
from sc2.ids.upgrade_id import UpgradeId

from copilot.config import seconds_to_loops
from copilot.lease.ledger import CommandLedger
from copilot.lease.manager import LeaseManager
from copilot.lease.models import LeaseRequest
from copilot.races.terran_yamato import AutoYamato
from copilot.snapshot import Point, UnitView

YAMATO = AbilityId.YAMATO_YAMATOGUN.value  # 401
MOVE = AbilityId.MOVE_MOVE.value
ATTACK = AbilityId.ATTACK_ATTACK.value
BC_ATTACK = AbilityId.ATTACK_BATTLECRUISER.value  # 3771
REFIT = UpgradeId.BATTLECRUISERENABLESPECIALIZATIONS.name
# minerals + gas, as the game data would give them
VALUES = {
    "THOR": 500,
    "MARINE": 50,
    "CARRIER": 690,
    "TEMPEST": 425,
    "BATTLECRUISER": 700,
    "IMMORTAL": 375,
    "STALKER": 175,
    "RAVAGER": 200,
    "OVERSEER": 200,
    "CORRUPTOR": 250,
    "INFESTOR": 250,
}
AT: Point = (50.0, 50.0)  # the enemy's spot; our BCs 9 to the left (edge to edge 6.5)


def bc(tag: int, pos: Point = (41.0, 50.0), **kw: Any) -> UnitView:
    return unit(tag, "BATTLECRUISER", pos, radius=1.25, health_max=550.0, is_flying=True, **kw)


def foe(tag: int, name: str, pos: Point = AT, life: float = 400.0, **kw: Any) -> UnitView:
    """An enemy at full life (`life`, `shield` its shields)."""
    return unit(tag, name, pos, radius=1.0, health_max=life, **kw)


def marines(first: int = 60, n: int = 4) -> list[UnitView]:
    return [foe(first + i, "MARINE", (51.0, 48.5 + i), life=45.0) for i in range(n)]


def yamato_game(
    *units: UnitView,
    enemies: tuple[UnitView, ...] = (),
    changes: dict[str, Any] | None = None,
    researched: bool = True,
) -> Game:
    game = Game(config({"races": {"terran": {"auto_yamato": changes}}} if changes else None))
    game.add(*units)
    game.add_enemy(*enemies)
    if researched:
        game.upgrades = {REFIT}
    behavior(game).value_of = VALUES.get
    return game


def behavior(game: Game) -> AutoYamato:
    b = game.copilot.behaviors["auto_yamato"]
    assert isinstance(b, AutoYamato)
    return b


def step(game: Game, listed: list[int] | None = None) -> list[tuple[int, int | None]]:
    """One step, the game listing Yamato for `listed` (None: each of our BCs); its Yamatos."""
    b = behavior(game)
    tags = [t for t, u in game.own.items() if u.type_name == "BATTLECRUISER"]
    for tag in tags if listed is None else listed:
        b.available[tag] = (game.loop, True)
    return [(tag, c.target_tag) for tag, c in game.tick()[1] if c.ability_id == YAMATO]


def steps(game: Game, seconds: float, listed: list[int] | None = None) -> list[tuple[int, Any]]:
    """`seconds` of steps; every Yamato sent meanwhile."""
    out = []
    for _ in range(math.ceil(seconds_to_loops(seconds) / game.step_loops)):
        out += step(game, listed)
    return out


def hit(game: Game, tag: int, lost: float) -> None:
    """The enemy loses `lost` life at once (a Yamato's 240)."""
    e = game.enemies[tag]
    left = max(0.0, e.hit_points - lost)
    game.enemies[tag] = replace(e, health_percentage=left / e.health_max)


def human_yamato(game: Game, tag: int, target: int) -> None:
    """Your Yamato with this BC: in the next step's observation, and its order."""
    game.human.append(observed(game.loop - 1, YAMATO, (tag,), target=target))
    game.own[tag] = replace(game.own[tag], orders=(order(YAMATO, target=target),))


# ---------------------------------------------------------------- which target, which BC


def test_one_yamato_at_the_thor_none_at_the_marines() -> None:
    """Steven's case: two BCs, a Thor (400) and marines (50, not worth it). The nearer BC fires
    at the Thor; the other does not (160 left after one: less than a whole Yamato), not while
    the shot is on the way, nor after it landed (the guns finish it)."""
    game = yamato_game(bc(1), bc(2, (40.0, 52.0)), enemies=(foe(50, "THOR"), *marines()))
    assert step(game) == [(1, 50)]
    assert steps(game, 2.6) == []  # the channel and the flight (2.7 s in the game)
    hit(game, 50, 240.0)
    assert steps(game, 3.0) == []  # 160 left: landed, and no second one
    b = behavior(game)
    assert b.landed_shots == 1 and b.cast == 1
    assert 1 not in game.copilot.manager.leases  # the hit ended the lease
    report = b.report()
    assert report["cast"] == 1 and "THOR" in report["line"]


def test_two_targets_one_bc_each_the_capital_ship_first() -> None:
    """A Carrier (300 + 150 shields) and a Tempest (200 + 150): one Yamato would not kill
    either, but what it leaves is less than another's 240: one BC each, the Carrier (first in
    `prefer`) by the BC nearer to it."""
    carrier = foe(50, "CARRIER", (50.0, 47.0), life=300.0, shield=150.0)
    tempest = foe(51, "TEMPEST", (50.0, 53.0), life=200.0, shield=150.0)
    game = yamato_game(bc(1, (41.0, 53.0)), bc(2, (41.0, 47.0)), enemies=(carrier, tempest))
    assert sorted(step(game)) == [(1, 51), (2, 50)]
    assert steps(game, 2.0) == []


def test_a_big_target_takes_a_second_yamato_not_a_third() -> None:
    """An enemy BC (550): one Yamato leaves 310, a whole second one's worth; two leave 70."""
    game = yamato_game(
        bc(1),
        bc(2, (41.0, 52.0)),
        bc(3, (41.0, 48.0)),
        enemies=(foe(50, "BATTLECRUISER", life=550.0),),
    )
    sent = step(game)
    assert len(sent) == 2 and {t for _, t in sent} == {50}
    assert steps(game, 1.0) == []


def test_after_a_hit_only_a_whole_yamato_more() -> None:
    """A Thor hit by a Yamato a moment ago (160 left) gets none from a BC that comes in later;
    an ultralisk hit (500 -> 260) gets a second."""
    game = yamato_game(bc(1), enemies=(foe(50, "THOR"), foe(51, "ULTRALISK", (50.0, 56.0), 500.0)))
    step(game, listed=[])  # nothing listed: no cast, the lives noted
    game.enemies[50] = replace(game.enemies[50], health_percentage=0.4)
    game.enemies[51] = replace(game.enemies[51], health_percentage=260.0 / 500.0)
    b = behavior(game)
    for target in (50, 51):  # the hits of your earlier Yamatos, seen by the behavior
        b.recent[target] = game.loop
    assert step(game) == [(1, 51)]


def fire(game: Game, bc_tag: int, target: int) -> None:
    """The BC fires (scenario terran_yamato): its Yamato order goes, the game's attack at the
    target is its order."""
    game.own[bc_tag] = replace(game.own[bc_tag], orders=(order(BC_ATTACK, target=target),))


def die(game: Game, tag: int) -> None:
    """The enemy dies: gone from the observation, in the next step's dead units."""
    game.enemies.pop(tag)
    game.dead.add(tag)


def test_a_yamato_that_kills_is_a_hit() -> None:
    """Steven's game 20261210-134803: 12 casts, "0 hits seen" (deviation 254). A corruptor
    (200) the Yamato kills leaves no drop to see: it died 2.7 s after the order, its BC had
    fired 0.4 s before (the order gone, the target alive). A hit, killed: the BC cools down
    (not asked about), the lease is over, the report says so."""
    game = yamato_game(bc(1), enemies=(foe(50, "CORRUPTOR", life=200.0),))
    assert step(game) == [(1, 50)]
    steps(game, 2.2)  # the channel
    fire(game, 1, 50)
    steps(game, 0.4)  # the flight
    die(game, 50)
    step(game)
    b = behavior(game)
    assert b.landed_shots == 1 and b.killed == 1 and 1 in b.cooling and 1 not in b.shots
    assert 1 not in game.copilot.manager.leases
    report = b.report()
    assert "1 hits seen (1 killed)" in report["line"] and report["killed"] == 1
    assert steps(game, 2.0) == []  # cooling down: nothing more, nothing asked


def test_guns_that_kill_the_target_first_are_not_a_hit() -> None:
    """The target dies before the Yamato could land (deviation 254): 1 s after the order (the
    age: under hit_after_s), or 2.2 s after it with the BC still channelling (its order went
    in the step the target died, as the game drops an order at a dead unit: it never fired).
    No hit, no cooldown: the game's list decides the BC's next Yamato."""
    for seconds in (1.0, 2.2):
        game = yamato_game(bc(1), enemies=(foe(50, "CORRUPTOR", life=200.0),))
        assert step(game) == [(1, 50)]
        steps(game, seconds)
        die(game, 50)
        game.own[1] = replace(game.own[1], orders=())
        step(game)
        b = behavior(game)
        assert b.landed_shots == 0 and b.killed == 0 and 1 not in b.cooling, seconds
        assert 1 not in b.shots, seconds
        assert "0 hits seen (0 killed)" in b.report()["line"]


def test_what_is_worth_a_yamato() -> None:
    """Marines and a stalker (below min_value 250); a Thor with 60 left (below min_left x 240);
    a Thor cloaked or invulnerable, or on a spot out of our vision; one beyond the reach (the
    range 10 + walk 1, edge to edge). An immortal (375, not in `prefer`) is.

    Steven's game 20261210-134803 (deviation 253): Yamatos at ravagers (200) with 116-120
    left, overseers (200), infestors with 82-90 left. A type not in `prefer` needs min_value
    250 and min_left_other x 240 = 120 left: a ravager at full life (120) and an overseer are
    not shot, a corruptor (250) at 200 is, at 110 it is not. An infestor (in `prefer`) keeps
    min_left: at 90 it is shot (72 or more), at 60 not.

    A second of steps a case: one Yamato at a target worth it, none at the others."""
    cases: dict[str, tuple[tuple[UnitView, ...], bool]] = {
        "cheap": ((*marines(), foe(70, "STALKER", life=160.0)), False),
        "almost dead": ((foe(50, "THOR", health_percentage=0.15),), False),
        "cloaked": ((foe(50, "THOR", cloaked=True),), False),
        "invulnerable": ((foe(50, "THOR", invulnerable=True),), False),
        "far": ((foe(50, "THOR", (41.0 + 1.25 + 11.2 + 1.0, 50.0)),), False),
        "immortal": ((foe(50, "IMMORTAL", life=200.0, shield=100.0),), True),
        # 10.9 beyond the edges: it flies in 0.9
        "near the edge": ((foe(50, "THOR", (41.0 + 1.25 + 10.9 + 1.0, 50.0)),), True),
        "ravager": ((foe(50, "RAVAGER", life=120.0),), False),
        "overseer": ((foe(50, "OVERSEER", life=200.0),), False),
        "corruptor": ((foe(50, "CORRUPTOR", life=200.0),), True),
        "hurt corruptor": ((foe(50, "CORRUPTOR", life=200.0, health_percentage=0.55),), False),
        "infestor at 90": ((foe(50, "INFESTOR", life=90.0),), True),
        "infestor at 60": (
            (foe(50, "INFESTOR", life=90.0, health_percentage=60.0 / 90.0),),
            False,
        ),
    }
    bad: list[str] = []  # every row that went wrong, in one message
    for name, (enemies, shot) in cases.items():
        game = yamato_game(bc(1), enemies=enemies)
        got = steps(game, 1.0)
        if got != ([(1, 50)] if shot else []):
            bad.append(f"{name}: {got}")
    unseen = yamato_game(bc(1), enemies=(foe(50, "THOR"),))
    unseen.enemy_unseen = {50}
    if got := steps(unseen, 1.0):
        bad.append(f"unseen: {got}")
    # the corruptor before the ravager, whatever is nearer: the ravager is not a target at all
    game = yamato_game(
        bc(1),
        bc(2, (41.0, 54.0)),
        enemies=(foe(50, "RAVAGER", life=120.0), foe(51, "CORRUPTOR", (50.0, 54.0), 200.0)),
    )
    if (got := steps(game, 1.0)) != [(2, 51)]:
        bad.append(f"corruptor before ravager: {got}")
    assert not bad, "\n".join(bad)


def test_the_research_and_the_game_s_list_decide() -> None:
    """No Weapon Refit: no Yamato and nothing asked. The game does not list it (cooling down,
    or anything we cannot see): none, and the BC is asked about again; an answer from before
    the BC last carried a Yamato does not count."""
    unresearched = yamato_game(bc(1), enemies=(foe(50, "THOR"),), researched=False)
    assert steps(unresearched, 1.0) == []
    assert behavior(unresearched).asking == set()
    game = yamato_game(bc(1), enemies=(foe(50, "THOR"),))
    b = behavior(game)
    b.available[1] = (game.loop, False)
    assert game.tick()[1] == [] and b.asking == {1}
    assert steps(game, 1.0, listed=[]) == []  # no answer: no cast
    b.busy_seen[1] = game.loop + 2  # it carries a Yamato after the answer below
    b.available[1] = (game.loop, True)
    assert [c for _, c in game.tick()[1] if c.ability_id == YAMATO] == []


# ---------------------------------------------------------------- yours first


def test_your_yamato_is_a_shot_on_the_way() -> None:
    """You fire BC1 at the Thor: BC2, in range and ready, fires at nothing (160 would be left),
    on the way or after the hit."""
    game = yamato_game(bc(1), bc(2, (41.0, 52.0)), enemies=(foe(50, "THOR"), *marines()))
    human_yamato(game, 1, 50)
    assert step(game, listed=[2]) == []
    assert steps(game, 2.6, listed=[2]) == []
    hit(game, 50, 240.0)
    assert steps(game, 2.0, listed=[2]) == []
    assert behavior(game).landed_shots == 1


def test_your_command_wins() -> None:
    """A BC you just ordered is yours (min_human_quiet_ms); your command during our Yamato ends
    the lease (the game queues it behind the Yamato: scenario terran_yamato), and that BC is
    yours for cancelled_s, though the game lists Yamato for it."""
    game = yamato_game(bc(1), enemies=(foe(50, "THOR"),))
    game.human_command(ATTACK, [1], (50.0, 50.0))
    assert step(game) == []  # just ordered
    fresh = yamato_game(bc(1), enemies=(foe(50, "THOR"),))
    assert step(fresh) == [(1, 50)]
    step(fresh)
    fresh.human_command(MOVE, [1], (30.0, 50.0))
    assert steps(fresh, 4.5) == []  # human_cooldown_s 3, cancelled_s 5
    assert 1 not in fresh.copilot.manager.leases
    assert steps(fresh, 1.0) == [(1, 50)]  # yours no more: the Thor is still there


def test_remind_says_it_and_off_does_nothing() -> None:
    """remind: the line once (remind_cooldown_s), the target's name on the screen (ASCII), no
    cast; off: nothing at all, the game not asked."""
    game = yamato_game(bc(1), enemies=(foe(50, "THOR"),), changes={"mode": "remind"})
    assert steps(game, 2.0) == []
    assert [text for text, _ in game.speaker.lines].count("可以放大和炮") == 1
    screen = behavior(game).screen
    assert screen is not None and screen.isascii() and "Thor" in screen
    assert not game.copilot.manager.leases
    off = yamato_game(bc(1), enemies=(foe(50, "THOR"),), changes={"mode": "off"})
    assert steps(off, 2.0) == [] and behavior(off).asking == set()
    assert off.speaker.lines == []


def test_a_target_the_game_refused_is_left_a_while() -> None:
    game = yamato_game(bc(1), enemies=(foe(50, "THOR"),))
    behavior(game).note_refused_target(50, "CantTargetThatUnit", game.loop)
    assert steps(game, 2.0) == []


def test_a_bc_the_lease_manager_refused_leaves_the_target_to_another() -> None:
    """BC1 nearer but refused (a lease of yours just ended on it, ...): BC2 takes the Thor."""
    game = yamato_game(bc(1), bc(2, (40.0, 52.0)), enemies=(foe(50, "THOR"),))
    b = behavior(game)
    b.note_rejected(LeaseRequest(1, "auto_yamato", 47, 100, "prior"), 3, game.loop)
    assert step(game) == [(2, 50)]


# ---------------------------------------------------------------- the channel (deviation 247)


def lease_manager(**lease: Any) -> LeaseManager:
    cfg = config({"lease": lease}) if lease else config()
    manager = LeaseManager(cfg.lease, step_loops=2)
    CommandLedger(FakeSink(), manager.is_leased, cfg.lease.ledger_match_loops)
    return manager


def test_a_bc_casting_a_yamato_is_left_alone() -> None:
    """A BC carrying a Yamato (yours or a behavior's) is taken by no other behavior, whatever
    its priority; an emergency (a dodge) still may. lease.keep_channels false: as before."""
    casting = bc(1, orders=(order(YAMATO, target=50),))
    snap = snapshot([casting, bc(2), *[unit(10 + i) for i in range(8)]])  # rule 5: an army
    on = FakeSwitches()
    m = lease_manager()
    split = LeaseRequest(1, "baneling_split", 90, 27, "prior")
    decision = m.try_acquire(split, snap, on)
    assert not decision.accepted and decision.rule == 0 and "channelling" in decision.why
    assert m.try_acquire(LeaseRequest(2, "baneling_split", 90, 27, "prior"), snap, on).accepted
    dodge = LeaseRequest(1, "effect_dodge", 100, 27, "prior", emergency=True)
    assert m.try_acquire(dodge, snap, on).accepted
    old = lease_manager(keep_channels=False)
    assert old.try_acquire(split, snap, on).accepted


def test_our_own_cast_is_not_preempted() -> None:
    """auto_yamato's lease on a casting BC: kite (45) could not, and neither can
    low_hp_retreat (50), which outranks it."""
    game = yamato_game(bc(1), enemies=(foe(50, "THOR"),))
    assert step(game) == [(1, 50)]
    snap, _ = game.tick()
    m = game.copilot.manager
    assert m.leases[1].behavior == "auto_yamato"
    retreat = LeaseRequest(1, "low_hp_retreat", 50, 40, "prior")
    decision = m.try_acquire(retreat, snap, FakeSwitches())
    assert not decision.accepted and "channelling" in decision.why


def test_the_game_s_attack_after_the_shot_is_not_a_take_back() -> None:
    """As it fires, the game gives the BC an attack on the target (ATTACK_BATTLECRUISER, 3771:
    scenario terran_yamato). Not your take-back (deviation 248): the lease ends as done and
    gives the BC its own order back (restore prior)."""
    hold = AbilityId.HOLDPOSITION_HOLD.value
    game = yamato_game(bc(1, orders=(order(hold),)), enemies=(foe(50, "THOR"),))
    assert step(game) == [(1, 50)]
    steps(game, 2.3)
    game.own[1] = replace(game.own[1], orders=(order(BC_ATTACK, target=50),))
    sent = [(tag, c.ability_id) for _ in range(3) for tag, c in game.tick()[1]]
    assert releases(game, "human_override") == []
    assert [r["reason"] for r in releases(game)] == ["done"]
    assert sent == [(1, hold)]  # the restore
