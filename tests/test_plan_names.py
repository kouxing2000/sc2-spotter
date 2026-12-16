"""The names a build's plan says for its units and upgrades (copilot/coach/rules.py plan_names;
2026-12-04): the language's unit_names / upgrade_names, not the say of the item's first build
step. phoenix.yaml's first phoenix step said "凤凰, 之后星门一直出凤凰" and the plan said "一个
凤凰, 之后星门一直出凤凰骚扰对面矿区". A step's say is the fallback for an item the files do not
name; every unit and upgrade the shipped builds' plans and armies name has words in both
languages. No SC2."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from fakes import config, write_yaml

from copilot.coach.build_tracker import BuildOrder, load_build
from copilot.coach.facts import GameFacts
from copilot.coach.library import load_library
from copilot.coach.messages import load_messages
from copilot.coach.rules import Coach, plan_names
from copilot.config import LANGUAGES
from copilot.races import get_race

STEPS = [
    {"supply": 14, "item": "PYLON", "say": "水晶塔"},
    {
        "supply": 38,
        "item": "PHOENIX",
        "say": "凤凰，之后星门一直出凤凰",
        "say_en": "Phoenix, then keep the Stargate making them",
        "label": "Phoenix",
    },
    {"supply": 40, "item": "BLINKTECH", "say": "研究闪烁", "label": "Blink"},
]
PLAN = [
    {
        "posture": "defend",
        "label": "Hold",
        "say": "先守",
        "squads": [{"name": "main", "units": "rest", "target": "our_natural"}],
    },
    {
        "posture": "harass",
        "when": {"PHOENIX": 1, "BLINKTECH": "done"},
        "label": "Phoenix",
        "say": "凤凰好了",
        "say_en": "The Phoenix is out",
        "squads": [{"name": "phoenix", "units": {"PHOENIX": 1}, "target": "enemy_mineral_line"}],
    },
]


def phoenix_build(tmp_path: Path) -> BuildOrder:
    data = {"name": "p", "race": "protoss", "steps": STEPS, "plan": PLAN}
    return load_build(write_yaml(tmp_path, data, name="p.yaml"))


def protoss_coach(build: BuildOrder, language: str) -> Coach:
    cfg = config({"game": {"race": "protoss", "language": language}})
    messages = load_messages(race="protoss", language=language)
    return Coach(cfg.coach, messages, get_race("protoss"), cfg.race, GameFacts(), build)


@pytest.mark.parametrize(
    ("language", "sentence", "blink"),
    [
        ("zh", "凤凰好了：一个凤凰骚扰对面矿区", "闪烁"),
        ("en", "The Phoenix is out: one Phoenix, harass their mineral line", "Blink"),
    ],
    ids=["zh", "en"],
)
def test_a_steps_extra_words_do_not_leak_into_the_plan(
    tmp_path: Path, language: str, sentence: str, blink: str
) -> None:
    """The first PHOENIX step says more than the unit; the plan names it from unit_names. The
    countdown's "等闪烁" is the upgrade's name, not the step's "研究闪烁"."""
    build = phoenix_build(tmp_path).localized(language)
    plan = protoss_coach(build, language).plan
    assert plan is not None
    assert plan.phase_words(build.plan[1]) == sentence
    assert plan.name_of("BLINKTECH") == blink


def test_an_item_the_files_do_not_name_says_its_steps_words_then_itself(tmp_path: Path) -> None:
    build = phoenix_build(tmp_path)
    messages = load_messages(race="protoss")
    unnamed = replace(
        messages,
        unit_names={k: v for k, v in messages.unit_names.items() if k != "PHOENIX"},
        upgrade_names={},
    )
    name_of = plan_names(unnamed, build)
    assert name_of("PHOENIX") == "凤凰，之后星门一直出凤凰"  # the first PHOENIX step's
    assert name_of("BLINKTECH") == "研究闪烁"
    assert name_of("CARRIER") == "航母"  # named: no step needed
    assert name_of("VOIDRAY") == "虚空辉光舰"
    no_name = replace(unnamed, unit_names={})
    assert plan_names(no_name, build)("CARRIER") == "CARRIER"  # neither: the item
    assert messages.known_name("CARRIER") == "航母" and no_name.known_name("CARRIER") is None


def plan_and_army_items(build: BuildOrder) -> set[str]:
    """The units and upgrades the coach names through unit_names: the plan's (its `when` and
    squads) and the army mixes' (idle_production says which unit to make)."""
    items = {u for u, _ in build.army} | {u for _, mix in build.armies for u, _ in mix}
    for phase in build.plan:
        items |= {n.item for n in phase.when if n.kind in ("unit", "upgrade")}
        items |= {u for squad in phase.squads for u, _ in squad.units}
    return items


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_unit_a_builds_plan_or_army_names_has_words(language: str) -> None:
    """A build author needs no step whose say is just the unit's name: the plan's names come
    from config/races/<race>.<language>.yaml (or config/messages.<language>.yaml)."""
    missing = []
    builds = load_library().builds
    words = {race: load_messages(race=race, language=language) for race in {b.race for b in builds}}
    for build in builds:
        messages = words[build.race]
        for item in sorted(plan_and_army_items(build)):
            if not messages.known_name(item):
                missing.append(f"{build.key}: {item}")
    assert not missing, f"no {language} words in config/races or config/messages: {missing}"
