"""Two languages (game.language zh | en; Steven, 2026-11-27: "希望你能把中英文都能切换").

Every file of words has the other language's twin with the same keys and the same {placeholders}
(a line added in one language only fails here); the English has no Chinese in it; the default
is Chinese and says what it said before; the voice speaks the language, or Chinese with a
warning when no English voice is installed.
"""

from __future__ import annotations

import re
import string
from pathlib import Path
from typing import Any

import pytest

from copilot.coach.messages import Messages, load_messages, messages_file, plural, race_file
from copilot.coach.voice import for_language, full_text
from copilot.config import LANGUAGES, RACE_NAMES, load_config, safe_load
from copilot.control.listing import Switch, help_chat, status_chat, status_voice

CJK = re.compile(r"[　-〿一-鿿＀-￯]")
# grammar, not lines: the keys under them may differ (Chinese build steps count themselves)
GRAMMAR = {"ordinals"}


def word_files() -> list[tuple[Path, Path]]:
    """(zh, en) of every file of words: the shared lines and each race's."""
    pairs = [(messages_file("zh"), messages_file("en"))]
    pairs += [(race_file(r, "zh"), race_file(r, "en")) for r in RACE_NAMES]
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


@pytest.mark.parametrize("race", [None, *RACE_NAMES])
def test_chinese_is_the_default(race: str | None) -> None:
    assert load_messages(race=race) == load_messages(race=race, language="zh")
    assert load_messages(race=race).language == "zh"
    assert load_config().game.language == "zh"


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
    workers = {"terran": ("工程车", "SCV"), "protoss": ("探机", "Probe"), "zerg": ("工蜂", "Drone")}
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
    """!status and !help: the same switches, each language's punctuation and spacing."""
    switches = [
        Switch("baneling_split", "micro", "off", "split"),
        Switch("effect_dodge", "micro", "on", "dodge"),
        Switch("auto_gas", "macro", "remind", "gas"),
    ]
    zh, en = load_messages(), load_messages(language="en")
    assert status_voice(zh, True, switches) == "副驾开：拉散关，自动采气提醒；其余都开着"
    assert status_voice(en, True, switches) == (
        "Copilot on: Split off, Auto gas remind; everything else is on"
    )
    assert status_chat(en, True, switches)[1] == "Micro: Split off, Dodge spells on"
    assert help_chat(en, switches)[0] == "Micro on|off: !split Split, !dodge Dodge spells"
    assert help_chat(zh, switches)[0] == "微操 on|off：!split 拉散，!dodge 躲技能"
    for line in help_chat(en, switches) + status_chat(en, False, switches):
        assert not CJK.search(line), line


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


def test_no_english_voice_plays_in_chinese(capsys: pytest.CaptureFixture[str]) -> None:
    """main.py, before a game you play: English chosen, no English voice installed -> the game
    in Chinese with one warning; installed, or cannot tell -> English. No process is started."""
    from copilot.config import with_overrides
    from copilot.main import spoken_language

    english = with_overrides(load_config(), {"game": {"language": "en"}})
    asked: list[str] = []

    def none(voice: Any) -> bool:
        asked.append(voice.windows_culture)
        return False

    assert spoken_language(english, none).game.language == "zh"
    assert asked == ["en-US"]
    assert "no English voice is installed" in capsys.readouterr().out
    assert spoken_language(english, lambda _: True).game.language == "en"
    assert spoken_language(english, lambda _: None).game.language == "en"
    quiet = with_overrides(english, {"voice": {"enabled": False}})
    assert spoken_language(quiet, none).game.language == "en"  # no voice: nothing to ask
    assert spoken_language(load_config(), none).game.language == "zh"
    assert asked == ["en-US"]


def test_lang_on_the_command_line() -> None:
    from copilot.main import _load_unchecked, build_parser

    parser = build_parser()
    for command in (["play"], ["autotest", "--fast"], ["start"], ["gui"], ["scenario", "coach"]):
        args = parser.parse_args([*command, "--lang", "en"])
        assert args.lang == "en"
    args = parser.parse_args(["start", "--lang", "en"])
    assert _load_unchecked(args).game.language == "en"
    with pytest.raises(SystemExit):
        parser.parse_args(["play", "--lang", "fr"])


def test_messages_know_every_language() -> None:
    assert LANGUAGES == ("zh", "en")
    assert {f.name for f in Messages.__dataclass_fields__.values()} >= {"comma", "language"}
