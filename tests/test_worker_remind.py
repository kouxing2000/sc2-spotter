"""The coach's worker_idle says what auto_worker would train (deviation 200). r3-terran-3rax in
remind mode, 2026-12-01: no "补农民" from 2:05 to 3:44 while the natural was being built, 20 SCVs
and 515 minerals banked; the coach's own target was 16 a finished townhall + 3 a finished
refinery (19), auto_worker's counted the natural (35). The pipeline now gives the coach
auto_worker's `target` and `worker_count`. The fake game, every race; an orbital or a planetary
fortress trains as a command center, one upgrading is busy."""

from __future__ import annotations

from typing import Any

import pytest
from fakes import Game, config, order, unit
from sc2.ids.ability_id import AbilityId

from copilot.config import deep_merge
from copilot.snapshot import Point, UnitView

TRAIN_SCV = AbilityId.COMMANDCENTERTRAIN_SCV.value
TO_ORBITAL = AbilityId.UPGRADETOORBITAL_ORBITALCOMMAND.value
TO_PLANETARY = AbilityId.UPGRADETOPLANETARYFORTRESS_PLANETARYFORTRESS.value
MAIN: Point = (50.0, 50.0)
NATURAL: Point = (80.0, 50.0)
MAIN_FIELDS = {900 + i: (56.0, 46.0 + i) for i in range(8)}
NATURAL_FIELDS = {950 + i: (86.0, 46.0 + i) for i in range(8)}
RACES = {  # race: (townhall, worker, its gather ability, the gas building)
    "terran": ("COMMANDCENTER", "SCV", AbilityId.HARVEST_GATHER_SCV.value, "REFINERY"),
    "protoss": ("NEXUS", "PROBE", AbilityId.HARVEST_GATHER_PROBE.value, "ASSIMILATOR"),
    "zerg": ("HATCHERY", "DRONE", AbilityId.HARVEST_GATHER_DRONE.value, "EXTRACTOR"),
}
MODES = ("auto_supply", "auto_worker", "auto_gas")  # the nightly's remind games: all three


def game_of(race: str, worker_mode: str, changes: dict[str, Any] | None = None) -> Game:
    """Half a second a step; auto_supply and auto_gas remind (the nightly's remind games), the
    worker `worker_mode`; both bases' fields known, 500 minerals, supply to spare."""
    modes = {m: {"mode": "remind"} for m in MODES}
    modes["auto_worker"] = {"mode": worker_mode}
    if race == "zerg":
        changes = deep_merge({"races": {"zerg": {"macro": modes}}}, changes or {})
    else:
        changes = deep_merge({"macro": modes}, changes or {})
    game = Game(config(deep_merge({"game": {"race": race}}, changes)), step_loops=11)
    game.mineral_fields = {**MAIN_FIELDS, **NATURAL_FIELDS}
    game.mineral_left = {t: 1500 for t in game.mineral_fields}
    game.minerals = 500
    return game


def hall(
    race: str, tag: int = 1, pos: Point = MAIN, type_name: str | None = None, **kw: Any
) -> UnitView:
    """The race's townhall (`type_name`: an orbital, a planetary fortress)."""
    values: dict[str, Any] = {"radius": 2.75, "ideal_harvesters": 16, "is_structure": True}
    return unit(tag, type_name or RACES[race][0], pos=pos, **{**values, **kw})


def natural(race: str, progress: float = 0.3) -> UnitView:
    """A townhall being built at the natural: SC2 says 0 ideal harvesters until it is done."""
    return hall(race, 2, NATURAL, build_progress=progress, ideal_harvesters=0)


def workers(race: str, n: int, start: int = 100) -> list[UnitView]:
    mining = (order(RACES[race][2], target=900),)
    return [unit(start + i, RACES[race][1], (54.0, 50.0), orders=mining) for i in range(n)]


def gas(race: str, tag: int = 3) -> UnitView:
    values = {"is_structure": True, "ideal_harvesters": 3, "assigned_harvesters": 3}
    return unit(tag, RACES[race][3], (44.0, 50.0), **values)


def larva(*tags: int) -> list[UnitView]:
    return [unit(t, "LARVA", (MAIN[0] + 0.1 * i, MAIN[1] - 2.0)) for i, t in enumerate(tags)]


def play(game: Game, steps: int = 10) -> tuple[list[str], list[tuple[int, Any]]]:
    """About 5 s (the coach's idle_s is 3): the rules said and the commands sent."""
    sent: list[tuple[int, Any]] = []
    for _ in range(steps):
        sent += game.tick()[1]
    return [e["rule"] for e in game.telemetry.of("coach")], sent


def trained(sent: list[tuple[int, Any]], tag: int = 1) -> int:
    return sum(1 for t, c in sent if t == tag and c.ability_id == TRAIN_SCV)


# ---------------------------------------------------------------- the r3-terran-3rax gap


def three_rax(worker_mode: str, building: bool = True, **changes: Any) -> Game:
    """2:30 of r3-terran-3rax: the orbital idle with its 16, a refinery with 3 (one SCV inside
    it, not seen: SC2's worker supply 20), the natural being built."""
    game = game_of("terran", worker_mode, changes or None)
    main = hall("terran", type_name="ORBITALCOMMAND", assigned_harvesters=16)
    game.add(main, gas("terran"), *workers("terran", 19))
    if building:
        game.add(natural("terran"))
    game.supply, game.supply_workers = (23, 31), 20
    return game


def test_remind_counts_the_command_center_being_built() -> None:
    game = three_rax("remind")
    snap = game.tick()[0]
    coach = game.copilot.coach
    assert coach.worker_target is not None and coach.worker_count is not None
    assert coach.worker_target(snap) == 16 + 3 + 16 and coach.worker_count(snap) == 20
    said, sent = play(game)
    assert "worker_idle" in said and trained(sent) == 0  # remind: the coach says, you train
    auto = three_rax("auto")
    said, sent = play(auto)
    assert "worker_idle" not in said and trained(sent) == 1  # auto: one at a time, no line


def test_remind_is_quiet_where_auto_trains_nothing() -> None:
    """The same target both ways: no natural (16 + 3 = 19, 20 there) or `count_building` off
    (finished townhalls only): no line, nothing trained."""
    off = {"macro": {"auto_worker": {"count_building": False}}}
    for worker_mode in ("remind", "auto"):
        for game in (three_rax(worker_mode, building=False), three_rax(worker_mode, **off)):
            said, sent = play(game)
            assert "worker_idle" not in said and trained(sent) == 0, worker_mode


def test_an_scv_inside_a_refinery_counts() -> None:
    """18 seen and one inside the refinery (SC2's worker supply 19) is the 16 + 3 of a base
    with a refinery: no line (the coach counted the 18 seen; auto_worker counts 19,
    deviation 105). One short (18 there): the line."""
    for supply_workers, line in ((19, False), (18, True)):
        game = game_of("terran", "remind")
        game.add(hall("terran", assigned_harvesters=16), gas("terran"), *workers("terran", 18))
        game.supply, game.supply_workers = (19, 31), supply_workers
        said, _ = play(game)
        assert ("worker_idle" in said) is line, supply_workers


# ---------------------------------------------------------------- orbital, planetary fortress


@pytest.mark.parametrize(
    ("upgrade", "done"), [(TO_ORBITAL, "ORBITALCOMMAND"), (TO_PLANETARY, "PLANETARYFORTRESS")]
)
@pytest.mark.parametrize("worker_mode", ["remind", "auto"])
def test_a_command_center_upgrading_is_busy_then_trains(
    upgrade: int, done: str, worker_mode: str
) -> None:
    """While it upgrades it cannot train: no line, nothing sent to it. Finished (the same tag,
    an orbital or a planetary fortress, idle), 12 of 16: remind says it, auto trains."""
    game = game_of("terran", worker_mode)
    game.add(hall("terran", orders=(order(upgrade),)), *workers("terran", 12))
    game.supply = (12, 31)
    said, sent = play(game)
    assert "worker_idle" not in said and trained(sent) == 0
    game.add(hall("terran", type_name=done, assigned_harvesters=12))
    said, sent = play(game)
    if worker_mode == "remind":
        assert "worker_idle" in said and trained(sent) == 0
    else:
        assert "worker_idle" not in said and trained(sent) == 1


# ---------------------------------------------------------------- the other races


@pytest.mark.parametrize("race", ["protoss", "zerg"])
def test_remind_counts_a_townhall_being_built_every_race(race: str) -> None:
    """A full main (16 there) and a natural being built: auto_worker's target is 32, so remind
    says it (the coach's own 16 said nothing). Without the natural the main is full: quiet."""
    for progress, line in ((0.3, True), (None, False)):
        game = game_of(race, "remind")
        game.add(hall(race, assigned_harvesters=16), *workers(race, 16))
        if progress is not None:
            game.add(natural(race, progress))
        if race == "zerg":
            game.add(*larva(10, 11, 12))
        game.supply = (16, 30)
        said, sent = play(game)
        assert ("worker_idle" in said) is line, (race, progress)
        assert not [t for t, c in sent if t in (1, 10, 11, 12)]  # remind: nothing made
