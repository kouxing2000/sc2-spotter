"""The copilot's value report (scenarios/value.py) and `--assist all=off`, without SC2."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fakes import config

from scenarios import value


def write_run(folder: Path, name: str, files: dict[str, Any], lines: list[dict[str, Any]]) -> str:
    run = folder / f"run-{name}"
    run.mkdir(parents=True)
    for file, data in files.items():
        (run / file).write_text(json.dumps(data), encoding="utf-8")
    events = "\n".join(json.dumps(e) for e in lines)
    (run / "events.jsonl").write_text(events + "\n", encoding="utf-8")
    log = folder / f"{name}.log"
    log.write_text(f"noise\n[copilot] run folder: {run}\n", encoding="utf-8")
    return str(log)


def game(folder: Path, name: str, blocked: float, workers: int, result: str = "Tie") -> dict:
    """A 10-minute game: `blocked` s supply blocked, `workers` at 5:00."""
    sim = {
        "end": {"army_value": 1000.0 + workers},
        "end_s": 600.0,
        "actions": 300 if "-off-" in name else 200,
        "worker_idle_production_s": blocked / 2,
        "army_idle_production_s": 30.0,
        "player_idle_banked_s": 5.0 if "-on-" in name else 50.0,
        "idle_worker_s": blocked / 4,
        "imbalance_s": 0.0 if "-on-" in name else 40.0,
        "gas_wait_s": 10.0,
        "workers_at": {"180": 20, "300": workers, "480": workers + 10},
    }
    ledger = {"issued": 0 if "-off-" in name else 500, "refused": 0, "refused_by_game": {}}
    summary = {
        "result": result,
        "game_seconds": 600.0,
        "supply_blocked_s": blocked,
        "economy": {"mean_bank": [300.0, 100.0]},
        "ledger": ledger,
    }
    log = write_run(folder, name, {"simtest.json": sim, "summary.json": summary}, [])
    return {"name": name, "log": log}


def micro(folder: Path, name: str, data: dict[str, Any]) -> dict[str, str]:
    return {"name": name, "log": write_run(folder, name, {"scenario.json": data}, [])}


def test_the_report_puts_the_copilots_jobs_on_next_to_off(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    items = [
        game(tmp_path, "v-t-1v1-on-s1", 10.0, 30, "Victory"),
        game(tmp_path, "v-t-1v1-on-s2", 20.0, 32),
        game(tmp_path, "v-t-1v1-off-s1", 100.0, 30, "Defeat"),
        game(tmp_path, "v-t-1v1-off-s2", 120.0, 28),
        micro(
            tmp_path,
            "m-banelings",
            {"scenario": "banelings", "mean_survivors_on": 8.0, "mean_survivors_off": 3.0},
        ),
        micro(tmp_path, "m-storm", {"scenario": "storm", "effect": "storm", "compare": False}),
        {"name": "not-a-value-game", "log": str(tmp_path / "nothing.log")},
        {"name": "v-z-1v1-on-s1", "log": str(tmp_path / "nothing.log")},
    ]
    (tmp_path / "summary.json").write_text(json.dumps({"items": items}), encoding="utf-8")
    assert value.main([str(tmp_path)]) == 0
    data = json.loads((tmp_path / "value.json").read_text(encoding="utf-8"))
    terran = data["macro"]["terran 1v1"]
    assert terran["supply_blocked_s"] == {
        "on": 15.0,
        "off": 110.0,
        "verdict": "better",
        "games": [2, 2],
    }
    assert terran["workers_300"]["verdict"] == "better"  # 31 vs 29
    assert terran["army_idle_production_s"]["verdict"] == "same"
    assert terran["player_idle_banked_s"]["verdict"] == "better"
    assert terran["imbalance_s"]["verdict"] == "better"
    assert terran["copilot_commands"]["verdict"] == "-"  # counted, not judged
    assert terran["player_actions"] == {
        "on": 200.0,
        "off": 300.0,
        "verdict": "better",
        "games": [2, 2],
    }
    assert data["micro"] == [
        {
            "scenario": "banelings",
            "what": "marines alive (of 10)",
            "on": 8.0,
            "off": 3.0,
            "better": "higher",
            "verdict": "better",
            "run": str(tmp_path / "run-m-banelings"),
        }
    ]  # storm without --compare: no control, no row, so it is missing
    result = data["result"]["terran 1v1"]
    assert (result["on"]["wins"], result["off"]["losses"]) == (1, 1)
    assert data["missing"] == ["m-storm", "v-z-1v1-on-s1"]
    assert data["no_rows"] == ["m-storm"]
    out = capsys.readouterr().out
    assert "supply blocked (s): spotter 1v1 better (on 15, off 110" in out
    assert ", saved 100;" in out
    assert set(data["macro"]) == {"terran 1v1", "all 1v1"}  # by mode
    lines = out.splitlines()
    assert "NOT the measure" in lines[-6]
    assert lines[-3:] == [
        "no readable run for: v-z-1v1-on-s1",
        "",
        "ran, but no on/off row (value_rows) from: m-storm",
    ]
    assert (tmp_path / "value.txt").is_file()


def test_value_rows_are_the_one_format(tmp_path: Path) -> None:
    """scenario.json's `value_rows` is read for any scenario, ahead of its old fields; a row
    without `what` is left out, an unknown `better` not judged; an m- item whose rows have no
    on / off pair is missing (code audit, 2026-11-26)."""
    rows = [
        value.value_row("own lost", 0.0, 1.5, "lower"),
        value.value_row("foes lost", 8.0, 1.0, "higher", scenario="lurker vs marines"),
        {"on": 1.0, "off": 2.0, "better": "lower"},  # no what
        {"what": "odd", "on": 1.0, "off": 2.0, "better": "sideways"},
    ]
    data = {"scenario": "zerg_lurker", "value_rows": rows, "mean_survivors_on": 99.0}
    got = value.micro_rows(data, "run")
    assert [(r.scenario, r.what, r.on, r.off, r.verdict) for r in got] == [
        ("zerg_lurker", "own lost", 0.0, 1.5, "better"),
        ("lurker vs marines", "foes lost", 8.0, 1.0, "better"),
        ("zerg_lurker", "odd", 1.0, 2.0, "-"),
    ]
    # banelings writes value_rows now: they, not its old fields
    banes = {"scenario": "banelings", "mean_survivors_on": 8.0, "mean_survivors_off": 3.0}
    new = {**banes, "value_rows": [value.value_row("units alive of 10", 7.0, 2.0, "higher")]}
    assert [r.what for r in value.micro_rows(banes)] == ["marines alive (of 10)"]
    assert [r.what for r in value.micro_rows(new)] == ["units alive of 10"]
    with pytest.raises(ValueError, match="better is one of"):
        value.value_row("x", 1.0, 2.0, "more")
    one_side = {"scenario": "zerg_bile", "value_rows": [value.value_row("x", 1.0, None, "lower")]}
    empty = {"scenario": "zerg_transfuse", "value_rows": []}  # run without --compare
    items = [
        micro(tmp_path, "m-lurker", data),
        micro(tmp_path, "m-bile", one_side),
        micro(tmp_path, "m-transfuse", empty),
        micro(tmp_path, "m-mule", {"scenario": "terran_mule", "verdict": "PASS"}),
    ]
    (tmp_path / "summary.json").write_text(json.dumps({"items": items}), encoding="utf-8")
    report = value.read_folder(tmp_path)
    assert report.missing == report.no_rows == ["m-bile", "m-transfuse", "m-mule"]
    assert {r.scenario for r in report.micro} == {"zerg_lurker", "lurker vs marines", "zerg_bile"}


# ---------------------------------------------------------------- every m- item gives a row


def fight(name: str) -> dict[str, Any]:
    """A finished --compare run of a Zerg fight (scenarios/zerg_fight.py, a spec of the trial
    rig), its own report."""
    from scenarios import zerg_fight as zf
    from scenarios.trials import TrialRig

    f = {"zerg_transfuse": zf.TRANSFUSE, "zerg_bile": zf.BILE, "zerg_lurker": zf.LURKER}[name]
    rig = TrialRig(zf.FightSpec(f, compare=True))
    for i, (on, kind) in enumerate(rig.spec.plan):
        lost = 0 if on else 2
        counts = {"own_lost": lost, "own_value_lost": 100 * lost, "casts": int(on)}
        measures = {key: float(counts.get(key, 0)) for key in zf.MEASURES}
        rig.trials.append(zf.FightTrial(i, on, kind, own=[1, 2], enemies=[3], measures=measures))
    rig.finished = True
    return rig.report(None)


def banelings() -> dict[str, Any]:
    from scenarios.banelings import BanelingsScenario, Trial

    s = BanelingsScenario([True, False] * 2)
    for i, (on, n) in enumerate(zip(s.plan, [6, 1, 7, 2], strict=True)):
        s.trials.append(Trial(index=i, split_on=on, survivors=n))
    return s.results()


def zerg_deploy() -> dict[str, Any]:
    from scenarios.trials import TrialRig
    from scenarios.zerg_deploy import DeploySpec, DeployTrial

    rig = TrialRig(DeploySpec(compare=True))
    rig.trials = [
        DeployTrial(1, True, "lurkers", from_point=[1.5, 2.5]),
        DeployTrial(2, False, "lurkers", from_point=[16.0, 16.2]),
    ]
    rig.finished = True
    return rig.report(None)


def trials_run(spec: Any, measures: tuple[str, ...]) -> dict[str, Any]:
    """A finished --compare run of a scenarios/trials.py spec, its rig's own report: each
    planned trial measured (on 1.0, off 2.0)."""
    from scenarios.trials import TrialRig

    rig = TrialRig(spec)
    for i, (on, kind) in enumerate(spec.plan):
        trial = spec.trial_type(index=i, on=on, kind=kind)
        trial.measures = {key: 1.0 if on else 2.0 for key in measures}
        rig.trials.append(trial)
    rig.finished = True
    return rig.report(None)


def terran(name: str) -> dict[str, Any]:
    """The Terran skill scenarios (specs of scenarios/trials.py) and what each measures."""
    from scenarios import terran_deploy, terran_mule, terran_scan, terran_siege, terran_stim

    specs: dict[str, tuple[Any, tuple[str, ...]]] = {
        "terran_mule": (terran_mule.MuleSpec, ("collected",)),
        "terran_scan": (terran_scan.ScanSpec, ("mine_killed", "survivors")),
        "terran_stim": (terran_stim.StimSpec, ("kill_s", "survivors")),
        "terran_siege": (terran_siege.SiegeSpec, ("tank_life", "roaches_killed", "tanks_alive")),
        "terran_deploy": (terran_deploy.DeploySpec, ("near_b", "redeploy_s")),
    }
    spec, measures = specs[name]
    return trials_run(spec(trials=1, compare=True), measures)


def shared(name: str) -> dict[str, Any]:
    """The shared micro scenarios (specs of scenarios/trials.py since the code audit's second
    batch) and what each measures."""
    from scenarios import kite, lowhp, march, storm, support_safety

    if name == "march":
        spec = march.MarchSpec(march.alternating(1, True))
        return trials_run(spec, ("ahead_s", "hellions_lost", "medivac_damage"))
    if name == "support_safety":
        spec = support_safety.SafetySpec(support_safety.alternating(1, True))
        return trials_run(spec, ("medivac_damage", "in_reach_s", "from_marines"))
    if name == "kite_amove":  # cliff (unseen_fire on) against cliff_off
        from scenarios.kite_amove import KiteAmoveSpec, KiteAmoveTrial, amove_plan
        from scenarios.trials import TrialRig

        rig = TrialRig(KiteAmoveSpec(amove_plan(["cliff", "cliff_off"], 1)))
        for i, (on, kind) in enumerate(rig.spec.plan):
            lost, taken = (0, 40.0) if on else (3, 200.0)
            trial = KiteAmoveTrial(index=i, on=on, kind=kind, own_lost=lost, damage_taken=taken)
            rig.trials.append(trial)
        rig.finished = True
        return rig.report(None)
    if name == "storm":
        return trials_run(storm.StormSpec("storm", 1, compare=True), ("survivors",))
    if name in ("lowhp", "blink"):
        measures = ("victim_lived", "group_lost", "victim_damage")
        return trials_run(lowhp.LowHpSpec(name, 1, compare=True), measures)
    plan = kite.kite_plan(["stalkers_lings"], 1, compare=True)
    return trials_run(kite.KiteSpec(plan), ("own_lost", "damage_taken"))


def prismatic() -> dict[str, Any]:
    """protoss_prismatic (a spec of scenarios/trials.py, 2026-11-29): roaches killed sooner."""
    from scenarios.protoss_prismatic import ARMORED, LIGHT, PrismaticSpec
    from scenarios.trials import alternating

    spec = PrismaticSpec([*alternating(1, True, ARMORED), (True, LIGHT)], 14.3)
    return trials_run(spec, ("kill_s", "damage_5s", "aligned", "order_kept", "buff_s"))


def pair(on: float = 1.0, off: float = 2.0) -> dict[str, float]:
    return {"on": on, "off": off}


def casts(name: str) -> dict[str, Any]:
    """The shape the Protoss casts and march / support_safety write (CASTS: compare -> trial
    kind -> measure -> on / off)."""
    shape: dict[str, dict[str, Any]] = {}
    for kind, key, _, _ in value.CASTS[name]:
        shape.setdefault(kind, {})[key] = pair()
    return {"scenario": name, "compare": shape}


# scenario name -> its scenario.json from a --compare run: the scenario's own results() where it
# builds them without a game (value_rows), else its old fields' shape (value.LEGACY)
PRODUCERS: dict[str, Any] = {
    "zerg_transfuse": lambda: fight("zerg_transfuse"),
    "zerg_bile": lambda: fight("zerg_bile"),
    "zerg_lurker": lambda: fight("zerg_lurker"),
    "zerg_deploy": zerg_deploy,
    "banelings": banelings,
    "protoss_prismatic": prismatic,
    **{
        name: (lambda name=name: shared(name))
        for name in ("kite", "storm", "lowhp", "blink", "kite_amove", "march", "support_safety")
    },
    **{
        name: (lambda name=name: casts(name))
        for name in value.CASTS
        if name not in ("march", "support_safety")
    },
    **{
        name: (lambda name=name: terran(name))
        for name in ("terran_mule", "terran_scan", "terran_stim", "terran_siege", "terran_deploy")
    },
}
# m- items whose scenarios do not write value_rows yet (an xfail each, strict: it says when one
# starts to); none since the Terran scenarios moved onto scenarios/trials.py
PENDING: frozenset[str] = frozenset()


# What these scenarios wrote before value_rows (their old fields; the value report still
# reads such runs: value.LEGACY)
OLD_RUNS: dict[str, Any] = {
    "kite_amove": {
        "scenario": "kite_amove",
        "variants": {
            "cliff": {"own_lost": 0.5, "damage_taken": 40.0},
            "cliff_off": {"own_lost": 3.0, "damage_taken": 200.0},
        },
    },
    "kite": {
        "scenario": "kite",
        "matchups": {"stalkers_lings": {"own_lost": pair(), "damage_taken": pair()}},
    },
    "storm": {
        "scenario": "storm",
        "effect": "storm",
        "compare": True,
        "marines": 8,
        "mean_survivors": 7.0,
        "mean_survivors_off": 2.0,
    },
    **{
        name: {
            "scenario": name,
            "compare": True,
            "group": 5,
            "victim_lived": pair(0.8, 0.2),
            "group_lost": pair(),
            "victim_damage": pair(),
        }
        for name in ("lowhp", "blink")
    },
    # march and support_safety: the Protoss casts' shape (value.CASTS), until refactor batch 2
    **{name: casts(name) for name in ("march", "support_safety")},
}


@pytest.mark.parametrize("name", sorted(OLD_RUNS))
def test_a_shared_micro_scenarios_rows_read_as_its_old_runs(name: str) -> None:
    """Moved onto scenarios/trials.py (the code audit's second batch), each writes the rows the
    report read from its old fields: the same labels, what and better, so the value report's
    lines go on; and an old run still reads."""

    def labels(data: dict[str, Any]) -> list[tuple[str, str, str]]:
        return [(r.scenario, r.what, r.better) for r in value.micro_rows(data)]

    new = shared(name)
    assert "value_rows" in new and value.compared(value.micro_rows(new))
    assert labels(new) == labels(OLD_RUNS[name])
    assert value.compared(value.micro_rows(OLD_RUNS[name]))


def value_items() -> list[Any]:
    from scenarios import suite as su

    items = [i for st in su.load_suites()["value"].streams for i in st if i.name.startswith("m-")]
    out = []
    for item in items:
        assert item.args[0] == "scenario", item
        # on and off in one run (kite_amove: its cliff and cliff_off variants are the two)
        assert "--compare" in item.args or item.args[1] == "kite_amove", item
        marks = []
        if item.args[1] in PENDING:
            reason = "its scenario writes no value_rows yet (scenarios/trials.py)"
            marks.append(pytest.mark.xfail(strict=True, reason=reason))
        out.append(pytest.param(item.name, item.args[1], id=item.name, marks=marks))
    return out


def test_zerg_deploy_compares_where_the_lurkers_end() -> None:
    """Not in the value suite (lean runs it without --compare: no row); with it, the lurkers'
    mean distance from the A-move's point, on (they went) and off (they stayed burrowed)."""
    (row,) = value.micro_rows(zerg_deploy())
    assert (row.on, row.off, row.better, row.verdict) == (2.0, 16.1, "lower", "better")
    from scenarios.trials import TrialRig
    from scenarios.zerg_deploy import DeploySpec

    assert TrialRig(DeploySpec(compare=False)).report(None)["value_rows"] == []


@pytest.mark.parametrize(("item", "scenario"), value_items())
def test_every_micro_item_of_the_value_suite_gives_an_on_off_row(item: str, scenario: str) -> None:
    """The first value runs read 8 of the micro items' results not at all and said nothing (code
    audit, 2026-11-26): every m- item's scenario gives at least one row with both sides, from
    its value_rows or, for LEGACY's, its old fields."""
    assert scenario in PRODUCERS, f"{item}: no producer here for {scenario}'s scenario.json"
    data = PRODUCERS[scenario]()
    if "value_rows" not in data:
        assert scenario in value.LEGACY, f"{item}: {scenario} writes no value_rows"
    assert value.compared(value.micro_rows(data)), f"{item}: no on/off row"


def test_seconds_are_per_10_game_minutes_and_an_old_run_reads_its_events(tmp_path: Path) -> None:
    sim = {"end_s": 300.0, "actions": 100}
    summary = {"game_seconds": 300.0, "supply_blocked_s": 30.0, "ledger": {"issued": 50}}
    # every 5 s: one idle worker throughout; 4 over / 4 under from 5 s on (a base at 50%:
    # not counted); 21 workers by 3:00
    events = [
        {"kind": "state", "t": 175.0, "worker_supply": 19},
        {"kind": "state", "t": 180.0, "worker_supply": 21},
        {"kind": "bases", "t": 0.0, "idle": 1, "bases": [[1, 0, 0, 1.0, 16, 16, 0]]},
        {
            "kind": "bases",
            "t": 5.0,
            "idle": 1,
            "bases": [[1, 0, 0, 1.0, 20, 16, 0], [2, 9, 9, 1.0, 12, 16, 0]],
        },
        {
            "kind": "bases",
            "t": 10.0,
            "idle": 1,
            "bases": [[1, 0, 0, 1.0, 20, 16, 0], [2, 9, 9, 0.5, 0, 0, 0]],
        },
        {"kind": "bases", "t": 15.0, "idle": 0, "bases": []},
    ]
    log = write_run(tmp_path, "old", {"simtest.json": sim, "summary.json": summary}, events)
    run = Path(log).read_text(encoding="utf-8").split("run folder: ")[1].strip()
    got = value.from_events(Path(run) / "events.jsonl")
    assert got == {"workers_180": 21.0, "idle_worker_s": 15.0, "imbalance_s": 5.0}
    numbers = value.macro_numbers(sim, summary, got)
    assert numbers["supply_blocked_s"] == 60.0  # 30 s in 5 minutes
    assert numbers["copilot_commands"] == 100.0 and numbers["player_actions"] == 200.0
    assert numbers["imbalance_s"] == 10.0 and numbers["workers_180"] == 21.0
    assert numbers["gas_wait_s"] is None  # not in an old run


def test_judge_better_worse_same() -> None:
    assert value.judge(10.0, 100.0, "lower", 2.0) == "better"
    assert value.judge(100.0, 10.0, "lower", 2.0) == "worse"
    assert value.judge(31.0, 29.0, "higher", 0.5) == "better"
    assert value.judge(11.0, 10.0, "lower", 2.0) == "same"  # within 2 s
    assert value.judge(1000.0, 1040.0, "lower", 2.0) == "same"  # within 5%
    assert value.judge(None, 10.0, "lower", 2.0) == "-"
    assert value.judge(500.0, 0.0, "", 0.0) == "-"


def test_each_micro_scenario_gives_its_on_and_off() -> None:
    kite = {
        "scenario": "kite",
        "matchups": {
            "stalkers_lings": {
                "own_lost": {"on": 0.4, "off": 1.2},
                "damage_taken": {"on": 100.0, "off": 300.0},
            }
        },
    }
    rows = value.micro_rows(kite)
    assert [(r.scenario, r.what, r.verdict) for r in rows] == [
        ("kite stalkers_lings", "units lost", "better"),
        ("kite stalkers_lings", "damage taken", "better"),
    ]
    lowhp = {
        "scenario": "lowhp",
        "compare": True,
        "group": 5,
        "victim_lived": {"on": 0.8, "off": 0.2},
        "group_lost": {"on": 1.0, "off": 1.0},
        "victim_damage": {"on": 5.0, "off": 20.0},
    }
    assert [r.verdict for r in value.micro_rows(lowhp)] == ["better", "same", "better"]
    storm = {
        "scenario": "storm",
        "effect": "storm",
        "compare": True,
        "marines": 8,
        "mean_survivors": 7.5,
        "mean_survivors_off": 2.0,
    }
    (row,) = value.micro_rows(storm)
    assert (row.what, row.on, row.off, row.verdict) == ("marines alive (of 8)", 7.5, 2.0, "better")
    amove = {
        "scenario": "kite_amove",
        "variants": {
            "idle": {"own_lost": 0.0},
            "cliff": {"own_lost": 0.5, "damage_taken": 40.0},
            "cliff_off": {"own_lost": 3.0, "damage_taken": 200.0},
        },
    }
    assert [r.verdict for r in value.micro_rows(amove)] == ["better", "better"]
    beam = {
        "scenario": "protoss_beam",
        "compare": {"all": {"energy_left": {"on": 171.4, "off": 154.9}}},
    }
    (row,) = value.micro_rows(beam)
    assert (row.scenario, row.what, row.verdict) == ("beam", "oracle energy left", "better")
    shade = {
        "scenario": "protoss_shade",
        "compare": {"danger": {"adepts_lost": {"on": 0.0, "off": 1.5}, "moved": {"on": 0.6}}},
    }
    assert [(r.what, r.verdict) for r in value.micro_rows(shade)] == [
        ("adepts lost (of 3)", "better"),
        ("adepts moved in (cells)", "-"),
    ]


def test_assist_all_off_turns_every_assist_off() -> None:
    from copilot.assists import CHOICE, NUMBER, catalog, parse

    assists = catalog(config())
    values = assists.resolve(parse(["all=off"]))
    assert values and set(values.values()) == {"off"}
    # every switch; auto_group's group numbers (2026-11-29) are no switch: as they are
    assert {a.id for a in assists.assists if a.kind not in (NUMBER, CHOICE)} == set(values)
    back = assists.resolve(parse(["all=off,coach=on"]))  # a later one still changes one
    assert back["coach"] == "on" and back["auto_supply"] == "off"
    with pytest.raises(ValueError, match="all takes only off"):
        assists.resolve(parse(["all=auto"]))


def test_blink_plays_its_own_game_in_the_value_suite() -> None:
    """Last in the mp-arena group its third trial's blink was refused (CantFindPlacementLocation)
    in 4 runs of 4, alone in none of 4 (2026-11-27; config/suites.yaml): its own game until
    that is understood."""
    from scenarios import suite as su

    items = [i for st in su.load_suites()["value"].streams for i in st]
    blink = [i for i in items if i.args[:2] == ("scenario", "blink")]
    assert [(i.name, i.group) for i in blink] == [("m-blink", "")]
