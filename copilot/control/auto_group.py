"""auto_group: new army units go into control group 2, and group 2 is all army except what is in
group 1 (Steven, 2026-11-25: "现在我们会把新造出来的兵自动编队到 group 1，我在想能不能把新造
出来的兵默认编到 group 2"; "确保 group 2 里面的兵不在 group 1 里面。如果发现某个兵已经在
group 1 了，就把它从 group 2 里面去掉。"). Group 1 is his, set by hand; the copilot never changes
what is in it. (Before: all army in group 1, 2026-11-22, deviation 66. Groups 4, buildings, and
0, bases, were asked for too, but the API cannot select them.)

How: the API sets a control group from the current selection only (ActionUI.control_group), the
one selection it offers that fits is "all army" (select_army, the F2 key), and "steal"
(SetAndSteal, Ctrl+Alt+number) takes the selected units out of every other group. So, when
there is something to do, in ONE request (one game loop, so the human cannot act in between):

  1. Set `temp_group` (9) to the human's selection         (save it)
  2. select_army; Set `group` (2)                           (all army)
  3. Recall `exclude_group` (1); SetAndSteal it            (group 1 keeps its units, and they
                                                             leave group 2)
  4. Recall `temp_group`, or select_army (see below)        (give the selection back)

Step 3 only when group 1 has units. Something to do: new army units, or group 1 changed (its
count or its leader's type: the UI shows no tags of a group), so a unit he puts in group 1
leaves group 2 and one he takes out comes back.

The catch of step 3: the steal also takes group 1's units out of group 9, the saved selection,
and out of his other groups (0, 3-8). So the selection is given back exactly only when it holds
none of group 1's units, or all of them, or the whole army:
  - nothing of the army selected (a building, a worker): Recall 9;
  - as many units as group 1, of its leader's kind (he pressed 1, or a merge left it so), even
    when group 1 is the whole army: Recall 9. Group 9 is empty after the steal and the Recall
    leaves group 1 selected (measured in `scenario group`); the new units are not added;
  - the whole army selected (F2: every army unit there was at the last update, so the units
    that came since need not be): select_army again (it selects the new units too);
  - as many units as group 2 (he pressed 2): Recall 9;
  - he appended his selection to group 1 (Shift+1: group 1 grew by exactly the selection's
    size since the last update, and is more than it): the selection is in group 1 now, the
    steal takes it out of group 9 too, so it cannot come back as it was. The update ends with
    group 1 selected (`restore` "excluded": the group he just added to, which is what he
    commands next; Steven, 2026-11-26: "如果我把 group 2 的兵合到 group 1 里面，能不能自动从
    group 2 里面把所有在 group 1 里面的兵都去掉？"). Before, a part of group 2 merged waited
    for him to select something else, and a whole one was taken for "he pressed 2";
  - anything else may mix units of group 1 with others, and would come back without the ones
    of group 1: not done, it waits until he selects something else (`skipped`).
Each update's outcome is checked on the next step (`selection_kept`, `selection_changed`).

Spike 2026-11-22 (unattended, runs/spike-group-fl-*): the UI actions work only with a
feature-layer interface on the bot's connection (raw only: every UI action returns Error and
ui_data is empty). The runner turns the feature layer on when auto_group is enabled.

Not done when the selection cannot be saved and given back: nothing selected (step 4 would select
whatever `temp_group` held before) or a unit that is not ours (an enemy cannot go into a group).
At most once per `min_interval_s`. Only with the master switch on, like everything that acts.

When (Steven, 2026-12-06: "我选了scv，还在看要选哪个建筑造的时候，那个菜单就已经没了，我还要
重新点 V 或者重新点 B"; deviation 204): giving the selection back (step 4) puts SC2's command
card back to its root, so a build menu (B, V) he has open closes, and a building's placement or a
targeting cursor (A, a MULE, a scan) goes too. The API sees none of them: only his selection
(`selected`) and his commands once they land (the intent stage calls `note_human`). So an update
also waits
  - while his selection holds a worker that builds (`wait_while_selected`: SCV, PROBE, DRONE;
    not the MULE), until the selection changes ("worker selected"). In his game of 2026-12-06
    (runs/20261206-210858) each of the 8 updates in the 4 s before a build order of his came
    after a command of his to SCVs only: an SCV selected, most likely (docs/progress.md);
  - for a pause between his actions (`quiet_s`; 0: off): right after a command of his lands
    (within `after_command_s`: that action is done, its cursor gone; one queued with Shift is
    not, he may go on), or once he has given no command and changed no selection for `quiet_s`
    ("waiting for a pause"). A selection changed with no command yet is the middle of
    something: a hotkey may follow.
  - while his selection holds more than one unit type (`wait_while_mixed`, on; 2026-12-09,
    deviation 236): giving it back also puts SC2's Tab subgroup back to the first one, so after
    he pressed Tab (to the marauders' Concussive Shells, the medivacs) the panel jumps back. The
    API neither shows nor sets the subgroup: ObservationUI's multi panel lists the selected
    units only, and no ActionUI is Tab (ActionMultiPanel selects or deselects units:
    SingleSelect, DeselectUnit, SelectAllOfType, DeselectAllOfType; s2clientprotocol, checked
    2026-12-09). With one type there is one subgroup, so then it goes ("mixed selection").
New units that come meanwhile join at the next update. Each update's record says what he had
selected (`selected_types`), the moment (`moment`), and how long it waited and why (`waited_s`,
`waited_for`); the game's summary counts the updates that waited, by reason (`waited`).

Buildings (`buildings`, off by default; Steven, 2026-11-29: "能帮我把所有造出来的造兵建筑自动编队
到 4 吗？", "你可以再切换回我的选中啊"): each finished production building (the three races',
`building_types`) goes into `buildings_group` (4) once. The UI selects no building (army, idle
workers, larva, warp gates only); spike S9 (runs/spikes/s9-*, docs/spike-results.md) found the
way: with raw_affects_selection on, a raw autocast toggle of SMART selects the units it names
and changes nothing else (Success), one unit type a command. So `buildings` gives, for each
type, "select" these and "append" to the group, and the ledger's sink sends them inside the
step's SelectionWrap: Set 9 (his selection), ..., Recall 9 (back), in one request, as it does
every raw command once raw_affects_selection is on (copilot/lease/ledger.py). That switch is
set before the game starts, so `buildings` is read then only (`buildings_on`); `!group off`
stops the grouping, not the wrap. Recall 9 puts the command card back to its root as the army
update's give-back does, so the buildings' update waits the same way (`_busy`: a worker, a
mixed selection, no pause; 2026-12-09, deviation 235), with its own record of how long and why
(`buildings_due`). The wrap of the copilot's other commands cannot wait (a split, a retreat):
with `buildings` on, they still give the selection back at any moment (docs/manual-test.md).
"""  # noqa: RUF002 (his words, with their full-width commas)

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from copilot.config import LOOPS_PER_SECOND, AutoGroupConfig
from copilot.lease.models import GroupAction
from copilot.snapshot import Snapshot

PLAYER_SELF = 1  # UnitInfo.player_relative
MIXED = "the selection may hold units of the excluded group"
WORKER = "worker selected"  # wait_while_selected
TAB = "mixed selection"  # wait_while_mixed: his Tab subgroup would go back to the first
PAUSE = "waiting for a pause"  # quiet_s, after_command_s
NOT_SEEN = "selection not seen"  # buildings: someone else's unit selected, its tag unknown
# his last action the API sees (`AutoGroup.activity`): a command (or an autocast toggle) that
# landed, a queued one (Shift: he may go on), or a selection changed
COMMAND, QUEUED, SELECTION = "command", "queued", "selection"


@dataclass(frozen=True)
class Plan:
    steal: bool  # step 3
    restore: str  # "saved" (Recall temp_group) or "army" (select_army)


@dataclass(frozen=True)
class Expect:
    """The selection the last update gave back, to compare on the next step."""

    selected: frozenset[int]
    restore: str


@dataclass
class Due:
    """One kind of update (the army's, the buildings'): since when it is due, why it has not
    gone, and the counts for the game's summary."""

    since: float | None = None  # when it could first have gone (None: not due)
    why: set[str] = field(default_factory=set)  # the reasons it waited, since then
    skipped: dict[str, int] = field(default_factory=dict)  # steps it waited, by reason
    waited: dict[str, int] = field(default_factory=dict)  # updates sent after waiting (once each)

    def due(self, now: float) -> None:
        if self.since is None:
            self.since = now

    def hold(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1
        self.why.add(reason)

    def sent(self, now: float) -> tuple[float, list[str]]:
        """It goes now: how long it waited and why (each reason counted in `waited`)."""
        why, self.why = sorted(self.why), set()
        for reason in why:
            self.waited[reason] = self.waited.get(reason, 0) + 1
        since, self.since = self.since, None
        return round(now - (now if since is None else since), 2), why


class AutoGroup:
    id = "auto_group"

    def __init__(self, cfg: AutoGroupConfig) -> None:
        self.cfg = cfg
        self.enabled = cfg.enabled
        # The feature layer is only there when the game started with auto_group enabled.
        self.available = cfg.enabled
        self.known: set[int] = set()
        self.grouped: set[int] = set()  # the army at the last update
        self.pending = False
        self._last = float("-inf")
        self._excluded: tuple[int, str] = (0, "")  # the excluded group's count and leader
        self._count_at_update = 0  # the excluded group's count when the last update was sent
        self.merges = 0  # updates after he appended to the excluded group (Shift+1)
        self.expect: Expect | None = None
        self.done = 0
        self.steals = 0
        self.selection_kept = 0
        self.selection_changed = 0
        self.outcome: dict[str, object] | None = None  # this step's check of the last update
        # when to update (2026-12-06): no worker selected, and a pause in his actions
        self.wait_types = frozenset(cfg.wait_while_selected)
        # 2026-12-09: nor while more than one unit type is selected (his Tab subgroup); a
        # scenario turns it off and on (scenarios/group.py)
        self.wait_mixed = cfg.wait_while_mixed
        self.activity: tuple[int, str] | None = None  # his last action: (game loop, kind)
        self._seen: frozenset[int] | None = None  # his selection last step (None: not known)
        self._step_loop = -1  # the last step's game loop
        self.army_due = Due()  # the army update: since when, why it waited, the counts
        # buildings: only when the game started with them (raw_affects_selection)
        self.buildings_on = cfg.wraps_selection
        self.buildings_due = Due()  # held by the same rules (`_busy`; deviation 235)
        self.buildings_known: set[int] = set()  # put in the group once (tags; never again)
        self.buildings_added = 0
        self.marked: dict[int, float] = {}  # tag -> game time its overlay label goes
        self.wrapped: Counter[str] = Counter()  # the sink's wrapped requests (bot.py _use)

    @property
    def skipped(self) -> dict[str, int]:
        """The army update's steps that waited, by reason."""
        return self.army_due.skipped

    @property
    def waited(self) -> dict[str, int]:
        """The army updates sent after waiting, by reason (each reason once an update)."""
        return self.army_due.waited

    def army(self, snap: Snapshot) -> set[int]:
        return {
            u.tag
            for u in snap.own.values()
            if not u.is_structure and u.type_name not in snap.non_army and snap.alive(u.tag)
        }

    def excluded(self, snap: Snapshot) -> tuple[int, str]:
        g = self.cfg.exclude_group
        if g is None:
            return (0, "")
        return (snap.ui_groups.get(g, 0), snap.ui_group_leaders.get(g, ""))

    def note_human(self, loop: int, queued: bool = False) -> None:
        """A command (or an autocast toggle) of his landed at game loop `loop` (the pipeline's
        intent stage, before `step`): queued (Shift) he may go on, else that action is done."""
        if self.activity is None or loop >= self.activity[0]:
            self.activity = (loop, QUEUED if queued else COMMAND)

    def step(self, snap: Snapshot) -> tuple[list[GroupAction], dict[str, object] | None]:
        """The UI actions to send this step (empty: none), and a telemetry record when sent."""
        self.outcome = self._check(snap)
        self._watch_selection(snap)
        army = self.army(snap)
        new = army - self.known
        self.known = army
        excluded = self.excluded(snap)
        if new or excluded != self._excluded:
            self.pending = True
        self._excluded = excluded
        if not self.pending or not army:
            return [], None
        if snap.time - self._last < self.cfg.min_interval_s:
            return [], None
        self.army_due.due(snap.time)
        reason = self._unsafe(snap) or self._busy(snap)
        plan = self.plan(snap, army) if reason is None else None
        if plan is None:
            self.army_due.hold(reason or MIXED)
            return [], None
        self.pending = False
        self._last = snap.time
        self.done += 1
        self.steals += plan.steal
        self.merges += plan.restore == "excluded"
        self._count_at_update = excluded[0]
        self.expect = Expect(snap.selected, plan.restore)
        came = army - self.grouped  # since the last update (it may have waited: not this step's)
        self.grouped = army
        self._seen = None  # the update changes the selection (its outcome is _check's)
        waited_s, waited_for = self.army_due.sent(snap.time)
        record: dict[str, object] = {
            "army": len(army),
            "new": len(came),
            "group_before": snap.ui_groups.get(self.cfg.group, 0),
            "excluded": excluded[0],
            "steal": plan.steal,
            "restore": plan.restore,
            "selected": len(snap.selection),
            # what he had selected, by type (the next game can be checked against his builds)
            "selected_types": dict(Counter(self._types(snap))),
            "moment": self.moment(snap),
            "waited_s": waited_s,
            "waited_for": waited_for,
        }
        return self.sequence(plan), record

    def moment(self, snap: Snapshot) -> str:
        """Why now is a moment to update (the pause rule; `_busy`): "after_command" (his command
        just landed), "quiet" (no action of his for quiet_s), "first" (none seen yet), "any"
        (the rule off)."""
        if self.cfg.quiet_s <= 0:
            return "any"
        if self.activity is None:
            return "first"
        loop, kind = self.activity
        since = (snap.loop - loop) / LOOPS_PER_SECOND
        if kind == COMMAND and since <= self.cfg.after_command_s:
            return "after_command"
        if since >= self.cfg.quiet_s:
            return "quiet"
        return ""

    def _busy(self, snap: Snapshot) -> str | None:
        """Giving his selection back would undo something of his: a worker selected (its build
        menu; wait_while_selected), more than one unit type (his Tab subgroup;
        wait_while_mixed), or he is in the middle of something (no pause: `moment`). The army
        update and the buildings' alike. None: now is fine."""
        types = set(self._types(snap))
        if self.wait_types & types:
            return WORKER
        if self.wait_mixed and len(types) > 1:
            return TAB
        if not self.moment(snap):
            return PAUSE
        return None

    def _types(self, snap: Snapshot) -> list[str]:
        return [snap.own[t].type_name for t in sorted(snap.selected) if t in snap.own]

    def _watch_selection(self, snap: Snapshot) -> None:
        """His selection changed since the last step (not by deaths, not by the last update):
        an action of his, unless a command of his landed this step too (it came after)."""
        now = snap.selected | frozenset(snap.selected_other)
        before, self._seen = self._seen, now
        last_step, self._step_loop = self._step_loop, snap.loop
        if before is None:
            return
        deselected = {t for t in before - now if snap.alive(t)}
        if not (now - before or deselected):
            return
        if self.activity is not None and self.activity[0] > last_step:
            return  # a command this step: the selection was for it
        self.activity = (snap.loop, SELECTION)

    def production(self, snap: Snapshot) -> dict[int, str]:
        """Own finished production buildings: tag -> type name."""
        types = set(self.cfg.building_types)
        return {
            u.tag: u.type_name
            for u in snap.own.values()
            if u.is_structure
            and u.type_name in types
            and u.build_progress >= 1.0
            and snap.alive(u.tag)
        }

    def buildings(self, snap: Snapshot) -> tuple[list[GroupAction], dict[str, object] | None]:
        """The finished production buildings not in `buildings_group` yet: for each type, a
        "select" of them and an "append" (one raw selection keeps one type: S9 round 3), sent
        inside the step's selection wrap. Waits while someone else's unit is selected and its
        tag is not seen (the wrap could not select it again), and when the army update would
        (`_busy`: the wrap's give-back resets his command card and Tab subgroup too)."""
        group = self.cfg.buildings_group
        if not self.buildings_on or group is None:
            return [], None
        now = self.production(snap)
        self.marked = {t: end for t, end in self.marked.items() if end > snap.time and t in now}
        new = {t: kind for t, kind in now.items() if t not in self.buildings_known}
        if not new:
            return [], None
        due = self.buildings_due
        due.due(snap.time)
        unseen = any(owner != PLAYER_SELF for owner in snap.selection) and not snap.selected_other
        reason = NOT_SEEN if unseen else self._busy(snap)
        if reason is not None:
            due.hold(reason)
            return [], None
        self.buildings_known |= set(new)
        self.buildings_added += len(new)
        self._seen = None  # the wrap changes the selection and gives it back: not his action
        waited_s, waited_for = due.sent(snap.time)
        by_type: dict[str, list[int]] = {}
        for tag, kind in sorted(new.items()):
            by_type.setdefault(kind, []).append(tag)
            self.marked[tag] = snap.time + self.cfg.buildings_label_s
        out: list[GroupAction] = []
        for tags in by_type.values():
            out += [GroupAction("select", tags=tuple(tags)), GroupAction("append", group)]
        record: dict[str, object] = {
            "buildings": len(new),
            "types": {kind: len(tags) for kind, tags in by_type.items()},
            "group_before": snap.ui_groups.get(group, 0),
            "selected": len(snap.selection),
            "selected_types": dict(Counter(self._types(snap))),
            "moment": self.moment(snap),
            "waited_s": waited_s,
            "waited_for": waited_for,
        }
        return out, record

    def sequence(self, plan: Plan) -> list[GroupAction]:
        out = []
        if plan.restore == "saved":
            out.append(GroupAction("set", self.cfg.temp_group))
        out += [GroupAction("select_army"), GroupAction("set", self.cfg.group)]
        if plan.steal and self.cfg.exclude_group is not None:
            out += [
                GroupAction("recall", self.cfg.exclude_group),
                GroupAction("steal", self.cfg.exclude_group),
            ]
        if plan.restore == "saved":
            out.append(GroupAction("recall", self.cfg.temp_group))
        elif plan.restore == "army":
            out.append(GroupAction("select_army"))
        # "excluded": the steal's Recall left that group selected, and so it stays
        return out

    def plan(self, snap: Snapshot, army: set[int]) -> Plan | None:
        """How to give the selection back (the docstring's list); None: it may mix units of
        the excluded group with others, so not now."""
        count, leader = self.excluded(snap)
        if count == 0:
            return Plan(steal=False, restore="saved")
        selected = snap.selected
        grown = count - self._count_at_update
        if selected and grown == len(selected) and count > len(selected):
            return Plan(steal=True, restore="excluded")  # Shift+1: the selection is in it now
        kinds = {snap.own[t].type_name for t in selected if t in snap.own}
        if not selected & army and leader not in kinds:
            return Plan(steal=True, restore="saved")  # nothing that can be in it
        if len(selected) == count and leader in kinds:
            # group 1 selected (he pressed 1, or a merge left it so), even when it is the whole
            # army: it stays as it is, the new units go to group 2 only (Recall 9 leaves it)
            return Plan(steal=True, restore="saved")
        old = self.grouped & army
        if army <= selected or (old and old <= selected):
            return Plan(steal=True, restore="army")
        if len(selected) in (count, snap.ui_groups.get(self.cfg.group, 0)):
            return Plan(steal=True, restore="saved")
        return None

    def _check(self, snap: Snapshot) -> dict[str, object] | None:
        """The last update's outcome: was the selection given back? (a telemetry record when
        it was not: what was lost and what was added)"""
        expect, self.expect = self.expect, None
        if expect is None:
            return None
        alive = {t for t in expect.selected if snap.alive(t)}
        lost = alive - snap.selected
        grows = expect.restore in ("army", "excluded")  # more may come in: F2, group 1
        added = set() if grows else snap.selected - expect.selected
        if not lost and not added:
            self.selection_kept += 1
            return None
        self.selection_changed += 1
        return {"selection_changed": True, "lost": len(lost), "added": len(added)}

    @staticmethod
    def _unsafe(snap: Snapshot) -> str | None:
        if not snap.selection:
            return "nothing selected"
        if any(owner != PLAYER_SELF for owner in snap.selection):
            return "not our unit selected"
        return None
