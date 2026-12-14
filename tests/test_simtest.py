"""copilot simtest's pieces without SC2 (deviation 165): the seeded profile scheduler, the APM
cap, config/simtest.yaml, and each detector (scenarios/sim_detectors.py)."""

from __future__ import annotations

from typing import Any

import pytest

from scenarios.sim_detectors import CoachLine, Detectors, Observation
from scenarios.sim_profile import (
    Apm,
    DetectorConfig,
    NeverCame,
    Profile,
    Scheduler,
    load_simtest,
)


def choices(seed: int, profile: Profile) -> list[object]:
    s = Scheduler(profile, seed)
    return [
        round(s.reaction(), 6),
        s.chance(0.5),
        s.per_minute(30.0, 1.0),
        round(s.ignore_for(), 6),
        s.pick([1, 2, 3, 4]),
    ] * 1 + [round(s.reaction(), 6) for _ in range(5)]


def test_the_same_seed_gives_the_same_choices() -> None:
    sloppy = load_simtest().profiles["sloppy"]
    assert choices(7, sloppy) == choices(7, sloppy)
    assert choices(7, sloppy) != choices(8, sloppy)
    s = Scheduler(sloppy, 1)
    lo, hi = sloppy.reaction_s
    assert all(lo <= s.reaction() <= hi for _ in range(200))
    assert not Scheduler(Profile(), 1).chance(0.0)  # careful: no mistakes
    assert Scheduler(Profile(), 1).pick([]) is None


def test_the_steps_skipped_do_not_depend_on_the_questions_before() -> None:
    """Which steps a seed skips: the seed and the step's index alone. A shared draw moved the
    skip to another step whenever the game's timing asked a question more or less before
    (sentryblink seed 57 skipped its NEXUS in some lean runs only, 2026-12-14)."""
    sloppy = load_simtest().profiles["sloppy"]
    quiet, busy = Scheduler(sloppy, 57), Scheduler(sloppy, 57)
    for _ in range(37):
        busy.reaction()
        busy.per_minute(30.0, 1.0)
    assert [quiet.skips(i) for i in range(40)] == [busy.skips(i) for i in range(40)]
    assert any(quiet.skips(i) for i in range(40))  # sloppy does skip (0.15)
    other = Scheduler(sloppy, 58)
    assert [quiet.skips(i) for i in range(40)] != [other.skips(i) for i in range(40)]
    assert not any(Scheduler(Profile(), 57).skips(i) for i in range(40))  # careful: never
    assert {"NEXUS", "COMMANDCENTER", "HATCHERY"} <= set(sloppy.skip_never)


def test_the_config_has_a_careful_and_a_sloppy_player() -> None:
    sim = load_simtest()
    assert {"careful", "sloppy"} <= set(sim.profiles)
    careful, sloppy = sim.profiles["careful"], sim.profiles["sloppy"]
    assert careful.skip_step == 0 and sloppy.skip_step > 0
    assert sloppy.reaction_s[0] >= careful.reaction_s[0] and sloppy.apm < careful.apm
    assert sim.profile in sim.profiles
    with pytest.raises(ValueError):
        Profile(reaction_s=(3.0, 1.0))


def test_apm_caps_the_commands_a_minute() -> None:
    apm = Apm(60)  # one a second, a few seconds' worth at once
    taken = sum(apm.take(t * 0.1) for t in range(600))  # 60 s, asked ten times a second
    assert 60 <= taken <= 65


def detectors(**changes: object) -> Detectors:
    return Detectors(DetectorConfig(min_gap_s=0.0, **changes))  # type: ignore[arg-type]


def run(d: Detectors, observations: list[Observation]) -> list[tuple[str, str]]:
    out = []
    for o in observations:
        out += d.step(o)
    return out


def at(t: float, left: float, cap: float, waiting: str | None, **more: Any) -> Observation:
    """An observation with what waits for supply (the coach's supply_waiting), as observe()
    makes it in a game."""
    return Observation(
        t=t,
        supply_left=left,
        supply_cap=cap,
        supply_waiting=waiting,
        supply_waits=waiting is not None,
        **more,
    )


def test_supply_blocked_long_is_marked_once_a_block() -> None:
    d = detectors(supply_blocked_s=8.0)
    obs = [at(t, 0, 23, "BARRACKS") for t in range(12)]
    marks = run(d, obs)
    assert marks == [("supply_blocked", "supply blocked 8 s (23 cap, BARRACKS waits)")]
    assert run(d, [at(13, 0, 200, None)]) == []  # 200: not blocked


def test_the_mark_counts_a_block_as_the_summary_does() -> None:
    """Deviation 225: the mark had kept the old rule (0 supply left) after the summary's blocks
    became "something waits for supply" (deviation 213): 15/15 with the SCV still in
    production was marked and not in the summary. Now both ask copilot/telemetry/summary.py's
    supply_blocked, with the coach's supply_waiting."""
    from copilot.telemetry.summary import RunStats

    def blocked_s(obs: list[Observation]) -> tuple[list[str], float]:
        d, stats = detectors(supply_blocked_s=8.0), RunStats()
        names = [m[0] for m in run(d, obs)]
        for o in obs:
            stats.record_supply(round(o.t * 22.4), o.supply_left, o.supply_cap, o.supply_waits)
        return names, round(stats.supply_blocked_loops / 22.4, 1)

    # at the cap, nothing waits (the SCV in production, the depot done before it): neither
    producing = [at(t, 0, 15, None, supply_auto=True) for t in range(20)]
    assert blocked_s(producing) == ([], 0.0)
    # something waits: both, from the same start
    waiting = [at(t, 0, 31, "BARRACKS", supply_auto=True) for t in range(20)]
    assert blocked_s(waiting) == (["supply_blocked"], 19.0)
    # 1 left and a hellion (2) waits: a block in both, not at the cap
    hellion = [at(t, 1, 31, "FACTORY", supply_auto=True) for t in range(10)]
    assert blocked_s(hellion) == (["supply_blocked"], 9.0)
    # the player's block (remind) follows the same rule: counted only while something waits
    d = detectors(supply_blocked_s=8.0)
    remind = [at(t, 0, 31, None, supply_auto=False) for t in range(10)]
    remind += [at(t, 0, 31, "LARVA", supply_auto=False) for t in range(10, 16)]
    assert run(d, remind) == [] and d.player_blocked_s == 5.0
    # not asked (a micro run, no race): 0 supply left, the old rule, in both
    unknown = [Observation(t=t, supply_left=0, supply_cap=23) for t in range(12)]
    assert blocked_s(unknown) == (["supply_blocked"], 11.0)


def test_the_copilots_idle_production_while_banked_is_marked_the_players_counted() -> None:
    """Round 1 (2026-11-24): most idle_banked marks were the simulated player's own slow army
    production. Only a building the copilot should be using is marked, by name and assist."""
    d = detectors(idle_banked_minerals=500, idle_banked_s=20.0)
    cc = [("COMMANDCENTER", "auto_worker"), ("BARRACKS", "player")]
    marks = run(d, [Observation(t=t, minerals=800, idle=cc) for t in range(25)])
    assert marks == [("idle_banked", "COMMANDCENTER (auto_worker) idle 20 s with 800 banked")]
    d = detectors(idle_banked_minerals=500, idle_banked_s=20.0)
    army = [("BARRACKS", "player"), ("LARVA", "player")]
    assert run(d, [Observation(t=t, minerals=800, idle=army) for t in range(40)]) == []
    assert d.player_idle_s == 39.0  # counted
    d = detectors()
    assert run(d, [Observation(t=t, minerals=300, idle=cc) for t in range(40)]) == []


def test_the_zerg_opening_block_at_14_is_allowed_once() -> None:
    """14/14 before the 13 overlord: round 1 had it in 6 of 7 Zerg games. The first block at
    the opening cap is allowed opening_block_s; a later one, at 14 or any cap, counts."""
    d = detectors(supply_blocked_s=8.0, opening_cap=14, opening_block_s=12.0)
    opening = [at(t, 0, 14, "LARVA") for t in range(20, 31)]  # 10 s
    assert run(d, opening) == []
    assert run(d, [at(32, 2, 22, None)]) == []
    later = [at(t, 0, 22, "LARVA") for t in range(60, 70)]
    assert [m[0] for m in run(d, later)] == ["supply_blocked"]
    d = detectors(supply_blocked_s=8.0, opening_cap=14, opening_block_s=12.0)
    long = [at(t, 0, 14, "LARVA") for t in range(20, 34)]  # 13 s
    assert [m[0] for m in run(d, long)] == ["supply_blocked"]
    d = detectors(supply_blocked_s=8.0, opening_cap=14, opening_block_s=12.0)
    terran = [at(t, 0, 15, "COMMANDCENTER") for t in range(20, 30)]
    assert [m[0] for m in run(d, terran)] == ["supply_blocked"]  # 15: not the opening cap
    # 14/14 with no larva yet (the 14th drone took the last one): no block until one comes,
    # and then it is still the opening's (deviation 225: nothing waits is no block)
    d = detectors(supply_blocked_s=8.0, opening_cap=14, opening_block_s=12.0)
    no_larva = [at(t, 0, 14, None) for t in range(18, 22)]
    no_larva += [at(t, 0, 14, "LARVA") for t in range(22, 32)]  # 9 s
    assert run(d, no_larva) == []


def test_refused_and_missing_commands_name_the_behavior() -> None:
    d = detectors()
    marks = run(
        d,
        [
            Observation(t=1),
            Observation(t=2, refused=1),
            Observation(t=3, refused=1, missing=2, missing_by={"kite": 2}),
        ],
    )
    assert marks == [
        ("refused", "the game refused 1 command(s)"),
        ("missing", "2 command(s) never echoed (kite)"),
    ]


def test_a_tug_of_war_over_one_unit() -> None:
    d = detectors(tug_of_war_n=3, tug_of_war_s=30.0)
    obs = [Observation(t=t, overrides=[42]) for t in (1.0, 10.0, 20.0)]
    assert [m[0] for m in run(d, obs)] == ["tug_of_war"]
    d = detectors(tug_of_war_n=3, tug_of_war_s=30.0)
    spread = [Observation(t=t, overrides=[42]) for t in (1.0, 40.0, 80.0)]
    assert run(d, spread) == []


def test_a_stale_coach_line_or_behind_while_it_cannot_be_done() -> None:
    d = detectors()
    obs = [
        Observation(t=1, lines=[CoachLine("build_next", "下一步：闪烁", started=True)]),
        Observation(t=2, lines=[CoachLine("build_behind", "落后了：闪烁", blocked=True)]),
        Observation(t=3, lines=[CoachLine("build_next", "下一步：锻炉")]),
    ]
    assert [m[0] for m in run(d, obs)] == ["stale_line", "stale_line"]


def test_a_base_over_its_ideal_while_another_has_room() -> None:
    d = detectors(base_slack=2, base_room=4, base_s=20.0)
    obs = [Observation(t=t, bases=[(22, 16), (4, 16)]) for t in range(25)]
    assert [m[0] for m in run(d, obs)] == ["base_imbalance"]
    d = detectors()
    assert run(d, [Observation(t=t, bases=[(22, 16), (14, 16)]) for t in range(40)]) == []


def test_gas_waiting_with_a_gas_building_emptied() -> None:
    d = detectors(gas_wait_empty_s=15.0)
    obs = [Observation(t=t, gas_waiting="Stalker", gas_empty=1, gas_auto=True) for t in range(20)]
    assert [m[0] for m in run(d, obs)] == ["gas_wait_empty"]
    d = detectors()
    off = [Observation(t=t, gas_waiting="Stalker", gas_empty=1) for t in range(40)]
    assert run(d, off) == []  # auto_gas not on auto: the player's own doing
    d = detectors()
    rising = [
        Observation(t=t, gas_waiting="Lair", gas_empty=1, gas_auto=True, gas_short=True)
        for t in range(40)
    ]
    assert run(d, rising) == []  # auto_gas calls it short and puts workers back: not a finding


def test_a_reminder_the_player_waited_for_that_never_came() -> None:
    d = detectors(reminder_wait_s=15.0)
    waiting = [Observation(t=t, expected={"supply_soon": (0.0, 0.0)}) for t in range(20)]
    assert [m[0] for m in run(d, waiting)] == ["reminder_missing"]
    d = detectors(reminder_wait_s=15.0)
    said = [Observation(t=2, said=["supply_blocked"], expected={"supply_soon": (0.0, 0.0)})]
    said += [Observation(t=t, expected={"supply_soon": (0.0, 0.0)}) for t in range(3, 20)]
    assert run(d, said) == []  # supply_blocked answers it


def test_a_reminder_said_before_the_players_own_due_time_counts() -> None:
    """The sloppy run's 5:46 mark (2026-11-24): the command center idle from 326.5 s, the
    coach's "补农民" at 330.0 (after 3 s idle), the player's own due time 331.5 (5 s idle):
    the line answered it."""
    d = detectors(reminder_wait_s=15.0)
    need = (326.5, 331.5)
    obs = [Observation(t=330.0, said=["worker_idle"], expected={"worker_idle": need})]
    obs += [Observation(t=331.0 + t, expected={"worker_idle": need}) for t in range(20)]
    assert run(d, obs) == []
    d = detectors(reminder_wait_s=15.0)
    old = [Observation(t=300.0, said=["worker_idle"])]  # an earlier need's line does not count
    old += [Observation(t=331.0 + t, expected={"worker_idle": need}) for t in range(20)]
    assert [m[0] for m in run(d, old)] == ["reminder_missing"]


def test_marks_are_spaced_and_capped() -> None:
    d = Detectors(DetectorConfig(min_gap_s=30.0, max_marks=2))
    obs = [Observation(t=t, refused=t) for t in range(1, 100)]
    marks = run(d, obs)
    assert len(marks) == 2  # at 1 s and 31 s, then the cap


def test_a_unit_ordered_again_and_again_that_never_comes_is_left_alone() -> None:
    nc = NeverCame(tries=3, pause_s=60.0)
    nc.seen("BANELING", 0)
    assert [nc.ordered("BANELING", 1.0) for _ in range(3)] == [False, False, True]
    assert nc.paused("BANELING", 30.0) and not nc.paused("BANELING", 62.0)
    nc.seen("ZERGLING", 0)
    for n in range(1, 10):  # each order shows: never paused
        assert not nc.ordered("ZERGLING", float(n))
        nc.seen("ZERGLING", n)
    assert not nc.paused("ZERGLING", 10.0)


def test_a_need_gone_for_a_moment_is_the_same_need() -> None:
    """The sloppy run's 5:51 mark (2026-11-24): the worker target flickered as the player
    trained one; the need restarted, so the coach's lines earlier in its streak did not
    count. Gone less than NEED_GRACE_S: the same need, from when it began."""
    from scenarios.sim_tally import NEED_GRACE_S, Needs

    needs = Needs()
    assert needs.need("expect:workers", 300.0, True) == 300.0
    assert needs.need("expect:workers", 331.4, False) is None  # a moment: kept
    assert needs.need("expect:workers", 331.9, True) == 300.0
    needs.need("expect:workers", 340.0, False)
    needs.need("expect:workers", 340.0 + NEED_GRACE_S, False)  # gone long enough: over
    assert needs.need("expect:workers", 345.0, True) == 345.0
    assert needs.need("expect:idle", 10.0, False) is None


def test_a_reminder_held_back_by_the_coach_is_due_when_the_coach_may_speak() -> None:
    """Round 3 (2026-11-25, deviation 172): worker_idle held back by the coach's per-minute
    cap. The line is due once the coach may speak, and the latest such time in the need is
    kept: a slot freeing a moment before the coach takes it is not a missed line."""
    from scenarios.sim_tally import Needs

    needs = Needs()  # `allowed`: when the coach may speak (Coach.next_allowed)
    assert needs.due("worker_idle", 117.0, 122.0, allowed=144.1) == pytest.approx(144.1)  # cap
    # the cap freed: only the cooldown, long past
    assert needs.due("worker_idle", 117.0, 122.0, allowed=113.2) == pytest.approx(144.1)  # kept
    assert needs.due("worker_idle", 200.0, 205.0, allowed=113.2) == pytest.approx(205.0)  # new


# ---------------------------------------------------------------- a player who does nothing


def test_player_stalled_marks_flat_supply_with_money_banked() -> None:
    """2026-11-25: sim-p-sentryblink passed strict for days on 12 workers and 5295 minerals."""
    d = detectors()
    flat = [Observation(t=t, minerals=500, supply_used=12.0) for t in range(0, 100, 5)]
    assert run(d, flat) == [("player_stalled", "supply 12 for 90 s with 500 banked")]
    d = detectors()
    growing = [Observation(t=t, minerals=500, supply_used=12.0 + t / 10) for t in range(0, 200, 5)]
    assert run(d, growing) == []
    d = detectors()
    poor = [Observation(t=t, minerals=300, supply_used=12.0) for t in range(0, 200, 5)]
    assert run(d, poor) == []  # flat, but nothing to spend
    d = detectors()
    unknown = [Observation(t=t, minerals=900) for t in range(0, 200, 5)]
    assert run(d, unknown) == []


def test_below_benchmark_checks_each_point_once() -> None:
    from scenarios.sim_profile import Benchmark

    cfg = DetectorConfig(
        min_gap_s=0.0,
        benchmarks={"terran": Benchmark(workers={180: 18, 300: 28}, army_supply={360: 16})},
    )
    d = Detectors(cfg, "terran")
    games = [
        Observation(t=t, workers=15 if t < 300 else 30, army_supply=10.0)
        for t in range(170, 400, 10)
    ]
    assert run(d, games) == [
        ("below_benchmark", "workers 15 at 3:00 (want 18)"),
        ("below_benchmark", "army supply 10 at 6:00 (want 16)"),
    ]
    assert run(Detectors(cfg, "zerg"), games) == []  # no curve for that race here
    shipped = load_simtest().detectors.benchmarks
    assert {"terran", "protoss", "zerg"} <= set(shipped)  # every race has a curve


def test_remind_mode_does_the_job_when_no_line_comes() -> None:
    """The coach's line answers the need first; with none, remind_fallback_s after it began."""
    import asyncio
    from types import SimpleNamespace

    from scenarios.simtest import SimPlayer

    sim = load_simtest()
    player = SimPlayer(sim, "careful", 1, 480.0)
    done: list[str] = []
    modes = {
        "auto_supply": "auto",
        "auto_worker": "remind",
        "idle_worker": "auto",
        "auto_gas": "off",
    }
    switches = SimpleNamespace(mode=lambda name: modes[name])
    clock = SimpleNamespace(time=10.0)
    bot: Any = SimpleNamespace(copilot=SimpleNamespace(switches=switches))
    player._needed = lambda b, duty: duty == "auto_worker"  # type: ignore[method-assign]

    async def do_duty(b: Any, duty: str) -> bool:
        done.append(f"{clock.time:g} {duty}")
        return True

    player._do_duty = do_duty  # type: ignore[method-assign]

    def at(t: float) -> bool:
        clock.time = t
        bot.time = t
        return asyncio.run(player._duties(bot, 1.0))

    assert not at(10.0)  # the need begins: wait for the line
    assert not at(10.0 + sim.remind_fallback_s - 1)
    assert at(10.0 + sim.remind_fallback_s + 0.1)
    assert done == [f"{10.0 + sim.remind_fallback_s + 0.1:g} auto_worker"]


def test_a_heard_worker_line_is_done_as_said() -> None:
    """Deviation 200 (r3-terran-3rax, 2026-12-01): the coach says "补农民" with auto_worker's
    target (the natural being built counts); the player trains one though its own 16 + 3 says
    it has enough. Without the line (off, or remind's fallback) its own target decides."""
    import asyncio
    from types import SimpleNamespace

    from scenarios.simtest import SimPlayer

    trained: list[float] = []
    clock = SimpleNamespace(time=150.0)

    async def train_worker() -> bool:
        trained.append(clock.time)
        return True

    player = SimPlayer(load_simtest(), "careful", 1, 480.0)
    hands = SimpleNamespace(train_worker=train_worker, race="terran")
    player.hands = hands  # type: ignore[assignment]
    player._worker_count = lambda b: 20  # type: ignore[method-assign]
    player._worker_target = lambda b: 19  # type: ignore[method-assign]  # 16 + 3: enough
    bot: Any = SimpleNamespace(time=150.0)
    player._pending["auto_worker"] = 149.0  # the line, heard and reacted to
    assert asyncio.run(player._react_to_lines(bot, 1.0)) and trained == [150.0]
    assert player.results.duties == {"auto_worker": 1}
    assert not asyncio.run(player._do_duty(bot, "auto_worker"))  # no line: its own target
    assert trained == [150.0]


def zerg_told(
    short: int, larva: int, minerals: int, supply_left: int = 10
) -> tuple[bool, list[list[int]], Any]:
    """A Zerg sim player hearing "补农民" while the coach (auto_worker's target and count) is
    `short` drones short: (the duty done, the larva orders sent, the player)."""
    import asyncio
    from types import SimpleNamespace

    from scenarios.sim_races import Hands
    from scenarios.simtest import SimPlayer

    orders: list[list[int]] = []

    class Human:
        async def order(self, tags: list[int], ability: Any, target: Any, queue: bool) -> None:
            orders.append(list(tags))

    worker = SimpleNamespace(target=lambda snap: 30 + short, worker_count=lambda snap: 30)
    bot: Any = SimpleNamespace(
        time=170.0,
        minerals=minerals,
        supply_left=supply_left,
        larva=[
            SimpleNamespace(tag=100 + i, _proto=SimpleNamespace(orders=[])) for i in range(larva)
        ],
        calculate_cost=lambda item: SimpleNamespace(minerals=50),
        game_data=SimpleNamespace(units={}),
        copilot=SimpleNamespace(behaviors={"auto_worker": worker}, last_snapshot=object()),
    )
    player = SimPlayer(load_simtest(), "careful", 1, 480.0)
    player.hands = Hands(bot, Human(), "zerg")  # type: ignore[arg-type]
    player._worker_count = lambda b: 99  # type: ignore[method-assign]  # its own: not asked
    player._worker_target = lambda b: 0  # type: ignore[method-assign]
    done = asyncio.run(player._do_duty(bot, "auto_worker", heard=True))
    return done, orders, player


def test_a_zerg_player_told_to_drone_fills_the_gap_at_once() -> None:
    """2026-12-01, r3-zerg-zvtbane: one drone a "补农民", 30 drones at 5:00 of 32. Short 3,
    3 larva, the money: 3 drones, one larva and one order each, highest tag first."""
    done, orders, player = zerg_told(short=3, larva=3, minerals=200)
    assert done and orders == [[102], [101], [100]]
    assert player.results.duties == {"auto_worker": 1}
    assert player.results.drones_as_said == 3
    assert player.hands.actions == 3


@pytest.mark.parametrize(
    ("larva", "minerals", "supply_left", "made"),
    [
        (3, 120, 10, 2),  # money for two
        (1, 500, 10, 1),  # one larva
        (5, 500, 1, 1),  # supply for one
        (0, 500, 10, 0),  # no larva: not done
        (3, 40, 10, 0),  # not even one drone's money
    ],
)
def test_a_zerg_player_told_to_drone_is_held_by_money_supply_and_larva(
    larva: int, minerals: int, supply_left: int, made: int
) -> None:
    done, orders, player = zerg_told(
        short=4, larva=larva, minerals=minerals, supply_left=supply_left
    )
    assert len(orders) == made and done == (made > 0)
    assert player.results.drones_as_said == made


def test_a_zerg_player_told_to_drone_with_none_short_makes_none() -> None:
    """The coach's gap is closed by the time the player acts (its own count says more)."""
    for short in (0, -2):
        done, orders, player = zerg_told(short=short, larva=3, minerals=500)
        assert not done and orders == [] and player.results.duties == {}


def test_a_nexus_needs_no_power_to_train() -> None:
    """SC2 says is_powered False for a nexus; the player waited on it forever (2026-11-25)."""
    from types import SimpleNamespace

    from sc2.ids.unit_typeid import UnitTypeId

    from scenarios.sim_races import Hands

    hands = Hands.__new__(Hands)
    hands.race = "protoss"

    def building(kind: UnitTypeId, powered: bool) -> Any:
        return SimpleNamespace(type_id=kind, is_structure=True, is_powered=powered)

    assert not hands.unpowered(building(UnitTypeId.NEXUS, False))
    assert not hands.unpowered(building(UnitTypeId.PYLON, False))
    assert hands.unpowered(building(UnitTypeId.GATEWAY, False))
    assert not hands.unpowered(building(UnitTypeId.GATEWAY, True))
    hands.race = "terran"
    assert not hands.unpowered(building(UnitTypeId.BARRACKS, False))


def test_a_builds_points_go_over_its_races_curve() -> None:
    from scenarios.sim_detectors import curve

    shipped = load_simtest().detectors
    race = curve(shipped, "protoss")
    pressure = curve(shipped, "protoss", "3gatestalker")
    assert race is not None and pressure is not None
    assert race.workers[300] == 28 and pressure.workers[300] == 20
    assert pressure.workers[180] == race.workers[180] and pressure.army_supply == race.army_supply
    assert curve(shipped, "protoss", "robo") == race
    zerg, pool12 = curve(shipped, "zerg"), curve(shipped, "zerg", "pool12")  # lings before drones
    assert zerg is not None and pool12 is not None
    assert pool12.workers == {180: 16, 300: 26} and pool12.army_supply == zerg.army_supply


def test_a_supply_block_is_marked_only_when_supply_is_the_copilots_job() -> None:
    """remind or off: the player builds the supply; its block is counted (the copilot's part,
    the line, is reminder_missing's)."""
    blocked = [Observation(t=t, supply_left=0, supply_cap=70, supply_auto=False) for t in range(12)]
    d = detectors(supply_blocked_s=8.0)
    assert run(d, blocked) == [] and d.player_blocked_s == 11.0
    auto = [Observation(t=t, supply_left=0, supply_cap=70, supply_auto=True) for t in range(12)]
    assert run(detectors(supply_blocked_s=8.0), auto) == [
        ("supply_blocked", "supply blocked 8 s (70 cap)")
    ]
    unknown = [Observation(t=t, supply_left=0, supply_cap=70) for t in range(12)]
    assert run(detectors(supply_blocked_s=8.0), unknown) != []  # as before


def test_a_block_soon_after_the_player_took_the_held_money_is_the_players() -> None:
    """The nightly of 2026-12-01 (r3-protoss-blinkcolossus, sloppy): the pylon's money went on
    a probe at 0:09 (spend_held), the copilot saved again, the 8 s block at 15 cap was marked."""
    took = [
        Observation(t=t, supply_left=0, supply_cap=15, supply_auto=True, took_held_at=9.0)
        for t in range(21, 36)
    ]
    d = detectors(supply_blocked_s=8.0, took_held_s=30.0)
    assert run(d, took) == [] and d.player_blocked_s == 14.0
    # long after it: the copilot's block again, marked
    later = [
        Observation(t=t, supply_left=0, supply_cap=15, supply_auto=True, took_held_at=9.0)
        for t in range(50, 62)
    ]
    assert run(detectors(supply_blocked_s=8.0, took_held_s=30.0), later) == [
        ("supply_blocked", "supply blocked 8 s (15 cap)")
    ]


def test_the_benchmark_scales_with_the_profile_but_a_stall_still_fails() -> None:
    from scenarios.sim_profile import Benchmark

    cfg = DetectorConfig(min_gap_s=0.0, benchmarks={"protoss": Benchmark(workers={300: 28})})

    def at_five(workers: int, factor: float) -> list[tuple[str, str]]:
        return run(Detectors(cfg, "protoss", None, factor), [Observation(t=300, workers=workers)])

    assert at_five(24, 0.85) == []  # sloppy: ceil(28 x 0.85) = 24
    assert at_five(23, 0.85) == [("below_benchmark", "workers 23 at 5:00 (want 24)")]
    assert at_five(12, 0.85) != []  # the old hollow game: 12 workers all game
    assert at_five(24, 1.0) == [("below_benchmark", "workers 24 at 5:00 (want 28)")]
    profiles = load_simtest().profiles
    assert profiles["careful"].benchmark_factor == 1.0
    assert profiles["sloppy"].benchmark_factor == 0.85


# ---------------------------------------------------------------- spending (2026-11-25)


def test_more_production_has_a_cap_per_base(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from sc2.ids.unit_typeid import UnitTypeId

    from scenarios import simtest
    from scenarios.sim_profile import ArmyConfig

    monkeypatch.setattr(simtest, "pending", lambda bot, kind: 0)

    def amount(n: int) -> Any:
        return SimpleNamespace(amount=n, ready=SimpleNamespace(amount=n))

    def bot(halls: int, **counts: int) -> Any:
        return SimpleNamespace(
            townhalls=amount(halls),
            structures=lambda kind: amount(counts.get(kind.name, 0)),
        )

    c = ArmyConfig(production_per_base=3.0, max_hatcheries=6)
    assert simtest.production_room(bot(2, BARRACKS=5), "terran", c)
    assert not simtest.production_room(bot(2, BARRACKS=6), "terran", c)
    assert not simtest.production_room(bot(2, GATEWAY=2, WARPGATE=4), "protoss", c)
    assert simtest.production_room(bot(5), "zerg", c)
    assert not simtest.production_room(bot(6), "zerg", c)
    assert simtest.PRODUCTION["zerg"] == UnitTypeId.HATCHERY


def test_the_zerg_worker_line_is_expected_only_with_an_idle_larva_and_money(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """zvtbane 3:35: every larva went to zerglings, so the Zerg coach rightly said nothing;
    the player expected the line from a hatchery without orders."""
    from types import SimpleNamespace

    from sc2.ids.unit_typeid import UnitTypeId

    from scenarios import sim_tally, simtest
    from scenarios.simtest import SimPlayer

    for module in (simtest, sim_tally):
        monkeypatch.setattr(module, "pending", lambda bot, kind: 0)
        monkeypatch.setattr(module, "raw_orders", lambda unit: [])
    modes = {"auto_supply": "auto", "auto_worker": "remind", "idle_worker": "auto"}

    def expects(larva: int, minerals: int, copilot_has: int | None = None) -> bool:
        """`copilot_has`: auto_worker's own count against its target 12 (None: no
        auto_worker, the player's 10 of 16)."""
        player = SimPlayer(load_simtest(), "careful", 1, 480.0)
        player.hands = SimpleNamespace(race="zerg", worker=UnitTypeId.DRONE)  # type: ignore[assignment]
        hatch = SimpleNamespace(tag=1)
        behaviors = {}
        if copilot_has is not None:
            behaviors["auto_worker"] = SimpleNamespace(
                target=lambda snap: 12, worker_count=lambda snap: copilot_has
            )
        bot: Any = SimpleNamespace(
            copilot=SimpleNamespace(
                switches=SimpleNamespace(mode=lambda name: modes[name]),
                coach=SimpleNamespace(next_allowed=lambda rule, t: 0.0),
                behaviors=behaviors,
                last_snapshot=object(),
            ),
            townhalls=SimpleNamespace(),
            larva=[SimpleNamespace(tag=100 + i) for i in range(larva)],
            minerals=minerals,
            calculate_cost=lambda kind: SimpleNamespace(minerals=50),
            workers=SimpleNamespace(amount=10),  # under 16 for one base
            gas_buildings=SimpleNamespace(ready=SimpleNamespace(amount=0)),
        )
        bot.townhalls.ready = type("Ready", (list,), {"amount": 1})([hatch])
        seen = False
        for t in (100.0, 103.0, 106.0, 109.0):
            bot.time = t
            seen = seen or "worker_idle" in player._expected(bot)
        return seen

    assert expects(larva=1, minerals=200)
    assert not expects(larva=0, minerals=200)  # the hatchery alone makes no drones
    assert not expects(larva=2, minerals=20)  # no money for a drone: the coach is quiet too
    # deviation 200: short by auto_worker's own target and count, as the coach says it (the
    # workers inside gas buildings count; the player's 10 of 16 does not decide)
    assert not expects(larva=1, minerals=200, copilot_has=12)
    assert expects(larva=1, minerals=200, copilot_has=11)


class FakeHands:
    """Townhalls by tag with their mining workers counted, for the player's transfers."""

    def __init__(self, miners: dict[int, int]) -> None:
        from types import SimpleNamespace

        self.miners = dict(miners)
        self.halls = [SimpleNamespace(tag=t, ideal_harvesters=16) for t in miners]
        self.rallies: list[int] = []
        self.sent: list[tuple[int, int, int]] = []

    def add(self, tag: int, miners: int = 0) -> None:
        from types import SimpleNamespace

        self.miners[tag] = miners
        self.halls.append(SimpleNamespace(tag=tag, ideal_harvesters=16))

    def mining_halls(self) -> list[Any]:
        return list(self.halls)

    def miners_at(self, hall: Any) -> list[object]:
        return [object()] * self.miners[hall.tag]

    async def rally(self, hall: Any) -> bool:
        self.rallies.append(hall.tag)
        return True

    async def transfer(self, source: Any, target: Any, n: int) -> int:
        n = max(0, min(n, self.miners[source.tag]))
        self.miners[source.tag] -= n
        self.miners[target.tag] += n
        self.sent.append((source.tag, target.tag, n))
        return n


def transfer_player(profile: str, idle_worker: str = "off") -> tuple[Any, Any, FakeHands]:
    from types import SimpleNamespace

    from scenarios.simtest import SimPlayer

    player = SimPlayer(load_simtest(), profile, 1, 480.0)
    hands = FakeHands({1: 20})
    player.hands = hands  # type: ignore[assignment]
    modes = {"auto_supply": "auto", "auto_worker": "auto", "idle_worker": idle_worker}
    modes["auto_gas"] = "auto"
    bot: Any = SimpleNamespace(
        time=0.0,
        workers=[],  # none idle: idle_worker's own half has nothing to do
        copilot=SimpleNamespace(switches=SimpleNamespace(mode=lambda name: modes[name])),
        telemetry=SimpleNamespace(emit=lambda *a, **k: None),
    )
    return player, bot, hands


def test_the_player_rallies_feeds_a_new_base_and_balances_while_idle_worker_is_off() -> None:
    """2026-11-25, the value suite's off arm: 28 mining at the main, 3 at the natural. The
    copilot's idle_worker balances the bases; with it off the player does it, by hand."""
    import asyncio

    player, bot, hands = transfer_player("careful")

    def think(t: float) -> bool:
        bot.time = t
        return asyncio.run(player._duties(bot, 0.25))

    assert not think(10.0)  # the main needs its rally: after the reaction and transfer_late_s
    late = player.profile.transfer_late_s[1]
    assert think(10.0 + player.profile.reaction_s[1] + late + 0.1)
    assert hands.rallies == [1] and not think(30.0)  # one base: nothing to move
    hands.add(2)  # the natural finishes
    for t in range(40, 80):
        think(float(t))
    assert hands.rallies == [1, 2]
    (fed,) = hands.sent
    assert fed[:2] == (1, 2) and 6 <= fed[2] <= 8  # the careful batch; the main keeps 8+
    hands.miners.update({1: 24, 2: 6})  # the main overfills again
    for t in range(80, 120):
        think(float(t))
    assert hands.sent[1][:2] == (1, 2) and 6 <= hands.sent[1][2] <= 8
    assert player.results.workers_moved == fed[2] + hands.sent[1][2]
    assert player.results.duties["transfer"] == 4  # 2 rallies, 2 batches


def test_a_sloppy_player_moves_fewer_and_idle_worker_on_auto_moves_none() -> None:
    import asyncio

    player, bot, hands = transfer_player("sloppy")
    player._rallied = {1}
    player._fed = {1}
    hands.add(2, 2)
    hands.miners[1] = 30

    def think(t: float) -> bool:
        bot.time = t
        return asyncio.run(player._duties(bot, 0.25))

    for t in range(10, 200):
        think(float(t))
        if hands.sent:
            break
    (first,) = hands.sent
    assert 4 <= first[2] <= 6  # the sloppy batch
    assert bot.time >= 10 + player.profile.reaction_s[0] + player.profile.transfer_late_s[0]

    player, bot, hands = transfer_player("careful", idle_worker="auto")
    hands.add(2)
    for t in range(10, 100):
        bot.time = float(t)
        assert not asyncio.run(player._duties(bot, 0.25))
    assert hands.sent == [] and hands.rallies == []  # the copilot's job


def test_the_transfer_profiles_are_in_range() -> None:
    sim = load_simtest()
    careful, sloppy = sim.profiles["careful"], sim.profiles["sloppy"]
    assert sloppy.transfer_batch[1] <= careful.transfer_batch[0]
    assert sloppy.transfer_late_s[0] >= careful.transfer_late_s[1]
    with pytest.raises(ValueError, match="transfer_batch"):
        Profile(transfer_batch=(0, 3))


def test_the_tally_counts_the_copilots_jobs_the_same_on_and_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The value report's macro numbers (2026-11-25): seconds a job waited, whoever does it."""
    from types import SimpleNamespace

    from scenarios import sim_tally, simtest
    from scenarios.simtest import SimPlayer

    monkeypatch.setattr(simtest, "pending", lambda bot, kind: 0)
    monkeypatch.setattr(sim_tally, "raw_orders", lambda unit: unit.orders)
    player = SimPlayer(load_simtest(), "careful", 1, 480.0)
    player.hands = SimpleNamespace(race="terran", worker=None)  # type: ignore[assignment]
    hall = SimpleNamespace(orders=[], is_flying=False)
    ready = type("Ready", (list,), {"amount": 1})([hall])
    switches = SimpleNamespace(mode=lambda name: "auto")
    # no auto_worker: 16 a base
    copilot = SimpleNamespace(behaviors={}, last_snapshot=None, switches=switches)
    bot: Any = SimpleNamespace(
        copilot=copilot,
        minerals=100,
        supply_left=4,
        supply_workers=12,
        townhalls=SimpleNamespace(ready=ready),
        gas_buildings=SimpleNamespace(ready=SimpleNamespace(amount=0)),
        workers=type("W", (list,), {"amount": 12})(
            [
                SimpleNamespace(orders=[], tag=7, position=SimpleNamespace(x=10.2, y=20.6)),
                SimpleNamespace(orders=[1], tag=8, position=SimpleNamespace(x=0.0, y=0.0)),
            ]
        ),
    )

    def obs(t: float, **kw: Any) -> Observation:
        return Observation(t=t, supply_left=4, supply_cap=20, minerals=100, **kw)

    player._tally(bot, obs(170.0))
    player._tally(
        bot,
        obs(
            182.0,
            idle=[("BARRACKS", "player"), ("COMMANDCENTER", "auto_worker")],
            bases=[(22, 16), (10, 16)],
            gas_waiting="STIMPACK",
        ),
    )
    r = player.results
    assert r.worker_idle_production_s == 12.0  # the idle CC, 12 workers of 16
    assert r.army_idle_production_s == 12.0  # the barracks (the CC's entry is not the army's)
    assert r.idle_worker_s == 12.0  # one of the two workers had no orders
    assert r.imbalance_s == 12.0 and r.gas_wait_s == 12.0
    assert r.workers_at == {"180": 12}
    # the idle one is named once a stretch (who idles, and what idle_worker made of it)
    assert r.idle_seen == [
        {"t": 170.0, "tag": 7, "at": [10, 21], "before": None, "idle_worker": "auto"}
    ]
    bot.minerals = 20  # no money for a worker: not auto_worker's idle time
    player._tally(bot, obs(190.0))
    assert r.worker_idle_production_s == 12.0 and r.imbalance_s == 12.0
    # auto_worker's own target is the yardstick when there is one: 12 of 12 is enough
    bot.minerals = 100
    worker = SimpleNamespace(target=lambda snap: 12, worker_count=lambda snap: 12)
    copilot.behaviors, copilot.last_snapshot = {"auto_worker": worker}, object()
    player._tally(bot, obs(200.0))
    assert r.worker_idle_production_s == 12.0
    worker.target = lambda snap: 14  # short of it: idle again
    player._tally(bot, obs(205.0))
    assert r.worker_idle_production_s == 17.0
    worker._yield_at = 4590  # Z39: held back for the build's step: apart, not idle
    player._tally(bot, obs(208.0))
    assert r.worker_idle_production_s == 17.0 and r.worker_held_s == 3.0


def test_a_zerg_float_hatchery_stays_home_when_the_build_never_expands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """2026-11-25: onebase (2v2 on a small map) took two new bases at 7:20 and 7:40 from the
    money floating. As the Zerg coach says: no HATCHERY step, "家里补个孵化场"."""
    import asyncio
    from types import SimpleNamespace

    from scenarios import simtest
    from scenarios.simtest import SimPlayer

    made: list[tuple[str, bool]] = []

    class Hands:
        race = "zerg"

        async def make(self, kind: Any, at_home: bool = False) -> bool:
            made.append((kind.name, at_home))
            return True

    monkeypatch.setattr(simtest, "production_room", lambda bot, race, c: True)
    player = SimPlayer(load_simtest(), "careful", 1, 480.0)
    player.hands = Hands()  # type: ignore[assignment]
    bot: Any = SimpleNamespace(minerals=500, time=0.0)

    def floats(steps: list[str]) -> bool:
        player._steps = tuple(SimpleNamespace(item=i) for i in steps)  # type: ignore[assignment,misc]
        player._float_since = None
        bot.time = 0.0
        asyncio.run(player._add_production(bot, 1.0))  # the money starts floating
        bot.time = player.sim.army.float_s + 1
        assert asyncio.run(player._add_production(bot, 1.0))
        return made[-1][1]

    assert floats(["SPAWNINGPOOL", "QUEEN", "ROACHWARREN"])  # onebase: at home
    assert not floats(["SPAWNINGPOOL", "HATCHERY", "QUEEN"])  # takes bases: the next one
    assert not floats([])  # no build: as the coach, a new base
    assert {name for name, _ in made} == {"HATCHERY"}


def idle_coach() -> Any:
    from types import SimpleNamespace

    def row(techlab: bool = False, requires: str | None = None) -> Any:
        return SimpleNamespace(techlab=techlab, requires=requires)

    trains = {
        "BARRACKS": {"MARINE": row(), "MARAUDER": row(techlab=True)},
        "LARVA": {"DRONE": row(), "OVERLORD": row(), "ZERGLING": row(requires="SPAWNINGPOOL")},
    }
    costs = {"MARINE": (50, 0), "MARAUDER": (100, 25), "DRONE": (50, 0), "OVERLORD": (100, 0)}
    costs["ZERGLING"] = (50, 0)
    supply = {"MARINE": 1.0, "MARAUDER": 2.0, "DRONE": 1.0, "OVERLORD": 0.0, "ZERGLING": 1.0}
    facts = SimpleNamespace(costs=costs, supply=supply)
    return SimpleNamespace(trains=trains, facts=facts, _is_idle=lambda u: not u.orders)


def test_idle_production_needs_the_money_for_its_cheapest_unit() -> None:
    """2026-11-26, the Zerg session: larva piling up with no money counted as idle production,
    and the copilot's injects made more of it (238 vs 60 s a 10 minutes; with 500 banked,
    21 vs 96). Idle now means: could make an army unit now."""
    from types import SimpleNamespace

    from scenarios.sim_tally import can_make

    coach = idle_coach()

    def bot(minerals: int, gas: int = 0, supply_left: float = 5) -> Any:
        return SimpleNamespace(minerals=minerals, vespene=gas, supply_left=supply_left)

    assert not can_make(bot(40), coach, "BARRACKS", None, set())
    assert can_make(bot(50), coach, "BARRACKS", None, set())
    assert not can_make(bot(500, supply_left=0), coach, "BARRACKS", None, set())  # blocked
    marauder_only = SimpleNamespace(
        trains={"BARRACKS": {"MARAUDER": coach.trains["BARRACKS"]["MARAUDER"]}}, facts=coach.facts
    )
    assert not can_make(bot(500, 100), marauder_only, "BARRACKS", None, set())  # no tech lab
    assert can_make(bot(500, 100), marauder_only, "BARRACKS", "TECHLAB", set())
    # larva: an army unit only (a drone is auto_worker's, an overlord auto_supply's)
    assert not can_make(bot(500), coach, "LARVA", None, {"HATCHERY"})  # no pool yet
    assert can_make(bot(500), coach, "LARVA", None, {"HATCHERY", "SPAWNINGPOOL"})
    assert not can_make(bot(30), coach, "LARVA", None, {"HATCHERY", "SPAWNINGPOOL"})


def test_a_lair_is_not_auto_workers_idle_townhall(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only the race's worker_trainers: Zerg has none (drones come from larva), so an idle
    lair or hive is no auto_worker job now that LarvaDrones has a worker_count."""
    from types import SimpleNamespace

    from scenarios import sim_tally

    monkeypatch.setattr(sim_tally, "raw_orders", lambda unit: unit.orders)

    def hall(name: str) -> Any:
        return SimpleNamespace(type_id=SimpleNamespace(name=name), orders=[], is_flying=False)

    def idle_halls(race: str, trainers: frozenset[str], halls: list[str]) -> list[tuple[str, str]]:
        worker = SimpleNamespace(target=lambda snap: 20, worker_count=lambda snap: 12)
        copilot = SimpleNamespace(
            coach=idle_coach(),
            race=SimpleNamespace(name=race, worker_trainers=trainers),
            behaviors={"auto_worker": worker},
            switches=SimpleNamespace(mode=lambda name: "auto"),
        )
        bot: Any = SimpleNamespace(
            copilot=copilot,
            structures=SimpleNamespace(ready=[]),
            larva=[],
            supply_left=4,
            minerals=100,
            vespene=0,
            townhalls=SimpleNamespace(ready=[hall(n) for n in halls]),
        )
        return sim_tally.idle_buildings(bot, SimpleNamespace(own={}), copilot.switches.mode)

    assert idle_halls("zerg", frozenset(), ["HATCHERY", "LAIR", "HIVE"]) == []
    cc = frozenset({"COMMANDCENTER", "ORBITALCOMMAND", "PLANETARYFORTRESS"})
    assert idle_halls("terran", cc, ["ORBITALCOMMAND"]) == [("ORBITALCOMMAND", "auto_worker")]


def test_the_copilots_queens_and_done_steps_are_left_to_it() -> None:
    """2026-11-26, the Zerg session: the player made its own queens as well, saving 350 with
    the copilot's 175 held, and gave both queen steps up after 60 s."""
    from types import SimpleNamespace

    from scenarios.simtest import SimPlayer

    modes = {"auto_supply": "auto", "auto_queens": "auto"}
    race = SimpleNamespace(supply_item="OVERLORD", same_as=lambda item: {"OVERLORD"})
    queens = SimpleNamespace(target=lambda snap: 3)  # a queen a hatchery plus creep queens
    copilot = SimpleNamespace(
        race=race,
        coach=SimpleNamespace(tracker=SimpleNamespace(done={7})),
        switches=SimpleNamespace(mode=lambda name: modes.get(name, "off")),
        behaviors={"auto_queens": queens},
        last_snapshot=object(),
    )
    bot: Any = SimpleNamespace(copilot=copilot)
    player = SimPlayer(load_simtest(), "careful", 1, 480.0)

    def step(item: str, count: int = 1, index: int = 0) -> Any:
        return SimpleNamespace(item=item, count=count, index=index)

    assert player._copilots(bot, step("QUEEN", count=2))
    assert not player._copilots(bot, step("QUEEN", count=4))  # beyond its target: yours
    assert player._copilots(bot, step("OVERLORD"))
    assert not player._copilots(bot, step("SPAWNINGPOOL"))
    assert player._copilots(bot, step("SPAWNINGPOOL", index=7))  # done already
    modes["auto_queens"] = "remind"
    assert not player._copilots(bot, step("QUEEN", count=2))  # remind: you make it
