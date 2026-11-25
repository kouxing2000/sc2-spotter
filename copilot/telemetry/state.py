"""The copilot's state for the log (Steven, 2026-11-24: logging good enough to find what to
improve and to debug a problem).

`state_sample`: every `telemetry.state_every_s` game seconds a `state` event (the bank, supply,
army supply, income per minute, workers on minerals and on gas, the money held, leases per
behavior): what the macro rules are tuned against. RunStats sums it up for the summary's bank
line.

`mark_state`: what a `!bug <note>` mark keeps (copilot/pipeline.py: Copilot.mark), the moment
Steven saw the copilot do something wrong: that sample, plus each base and gas building, every
lease with its reason, the money held and what for, the build step, the switches, the coach's
last lines and the copilot's last commands (the ledger's, by behavior). `mark_text` is the
same for copilot.log, a few readable lines.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from copilot.config import LOOPS_PER_SECOND
from copilot.telemetry.runlog import clock_text

if TYPE_CHECKING:
    from copilot.lease.models import IssuedCommand, Lease
    from copilot.macro.base import Hold
    from copilot.races.base import RaceProfile
    from copilot.snapshot import Snapshot


def ability_name(ability_id: int) -> str:
    """AbilityId's name (HARVEST_GATHER_SCV), or the number for an id burnysc2 lacks."""
    from sc2.ids.ability_id import AbilityId

    try:
        return AbilityId(ability_id).name
    except ValueError:
        return str(ability_id)


def state_sample(
    snap: Snapshot, race: RaceProfile, leases: Iterable[Lease], holds: Sequence[Hold]
) -> dict[str, Any]:
    """One `state` event's fields: one pass over the own units (finished bases and gas)."""
    on_minerals = on_gas = 0
    for u in snap.own.values():
        if u.build_progress < 1.0:
            continue
        if u.type_name in race.townhalls:
            on_minerals += u.assigned_harvesters
        elif u.type_name in race.gas_buildings:
            on_gas += u.assigned_harvesters
    return {
        "t": round(snap.time, 1),
        "minerals": snap.minerals,
        "vespene": snap.vespene,
        "supply": [round(snap.supply_used), round(snap.supply_cap)],
        "army_supply": round(snap.supply_army),
        "worker_supply": round(snap.supply_workers),
        "on_minerals": on_minerals,
        "on_gas": on_gas,
        "income": [round(snap.income_minerals), round(snap.income_vespene)],  # a minute
        "held": sum(h.held for h in holds),
        "leases": dict(sorted(Counter(lease.behavior for lease in leases).items())),
    }


def lease_rows(leases: Iterable[Lease], snap: Snapshot) -> list[dict[str, Any]]:
    return [
        {
            "tag": lease.tag,
            "unit": lease.unit_type,
            "behavior": lease.behavior,
            "reason": lease.reason,
            "priority": lease.priority,
            "for_s": round((snap.loop - lease.start_loop) / LOOPS_PER_SECOND, 1),
            "last": ability_name(lease.last_issued.command.ability_id)
            if lease.last_issued is not None
            else None,
        }
        for lease in leases
    ]


def hold_rows(holds: Iterable[Hold]) -> list[dict[str, Any]]:
    return [
        {"who": h.who, "item": h.item, "cost": h.cost, "held": h.held, "since": round(h.since, 1)}
        for h in holds
    ]


def command_rows(records: Iterable[IssuedCommand], snap: Snapshot) -> list[dict[str, Any]]:
    """The ledger's last commands, oldest first: when, whose, which unit, what."""
    rows = []
    for r in records:
        unit = snap.own.get(r.tag)
        c = r.command
        target: Any = c.target_tag
        if c.target_point is not None:
            target = [round(c.target_point[0], 1), round(c.target_point[1], 1)]
        rows.append(
            {
                "t": round(r.loop / LOOPS_PER_SECOND, 1),
                "behavior": r.behavior,
                "tag": r.tag,
                "unit": unit.type_name if unit is not None else None,
                "ability": ability_name(c.ability_id),
                "target": target,
                "queue": c.queue,
            }
        )
    return rows


def mark_text(mark: Mapping[str, Any]) -> str:
    """copilot.log's lines for one mark (the note as typed: UTF-8 there)."""
    s = mark.get("state") or {}
    supply = s.get("supply") or [0, 0]
    income = s.get("income") or [0, 0]
    lines = [
        f"[mark #{mark.get('n')}] {mark.get('clock')} (loop {mark.get('loop')}) "
        f"note: {mark.get('note') or '-'}",
        f"  bank {s.get('minerals')}/{s.get('vespene')}, supply {supply[0]}/{supply[1]} "
        f"(army {s.get('army_supply')}), income {income[0]}/{income[1]} a minute, "
        f"workers on minerals {s.get('on_minerals')}, on gas {s.get('on_gas')}, "
        f"held {s.get('held')}",
    ]
    build = mark.get("build") or {}
    if build:
        lines.append(
            f"  build: {build.get('done')}/{build.get('steps')} done, next {build.get('current')}"
        )
    switches = mark.get("switches") or {}
    if switches:
        off = ", ".join(switches.get("off") or []) or "none"
        modes = ", ".join(f"{k} {v}" for k, v in (switches.get("modes") or {}).items())
        lines.append(
            f"  switches: master {'on' if switches.get('master') else 'off'}; off: {off}; {modes}"
        )
    for h in mark.get("holds") or []:
        lines.append(
            f"  holds {h['held']}/{h['cost']} for {h['item']} "
            f"({h['who']}, since {clock_text(h['since'])})"
        )
    for row in mark.get("leases") or []:
        lines.append(
            f"  lease {row['behavior']} {row['unit']} {row['tag']} for {row['for_s']} s: "
            f"{row['reason'] or '-'}; last {row['last'] or '-'}"
        )
    for said in mark.get("coach_said") or []:
        lines.append(
            f"  coach {clock_text(said.get('t'))} {said.get('rule')}: {said.get('text')}"
            + ("" if said.get("spoken") else f" (not spoken: {said.get('why')})")
        )
    for c in mark.get("commands") or []:
        lines.append(
            f"  sent {clock_text(c['t'])} {c['behavior'] or '?'} {c['unit'] or '?'} {c['tag']} "
            f"{c['ability']}"
            + (f" -> {c['target']}" if c["target"] is not None else "")
            + (" (queued)" if c["queue"] else "")
        )
    return "\n".join(lines)
