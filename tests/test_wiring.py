"""The pipeline's wiring (code audit, 2026-11-26): each behavior takes what it needs in
`wire(services)`, the optional hooks are collected once (copilot/micro/hooks.py), and the ids,
chat words and order come from copilot/control/names.py. Only the structure changed: the lists
below are the hand-written ones from before, to show nothing moved."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from fakes import Game, config

from copilot.coach.facts import GameFacts
from copilot.control.chat import BEHAVIOR_WORDS, COACH_WORDS, MACRO_WORDS
from copilot.control.names import first_words, shared_first
from copilot.control.switches import BEHAVIOR_IDS, COACH_SWITCHES, MACRO_IDS
from copilot.macro.auto_gas import AutoGas
from copilot.macro.auto_repair import AutoRepair
from copilot.macro.auto_step import AutoStep
from copilot.macro.auto_supply import AutoSupply
from copilot.macro.auto_worker import AutoWorker
from copilot.micro.base import Services
from copilot.micro.behaviors.auto_deploy import AutoDeploy
from copilot.micro.behaviors.auto_join import AutoJoin
from copilot.micro.behaviors.march import Marcher
from copilot.micro.behaviors.support_safety import SupportSafety
from copilot.micro.hooks import Hooks
from copilot.overlay.draw import SHORT_NAMES
from copilot.races.protoss_feedback import AutoFeedback
from copilot.races.protoss_shade import AutoShade
from copilot.races.terran_stim import AutoStim

ROOT = Path(__file__).resolve().parents[1]

# ------------------------------------------------------------------ the lists from before

OLD_SHORT_NAMES = {
    "effect_dodge": "dodge",
    "baneling_split": "split",
    "low_hp_retreat": "retreat",
    "blink_back": "blink",
    "auto_join": "join",
    "kite": "kite",
    "air_focus": "aa",  # 2026-12-15 (deviation 306)
    "armed_first": "armed",  # 2026-12-15 (deviation 312)
    "unseen_fire": "unseen",
    "march": "march",
    "support_safety": "safety",
    "scout_run": "scoutrun",
    "idle_worker": "work",
    "auto_repair": "repair",
    "auto_supply": "supply",
    "auto_worker": "scv",
    "auto_gas": "gas",
    "auto_chrono": "chrono",
    "auto_inject": "inject",
    "auto_queens": "queens",
    "auto_creep": "creep",
    "auto_mule": "mule",
    "auto_scan": "scan",
    "auto_stim": "stim",
    "auto_yamato": "yamato",
    "auto_deploy": "deploy",
    "auto_step": "step",
    "auto_cancel": "cancel",
    "auto_shade": "shade",
    "auto_prismatic": "prismatic",
    "auto_feedback": "feedback",
    "auto_shield": "shield",
    "auto_beam": "beam",
    "auto_transfuse": "transfuse",
    "auto_bile": "bile",
    "plan": "plan",
    "scout": "scout",
    "build_afford": "afford",
    "production_more": "more",
    "gas_more": "gasmore",
    "build_skip": "skip",  # 2026-11-30
    "upgrade_next": "upgrade",
    "reinforce": "reinforce",  # the Computer's reinforcements, 2026-12-14 (deviation 264)
}


def test_the_names_are_the_ones_written_by_hand_before() -> None:
    assert SHORT_NAMES == OLD_SHORT_NAMES
    assert list(BEHAVIOR_WORDS.items()) == [
        ("dodge", "effect_dodge"),
        ("split", "baneling_split"),
        ("retreat", "low_hp_retreat"),
        ("blink", "blink_back"),
        ("join", "auto_join"),
        ("kite", "kite"),
        ("aa", "air_focus"),
        ("armed", "armed_first"),
        ("unseen", "unseen_fire"),
        ("march", "march"),
        ("safety", "support_safety"),
        ("scoutrun", "scout_run"),
    ]
    assert list(MACRO_WORDS.items()) == [
        ("work", "idle_worker"),
        ("repair", "auto_repair"),
        ("supply", "auto_supply"),
        ("scv", "auto_worker"),
        ("gas", "auto_gas"),
        ("cancel", "auto_cancel"),
        ("deploy", "auto_deploy"),
        ("step", "auto_step"),
    ]
    assert list(COACH_WORDS.items()) == [
        ("plan", "plan"),
        ("scout", "scout"),
        ("afford", "build_afford"),
        ("more", "production_more"),
        ("gasmore", "gas_more"),
        ("skip", "build_skip"),
        ("upgrade", "upgrade_next"),
    ]
    old_micro = ("effect_dodge", "baneling_split", "low_hp_retreat", "blink_back", "auto_join")
    old_micro += ("kite", "air_focus", "armed_first", "unseen_fire", "march", "support_safety")
    old_micro += ("scout_run",)
    assert old_micro == BEHAVIOR_IDS
    old_macro = ("idle_worker", "auto_repair", "auto_supply", "auto_worker", "auto_gas")
    old_macro += ("auto_cancel", "auto_deploy", "auto_step")
    assert old_macro == MACRO_IDS
    assert list(COACH_SWITCHES.items()) == [
        ("plan", ("plan",)),
        ("scout", ("scout",)),
        ("build_afford", ("build_afford",)),
        ("production_more", ("idle_production", "more")),
        ("gas_more", ("gas_more",)),
        ("build_skip", ("build_skip",)),
        ("upgrade_next", ("upgrade_next",)),
    ]


def test_the_first_word_is_shown_and_the_shared_ones_come_first() -> None:
    words = {"scv": "auto_worker", "drone": "auto_worker", "inject": "auto_inject"}
    assert first_words(words) == {"auto_worker": "scv", "auto_inject": "inject"}
    built = ["auto_inject", "auto_supply", "auto_queens", "idle_worker"]
    assert shared_first(built, MACRO_IDS) == [
        "idle_worker",
        "auto_supply",
        "auto_inject",
        "auto_queens",
    ]


# ------------------------------------------------------------------ wire(services)


def built(race: str) -> Game:
    return Game(config({"game": {"race": race}}))


def test_the_game_data_is_read_when_called_from_the_pipeline() -> None:
    """The bot gives the game data after the behaviors are built (on_start): what they were
    wired with reads the pipeline's facts then."""
    game = built("protoss")
    join, feedback = game.copilot.behaviors["auto_join"], game.copilot.behaviors["auto_feedback"]
    assert isinstance(join, AutoJoin) and isinstance(feedback, AutoFeedback)
    assert join.value_of is not None and join.value_of("STALKER") is None
    game.copilot.set_facts(GameFacts(values={"STALKER": 175.0}, costs={"PYLON": (100, 0)}))
    assert join.value_of("STALKER") == 175.0 and feedback.value_of("STALKER") == 175.0
    assert game.copilot.coach.facts is game.copilot.facts  # the coach has the same
    assert game.copilot.coach.strength.value_of is not None
    assert game.copilot.coach.strength.value_of("STALKER") == 175.0


@pytest.mark.parametrize("race", ["terran", "protoss", "zerg"])
def test_every_race_is_wired_as_before(race: str) -> None:
    game = built(race)
    b = game.copilot.behaviors
    join, march, deploy, safety = b["auto_join"], b["march"], b["auto_deploy"], b["support_safety"]
    assert isinstance(join, AutoJoin) and isinstance(march, Marcher)
    assert isinstance(deploy, AutoDeploy) and isinstance(safety, SupportSafety)
    assert march.deploy_holds == deploy.holding and deploy.unsafe == safety.exposed
    supply, worker, gas = b["auto_supply"], b["auto_worker"], b["auto_gas"]
    assert isinstance(supply, AutoSupply) and isinstance(worker, AutoWorker)
    assert isinstance(gas, AutoGas)
    coach = game.copilot.coach
    assert supply.production == coach.production_rate and supply.burst == coach.idle_burst
    # an abandoned depot is finished where the copilot's Danger finds it safe (deviation 299),
    # and auto_step's own half-built buildings too (deviation 303)
    assert supply.danger is not None and supply.danger() is game.copilot.danger
    step = b["auto_step"]
    assert isinstance(step, AutoStep)
    assert step.danger is not None and step.danger() is game.copilot.danger
    assert coach.supply_ahead == supply.ahead and coach.supply_opening == supply.opening
    assert gas.demand == coach.gas_soon and gas.watch == coach.gas_wait
    assert worker.build_step == game.copilot._build_step
    assert worker.assist_mode == game.copilot.switches.mode
    item = game.copilot.race.supply_item if game.copilot.race is not None else ""
    game.copilot.set_facts(GameFacts(times={item: 18.0, "NEXUS": 71.0}))
    assert supply.build_time is not None and supply.build_time() == 18.0
    assert worker.build_time is not None and worker.build_time("NEXUS") == 71.0
    repair = b.get("auto_repair")
    assert (race == "terran") == isinstance(repair, AutoRepair)
    if isinstance(repair, AutoRepair):
        game.copilot.set_facts(GameFacts(costs={"SIEGETANK": (150, 125)}))
        assert repair.costs is not None and repair.costs("SIEGETANK") == (150, 125)
    stim, shade = b.get("auto_stim"), b.get("auto_shade")
    if isinstance(stim, AutoStim):
        assert stim.fight_odds == join.weigh
    if isinstance(shade, AutoShade):
        assert shade.auto_join is join


def test_a_behavior_wired_with_nothing_offered_is_as_if_never_wired() -> None:
    game = built("terran")
    worker = game.copilot.behaviors["auto_worker"]
    assert isinstance(worker, AutoWorker)
    worker.wire(Services())
    assert worker.build_step is None and worker.assist_mode is None and worker.build_time is None


def test_no_attribute_is_found_by_name_in_the_pipeline() -> None:
    text = (ROOT / "copilot" / "pipeline.py").read_text(encoding="utf-8")
    assert not re.findall(r"\b(hasattr|getattr)\(", text)
    assert "type: ignore" not in text


# ------------------------------------------------------------------ the hooks


def ids(pairs: Any) -> list[str]:
    return [i for i, _ in pairs]


def test_the_hooks_are_collected_once_in_the_behaviors_order() -> None:
    game = built("zerg")
    behaviors = game.copilot.behaviors
    hooks = game.copilot.hooks
    order = list(behaviors)
    for name, found in (
        ("note_human_command", ids(hooks.human_command)),
        ("note_human_toggles", ids(hooks.human_toggles)),
        ("notice", ids(hooks.notice)),
        ("report", ids(hooks.report)),
    ):
        assert found == [i for i in order if hasattr(behaviors[i], name)], name
    for name, by_id in (
        ("note_refused_target", hooks.refused_target),
        ("note_rejected", hooks.rejected),
        ("remind", hooks.remind),
        ("screen", hooks.screen),
    ):
        assert list(by_id) == [i for i in order if hasattr(behaviors[i], name)], name
    assert hooks.money_short is behaviors["auto_supply"]
    assert hooks.placement is None  # Zerg's overlords pick no spots
    assert "auto_creep" in ids(hooks.human_command) and "kite" in hooks.refused_target


def test_screen_is_read_when_shown() -> None:
    game = built("terran")
    gas = game.copilot.behaviors["auto_gas"]
    assert isinstance(gas, AutoGas)
    hooks = game.copilot.hooks
    assert hooks.screen_of("auto_gas") is None
    gas.screen = "Gas 3 3"
    assert hooks.screen_of("auto_gas") == "Gas 3 3"
    assert hooks.screen_of("effect_dodge") is None  # no screen at all
    assert Hooks().screen_of("auto_gas") is None


def test_protoss_has_the_placement_summary() -> None:
    hooks = built("protoss").copilot.hooks
    assert hooks.placement is not None and hooks.money_short is hooks.placement
