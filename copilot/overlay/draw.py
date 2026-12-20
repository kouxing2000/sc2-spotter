"""In-game overlay (section 7) with debug draw: a circle and a label on every leased unit, and a
status line in the top-left corner.

All text is ASCII: S4 showed that SC2 drops a whole debug string containing any non-ASCII
character (docs/progress.md deviation 12). "AI-split" stands for the spec's "AI·散", and
`Spotter ON | dodge:on split:on retreat:off ... | work:auto ... | leased 2` for
`Spotter ON | 躲✓ 散✓ 撤✗ ... | 接管 2` ("--": a micro behavior this game did not build).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from copilot.config import OverlayConfig
from copilot.control.names import shared_first, short_names
from copilot.control.switches import COACH_SWITCHES, coach_rule_on
from copilot.micro.registry import BEHAVIOR_IDS, MACRO_IDS

if TYPE_CHECKING:
    from sc2.client import Client

    from copilot.pipeline import Copilot
    from copilot.snapshot import Snapshot

# id -> its chat word (copilot/control/names.py): the shared behaviors, the races' own (Steven,
# 2026-11-22: "Yes, both"; their words in copilot/races/<race>.py) and the coach's rules
# switched on their own (deviation 190: "| plan:off" when one is off)
SHORT_NAMES = short_names()
STATUS_POS = (0.01, 0.01)
# The coach's lines (Phase 3), at overlay.coach_size (Steven, G3 game: "the text is small")
NEXT_POS = (0.01, 0.04)  # "Next: Barracks [B B] @16"
MAKE_POS = (0.01, 0.08)  # "Make: Marauder [D] at Barracks"
SAVE_POS = (0.01, 0.12)  # "Save 100: Pylon" while the copilot holds money (Steven, 2026-11-24)
NOTICE_POS = (0.01, 0.16)  # "Marked 3:12 (#1): ..." after a !bug (Copilot.notice_line)
# the build's plan (deviation 178): "PLAN: DEFEND (Hold the natural) -> ATTACK at Blink (0:35)"
PLAN_POS = (0.01, 0.20)
# the scout (deviation 186): "SCOUT: seen 1:20 ago | nat 1:40 | gas 2 | 1 Barracks"
SCOUT_POS = (0.01, 0.24)
# the Computer's reinforcements (deviation 264): "AI-reinforce: 4200 (70%) at main", a while
REINFORCE_POS = (0.01, 0.28)
MARKER_LIFT = 0.5
NOTICE_COLOR = (255, 255, 255)
SHADOW_OFFSET = (0.0012, 0.0016)
STATUS_COLOR = (0, 255, 0)
STATUS_COLOR_OFF = (255, 80, 80)
RING_MARGIN = 0.5
LABEL_LIFT = 1.0


def status_line(
    master: bool,
    switches: dict[str, bool],
    implemented: set[str],
    leased: int,
    muted: bool = False,
    modes: dict[str, str] | None = None,
    coach: bool = True,
    group: bool = True,
    coach_off: Sequence[str] = (),
) -> str:
    parts = []
    for behavior_id in BEHAVIOR_IDS:
        if behavior_id not in implemented:
            state = "--"
        else:
            state = "on" if switches.get(behavior_id, False) else "off"
        parts.append(f"{SHORT_NAMES[behavior_id]}:{state}")
    line = f"Spotter {'ON' if master else 'OFF'} | {' '.join(parts)}"
    if modes:
        # the shared ones first, then a race's own (by id: ASCII, S4)
        order = shared_first(modes, MACRO_IDS)
        line += " | " + " ".join(f"{SHORT_NAMES.get(m, m)}:{modes[m]}" for m in order)
    line += f" | leased {leased}"
    if not coach:
        line += " | coach:off"
    elif coach_off:  # the coach's rules that are off (deviation 190)
        line += " | " + " ".join(f"{SHORT_NAMES.get(r, r)}:off" for r in coach_off)
    if not group:
        line += " | group:off"
    return line + " | voice:off" if muted else line


def save_line(copilot: Copilot) -> str | None:
    """ "Save 100: Pylon" for each hold of this step (ASCII: the race's labels), or None."""
    if not copilot.holds:
        return None
    return "  ".join(
        f"Save {h.cost}: {copilot.coach.label(h.item)}" + (" (urgent)" if h.urgent else "")
        for h in copilot.holds
    )


def draw(client: Client, snap: Snapshot, copilot: Copilot, cfg: OverlayConfig) -> None:
    from sc2.position import Point3

    leases = copilot.manager.active()
    for lease in leases:
        unit = snap.own.get(lease.tag)
        behavior = copilot.behaviors.get(lease.behavior)
        if unit is None or behavior is None:
            continue
        x, y = unit.position
        client.debug_sphere_out(
            Point3((x, y, unit.height)), unit.radius + RING_MARGIN, color=behavior.color
        )
        client.debug_text_world(
            behavior.label, Point3((x, y, unit.height + LABEL_LIFT)), behavior.color, cfg.label_size
        )
    # a behavior's text on units of ours, a while after its lease (auto_chrono's "AI-chrono:
    # Carrier" on the building it boosted; deviation 340)
    for behavior_id, shows in copilot.hooks.labels:
        behavior = copilot.behaviors.get(behavior_id)
        if behavior is None:
            continue
        for tag, words in shows.labels(snap):
            unit = snap.own.get(tag)
            if unit is None:
                continue
            x, y = unit.position
            lift = Point3((x, y, unit.height + LABEL_LIFT))
            client.debug_text_world(words, lift, behavior.color, cfg.label_size)
    group = copilot.auto_group
    for tag in group.marked:  # a production building auto_group just put in its group
        unit = snap.own.get(tag)
        if unit is not None:
            x, y = unit.position
            lift = Point3((x, y, unit.height + LABEL_LIFT))
            client.debug_text_world(
                group.cfg.building_label, lift, group.cfg.buildings_color, cfg.label_size
            )
    line = status_line(
        copilot.switches.master,
        dict(copilot.switches.items()),
        set(copilot.behaviors),
        len(leases),
        copilot.speaker.muted,
        dict(copilot.switches.modes()),
        copilot.coach.enabled,
        copilot.auto_group.enabled,
        [r for r in COACH_SWITCHES if not coach_rule_on(copilot.coach.cfg, r)],
    )
    color = STATUS_COLOR if copilot.switches.master else STATUS_COLOR_OFF
    shadow = (STATUS_POS[0] + SHADOW_OFFSET[0], STATUS_POS[1] + SHADOW_OFFSET[1])
    client.debug_text_screen(line, shadow, color=(0, 0, 0), size=cfg.status_size)
    client.debug_text_screen(line, STATUS_POS, color=color, size=cfg.status_size)
    coach = copilot.cfg.coach
    # the plan's line and markers go with its switch (!plan off: deviation 190)
    plan = copilot.coach.plan if copilot.coach.cfg.plan.enabled else None
    scout = copilot.coach.scout
    for text, pos, color in (
        (copilot.coach.next_line, NEXT_POS, coach.color),
        (copilot.coach.make_line, MAKE_POS, coach.make_color),
        (save_line(copilot), SAVE_POS, cfg.save_color),
        (copilot.notice_line(snap.time), NOTICE_POS, NOTICE_COLOR),
        (plan.screen if plan is not None else None, PLAN_POS, coach.plan.color),
        (scout.screen if scout is not None else None, SCOUT_POS, coach.scout.color),
        (
            copilot.reinforce.notice_line(snap.time),
            REINFORCE_POS,
            copilot.cfg.reinforce.color,
        ),
    ):
        if text:
            shadow = (pos[0] + SHADOW_OFFSET[0] * 1.5, pos[1] + SHADOW_OFFSET[1] * 1.5)
            client.debug_text_screen(text, shadow, color=(0, 0, 0), size=cfg.coach_size)
            client.debug_text_screen(text, pos, color=color, size=cfg.coach_size)
    if plan is not None and coach.plan.show_targets:
        height = getattr(snap.terrain, "height", None)  # not in the Terrain protocol
        for marker in plan.markers:  # each squad's target (ASCII)
            x, y = marker.point
            ground = height(marker.point) if callable(height) else 0.0
            z = (ground if ground > float("-inf") else 0.0) + MARKER_LIFT
            client.debug_sphere_out(Point3((x, y, z)), coach.plan.marker_radius, coach.plan.color)
            client.debug_text_world(
                marker.text, Point3((x, y, z + 1.0)), coach.plan.color, cfg.label_size
            )
