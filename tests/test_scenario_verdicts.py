"""The test audit's hollow checks (2026-11-25), each judged without SC2: a scenario that tested
nothing must not pass."""

from __future__ import annotations

from scenarios import banelings, logcheck, simtest
from scenarios.kite import KiteSpec, KiteTrial
from scenarios.kite_amove import KiteAmoveSpec
from scenarios.lowhp import LowHpSpec, LowHpTrial
from scenarios.storm import MARINES, MIN_SURVIVORS, StormSpec, StormTrial
from scenarios.suite import EXIT_NOT_JUDGED
from scenarios.trials import Trial, TrialRig


def verdict_of(spec: object, trials: list[Trial]) -> str:
    """A finished game of `spec` (scenarios/trials.py) with these trials: its verdict."""
    rig = TrialRig(spec)  # type: ignore[arg-type]
    rig.trials = list(trials)
    rig.finished = True
    return str(rig.report(None)["verdict"])


def storm(trials: list[StormTrial]) -> str:
    return verdict_of(StormSpec("storm", len(trials)), list(trials))


def dodged(i: int, survivors: int = MARINES) -> StormTrial:
    return StormTrial(
        index=i, on=True, effect_loop=40, dodge_loop=40, frames=0.0, survivors=survivors
    )


def test_storm_fails_a_trial_without_the_effect() -> None:
    assert storm([dodged(0), dodged(1)]) == "PASS"
    missing = StormTrial(index=1, on=True, survivors=MARINES, no_effect=True)
    assert storm([dodged(0), missing]).startswith("FAIL: no storm in trials [2]")


def test_storm_fails_when_the_dodge_saves_too_few() -> None:
    # held marines with effect_dodge off: 0.33 of 8 lived; with it on 7.33 (2026-11-25)
    assert MIN_SURVIVORS > 1 and MIN_SURVIVORS < 7
    assert storm([dodged(0, 1), dodged(1, 0)]).startswith("FAIL: mean survivors 0.5")
    assert storm([dodged(0, 7), dodged(1, 8)]) == "PASS"


def test_storm_still_fails_a_late_dodge() -> None:
    late = StormTrial(index=0, on=True, effect_loop=40, dodge_loop=None, survivors=MARINES)
    assert storm([late]).startswith("FAIL: no dodge within")


def kite(plan: list[tuple[str, bool]], leases: list[int]) -> str:
    trials: list[Trial] = [
        KiteTrial(index=i, on=on, kind=name, own_lost=1, enemy_lost=3, leases=n)
        for i, ((name, on), n) in enumerate(zip(plan, leases, strict=True))
    ]
    return verdict_of(KiteSpec([(on, name) for name, on in plan]), trials)


def test_kite_compare_needs_kite_leases_where_it_kites() -> None:
    plan = [("stalkers_lings", True), ("stalkers_lings", False)]
    assert kite(plan, [6, 0]) == "PASS"
    assert "never leased a unit" in kite(plan, [0, 0])
    # out-ranged: kite must stay out, and no leases is right
    same = [("stalkers_stalkers", True), ("stalkers_stalkers", False)]
    assert kite(same, [0, 0]) == "PASS"


def test_kite_amove_without_a_cliff_fails() -> None:
    s = KiteAmoveSpec([])
    assert verdict_of(s, []) == "PASS"
    s.no_cliff = True
    assert "no cliff" in verdict_of(s, [])


def test_logcheck_judges_false_not_none() -> None:
    assert logcheck.judge({"log_written": True, "typed_at": 3.0, "log_mark": None}) == "PASS"
    assert logcheck.judge({"log_written": False, "summary_mark": False}) == (
        "FAIL: log_written, summary_mark"
    )


def test_banelings_without_a_control_group_is_not_judged() -> None:
    assert banelings.exit_code("PASS", None) == 0
    assert banelings.exit_code("DRILL (judged by the human)", None) == 0
    assert banelings.exit_code("RAN (no control group)", None) == EXIT_NOT_JUDGED
    assert banelings.exit_code("FAIL", None) == 1
    assert banelings.exit_code("PASS", "SC2 crashed") == 1


def test_simtest_strict_fails_on_any_mark() -> None:
    marked = {"marks": [{"rule": "supply_block"}]}
    assert simtest.exit_code(marked, None, strict=False) == 0
    assert simtest.exit_code(marked, None, strict=True) == 1
    assert simtest.exit_code({"marks": []}, None, strict=True) == 0
    assert simtest.exit_code({"marks": []}, "error", strict=False) == 1


def lowhp_trial(i: int, on: bool = True, **kw: object) -> LowHpTrial:
    values: dict[str, object] = {
        "behavior": "low_hp_retreat" if on else None,
        "start_loop": 100,
        "end_loop": 144,
        "duration_loops": 44,
        "max_loops": 45,
        "start_enemy_distance": 6.6,
        "end_enemy_distance": 7.9,
        "victim_lived": True,
        "group_lost": 0,
        "victim_damage": 0.0,
        **kw,
    }
    return LowHpTrial(index=i, on=on, **values)  # type: ignore[arg-type]


def test_lowhp_allows_one_step_past_the_lease_limit() -> None:
    """The scenario sees a lease end a step after the manager released it (2026-11-27: let go
    after 44 loops of 45, measured 46)."""
    spec = LowHpSpec("lowhp", 1)
    assert spec._judge(lowhp_trial(0, duration_loops=46, step_loops=2))
    assert spec._judge(lowhp_trial(0, duration_loops=47, step_loops=2))
    assert not spec._judge(lowhp_trial(0, duration_loops=48, step_loops=2))


def test_lowhp_a_victim_killed_as_the_first_target_is_left_to_the_averages() -> None:
    """Killed under the behavior's lease: passes when it was the group's unit nearest the enemy
    (its first target: three marines' first shots take its 13.5 life), fails otherwise."""
    spec = LowHpSpec("lowhp", 1)
    first = lowhp_trial(0, end_loop=None, duration_loops=None, died=True, victim_rank=0)
    behind = lowhp_trial(0, end_loop=None, duration_loops=None, died=True, victim_rank=2)
    assert spec._judge(first) and not spec._judge(behind)
    never = lowhp_trial(0, behavior=None, end_loop=None, duration_loops=None, died=True)
    assert not spec._judge(never)  # not taken by the behavior at all


def test_lowhp_compare_needs_the_victim_alive_in_most_on_trials() -> None:
    def run(lived_on: list[bool], lived_off: list[bool]) -> str:
        spec = LowHpSpec("lowhp", len(lived_on), compare=True)
        trials: list[Trial] = []
        for i, (a, b) in enumerate(zip(lived_on, lived_off, strict=True)):
            trials += [
                lowhp_trial(2 * i, victim_lived=a),
                lowhp_trial(2 * i + 1, False, victim_lived=b),
            ]
        for t in trials:
            assert isinstance(t, LowHpTrial)
            t.ok = spec._judge(t)
        return verdict_of(spec, trials)

    assert run([True] * 4 + [False], [True, False] * 2 + [True]) == "PASS"  # 0.8 vs 0.6
    assert run([True] * 3 + [False] * 2, [False] * 5).startswith("FAIL: the victim lived in 0.6")
    assert run([True] * 4 + [False], [True] * 5).startswith("FAIL: the victim lived less")
