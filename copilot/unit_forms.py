"""A unit's other forms: a sieged tank is a SIEGETANKSIEGED, an observer in surveillance mode an
OBSERVERSIEGEMODE, a burrowed roach a ROACHBURROWED, a lifted barracks a BARRACKSFLYING (the main
session, 2026-11-26: scouting knew no observer once auto_deploy put it in surveillance mode).

From the game data's unit_alias (burnysc2's UNIT_UNIT_ALIAS, made from it: rule 3); every row of
macro.auto_deploy's table is two forms of one unit (tests/test_unit_forms.py). The base is the
game's: a tank's is the mobile one, a crawler's the rooted one (SPINECRAWLERUPROOTED is the
form that walks); base_form is for counting and values, so the direction does not matter
there. Not tech_alias: that is "counts as for a requirement", and would make an orbital command
a command center, a lair a hatchery, a warp gate a gateway.

  base_form(name)   the unit it is a form of (itself when it is no form): for counting and for
                    values ("2 siege tanks" counts sieged ones; a sieged tank is worth a tank)
  forms(name)       every form of its unit, the base first
  expand(names)     a list as written in config: a base name stands for every form of it, a
                    form for itself only. [OBSERVER] means an observer in either mode;
                    [WIDOWMINEBURROWED] a burrowed mine only, not one walking (what is hidden
                    depends on the form)
"""

from __future__ import annotations

from collections.abc import Iterable
from functools import cache

from sc2.dicts.unit_unit_alias import UNIT_UNIT_ALIAS


@cache
def _aliases() -> dict[str, str]:
    return {form.name: base.name for form, base in UNIT_UNIT_ALIAS.items()}


@cache
def _forms() -> dict[str, tuple[str, ...]]:
    out: dict[str, list[str]] = {}
    for form, base in sorted(_aliases().items()):
        out.setdefault(base, [base]).append(form)
    return {base: tuple(names) for base, names in out.items()}


def base_form(name: str) -> str:
    """The unit `name` is a form of; `name` itself when it is none."""
    return _aliases().get(name, name)


def forms(name: str) -> tuple[str, ...]:
    """Every form of the unit `name` is (or is a form of), its base first."""
    base = base_form(name)
    return _forms().get(base, (base,))


def expand(names: Iterable[str]) -> frozenset[str]:
    """A type list from config: a base name with every form of it, a form name by itself."""
    out: set[str] = set()
    for name in names:
        out.update(forms(name) if base_form(name) == name else (name,))
    return frozenset(out)
