"""`copilot autotest` (copilot/autotest.py): the checks on a game's summary, the CLI, and the
race overrides of the thresholds. No SC2: summaries are written by hand."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import config

from copilot.autotest import GameReport, Probe, check, values_of
from copilot.config import load_config

LIMITS = config().autotest


def summary(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "result": "Defeat",
        "error": None,
        "game_seconds": 510.0,
        "on_step_ms": {"p50": 1.0, "p95": 3.2, "max": 9.0},
        "ledger": {"refused": 0, "echoes_missing": 0},
        "supply_blocked_s": 2.0,
        "behaviors": {
            "idle_worker": {"acquires": 4, "releases": {"done": 4}},
            "auto_worker": {"acquires": 9, "releases": {"done": 9}},
        },
    }
    base.update(changes)
    return base


def probe(workers: dict[float, int] | None = None, idle_s: float = 10.0) -> Probe:
    p = Probe(8.5, (4.0, 6.0, 8.0))
    p.workers_at = workers if workers is not None else {2.0: 16, 4.0: 16, 6.0: 15}
    p.idle_worker_s = idle_s
    return p


def test_a_good_game_passes_and_reads_as_one_line() -> None:
    values = values_of(summary(), probe())
    assert check(values, LIMITS, realtime=True) == []
    line = GameReport(1, True, [], values, "runs/x").line()
    assert line.startswith("game 1: PASS | Defeat at 510.0 s | p95 3.2 ms")
    assert "workers 2m 16 4m 16 6m 15" in line and "auto_worker 9" in line


@pytest.mark.parametrize(
    ("changes", "workers", "idle_s", "message"),
    [
        ({"error": "ConnectionError: x"}, None, 10.0, "error: ConnectionError"),
        ({"on_step_ms": {"p95": 25.0}}, None, 10.0, "on_step p95 25.0 ms"),
        ({"ledger": {"refused": 1, "echoes_missing": 0}}, None, 10.0, "ledger refused 1"),
        ({"ledger": {"refused": 0, "echoes_missing": 2}}, None, 10.0, "echoes missing 2"),
        ({"supply_blocked_s": 99.0}, None, 10.0, "supply blocked 99.0 s"),
        ({}, None, 9999.0, "idle 9999.0 worker-s"),
        ({}, {2.0: 16, 4.0: 3}, 10.0, "3 workers at 4 min"),
        ({"game_seconds": 200.0}, {2.0: 16}, 10.0, "no worker count at 4 min (game over at 200"),
    ],
)
def test_each_threshold_fails_a_game(
    changes: dict[str, Any], workers: dict[float, int] | None, idle_s: float, message: str
) -> None:
    failures = check(values_of(summary(**changes), probe(workers, idle_s)), LIMITS, True)
    assert any(f.startswith(message) for f in failures), failures


def test_a_game_over_at_once_says_why() -> None:
    """OldSunTempleLE_2v2 (2026-11-27): Victory at 0.0 s, the opponents had no slot. The reason
    is said, not only "too few leases"."""
    won = check(values_of(summary(result="Victory", game_seconds=0.0), probe()), LIMITS, True)
    assert won == [
        "the game ended at 0.0 s (Victory): the opponents had nothing on the map from the start;"
        " the map's player slots or start locations do not fit this mode (copilot maps"
        " make-team checks both)"
    ]
    lost = check(values_of(summary(game_seconds=12.5), probe()), LIMITS, True)
    assert lost[0].startswith("the game ended at 12.5 s (Defeat): our side had nothing")
    broken = summary(result="Victory", game_seconds=0.0, error="boom")
    assert check(values_of(broken, probe()), LIMITS, True)[0] == "error: boom"
    assert not any("ended at" in f for f in check(values_of(summary(), probe()), LIMITS, True))


def test_on_step_time_is_only_checked_in_realtime() -> None:
    slow = values_of(summary(on_step_ms={"p95": 80.0}), probe())
    assert check(slow, LIMITS, realtime=False) == []


def test_min_acquires_per_behavior_come_from_the_race(tmp_path: Path) -> None:
    """Terran's are in terran.yaml; Protoss adds e.g. `autotest: { min_acquires: { auto_chrono:
    5 } }` to protoss.yaml. The shared default has none."""
    cfg = load_config()
    assert cfg.autotest.min_acquires == {}
    terran = cfg.for_race().autotest
    assert terran.min_acquires  # terran.yaml's
    taken = {b: s["acquires"] for b, s in summary()["behaviors"].items()}
    failures = check(values_of(summary(), probe()), terran, True)
    expected = [
        f"{b} took {taken.get(b, 0)} leases < {n}"
        for b, n in terran.min_acquires.items()
        if taken.get(b, 0) < n
    ]
    assert expected and sorted(failures) == sorted(expected)
    text = "races:\n  terran:\n    autotest: { min_acquires: { auto_worker: 12 } }\n"
    override = tmp_path / "o.yaml"
    override.write_text(text, encoding="utf-8")
    changed = load_config(override).for_race().autotest.min_acquires
    assert changed["auto_worker"] == 12 and changed["auto_supply"] == 1


def test_cli_runs_n_games_with_the_options(monkeypatch: pytest.MonkeyPatch) -> None:
    from copilot import autotest
    from copilot import main as cli

    seen: dict[str, Any] = {}

    def fake(cfg: Any, games: int, realtime: bool, **kw: Any) -> list[GameReport]:
        seen.update(race=cfg.game.race, vs=cfg.game.opponent.race, build=cfg.coach.build)
        seen.update(games=games, realtime=realtime, **kw)
        return []

    monkeypatch.setattr(autotest, "run_autotest", fake)
    assert cli.main(["autotest", "--vs", "protoss", "--games", "3"]) == 0
    assert seen["games"] == 3 and seen["realtime"] and seen["minutes"] is None
    assert seen["race"] == "terran" and seen["vs"] == "protoss" and seen["folder"] is None
    tvp = config().default_builds()["terran"]["protoss"]  # the matchup default, from the config
    assert str(seen["build"]).replace("\\", "/").endswith(f"builds/terran/{tvp}.yaml")
    assert cli.main(["autotest", "--fast", "--minutes", "2", "--seed", "7"]) == 0
    assert not seen["realtime"] and seen["minutes"] == 2.0 and seen["seed"] == 7


def report(index: int, ok: bool) -> GameReport:
    return GameReport(index, ok, [] if ok else ["x"], values_of(summary(), probe()), "runs/x")


def test_cli_runs_a_list_of_opponents_under_one_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--vs zerg,terran,protoss`: back to back, the machine lock taken once, each with its
    matchup's build, results per opponent and a total (Protoss session, 2026-11-23)."""
    import copilot.game_lock as game_lock
    from copilot import autotest, runner
    from copilot import main as cli

    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    calls: list[tuple[str, str, Path | None]] = []
    taken: list[object] = []
    real_acquire = game_lock.acquire_slots

    def counting(*a: Any, **k: Any) -> Any:
        taken.append(a)
        return real_acquire(*a, **k)

    def fake(cfg: Any, games: int, realtime: bool, **kw: Any) -> list[GameReport]:
        build = Path(str(cfg.coach.build)).stem
        calls.append((cfg.game.opponent.race, build, kw["folder"]))
        return [report(1, True), report(2, cfg.game.opponent.race != "terran")]

    monkeypatch.setattr(game_lock, "acquire_slots", counting)
    monkeypatch.setattr(autotest, "run_autotest", fake)
    assert cli.main(["autotest", "--vs", "zerg, terran,protoss", "--games", "2"]) == 1
    assert len(taken) == 1  # one lock for the whole list
    terran_defaults = config().default_builds()["terran"]
    assert [(r, b) for r, b, _ in calls] == [
        (vs, terran_defaults[vs]) for vs in ("zerg", "terran", "protoss")
    ]
    folders = [f for _, _, f in calls]
    assert all(f is not None and f.name == f"vs-{r}" for (r, _, f) in calls)
    assert len({f.parent for f in folders if f is not None}) == 1  # one runs/autotest/<time>/
    out = capsys.readouterr().out
    assert "total: 5 of 6 games passed (vs zerg 2/2, vs terran 1/2, vs protoss 2/2)" in out
    total = next(iter({f.parent for f in folders if f is not None})) / "total.txt"
    assert total.read_text(encoding="utf-8").startswith("total: 5 of 6")


def test_a_bad_opponent_in_the_list_stops_before_any_game(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from copilot import autotest
    from copilot import main as cli

    def never(*_: Any, **__: Any) -> list[GameReport]:
        raise AssertionError("no game may start")

    monkeypatch.setattr(autotest, "run_autotest", never)
    with pytest.raises(SystemExit) as exc:
        cli.main(["autotest", "--vs", "zerg,orc"])
    assert (
        exc.value.code == cli.EXIT_CONFIG_ERROR and "unknown race 'orc'" in capsys.readouterr().err
    )


def test_each_game_has_its_seed_and_reruns_repeat_them(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from types import SimpleNamespace

    from copilot import runner
    from copilot.autotest import run_autotest

    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    seeds: list[int | None] = []

    def fake_game(cfg: Any, **kw: Any) -> Any:
        seeds.append(kw["random_seed"])
        kw["scenario"].workers_at = {2.0: 16, 4.0: 16}
        return SimpleNamespace(summary=summary(), run_dir=tmp_path / "runs" / "g")

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    reports = run_autotest(config(), games=2, realtime=False)
    assert seeds == [1, 2]  # autotest.seed + game - 1
    assert [r.values["seed"] for r in reports] == [1, 2] and reports[0].line().endswith("seed 1")
    run_autotest(config(), games=2, realtime=False, seed=7)
    assert seeds[2:] == [7, 8]


def test_worker_checkpoints_after_the_game_are_skipped_not_failed() -> None:
    """A race's `minutes: 3` cannot remove the shared 4-minute checkpoint (overrides merge)."""
    short = LIMITS.model_copy(update={"minutes": 3.0})
    values = values_of(summary(game_seconds=180.0), probe({2.0: 16}))
    values["skipped_minutes"] = [4.0]
    assert check(values, short, True) == []
    assert "(skipped 4m: after the game)" in GameReport(1, True, [], values, "x").line()
    assert check(values, LIMITS, True) != []  # a 5-minute game still needs it


# ---------------------------------------------------------------- spawn: test-only help


def spawn_bot(spot_for_pool: bool = True) -> tuple[Any, list[Any], list[Any]]:
    """A fake bot: a main at (30, 30), the map center at (60, 60), a pool and a queen."""
    from types import SimpleNamespace

    from sc2.data import Attribute
    from sc2.ids.unit_typeid import UnitTypeId
    from sc2.position import Point2

    created: list[Any] = []
    asked: list[Any] = []

    async def debug_create_unit(units: list[Any]) -> None:
        created.extend(units)

    async def find_placement(type_id: Any, near: Any, **_: Any) -> Any:
        asked.append((type_id, near))
        return near.offset((0.5, 0.5)) if spot_for_pool else None

    structure = SimpleNamespace(attributes=[Attribute.Structure])
    unit_data = SimpleNamespace(attributes=[Attribute.Biological])
    bot = SimpleNamespace(
        start_location=Point2((30.0, 30.0)),
        game_info=SimpleNamespace(map_center=Point2((60.0, 60.0))),
        game_data=SimpleNamespace(
            units={
                UnitTypeId.SPAWNINGPOOL.value: structure,
                UnitTypeId.QUEEN.value: unit_data,
            }
        ),
        player_id=1,
        client=SimpleNamespace(debug_create_unit=debug_create_unit),
        find_placement=find_placement,
        telemetry=SimpleNamespace(emit=lambda *a, **k: None),
        requested_race="zerg",
    )
    return bot, created, asked


def test_spawn_places_structures_near_the_main_and_units_by_the_townhall() -> None:
    import asyncio

    from sc2.ids.unit_typeid import UnitTypeId

    bot, created, asked = spawn_bot()
    probe = Probe(5.0, (2.0, 4.0), spawn={"SPAWNINGPOOL": 1, "QUEEN": 2})
    asyncio.run(probe.on_start(bot))
    assert probe.spawned == {"SPAWNINGPOOL": 1, "QUEEN": 2} and probe.spawn_problems == []
    ((pool_type, near),) = asked  # only the structure needs a placement
    assert pool_type is UnitTypeId.SPAWNINGPOOL and round(near.distance_to(bot.start_location)) == 9
    kinds = {c[0]: c for c in created}
    assert kinds[UnitTypeId.SPAWNINGPOOL][1:3] == (1, near.offset((0.5, 0.5)))
    queen = kinds[UnitTypeId.QUEEN]
    assert queen[1] == 2 and round(queen[2].distance_to(bot.start_location)) == 4 and queen[3] == 1


def test_a_spawn_that_has_no_spot_or_never_shows_up_fails_the_game() -> None:
    import asyncio

    bot, created, _ = spawn_bot(spot_for_pool=False)
    probe = Probe(5.0, (2.0, 4.0), spawn={"SPAWNINGPOOL": 1})
    asyncio.run(probe.on_start(bot))
    assert created == [] and probe.spawn_problems == ["no spot for SPAWNINGPOOL"]
    limits = LIMITS.model_copy(update={"spawn": {"SPAWNINGPOOL": 1}})
    probe.workers_at = {2.0: 16, 4.0: 16}
    values = values_of(summary(), probe)
    assert check(values, limits, True) == [
        "spawn: no spot for SPAWNINGPOOL",
        "spawn SPAWNINGPOOL: 0 of 1 in the game",
    ]


def test_spawned_units_are_counted_and_shown_in_the_result_line() -> None:
    import asyncio
    from types import SimpleNamespace

    probe = Probe(5.0, (2.0, 4.0), spawn={"MARINE": 2})
    probe.spawned = {"MARINE": 2}
    marine = SimpleNamespace(type_id=SimpleNamespace(name="MARINE"))
    workers = SimpleNamespace(idle=SimpleNamespace(amount=0), amount=12)
    bot = SimpleNamespace(time=3.0, all_own_units=[marine, marine], workers=workers)
    asyncio.run(probe.on_step(bot))
    assert probe.spawn_seen == {"MARINE": 2}
    values = values_of(summary(), probe)
    limits = LIMITS.model_copy(update={"spawn": {"MARINE": 2}})
    assert [f for f in check(values, limits, True) if f.startswith("spawn")] == []
    assert GameReport(1, True, [], values, "x").line().endswith("| spawned MARINE 2 (test help)")


def test_spawn_names_are_checked_and_a_race_sets_its_own(tmp_path: Path) -> None:
    from pydantic import ValidationError

    for bad in ("{ QUEENN: 1 }", "{ QUEEN: 0 }"):
        override = tmp_path / "bad.yaml"
        override.write_text(f"autotest: {{ spawn: {bad} }}\n", encoding="utf-8")
        with pytest.raises(ValidationError):
            load_config(override)
    good = tmp_path / "good.yaml"
    good.write_text("races:\n  terran:\n    autotest: { spawn: { MARINE: 2 } }\n", encoding="utf-8")
    cfg = load_config(good)
    assert cfg.autotest.spawn == {} and cfg.for_race().autotest.spawn == {"MARINE": 2}


def test_only_autotest_spawns_units() -> None:
    """`copilot play` never gets help: debug_create_unit is in copilot/ only in autotest.py,
    and in bot.py for the Computer's reinforcements (deviation 264), which make units for an
    enemy only (a team game's: each spawn's enemy, deviation 368): never ours or an ally's."""
    package = Path(__file__).resolve().parents[1] / "copilot"
    users = sorted(
        p.relative_to(package).as_posix()
        for p in package.rglob("*.py")
        if "debug_create_unit(" in p.read_text(encoding="utf-8")  # a call, not a mention
    )
    assert users == ["autotest.py", "bot.py"]
    bot = (package / "bot.py").read_text(encoding="utf-8")
    assert bot.count("debug_create_unit(") == 1
    method = bot[bot.index("async def _send_reinforcements") :]
    method = method[: method.index("\n    async def ", 10)]
    assert "debug_create_unit(" in method
    assert "if spawn.player not in self._reinforce_enemies:" in method  # the enemies only
    assert "(UnitTypeId[name], count, at, spawn.player)" in method
    players = bot[bot.index("    def enemy_players") :]
    players = players[: players.index("\n    def ", 10)]
    assert "if p > pins.ours" in players  # past our side's players (us, the allies)


def test_a_team_game_judges_what_the_copilot_does_not_the_economy() -> None:
    """2v2: nobody plays the army; two Computers took the undefended base at 4:35."""
    lost = values_of(
        summary(supply_blocked_s=99.0, ledger={"refused": 0, "echoes_missing": 0}),
        probe({2.0: 16, 4.0: 3}, 9999.0),
    )
    assert check(lost, LIMITS, True) != []
    assert check(lost, LIMITS, True, team=True) == []
    broken = values_of(summary(ledger={"refused": 1, "echoes_missing": 0}), probe(None, 9999.0))
    assert check(broken, LIMITS, True, team=True) == ["ledger refused 1"]
