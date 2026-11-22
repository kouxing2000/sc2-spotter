"""Post-game summary (section 10): per behavior, how often it took a unit, how often the human
took it back (the override rate; > 30 % means it gets in the way), how long leases lasted, and
on_step timing against the 20 ms budget (gate G1 wants p95 < 20 ms)."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from copilot.config import LOOPS_PER_SECOND

OVERRIDE_RATE_LIMIT = 0.30
ON_STEP_P95_BUDGET_MS = 20.0


def percentiles(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"n": 0}
    ordered = sorted(values)

    def pick(q: float) -> float:
        return round(ordered[min(len(ordered) - 1, int(q * len(ordered)))], 3)

    return {"n": len(ordered), "p50": pick(0.50), "p95": pick(0.95), "max": round(ordered[-1], 3)}


class RunStats:
    """Collects lease events and step times; also an event sink (it ignores other events)."""

    def __init__(self) -> None:
        self.acquires: Counter[str] = Counter()
        self.releases: dict[str, Counter[str]] = defaultdict(Counter)
        self.durations: dict[str, list[int]] = defaultdict(list)
        self.over_max: Counter[str] = Counter()
        self.override_signals: Counter[str] = Counter()
        self.superseded = 0  # accidental: a bot command overwrote a human command
        self.superseded_group = 0  # deliberate: a lease re-asserted over a group order
        self.group_orders_kept = 0
        self.group_order_reasserts = 0
        self.step_ms: list[float] = []

    def emit(self, kind: str, /, **fields: Any) -> None:
        if kind == "superseded_human_command":
            if fields.get("deliberate"):
                self.superseded_group += 1
            else:
                self.superseded += 1
        elif kind == "group_order_kept":
            self.group_orders_kept += 1
        elif kind == "group_order_reassert":
            self.group_order_reasserts += 1
        if kind != "lease":
            return
        behavior = str(fields.get("behavior"))
        if fields.get("event") == "acquire":
            self.acquires[behavior] += 1
            return
        reason = str(fields.get("reason"))
        self.releases[behavior][reason] += 1
        duration = int(fields.get("duration_loops", 0))
        self.durations[behavior].append(duration)
        if duration > int(fields.get("max_loops", duration)):
            self.over_max[behavior] += 1
        if reason == "human_override":
            self.override_signals[str(fields.get("signal") or "?")] += 1

    def record_step_ms(self, ms: float) -> None:
        self.step_ms.append(ms)

    def summary(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        behaviors: dict[str, Any] = {}
        for behavior in sorted(set(self.acquires) | set(self.releases)):
            releases = self.releases.get(behavior, Counter())
            ended = sum(releases.values())
            durations = self.durations.get(behavior, [])
            overrides = releases.get("human_override", 0)
            behaviors[behavior] = {
                "acquires": self.acquires.get(behavior, 0),
                "releases": dict(releases),
                # PREEMPTED hands the unit to another behavior; it is not a finished takeover.
                "human_override_rate": round(overrides / (ended - releases.get("preempted", 0)), 3)
                if ended - releases.get("preempted", 0)
                else None,
                "mean_duration_s": round(sum(durations) / len(durations) / LOOPS_PER_SECOND, 3)
                if durations
                else None,
                "max_duration_loops": max(durations) if durations else None,
                "over_max_loops": self.over_max.get(behavior, 0),
            }
        out: dict[str, Any] = {
            "behaviors": behaviors,
            "override_signals": dict(self.override_signals),
            # Accidental overwrites only; group-order re-asserts are counted apart (on purpose).
            "superseded_human_commands": self.superseded,
            "superseded_group_orders": self.superseded_group,
            "group_orders_kept": self.group_orders_kept,
            "group_order_reasserts": self.group_order_reasserts,
            "on_step_ms": percentiles(self.step_ms),
        }
        if extra:
            out.update(extra)
        return out


def format_summary(summary: dict[str, Any]) -> str:
    """Plain-ASCII terminal text (the Windows console is cp1252)."""
    lines = ["Copilot post-game summary"]
    behaviors = summary.get("behaviors", {})
    if not behaviors:
        lines.append("  no leases this game")
    for behavior, b in behaviors.items():
        rate = b["human_override_rate"]
        rate_text = "n/a" if rate is None else f"{rate:.0%}"
        flag = (
            "  <-- over 30%: it gets in the way, tune or turn off"
            if (rate is not None and rate > OVERRIDE_RATE_LIMIT)
            else ""
        )
        mean = b["mean_duration_s"]
        lines.append(
            f"  {behavior}: {b['acquires']} takeovers, human override {rate_text}{flag}, "
            f"mean {'n/a' if mean is None else f'{mean:.2f}s'}"
        )
        releases = ", ".join(f"{k} {v}" for k, v in sorted(b["releases"].items()))
        lines.append(f"    ended: {releases or 'none'}; over max_loops: {b['over_max_loops']}")
    step = summary.get("on_step_ms", {})
    if step.get("n"):
        verdict = "ok" if step["p95"] < ON_STEP_P95_BUDGET_MS else "OVER the 20 ms budget"
        lines.append(
            f"  on_step: p50 {step['p50']:.2f} ms, p95 {step['p95']:.2f} ms ({verdict}), "
            f"max {step['max']:.2f} ms over {step['n']} steps"
        )
    signals = summary.get("override_signals") or {}
    if signals:
        lines.append(
            "  overrides by signal: " + ", ".join(f"{k} {v}" for k, v in sorted(signals.items()))
        )
    ledger = summary.get("ledger")
    if ledger:
        lines.append(
            f"  ledger: {ledger['issued']} sent, {ledger['echoes']} echoes, "
            f"{ledger['echoes_missing']} never echoed, {ledger['refused']} refused"
        )
    if summary.get("group_orders_kept"):
        lines.append(
            f"  group orders that kept a lease: {summary['group_orders_kept']} "
            f"(bot re-sent its command {summary.get('group_order_reasserts', 0)} times, "
            f"{summary.get('superseded_group_orders', 0)} more by timing; on purpose)"
        )
    if summary.get("superseded_human_commands"):
        lines.append(
            f"  human commands overwritten by a bot command in the same instant: "
            f"{summary['superseded_human_commands']}"
        )
    return "\n".join(lines)
