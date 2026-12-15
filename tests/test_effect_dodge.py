"""effect_dodge: trigger, step and done (spec section 6), preempting baneling_split, and flyers
(deviation 296: the effects that hit air, a straight flight out, not mid-Yamato or mid-jump)."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import pytest
from fakes import Blocked, Game, config, effect, enemy, order, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.config import Config
from copilot.lease.models import HOLDPOSITION_HOLD, MOVE_MOVE, Lease, OrderSnapshot
from copilot.micro.behaviors.effect_dodge import EffectDodge
from copilot.snapshot import EffectView, Point, UnitView, distance

CFG = config()
DODGE = EffectDodge(CFG.behaviors.effect_dodge, CFG.threats)
LEASE = Lease(1, "effect_dodge", 100, 0, 34, OrderSnapshot(None), "prior")
STORM = "PSISTORMPERSISTENT"


def test_its_request_from_the_config() -> None:
    """The shipped numbers: tests/test_config.py; here what the lease request makes of them."""
    request = DODGE.request(1)
    assert request.emergency and request.max_loops == 34 and request.min_human_quiet_loops == 0


def test_triggers_inside_radius_plus_unit_radius_plus_margin() -> None:
    # storm 1.5 + marine 0.375 + margin 0.5 = 2.375
    inside = snapshot([unit(1, pos=(52.3, 50.0))], effects=[effect(STORM, (50.0, 50.0))])
    outside = snapshot([unit(1, pos=(52.4, 50.0))], effects=[effect(STORM, (50.0, 50.0))])
    assert [r.tag for r in DODGE.find_triggers(inside)] == [1]
    assert DODGE.find_triggers(outside) == []


def test_ignores_own_unknown_and_structures() -> None:
    at = (50.5, 50.0)
    own_storm = snapshot([unit(1, pos=at)], effects=[effect(STORM, (50.0, 50.0), enemy=False)])
    scan = snapshot([unit(1, pos=at)], effects=[effect("SCANNERSWEEP", (50.0, 50.0), radius=13)])
    depot = snapshot(
        [unit(1, "SUPPLYDEPOT", pos=at, is_structure=True)], effects=[effect(STORM, (50.0, 50.0))]
    )
    for snap in (own_storm, scan, depot):
        assert DODGE.find_triggers(snap) == []


def test_observed_radius_wins_and_zero_falls_back_to_config() -> None:
    big = snapshot([unit(1, pos=(53.0, 50.0))], effects=[effect(STORM, (50.0, 50.0), radius=2.5)])
    assert len(DODGE.find_triggers(big)) == 1  # 2.5 + 0.375 + 0.5 > 3.0
    unknown = snapshot([unit(1, pos=(52.3, 50.0))], effects=[effect(STORM, (50.0, 50.0), radius=0)])
    assert len(DODGE.find_triggers(unknown)) == 1  # config 1.5 + 0.375 + 0.5 > 2.3


def test_step_leaves_every_zone_including_a_second_storm() -> None:
    marine = unit(1, pos=(50.5, 50.0))
    storms = [effect(STORM, (50.0, 50.0)), effect(STORM, (53.0, 50.0))]  # escape east is a trap
    snap = snapshot([marine], effects=storms)
    command = DODGE.step(marine, LEASE, snap)
    assert command is not None and command.ability_id == MOVE_MOVE and command.target_point
    zones = DODGE.zones(snap)
    assert DODGE.clear_of(marine, command.target_point, zones)
    assert distance(command.target_point, (53.0, 50.0)) > 2.875


def test_done_has_hysteresis_beyond_the_trigger_edge() -> None:
    storm = [effect(STORM, (50.0, 50.0))]
    just_out = unit(1, pos=(52.5, 50.0))  # past the 2.375 trigger edge, short of +0.5
    clear = unit(1, pos=(52.9, 50.0))
    assert DODGE.find_triggers(snapshot([just_out], effects=storm)) == []
    assert not DODGE.done(just_out, LEASE, snapshot([just_out], effects=storm))
    assert DODGE.done(clear, LEASE, snapshot([clear], effects=storm))
    assert DODGE.done(clear, LEASE, snapshot([clear]))  # storm over


def test_lurker_spines_are_a_zone_at_every_position() -> None:
    spines = effect("LURKERMP", (50.0, 50.0), (51.0, 50.0), (52.0, 50.0), radius=0.5)
    on_line = snapshot([unit(1, pos=(52.0, 50.6))], effects=[spines])
    assert len(DODGE.find_triggers(on_line)) == 1


def test_deepest_first_and_give_up_when_boxed_in() -> None:
    marines = [unit(1, pos=(51.5, 50.0)), unit(2, pos=(50.2, 50.0))]
    snap = snapshot(marines, effects=[effect(STORM, (50.0, 50.0))])
    assert [r.tag for r in DODGE.find_triggers(snap)] == [2, 1]
    boxed = Blocked(lambda p: distance(p, (50.2, 50.0)) > 0.4 and distance(p, (51.5, 50.0)) > 0.4)
    trapped = snapshot(marines, effects=[effect(STORM, (50.0, 50.0))], terrain=boxed)
    assert DODGE.find_triggers(trapped) == []


@pytest.mark.parametrize("radius", [0.5, 1.5, 8.0])
def test_move_target_is_reachable_distance(radius: float) -> None:
    marine = unit(1, pos=(50.0 + radius * 0.5, 50.0))
    snap = snapshot([marine], effects=[effect(STORM, (50.0, 50.0), radius=radius)])
    target = DODGE.move_target(marine, snap, DODGE.zones(snap))
    assert target is not None and target[0] > marine.position[0]


def test_storm_on_a_split_marine_is_taken_over_by_the_dodge() -> None:
    """Priority 100 preempts baneling_split's 90 (rule 6); the dodge keeps the split's prior."""
    game = Game()
    game.add(*[unit(i, pos=(50.0, 48.0 + i * 0.4)) for i in range(1, 11)])
    game.add_enemy(enemy(900, (53.0, 50.0), facing=3.14159))
    game.tick()
    split = {
        t for t, lease in game.copilot.manager.leases.items() if lease.behavior == "baneling_split"
    }
    victim = min(split)
    game.move_enemy(900, (52.9, 50.0))
    game.effects = [effect(STORM, game.own[victim].position)]
    _, sent = game.tick()
    lease = game.copilot.manager.leases[victim]
    assert lease.behavior == "effect_dodge"
    assert victim in {tag for tag, _ in sent}
    releases = [e for e in game.telemetry.of("lease") if e["event"] == "release"]
    assert {"tag": victim, "reason": "preempted"}.items() <= next(
        e for e in releases if e["tag"] == victim
    ).items()


# ---------------------------------------------------------------- flyers (deviation 296)

BILE = "RAVAGERCORROSIVEBILECP"
NUKE = "NUKEPERSISTENT"
YAMATO = AbilityId.YAMATO_YAMATOGUN.value  # 401
JUMP = AbilityId.EFFECT_TACTICALJUMP.value  # 2358


def bc(tag: int = 1, pos: Point = (50.0, 50.0), **kw: Any) -> UnitView:
    """A battlecruiser: the game's radius and speed, burnysc2's ranges."""
    values = {"radius": 1.25, "speed": 2.62, "health_max": 550.0, "air_range": 6.0, **kw}
    return unit(tag, "BATTLECRUISER", pos=pos, is_flying=True, ground_range=6.0, **values)


def hydra(tag: int, pos: Point) -> UnitView:
    """Anti-air: air range 5, radius 0.625."""
    return unit(tag, "HYDRALISK", pos=pos, ground_range=5.0, air_range=5.0, radius=0.625)


def test_flyers_dodge_bile_storm_and_nuke_not_lurker_spines() -> None:
    """Steven's battlecruiser under a ravager's bile (his game 20261214-204641: SCVs dodged 52
    times, marines 7, a battlecruiser never). Reach: radius + 1.25 + margin 0.5."""
    for name, radius in ((BILE, 0.5), (STORM, 1.5), (NUKE, 8.0)):
        inside = bc(pos=(50.0 + radius + 1.7, 50.0))
        snap = snapshot([inside], effects=[effect(name, (50.0, 50.0), radius=radius)])
        assert [r.tag for r in DODGE.find_triggers(snap)] == [1], name
    medivac = unit(2, "MEDIVAC", pos=(50.5, 50.0), is_flying=True, radius=0.75)
    assert len(DODGE.find_triggers(snapshot([medivac], effects=[effect(STORM, (50.0, 50.0))]))) == 1
    # lurker spines hit ground only: the marine on the line steps off, the BC above it stays
    spines = effect("LURKERMP", (50.0, 50.0), (51.0, 50.0), radius=0.5)
    snap = snapshot([bc(1, pos=(50.5, 50.0)), unit(2, pos=(51.0, 50.3))], effects=[spines])
    assert [r.tag for r in DODGE.find_triggers(snap)] == [2]


def test_a_flyer_flies_out_over_ground_nobody_walks() -> None:
    """No pathing for a flyer: where nothing is pathable the marine has no way out, the BC has
    one, clear of the bile, and is done there."""
    nowhere = Blocked(lambda p: True)
    ship, marine = bc(1, pos=(50.3, 50.0)), unit(2, pos=(49.8, 50.0))
    snap = snapshot(
        [ship, marine], effects=[effect(BILE, (50.0, 50.0), radius=0.5)], terrain=nowhere
    )
    assert [r.tag for r in DODGE.find_triggers(snap)] == [1]
    command = DODGE.step(ship, LEASE, snap)
    assert command is not None and command.ability_id == MOVE_MOVE and command.target_point
    assert DODGE.clear_of(ship, command.target_point, DODGE.zones(snap, flying=True))
    assert DODGE.done(replace(ship, position=command.target_point), LEASE, snap)


def test_flyers_off_or_skipped_stay() -> None:
    storm = [effect(STORM, (50.0, 50.0))]
    off_cfg = config({"behaviors": {"effect_dodge": {"air": False}}})
    off = EffectDodge(off_cfg.behaviors.effect_dodge, off_cfg.threats)
    snap = snapshot([bc(1, pos=(50.5, 50.0)), unit(2, pos=(50.5, 51.0))], effects=storm)
    assert [r.tag for r in off.find_triggers(snap)] == [2]  # as before 2026-12-14
    sieged = unit(3, "LIBERATORAG", pos=(50.5, 50.0), is_flying=True, radius=0.75)
    interceptor = unit(4, "INTERCEPTOR", pos=(49.5, 50.0), is_flying=True, radius=0.25)
    assert DODGE.find_triggers(snapshot([sieged, interceptor], effects=storm)) == []


@pytest.mark.parametrize("ability", [YAMATO, JUMP], ids=["yamato", "tactical_jump"])
def test_a_battlecruiser_casting_a_yamato_or_jumping_is_left_alone(ability: int) -> None:
    bile = [effect(BILE, (50.0, 50.0), radius=0.5)]
    casting = bc(1, pos=(50.3, 50.0), orders=[order(ability, (70.0, 50.0))])
    assert DODGE.find_triggers(snapshot([casting], effects=bile)) == []
    moving = bc(1, pos=(50.3, 50.0), orders=[order(MOVE_MOVE, (70.0, 50.0))])
    assert len(DODGE.find_triggers(snapshot([moving], effects=bile))) == 1


def test_the_pipeline_leaves_a_jumping_battlecruiser_and_takes_a_moving_one() -> None:
    """The lease manager lets an emergency through a channelled cast (deviation 247), so the
    dodge itself must not ask for one: a jump is the player's own way out."""
    game = Game()
    game.add(
        bc(1, pos=(50.3, 50.0), orders=[order(JUMP, (20.0, 20.0))]),
        bc(2, pos=(60.3, 50.0), orders=[order(MOVE_MOVE, (70.0, 50.0))]),
    )
    game.effects = [effect(BILE, (50.0, 50.0), radius=0.5), effect(BILE, (60.0, 50.0), radius=0.5)]
    _, sent = game.tick()
    leases = game.copilot.manager.leases
    assert 1 not in leases and 1 not in {tag for tag, _ in sent}
    assert leases[2].behavior == "effect_dodge" and 2 in {tag for tag, _ in sent}


def test_a_flyer_keeps_out_of_anti_air_it_is_not_in() -> None:
    """Straight away (east, its facing: the bile is under it) ends in a hydralisk's reach
    (5 + 0.625 + 1.25 + air_margin 1 = 7.875); another angle of the fan does not."""
    ship = bc(1, pos=(50.0, 50.0), facing=0.0)
    far = hydra(900, (60.0, 50.0))
    snap = snapshot([ship], [far], effects=[effect(BILE, (50.0, 50.0), radius=0.5)])
    target = DODGE.move_target(ship, snap, DODGE.zones(snap, flying=True))
    assert target is not None and distance(target, far.position) > 7.875
    assert abs(target[1] - 50.0) > 0.5  # not straight east


def test_a_flyer_in_range_already_or_boxed_in_still_flies_out() -> None:
    """A hydralisk already shooting it does not block the way (straight away, toward it); a
    ring of them it is not in blocks every angle, and the bile's damage is certain: any flight
    out (straight away)."""
    ship = bc(1, pos=(50.0, 50.0), facing=0.0)
    bile = [effect(BILE, (50.0, 50.0), radius=0.5)]
    near = snapshot([ship], [hydra(900, (55.0, 50.0))], effects=bile)
    target = DODGE.move_target(ship, near, DODGE.zones(near, flying=True))
    assert target is not None and target[1] == pytest.approx(50.0) and target[0] > 50.0
    ring = [
        hydra(900 + i, (50.0 + 8.5 * c, 50.0 + 8.5 * s))
        for i, (c, s) in enumerate(
            [
                (1, 0),
                (0.7071, 0.7071),
                (0, 1),
                (-0.7071, 0.7071),
                (-1, 0),
                (-0.7071, -0.7071),
                (0, -1),
                (0.7071, -0.7071),
            ]
        )
    ]
    boxed = snapshot([ship], ring, effects=bile)
    target = DODGE.move_target(ship, boxed, DODGE.zones(boxed, flying=True))
    assert target is not None and target[1] == pytest.approx(50.0) and target[0] > 50.0


# ---------------------------------------------------------------- no lease cap (deviation 298)

CAPPED = config({"behaviors": {"effect_dodge": {"capped": True}}})


def test_its_request_is_in_no_lease_cap_unless_capped() -> None:
    """Steven 2026-12-15, "两个都修": a dodge is in neither of rule 5's caps by default."""
    assert not DODGE.request(1).capped
    assert EffectDodge(CAPPED.behaviors.effect_dodge, CAPPED.threats).request(1).capped


def dodging(cfg: Config, own: list[UnitView], effects: list[EffectView]) -> list[int]:
    """The units effect_dodge leased and sent a command to in one step of the pipeline."""
    game = Game(cfg)
    game.add(*own)
    game.effects = effects
    _, sent = game.tick()
    leases = game.copilot.manager.leases
    out = sorted(t for t, lease in leases.items() if lease.behavior == "effect_dodge")
    assert set(out) <= {tag for tag, _ in sent}
    return out


def test_a_battlecruiser_and_a_viking_under_two_biles_both_dodge_at_once() -> None:
    """The army share let one of the two out (2 x 0.4 = 0.8): the BC waited for the viking's
    lease and was hit (runs/scenario-air_dodge-20261214-213455). Now both in the same step;
    capped: true, one, as before."""
    viking = unit(2, "VIKINGFIGHTER", pos=(53.8, 50.0), is_flying=True, radius=0.75)
    biles = [effect(BILE, (50.0, 50.0), radius=0.5), effect(BILE, (53.5, 50.0), radius=0.5)]
    assert dodging(config(), [bc(1, pos=(50.3, 50.0)), viking], biles) == [1, 2]
    assert len(dodging(CAPPED, [bc(1, pos=(50.3, 50.0)), viking], biles)) == 1


def test_a_storm_on_eight_marines_takes_all_eight() -> None:
    """Eight marines in a storm, the whole army: 8 x 0.4 = 3.2, four at once when capped."""
    ring = [(math.cos(i * math.pi / 4), math.sin(i * math.pi / 4)) for i in range(8)]
    marines = [unit(i + 1, pos=(50.0 + 1.2 * c, 50.0 + 1.2 * s)) for i, (c, s) in enumerate(ring)]
    storm = [effect(STORM, (50.0, 50.0))]
    assert dodging(config(), marines, storm) == list(range(1, 9))
    assert len(dodging(CAPPED, marines, storm)) == 4


# ---------------------------------------------------------------- a free spot (deviation 298)

NO_FREE_SPOT = config({"behaviors": {"effect_dodge": {"free_spot": False}}})
HOLD = HOLDPOSITION_HOLD


def test_its_way_out_ends_on_no_unit_that_stands_there() -> None:
    """Scenario storm, every marine dodging at once: the outer ones were out first and held on
    the circle every way out ends on; the last one's spot was on one of them (0.15 apart), it
    stopped short in the storm and died. Now another spot, out of the storm; free_spot: false,
    the old one. A unit moving on (an order to a point) takes no spot."""
    late = unit(1, pos=(52.3, 50.0))  # 2.3 from the storm, its way out straight east
    held = unit(2, pos=(53.3, 50.0), orders=[order(HOLD)])
    storm = [effect(STORM, (50.0, 50.0))]
    snap = snapshot([late, held], effects=storm)
    target = DODGE.move_target(late, snap, DODGE.zones(snap))
    assert target is not None and distance(target, held.position) >= 0.75
    assert DODGE.clear_of(late, target, DODGE.zones(snap))
    old = EffectDodge(NO_FREE_SPOT.behaviors.effect_dodge, NO_FREE_SPOT.threats)
    assert old.move_target(late, snap, old.zones(snap)) == pytest.approx((53.3, 50.0))
    moving = replace(held, orders=(order(MOVE_MOVE, (60.0, 50.0)),))
    passing = snapshot([late, moving], effects=storm)
    assert DODGE.move_target(late, passing, DODGE.zones(passing)) == pytest.approx((53.3, 50.0))


def test_every_spot_taken_it_still_goes() -> None:
    """A held marine on every spot of the fan (each angle, each length): any spot, as before
    (never boxed in by its own army)."""
    late = unit(1, pos=(52.3, 50.0))
    spots = [(d, math.radians(a)) for d in (1.0, 1.5, 2.0) for a in range(-90, 91, 30)]
    ring = [
        unit(10 + i, pos=(52.3 + d * math.cos(a), 50.0 + d * math.sin(a)), orders=[order(HOLD)])
        for i, (d, a) in enumerate(spots)
    ]
    snap = snapshot([late, *ring], effects=[effect(STORM, (50.0, 50.0))])
    assert DODGE.move_target(late, snap, DODGE.zones(snap)) == pytest.approx((53.3, 50.0))
    assert [r.tag for r in DODGE.find_triggers(snap)] == [1]
