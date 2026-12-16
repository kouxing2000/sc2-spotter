"""copilot/assists.py: the assists read from the code and config (every built behavior has its
switch), `--assist` parsed and checked, the config changes it makes reaching a game's copilot
(each race, and random), and `copilot play --assist`. No SC2."""

from __future__ import annotations

from typing import Any

import pytest
from fakes import FakeSink, config

from copilot import main as cli
from copilot import runner
from copilot.assists import (
    CHOICE,
    GENERAL,
    MACRO,
    MICRO,
    MODED_GENERAL_IDS,
    NONE,
    NUMBER,
    OFF,
    ON,
    argv,
    catalog,
    describe,
    parse,
)
from copilot.config import RACE_NAMES, RANDOM, with_overrides
from copilot.control.chat import BEHAVIOR_WORDS, COACH_WORDS, MACRO_WORDS
from copilot.control.switches import BEHAVIOR_IDS, COACH_SWITCHES, MACRO_IDS
from copilot.micro.base import ModedBehavior
from copilot.micro.registry import build_behaviors
from copilot.pipeline import Copilot
from copilot.races import assigned, get_race

CFG = config()
CATALOG = catalog(CFG)


def built(cfg: Any, race: str) -> dict[str, Any]:
    """The behaviors a game as `race` builds with `cfg` (as the pipeline does)."""
    race_cfg = with_overrides(cfg, {"game": {"race": race}}).for_race()
    return build_behaviors(race_cfg, get_race(race))


# ---------------------------------------------------------------- read from the code


def test_every_built_behavior_has_its_switch() -> None:
    """The window shows what each race's game builds, nothing missing and nothing extra: a new
    behavior (Phase 1's kite, Zerg's next one) appears once it has its config. When this fails,
    the new behavior's on/off or mode is not where copilot/assists.py looks (its docstring)."""
    for race in RACE_NAMES:
        mine = {
            a.id
            for a in CATALOG.for_race(race)
            if a.kind not in (GENERAL, NUMBER, CHOICE) and a.id not in MODED_GENERAL_IDS
        }
        assert mine == set(built(CFG, race)), race
    # off / remind / auto, but no behavior: the Computer's reinforcements (deviation 264)
    assert set(MODED_GENERAL_IDS) == {"reinforce"}
    assert all(CATALOG.by_id()[i].kind == MACRO for i in MODED_GENERAL_IDS)
    general = {a.id for a in CATALOG.assists if a.kind == GENERAL}
    # with the coach's rules (190), and the buildings into group 4 (2026-11-29)
    assert general == {"coach", "auto_group", "auto_group_buildings", *COACH_SWITCHES}
    assert {a.id for a in CATALOG.for_race(RANDOM)} == {a.id for a in CATALOG.assists}


def test_kinds_values_order_and_words() -> None:
    by_id = CATALOG.by_id()
    for behavior_id in BEHAVIOR_IDS:
        assert by_id[behavior_id].kind == MICRO and by_id[behavior_id].values == (OFF, ON)
    for behavior_id in ("idle_worker", "auto_supply", "auto_worker", "auto_gas", "auto_repair"):
        assert by_id[behavior_id].kind == MACRO
        assert by_id[behavior_id].values == ("off", "remind", "auto")
    ids = [a.id for a in CATALOG.assists]
    assert ids[: len(BEHAVIOR_IDS)] == list(BEHAVIOR_IDS)  # the usual order (!status)
    general = ["coach", *COACH_SWITCHES, "auto_group", "auto_group_buildings"]
    assert ids[-len(general) - 8 : -8] == general
    # the Computer's reinforcements and how much, in the coach's block (2026-12-14), and what
    # goes to the chat (deviation 346)
    assert ids[-8:-5] == ["reinforce", "reinforce_percent", "chat"]
    assert by_id["reinforce"].values == ("off", "remind", "auto")
    assert ids[-5:-2] == ["army_group", "exclude_group", "buildings_group"]  # then the numbers
    assert ids[-2:] == ["scout_after", "scout_key"]  # the choices last (2026-12-07)
    # no chat word: set at the start only (raw_affects_selection)
    assert by_id["auto_group_buildings"].word is None and by_id["auto_group_buildings"].chat() == ""
    words = {
        **BEHAVIOR_WORDS,
        **MACRO_WORDS,
        **COACH_WORDS,
        "coach": "coach",
        "group": "auto_group",
        "reinforce": "reinforce",
    }
    for word, assist_id in words.items():  # the chat word shown beside each one
        assert by_id[assist_id].word == word and by_id[assist_id].chat().startswith(f"!{word} ")
    assert by_id["auto_chrono"].word == "chrono" and by_id["auto_inject"].word == "inject"


def test_shared_and_each_races_own() -> None:
    shared = {a.id for a in CATALOG.shared()}
    assert set(BEHAVIOR_IDS) | {"idle_worker", "auto_supply", "auto_worker", "auto_gas"} <= shared
    assert {"coach", "auto_group"} <= shared
    assert "auto_repair" in {a.id for a in CATALOG.own("terran")}  # only Terran builds it
    assert not {"auto_repair"} & {a.id for a in [*CATALOG.own("protoss"), *CATALOG.own("zerg")]}
    assert "auto_chrono" in {a.id for a in CATALOG.own("protoss")}
    assert {"auto_inject", "auto_queens", "auto_creep"} <= {a.id for a in CATALOG.own("zerg")}
    for race in RACE_NAMES:  # a race's game: the shared ones and its own, no other race's
        assert {a.id for a in CATALOG.for_race(race)} == shared | {a.id for a in CATALOG.own(race)}
    assert CATALOG.by_id()["auto_chrono"].path == ("races", "protoss", "auto_chrono", "mode")
    assert CATALOG.by_id()["auto_gas"].path == ("macro", "auto_gas", "mode")
    assert CATALOG.by_id()["auto_join"].path == ("behaviors", "auto_join", "enabled")


def test_defaults_and_names_come_from_the_config() -> None:
    cfg = config(
        {
            "macro": {"auto_gas": {"mode": "remind"}},
            "behaviors": {"auto_join": {"enabled": False}},
            "coach": {"enabled": False},
            "races": {"zerg": {"auto_creep": {"mode": "off"}}},
        }
    )
    by_id = catalog(cfg).by_id()
    assert by_id["auto_gas"].default("terran") == "remind" and by_id["auto_gas"].base == "remind"
    assert by_id["auto_join"].default("zerg") == OFF
    assert by_id["coach"].default(RANDOM) == OFF
    assert by_id["auto_creep"].default("zerg") == "off"
    assert CATALOG.by_id()["auto_creep"].default("zerg") == "auto"  # the shipped default
    # the voice's names, by race: Zerg's overlords, Protoss's pylons
    supply = CATALOG.by_id()["auto_supply"]
    assert supply.name("zerg") != supply.name("protoss") != supply.name("terran")
    assert CATALOG.by_id()["auto_chrono"].name(RANDOM) != "auto_chrono"  # its race's name


def test_a_races_own_default_for_a_shared_one() -> None:
    """config/races/<race>.yaml may replace a shared default (`macro: {auto_gas: {mode: ...}}`):
    that race's game starts with it, and --assist sets it there too."""
    cfg = config({"races": {"zerg": {"macro": {"auto_gas": {"mode": "remind"}}}}})
    assists = catalog(cfg)
    gas = assists.by_id()["auto_gas"]
    assert gas.default("zerg") == "remind" and gas.default("terran") == "auto"
    assert gas.default(RANDOM) == "auto"  # the shared value
    assert assists.changed({"auto_gas": "remind"}, "zerg") == {}
    assert assists.changed({"auto_gas": "remind"}, "terran") == {"auto_gas": "remind"}
    changed = assists.apply(cfg, {"auto_gas": "off"})
    for race in RACE_NAMES:
        assert built(changed, race)["auto_gas"].macro_cfg.mode == "off", race


# ---------------------------------------------------------------- --assist


def test_parse_and_resolve() -> None:
    values = parse(["auto_gas=off", "join=off, inject=REMIND", "gas=remind", ""])
    assert values == {"auto_gas": "off", "join": "off", "inject": "remind", "gas": "remind"}
    assert CATALOG.resolve(values) == {
        "auto_gas": "remind",
        "auto_join": "off",
        "auto_inject": "remind",
    }
    assert argv({"auto_gas": "off", "coach": "off"}) == [
        "--assist",
        "auto_gas=off",
        "--assist",
        "coach=off",
    ]
    assert describe({"auto_gas": "off", "auto_join": "off"}) == "auto_gas off, auto_join off"


@pytest.mark.parametrize(
    ("texts", "words"),
    [
        (["auto_gas"], "write NAME=VALUE"),
        (["=off"], "write NAME=VALUE"),
        (["auto_gaz=off"], "no such assist"),
        (["auto_gas=on"], "auto_gas takes off | remind | auto"),
        (["join=remind"], "auto_join takes off | on"),
    ],
)
def test_what_assist_refuses(texts: list[str], words: str) -> None:
    with pytest.raises(ValueError, match=words):
        CATALOG.resolve(parse(texts))


# ---------------------------------------------------------------- auto_group's numbers


def test_the_group_numbers_come_from_the_config() -> None:
    """Steven, 2026-11-29: which group the new army goes to, chosen before a game. 0-9 but
    temp_group (9, the copilot's); none only for exclude_group (or where the config has it)."""
    by_id = CATALOG.by_id()
    numbers = {a.id: a for a in CATALOG.numbers()}
    assert list(numbers) == ["army_group", "exclude_group", "buildings_group"]
    digits = tuple(str(n) for n in range(9))
    for assist_id, default, path in (
        ("army_group", "2", ("auto_group", "group")),
        ("exclude_group", "1", ("auto_group", "exclude_group")),
        ("buildings_group", "4", ("auto_group", "buildings_group")),
    ):
        a = by_id[assist_id]
        assert a.kind == NUMBER and a.path == path and a.word is None and a.chat() == ""
        assert a.shared and all(a.default(race) == default for race in (*RACE_NAMES, RANDOM))
    assert numbers["army_group"].values == digits and numbers["army_group"].takes() == "0-8"
    assert numbers["exclude_group"].values == (*digits, NONE)
    assert numbers["exclude_group"].takes() == "0-8|none"
    assert numbers["buildings_group"].values == digits
    names = ["新兵进的队", "你手编的队", "造兵建筑进的队"]
    assert [a.name("zerg") for a in numbers.values()] == names
    assert catalog(CFG, "en").by_id()["army_group"].name("terran") == "New army's group"
    # another temp_group: that one is left out; a config's null: none offered and the start
    other = catalog(config({"auto_group": {"temp_group": 0, "buildings_group": None}})).by_id()
    assert other["army_group"].values == tuple(str(n) for n in range(1, 10))
    assert other["army_group"].takes() == "1-9" and other["buildings_group"].default("zerg") == NONE
    assert other["buildings_group"].takes() == "1-9|none"
    assert catalog(config({"auto_group": {"temp_group": 5}})).by_id()["army_group"].takes() == (
        "0-4,6-9"
    )


def test_the_group_numbers_reach_the_config() -> None:
    values = CATALOG.resolve(parse(["army_group=3,exclude_group=none", "buildings_group=5"]))
    assert values == {"army_group": "3", "exclude_group": NONE, "buildings_group": "5"}
    cfg = CATALOG.apply(CFG, values)
    groups = cfg.auto_group
    assert (groups.group, groups.exclude_group, groups.buildings_group) == (3, None, 5)
    assert groups.building_label == "G5"  # the overlay's label follows the group
    assert CATALOG.changed(values, "terran") == values  # all three differ from the start
    assert argv({"army_group": "3"}) == ["--assist", "army_group=3"]
    # all=off: every switch off, the numbers as they are
    every = CATALOG.resolve({"all": "off"})
    assert not {"army_group", "exclude_group", "buildings_group"} & set(every)
    assert CATALOG.apply(CFG, every).auto_group.group == 2


@pytest.mark.parametrize(
    ("texts", "words"),
    [
        (["army_group=9"], r"army_group takes 0-8 \(a control group; the one left out is"),
        (["army_group=none"], "army_group takes 0-8"),
        (["buildings_group=none"], "buildings_group takes 0-8"),
        (["exclude_group=10"], r"exclude_group takes 0-8\|none"),
        (["army_group=two"], "army_group takes 0-8"),
    ],
)
def test_what_a_group_number_refuses(texts: list[str], words: str) -> None:
    with pytest.raises(ValueError, match=words):
        CATALOG.resolve(parse(texts))


def test_no_two_numbers_share_a_group() -> None:
    """The config refuses it (AutoGroupConfig); the catalog says which two, given the
    race's start for the ones not given."""
    assert CATALOG.clashes({}, "terran") == []
    assert CATALOG.clashes({"army_group": "1"}, "terran") == [("army_group", "exclude_group", "1")]
    assert CATALOG.clashes({"army_group": "4"}, RANDOM) == [("army_group", "buildings_group", "4")]
    assert CATALOG.clashes({"army_group": "1", "exclude_group": NONE}, "zerg") == []
    assert CATALOG.clashes({"army_group": "4", "buildings_group": "2"}, "terran") == []  # swapped
    with pytest.raises(ValueError, match="army_group=4: army_group and buildings_group would"):
        CATALOG.apply(CFG, {"army_group": "4"})
    with pytest.raises(ValueError, match="exclude_group=3: army_group and exclude_group would"):
        CATALOG.apply(CFG, {"army_group": "3", "exclude_group": "3"})


def test_the_chat_choice() -> None:
    """Which of the coach's lines go to the team chat (voice.chat, deviation 344) from the
    start window (deviation 346): VoiceConfig's own three, no chat word, its off a value (the
    scout key's is the config's null)."""
    chat = CATALOG.by_id()["chat"]
    assert chat.kind == CHOICE and chat.word is None and chat.path == ("voice", "chat")
    assert chat.values == ("steps", "all", "off") and chat.default("protoss") == "steps"
    assert chat.name("terran") == "发到聊天的话"
    assert CATALOG.overrides(CFG, {"chat": "off"}) == {"voice": {"chat": "off"}}
    assert CATALOG.apply(CFG, parse(["chat=all"])).voice.chat == "all"
    assert "chat" not in CATALOG.resolve({"all": "off"})  # all=off leaves the choices


def test_the_scout_choices() -> None:
    """One-key scouting's choices (Steven, 2026-12-07: "make this configurable in option
    page"): what a scout does after its route and its key, set before the game (no chat word);
    the key's off is the config's null; all=off leaves them."""
    by_id = CATALOG.by_id()
    after, key = by_id["scout_after"], by_id["scout_key"]
    assert after.kind == key.kind == CHOICE and after.word is None and key.chat() == ""
    assert after.values == ("home", "watch", "loop") and after.takes() == "home|watch|loop"
    assert key.values == ("ctrl+e", "f13", "f14", "f15", "f16", "off")
    assert after.default("zerg") == "home" and key.default("terran") == "ctrl+e" and key.shared
    # reinforce_percent's and chat's are the coach's (2026-12-14, deviation 346)
    assert [a.id for a in CATALOG.choices()] == [
        "reinforce_percent",
        "chat",
        "scout_after",
        "scout_key",
    ]
    assert after.name("terran") == "探路之后" and key.name("terran") == "探路键"
    changes = CATALOG.overrides(CFG, {"scout_after": "watch", "scout_key": "off"})
    assert changes == {"behaviors": {"scout_run": {"after": "watch"}}, "hotkeys": {"scout": None}}
    cfg = CATALOG.apply(CFG, parse(["scout_key=f13,scout_after=loop"]))
    assert cfg.hotkeys.bindings()["f13"] == "scout" and "ctrl+e" not in cfg.hotkeys.bindings()
    assert cfg.behaviors.scout_run.after == "loop"
    assert "scout_after" not in CATALOG.resolve({"all": "off"})
    with pytest.raises(ValueError, match="scout_after takes"):
        CATALOG.resolve({"scout_after": "stay"})
    other = catalog(config({"hotkeys": {"scout": "g"}})).by_id()["scout_key"]  # a --config's
    assert other.base == "g" and other.values[-1] == "g" and other.default("zerg") == "g"


def test_the_changes_reach_the_copilot() -> None:
    """auto_gas off, auto_join off, the coach and auto_group off, Zerg's creep on remind: the
    game's switch board, coach and auto_group start that way."""
    values = {"auto_gas": "off", "join": "off", "coach": "off", "group": "off", "creep": "remind"}
    cfg = CATALOG.apply(with_overrides(CFG, {"game": {"race": "zerg"}}), values)
    copilot = Copilot(cfg, FakeSink())
    assert copilot.switches.mode("auto_gas") == "off" and not copilot.switches.enabled("auto_gas")
    assert copilot.switches.mode("auto_creep") == "remind"
    assert copilot.switches.mode("auto_inject") == "auto"  # untouched
    assert not copilot.switches.enabled("auto_join") and copilot.switches.enabled("effect_dodge")
    assert not copilot.coach.enabled and not copilot.auto_group.enabled


def test_random_takes_every_races_own() -> None:
    """Random: the values hold for whichever race SC2 gives (copilot.races.assigned)."""
    values = {"auto_gas": "off", "auto_repair": "remind", "auto_chrono": "off", "inject": "off"}
    cfg = CATALOG.apply(with_overrides(CFG, {"game": {"race": RANDOM}}), values)
    expected = {
        "terran": {"auto_gas": "off", "auto_repair": "remind"},
        "protoss": {"auto_gas": "off", "auto_chrono": "off"},
        "zerg": {"auto_gas": "off", "auto_inject": "off"},
    }
    for race, modes in expected.items():
        game = assigned(cfg, race).for_race()
        behaviors = build_behaviors(game, get_race(race))
        macro = {i: b.macro_cfg.mode for i, b in behaviors.items() if isinstance(b, ModedBehavior)}
        assert {i: macro[i] for i in modes} == modes, race
        assert macro["auto_step"] == "off", race  # off by default (2026-11-27)
        others = {i: mode for i, mode in macro.items() if i not in modes and i != "auto_step"}
        assert all(mode == "auto" for mode in others.values()), race
    assert set(MACRO_IDS) <= set(CATALOG.by_id())


def test_copilot_play_takes_assist(monkeypatch: pytest.MonkeyPatch, capsys: Any) -> None:
    seen: list[Any] = []

    def fake_game(cfg: Any, **kw: Any) -> Any:
        seen.append(cfg)
        return type("Outcome", (), {"error": None})()

    monkeypatch.setattr(runner, "run_copilot_game", fake_game)
    command = ["play", "--race", "protoss", "--assist", "auto_gas=off", "--assist", "chrono=remind"]
    assert cli.main(command) == 0
    (cfg,) = seen
    assert cfg.macro.auto_gas.mode == "off" and cfg.races["protoss"].auto_chrono.mode == "remind"
    assert "[copilot] assists: auto_gas off, auto_chrono remind" in capsys.readouterr().out
    # a bad value stops before SC2: tests/test_cli.py
    seen.clear()  # the group numbers (2026-11-29): the game's auto_group fills group 3
    assert cli.main(["play", "--assist", "army_group=3", "--assist", "exclude_group=none"]) == 0
    (cfg,) = seen
    assert (cfg.auto_group.group, cfg.auto_group.exclude_group) == (3, None)
