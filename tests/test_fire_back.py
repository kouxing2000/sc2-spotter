"""low_hp_retreat's fire_back (Steven, 2026-12-14: "让残血撤退的机枪兵边退边打"; deviation 290):
a hurt ground unit under the retreat fires one shot when its weapon is ready and an enemy is
already in its range, never a step toward it, then goes on back; below run_below it only runs.
Units by hand with the game data's numbers (marine range 5, radius 0.375; roach range 4, radius
0.625)."""

from __future__ import annotations

from typing import Any

import fakes
import pytest
from fakes import Game, config, lease, snapshot, unit
from pydantic import ValidationError

from copilot.config import with_overrides
from copilot.lease.models import ATTACK_ATTACK, MOVE_MOVE, STOP_STOP, Command
from copilot.micro.behaviors.kite import Kite
from copilot.micro.behaviors.low_hp_retreat import FIRE_INSIDE, LowHpRetreat
from copilot.micro.geometry import edge
from copilot.micro.registry import build_behaviors
from copilot.races import get_race
from copilot.snapshot import UnitView

CFG = config()
ARMY = [unit(t, pos=(44.0, 48.0 + t), ground_range=5.0) for t in (2, 3, 4)]  # behind, to the west


def retreat(**changes: Any) -> LowHpRetreat:
    cfg = CFG.behaviors.low_hp_retreat.model_copy(update=changes)
    return LowHpRetreat(cfg, CFG.threats, Kite(CFG.behaviors.kite, CFG.threats))


def hurt(hp: float = 0.3, cooldown: float = 0.0, **kw: Any) -> UnitView:
    """A hurt marine at (50, 50), its weapon ready in `cooldown` game loops."""
    return fakes.marine(1, (50.0, 50.0), hp, weapon_cooldown=cooldown, **kw)


def roach(tag: int, gap: float, hp: float = 1.0, y: float = 50.0) -> UnitView:
    """A roach east of the marine, `gap` edge to edge (marine 0.375 + roach 0.625)."""
    return unit(
        tag,
        "ROACH",
        pos=(50.0 + gap + 1.0, y),
        radius=0.625,
        ground_range=4.0,
        speed=3.15,
        health_max=145.0,
        health_percentage=hp,
    )


def step(r: LowHpRetreat, me: UnitView, *enemies: UnitView) -> Command | None:
    return r.step(me, lease("low_hp_retreat"), snapshot([me, *ARMY], list(enemies)))


def test_the_defaults_and_the_switch_in_the_config() -> None:
    c = CFG.behaviors.low_hp_retreat
    assert c.fire_back and c.run_below == 0.0 and c.hp_threshold == 0.35  # deviation 293
    assert c.run_below < c.hp_threshold
    with pytest.raises(ValidationError):
        with_overrides(CFG, {"behaviors": {"low_hp_retreat": {"run_below": 0.4}}})
    assert CFG.behaviors.auto_join.min_health == c.hp_threshold  # nobody sent back in (below)


def test_it_fires_when_ready_with_an_enemy_in_range_then_goes_on_back() -> None:
    r = retreat()
    target = roach(900, 4.0)
    assert edge(hurt(), target) == pytest.approx(4.0)
    shot = step(r, hurt(), target)
    assert shot == Command(ATTACK_ATTACK, target_tag=900)
    # the shot is out (the weapon cooling down): the move back, as without fire_back
    back = step(r, hurt(cooldown=10.0), target)
    assert back is not None and back.ability_id == MOVE_MOVE and back.target_point is not None
    assert back.target_point[0] < 44.0  # behind the army, away from the roach
    assert back == step(retreat(fire_back=False), hurt(), target)


def test_ready_means_kites_ready_loops() -> None:
    ready = CFG.behaviors.kite.ready_loops
    r = retreat()
    assert step(r, hurt(cooldown=ready), roach(900, 4.0)) == Command(ATTACK_ATTACK, target_tag=900)
    moved = step(r, hurt(cooldown=ready + 1.0), roach(900, 4.0))
    assert moved is not None and moved.ability_id == MOVE_MOVE


def test_the_shot_goes_to_the_weakest_in_range() -> None:
    r = retreat()
    strong, weak = roach(900, 3.0, hp=1.0, y=49.0), roach(901, 4.2, hp=0.4, y=51.5)
    far_weaker = roach(902, 7.0, hp=0.1, y=52.0)  # weaker still, out of range: not it
    assert step(r, hurt(), strong, weak, far_weaker) == Command(ATTACK_ATTACK, target_tag=901)


def test_it_never_walks_toward_an_enemy_to_shoot() -> None:
    """A target past our range minus FIRE_INSIDE is not attacked (an attack would walk the unit
    toward it): it goes on back."""
    r = retreat()
    for gap in (5.0 - FIRE_INSIDE + 0.05, 5.0, 5.8):
        command = step(r, hurt(), roach(900, gap))
        assert command is not None and command.ability_id == MOVE_MOVE, gap
        assert command.target_point is not None and command.target_point[0] < 50.0


def test_below_run_below_it_only_runs() -> None:
    run_below = 0.15  # the tier as it was (deviation 291); the default is 0 (293)
    r = retreat(run_below=run_below)
    assert step(r, hurt(hp=run_below), roach(900, 4.0)) == Command(ATTACK_ATTACK, target_tag=900)
    command = step(r, hurt(hp=run_below - 0.01), roach(900, 4.0))
    assert command is not None and command.ability_id == MOVE_MOVE


def test_the_switch_off_and_flyers_only_run() -> None:
    target = roach(900, 4.0)
    off = step(retreat(fire_back=False), hurt(), target)
    assert off is not None and off.ability_id == MOVE_MOVE
    bare = LowHpRetreat(CFG.behaviors.low_hp_retreat, CFG.threats)  # no kite helpers
    plain = step(bare, hurt(), target)
    assert plain is not None and plain.ability_id == MOVE_MOVE
    banshee = unit(1, "BANSHEE", pos=(50.0, 50.0), ground_range=6.0, is_flying=True)
    assert not retreat().fights_back(banshee)


def test_the_trigger_and_done_are_as_before() -> None:
    """fire_back changes the step only: the lease starts below hp_threshold, as before."""
    r = retreat()
    near = roach(900, 4.0)
    assert [q.tag for q in r.find_triggers(snapshot([hurt(), *ARMY], [near]))] == [1]
    assert r.find_triggers(snapshot([hurt(hp=0.4), *ARMY], [near])) == []
    assert r.find_triggers(snapshot([hurt(), *ARMY], [roach(900, 6.5)])) == []
    assert r.done(hurt(), lease("low_hp_retreat"), snapshot([hurt()], [roach(900, 6.1)]))


def test_a_target_the_game_refused_is_not_shot_again_by_either() -> None:
    kite = Kite(CFG.behaviors.kite, CFG.threats)
    r = LowHpRetreat(CFG.behaviors.low_hp_retreat, CFG.threats, kite)
    r.note_refused_target(900, "CantTargetInvulnerableUnits", 100)
    snap = snapshot([hurt(), *ARMY], [roach(900, 4.0)], loop=110)
    command = r.step(hurt(), lease("low_hp_retreat"), snap)
    assert command is not None and command.ability_id == MOVE_MOVE
    assert kite.refused.get(900, -1) >= 110  # kite's memory, shared


def test_the_registry_gives_the_retreat_its_kite() -> None:
    built = build_behaviors(CFG.for_race(), get_race("terran"))
    retreat_built = built["low_hp_retreat"]
    assert isinstance(retreat_built, LowHpRetreat) and retreat_built.kite is built["kite"]


def test_in_the_pipeline_one_shot_then_the_move_back_then_no_rejoin() -> None:
    """The whole loop: the lease's attack while the weapon is ready, its move once the shot is
    out; after the retreat ends (done: the roach beyond its range + 2) the marine, still below
    hp_threshold, is not sent back in by auto_join (min_health 0.35, the trigger: no back and
    forth), while the healthy idle ones near it are. (kite may still kite it, as before: kite
    is not changed.)"""
    game = Game()
    me = hurt()
    healthy = fakes.marine(5, (49.0, 47.0))
    game.add(me, healthy, *ARMY)
    game.add_enemy(roach(900, 4.0))
    _, sent = game.tick()
    assert game.copilot.manager.leases[1].behavior == "low_hp_retreat"
    assert (1, Command(ATTACK_ATTACK, target_tag=900)) in sent
    game.own[1] = fakes.marine(1, (50.0, 50.0), 0.3, weapon_cooldown=12.0)
    _, sent = game.tick()
    assert [c.ability_id for t, c in sent if t == 1] == [MOVE_MOVE]
    # the marine got back: the roach 8 away (edge 7: beyond its range + 2, and beyond ours + 1,
    # the trigger), within auto_join's join_radius (12); the retreat ends
    game.own[1] = fakes.marine(1, (47.0, 50.0), 0.3, weapon_cooldown=0.0)
    _, sent = game.tick()
    assert (1, STOP_STOP) in {(t, c.ability_id) for t, c in sent}
    assert 1 not in game.copilot.manager.leases
    for _ in range(int(CFG.lease.cooldown_s * 22.4 / game.step_loops) + 3):
        game.tick()  # past the lease cooldown: auto_join could take it now (kite may: as before)
    joined = {
        e["tag"]
        for e in game.telemetry.of("lease")
        if e.get("behavior") == "auto_join" and e.get("event") == "acquire"
    }
    assert joined >= {2, 3, 4} and 1 not in joined  # the healthy idle ones join, not it


def test_by_default_it_fires_at_any_life() -> None:
    """Steven, 2026-12-14 ("drop it, try the small change"; deviation 293): nearly dead: fires."""
    command = step(retreat(), hurt(hp=0.05), roach(900, 4.0))
    assert command == Command(ATTACK_ATTACK, target_tag=900)
