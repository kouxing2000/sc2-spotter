"""The race registry (per-race files). Shared by every race: a race with a PROFILE must pass the
contract below; a race without one must fail loudly.

A race's own work needs no edit here: filling in copilot/races/<race>.py moves that race from
the "not supported" checks to the contract checks by itself. Race-specific tests go in
tests/test_race_<race>.py.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from fakes import Game, config, unit, write_yaml
from pydantic import ValidationError
from sc2.dicts.unit_train_build_abilities import TRAIN_INFO
from sc2.ids.unit_typeid import UnitTypeId

from copilot.coach.library import load_library
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach
from copilot.config import RACE_NAMES, RaceConfig, load_config
from copilot.control.chat import MACRO_WORDS
from copilot.macro.idle_worker import IdleWorker
from copilot.micro.base import ModedBehavior
from copilot.races import RaceNotSupported, get_race, non_army_types, settings_model, supported
from copilot.snapshot import OrderView

CFG = config()
TERRAN_SKILLS = (
    "auto_mule",
    "auto_scan",
    "auto_stim",
    "auto_yamato",
)  # config/races/terran.zh.yaml
# its lines: the skills' and its own words for the shared auto_deploy's
TERRAN_LINES = (
    "mule_ready",
    "scan_needed",
    "stim_now",
    "yamato_ready",
    "deploy_now",
    "undeploy_now",
    "worker",
)
SUPPORTED = supported()  # the real races with a PROFILE: the contract checks run on them
REPO = Path(__file__).resolve().parents[1]


def test_every_race_is_supported() -> None:
    """Every race has its PROFILE now: none drops out of the contract checks below."""
    assert list(RACE_NAMES) == SUPPORTED


# ---------------------------------------------------------------- the contract


@pytest.mark.parametrize("race", SUPPORTED)
def test_profile_names_are_in_burnysc2(race: str) -> None:
    profile = get_race(race)
    assert profile.name == race
    assert profile.problems() == []
    for trainer in profile.worker_trainers:  # the townhalls really train the worker
        assert UnitTypeId[profile.worker] in TRAIN_INFO.get(UnitTypeId[trainer], {}), trainer


@pytest.mark.parametrize("race", SUPPORTED)
def test_macro_behaviors_are_macro_named_and_switchable(race: str) -> None:
    profile = get_race(race)
    cfg = config({"game": {"race": race}}).for_race()
    built = profile.macro(cfg, profile)
    ids = [b.id for b in built]
    assert built and all(isinstance(b, ModedBehavior) for b in built)
    assert len(set(ids)) == len(ids)
    messages = load_messages(race=race)
    words = {**MACRO_WORDS, **profile.chat_words}
    for b in built:
        assert b.label.isascii() and b.label, b.id  # overlay (S4)
        assert b.id in messages.names, f"{b.id}: no voice name (names: in a .zh.yaml)"
        assert b.id in words.values(), f"{b.id}: no !word to switch it"


@pytest.mark.parametrize("race", SUPPORTED)
def test_settings_builds_and_voice_words_fit_together(race: str) -> None:
    settings = CFG.races[race]
    library = load_library()
    assert [p for p in library.problems if p.startswith(f"{race}/")] == []
    keys = set(library.keys(race))
    assert set(settings.default_builds.values()) <= keys  # every default build exists
    messages = load_messages(race=race)
    assert set(settings.casters) <= set(messages.energy)  # every caster has a line
    for building, units in settings.suggest.items():  # said in idle_production's line
        assert {building, *units} <= set(messages.unit_names)


@pytest.mark.parametrize("race", SUPPORTED)
def test_a_game_runs_as_the_race(race: str) -> None:
    game = Game(config({"game": {"race": race}}))
    profile = get_race(race)
    hall = sorted(profile.townhalls)[0]
    game.add(unit(100, hall, is_structure=True, orders=(OrderView(1),)))
    game.supply = (12, 15)
    for _ in range(5):
        game.tick()
    assert game.copilot.race is profile
    assert {mid for mid, _ in game.copilot.switches.modes()} == {
        b.id for b in game.copilot.behaviors.values() if isinstance(b, ModedBehavior)
    }


# ---------------------------------------------------------------- not supported: loudly
# A race "without a PROFILE" is made explicitly (`stub`), not taken from the real Protoss /
# Zerg modules: those get one from their sessions, and these tests must keep testing the stub.

STUB_RACES = ("zerg",)  # one is enough: the stub is the same for any race


def stub(race: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `race` a race whose module has no PROFILE yet (as it was before it was filled in)."""
    import importlib

    monkeypatch.setattr(importlib.import_module(f"copilot.races.{race}"), "PROFILE", None)


@pytest.mark.parametrize("race", [*STUB_RACES, "random"])
def test_an_unsupported_race_raises(race: str, monkeypatch: pytest.MonkeyPatch) -> None:
    if race != "random":
        stub(race, monkeypatch)
    with pytest.raises(RaceNotSupported, match=r"not supported yet|plays one of"):
        get_race(race)
    if race != "random":
        assert race not in supported()


@pytest.mark.parametrize("race", STUB_RACES)
def test_the_copilot_refuses_an_unsupported_race(
    race: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    stub(race, monkeypatch)
    with pytest.raises(RaceNotSupported, match=f"{race} is not supported yet"):
        Game(config({"game": {"race": race}}))


@pytest.mark.parametrize("race", [*RACE_NAMES, "random"])
def test_micro_only_runs_any_race(race: str) -> None:
    """`scenario blink` plays Protoss before Protoss is supported: micro only, a silent coach."""
    game = Game(config({"game": {"race": race}}), micro_only=True)
    game.supply = (15, 15)  # blocked: a coach would speak
    for _ in range(5):
        game.tick()
    assert game.copilot.race is None and game.speaker.lines == []
    # only auto_deploy, micro with a mode; none for random (no RaceProfile)
    macro = {b.id for b in game.copilot.behaviors.values() if isinstance(b, ModedBehavior)}
    assert macro == (set() if race == "random" else {"auto_deploy"})
    assert set(game.copilot.switches.modes()) == {(m, "auto") for m in macro}


# ---------------------------------------------------------------- the config files


def test_every_race_has_settings_loaded_with_its_model() -> None:
    assert set(CFG.races) == set(RACE_NAMES)
    for race, settings in CFG.races.items():
        assert type(settings) is settings_model(race)
        assert (REPO / "config" / "races" / f"{race}.yaml").is_file()
        assert (REPO / "config" / "races" / f"{race}.zh.yaml").is_file()
        assert (REPO / "builds" / race).is_dir()


def test_a_race_override_applies_only_when_that_race_plays(tmp_path: Path) -> None:
    text = "races:\n  terran:\n    macro: { auto_supply: { lead_s: 18.0 } }\n"
    cfg = load_config(write_yaml(tmp_path, text))
    assert cfg.macro.auto_supply.lead_s == 25.0  # the shared default stays
    assert cfg.for_race().macro.auto_supply.lead_s == 18.0
    game = Game(cfg)
    assert game.copilot.behaviors["auto_supply"].supply.lead_s == 18.0  # type: ignore[attr-defined]
    # another race without overrides (an explicit empty RaceConfig, not the real zerg.yaml)
    other = cfg.model_copy(
        update={
            "game": cfg.game.model_copy(update={"race": "zerg"}),
            "races": {**cfg.races, "zerg": RaceConfig()},
        }
    )
    assert other.for_race().macro.auto_supply.lead_s == 25.0


@pytest.mark.parametrize(
    "text",
    [
        "races:\n  orc: {}\n",
        "races:\n  terran: { macro: { auto_supply: { lead: 1 } } }\n",  # typo in an override
        "races:\n  terran: { behaviors: { baneling_split: { units: [MARINEE] } } }\n",
        "races:\n  terran: { default_builds: { orc: 211 } }\n",
        "races:\n  terran: { plan: 1 }\n",
    ],
)
def test_bad_race_settings_fail_at_load(tmp_path: Path, text: str) -> None:
    with pytest.raises(ValidationError):
        load_config(write_yaml(tmp_path, text))


def test_race_voice_words_are_merged_onto_the_shared_lines() -> None:
    shared = load_messages()
    terran = load_messages(race="terran")
    assert "MARINE" not in shared.unit_names and terran.unit_names["MARINE"] == "陆战队"
    assert terran.energy["ORBITALCOMMAND"] == "可以扔矿骡"
    # the shared lines stay; Terran adds its skills' names and lines
    assert terran.names == {**shared.names, **{k: terran.names[k] for k in TERRAN_SKILLS}}
    assert terran.reminders == {
        **shared.reminders,
        **{k: terran.reminders[k] for k in TERRAN_LINES},
    }


# ---------------------------------------------------------------- hooks a race may use


def test_a_race_without_a_behavior_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    """E.g. !repair as Protoss: no auto_repair behavior, no switch, a spoken answer."""
    import copilot.pipeline as pipeline

    terran = get_race("terran")
    no_repair = replace(
        terran,
        macro=lambda cfg, race: [IdleWorker(cfg.macro.idle_worker, race)],
        chat_words={"mine": "idle_worker"},
    )
    monkeypatch.setattr(pipeline, "get_race", lambda name: no_repair)
    game = Game()
    # and the shared auto_gas (every race with gas buildings), auto_cancel, auto_deploy and
    # auto_step (off by default)
    assert dict(game.copilot.switches.modes()) == {
        "idle_worker": "auto",
        "auto_gas": "auto",
        "auto_cancel": "auto",
        "auto_deploy": "auto",
        "auto_step": "off",
    }
    game.chat = ["!repair auto"]
    game.tick()
    words = game.copilot.messages
    no_repair = words.reminder("not_for_race").format(name=words.name("auto_repair"))
    assert game.speaker.lines[-1] == (no_repair, True)
    game.chat = ["!mine off"]  # the race's own word
    game.tick()
    assert game.copilot.switches.mode("idle_worker") == "off"
    assert game.copilot.switches.mode("auto_supply") == "off"  # not there: off, no crash


def test_a_race_may_bring_its_own_coach(monkeypatch: pytest.MonkeyPatch) -> None:
    import copilot.pipeline as pipeline

    class QuietCoach(Coach):
        pass

    custom = replace(get_race("terran"), coach=QuietCoach)
    monkeypatch.setattr(pipeline, "get_race", lambda name: custom)
    assert type(Game().copilot.coach) is QuietCoach


def test_a_race_macro_must_return_macro_behaviors(monkeypatch: pytest.MonkeyPatch) -> None:
    import copilot.pipeline as pipeline
    from copilot.micro.behaviors.auto_join import AutoJoin

    join = AutoJoin(CFG.behaviors.auto_join, CFG.threats)
    bad = replace(get_race("terran"), macro=lambda cfg, race: [join])
    monkeypatch.setattr(pipeline, "get_race", lambda name: bad)
    with pytest.raises(TypeError, match="must return ModedBehavior"):
        Game()


def test_settings_model_must_be_a_race_config(monkeypatch: pytest.MonkeyPatch) -> None:
    import copilot.races.zerg as zerg

    monkeypatch.setattr(zerg, "SETTINGS", dict)
    with pytest.raises(TypeError, match="RaceConfig subclass"):
        settings_model("zerg")
    monkeypatch.setattr(zerg, "SETTINGS", RaceConfig)
    assert settings_model("zerg") is RaceConfig


# ---------------------------------------------------------------- never army, per race


def test_non_army_types_add_the_races_own_to_the_shared_ones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from copilot.snapshot import NON_ARMY_TYPES

    terran = non_army_types("terran")
    assert terran >= NON_ARMY_TYPES and {"MULE", "AUTOTURRET", "KD8CHARGE"} <= terran
    everyone = non_army_types("random")
    assert everyone >= terran and all(non_army_types(r) <= everyone for r in RACE_NAMES)
    for race in STUB_RACES:  # no PROFILE yet: the shared set only
        stub(race, monkeypatch)
        assert non_army_types(race) == NON_ARMY_TYPES


def test_a_races_non_army_units_stay_out_of_the_army(monkeypatch: pytest.MonkeyPatch) -> None:
    """E.g. Zerg's overlords: not in the army count (rule 5), not in auto_group's group 1, not
    joined to fights, not retreated; an enemy overlord is not a fight."""
    import copilot.races.terran as terran_module
    from copilot.control.auto_group import AutoGroup
    from copilot.micro.behaviors.auto_join import AutoJoin
    from copilot.micro.behaviors.low_hp_retreat import LowHpRetreat

    floats = replace(get_race("terran"), non_army=frozenset({"OVERLORD", "QUEEN"}))
    monkeypatch.setattr(terran_module, "PROFILE", floats)
    game = Game()
    assert {"OVERLORD", "QUEEN"} <= game.copilot.non_army
    queen = unit(10, "QUEEN", ground_range=5.0)
    marine = unit(11, "MARINE", ground_range=5.0)
    game.add(queen, marine)
    snap, _ = game.tick()
    assert snap.army_count == 1  # the marine only
    assert AutoGroup(CFG.auto_group).army(snap) == {11}
    join = AutoJoin(CFG.behaviors.auto_join, CFG.threats)
    assert not join.eligible(queen, snap) and join.eligible(marine, snap)
    assert not LowHpRetreat(CFG.behaviors.low_hp_retreat).eligible(queen, snap)
    enemy_queen = replace(queen, tag=90, position=(52.0, 50.0))
    against = replace(snap, enemies=(enemy_queen,), enemy_non_army=frozenset({"QUEEN"}))
    assert join.fighting_enemies(against) == []
    assert join.fighting_enemies(replace(against, enemy_non_army=frozenset())) == [enemy_queen]


def test_a_race_may_ask_the_bot_awaited_queries() -> None:
    """RaceProfile hook: a behavior or coach with an async bot_query(bot) is given the bot once
    per step, after the pipeline (a warpgate's cooldown needs get_available_abilities)."""
    import asyncio

    from copilot.bot import CopilotBot

    bot = CopilotBot(CFG)
    asked: list[object] = []

    class Asks:
        async def bot_query(self, b: object) -> None:
            asked.append(b)

    bot.copilot.behaviors["warp_watch"] = Asks()  # type: ignore[assignment]
    bot.copilot.coach.bot_query = Asks().bot_query  # type: ignore[attr-defined]
    asyncio.run(bot._answer_queries())
    assert asked == [bot, bot]


def test_a_race_may_raise_the_macro_lease_cap(tmp_path: Path) -> None:
    """Zerg runs inject, overlords and drones at once: `lease: { macro_max_concurrent: 4 }`."""
    text = "races:\n  terran:\n    lease: { macro_max_concurrent: 4 }\n"
    cfg = load_config(write_yaml(tmp_path, text))
    assert cfg.lease.macro_max_concurrent == 2 and cfg.for_race().lease.macro_max_concurrent == 4
    assert Game(cfg).copilot.cfg.lease.macro_max_concurrent == 4
    bad = "races:\n  terran:\n    lease: { macro_max: 4 }\n"
    with pytest.raises(ValidationError):
        load_config(write_yaml(tmp_path, bad))
