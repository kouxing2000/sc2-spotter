"""copilot/assists.py: the assists read from the code and config (every built behavior has its
switch), `--assist` parsed and checked, the config changes it makes reaching a game's copilot
(each race, and random), and `copilot play --assist`. No SC2."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fakes import FakeSink, config

from copilot import main as cli
from copilot import runner
from copilot.assists import GENERAL, MACRO, MICRO, OFF, ON, argv, catalog, describe, parse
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
        mine = {a.id for a in CATALOG.for_race(race) if a.kind != GENERAL}
        assert mine == set(built(CFG, race)), race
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
    assert ids[-8:] == ["coach", *COACH_SWITCHES, "auto_group", "auto_group_buildings"]
    # no chat word: set at the start only (raw_affects_selection)
    assert by_id["auto_group_buildings"].word is None and by_id["auto_group_buildings"].chat() == ""
    words = {
        **BEHAVIOR_WORDS,
        **MACRO_WORDS,
        **COACH_WORDS,
        "coach": "coach",
        "group": "auto_group",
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


def test_autotest_takes_assist_too(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from copilot import autotest

    seen: list[Any] = []

    def fake_autotest(cfg: Any, **kw: Any) -> list[Any]:
        seen.append(cfg)
        return [type("Report", (), {"ok": True})()]

    monkeypatch.setattr(autotest, "run_autotest", fake_autotest)
    assert cli.main(["autotest", "--fast", "--assist", "gas=off"]) == 0
    assert seen[0].macro.auto_gas.mode == "off"
