"""S9 select: can the copilot put a production building into a control group and give the
human's selection back? (Wanted: every production building put into control group 4 by
itself, with the player's selection given back afterwards.)

The UI actions select only army, idle workers, larva and warp gates, never a barracks. With
`raw_affects_selection` on (it can only be set before join_game), a raw unit command selects
the units it commands. The plan (one request, so one game loop):

  Set 9 (save the player's selection), a raw command on the building that changes nothing,
  Append 4, Recall 9 (give it back)

and, since the switch is global, every batch of the copilot's raw commands wrapped the same way.

Unattended, not realtime, Terran on Simple64 with a debug layout. Each probe is one request
(or a debug command); the next observation records what it did: the selected units, the
control groups, barracks B1's orders and rally, the request's results and action_errors.

  1. candidates: which raw command selects B1 (training, with a rally) and changes nothing:
     STOP, STOP queued, HOLD, MOVE to itself, SMART on itself, RALLY to its own rally point,
     an autocast toggle it has not, and what an empty or a dead tag list does
  2. a hidden group: is there a group 10 (not the player's)?
  3. the sequence with the best candidate: the player's selection 3 marines, a building,
     nothing (a selected marine killed), several buildings at once, and a "ledger" batch
     (moves)
"""

from __future__ import annotations

import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, ClassVar, Literal, cast

from s2clientprotocol import raw_pb2 as raw_pb
from s2clientprotocol import sc2api_pb2 as sc_pb
from s2clientprotocol import ui_pb2
from sc2.ids.ability_id import AbilityId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.position import Point2

from copilot.compat import feature_layer_interface
from spikes._harness import VERDICT_FAIL, VERDICT_PASS, SpikeBot, run_spike

GROUP = ui_pb2.ActionControlGroup
SUCCESS = 1  # error_pb2.ActionResult.Success
# preferred first: a command a structure has (STOP), then ones that re-set what is there
PREFERENCE = ["toggle", "stop", "rally_same", "smart_self", "hold", "move_self", "stop_queued"]
LAYOUT: list[tuple[str, UnitTypeId, float, float]] = [
    ("B1", UnitTypeId.BARRACKS, 6, 4),
    ("B2", UnitTypeId.BARRACKS, 6, -4),
    ("F", UnitTypeId.FACTORY, 12, 4),
    ("S", UnitTypeId.STARPORT, 12, -4),
    ("G", UnitTypeId.GATEWAY, 18, 4),
    ("H", UnitTypeId.HATCHERY, 19, -6),
    ("D1", UnitTypeId.SUPPLYDEPOT, 4, 10),
    ("D2", UnitTypeId.SUPPLYDEPOT, 6, 10),
]
MARINES = 7


def ui_group(kind: Any, index: int) -> sc_pb.Action:
    return sc_pb.Action(
        action_ui=ui_pb2.ActionUI(control_group=GROUP(action=kind, control_group_index=index))
    )


def ui_army() -> sc_pb.Action:
    return sc_pb.Action(
        action_ui=ui_pb2.ActionUI(select_army=ui_pb2.ActionSelectArmy(selection_add=False))
    )


def raw(
    ability: AbilityId, tags: list[int], target: int | Point2 | None = None, queue: bool = False
) -> sc_pb.Action:
    cmd = raw_pb.ActionRawUnitCommand(ability_id=ability.value, unit_tags=tags, queue_command=queue)
    if isinstance(target, int):
        cmd.target_unit_tag = target
    elif target is not None:
        cmd.target_world_space_pos.x, cmd.target_world_space_pos.y = target.x, target.y
    return sc_pb.Action(action_raw=raw_pb.ActionRaw(unit_command=cmd))


def toggle(ability: AbilityId, tags: list[int]) -> sc_pb.Action:
    t = raw_pb.ActionRawToggleAutocast(ability_id=ability.value, unit_tags=tags)
    return sc_pb.Action(action_raw=raw_pb.ActionRaw(toggle_autocast=t))


@dataclass
class Probe:
    name: str
    actions: Callable[[], list[sc_pb.Action]] | None = None  # one request
    debug: Callable[[], Awaitable[None]] | None = None  # or a debug command
    want_selected: Callable[[], set[str]] | None = None  # judged when set
    want_group4: int | None = None


class S9Select(SpikeBot):
    spike_id: ClassVar[str] = "s9"
    raw_affects_selection = True  # read by burnysc2 before join_game

    def __init__(self) -> None:
        super().__init__()
        self.labels: dict[int, str] = {}
        self.tags: dict[str, int] = {}
        self.spawned = False
        self.spots: dict[str, Point2] = {}
        self.probes: list[Probe] = []
        self.index = 0
        self.pending: tuple[Probe, list[int]] | None = None
        self.before: dict[str, Any] = {}
        self.records: list[dict[str, Any]] = []
        self.rally: Point2 | None = None
        self.chosen: str | None = None
        self.candidates: dict[str, dict[str, Any]] = {}
        self.done = False

    # ------------------------------------------------------------ observation

    def label(self, tag: int) -> str:
        return self.labels.get(tag, f"?{tag}")

    def b1(self) -> dict[str, Any]:
        unit = next((u for u in self.all_own_units if u.tag == self.tags.get("B1")), None)
        if unit is None:
            return {}
        p = unit._proto
        return {
            "orders": [o.ability_id for o in p.orders],
            "rally": [(round(r.point.x, 1), round(r.point.y, 1), r.tag) for r in p.rally_targets],
        }

    def details(self) -> dict[str, Any]:
        """Orders and rally of the layout's buildings and the first marines."""
        out: dict[str, Any] = {}
        names = [n for n, _, _, _ in LAYOUT if n.startswith(("B", "F", "S", "G", "H"))]
        for name in [*names, "M1", "M2", "M3"]:
            unit = next((u for u in self.all_own_units if u.tag == self.tags.get(name)), None)
            if unit is None:
                continue
            p = unit._proto
            out[name] = [
                [o.ability_id for o in p.orders],
                [(round(r.point.x, 1), round(r.point.y, 1), r.tag) for r in p.rally_targets],
            ]
        return out

    def look(self) -> dict[str, Any]:
        ui = self.state.observation.ui_data
        groups = {}
        for g in ui.groups:
            try:
                leader = UnitTypeId(g.leader_unit_type).name
            except ValueError:
                leader = str(g.leader_unit_type)
            groups[g.control_group_index] = [g.count, leader]
        panel = ui.WhichOneof("panel")
        if panel == "multi":
            shown = [UnitTypeId(u.unit_type).name for u in ui.multi.units]
        elif panel is not None:
            shown = [UnitTypeId(getattr(ui, panel).unit.unit_type).name]
        else:
            shown = []
        return {
            "loop": self.state.game_loop,
            "selected": sorted(self.label(t) for t in self.selected_tags()),
            "panel": panel,
            "panel_types": shown,
            "groups": groups,
            "b1": self.b1(),
            "units": self.details(),
            "selected_any": sorted(
                self.label(u.tag) for u in self.all_units if u._proto.is_selected
            ),
            "camera": [
                round(self.state.observation.raw_data.player.camera.x, 1),
                round(self.state.observation.raw_data.player.camera.y, 1),
            ],
            "action_errors": [
                [self.label(e.unit_tag), e.ability_id, e.result] for e in self._errors()
            ],
        }

    def _errors(self) -> list[Any]:
        """This observation's action_errors, from the proto (burnysc2's ActionError looks the
        ability up in its enum)."""
        response = getattr(self.state, "response_observation", None)
        return list(response.action_errors) if response is not None else []

    # ------------------------------------------------------------ the probes

    def t(self, *names: str) -> list[int]:
        return [self.tags[n] for n in names]

    def best(self) -> str:
        return self.chosen or "stop"

    def select(self, names: list[str]) -> list[sc_pb.Action]:
        """The chosen candidate on these units (it selects them)."""
        tags = [self.tags[n] for n in names]
        kind = self.best()
        b = self.tags["B1"]
        if kind == "stop":
            return [raw(AbilityId.STOP, tags)]
        if kind == "stop_queued":
            return [raw(AbilityId.STOP, tags, queue=True)]
        if kind == "hold":
            return [raw(AbilityId.HOLDPOSITION, tags)]
        if kind == "smart_self":  # one each: on itself
            return [raw(AbilityId.SMART, [t], t) for t in tags]
        if kind == "move_self":
            return [raw(AbilityId.MOVE_MOVE, [t], self.pos(t)) for t in tags]
        if kind == "rally_same":
            return [raw(AbilityId.RALLY_BUILDING, [t], self.rally or self.pos(b)) for t in tags]
        return [toggle(AbilityId.SMART, tags)]

    def pos(self, tag: int) -> Point2:
        unit = next(u for u in self.all_own_units if u.tag == tag)
        return unit.position

    def build_probes(self) -> None:
        b1 = self.tags["B1"]
        p = self.start_location.towards(self.game_info.map_center, 3)
        self.rally = p
        army = {f"M{i}" for i in range(1, MARINES + 1)}
        out = [
            Probe("start"),
            Probe("army", lambda: [ui_army()], want_selected=lambda: army),
            Probe("fill9", lambda: [ui_group(GROUP.Set, 9)], want_selected=lambda: army),
            Probe(
                "setup_b1",
                lambda: [
                    raw(AbilityId.RALLY_BUILDING, [b1], p),
                    raw(AbilityId.BARRACKSTRAIN_MARINE, [b1]),
                    raw(AbilityId.BARRACKSTRAIN_MARINE, [b1], queue=True),
                    raw(AbilityId.BARRACKSTRAIN_MARINE, [b1], queue=True),
                ],
            ),
        ]
        candidates: list[tuple[str, Callable[[], list[sc_pb.Action]]]] = [
            ("stop", lambda: [raw(AbilityId.STOP, [b1])]),
            ("stop_queued", lambda: [raw(AbilityId.STOP, [b1], queue=True)]),
            ("hold", lambda: [raw(AbilityId.HOLDPOSITION, [b1])]),
            ("move_self", lambda: [raw(AbilityId.MOVE_MOVE, [b1], self.pos(b1))]),
            ("smart_self", lambda: [raw(AbilityId.SMART, [b1], b1)]),
            ("rally_same", lambda: [raw(AbilityId.RALLY_BUILDING, [b1], p)]),
            ("toggle", lambda: [toggle(AbilityId.SMART, [b1])]),
            ("toggle_heal", lambda: [toggle(AbilityId.MEDIVACHEAL_HEAL, [b1])]),
            ("empty_tags", lambda: [raw(AbilityId.STOP, [])]),
            ("dead_tag", lambda: [raw(AbilityId.STOP, [123456789])]),
            ("recall_empty7", lambda: [ui_group(GROUP.Recall, 7)]),
        ]
        for name, make in candidates:
            out.append(Probe("army", lambda: [ui_army()]))
            out.append(Probe(f"cand:{name}", make))
        out += [
            Probe("army", lambda: [ui_army()]),
            Probe("hidden:set10", lambda: [ui_group(GROUP.Set, 10)]),
            Probe("hidden:select_b2", lambda: self.select(["B2"])),
            Probe("hidden:recall10", lambda: [ui_group(GROUP.Recall, 10)]),
            # the sequence: the player's selection 3 marines
            Probe(
                "player:3marines",
                lambda: [raw(AbilityId.STOP, self.t("M1", "M2", "M3"))],
                want_selected=lambda: {"M1", "M2", "M3"},
            ),
            Probe(
                "seq:units",
                lambda: self.wrap([*self.select(["F"]), ui_group(GROUP.Append, 4)]),
                want_selected=lambda: {"M1", "M2", "M3"},
                want_group4=1,
            ),
            # the player's selection a building
            Probe("player:building", lambda: self.select(["G"]), want_selected=lambda: {"G"}),
            Probe(
                "seq:building",
                lambda: self.wrap([*self.select(["S"]), ui_group(GROUP.Append, 4)]),
                want_selected=lambda: {"G"},
                want_group4=2,
            ),
            # several at once (F, S again: no doubles)
            Probe("player:army", lambda: [ui_army()]),
            Probe(
                "seq:several",
                lambda: self.wrap(  # one type a command: a raw selection keeps one type (r3)
                    [
                        action
                        for names in (["B1", "B2"], ["F"], ["S"], ["G"], ["H"])
                        for action in (*self.select(names), ui_group(GROUP.Append, 4))
                    ]
                ),
                want_selected=lambda: army,
                want_group4=6,
            ),
            # a "ledger" batch: moves and a train, wrapped
            Probe(
                "player:2marines",
                lambda: [raw(AbilityId.STOP, self.t("M4", "M5"))],
                want_selected=lambda: {"M4", "M5"},
            ),
            Probe(
                "seq:ledger",
                lambda: self.wrap(
                    [
                        raw(AbilityId.MOVE_MOVE, self.t("M1"), p),
                        raw(AbilityId.MOVE_MOVE, self.t("M2", "M3"), p),
                        raw(AbilityId.BARRACKSTRAIN_MARINE, self.t("B2")),
                    ]
                ),
                want_selected=lambda: {"M4", "M5"},
            ),
        ]
        # nothing selected: a selected marine killed, then three ways to give "nothing" back
        for victim, name, tail in [
            ("M6", "recall9", lambda: [ui_group(GROUP.Recall, 9)]),
            ("M5", "empty_tags", lambda: [raw(AbilityId.STOP, [])]),
            ("M4", "recall_empty8", lambda: [ui_group(GROUP.Recall, 8)]),
            ("M7", "ts0", lambda: [toggle(AbilityId.SMART, [0])]),
        ]:
            out += [
                Probe(
                    f"player:{victim}",
                    lambda v=victim: [raw(AbilityId.STOP, self.t(v))],  # type: ignore[misc]
                    want_selected=lambda v=victim: {v},  # type: ignore[misc]
                ),
                Probe(f"kill:{victim}", debug=lambda v=victim: self.kill(v)),  # type: ignore[misc]
                Probe(
                    f"nothing:{name}",
                    lambda tail=tail: (  # type: ignore[misc]
                        [
                            ui_group(GROUP.Set, 9),
                            *self.select(["B2"]),
                            ui_group(GROUP.Append, 4),
                            *tail(),
                        ]
                    ),
                    want_selected=set,
                ),
            ]
        out += self.round2()
        out.append(Probe("end"))
        self.probes = out

    def round2(self) -> list[Probe]:
        """Selecting with an autocast toggle of SMART (no unit autocasts it), restoring the
        selection without group 9, enemy and neutral selections, Recall 9 twice in a row (a
        double tap moves the camera), a building without a rally."""
        far = self.game_info.map_center
        dead = 123456789

        def ts(*names: str) -> list[sc_pb.Action]:
            return [toggle(AbilityId.SMART, [self.tags[n] for n in names])]

        def camera(p: Point2) -> sc_pb.Action:
            move = raw_pb.ActionRawCameraMove()
            move.center_world_space.x, move.center_world_space.y = p.x, p.y
            return sc_pb.Action(action_raw=raw_pb.ActionRaw(camera_move=move))

        everything = ["B1", "B2", "F", "S", "G", "H"]
        out = [
            Probe("r2:ts_B1", lambda: ts("B1"), want_selected=lambda: {"B1"}),
            Probe("r2:ts_F", lambda: ts("F"), want_selected=lambda: {"F"}),
            Probe("r2:smart_self_F", lambda: [raw(AbilityId.SMART, self.t("F"), self.tags["F"])]),
            Probe("r2:move_M1", lambda: [raw(AbilityId.MOVE_MOVE, self.t("M1"), far)]),
            Probe("r2:ts_M1M2", lambda: ts("M1", "M2"), want_selected=lambda: {"M1", "M2"}),
            Probe(
                "r2:restore_by_ts",
                lambda: [*ts(*everything), ui_group(GROUP.Append, 4), *ts("M1", "M2")],
                want_selected=lambda: {"M1", "M2"},
                want_group4=6,
            ),
            Probe("r2:ts_dead", lambda: [toggle(AbilityId.SMART, [dead])], want_selected=set),
            Probe("r2:ts_M2", lambda: ts("M2"), want_selected=lambda: {"M2"}),
            Probe("r2:ts_tag0", lambda: [toggle(AbilityId.SMART, [0])]),
            Probe("r2:spawn_enemy", debug=self.spawn_enemy),
            Probe("r2:label_enemy", debug=self.label_enemy),
            Probe("r2:ts_enemy", lambda: [toggle(AbilityId.SMART, [self.tags["OV"]])]),
            Probe("r2:enemy_set9", lambda: [ui_group(GROUP.Set, 9)]),
            Probe("r2:ts_mineral", lambda: [toggle(AbilityId.SMART, [self.tags["MIN"]])]),
            Probe("r2:nothing", lambda: [toggle(AbilityId.SMART, [dead])], want_selected=set),
            Probe(
                "r2:nothing_seq",
                lambda: [*ts("B2"), ui_group(GROUP.Append, 4), toggle(AbilityId.SMART, [dead])],
                want_selected=set,
                want_group4=6,
            ),
            # the camera away from group 9's units, then the ledger wrap three steps running
            Probe("r2:player_M2M3", lambda: ts("M2", "M3"), want_selected=lambda: {"M2", "M3"}),
            Probe("r2:camera_away", lambda: [camera(far)]),
        ]
        for i in range(3):
            out.append(
                Probe(
                    f"r2:wrap{i}",
                    lambda: self.wrap(ts("B1")),
                    want_selected=lambda: {"M2", "M3"},
                )
            )
        # round 3: one toggle on several buildings, of one type and of several
        out += [
            Probe("r3:ts_B1B2", lambda: ts("B1", "B2"), want_selected=lambda: {"B1", "B2"}),
            Probe("r3:ts_B1G", lambda: ts("B1", "G"), want_selected=lambda: {"B1", "G"}),
            Probe("r3:ts_FS", lambda: ts("F", "S"), want_selected=lambda: {"F", "S"}),
            Probe("r3:ts_all6", lambda: ts(*everything), want_selected=lambda: set(everything)),
            Probe("r3:ts_M2B2", lambda: ts("M2", "B2"), want_selected=lambda: {"M2", "B2"}),
            Probe(
                "r3:each_append",
                lambda: [
                    *(a for n in everything for a in (*ts(n), ui_group(GROUP.Append, 5))),
                    *ts("M2", "M3"),
                ],
                want_selected=lambda: {"M2", "M3"},
            ),
        ]
        return out

    async def spawn_enemy(self) -> None:
        spot = self.start_location.towards(self.game_info.map_center, 6)
        enemy = cast(Literal[1, 2], 3 - self.player_id)
        await self.client.debug_create_unit([(UnitTypeId.OVERLORD, 1, spot, enemy)])

    async def label_enemy(self) -> None:
        overlords = self.enemy_units(UnitTypeId.OVERLORD)
        if overlords:
            self.tags["OV"] = overlords.first.tag
            self.labels[overlords.first.tag] = "OV"
        mineral = self.mineral_field.closest_to(self.start_location)
        self.tags["MIN"], self.labels[mineral.tag] = mineral.tag, "MIN"

    def wrap(self, middle: list[sc_pb.Action]) -> list[sc_pb.Action]:
        return [ui_group(GROUP.Set, 9), *middle, ui_group(GROUP.Recall, 9)]

    async def kill(self, name: str) -> None:
        await self.client.debug_kill_unit([self.tags[name]])

    # ------------------------------------------------------------ the loop

    async def spike_step(self, iteration: int) -> None:
        if self.done:
            return
        if not self.spawned:
            await self.spawn()
            return
        if not self.probes:
            if not self.find_spawned():
                return
            self.build_probes()
        if self.pending is not None:
            probe, results = self.pending
            self.pending = None
            self.record(probe, results)
        if self.index >= len(self.probes):
            self.done = True
            await self.client.leave()
            return
        probe = self.probes[self.index]
        self.index += 1
        if probe.name.startswith("seq:") or probe.name.startswith("nothing:"):
            self.choose()
        self.before = self.look()
        sent: list[int] = []
        if probe.actions is not None:
            actions = probe.actions()
            response = await self.client._execute(action=sc_pb.RequestAction(actions=actions))
            sent = list(response.action.result)
        elif probe.debug is not None:
            await probe.debug()
        self.pending = (probe, sent)

    async def spawn(self) -> None:
        """Each building on a spot the placement query accepts (as the Terran building of its
        size: a Terran player's query refuses a gateway), 6 apart."""
        me = cast(Literal[1, 2], self.player_id)
        toward = self.game_info.map_center
        start = self.start_location
        center = start.towards(toward, 10)
        grid = sorted(
            (
                Point2((center.x + dx, center.y + dy))
                for dx in range(-18, 19, 6)
                for dy in range(-18, 19, 6)
            ),
            key=lambda p: p.distance_to(start),
        )
        size = {
            UnitTypeId.SUPPLYDEPOT: UnitTypeId.SUPPLYDEPOT,
            UnitTypeId.HATCHERY: UnitTypeId.COMMANDCENTER,
        }
        units = []
        for name, kind, _, _ in LAYOUT:
            query = size.get(kind, UnitTypeId.BARRACKS)
            for spot in grid:
                if spot.distance_to(start) > 7 and await self.can_place_single(query, spot):
                    grid.remove(spot)
                    self.spots[name] = spot
                    units.append((kind, 1, spot, me))
                    break
        units.append((UnitTypeId.MARINE, MARINES, start.towards(toward, 4), me))
        await self.client.debug_create_unit(units)
        await self.client.debug_minerals()
        self.spawned = True

    def find_spawned(self) -> bool:
        """Label the debug units by type, in layout order (the closest to its spot first)."""
        mine = list(self.all_own_units)
        kinds = {kind for _, kind, _, _ in LAYOUT} | {UnitTypeId.MARINE}
        if sum(1 for u in mine if u.type_id in kinds) < len(LAYOUT) + MARINES:
            if self.steps in (20, 200):
                have: dict[str, int] = {}
                for u in mine:
                    have[u.type_id.name] = have.get(u.type_id.name, 0) + 1
                print(f"[s9] waiting for the layout: {have}", flush=True)
            return False
        taken: set[int] = set()
        start = self.start_location
        for name, kind, _, _ in LAYOUT:
            spot = self.spots.get(name, start)
            pool = [u for u in mine if u.type_id == kind and u.tag not in taken]
            unit = min(pool, key=lambda u: u.distance_to(spot))
            taken.add(unit.tag)
            self.tags[name], self.labels[unit.tag] = unit.tag, name
        marines = sorted((u for u in mine if u.type_id == UnitTypeId.MARINE), key=lambda u: u.tag)
        for i, unit in enumerate(marines, 1):
            self.tags[f"M{i}"], self.labels[unit.tag] = unit.tag, f"M{i}"
        for unit in mine:
            self.labels.setdefault(unit.tag, unit.type_id.name)
        return True

    def record(self, probe: Probe, results: list[int]) -> None:
        after = self.look()
        rec: dict[str, Any] = {
            "probe": probe.name,
            "results": results,
            "before_selected": self.before["selected"],
            "chosen": self.chosen if probe.name.startswith(("seq:", "nothing:")) else None,
            **after,
            "b1_changed": self.before.get("b1") != after["b1"],
            "b1_before": self.before.get("b1"),
        }
        if probe.want_selected is not None:
            want = sorted(probe.want_selected())
            rec["want_selected"] = want
            rec["selection_ok"] = after["selected"] == want
        if probe.want_group4 is not None:
            got = after["groups"].get(4, [0, ""])[0]
            rec["want_group4"] = probe.want_group4
            rec["group4_ok"] = got == probe.want_group4
        if probe.name.startswith("cand:"):
            self.candidates[probe.name[5:]] = rec
        self.records.append(rec)
        self.log.emit("probe", **rec)
        print(
            f"[s9] {probe.name}: results {results} selected {after['selected']} "
            f"groups {after['groups']} b1 {after['b1']}"
            + (f" sel_ok={rec.get('selection_ok')}" if "selection_ok" in rec else "")
            + (f" g4_ok={rec.get('group4_ok')}" if "group4_ok" in rec else ""),
            flush=True,
        )

    def choose(self) -> None:
        if self.chosen is not None:
            return
        for name in PREFERENCE:
            rec = self.candidates.get(name)
            if rec is None:
                continue
            ok_results = all(r == SUCCESS for r in rec["results"])
            if rec["selected"] == ["B1"] and ok_results and not rec["b1_changed"]:
                self.chosen = name
                print(f"[s9] chosen candidate: {name}", flush=True)
                return
        self.chosen = "stop"
        print("[s9] no candidate changed nothing; using stop", flush=True)

    def summary(self) -> dict[str, Any]:
        judged = [r for r in self.records if "selection_ok" in r or "group4_ok" in r]
        seq = [r for r in judged if r["probe"].startswith("seq:")]
        seq_ok = bool(seq) and all(
            r.get("selection_ok", True) and r.get("group4_ok", True) for r in seq
        )
        nothing = {
            r["probe"]: r.get("selection_ok")
            for r in self.records
            if r["probe"].startswith("nothing:")
        }
        cands = {
            name: {
                "results": r["results"],
                "selected": r["selected"],
                "b1_changed": r["b1_changed"],
                "action_errors": r["action_errors"],
            }
            for name, r in self.candidates.items()
        }
        return {
            "verdict": (
                VERDICT_PASS
                if seq_ok and nothing.get("nothing:ts0") is True and self.chosen == "toggle"
                else VERDICT_FAIL
            ),
            "chosen": self.chosen,
            "candidates": cands,
            "sequence": {r["probe"]: [r.get("selection_ok"), r.get("group4_ok")] for r in seq},
            "nothing_selected": nothing,
            "probes": len(self.records),
            "all": self.records,
        }


def main(argv: list[str] | None = None) -> int:
    """`--realtime`: the same probes in real time (`uv run python -m spikes.s9_select
    --realtime`): Recall 9 on steps a game loop or two apart, as a double tap would be."""
    realtime = "--realtime" in (argv or [])
    bot = S9Select()
    with feature_layer_interface(True):  # UI actions need it
        return run_spike(bot, realtime=realtime, game_slot=True, game_time_limit=120)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
