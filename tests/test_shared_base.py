"""The shared base of refactor batch 2 (code audit, 2026-11-26): ModedBehavior, CastBehavior
(copilot/micro/cast.py), DamageWatch (damage.py), FireExplainer (fire.py) and the small tools
(geometry.edge / gap / centroid, UnitView.life / hit_points, WORKERS, LOOPS_PER_SECOND)."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path

from fakes import Game, config, snapshot, unit

from copilot.lease.models import Command, IssuedCommand, Lease, OrderSnapshot
from copilot.macro.base import MacroBase
from copilot.micro.base import ModedBehavior
from copilot.micro.cast import CastBehavior
from copilot.micro.damage import DamageWatch, enemy_army, near, own_army
from copilot.micro.fire import FireExplainer
from copilot.micro.geometry import centroid, edge, gap
from copilot.races import get_race
from copilot.races.zerg_casts import AutoTransfuse
from copilot.snapshot import EffectView, OrderView, Snapshot, UnitView

ROOT = Path(__file__).resolve().parents[1]
CFG = config()
CAST = 3000  # a stand-in ability


# ------------------------------------------------------------------ the small tools


def test_life_hit_points_edge_and_centroid() -> None:
    stalker = unit(1, "STALKER", (50.0, 50.0), radius=0.625, health_max=80.0, shield=40.0,
                   health_percentage=0.5)  # fmt: skip
    assert stalker.life == 40.0 and stalker.hit_points == 80.0
    zealot = unit(2, "ZEALOT", (53.0, 54.0), radius=0.5)
    assert edge(stalker, zealot) == 5.0 - 0.625 - 0.5
    assert gap((0.0, 0.0), 1.0, (1.0, 0.0), 1.0) == -1.0 and edge(stalker, stalker) == 0.0
    assert centroid([(0.0, 0.0), (2.0, 4.0)]) == (1.0, 2.0)


def test_workers_and_loops_a_second_are_defined_once() -> None:
    """Outside the race files (theirs move in the second half): no copy of WORKERS or of
    22.4 loops a second; copilot/config.py and copilot/snapshot.py have the one."""
    copies = []
    for path in (ROOT / "copilot").rglob("*.py"):
        if "races" in path.parts or path.name in ("config.py", "snapshot.py"):
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(r"^\s*WORKERS\s*=", text, re.M) or re.search(r"=\s*22\.4\b", text):
            copies.append(path.name)
    assert copies == []


# ------------------------------------------------------------------ ModedBehavior


def test_a_moded_behavior_says_each_line_once_per_cooldown_and_counts_them() -> None:
    moded = ModedBehavior(CFG.macro.auto_cancel)
    first, later = snapshot(loop=100), snapshot(loop=101)
    assert moded.say("x", first) == "x" and moded.say("x", later) is None
    assert moded.lines == 1 and moded.remind(first) is None
    moded.unit_types = frozenset({"QUEEN"})  # the race files' name sets what it leases
    assert moded.lease_types == {"QUEEN"}


def test_workers_are_the_race_worker_and_leasable_what_it_leases() -> None:
    """The two meanings of the old unit_types, apart: Zerg's inject queens come from leasable
    (as workers() gave them while it was one attribute); workers() stays the drones."""
    game = Game(config({"game": {"race": "zerg"}}))
    inject = game.copilot.behaviors["auto_inject"]
    assert isinstance(inject, MacroBase) and inject.lease_types == {"QUEEN"}
    s = snapshot([unit(1, "DRONE", (50.0, 50.0)), unit(2, "QUEEN", (52.0, 50.0))])
    assert [u.tag for u in inject.workers(s)] == [1]
    assert [u.tag for u in inject.leasable(s)] == [2]


def test_a_race_may_give_a_cast_that_is_not_a_macro_behavior() -> None:
    """The registry takes a ModedBehavior: Zerg's casts are CastBehaviors, with their mode in
    the switchboard and no macro leases, as before."""
    game = Game(config({"game": {"race": "zerg"}}))
    transfuse = game.copilot.behaviors["auto_transfuse"]
    assert isinstance(transfuse, AutoTransfuse) and isinstance(transfuse, CastBehavior)
    assert not isinstance(transfuse, MacroBase)
    assert game.copilot.switches.mode("auto_transfuse") == "auto"
    ask = transfuse.request(30)
    assert not ask.macro and not ask.share and not ask.cast


# ------------------------------------------------------------------ CastBehavior


class Toy(CastBehavior):
    id = "toy"
    cast_id = CAST

    def __init__(self) -> None:
        super().__init__(CFG.macro.auto_cancel, get_race("zerg"))
        self.out: set[int] = set()

    def choose(self, snap: Snapshot) -> dict[int, Command]:
        return {u.tag: Command(CAST, target_tag=9) for u in snap.own.values() if u.energy >= 50}

    def landed(self, unit: UnitView, snap: Snapshot) -> bool:
        return unit.tag in self.out


def lease(tag: int) -> Lease:
    return Lease(tag, "toy", 40, 100, 200, OrderSnapshot(None), "prior")


def test_a_cast_is_sent_once_and_done_when_out_or_its_order_is_gone() -> None:
    toy = Toy()
    caster = unit(1, "QUEEN", (50.0, 50.0), energy=60.0)
    s = snapshot([caster], loop=100, step=10)
    asks = toy.find_triggers(s)
    assert [a.tag for a in asks] == [1] and "toy" in asks[0].reason
    held = lease(1)
    command = toy.step(caster, held, s)
    assert command == Command(CAST, target_tag=9) and toy.cast == 1 and 1 in toy.waiting
    held.last_issued = IssuedCommand(1, command, 100, 10)
    assert toy.step(caster, held, s) is None  # once
    casting = replace(caster, orders=(OrderView(CAST),))
    assert not toy.done(casting, held, snapshot([casting], loop=102, step=11))
    assert not toy.done(caster, held, snapshot([caster], loop=102, step=11))  # a step: wait
    assert toy.done(caster, held, snapshot([caster], loop=104, step=12))  # the order is gone
    assert 1 not in toy.waiting
    toy.out.add(1)  # one that can tell it landed: done from the step after the command
    again = lease(1)
    again.last_issued = IssuedCommand(1, command, 100, 10)
    assert toy.done(casting, again, snapshot([casting], loop=102, step=11))
    report = toy.report()
    assert report["cast"] == 1 and report["line"].startswith("toy: 1 casts")


def test_a_cast_never_sent_is_done_once_not_chosen() -> None:
    toy = Toy()
    tired = unit(1, "QUEEN", (50.0, 50.0), energy=10.0)
    s = snapshot([tired])
    assert toy.find_triggers(s) == [] and toy.done(tired, lease(1), s)


# ------------------------------------------------------------------ DamageWatch


def test_the_damage_watch_sees_hits_drops_and_skips_a_stim() -> None:
    marine = unit(1, "MARINE", (50.0, 50.0), health_max=45.0)
    watch, skips = DamageWatch(), DamageWatch(skip_self=True)
    for w in (watch, skips):
        w.observe(snapshot([marine], loop=100))
    hit = replace(marine, health_percentage=0.8)
    stimmed = replace(marine, health_percentage=0.8, buffs=frozenset({"STIMPACK"}))
    watch.observe(snapshot([hit], loop=102))
    skips.observe(snapshot([stimmed], loop=102))
    assert watch.hit_since(1, 102) and abs(watch.drops[1] - 9.0) < 1e-9
    assert not skips.hit_since(1, 100) and skips.drops == {}  # its own stim
    watch.observe(snapshot([hit], loop=102))  # the same loop: nothing new
    assert watch.any_hit([1], 102) and list(watch.watched) == [1]
    only = DamageWatch()
    only.observe(snapshot([marine], loop=100), [])  # not watched: no hit when it comes back
    only.observe(snapshot([hit], loop=102))
    assert not only.hit_since(1, 0)


def test_protoss_combat_passes_the_shared_ones_on() -> None:
    from copilot.races import protoss_combat

    assert protoss_combat.DamageWatch is DamageWatch and protoss_combat.near is near
    assert protoss_combat.own_army is own_army and protoss_combat.enemy_army is enemy_army


# ------------------------------------------------------------------ FireExplainer


def explainer() -> FireExplainer:
    c = CFG.behaviors.unseen_fire
    return FireExplainer(c.memory_s, c.explain_extra, c.explain_gone_radius, c.effect_radius)


def test_a_hit_is_explained_by_an_enemy_seen_one_gone_or_an_effect() -> None:
    c = CFG.behaviors.unseen_fire
    hurt = unit(1, "MARINE", (50.0, 50.0), radius=0.375)
    stalker = unit(900, "STALKER", (55.0, 50.0), radius=0.625, ground_range=6.0)
    seen = explainer()
    seen.remember(snapshot([hurt], [stalker], loop=100))
    assert seen.explained(hurt, snapshot([hurt], loop=100))
    far = explainer()
    far.remember(snapshot([hurt], [replace(stalker, position=(70.0, 50.0))], loop=100))
    assert not far.explained(hurt, snapshot([hurt], loop=100))
    gone = explainer()
    gone.remember(snapshot([hurt], loop=100))
    after = snapshot([hurt], loop=102, enemy_prev={901: (51.0, 50.0)})
    gone.remember(after)
    assert gone.explained(hurt, after)
    storm = EffectView("PSISTORMPERSISTENT", ((50.0 + c.effect_radius, 50.0),), 1.5, True)
    stormy = snapshot([hurt], loop=100, effects=[storm])
    fresh = explainer()
    fresh.remember(stormy)
    assert fresh.explained(hurt, stormy)


def test_a_seen_shooter_is_forgotten_after_memory_s() -> None:
    c = CFG.behaviors.unseen_fire
    hurt = unit(1, "MARINE", (50.0, 50.0))
    stalker = unit(900, "STALKER", (55.0, 50.0), radius=0.625, ground_range=6.0)
    e = explainer()
    e.remember(snapshot([hurt], [stalker], loop=100))
    later = 100 + round(c.memory_s * 22.4) + 2
    e.remember(snapshot([hurt], loop=later))
    assert e.seen == {} and not e.explained(hurt, snapshot([hurt], loop=later))
