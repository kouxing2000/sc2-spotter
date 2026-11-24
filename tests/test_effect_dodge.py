"""effect_dodge: trigger, step and done (spec section 6), and preempting baneling_split."""

from __future__ import annotations

import pytest
from fakes import Blocked, Game, config, effect, enemy, snapshot, unit

from copilot.lease.models import MOVE_MOVE, Lease, OrderSnapshot
from copilot.micro.behaviors.effect_dodge import EffectDodge
from copilot.snapshot import distance

CFG = config()
DODGE = EffectDodge(CFG.behaviors.effect_dodge, CFG.threats)
LEASE = Lease(1, "effect_dodge", 100, 0, 34, OrderSnapshot(None), "prior")
STORM = "PSISTORMPERSISTENT"


def test_defaults_match_the_spec() -> None:
    assert DODGE.priority == 100 and DODGE.emergency
    assert DODGE.max_duration_s == 1.5 and DODGE.restore == "prior"
    assert DODGE.min_human_quiet_ms == 0
    assert DODGE.label == "AI-dodge" and DODGE.label.isascii()
    assert set(CFG.threats.effects) == {
        "PSISTORMPERSISTENT",
        "RAVAGERCORROSIVEBILECP",
        "NUKEPERSISTENT",
        "LURKERMP",
    }
    request = DODGE.request(1)
    assert request.emergency and request.max_loops == 34 and request.min_human_quiet_loops == 0


def test_triggers_inside_radius_plus_unit_radius_plus_margin() -> None:
    # storm 1.5 + marine 0.375 + margin 0.5 = 2.375
    inside = snapshot([unit(1, pos=(52.3, 50.0))], effects=[effect(STORM, (50.0, 50.0))])
    outside = snapshot([unit(1, pos=(52.4, 50.0))], effects=[effect(STORM, (50.0, 50.0))])
    assert [r.tag for r in DODGE.find_triggers(inside)] == [1]
    assert DODGE.find_triggers(outside) == []


def test_ignores_own_unknown_flying_and_structures() -> None:
    at = (50.5, 50.0)
    own_storm = snapshot([unit(1, pos=at)], effects=[effect(STORM, (50.0, 50.0), enemy=False)])
    scan = snapshot([unit(1, pos=at)], effects=[effect("SCANNERSWEEP", (50.0, 50.0), radius=13)])
    flyer = snapshot(
        [unit(1, "MEDIVAC", pos=at, is_flying=True)], effects=[effect(STORM, (50.0, 50.0))]
    )
    depot = snapshot(
        [unit(1, "SUPPLYDEPOT", pos=at, is_structure=True)], effects=[effect(STORM, (50.0, 50.0))]
    )
    for snap in (own_storm, scan, flyer, depot):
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
