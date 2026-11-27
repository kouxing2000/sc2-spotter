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
    ]  # storm without --compare: no control, no row
    result = data["result"]["terran 1v1"]
    assert (result["on"]["wins"], result["off"]["losses"]) == (1, 1)
    assert data["missing"] == ["v-z-1v1-on-s1"]
    out = capsys.readouterr().out
    assert "supply blocked (s): copilot 1v1 better (on 15, off 110" in out
    assert ", saved 100;" in out
    assert set(data["macro"]) == {"terran 1v1", "all 1v1"}  # by mode
    assert "NOT the measure" in out.splitlines()[-4]
    assert (tmp_path / "value.txt").is_file()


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
    from copilot.assists import catalog, parse

    assists = catalog(config())
    values = assists.resolve(parse(["all=off"]))
    assert values and set(values.values()) == {"off"}
    assert {a.id for a in assists.assists} == set(values)
    back = assists.resolve(parse(["all=off,coach=on"]))  # a later one still changes one
    assert back["coach"] == "on" and back["auto_supply"] == "off"
    with pytest.raises(ValueError, match="all takes only off"):
        assists.resolve(parse(["all=auto"]))
