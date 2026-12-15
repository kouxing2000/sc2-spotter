"""`copilot suite`: the lists in config/suites.yaml, and the runner's bookkeeping, without SC2."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from copilot.config import LimitsConfig, load_config
from scenarios import GROUPS, INVESTIGATE, SCENARIOS, YOU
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
    assert su.verdict(su.EXIT_TIMEOUT, {}) == "TIMEOUT"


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


def fake_runs(codes: list[int | None], log_text: str = "") -> Any:
    """run_until's stand-in: each call's exit code in turn (None: past its deadline)."""
    calls: list[tuple[list[str], float | None]] = []

    def run(argv: list[str], *, timeout_s: float | None, out: Any, **_: Any) -> int | None:
        calls.append((list(argv), timeout_s))
        out.write(log_text)
        return codes[len(calls) - 1]

    run.calls = calls  # type: ignore[attr-defined]
    return run


def test_run_item_retries_while_both_slots_are_busy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = fake_runs([su.EXIT_BUSY, su.EXIT_BUSY, 0])
    monkeypatch.setattr(su, "run_until", run)
    out = su.run_item(su.Item("coach", ("scenario", "coach")), tmp_path, retry_s=0.0)
    assert (out.exit, out.tries, out.verdict) == (0, 3, "PASS")
    argv, timeout = run.calls[0]
    assert argv[-2:] == ["scenario", "coach"]
    assert timeout == load_config().limits.max_wall_s + su.TIMEOUT_EXTRA_S  # each try's own
    assert Path(out.log) == tmp_path / "coach.log"


def test_run_item_gives_up_busy_and_reads_the_refusals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(su, "run_until", fake_runs([su.EXIT_BUSY] * 3))
    out = su.run_item(su.Item("a", ("scenario", "coach")), tmp_path, retry_s=0.0, tries=3)
    assert (out.exit, out.tries, out.verdict) == (su.EXIT_BUSY, 3, "BUSY")

    run = tmp_path / "scenario-coach-1"
    run.mkdir()
    ledger = {"refused_by_game": {"auto_join/NotSupported": 1}}
    (run / "summary.json").write_text(json.dumps({"ledger": ledger}), encoding="utf-8")
    monkeypatch.setattr(su, "run_until", fake_runs([0], f"[copilot] run folder: {run}\n"))
    out = su.run_item(su.Item("b", ("scenario", "coach")), tmp_path, retry_s=0.0)
    assert out.verdict == "REFUSED" and out.refused == {"auto_join/NotSupported": 1}


def test_an_item_past_its_deadline_is_a_timeout_and_not_tried_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = fake_runs([None, 0])
    monkeypatch.setattr(su, "run_until", run)
    out = su.run_item(su.Item("stuck", ("scenario", "coach")), tmp_path, retry_s=0.0)
    assert (out.exit, out.tries, out.verdict) == (su.EXIT_TIMEOUT, 1, "TIMEOUT")
    assert len(run.calls) == 1  # a timeout is no busy slot: no second try
    assert "TIMEOUT" in Path(out.log).read_text(encoding="utf-8")
    assert su.table([out]).splitlines()[-1] == "0 of 1 passed"


def test_each_try_may_take_the_wall_limit_and_the_start_and_leave() -> None:
    assert su.item_timeout_s(LimitsConfig()) == 240.0 + su.TIMEOUT_EXTRA_S
    assert su.item_timeout_s(LimitsConfig(max_wall_s=0.0)) is None  # no limit: no deadline
    assert su.item_command(su.Item("a", ("scenario", "coach")))[1:] == [
        "-m",
        "copilot.main",
        "scenario",
        "coach",
    ]


@pytest.mark.slow
def test_a_real_command_past_its_deadline_is_killed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A real process (no SC2): sleeps 30 s, killed at 1 s; run_suite fails on it."""
    sleeper = [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(30)"]
    monkeypatch.setattr(su, "item_command", lambda item: sleeper)
    monkeypatch.setattr(su, "TIMEOUT_EXTRA_S", 0.5)
    limits = LimitsConfig(max_wall_s=0.5)
    start = time.monotonic()
    out = su.run_item(su.Item("stuck", ("scenario", "coach")), tmp_path, limits=limits)
    assert out.verdict == "TIMEOUT" and time.monotonic() - start < 15
    assert "started" in Path(out.log).read_text(encoding="utf-8")


def test_every_scenario_is_in_a_suite_or_set_aside() -> None:
    """A scenario in no suite is never run (opening_supply, xelnaga and zerg_lurker were not,
    zerg_casts was in no investigate item; code audit, 2026-11-26). Each is a regression (lean
    or nightly), an investigation (INVESTIGATE, and in the investigate suite) or a person's
    game (YOU). The group runner (GROUPS: together) plays the suites' groups, whose parts are
    items of their own."""
    suites = su.load_suites()

    def scenarios_in(name: str) -> set[str]:
        items = (i for s in suites[name].streams for i in s)
        return {i.args[1] for i in items if i.args[0] == "scenario"}

    regression = scenarios_in("lean") | scenarios_in("nightly")
    investigate = scenarios_in("investigate")
    problems = []
    for name in sorted(SCENARIOS):
        if name in YOU or name in GROUPS:
            continue
        if name in INVESTIGATE:
            if name not in investigate:
                problems.append(f"{name}: in INVESTIGATE but in no investigate item")
        elif name not in regression:
            problems.append(f"{name}: in no lean or nightly item (or INVESTIGATE / YOU)")
    assert not problems, problems
    assert not investigate - INVESTIGATE - regression, "investigate runs a scenario set aside"
    assert not YOU & (regression | investigate)  # a person's game in no suite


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
    assert report["elapsed_s"] >= 0


def test_table_counts_the_passes() -> None:
    rows = [
        su.Outcome("a", "c", 0, "PASS", 1.0, 1, "l"),
        su.Outcome("b", "c", 0, "REFUSED", 2.0, 1, "l", {"kite/Error": 2}),
    ]
    text = su.table(rows)
    assert text.splitlines()[-1] == "1 of 2 passed"
    assert "kite/Error 2" in text
    # from start to end, apart from the wall s added up (two streams at once: about twice)
    timed = su.table(rows, elapsed_s=1020.5)
    assert timed.splitlines()[-1].startswith("1020.5 s from start to end")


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
    casts |= {"m-protoss_prismatic"}  # the void rays' alignment (2026-11-29)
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


GROUPED = """\
g:
  streams:
    - - a: scenario coach
      - two:
          - storm: scenario storm
            covers: [effect_dodge]
          - lowhp: scenario lowhp --compare
      - b: scenario macro
"""


def test_a_group_is_its_parts_as_items_of_the_stream(tmp_path: Path) -> None:
    path = tmp_path / "suites.yaml"
    path.write_text(GROUPED, encoding="utf-8")
    suite = su.load_suites(path)["g"]
    (stream,) = suite.streams
    assert [(i.name, i.group) for i in stream] == [
        ("a", ""), ("storm", "two"), ("lowhp", "two"), ("b", ""),
    ]  # fmt: skip
    assert stream[1].covers == ("effect_dodge",) and stream[2].args[-1] == "--compare"
    assert [[i.name for i in r] for r in su.runs_of(stream)] == [["a"], ["storm", "lowhp"], ["b"]]
    assert su.groups({"g": suite}) == {"two": stream[1:3]}
    whole = su.group_item(stream[1:3], every=2)
    assert whole.args == ("scenario", "together", "--matchup", "two")
    assert whole.name == "two" and whole.covers == ("effect_dodge",)
    some = su.group_item(stream[2:3], every=2)  # --only lowhp
    assert some.args[-1] == "two:lowhp"


NOT_A_GROUP = {
    "not-a-scenario": "      - two:\n          - x: simtest --seed 1\n",
    "empty": "      - two: []\n",
    "group-and-item": "      - a:\n          - b: scenario storm\n",
    "two-groups-one-name": "      - t:\n          - b: scenario storm\n"
    "    - - t:\n          - c: scenario lowhp\n",
}


@pytest.mark.parametrize("name", sorted(NOT_A_GROUP))
def test_a_group_that_cannot_be_is_an_error(tmp_path: Path, name: str) -> None:
    path = tmp_path / "suites.yaml"
    path.write_text("g:\n  streams:\n    - - a: scenario coach\n" + NOT_A_GROUP[name], "utf-8")
    with pytest.raises(ValueError):
        su.load_suites(path)


def group_game(tmp_path: Path, parts: list[dict[str, Any]]) -> Path:
    """A group's game as its command leaves it: the run folder's scenario.json, a part's own."""
    run = tmp_path / "scenario-together-two-1"
    run.mkdir()
    for part in parts:
        (run / "parts" / part["part"]).mkdir(parents=True)
        part["details"] = str(run / "parts" / part["part"] / "scenario.json")
    data = {"scenario": "together", "parts": parts}
    (run / "scenario.json").write_text(json.dumps(data), encoding="utf-8")
    return run


TWO = [
    su.Item("storm", ("scenario", "storm"), group="two"),
    su.Item("lowhp", ("scenario", "lowhp"), group="two"),
]


def test_a_groups_game_gives_a_row_for_it_and_for_each_part(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = group_game(
        tmp_path,
        [
            {"part": "storm", "verdict": "PASS", "wall_s": 9.5},
            {"part": "lowhp", "verdict": "FAIL: the hurt marine died", "wall_s": 10.25},
        ],
    )
    monkeypatch.setattr(su, "run_until", fake_runs([1], f"[copilot] run folder: {run}\n"))
    game, storm, lowhp = su.run_group(TWO, tmp_path, every=2)
    assert (game.name, game.parts, game.verdict, game.exit) == ("two", 2, "FAIL", 1)
    assert (storm.verdict, storm.exit, storm.wall_s, storm.group) == ("PASS", 0, 9.5, "two")
    assert (lowhp.verdict, lowhp.exit, lowhp.wall_s) == ("FAIL", 1, 10.2)
    assert lowhp.command == "copilot scenario lowhp"
    # the part's log points at its own folder: scenarios/value.py reads it as a run
    assert su.run_folders(Path(lowhp.log).read_text("utf-8")) == [run / "parts" / "lowhp"]
    text = su.table([game, storm, lowhp])
    assert "two (2 in 1 game)" in text and "\n  lowhp" in text
    assert "1 of 2 passed" in text and "not passed: two" in text


def test_a_part_without_a_report_takes_the_games_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = group_game(tmp_path, [{"part": "storm", "verdict": "PASS", "wall_s": 9.0}])
    monkeypatch.setattr(su, "run_until", fake_runs([None], f"[copilot] run folder: {run}\n"))
    limits = LimitsConfig(max_wall_s=1)
    game, storm, lowhp = su.run_group(TWO, tmp_path, every=2, limits=limits)
    assert game.verdict == "TIMEOUT" and storm.verdict == "PASS"
    assert (lowhp.verdict, lowhp.exit) == ("TIMEOUT", su.EXIT_TIMEOUT)


def test_run_suite_runs_a_group_as_one_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[tuple[str, ...]] = []

    def run_item(item: su.Item, folder: Path, **_: Any) -> su.Outcome:
        commands.append(item.args)
        return su.Outcome(item.name, "copilot x", 0, "PASS", 1.0, 1, str(folder / "none.log"))

    monkeypatch.setattr(su, "run_item", run_item)
    monkeypatch.setattr(su, "STAGGER_S", 0.0)
    path = tmp_path / "suites.yaml"
    path.write_text(GROUPED, encoding="utf-8")
    suite = su.load_suites(path)["g"]
    assert su.run_suite(suite, root=tmp_path) == 1  # no report of the parts: they fail
    assert commands == [
        ("scenario", "coach"), ("scenario", "together", "--matchup", "two"), ("scenario", "macro"),
    ]  # fmt: skip
    commands.clear()
    su.run_suite(suite, only={"lowhp"}, root=tmp_path)
    assert commands == [("scenario", "together", "--matchup", "two:lowhp")]
    summary = json.loads(sorted(tmp_path.glob("suite-g-*/summary.json"))[-1].read_text("utf-8"))
    assert [(i["name"], i["group"], i["parts"]) for i in summary["items"]] == [
        ("two", "", 1), ("lowhp", "two", 0),
    ]  # fmt: skip


def test_the_repo_groups_resolve_and_can_share_a_game() -> None:
    """Every group's parts make their specs (each module's spec()) and fit one game
    (check_together: the race, micro_only, the feature layer, the overrides, the usual start
    first), without SC2; lean and value have groups, each race has one."""
    from scenarios.together import parts
    from scenarios.trials import check_together

    cfg = load_config()
    suites = su.load_suites()
    races = set()
    for name in su.groups(suites):
        _, chosen = parts(cfg, name)
        setup = check_together(cfg, chosen)
        races.add(setup.race or cfg.game.race)
        assert all(p.spec.name for p in chosen)
    assert races == {"terran", "protoss", "zerg"}
    for suite in ("lean", "value"):
        assert any(i.group for s in suites[suite].streams for i in s), suite


def test_scenario_listing_puts_every_scenario_in_a_group() -> None:
    """`copilot scenario` with no name listed together (GROUPS) as "in no suite yet": the
    listing knew INVESTIGATE and YOU but not GROUPS. With every scenario in a suite or set
    aside (the test above), nothing is left for that line."""
    from copilot.main import scenario_groups

    listing = scenario_groups()
    assert "in no suite yet" not in listing, listing
    assert all(name in listing for name in GROUPS)


def test_no_suite_item_is_a_long_game() -> None:
    """`simtest --long` (8 minutes, limits.long_wall_s) is for a one-off full game only: the
    suites' items stay within limits.max_wall_s (Steven, 2026-12-14)."""
    from copilot.config import REPO_ROOT

    text = (REPO_ROOT / "config" / "suites.yaml").read_text(encoding="utf-8")
    assert "--long" not in text
