"""Zerg's own files (docs/races/zerg.md): copilot/races/zerg.py and zerg_settings.py,
config/races/zerg.yaml and zerg.zh.yaml, builds/zerg/. The behaviors are in
tests/test_race_zerg_macro.py, the coach in tests/test_race_zerg_coach.py; tests/test_races.py
checks Zerg against the shared contract. Run: uv run pytest tests/test_race_zerg*.py
tests/test_races.py
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fakes import Game, config
from pydantic import ValidationError
from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.ability_id import AbilityId
from sc2.ids.buff_id import BuffId
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.library import choose_build, load_library
from copilot.coach.messages import load_messages
from copilot.config import load_config
from copilot.races import get_race, non_army_types, supported
from copilot.races.zerg_coach import ZergCoach
from copilot.races.zerg_macro import INJECT_BUFF, LARVA_MORPHS, MORPH_DRONE
from copilot.races.zerg_settings import (
    AutoCreepConfig,
    AutoInjectConfig,
    AutoQueensConfig,
    EarlyOverlordsConfig,
    LarvaConfig,
    LarvaShortConfig,
    SupplyWarnConfig,
    ZergSettings,
)

ZERG = get_race("zerg")
CFG = config()
REPO = Path(__file__).resolve().parents[1]

# The starting list in the stub's docstring (all in burnysc2 7.3.0; no plain LOCUST)
STUB_NON_ARMY = {
    "OVERLORD",
    "OVERLORDTRANSPORT",
    "OVERSEER",
    "OVERSEERSIEGEMODE",
    "QUEEN",
    "BROODLING",
    "LOCUSTMP",
    "LOCUSTMPFLYING",
    "CHANGELING",
    "CHANGELINGMARINE",
    "CHANGELINGMARINESHIELD",
    "CHANGELINGZEALOT",
    "CHANGELINGZERGLING",
    "CHANGELINGZERGLINGWINGS",
    "BANELINGCOCOON",
    "RAVAGERCOCOON",
    "BROODLORDCOCOON",
    "OVERLORDCOCOON",
    "TRANSPORTOVERLORDCOCOON",
    "LURKERMPEGG",
}


def zerg(changes: dict[str, object] | None = None) -> Game:
    return Game(config({"game": {"race": "zerg"}, **(changes or {})}))


# ---------------------------------------------------------------- the profile


def test_zerg_is_supported() -> None:
    assert "zerg" in supported()
    assert ZERG.name == "zerg" and ZERG.problems() == []


def test_the_game_facts() -> None:
    assert ZERG.worker == "DRONE"
    assert ZERG.townhalls == {"HATCHERY", "LAIR", "HIVE"}
    assert ZERG.worker_trainers == frozenset()  # drones come from larva
    assert ZERG.gas_buildings == {"EXTRACTOR", "EXTRACTORRICH"}
    assert ZERG.gather_id == AbilityId.HARVEST_GATHER_DRONE.value
    assert ZERG.mining_ids == {
        AbilityId.HARVEST_GATHER_DRONE.value,
        AbilityId.HARVEST_RETURN_DRONE.value,
    }
    assert (ZERG.supply_item, ZERG.supply_build_id, ZERG.supply_footprint) == (
        "OVERLORD",
        AbilityId.LARVATRAIN_OVERLORD.value,
        0.0,
    )
    assert ZERG.supply_providers == {"OVERLORD"}  # no hatcheries (71 s, as Terran's CC)
    assert ZERG.quick_return_after == frozenset() and not ZERG.escorts
    assert ZERG.same_as("HATCHERY") == {"HATCHERY", "LAIR", "HIVE"}
    assert "OVERSEER" in ZERG.same_as("OVERLORD")
    assert ZERG.coach is ZergCoach
    assert dict(ZERG.chat_words) == {
        "inject": "auto_inject",
        "queens": "auto_queens",
        "queen": "auto_queens",
        "creep": "auto_creep",
        "drone": "auto_worker",
        "overlord": "auto_supply",
    }


def test_larva_makes_drones_overlords_and_the_army() -> None:
    larva = TRAIN_INFO[UnitTypeId.LARVA]
    assert larva[UnitTypeId.DRONE]["ability"] == AbilityId.LARVATRAIN_DRONE
    assert larva[UnitTypeId.OVERLORD]["ability"] == AbilityId.LARVATRAIN_OVERLORD
    assert AbilityId.LARVATRAIN_DRONE.value == MORPH_DRONE
    assert {AbilityId.LARVATRAIN_ZERGLING.value, AbilityId.LARVATRAIN_ROACH.value} <= LARVA_MORPHS
    assert UnitTypeId.QUEEN in TRAIN_INFO[UnitTypeId.HATCHERY]
    assert BuffId.QUEENSPAWNLARVATIMER.name == INJECT_BUFF


def test_never_army() -> None:
    assert ZERG.non_army >= STUB_NON_ARMY
    assert {"DRONEBURROWED", "QUEENBURROWED"} <= ZERG.non_army
    assert "LOCUST" not in UnitTypeId.__members__  # the stub's warning
    mine = non_army_types("zerg")
    assert {"LARVA", "EGG", "DRONE", "OVERLORD", "QUEEN"} <= mine
    assert not {"ZERGLING", "ROACH", "BANELING", "MUTALISK"} & mine


def test_zerg_macro_behaviors_and_modes() -> None:
    game = zerg()
    built = game.copilot.behaviors
    assert {"idle_worker", "auto_supply", "auto_worker", "auto_inject"} <= set(built)
    assert "auto_repair" not in built
    # !status order: the shared ones as usual, then Zerg's own
    assert game.copilot.switches.modes() == [
        ("idle_worker", "auto"),
        ("auto_supply", "auto"),
        ("auto_worker", "auto"),
        ("auto_gas", "auto"),  # shared (copilot/macro/auto_gas.py)
        ("auto_inject", "auto"),
        ("auto_queens", "auto"),
        ("auto_creep", "auto"),
    ]
    labels = {b.id: b.label for b in built.values()}
    assert labels["auto_supply"] == "AI-overlord" and labels["auto_worker"] == "AI-drone"
    assert labels["auto_inject"] == "AI-inject"
    assert labels["auto_queens"] == "AI-queen" and labels["auto_creep"] == "AI-creep"
    assert built["auto_inject"].color == (200, 255, 80)
    assert built["auto_queens"].color == (255, 140, 210)
    assert built["auto_creep"].color == (190, 90, 255)
    # one QueenRoles for the three queen behaviors
    roles = {
        id(getattr(built[b], "roles", None)) for b in ("auto_inject", "auto_queens", "auto_creep")
    }
    assert len(roles) == 1


def test_chat_words() -> None:
    game = zerg()
    game.chat = ["!inject off", "!drone remind", "!overlord remind"]
    game.tick()
    modes = dict(game.copilot.switches.modes())
    assert modes["auto_inject"] == "off"
    assert modes["auto_worker"] == "remind" and modes["auto_supply"] == "remind"
    game.chat = ["!scv auto", "!supply auto"]  # the shared words work too
    game.tick()
    modes = dict(game.copilot.switches.modes())
    assert modes["auto_worker"] == "auto" and modes["auto_supply"] == "auto"
    game.chat = ["!repair auto"]
    game.tick()
    assert game.speaker.lines[-1] == ("这个种族没有自动修理", True)
    game.chat = ["!inject auto"]
    game.tick()
    assert game.speaker.lines[-1] == ("自动注卵：自动", True)
    game.chat = ["!queens remind", "!creep off"]
    game.tick()
    modes = dict(game.copilot.switches.modes())
    assert modes["auto_queens"] == "remind" and modes["auto_creep"] == "off"
    assert ("自动铺军毯：关", True) in game.speaker.lines
    game.chat = ["!queen auto"]
    game.tick()
    assert game.speaker.lines[-1] == ("自动补女王：自动", True)


# ---------------------------------------------------------------- the settings


def test_zerg_settings() -> None:
    settings = CFG.races["zerg"]
    assert isinstance(settings, ZergSettings)
    assert settings.default_builds == {  # researched builds (2026-11-23); hgp stays for random
        "terran": "zvtroach",
        "protoss": "zvpmacro",
        "zerg": "zvzstd",
        "random": "hgp",
    }
    assert settings.suggest["LARVA"][0] == "ZERGLING"
    assert settings.casters == {"QUEEN": 25.0}
    assert settings.hotkeys["SPAWNINGPOOL"] == "B S" and settings.hotkeys["ZERGLING"] == "S Z"
    assert settings.larva == LarvaConfig()  # zerg.yaml writes the defaults out
    assert settings.auto_inject == AutoInjectConfig()
    assert settings.auto_queens == AutoQueensConfig()
    assert settings.auto_creep == AutoCreepConfig()
    assert settings.supply_warn == SupplyWarnConfig()
    assert settings.early_overlords == EarlyOverlordsConfig()
    assert settings.larva_short == LarvaShortConfig()
    played = config({"game": {"race": "zerg"}}).for_race()
    assert played.lease.macro_max_concurrent == 8  # Z6, Z13
    assert played.macro.auto_supply.early_supply_left == 1
    assert played.macro.auto_supply.late_from_cap == 15  # the rate rule from the 2nd overlord
    assert played.macro.auto_supply.lead_s == CFG.macro.auto_supply.lead_s  # the shared 25 s
    assert played.macro.auto_worker.label == "AI-drone"
    assert played.autotest.min_acquires == {
        "auto_worker": 4,
        "auto_supply": 1,
        "auto_inject": 6,
        "auto_queens": 2,
        "auto_creep": 3,
    }
    assert played.autotest.spawn == {"SPAWNINGPOOL": 1, "QUEEN": 1, "OVERLORD": 1}
    assert played.autotest.max_supply_blocked_s == 16.0  # Z7: the 13 overlord's 14/14
    assert CFG.for_race().autotest.max_supply_blocked_s == 8.0  # Terran keeps the shared one
    assert CFG.for_race().macro.auto_supply.early_supply_left == 3  # Terran keeps its own


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "override.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_an_override_may_change_one_inject_key(tmp_path: Path) -> None:
    text = "races:\n  zerg:\n    auto_inject: { mode: remind }\n    larva: { share: 0.3 }\n"
    cfg = load_config(write(tmp_path, text))
    zerg_settings = cfg.races["zerg"]
    assert isinstance(zerg_settings, ZergSettings)
    assert zerg_settings.auto_inject.mode == "remind" and zerg_settings.auto_inject.priority == 35
    assert zerg_settings.larva.share == 0.3 and zerg_settings.larva.full == 3
    played = cfg.model_copy(update={"game": cfg.game.model_copy(update={"race": "zerg"})})
    assert Game(played).copilot.switches.mode("auto_inject") == "remind"


@pytest.mark.parametrize(
    "text",
    [
        "races:\n  zerg: { larva: { share: 1.5 } }\n",
        "races:\n  zerg: { larva: { sharee: 0.5 } }\n",
        "races:\n  zerg: { auto_inject: { label: 注卵 } }\n",  # S4: ASCII only
        "races:\n  zerg: { auto_inject: { max_distanc: 3 } }\n",
    ],
)
def test_bad_zerg_settings_fail_at_load(tmp_path: Path, text: str) -> None:
    with pytest.raises(ValidationError):
        load_config(write(tmp_path, text))


def test_zerg_voice_words() -> None:
    shared = load_messages()
    words = load_messages(race="zerg")
    assert words.energy["QUEEN"] == "注卵"
    assert words.unit_names["LARVA"] == "幼虫" and words.unit_names["ZERGLING"] == "跳虫"
    assert words.name("auto_inject") == "自动注卵" and words.name("auto_supply") == "自动补领主"
    assert "领主" in words.reminder("supply_soon") and "领主" in words.reminder("supply_blocked")
    assert (
        words.reminder("idle_production").format(name="幼虫", unit="跳虫") == "幼虫攒满了：造跳虫"
    )
    assert words.reminder("worker_idle") == shared.reminder("worker_idle")
    assert shared.reminder("supply_soon") == "快卡人口了"  # Terran's line is unchanged


# ---------------------------------------------------------------- builds


def test_zerg_builds_live_in_their_folder() -> None:
    library = load_library()
    mine = {b.key: b for b in library.for_race("zerg")}
    assert {"hgp", "roach", "pool"} <= set(mine)  # the examples; researched builds beside them
    assert all(Path(b.path).parent.name == "zerg" for b in mine.values())
    assert [p for p in library.problems if p.startswith("zerg/")] == []
    for build in mine.values():
        assert build.race == "zerg" and build.steps[0].item == "OVERLORD"
        assert all(step.label.isascii() for step in build.steps)
        assert build.army  # what larva piling up should become


def test_the_matchup_picks_the_zerg_build() -> None:
    defaults = CFG.default_builds()
    for vs in ("terran", "protoss", "zerg"):
        key = defaults["zerg"][vs]
        build = choose_build(None, "zerg", vs, defaults)
        assert build is not None and build.key == key
