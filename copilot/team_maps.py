"""Team maps made in code (Steven, 2026-11-25: "can we support 2 V2 OR 3 V3 , OR 4V 4", then
"start 2 v2 is fine").

The API has no team setting and SC2 plays a melee map's players free-for-all (spike S8, and
Blizzard's 2010 maps with team lobby variants played free-for-all too), so the teams have to be
set by the map itself. `make_team_map` copies a melee map (the original is never changed),
adds to its MapScript.galaxy, at map init, the alliances of the teams (players 1 and 2 against
3 and 4 for 2v2), and writes the copy as a packed .SC2Map (copilot/mpq.py) into Maps/Teams/Pinned/.

The script calls NativeLib's `libNtve_gf_SetAlliance(source, target, setting)`, which sets both
directions, with `libNtve_ge_AllianceSetting_AllyWithSharedVision` (chat, help, passive,
trade, defeat and vision) inside a team and `libNtve_ge_AllianceSetting_Enemy` across (names
and values from Blizzard's TriggerLibs: NativeLib_h.galaxy). Melee maps already include
NativeLib and initialize it. The alliances are set before MeleeInitResources (so the melee AI
starts with them) and again after MeleeInitOptions (in case the melee setup resets them).

Players are numbered in the order burnysc2 lists them (we are player 1), so a lineup of us, the
ally, enemy, enemy gives 2v2. A team map keeps the source's start locations; each launch pins
every player on one, drawn at random (deviation 359, copilot/start_pins.py: MapInfo's player
rows, spike S10ac): our side on one side of the map, every enemy on the other. Before, the
start locations were SC2's: a 2v2 pair could start far apart, the 2v3 and 2v4 maps had every
start location on the far side and moved us and the teammate back (deviations 330, 349, 358),
3v3 took checked seeds (deviation 357). `seats_problem` refuses a lineup the map cannot seat so.

1v2 and 1v3 (deviation 302): player 1 alone, players 2 and 3 (and 4) allies, every pair across
enemies. On six or eight start locations every Computer starts across (deviation 358); on four a
1v3 puts one on your side (the map table picks maps you can hold so: copilot/map_terrain.py).

2v3 and 2v4 (deviation 330; Steven, 2026-12-15: "2 打多 ... 比如说 2 打 4"): players 1 and 2
against 3 to 5 or 3 to 6, always with the teammate (a teammate map, named <source>_2v3 with no
suffix); a 2v4 needs eight start locations (four across), a 2v3 six. 3v3: players 1 to 3
against 4 to 6, with the teammate as player 2 or two Computer allies (deviation 357).

Teammate maps (2v2 teammate, docs/2v2-proposal.md; `make_team_map(..., teammate=True)`, CLI
`copilot maps make-team MAP 2v2 --teammate`, Maps/Teams/Pinned/<source>_2v2_teammate.SC2Map):
player 2 is the copilot's teammate, a Computer slot the copilot commands. Spikes S10b and S10h:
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
  - `AISetGasPeonCountOverride(2, town, 0)` after MeleeInitAI (S10k): the campaign AI put 3 of
    its own probes on each assimilator besides the teammate's 3 (Steven saw 6/3, 2026-12-14)
  - the teammate may spend Steven's money only while he has more than LEND_ABOVE minerals:
    the bank trigger below sets `PlayerSetAlliance(1, c_allianceIdSpend, 2, ...)` each game
    loop that this changes (S10n). The game pays an order from its owner's bank first and the
    rest from the ally that lets it spend (S10k), so with the alliance off below 400 the game
    refuses the teammate's order instead of taking his money (Steven 2026-12-14: "你也别借我的
    低于400"). teammate.borrow_above decides how much of the rest it plans
    with; the game cannot cap it. At map init the second alliance block clears 1 -> 2 (S10k),
    so it starts off
  - Steven may not spend the teammate's money (Steven 2026-12-14: "我不能借你"; S10p): after
    the last alliance line `PlayerSetAlliance(2, c_allianceIdSpend, 1, false)` closes it, and
    the copilot opens it for GATE_LOOPS game loops just before the teammate's own spending
    orders. The control alliance 2 -> 1 (S10b) includes spending, and the one permission is
    both his and the copilot's: an order of his that his bank could not pay took the rest from
    the teammate's (S10j), and with it closed every order we give the teammate's units is
    refused (CantSpend, even with its own money; S10n). A trigger cannot switch it per order:
    it runs after the game has charged the order (S10o). So the copilot gives the signal unit
    (below) a STOP: a trigger on that order opens the permission for GATE_LOOPS loops, and
    the bank trigger counts them down and writes 1 + 10 x the loops left into a third
    marker's life, the gate, which the teammate reads before it sends the orders
    (`Teammate.can_spend`). Steven's own orders can still use the teammate's money inside
    those few loops. Until 2026-12-16 the signal was the gate marker's life set with the debug
    API (S10p), and SC2 printed "CHEAT us: SetUnitValueByTag Life ..." in the chat for each
    one (Steven: "其实我前面想抱怨的就是set unit valuevbytag life这样的"; spike S10w)
  - the signal unit (S10w): a critter (SIGNAL_UNIT) of player 2 at its start, life max
    BANK_LIFE + 4, invulnerable, still and drawn at opacity 0 and scale 0.01; every state off
    but Selectable (an unselectable unit refuses raw orders: S10h, S10w), so the deselect
    trigger keeps Steven from selecting it. The InvisibleTargetDummy has no ability (S10p),
    and given "stop" with UnitAbilityAdd it still refused the order (Error, S10w)
  - two bank markers (S10m): InvisibleTargetDummy units of player 2 at its start, every state
    off (not selectable, targetable, ...; invulnerable), life max BANK_LIFE + 1 and + 2 (the
    gate above is + 3); a
    trigger every game loop sets their life to player 2's minerals + 1 and gas + 1. The API
    shows them (larvae left the observation at loop 1), so the teammate reads its bank
    exactly (`bank_marker`) instead of estimating it
A teammate map is marked (TEAMMATE_MARKER) so copilot/teams.py's map_problem tells it apart: it
is no map for a Computer ally (that ally would sit idle).
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import combinations
from pathlib import Path

from copilot import mpq
from copilot.config import TEAMMATE_MODES, WITH_TEAMMATE
from copilot.map_preview import Point, player_slots
from copilot.start_pins import starts_by_id

SCRIPT = "MapScript.galaxy"
ALLY = "libNtve_ge_AllianceSetting_AllyWithSharedVision"
ENEMY = "libNtve_ge_AllianceSetting_Enemy"
TEAMS: dict[str, tuple[tuple[int, ...], ...]] = {
    "2v2": ((1, 2), (3, 4)),
    # one of us against two or three Computers (Steven, 2026-12-14: "1v3 比如"; deviation 302)
    "1v2": ((1,), (2, 3)),
    "1v3": ((1,), (2, 3, 4)),
    # we and the teammate against three or four (deviation 330)
    "2v3": ((1, 2), (3, 4, 5)),
    "2v4": ((1, 2), (3, 4, 5, 6)),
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
# the campaign AI's towns (TriggerLibs/AI.galaxy: c_townMain -1, c_townOne 0 ... c_townFour 3):
# no gas workers in any (S10k tried -1 to 2; 3 for a fourth town)
GAS_OFF = tuple(
    f"AISetGasPeonCountOverride({TEAMMATE_PLAYER}, {town}, 0);" for town in (-1, 0, 1, 2, 3)
)
# Steven's minerals over this: the teammate may spend his money (the map's own guard)
LEND_ABOVE = 400
BANK_LIFE = 100000  # a bank marker's life max: this + 1 (minerals), + 2 (gas) or + 3 (gate)
BANK_KINDS = {1: "minerals", 2: "gas", 3: "gate", 4: "signal"}
# the gate (S10p, S10w): a STOP to the signal unit lets the copilot spend the teammate's money
# for GATE_LOOPS game loops. The order's trigger runs in the loop of the order, so the
# copilot's next look (2 or 3 loops later in realtime: the echo delays of Steven's game
# 2026-12-16) sees 3 or 2 left, enough for Teammate.can_spend; the debug signal was seen a
# loop later and opened 4
GATE_LOOPS = 5
SIGNAL_UNIT = "Scantipede"  # a critter: it takes stop, move and hold (S10w)
GATE_SIGNAL = "// the gate opens on a STOP to the signal unit (spike S10w)"
# player 2's campaign AI defends its base (S10e) with the teammate's army too: it sieged the
# tanks the copilot then moved and unsieged (Steven's 2v3 game of 2026-12-16: 185 tank moves
# the game dropped, 288 sieges, 262 unsieges). Every 0.5 s its units but workers become
# script controlled, which the AI leaves alone (S10x: 8 of 8 tanks sieged by the AI, none so);
# its workers stay its own (S10e: they fight back, idle ones go mining)
ARMY_SCRIPT = "// the teammate's army is the copilot's alone (spike S10x)"
ARMY_EVERY_S = 0.5
WORKER_TYPES = ("SCV", "Probe", "Drone", "MULE")
# 2v3, 2v4, the 3v3 teammate (deviation 350, spike S10aa): its workers too. The campaign AI
# sends an idle worker it has seen made to mine at its town, PlayerStartLocation(2), which was
# across the map while the map's script moved player 2 (Steven's 2v4 of 2026-12-16: up to 22
# SCVs mined the far main). Pinned starts (deviation 359) ended that: S10ae, the same test on a
# pinned 2v4 without this, kept them home, but with its main mined out the AI sent them to the
# empty main next door (21 away), a base the teammate neither holds nor defends. So it stays:
# the copilot alone sends the teammate's idle workers (copilot/teammate/teammate.py)
WORKERS_SCRIPT = "// the teammate's workers are the copilot's too (spike S10aa)"
NO_SPEND = f"PlayerSetAlliance({TEAMMATE_PLAYER}, c_allianceIdSpend, 1, false);"
BANK_INIT = "gt_CopilotBank_Init();"
_STATES_OFF = (
    "Selectable",
    "Targetable",
    "Cursorable",
    "Highlightable",
    "Tooltipable",
    "StatusBar",
    "Radarable",
)


def bank_funcs(workers: bool = False) -> tuple[str, ...]:
    """The teammate map's functions: the bank markers (S10m), the gate (S10p, S10w) and the
    army trigger (S10x); with `workers` (2v3, 2v4: WORKERS_SCRIPT) that trigger takes the
    workers too."""
    if workers:
        control: tuple[str, ...] = ("        AISetUnitScriptControlled(u, true);",)
    else:
        control = (
            "        if (" + " && ".join(f'kind != "{w}"' for w in WORKER_TYPES) + ") {",
            "            AISetUnitScriptControlled(u, true);",
            "        }",
        )
    return (
        "// player 2's minerals and gas + 1 in the life of two markers the API shows (spike S10m);",
        f"// player 2 may spend player 1's money only while player 1 has over {LEND_ABOVE} (S10n);",
        "// player 1 may spend player 2's money only for GATE_LOOPS loops after a signal (S10p)",
        GATE_SIGNAL,
        ARMY_SCRIPT,
        *((WORKERS_SCRIPT,) if workers else ()),
        "unit gv_copilotBankMinerals;",
        "unit gv_copilotBankGas;",
        "unit gv_copilotGate;",
        "unit gv_copilotSignal;",
        "bool gv_copilotLend;",
        "int gv_copilotOpen;",
        "",
        "unit gf_CopilotBankMarker (int k) {",
        "    unit u;",
        '    UnitCreate(1, "InvisibleTargetDummy", c_unitCreateIgnorePlacement, '
        f"{TEAMMATE_PLAYER}, "
        f"PlayerStartLocation({TEAMMATE_PLAYER}), 270.0);",
        "    u = UnitLastCreated();",
        f"    UnitSetPropertyFixed(u, c_unitPropLifeMax, IntToFixed({BANK_LIFE} + k));",
        "    UnitSetState(u, c_unitStateInvulnerable, true);",
        *(f"    UnitSetState(u, c_unitState{s}, false);" for s in _STATES_OFF),
        "    UnitSetState(u, c_unitStateMoveSuppressed, true);",
        "    return u;",
        "}",
        "",
        "bool gt_CopilotBank_Func (bool testConds, bool runActions) {",
        "    bool lend;",
        "    UnitSetPropertyFixed(gv_copilotBankMinerals, c_unitPropLife, "
        f"IntToFixed(PlayerGetPropertyInt({TEAMMATE_PLAYER}, c_playerPropMinerals) + 1));",
        "    UnitSetPropertyFixed(gv_copilotBankGas, c_unitPropLife, "
        f"IntToFixed(PlayerGetPropertyInt({TEAMMATE_PLAYER}, c_playerPropVespene) + 1));",
        f"    lend = PlayerGetPropertyInt(1, c_playerPropMinerals) > {LEND_ABOVE};",
        "    if (lend != gv_copilotLend) {",
        "        gv_copilotLend = lend;",
        f"        PlayerSetAlliance(1, c_allianceIdSpend, {TEAMMATE_PLAYER}, lend);",
        "    }",
        "    if (gv_copilotOpen > 0) {",
        "        gv_copilotOpen = gv_copilotOpen - 1;",
        "        if (gv_copilotOpen == 0) {",
        f"            PlayerSetAlliance({TEAMMATE_PLAYER}, c_allianceIdSpend, 1, false);",
        "        }",
        "    }",
        "    UnitSetPropertyFixed(gv_copilotGate, c_unitPropLife, "
        "IntToFixed(1 + 10 * gv_copilotOpen));",
        "    return true;",
        "}",
        "",
        "bool gt_CopilotGate_Func (bool testConds, bool runActions) {",
        f"    gv_copilotOpen = {GATE_LOOPS};",
        f"    PlayerSetAlliance({TEAMMATE_PLAYER}, c_allianceIdSpend, 1, true);",
        "    UnitSetPropertyFixed(gv_copilotGate, c_unitPropLife, "
        "IntToFixed(1 + 10 * gv_copilotOpen));",
        "    return true;",
        "}",
        "",
        "bool gt_CopilotArmy_Func (bool testConds, bool runActions) {",
        "    unitgroup g;",
        "    int i;",
        "    unit u;",
        "    string kind;",
        f"    g = UnitGroup(null, {TEAMMATE_PLAYER}, RegionEntireMap(), "
        "UnitFilter(0, 0, 0, 0), 0);",
        "    i = UnitGroupCount(g, c_unitCountAll);",
        "    while (i > 0) {",
        "        u = UnitGroupUnit(g, i);",
        "        kind = UnitGetType(u);",
        *control,
        "        i = i - 1;",
        "    }",
        "    return true;",
        "}",
        "",
        "void gt_CopilotBank_Init () {",
        '    trigger t = TriggerCreate("gt_CopilotBank_Func");',
        '    trigger g = TriggerCreate("gt_CopilotGate_Func");',
        '    trigger a = TriggerCreate("gt_CopilotArmy_Func");',
        "    gv_copilotBankMinerals = gf_CopilotBankMarker(1);",
        "    gv_copilotBankGas = gf_CopilotBankMarker(2);",
        "    gv_copilotGate = gf_CopilotBankMarker(3);",
        "    UnitSetPropertyFixed(gv_copilotGate, c_unitPropLife, 1.0);",
        f'    UnitCreate(1, "{SIGNAL_UNIT}", c_unitCreateIgnorePlacement, {TEAMMATE_PLAYER}, '
        f"PlayerStartLocation({TEAMMATE_PLAYER}), 270.0);",
        "    gv_copilotSignal = UnitLastCreated();",
        "    UnitSetPropertyFixed(gv_copilotSignal, c_unitPropLifeMax, "
        f"IntToFixed({BANK_LIFE} + 4));",
        "    UnitSetState(gv_copilotSignal, c_unitStateInvulnerable, true);",
        *(
            f"    UnitSetState(gv_copilotSignal, c_unitState{s}, false);"
            for s in _STATES_OFF
            if s != "Selectable"
        ),
        "    UnitSetState(gv_copilotSignal, c_unitStateMoveSuppressed, true);",
        "    UnitSetState(gv_copilotSignal, c_unitStateFidget, false);",
        '    libNtve_gf_SendActorMessageToUnit(gv_copilotSignal, "SetOpacity 0.000000 0.000000");',
        '    libNtve_gf_SendActorMessageToUnit(gv_copilotSignal, "SetScale 0.010000");',
        "    TriggerAddEventUnitOrder(g, UnitRefFromUnit(gv_copilotSignal), "
        'AbilityCommand("stop", 0));',
        "    TriggerAddEventTimePeriodic(t, 0.0625, c_timeGame);  // every game loop",
        f"    TriggerAddEventTimePeriodic(a, {ARMY_EVERY_S}, c_timeGame);",
        "}",
        "",
    )


BANK_FUNCS = bank_funcs()


def bank_marker(health_max: float) -> str | None:
    """ "minerals", "gas", "gate" or "signal" for a marker of a teammate map (its life max),
    else None."""
    return BANK_KINDS.get(round(health_max) - BANK_LIFE)


BEFORE = "MeleeInitResources();"  # the teams go in before this line
AFTER = "MeleeInitOptions();"  # and again after this one
TEAMS_FOLDER = "Teams/Pinned"  # under Maps/: copilot.preflight.TEAM_MAPS (deviation 359)


def sides(teams: Sequence[Sequence[int]]) -> str:
    """'players 1 and 2 against 3 and 4', 'player 1 alone against 2, 3 and 4'."""

    def names(team: Sequence[int]) -> str:
        *rest, last = (str(p) for p in team)
        return f"{', '.join(rest)} and {last}" if rest else last

    first, *others = teams
    against = " against ".join(names(t) for t in others)
    if len(first) == 1:
        return f"player {first[0]} alone against {against}"
    return f"players {names(first)} against {against}"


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


# The script of a team map made before deviation 359 moved us (and the teammate) after
# MeleeInitUnits (deviation 330) and its start locations were all on the far side (deviation
# 349): such a map would undo the launch's pins, so it is made again (copilot/teams.py)
OLD_PLACEMENT = ("gf_CopilotPlaceTeam();", "// every start location is on the far side")
# 2v3, 2v4 and the 3v3 teammate: the army trigger takes the teammate's workers too (spike S10aa)
WORKERS_MODES = ("2v3", "2v4", "3v3")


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
            out += [line, *block, *([indent + NO_SPEND] if teammate else [])]
        elif teammate and line.strip() == AI_ANCHOR:
            out += [
                f"{indent}AIStart({TEAMMATE_PLAYER}, true, 0);",
                line,
                *(indent + call for call in GAS_OFF),
                indent + DESELECT_INIT,
                indent + BANK_INIT,
            ]
        elif teammate and line.startswith(FUNC_ANCHOR):
            bank = bank_funcs(workers=kind in WORKERS_MODES)  # the workers too (S10aa)
            out += [*DESELECT_FUNCS, *bank, line]
        else:
            out.append(line)
    return newline.join(out)


def team_map_name(source_stem: str, kind: str, teammate: bool = False) -> str:
    """Maps/Teams/Pinned/<this>.SC2Map: <source>_2v2, or <source>_2v2_teammate; 2v3 and 2v4 are
    always teammate maps and have no suffix (<source>_2v3)."""
    if teammate and kind not in TEAMMATE_MODES:
        return f"{source_stem}_{kind}_{TEAMMATE}"
    return f"{source_stem}_{kind}"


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


def seats_problem(name: str, starts: dict[int, Point], kind: str) -> str | None:
    """Why `kind` cannot be pinned on these start locations (copilot/start_pins.py); None when
    it can: our side on one side of the map and every enemy on the other, or you alone against
    a full map (a 1v3 on four start locations: one Computer on your side, deviation 302)."""
    ours, theirs = (len(t) for t in TEAMS[kind])
    n = len(starts)
    if n < ours + theirs:
        return f"{name} has {n} start locations; {kind} needs {ours + theirs}"
    side, far = n // 2, n - n // 2
    if ours > far or (theirs > far and not (ours == 1 and n == ours + theirs)):
        return (
            f"{name}'s {n} start locations are two sides of {side} and {far}: {kind} would put "
            "a computer on your side; it needs a map with more"
        )
    return None


def make_team_map(source: Path, kind: str, maps_dir: Path, teammate: bool = False) -> Path:
    """Maps/Teams/Pinned/<source>_<kind>.SC2Map (`teammate`: <source>_<kind>_teammate) from a melee
    map whose start locations seat the lineup (seats_problem); read back and compared before it
    counts. Returns its path. The start locations stay the source's: each launch pins every
    player on one (copilot/start_pins.py)."""
    if kind not in TEAMS:
        raise ValueError(f"teams: one of {', '.join(TEAMS)}, not {kind!r}")
    if teammate and kind not in WITH_TEAMMATE:
        raise ValueError(f"a teammate map is one of {', '.join(WITH_TEAMMATE)}, not {kind}")
    teammate = teammate or kind in TEAMMATE_MODES  # 2v3, 2v4: always (deviation 330)
    teams = TEAMS[kind]
    files = mpq.read_all(source)
    problem = seats_problem(source.stem, starts_by_id(files.get("Objects", b"")), kind)
    problem = problem or slots_problem(source.stem, files.get("MapInfo", b""), kind)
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
