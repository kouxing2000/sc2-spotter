"""Voice lines from config/messages.zh.yaml (section 8: copy lives in config, not in code)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from copilot.config import RACES_DIR, REPO_ROOT

MESSAGES_FILE = REPO_ROOT / "config" / "messages.zh.yaml"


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
    modes: dict[str, str] = field(default_factory=dict)
    reminders: dict[str, str] = field(default_factory=dict)
    names: dict[str, str] = field(default_factory=dict)
    unit_names: dict[str, str] = field(default_factory=dict)  # UnitTypeId name -> words
    energy: dict[str, str] = field(default_factory=dict)  # caster -> energy_ready line
    numbers: dict[int, str] = field(default_factory=dict)  # 2 -> 两: "两个传送门"

    def name(self, behavior_id: str) -> str:
        return self.names.get(behavior_id, behavior_id)

    def switched(self, behavior_id: str, on: bool) -> str:
        return (self.behavior_on if on else self.behavior_off).format(name=self.name(behavior_id))

    def mode_changed(self, behavior_id: str, mode: str) -> str:
        return self.mode_set.format(name=self.name(behavior_id), mode=self.modes.get(mode, mode))

    def reminder(self, key: str) -> str:
        return self.reminders.get(key, key)

    def unit_name(self, type_name: str) -> str:
        return self.unit_names.get(type_name, type_name)

    def energy_line(self, caster: str) -> str:
        return self.energy.get(caster, self.reminder("energy_ready"))

    def many(self, count: int, name: str) -> str:
        """ "两个传送门": several of one item (build steps at the same supply)."""
        word = self.numbers.get(count, str(count))
        return self.reminder("build_many").format(count=word, name=name)

    def build_line(self, key: str, name: str) -> str:
        """build_next / build_behind; the voice says the hotkeys after it."""
        return self.reminder(key).format(name=name)

    def status_line(
        self,
        master: bool,
        switches: Sequence[tuple[str, bool]],
        modes: Sequence[tuple[str, str]] | None = None,
    ) -> str:
        parts = [f"{self.name(b)}{self.on if on else self.off}" for b, on in switches]
        parts += [f"{self.name(m)}{self.modes.get(v, v)}" for m, v in modes or []]
        state = self.on if master else self.off
        return self.status.format(state=state, behaviors="，".join(parts))


MAPPINGS = ("modes", "reminders", "names", "unit_names", "energy", "numbers")  # merged by key


def _read(path: Path) -> dict[str, object]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    known = set(Messages.__dataclass_fields__)
    unknown = sorted(set(data) - known)
    if unknown:
        raise ValueError(f"{path}: unknown keys {unknown}")
    return dict(data)


def load_messages(path: Path = MESSAGES_FILE, race: str | None = None) -> Messages:
    """The shared lines, and with `race` its words from config/races/<race>.zh.yaml (unit
    names, energy lines, and any line it adds or replaces)."""
    data = _read(path)
    if race is not None:
        race_file = RACES_DIR / f"{race}.{path.name.split('.')[1]}.yaml"  # <race>.zh.yaml
        if race_file.is_file():
            for key, value in _read(race_file).items():
                if key in MAPPINGS and isinstance(value, dict):
                    base = data.get(key)
                    data[key] = {**(base if isinstance(base, dict) else {}), **value}
                else:
                    data[key] = value
    return Messages(**data)  # type: ignore[arg-type]
