"""Two languages (game.language zh | en).

Every file of words has the other language's twin with the same keys and the same {placeholders}
(a line added in one language only fails here); the English has no Chinese in it; the default
is Chinese and says what it said before; the voice speaks the language, or Chinese with a
warning when no English voice is installed.
"""

from __future__ import annotations

import os
import re
import string
from pathlib import Path
from typing import Any

import pytest

from copilot.coach.messages import Messages, load_messages, messages_file, plural, race_file
from copilot.coach.voice import for_language, full_text
from copilot.config import LANGUAGES, RACE_NAMES, load_config, safe_load
from copilot.control.listing import COACH, Switch, help_chat, status_chat, status_voice
from copilot.ui_text import ui_file, ui_words

CJK = re.compile(r"[　-〿一-鿿＀-￯]")
# grammar, not lines: the keys under them may differ (Chinese build steps count themselves)
GRAMMAR = {"ordinals"}


def word_files() -> list[tuple[Path, Path]]:
    """(zh, en) of every file of words: the shared lines and each race's."""
    pairs = [(messages_file("zh"), messages_file("en"))]
    pairs += [(race_file(r, "zh"), race_file(r, "en")) for r in RACE_NAMES]
    pairs.append((ui_file("zh"), ui_file("en")))  # the window
    return pairs


def flat(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """key path -> value; a mapping's own keys are paths too (numbers.2)."""
    out: dict[str, Any] = {}
    for key, value in data.items():
        path = f"{prefix}{key}"
        if isinstance(value, dict) and path not in GRAMMAR:
            out.update(flat(value, f"{path}."))
        else:
            out[path] = value
    return out


def fields_of(text: str) -> list[str]:
    return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f is not None)


def read(path: Path) -> dict[str, Any]:
    data = safe_load(path.read_text(encoding="utf-8")) or {}
    assert isinstance(data, dict)
    return flat(data)


@pytest.mark.parametrize(("zh", "en"), word_files(), ids=lambda p: p.name)
def test_both_languages_have_the_same_keys(zh: Path, en: Path) -> None:
    zh_keys, en_keys = set(read(zh)), set(read(en))
    assert sorted(zh_keys - en_keys) == [], f"in {zh.name}, not in {en.name}"
    assert sorted(en_keys - zh_keys) == [], f"in {en.name}, not in {zh.name}"


@pytest.mark.parametrize(("zh", "en"), word_files(), ids=lambda p: p.name)
def test_both_languages_fill_in_the_same_placeholders(zh: Path, en: Path) -> None:
    zh_lines, en_lines = read(zh), read(en)
    wrong = {
        key: (fields_of(str(value)), fields_of(str(en_lines[key])))
        for key, value in zh_lines.items()
        if isinstance(value, str) and fields_of(value) != fields_of(str(en_lines.get(key, "")))
    }
    assert wrong == {}


@pytest.mark.parametrize("path", [en for _, en in word_files()], ids=lambda p: p.name)
def test_the_english_has_no_chinese(path: Path) -> None:
    chinese = {k: v for k, v in read(path).items() if CJK.search(str(v))}
    assert chinese == {}


def test_chinese_is_the_default() -> None:
    """The shared lines and each race's: every one that is not Chinese by default is named."""
    wrong = [
        race
        for race in (None, *RACE_NAMES)
        if load_messages(race=race) != load_messages(race=race, language="zh")
        or load_messages(race=race).language != "zh"
    ]
    assert wrong == []
    # the config's language: auto, Chinese in a test run (tests/conftest.py pins it by name)
    from copilot.config import DEFAULT_CONFIG, LANGUAGE_ENV

    assert safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8"))["game"]["language"] == "auto"
    assert os.environ[LANGUAGE_ENV] == "zh" and load_config().game.language == "zh"


@pytest.mark.parametrize(("windows", "language"), [("zh", "zh"), ("en", "en"), (None, "zh")])
def test_auto_is_windows_display_language(
    monkeypatch: pytest.MonkeyPatch, windows: str | None, language: str
) -> None:
    """game.language auto (the default): Windows' display language, as the start window chose
    its own (copilot/config.py system_language); cannot tell: Chinese. zh or en written in the
    config, and --lang, win over it; anything else is refused in words."""
    from pydantic import ValidationError

    from copilot import config as settings
    from copilot.config import LANGUAGE_ENV, with_overrides
    from copilot.main import _load_unchecked, build_parser

    monkeypatch.delenv(LANGUAGE_ENV)
    monkeypatch.setattr(settings, "system_language", lambda: windows)
    cfg = load_config()
    assert with_overrides(cfg, {"game": {"language": "auto"}}).game.language == language
    for chosen in ("zh", "en"):
        assert with_overrides(cfg, {"game": {"language": chosen}}).game.language == chosen
    args = build_parser().parse_args(["play", "--lang", "en" if language == "zh" else "zh"])
    assert _load_unchecked(args).game.language != language
    with pytest.raises(ValidationError, match="auto, zh or en, not 'english'"):
        with_overrides(cfg, {"game": {"language": "english"}})


@pytest.mark.slow
def test_the_config_loads_without_the_test_pin() -> None:
    """A real start has no SC2_COPILOT_LANGUAGE: auto asks Windows while copilot.config loads
    (its default GameConfig is built then). Once that went through copilot/ui_text.py, which
    imports copilot.config: every command failed with an ImportError, and the test run's pin
    hid it. So: a process without the pin."""
    import subprocess
    import sys

    from copilot.config import LANGUAGE_ENV, REPO_ROOT

    env = {k: v for k, v in os.environ.items() if k != LANGUAGE_ENV}
    code = (
        "from copilot.config import load_config, system_language; "
        "print(load_config().game.language, system_language())"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    language, windows = done.stdout.split()
    assert language == (windows if windows in LANGUAGES else "zh")


def test_the_language_pin_is_read_as_auto_resolves(monkeypatch: pytest.MonkeyPatch) -> None:
    from copilot.config import LANGUAGE_ENV, auto_language

    monkeypatch.setenv(LANGUAGE_ENV, "en")
    assert auto_language() == "en"
    monkeypatch.setenv(LANGUAGE_ENV, "fr")  # not a language: Windows' (here: cannot tell)
    monkeypatch.setattr("copilot.config.system_language", lambda: None)
    assert auto_language() == "zh"


def test_each_language_loads_with_its_punctuation() -> None:
    zh, en = load_messages(language="zh"), load_messages(language="en")
    assert (zh.comma, zh.pause, zh.colon, zh.semicolon) == ("，", "、", "：", "；")
    assert (en.comma, en.pause, en.colon, en.semicolon) == (", ", ", ", ": ", "; ")
    assert en.language == "en"
    assert en.reminder("build_next").format(name="Barracks") == "Next: Barracks"
    assert zh.reminder("build_next").format(name="兵营") == "下一步：兵营"
    with pytest.raises(ValueError, match="language"):
        load_messages(language="fr")


@pytest.mark.parametrize("race", RACE_NAMES)
def test_each_race_has_its_words_in_both(race: str) -> None:
    """The race's words win over the shared ones in each language (the scout's worker)."""
    workers = {
        "terran": ("工程车", "an SCV"),
        "protoss": ("探机", "a Probe"),
        "zerg": ("工蜂", "a Drone"),
    }
    for language, word in zip(LANGUAGES, workers[race], strict=True):
        assert load_messages(race=race, language=language).reminder("worker") == word
    assert load_messages().reminder("worker") == "农民"


def test_several_of_one_item() -> None:
    zh, en = load_messages(race="protoss"), load_messages(race="protoss", language="en")
    assert zh.many(2, "传送门") == "两个传送门"  # as before
    assert en.many(2, "Gateway") == "two Gateways"
    assert en.many(3, "Barracks") == "three Barracks"
    assert en.many(2, "Roach") == "two Roaches"
    assert en.many(1, "Oracle") == "one Oracle"
    assert en.many(12, "Supply Depot") == "12 Supply Depots"
    assert [plural(n) for n in ("Phoenix", "Zergling", "Colossus")] == [
        "Phoenixes",
        "Zerglings",
        "Colossus",
    ]


def test_status_and_help_in_each_language() -> None:
    """!status and !help: the same switches, each language's punctuation and spacing; the
    copilot off, a line for each kind, five switches a status line and four a help line."""
    switches = [
        Switch("baneling_split", "micro", "off", "split"),
        Switch("effect_dodge", "micro", "on", "dodge"),
        Switch("auto_gas", "macro", "remind", "gas"),
    ]
    zh, en = load_messages(), load_messages(language="en")
    assert status_voice(zh, True, switches) == "陪练开：拉散关，自动采气提醒；其余都开着"
    assert status_voice(en, True, switches) == (
        "Spotter on: Split off, Auto gas remind; everything else is on"
    )
    assert status_chat(en, True, switches)[1] == "Micro: Split off, Dodge spells on"
    assert help_chat(en, switches)[0] == "Micro on|off: !split Split, !dodge Dodge spells"
    assert help_chat(zh, switches)[0] == "微操 on|off：!split 拉散，!dodge 躲技能"
    for line in help_chat(en, switches) + status_chat(en, False, switches):
        assert not CJK.search(line), line
    kinds = [
        Switch("baneling_split", "micro", "off", "split"),
        Switch("auto_gas", "macro", "remind", "gas"),
        Switch("plan", COACH, "on", "plan"),
    ]
    assert status_voice(zh, False, kinds) == "陪练关：拉散关，自动采气提醒；其余都开着"
    assert status_voice(zh, True, kinds[2:]) == "陪练开：全都开着"
    assert status_chat(zh, True, kinds)[1:] == [
        "微操：拉散关",
        "运营和技能：自动采气提醒",
        "教练和编队：作战计划开",
    ]
    assert help_chat(zh, kinds)[:3] == [
        "微操 on|off：!split 拉散",
        "运营和技能 off|remind|auto：!gas 自动采气",
        "教练和编队 on|off：!plan 作战计划",
    ]
    many = [Switch(f"x{i}", "micro", "on", f"w{i}") for i in range(9)]
    assert len(status_chat(zh, True, many)) == 1 + 2  # five a line
    assert len([line for line in help_chat(zh, many) if line.startswith("微操")]) == 3  # four


def test_the_hotkeys_follow_the_words() -> None:
    assert full_text("下一步：兵营", "B B") == "下一步：兵营，B B"  # as before
    assert full_text("Next: Barracks", "B B") == "Next: Barracks, B B"
    assert full_text("Next: Barracks", None) == "Next: Barracks"


def test_the_voice_of_each_language() -> None:
    voice = load_config().voice
    assert for_language(voice, "zh") is voice
    en = for_language(voice, "en")
    assert (en.voice, en.windows_culture) == ("Samantha", "en-US")
    assert (voice.voice, voice.windows_culture) == ("Tingting", "zh-CN")  # unchanged


def test_no_voice_of_the_language_plays_in_the_other(capsys: pytest.CaptureFixture[str]) -> None:
    """main.py, before a game you play: no voice of the chosen language installed -> the game in
    the other language, with one warning that says how to add one; no voice of either -> the
    language as chosen and a warning that the coach is silent; installed, or cannot tell -> as
    chosen. Both languages alike. No process is started."""
    from copilot.config import with_overrides
    from copilot.main import spoken_language

    english = with_overrides(load_config(), {"game": {"language": "en"}})
    chinese = with_overrides(load_config(), {"game": {"language": "zh"}})
    asked: list[str] = []

    def only(culture: str | None) -> Any:
        def installed(voice: Any) -> bool:
            asked.append(voice.windows_culture)
            return voice.windows_culture == culture

        return installed

    assert spoken_language(english, only("zh-CN")).game.language == "zh"
    assert asked == ["en-US", "zh-CN"]
    out = capsys.readouterr().out
    assert "no English voice is installed, so the coach speaks Chinese this game" in out
    assert "Settings, Time & Language, Speech" in out
    assert spoken_language(chinese, only("en-US")).game.language == "en"
    assert "no Chinese voice is installed, so the coach speaks English" in capsys.readouterr().out
    assert spoken_language(chinese, only(None)).game.language == "zh"  # neither: as chosen
    assert "the coach is silent this game" in capsys.readouterr().out
    for cfg in (english, chinese):
        language = cfg.game.language
        assert spoken_language(cfg, lambda _: True).game.language == language
        assert spoken_language(cfg, lambda _: None).game.language == language
    assert capsys.readouterr().out == ""
    asked.clear()
    quiet = with_overrides(english, {"voice": {"enabled": False}})
    assert spoken_language(quiet, only(None)).game.language == "en"  # no voice: nothing to ask
    assert asked == []


def test_lang_on_the_command_line() -> None:
    from copilot.main import _load_unchecked, build_parser

    parser = build_parser()
    for command in (["play"], ["autotest", "--fast"], ["gui"], ["scenario", "coach"]):
        args = parser.parse_args([*command, "--lang", "en"])
        assert args.lang == "en"
    args = parser.parse_args(["gui", "--lang", "en"])
    assert _load_unchecked(args).game.language == "en"
    with pytest.raises(SystemExit):
        parser.parse_args(["play", "--lang", "fr"])


def test_messages_know_every_language() -> None:
    assert LANGUAGES == ("zh", "en")
    assert {f.name for f in Messages.__dataclass_fields__.values()} >= {"comma", "language"}


# ---------------------------------------------------------------- the builds


def repo_builds() -> list[Any]:
    from copilot.coach.library import load_library

    library = load_library()
    assert library.problems == []
    return library.builds


def build_id(build: Any) -> str:
    return f"{build.race}/{build.key}"


@pytest.mark.parametrize("build", repo_builds(), ids=build_id)
def test_every_build_in_its_folder_and_both_languages(build: Any) -> None:
    """Each build file, example or researched: in builds/<its race>/, with an army mix (what
    idle production and larva become) and ASCII text for the screen (S4); a name and a
    description of its own in each language (not the other's copied); in English it says no
    Chinese; in Chinese it is as it was."""
    assert Path(build.path).parent.name == build.race
    assert build.army and build.description.isascii()
    assert build.steps and all(step.label.isascii() for step in build.steps)
    names, descriptions = dict(build.names), dict(build.descriptions)
    assert set(names) == set(descriptions) == set(LANGUAGES)
    assert names["zh"] != names["en"] and descriptions["zh"] != descriptions["en"]
    assert CJK.search(names["zh"]) and CJK.search(descriptions["zh"])
    assert names["en"].isascii() and descriptions["en"].isascii()
    assert (build.name, build.description) == (names["zh"], descriptions["en"])  # as before
    english = build.localized("en")
    said = [english.name, english.description]
    said += [s.say for s in english.steps] + [p.say for p in english.plan]
    said += [q.say for p in english.plan for q in p.squads] + [s.say for s in english.scout]
    assert [t for t in said if CJK.search(t)] == []
    assert all(s.say for s in english.steps) and all(p.say for p in english.plan)
    assert english.language == "en" and english.localized("en") is english
    assert build.localized("zh") is build and build.language == "zh"


def test_the_english_words_of_a_step() -> None:
    from copilot.coach.library import load_library

    terran = load_library().find("3rax", "terran")
    assert terran is not None
    words = [s.say for s in terran.localized("en").steps]
    assert words[:9] == [
        "Supply Depot",
        "Barracks",
        "Refinery",
        "Reaper",
        "Orbital Command",
        "expand",  # say_en: 开分矿
        "second Supply Depot",  # 第二个补给站
        "Barracks Reactor",
        "second Barracks",
    ]
    zerg = load_library().find("hgp", "zerg")
    assert zerg is not None
    plan = zerg.localized("en").plan
    assert plan[0].say == "Defend, drone hard, Queens hold home"
    assert plan[1].squads[0].say.startswith("four Zerglings")


def test_a_build_of_your_own(tmp_path: Path) -> None:
    """One string for the name and the description: both languages; no say_en: the label."""
    from copilot.coach.build_tracker import load_build

    path = tmp_path / "mine.yaml"
    path.write_text(
        'name: "my build"\nrace: terran\ndescription: "mine"\n'
        "steps:\n  - { supply: 14, item: SUPPLYDEPOT, say: 补给站, label: Supply Depot }\n"
        "  - { supply: 15, item: SUPPLYDEPOT, say: 第二个补给站, label: Depot }\n",
        encoding="utf-8",
    )
    build = load_build(path)
    assert (build.title("en"), build.title("zh"), build.blurb("zh")) == ("my build",) * 2 + (
        "mine",
    )
    assert [s.say for s in build.localized("en").steps] == ["Supply Depot", "second Depot"]
    path.write_text(
        path.read_text(encoding="utf-8").replace("label: Depot", "label: Depot, say_en: 第二"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="say_en must be English"):
        load_build(path)
    steps = "steps:\n  - { supply: 14, item: SUPPLYDEPOT, say: 补给站 }\n"
    path.write_text("name: { zh: 我的, fr: x }\nrace: terran\n" + steps, encoding="utf-8")
    with pytest.raises(ValueError, match="languages are"):
        load_build(path)


def test_the_game_speaks_its_build_in_its_language() -> None:
    """The pipeline: the build and !build's library in game.language."""
    from copilot.config import with_overrides
    from copilot.pipeline import Copilot

    cfg = with_overrides(load_config(), {"game": {"language": "en"}, "coach": {"build": "3rax"}})
    copilot = Copilot(cfg, sink=lambda *_: None)
    assert copilot.messages.language == "en"
    assert copilot.coach.build is not None and copilot.coach.build.language == "en"
    found = copilot.library.find("211", "terran")
    assert found is not None and found.language == "en"
    zh = Copilot(with_overrides(load_config(), {"coach": {"build": "3rax"}}), sink=lambda *_: None)
    assert (
        zh.coach.build is not None and zh.coach.build.name == "人族打虫族：死神开矿三兵营（示例）"
    )


# ---------------------------------------------------------------- the window

# teams: starts_warning; error_box: the box when the window cannot open
UI_CODE = ("launcher.py", "gui.py", "map_preview.py", "teams.py", "error_box.py")
# t("key"), words(...), self.words(...), ui_words(lang)(...): not ui_words("en"), which names a
# language
UI_CALL = re.compile(
    r"""(?:(?<![\w.])(?:t|words)|self\.words|ui_words\([^()]*\))\(\s*["']([a-z][a-z0-9_]*)["']"""
)
DYNAMIC = ("race_", "note_", "result_")  # keys made in code: f"race_{race}"


def test_every_word_the_window_uses_is_in_the_files() -> None:
    """A word used in code is in config/ui.en.yaml (and so, by the parity test, in zh); a word
    in the files is used (out_* by a table in gui.py, the DYNAMIC ones by their prefix)."""
    from copilot.config import REPO_ROOT

    code = "\n".join((REPO_ROOT / "copilot" / f).read_text(encoding="utf-8") for f in UI_CODE)
    used = set(UI_CALL.findall(code))
    known = set(ui_words("en").table)
    assert sorted(used - known) == []
    unused = {k for k in known - used if not k.startswith(DYNAMIC) and f'"{k}"' not in code}
    assert sorted(unused) == []


def test_the_window_words_in_chinese() -> None:
    zh = ui_words("zh")
    assert (
        zh.race("zerg") == "虫族" and zh.note("Rush") == "早期全力进攻" and zh.note("Medium") == ""
    )
    assert ui_words("en").race("zerg") == "Zerg"
