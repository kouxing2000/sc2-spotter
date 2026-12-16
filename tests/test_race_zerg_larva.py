"""Steven, 2026-11-24: overlords earlier when your units take the larva (auto_supply's
LarvaOverlords, copilot/races/zerg_macro.py; Z19), and the coach's line to build a hatchery
when larva runs short (copilot/races/zerg_coach.py; Z20)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from fakes import SHIPPED as CFG
from fakes import ZERG, Game, config, hatchery, larva, order, rules, unit
from fakes import ZERG_BUILDS as BUILDS
from fakes import ZERG_FACTS as FACTS
from fakes import ZERG_MSG as MSG
from fakes import ZERG_POOL as POOL
from fakes import ZERG_SETTINGS as SETTINGS
from fakes import zerg_snap as snap
from sc2.ids.ability_id import AbilityId

from copilot.coach.build_tracker import load_build
from copilot.config import deep_merge
from copilot.races.zerg_coach import ZergCoach
from copilot.races.zerg_macro import INJECT_BUFF
from copilot.snapshot import BaseInfo, Point, Snapshot, UnitView

OVERLORD = AbilityId.LARVATRAIN_OVERLORD.value
GATHER = AbilityId.HARVEST_GATHER_DRONE.value
BUILD_HATCH = AbilityId.ZERGBUILD_HATCHERY.value
LINGS = AbilityId.LARVATRAIN_ZERGLING.value
DRONE = AbilityId.LARVATRAIN_DRONE.value
MINERAL = 900


# ---------------------------------------------------------------- overlords earlier (Z19)


def zerg(changes: dict[str, Any] | None = None) -> Game:
    game = Game(config(deep_merge({"game": {"race": "zerg"}}, changes or {})))
    game.mineral_fields = {MINERAL: (56.0, 50.0)}
    return game


def at_target(game: Game) -> None:
    """A hatchery with its 16 drones (auto_worker makes none) and a pool."""
    mining = (order(GATHER, target=MINERAL),)
    game.add(unit(1, "HATCHERY", (50.0, 50.0), is_structure=True, ideal_harvesters=16))
    game.add(unit(2, "SPAWNINGPOOL", (44.0, 44.0), is_structure=True))
    game.add(*[unit(100 + i, "DRONE", (54.0, 50.0), orders=mining) for i in range(16)])


def rising(game: Game, larva_tags: tuple[int, ...]) -> list[int]:
    """12 s of supply rising 0.2/s (20 -> 22.4 of 30: 7.6 left at the end) with these larva;
    the larva tags auto_supply morphed into overlords."""
    for i, tag in enumerate(larva_tags):
        game.add(unit(tag, "LARVA", (50.0 + 0.2 * i, 48.0)))
    game.minerals = 1000
    morphed: list[int] = []
    steps = round(12.0 * 22.4 / game.step_loops)
    for k in range(steps + 1):
        used = 20 + 0.2 * (k * game.step_loops / 22.4)
        game.supply = (used, 30)  # exact: the rate rule sees 0.2/s, no rounding spikes
        _, sent = game.tick()
        morphed += [t for t, c in sent if c.ability_id == OVERLORD]
    return morphed


def test_scarce_larva_makes_the_overlord_earlier() -> None:
    """0.2 supply/s, 8 left: the lead rule (25 s) wants 7 in hand, no overlord yet. One idle
    larva: 12 s more lead (37 s: 10 in hand), so it morphs the overlord now, before your next
    unit takes that larva."""
    game = zerg()
    at_target(game)
    assert rising(game, (10,)) == [10]
    supply = game.copilot.behaviors["auto_supply"]
    assert supply.early == 1 and supply.made == 1  # type: ignore[attr-defined]


def test_with_larva_to_spare_the_lead_rule_decides() -> None:
    game = zerg()
    at_target(game)
    assert rising(game, (10, 11, 12)) == []  # 3 idle larva: not scarce


def test_early_overlords_can_be_turned_off() -> None:
    game = zerg({"races": {"zerg": {"early_overlords": {"enabled": False}}}})
    at_target(game)
    assert rising(game, (10,)) == []


def test_an_overlord_on_the_way_is_enough() -> None:
    game = zerg()
    at_target(game)
    game.add(unit(40, "EGG", (50.0, 48.0), orders=(order(OVERLORD),)))
    assert rising(game, (10,)) == []  # 8 + 8 in hand


def test_the_opening_is_left_alone() -> None:
    """Cap 14 (the 13 overlord): scarce larva does not change the opening's rule."""
    game = zerg()
    at_target(game)
    game.add(unit(10, "LARVA", (50.0, 48.0)))
    game.minerals = 1000
    for _ in range(30):
        game.supply = (11, 14)  # 3 left: the opening waits for 1 left
        _, sent = game.tick()
        assert [t for t, c in sent if c.ability_id == OVERLORD] == []


def test_the_overlord_report() -> None:
    game = zerg()
    at_target(game)
    rising(game, (10,))
    report = game.copilot.summary()["reports"]["auto_supply"]
    assert report["made"] == 1 and report["early"] == 1
    assert "1 early" in report["line"]


# ---------------------------------------------------------------- larva short (Z20)


def coach() -> ZergCoach:
    return ZergCoach(CFG.coach, MSG, ZERG, SETTINGS, facts=FACTS)


def busy_larva(n: int, start: int = 10) -> list[UnitView]:
    """Larva you are using (each carries a morph: none idle)."""
    return [
        unit(start + i, "LARVA", (50.0 + 0.2 * i, 48.0), orders=(order(LINGS),)) for i in range(n)
    ]


def on_map(s: Snapshot, bases: list[Point], enemy: Point = (160.0, 50.0)) -> Snapshot:
    """The snapshot's bases (copilot.teams.free_bases_in reads them): the map's `bases`, our
    start at the hatchery, the enemy's at `enemy`."""
    start = BaseInfo((50.0, 50.0), None, None)
    return replace(s, base=start, expansions=tuple(bases), enemy_starts=(enemy,))


def short_run(
    c: ZergCoach,
    own: list[UnitView],
    until: float,
    minerals: int = 500,
    bases: list[Point] | None = None,
    **kw: Any,
) -> list[tuple[float, str]]:
    """The coach every second from 10 s to `until`: (time, text) of each line; with `bases`
    the snapshots know the map's bases (on_map)."""
    out = []
    t = 10.0
    while t <= until:
        s = snap(own, t, minerals=minerals, **kw)
        for r in c.step(on_map(s, bases) if bases is not None else s, "auto", "auto"):
            out.append((t, r.text))
        t += 1.0
    return out


HOME = "幼虫不够了，家里补个孵化场"
EXPAND = "幼虫不够了，去分矿补个孵化场"


def test_larva_short_says_build_a_hatchery() -> None:
    c = coach()
    own = [hatchery(buffs=frozenset({INJECT_BUFF})), POOL, *busy_larva(1)]
    said = short_run(c, own, 39.0, supply=(30, 44))  # then its 10 s cooldown
    assert [t for t, text in said if text == HOME] == [30.0]  # 20 s with no idle larva
    assert c.make_line == "Make: Hatchery [B H] at home"
    assert c.larva_short_fired == 1 and c.larva_short_text == HOME


def test_a_free_base_near_and_safe_is_named() -> None:
    c = coach()
    bases = [(50.0, 50.0), (80.0, 50.0), (150.0, 50.0)]
    own = [hatchery(buffs=frozenset({INJECT_BUFF})), POOL]  # no larva at all
    said = short_run(c, own, 31.0, supply=(30, 44), bases=bases)
    assert (30.0, EXPAND) in said
    assert c.make_line == "Make: Hatchery [B H] at a new base"


def test_a_one_base_build_never_says_expand() -> None:
    """Steven, 2026-11-25: "when 2 v 2, and small map, should avoid create new base" (Z35).
    builds/zerg/onebase.yaml has no HATCHERY step (no build_next "开分矿"), and with it the
    larva-short line names a hatchery at home even when a free base is near and safe."""
    build = load_build(BUILDS / "onebase.yaml")
    assert all(step.item != "HATCHERY" for step in build.steps)
    assert not [step.say for step in build.steps if "分矿" in step.say or "三矿" in step.say]
    c = ZergCoach(CFG.coach, MSG, ZERG, SETTINGS, facts=FACTS, build=build)
    bases = [(50.0, 50.0), (80.0, 50.0), (150.0, 50.0)]
    own = [hatchery(buffs=frozenset({INJECT_BUFF})), POOL]
    said = [text for _, text in short_run(c, own, 31.0, supply=(30, 44), bases=bases)]
    assert HOME in said and EXPAND not in said
    assert c.make_line == "Make: Hatchery [B H] at home"


def test_an_enemy_at_the_free_base_means_home() -> None:
    c = coach()
    own = [hatchery(buffs=frozenset({INJECT_BUFF})), POOL]
    out: list[str] = []
    for t in range(10, 32):
        s = on_map(snap(own, float(t), minerals=500, supply=(30, 44)), [(50.0, 50.0), (80.0, 50.0)])
        enemy = unit(900, "ZERGLING", (82.0, 50.0))
        s = Snapshot(**{**s.__dict__, "enemies": (enemy,)})
        out += [r.text for r in c.step(s, "auto", "auto")]
    assert HOME in out and EXPAND not in out


def test_no_larva_line_without_a_reason() -> None:
    buffed = hatchery(buffs=frozenset({INJECT_BUFF}))
    building = unit(5, "HATCHERY", (80.0, 50.0), is_structure=True, build_progress=0.3)
    walking = unit(120, "DRONE", (60.0, 50.0), orders=(order(BUILD_HATCH, (80.0, 50.0)),))
    queen = unit(30, "QUEEN", (53.0, 50.0), energy=50.0)
    cases: list[tuple[list[UnitView], dict[str, Any]]] = [
        ([buffed], {"minerals": 299}),  # not banked
        ([buffed, *larva(1)], {}),  # an idle larva
        ([buffed, building], {}),  # one is being built
        ([buffed, walking], {}),  # a drone is on her way to build one
        ([buffed], {"supply": (44, 44)}),  # blocked: overlords first
        ([buffed], {"supply": (200, 200)}),  # maxed out
        ([hatchery(), queen], {}),  # the inject is late: inject first
    ]
    for own, kw in cases:
        kw = {"minerals": 500, "supply": (30, 44), **kw}
        c = coach()
        said = short_run(c, [*own, POOL], 40.0, **kw)  # with a pool: only this reason
        assert HOME not in [text for _, text in said], (own, kw)
    c = coach()
    late = short_run(c, [hatchery(), POOL, queen], 40.0, minerals=500, supply=(30, 44))
    assert "注卵" in [text for _, text in late]  # that is the fix instead


def test_no_larva_line_when_larva_would_make_nothing_you_want() -> None:
    """Z29, simtest z-zvtbane 2026-11-24: no spawning pool; the copilot took every larva for
    drones as it hatched with 700-1000 banked, and the line said build a hatchery three
    times. More larva would make nothing you want: the pool is the fix (build_behind says it)."""
    drone_larva = [unit(10, "LARVA", (50.0, 48.0), orders=(order(DRONE),))]  # the copilot's
    kw: dict[str, Any] = {"minerals": 700, "supply": (30, 44)}

    def lines(own: list[UnitView], army: dict[str, float] | None = None, **more: Any) -> list[str]:
        c = coach()
        if army is not None:
            c.army = army  # the build's or the army switch's mix
        return [text for _, text in short_run(c, own, 40.0, **{**kw, **more})]

    assert HOME not in lines([hatchery(), *drone_larva])  # no pool
    piling = lines([hatchery(), *larva(3)])  # no pool, larva piling up: nothing to make
    assert HOME not in piling and not [t for t in piling if t.startswith("幼虫攒满了")]
    assert HOME in lines([hatchery(), POOL, *drone_larva])  # zerglings: the line
    roaches = {"ROACH": 1.0}  # a mix of roaches only (the roach build's has zerglings too)
    warren = unit(3, "ROACHWARREN", (40.0, 40.0), is_structure=True)
    assert HOME not in lines([hatchery(), POOL, *drone_larva], roaches, vespene=100)  # no warren
    assert HOME not in lines([hatchery(), POOL, warren, *drone_larva], roaches)  # no gas
    assert HOME in lines([hatchery(), POOL, warren, *drone_larva], roaches, vespene=100)


def test_the_larva_line_has_a_cooldown() -> None:
    """The same words again only idle_production.same_line_s (60 s) later (deviation 344);
    0: its cooldown and backoff alone, 10 s, then 20 s, then 40 s."""
    own = [hatchery(buffs=frozenset({INJECT_BUFF})), POOL]
    said = [t for t, text in short_run(coach(), own, 100.0, supply=(30, 44)) if text == HOME]
    assert said == [30.0, 90.0]
    cfg = CFG.coach.model_copy(
        update={"idle_production": CFG.coach.idle_production.model_copy(update={"same_line_s": 0})}
    )
    backoff = ZergCoach(cfg, MSG, ZERG, SETTINGS, facts=FACTS)
    said = [t for t, text in short_run(backoff, own, 70.0, supply=(30, 44)) if text == HOME]
    assert said[0] == 30.0 and len(said) <= 3  # 10 s, then 20 s, then 40 s (backoff 2)
    assert said[1] - said[0] >= 10.0


def test_the_larva_line_can_be_turned_off() -> None:
    settings = SETTINGS.model_copy(
        update={"larva_short": SETTINGS.larva_short.model_copy(update={"enabled": False})}
    )
    c = ZergCoach(CFG.coach, MSG, ZERG, settings, facts=FACTS)
    own = [hatchery(buffs=frozenset({INJECT_BUFF})), POOL]
    assert HOME not in [text for _, text in short_run(c, own, 40.0, supply=(30, 44))]


def test_larva_piling_up_still_says_make_units() -> None:
    c = coach()
    own = [hatchery(), unit(2, "SPAWNINGPOOL", (44.0, 44.0), is_structure=True), *larva(3)]
    said = rules(
        c.step(snap(own, 10.0, minerals=100), "auto", "auto")
        + c.step(snap(own, 13.5, minerals=100), "auto", "auto")
    )
    assert said["idle_production"].text.startswith("幼虫攒满了")


def test_the_window_covers_short_s_at_game_times() -> None:
    """Evaluations at game loops (every 0.536 s, not whole seconds): the window must still
    reach 20 s (zerg_larva run 2: it stayed just under and the line never came)."""
    c = coach()
    own = [hatchery(buffs=frozenset({INJECT_BUFF})), POOL]
    said = []
    for loop in range(224, 224 + 24 * 50, 12):  # 10 s to about 60 s, every 12 loops
        t = loop / 22.4
        said += [
            r.text for r in c.step(snap(own, t, minerals=500, supply=(30, 44)), "auto", "auto")
        ]
    assert HOME in said


# ---------------------------------------------------------------- the shared money hold (Z21)


def opening(drones: int, minerals: int) -> Game:
    """13/14 (the 13 overlord is wanted), `drones` mining, two larva."""
    game = zerg()
    mining = (order(GATHER, target=MINERAL),)
    game.add(unit(1, "HATCHERY", (50.0, 50.0), is_structure=True, ideal_harvesters=16))
    game.add(*[unit(100 + i, "DRONE", (54.0, 50.0), orders=mining) for i in range(drones)])
    game.add(unit(10, "LARVA", (50.0, 48.0)), unit(11, "LARVA", (50.2, 48.0)))
    game.minerals, game.supply = minerals, (13, 14)
    return game


def drone_morphs(sent: list[tuple[int, Any]]) -> list[int]:
    return [t for t, c in sent if c.ability_id == AbilityId.LARVATRAIN_DRONE.value]


def test_the_13_overlord_is_saved_for_from_9_s_away() -> None:
    """Zerg's max_hold_s 10: with 12 drones (10.8 a second) 100 is 9.3 s off at 0 minerals:
    it holds, no 14th drone takes the money first."""
    game = opening(drones=12, minerals=0)
    game.tick()
    game.minerals = 50
    _, sent = game.tick()
    assert drone_morphs(sent) == []
    assert game.copilot.budget.last.get("auto_supply") == 50  # Save 50: Overlord


def test_no_saving_when_the_money_is_far_off() -> None:
    """3 drones (2.7 a second): 100 is 37 s off: no hold, a drone is made meanwhile."""
    game = opening(drones=3, minerals=0)
    game.tick()
    game.minerals = 50
    sent = []
    for _ in range(3):
        sent += drone_morphs(game.tick()[1])
    assert sent  # the 50 went to a drone


def test_your_spending_of_the_held_money_is_said() -> None:
    """The copilot holds 60 for the 13 overlord; you morph zerglings with it: the shared
    money_taken says it (先补领主), and Zerg's own 补领主 does not say it a second time."""
    game = opening(drones=12, minerals=60)
    for _ in range(3):
        game.tick()  # held: Save 60: Overlord
    assert game.copilot.budget.last.get("auto_supply") == 60
    game.human_command(LINGS, [11])
    game.minerals = 10
    lines = []
    for _ in range(round(6.0 * 22.4 / game.step_loops)):
        game.tick()
    lines = [text for text, _ in game.speaker.lines]
    assert any(line.startswith("钱被用了，先补领主") for line in lines)  # then its hotkey
    assert not any(line.startswith(("卡人口！补领主", "快卡人口了，补领主")) for line in lines)


def test_one_occasion_one_line() -> None:
    """While money_taken has its occasion, Zerg's auto-mode supply lines stay quiet; with no
    occasion (no larva, money there) they speak."""
    own = [hatchery()]
    c = coach()
    c.money_short = (100, "OVERLORD")
    out: list[str] = []
    for t in (10.0, 11.0, 12.0, 13.0, 14.0):
        out += [r.text for r in c.step(snap(own, t, minerals=500, supply=(30, 30)), "auto", "auto")]
    assert "卡人口！补领主" not in out
    assert "钱被用了，先补领主" in out
    c = coach()
    out = []
    for t in (10.0, 11.0, 12.0, 13.0, 14.0):
        out += [r.text for r in c.step(snap(own, t, minerals=500, supply=(30, 30)), "auto", "auto")]
    assert "卡人口！补领主" in out and "钱被用了，先补领主" not in out
