"""auto_repair's crew and the jump (Steven, 2026-12-13, "照建议改"; deviations 250-252).

His game (runs/20261210-134803): a Battlecruiser at 27% took 31 s to reach 74% with one SCV,
and miners were sent at Battlecruisers in the middle of their Tactical Jump (the game refused
the repair 12 times, NotSupported). Now: SCVs by the health missing and the build time (one SCV
repairs a whole unit in its build time: scenario terran_repair, a BC in 64.4 s, built in 64.3),
escorts first, at most repairers_max a target and repairers_total in all, several only while
the bank pays for the rest; no repair while the target's order is the jump, and soon after it
went. The numbers below are the game data's (scenario terran_repair's report)."""

from __future__ import annotations

from dataclasses import replace

from fakes import GATHER_SCV, TERRAN, Game, cc, config, scv, snapshot, unit
from sc2.ids.ability_id import AbilityId

from copilot.coach.facts import GameFacts
from copilot.lease.models import Command
from copilot.macro.auto_repair import EFFECT_REPAIR_SCV, NO_REPAIR_ORDERS, AutoRepair
from copilot.snapshot import OrderView, UnitView

JUMP = AbilityId.EFFECT_TACTICALJUMP.value  # 2358, the order in Steven's game
FACTS = GameFacts(
    times={"BATTLECRUISER": 64.29, "SIEGETANK": 32.14, "SIEGETANKSIEGED": 3.07, "HELLION": 21.43},
    costs={"BATTLECRUISER": (400, 300), "SIEGETANK": (150, 125), "HELLION": (100, 0)},
)
NO_WORK = config({"macro": {"idle_worker": {"mode": "off"}, "auto_supply": {"mode": "off"}}})
HOME = (36.0, 36.0)  # 8.5 from the command center at (30, 30): within home_radius
FIELDS = {900: (25.0, 30.0), 901: (25.0, 32.0)}


def bc(
    tag: int = 500,
    pos: tuple[float, float] = HOME,
    hp: float = 0.27,
    orders: tuple[OrderView, ...] = (),
) -> UnitView:
    return unit(
        tag,
        "BATTLECRUISER",
        pos=pos,
        orders=orders,
        is_mechanical=True,
        is_flying=True,
        health_percentage=hp,
        radius=1.25,
    )


def jumping(target: UnitView, to: tuple[float, float] = HOME) -> UnitView:
    return replace(target, orders=(OrderView(JUMP, target_point=to),))


def wired(**changes: object) -> AutoRepair:
    cfg = config({"macro": {"auto_repair": changes}}) if changes else config()
    repair = AutoRepair(cfg.macro.auto_repair, TERRAN)
    repair.build_time = FACTS.times.get
    repair.costs = FACTS.costs.get
    return repair


def miners(n: int, first: int = 1) -> list[UnitView]:
    """Mining SCVs by the command center; the higher the tag, the nearer HOME."""
    return [scv(first + i, (28.0, 30.5 + 0.5 * i), gathering=True) for i in range(n)]


def crew_game(*units: UnitView, minerals: int = 1000) -> Game:
    game = Game(NO_WORK)
    game.copilot.set_facts(FACTS)
    game.minerals, game.vespene = minerals, 1000
    game.mineral_fields = FIELDS
    game.add(cc(), *units)
    return game


def repairs(sent: list[tuple[int, Command]]) -> dict[int, int | None]:
    """SCV -> target of the repair commands sent (not the autocast toggles)."""
    return {t: c.target_tag for t, c in sent if c.ability_id == EFFECT_REPAIR_SCV and not c.toggle}


def leased_repairs(game: Game) -> dict[int, int]:
    return dict(game.copilot.behaviors["auto_repair"].repairing)  # type: ignore[attr-defined]


def test_scvs_by_the_health_missing_and_the_build_time() -> None:
    repair = wired()
    rich = snapshot([], minerals=1000, vespene=1000)

    def n(u: UnitView) -> int:
        return repair.crew_size(u, rich)

    assert n(bc(hp=0.27)) == 4  # Steven's BC: 0.73 x 64.3 / 15 = 3.1
    assert n(bc(hp=0.5)) == 3  # 2.1
    assert n(bc(hp=0.75)) == 2  # 1.07
    assert n(bc(hp=0.85)) == 1  # 0.64
    assert n(bc(hp=0.05)) == 4  # 4.07: at most repairers_max
    assert n(unit(501, "HELLION", is_mechanical=True, health_percentage=0.1)) == 2  # 1.3
    # a sieged tank by the tank's 32.1 s, not its own 3.1 (the siege): 0.8 x 32.1 / 15 = 1.7
    assert n(unit(502, "SIEGETANKSIEGED", is_mechanical=True, health_percentage=0.2)) == 2
    assert n(unit(503, "THOR", is_mechanical=True, health_percentage=0.1)) == 1  # no build time
    assert wired(repair_target_s=30.0).crew_size(bc(hp=0.27), rich) == 2
    assert wired(repairers_max=1).crew_size(bc(hp=0.05), rich) == 1  # one SCV, as before
    unwired = AutoRepair(config().macro.auto_repair, TERRAN)  # a test's: no game data
    assert unwired.crew_size(bc(hp=0.05), rich) == 1


def test_several_scvs_only_while_the_bank_pays_for_the_rest() -> None:
    """Several SCVs spend the same minerals faster: all of them would stop at
    repair_stop_minerals (25) together, back to mining, then start again at 50. The rest of a
    BC at 27%: 0.73 x 25% of (400, 300) = 73 minerals, 54.75 gas."""
    repair = wired()
    hurt = bc(hp=0.27)
    assert repair.crew_size(hurt, snapshot([], minerals=98, vespene=55)) == 4  # 98 - 25 >= 73
    assert repair.crew_size(hurt, snapshot([], minerals=97, vespene=55)) == 1
    assert repair.crew_size(hurt, snapshot([], minerals=1000, vespene=54)) == 1
    game = crew_game(bc(hp=0.27), *miners(6), minerals=60)  # one SCV starts, as before
    _, sent = game.tick()
    assert list(repairs(sent).values()) == [500]


def test_four_miners_repair_a_battlecruiser_at_home_and_go_back() -> None:
    game = crew_game(bc(hp=0.27), *miners(6))
    _, sent = game.tick()
    assert repairs(sent) == {3: 500, 4: 500, 5: 500, 6: 500}  # the four nearest
    leases = game.copilot.manager.leases
    assert all(leases[t].restore == "prior" for t in (3, 4, 5, 6))
    for _ in range(3):  # four are on it: no fifth
        _, sent = game.tick()
        assert set(repairs(sent)) <= {3, 4, 5, 6}
    game.own[500] = replace(game.own[500], health_percentage=1.0)
    _, sent = game.tick()
    assert leased_repairs(game) == {}
    assert {t for t, c in sent if c.ability_id == GATHER_SCV} == {3, 4, 5, 6}  # back to mining


def test_escorts_count_first_and_no_miner_leaves_home() -> None:
    escort = scv(7, (37.5, 36.0))  # with the BC, not mining
    game = crew_game(bc(hp=0.27), escort, *miners(6))
    _, sent = game.tick()
    assert repairs(sent) == {7: 500, 4: 500, 5: 500, 6: 500}
    leases = game.copilot.manager.leases
    assert leases[7].restore == "keep" and leases[6].restore == "prior"
    far = (80.0, 80.0)
    away = crew_game(bc(pos=far), scv(7, (81.0, 80.0)), scv(8, (79.0, 80.0)), *miners(6))
    _, sent = away.tick()
    assert repairs(sent) == {7: 500, 8: 500}  # the escorts only: no miner across the map
    depot = OrderView(AbilityId.TERRANBUILD_SUPPLYDEPOT.value, target_point=(38.0, 38.0))
    builder = unit(7, "SCV", pos=(37.5, 36.0), orders=(depot,))  # passing by to build: no escort
    busy = crew_game(bc(hp=0.27), builder, *miners(6))
    _, sent = busy.tick()
    assert repairs(sent) == {3: 500, 4: 500, 5: 500, 6: 500}


def test_scvs_already_on_it_count() -> None:
    """An SCV repairing it on its own (autocast, or the human's) is one of the four."""
    helper = unit(
        7, "SCV", pos=(37.0, 36.0), orders=(OrderView(EFFECT_REPAIR_SCV, target_tag=500),)
    )
    game = crew_game(bc(hp=0.27), helper, *miners(6))
    _, sent = game.tick()
    assert repairs(sent) == {4: 500, 5: 500, 6: 500}


def test_every_target_together_gets_repairers_total() -> None:
    worse, other = bc(500, HOME, 0.27), bc(501, (34.0, 38.0), 0.35)
    game = crew_game(worse, other, *miners(8))
    _, sent = game.tick()
    assert sorted(repairs(sent).values()) == [500, 500, 500, 500]  # the worst first, 4 in all
    for _ in range(3):
        _, sent = game.tick()
        assert 501 not in repairs(sent).values()
    game.own[500] = replace(game.own[500], health_percentage=1.0)
    for _ in range(15):  # the miners back from the first BC wait out their cooldown
        game.tick()
    assert sorted(leased_repairs(game).values()) == [501, 501, 501]  # 0.65 x 64.3 / 15 = 2.8


def test_no_repair_while_the_battlecruiser_jumps_then_soon_after_it_lands() -> None:
    """The game refused a repair on it from 1.2 s after the jump order until the order went
    (5.5 s), and took one in the step it went (scenario terran_repair)."""
    assert JUMP in NO_REPAIR_ORDERS
    game = crew_game(jumping(bc(hp=0.27)), *miners(6))
    for _ in range(20):  # 5.5 s is ~60 steps; the toggles' cooldowns pass meanwhile
        _, sent = game.tick()
        assert not repairs(sent)
    repair = game.copilot.behaviors["auto_repair"]
    assert isinstance(repair, AutoRepair) and not repair.unrepaired(game.tick()[0])  # no line
    game.own[500] = replace(game.own[500], orders=())  # landed: the order went
    _, sent = game.tick()
    assert repairs(sent) == {3: 500, 4: 500, 5: 500, 6: 500}


def test_a_repair_ends_when_its_target_starts_to_jump() -> None:
    game = crew_game(bc(hp=0.27), *miners(6))
    game.tick()
    game.tick()
    assert len(leased_repairs(game)) == 4
    game.own[500] = jumping(game.own[500], to=(80.0, 80.0))
    _, sent = game.tick()
    assert leased_repairs(game) == {} and not repairs(sent)
    assert {t for t, c in sent if c.ability_id == GATHER_SCV} == {3, 4, 5, 6}  # back to mining
