"""`copilot suite`: the lists in config/suites.yaml, and the runner's bookkeeping, without SC2."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from scenarios import INVESTIGATE, SCENARIOS, YOU
from scenarios import suite as su


def test_a_simtest_gets_strict_and_a_scenario_does_not() -> None:
    sim = su.parse_item({"sim-a": "simtest --race terran --seed 4"})
    assert sim == su.Item("sim-a", ("simtest", "--race", "terran", "--seed", "4", "--strict"))
    already = su.parse_item({"sim-b": "simtest --strict --seed 4"})
    assert already.args.count("--strict") == 1
    scen = su.parse_item({"storm": "scenario storm"})
    assert scen.args == ("scenario", "storm")


def test_include_puts_the_earlier_suite_first_in_each_stream(tmp_path: Path) -> None:
    path = tmp_path / "suites.yaml"
    path.write_text(
        "a:\n  about: base\n  streams:\n    - - one: scenario coach\n    - - two: scenario macro\n"
        "b:\n  include: a\n  streams:\n    - - three: scenario gas\n",
        encoding="utf-8",
    )
    suites = su.load_suites(path)
    b = suites["b"]
    assert [[i.name for i in s] for s in b.streams] == [["one", "three"], ["two"]]
    assert suites["a"].about == "base" and [len(s) for s in suites["a"].streams] == [1, 1]


def test_the_repo_suites_name_real_scenarios_and_commands() -> None:
    suites = su.load_suites()
    assert {"lean", "nightly", "investigate", "realtime"} <= set(suites)
    commands = {"scenario", "simtest", "autotest"}
    for s in suites.values():
        names = [i.name for stream in s.streams for i in stream]
        assert len(names) == len(set(names)), f"{s.name}: an item twice"
        for stream in s.streams:
            for item in stream:
                assert item.args[0] in commands, item
                if item.args[0] == "scenario":
                    assert item.args[1] in SCENARIOS, item
                if item.args[0] == "simtest":
                    value_game = item.name.startswith("v-")  # an outcome, not marks
                    strict = s.strict and not value_game
                    assert ("--strict" in item.args) == strict and "--seed" in item.args, item
    # spikes are in no suite (they take no game lock; README says when to run them)
    assert not any(i.args[0] == "spike" for s in suites.values() for st in s.streams for i in st)


def test_regressions_leave_out_investigations_and_human_play() -> None:
    suites = su.load_suites()
    for name in ("lean", "nightly"):
        scen = {i.args[1] for st in suites[name].streams for i in st if i.args[0] == "scenario"}
        assert not scen & (INVESTIGATE | YOU), name
        args = [i.args for st in suites[name].streams for i in st]
        assert not any("--drill" in a for a in args)
    lean = {i.name for st in suites["lean"].streams for i in st}
    nightly = {i.name for st in suites["nightly"].streams for i in st}
    assert lean < nightly
    assert len(suites["lean"].streams) == 2  # two game slots


def test_verdicts() -> None:
    assert su.verdict(0, {}) == "PASS"
    assert su.verdict(0, {"kite/Error": 1}) == "REFUSED"
    assert su.verdict(1, {}) == "FAIL"
    assert su.verdict(su.EXIT_BUSY, {}) == "BUSY"
    assert su.verdict(su.EXIT_NOT_JUDGED, {}) == "NOT JUDGED"


def test_run_folders_and_refusals_from_their_summaries(tmp_path: Path) -> None:
    run = tmp_path / "scenario-storm-20261125-1"
    run.mkdir()
    ledger = {"refused_by_game": {"effect_dodge/NotSupported": 2, "blink_back/Cooldown": 5}}
    (run / "summary.json").write_text(json.dumps({"ledger": ledger}), encoding="utf-8")
    broken = tmp_path / "scenario-x"
    broken.mkdir()
    (broken / "summary.json").write_text("{not json", encoding="utf-8")
    log = (
        f"[copilot] run folder: {run}\nnoise\n[copilot] run folder: {broken}\n"
        f"[copilot] run folder: {tmp_path / 'missing'}\n"
    )
    folders = su.run_folders(log)
    assert folders == [run, broken, tmp_path / "missing"]
    # blink_back/Cooldown is on config/refusals.yaml; NotSupported is not
    assert su.refused_in(folders) == {"effect_dodge/NotSupported": 2}


def fake_runs(codes: list[int], log_text: str = "") -> Any:
    calls: list[list[str]] = []

    def run(command: list[str], **kw: Any) -> Any:
        calls.append(command)
        kw["stdout"].write(log_text)
        return SimpleNamespace(returncode=codes[len(calls) - 1])

    run.calls = calls  # type: ignore[attr-defined]
    return run


def test_run_item_retries_while_both_slots_are_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = fake_runs([su.EXIT_BUSY, su.EXIT_BUSY, 0])
    monkeypatch.setattr(subprocess, "run", run)
    out = su.run_item(su.Item("coach", ("scenario", "coach")), tmp_path, retry_s=0.0)
    assert (out.exit, out.tries, out.verdict) == (0, 3, "PASS")
    assert run.calls[0][-2:] == ["scenario", "coach"]
    assert Path(out.log) == tmp_path / "coach.log"


def test_run_item_gives_up_busy_and_reads_the_refusals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess, "run", fake_runs([su.EXIT_BUSY] * 3))
    out = su.run_item(su.Item("a", ("scenario", "coach")), tmp_path, retry_s=0.0, tries=3)
    assert (out.exit, out.tries, out.verdict) == (su.EXIT_BUSY, 3, "BUSY")

    run = tmp_path / "scenario-coach-1"
    run.mkdir()
    ledger = {"refused_by_game": {"auto_join/NotSupported": 1}}
    (run / "summary.json").write_text(json.dumps({"ledger": ledger}), encoding="utf-8")
    monkeypatch.setattr(subprocess, "run", fake_runs([0], f"[copilot] run folder: {run}\n"))
    out = su.run_item(su.Item("b", ("scenario", "coach")), tmp_path, retry_s=0.0)
    assert out.verdict == "REFUSED" and out.refused == {"auto_join/NotSupported": 1}


def test_run_suite_writes_a_summary_and_fails_on_any_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run_item(item: su.Item, folder: Path, **_: Any) -> su.Outcome:
        code = 1 if item.name == "bad" else 0
        return su.Outcome(item.name, "copilot x", code, su.verdict(code, {}), 1.0, 1, "log")

    monkeypatch.setattr(su, "run_item", run_item)
    monkeypatch.setattr(su, "STAGGER_S", 0.0)
    good = su.Suite("t", "", [[su.Item("a", ("scenario", "coach"))], [su.Item("b", ("x",))]])
    assert su.run_suite(good, root=tmp_path) == 0
    bad = su.Suite("t", "", [[su.Item("a", ("x",)), su.Item("bad", ("x",))], []])
    assert su.run_suite(bad, root=tmp_path) == 1
    only = su.run_suite(bad, only={"a"}, root=tmp_path)
    assert only == 0
    summaries = sorted(tmp_path.glob("suite-t-*/summary.json"))
    assert summaries
    report = json.loads(summaries[-1].read_text(encoding="utf-8"))
    assert report["suite"] == "t" and isinstance(report["passed"], bool)


def test_table_counts_the_passes() -> None:
    rows = [
        su.Outcome("a", "c", 0, "PASS", 1.0, 1, "l"),
        su.Outcome("b", "c", 0, "REFUSED", 2.0, 1, "l", {"kite/Error": 2}),
    ]
    text = su.table(rows)
    assert text.splitlines()[-1] == "1 of 2 passed"
    assert "kite/Error 2" in text


def test_only_with_no_known_item_is_a_config_error(capsys: pytest.CaptureFixture[str]) -> None:
    from copilot.main import main

    assert main(["suite", "lean", "--only", "nope,storm"]) == 2
    assert "no item ['nope']" in capsys.readouterr().out
    assert main(["suite", "lean", "--only", ","]) == 2
    assert main(["suite", "nosuch"]) == 2
    assert main(["suite"]) == 0
    assert "lean:" in capsys.readouterr().out


def test_a_measurement_suite_is_not_strict(tmp_path: Path) -> None:
    path = tmp_path / "suites.yaml"
    path.write_text(
        "m:\n  strict: false\n  streams:\n    - - a: simtest --seed 1\n", encoding="utf-8"
    )
    m = su.load_suites(path)["m"]
    assert not m.strict and m.streams[0][0].args == ("simtest", "--seed", "1")
    value = su.load_suites()["value"]
    names = [i.name for s in value.streams for i in s]
    assert not value.strict and sum(n.startswith("v-") for n in names) == 24
    offs = [i for s in value.streams for i in s if "-off-" in i.name]
    assert offs and all("all=off" in i.args for i in offs)
    # the micro A/B items (2026-11-25): each scenario with its control
    micro = {i.name: i.args for s in value.streams for i in s if i.name.startswith("m-")}
    shared = {f"m-{n}" for n in ("kite", "banelings", "storm", "lowhp", "blink", "kite_amove")}
    shared |= {"m-march", "m-support_safety"}  # the shared micro of 2026-11-26
    casts = {f"m-protoss_{n}" for n in ("shield", "feedback", "beam", "shade")}  # 2026-11-26
    casts |= {f"m-{n}" for n in ("mule", "scan", "stim", "siege", "deploy")}  # Terran's skills
    casts |= {"m-transfuse", "m-bile"}  # the Zerg casts (2026-11-26; zerg_fight.py)
    casts |= {"m-lurker"}  # auto_deploy's lurker row (zerg_fight.py)
    assert set(micro) == shared | casts
    assert all("--compare" in a for n, a in micro.items() if n != "m-kite_amove")
    lean = {i.name for st in su.load_suites()["lean"].streams for i in st}
    assert not lean & set(names)  # the value suite is nightly or on demand, not lean


def test_an_item_can_say_it_is_not_strict() -> None:
    item = su.parse_item({"v-x": "simtest --seed 1", "strict": False, "covers": ["simtest"]})
    assert item.args == ("simtest", "--seed", "1") and item.covers == ("simtest",)
    nightly = su.load_suites()["nightly"]
    value_games = [i for st in nightly.streams for i in st if i.name.startswith("v-")]
    assert len(value_games) == 12 and all("-2v2-" in i.name for i in value_games)
    assert all("--strict" not in i.args for i in value_games)
