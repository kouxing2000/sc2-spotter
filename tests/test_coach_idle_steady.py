"""idle_production keeps to one suggestion (deviation 344; runs/20261216-105245, Steven's 2v3
teamcarrier game): the mix's unit whatever the money, said once affordable ("星门空闲: 造虚空辉光舰"
10 times, "造航母" 7 and "造先知" once in turns, as the minerals went above or below a carrier's);
"补到N个" keeps its number until there are N ("补到五个" and "补到六个星门" in turns); the same
words again only after same_line_s, even when the line stopped in between ("补到五个星门" 11
times in 3.5 minutes, 20 s apart)."""

from __future__ import annotations

from itertools import pairwise
from typing import Any

import pytest
from fakes import coach_for, unit
from sc2.ids.ability_id import AbilityId

from copilot.coach import spend
from copilot.coach.build_tracker import BuildOrder
from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach
from copilot.snapshot import OrderView, Snapshot, UnitView

TOSS = load_messages(race="protoss")
TERRAN = load_messages(race="terran")
TRAIN_PROBE = AbilityId.NEXUSTRAIN_PROBE.value
TRAIN_CARRIER = AbilityId.STARGATETRAIN_CARRIER.value
TRAIN_SCV = AbilityId.COMMANDCENTERTRAIN_SCV.value
SKYTOSS = GameFacts(
    costs={
        "CARRIER": (350, 250),
        "VOIDRAY": (250, 150),
        "ORACLE": (150, 150),
        "PHOENIX": (150, 100),
        "TEMPEST": (250, 175),
        "PROBE": (50, 0),
    }
)
BIO = GameFacts(costs={"MARINE": (50, 0), "MARAUDER": (100, 25), "SCV": (50, 0)})
# masscarrier's and teamcarrier's army: "Carriers all game, the void ray that came first"
CARRIERS = (("CARRIER", 10.0), ("VOIDRAY", 1.0))
MONEY = [(150, 150), (260, 160), (300, 200), (345, 300), (400, 130), (400, 300), (2000, 2000)]


def snap(own: list[UnitView], t: float, minerals: int, gas: int, used: float = 60) -> Snapshot:
    return Snapshot(
        loop=round(t * 22.4),
        step=round(t * 11.2),
        time=t,
        own={u.tag: u for u in own},
        minerals=minerals,
        vespene=gas,
        supply_used=used,
        supply_cap=200,
    )


def structure(tag: int, name: str, *orders: int) -> UnitView:
    return unit(tag, name, is_structure=True, orders=tuple(OrderView(a) for a in orders))


def skytoss(army: tuple[tuple[str, float], ...] = CARRIERS, **changes: Any) -> Coach:
    build = BuildOrder("t", "protoss", (), army)
    return coach_for("protoss", build, {"idle_production": changes} if changes else None, SKYTOSS)


def base(*more: UnitView, beacon: bool = True) -> list[UnitView]:
    own = [structure(100, "NEXUS", TRAIN_PROBE), structure(300, "STARGATE"), *more]
    return [*own, structure(301, "FLEETBEACON")] if beacon else own


def said(coach: Coach, s: Snapshot) -> list[str]:
    return [r.text for r in coach.step(s, "auto", "auto") if r.rule == "idle_production"]


def idle_after_wait(coach: Coach, own: list[UnitView], minerals: int, gas: int) -> list[str]:
    """The line once the building has been idle idle_s (3 s)."""
    said(coach, snap(own, 1.0, minerals, gas))
    return said(coach, snap(own, 5.0, minerals, gas))


def idle_text(building: str, unit_name: str, words: Any = TOSS) -> str:
    template = words.reminder("idle_production")
    return template.format(name=words.unit_name(building), unit=words.unit_name(unit_name))


CARRIER_LINE = idle_text("STARGATE", "CARRIER")
VOIDRAY_LINE = idle_text("STARGATE", "VOIDRAY")


# ---------------------------------------------------------------- one unit, the money aside


@pytest.mark.parametrize(("minerals", "gas"), MONEY)
def test_with_a_fleet_beacon_carriers_whatever_the_money(minerals: int, gas: int) -> None:
    """The game's void ray alive and two carriers: carriers only, said once there is a
    carrier's money; never the void ray or the oracle a smaller sum could pay for."""
    own = base(unit(10, "VOIDRAY"), unit(11, "CARRIER"), unit(12, "CARRIER"))
    line = idle_after_wait(skytoss(), own, minerals, gas)
    affordable = minerals >= 350 and gas >= 250
    assert line == ([CARRIER_LINE] if affordable else [])


@pytest.mark.parametrize(("minerals", "gas"), MONEY)
def test_before_the_fleet_beacon_no_void_ray_past_its_share(minerals: int, gas: int) -> None:
    """The void ray the build made is its share: the stargate waits for the beacon (no "造虚空辉
    光舰" four times before 6:00, nor the oracle); without one yet, the mix's void ray."""
    assert idle_after_wait(skytoss(), base(unit(10, "VOIDRAY"), beacon=False), minerals, gas) == []
    first = idle_after_wait(skytoss(), base(beacon=False), minerals, gas)
    assert first == ([VOIDRAY_LINE] if minerals >= 250 and gas >= 150 else [])


def test_the_mixs_shares_still_pick_the_unit() -> None:
    """Five carriers and no void ray: the void ray is below its share (one in eleven), so it
    is the one; the money it needs is all a carrier would."""
    own = base(*(unit(10 + i, "CARRIER") for i in range(5)))
    assert idle_after_wait(skytoss(), own, 2000, 2000) == [VOIDRAY_LINE]
    assert idle_after_wait(skytoss(), own, 260, 160) == [VOIDRAY_LINE]
    assert idle_after_wait(skytoss(), own, 200, 160) == []


def bio(army: tuple[tuple[str, float], ...]) -> Coach:
    return coach_for("terran", BuildOrder("t", "terran", (), army), facts=BIO)


@pytest.mark.parametrize(
    ("minerals", "gas", "unit_name"),
    [
        (500, 500, "MARAUDER"),  # below its share
        (500, 0, "MARINE"),  # the marauder waits for gas: a marine needs none
        (75, 100, None),  # the marauder waits for minerals: a marine would spend them
    ],
)
def test_a_cheaper_unit_only_with_what_the_first_does_not_need(
    minerals: int, gas: int, unit_name: str | None
) -> None:
    own = [
        structure(100, "COMMANDCENTER", TRAIN_SCV),
        unit(300, "BARRACKS", is_structure=True, addon="TECHLAB"),
        *(unit(10 + i, "MARINE") for i in range(10)),
    ]
    line = idle_after_wait(bio((("MARINE", 10.0), ("MARAUDER", 3.0))), own, minerals, gas)
    assert line == ([idle_text("BARRACKS", unit_name, TERRAN)] if unit_name else [])


def test_the_main_unit_past_its_share_still_said_when_the_other_cannot_be_made() -> None:
    """No tech lab, so no marauder: the marines of the mix still (the main unit, its biggest
    share)."""
    own = [structure(100, "COMMANDCENTER", TRAIN_SCV), structure(300, "BARRACKS")]
    own += [unit(10 + i, "MARINE") for i in range(10)]
    line = idle_after_wait(bio((("MARINE", 10.0), ("MARAUDER", 3.0))), own, 500, 500)
    assert line == [idle_text("BARRACKS", "MARINE", TERRAN)]


# ---------------------------------------------------------------- not the same words again


def times_said(coach: Coach, idle_at: list[tuple[float, float]], until: float) -> list[float]:
    """Every 0.5 s to `until`: the stargate idle in the `idle_at` spans, busy otherwise (its
    line's condition clears, so the backoff starts over). When the carrier line was said."""
    own_idle = base(unit(11, "CARRIER"))
    own_busy = [structure(300, "STARGATE", TRAIN_CARRIER) if u.tag == 300 else u for u in own_idle]
    out = []
    t = 1.0
    while t <= until:
        idle = any(a <= t < b for a, b in idle_at)
        if said(coach, snap(own_idle if idle else own_busy, t, 2000, 2000)):
            out.append(t)
        t += 0.5
    return out


SPANS = [(1.0, 10.0), (20.0, 40.0), (50.0, 200.0)]


def test_the_same_words_not_again_within_same_line_s() -> None:
    """Busy a moment at 10 s and 40 s: before, the line came back 3 s after each (its cooldown
    over, the backoff started over); now only 60 s after it was said."""
    assert times_said(skytoss(), SPANS, 200.0) == [4.0, 64.0, 124.0, 184.0]
    before = times_said(skytoss(same_line_s=0.0), SPANS, 200.0)
    assert before[:4] == [4.0, 23.0, 33.0, 53.0]  # 0: off, the backoff alone


def test_other_words_are_not_held() -> None:
    """Another line (a void ray, once the carriers are many) is said after the rule's own
    cooldown."""
    coach = skytoss()
    own = base(unit(11, "CARRIER"))
    assert idle_after_wait(coach, own, 2000, 2000) == [CARRIER_LINE]
    many = base(*(unit(20 + i, "CARRIER") for i in range(6)))
    assert said(coach, snap(many, 15.5, 2000, 2000)) == [VOIDRAY_LINE]


# ---------------------------------------------------------------- "补到N个" keeps its number


def test_the_number_to_have_is_kept_until_there_are_that_many(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every stargate busy, money banked: "补到六个星门"; the income dips and the number it gives
    is five, the line still says six (it said five and six in turns); six built: quiet once
    six is enough, a new number when it is not."""
    wanted = {"n": 6}
    monkeypatch.setattr(spend, "production_target", lambda c, s, counts: ("STARGATE", wanted["n"]))
    coach = skytoss()
    nexus = structure(100, "NEXUS", TRAIN_PROBE)

    def gates(n: int) -> list[UnitView]:
        return [nexus, *(structure(300 + i, "STARGATE", TRAIN_CARRIER) for i in range(n))]

    def text(n: int) -> str:
        name = TOSS.unit_name("STARGATE")
        return TOSS.reminder("production_more_to").format(name=name, target=TOSS.many(n, name))

    lines: list[tuple[float, str]] = []
    t = 70.0
    while t <= 230.0:
        if t >= 100.0:
            wanted["n"] = 5
        lines += [(t, line) for line in said(coach, snap(gates(4), t, 1000, 500, 100))]
        t += 0.5
    assert [line for _, line in lines] == [text(6)] * 3
    assert all(b - a >= 60.0 for (a, _), (b, _) in pairwise(lines))
    assert coach._more_said == ("STARGATE", 6)
    for t in (240.0, 270.0, 300.0):
        assert said(coach, snap(gates(6), t, 1000, 500, 100)) == []  # five are enough
    wanted["n"] = 8
    later = [line for t in range(310, 340) for line in said(coach, snap(gates(6), t, 1000, 500))]
    assert later == [text(8)]
