"""2v3 and 2v4: you and the copilot's teammate against three or four Computers (deviations
330-333): the modes, the maps that place our team, the Terran teammate's kit and plan, and the
defender's army (hold, join), without SC2."""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fakes import MELEE_SCRIPT, config, economy, namespace
from pydantic import ValidationError
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot import main as cli
from copilot import mpq, teams
from copilot.config import TEAM_SIDES, TEAMMATE_MODES, Config, TeammateConfig, load_config
from copilot.team_maps import (
    PAIR_NEAR,
    PLACE_CALL,
    TEAMS,
    make_team_map,
    place_funcs,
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

STARTS = [(46.0, 174.0), (84.0, 210.0), (164.0, 38.0), (202.0, 74.0)]


def test_the_script_places_our_team_after_the_units() -> None:
    script = team_script(MELEE_SCRIPT, ((1, 2), (3, 4, 5)), "2v3", True, STARTS)
    lines = script.split("\r\n")
    units = lines.index("    MeleeInitUnits();")
    assert lines[units + 1] == "    " + PLACE_CALL
    assert lines.index("void gf_CopilotPlaceTeam () {") < lines.index(
        "bool gt_MeleeInitialization_Func (bool testConds, bool runActions) {"
    )
    for i, (x, y) in enumerate(STARTS):
        assert f"    s[{i}] = Point({x:.1f}, {y:.1f});" in lines
    funcs = "\n".join(place_funcs(STARTS))
    assert "point[4] s;" in funcs and f"<= {PAIR_NEAR:.1f}" in funcs
    assert "CameraPan(1, s[bi]" in funcs  # player 1's camera follows its town hall
    assert "p = 3;" in funcs  # only the Computers count as enemies
    # the moved workers mine at the new start (first 2v3 simtest, 2026-12-15: they walked back
    # to the old one's minerals, no income for 3 minutes)
    assert 'AbilityCommand(kind + "Harvest", 0)' in funcs and "gf_CopilotFieldNear(to)" in funcs
    assert funcs.count("{") == funcs.count("}")
    # and the moved town hall's worker rally, which the melee start set to a mineral field at
    # the old start (Steven's game 2026-12-16: each new probe walked off; spike S10v, whose
    # API data names these are)
    for kind, ability in (
        ("Nexus", 'AbilityCommand("RallyNexus", 0)'),
        ("CommandCenter", 'AbilityCommand("RallyCommand", 0)'),
        ("Hatchery", 'AbilityCommand("RallyHatchery", 1)'),
    ):
        at = funcs.index(f'kind == "{kind}"')
        assert ability in funcs[at : at + 200]
    # a 2v2 teammate map has no placing
    assert PLACE_CALL not in team_script(MELEE_SCRIPT, ((1, 2), (3, 4)), "2v2", True)


def test_make_a_2v3_map(tmp_path: Path) -> None:
    source = tmp_path / "Ladder" / "Eight.SC2Map"
    objects = "".join(
        f'<ObjectPoint Id="{i}" Position="{10 + 20 * i},{20},0" Type="StartLoc"/>' for i in range(8)
    )
    mpq.write(
        source,
        {
            "MapScript.galaxy": MELEE_SCRIPT.encode(),
            "Objects": f"<PlacedObjects>{objects}</PlacedObjects>".encode(),
        },
    )
    made = make_team_map(source, "2v3", tmp_path)  # always a teammate map
    assert made == tmp_path / "Teams" / "Eight_2v3.SC2Map"
    assert team_map_name("Eight", "2v4", teammate=True) == "Eight_2v4"
    kind, _, mate, current = teams.read_team_map_full(made)
    assert kind == "2v3" and mate and current
    assert teams.map_problem("2v3", made.stem, made, teammate=True) is None
    script = mpq.read_all(made)["MapScript.galaxy"].decode("utf-8")
    assert PLACE_CALL in script and "s[7] = Point(150.0, 20.0);" in script
    with pytest.raises(ValueError, match="2v2, 2v3, 2v4"):
        make_team_map(source, "3v3", tmp_path, teammate=True)


class StartBot:
    def __init__(self, ours: tuple[float, float], starts: list[tuple[float, float]]) -> None:
        self.start_location = Point2(ours)

        self.game_info = SimpleNamespace(start_locations=[Point2(p) for p in starts])


def test_our_moved_start_is_no_enemy_start() -> None:
    bot: Any = StartBot((164.5, 37.5), [(163.5, 37.5), (202.5, 52.5), (45.5, 195.5)])
    assert teams.forget_own_start(bot)
    assert [(p.x, p.y) for p in bot.game_info.start_locations] == [(202.5, 52.5), (45.5, 195.5)]
    assert not teams.forget_own_start(bot)  # SC2's own: nothing to drop


# ---------------------------------------------------------------- the Terran teammate


def test_a_2v3_game_takes_a_seed_with_the_computers_far() -> None:
    """Deviation 334: SC2's seed and the Computers' races (random or set) fix the starts (spike
    S10u); a 2v3 or 2v4 game with no seed takes one of the map's team_seeds, a simtest the
    seed-th."""
    seeds = {"Slowdive_2v3": {"random": [7, 11, 13], "set": [5]}}

    def game(**kw: Any) -> Any:
        given = {"mode": "2v3", "map": "Slowdive_2v3", "team_seeds": seeds, **kw}
        return config({"game": given}).game

    def vs(*races: str) -> list[dict[str, str]]:
        return [{"race": r, "difficulty": "Medium"} for r in races]

    randoms = game(opponents=vs("random", "random", "random"))
    assert teams.team_seed(randoms) in (7, 11, 13)
    assert [teams.team_seed(randoms, k) for k in (0, 1, 2, 3)] == [7, 11, 13, 7]
    assert teams.team_seed(game(opponents=vs("zerg", "terran", "zerg")), 4) == 5
    assert teams.team_seed(game(opponents=vs("zerg", "random", "zerg"))) is None  # a mix
    other = game(map="Other_2v3", opponents=vs("random", "random", "random"))
    assert teams.team_seed(other) is None  # no list for the map: SC2's own starts
    two = game(mode="2v2", opponents=vs("random", "random"))
    assert teams.team_seed(two) is None  # only 2v3, 2v4


SLOWDIVE = [
    (46.5, 173.5),
    (84.5, 210.5),
    (163.5, 37.5),
    (201.5, 74.5),
    (63.5, 210.5),
    (184.5, 37.5),
    (45.5, 195.5),
    (202.5, 52.5),
]


def test_the_2v4_seeds_start_every_computer_across() -> None:
    """Deviation 349 (Steven, 2026-12-16: "出生点位不公平"): the 2v4 seeds with one Computer at
    the far end of our side (40-42 cells, deviation 334) are out of the default table; the
    ones left start all four across (S10u, S10y)."""
    from copilot.config import TEAM_SEEDS

    one_on_our_side = {"random": {1, 2, 4, 8, 12, 13}, "set": {7, 9, 10, 16, 19}}
    table = TEAM_SEEDS["Slowdive_2v4"]
    assert table == {"random": (16, 78, 123, 156, 162, 163, 172), "set": (5,)}
    for kind, seeds in one_on_our_side.items():
        assert not seeds & set(table[kind]), kind
    assert TEAM_SEEDS["Slowdive_2v3"] == {"random": (9, 12, 16, 17), "set": (5, 9)}


def test_a_lineup_with_no_checked_seed_is_said() -> None:
    """Deviation 349: random and set races together fit no seed list ("mixed"), a map without
    one is "unchecked"; the warning in both languages. Not a 2v3 or 2v4: nothing to say."""
    seeds = {"Slowdive_2v4": {"random": [16], "set": [5]}}
    assert teams.seed_kind(["random"] * 4) == "random"
    assert teams.seed_kind(["zerg", "terran", "zerg", "protoss"]) == "set"
    assert teams.seed_kind(["zerg", "random", "zerg", "zerg"]) is None
    assert teams.starts_risk("2v4", "Slowdive_2v4", ["random"] * 4, seeds) is None
    assert teams.starts_risk("2v4", "Slowdive_2v4", ["zerg"] * 4, seeds) is None
    mixed = ["random", "zerg", "random", "random"]
    assert teams.starts_risk("2v4", "Slowdive_2v4", mixed, seeds) == "mixed"
    assert teams.starts_risk("2v4", "Other_2v4", ["random"] * 4, seeds) == "unchecked"
    assert teams.starts_risk("2v2", "Slowdive_2v4", mixed, seeds) is None
    assert teams.checked_seeds("2v4", "Slowdive_2v4", mixed, seeds) == []
    en = teams.starts_warning("mixed", "2v4", "en")
    assert en.startswith("2v4:") and "your side" in en and "all random or all set" in en
    zh = teams.starts_warning("mixed", "2v4", "zh")
    assert zh.startswith("2v4：") and "你们这边" in zh and "都选随机或都指定" in zh
    assert "你们这边" in teams.starts_warning("unchecked", "2v3", "zh")

    def game(*races: str) -> Any:
        given = {"mode": "2v4", "map": "Slowdive_2v4", "team_seeds": seeds}
        given["opponents"] = [{"race": r, "difficulty": "Medium"} for r in races]
        return config({"game": given}).game

    assert teams.game_starts_risk(game("random", "random", "random", "random")) is None
    assert teams.game_starts_risk(game("random", "zerg", "random", "random")) == "mixed"


def test_copilot_play_says_when_no_checked_seed_fits(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Deviation 349: `copilot play` (the runner) says it in the game's language before the
    game, and still starts it (here: up to the game lock)."""
    from copilot import runner

    class Locked(Exception):
        pass

    def lock(**_: Any) -> Any:
        raise Locked

    monkeypatch.setattr(runner, "require", lambda *_a, **_k: None)
    monkeypatch.setattr(teams, "map_problem", lambda *_a, **_k: None)
    monkeypatch.setattr(runner, "game_lock", lock)

    def said(language: str, *races: str) -> str:
        given = {"mode": "2v4", "map": "Slowdive_2v4", "language": language}
        given["opponents"] = [{"race": r, "difficulty": "Medium"} for r in races]
        with pytest.raises(Locked):
            runner.run_copilot_game(config({"game": given}), realtime=False)
        return capsys.readouterr().out

    assert "mix random and set" in said("en", "random", "zerg", "random", "random")
    assert "你们这边" in said("zh", "random", "zerg", "random", "random")
    assert "your side" not in said("en", "random", "random", "random", "random")


def test_with_a_checked_seed_no_start_on_our_side_is_an_enemys() -> None:
    """Deviation 349: Steven's 2v4 (runs/20261216-134841) took the empty start next door
    (202.5, 52.5) for the enemy main. With a checked seed every Computer is across the map: the
    starts on our side are dropped too, and the enemy starts are the far side's. SC2's list
    leaves out only where it put us (63.5, 210.5 here); the map moved us to (163.5, 37.5)."""
    sc2 = [p for p in SLOWDIVE if p != (63.5, 210.5)]
    assert teams.far_side((163.5, 37.5), sc2) == [(46.5, 173.5), (84.5, 210.5), (45.5, 195.5)]
    assert teams.far_side((63.5, 210.5), []) == []
    bot: Any = StartBot((163.5, 37.5), sc2)
    assert teams.forget_own_start(bot, whole_side=True)
    left = [(p.x, p.y) for p in bot.game_info.start_locations]
    assert left == [(46.5, 173.5), (84.5, 210.5), (45.5, 195.5)]
    mixed: Any = StartBot((163.5, 37.5), sc2)  # no checked seed: a Computer may be next door
    assert teams.forget_own_start(mixed)
    assert len(mixed.game_info.start_locations) == 6
    assert (202.5, 52.5) in [(p.x, p.y) for p in mixed.game_info.start_locations]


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
    """2v3 simtest with seed 12 (2026-12-15): the teammate never expanded. SC2's list of
    starts has every one not ours: the empty mains by us (Steven took them) still counted as
    enemy starts, and every base was nearer one of them. In 2v3, 2v4 only starts more than
    OUR_SIDE from both of us count; in 2v2 every one still does."""
    from copilot.teammate.teammate import OUR_SIDE

    # Slowdive: our side's mains (the teammate at 184.5, Steven at 202.5); a far start
    mains = [(163.5, 37.5), (184.5, 37.5), (202.5, 52.5), (201.5, 74.5)]
    far = (45.5, 195.5)
    bot = SimpleNamespace(
        expansion_locations_list=[Point2(p) for p in [(163.5, 37.5), (159.5, 67.5), far]],
        all_units=[],
        start_location=Point2(mains[2]),
        enemy_start_locations=[Point2(p) for p in [mains[0], mains[3], far]],
    )

    def mate(mode: str) -> Teammate:
        allies = [{"race": "terran", "controller": "teammate"}]
        given = {"mode": mode, "allies": allies, "opponents": [{"race": "zerg"}] * int(mode[-1])}
        cfg = Config.model_validate(load_config(None).model_dump() | {"game": given})
        m = Teammate(cfg, sink=None)  # type: ignore[arg-type]
        m.main = mains[1]
        return m

    assert min(math.dist(mains[0], mains[1]), math.dist(mains[3], mains[2])) < OUR_SIDE
    assert mate("2v3")._expansions(bot, []) == [Point2((163.5, 37.5)), Point2((159.5, 67.5))]
    assert mate("2v2")._expansions(bot, []) == []  # each nearer an unknown start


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
    """Deviation 349: in a 2v3 or 2v4 the plan's enemy main is the nearest start across the
    map, also with no checked seed (our side's starts kept for the scout): the next start on
    our side may be empty (Steven's 2v4: (202.5, 52.5), the teammate's old start). A 2v2 keeps
    the nearest."""
    from sc2.position import Point2

    sc2 = [p for p in SLOWDIVE if p != (63.5, 210.5)]

    def bot(mode: str) -> Any:
        b: Any = StartBot((163.5, 37.5), sc2)
        b.enemy_start_locations = [Point2(p) for p in sc2 if p != (163.5, 37.5)]
        b.cfg = config({"game": {"mode": mode}})
        return b

    assert teams.enemy_main_start(bot("2v4")) == Point2((46.5, 173.5))
    assert teams.enemy_main_start(bot("2v3")) == Point2((46.5, 173.5))
    assert teams.enemy_main_start(bot("2v2")) == Point2((184.5, 37.5))  # next door
    no_cfg: Any = bot("2v4")
    del no_cfg.cfg
    assert teams.enemy_main_start(no_cfg) == Point2((184.5, 37.5))
