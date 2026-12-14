"""Team maps made in code (Steven, 2026-11-25: "can we support 2 V2 OR 3 V3 , OR 4V 4", then
"start 2 v2 is fine").

The API has no team setting and SC2 plays a melee map's players free-for-all (spike S8, and
Blizzard's 2010 maps with team lobby variants played free-for-all too), so the teams have to be
set by the map itself. `make_team_map` copies a melee map (the original is never changed),
adds to its MapScript.galaxy, at map init, the alliances of the teams (players 1 and 2 against
3 and 4 for 2v2), and writes the copy as a packed .SC2Map (copilot/mpq.py) into Maps/Teams/.

The script calls NativeLib's `libNtve_gf_SetAlliance(source, target, setting)`, which sets both
directions, with `libNtve_ge_AllianceSetting_AllyWithSharedVision` (chat, help, passive,
trade, defeat and vision) inside a team and `libNtve_ge_AllianceSetting_Enemy` across (names
and values from Blizzard's TriggerLibs: NativeLib_h.galaxy). Melee maps already include
NativeLib and initialize it. The alliances are set before MeleeInitResources (so the melee AI
starts with them) and again after MeleeInitOptions (in case the melee setup resets them).

Players are numbered in the order burnysc2 lists them (we are player 1), so a lineup of us, the
ally, enemy, enemy gives 2v2. Start locations stay random: there is no native that sets one
(PlayerStartLocation only reads it), so our pair may start far apart on a four-corner map.

3v3 and 4v4 need maps with 6 and 8 start locations (none in the Melee pack: Flat64, Flat96 and
Flat128 have 4).

Teammate maps (2v2 teammate, docs/2v2-proposal.md; `make_team_map(..., teammate=True)`, CLI
`copilot maps make-team MAP 2v2 --teammate`, Maps/Teams/<source>_2v2_teammate.SC2Map): player 2
is the copilot's teammate, a Computer slot the copilot commands. Spikes S10b and S10h:
  - player 2 gives player 1 one way `AllyWithSharedVisionControlAndSpending` and player 1 gives
    player 2 one way `AllyWithSharedVision` (two-way spending let player 2's melee AI spend
    player 1's money)
  - `AIStart(2, true, 0)` before MeleeInitAI: player 2 gets a campaign AI, which does not
    produce or build (it still sends idle workers to mine and defends its base, S10e); the
    melee AI then leaves player 2 alone and starts players 3 and 4 as usual
  - a trigger on player 1 selecting a unit takes player 2's units out of the selection at once
    (`UnitSelect(u, 1, false)`): Steven cannot select or command the teammate's units (his
    words: "better avoid co-control for now"), while the copilot's raw commands by tag still
    reach them. Making them unselectable (c_unitStateSelectable) refused raw commands too.
A teammate map is marked (TEAMMATE_MARKER) so copilot/teams.py's map_problem tells it apart: it
is no map for a Computer ally (that ally would sit idle).
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations
from pathlib import Path

from copilot import mpq
from copilot.map_preview import player_slots, start_points

SCRIPT = "MapScript.galaxy"
ALLY = "libNtve_ge_AllianceSetting_AllyWithSharedVision"
ENEMY = "libNtve_ge_AllianceSetting_Enemy"
TEAMS: dict[str, tuple[tuple[int, ...], ...]] = {
    "2v2": ((1, 2), (3, 4)),
    "3v3": ((1, 2, 3), (4, 5, 6)),
    "4v4": ((1, 2, 3, 4), (5, 6, 7, 8)),
}
CONTROL = "libNtve_ge_AllianceSetting_AllyWithSharedVisionControlAndSpending"
TEAMMATE = "teammate"  # the file name's suffix: <source>_2v2_teammate
TEAMMATE_PLAYER = 2  # the copilot's teammate (we are player 1)
TEAMMATE_MARKER = "// Teammate (copilot.team_maps): player 2 is commanded by player 1"
AI_ANCHOR = "MeleeInitAI();"  # the teammate's campaign AI starts before this line
FUNC_ANCHOR = "bool gt_MeleeInitialization_Func"  # the deselect trigger goes before this
DESELECT_INIT = "gt_CopilotTeammateDeselect_Init();"
DESELECT_FUNCS = (
    TEAMMATE_MARKER,
    "// a unit of player 2 that player 1 selects leaves the selection at once (spike S10h)",
    "bool gt_CopilotTeammateDeselect_Func (bool testConds, bool runActions) {",
    "    if (UnitGetOwner(EventUnit()) == 2) {",
    "        UnitSelect(EventUnit(), 1, false);",
    "    }",
    "    return true;",
    "}",
    "",
    "void gt_CopilotTeammateDeselect_Init () {",
    '    trigger t = TriggerCreate("gt_CopilotTeammateDeselect_Func");',
    "    TriggerAddEventUnitSelected(t, null, 1, true);",
    "}",
    "",
)
BEFORE = "MeleeInitResources();"  # the teams go in before this line
AFTER = "MeleeInitOptions();"  # and again after this one
TEAMS_FOLDER = "Teams"  # under Maps/: burnysc2 finds Maps/<folder>/<name>.SC2Map


def alliance_lines(teams: Sequence[Sequence[int]], teammate: bool = False) -> list[str]:
    """libNtve_gf_SetAlliance calls: allies within a team, enemies across teams. `teammate`:
    players 1 and 2 one way each (2 gives 1 control and spending, 1 gives 2 vision)."""
    lines = []
    for team in teams:
        for a, b in combinations(team, 2):
            if teammate and (a, b) == (1, TEAMMATE_PLAYER):
                lines.append(f"libNtve_gf_SetAllianceOneWay({b}, {a}, {CONTROL});")
                lines.append(f"libNtve_gf_SetAllianceOneWay({a}, {b}, {ALLY});")
                continue
            lines.append(f"libNtve_gf_SetAlliance({a}, {b}, {ALLY});")
    for one, other in combinations(teams, 2):
        for a in one:
            for b in other:
                lines.append(f"libNtve_gf_SetAlliance({a}, {b}, {ENEMY});")
    return lines


def team_script(
    script: str, teams: Sequence[Sequence[int]], kind: str, teammate: bool = False
) -> str:
    """The melee script with the teams' alliances at map init (ValueError: not a melee
    script this knows). `teammate`: player 2 is the copilot's (the module's docstring)."""
    newline = "\r\n" if "\r\n" in script else "\n"
    if "TriggerLibs/NativeLib" not in script or "libNtve_InitLib();" not in script:
        raise ValueError(f"{SCRIPT}: no NativeLib (include and init): not a melee map script")
    anchors = (BEFORE, AFTER, AI_ANCHOR) if teammate else (BEFORE, AFTER)
    for anchor in anchors:
        if script.count(anchor) != 1:
            raise ValueError(f"{SCRIPT}: expected one {anchor} (the melee initialization)")
    lines = script.split(newline)
    if teammate and sum(1 for line in lines if line.startswith(FUNC_ANCHOR)) != 1:
        raise ValueError(f"{SCRIPT}: expected one {FUNC_ANCHOR} (the melee initialization)")
    out = []
    for line in lines:
        indent = line[: len(line) - len(line.lstrip())]
        block = [f"{indent}// Teams {kind} (copilot.team_maps): allies within a team"]
        block += [indent + call for call in alliance_lines(teams, teammate)]
        if line.strip() == BEFORE:
            out += [*block, line]
        elif line.strip() == AFTER:
            out += [line, *block]
        elif teammate and line.strip() == AI_ANCHOR:
            out += [f"{indent}AIStart({TEAMMATE_PLAYER}, true, 0);", line, indent + DESELECT_INIT]
        elif teammate and line.startswith(FUNC_ANCHOR):
            out += [*DESELECT_FUNCS, line]
        else:
            out.append(line)
    return newline.join(out)


def team_map_name(source_stem: str, kind: str, teammate: bool = False) -> str:
    """Maps/Teams/<this>.SC2Map: <source>_2v2, or <source>_2v2_teammate."""
    return f"{source_stem}_{kind}_{TEAMMATE}" if teammate else f"{source_stem}_{kind}"


def slots_problem(name: str, map_info: bytes, kind: str) -> str | None:
    """Why the map's player slots (MapInfo) cannot hold `kind`'s teams; None when they can,
    or when the table does not read (the start locations were checked). A player the map has
    no slot for gets nothing in the game and loses at once (OldSunTempleLE_2v2, 2026-11-27:
    Victory at 0.0 s)."""
    slots = player_slots(map_info)
    if slots is None:
        return None
    missing = [p for team in TEAMS[kind] for p in team if p not in slots]
    if not missing:
        return None
    have = ", ".join(map(str, slots)) or "none"
    return (
        f"{name} has player slots for players {have} only (a map for {len(slots)}, whatever its"
        f" start locations); {kind} needs players {', '.join(map(str, missing))} too"
    )


def make_team_map(source: Path, kind: str, maps_dir: Path, teammate: bool = False) -> Path:
    """Maps/Teams/<source>_<kind>.SC2Map (`teammate`: <source>_<kind>_teammate) from a melee
    map with enough start locations; read back and compared before it counts. Returns its
    path."""
    if kind not in TEAMS:
        raise ValueError(f"teams: one of {', '.join(TEAMS)}, not {kind!r}")
    if teammate and kind != "2v2":
        raise ValueError(f"a teammate map is a 2v2 map, not {kind}")
    teams = TEAMS[kind]
    files = mpq.read_all(source)
    players = sum(len(t) for t in teams)
    starts = len(start_points(files.get("Objects", b"")))
    if starts < players:
        raise ValueError(f"{source.stem} has {starts} start locations; {kind} needs {players}")
    problem = slots_problem(source.stem, files.get("MapInfo", b""), kind)
    if problem:
        raise ValueError(problem)
    if SCRIPT not in files:
        raise ValueError(f"{source.stem}: no {SCRIPT}")
    script = files[SCRIPT].decode("utf-8")
    files[SCRIPT] = team_script(script, teams, kind, teammate).encode("utf-8")
    target = maps_dir / TEAMS_FOLDER / f"{team_map_name(source.stem, kind, teammate)}.SC2Map"
    mpq.write(target, files)
    if mpq.read_all(target) != files:
        target.unlink()
        raise ValueError(f"{target.name}: the archive does not read back the same; removed")
    return target
