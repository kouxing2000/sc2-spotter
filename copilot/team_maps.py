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

1v2 and 1v3 (deviation 302): player 1 alone, players 2 and 3 (and 4) allies, every pair across
enemies; a map with four start locations holds either (a 1v2 leaves one empty).

3v3 and 4v4 need maps with 6 and 8 start locations (none in the Melee pack: Flat64, Flat96 and
Flat128 have 4).

2v3 and 2v4 (deviation 330; Steven, 2026-12-15: "2 打多 ... 比如说 2 打 4"): players 1 and 2
against 3 to 5 or 3 to 6, always with the teammate (a teammate map, named <source>_2v3 with no
suffix), on a map with eight start locations (the 4v4 ladder maps; a 2v4 on six would leave no
free start). Start locations stay random, and a Computer whose starting units were moved keeps
building at its old start location (spike S10s: its buildings 41 to 43 cells from its moved
town hall, workers stuck at 17, a Zerg built nothing), so the Computers stay where SC2 put
them. Our team is moved instead, after MeleeInitUnits, before any AI starts (place_funcs; the
start locations are written into the script from the map's Objects): to the two neighboring
start locations no Computer has, farthest from the nearest Computer. burnysc2 takes our start
from our town hall; copilot.teams.forget_own_start drops our new spot from its enemy starts.
Computers may still start on our side of the map (spike S10t).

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
from copilot.map_preview import player_slots, start_points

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
BANK_FUNCS = (
    "// player 2's minerals and gas + 1 in the life of two markers the API shows (spike S10m);",
    f"// player 2 may spend player 1's money only while player 1 has over {LEND_ABOVE} (S10n);",
    "// player 1 may spend player 2's money only for GATE_LOOPS loops after a signal (S10p)",
    GATE_SIGNAL,
    ARMY_SCRIPT,
    "unit gv_copilotBankMinerals;",
    "unit gv_copilotBankGas;",
    "unit gv_copilotGate;",
    "unit gv_copilotSignal;",
    "bool gv_copilotLend;",
    "int gv_copilotOpen;",
    "",
    "unit gf_CopilotBankMarker (int k) {",
    "    unit u;",
    f'    UnitCreate(1, "InvisibleTargetDummy", c_unitCreateIgnorePlacement, {TEAMMATE_PLAYER}, '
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
    f"    g = UnitGroup(null, {TEAMMATE_PLAYER}, RegionEntireMap(), UnitFilter(0, 0, 0, 0), 0);",
    "    i = UnitGroupCount(g, c_unitCountAll);",
    "    while (i > 0) {",
    "        u = UnitGroupUnit(g, i);",
    "        kind = UnitGetType(u);",
    "        if (" + " && ".join(f'kind != "{w}"' for w in WORKER_TYPES) + ") {",
    "            AISetUnitScriptControlled(u, true);",
    "        }",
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
    f"    UnitSetPropertyFixed(gv_copilotSignal, c_unitPropLifeMax, IntToFixed({BANK_LIFE} + 4));",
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


def bank_marker(health_max: float) -> str | None:
    """ "minerals", "gas", "gate" or "signal" for a marker of a teammate map (its life max),
    else None."""
    return BANK_KINDS.get(round(health_max) - BANK_LIFE)


BEFORE = "MeleeInitResources();"  # the teams go in before this line
AFTER = "MeleeInitOptions();"  # and again after this one
TEAMS_FOLDER = "Teams"  # under Maps/: burnysc2 finds Maps/<folder>/<name>.SC2Map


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


UNITS_ANCHOR = "MeleeInitUnits();"  # our team is placed after this line (2v3, 2v4)
PLACE_CALL = "gf_CopilotPlaceTeam();"
# two start locations this near each other are neighbors (a pair for our team). The 4v4 ladder
# maps' nearest starts are 21 to 35 apart
# a town hall's worker rally (spike S10v: the API's link_name, link_index of RALLY_NEXUS,
# RALLY_COMMANDCENTER, RALLY_HATCHERY_WORKERS)
WORKER_RALLY = {"Nexus": ("RallyNexus", 0), "CommandCenter": ("RallyCommand", 0)}
WORKER_RALLY["Hatchery"] = ("RallyHatchery", 1)


def _rally_lines() -> list[str]:
    """Galaxy: a moved town hall's worker rally to `field` (gf_CopilotMoveGroup's locals)."""
    out: list[str] = []
    for kind, (ability, index) in WORKER_RALLY.items():
        out += [
            f'        if (field != null && kind == "{kind}") {{',
            "            UnitIssueOrder(u, OrderTargetingUnit("
            f'AbilityCommand("{ability}", {index}), field), c_orderQueueReplace);',
            "        }",
        ]
    return out


PAIR_NEAR = 36.0


def place_funcs(starts: Sequence[tuple[float, float]]) -> list[str]:
    """Galaxy (deviation 330): our team to the two neighboring start locations (PAIR_NEAR)
    that no Computer has, farthest from the nearest Computer's start; we keep ours and the
    teammate its own when that is as good. No such pair: the teammate to the free start
    nearest ours, if that is nearer than its own. Player 1's camera follows it. A Computer is
    never moved (spike S10s)."""
    n = len(starts)
    out = [
        "// our team's starts: the free pair farthest from the Computers (copilot.team_maps)",
        "unit gf_CopilotFieldNear (point p) {",
        "    unitgroup g;",
        "    int i;",
        "    unit u;",
        "    unit best;",
        "    fixed d;",
        "    fixed bd;",
        "    g = UnitGroup(null, c_playerAny, RegionCircle(p, 12.0), UnitFilter(0, 0, 0, 0), 0);",
        "    best = null;",
        "    bd = 1000.0;",
        "    i = UnitGroupCount(g, c_unitCountAll);",
        "    while (i > 0) {",
        "        u = UnitGroupUnit(g, i);",
        '        if (StringContains(UnitGetType(u), "MineralField", c_stringAnywhere, '
        "c_stringNoCase)) {",
        "            d = DistanceBetweenPoints(UnitGetPosition(u), p);",
        "            if (d < bd) {",
        "                bd = d;",
        "                best = u;",
        "            }",
        "        }",
        "        i = i - 1;",
        "    }",
        "    return best;",
        "}",
        "",
        "// the melee start sent the workers to mine at the old start, and set the town hall's",
        "// worker rally to a mineral field there (each new worker walked off: Steven's game",
        "// 2026-12-16, spike S10v): both to the new start's minerals. The data names and",
        "// indexes are the API's (S10v: link_name, link_index)",
        "void gf_CopilotMoveGroup (unitgroup g, point from, point to) {",
        "    int i;",
        "    unit u;",
        "    unit field;",
        "    string kind;",
        "    point here;",
        "    field = gf_CopilotFieldNear(to);",
        "    i = UnitGroupCount(g, c_unitCountAll);",
        "    while (i > 0) {",
        "        u = UnitGroupUnit(g, i);",
        "        here = UnitGetPosition(u);",
        "        UnitSetPosition(u, Point(PointGetX(to) + PointGetX(here) - PointGetX(from), "
        "PointGetY(to) + PointGetY(here) - PointGetY(from)), false);",
        "        kind = UnitGetType(u);",
        '        if (field != null && (kind == "SCV" || kind == "Probe" || kind == "Drone")) {',
        '            UnitIssueOrder(u, OrderTargetingUnit(AbilityCommand(kind + "Harvest", 0), '
        "field), c_orderQueueReplace);",
        "        }",
        *_rally_lines(),
        "        i = i - 1;",
        "    }",
        "}",
        "",
        "void gf_CopilotPlaceTeam () {",
        f"    point[{n}] s;",
        f"    bool[{n}] free;",
        f"    fixed[{n}] safe;",
        "    int i;",
        "    int j;",
        "    int p;",
        "    int bi;",
        "    int bj;",
        "    fixed d;",
        "    fixed score;",
        "    fixed best;",
        "    point ours;",
        "    point mate;",
        "    unitgroup g1;",
        "    unitgroup g2;",
        "    ours = PlayerStartLocation(1);",
        f"    mate = PlayerStartLocation({TEAMMATE_PLAYER});",
    ]
    out += [f"    s[{i}] = Point({x:.1f}, {y:.1f});" for i, (x, y) in enumerate(starts)]
    out += [
        "    i = 0;",
        f"    while (i < {n}) {{",
        "        free[i] = true;",
        "        safe[i] = 1000.0;",
        "        p = 3;",
        "        while (p <= 15) {",
        "            if (PlayerStatus(p) == c_playerStatusActive) {",
        "                d = DistanceBetweenPoints(PlayerStartLocation(p), s[i]);",
        "                if (d < 2.0) {",
        "                    free[i] = false;",
        "                }",
        "                if (d < safe[i]) {",
        "                    safe[i] = d;",
        "                }",
        "            }",
        "            p = p + 1;",
        "        }",
        "        i = i + 1;",
        "    }",
        "    best = -1.0;",
        "    bi = -1;",
        "    bj = -1;",
        "    i = 0;",
        f"    while (i < {n}) {{",
        "        j = 0;",
        f"        while (j < {n}) {{",
        "            if (i != j && free[i] && free[j]) {",
        f"                if (DistanceBetweenPoints(s[i], s[j]) <= {PAIR_NEAR:.1f}) {{",
        "                    score = MinF(safe[i], safe[j]);",
        "                    if (DistanceBetweenPoints(s[i], ours) < 2.0) {",
        "                        score = score + 0.5;",
        "                    }",
        "                    if (DistanceBetweenPoints(s[j], mate) < 2.0) {",
        "                        score = score + 0.25;",
        "                    }",
        "                    if (score > best) {",
        "                        best = score;",
        "                        bi = i;",
        "                        bj = j;",
        "                    }",
        "                }",
        "            }",
        "            j = j + 1;",
        "        }",
        "        i = i + 1;",
        "    }",
        "    g1 = UnitGroup(null, 1, RegionEntireMap(), UnitFilter(0, 0, 0, 0), 0);",
        f"    g2 = UnitGroup(null, {TEAMMATE_PLAYER}, RegionEntireMap(), "
        "UnitFilter(0, 0, 0, 0), 0);",
        "    if (bi >= 0) {",
        "        if (DistanceBetweenPoints(s[bi], ours) > 2.0) {",
        "            gf_CopilotMoveGroup(g1, ours, s[bi]);",
        "            CameraPan(1, s[bi], 0.0, -1, 10.0, false);",
        "        }",
        "        if (DistanceBetweenPoints(s[bj], mate) > 2.0) {",
        "            gf_CopilotMoveGroup(g2, mate, s[bj]);",
        "        }",
        "        return;",
        "    }",
        "    // no free pair: the teammate to the free start nearest ours",
        "    best = DistanceBetweenPoints(ours, mate);",
        "    bj = -1;",
        "    i = 0;",
        f"    while (i < {n}) {{",
        "        d = DistanceBetweenPoints(ours, s[i]);",
        "        if (free[i] && d > 2.0 && d < best) {",
        "            best = d;",
        "            bj = i;",
        "        }",
        "        i = i + 1;",
        "    }",
        "    if (bj >= 0) {",
        "        gf_CopilotMoveGroup(g2, mate, s[bj]);",
        "    }",
        "}",
        "",
    ]
    return out


def team_script(
    script: str,
    teams: Sequence[Sequence[int]],
    kind: str,
    teammate: bool = False,
    starts: Sequence[tuple[float, float]] = (),
) -> str:
    """The melee script with the teams' alliances at map init (ValueError: not a melee
    script this knows). `teammate`: player 2 is the copilot's (the module's docstring);
    `starts` (2v3, 2v4): the map's start locations, to place the teammate next to us."""
    newline = "\r\n" if "\r\n" in script else "\n"
    if "TriggerLibs/NativeLib" not in script or "libNtve_InitLib();" not in script:
        raise ValueError(f"{SCRIPT}: no NativeLib (include and init): not a melee map script")
    anchors = (BEFORE, AFTER, AI_ANCHOR) if teammate else (BEFORE, AFTER)
    if starts:
        anchors = (*anchors, UNITS_ANCHOR)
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
        elif starts and line.strip() == UNITS_ANCHOR:
            out += [line, indent + PLACE_CALL]
        elif teammate and line.startswith(FUNC_ANCHOR):
            out += [*DESELECT_FUNCS, *BANK_FUNCS, *(place_funcs(starts) if starts else []), line]
        else:
            out.append(line)
    return newline.join(out)


def team_map_name(source_stem: str, kind: str, teammate: bool = False) -> str:
    """Maps/Teams/<this>.SC2Map: <source>_2v2, or <source>_2v2_teammate; 2v3 and 2v4 are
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


def make_team_map(source: Path, kind: str, maps_dir: Path, teammate: bool = False) -> Path:
    """Maps/Teams/<source>_<kind>.SC2Map (`teammate`: <source>_<kind>_teammate) from a melee
    map with enough start locations; read back and compared before it counts. Returns its
    path."""
    if kind not in TEAMS:
        raise ValueError(f"teams: one of {', '.join(TEAMS)}, not {kind!r}")
    if teammate and kind not in WITH_TEAMMATE:
        raise ValueError(f"a teammate map is one of {', '.join(WITH_TEAMMATE)}, not {kind}")
    teammate = teammate or kind in TEAMMATE_MODES  # 2v3, 2v4: always (deviation 330)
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
    objects = start_points(files.get("Objects", b"")) if kind in TEAMMATE_MODES else []
    files[SCRIPT] = team_script(script, teams, kind, teammate, objects).encode("utf-8")
    target = maps_dir / TEAMS_FOLDER / f"{team_map_name(source.stem, kind, teammate)}.SC2Map"
    mpq.write(target, files)
    if mpq.read_all(target) != files:
        target.unlink()
        raise ValueError(f"{target.name}: the archive does not read back the same; removed")
    return target
