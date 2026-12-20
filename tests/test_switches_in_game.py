"""The new behaviors switchable everywhere (2026-11-26, the main session for Steven's test;
deviation 190): each in the assists (the start window, --assist) with its races, its
Chinese name and its values; the coach's rules (the plan, the scout, "钱够了", the two hints)
switched on their own, before the game and in it (!plan off...); !status says what is not on and
puts every switch in the game chat; !help puts every command there. No SC2."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, NamedTuple

import pytest
from fakes import PLAN_POINTS as POINTS
from fakes import Game, building, coach_for, coach_snap, config, nexus, unit, worker
from fakes_bot import FakeClient

from copilot.assists import GENERAL, MACRO, MICRO, catalog
from copilot.coach.build_tracker import BuildOrder, load_build
from copilot.coach.facts import GameFacts
from copilot.coach.messages import load_messages
from copilot.config import RACE_NAMES, load_config
from copilot.control.chat import (
    BEHAVIOR_WORDS,
    COACH_WORDS,
    MACRO_WORDS,
    MARK_WORDS,
    ControlAction,
    parse_chat,
)
from copilot.control.switches import (
    COACH_SWITCHES,
    coach_rule_applies,
    coach_rule_on,
    with_coach_rule,
)
from copilot.overlay.draw import SHORT_NAMES, status_line
from copilot.overlay.draw import draw as draw_overlay
from copilot.races import get_race

CFG = config()
CATALOG = catalog(CFG)
MSG = load_messages()
EVERY = RACE_NAMES
# the behaviors of the last two days, as the main session listed them: (kind, races)
NEW = {
    "auto_cancel": (MACRO, EVERY),
    "auto_mule": (MACRO, ("terran",)),
    "auto_scan": (MACRO, ("terran",)),
    "auto_stim": (MACRO, ("terran",)),
    "auto_yamato": (MACRO, ("terran",)),
    "auto_deploy": (MACRO, EVERY),
    "march": (MICRO, EVERY),
    "support_safety": (MICRO, EVERY),
    "auto_transfuse": (MACRO, ("zerg",)),
    "auto_bile": (MACRO, ("zerg",)),
    "auto_shield": (MACRO, ("protoss",)),
    "auto_feedback": (MACRO, ("protoss",)),
    "auto_beam": (MACRO, ("protoss",)),
    "auto_shade": (MACRO, ("protoss",)),
    "auto_prismatic": (MACRO, ("protoss",)),
    "baneling_split": (MICRO, EVERY),
    "plan": (GENERAL, EVERY),
    "scout": (GENERAL, EVERY),
    "build_afford": (GENERAL, EVERY),
    "production_more": (GENERAL, ("terran", "protoss")),  # Zerg's form: larva_short
    "gas_more": (GENERAL, EVERY),
    "build_skip": (GENERAL, EVERY),  # !skip, !upgrade: 2026-11-30
    "upgrade_next": (GENERAL, EVERY),
}


def each_race(check: Callable[[str], None]) -> None:
    """`check` for every race; a failure names every race that failed, not only the first."""
    failed: dict[str, str] = {}
    for race in EVERY:
        try:
            check(race)
        except Exception as e:  # reported below, with the race
            failed[race] = f"{type(e).__name__}: {e}"
    assert not failed, "\n\n".join(f"{race}: {why}" for race, why in failed.items())


# ---------------------------------------------------------------- the assists


def test_each_new_behavior_is_an_assist() -> None:
    """In the window for its races only, with a Chinese name and its chat word: every behavior
    that is not is named, with what is wrong."""
    by_id = CATALOG.by_id()
    window = {race: {x.id for x in CATALOG.for_race(race)} for race in EVERY}
    wrong: list[str] = []
    for assist_id, (kind, races) in sorted(NEW.items()):
        a = by_id.get(assist_id)
        if a is None:
            wrong.append(f"{assist_id}: not an assist")
            continue
        checks = {
            "kind, races": (a.kind, a.races) == (kind, races),
            "values": a.values == (("off", "remind", "auto") if kind == MACRO else ("off", "on")),
            "window": {r for r in EVERY if assist_id in window[r]} == set(races),
            "Chinese name": all(not a.name(r).isascii() for r in races),  # 自动兴奋剂, 作战计划
            "default": all(a.default(r) in ("on", "auto") for r in races),
            "chat word": bool(a.word) and a.chat().startswith(f"!{a.word} "),
        }
        wrong += [f"{assist_id}: {what}" for what, ok in checks.items() if not ok]
    assert wrong == []


def test_the_coach_rules_are_set_before_the_game() -> None:
    """--assist plan=off (or its chat word: afford=off, more=off) starts the rule off."""
    values = CATALOG.resolve({"plan": "off", "afford": "off", "more": "off", "gasmore": "off"})
    assert values == {
        "plan": "off",
        "build_afford": "off",
        "production_more": "off",
        "gas_more": "off",
    }
    cfg = CATALOG.apply(CFG, values)
    assert not cfg.coach.plan.enabled and not cfg.coach.build_afford.enabled
    assert not cfg.coach.idle_production.more.enabled and not cfg.coach.gas_more.enabled
    assert cfg.coach.scout.enabled and cfg.coach.idle_production.enabled  # the others stay
    game = Game(CATALOG.apply(CFG, CATALOG.resolve({"scout": "off"})))
    assert game.copilot.coach.scout is None  # the coach makes no scout
    assert CATALOG.changed({"production_more": "off"}, "zerg") == {}  # not a Zerg game's


def test_a_rule_switched_copies_the_coach_config() -> None:
    cfg = load_config().coach
    for rule in COACH_SWITCHES:
        off = with_coach_rule(cfg, rule, False)
        assert coach_rule_on(cfg, rule) and not coach_rule_on(off, rule)
        assert [r for r in COACH_SWITCHES if not coach_rule_on(off, r)] == [rule]
    more = with_coach_rule(cfg, "production_more", False)
    assert (
        more.idle_production.enabled and more.idle_production.idle_s == cfg.idle_production.idle_s
    )
    assert coach_rule_applies("production_more", {"BARRACKS": ["MARINE"]})
    assert not coach_rule_applies("production_more", {"LARVA": ["ZERGLING"]})
    assert coach_rule_applies("gas_more", {"LARVA": ["ZERGLING"]})


# ---------------------------------------------------------------- chat


def test_parse_the_new_commands() -> None:
    commands = {
        "!plan off": ControlAction("coach_rule", target="plan", on=False),
        "!scout on": ControlAction("coach_rule", target="scout", on=True),
        "!afford off": ControlAction("coach_rule", target="build_afford", on=False),
        "!more off": ControlAction("coach_rule", target="production_more", on=False),
        "!gasmore on": ControlAction("coach_rule", target="gas_more", on=True),
        "!skip off": ControlAction("coach_rule", target="build_skip", on=False),
        "!upgrade on": ControlAction("coach_rule", target="upgrade_next", on=True),
        "!help": ControlAction("help"),
        "!plan remind": ControlAction("unknown", text="!plan remind"),
    }
    parsed = {message: parse_chat(message) for message in commands}
    assert {m: p for m, p in parsed.items() if p != commands[m]} == {}


def test_every_chat_word_is_one_commands() -> None:
    """No word switches two things: the shared ones, each race's, the coach's, the others."""
    fixed = {"on", "off", "status", "help", "voice", "coach", "group", "build", "army"}
    fixed |= set(MARK_WORDS)
    shared = [*BEHAVIOR_WORDS, *MACRO_WORDS, *COACH_WORDS]
    assert len(shared) == len(set(shared)) and not set(shared) & fixed
    for race in EVERY:
        own = set(get_race(race).chat_words) - set(MACRO_WORDS)
        assert not own & (set(BEHAVIOR_WORDS) | set(COACH_WORDS) | fixed), race


def said(game: Game) -> list[str]:
    return [text for text, _ in game.speaker.lines]


def coach_rules_switch_in_game(race: str) -> None:
    game = Game(config({"game": {"race": race}}))
    coach = game.copilot.coach
    game.chat = ["!plan off", "!afford off", "!gasmore off"]
    game.tick()
    assert not coach.cfg.plan.enabled and not coach.cfg.build_afford.enabled
    assert not coach.cfg.gas_more.enabled and coach.cfg.scout.enabled
    assert said(game)[-3:] == [MSG.switched(r, False) for r in ("plan", "build_afford", "gas_more")]
    assert said(game)[-3] == "作战计划关"
    game.chat = ["!plan on"]
    game.tick()
    assert coach.cfg.plan.enabled and said(game)[-1] == "作战计划开"
    rule = game.telemetry.of("control")[-1]
    assert (rule["action"], rule["target"], rule["on"]) == ("coach_rule", "plan", True)
    skip_and_upgrade_switch_in_game(race)


def test_a_coach_rule_is_switched_in_game() -> None:
    each_race(coach_rules_switch_in_game)


def test_the_scout_goes_with_its_switch() -> None:
    game = Game()
    coach = game.copilot.coach
    assert coach.scout is not None
    game.chat = ["!scout off"]
    game.tick()
    assert coach.scout is None and not coach.cfg.scout.enabled
    game.chat = ["!scout on"]
    game.tick()
    assert coach.scout is not None and coach.scout.points is coach.map_points
    kept = coach.scout
    game.chat = ["!scout on"]  # already on: the same scout, what it saw kept
    game.tick()
    assert coach.scout is kept


def test_a_rule_the_race_does_not_have() -> None:
    game = Game(config({"game": {"race": "zerg"}}))
    game.chat = ["!more off"]
    game.tick()
    assert said(game)[-1] == MSG.reminder("not_for_race").format(name="再造生产建筑")
    assert game.copilot.coach.cfg.idle_production.more.enabled  # unchanged
    assert "production_more" not in {s.id for s in game.copilot.switch_list()}


# ---------------------------------------------------------------- !status and !help


@pytest.mark.parametrize("race", EVERY)
def test_status_says_what_is_not_on_and_lists_all_in_the_chat(race: str) -> None:
    game = Game(config({"game": {"race": race}}))
    game.tick()
    game.copilot.drain_chat()
    game.chat = ["!status"]
    game.tick()
    assert said(game)[-1] == "陪练开：自动补步骤关；其余都开着"  # auto_step is off by default
    chat = game.copilot.drain_chat()
    assert chat[0] == said(game)[-1] and chat.count(chat[0]) == 1  # said, not chatted twice
    switches, msg = game.copilot.switch_list(), game.copilot.messages  # the race's names
    for s in switches:  # every switch of the game, with its state, in the chat
        assert any(
            f"{msg.name(s.id)}{ {'on': '开', 'off': '关'}.get(s.value, '自动') }" in line
            for line in chat
        )
    ids = {s.id for s in switches}
    assert {i for i, (_, races) in NEW.items() if race in races} <= ids
    game.chat = ["!split off", "!gas remind", "!plan off"]
    game.tick()
    game.chat = ["!status"]
    game.tick()
    assert said(game)[-1] == "陪练开：拉散关，自动采气提醒，自动补步骤关，作战计划关；其余都开着"
    chat = game.copilot.drain_chat()
    assert any("拉散关" in line for line in chat) and any("作战计划关" in line for line in chat)
    assert not any(line.lstrip().startswith("!") for line in chat)  # never read back as commands


@pytest.mark.parametrize("race", EVERY)
def test_help_puts_every_command_in_the_chat(race: str) -> None:
    game = Game(config({"game": {"race": race}}))
    game.tick()
    game.copilot.drain_chat()
    game.chat = ["!help"]
    game.tick()
    assert said(game)[-1] == MSG.reminder("help_sent")
    chat = game.copilot.drain_chat()
    text = "\n".join(chat)
    for s in game.copilot.switch_list():  # the race's names: Zerg's 自动补领主
        assert f"!{s.word} {game.copilot.messages.name(s.id)}" in text, s.id
    mine = {a.id: a for a in CATALOG.for_race(race)}
    for assist_id, (_, races) in NEW.items():  # the window's word is the one listed
        if race in races:
            assert f"!{mine[assist_id].word} " in text
    for typed in ("!on / !off", "!voice on|off", "!status", "!help", "!build", "!army", "!bug"):
        assert typed in text
    assert "微操 off|on" not in text and "微操 on|off：" in text
    assert "运营和技能 off|remind|auto：" in text
    assert not any(line.lstrip().startswith("!") for line in chat)
    assert all(len(line) <= 80 for line in chat), max(chat, key=len)
    assert all(parse_chat(line) is None for line in chat)


@pytest.mark.parametrize("language", ["zh", "en"])
def test_status_and_group_on_say_the_groups(language: str) -> None:
    """auto_group's groups as chosen before the game (2026-11-29: the start window's numbers):
    after its state in the !status chat and after `!group on`; not when it is off."""
    groups = {"group": 3, "exclude_group": 0}
    game = Game(config({"game": {"language": language}, "auto_group": groups}))
    game.tick()
    game.copilot.drain_chat()
    game.chat = ["!status"]
    game.tick()
    on = {"zh": "自动编队开（3队，不动0队）", "en": "Auto grouping on (group 3, not 0)"}[language]
    assert any(on in line for line in game.copilot.drain_chat())
    game.chat = ["!group off"]
    game.tick()
    off = {"zh": "自动编队关", "en": "Auto grouping off"}[language]
    assert said(game)[-1] == off
    game.chat = ["!status"]
    game.tick()
    chat = game.copilot.drain_chat()
    assert any(line.endswith(off) or f"{off}," in line or f"{off}，" in line for line in chat)
    assert not any("3" in line and off in line for line in chat)
    game.chat = ["!group on"]
    game.tick()
    assert said(game)[-1] == on


def test_the_groups_in_words() -> None:
    from copilot.control.listing import group_detail

    en = load_messages(language="en")
    assert group_detail(MSG, 2, 1) == "（2队，不动1队）"
    assert group_detail(MSG, 2, None) == "（2队）"  # exclude_group none
    assert group_detail(MSG, 2, 1, 4) == "（2队，不动1队，造兵建筑4队）"  # buildings on
    assert group_detail(en, 5, None, 0) == " (group 5, buildings 0)"


# ---------------------------------------------------------------- the overlay


def test_the_status_line_shows_the_coach_rules_that_are_off() -> None:
    line = status_line(True, {}, set(), 0, coach_off=["plan", "production_more"])
    assert line.endswith("| leased 0 | plan:off more:off") and line.isascii()
    assert status_line(True, {}, set(), 0, coach=False, coach_off=["plan"]).endswith("coach:off")


def test_short_names_are_the_chat_words() -> None:
    """Every assist with a switch on the status line: its chat word, ASCII."""
    for a in CATALOG.assists:
        if a.kind != GENERAL or a.id in COACH_SWITCHES:
            assert SHORT_NAMES.get(a.id) == a.word, a.id


def test_the_plan_is_off_the_screen_when_switched_off() -> None:
    from copilot.coach.library import choose_build

    build = choose_build("chargearchon", "protoss", "zerg", {})
    assert build is not None and build.plan
    game = Game(config({"game": {"race": "protoss"}, "coach": {"build": build.path}}))
    game.copilot.coach.set_map(POINTS)
    game.add(nexus(), unit(11, "ORACLE", pos=(30.0, 30.0), is_flying=True))
    game.chat = ["!plan off"]
    for _ in range(3):
        snap, _ = game.tick()
        game.chat = []
    plan = game.copilot.coach.plan
    assert plan is not None and plan.screen and plan.markers  # it still runs (advice only)
    assert not any("骚扰对面矿区" in t for t in said(game))  # its line is not said
    client: Any = FakeClient()
    draw_overlay(client, snap, game.copilot, load_config().overlay)
    texts = [args[0] for args, _ in client.of("debug_text_screen")]
    assert not any(t.startswith("PLAN:") for t in texts)
    assert not client.of("debug_text_world")  # no squad targets either
    assert any(t.endswith("| plan:off") for t in texts)
    game.chat = ["!plan on"]
    snap, _ = game.tick()
    client = FakeClient()
    draw_overlay(client, snap, game.copilot, load_config().overlay)
    assert any(args[0].startswith("PLAN:") for args, _ in client.of("debug_text_screen"))


# ---------------------------------------------------------------- !skip and !upgrade (2026-11-30)


def skip_and_upgrade_switch_in_game(race: str) -> None:
    """The two rules added on 2026-11-30 (getting ready to open-source), every race: the chat
    word switches the config, the voice says it, !status and the status line show it off.
    A game of its own: the rules switched off above would be on the status line too."""
    game = Game(config({"game": {"race": race}}))
    coach = game.copilot.coach
    game.chat = ["!skip off", "!upgrade off"]
    game.tick()
    assert not coach.cfg.build_skip.enabled and not coach.cfg.upgrade_next.enabled
    assert said(game)[-2:] == ["跳过落后的步骤关", "升级提醒关"]
    assert said(game)[-2:] == [MSG.switched(r, False) for r in ("build_skip", "upgrade_next")]
    values = {s.id: s.value for s in game.copilot.switch_list()}
    assert (values["build_skip"], values["upgrade_next"]) == ("off", "off")
    game.chat = ["!status"]
    snap, _ = game.tick()
    assert "跳过落后的步骤关" in said(game)[-1] and "升级提醒关" in said(game)[-1]
    client: Any = FakeClient()
    draw_overlay(client, snap, game.copilot, load_config().overlay)
    texts = [args[0] for args, _ in client.of("debug_text_screen")]
    assert any(t.endswith("| skip:off upgrade:off") and t.isascii() for t in texts), texts
    game.chat = ["!skip on", "!upgrade on"]
    game.tick()
    assert coach.cfg.build_skip.enabled and coach.cfg.upgrade_next.enabled
    assert said(game)[-2:] == ["跳过落后的步骤开", "升级提醒开"]


def test_skip_and_upgrade_have_english_names() -> None:
    en = load_messages(language="en")
    assert [en.name(r) for r in ("build_skip", "upgrade_next")] == [
        "Skip steps left behind",
        "Upgrade reminders",
    ]


class Kit(NamedTuple):
    """A race's units for the two rules (as tests/test_coach_spend.py has them)."""

    hall: str
    worker: str
    supply: str
    prod: str  # a production building (Zerg: the pool)
    other: str  # another building with no prerequisite but the hall
    lab: str  # where the first upgrade chain is researched
    l1: str
    l2: str
    l2_needs: str  # what level 2 needs first
    army: str  # a unit the chain helps


KITS = {
    "terran": Kit(
        *("COMMANDCENTER", "SCV", "SUPPLYDEPOT", "BARRACKS", "ENGINEERINGBAY", "ENGINEERINGBAY"),
        *("TERRANINFANTRYWEAPONSLEVEL1", "TERRANINFANTRYWEAPONSLEVEL2", "ARMORY", "MARINE"),
    ),
    "protoss": Kit(
        *("NEXUS", "PROBE", "PYLON", "GATEWAY", "FORGE", "FORGE"),
        *("PROTOSSGROUNDWEAPONSLEVEL1", "PROTOSSGROUNDWEAPONSLEVEL2", "TWILIGHTCOUNCIL", "ZEALOT"),
    ),
    "zerg": Kit(
        *("HATCHERY", "DRONE", "OVERLORD", "SPAWNINGPOOL", "EVOLUTIONCHAMBER", "EVOLUTIONCHAMBER"),
        *("ZERGMISSILEWEAPONSLEVEL1", "ZERGMISSILEWEAPONSLEVEL2", "LAIR", "ROACH"),
    ),
}


def kit_build(
    tmp_path: Path, race: str, steps: list[str], army: str | None = None, supply: int = 12
) -> BuildOrder:
    lines = [f"name: test\nrace: {race}\nsteps:"]
    lines += [f"  - {{ supply: {supply}, item: {it}, say: s{i} }}" for i, it in enumerate(steps)]
    if army:
        lines += ["army:", f"  {army}: 1"]
    path = tmp_path / "switch_build.yaml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return load_build(path)


def kit_said(
    coach: Any, own: Any, start: float, end: float, rule: str, **money: Any
) -> list[float]:
    """When `rule` spoke, every 0.5 s from `start` to `end`; `own`: a function of the time."""
    upgrades = money.pop("upgrades", ())
    out, t = [], start
    while t < end:
        snap = replace(coach_snap(own(t), t, upgrades=upgrades), **money)
        out += [t for r in coach.step(snap, "auto", "auto") if r.rule == rule]
        t += 0.5
    return out


def test_skip_off_in_game_keeps_the_step_until_on_again(tmp_path: Path) -> None:
    """!skip off: a step left behind stays the next one (the build waits for it, "BEHIND"),
    though you expanded past it; on again, it is skipped as before ("先跳过...")."""
    each_race(lambda race: skip_off_keeps_the_step(race, tmp_path))


def skip_off_keeps_the_step(race: str, tmp_path: Path) -> None:
    k = KITS[race]
    build = kit_build(tmp_path, race, [k.prod, k.hall, k.other])
    facts = GameFacts(costs={k.prod: (150, 0), k.other: (125, 0)})
    coach = coach_for(race, build, facts=facts)

    def own(t: float) -> list[Any]:  # the expansion done at 5 s: you moved on
        mine = [building(1, k.hall), worker(2, k.worker), building(3, k.supply)]
        return mine + ([building(9, k.hall)] if t >= 5.0 else [])

    coach.set_rule("build_skip", False)
    assert kit_said(coach, own, 0.0, 120.0, "build_skip", minerals=400) == []
    assert coach.tracker is not None and not coach.tracker.skipped
    assert coach.next_line is not None and coach.next_line.endswith("BEHIND")
    coach.set_rule("build_skip", True)
    assert len(kit_said(coach, own, 120.0, 122.0, "build_skip", minerals=400)) == 1
    assert 0 in coach.tracker.skipped


def test_upgrade_off_in_game_says_no_level_until_on_again(tmp_path: Path) -> None:
    """!upgrade off: an idle upgrade building is not told its next level; on again, it is."""
    each_race(lambda race: upgrade_off_says_no_level(race, tmp_path))


def upgrade_off_says_no_level(race: str, tmp_path: Path) -> None:
    k = KITS[race]
    build = kit_build(tmp_path, race, [k.other], army=k.army, supply=200)  # never due
    coach = coach_for(race, build, facts=GameFacts(costs={k.l1: (100, 100), k.l2: (150, 150)}))
    mine = [building(1, k.hall), worker(2, k.worker), building(3, k.supply)]
    mine += [building(12, k.lab), building(13, k.l2_needs)]
    money: dict[str, Any] = {"minerals": 500, "vespene": 500, "upgrades": (k.l1,)}
    coach.set_rule("upgrade_next", False)
    assert kit_said(coach, lambda t: mine, 0.0, 30.0, "upgrade_next", **money) == []
    coach.set_rule("upgrade_next", True)
    assert len(kit_said(coach, lambda t: mine, 30.0, 32.0, "upgrade_next", **money)) == 1
