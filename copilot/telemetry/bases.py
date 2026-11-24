"""Workers per base over the game (Steven, 2026-11-23: "not works for 2nd, 3rd bases?"): so the
next game's log says whether a new base filled, and how fast, without a replay.

Every `telemetry.bases_every_s` (5 s) of game time the pipeline emits one `bases` event, from
the snapshot in one pass over the own units (cheap: the on_step path):
  bases    [tag, x, y, build progress, assigned, ideal, minerals left] per own townhall
           (SC2's mineral worker count, as Steven sees it in game), finished or not; minerals
           left in its fields (copilot/macro/bases.py; None when one is out of sight)
  gas      [tag, its base's tag (0: none), build progress, assigned, ideal] per gas building
  workers  the race's workers in the observation (not those inside a gas building)
  idle     those with no order
RunStats keeps the samples; `bases_summary` turns them into the post-game summary's
"bases over time": one row a minute, and for each base when it finished and when it first
had its ideal (the same for each gas building), and the minerals each base had left at the end
(Steven, 2026-11-24: "考虑到每个矿的资源情况").
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from copilot.macro.bases import base_fields, minerals_left
from copilot.snapshot import Snapshot, distance

if TYPE_CHECKING:
    from copilot.races.base import RaceProfile

GAS_BASE_RADIUS = 12.0  # auto_gas's: a gas building this close to a townhall is that base's
ROW_EVERY_S = 60.0  # the summary's timeline: one row a minute


def base_sample(snap: Snapshot, race: RaceProfile) -> dict[str, Any]:
    """One `bases` event's fields (see the module docstring)."""
    halls = []
    gases = []
    workers = idle = 0
    for u in snap.own.values():
        name = u.type_name
        if name == race.worker:
            workers += 1
            idle += not u.orders
        elif name in race.townhalls:
            halls.append(u)
        elif name in race.gas_buildings:
            gases.append(u)
    halls.sort(key=lambda u: u.tag)
    fields = base_fields(snap, race.townhalls)
    finished = [h for h in halls if h.build_progress >= 1.0]
    gas_rows = []
    for g in sorted(gases, key=lambda u: u.tag):
        close = [h for h in finished if distance(h.position, g.position) <= GAS_BASE_RADIUS]
        base = min(close, key=lambda h: distance(h.position, g.position)).tag if close else 0
        gas_rows.append(
            [g.tag, base, round(g.build_progress, 2), g.assigned_harvesters, g.ideal_harvesters]
        )
    return {
        "t": round(snap.time, 1),
        "bases": [
            [
                h.tag,
                round(h.position[0]),
                round(h.position[1]),
                round(h.build_progress, 2),
                h.assigned_harvesters,
                h.ideal_harvesters,
                minerals_left(snap, fields.get(h.tag, [])),
            ]
            for h in halls
        ],
        "gas": gas_rows,
        "workers": workers,
        "idle": idle,
    }


def _clock(t: float | None) -> str:
    if t is None:
        return "-"
    return f"{int(t // 60)}:{int(t % 60):02d}"


def bases_summary(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """From the `bases` samples: each base numbered in the order it finished (#1 the main),
    when it finished, when it first had its ideal, the most it had; each gas building the
    same; and one row a minute: "4:00  #1 16/16 g3/3 g3/3 | #2 9/16 g0/3 | idle 0 of 38"."""
    if not samples:
        return {}
    done_at: dict[int, float] = {}
    full_at: dict[int, float] = {}
    most: dict[int, tuple[int, int]] = {}  # base -> (most assigned, ideal then)
    at: dict[int, tuple[int, int]] = {}
    gas_done: dict[int, float] = {}
    gas_full: dict[int, float] = {}
    gas_most: dict[int, int] = {}
    gas_base: dict[int, int] = {}
    left_end: dict[int, int | None] = {}  # base -> minerals left at its last sample
    left_most: dict[int, int] = {}  # base -> the most it had
    for s in samples:
        t = float(s["t"])
        for tag, x, y, progress, assigned, ideal, *rest in s["bases"]:
            at.setdefault(tag, (x, y))
            left = rest[0] if rest else None  # older logs have no minerals column
            left_end[tag] = left
            if left is not None:
                left_most[tag] = max(left_most.get(tag, 0), left)
            if progress < 1.0:
                continue
            done_at.setdefault(tag, t)
            if ideal > 0 and assigned >= ideal:
                full_at.setdefault(tag, t)
            if assigned > most.get(tag, (-1, 0))[0]:
                most[tag] = (assigned, ideal)
        for tag, base, progress, assigned, ideal in s["gas"]:
            if base:
                gas_base[tag] = base
            if progress < 1.0:
                continue
            gas_done.setdefault(tag, t)
            if ideal > 0 and assigned >= ideal:
                gas_full.setdefault(tag, t)
            gas_most[tag] = max(gas_most.get(tag, 0), assigned)
    order = sorted(done_at, key=lambda tag: (done_at[tag], tag))
    number = {tag: i + 1 for i, tag in enumerate(order)}
    bases = []
    for tag in order:
        full = full_at.get(tag)
        assigned, ideal = most.get(tag, (0, 0))
        bases.append(
            {
                "base": number[tag],
                "at": list(at[tag]),
                "done_s": done_at[tag],
                "full_s": full,
                "fill_s": round(full - done_at[tag], 1) if full is not None else None,
                "most": f"{assigned}/{ideal}",
                "minerals_left": left_end.get(tag),
                "minerals_most": left_most.get(tag),
            }
        )
    gas = []
    for tag in sorted(gas_done, key=lambda g: (gas_done[g], g)):
        full = gas_full.get(tag)
        gas.append(
            {
                "base": number.get(gas_base.get(tag, 0)),
                "done_s": gas_done[tag],
                "fill_s": round(full - gas_done[tag], 1) if full is not None else None,
                "most": gas_most.get(tag, 0),
            }
        )
    return {"bases": bases, "gas": gas, "timeline": _timeline(samples, number)}


def _timeline(samples: list[dict[str, Any]], number: dict[int, int]) -> list[str]:
    rows = []
    next_row = ROW_EVERY_S
    for s in samples:
        if float(s["t"]) < next_row:
            continue
        next_row = (float(s["t"]) // ROW_EVERY_S + 1) * ROW_EVERY_S
        gas_by_base: dict[int, list[str]] = {}
        for _, base, progress, assigned, ideal in s["gas"]:
            if progress >= 1.0:
                gas_by_base.setdefault(base, []).append(f"g{assigned}/{ideal}")
        parts = []
        for tag, _, _, progress, assigned, ideal, *_ in sorted(
            s["bases"], key=lambda b: number.get(b[0], 99)
        ):
            label = f"#{number[tag]}" if tag in number else "new"
            if progress < 1.0:
                parts.append(f"{label} {round(progress * 100)}%")
                continue
            parts.append(" ".join([f"{label} {assigned}/{ideal}", *gas_by_base.get(tag, [])]))
        rows.append(
            f"{_clock(float(s['t']))}  "
            + " | ".join(parts)
            + f" | idle {s['idle']} of {s['workers']}"
        )
    return rows


def format_bases(bases: dict[str, Any]) -> list[str]:
    """The post-game summary's lines (ASCII)."""
    if not bases:
        return []
    lines = ["  bases over time (mineral workers / ideal, gN/3 = a gas building):"]
    lines += [f"    {row}" for row in bases.get("timeline", [])]
    new = []
    for b in bases.get("bases", [])[1:]:
        fill = f"full after {b['fill_s']:.0f} s" if b["fill_s"] is not None else "never full"
        new.append(f"#{b['base']} done {_clock(b['done_s'])}, {fill} (most {b['most']})")
    if new:
        lines.append("  new bases: " + "; ".join(new))
    left = [
        f"#{b['base']} {b['minerals_left']} of {b['minerals_most']}"
        + (f" ({b['minerals_left'] / b['minerals_most']:.0%})" if b["minerals_most"] else "")
        for b in bases.get("bases", [])
        if b.get("minerals_left") is not None and b.get("minerals_most") is not None
    ]
    if left:
        lines.append("  minerals left at the end: " + ", ".join(left))
    gas = bases.get("gas", [])
    if gas:
        slow = [g for g in gas if g["fill_s"] is None or g["fill_s"] > 10]
        text = f"  gas: {len(gas)} built, {len(gas) - len(slow)} had 3 within 10 s"
        if slow:
            text += "; " + ", ".join(
                f"#{g['base'] or '?'} done {_clock(g['done_s'])} "
                + (f"full after {g['fill_s']:.0f} s" if g["fill_s"] is not None else "never full")
                + f" (most {g['most']})"
                for g in slow
            )
        lines.append(text)
    return lines
