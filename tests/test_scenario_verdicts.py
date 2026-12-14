"""The test audit's hollow checks (2026-11-25), each judged without SC2: a scenario that tested
nothing must not pass."""

from __future__ import annotations

from scenarios import banelings, logcheck, simtest
from scenarios.kite import KiteSpec, KiteTrial
from scenarios.kite_amove import FIGHT_S, KiteAmoveSpec, KiteAmoveTrial, amove_plan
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


def kite(
    plan: list[tuple[str, bool]], leases: list[int], strays: list[list[str]] | None = None
) -> str:
    trials: list[Trial] = [
        KiteTrial(index=i, on=on, kind=name, own_lost=1, enemy_lost=3, leases=n, strays=s)
        for i, ((name, on), n, s) in enumerate(
            zip(plan, leases, strays or [[] for _ in plan], strict=True)
        )
    ]
    return verdict_of(KiteSpec([(on, name) for name, on in plan]), trials)


def test_kite_compare_needs_kite_leases_where_it_kites() -> None:
    plan = [("stalkers_lings", True), ("stalkers_lings", False)]
    assert kite(plan, [6, 0]) == "PASS"
    assert "never leased a unit" in kite(plan, [0, 0])
    # out-ranged: kite must stay out, and no leases is right
    same = [("stalkers_stalkers", True), ("stalkers_stalkers", False)]
    assert kite(same, [0, 0]) == "PASS"
    assert "kite leased 1 units" in kite(same, [1, 0])


def test_kite_leases_in_a_trial_a_stray_came_into_do_not_count() -> None:
    """The nightly of 2026-12-01: the computer's drone came into a stalkers_stalkers trial and
    kite rightly kited it; that trial's leases are not kite leasing in stalkers_stalkers."""
    same = [("stalkers_stalkers", True), ("stalkers_stalkers", True)]
    assert kite(same, [1, 0], [["DRONE"], []]) == "PASS"
    assert "kite leased 2 units" in kite(same, [1, 2], [["DRONE"], []])
    # where kite must kite, every lease counts as before (strays are common late in the game)
    plan = [("stalkers_lings", True), ("stalkers_lings", False)]
    assert kite(plan, [3, 0], [["DRONE"], []]) == "PASS"


def test_kite_amove_without_a_cliff_fails() -> None:
    s = KiteAmoveSpec([])
    assert verdict_of(s, []) == "PASS"
    s.no_cliff = True
    assert "no cliff" in verdict_of(s, [])


def test_kite_amove_judges_kite_not_how_long_the_fight_took() -> None:
    """t-arena --only join,kite_amove, 2026-12-14 (deviation 286): trial 6's fight had one
    marine and one roach left at 20 s (the last death 20.2 s in) and failed as "timed out",
    decided by the random state the part before left. A fight watched to FIGHT_S is a whole
    trial; one where nobody died in it is no fight (or kite stepping back forever)."""
    plan = amove_plan(["idle", "amove"], 1)

    def fight(i: int, kind: str, lost: int, killed: int, still: bool) -> KiteAmoveTrial:
        return KiteAmoveTrial(
            index=i,
            on=True,
            kind=kind,
            own_lost=lost,
            enemy_lost=killed,
            leases=5,
            still_fighting=still,
        )

    trials = [fight(0, "idle", 6, 2, False), fight(1, "amove", 5, 2, True)]
    trials += [fight(2, "idle", 6, 1, False), fight(3, "amove", 6, 2, False)]
    assert verdict_of(KiteAmoveSpec(plan), list(trials)) == "PASS"
    trials[3] = fight(3, "amove", 0, 0, True)
    verdict = verdict_of(KiteAmoveSpec(plan), list(trials))
    assert verdict == f"FAIL: trial 4 (amove): nobody died in {FIGHT_S:g} s"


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


# ---------------------------------------------------------------- march, support_safety
# On scenarios/trials.py since refactor batch 2 (2026-11-27; they were protoss_casts' CastRig):
# the old rig's loop and switches, the same checks.


def measured(i: int, on: bool, **measures: float) -> Trial:
    return Trial(index=i, on=on, acquires=3 if on else 0, measures=dict(measures))


def test_march_and_support_safety_keep_the_old_rigs_loop() -> None:
    from scenarios.common import OTHER_MICRO
    from scenarios.march import DURATION_S as MARCH_S
    from scenarios.march import MarchSpec
    from scenarios.support_safety import DURATION_S as SAFETY_S
    from scenarios.support_safety import SafetySpec

    for spec, other, duration in (
        (MarchSpec([(True, ""), (False, "")]), "support_safety", MARCH_S),
        (SafetySpec([(True, ""), (False, "")]), "march", SAFETY_S),
    ):
        assert (spec.gap_style, spec.switch_at, spec.group_off, spec.micro_only) == (
            "next",
            "run",
            False,
            True,
        )
        assert spec.micro_off == (*OTHER_MICRO, other) and spec.race == "terran"
        assert (spec.settle_s, spec.cleanup_s, spec.seed) == (1.0, 1.0, 1)
        # the old run_spec's limit: 30 + (settle + duration + cleanup + 2) a trial
        assert spec.game_limit_s() == int(30 + (1.0 + duration + 1.0 + 2.0) * 2)


def test_march_needs_the_units_kept_together_and_no_more_lost() -> None:
    from scenarios.march import MarchSpec

    plan = [(True, ""), (False, "")]
    kept = dict(hellions_lost=1.0, medivacs_lost=0.0)
    good = [measured(0, True, ahead_s=2.0, **kept), measured(1, False, ahead_s=10.0, **kept)]
    assert verdict_of(MarchSpec(plan), good) == "PASS"
    ahead = [measured(0, True, ahead_s=8.0, **kept), measured(1, False, ahead_s=10.0, **kept)]
    assert "not kept together" in verdict_of(MarchSpec(plan), ahead)
    lost = [
        measured(0, True, ahead_s=2.0, hellions_lost=3.0, medivacs_lost=0.0),
        measured(1, False, ahead_s=10.0, **kept),
    ]
    assert "hellions_lost 3.0 with it on" in verdict_of(MarchSpec(plan), lost)
    never = [measured(0, True, ahead_s=2.0, **kept), measured(1, False, ahead_s=10.0, **kept)]
    never[0].acquires = 0
    assert "march never held a unit" in verdict_of(MarchSpec(plan), never)


def test_support_safety_needs_safer_medivacs_near_the_marines() -> None:
    from scenarios.support_safety import SafetySpec

    plan = [(True, ""), (False, "")]

    def run(on: dict[str, float], off: dict[str, float]) -> str:
        return verdict_of(SafetySpec(plan), [measured(0, True, **on), measured(1, False, **off)])

    near = dict(from_marines=3.0)
    assert (
        run(
            dict(medivac_damage=10.0, in_reach_s=1.0, **near),
            dict(medivac_damage=60.0, in_reach_s=4.0, **near),
        )
        == "PASS"
    )
    assert "no safer" in run(
        dict(medivac_damage=50.0, in_reach_s=1.0, **near),
        dict(medivac_damage=60.0, in_reach_s=4.0, **near),
    )
    assert "ended away from the marines" in run(
        dict(medivac_damage=10.0, in_reach_s=1.0, from_marines=9.0),
        dict(medivac_damage=60.0, in_reach_s=4.0, **near),
    )
