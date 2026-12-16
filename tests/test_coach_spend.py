"""The coach after the opening (Steven, 2026-11-27, after a PvZ game: "我怎么感觉他的后期提示
就不明显啊? 我为什么感觉他总是不让我去多补点兵营? 他没有说让我补到6个兵营啊 我的钱花不光, 他也
不知道怎么让我去花掉它, 他对我的兵种攻防也不管 文献馆也没让我造啊"). Every race (docs/agents.md:
"能三个种族都用的, 就三个种族都用"):

- a step left behind is skipped ("先跳过星门") and the build goes on (copilot/coach/rules_skip.py)
- banked minerals get a use: a building the army needs, an upgrade building, expand
  (copilot/coach/spend.py)
- production_more says how many to have: the build's number, or what the income keeps busy
- an idle upgrade building is told the next level, or what that level needs first
  (copilot/coach/upgrades.py)

No SC2."""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import pytest
from fakes import building, coach_for, coach_snap, config, order, unit, worker

from copilot.coach.build_tracker import BuildOrder, load_build
from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach, Reminder

RACES = ("terran", "protoss", "zerg")
TRAIN = 999  # an order's ability: busy (no rule reads which one)


@dataclass(frozen=True)
class Race:
    hall: str
    worker: str
    supply: str
    prod: str  # a production building (Zerg: the pool)
    unit: str  # made at it
    other: str  # another building, no prerequisite but the hall
    lab: str  # where the first upgrade chain is researched
    l1: str
    l2: str
    l2_needs: str  # what level 2 needs first
    army: str  # a unit the first chain helps


R = {
    "terran": Race(
        "COMMANDCENTER",
        "SCV",
        "SUPPLYDEPOT",
        "BARRACKS",
        "MARINE",
        "ENGINEERINGBAY",
        "ENGINEERINGBAY",
        "TERRANINFANTRYWEAPONSLEVEL1",
        "TERRANINFANTRYWEAPONSLEVEL2",
        "ARMORY",
        "MARINE",
    ),
    "protoss": Race(
        "NEXUS",
        "PROBE",
        "PYLON",
        "GATEWAY",
        "ZEALOT",
        "FORGE",
        "FORGE",
        "PROTOSSGROUNDWEAPONSLEVEL1",
        "PROTOSSGROUNDWEAPONSLEVEL2",
        "TWILIGHTCOUNCIL",
        "ZEALOT",
    ),
    "zerg": Race(
        "HATCHERY",
        "DRONE",
        "OVERLORD",
        "SPAWNINGPOOL",
        "ZERGLING",
        "EVOLUTIONCHAMBER",
        "EVOLUTIONCHAMBER",
        "ZERGMISSILEWEAPONSLEVEL1",
        "ZERGMISSILEWEAPONSLEVEL2",
        "LAIR",
        "ROACH",
    ),
}


def build_file(
    tmp_path: Path, race: str, steps: list[tuple[int, str, str]], army: dict[str, int]
) -> BuildOrder:
    """steps: (supply, item, words)."""
    lines = [f"name: test\nrace: {race}\nsteps:"]
    lines += [f"  - {{ supply: {s}, item: {item}, say: {say} }}" for s, item, say in steps]
    if army:
        lines.append("army:")
        lines += [f"  {u}: {share}" for u, share in army.items()]
    path = tmp_path / "spend_build.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return load_build(path)


def lines(
    coach: Coach,
    own: list[Any],
    t: float,
    minerals: int = 0,
    vespene: int = 0,
    upgrades: tuple[str, ...] = (),
    income: float = 0.0,
) -> list[Reminder]:
    s = replace(
        coach_snap(own, t, upgrades=upgrades),
        minerals=minerals,
        vespene=vespene,
        income_minerals=income,
    )
    return coach.step(s, "auto", "auto")


def run(
    coach: Coach,
    own: Any,
    start: float,
    end: float,
    rules: tuple[str, ...],
    every: float = 0.5,
    **kw: Any,
) -> list[tuple[float, Reminder]]:
    """`own`: the units, or a function of the time that gives them. `every`: the coach's step
    (2 s only through long stretches whose units and money do not change and where no time
    or gap is asserted: what is said there still holds at the next step; a run whose times
    are asserted is stepped at 0.5 s)."""
    out = []
    t = start
    while t < end:
        units = own(t) if callable(own) else own
        out += [(t, r) for r in lines(coach, units, t, **kw) if r.rule in rules]
        t += every
    return out


def base(r: Race, *extra: Any) -> list[Any]:
    return [building(1, r.hall), worker(2, r.worker), building(3, r.supply), *extra]


def busy(tag: int, name: str, **kw: Any) -> Any:
    return unit(tag, name, is_structure=True, orders=[order(TRAIN)], **kw)


STEP_RULES = ("build_next", "build_behind", "build_skip", "build_prereq")


# ---------------------------------------------------------------- a step left behind


@pytest.mark.parametrize("race", RACES)
def expanded(r: Race) -> Any:
    """Our units, a second townhall from 5 s (the build's expansion step done: you moved on)."""

    def own(t: float) -> list[Any]:
        return base(r) + ([building(9, r.hall)] if t >= 5.0 else [])

    return own


def moved_on_build(tmp_path: Path, race: str) -> BuildOrder:
    r = R[race]
    steps = [(12, r.prod, "生产"), (12, r.unit, "兵"), (12, r.hall, "开矿"), (12, r.other, "别的")]
    return build_file(tmp_path, race, steps, {})


@pytest.mark.parametrize("race", RACES)
def test_a_step_behind_a_minute_is_skipped_with_what_needs_it(race: str, tmp_path: Path) -> None:
    """Behind 60 s (doable, paid for) and a later step done (you expanded): "先跳过兵营" once;
    the marine after it (made at the barracks, none there) goes with it; the engineering bay is
    next."""
    r = R[race]
    facts = GameFacts(costs={r.prod: (150, 0), r.other: (125, 0)})
    coach = coach_for(race, moved_on_build(tmp_path, race), facts=facts)
    said = run(coach, expanded(r), 0.0, 61.0, STEP_RULES, minerals=400)
    assert coach.make_line is not None and coach.make_line.startswith("Skipped: ")
    said += run(coach, expanded(r), 61.0, 74.0, STEP_RULES, minerals=400)  # next behind: 75 s
    words = load_messages(race=race)
    assert [x.rule for _, x in said] == ["build_next", "build_behind", "build_skip", "build_next"]
    skip_t, skip = said[2]
    assert 60.0 <= skip_t <= 61.0
    assert skip.text == words.reminder("build_skip").format(name="生产")
    assert said[3][0] == skip_t and said[3][1].text == words.build_line("build_next", "别的")
    assert coach.tracker is not None and set(coach.tracker.skipped) == {0, 1}
    assert coach.next_line is not None and coach.next_line.startswith("Next: ")
    # done later, it counts as done; never the next step again. The unit that went with it is
    # in the build again (deviation 207): its building is there now
    lines(coach, base(r, building(9, r.hall), building(10, r.prod)), 81.0, minerals=400)
    assert 0 in coach.tracker.done and 0 not in coach.tracker.skipped
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.index == 1 and not coach.tracker.skipped
    summary = coach.build_summary()
    assert summary is not None and summary["skipped"] == []


@pytest.mark.parametrize("race", RACES)
def test_without_dependents_back_what_went_with_it_stays_skipped(race: str, tmp_path: Path) -> None:
    """build_skip.dependents_back false: as before deviation 207, the unit stays skipped once
    its building is done; the step after it is next."""
    r = R[race]
    facts = GameFacts(costs={r.prod: (150, 0), r.other: (125, 0)})
    changes = {"build_skip": {"dependents_back": False}}
    coach = coach_for(race, moved_on_build(tmp_path, race), changes, facts=facts)
    run(coach, expanded(r), 0.0, 74.0, STEP_RULES, minerals=400)
    lines(coach, base(r, building(9, r.hall), building(10, r.prod)), 81.0, minerals=400)
    assert coach.tracker is not None and set(coach.tracker.skipped) == {1}
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.index == 3


def test_the_3rax_game_brings_stim_and_combat_shield_back_with_the_tech_lab() -> None:
    """runs/20261206-210858 (3rax, TvZ): the tech lab, due from 2:54, skipped at 4:06 with stim
    and Combat Shield (made at it, none there); the player started it at 4:11. From the order
    on, stim is the build's next step again ("下一步: 兴奋剂" once the lab is done), and Combat
    Shield is in the build (it was never researched that game)."""
    build = load_build("builds/terran/3rax.yaml")
    labs = {"BARRACKSTECHLAB": (50, 25), "STIMPACK": (100, 100), "SHIELDWALL": (100, 100)}
    coach = coach_for("terran", build, facts=GameFacts(costs=labs))
    hall = [building(1, "COMMANDCENTER"), worker(2, "SCV")]
    lines(coach, hall, 0.0)  # what the game started with
    index = {s.item: s.index for s in reversed(build.steps)}  # an item's first step
    names = ["SUPPLYDEPOT", "BARRACKS", "REFINERY", "REAPER", "ORBITALCOMMAND", "COMMANDCENTER"]
    names += ["SUPPLYDEPOT", "BARRACKSREACTOR", "BARRACKS", "BARRACKS", "ENGINEERINGBAY"]
    own = [*hall, *(building(10 + i, name) for i, name in enumerate(names))]

    def at(t: float, units: list[Any]) -> list[Reminder]:
        s = replace(coach_snap(units, t, supply=37), minerals=400, vespene=200)
        return coach.step(s, "auto", "auto")

    t, said = 170.0, []
    while t < 250.0 and not said:
        said = [r for r in at(t, own) if r.rule == "build_skip"]
        t += 0.5
    assert said and coach.tracker is not None
    lab, stim, shield = index["BARRACKSTECHLAB"], index["STIMPACK"], index["SHIELDWALL"]
    assert {lab, stim, shield} <= set(coach.tracker.skipped)
    # the player puts the tech lab on a barracks, 5 s later
    heard = [r for r in at(t + 5.0, [*own, building(40, "BARRACKSTECHLAB", progress=0.3)])]
    assert not {stim, shield} & set(coach.tracker.skipped)
    assert coach.status is not None and coach.status.current is not None
    assert coach.status.current.item == "STIMPACK"
    heard += at(t + 30.0, [*own, building(40, "BARRACKSTECHLAB")])
    said = [r.text for r in heard if r.rule == "build_next"]
    assert said and all("兴奋剂" in text for text in said)
    summary = coach.build_summary()
    assert summary is not None and summary["skipped"] == []


@pytest.mark.parametrize("race", RACES)
def test_a_step_passed_by_two_later_ones_is_skipped_after_a_minute(
    race: str, tmp_path: Path
) -> None:
    """Never paid for (no gas), but two later steps done: skipped once due 60 s; no "behind"."""
    r = R[race]
    build = build_file(
        tmp_path, race, [(12, r.other, "别的"), (12, r.prod, "生产"), (12, r.prod, "第二个")], {}
    )
    facts = GameFacts(costs={r.other: (125, 100), r.prod: (150, 0)})
    coach = coach_for(race, build, facts=facts)

    def own(t: float) -> list[Any]:
        return base(r) + ([building(10, r.prod), building(11, r.prod)] if t >= 5.0 else [])

    said = run(coach, own, 0.0, 70.0, STEP_RULES, minerals=400)
    assert [x.rule for _, x in said] == ["build_next", "build_skip"]
    assert 60.0 <= said[1][0] <= 61.0
    assert coach.next_line == "Build done, 1 skipped"


@pytest.mark.parametrize("race", RACES)
def test_waiting_for_a_building_on_the_way_does_not_count(race: str, tmp_path: Path) -> None:
    """The level waits for its lab, being built: no skip, however long; from when the lab is
    done, passed_s again."""
    r = R[race]
    build = build_file(
        tmp_path, race, [(12, r.l1, "升级"), (12, r.prod, "生产"), (12, r.prod, "第二个")], {}
    )
    coach = coach_for(race, build)

    def own(t: float) -> list[Any]:
        lab = building(12, r.lab, progress=0.5 if t < 120.0 else 1.0)
        return base(r, lab) + ([building(10, r.prod), building(11, r.prod)] if t >= 5.0 else [])

    assert run(coach, own, 0.0, 179.0, ("build_skip",), every=2.0) == []  # 120.0: a step
    skips = run(coach, own, 179.0, 182.0, ("build_skip",))
    assert len(skips) == 1 and 180.0 <= skips[0][0] <= 181.0


@pytest.mark.parametrize("race", RACES)
def test_a_slow_start_or_a_step_much_of_the_build_needs_is_kept(race: str, tmp_path: Path) -> None:
    """Nothing later done (a slow start): the step stays the next one, however long. A step that
    more than max_dependents later steps need (the first barracks, gateway, pool: here 4 units
    made at it) stays too, though you moved on."""
    r = R[race]
    facts = GameFacts(costs={r.prod: (150, 0), r.other: (125, 0)})
    slow = coach_for(race, moved_on_build(tmp_path, race), facts=facts)
    assert run(slow, base(r), 0.0, 200.0, ("build_skip",), every=2.0, minerals=400) == []
    steps = [(12, r.prod, "生产")] + [(12, r.unit, f"兵{i}") for i in range(4)]
    needed = build_file(tmp_path, race, [*steps, (12, r.hall, "开矿"), (12, r.other, "别的")], {})
    coach = coach_for(race, needed, facts=facts)
    rules = ("build_skip",)
    assert run(coach, expanded(r), 0.0, 200.0, rules, every=2.0, minerals=400) == []
    assert coach.next_line is not None and coach.next_line.endswith("BEHIND")


def test_skip_off_keeps_the_step(tmp_path: Path) -> None:
    r = R["terran"]
    build = build_file(tmp_path, "terran", [(12, r.prod, "生产"), (12, r.other, "别的")], {})
    facts = GameFacts(costs={r.prod: (150, 0)})
    coach = coach_for("terran", build, {"build_skip": {"enabled": False}}, facts=facts)
    assert run(coach, base(r), 0.0, 200.0, ("build_skip",), every=2.0, minerals=400) == []
    assert coach.next_line is not None and coach.next_line.endswith("BEHIND")


# ---------------------------------------------------------------- upgrades


def upgrade_coach(
    race: str, tmp_path: Path, steps: list[tuple[int, str, str]] | None = None
) -> Coach:
    r = R[race]
    build = build_file(tmp_path, race, steps or [(200, r.other, "别的")], {r.army: 1})
    facts = GameFacts(costs={r.l1: (100, 100), r.l2: (150, 150)})
    return coach_for(race, build, facts=facts)


@pytest.mark.parametrize("race", RACES)
def test_an_idle_lab_is_told_the_next_level_twice_at_most(race: str, tmp_path: Path) -> None:
    """At once, and once more a minute or more later; never a third time (up to 5:00)."""
    r = R[race]
    coach = upgrade_coach(race, tmp_path)
    own = base(r, building(12, r.lab), building(13, r.l2_needs))
    money: dict[str, Any] = {"minerals": 500, "vespene": 500, "upgrades": (r.l1,)}
    said = run(coach, own, 0.0, 2.0, ("upgrade_next",), **money)
    words = load_messages(race=race)
    assert len(said) == 1
    line = said[0][1]
    assert line.text == words.reminder("upgrade_next").format(
        maker=words.unit_name(r.lab), item=words.upgrade_names[r.l2]
    )
    assert coach.make_line is not None and coach.make_line.startswith("Upgrade: ")
    assert coach.make_line.isascii()
    said += run(coach, own, 2.0, 300.0, ("upgrade_next",), **money)
    times = [t for t, _ in said]
    assert len(times) == 2 and times[1] - times[0] >= 60.0


@pytest.mark.parametrize("race", RACES)
def test_a_level_needing_a_missing_building_names_it(race: str, tmp_path: Path) -> None:
    """Named when it can be started now: an armory needs a factory, a twilight council a
    cybernetics core, a lair a pool; without those, nothing is said yet."""
    r = R[race]
    ready = {"terran": "FACTORY", "protoss": "CYBERNETICSCORE", "zerg": "SPAWNINGPOOL"}[race]
    early = run(
        upgrade_coach(race, tmp_path),
        base(r, building(12, r.lab)),
        0.0,
        5.0,
        ("upgrade_next",),
        minerals=500,
        vespene=500,
        upgrades=(r.l1,),
    )
    assert early == []
    coach = upgrade_coach(race, tmp_path)
    own = base(r, building(12, r.lab), building(14, ready))
    said = run(coach, own, 0.0, 2.0, ("upgrade_next",), minerals=500, vespene=500, upgrades=(r.l1,))
    words = load_messages(race=race)
    assert [x.text for _, x in said] == [
        words.reminder("upgrade_prereq").format(
            item=words.upgrade_names[r.l2], building=words.unit_name(r.l2_needs)
        )
    ]
    assert said[0][1].keys == coach.hotkeys.get(r.l2_needs)


@pytest.mark.parametrize("race", RACES)
def test_no_upgrade_line_when_busy_short_or_the_build_has_it(race: str, tmp_path: Path) -> None:
    r = R[race]
    rules = ("upgrade_next",)
    coach = upgrade_coach(race, tmp_path)
    working = base(r, busy(12, r.lab), building(13, r.l2_needs))
    assert run(coach, working, 0.0, 5.0, rules, minerals=500, vespene=500, upgrades=(r.l1,)) == []
    idle = base(r, building(12, r.lab), building(13, r.l2_needs))
    assert run(coach, idle, 5.0, 10.0, rules, minerals=100, vespene=0, upgrades=(r.l1,)) == []
    # +1 is a step the build still has: build_next says it, not upgrade_next
    has_it = upgrade_coach(race, tmp_path, [(200, r.l1, "升级")])
    assert run(has_it, idle, 0.0, 5.0, rules, minerals=500, vespene=500) == []


def test_every_chain_is_real_and_named_in_both_languages() -> None:
    from sc2.ids.upgrade_id import UpgradeId

    cfg = config()
    for race in RACES:
        chains = cfg.races[race].upgrades
        assert chains, race
        for language in ("zh", "en"):
            names = load_messages(race=race, language=language).upgrade_names
            assert set(names) <= set(UpgradeId.__members__)
            for chain in chains:
                assert set(chain.levels) <= set(names), (race, language)


# ---------------------------------------------------------------- what to spend on

TECH = {
    # army, what we have (but the base), the building said, the unit it is for
    "terran": ({"MARINE": 10, "SIEGETANK": 4}, ["BARRACKS"], "FACTORY", "SIEGETANK"),
    "protoss": (
        {"ZEALOT": 10, "HIGHTEMPLAR": 3},
        ["GATEWAY", "CYBERNETICSCORE", "TWILIGHTCOUNCIL"],
        "TEMPLARARCHIVE",
        "HIGHTEMPLAR",
    ),
    "zerg": ({"ROACH": 10, "HYDRALISK": 5}, ["SPAWNINGPOOL", "ROACHWARREN"], "LAIR", "HYDRALISK"),
}


def tech_coach(race: str, tmp_path: Path, steps: list[tuple[int, str, str]] | None = None) -> Coach:
    army = TECH[race][0]
    build = build_file(tmp_path, race, steps or [(200, R[race].other, "别的")], army)
    return coach_for(race, build)


def tech_own(race: str) -> list[Any]:
    have = TECH[race][1]
    return base(R[race], *(busy(20 + i, name) for i, name in enumerate(have)))


@pytest.mark.parametrize("race", RACES)
def test_banked_minerals_build_what_the_army_needs(race: str, tmp_path: Path) -> None:
    """ "晶矿多了: 造圣堂文献馆, 高阶圣堂武士要用": the production is busy at its number (the
    income keeps no more busy), so the money goes to tech; twice at most, 45 s apart."""
    _, _, wanted, for_unit = TECH[race]
    coach = tech_coach(race, tmp_path)
    said = run(coach, tech_own(race), 0.0, 200.0, ("bank_minerals",), minerals=800, income=100)
    words = load_messages(race=race)
    text = words.reminder("spend_tech").format(
        building=words.unit_name(wanted), unit=words.unit_name(for_unit)
    )
    tech = [t for t, x in said if x.text == text]
    assert len(tech) == 2 and tech[1] - tech[0] >= 45.0
    assert said[0][1].text == text
    # then the plain line, twice at most too: never the same words over and over
    others = [x.text for _, x in said if x.text != text]
    assert others and set(others) == {words.reminder("bank_minerals")} and len(others) <= 2


@pytest.mark.parametrize("race", RACES)
def test_tech_the_build_still_has_is_left_to_the_build(race: str, tmp_path: Path) -> None:
    _, _, wanted, _ = TECH[race]
    coach = tech_coach(race, tmp_path, [(200, wanted, "科技")])
    said = run(coach, tech_own(race), 60.0, 90.0, ("bank_minerals",), minerals=800, income=100)
    tech = load_messages(race=race).reminder("spend_tech").split("{")[0]
    assert said and not any(x.text.startswith(tech) for _, x in said)


@pytest.mark.parametrize("unit_name, maker", [("MARAUDER", "BARRACKS"), ("RAVEN", "STARPORT")])
def test_the_game_s_generic_tech_lab_is_the_one_on_its_maker(
    unit_name: str, maker: str, tmp_path: Path
) -> None:
    """SC2's tech_requirement for a marauder or a raven is the generic TECHLAB, a type no unit
    has: "晶矿多了: 造TECHLAB, 掠夺者要用" with a barracks tech lab there (Steven's game
    runs/20261204-172623, 4 times; the 3rax simtest once bank_minerals spoke, deviation 205),
    "先造TECHLAB, 渡鸦要用" in a simtest. It is the tech lab on its maker."""
    from copilot.coach.requirements import needs

    facts = GameFacts(requires={unit_name: "TECHLAB"}, attached={unit_name: True})
    assert needs(unit_name, facts).addon == f"{maker}TECHLAB"
    assert needs(unit_name, facts).building is None
    r = R["terran"]
    build = build_file(tmp_path, "terran", [(200, r.other, "别的")], {"MARINE": 10, unit_name: 4})
    words = load_messages(race="terran")
    tech = words.reminder("spend_tech").split("{")[0]
    lab = f"{maker}TECHLAB"
    have = [busy(20, "BARRACKS"), busy(21, maker), busy(22, lab)]
    if maker == "STARPORT":
        have.append(busy(23, "FACTORY"))
    said = run(
        coach_for("terran", build, facts=facts),
        base(r, *have),
        0.0,
        200.0,
        ("bank_minerals",),
        every=2.0,
        minerals=800,
        income=100,
    )
    assert said and not any(x.text.startswith(tech) for _, x in said)
    assert not any("TECHLAB" in x.text for _, x in said)
    said = run(
        coach_for("terran", build, facts=facts),
        base(r, *(u for u in have if u.type_name != lab)),
        0.0,
        200.0,
        ("bank_minerals",),
        every=2.0,
        minerals=800,
        income=100,
    )
    text = words.reminder("spend_tech").format(
        building=words.unit_name(lab), unit=words.unit_name(unit_name)
    )
    assert text in [x.text for _, x in said]


@pytest.mark.parametrize("race", RACES)
def test_no_upgrade_building_by_five_minutes(race: str, tmp_path: Path) -> None:
    r = R[race]
    have = {"terran": "BARRACKS", "protoss": "GATEWAY", "zerg": "ROACHWARREN"}[race]
    build = build_file(tmp_path, race, [(200, r.supply, "补给")], {r.army: 1})
    coach = coach_for(race, build)
    own = base(
        r, busy(20, have), busy(21, "SPAWNINGPOOL") if race == "zerg" else worker(21, r.worker)
    )
    words = load_messages(race=race)
    text = words.reminder("spend_upgrades").format(building=words.unit_name(r.lab))
    early = run(coach, own, 0.0, 299.0, ("bank_minerals",), minerals=800, income=100)
    assert early and all(x.text != text for _, x in early)
    late = run(coach, own, 299.0, 310.0, ("bank_minerals",), minerals=800, income=100)
    assert [x.text for _, x in late][:1] == [text]


@pytest.mark.parametrize("race", RACES)
def test_every_base_full_expand(race: str, tmp_path: Path) -> None:
    r = R[race]
    build = build_file(tmp_path, race, [(200, r.supply, "补给")], {})
    facts = GameFacts(costs={coach_for(race, build).expansion or r.hall: (400, 0)})
    coach = coach_for(race, build, facts=facts)
    workers = [worker(100 + i, r.worker) for i in range(16)]
    said = run(coach, base(r, *workers), 0.0, 10.0, ("bank_minerals",), minerals=800)
    assert [x.text for _, x in said][:1] == [load_messages(race=race).reminder("spend_expand")]
    few = run(
        coach_for(race, build, facts=facts), base(r), 0.0, 10.0, ("bank_minerals",), minerals=800
    )
    assert few and all(x.text != load_messages(race=race).reminder("spend_expand") for _, x in few)


# ---------------------------------------------------------------- production's number


def more_lines(coach: Coach, own: Any, end: float, start: float = 0.0, **kw: Any) -> list[str]:
    return [x.text for _, x in run(coach, own, start, end, ("idle_production",), **kw)]


@pytest.mark.parametrize(("race", "kind"), [("terran", "BARRACKS"), ("protoss", "GATEWAY")])
def test_all_busy_says_how_many_from_the_income(race: str, kind: str, tmp_path: Path) -> None:
    """Income 2000 a minute, 3/4 for production, 3 busy: Protoss 300 a gateway -> 5; Terran 170 a
    barracks -> 9."""
    r = R[race]
    coach = coach_for(race, build_file(tmp_path, race, [(200, r.other, "别的")], {}))
    own = base(r, *(busy(20 + i, kind) for i in range(3)))
    said = more_lines(coach, own, 85.0, start=60.0, minerals=1000, income=2000)
    words = load_messages(race=race)
    name = words.unit_name(kind)
    target = {"terran": 9, "protoss": 5}[race]
    expected = words.reminder("production_more_to").format(
        name=name, target=words.many(target, name)
    )
    assert said == [expected]
    assert coach.make_line is not None and f"to {target}" in coach.make_line


def test_the_build_s_number_without_an_income(tmp_path: Path) -> None:
    """Six gateways in the build (Steven: "他没有说让我补到6个兵营啊"): "补到六个传送门"."""
    r = R["protoss"]
    steps = [(200, "FORGE", "锻炉")] + [(200, "GATEWAY", f"传送门{i}") for i in range(6)]
    coach = coach_for("protoss", build_file(tmp_path, "protoss", steps, {}))
    own = base(r, *(busy(20 + i, "GATEWAY") for i in range(3)))
    words = load_messages(race="protoss")
    name = words.unit_name("GATEWAY")
    assert more_lines(coach, own, 25.0, minerals=1000) == [
        words.reminder("production_more_to").format(name=name, target=words.many(6, name))
    ]


def test_at_the_number_production_is_quiet_and_the_money_goes_elsewhere(tmp_path: Path) -> None:
    r = R["protoss"]
    coach = coach_for("protoss", build_file(tmp_path, "protoss", [(200, "FORGE", "锻炉")], {}))
    own = base(r, *(busy(20 + i, "GATEWAY") for i in range(3)))
    said = run(
        coach, own, 60.0, 90.0, ("idle_production", "bank_minerals"), minerals=1000, income=1200
    )
    assert [x.rule for _, x in said][:1] == ["bank_minerals"]
    assert "idle_production" not in [x.rule for _, x in said]


def test_a_reactor_counts_twice(tmp_path: Path) -> None:
    r = R["terran"]
    coach = coach_for("terran", build_file(tmp_path, "terran", [(200, r.other, "别的")], {}))
    own = base(r, *(busy(20 + i, "BARRACKS", addon="REACTOR") for i in range(2)))
    words = load_messages(race="terran")
    name = words.unit_name("BARRACKS")
    # 1500 a minute: 1125 for production, 2 x 2 x 170 = 680 spent: 3 more -> 5 (7 without the
    # reactors)
    assert more_lines(coach, own, 85.0, start=60.0, minerals=1000, income=1500) == [
        words.reminder("production_more_to").format(name=name, target=words.many(5, name))
    ]


def test_a_moment_idle_between_units_still_counts_as_busy(tmp_path: Path) -> None:
    """A gateway idle under idle_production.idle_s between units (a warp gate just ready): the
    20 s of all busy go on; no income: one more ("再造一个")."""
    r = R["protoss"]
    coach = coach_for("protoss", build_file(tmp_path, "protoss", [(200, "FORGE", "锻炉")], {}))

    def own(t: float) -> list[Any]:
        blink = building(21, "GATEWAY") if int(t) % 3 == 0 else busy(21, "GATEWAY")
        return base(r, busy(20, "GATEWAY"), blink)

    words = load_messages(race="protoss")
    name = words.unit_name("GATEWAY")
    assert more_lines(coach, own, 25.0, minerals=1000) == [
        words.reminder("production_more").format(name=name)
    ]


# a production building the army mix uses, one it does not (tech), what the tech one would be
# told to make, and the mix (deviation 205)
TECH_IDLE = {
    "terran": ("BARRACKS", "FACTORY", "HELLION", {"MARINE": 12, "MARAUDER": 3}),
    "protoss": ("GATEWAY", "ROBOTICSFACILITY", "IMMORTAL", {"ZEALOT": 10}),
}
TECH_COSTS = GameFacts(
    costs={
        "MARINE": (50, 0),
        "HELLION": (100, 0),
        "WIDOWMINE": (75, 25),
        "ZEALOT": (100, 0),
        "IMMORTAL": (275, 100),
    }
)


def tech_idle_lines(
    race: str, tmp_path: Path, army: dict[str, int], changes: dict[str, Any] | None = None
) -> list[tuple[float, Reminder]]:
    """Three busy production buildings of the mix, the tech one idle all along, 1500 banked
    (the 3rax game from 7:30: barracks busy, the factory idle)."""
    made, tech, _, _ = TECH_IDLE[race]
    build = build_file(tmp_path, race, [(200, R[race].other, "别的")], army)
    coach = coach_for(race, build, changes, facts=TECH_COSTS)
    own = base(R[race], *(busy(20 + i, made) for i in range(3)), building(30, tech))
    rules = ("idle_production", "bank_minerals")
    return run(coach, own, 60.0, 130.0, rules, minerals=1500, vespene=500, income=1500)


def tech_idle_text(race: str) -> str:
    _, tech, tech_unit, _ = TECH_IDLE[race]
    words = load_messages(race=race)
    return words.reminder("idle_production").format(
        name=words.unit_name(tech), unit=words.unit_name(tech_unit)
    )


@pytest.mark.parametrize("race", ["terran", "protoss"])
def test_a_tech_building_the_army_mix_does_not_use_is_not_watched(
    race: str, tmp_path: Path
) -> None:
    """runs/20261206-210858 (3rax): the factory, there for the starport, idle from 7:30 to the
    end: "工厂空闲: 造恶火" eight times, and nothing about the 800-2700 banked. With the mix's
    production all busy, it now says how many barracks to have; the factory is not named."""
    made = TECH_IDLE[race][0]
    said = tech_idle_lines(race, tmp_path, TECH_IDLE[race][3])
    words = load_messages(race=race)
    texts = [x.text for _, x in said]
    assert tech_idle_text(race) not in texts
    # "兵营都在忙, 钱也攒着: 再造一个" or "...: 补到" (the number)
    name = words.unit_name(made)
    keys = ("production_more", "production_more_to")
    marks = [words.reminder(k).split("{name}")[1].split("{")[0] for k in keys]
    assert any(text.startswith(name + mark) for text in texts for mark in marks)


@pytest.mark.parametrize("race", ["terran", "protoss"])
def test_mix_only_off_or_no_army_shares_watch_every_production_building(
    race: str, tmp_path: Path
) -> None:
    """idle_production.mix_only false, or a build without army shares: the idle tech building
    is named as before ("工厂空闲: 造恶火"), and production is not all busy."""
    idle = tech_idle_text(race)
    off = tech_idle_lines(
        race, tmp_path, TECH_IDLE[race][3], {"idle_production": {"mix_only": False}}
    )
    assert [x.text for _, x in off][:1] == [idle]
    no_army = tech_idle_lines(race, tmp_path, {})
    assert [x.text for _, x in no_army][:1] == [idle]


def test_a_bio_build_switched_to_mines_watches_the_factory() -> None:
    """`!army mines` puts a widow mine in the mix: the factory makes part of it, so it is
    watched again ("工厂空闲: 造寡妇雷")."""
    coach = coach_for("terran", load_build("builds/terran/3rax.yaml"), facts=TECH_COSTS)
    own = base(R["terran"], *(busy(20 + i, "BARRACKS") for i in range(3)), building(30, "FACTORY"))
    assert run(coach, own, 60.0, 70.0, ("idle_production",), minerals=1500, vespene=500) == []
    assert coach.set_army("mines")
    said = run(coach, own, 70.0, 80.0, ("idle_production",), minerals=1500, vespene=500)
    words = load_messages(race="terran")
    text = words.reminder("idle_production").format(
        name=words.unit_name("FACTORY"), unit=words.unit_name("WIDOWMINE")
    )
    assert [x.text for _, x in said][:1] == [text]


def test_every_base_full_by_the_copilot_s_target(tmp_path: Path) -> None:
    """runs/20261206-210858: 36 SCVs on two bases from 6:10 to 11:18, auto_worker's target (the
    main drying, gas workers taken off while gas piled up), so it trained none; the coach's
    "every base full" was 16 a base + 3 a refinery (38-44), so "开分矿" never came with
    1000-2000 banked. It reads auto_worker's target and count now (deviation 206), as
    worker_idle does (deviation 200)."""
    r = R["terran"]
    build = build_file(tmp_path, "terran", [(200, r.supply, "补给")], {})
    expand = load_messages(race="terran").reminder("spend_expand")
    workers = [worker(100 + i, r.worker) for i in range(11)]  # 12 with the base's: < 16
    for target, said_it in ((12, True), (13, False)):
        coach = coach_for("terran", build, facts=GameFacts(costs={"COMMANDCENTER": (400, 0)}))
        coach.worker_target = lambda s, n=target: n
        coach.worker_count = lambda s: 12
        said = run(coach, base(r, *workers), 0.0, 10.0, ("bank_minerals",), minerals=800)
        assert ([x.text for _, x in said][:1] == [expand]) is said_it


def test_the_pvz_game_skips_the_stargate_with_the_void_ray_and_the_oracle() -> None:
    """runs/20261127-180521 (chargearchon): no stargate by 2:40, the gateway, the forge and the
    units after it made instead. A minute later the stargate is skipped, and with it the void
    ray and the oracle (made at it); the third nexus is next (the sixth gateway comes up too)."""
    build = load_build("builds/protoss/chargearchon.yaml")
    facts = GameFacts(costs={"STARGATE": (150, 150)})
    coach = coach_for("protoss", build, facts=facts)
    lines(coach, [building(1, "NEXUS"), worker(2, "PROBE")], 0.0)  # what the game started with
    names = ["NEXUS", "PYLON", "PYLON", "GATEWAY", "GATEWAY", "ASSIMILATOR", "ASSIMILATOR"]
    names += ["CYBERNETICSCORE", "FORGE", "ADEPT", "ADEPT", "STALKER"]
    own = [building(1, "NEXUS"), worker(2, "PROBE")]
    own += [building(10 + i, name) for i, name in enumerate(names)]

    def at(t: float) -> list[Reminder]:
        s = replace(
            coach_snap(own, t, supply=47, upgrades=("WARPGATERESEARCH",)),
            minerals=700,
            vespene=300,
        )
        return coach.step(s, "auto", "auto")

    t, said = 160.0, []
    while t < 230.0:
        said += [(t, r) for r in at(t) if r.rule == "build_skip"]
        t += 0.5
    assert len(said) == 1 and 219.0 <= said[0][0] <= 222.0
    assert coach.tracker is not None
    skipped = {build.steps[i].item for i in coach.tracker.skipped}
    assert skipped == {"STARGATE", "VOIDRAY", "ORACLE"}
    assert coach.next_line is not None and coach.next_line.startswith("Next: 3rd Nexus")


# ---------------------------------------------------------------- key research by unit

# the unit we have 4 of, where its research is made, the research, what the prerequisite test
# has, and what it then names first
RESEARCH = {
    "protoss": ("STALKER", "TWILIGHTCOUNCIL", "BLINKTECH", ["CYBERNETICSCORE"], "TWILIGHTCOUNCIL"),
    "terran": ("MARINE", "BARRACKSTECHLAB", "STIMPACK", ["BARRACKS"], "BARRACKSTECHLAB"),
    "zerg": (
        "ROACH",
        "ROACHWARREN",
        "GLIALRECONSTITUTION",
        ["ROACHWARREN", "SPAWNINGPOOL"],
        "LAIR",
    ),
}


def research_coach(
    race: str, tmp_path: Path, steps: list[tuple[int, str, str]] | None = None
) -> Coach:
    r = R[race]
    item = RESEARCH[race][2]
    build = build_file(tmp_path, race, steps or [(200, r.other, "别的")], {})
    facts = GameFacts(costs={item: (100, 100), r.l1: (100, 100)})
    return coach_for(race, build, facts=facts)


def army(race: str, n: int = 4) -> list[Any]:
    return [unit(200 + i, RESEARCH[race][0]) for i in range(n)]


@pytest.mark.parametrize("race", RACES)
def test_the_key_research_of_the_units_we_have(race: str, tmp_path: Path) -> None:
    """4 stalkers and an idle twilight council: "暮光议会空着: 升闪烁" (stim at a barracks tech
    lab, roach speed at the roach warren with a lair)."""
    r = R[race]
    _, maker, item, _, _ = RESEARCH[race]
    lair = [building(14, "LAIR")] if race == "zerg" else []
    own = base(r, building(13, maker), *lair, *army(race))
    coach = research_coach(race, tmp_path)
    said = run(coach, own, 0.0, 2.0, ("upgrade_next",), minerals=500, vespene=500)
    words = load_messages(race=race)
    assert [x.text for _, x in said] == [
        words.reminder("upgrade_next").format(
            maker=words.unit_name(maker), item=words.upgrade_names[item]
        )
    ]
    assert said[0][1].keys == coach.hotkeys.get(item)


@pytest.mark.parametrize("race", RACES)
def test_a_research_whose_building_is_missing_names_it(race: str, tmp_path: Path) -> None:
    """No twilight council: "闪烁要先有暮光议会" (a tech lab for stim, a lair for roach speed)."""
    r = R[race]
    _, _, item, extra, missing = RESEARCH[race]
    own = base(r, *(building(13 + i, b) for i, b in enumerate(extra)), *army(race))
    coach = research_coach(race, tmp_path)
    said = run(coach, own, 0.0, 2.0, ("upgrade_next",), minerals=500, vespene=500)
    words = load_messages(race=race)
    assert [x.text for _, x in said] == [
        words.reminder("upgrade_prereq").format(
            item=words.upgrade_names[item], building=words.unit_name(missing)
        )
    ]


@pytest.mark.parametrize("race", RACES)
def test_no_research_line_when_few_units_done_or_the_build_s(race: str, tmp_path: Path) -> None:
    r = R[race]
    _, maker, item, _, _ = RESEARCH[race]
    lair = [building(14, "LAIR")] if race == "zerg" else []
    rules = ("upgrade_next",)
    money = {"minerals": 500, "vespene": 500}
    few = base(r, building(13, maker), *lair, *army(race, 3))
    assert run(research_coach(race, tmp_path), few, 0.0, 5.0, rules, **money) == []
    many = base(r, building(13, maker), *lair, *army(race))
    words = load_messages(race=race).upgrade_names[item]
    done = run(research_coach(race, tmp_path), many, 0.0, 5.0, rules, upgrades=(item,), **money)
    assert not any(words in x.text for _, x in done)
    has_it = research_coach(race, tmp_path, [(200, item, "研究")])
    assert not any(words in x.text for _, x in run(has_it, many, 0.0, 5.0, rules, **money))


def test_research_and_the_levels_share_one_cooldown(tmp_path: Path) -> None:
    """4 zealots, an idle twilight council and an idle forge: charge first (research comes
    first), +1 only after upgrade_next's cooldown; never both at once."""
    r = R["protoss"]
    build = build_file(tmp_path, "protoss", [(200, r.other, "别的")], {"ZEALOT": 1})
    facts = GameFacts(costs={"CHARGE": (100, 100), r.l1: (100, 100)})
    coach = coach_for("protoss", build, facts=facts)
    zealots = [unit(200 + i, "ZEALOT") for i in range(4)]
    own = base(r, building(12, "FORGE"), building(13, "TWILIGHTCOUNCIL"), *zealots)
    said = run(coach, own, 0.0, 30.0, ("upgrade_next",), minerals=500, vespene=500)
    words = load_messages(race="protoss").upgrade_names
    assert [words["CHARGE"] in x.text for _, x in said] == [True, False]
    assert words[r.l1] in said[1][1].text
    assert said[1][0] - said[0][0] >= coach.cfg.upgrade_next.cooldown_s


def test_a_prerequisite_you_cannot_start_yet_is_not_named(tmp_path: Path) -> None:
    """Zerglings and an idle pool after metabolic boost: adrenal glands needs a hive, and a hive
    a lair and an infestation pit: nothing said. With them, "跳虫攻速要先有主巢"."""
    r = R["zerg"]
    build = build_file(tmp_path, "zerg", [(200, r.other, "别的")], {})
    coach = coach_for("zerg", build)
    lings = [unit(200 + i, "ZERGLING") for i in range(4)]
    own = base(r, building(13, "SPAWNINGPOOL"), *lings)
    early = run(coach, own, 0.0, 5.0, ("upgrade_next",), upgrades=("ZERGLINGMOVEMENTSPEED",))
    assert early == []
    later = base(
        r, building(13, "SPAWNINGPOOL"), building(14, "LAIR"), building(15, "INFESTATIONPIT")
    )
    said = run(
        coach_for("zerg", build),
        [*later, *lings],
        0.0,
        5.0,
        ("upgrade_next",),
        upgrades=("ZERGLINGMOVEMENTSPEED",),
    )
    words = load_messages(race="zerg")
    assert [x.text for _, x in said] == [
        words.reminder("upgrade_prereq").format(
            item=words.upgrade_names["ZERGLINGATTACKSPEED"], building=words.unit_name("HIVE")
        )
    ]
