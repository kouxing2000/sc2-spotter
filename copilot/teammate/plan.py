"""What the teammate builds next (T1, Protoss): pure decisions over counts, so they are tested
without SC2 (tests/test_teammate.py). copilot/teammate/teammate.py counts and carries them out.

  opening   config teammate.opening: each step once its supply is reached, in order (a step
            that cannot happen, an assimilator with no free geyser or a nexus with no free
            base, is skipped)
  then      a pylon when the free supply (pylons on the way counted) is under supply_ahead + 2
            a producer (nexus, gateway); a nexus when the bases it has are expand_at full and
            none is on the way (max_bases); the cybernetics core if it has none; two
            assimilators a finished base once it has 20 probes, while it has little gas
            banked (GAS_ENOUGH); a gateway while it has fewer than gateways_per_base a
            finished base and money left over
  gas       workers_per_gas probes an assimilator; one from GAS_SAVE_FROM banked until it is
            back under GAS_RESUME_BELOW (a gap, so it does not switch every few seconds)
  probes    while fewer than max_workers and the room its bases give (on the way too; a
            base: workers_per_base on minerals and two assimilators)
  units     gateway units by teammate.army_mix (army.produce_order: the type furthest below
            its share first); stalkers need the core and gas
No warp gate research in T1: gateways train their units (warp-ins need power fields and
placement queries for each unit; later).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from copilot.config import TeammateConfig, TeammateStep
from copilot.teammate.army import produce_order

SUPPLY_CAP = 200
NEXUS_SUPPLY = 15
PYLON_SUPPLY = 8
GAS_FROM_WORKERS = 20  # the after-opening assimilators wait for this many probes
GATEWAY_SPARE = 250  # minerals left over before another gateway (after the opening)
# gas banked: no more assimilators (gateway units are mostly minerals: a simulated game
# banked 1200 gas with four assimilators full, 2026-12-13)
GAS_ENOUGH = 150
# one probe an assimilator from GAS_SAVE_FROM banked, workers_per_gas again under
# GAS_RESUME_BELOW: one rule at 400 switched back and forth as the bank went 360-430
# (Steven's first game, 2026-12-14)
GAS_SAVE_FROM = 200
GAS_RESUME_BELOW = 100


def gas_saving(gas: int, saving: bool) -> bool:
    """Whether it keeps one probe an assimilator now (`saving`: it did until now)."""
    return gas >= GAS_RESUME_BELOW if saving else gas >= GAS_SAVE_FROM


def gas_workers(per_gas: int, saving: bool) -> int:
    """Probes it keeps on each assimilator."""
    return min(per_gas, 1) if saving else per_gas


@dataclass(frozen=True)
class Economy:
    t: float
    supply_used: int
    supply_cap: int  # finished nexuses and pylons
    minerals: int  # in the bank, buildings on the way already taken off
    gas: int
    workers: int
    bases_ready: int
    bases: int  # finished, building and ordered
    pylons_coming: int  # building and ordered
    gateways: int  # finished, building and ordered
    cores: int  # finished, building and ordered
    cores_ready: int
    assimilators: int  # finished, building and ordered
    assimilators_ready: int
    free_geysers: int  # near its finished or building nexuses, none on them
    producers: int  # finished nexuses and gateways
    mineral_workers: int
    mineral_room: int  # workers_per_base a finished nexus
    # finished and building nexuses, not one a probe only walks to: the probe target counts
    # these (an expansion refused four times made probes for a base it never had, 2026-12-14)
    bases_started: int = 0
    # bases it could take (copilot.teams.free_bases); 0: no nexus is wanted
    free_bases: int = 1


def supply_needed(e: Economy, cfg: TeammateConfig) -> bool:
    if e.supply_cap + PYLON_SUPPLY * e.pylons_coming >= SUPPLY_CAP:
        return False
    free = e.supply_cap + PYLON_SUPPLY * e.pylons_coming - e.supply_used
    return free < cfg.supply_ahead + 2 * e.producers


def supply_blocked(e: Economy) -> bool:
    """At its supply cap with no pylon coming: a pylon now, opening or not (S10r: its first
    pylon given up, the opening past it waited at 15/15 all game)."""
    return e.supply_used >= e.supply_cap and e.pylons_coming == 0 and e.supply_cap < SUPPLY_CAP


def opening_step(steps: Sequence[TeammateStep], index: int, e: Economy) -> tuple[int, str | None]:
    """(the index to keep, the item to make now or None). Steps that cannot happen are
    skipped (the index moves past them)."""
    while index < len(steps):
        step = steps[index]
        if (step.item == "ASSIMILATOR" and e.free_geysers == 0) or (
            step.item == "NEXUS" and e.free_bases == 0
        ):
            index += 1
            continue
        if e.supply_used < step.supply:
            return index, None
        return index, step.item
    return index, None


def after_opening(e: Economy, cfg: TeammateConfig) -> list[str]:
    """The buildings it wants now, most wanted first."""
    out: list[str] = []
    if supply_needed(e, cfg):
        out.append("PYLON")
    full = e.mineral_room > 0 and e.mineral_workers >= cfg.expand_at * e.mineral_room
    if e.bases < cfg.max_bases and e.bases == e.bases_ready and full and e.free_bases > 0:
        out.append("NEXUS")
    if e.cores == 0:
        out.append("CYBERNETICSCORE")
    if (
        e.free_geysers > 0
        and e.assimilators < 2 * e.bases_ready
        and e.workers >= GAS_FROM_WORKERS
        and e.gas < GAS_ENOUGH
    ):
        out.append("ASSIMILATOR")
    if e.gateways < int(cfg.gateways_per_base * e.bases_ready) and e.minerals >= GATEWAY_SPARE:
        out.append("GATEWAY")
    return out


def worker_target(e: Economy, cfg: TeammateConfig) -> int:
    """How many probes it wants now: a full base (minerals and two assimilators) for each
    nexus it has, finished or building. Counting only the assimilators it had stopped the
    opening at 16 supply: the 17 assimilator waited for probes that waited for it (first game,
    2026-12-13)."""
    bases = max(e.bases_started, e.bases_ready, 1)
    room = (cfg.workers_per_base + 2 * cfg.workers_per_gas) * bases
    return min(cfg.max_workers, room)


def wants_probe(e: Economy, cfg: TeammateConfig) -> bool:
    return e.workers < worker_target(e, cfg) and e.supply_used < e.supply_cap


def unit_choice(
    mix: Mapping[str, float],
    have: Mapping[str, float],
    allowed: Mapping[str, bool],
    affordable: Mapping[str, bool],
) -> str | None:
    """The gateway unit to train now: the mix's type furthest below its share that it may
    make (`allowed`: tech and supply), if it has the money for it; else None, and it waits.
    Taking a cheaper one instead made zealot after zealot while the gas piled up (first
    games: 11 zealots, 1 stalker, 1000 gas)."""
    total = sum(have.get(name, 0.0) for name in mix) + 1.0
    for name in produce_order(mix, have, total, frozenset()):
        if allowed.get(name, False):
            return name if affordable.get(name, False) else None
    return None
