"""The Zerg fights on the trial rig (scenarios/zerg_fight.py FightSpec), without SC2."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from scenarios import zerg_fight as zf
from scenarios.trials import TrialRig


def finished(fight: zf.Fight, compare: bool, casts: list[int], main: list[float]) -> TrialRig:
    """A rig whose trials ran: each one's casts and its `main` number, in plan order."""
    rig = TrialRig(zf.FightSpec(fight, compare))
    for i, ((on, kind), n, value) in enumerate(zip(rig.spec.plan, casts, main, strict=True)):
        measures = {key: 0.0 for key in zf.MEASURES}
        measures.update({"casts": float(n), fight.main: value})
        rig.trials.append(zf.FightTrial(i, on, kind, own=[1], enemies=[2], measures=measures))
    rig.finished = True
    return rig


def test_the_plan_is_the_fights_trials_a_side() -> None:
    assert zf.FightSpec(zf.TRANSFUSE, True).plan == [(True, ""), (False, "")] * 3
    assert zf.FightSpec(zf.BILE, False).plan == [(True, "")] * 2
    spec = zf.FightSpec(zf.LURKER, True)
    assert (spec.name, spec.behavior, spec.switch_at, spec.duration_s) == (
        "zerg_lurker",
        "auto_deploy",
        "setup",
        zf.FIGHT_S,
    )
    assert "unseen_fire" in spec.micro_off and "kite" in spec.micro_off


def test_a_fight_ends_only_after_a_step_of_it() -> None:
    """The step that finds the opponent's units is not one of the fight: nothing is counted
    yet (the first run on the rig ended every trial there, all units 'lost')."""
    spec = zf.FightSpec(zf.LURKER, True)
    rig, bot, trial = TrialRig(spec), SimpleNamespace(), zf.FightTrial(0, True, enemies=[5])
    assert not spec.done(rig, bot, trial, 0.1)  # type: ignore[arg-type]
    spec._fought, spec._own, spec._foes = True, [object()], [object()]  # type: ignore[list-item]
    assert not spec.done(rig, bot, trial, 0.2)  # type: ignore[arg-type]
    spec._foes = []
    assert spec.done(rig, bot, trial, 0.3)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("casts", "main", "failed"),
    [
        ([1, 0, 2, 0], [8.0, 0.0, 7.0, 1.0], []),
        ([1, 0, 0, 0], [8.0, 0.0, 7.0, 1.0], ["on_casts"]),  # an on trial never cast
        ([1, 1, 1, 0], [8.0, 0.0, 7.0, 1.0], ["off_never"]),  # off cast
        ([1, 0, 1, 0], [1.0, 8.0, 0.0, 7.0], ["main_no_worse"]),  # fewer marines died on
    ],
)
def test_the_verdict_and_the_value_rows(
    casts: list[int], main: list[float], failed: list[str]
) -> None:
    fight = zf.Fight(  # LURKER with 2 trials a side: foes_lost is higher-better
        **{**zf.LURKER.__dict__, "trials": 2}
    )
    rig = finished(fight, True, casts, main)
    report = rig.report(None)
    assert [k for k, ok in report["ok"].items() if not ok] == failed
    assert report["verdict"] == ("PASS" if not failed else "FAIL: " + "; ".join(failed))
    rows = {r["what"]: r for r in report["value_rows"]}
    assert set(rows) == {"own value lost", "own lost", "foes lost"}
    assert rows["foes lost"]["better"] == "higher"


def test_without_compare_no_value_rows_and_targets_only_with_targets() -> None:
    rig = finished(zf.BILE, False, [1, 1], [2.0, 3.0])
    assert rig.report(None)["value_rows"] == []
    rig = finished(zf.BILE, True, [1, 0, 1, 0], [2.0, 0.0, 3.0, 0.0])
    whats = [r["what"] for r in rig.report(None)["value_rows"]]
    assert whats == ["own value lost", "own lost", "foes lost", "targets lost"]
