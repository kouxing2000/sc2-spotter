"""Voice lines from config/messages.<language>.yaml (section 8: copy lives in config, not in code).

Two languages (game.language; Steven, 2026-11-27: "希望你能把中英文都能切换"): zh, the default,
and en. Each has the shared file and one file per race (config/races/<race>.<language>.yaml);
the two languages have the same keys and the same {placeholders} (tests/test_languages.py). The
punctuation the code puts between words (`comma`, `pause`, `colon`, `semicolon`) is the
language's too: full-width in Chinese.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from copilot.config import LANGUAGES, RACES_DIR, REPO_ROOT, safe_load

CONFIG_DIR = REPO_ROOT / "config"
DEFAULT_LANGUAGE = "zh"
MESSAGES_FILE = CONFIG_DIR / "messages.zh.yaml"  # the default language's


def messages_file(language: str = DEFAULT_LANGUAGE) -> Path:
    if language not in LANGUAGES:
        raise ValueError(f"language must be one of {LANGUAGES}, got {language!r}")
    return CONFIG_DIR / f"messages.{language}.yaml"


def race_file(race: str, language: str = DEFAULT_LANGUAGE) -> Path:
    return RACES_DIR / f"{race}.{language}.yaml"


@dataclass(frozen=True)
class Messages:
    copilot_on: str = "副驾开启"
    copilot_off: str = "副驾关闭"
    voice_on: str = "语音开启"
    behavior_on: str = "{name}开"
    behavior_off: str = "{name}关"
    status: str = "副驾{state}：{behaviors}"
    unknown_command: str = "命令没听懂"
    on: str = "开"
    off: str = "关"
    mode_set: str = "{name}：{mode}"
    # between the items of a list, of a run of things ("A, B"), after a heading ("Micro: ...")
    # and before the rest ("...; everything else is on"): full-width in Chinese
    comma: str = "，"
    pause: str = "、"
    colon: str = "："
    semicolon: str = "；"
    modes: dict[str, str] = field(default_factory=dict)
    reminders: dict[str, str] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)
    unit_names: dict[str, str] = field(default_factory=dict)  # UnitTypeId name -> words
    # UpgradeId name -> words: the levels upgrade_next says (2026-11-27), in the race files
    upgrade_names: dict[str, str] = field(default_factory=dict)
    energy: dict[str, str] = field(default_factory=dict)  # caster -> energy_ready line
    numbers: dict[int, str] = field(default_factory=dict)  # 2 -> 两: "两个传送门"
    # en: 2 -> second, for a build step whose Chinese words count ("第二个补给站": "second
    # Supply Depot"; copilot/coach/build_tracker.py)
    ordinals: dict[int, str] = field(default_factory=dict)
    plural: bool = False  # en: "two Gateways" (many); Chinese has no plural
    language: str = DEFAULT_LANGUAGE  # set by load_messages, not in the files

    def name(self, behavior_id: str) -> str:
        return self.names.get(behavior_id, behavior_id)

    def switched(self, behavior_id: str, on: bool) -> str:
        return (self.behavior_on if on else self.behavior_off).format(name=self.name(behavior_id))

    def mode_changed(self, behavior_id: str, mode: str) -> str:
        return self.mode_set.format(name=self.name(behavior_id), mode=self.modes.get(mode, mode))

    def reminder(self, key: str) -> str:
        return self.reminders.get(key, key)

    def unit_name(self, type_name: str) -> str:
        """A unit's or a building's words; an upgrade's (upgrade_names) for an UpgradeId."""
        return self.known_name(type_name) or type_name

    def known_name(self, type_name: str) -> str | None:
        """unit_name from the files only: None when they have no words for it."""
        return self.unit_names.get(type_name) or self.upgrade_names.get(type_name) or None

    def energy_line(self, caster: str) -> str:
        return self.energy.get(caster, self.reminder("energy_ready"))

    def many(self, count: int, name: str) -> str:
        """ "两个传送门": several of one item (build steps at the same supply)."""
        word = self.numbers.get(count, str(count))
        if self.plural and count != 1:
            name = plural(name)
        return self.reminder("build_many").format(count=word, name=name)

    def build_line(self, key: str, name: str) -> str:
        """build_next / build_behind; the voice says the hotkeys after it."""
        return self.reminder(key).format(name=name)

    def joined(self, words: list[str] | tuple[str, ...], *, pause: bool = False) -> str:
        """The words with the language's comma between them (`pause`: its 、)."""
        return (self.pause if pause else self.comma).join(words)


def plural(name: str) -> str:
    """English plural of a unit or building name: the last word's ("Supply Depots", "Roaches",
    "Barracks"); words already ending in s stay."""
    head, _, last = name.rpartition(" ")
    if last.endswith("s") or not last[-1:].isalpha():
        return name
    last += "es" if last.endswith(("x", "ch", "sh")) else "s"
    return f"{head} {last}" if head else last


MAPPINGS = (
    "modes",
    "reminders",
    "names",
    "unit_names",
    "upgrade_names",
    "energy",
    "numbers",
    "ordinals",
)


def _read(path: Path) -> dict[str, object]:
    data = safe_load(path.read_text(encoding="utf-8")) or {}
    known = set(Messages.__dataclass_fields__) - {"language"}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ValueError(f"{path}: unknown keys {unknown}")
    return dict(data)


def load_messages(
    path: Path | None = None, race: str | None = None, language: str = DEFAULT_LANGUAGE
) -> Messages:
    """The shared lines of `language` (`path`: another file instead), and with `race` its words
    from config/races/<race>.<language>.yaml (unit names, energy lines, and any line it adds or
    replaces)."""
    if path is None:
        path = messages_file(language)
    else:
        language = path.name.split(".")[1]  # messages.<language>.yaml
    data = _read(path)
    if race is not None:
        extra = race_file(race, language)
        if extra.is_file():
            for key, value in _read(extra).items():
                if key in MAPPINGS and isinstance(value, dict):
                    base = data.get(key)
                    data[key] = {**(base if isinstance(base, dict) else {}), **value}
                else:
                    data[key] = value
    return Messages(**data, language=language)  # type: ignore[arg-type]
