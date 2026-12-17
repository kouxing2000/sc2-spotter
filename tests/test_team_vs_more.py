"""2v3 and 2v4: you and the copilot's teammate against three or four Computers (deviations
330-333): the modes, the maps that place our team, the Terran teammate's kit and plan, and the
defender's army (hold, join), without SC2."""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import (
    MELEE_SCRIPT,
    StartBot,
    config,
    economy,
    eight_files,
    namespace,
)
from pydantic import ValidationError
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot import main as cli
from copilot import mpq, teams
from copilot.config import TEAM_SIDES, TEAMMATE_MODES, Config, TeammateConfig, load_config
from copilot.start_pins import starts_by_id
from copilot.team_maps import (
    ARMY_SCRIPT,
    OLD_PLACEMENT,
    TEAMS,
    WORKERS_SCRIPT,
    make_team_map,
    seats_problem,
    team_map_name,
    team_script,
)
from copilot.teammate import plan as P
from copilot.teammate.army import ArmyBrain, Seen
from copilot.teammate.kit import KITS, PROTOSS, TERRAN
from copilot.teammate.teammate import Teammate, race_config, tank_spots
from scenarios.sim_profile import ArmyConfig

# ---------------------------------------------------------------- the modes


def test_2v3_and_2v4_are_you_and_the_teammate_against_three_or_four() -> None:
    assert TEAM_SIDES["2v3"] == (2, 3) and TEAM_SIDES["2v4"] == (2, 4)
    assert TEAMS["2v3"] == ((1, 2), (3, 4, 5)) and TEAMS["2v4"] == ((1, 2), (3, 4, 5, 6))
    assert TEAMMATE_MODES == ("2v3", "2v4")
    game = config({"game": {"mode": "2v3"}}).game
    assert game.has_teammate and game.allies[0].race == "terran"  # the defender
    assert len(game.opponents) == 3
    mate = config({"game": {"mode": "2v4", "allies": [{"race": "protoss"}]}}).game
    assert mate.has_teammate and mate.allies[0].race == "protoss"  # the other way round
    with pytest.raises(ValidationError, match="protoss or terran"):
        config({"game": {"mode": "2v3", "allies": [{"race": "zerg"}]}})


def test_the_command_line_2v3() -> None:
    game = cli._load_unchecked(namespace(mode="2v3", race="protoss", vs="random")).game
    assert game.mode == "2v3" and game.has_teammate and game.allies[0].race == "terran"
    assert game.map == "Slowdive_2v3" and len(game.opponents) == 3
    assert {o.ai_build for o in game.opponents} == {"Macro"}  # game.team_ai_builds
    other = cli._load_unchecked(namespace(mode="2v4", race="terran", ally="protoss")).game
    assert other.allies[0].race == "protoss" and len(other.opponents) == 4
    with pytest.raises(teams.TeamError, match="only in 2v2, 2v3, 2v4"):
        cli._lineup_changes(namespace(teammate=True, mode="1v3"), config())


def test_the_carrier_build_is_protosss_default_in_2v3_and_2v4() -> None:
    races = load_config().races
    assert races["protoss"].default_builds["2v3"] == "teamcarrier"
    assert races["protoss"].default_builds["2v4"] == "teamcarrier"


# ---------------------------------------------------------------- the maps

SLOWDIVE_STARTS = starts_by_id(eight_files()["Objects"])


def test_a_2v3_script_moves_nobody() -> None:
    """Deviation 359: the launch pins every start, so the script no longer moves us and the
    teammate after MeleeInitUnits (deviation 330), nor carries the start locations."""
    script = team_script(MELEE_SCRIPT, ((1, 2), (3, 4, 5)), "2v3", True)
    assert not any(old in script for old in OLD_PLACEMENT)
    assert "    MeleeInitUnits();\r\n" in script and "Point(46.0, 174.0)" not in script


def test_make_a_2v3_map(tmp_path: Path) -> None:
    """A 2v3 or 2v4 map keeps the source's start locations (the launch pins them: deviation
    359); a 2v4 needs four start locations across, so eight (seats_problem)."""
    source = tmp_path / "Ladder" / "Slowdive.SC2Map"
    mpq.write(source, eight_files())
    made = make_team_map(source, "2v3", tmp_path)  # always a teammate map
    assert made == tmp_path / "Teams" / "Pinned" / "Slowdive_2v3.SC2Map"
    assert team_map_name("Eight", "2v4", teammate=True) == "Eight_2v4"
    kind, _, mate, current = teams.read_team_map_full(made)
    assert kind == "2v3" and mate and current
    assert teams.map_problem("2v3", made.stem, made, teammate=True) is None
    files = mpq.read_all(made)
    assert files["Objects"] == eight_files()["Objects"]
    with pytest.raises(ValueError, match="2v2, 2v3, 2v4, 3v3"):
        make_team_map(source, "1v3", tmp_path, teammate=True)
    other = tmp_path / "Ladder" / "ConcordLE.SC2Map"  # any map now: no far side measured
    mpq.write(other, eight_files())
    assert make_team_map(other, "2v4", tmp_path).stem == "ConcordLE_2v4"
    six = {i: p for i, p in list(SLOWDIVE_STARTS.items())[2:]}
    assert seats_problem("Six", six, "2v3") is None and seats_problem("Six", six, "3v3") is None
    problem = seats_problem("Six", six, "2v4")
    assert problem is not None and "two sides of 3 and 3" in problem


def test_a_2v3_map_made_before_is_refused(tmp_path: Path) -> None:
    """A 2v3 or 2v4 map made before deviation 359 moves us and the teammate (its start
    locations all on the far side); before deviation 350 player 2's campaign AI sent the
    teammate's idle SCVs across the map. map_problem says to make it again."""
    made = tmp_path / "Teams" / "Pinned" / "Slowdive_2v4.SC2Map"
    script = team_script(MELEE_SCRIPT, ((1, 2), (3, 4, 5, 6)), "2v4", True)
    for old in (script + OLD_PLACEMENT[0], script.replace(WORKERS_SCRIPT, "")):
        mpq.write(made, {"MapScript.galaxy": old.encode()})
        problem = teams.map_problem("2v4", made.stem, made, teammate=True)
        assert problem is not None and "`copilot maps make-team Slowdive 2v4`" in problem
    mpq.write(made, {"MapScript.galaxy": script.encode()})
    assert teams.map_problem("2v4", made.stem, made, teammate=True) is None


def test_the_campaign_ai_leaves_the_teammates_workers_alone_on_a_2v4_map() -> None:
    """Spike S10aa: player 2's campaign AI sent an idle SCV it had seen made to mine at its
    start, across the map once place_funcs had moved player 2 (Steven's 2v4, 2026-12-16: up to
    22 at a time). On a 2v3 or 2v4 map the army trigger takes every unit of player 2, workers
    too; a 2v2 teammate map (player 2 not moved) keeps its workers out, as before."""
    four = team_script(MELEE_SCRIPT, ((1, 2), (3, 4, 5, 6)), "2v4", True)
    lines = four.split("\r\n")
    assert WORKERS_SCRIPT in lines and ARMY_SCRIPT in lines
    army = lines.index("bool gt_CopilotArmy_Func (bool testConds, bool runActions) {")
    loop = lines[army : lines.index("    return true;", army)]
    assert "        AISetUnitScriptControlled(u, true);" in loop
    assert not any('kind != "SCV"' in line for line in loop)
    assert "    TriggerAddEventTimePeriodic(a, 0.5, c_timeGame);" in lines
    two = team_script(MELEE_SCRIPT, ((1, 2), (3, 4)), "2v2", True)
    assert WORKERS_SCRIPT not in two and 'kind != "SCV" && kind != "Probe"' in two


# ---------------------------------------------------------------- the Terran teammate


def test_its_kit_by_race() -> None:
    assert KITS == {"protoss": PROTOSS, "terran": TERRAN}
    assert TERRAN.worker == UnitTypeId.SCV and TERRAN.hall == "COMMANDCENTER"
    assert TERRAN.build["BUNKER"] == AbilityId.TERRANBUILD_BUNKER
    assert TERRAN.train["SIEGETANK"] == ("FACTORY", AbilityId.FACTORYTRAIN_SIEGETANK)
    assert TERRAN.needs_addon["SIEGETANK"] == "FACTORYTECHLAB"
    assert TERRAN.producers == frozenset({"BARRACKS", "FACTORY"})
    assert PROTOSS.producers == frozenset({"GATEWAY"}) and PROTOSS.chrono
    for kit in KITS.values():  # every item it builds or trains is a unit type
        for name in (*kit.build, *kit.train, *kit.addons, kit.hall, kit.supply, kit.gas):
            assert UnitTypeId[name]


def test_its_terran_settings() -> None:
    cfg = TeammateConfig()
    terran = race_config(cfg, TERRAN)
    assert terran.opening[0].item == "SUPPLYDEPOT" and not terran.chrono
    assert terran.army_mix == {"MARINE": 2.0, "SIEGETANK": 1.0}
    assert [s.item for s in terran.opening][:4] == [
        "SUPPLYDEPOT",
        "BARRACKS",
        "REFINERY",
        "COMMANDCENTER",
    ]
    assert race_config(cfg, PROTOSS) is cfg


def test_a_terran_teammate_defends_and_a_protoss_one_attacks() -> None:
    def mate(race: str, role: str = "auto") -> Teammate:
        cfg = Config.model_validate(
            {
                **load_config().model_dump(),
                "game": {"mode": "2v3", "allies": [{"race": race}]},
                "teammate": {**load_config().teammate.model_dump(), "role": role},
            }
        )
        return Teammate(cfg, sink=None)  # type: ignore[arg-type]

    terran = mate("terran")
    assert terran.kit is TERRAN and terran.defends and terran.cfg.opening[0].item == "SUPPLYDEPOT"
    protoss = mate("protoss")
    assert protoss.kit is PROTOSS and not protoss.defends
    assert mate("protoss", "defend").defends and not mate("terran", "attack").defends


def terran_economy(**kw: Any) -> P.Economy:
    base: dict[str, Any] = dict(
        supply_used=30,
        supply_cap=46,
        minerals=0,
        workers=26,
        bases_ready=2,
        bases=2,
        producers=4,
        mineral_workers=20,
        mineral_room=32,
        free_geysers=2,
        assimilators=2,
        have={"BARRACKS": 1, "FACTORY": 1, "BUNKER": 1, "FACTORYTECHLAB": 1},
        ready={"BARRACKS": 1, "FACTORY": 1, "BUNKER": 1, "FACTORYTECHLAB": 1},
    )
    return economy(**{**base, **kw})


def test_in_2v3_the_empty_starts_by_us_are_no_enemys() -> None:
    """2v3 simtest with seed 12 (2026-12-15): the teammate never expanded, as the empty mains
    by us counted as enemy starts. Since deviation 359 the bot keeps only the enemies' pinned
    starts (keep_enemy_starts), so the bases by us are free."""
    mains = [(163.5, 37.5), (184.5, 37.5), (202.5, 52.5), (201.5, 74.5)]
    far = (45.5, 195.5)
    bot = SimpleNamespace(
        expansion_locations_list=[Point2(p) for p in [(163.5, 37.5), (159.5, 67.5), far]],
        all_units=[],
        start_location=Point2(mains[2]),
        enemy_start_locations=[Point2(far)],
    )
    allies = [{"race": "terran", "controller": "teammate"}]
    given = {"mode": "2v3", "allies": allies, "opponents": [{"race": "zerg"}] * 3}
    cfg = Config.model_validate(load_config(None).model_dump() | {"game": given})
    mate = Teammate(cfg, sink=None)  # type: ignore[arg-type]
    mate.main = mains[1]
    assert mate._expansions(bot, []) == [Point2((163.5, 37.5)), Point2((159.5, 67.5))]


def test_after_the_opening_terran() -> None:
    cfg = race_config(TeammateConfig(), TERRAN)
    e = terran_economy()
    assert P.after_opening_terran(e, cfg) == ["REFINERY"]  # gas for the tanks
    no_lab = terran_economy(have={"BARRACKS": 1, "FACTORY": 1, "BUNKER": 1})
    assert "FACTORYTECHLAB" in P.after_opening_terran(no_lab, cfg)
    no_bunker = terran_economy(have={"BARRACKS": 1, "FACTORY": 1, "FACTORYTECHLAB": 1})
    assert "BUNKER" in P.after_opening_terran(no_bunker, cfg)
    rich = terran_economy(minerals=400, gas=400)
    assert P.after_opening_terran(rich, cfg) == ["FACTORY"]  # one a finished base
    more = terran_economy(
        minerals=400,
        gas=400,
        have={"BARRACKS": 1, "FACTORY": 2, "BUNKER": 1, "FACTORYTECHLAB": 2},
    )
    assert P.after_opening_terran(more, cfg) == ["BARRACKS"]
    air = terran_economy(gas=400, air_seen=True)
    assert P.after_opening_terran(air, cfg) == ["ENGINEERINGBAY"]
    bay = terran_economy(
        gas=400,
        air_seen=True,
        have={"BARRACKS": 1, "FACTORY": 1, "BUNKER": 1, "FACTORYTECHLAB": 1, "ENGINEERINGBAY": 1},
        ready={"BARRACKS": 1, "FACTORY": 1, "BUNKER": 1, "FACTORYTECHLAB": 1, "ENGINEERINGBAY": 1},
    )
    assert P.after_opening_terran(bay, cfg) == ["MISSILETURRET"]
    tight = terran_economy(supply_used=44)
    assert P.after_opening_terran(tight, cfg)[0] == "SUPPLYDEPOT"
    # the opening skips a refinery with no free geyser and a command center with no free base
    e = economy(supply_used=19, free_geysers=0, free_bases=0)
    assert P.opening_step(cfg.opening, 2, e) == (4, None)


def test_tank_spots_line_the_way_out() -> None:
    spots = tank_spots((10.0, 0.0), (0.0, 0.0), 5)
    assert [round(x, 1) for x, _ in spots[:4]] == [7.0, 7.0, 7.0, 7.0]  # 3 behind the front
    assert sorted(round(y, 1) for _, y in spots[:4]) == [-4.5, -1.5, 1.5, 4.5]
    assert spots[4] == pytest.approx((4.0, -4.5))  # the next row, further back
    assert all(math.dist(a, b) >= 3.0 for i, a in enumerate(spots) for b in spots[i + 1 :])


# ---------------------------------------------------------------- the defender's army

HOME = (20.0, 20.0)
RALLY = (30.0, 30.0)
ENEMY = (100.0, 100.0)


def army(n: int, at: tuple[float, float] = RALLY) -> list[Seen]:
    return [Seen((at[0] + i * 0.2, at[1]), 100.0, 2.0, True) for i in range(n)]


def test_a_defender_attacks_only_with_the_allys_winning_army() -> None:
    brain = ArmyBrain(ArmyConfig(attack_supply=10, attack_time_s=None, attack_min_supply=6))
    big = army(20)  # 40 supply: the attacker would go
    hold = brain.decide(10.0, big, [], [HOME], RALLY, [ENEMY], hold=True)
    assert hold.phase == "gather" and hold.target == RALLY
    go = brain.decide(12.0, big, [], [HOME], RALLY, [ENEMY], [], (90.0, 90.0), hold=True, join=True)
    assert go.phase == "attack" and go.target == ENEMY
    back = brain.decide(14.0, big, [], [HOME], RALLY, [ENEMY], hold=True, join=False)
    assert (back.phase, back.target) == ("gather", RALLY) and "ally went home" in back.reason
    few = brain.decide(16.0, army(2), [], [HOME], RALLY, [ENEMY], hold=True, join=True)
    assert few.phase == "gather"  # under attack_min_supply: it stays
    # threats at a base: it defends, joining or not
    near = [Seen((22.0, 22.0), 100.0)]
    assert brain.decide(18.0, big, near, [HOME], RALLY, [ENEMY], hold=True).phase == "defend"


def test_a_defender_pushes_on_its_own_near_max() -> None:
    """Deviation 351 (Steven, 2026-12-16: "跟我打+满人口自己推"): his 2v4 ended at 200/200
    with 47 tanks, every one sieged at home. From push_supply of supply used it attacks on its
    own, until its army out is below push_until; then home to rebuild. A threat at a base still
    comes first, and a lost fight still sends it back (retreat)."""
    from copilot.teammate.army import pushing

    assert not pushing(False, 189, 150, 190, 60)  # not near max yet
    assert pushing(False, 190, 150, 190, 60)
    assert not pushing(False, 195, 40, 190, 60)  # near max on workers alone: no army to push
    assert pushing(True, 150, 61, 190, 60)  # once out, it stays out as supply drops
    assert not pushing(True, 150, 59, 190, 60)  # below push_until: home
    cfg = ArmyConfig(attack_supply=10, attack_time_s=None, attack_min_supply=6, regroup_s=5)
    brain = ArmyBrain(cfg)
    big = army(20)
    go = brain.decide(10.0, big, [], [HOME], RALLY, [ENEMY], hold=True, push=True)
    assert (go.phase, go.target) == ("attack", ENEMY) and "push near max" in go.reason
    near = [Seen((22.0, 22.0), 100.0)]  # a threat at its base: defend, pushing or not
    assert brain.decide(12.0, big, near, [HOME], RALLY, [ENEMY], hold=True, push=True).phase == (
        "defend"
    )
    again = brain.decide(14.0, big, [], [HOME], RALLY, [ENEMY], hold=True, push=True)
    assert again.phase == "attack"
    there = army(4, (98.0, 98.0))  # losing at the target: back, the regroup, then out again
    strong = [Seen((100.0, 100.0), 1000.0)]  # 400 < retreat_below 0.6 of 1000
    lost = brain.decide(16.0, there, strong, [HOME], RALLY, [ENEMY], hold=True, push=True)
    assert lost.phase == "retreat"
    assert brain.decide(18.0, big, [], [HOME], RALLY, [ENEMY], hold=True, push=True).phase == (
        "retreat"
    )
    out = brain.decide(22.0, big, [], [HOME], RALLY, [ENEMY], hold=True, push=True)
    assert out.phase == "attack"
    home = brain.decide(24.0, big, [], [HOME], RALLY, [ENEMY], hold=True, push=False)
    assert (home.phase, home.target) == ("gather", RALLY) and "rebuild" in home.reason
    joined = brain.decide(
        26.0, big, [], [HOME], RALLY, [ENEMY], [], (90.0, 90.0), hold=True, join=True
    )
    assert joined.phase == "attack" and "with the ally" in joined.reason


def test_building_spots_that_keep_failing_are_left_out() -> None:
    """Steven's 2v3 game (2026-12-16, runs/20261216-105245): from 9:20 on, the 24 nearest
    depot spots all failed (CantBuildLocationInvalid) every 6 s, and the teammate sat at
    181/181 supply with up to 20,000 minerals. A spot that failed SPOT_FAILS times is left
    out, so the next ones are asked. When the main is full, the rings around its other bases
    count too, minus their mining side. When every spot is left out, they all get asked again."""
    from copilot.teammate.teammate import SPOT_FAILS, SPOTS_ASKED

    main, natural = (50.5, 50.5), (50.5, 85.5)

    def hall(p: tuple[float, float]) -> Any:
        return SimpleNamespace(
            type_id=UnitTypeId.COMMANDCENTER, is_ready=True, is_structure=True, position=Point2(p)
        )

    fields = [SimpleNamespace(position=Point2((main[0] + dx, main[1] - 7))) for dx in (-3, 0, 3)]
    fields += [
        SimpleNamespace(position=Point2((natural[0] + dx, natural[1] + 7))) for dx in (-3, 3)
    ]
    bot = SimpleNamespace(
        mineral_field=fields, game_info=SimpleNamespace(map_center=Point2((99, 99)))
    )
    allies = [{"race": "terran", "controller": "teammate"}]
    given = {"mode": "2v3", "allies": allies, "opponents": [{"race": "zerg"}] * 3}
    mate = Teammate(
        Config.model_validate(load_config(None).model_dump() | {"game": given}),
        sink=None,  # type: ignore[arg-type]
    )
    mate.main, mate.away = main, (0.0, 1.0)  # its minerals below it
    mine = [hall(main)]

    first = mate._candidates(bot, "SUPPLYDEPOT", mine)
    assert len(first) == SPOTS_ASKED
    for s in first[:-1]:
        mate.spot_fails[("SUPPLYDEPOT", (s.x, s.y))] = SPOT_FAILS
    mate.spot_fails[("SUPPLYDEPOT", (first[-1].x, first[-1].y))] = SPOT_FAILS - 1
    second = mate._candidates(bot, "SUPPLYDEPOT", mine)
    assert second[0] == first[-1] and not set(second[1:]) & set(first)

    by_main = mate._building_spots(bot, "SUPPLYDEPOT", mine, Point2(main))
    both = mate._building_spots(bot, "SUPPLYDEPOT", [*mine, hall(natural)], Point2(main))
    near = [s for s in both if s not in by_main]
    assert near and all(math.dist((s.x, s.y), natural) <= 12.75 for s in near)  # whole cells
    mining = [s for s in near if s.y - natural[1] >= 2 and math.dist((s.x, s.y), natural) <= 12]
    assert mining == []  # not between the natural and its minerals

    for s in by_main:
        mate.spot_fails[("SUPPLYDEPOT", (s.x, s.y))] = SPOT_FAILS
    assert mate._candidates(bot, "SUPPLYDEPOT", mine) == by_main[:SPOTS_ASKED]
    assert not mate.spot_fails  # all asked again


def test_the_enemy_main_is_across_the_map() -> None:
    """The plan's enemy main is the enemy start nearest ours; a pinned game keeps only the
    enemies' starts (deviation 359), so it is across the map, not an empty start next door."""
    far = [(46.5, 173.5), (84.5, 210.5), (63.5, 210.5), (45.5, 195.5)]
    bot: Any = StartBot((163.5, 37.5), [(184.5, 37.5), *far])
    teams.keep_enemy_starts(bot, far)
    bot.enemy_start_locations = bot.game_info.start_locations
    assert teams.enemy_main_start(bot) == Point2((46.5, 173.5))
