"""The test audit's hollow checks (2026-11-25), each judged without SC2: a scenario that tested
nothing must not pass."""

from __future__ import annotations

from scenarios import banelings, logcheck, simtest
from scenarios.kite import KiteScenario
from scenarios.kite import Trial as KiteTrial
from scenarios.kite_amove import KiteAmoveScenario
from scenarios.storm import MARINES, MIN_SURVIVORS, StormScenario
from scenarios.storm import Trial as StormTrial
from scenarios.suite import EXIT_NOT_JUDGED


def storm(trials: list[StormTrial]) -> str:
    s = StormScenario("storm", len(trials))
    s.trials = trials
    return str(s.results()["verdict"])


def dodged(i: int, survivors: int = MARINES) -> StormTrial:
    return StormTrial(i, "storm", effect_loop=40, dodge_loop=40, frames=0.0, survivors=survivors)


def test_storm_fails_a_trial_without_the_effect() -> None:
    assert storm([dodged(0), dodged(1)]) == "PASS"
    missing = StormTrial(1, "storm", survivors=MARINES, no_effect=True)
    assert storm([dodged(0), missing]).startswith("FAIL (no storm in trials [2]")


def test_storm_fails_when_the_dodge_saves_too_few() -> None:
    # held marines with effect_dodge off: 0.33 of 8 lived; with it on 7.33 (2026-11-25)
    assert MIN_SURVIVORS > 1 and MIN_SURVIVORS < 7
    assert storm([dodged(0, 1), dodged(1, 0)]).startswith("FAIL (mean survivors 0.5")
    assert storm([dodged(0, 7), dodged(1, 8)]) == "PASS"


def test_storm_still_fails_a_late_dodge() -> None:
    late = StormTrial(0, "storm", effect_loop=40, dodge_loop=None, survivors=MARINES)
    assert storm([late]).startswith("FAIL (no dodge within")


def kite(plan: list[tuple[str, bool]], leases: list[int]) -> str:
    s = KiteScenario(plan)
    for i, ((name, on), n) in enumerate(zip(plan, leases, strict=True)):
        s.trials.append(KiteTrial(i, name, on, own_lost=1, enemy_lost=3, leases=n))
    return str(s.results()["verdict"])


def test_kite_compare_needs_kite_leases_where_it_kites() -> None:
    plan = [("stalkers_lings", True), ("stalkers_lings", False)]
    assert kite(plan, [6, 0]) == "PASS"
    assert "never leased a unit" in kite(plan, [0, 0])
    # out-ranged: kite must stay out, and no leases is right
    same = [("stalkers_stalkers", True), ("stalkers_stalkers", False)]
    assert kite(same, [0, 0]) == "PASS"


def test_kite_amove_without_a_cliff_fails() -> None:
    s = KiteAmoveScenario([])
    assert s.results()["verdict"] == "PASS"
    s.no_cliff = True
    assert "no cliff" in s.results()["verdict"]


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
