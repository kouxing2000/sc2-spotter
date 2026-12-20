"""Post-game summary (section 10): per behavior, how often it took a unit, how often the human
took it back (the override rate; > 30 % means it gets in the way), how long leases lasted, and
on_step timing against the 20 ms budget (gate G1 wants p95 < 20 ms).

Phase 3 (gate G3): the coach's lines per rule, and for each supply block how long before it
the first supply_soon warning was spoken since the block before it (G3: at least 5 s)."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from copilot.config import LOOPS_PER_SECOND
from copilot.telemetry.bases import bases_summary, format_bases

OVERRIDE_RATE_LIMIT = 0.30
# taken back is how he ends these, not a sign they get in the way (scout_run, 2026-12-07: "cancel
# is just give it a new command?"): no flag over the limit
ENDED_BY_HIM = frozenset({"scout_run"})
ON_STEP_P95_BUDGET_MS = 20.0
SUPPLY_WARN_LEAD_S = 5.0  # gate G3: the supply warning at least this long before the block
SUPPLY_WARN_WINDOW_S = 60.0  # a warning older than this does not count for a block


def supply_blocked(supply_left: float, supply_cap: float, waiting: bool | None) -> bool:
    """A supply block, the summary's rule (deviation 213): below the 200 cap, while something
    waits for supply (`waiting`: the coach's supply_waiting found one); None (not known: no
    race, micro only) at 0 supply left, the old rule. RunStats counts with it, and the
    simtest's supply_blocked mark marks with it (scenarios/sim_detectors.py, deviation 225)."""
    if not 0 < supply_cap < 200:
        return False
    return supply_left <= 0 if waiting is None else waiting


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
        # leases a group order that is not an a-move took back (deviation 355)
        self.group_order_takebacks = 0
        self.step_ms: list[float] = []
        # Supply blocks: does auto_supply keep up? (Steven, G2). Below 200, while something
        # waits for supply (deviation 213: an idle production building, larva or a townhall
        # short of workers that could start its unit but for the supply; the coach's
        # supply_waiting); without that (micro only) 0 supply left. The old number, supply
        # used (with what is in production) at the cap, waiting or not: supply_capped_loops
        # (the scenarios that spawn their load by debug measure auto_supply with it)
        self.supply_blocked_loops = 0
        self.supply_blocks = 0
        self.supply_capped_loops = 0
        # (loop, blocked, capped) at the last step
        self._supply_last: tuple[int, bool, bool] | None = None
        self.block_start_loops: list[int] = []
        self.block_end_loops: list[int] = []
        self.supply_warn_loops: list[int] = []  # supply_soon lines that were spoken
        self.coach_lines: dict[str, Counter[str]] = defaultdict(Counter)  # rule -> why
        self.ui_errors = 0  # control-group requests the game refused
        self.kill_switch_offs = 0
        self.kill_switch_leases_left = 0  # leases still there in the frame it went off (G2: 0)
        self.base_samples: list[dict[str, Any]] = []  # `bases` events (copilot/telemetry/bases.py)
        self.holds: dict[str, list[float]] = defaultdict(list)  # item -> seconds of each hold
        # Steven's `!bug <note>` marks (Copilot.mark) and the `state` samples (telemetry/state.py)
        self.marks: list[dict[str, Any]] = []
        self.states: list[dict[str, Any]] = []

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
        elif kind == "group_order_taken":
            self.group_order_takebacks += 1
        elif kind == "ui_error":
            self.ui_errors += 1
        elif kind == "coach":
            rule = str(fields.get("rule"))
            self.coach_lines[rule]["spoken" if fields.get("spoken") else "not_spoken"] += 1
            if rule == "supply_soon" and fields.get("spoken"):
                self.supply_warn_loops.append(int(fields.get("loop", 0)))
        elif kind == "bases":
            self.base_samples.append(fields)
        elif kind == "hold":
            self.holds[str(fields.get("item"))].append(float(fields.get("seconds", 0.0)))
        elif kind == "mark":
            mark = {k: fields.get(k) for k in ("n", "clock", "t", "loop", "note", "source")}
            if fields.get("auto"):  # the simulated player's own (copilot simtest)
                mark |= {"auto": True, "detector": fields.get("detector")}
            self.marks.append(mark)
        elif kind == "state":
            self.states.append(fields)
        elif kind == "kill_switch":
            self.kill_switch_offs += 1
            self.kill_switch_leases_left += int(fields.get("leases_left", 0))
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

    def record_supply(
        self, loop: int, supply_left: float, supply_cap: float, waiting: bool | None = None
    ) -> bool | None:
        """Track the time blocked (cap below 200): while something waits for supply
        (`waiting`, deviation 213), or at 0 supply left without it (None); and the time at the
        cap either way (supply_capped_loops). Returns True when a block starts, False when one
        ends, None otherwise."""
        capped = supply_blocked(supply_left, supply_cap, None)
        blocked = supply_blocked(supply_left, supply_cap, waiting)
        change: bool | None = None
        if self._supply_last is not None:
            last_loop, was, was_capped = self._supply_last
            if was:
                self.supply_blocked_loops += loop - last_loop
            if was_capped:
                self.supply_capped_loops += loop - last_loop
            if blocked != was:
                change = blocked
        elif blocked:
            change = True
        if change:
            self.supply_blocks += 1
            self.block_start_loops.append(loop)
        elif change is False:
            self.block_end_loops.append(loop)
        self._supply_last = (loop, blocked, capped)
        return change

    def supply_warnings(self) -> dict[str, Any]:
        """Per supply block: seconds from the first spoken supply_soon since the block before
        it ended (at most SUPPLY_WARN_WINDOW_S back) to the block; None: no warning."""
        window = SUPPLY_WARN_WINDOW_S * LOOPS_PER_SECOND
        leads: list[float | None] = []
        for i, block in enumerate(self.block_start_loops):
            since = block - window
            if i > 0 and i - 1 < len(self.block_end_loops):
                since = max(since, self.block_end_loops[i - 1])
            before = [w for w in self.supply_warn_loops if since <= w <= block]
            leads.append(round((block - min(before)) / LOOPS_PER_SECOND, 1) if before else None)
        ahead = sum(1 for lead in leads if lead is not None and lead >= SUPPLY_WARN_LEAD_S)
        return {"blocks": len(leads), "warned_ahead": ahead, "leads_s": leads}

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
            "group_order_takebacks": self.group_order_takebacks,
            "on_step_ms": percentiles(self.step_ms),
            "supply_blocked_s": round(self.supply_blocked_loops / LOOPS_PER_SECOND, 1),
            "supply_blocks": self.supply_blocks,
            # at the cap, waiting or not (the old supply_blocked_s; deviation 213)
            "supply_capped_s": round(self.supply_capped_loops / LOOPS_PER_SECOND, 1),
            "coach": {rule: dict(c) for rule, c in sorted(self.coach_lines.items())},
            "supply_warnings": self.supply_warnings(),
            "ui_errors": self.ui_errors,
            "kill_switch_offs": self.kill_switch_offs,
            "kill_switch_leases_left": self.kill_switch_leases_left,
        }
        if self.base_samples:
            out["bases"] = bases_summary(self.base_samples)
        if self.holds:  # money held for something (Steven, 2026-11-24: as short as possible)
            out["holds"] = {
                item: {
                    "count": len(v),
                    "mean_s": round(sum(v) / len(v), 2),
                    "max_s": round(max(v), 2),
                    "total_s": round(sum(v), 1),
                }
                for item, v in sorted(self.holds.items())
            }
        if self.states:
            out["economy"] = economy(self.states)
        out["marks"] = list(self.marks)
        if extra:
            out.update(extra)
        return out


def economy(states: list[dict[str, Any]]) -> dict[str, Any]:
    """From the `state` samples: the bank kept (mean, most), income and workers at the end."""
    n = len(states)
    last = states[-1]
    return {
        "samples": n,
        "mean_bank": [
            round(sum(s["minerals"] for s in states) / n),
            round(sum(s["vespene"] for s in states) / n),
        ],
        "most_bank": [max(s["minerals"] for s in states), max(s["vespene"] for s in states)],
        "end_income": last.get("income"),
        "end_workers": [last.get("on_minerals"), last.get("on_gas")],
        "end_supply": last.get("supply"),
        "end_army_supply": last.get("army_supply"),
    }


def format_marks(marks: list[dict[str, Any]]) -> list[str]:
    """The `!bug` marks, with their game times (jump there in the replay). The note as typed:
    UTF-8 (a cp1252 console shows it escaped, the window as typed)."""
    if not marks:
        return []
    lines = [f"  marks (!bug): {len(marks)}, at these game times in the replay:"]
    lines += [
        f"    #{m.get('n')} {m.get('clock')}  "
        + (f"[auto: {m.get('detector')}] " if m.get("auto") else "")
        + f"{m.get('note') or '-'}"
        for m in marks
    ]
    return lines


def format_summary(summary: dict[str, Any]) -> str:
    """Plain-ASCII terminal text (the Windows console is cp1252)."""
    lines = ["SC2 Spotter post-game summary"]
    behaviors = summary.get("behaviors", {})
    if not behaviors:
        lines.append("  no leases this game")
    for behavior, b in behaviors.items():
        rate = b["human_override_rate"]
        rate_text = "n/a" if rate is None else f"{rate:.0%}"
        flag = (
            "  <-- over 30%: it gets in the way, tune or turn off"
            if (rate is not None and rate > OVERRIDE_RATE_LIMIT and behavior not in ENDED_BY_HIM)
            else ""
        )
        mean = b["mean_duration_s"]
        lines.append(
            f"  {behavior}: {b['acquires']} takeovers, human override {rate_text}{flag}, "
            f"mean {'n/a' if mean is None else f'{mean:.2f}s'}"
        )
        releases = ", ".join(f"{k} {v}" for k, v in sorted(b["releases"].items()))
        lines.append(f"    ended: {releases or 'none'}; over max_loops: {b['over_max_loops']}")
    left = summary.get("selected_workers_left") or {}
    if left:  # deviation 348: a worker you had selected was yours
        rows = []
        for behavior, row in sorted(left.items()):
            steps = ", ".join(f"{k} {v}" for k, v in sorted(row.items()) if k != "times")
            rows.append(f"{behavior} {row.get('times', 0)} times ({steps} steps)")
        lines.append("  workers you had selected, left alone: " + "; ".join(rows))
    lines.extend(_coach_lines(summary))
    if summary.get("kill_switch_offs"):
        left = summary.get("kill_switch_leases_left", 0)
        lines.append(
            f"  kill switch: turned off {summary['kill_switch_offs']} times, "
            f"leases left in that frame: {left}" + ("  <-- G2 FAIL" if left else "")
        )
    if "supply_blocks" in summary:
        # something waited for supply (deviation 213); a summary from before has no capped
        capped = summary.get("supply_capped_s")
        at_cap = f" (at the cap {capped} s)" if capped else ""
        if summary["supply_blocks"]:
            lines.append(
                f"  supply blocked: {summary['supply_blocked_s']} s in total, "
                f"{summary['supply_blocks']} times{at_cap}"
            )
        else:
            lines.append(f"  supply blocked: never{at_cap}")
    placement = summary.get("placement")
    if placement and placement.get("spots"):  # Protoss: where the copilot's pylons went
        gap = placement.get("min_gap")
        tiers = ", ".join(f"{k} {v}" for k, v in sorted(placement.get("tiers", {}).items()))
        lines.append(
            f"  pylon spots: {placement['spots']}, closest two {'n/a' if gap is None else gap} "
            f"apart (setting {placement.get('min_spacing')}); {tiers}"
        )
    step = summary.get("on_step_ms", {})
    if step.get("n"):
        verdict = "ok" if step["p95"] < ON_STEP_P95_BUDGET_MS else "OVER the 20 ms budget"
        lines.append(
            f"  on_step: p50 {step['p50']:.2f} ms, p95 {step['p95']:.2f} ms ({verdict}), "
            f"max {step['max']:.2f} ms over {step['n']} steps"
        )
    lines.extend(format_bases(summary.get("bases") or {}))
    eco = summary.get("economy")
    if eco:
        bank, most, income = eco["mean_bank"], eco["most_bank"], eco.get("end_income") or [0, 0]
        lines.append(
            f"  bank: mean {bank[0]} minerals / {bank[1]} gas unspent (most {most[0]} / "
            f"{most[1]}); at the end income {income[0]} / {income[1]} a minute"
        )
    for item, h in (summary.get("holds") or {}).items():
        lines.append(
            f"  money held for {item}: {h['count']} times, mean {h['mean_s']} s, "
            f"longest {h['max_s']} s"
        )
    for behavior, report in sorted((summary.get("reports") or {}).items()):
        if isinstance(report, dict) and report.get("line"):  # a behavior's own (Zerg's queens)
            lines.append(f"  {behavior}: {report['line']}")
    signals = summary.get("override_signals") or {}
    if signals:
        lines.append(
            "  overrides by signal: " + ", ".join(f"{k} {v}" for k, v in sorted(signals.items()))
        )
    ledger = summary.get("ledger")
    if ledger:
        dropped = ledger.get("dropped") or {}
        lines.append(
            f"  ledger: {ledger['issued']} sent, {ledger['echoes']} echoes, "
            f"{ledger['echoes_missing']} never echoed, {ledger['refused']} refused"
            + (f", {sum(dropped.values())} dropped by the game" if dropped else "")
        )
        if dropped:  # taken, not carried out: you spent first, the target died (deviation 166)
            whose = ledger.get("dropped_by_behavior") or {}
            lines.append(
                "    dropped: "
                + ", ".join(f"{k} {v}" for k, v in sorted(dropped.items()))
                + " ("
                + ", ".join(f"{k} {v}" for k, v in sorted(whose.items()))
                + ")"
            )
        # whose went missing, and what the game refused (deviation 84)
        missing = ledger.get("missing_by_behavior") or {}
        if missing:
            lines.append(
                "    never echoed by behavior: "
                + ", ".join(f"{k} {v}" for k, v in sorted(missing.items()))
            )
        errors = ledger.get("game_errors") or {}
        if errors:
            whose = ledger.get("errors_by_behavior") or {}
            lines.append(
                "    refused by the game: "
                + ", ".join(f"{k} {v}" for k, v in sorted(errors.items()))
                + " ("
                + ", ".join(f"{k} {v}" for k, v in sorted(whose.items()))
                + ")"
            )
    if summary.get("group_orders_kept"):
        lines.append(
            f"  group orders that kept a lease: {summary['group_orders_kept']} "
            f"(your a-moves on the ground; bot re-sent its command "
            f"{summary.get('group_order_reasserts', 0)} times, "
            f"{summary.get('superseded_group_orders', 0)} more by timing; on purpose)"
        )
    if summary.get("group_order_takebacks"):  # deviation 355
        lines.append(
            f"  group orders that took a lease back: {summary['group_order_takebacks']} "
            "(right-click, move, stop...: yours at once, as an order to one unit)"
        )
    if summary.get("superseded_human_commands"):
        lines.append(
            f"  human commands overwritten by a bot command in the same instant: "
            f"{summary['superseded_human_commands']}"
        )
    lines.extend(format_marks(summary.get("marks") or []))
    return "\n".join(lines)


def _coach_lines(summary: dict[str, Any]) -> list[str]:
    lines = []
    coach = summary.get("coach") or {}
    if coach:
        spoken = sum(c.get("spoken", 0) for c in coach.values())
        missed = sum(c.get("not_spoken", 0) for c in coach.values())
        per_rule = ", ".join(f"{rule} {c.get('spoken', 0)}" for rule, c in coach.items())
        lines.append(f"  coach: {spoken} lines spoken ({per_rule}), {missed} not spoken")
    build = summary.get("build")
    if build:
        current = build.get("current")
        lines.append(
            f"  build: {build['done']}/{build['steps']} steps done"
            + (f" (next: {current})" if current else "")
            + (" (paused)" if build.get("paused") else "")
        )
        # its prompts paused (build_pause, deviation 366), and a !build that ended it
        pause = build.get("pause")
        if pause:
            named = f"!build {pause['key']} named" if pause.get("key") else "no build named"
            resumed = pause.get("resumed")
            lines.append(
                f"    build paused at {pause.get('clock')}: {pause.get('stuck')} stuck, you went "
                f"{', '.join(pause.get('tech') or [])}; {named}"
                + (f"; resumed at {resumed.get('clock')}" if resumed else "")
            )
        # changed in game with !build
        for s in build.get("switches") or []:
            lines.append(
                f"    build changed at {s.get('clock')}: {s.get('from') or 'none'} -> "
                f"{s.get('to') or 'none'} (!build)"
            )
    group = summary.get("auto_group")
    if group and (group.get("done") or group.get("skipped_steps")):
        skipped = ", ".join(f"{k} {v}" for k, v in sorted(group["skipped_steps"].items()))
        waited = group.get("waited_updates") or {}
        updates = ", ".join(f"{k} {v}" for k, v in sorted(waited.items()))
        lines.append(
            f"  auto group: army put in the group {group['done']} times"
            + (f" ({summary['ui_errors']} refused by the game)" if summary.get("ui_errors") else "")
            + (f"; updates that waited ({updates})" if updates else "")
            + (f"; steps waited ({skipped})" if skipped else "")
            + (
                f"; your selection changed {group['selection_changed']} times"
                if group.get("selection_changed")
                else ""
            )
        )
    if group and (group.get("buildings_added") or group.get("wrapped")):
        wrapped = group.get("wrapped") or {}
        kinds = ", ".join(f"{k} {v}" for k, v in sorted(wrapped.items()))
        held = group.get("buildings_waited_updates") or {}
        waits = ", ".join(f"{k} {v}" for k, v in sorted(held.items()))
        lines.append(
            f"  auto group: {group.get('buildings_added', 0)} production buildings put in their"
            " group"
            + (f" (updates that waited: {waits})" if waits else "")
            + f"; {sum(wrapped.values())} requests gave your selection back ({kinds})"
        )
    warnings = summary.get("supply_warnings") or {}
    blocks = warnings.get("blocks", 0)
    if blocks:
        leads = ", ".join("none" if v is None else f"{v} s" for v in warnings["leads_s"])
        line = (
            f"  supply warnings: {warnings['warned_ahead']} of {blocks} blocks warned "
            f">= {SUPPLY_WARN_LEAD_S:.0f} s ahead (leads: {leads})"
        )
        if summary.get("auto_supply_mode") == "auto":
            line += "; supply reminders are off while auto_supply is on auto"
        lines.append(line)
    return lines
