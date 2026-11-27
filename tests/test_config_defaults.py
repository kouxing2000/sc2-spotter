"""One source for the config (code audit, 2026-11-26). config/default.yaml and each race's
config/races/<race>.yaml hold the values; where a field also has a Python default, the two are
the same, so a value changed in one place cannot quietly differ from the other.

Not compared (each is its own on purpose):
- the fields every behavior has, where the default is that generic one (declared on
  BehaviorConfig or MacroBehaviorConfig: restore, min_human_quiet_ms, remind_cooldown_s...):
  each behavior's section says its own;
- an empty default ({} or []): the yaml has the only values (auto_deploy.units,
  threats.effects, a race's default_builds, suggest, hotkeys, labels);
- the rows of a table (auto_deploy.units): each row is its own.

The race sections that only repeat their Python defaults (Terran 3, Protoss 8, Zerg 9) are
compared too: kept for now, they cannot drift from the code.
"""

from __future__ import annotations

import inspect
from typing import Any

from pydantic import BaseModel

from copilot.config import (
    BehaviorConfig,
    BehaviorsConfig,
    Config,
    MacroBehaviorConfig,
    MacroConfig,
    load_config,
    with_overrides,
)

GENERIC = (BehaviorConfig, MacroBehaviorConfig)
EMPTY: tuple[Any, ...] = ({}, [], ())


def declared_in(model: type[BaseModel], name: str) -> type:
    """The class whose own body gives `name` its type and default."""
    for cls in model.__mro__:
        if name in inspect.get_annotations(cls):
            return cls
    raise KeyError(name)


def compare(
    instance: BaseModel, where: str, reference: BaseModel | None = None
) -> tuple[int, list[str]]:
    """(values compared, the ones that differ) in `instance` and its sections. `reference`:
    the section's own default (a parent's `x: X = X(...)`), whose set fields come first."""
    model = type(instance)
    count, problems = 0, []
    for name, field in model.model_fields.items():
        value = getattr(instance, name)
        here = f"{where}.{name}"
        if isinstance(value, BaseModel):  # a section: field by field
            default = None if field.is_required() else field.get_default(call_default_factory=True)
            sub = default if isinstance(default, BaseModel) else None
            n, more = compare(value, here, sub)
            count, problems = count + n, problems + more
            continue
        if reference is not None and name in reference.model_fields_set:
            expected = getattr(reference, name)
        elif field.is_required() or declared_in(model, name) in GENERIC:
            continue
        else:
            expected = field.get_default(call_default_factory=True)
        if any(expected == e and type(expected) is type(e) for e in EMPTY):
            continue
        count += 1
        if value != expected:
            problems.append(f"{here}: the yaml {value!r:.60}, Python {expected!r:.60}")
    return count, problems


def check(cfg: Config) -> tuple[dict[str, int], list[str]]:
    counts, problems = {}, []
    n, more = compare(cfg, "")
    counts["default"], problems = n, more
    for race, settings in cfg.races.items():
        n, more = compare(settings, f"races.{race}")
        counts[race], problems = n, problems + more
    return counts, problems


def test_every_python_default_is_the_yaml_s_value() -> None:
    counts, problems = check(load_config())
    assert not problems, "\n".join(problems)
    # what was compared: the shared sections, and each race's own (mule, chrono, inject...)
    assert counts["default"] > 300 and all(counts[r] > 20 for r in ("terran", "protoss", "zerg"))


def test_the_check_finds_a_value_that_drifted() -> None:
    cfg = load_config()
    drifted = with_overrides(cfg, {"macro": {"auto_gas": {"watch_s": 31.0}}})
    assert check(drifted)[1] == [".macro.auto_gas.watch_s: the yaml 31.0, Python 30.0"]
    race = with_overrides(cfg, {"races": {"terran": {"auto_mule": {"priority": 16}}}})
    assert check(race)[1] == ["races.terran.auto_mule.priority: the yaml 16, Python 15"]
    # each behavior's own fields are its own: a different restore is no drift
    own = with_overrides(cfg, {"behaviors": {"kite": {"restore": "keep"}}})
    assert check(own)[1] == []


def test_every_behavior_section_and_its_name_on_screen_come_from_the_yaml() -> None:
    """No section default in Python (kite, unseen_fire, march, support_safety, auto_worker,
    auto_gas, auto_cancel and auto_deploy had one), and no fallback priority, color or label."""
    for container in (BehaviorsConfig, MacroConfig):
        optional = [n for n, f in container.model_fields.items() if not f.is_required()]
        assert optional == [], (container.__name__, optional)
    for name in ("priority", "color", "label"):
        assert BehaviorConfig.model_fields[name].is_required(), name
