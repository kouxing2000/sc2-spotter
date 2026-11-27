"""The coach split (the code audit's first batch, structure only): SaidLog, the rules' modules
behind Coach's forwards, Coach.set_rule. No SC2."""

from __future__ import annotations

import inspect
from types import SimpleNamespace

from fakes import Game, config

from copilot.coach import economy, rules_build, rules_production, rules_supply
from copilot.coach.rules import Coach
from copilot.coach.said import SaidLog
from copilot.races.zerg_coach import ZergCoach


def test_said_log_counts_times_and_last_by_kind_and_key() -> None:
    log = SaidLog()
    assert log.times("behind", 3) == 0 and log.last("behind", 3) == float("-inf")
    assert not log.has("behind", 3)
    log.said("behind", 3, 10.0)
    log.said("behind", 3, 25.0)
    log.said("low", 3, 12.0)  # another kind, the same key
    assert log.times("behind", 3) == 2 and log.last("behind", 3) == 25.0 and log.has("low", 3)
    log.forget("behind")
    assert not log.has("behind", 3) and log.has("low", 3)


def test_every_moved_rule_is_a_forward_on_coach() -> None:
    """Each module function has a Coach method of its name that calls it (a race coach still
    overrides the method)."""
    for module in (economy, rules_supply, rules_build, rules_production):
        names = [n for n, f in inspect.getmembers(module, inspect.isfunction)]
        for name in names:
            if getattr(module, name).__module__ != module.__name__:
                continue  # imported, not moved
            method = getattr(Coach, name, None) or getattr(Coach, f"_{name}", None)
            if method is None and name == "producer_ready":
                method = Coach._can_make
            assert method is not None, (module.__name__, name)
            assert f"{module.__name__.rsplit('.', 1)[1]}." in inspect.getsource(method), name


def test_the_zerg_coach_still_overrides_its_rules() -> None:
    for name in ("_idle_production", "_worker_idle", "_energy_ready", "_show_make", "_fired"):
        assert getattr(ZergCoach, name) is not getattr(Coach, name), name


def test_every_races_coach_says_a_behaviors_tell_first_line() -> None:
    """TellFirst is the shared coach's (copilot/coach/tell.py): a behavior's tell asks, any race's
    coach says the line in that step at TELL_PRIORITY, even between its evaluations."""
    from fakes import snapshot

    from copilot.coach.tell import TELL_PRIORITY, TellFirst

    for race in ("terran", "protoss"):
        coach = Game(config({"game": {"race": race}})).copilot.coach
        assert coach.tellers == []  # no behavior of these races has one
        tell = TellFirst("supply_blocked", wait_s=5.0, cooldown_s=30.0)
        coach.collect_tellers({"x": SimpleNamespace(tell=tell), "y": SimpleNamespace()})
        assert coach.tellers == [tell]
        coach._next_eval = 1e9  # no evaluation in this step: the line still comes
        snap = snapshot([], loop=100)
        tell.short(snap, 0)
        out = coach.step(snap)
        assert [(r.rule, r.priority) for r in out] == [("supply_blocked", TELL_PRIORITY)], race
        assert coach.tell_lines == 1 and tell.told == 1


def test_set_rule_switches_the_config_and_the_scout_with_it() -> None:
    coach = Game(config({"game": {"race": "protoss"}})).copilot.coach
    assert coach.scout is not None and coach.cfg.scout.enabled
    coach.set_rule("scout", False)
    assert coach.scout is None and not coach.cfg.scout.enabled
    coach.set_rule("scout", True)
    assert coach.scout is not None and coach.cfg.scout.enabled
    coach.set_rule("gas_more", False)
    assert not coach.cfg.gas_more.enabled
