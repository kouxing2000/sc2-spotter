"""Configuration: `config/default.yaml`, optionally deep-merged with an override file, validated by
pydantic (docs/design.md section 10).

Unit type names are checked against the installed burnysc2 enums at load time (rule 3), so a typo
fails at start-up instead of silently never matching a unit.

One source (code audit, 2026-11-26): every behavior's section is required, its priority, color
and label only in the yaml. Where a field keeps a Python default, it equals the yaml's value
(tests/test_config_defaults.py), the race sections' too.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SerializeAsAny,
    field_validator,
    model_validator,
)
from sc2.constants import FakeEffectID
from sc2.data import AIBuild, Difficulty, Race
from sc2.ids.ability_id import AbilityId
from sc2.ids.effect_id import EffectId
from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

from copilot.screens import normalize as normalize_screen

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = REPO_ROOT / "config" / "default.yaml"
RACES_DIR = REPO_ROOT / "config" / "races"  # <race>.yaml: RaceConfig, below
RACE_NAMES = ("terran", "protoss", "zerg")
RANDOM = "random"  # game.race / opponent race: SC2 picks one of RACE_NAMES when the game starts
OPPONENT_NAMES = (*RACE_NAMES, RANDOM)
# game.mode -> players per side (Steven 2026-11-25: "can we support 2 V2 OR 3 V3 , OR 4V 4",
# "start 2 v2 is fine"; copilot/teams.py). 3v3 and 4v4 are accepted and refused when a game
# starts: no map has 6 or 8 start locations yet.
# Players on each side: ours (us and the Computers with us), theirs (Steven, 2026-11-25: "can we
# support 2 V2 OR 3 V3 , OR 4V 4"; 2026-12-14, of a carrier style that takes on a bigger army:
# "1v3 比如", then "都做": one of us against two or three Computers; deviation 302)
TEAM_SIDES: dict[str, tuple[int, int]] = {
    "1v1": (1, 1),
    "1v2": (1, 2),
    "1v3": (1, 3),
    "2v2": (2, 2),
    # you and the copilot's teammate against three or four Computers (Steven, 2026-12-15:
    # "2 打多 ... 比如说 2 打 4"; deviation 330): the ally is always the teammate
    "2v3": (2, 3),
    "2v4": (2, 4),
    "3v3": (3, 3),
    "4v4": (4, 4),
}
TEAM_MODES = tuple(m for m in TEAM_SIDES if m != "1v1")  # default_builds keys beside the races
# Who stands beside you on our side (deviation 353; Steven, 2026-12-17:
# "添加队友的时候能不能有两种队友？一种是 Copilot 控制的队友，当然这个好像应该只能有一个。  # noqa: RUF003 (his words)
# 还有一种是普通电脑队友"): the copilot's teammate (copilot/teammate/) and SC2's Computer,
# game.allies[].controller's words
TEAMMATE, COMPUTER = "teammate", "computer"
ALLY_KINDS = (TEAMMATE, COMPUTER)
MAX_TEAMMATES = 1  # the copilot plays one teammate: one of ours at most, the others Computers
# The kinds of ally each team lineup takes, the start window's + offers (copilot/launcher.py's
# lineup_step) and TEAMMATE_MODES, WITH_TEAMMATE are made of: a 2v2 either; 2v3 and 2v4 only the
# teammate (deviation 330: their maps have no start location on our side but ours and the
# teammate's, deviation 349, so a Computer ally would start among the enemies); 3v3 either, the
# teammate the first ally (player 2) and one at most (MAX_TEAMMATES; Steven, 2026-12-17, "Both
# 3v3s first"; deviation 357: you, the teammate and a Computer ally, or you and two Computer
# allies); 4v4 Computers. A lineup with no allies (1v1, 1v2, 1v3) is not here.
LINEUP_ALLIES: dict[str, tuple[str, ...]] = {
    "2v2": (TEAMMATE, COMPUTER),
    "2v3": (TEAMMATE,),
    "2v4": (TEAMMATE,),
    "3v3": (TEAMMATE, COMPUTER),
    "4v4": (COMPUTER,),
}
# the ally is always the copilot's teammate (deviation 330): 2v3, 2v4
TEAMMATE_MODES = tuple(m for m, kinds in LINEUP_ALLIES.items() if kinds == (TEAMMATE,))
# the modes a teammate may play: 2v2, 2v3, 2v4, 3v3
WITH_TEAMMATE = tuple(m for m, kinds in LINEUP_ALLIES.items() if TEAMMATE in kinds)
TEAMMATE_RACES = ("protoss", "terran")


def allies_in(mode: str) -> int:
    """The Computers on our side in this mode."""
    return TEAM_SIDES[mode][0] - 1


def opponents_in(mode: str) -> int:
    """The Computers on theirs."""
    return TEAM_SIDES[mode][1]


def players_in(mode: str) -> int:
    """Every player of the game, us included: the start locations its map needs."""
    return sum(TEAM_SIDES[mode])


LOOPS_PER_SECOND = 22.4
# game.language (Steven, 2026-11-27: "将来可以支持中英文"): what the coach says and writes
# (config/messages.<language>.yaml, config/races/<race>.<language>.yaml, the builds' words), the
# voice, and the window's and menu's text (config/ui.<language>.yaml). The screen is English in
# both (S4: only ASCII is drawn).
LANGUAGES = ("zh", "en")
Language = Literal["zh", "en"]
# game.display_mode (Steven, 2026-12-04: "每次都是窗口模式。能不能记住我以前的模式"): how StarCraft
# II opens for a game a person plays; sc2: as SC2's own setting says (copilot/display.py)
DISPLAY_MODES = ("sc2", "windowed", "fullscreen", "borderless")
DisplayMode = Literal["sc2", "windowed", "fullscreen", "borderless"]

# keep (Phase 2, macro behaviors): send nothing at the end, the unit carries on (mining, building).
RestoreMode = Literal["prior", "idle", "hold", "keep"]
# The workers that build (not the MULE). Any command to a unit he has selected resets its
# command card, so an open build menu (B, V) closes: auto_group waits while he has one selected
# (auto_group.wait_while_selected, deviation 204), and the copilot leaves one he has selected
# alone (lease.leave_selected_workers, deviation 348).
BUILDING_WORKERS: tuple[str, ...] = ("SCV", "PROBE", "DRONE")


def seconds_to_loops(seconds: float) -> int:
    return round(seconds * LOOPS_PER_SECOND)


def _check_unit_types(names: list[str]) -> list[str]:
    unknown = [n for n in names if n not in UnitTypeId.__members__]
    if unknown:
        raise ValueError(f"not a UnitTypeId name in the installed burnysc2: {unknown}")
    return names


# EffectId names, plus the strings burnysc2 uses for unit-based effects (e.g. KD8CHARGE); built
# once, as _ITEM_NAMES
_EFFECT_NAMES = frozenset(EffectId.__members__) | frozenset(FakeEffectID.values())


def _check_effect_names(names: list[str]) -> list[str]:
    unknown = [n for n in names if n not in _EFFECT_NAMES]
    if unknown:
        raise ValueError(f"not an EffectId name in the installed burnysc2: {unknown}")
    return names


def _check_ascii(text: str) -> str:
    # S4: SC2 debug text drops a whole string that contains any non-ASCII character.
    if not text.isascii():
        raise ValueError(f"overlay text must be ASCII (S4), got {text!r}")
    return text


def _unit_name(name: str) -> str:
    _check_unit_types([name])
    return name


def _ability_name(name: str) -> str:
    if name not in AbilityId.__members__:
        raise ValueError(f"not an AbilityId name in the installed burnysc2: {name}")
    return name


def _upgrade_name(name: str) -> str:
    if name not in UpgradeId.__members__:
        raise ValueError(f"not an UpgradeId name in the installed burnysc2: {name}")
    return name


def _effect_name(name: str) -> str:
    _check_effect_names([name])
    return name


def _race_name(name: str) -> str:
    if name.capitalize() not in Race.__members__:
        raise ValueError(f"unknown race {name!r}")
    return name.lower()


# Names checked against the installed burnysc2 as they load (rule 3): a field of this type, each
# item of a list, each key of a dict (code audit, 2026-11-26: 14 field validators only called
# _check_unit_types). The same values pass and fail as before; a bad one is named on its own.
UnitName = Annotated[str, AfterValidator(_unit_name)]
AbilityName = Annotated[str, AfterValidator(_ability_name)]
UpgradeName = Annotated[str, AfterValidator(_upgrade_name)]
EffectName = Annotated[str, AfterValidator(_effect_name)]
RaceName = Annotated[str, AfterValidator(_race_name)]  # terran, protoss, zerg, random; lower case
AsciiText = Annotated[str, AfterValidator(_check_ascii)]  # on screen (S4)
# game.screen: sc2, primary, DISPLAYn or DISPLAYn@LEFT,TOP,WxH, kept as screens.normalize writes it
ScreenValue = Annotated[str, AfterValidator(normalize_screen)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class OpponentConfig(_Strict):
    race: RaceName = "zerg"
    difficulty: str = "Medium"
    # The computer's style: burnysc2's AIBuild (Computer(..., ai_build=...)); RandomBuild lets
    # the AI pick one of the others each game.
    ai_build: str = "RandomBuild"
    # who plays it: the Computer's own AI, or (an ally in 2v2 only) the copilot's teammate
    # (copilot/teammate/, docs/2v2-proposal.md; Steven 2026-12-13: "做 B", "队友先用神族"):
    # SC2 still gets a Computer slot, whose AI the teammate map turns off (team_maps.py)
    controller: Literal["computer", "teammate"] = "computer"

    @field_validator("difficulty")
    @classmethod
    def _difficulty(cls, v: str) -> str:
        if v not in Difficulty.__members__:
            raise ValueError(f"unknown difficulty {v!r}; one of {list(Difficulty.__members__)}")
        return v

    @field_validator("ai_build")
    @classmethod
    def _ai_build(cls, v: str) -> str:
        if v not in AIBuild.__members__:
            raise ValueError(f"unknown ai_build {v!r}; one of {list(AIBuild.__members__)}")
        return v


# game.team_ai_builds' default (Steven, 2026-12-15, "默认 Macro")
TEAM_AI_BUILDS = {"1v2": "Macro", "1v3": "Macro", "2v3": "Macro", "2v4": "Macro"}


class GameConfig(_Strict):
    race: RaceName = "terran"
    # 1v1: `opponent` (the Computer). 2v2: `allies` (1 Computer on our side) and `opponents`
    # (2); 1v2, 1v3: no allies, 2 or 3 opponents (TEAM_SIDES); `opponent` is then the first
    # opponent (the coach's matchup and build). A team mode needs a team map
    # (Maps/Teams/Pinned/<map>_<mode>, copilot/teams.py; `team_maps`: the default).
    mode: Literal["1v1", "1v2", "1v3", "2v2", "2v3", "2v4", "3v3", "4v4"] = "1v1"
    opponent: OpponentConfig = OpponentConfig()
    allies: list[OpponentConfig] = Field(default_factory=list)
    opponents: list[OpponentConfig] = Field(default_factory=list)
    team_maps: dict[str, str] = Field(
        # 1v2, 1v3: the map config/map_terrain.yaml puts first (deviation 315; Steven,
        # 2026-12-15: a choke to hold, rocks in the way, or an island): FearandFaithLE, its
        # natural's way out 4.7 cells wide (a 1v1 ladder natural: 3.5-9.2), the nearest
        # computer 166 away by ground. Before: Flat128, open everywhere (41)
        default_factory=lambda: {
            "2v2": "Flat64_2v2",
            "1v2": "FearandFaithLE_1v2",
            "1v3": "FearandFaithLE_1v3",
            # 2v3, 2v4 on a 4v4 map: we and the teammate pinned on one side, every Computer on
            # the other (deviation 359)
            "2v3": "Slowdive_2v3",
            "2v4": "Slowdive_2v4",
            # 3v3 on the same eight-start map: every player pinned at launch, the Computer allies
            # on our side, the enemies across (copilot/start_pins.py; deviation 359)
            "3v3": "Slowdive_3v3",
        }
    )
    # The computers' style in a mode when none is given (--ai-build, a --vs spec): 1v2, 1v3
    # Macro (Steven, 2026-12-15, "默认 Macro": they build up before they attack; masscarrier vs
    # three Medium computers lost at 8:35 against random styles, held to 14:00 against Macro).
    # Used by the command line (copilot/main.py) and the start window (it sets its computers to
    # it when it switches to the mode); `opponents` written in a config keep their own.
    team_ai_builds: dict[str, str] = Field(default_factory=lambda: dict(TEAM_AI_BUILDS))
    map: str = "Simple64"
    save_replays: bool = True
    game_step: int = Field(default=2, ge=1, le=8)
    # An exception inside one behavior (2026-11-23: a sort crashed protoss_build): "play"
    # isolates it when a person plays (that behavior is logged with its traceback, switched
    # off for the game, its leases end with their restore, the voice says so once) and
    # raises in tests and scenarios; "isolate" / "raise" always do that.
    behavior_errors: Literal["play", "isolate", "raise"] = "play"
    language: Language = "zh"  # LANGUAGES; `copilot play --lang en`
    # DISPLAY_MODES: how SC2 opens for a person's game (play, the sandbox, the drill);
    # unattended games are always windowed. `copilot play --display fullscreen`
    display_mode: DisplayMode = "sc2"
    # which monitor SC2 opens on for a person's game (copilot/screens.py; Steven, 2026-12-06):
    # sc2 = SC2's own saved position, nothing sent; unattended games always that.
    # `copilot play --screen primary`; `copilot screens` lists the values
    screen: ScreenValue = "sc2"
    # 2026-12-07 (deviation 215): SC2 opened on the primary screen in borderless whatever the
    # -windowx: once SC2's window shows, the copilot moves it onto the chosen monitor
    # (copilot/sc2_window.py); false: the arguments only. It waits at most screen_wait_s
    screen_move: bool = True
    screen_wait_s: float = Field(default=20.0, gt=0.0, le=120.0)
    # a person's game: SC2 stays open this long after the result and its replay, the game's
    # end and score screens up (Steven 2026-12-13, deviation 255; 60 s and the replay first
    # since 2026-12-17, deviation 364; copilot/runner.py Session._end). Closing SC2 ends it
    # sooner. 0: leave at once; at most 10 minutes; unattended games never wait
    end_linger_s: float = Field(default=60.0, ge=0.0, le=600.0)
    # 2026-12-18 (deviation 370): in that wait SC2 is checked every 0.5 s; once the player has
    # left the game (its score screen: an API game draws none, SC2's window went black) SC2 is
    # closed at once. false: the wait runs out (or he closes SC2), as before
    end_close_on_leave: bool = True
    # a check SC2 has not answered in this many seconds: he has left the game (deviation 371:
    # after the real click SC2 answers the ping, never the observation; before it a check takes
    # about 50 ms at most; copilot/compat.py CHECK_WITHIN_S)
    end_check_within_s: float = Field(default=1.5, ge=0.2, le=10.0)
    # Windows' QuickEdit in the console window a copilot command runs in (2026-12-18, deviation
    # 367: a click there selected text, and every print waited, the command with it): true =
    # off while the command runs, put back when it ends (copilot/console.py; copilot/main.py
    # main). false: put back as soon as the config is read
    quick_edit_off: bool = True

    @field_validator("team_ai_builds")
    @classmethod
    def _team_ai_builds(cls, v: dict[str, str]) -> dict[str, str]:
        for mode, build in v.items():
            if mode not in TEAM_SIDES or mode == "1v1":
                raise ValueError(f"game.team_ai_builds: not a team mode: {mode!r}")
            if build not in AIBuild.__members__:
                raise ValueError(f"game.team_ai_builds: unknown ai_build {build!r}")
        return v

    @model_validator(mode="before")
    @classmethod
    def _lineup(cls, data: Any) -> Any:
        """1v1: `opponents` may name the one opponent (it becomes `opponent`); no allies.
        A team mode: as many opponents as its side has (TEAM_SIDES; none given: `opponent` for
        each) and allies for the rest of ours (none given: random-race allies of the first
        opponent's difficulty; 1v2, 1v3: none); `opponent` becomes the first opponent."""
        if not isinstance(data, dict):
            return data
        mode = str(data.get("mode", "1v1"))
        if mode not in TEAM_SIDES:
            return data  # the field's own check names the mode
        size, n_allies = opponents_in(mode), allies_in(mode)
        data = dict(data)
        opponents = list(data.get("opponents") or [])
        allies = list(data.get("allies") or [])
        if mode == "1v1":
            if allies:
                raise ValueError("game.allies: a 1v1 game has none (game.mode: 2v2)")
            if len(opponents) > 1:
                raise ValueError(f"game.opponents: one in 1v1, not {len(opponents)}")
            if opponents:
                data["opponent"] = opponents[0]
            data["opponents"] = []
            return data
        first = data.get("opponent") or {}
        if not opponents:
            opponents = [first] * size
        if len(opponents) != size:
            raise ValueError(f"game.opponents: {size} in {data['mode']}, not {len(opponents)}")
        if mode in TEAMMATE_MODES:
            # the ally is the teammate: Terran unless it names Protoss (deviation 330)
            given = _as_dict(allies[0]) if allies else {}
            race = given.get("race", "terran")
            race = "terran" if race == RANDOM else race
            allies = [{**given, "race": race, "controller": "teammate"}]
        if not allies:
            lead = _as_dict(opponents[0])
            allies = [{"race": RANDOM, "difficulty": lead.get("difficulty", "Medium")}] * n_allies
        if len(allies) != n_allies:
            raise ValueError(f"game.allies: {n_allies} in {data['mode']}, not {len(allies)}")
        data.update(opponents=opponents, allies=allies, opponent=opponents[0])
        return data

    @model_validator(mode="after")
    def _teammate(self) -> GameConfig:
        """The teammate plays on our side, in 2v2, Protoss (T1)."""
        if any(o.controller != "computer" for o in (self.opponent, *self.opponents)):
            raise ValueError(
                "game.opponents: Computers only; the teammate is an ally (game.allies)"
            )
        if self.has_teammate:
            if self.mode not in WITH_TEAMMATE:
                raise ValueError(
                    f"game.allies: a teammate only in {', '.join(WITH_TEAMMATE)}, not {self.mode}"
                )
            first, *rest = self.allies
            if first.controller != "teammate" or any(a.controller == "teammate" for a in rest):
                raise ValueError(
                    "game.allies: one teammate, the first ally (player 2); the others are "
                    "Computers (deviation 357)"
                )
            race = self.allies[0].race
            if race not in TEAMMATE_RACES:
                raise ValueError(
                    f"game.allies: the teammate plays {' or '.join(TEAMMATE_RACES)} (Steven "
                    f"2026-12-13: 队友先用神族; 2026-12-15: 人族架坦克好防守), not {race}"
                )
        return self

    @property
    def has_teammate(self) -> bool:
        """An ally is the copilot's teammate (2v2: the ally; 3v3: the first), not a Computer."""
        return any(a.controller == "teammate" for a in self.allies)

    def lineup(self) -> tuple[list[OpponentConfig], list[OpponentConfig]]:
        """The Computers on our side and on theirs."""
        if self.mode == "1v1":
            return [], [self.opponent]
        return list(self.allies), list(self.opponents)


def _as_dict(item: Any) -> dict[str, Any]:
    return item.model_dump() if isinstance(item, BaseModel) else dict(item)


class LeaseConfig(_Strict):
    max_concurrent: int = Field(default=12, ge=0)
    max_fraction: float = Field(default=0.4, ge=0.0, le=1.0)
    cooldown_s: float = Field(default=1.0, ge=0.0)
    human_cooldown_s: float = Field(default=3.0, ge=0.0)
    # a unit taken back again within takeback_window_s: its cooldown doubles, at most
    # takeback_max_s (the coordinator's call under Steven's "decide yourself", deviation 171)
    takeback_backoff: bool = True
    takeback_window_s: float = Field(default=30.0, gt=0.0)
    takeback_max_s: float = Field(default=12.0, ge=0.0)
    # the game refused an order as one the unit cannot take (stasis, NotSupported...): no
    # behavior leases it for this long (simtest 2026-11-25: 10 moves re-sent; deviation 108)
    refused_backoff_s: float = Field(default=10.0, ge=0.0)
    ledger_match_loops: int = Field(default=8, ge=0)
    reissue_min_distance: float = Field(default=1.0, ge=0.0)
    group_order_min_units: int = Field(default=3, ge=0)  # 0 = every human command takes back
    # The group orders that keep the leases of the leased units in them (Steven, 2026-12-17,
    # "Right-click gives back"; deviation 355): these abilities given on the ground (a point,
    # not a unit), his a-move. Any other group order (a right-click, a move, an attack on a
    # unit, stop, hold, patrol, an ability) takes them back, as an order to one unit does.
    # [] = every group order takes back. AbilityId names (rule 3), compared by the general
    # ability (a Battlecruiser's ATTACK_BATTLECRUISER is ATTACK_ATTACK).
    group_order_keeps: list[AbilityName] = ["ATTACK_ATTACK", "ATTACK"]
    # Macro leases (SCVs: idle_worker, auto_repair, auto_supply) have their own cap; rule 5's
    # army share counts only micro leases (workers are not army, so it would block them all).
    macro_max_concurrent: int = Field(default=2, ge=0)
    # A unit carrying a channelled cast (a Battlecruiser's Yamato or Tactical Jump: CHANNELS in
    # copilot/lease/models.py), yours or a behavior's, is taken by no other behavior until it is
    # out; an emergency still may (deviation 247), but effect_dodge, the only one, does not ask
    # for such a unit (deviation 296)
    keep_channels: bool = True
    # Steven, 2026-12-16: "一个农民我还没选好要造什么，我的 B 或者 V 都已经被 cancel 了，  # noqa: RUF003
    # 好像被操控了一样". A command to a unit he has selected closes his open build menu:
    # idle_worker sent the probe that had just placed his building back to mining. A worker
    # that builds (BUILDING_WORKERS) he has selected is his: no behavior leases it, and a lease
    # on it sends it nothing more (no restore either), until he selects something else; the
    # scout key's scout_run still takes it (he asked). false: the old way (deviation 348)
    leave_selected_workers: bool = True

    @property
    def group_order_keep_ids(self) -> frozenset[int]:
        """group_order_keeps as AbilityId values."""
        return frozenset(AbilityId[name].value for name in self.group_order_keeps)


class IntentConfig(_Strict):
    order_grace_steps: int = Field(default=2, ge=0)
    point_tolerance: float = Field(default=0.75, ge=0.0)
    arrive_tolerance: float = Field(default=0.5, ge=0.0)
    signal_b_unleased: bool = False


class BehaviorConfig(_Strict):
    """A behavior's section: its own priority, color and label come only from the yaml (code
    audit, 2026-11-26: the Python fallbacks white and "AI" were never what a behavior had).
    The other fields here are the same for most behaviors: a section names what differs."""

    enabled: bool = True
    priority: int
    emergency: bool = False
    max_duration_s: float = Field(gt=0.0)
    min_human_quiet_ms: int = Field(default=400, ge=0)
    restore: RestoreMode = "prior"
    color: tuple[int, int, int]
    label: str

    # A validator, not AsciiText: the race behaviors' classes redeclare `label` with their own
    # default (copilot/races/), which drops the base field's type and its check, not this
    @field_validator("label")
    @classmethod
    def _label(cls, v: str) -> str:
        return _check_ascii(v)

    @field_validator("color")
    @classmethod
    def _color(cls, v: tuple[int, int, int]) -> tuple[int, int, int]:
        if not all(0 <= c <= 255 for c in v):
            raise ValueError(f"color channels must be 0-255, got {v}")
        return v

    @property
    def max_loops(self) -> int:
        return seconds_to_loops(self.max_duration_s)

    @property
    def min_human_quiet_loops(self) -> int:
        return seconds_to_loops(self.min_human_quiet_ms / 1000)


class BanelingSplitConfig(BehaviorConfig):
    # race played -> the units that step away (Steven 2026-11-26: every race where it applies;
    # docs/progress.md). A plain list is every race's.
    units: dict[str, list[str]] = {
        "terran": ["MARINE", "MARAUDER", "SCV"],
        "zerg": ["ZERGLING", "DRONE"],
        "protoss": ["ZEALOT", "ADEPT", "HIGHTEMPLAR", "PROBE"],
    }
    trigger_range: float = Field(default=4.0, gt=0.0)
    clear_range: float = Field(default=5.0, gt=0.0)
    flee_distance: float = Field(default=2.5, gt=0.0)
    split_radius: float = Field(default=2.2, ge=0.0)
    split_weight: float = Field(default=1.0, ge=0.0)
    approach_min_closing: float = Field(default=0.02, ge=0.0)

    @field_validator("units", mode="before")
    @classmethod
    def _units(cls, v: Any) -> Any:
        if isinstance(v, list):
            v = {race: list(v) for race in RACE_NAMES}
        if isinstance(v, dict):
            unknown = sorted(set(v) - set(RACE_NAMES))
            if unknown:
                raise ValueError(f"units: not a race {unknown}")
            for names in v.values():
                _check_unit_types(list(names))
        return v

    def units_for(self, race: str) -> frozenset[str]:
        """The units of `race` (none listed: none); not one of the three (random before SC2
        gives one): every race's."""
        if race in RACE_NAMES:
            return frozenset(self.units.get(race, []))
        return frozenset(name for names in self.units.values() for name in names)

    @model_validator(mode="after")
    def _ranges(self) -> BanelingSplitConfig:
        if self.clear_range < self.trigger_range:
            raise ValueError("clear_range must be >= trigger_range, or a lease ends as it starts")
        return self


class EffectDodgeConfig(BehaviorConfig):
    margin: float = Field(default=0.5, ge=0.0)  # section 6: effect radius + unit radius + 0.5
    done_extra: float = Field(default=0.5, ge=0.0)  # done this far beyond the trigger edge
    min_flee: float = Field(default=1.0, gt=0.0)  # shortest move target
    # Steven 2026-12-14 ("我们的大和怎么不会躲火蟑螂的攻击呢?", "三个都改"; deviation 296):
    # flying units dodge too, the effects that hit air (threats.air_effects). A flyer flies
    # straight out (no pathing), never into an enemy anti-air's range + air_margin it is not
    # in already, if it can help it. Not a unit carrying a Yamato or a Tactical Jump (CHANNELS)
    air: bool = True
    air_margin: float = Field(default=1.0, ge=0.0)
    air_skip: list[UnitName] = ["LIBERATORAG", "INTERCEPTOR"]  # sieged; the carrier's
    # Rule 5's caps (lease.max_concurrent, max_fraction) hold a dodge back: with a battlecruiser
    # and a viking under two biles only one stepped out (deviation 296). Steven 2026-12-15,
    # "两个都修" (deviation 298): false, the default, every unit in an effect dodges at once and
    # its leases count in neither cap; true: in both, as before
    capped: bool = False
    # A ground unit's way out ends on no own ground unit that stands there (idle, held, firing)
    # while a free spot exists: everyone dodging at once, the first out held on the spots of the
    # last, who stopped short in the storm (scenario storm, deviation 298). false: as before
    free_spot: bool = True


class LowHpRetreatConfig(BehaviorConfig):
    hp_threshold: float = Field(default=0.35, gt=0.0, lt=1.0)
    min_range: float = Field(default=4.0, ge=0.0)  # section 6: ranged units, ground_range >= 4
    trigger_extra: float = Field(default=1.0, ge=0.0)  # an enemy within own range + this
    clear_extra: float = Field(default=2.0, ge=0.0)  # done: every enemy beyond its range + this
    behind_distance: float = Field(default=2.0, gt=0.0)  # how far behind the army centroid
    prefer_medivac: bool = True  # head for the nearest own MEDIVAC when there is one
    # Steven 2026-12-10 (deviation 241): hurt flying army units with a weapon pull back too,
    # pressed by anti-air (its range or ours against it + trigger_extra), in a straight line
    # behind the army (else to the nearest town hall of ours) that crosses no anti-air's
    # range + air_margin; no line: straight away from the anti-air, air_step at a time
    air: bool = True
    air_margin: float = Field(default=1.0, ge=0.0)
    air_step: float = Field(default=4.0, gt=0.0)
    air_skip: list[UnitName] = ["LIBERATORAG"]  # sieged: it cannot move
    # Steven 2026-12-14 (deviation 290): a hurt ground unit fires on the way back, its weapon
    # ready and an enemy already in its range (one shot, never a step toward it), while its
    # life is at least run_below; below that it only runs. false: the run alone, as before
    fire_back: bool = True
    # below this life only the run (no shot); 0 since 2026-12-14 (deviation 293): at any life
    run_below: float = Field(default=0.0, ge=0.0, lt=1.0)

    @model_validator(mode="after")
    def _run_below(self) -> LowHpRetreatConfig:
        if self.run_below > self.hp_threshold:
            raise ValueError("run_below above hp_threshold: no hurt unit would fire back")
        return self


class BlinkBackConfig(BehaviorConfig):
    units: list[UnitName] = ["STALKER"]
    hp_threshold: float = Field(default=0.5, gt=0.0, lt=1.0)
    shield_below: float = Field(default=1.0, gt=0.0)  # shields under this count as 0
    distance: float = Field(default=8.0, gt=0.0)  # blink range, unverified
    cooldown_s: float = Field(default=7.0, gt=0.0)  # blink cooldown, unverified
    enemy_range: float = Field(default=12.0, gt=0.0)  # "back" = away from enemies this close
    upgrade: UpgradeName = "BLINKTECH"


MacroMode = Literal["off", "remind", "auto"]


class MacroBehaviorConfig(BehaviorConfig):
    """An auto-macro behavior (deviation 36). `mode` decides, not `enabled`: off does nothing,
    remind only speaks (voice), auto acts through leases. The units it works with (the worker,
    the townhalls...) are the race's: copilot/races/<race>.py."""

    mode: MacroMode = "auto"
    restore: RestoreMode = "keep"
    remind_cooldown_s: float = Field(default=10.0, ge=0.0)


class IdleWorkerConfig(MacroBehaviorConfig):
    idle_s: float = Field(default=6.0, ge=0.0)  # idle this long before it gets a job
    # Steven's game 2026-11-22: SCVs he moved to a build spot were pulled to mine before he
    # placed the building. An SCV whose last human order parked it (move or right-click to the
    # ground, stop, hold, patrol, attack-move) is left alone this long after that order.
    human_park_s: float = Field(default=60.0, ge=0.0)
    # Steven, 2026-11-22: SCVs pulled out with tanks and other machines are on repair duty,
    # not idle. An idle SCV this close to an own mechanical army unit is left alone.
    escort_radius: float = Field(default=6.0, ge=0.0)
    # Steven (G3 game): "the scv after build the supply should go back immediately". Which
    # build orders send the builder straight back: the race's `quick_return_after`.
    # Steven, 2026-11-23 ("I see there are 27/16 workers"): a new base got no workers, the
    # main oversaturated (new workers mine where they are trained). With `balance`, mineral
    # workers above a base's ideal + balance_slack move to a base with room, at most
    # balance_per_step a step (each a short idle_worker lease, restore keep).
    balance: bool = True
    balance_slack: int = Field(default=2, ge=0)
    balance_per_step: int = Field(default=4, ge=1)
    # Steven, 2026-11-23 ("not works for 2nd, 3rd bases"): his main sat at 17-18/16 next to a
    # new natural at 3/16 (within the slack). When some base has at least this much room, a
    # base over its ideal at all sends its extra (0: only past the slack). Deviation 86.
    balance_min_room: int = Field(default=4, ge=0)
    # Steven, 2026-11-24 ("主矿矿快干了, 就把农民拖到副矿, 不用补过多的农民"; deviation 98):
    # SC2's ideal is 2 a field however little is left in it, so a base counts at most one
    # mineral worker per this many minerals left in its fields (its need: the balancing above,
    # the pre-transfer below and auto_worker's target). 0: SC2's ideal only. Measured by
    # scenario mineout (deviation 161): 250 keeps what mines the base out in about 4.6 min.
    minerals_per_worker: int = Field(default=250, ge=0)
    # Steven, 2026-11-24 ("我们就不需要造满三矿的农民, 主矿的农民可以少一点"; deviation 162):
    # a base's need as it will be this long from now. A field two workers would empty by then
    # (field_rate_s each a second, measured by scenario mineout) counts 0, and the cap above
    # is on what is left then. auto_worker trains only what the drying bases will not free;
    # the balancing still counts the need now (lookahead_moves). 0: the need now. 120 from
    # scenario mineout_moves: 2-3 fewer workers at three bases, about 2.5% fewer minerals.
    lookahead_s: float = Field(default=120.0, ge=0.0)
    field_rate_s: float = Field(default=1.79, gt=0.0)
    # also count the bases at their look-ahead need when moving workers and finding room
    # (a dying field's workers leave before it is done; measured: it strands minerals)
    lookahead_moves: bool = False
    # A townhall being built with at most this many seconds left (from its build progress): a
    # base with more mineral workers than it needs sends the extra there, each when its walk
    # (straight line / speed x pre_transfer_path) takes as long as what is left, so they arrive
    # as it finishes. They wait there if early. balance_per_step still counts. 0: off.
    pre_transfer_s: float = Field(default=30.0, ge=0.0)
    pre_transfer_path: float = Field(default=1.2, ge=1.0)
    # Deviation 363: ask the game (a pathing query, read-only, once per base and townhall being
    # built) how long each base's route there is, and time the walk by it; pre_transfer_path
    # only until it answers, or with no path. With the 1.2 on every route, zerg_build's 8
    # drones from the natural to the third came 2-3 s early and stood with no order, about
    # 18 drone-seconds a game. false: pre_transfer_path on every route, as before.
    pre_transfer_ask_path: bool = True


class AutoRepairConfig(MacroBehaviorConfig):
    damaged_below: float = Field(default=0.9, gt=0.0, le=1.0)  # repair / remind below this
    # Steven, 2026-11-22: "Pull a miner to repair" (SC2's autocast only uses idle SCVs).
    pull_miner: bool = True
    repaired_above: float = Field(default=0.99, gt=0.0, le=1.0)  # stop repairing at this
    repair_min_minerals: int = Field(default=50, ge=0)  # start a repair at this much
    # ... and stop below this (lower: a player spending down to ~50 made a lease start and end
    # every other step, and the repair it had just sent was never echoed; 2v2 simtest,
    # 2026-11-25)
    repair_stop_minerals: int = Field(default=25, ge=0)
    repair_max_s: float = Field(default=30.0, gt=0.0)  # one repair lease; re-checks after
    # How many SCVs on one target (Steven 2026-12-13, deviation 250; was repairers_per_target,
    # 1): enough to finish in about repair_target_s. One SCV repairs a whole unit in its build
    # time (scenario terran_repair: a BC in 64.4 s, built in 64.3), so ceil(missing share x
    # build time / repair_target_s), at least 1, at most repairers_max (1: one SCV as before)
    repair_target_s: float = Field(default=15.0, gt=0.0)
    repairers_max: int = Field(default=4, ge=1)
    # repair leases at once, every target together: the rest of the macro lease cap stays for
    # a depot, an SCV, gas (Terran's cap: races/terran.yaml)
    repairers_total: int = Field(default=4, ge=1)
    # a whole repair costs this share of the unit's minerals and gas (scenario terran_repair:
    # 0.24 and 0.24 measured; SC2's 25%): more than one SCV only while the bank above
    # repair_stop_minerals pays for the rest, so several never stop there together
    repair_cost_share: float = Field(default=0.25, ge=0.0)
    # Repairers: an escort SCV (not mining) within escort_radius of the target first, and it
    # stays with the army afterwards; else a miner, only for targets within home_radius of a
    # finished townhall (never pull a miner across the map), and it goes back to mining.
    escort_radius: float = Field(default=6.0, ge=0.0)
    home_radius: float = Field(default=20.0, gt=0.0)
    # Steven, 2026-11-25 (his words in config/default.yaml): repairing buildings is not urgent
    # unless it is a base; auto repair is for our machines. Machines always; of the buildings:
    # townhalls (the default), townhalls+defense (and bunkers, missile turrets), all, or none.
    repair_structures: Literal["townhalls", "townhalls+defense", "all", "none"] = "townhalls"
    # a machine with an enemy this close is in a fight (repaired first; then a townhall under
    # attack, then the rest)
    fight_radius: float = Field(default=10.0, gt=0.0)


class AutoSupplyConfig(MacroBehaviorConfig):
    early_supply_left: int = Field(default=3, ge=0)  # section 8 supply_soon: 3 early
    late_supply_left: int = Field(default=6, ge=0)  # ... 6 later
    late_from_cap: int = Field(default=31, ge=0)  # "later" from this supply_cap on, unverified
    min_minerals: int = Field(default=100, ge=0)
    # Keep ahead of the supply rate (Steven's game 2026-11-22: 5 blocks, 32 s, with one depot at
    # a time once production grew): want supply left + supply on the way >= the supply the
    # next `lead_s` will use at the rate of the last `rate_window_s`, + `margin`.
    rate_window_s: float = Field(default=30.0, gt=0.0)
    lead_s: float = Field(default=25.0, ge=0.0)  # order to supply: 21 s build + walking, unverified
    margin: int = Field(default=2, ge=0)  # free supply to keep after the opening
    max_depots: int = Field(default=3, ge=1)  # on the way at once
    depot_supply: int = Field(default=8, ge=1)  # supply one supply building gives, unverified
    base_offset: float = Field(default=7.0, gt=0.0)  # search near here, away from ramp+minerals
    placement_distance: int = Field(default=12, ge=1)
    # none placeable within placement_distance: a wider ring in the main out to this (deviation
    # 285; r3-terran-111 2026-12-14: 12 depots filled the 12, supply blocked); <= it: none
    placement_distance_max: int = Field(default=24, ge=1)
    # Steven, 2026-11-24: hold money as short as possible (deviation 97). Save up for a supply
    # building only when it can be paid within max_hold_s (0: always), at income_per_worker_s
    # minerals a second per mining worker (scenario mineout: 0.90-0.93 with 1-2 on a field,
    # 0.81 with 3). Nothing is held once the worker is
    # sent: SC2 takes the money when the build order is given (scenario money, 2026-11-24).
    max_hold_s: float = Field(default=4.0, ge=0.0)
    # P10 for every race (Steven, 2026-11-26: "我们很多逻辑不是只在同一个种族上起作用"): in the
    # opening, once supply left is this low and the supply building is wanted but not paid
    # yet, every mineral is held for it: the worker that would take them waits (0: off)
    save_supply_left: int = Field(default=2, ge=0)
    income_per_worker_s: float = Field(default=0.9, gt=0.0)
    # the rate is at least what the production buildings take while they keep producing
    # (simtest 2026-11-24, deviation 169); false: the supply seen rising only
    production_rate: bool = True
    # Steven, 2026-11-24 ("Yes, hold longer"; deviation 170): when a supply block is coming even
    # if the supply building were ordered now, save up for it with no max_hold_s limit until it
    # is ordered, at most urgent_hold_max_s; urgent_walk_s: a builder's walk to the spot
    urgent_hold: bool = True
    # the look ahead also counts what the idle production could start with the money banked
    # (round 3, 2026-11-25, deviation 172)
    idle_burst: bool = True
    urgent_hold_max_s: float = Field(default=20.0, gt=0.0)
    urgent_walk_s: float = Field(default=3.0, ge=0.0)
    # Steven, 2026-12-15 ("两个都修"; deviation 299), Terran only: a depot being built that no SCV
    # builds (its SCV died or was pulled away) for abandoned_after_s is abandoned. Safe
    # (macro.placement's checks): the nearest mining SCV is sent to finish it. Not safe: it is
    # not counted as on the way, so a new depot goes to a safe spot. false: as before (a
    # half-built depot counts as on the way, and nobody finishes it)
    finish_abandoned: bool = True
    abandoned_after_s: float = Field(default=3.0, gt=0.0)


class AutoWorkerConfig(MacroBehaviorConfig):
    """Steven, 2026-11-22: an idle townhall trains SCVs up to the target (deviation 67). The
    townhalls that train the worker and the gas buildings are the race's."""

    idle_s: float = Field(default=0.5, ge=0.0)  # a townhall idle this long
    min_minerals: int = Field(default=50, ge=0)  # a worker's cost, unverified
    per_base: int = Field(default=16, ge=0)  # the same target as coach.worker_idle
    per_gas: int = Field(default=3, ge=0)
    max_workers: int = Field(default=70, ge=0)
    # Every race (deviation 188; Zerg's Z37 and Z39 first, value 2026-11-26). A townhall being
    # built counts in the target, 2 a mineral field it will have, once it is done within
    # idle_worker.lookahead_s (the build time from the game data). false: finished ones only
    count_building: bool = True
    # Deviation 212 (Steven's 3rax game, 2026-12-06: no SCV from 0:55 to 1:10 while the
    # refinery was built): a gas building being built counts the same way, what auto_gas will
    # put on it once done. false: finished ones only
    count_gas_building: bool = True
    # The build's next step: workers freely up to its supply, then its minerals are yours for
    # this long after it is due (a worker only from the minerals above them). 0: never
    build_yield_s: float = Field(default=20.0, ge=0.0)
    # ...and once its minerals are there, you have this long to start it (the simulated player
    # reacts in 0.8-4 s); then the workers go on (Zerg, value 2026-11-26: without it the drones
    # waited 75 s a game, mostly for steps the player was not at yet)
    build_react_s: float = Field(default=6.0, ge=0.0)
    # Z46 (Zerg's 12 pool, 2026-12-04; every race, deviation 203): a structure the build wants
    # at the supply the game starts with keeps its minerals from the first frame, from the
    # workers and from the supply building, with no build_yield_s (at 12 workers its money
    # takes longer than that), during this much game time; build_react_s still applies. 0: off
    opening_hold_s: float = Field(default=40.0, ge=0.0)


class AutoGasConfig(MacroBehaviorConfig):
    """Steven, 2026-11-23 ("the miner/worker auto build/assign seems not works for gas"): each
    finished gas building at a finished base gets `workers_per_gas` workers, taken from the
    minerals of the same base (copilot/macro/auto_gas.py). The gas buildings and the worker are
    the race's."""

    workers_per_gas: int = Field(default=3, ge=0, le=3)  # a build that wants 2 sets 2
    # You took a worker off a gas building (any order to it but that gas): it is left at what
    # you left it this long; your own order to put a worker on it ends the wait.
    human_hold_s: float = Field(default=60.0, ge=0.0)
    per_step: int = Field(default=3, ge=1)  # workers sent (or taken back) per step, in total
    # More workers than the game's ideal (3) on one gas: the extra go back to minerals
    # (Steven's game 2026-11-23 had a 6/3 assimilator for 10 minutes).
    fix_overfill: bool = True
    # A gas building just finished waits this long, so the SCV that built a refinery (it mines
    # it by itself) is counted (expand scenario 2026-11-23: 4 on one refinery without it).
    finished_grace_s: float = Field(default=1.0, ge=0.0)
    # Steven, 2026-11-24 ("根据现在剩余气的情况, 你来决定安排多少个农民. 哪怕我把他拖走了, 但是
    # 你发现气不够了, 你就把他拖进去", then "如果发现气矿总是不够用的, 就多拖; 如果发现气满了
    # 用不了了, 就少拖"; deviation 163): watched over watch_s. Something waited on gas (the
    # build's due step, a gas unit of the army mix, affordable in minerals) at least
    # waiting_share of that time: one more on gas (a gas building you took workers off: back
    # at once, short_hold_s after your order). The bank stayed at bank_high or more unspent,
    # nothing waited, minerals below minerals_short: one less, unless the build's next
    # window_s wants more than the bank minus margin (a hint). One change every min_change_s.
    # Nothing to watch (no build step or army unit that costs gas): workers_per_gas, one less
    # while it piles up, one more below bank_low. plan false: workers_per_gas always.
    plan: bool = True
    watch_s: float = Field(default=30.0, gt=0.0)
    waiting_share: float = Field(default=0.3, gt=0.0, le=1.0)
    bank_high: int = Field(default=200, ge=0)
    bank_low: int = Field(default=150, ge=0)
    minerals_short: int = Field(default=400, ge=0)
    min_change_s: float = Field(default=15.0, ge=0.0)
    # one more while gas is short this often (not within min_change_s of one less): deviation 171
    min_change_up_s: float = Field(default=5.0, ge=0.0)
    short_hold_s: float = Field(default=5.0, ge=0.0)
    window_s: float = Field(default=75.0, gt=0.0)  # the build hint
    margin: int = Field(default=50, ge=0)
    # the build's steps by supply: supply grows at the rate of the last minute, at least this
    min_supply_rate: float = Field(default=0.1, ge=0.0)
    # The spending (value runs 2026-11-25: on, the copilot waited on gas longer than the
    # player alone; deviation 176): gas spent a second, measured from the game's income less
    # what the bank grew, over spend_window_s (and its last 30 s, for a burst). One less only
    # if the bank still lasts keep_s at that pace with one fewer; one more as soon as it would
    # not last window_s with what is on gas now, or something waited waiting_share of the
    # last short_watch_s. After one more, none less for up_hold_s.
    spend_window_s: float = Field(default=90.0, gt=0.0)
    keep_s: float = Field(default=180.0, ge=0.0)
    short_watch_s: float = Field(default=10.0, gt=0.0)
    up_hold_s: float = Field(default=60.0, ge=0.0)


class AutoCancelConfig(MacroBehaviorConfig):
    """Steven, 2026-11-25 ("我在想, 我们有没有一种可以帮助取消的? 比如说马上被打爆了, Copilot
    可以做吗"; deviation 150): a building under construction or a cocoon that would be destroyed
    within `death_s` (at the damage of the last `window_s`) before it is done is cancelled, when
    the cancel keeps at least `min_value` minerals + gas (scenario cancel_refunds: 75% of a
    building and a Zerg drone; a cocoon's unit). Research, queued units and building morphs are
    refunded by the game when the building dies: never cancelled (copilot/macro/auto_cancel.py).
    A target you commanded within `human_hold_s` is left to you. `cocoons: false`: buildings
    only."""

    death_s: float = Field(default=1.5, gt=0.0)
    # a cocoon earlier: its unit comes out with what the cocoon has left and the cancel takes a
    # step or two (lean 2026-11-26: cancelled at "0.0 s", the roach came out nearly dead). Too
    # early costs 24% of the morph (76% back); too late, the unit (a roach: 100)
    cocoon_death_s: float = Field(default=3.0, gt=0.0)
    window_s: float = Field(default=1.5, gt=0.0)
    min_value: int = Field(default=50, ge=0)
    human_hold_s: float = Field(default=5.0, ge=0.0)
    cocoons: bool = True


DeployPlace = Literal["ahead", "behind", "with_army", "here"]


class DeployUnitConfig(_Strict):
    """One row of `macro.auto_deploy.units` (copilot/micro/behaviors/auto_deploy.py): a unit
    that fights deployed. The key is its mobile UnitTypeId name. Rule 3: every name is checked
    against the installed burnysc2; the numbers the game data does not give are unverified."""

    deployed: UnitName  # the deployed form (SIEGETANKSIEGED)
    deploy: AbilityName  # mobile -> deployed (SIEGEMODE_SIEGEMODE)
    undeploy: AbilityName  # deployed -> mobile (UNSIEGE_UNSIEGE)
    # where it deploys after your order to a group: ahead of the army's front, behind its rear,
    # with the army (where it stands, only spread out), or here (where it stops)
    place: DeployPlace = "here"
    offset: float = Field(default=0.0, ge=0.0)  # ahead / behind by this much
    spacing: float = Field(default=0.0, ge=0.0)  # sideways between units of this kind
    reach: float = Field(default=0.0, ge=0.0)  # the deployed weapon's range (unverified)
    engage_margin: float = Field(default=2.0, ge=0.0)  # on the way: an enemy within reach + this
    too_close: float = Field(default=0.0, ge=0.0)  # an enemy closer than this: stay mobile
    air: bool = False  # air enemies count (a widow mine shoots air; a tank does not)
    on_move: bool = False  # deploy on the way under a plain move too (not only an attack)
    # the deploy ability takes a point (a spine crawler's root, a liberator's zone): the place,
    # else it is used where the unit stands
    at_spot: bool = False
    # at_spot: how far from the unit the point may be (a liberator's zone, unverified): its
    # place is at most this + max_adjust away (it moves max_adjust at most)
    cast_range: float = Field(default=0.0, ge=0.0)
    # enemy air within this: it stays mobile (a liberator's ground mode cannot shoot air); 0 off
    keep_for_air: float = Field(default=0.0, ge=0.0)
    # False: the copilot never deploys or undeploys this kind; it is all yours (Steven,
    # 2026-12-14, the liberator: "很多时候架的都不是个位置"; deviation 297)
    auto: bool = True
    # other AbilityId names that are your deploy or undeploy of it too (the liberator's morphs)
    also: list[AbilityName] = []
    # it gets away first (the observer, the overseer): no deploy while an enemy has it in range
    # or it was just hit (support_safety's danger, AutoDeploy.unsafe; 2026-11-26)
    wait_safe: bool = False
    # on the way, an enemy within reach + engage_margin deploys it there; False: it deploys only
    # where it stops (a crawler roots where you take it, Steven 2026-11-26)
    engage: bool = True
    # the deploy point must have creep under its whole footprint (a spine or spore crawler's
    # root; at_spot): the nearest free one within max_adjust of where it stopped. None there:
    # it stays mobile and says so once (no_creep), and roots once creep comes
    on_creep: bool = False
    footprint: int = Field(default=2, ge=1)  # on_creep: the building's side in cells (2 x 2)

    @model_validator(mode="after")
    def _creep_needs_a_point(self) -> DeployUnitConfig:
        if self.on_creep and not self.at_spot:
            raise ValueError("on_creep needs at_spot (the root takes its point)")
        return self


class AutoDeployConfig(MacroBehaviorConfig):
    """Steven, 2026-11-26 (deviation 185): units that fight deployed (sieged, burrowed) deploy
    when they stop, undeploy for your order to go somewhere and deploy again where they get to,
    each kind at its own place. copilot/micro/behaviors/auto_deploy.py has the rules."""

    units: dict[UnitName, DeployUnitConfig] = {}  # mobile form -> its row
    settle_s: float = Field(default=2.0, ge=0.0)  # stopped, no order this long: deploy
    arrive_s: float = Field(default=1.0, ge=0.0)  # ... after your order to a group: this long
    far: float = Field(default=3.0, ge=0.0)  # your order's target farther: undeploy and go
    order_wait_s: float = Field(default=6.0, gt=0.0)  # your order is carried out within this
    respect_s: float = Field(default=10.0, ge=0.0)  # you deployed / undeployed it: left alone
    resume_quiet_s: float = Field(default=5.0, gt=0.0)  # deployed on the way: quiet, go on
    quiet_margin: float = Field(default=2.0, ge=0.0)  # quiet: no enemy within reach + this
    max_adjust: float = Field(default=6.0, ge=0.0)  # its place at most this far from its stop
    spot_tolerance: float = Field(default=1.0, ge=0.0)  # this close to its place: deploy there
    enemy_radius: float = Field(default=15.0, ge=0.0)  # enemies this close set the direction
    march_s: float = Field(default=60.0, gt=0.0)  # your order to a group places them this long
    pending_s: float = Field(default=1.0, ge=0.0)  # no second command before the first shows

    @field_validator("units")
    @classmethod
    def _units(cls, v: dict[str, DeployUnitConfig]) -> dict[str, DeployUnitConfig]:
        forms = [row.deployed for row in v.values()] + list(v)
        if len(set(forms)) != len(forms):
            raise ValueError(f"auto_deploy.units: a unit type is in two rows: {sorted(forms)}")
        return v


class AutoStepConfig(MacroBehaviorConfig):
    """auto_step (Steven, 2026-11-27: "如果我听不到, 可不可以让他自己给我造一个?", "加, 可开关";
    copilot/macro/auto_step.py): on auto, the build's current step is made for you once it has
    been due wait_s, until late_s (past that its moment is gone), with its money, supply and
    buildings there; at most max_tries orders a step. Default off (config/default.yaml).
    placement_distance: how far from the search point a building's spot may be (cells)."""

    wait_s: float = Field(default=30.0, ge=0.0)
    late_s: float = Field(default=90.0, ge=0.0)
    max_tries: int = Field(default=2, ge=1)
    placement_distance: float = Field(default=14.0, gt=0.0)
    # Steven, 2026-12-15, asked whether a half-built barracks whose SCV died should be finished:
    # "Only the copilot's" (deviation 303), Terran only: a building auto_step placed itself that
    # no SCV builds for abandoned_after_s is abandoned. Safe (macro.placement's checks, as for
    # auto_supply's depots): the nearest mining SCV is sent to finish it. Not safe: left, no
    # other one placed, finished once safe. A building you placed is never touched. false: as
    # before (it sits half-built)
    finish_abandoned: bool = True
    abandoned_after_s: float = Field(default=3.0, gt=0.0)


class PlacementConfig(_Strict):
    """Where the copilot puts a building (Steven, 2026-12-14: "如果我们的建筑能被敌人轻易打到,
    我们的农民却一直孜孜不倦地在同一个位置修房子", then "三个都改"; deviation 295): every
    automated spot (auto_supply, auto_step's buildings and townhall, Protoss's pylons:
    copilot/macro/placement.py, copilot/macro/danger.py) keeps out of danger. Not within
    `avoid_radius` of where a building of ours was lost (destroyed, or cancelled while dying)
    in the last `avoid_lost_s` (0: that rule off); not within reach of a visible enemy that hits
    ground (its range from the game data, a ravager's bile, plus both radii and
    `threat_margin`). No safe spot: the wider ring (auto_supply), else wait and ask again; never
    an unsafe one. `safe: false`: the placement as before (the scenario's off)."""

    safe: bool = True
    avoid_lost_s: float = Field(default=60.0, ge=0.0)
    avoid_radius: float = Field(default=6.0, ge=0.0)
    threat_margin: float = Field(default=2.0, ge=0.0)


class MacroConfig(_Strict):
    """Every section is config/default.yaml's (none has a Python default: one source)."""

    idle_worker: IdleWorkerConfig
    auto_repair: AutoRepairConfig
    auto_supply: AutoSupplyConfig
    auto_worker: AutoWorkerConfig
    auto_gas: AutoGasConfig
    auto_cancel: AutoCancelConfig
    # every race (copilot/micro/behaviors/auto_deploy.py, deviation 185); its table of units
    # is config/default.yaml's
    auto_deploy: AutoDeployConfig
    # every race, off by default (Steven, 2026-11-27): copilot/macro/auto_step.py
    auto_step: AutoStepConfig
    # no behavior: where the macro behaviors' buildings go (deviation 295)
    placement: PlacementConfig

    def by_id(self) -> dict[str, MacroBehaviorConfig]:
        """The macro behaviors' sections (not `placement`, which is none)."""
        fields = type(self).model_fields
        sections = {name: getattr(self, name) for name in fields}
        return {k: v for k, v in sections.items() if isinstance(v, MacroBehaviorConfig)}


class AutoJoinConfig(BehaviorConfig):
    """Steven, 2026-11-22: idle army units near a fight should join it (deviation 51)."""

    fight_range: float = Field(default=8.0, gt=0.0)  # an enemy this close to us is a fight
    join_radius: float = Field(default=12.0, gt=0.0)  # idle units this close to it join
    min_health: float = Field(default=0.35, ge=0.0, le=1.0)  # hurt units stay out
    # units you moved away from a fight (a retreat; group orders too) stay out of it this long
    # (deviation 109)
    moved_hold_s: float = Field(default=15.0, ge=0.0)
    # Weigh the fight first (Steven 2026-11-25: "if there are too many enemies, then avoid
    # battle, but if this is an even or winning trend then can join battle soon"). Ours: own
    # and allied army within weigh_radius of the fight, and the idle units that would join;
    # theirs: enemy army and defenses within it; each unit's minerals + gas x its health.
    weigh_radius: float = Field(default=10.0, gt=0.0)
    join_at: float = Field(default=0.9, gt=0.0)  # ours / theirs at least: even or winning
    hold_below: float = Field(default=0.7, gt=0.0)  # below: losing, nobody joins
    hysteresis: float = Field(default=0.1, ge=0.0)  # a fight's odds keep until this past
    even_join_radius: float = Field(default=16.0, gt=0.0)  # even or winning: from farther
    # even or winning: rule 4's quiet time after your order to a unit, instead of
    # min_human_quiet_ms (it joins sooner)
    even_quiet_ms: int = Field(default=2000, ge=0)
    forget_s: float = Field(default=5.0, gt=0.0)  # a fight not seen this long: its odds go
    unknown_value: float = Field(default=50.0, ge=0.0)  # a type the game data has no cost for
    # a unit that costs nothing (broodling, locust, auto-turret, MULE) counts this much
    free_value: float = Field(default=10.0, ge=0.0)
    notice_cooldown_s: float = Field(default=20.0, ge=0.0)  # "too many enemies" at most this often
    # an oracle's beam needs switching on: an idle one sent in would not shoot (deviation 242)
    skip_types: list[UnitName] = ["SIEGETANKSIEGED", "WIDOWMINEBURROWED", "LIBERATORAG", "ORACLE"]
    # Steven 2026-12-10 (deviation 242): idle flying army units with a weapon join too, a fight
    # they can shoot into (air to ground or to air; the enemies that shoot only air count as a
    # fight near our flyers), never one with anti-air that out-ranges them (units, turrets,
    # spores, cannons) unless it weighs even or winning; in the weighing a unit that shoots
    # only air (a viking, a corruptor) or one with no weapon in the data (a void ray, a
    # carrier: threats.weapon_ranges) counts when it can shoot one of the other side there
    air: bool = True
    # Every race (Steven 2026-11-25: "this can be a common practice for all races"): units with
    # no ground weapon in the game data that still count in a fight (healers, casters, mines);
    # units that never count (an interceptor: its carrier's cost has it)
    support_types: list[UnitName] = [
        "MEDIVAC",
        "RAVEN",
        "WIDOWMINEBURROWED",
        "HIGHTEMPLAR",
        "DISRUPTOR",
        "ORACLE",
        "INFESTOR",
        "VIPER",
        "SWARMHOSTMP",
        "BANELINGBURROWED",
    ]
    uncounted_types: list[UnitName] = ["INTERCEPTOR"]
    # Steven 2026-12-08 ("我的虫族女王离得很近都不主动参加战斗"; deviations 220-223): a fight at
    # home (a fighting enemy within home_radius of a finished town hall of ours) is defended
    # even when it weighs losing (no "too many enemies"); Zerg's auto_creep gives way to it
    home_radius: float = Field(default=16.0, gt=0.0)
    # units outside the army that join a fight at home only: they and the enemy they go for
    # within home_types_radius of the same finished town hall; they count in the weighing
    # wherever they are. Steven 2026-12-08/09 ("她和敌人都在菌毯上"; deviation 231): with
    # home_types_creep both stand on creep (the game's grid), so the radius only keeps them
    # near our bases: a hatchery's creep and a ring of tumors around it (a creep highway to
    # the front is no home); without it the radius alone (12 was: about a hatchery's creep)
    home_types: list[UnitName] = ["QUEEN"]
    home_types_radius: float = Field(default=20.0, gt=0.0)
    home_types_creep: bool = True
    # once there is nothing left for them to join, they walk back to where they stood (an
    # inject queen back in reach of her hatchery; on creep: the creep there gone, to beside
    # the town hall nearest it)
    home_types_return: bool = True
    # Steven, 2026-12-08 ("落单就别去"; deviation 224): false: one does not go alone into a
    # fight at home that weighs losing (nobody else of ours in it or joining, no defense)
    home_types_alone: bool = False
    # our finished defenses count on our side when they can shoot the fight's enemies (a spine
    # crawler the ground ones, a spore the air ones; a bunker when loaded)
    count_defenses: bool = True

    @model_validator(mode="after")
    def _odds(self) -> AutoJoinConfig:
        if self.hold_below > self.join_at:
            raise ValueError("auto_join: hold_below must be at most join_at")
        return self


class KiteConfig(BehaviorConfig):
    """Steven, 2026-11-23: ranged units fire, step back while the weapon cools down, and follow
    up when the enemy backs off (copilot/micro/behaviors/kite.py, deviation 93)."""

    min_range: float = Field(default=4.0, ge=0.0)  # own ground range at least this (game data)
    engage_radius: float = Field(default=10.0, gt=0.0)  # enemies this close are the fight
    # start once the nearest enemy is within our range + this: before auto_join (fight_range
    # 8) a-moves the unit, whose one-step lease would hold it for lease.cooldown_s (kite
    # scenario 2026-11-24: rule 3 refused kite 151 times)
    start_extra: float = Field(default=3.0, ge=0.0)
    range_margin: float = Field(default=0.5, ge=0.0)  # our range beats theirs by at least this
    # their speed at most ours + this: a zergling and a stalker are both 4.13, and a seen speed
    # is a little off (positions every 2 loops; kite scenario 2026-11-24: 1 of 4 stalkers kited)
    speed_margin: float = Field(default=0.3, ge=0.0)
    ready_loops: float = Field(default=3.0, ge=0.0)  # weapon cooldown at most this: attack
    keep_distance: float = Field(default=0.5, ge=0.0)  # step back once closer than range - this
    back_step: float = Field(default=2.5, gt=0.0)  # how far one step back aims
    toward_army: float = Field(default=0.6, ge=0.0)  # weight of "toward own army" stepping back
    leash: float = Field(default=10.0, gt=0.0)  # chase at most this far from the fight's start
    defense_margin: float = Field(default=1.0, ge=0.0)  # stay out of static defense range + this
    bunker_range: float = Field(
        default=6.0, ge=0.0
    )  # a bunker's marines, 待核实 (no weapon in data)
    force_ratio: float = Field(default=1.3, gt=0.0)  # no chase into more enemy health than ours x
    force_radius: float = Field(default=8.0, gt=0.0)
    speed_memory_s: float = Field(default=10.0, gt=0.0)  # how long a seen enemy speed counts
    # rule 5's army share (lease.max_fraction): kiting keeps your attack going, so by default its
    # leases do not count there (four stalkers could not kite together otherwise); they still
    # count against lease.max_concurrent
    army_share: bool = False
    # an enemy the game refused as a target (CantTargetInvulnerableUnits...) is not attacked
    # again this long (Zerg 2v2 value run 2026-11-25; UnitView.invulnerable catches the
    # known buffs first)
    refused_target_s: float = Field(default=10.0, ge=0.0)
    # Steven 2026-12-10 (deviation 240): flying units kite too, by the same rule with their
    # numbers (our range against the enemy, its range against air)
    air: bool = True
    # flyers that fire on a MOVE (scenario air_moving 2026-12-10: a battlecruiser and a phoenix
    # hit their target on the move; a viking, mutalisk, banshee, void ray, corruptor,
    # liberator, tempest, carrier, oracle and brood lord did not): pressed, they keep backing
    # off and their weapon fires on its own; the others stop to fire, as ground units do
    air_fire_moving: list[UnitName] = ["BATTLECRUISER", "PHOENIX"]
    # flyers kite leaves alone: a sieged liberator cannot move, an oracle's beam needs
    # switching on, a brood lord's weapon cooldown is not in the observation (air_moving: 0
    # while it fires). A void ray and a carrier have no weapon in the data (no cooldown): out
    air_skip: list[UnitName] = ["LIBERATORAG", "ORACLE", "BROODLORD"]
    # a flyer's step back enters no enemy anti-air's range + this it is not in now (edge)
    air_margin: float = Field(default=1.0, ge=0.0)
    # Carriers (Steven, 2026-12-14: "我觉得航母才是最适合做放风筝的呀，打完就跑一下，防止母舰被  # noqa: RUF003
    # 打", then "按这个做"; deviation 301). A carrier has no weapon in the data, so no cooldown
    # for the rule above; its interceptors fight on while it stays within carrier_leash of their
    # target. With interceptors out (ours within carrier_leash of it), an enemy it can shoot
    # within carrier_leash, and an enemy anti-air within that one's air range + carrier_margin
    # (edge to edge), none of them faster than it (speed_margin; Steven, 2026-12-15: "只躲比它
    # 慢的防空": hydralisks outran it, scenario carrier_kite): a step back (back_step), never
    # farther than carrier_leash - carrier_leash_margin from the nearest enemy it can shoot.
    # Done when no anti-air is within air range + carrier_margin + carrier_release, a faster
    # one is, its interceptors are back or no enemy is left within the leash (then your order
    # again: restore prior)
    carrier: bool = True
    carrier_types: list[UnitName] = ["CARRIER"]
    # center to center; scenario carrier_kite: the interceptors still hit at 14.85 and 15.49
    carrier_leash: float = Field(default=14.0, gt=0.0)
    carrier_margin: float = Field(default=1.0, ge=0.0)
    carrier_leash_margin: float = Field(default=1.0, ge=0.0)
    carrier_release: float = Field(default=2.0, ge=0.0)
    # launch first: interceptors out and an enemy within its range this long before a step back
    # (scenario carrier_kite: one launched every 6 loops, eight in 1.9 s; a MOVE stops it)
    carrier_launch_s: float = Field(default=2.0, ge=0.0)


class AirFocusConfig(BehaviorConfig):
    """Steven, 2026-12-15 ("我觉得如果我们都是空军的话，那我们应该优先打那些能防空的单位啊",
    then "新行为：全空军时自动点防空"): an army all in the air shoots the enemy's anti-air first
    (copilot/micro/behaviors/air_focus.py, deviation 306)."""  # noqa: RUF002 (his words)

    army_radius: float = Field(default=12.0, gt=0.0)  # every army unit of ours this close flies
    range_slack: float = Field(default=0.5, ge=0.0)  # an anti-air within our range + this
    # while it has the unit: an anti-air within our range + this keeps the lease and is the
    # next target when the one it shot dies (it flies the last bit itself; deviation 341)
    keep_slack: float = Field(default=3.0, ge=0.0)
    skip_types: list[UnitName] = Field(default_factory=lambda: ["LIBERATORAG"])
    # rule 5's army share: every flyer of the fight may switch at once (as kite's army_share)
    army_share: bool = False
    refused_target_s: float = Field(default=10.0, ge=0.0)  # as kite's
    kite_too: bool = True  # a flyer kite takes shoots anti-air first too (Kite.target_in_range)


class ArmedFirstConfig(BehaviorConfig):
    """Steven, 2026-12-15 ("我觉得有时候好像我们的航母优先攻击那些没有杀伤力的建筑。比如说他们的
    炮台，应该更优先攻击吧", "照这个改", then "这种打击顺序有可能不光是航母，可能稍微
    common 一点"): a unit of ours on a harmless enemy switches to an armed one in range
    (copilot/micro/behaviors/armed_first.py, deviation 312)."""  # noqa: RUF002 (his words)

    range_slack: float = Field(default=0.5, ge=0.0)  # an armed enemy within our range + this
    # while it has the unit: an armed enemy within our range + this keeps it (deviation 342)
    keep_slack: float = Field(default=3.0, ge=0.0)
    # no target while an armed enemy is in range this long: as on a harmless one (SC2 picks one
    # in range within a few loops on its own)
    no_target_s: float = Field(default=0.5, ge=0.0)
    skip_types: list[UnitName] = Field(default_factory=lambda: ["LIBERATORAG"])
    # enemies with no weapon in the game data that are armed all the same (casters, mines)
    armed_types: list[UnitName] = Field(default_factory=list)
    # in rule 5's caps (max_concurrent, the army share); false: in neither, as effect_dodge's
    capped: bool = False
    refused_target_s: float = Field(default=10.0, ge=0.0)  # as kite's
    kite_too: bool = True  # kite's shot: an armed enemy before a harmless one (target_in_range)


class UnseenFireConfig(BehaviorConfig):
    """Steven, 2026-11-25: "Yes, add it" to "Pull units back when unseen high ground shoots
    them?" (copilot/micro/behaviors/unseen_fire.py, deviation 106). Distances edge to edge."""

    min_damage: float = Field(default=3.0, gt=0.0)  # life + shields lost in a step: a hit
    explain_extra: float = Field(default=2.0, ge=0.0)  # a seen enemy within its range + this
    explain_gone_radius: float = Field(default=7.0, ge=0.0)  # seen last step, gone now, this close
    # an enemy seen in vision explains hits within its range this long after it was last seen
    # (a shot in flight from one that just died; kite scenario 2026-11-25, stalkers vs stalkers)
    memory_s: float = Field(default=1.5, ge=0.0)
    effect_radius: float = Field(default=3.0, ge=0.0)  # an effect this close: effect_dodge's job
    quiet_s: float = Field(default=1.0, gt=0.0)  # the fire stopped: no unexplained hit this long
    source_extra: float = Field(default=2.0, ge=0.0)  # an unseen enemy within its range + this
    scan_radius: float = Field(default=8.0, gt=0.0)  # no such enemy: high ground this close
    high_ground: float = Field(default=1.0, gt=0.0)  # at least this much higher (terrain z)
    guess_range: float = Field(default=7.0, gt=0.0)  # how far a guessed high-ground source shoots
    clear_margin: float = Field(default=2.0, ge=0.0)  # pull back to its range + this
    min_step: float = Field(default=3.0, gt=0.0)  # the shortest pull
    back_step: float = Field(default=4.0, gt=0.0)  # no idea where from: this far toward the army
    leash: float = Field(default=8.0, gt=0.0)  # never further than this from where it started
    group_radius: float = Field(default=6.0, ge=0.0)  # own units this close to a hurt one, in
    # the source's reach, come along (0: only the hurt ones)
    notice_cooldown_s: float = Field(default=20.0, ge=0.0)  # the coach's line, at most this often
    # rule 5's army share: a group under fire comes back together (as kite's army_share)
    army_share: bool = False
    # units in a form that does not move (pulling them is refused); auto_deploy's observer,
    # overseer and prism forms too (2026-11-26, copilot/unit_forms.py)
    skip_types: list[UnitName] = [
        "SIEGETANKSIEGED",
        "WIDOWMINEBURROWED",
        "LIBERATORAG",
        "LURKERMPBURROWED",
        "OBSERVERSIEGEMODE",
        "OVERSEERSIEGEMODE",
        "WARPPRISMPHASING",
    ]


# Support units that cannot fight (march keeps them behind, support_safety takes them out of
# fire; 2026-11-26). UnitTypeId names (rule 3).
SUPPORT_TYPES = [
    "MEDIVAC",
    "WARPPRISM",
    "WARPPRISMPHASING",
    "OBSERVER",
    "OBSERVERSIEGEMODE",
    "OVERSEER",
    "OVERSEERSIEGEMODE",
    "RAVEN",
    "OVERLORDTRANSPORT",
]


class MarchConfig(BehaviorConfig):
    """Steven, 2026-11-26: an army attack-moved far keeps together (copilot/micro/behaviors/
    march.py). Distances along the march, speeds the game data's."""

    min_units: int = Field(default=6, ge=2)  # an attack-move to fewer: left alone
    min_distance: float = Field(default=20.0, gt=0.0)  # the point this far from their center
    fast_ratio: float = Field(default=1.15, ge=1.0)  # this much faster than the core: fast
    lead: float = Field(default=3.0, ge=0.0)  # a fighter ahead of the core's front at most
    support_behind: float = Field(default=2.0, ge=0.0)  # a support unit behind the front
    slack: float = Field(default=1.0, ge=0.0)  # past its line by this: leased
    repath: float = Field(default=2.5, gt=0.0)  # its place moved this far: a new move
    engage_radius: float = Field(default=12.0, gt=0.0)  # an enemy this close: the march ends
    arrive_radius: float = Field(default=6.0, ge=0.0)  # the front this close to the point: ends
    support_types: list[UnitName] = SUPPORT_TYPES
    # deployed: not of the march while so (any burrowed unit too); deploy's (2026-11-26)
    deployed_types: list[UnitName] = [
        "SIEGETANKSIEGED",
        "WIDOWMINEBURROWED",
        "LIBERATORAG",
        "LURKERMPBURROWED",
        "WARPPRISMPHASING",
        "OBSERVERSIEGEMODE",
        "OVERSEERSIEGEMODE",
    ]
    # Steven, 2026-12-04 ("让 Copilot 每次自动把那些重甲的放在前面"): the front line walks in
    # front; the other ground fighters keep front_gap behind its farthest unit
    front_first: bool = True
    front_gap: float = Field(default=2.0, ge=0.0)
    front_types: list[UnitName] = [
        "MARAUDER",
        "HELLIONTANK",
        "THOR",
        "THORAP",
        "ZEALOT",
        "IMMORTAL",
        "ARCHON",
        "ROACH",
        "ULTRALISK",
    ]
    # Steven, 2026-12-17 ("如果有血少的单位和血多的单位在A过去的时候，永远倾向于把血少的放后面"):  # noqa: RUF003
    # a hurt fighter keeps hurt_behind behind the healthy fighters' front (deviation 356).
    # Hurt: life + shields below hurt_ratio of the most it can have; healthy again at
    # healed_ratio (a unit at the edge does not flip back and forth)
    hurt_back: bool = True
    hurt_ratio: float = Field(default=0.5, gt=0.0, lt=1.0)
    healed_ratio: float = Field(default=0.6, gt=0.0, le=1.0)
    hurt_behind: float = Field(default=3.0, ge=0.0)

    @model_validator(mode="after")
    def _front_can_get_ahead(self) -> MarchConfig:
        # the others wait until the front line is front_gap past them; it may lead them by
        # `lead` at most: a bigger gap would hold both for the whole march
        if self.front_gap > self.lead:
            raise ValueError(f"front_gap ({self.front_gap}) must not be more than lead")
        if self.healed_ratio < self.hurt_ratio:
            raise ValueError(f"healed_ratio ({self.healed_ratio}) must not be less than hurt_ratio")
        return self


class SupportSafetyConfig(BehaviorConfig):
    """Steven, 2026-11-26: a support unit that cannot fight gets out of fire (copilot/micro/
    behaviors/support_safety.py). Distances edge to edge, ranges the game data's."""

    reach_margin: float = Field(default=1.0, ge=0.0)  # an enemy's range + this: in its reach
    margin: float = Field(default=2.0, ge=0.0)  # out of every range + this: safe
    behind: float = Field(default=4.0, gt=0.0)  # behind the army's center this far (and on)
    hit_window_s: float = Field(default=1.0, gt=0.0)  # hit this recently: under fire
    job_hp: float = Field(default=0.5, ge=0.0, le=1.0)  # a job is left below this health
    many: int = Field(default=4, ge=1)  # ... or with this many enemies that can shoot it
    phase_radius: float = Field(default=6.0, gt=0.0)  # a phasing prism's warp-ins this close
    fight_radius: float = Field(default=10.0, gt=0.0)  # a detector's fight: enemies this close
    detect_radius: float = Field(default=11.0, gt=0.0)  # hidden enemies this close to a detector
    support_types: list[UnitName] = SUPPORT_TYPES
    # cloaked or burrowed enemies a detector is there for (UnitTypeId names)
    hidden_types: list[UnitName] = [
        "BANSHEE",
        "GHOST",
        "WIDOWMINEBURROWED",
        "DARKTEMPLAR",
        "OBSERVER",
        "MOTHERSHIP",
        "LURKERMPBURROWED",
        "ROACHBURROWED",
        "INFESTORBURROWED",
        "SWARMHOSTBURROWEDMP",
    ]


# What a scout does once its route is done (scout_run.after; Steven, 2026-12-07: "make this
# configurable in option page"): home (workers back to mining, others back to the army), watch
# (stand outside their natural and say what leaves), loop (go round again)
ScoutAfter = Literal["home", "watch", "loop"]
SCOUT_AFTER: tuple[str, ...] = ("home", "watch", "loop")


class ScoutRunConfig(BehaviorConfig):
    """Steven, 2026-12-06/07 ("设置某一个键，就能让这个兵去探路"): the scout key (hotkeys.scout)
    sends the units selected to look at the enemy (copilot/micro/behaviors/scout_run.py).
    Distances center to center."""  # noqa: RUF002 (his words, full-width)

    after: ScoutAfter = "home"  # once the route is done: home | watch | loop
    max_units: int = Field(default=4, ge=1)  # at most this many of the selection go (the fastest)
    seen_radius: float = Field(default=5.0, gt=0.0)  # a target this close: seen, the next one
    look_radius: float = Field(default=11.0, gt=0.0)  # enemies this close to a scout: its sighting
    hp_share: float = Field(default=0.5, ge=0.0, le=1.0)  # life + shields below this share: home
    avoid_radius: float = Field(
        default=10.0, gt=0.0
    )  # shot: its targets this close to the shooter go
    flee_s: float = Field(
        default=1.5, ge=0.0
    )  # shot: first this long straight away from the shooter
    tour_radius: float = Field(default=9.0, gt=0.0)  # round their main this far from its town hall
    bases: int = Field(default=2, ge=0)  # after their main: this many of their likely next bases
    watch_distance: float = Field(default=12.0, gt=0.0)  # watch: this far out of their natural
    stuck_s: float = Field(default=6.0, gt=0.0)  # standing still this long short of a target: next
    settle_s: float = Field(
        default=1.0, ge=0.0
    )  # a sighting is said once nothing new came this long
    report_gap_s: float = Field(default=4.0, ge=0.0)  # report lines at most this often
    home_radius: float = Field(default=6.0, gt=0.0)  # home (not a worker): this close to the army


class BehaviorsConfig(_Strict):
    """Every section is config/default.yaml's (none has a Python default: one source)."""

    effect_dodge: EffectDodgeConfig
    baneling_split: BanelingSplitConfig
    low_hp_retreat: LowHpRetreatConfig
    blink_back: BlinkBackConfig
    auto_join: AutoJoinConfig
    kite: KiteConfig
    air_focus: AirFocusConfig
    armed_first: ArmedFirstConfig
    unseen_fire: UnseenFireConfig
    march: MarchConfig
    support_safety: SupportSafetyConfig
    scout_run: ScoutRunConfig

    def by_id(self) -> dict[str, BehaviorConfig]:
        return {name: getattr(self, name) for name in type(self).model_fields}


class ThreatsConfig(_Strict):
    # Effect name -> radius used when the observation reports none (radius 0). Observed radius
    # wins otherwise: game data first (rule 3).
    effects: dict[EffectName, float] = {}
    # Of those, the ones that hit flying units too: a flyer dodges only these (deviation 296; a
    # name not in `effects` is no danger at all). No game data says what an effect hits: bile
    # and storm measured (scenario air_dodge), the nuke 待核实 (the known game rules)
    air_effects: list[EffectName] = []
    banelings: list[UnitName] = ["BANELING"]
    # Units the game data gives no weapon (burnysc2: range 0, weapon_cooldown -1), their range
    # (ground, air) for the flyers' rules: what an air unit of ours can shoot, the enemy's
    # anti-air (copilot/micro/air.py; deviation 240). 待核实: the air_moving scenario found no
    # weapon in the data for them (2026-12-10); a carrier's is its interceptors' launch range
    # (verified 2026-12-15, scenario carrier_kite: it launches at an ultralisk 10.23 away center
    # to center, 8 + its radius 1.25 + 1.0), a bunker's the marines inside (kite's bunker_range)
    weapon_ranges: dict[UnitName, tuple[float, float]] = {
        "VOIDRAY": (6.0, 6.0),
        "CARRIER": (8.0, 8.0),
        "BUNKER": (6.0, 6.0),
    }


class OverlayConfig(_Strict):
    enabled: bool = True
    status_size: int = Field(default=16, ge=6, le=40)
    # the coach's Next: / Make: lines (Steven, G3 game: "the text is small")
    coach_size: int = Field(default=24, ge=6, le=48)
    label_size: int = Field(default=12, ge=6, le=40)
    # "Save 100: Pylon" under the coach's lines while the copilot holds money (Steven, 2026-11-24)
    save_color: tuple[int, int, int] = (255, 200, 0)


class TelemetryConfig(_Strict):
    perf_every_steps: int = Field(default=100, ge=1)
    # Steven, 2026-11-23 ("not works for 2nd, 3rd bases?"): workers per base and gas building
    # every this many game seconds (a `bases` event; copilot/telemetry/bases.py); 0: off
    bases_every_s: float = Field(default=5.0, ge=0.0)
    # Steven, 2026-11-24 ("good logging for future improve opportunity and debug troubleshoot"):
    # copilot.log in each run folder (copilot/telemetry/runlog.py): burnysc2's loguru lines at
    # this level and up (DEBUG: every step's requests, a lot); the console stays at INFO
    log_level: Literal["TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR"] = "INFO"
    # the economy and the leases every this many game seconds (a `state` event); 0: off
    state_every_s: float = Field(default=5.0, ge=0.0)
    # `!bug <note>` / `!mark <note>`: the state then, with the copilot's last this many commands
    mark_commands: int = Field(default=20, ge=0)
    # one line per game in runs/index.jsonl (`copilot runs`)
    run_index: bool = True


MOUSE_HOTKEYS = frozenset({"mouse4", "mouse5", "middle"})
HOTKEY_NAMES = (
    MOUSE_HOTKEYS | {f"f{i}" for i in range(1, 25)} | set("abcdefghijklmnopqrstuvwxyz0123456789")
)
# Steven, 2026-12-07 ("加组合键 Ctrl+F9"; deviation 214): a keyboard key may have modifiers
# before it, `ctrl+e`. Kept in this order (`alt+ctrl+a` is `ctrl+alt+a`); left and right count
# alike, and a combo fires only with exactly its modifiers held (copilot/control/hotkeys.py)
HOTKEY_MODIFIERS = ("ctrl", "shift", "alt")
HOTKEY_HELP = (
    "use mouse4, mouse5, middle, f1-f24, a-z, 0-9; a keyboard key may have ctrl, shift, alt "
    "before it (ctrl+e)"
)


def hotkey_name(text: str) -> str:
    """A hotkey as the copilot keeps it: lower case, its modifiers in HOTKEY_MODIFIERS order
    ("Ctrl+E" -> "ctrl+e", "alt+ctrl+a" -> "ctrl+alt+a"). ValueError saying what is wrong."""
    parts = [part.strip().lower() for part in text.split("+")]
    *modifiers, key = parts
    if not all(parts):
        raise ValueError(f"hotkey {text!r}: an empty part; write a key (f13) or a combo (ctrl+e)")
    wrong = [m for m in modifiers if m not in HOTKEY_MODIFIERS]
    if wrong:
        raise ValueError(
            f"hotkey {text!r}: {wrong[0]!r} is not a modifier; before the key only ctrl, shift, "
            f"alt (ctrl+e)"
        )
    if len(set(modifiers)) != len(modifiers):
        raise ValueError(f"hotkey {text!r}: a modifier written twice")
    if key in HOTKEY_MODIFIERS:
        raise ValueError(f"hotkey {text!r}: a modifier alone is no hotkey; end with a key (ctrl+e)")
    if key not in HOTKEY_NAMES:
        raise ValueError(f"hotkey {text!r}: unknown key {key!r}; {HOTKEY_HELP}")
    if modifiers and key in MOUSE_HOTKEYS:
        raise ValueError(f"hotkey {text!r}: ctrl, shift, alt go with a keyboard key, not {key}")
    return "+".join([*(m for m in HOTKEY_MODIFIERS if m in modifiers), key])


def hotkey_label(name: str) -> str:
    """A hotkey as people write it: "ctrl+e" -> "Ctrl+E", "f13" -> "F13" (the start window)."""
    return "+".join(p.capitalize() if p in HOTKEY_MODIFIERS else p.upper() for p in name.split("+"))


class HotkeysConfig(_Strict):
    enabled: bool = True
    master: str | None = "mouse5"
    mute: str | None = "mouse4"
    dodge: str | None = None
    split: str | None = None
    retreat: str | None = None
    blink: str | None = None
    join: str | None = None
    # Steven, 2026-12-07: "F9 is okay, make the key configurable": the units selected go
    # scouting (scout_run); the start window offers SCOUT_KEYS. Then ("加组合键 Ctrl+F9";
    # deviation 214): F9 alone opens SC2's own achievements panel, so Ctrl+F9; and SC2 opened
    # it for Ctrl+F9 too (2026-12-08, "other combined key, like ctrl+e?"; deviation 217)
    scout: str | None = "ctrl+e"
    # reinforcements for the Computer now, as `!reinforce` (copilot/reinforce.py, deviation 264);
    # no key by default
    reinforce: str | None = None

    @field_validator(
        "master", "mute", "dodge", "split", "retreat", "blink", "join", "scout", "reinforce"
    )
    @classmethod
    def _name(cls, value: str | None) -> str | None:
        return None if value is None else hotkey_name(value)

    @model_validator(mode="after")
    def _names(self) -> HotkeysConfig:
        if len(self.bindings()) != len([v for v in self.action_keys().values() if v]):
            raise ValueError("two actions share one hotkey")
        return self

    def action_keys(self) -> dict[str, str | None]:
        return {
            "master": self.master,
            "mute": self.mute,
            "dodge": self.dodge,
            "split": self.split,
            "retreat": self.retreat,
            "blink": self.blink,
            "join": self.join,
            "scout": self.scout,
            "reinforce": self.reinforce,
        }

    def bindings(self) -> dict[str, str]:
        """key name -> action, for the keys that are bound."""
        return {key: action for action, key in self.action_keys().items() if key}


class VoiceConfig(_Strict):
    enabled: bool = True
    voice: str = "Tingting"
    rate: int = 220
    windows_culture: str = "zh-CN"
    windows_rate: int = Field(default=2, ge=-10, le=10)
    # Hotkeys in a line ("B B") are said one by one at this SAPI PromptRate (Steven: too fast)
    keys_rate: Literal["Medium", "Slow", "ExtraSlow"] = "Slow"
    min_gap_s: float = Field(default=2.5, ge=0.0)  # between line starts (section 8)
    queue_max: int = Field(default=3, ge=1)  # section 8: at most 3 waiting lines
    # A waiting line this old is dropped: it may no longer be true (not in section 8).
    max_queue_age_s: float = Field(default=5.0, gt=0.0)
    # Each line the voice says also goes to the team chat as it starts, in its language (Steven,
    # 2026-11-29: "有些时候我听不清楚"); a line the queue dropped does not. Build steps are
    # coach.chat_next's (sent once, not again). Which lines (deviation 344; Steven, 2026-12-16,
    # after a 2v3 game with 123 chat lines in 17 minutes: "也精简"): `steps`, those of the
    # coach rules in chat_rules (the build's steps and the plan's calls), the rest voice only;
    # `all`, every line (as before); `off`, none (chat_next's build steps still go).
    # true / false (before deviation 344): all / off.
    chat: Literal["steps", "all", "off"] = "steps"
    chat_rules: tuple[str, ...] = (
        "build_next",
        "build_afford",
        "build_behind",
        "build_skip",
        "build_pause",
        "build_prereq",
        "plan",
    )
    # game.language en: these instead of voice and windows_culture (copilot/coach/voice.py
    # for_language); no English voice installed: the coach speaks Chinese (main.py says so)
    voice_en: str = "Samantha"
    windows_culture_en: str = "en-US"

    @field_validator("chat", mode="before")
    @classmethod
    def _chat(cls, v: Any) -> Any:
        """true / false, as it was before deviation 344: all / off."""
        if isinstance(v, bool):
            return "all" if v else "off"
        return v


# ---------------------------------------------------------------- coach (section 8, Phase 3)


# Built once: a set for each name checked was most of a config load (ItemName checks the hotkeys'
# keys one at a time; 2026-11-27, pytest's time)
_ITEM_NAMES = frozenset(UnitTypeId.__members__) | frozenset(UpgradeId.__members__)


def _check_items(names: list[str]) -> list[str]:
    """Build-order items and hotkey keys: UnitTypeId or UpgradeId names (section 8)."""
    unknown = [n for n in names if n not in _ITEM_NAMES]
    if unknown:
        raise ValueError(f"not a UnitTypeId or UpgradeId name in the installed burnysc2: {unknown}")
    return names


def _item_name(name: str) -> str:
    _check_items([name])
    return name


ItemName = Annotated[str, AfterValidator(_item_name)]  # a unit or an upgrade (rule 3)


class CoachRuleConfig(_Strict):
    """One section 8 rule: its own cooldown, and a priority for the voice queue (higher first;
    on/off announcements are above every rule)."""

    enabled: bool = True
    cooldown_s: float = Field(default=10.0, ge=0.0)
    priority: int = Field(default=50, ge=0, le=99)
    # G3 game (2026-11-22): 176 lines in 12 minutes, mostly the same reminders ignored over
    # and over. While the condition holds, each repeat waits `backoff` times longer, up to
    # max_cooldown_s; it starts again from cooldown_s once the condition has cleared.
    backoff: float = Field(default=1.0, ge=1.0)
    max_cooldown_s: float = Field(default=60.0, ge=0.0)


class SupplySoonConfig(CoachRuleConfig):
    cooldown_s: float = Field(default=8.0, ge=0.0)
    priority: int = Field(default=70, ge=0, le=99)
    early_supply_left: int = Field(default=3, ge=0)  # section 8: 3 early ...
    late_supply_left: int = Field(default=6, ge=0)  # ... 6 later
    late_from_cap: int = Field(default=31, ge=0)  # "later" from this supply_cap on, unverified


class SupplyBlockedConfig(CoachRuleConfig):
    cooldown_s: float = Field(default=5.0, ge=0.0)
    priority: int = Field(default=90, ge=0, le=99)


class ProductionMoreConfig(_Strict):
    """idle_production the other way round (the main session, 2026-11-26; deviation 187): every
    production building (the race's `suggest`, but larva) busy for `short_s` with at least
    `min_minerals` free all along: "兵营都在忙, 钱也攒着: 再造一个兵营" (the kind there is most
    of; a warp gate on its cooldown is busy). Zerg's form is its own larva_short (zerg_coach.py).
    bank_minerals is quiet meanwhile and for idle_production.max_cooldown_s after it."""

    enabled: bool = True
    short_s: float = Field(default=20.0, gt=0.0)
    min_minerals: int = Field(default=400, ge=0)
    # Steven, 2026-11-27 ("他没有说让我补到6个兵营啊", "我的钱花不光"): the line says how many
    # to have: the most of the kind the build asks for, or what the mineral income can keep
    # busy: spend_share of the income (a minute, the score's) over what one building spends a
    # minute (the race's production_spend, unverified). With an income known, it is quiet once
    # there are that many: bank_minerals then says what else to spend on (tech, expand). A
    # building idle for less than idle_production.idle_s counts as busy (a warp gate that was
    # just ready: the Protoss game had all gates busy but never 20 s on end).
    spend_share: float = Field(default=0.75, ge=0.0, le=1.0)
    # the score's collection rate starts at 0 and climbs: before this game time the income is
    # taken as not known (the hints scenario at 6 s: "two barracks are enough" for 12 SCVs)
    income_from_s: float = Field(default=60.0, ge=0.0)


class IdleProductionConfig(CoachRuleConfig):
    """The buildings it watches, and the units it suggests without army shares, are the race's
    `suggest` (config/races/<race>.yaml). `more`: none idle, all busy and money banked."""

    backoff: float = Field(default=2.0, ge=1.0)
    idle_s: float = Field(default=3.0, ge=0.0)
    # 2026-12-06 (deviation 205): with army shares, only the buildings that make a unit of the
    # mix are watched (here and in `more`); a bio build's factory, there for the starport, is
    # tech: no "工厂空闲: 造恶火", and it does not keep "all busy" from being said. False: all
    # of `suggest`, as before
    mix_only: bool = True
    # Deviation 344 (runs/20261216-105245: "补到五个星门" 11 times in 3.5 minutes, 20 s apart;
    # the coordinator, for Steven: "Don't repeat the same advice within its cooldown"): the same
    # words again only this long after they were said, even when the line stopped in between
    # (its backoff starts over then). 0: off
    same_line_s: float = Field(default=60.0, ge=0.0)
    more: ProductionMoreConfig = ProductionMoreConfig()


class GasMoreConfig(CoachRuleConfig):
    """Gas short with every gas building full (the main session, 2026-11-26; deviation 187):
    over the last `window_s`, something waited on gas (Coach.gas_wait, auto_gas's signal) at
    least `waiting_share` of the time; every finished gas building has its workers (assigned >=
    ideal) and none is being built; `min_minerals` free; a geyser with nothing on it within
    `base_radius` of a finished town hall of ours: "气不够, 气矿都满了: 再造一个气矿". Not while the
    build's current step is a gas building (build_next says it); a gas building short of
    workers is auto_gas's ("派农民去采气")."""

    cooldown_s: float = Field(default=30.0, ge=0.0)
    priority: int = Field(default=55, ge=0, le=99)
    backoff: float = Field(default=2.0, ge=1.0)
    max_cooldown_s: float = Field(default=120.0, ge=0.0)
    window_s: float = Field(default=30.0, gt=0.0)
    waiting_share: float = Field(default=0.5, gt=0.0, le=1.0)
    min_minerals: int = Field(default=300, ge=0)
    base_radius: float = Field(default=10.0, gt=0.0)


class WorkerIdleConfig(CoachRuleConfig):
    """The worker, the townhalls that train it and the gas buildings are the race's. The target
    and the count are auto_worker's in a game (deviation 200); per_base, per_gas and
    max_workers only for a coach without auto_worker (micro_only, tests)."""

    backoff: float = Field(default=2.0, ge=1.0)
    idle_s: float = Field(default=3.0, ge=0.0)  # a townhall idle this long
    per_base: int = Field(default=16, ge=0)
    per_gas: int = Field(default=3, ge=0)
    max_workers: int = Field(default=70, ge=0)


class SpendConfig(_Strict):
    """What bank_minerals says to spend on (Steven, 2026-11-27: "我的钱花不光, 他也不知道怎么让我
    去花掉它"), in this order: the build's step that is behind; nothing while a production building
    is idle (idle_production says what to make) or all are busy below their number
    (production_more); a building the army needs (its units at least tech_share of the build's
    army, not a step still to come or one skipped): "晶矿多了: 造圣堂文献馆, 高阶圣堂武士要用";
    from upgrades_from_s, no building for the army's upgrades: "造锻炉, 升攻防"; every base full of
    workers (worker_idle's target) and a base free: "开分矿"; nothing while upgrade_next has a
    level to say; else "晶矿多了, 花钱". Each line at most 1 + max_repeats times, repeat_after_s
    apart, then not for forget_s ("同一个意思不要一直重复"); one that may not be said gives way
    to the next."""

    max_repeats: int = Field(default=1, ge=0)
    repeat_after_s: float = Field(default=45.0, ge=0.0)
    forget_s: float = Field(default=240.0, ge=0.0)
    tech_share: float = Field(default=0.1, ge=0.0, le=1.0)
    upgrades_from_s: float = Field(default=300.0, ge=0.0)
    expand: bool = True


class BankMineralsConfig(CoachRuleConfig):
    cooldown_s: float = Field(default=15.0, ge=0.0)
    backoff: float = Field(default=2.0, ge=1.0)
    minerals: int = Field(default=600, ge=0)
    for_s: float = Field(default=5.0, ge=0.0)
    spend: SpendConfig = SpendConfig()


class EnergyReadyConfig(CoachRuleConfig):
    """The casters and their energy are the race's `casters` (section 8: race dependent)."""

    cooldown_s: float = Field(default=12.0, ge=0.0)
    backoff: float = Field(default=2.0, ge=1.0)


class BuildNextConfig(CoachRuleConfig):
    cooldown_s: float = Field(default=0.0, ge=0.0)  # once per step instead
    supply_ahead: int = Field(default=2, ge=0)
    time_ahead_s: float = Field(default=10.0, ge=0.0)


class BuildAffordConfig(CoachRuleConfig):
    """Steven, 2026-11-26 ("比如系统提醒你该造兵营了, 但当时还没有足够的钱. 等有了足够的钱的
    时候, 我们能不能再次提醒用户?"; deviation 179): a step said by build_next (or build_ready)
    while you could not pay for it is said once more when you can: its minerals and gas left
    after what the copilot holds (Budget), its supply, its buildings. Not when you started it.
    build_behind counts from then (its 15 s start once the money is there). Every race: who
    makes it is there (a worker, a larva), a Protoss building has power, a warp-gate unit has a
    warp gate off its cooldown and a power field (Coach.can_make; the race's part,
    ProtossCoach._race_can_make, counts the warp gates with config/races/protoss.yaml's
    warpgate_cooldowns)."""

    cooldown_s: float = Field(default=0.0, ge=0.0)  # once per step instead
    priority: int = Field(default=60, ge=0, le=99)


class BuildBehindConfig(CoachRuleConfig):
    cooldown_s: float = Field(default=20.0, ge=0.0)
    priority: int = Field(default=80, ge=0, le=99)
    backoff: float = Field(default=2.0, ge=1.0)
    behind_s: float = Field(default=15.0, ge=0.0)
    # Steven, 2026-11-23: "如果玩家错过了, 要第二次提醒玩家, 当然两次就够了": a step is said when
    # it comes up (build_next) and at most this many more times when missed; BEHIND stays on
    # screen until it is done.
    max_repeats: int = Field(default=1, ge=0)


class ExpandSoonConfig(CoachRuleConfig):
    """Steven, 2026-11-24 ("主矿矿快干了..."; deviation 99): a base's mineral fields are down to
    low_share of what they had when first seen (or to low_minerals, when that is above 0):
    "主矿快挖完了, 该开分矿了", once per base. Not when a townhall with its own fields is
    already being built (you are expanding)."""

    cooldown_s: float = Field(default=10.0, ge=0.0)
    priority: int = Field(default=65, ge=0, le=99)
    low_share: float = Field(default=0.4, ge=0.0, le=1.0)
    low_minerals: int = Field(default=0, ge=0)


class MoneyTakenConfig(CoachRuleConfig):
    """Steven, 2026-11-24: the money held for the supply building was spent by you and supply
    will block soon: "钱被用了, 先补水晶塔", at most 1 + max_repeats times per occasion,
    repeat_after_s apart; also with auto_supply on auto (the one case it cannot fix alone)."""

    cooldown_s: float = Field(default=5.0, ge=0.0)
    priority: int = Field(default=85, ge=0, le=99)
    max_repeats: int = Field(default=1, ge=0)
    repeat_after_s: float = Field(default=8.0, ge=0.0)


class BuildSkipConfig(CoachRuleConfig):
    """Steven, 2026-11-27, after a PvZ game ("下一步: 星门" from 2:39 to 8:28 while he built
    gateways, a forge and +1; then "先造先知" from 9:22 to the end, and the sixth gateway after it
    never said): a step left behind no longer holds the build up, once you have moved on past
    it. The current step is skipped, said once ("先跳过星门") and "Skipped: Stargate" on screen,
    when it has been behind for behind_s (build_behind's clock: due, doable and paid for; 0: never
    this way) with behind_passed later steps done (not the supply steps left to auto_supply), or
    when passed_steps later steps are done and it has been due for passed_s, not counting while
    it waits for a building on the way. The steps of the same item and supply go with it, and
    (dependents) the later steps that need its item while there is none (a void ray and an oracle
    after a skipped stargate), silently. A step more than max_dependents later steps need (the
    first gateway, a cybernetics core, a barracks) is never skipped: a slow start is not a
    different build (autotest, nobody playing: the first gateway skipped took 10 steps with it).
    A skipped step done later counts as done; it is never the next step again. build_next and
    bank_minerals then name the real next step. dependents_back (2026-12-06, deviation 207): the
    dependents are in the build again once what they waited for is there (the 3rax game: the
    tech lab started 5 s after its skip, and Combat Shield never came back)."""

    cooldown_s: float = Field(default=0.0, ge=0.0)  # once per skip
    priority: int = Field(default=79, ge=0, le=99)
    behind_s: float = Field(default=60.0, ge=0.0)
    behind_passed: int = Field(default=1, ge=0)
    passed_steps: int = Field(default=2, ge=1)
    passed_s: float = Field(default=60.0, ge=0.0)
    dependents: bool = True
    max_dependents: int = Field(default=3, ge=0)
    dependents_back: bool = True


class BuildPauseConfig(CoachRuleConfig):
    """Steven, 2026-12-18 (deviation 366; copilot/coach/rules_pause.py): "我觉得其实不要主动切换
    build. 如果发现用户偏离严重, 就不再提醒用户, 现在只做最简短的提醒, 或者告知用户可以通过什么
    命令来切换到某个 build". The case, 2026-12-17's 3v3 (runs/20261217-210744): carrierturtle
    picked, a robotics facility, a twilight council and blink stalkers instead; the build stuck
    at its Stargate, which build_skip never skips (most of a carrier build needs it), from 4:43
    to the end, and "晶矿多了, 先造星门" came 13 times. Deviation 365 changed to the closest build
    by itself; this pauses the build's prompts instead and never changes the build.
    A clear switch: the current step is one build_skip keeps (more than build_skip.max_dependents
    later steps need it), behind or passed for stuck_s (build_skip's clocks), and you have
    min_tech kinds of tech the build never asks for (tech buildings and the race's key research).
    Then no build step is named for the rest of the game (the coach goes on as with no build;
    its plan and scout timings stay) and one line says it, with the command of the closest build
    when one fits: of your race's (1v1 against a known race: those meant for it, as the start
    window lists them), one that has all of that tech and whose tech is most like yours (shared
    over all, at least min_fit and more than the current build's): "换打法了, 不再提示开局; 要换打
    !build 3gateblink", else "换打法了, 不再提示开局". Once a game; never within chosen_hold_s of a
    build chosen in game with !build. A !build ends the pause (the prompts go on with that
    build); catch_up: its steps already due that are not tech (a unit, gas, a base) and not done
    are skipped silently at its first evaluation. false: as before (no pause)."""

    cooldown_s: float = Field(default=0.0, ge=0.0)  # once
    priority: int = Field(default=79, ge=0, le=99)
    stuck_s: float = Field(default=60.0, ge=0.0)
    min_tech: int = Field(default=2, ge=1)
    min_fit: float = Field(default=0.6, ge=0.0, le=1.0)
    chosen_hold_s: float = Field(default=300.0, ge=0.0)
    catch_up: bool = True


class UpgradeNextConfig(CoachRuleConfig):
    """Steven, 2026-11-27 ("他对我的兵种攻防也不管"): a finished upgrade building that is idle (a
    forge, an engineering bay, an armory, an evolution chamber, a spire; a Protoss one powered)
    and the next level of an upgrade chain the army uses (the race's `upgrades`; a chain counts
    when its units are min_share of the build's army, or of the army you have without one): "锻炉
    空着: 升地面攻击二级" once you can pay for it; when its building is missing (level 2 needs a
    twilight council, a lair, an armory): "地面攻击二级要先有暮光议会". Not for a level the build
    still has as a step (build_next says it). Each level at most 1 + max_repeats times,
    repeat_after_s apart.

    Key research by unit (Steven, 2026-11-27: "他也没有提醒我去升闪烁的技能"): the race's
    `research` (blink for stalkers, charge for zealots, stim and combat shield for marines, roach
    speed, hydralisk range...), said first, when we have research_units of its units (the units
    we have, not the build's mix): "暮光议会空着: 升闪烁"; the building it is researched at
    missing: "闪烁要先有暮光议会". Not one researched, being researched, or still a build step.
    The same rule, so the same cooldown, cap and repeats as the attack and armor levels."""

    cooldown_s: float = Field(default=20.0, ge=0.0)
    priority: int = Field(default=58, ge=0, le=99)
    max_repeats: int = Field(default=1, ge=0)
    repeat_after_s: float = Field(default=60.0, ge=0.0)
    min_share: float = Field(default=0.2, ge=0.0, le=1.0)
    research_units: int = Field(default=4, ge=1)


class BuildPrereqConfig(CoachRuleConfig):
    """Steven, 2026-11-23: a step whose building is missing (blink without a twilight council)
    is told to build that first (copilot/coach/requirements.py), at most 1 + max_repeats times
    per step, repeat_after_s apart."""

    cooldown_s: float = Field(default=5.0, ge=0.0)
    priority: int = Field(default=75, ge=0, le=99)
    max_repeats: int = Field(default=1, ge=0)
    repeat_after_s: float = Field(default=15.0, ge=0.0)


class OpenMapConfig(CoachRuleConfig):
    """You alone against two or three computers (1v2, 1v3) on a map config/map_terrain.yaml
    found open: no choke at the natural to hold, no rocks in the way, no island (Steven,
    2026-12-15: such maps are not for one against several; `--map` still plays one;
    deviation 315). Said once, `after_s` into the game. Not on a map the table does not have."""

    cooldown_s: float = Field(default=5.0, ge=0.0)
    priority: int = Field(default=67, ge=0, le=99)
    after_s: float = Field(default=5.0, ge=0.0)


class BuildingLostConfig(CoachRuleConfig):
    """A key building of ours lost (Steven, 2026-12-15: "如果发现是一个关键建筑会影响我们出兵什么的,
    那我们需要 Copilot 提醒我们去把它 rebuild 出来呀"; auto_step does not rebuild it, "Leave it as
    is"; deviation 304): we had a finished one of its kind (a lowered depot is a depot, a warp
    gate a gateway, a flying barracks a barracks) and now have none, not one being built, not a
    worker sent to build one. Key: a production building of the race's `suggest` (a barracks,
    a gateway, a stargate...), or a building that something we made this game, the build's
    steps still to do or the army mix needs (the game data's tech requirements: a cybernetics
    core for stalkers, a spawning pool for zerglings and queens, a factory for a starport, an
    armory). Never a town hall, a supply or gas building, static defense or an add-on.
    "兵营没了, 补一个", or with the unit it stops (not for production: its units are plain)
    "控制核心没了, 追猎者出不来, 补一个", with its hotkeys; "Rebuild: ..." on screen. Said again
    every repeat_s while it is still missing, at most max_repeats more times; quiet while the
    build's own line is about it (its next step is that building, or needs it first:
    build_next, build_prereq)."""

    cooldown_s: float = Field(default=5.0, ge=0.0)  # each lost kind keeps its own repeat_s
    priority: int = Field(default=66, ge=0, le=99)
    repeat_s: float = Field(default=45.0, ge=0.0)
    max_repeats: int = Field(default=2, ge=0)


class MapBasesConfig(CoachRuleConfig):
    """The bases this map gives us (Steven, 2026-12-15, masscarrier on Simple64: "最好根据地图来看。
    本来就只有两矿, 你怎么让我开三基地、四基地啊? 能把地图的情况考虑进去吗?"; deviation 313;
    copilot/coach/map_bases.py): our main and the map's bases nobody holds that are nearer our
    start than any enemy start, read at the start. The build's steps past them (a third nexus on
    a two-base map, a gas building past our geysers) are skipped silently and auto_step does not
    make them; a step whose words name such a base says the item; bank_minerals says no "开分矿"
    and expand_soon nothing once we hold them all; the plan's squads for our third or theirs go
    to the natural, a phase whose words name such a base says its posture and squads only (or
    is passed when it is the phase before it again, or waits for more townhalls than the map
    has). Said once: "这张图只有两个矿, 后面的开矿步骤跳过, 钱多了就多造兵和科技". false: as
    before (every build step, every line)."""

    cooldown_s: float = Field(default=0.0, ge=0.0)  # said once a game
    priority: int = Field(default=60, ge=0, le=99)


class PlanConfig(CoachRuleConfig):
    """The build's game plan (Steven, 2026-11-26: "我发现我们的 Copilot 不会根据我们的战术告诉
    我们什么时候该去进攻, 以及进攻部队大概怎么分", "是龟缩防守还是主动骚扰?"; deviation 178):
    the build's `plan:` phases (defend / harass / attack, when, squads), said when a phase
    begins and `countdown_s` before the next, on screen all the time, the squads' targets
    marked on the map (copilot/coach/plan.py). Advice only: no command is sent for it.
    The armies are compared as auto_join weighs a fight (copilot/micro/strength.py), the
    enemy's from the units seen in the last `memory_s`; ours going out without queens or
    buildings, ours at home with them (deviation 230)."""

    cooldown_s: float = Field(default=0.0, ge=0.0)  # each kind of line keeps its own below
    priority: int = Field(default=68, ge=0, le=99)
    countdown_s: float = Field(default=30.0, ge=0.0)  # "再 30 秒进攻, 等闪烁" this long before
    warn_cooldown_s: float = Field(default=45.0, ge=0.0)  # each warning at most this often
    memory_s: float = Field(default=45.0, gt=0.0)  # an enemy unit seen counts this long
    # an attack phase is held ("兵力不够, 先守") while ours are below hold_below x theirs; it
    # goes once they are at hold_below + hysteresis
    hold_below: float = Field(default=0.8, gt=0.0)
    hysteresis: float = Field(default=0.1, ge=0.0)
    # before an attack: "可以提前打" when ours are early_above x theirs, with this much army
    early_above: float = Field(default=1.5, gt=0.0)
    early_min_army_supply: int = Field(default=20, ge=0)
    # deviation 305 (Steven, 2026-12-15: the coach did not know ground units cannot hit carriers):
    # our army going out all flying, theirs counts only what can shoot air and support units
    # (Strength.against_air); seen but none of them can: ours are ahead
    air_counts_anti_air: bool = True
    # in an attack: "撤回来, 补兵再打" when ours fell below retreat_below x theirs, or to
    # lost_share of the most we had since the attack began
    retreat_below: float = Field(default=0.6, gt=0.0)
    lost_share: float = Field(default=0.5, gt=0.0, le=1.0)
    # an enemy army of min_threat (minerals + gas) within home_radius of a townhall of ours
    # (or of an ally's): home is attacked; our army is away when its middle is more than
    # away_radius from every townhall of ours
    home_radius: float = Field(default=15.0, gt=0.0)
    away_radius: float = Field(default=30.0, gt=0.0)
    min_threat: float = Field(default=200.0, ge=0.0)
    # deviation 230: our army away and home attacked, "主力回防" only while what is at home (the
    # army there, our queens, our defenses that can shoot the enemy: copilot/micro/strength.py,
    # as auto_join weighs a fight at home) is below this x the enemy there
    home_holds_at: float = Field(default=1.5, gt=0.0)
    ally_radius: float = Field(default=20.0, gt=0.0)  # an ally's army this close to an enemy base
    color: tuple[int, int, int] = (255, 200, 80)  # the PLAN: line and the targets on the map
    marker_radius: float = Field(default=2.5, gt=0.0)
    show_targets: bool = True


class LookerConfig(_Strict):
    """One thing to scout with: a unit of ours, with this much energy (a scan, a
    hallucination, a changeling); its words are messages scout_with_<UNIT>."""

    unit: UnitName
    energy: float = Field(default=0.0, ge=0.0)


def _lookers() -> dict[str, list[LookerConfig]]:
    def row(*items: tuple[str, float]) -> list[LookerConfig]:
        return [LookerConfig(unit=u, energy=e) for u, e in items]

    # the main session's lists (2026-11-26), the best first; nothing owned: a worker
    return {
        "terran": row(("ORBITALCOMMAND", 50.0), ("REAPER", 0.0)),  # a scan, a reaper
        "protoss": row(("OBSERVER", 0.0), ("SENTRY", 75.0), ("ORACLE", 0.0)),  # hallucination
        "zerg": row(("OVERSEER", 50.0), ("ZERGLING", 0.0), ("OVERLORD", 0.0)),  # changeling
    }


class ScoutConfig(CoachRuleConfig):
    """Scouting (Steven, 2026-11-26: "我觉得我们的Copilot也可以提醒一下去做侦查之类的"; deviation
    186): the build's `scout:` timings; "很久没看对面了" when no enemy building was in sight for
    `stale_s`, with what to look with (`lookers`, by race); what was seen, judged only where it
    is reliable (a proxy, their natural by `natural_by_s`, no natural with production worth
    `rush_production`), else reported (copilot/coach/scout.py). Advice only. A rush or a proxy
    holds the plan's harass and attack for `rush_hold_s`.

    `report_new_only` (Steven, 2026-12-14: "前面那个发现敌方建筑的播报太烦人了"; deviation 294):
    the report says only what is new since the last one, "又开了一个分矿" (more town halls off
    their start locations than said) and "新发现: 感染深渊" (a building type first seen; no gas,
    supply or static defense, never a count), nothing when nothing is new. False: the whole
    list each time, "看到了: 两个气矿, 已开分矿, 一个兵营"."""

    cooldown_s: float = Field(default=0.0, ge=0.0)  # each kind of line keeps its own below
    priority: int = Field(default=64, ge=0, le=99)
    stale_s: float = Field(default=150.0, gt=0.0)  # Steven: "2-3 分钟" not seen
    report_settle_s: float = Field(default=3.0, ge=0.0)  # a look's sightings pooled this long
    report_cooldown_s: float = Field(default=60.0, ge=0.0)
    report_new_only: bool = True  # Steven: "太烦人了": only what is new, once
    natural_by_s: float = Field(default=150.0, gt=0.0)  # their natural by 2:30: no early attack
    proxy_until_s: float = Field(default=300.0, ge=0.0)  # a building on our side this early
    rush_production: int = Field(default=3, ge=1)
    rush_weights: dict[UnitName, int] = {
        "BARRACKS": 1,
        "GATEWAY": 1,
        "WARPGATE": 1,
        "SPAWNINGPOOL": 3,
    }
    rush_hold_s: float = Field(default=90.0, ge=0.0)
    lookers: dict[str, list[LookerConfig]] = Field(default_factory=_lookers)
    color: tuple[int, int, int] = (150, 220, 255)  # the SCOUT: line


class CoachConfig(_Strict):
    enabled: bool = True
    interval_s: float = Field(default=0.5, gt=0.0)  # section 8: rules every 0.5 s
    build: str | None = None  # a build key or file; `play --build` (none: the matchup default)
    # By race (RaceProfile in copilot/races/<race>.py, RaceConfig in config/races/<race>.yaml):
    # the matchup's default build, the hotkeys, the screen labels, the aliases, the supply
    # buildings and the build step left to auto_supply.
    # Quieter (Steven chose it after game 3: up to 16 lines in a minute): these rules together
    # say at most max_per_min lines in any 60 s; build steps and supply are never held back.
    max_per_min: int = Field(default=6, ge=1)
    capped: list[str] = [
        "idle_production",
        "worker_idle",
        "bank_minerals",
        "energy_ready",
        "upgrade_next",
    ]
    color: tuple[int, int, int] = (255, 255, 255)  # the "Next:" line under the status line
    make_color: tuple[int, int, int] = (255, 220, 120)  # the "Make:" line under it
    make_line_s: float = Field(default=10.0, gt=0.0)  # how long "Make:" stays up
    # Steven, 2026-11-23: the on-screen Next: line is English (SC2 debug text draws no Chinese,
    # S4). Also post each new build step in Chinese to the game chat (team channel).
    chat_next: bool = True
    # Army shares when the build has no `army:` (unit -> share); empty: the first unit of the
    # race's `suggest` the building can make.
    army: dict[UnitName, float] = {}
    supply_soon: SupplySoonConfig = SupplySoonConfig()
    supply_blocked: SupplyBlockedConfig = SupplyBlockedConfig()
    idle_production: IdleProductionConfig = IdleProductionConfig()
    worker_idle: WorkerIdleConfig = WorkerIdleConfig()
    bank_minerals: BankMineralsConfig = BankMineralsConfig()
    energy_ready: EnergyReadyConfig = EnergyReadyConfig()
    build_next: BuildNextConfig = BuildNextConfig()
    build_afford: BuildAffordConfig = BuildAffordConfig()
    build_behind: BuildBehindConfig = BuildBehindConfig()
    build_skip: BuildSkipConfig = BuildSkipConfig()
    build_pause: BuildPauseConfig = BuildPauseConfig()
    build_prereq: BuildPrereqConfig = BuildPrereqConfig()
    upgrade_next: UpgradeNextConfig = UpgradeNextConfig()
    money_taken: MoneyTakenConfig = MoneyTakenConfig()
    expand_soon: ExpandSoonConfig = ExpandSoonConfig()
    building_lost: BuildingLostConfig = BuildingLostConfig()
    map_bases: MapBasesConfig = MapBasesConfig()
    open_map: OpenMapConfig = OpenMapConfig()
    plan: PlanConfig = PlanConfig()
    scout: ScoutConfig = ScoutConfig()
    gas_more: GasMoreConfig = GasMoreConfig()

    @field_validator("army")
    @classmethod
    def _army(cls, v: dict[str, float]) -> dict[str, float]:
        if any(share <= 0 for share in v.values()):
            raise ValueError("army shares must be positive")
        return v

    @model_validator(mode="after")
    def _capped(self) -> CoachConfig:
        unknown = sorted(set(self.capped) - set(self.rules()))
        if unknown:
            raise ValueError(f"coach.capped: unknown rules {unknown}")
        return self

    def rules(self) -> dict[str, CoachRuleConfig]:
        return {
            "map_bases": self.map_bases,  # said once, at the start (deviation 313)
            "supply_blocked": self.supply_blocked,
            "money_taken": self.money_taken,
            "build_behind": self.build_behind,
            "build_skip": self.build_skip,
            "build_pause": self.build_pause,
            "expand_soon": self.expand_soon,
            "open_map": self.open_map,
            "build_prereq": self.build_prereq,
            "supply_soon": self.supply_soon,
            "idle_production": self.idle_production,
            "worker_idle": self.worker_idle,
            "bank_minerals": self.bank_minerals,
            "gas_more": self.gas_more,
            "upgrade_next": self.upgrade_next,
            "energy_ready": self.energy_ready,
            "build_next": self.build_next,
            "build_afford": self.build_afford,
            "plan": self.plan,
            "scout": self.scout,
            # the coach's rules run in this order (what they say goes by priority): last, so
            # its "Rebuild: ..." is the Make: line the evaluation leaves on screen (dev. 304)
            "building_lost": self.building_lost,
        }


class _Later(BaseModel):
    """Sections owned by later phases: kept and validated loosely until they are implemented."""

    model_config = ConfigDict(extra="allow", frozen=True)


class AutoGroupConfig(_Strict):
    """Steven, 2026-11-22: all army in a control group, new units added (deviation 66);
    2026-11-25: new units into group 2, and group 2 never holds what is in group 1 (his own,
    set by hand). copilot/control/auto_group.py."""

    enabled: bool = True
    group: int = Field(default=2, ge=0, le=9)
    # Units in this group are taken out of `group` (null: none; 0 is a real group, the 0 key)
    exclude_group: int | None = Field(default=1, ge=0, le=9)
    # Holds the human's selection for a moment (saved, then recalled): its old content is lost.
    temp_group: int = Field(default=9, ge=0, le=9)
    min_interval_s: float = Field(default=2.0, ge=0.0)
    # Steven, 2026-12-06: "我选了scv，还在看要选哪个建筑造的时候，那个菜单就已经没了"  # noqa: RUF003
    # Giving his selection back resets the command card, so an open build menu (B, V) or a
    # building's placement goes. No update while his selection holds one of these (the workers
    # that build; not the MULE): it waits until the selection changes. []: off (deviation 204)
    wait_while_selected: tuple[UnitName, ...] = BUILDING_WORKERS
    # 2026-12-09 (deviation 236): giving his selection back also puts the Tab subgroup back to
    # the first one; the API neither shows nor sets it. No update while his selection holds
    # more than one unit type (with one there is one subgroup). false: the old way
    wait_while_mixed: bool = True
    # The other updates wait for a moment between his actions (a targeting cursor, A or a
    # MULE's, goes the same way): right after a command of his lands (within after_command_s),
    # or once he has given no command and changed no selection for quiet_s. 0: off (any step)
    quiet_s: float = Field(default=3.0, ge=0.0)
    after_command_s: float = Field(default=0.5, ge=0.0)
    # Steven, 2026-11-29: every finished production building into `buildings_group` too ("能帮我
    # 把所有造出来的造兵建筑自动编队到 4 吗?"). Spike S9: the game selects a building only for a
    # raw command, with raw_affects_selection on, which is set before the game starts and then
    # holds for every command the copilot sends (each step's commands are wrapped so the
    # selection comes back: copilot/lease/ledger.py SelectionWrap). So this is read at the
    # start only: `!group` turns the grouping off and on, never this. Off until Steven has
    # played with it (docs/manual-test.md).
    buildings: bool = False
    buildings_group: int | None = Field(default=4, ge=0, le=9)  # null: none (off too)
    # the three races' (Zerg: the hatcheries make the army); flying Terran ones keep their tag
    building_types: tuple[UnitName, ...] = (
        "BARRACKS",
        "FACTORY",
        "STARPORT",
        "GATEWAY",
        "WARPGATE",
        "ROBOTICSFACILITY",
        "STARGATE",
        "HATCHERY",
        "LAIR",
        "HIVE",
    )
    # on each one for buildings_label_s once it is in; {group}: buildings_group (G4), so the
    # label follows a group chosen in the start window (2026-11-29)
    buildings_label: AsciiText = "G{group}"
    buildings_label_s: float = Field(default=3.0, ge=0.0)
    buildings_color: tuple[int, int, int] = (150, 220, 255)

    @model_validator(mode="after")
    def _groups(self) -> AutoGroupConfig:
        if self.group == self.temp_group:
            raise ValueError("auto_group: group and temp_group must differ")
        if self.exclude_group is not None and self.exclude_group in (self.group, self.temp_group):
            raise ValueError("auto_group: exclude_group must differ from group and temp_group")
        taken = (self.group, self.temp_group, self.exclude_group)
        if self.buildings_group is not None and self.buildings_group in taken:
            raise ValueError(
                "auto_group: buildings_group must differ from group, temp_group, exclude_group"
            )
        if not all(0 <= c <= 255 for c in self.buildings_color):
            raise ValueError(
                f"auto_group: color channels must be 0-255, got {self.buildings_color}"
            )
        if len(set(self.wait_while_selected)) != len(self.wait_while_selected):
            raise ValueError(
                f"auto_group: wait_while_selected names a type twice: {self.wait_while_selected}"
            )
        if self.quiet_s and self.after_command_s >= self.quiet_s:
            raise ValueError(
                "auto_group: after_command_s must be shorter than quiet_s (0: no pause rule)"
            )
        return self

    @property
    def wraps_selection(self) -> bool:
        """The game starts with raw_affects_selection on (copilot/bot.py): buildings on."""
        return self.enabled and self.buildings and self.buildings_group is not None

    @property
    def building_label(self) -> str:
        """The overlay's label on a building just put in the group: "G4"."""
        return self.buildings_label.replace("{group}", str(self.buildings_group))


class LimitsConfig(_Strict):
    """Steven, 2026-11-23: no single test longer than 3 minutes; 2026-11-27: 4 minutes ("改成 4
    分钟"; copilot/wall_limit.py). One test: one autotest game, or one `copilot scenario`
    command with all its games."""

    max_wall_s: float = Field(default=240.0, ge=0.0)  # 0: no limit (180 until 2026-11-27)
    # Steven, 2026-12-14 ("Allow 8 minutes"): a one-off full simulated game, run once to see how
    # a whole game goes (`copilot simtest --long`), may take this long; never a suite item
    long_wall_s: float = Field(default=480.0, ge=0.0)
    # A realtime autotest game also spends this long starting SC2 and leaving: its minutes
    # are cut to fit max_wall_s (5.0 min realtime would take about 5.5 min)
    startup_s: float = Field(default=40.0, ge=0.0)
    # Steven, 2026-11-24 ("同时跑两局"): unattended tests share this many SC2 slots on the
    # machine (copilot/game_lock.py); a person's game and a realtime autotest take all of them.
    # 1: one game at a time, as before.
    game_slots: int = Field(default=2, ge=1, le=4)


class RunsConfig(_Strict):
    """Old replays and map copies out of runs/ as each game starts (deviation 360; Steven,
    2026-12-17: "第二天就可以删掉", "留最近 5 个回放以及对应的地图"; copilot/telemetry/prune.py),
    and old test runs whole (deviation 361): only their folders, never yours."""

    # false: games leave runs/ alone (`copilot runs prune` still prunes when you run it)
    prune: bool = True
    # your games (play, the start window, the sandbox, the drill): the newest this many that
    # hold a replay or map copy keep them, the game starting counted; 0: only that game's
    keep_replays: int = Field(default=5, ge=0)
    # everything else under runs/ (tests, spikes): a replay or map copy older than this goes;
    # at least an hour, since other sessions' tests run at the same time
    test_replay_hours: float = Field(default=24.0, ge=1.0)
    # test runs whole (deviation 361; Steven, 2026-12-17: "Yes, 7 days"): a time-named folder in
    # runs/ or runs/spikes/ that is not your game goes once its time is this many days ago,
    # unless the docs cite it or the code reads it; 0: never; else at least 2 (others' runs)
    test_run_days: float = Field(default=7.0, ge=0.0)

    @field_validator("test_run_days")
    @classmethod
    def _test_run_days(cls, v: float) -> float:
        if 0 < v < 2:
            raise ValueError("test_run_days: 0 (off) or at least 2 (other sessions' runs)")
        return v


ReinforceMode = Literal["off", "remind", "auto"]


class ReinforceConfig(_Strict):
    """Reinforcements for the Computer (Steven, 2026-12-14, "give the opponent a few more units,
    for one more fight"; copilot/reinforce.py, deviation 264). A game a person plays only (play,
    the start window), 1v1 and team games (deviation 368: your side's army, an equal part to
    each enemy still in). `!reinforce [percent]` sends them now; on remind the coach asks after
    a won fight, on auto it sends them then."""

    mode: ReinforceMode = "remind"
    # the Computer's army after it: this percent of yours (minerals + gas, as auto_join weighs;
    # its army seen in the last enemy_memory_s counted); `!reinforce 90` asks 90% for once. The
    # start window offers 50 / 70 / 100 / 120 / 150 (assists.REINFORCE_PERCENTS)
    percent: int = Field(default=70, gt=0, le=300)
    # Steven, 2026-12-15: "没必要加任何限制for reinforce" (deviation 314): no limits (0: none)
    percent_min: int = Field(default=1, gt=0)  # what `!reinforce N` may ask
    percent_max: int = Field(default=0, ge=0)  # 0: no cap
    max_per_game: int = Field(default=0, ge=0)  # 0: no limit
    cooldown_s: float = Field(default=0.0, ge=0.0)  # between two, game seconds
    min_army_value: float = Field(default=2000.0, ge=0.0)  # yours, before it asks or sends
    min_value: float = Field(default=400.0, ge=0.0)  # less than this to send: nothing sent
    # a won fight (remind / auto): in the last window_s you killed at least won_kill_min of its
    # army (the score's killed value) and won_kill_share of your army's value, and lost at
    # most won_trade of what you killed; the Computer's army seen in the last enemy_memory_s
    # is at most enemy_left_max of yours (S11a: its army is gone well before the end)
    window_s: float = Field(default=60.0, gt=0.0)
    won_kill_min: float = Field(default=1500.0, ge=0.0)
    won_kill_share: float = Field(default=0.3, ge=0.0)
    won_trade: float = Field(default=0.6, ge=0.0)
    enemy_left_max: float = Field(default=0.3, ge=0.0)
    enemy_memory_s: float = Field(default=20.0, ge=0.0)
    ask_every_s: float = Field(default=90.0, ge=0.0)  # remind: ask again at most this often
    # where: an enemy town hall seen (or its start) farthest from your army, at least this far
    # from every unit of it (pushed further away when none is)
    min_distance: float = Field(default=25.0, ge=0.0)
    max_units: int = Field(default=0, ge=0)  # 0: no cap
    # what: the types the Computer showed this game (army only, by the value seen of each);
    # when it showed less than mix_seen_min, its race's mix (type -> weight)
    mix_seen_min: float = Field(default=600.0, ge=0.0)
    mixes: dict[RaceName, dict[UnitName, float]] = {
        "zerg": {"ROACH": 4.0, "HYDRALISK": 3.0, "ZERGLING": 2.0, "RAVAGER": 1.0},
        "terran": {"MARINE": 4.0, "MARAUDER": 3.0, "SIEGETANK": 2.0, "MEDIVAC": 1.0},
        "protoss": {"STALKER": 4.0, "ZEALOT": 3.0, "IMMORTAL": 2.0, "SENTRY": 1.0},
    }
    # never sent, even when seen (they come with another unit, or are not army)
    skip_types: list[UnitName] = [
        "QUEEN",
        "OVERLORD",
        "OVERSEER",
        "OVERLORDTRANSPORT",
        "BROODLING",
        "LOCUSTMP",
        "LOCUSTMPFLYING",
        "INTERCEPTOR",
        "CHANGELING",
        "CHANGELINGZEALOT",
        "CHANGELINGMARINE",
        "CHANGELINGMARINESHIELD",
        "CHANGELINGZERGLING",
        "CHANGELINGZERGLINGWINGS",
        "MULE",
        "AUTOTURRET",
        "ADEPTPHASESHIFT",
        "BANELINGCOCOON",
        "RAVAGERCOCOON",
        "BROODLORDCOCOON",
        "LURKERMPEGG",
        "TRANSPORTOVERLORDCOCOON",
        "OVERLORDCOCOON",
        "DISRUPTORPHASED",
        "EGG",
        "LARVA",
    ]
    # the overlay: "Reinforced 4200 (70%)" after one, in this color (S4: ASCII)
    label: AsciiText = "AI-reinforce"
    color: tuple[int, int, int] = (255, 120, 60)
    notice_s: float = Field(default=8.0, ge=0.0)

    @field_validator("mode", mode="before")
    @classmethod
    def _off(cls, v: Any) -> Any:
        return "off" if v is None or v is False else v  # the start window's `off` is null

    @model_validator(mode="after")
    def _percents(self) -> ReinforceConfig:
        if self.percent < self.percent_min or (
            self.percent_max and self.percent > self.percent_max
        ):
            raise ValueError("reinforce: percent_min <= percent <= percent_max (0: no max)")
        return self


class AutotestConfig(_Strict):
    """`copilot autotest` (2026-11-22, Steven away for the night): unattended games with the
    copilot's auto behaviors on and nobody playing; each game's summary is checked against
    these. Calibrated on Terran games (docs/progress.md); a race's file may override any of
    them under `autotest:` (e.g. its own min_acquires: auto_chrono, auto_inject)."""

    minutes: float = Field(default=5.0, gt=0.0)  # game time per game, then the bot leaves
    max_step_p95_ms: float = Field(default=20.0, gt=0.0)  # realtime runs only
    max_ledger_refused: int = Field(default=0, ge=0)
    max_echoes_missing: int = Field(default=0, ge=0)
    # idle worker-seconds over the game: every worker with no order, summed over the steps
    max_worker_idle_s: float = Field(default=10.0, ge=0.0)
    max_supply_blocked_s: float = Field(default=8.0, ge=0.0)
    min_workers: dict[float, int] = {2.0: 16, 4.0: 16}  # game minute -> workers
    min_acquires: dict[str, int] = {}  # behavior -> leases it must have taken in a game
    # Test-only help (2026-11-23, Zerg: nobody builds a spawning pool, so there is never a
    # queen for auto_inject): own units created at the start of every autotest game with
    # debug_create_unit, never in `copilot play`. UnitTypeId -> count: structures are placed
    # on valid ground near the main, units next to the townhall. Each game's result says what
    # was spawned, and a spawn that never showed up fails the game.
    spawn: dict[UnitName, int] = {}
    # SC2's random seed: game N of a run plays with seed + N - 1, so reruns are directly
    # comparable (`--seed` changes it). Recorded in each result line.
    seed: int = Field(default=1, ge=0)

    @field_validator("spawn")
    @classmethod
    def _spawn(cls, v: dict[str, int]) -> dict[str, int]:
        if any(n < 1 for n in v.values()):
            raise ValueError("autotest.spawn: counts must be >= 1")
        return v

    @field_validator("min_workers")
    @classmethod
    def _minutes(cls, v: dict[float, int]) -> dict[float, int]:
        if any(m <= 0 or n < 0 for m, n in v.items()):
            raise ValueError("min_workers: positive minutes, counts >= 0")
        return v


# ---------------------------------------------------------------- by race (config/races/)


class UpgradeChainConfig(_Strict):
    """One upgrade chain (config/races/<race>.yaml `upgrades`): its levels, the units it helps."""

    levels: list[UpgradeName] = Field(min_length=1)
    units: list[UnitName] = Field(min_length=1)


class ResearchConfig(_Strict):
    """One key research (config/races/<race>.yaml `research`): the units it is for."""

    item: UpgradeName
    units: list[UnitName] = Field(min_length=1)


class RaceConfig(_Strict):
    """`config/races/<race>.yaml`: what differs by race and may be tuned. The game facts (the
    worker, the townhalls, the supply building and how it is made...) are the race's
    RaceProfile in `copilot/races/<race>.py`. A race may subclass this there (its `SETTINGS`)
    for settings only it has, e.g. a race-only behavior's config."""

    # `play` without --build follows the matchup's build: opponent race -> build key (random:
    # when the opponent's race has no entry). Steven: "how to select different 战术".
    # A team mode (2v2, 3v3, 4v4) may have its own, used first in that mode (Steven,
    # 2026-11-25: "when 2 v 2, and small map, should avoid create new base"); 1v1 never looks.
    default_builds: dict[str, str] = {}
    # idle_production: the buildings it watches -> the units to suggest when the build has no
    # army shares (the first one the building can make and you can afford)
    suggest: dict[UnitName, list[UnitName]] = {}
    # energy_ready: caster -> energy (the voice line is `energy.<caster>`, <race>.zh.yaml)
    casters: dict[UnitName, float] = {}
    # Said with build_next / build_behind / idle_production (Steven, 2026-11-22); SC2 Standard
    # layout. UnitTypeId or UpgradeId -> keys.
    hotkeys: dict[ItemName, AsciiText] = {}
    # ASCII names on screen; other units: the UnitTypeId name in title case
    labels: dict[UnitName, AsciiText] = {}
    # The coach's upgrade_next (Steven, 2026-11-27: "他对我的兵种攻防也不管"): each chain's levels
    # in order and the units it makes stronger; the first chains are said first
    upgrades: list[UpgradeChainConfig] = []
    # and the key research of each unit (Steven, 2026-11-27: "没有提醒我去升闪烁"), said first
    research: list[ResearchConfig] = []
    # production_more's number (ProductionMoreConfig.spend_share): minerals one production
    # building spends a minute making units nonstop (a reactor doubles it); unverified
    production_spend: dict[UnitName, float] = {}
    # When this race is played, these replace the shared defaults: behaviors.<id>.<key>,
    # macro.<id>.<key> (e.g. a pylon's build time in macro.auto_supply.lead_s), autotest.<key>
    # and lease.<key> (e.g. macro_max_concurrent: more macro leases at once).
    behaviors: dict[str, dict[str, Any]] = {}
    macro: dict[str, dict[str, Any]] = {}
    autotest: dict[str, Any] = {}  # and autotest.<key> (its thresholds, e.g. min_acquires)
    lease: dict[str, Any] = {}  # and lease.<key> (e.g. more macro_max_concurrent slots)

    @field_validator("default_builds")
    @classmethod
    def _defaults(cls, v: dict[str, str]) -> dict[str, str]:
        unknown = sorted(set(v) - set(OPPONENT_NAMES) - set(TEAM_MODES))
        if unknown:
            raise ValueError(f"default_builds: unknown opponent races or team modes {unknown}")
        return v


class TeammateArmyConfig(_Strict):
    """The teammate's army (copilot/teammate/army.py: the simulated player's ArmyBrain)."""

    every_s: float = Field(default=2.0, gt=0.0)  # one decision this often
    defend_radius: float = Field(default=30.0, gt=0.0)  # enemies this near a base (ours or his)
    rally_out: float = Field(default=6.0, ge=0.0)  # the rally: this far from the natural out
    attack_supply: float = Field(default=30.0, ge=0.0)  # attack with this much army
    attack_time_s: float | None = Field(default=360.0, ge=0.0)  # ... or from then on with
    attack_min_supply: float = Field(default=16.0, ge=0.0)  # ... at least this much
    engage_radius: float = Field(default=14.0, gt=0.0)  # a fight: enemy army this near ours
    retreat_below: float = Field(default=0.6, ge=0.0)  # ours worth less than this of theirs
    regroup_s: float = Field(default=25.0, ge=0.0)  # out of the fight this long after
    arrive_radius: float = Field(default=8.0, gt=0.0)  # a target this near: reached
    # a defender (teammate.role) joins Steven's attack while his army out near a fight or an
    # enemy base is worth this much of the enemies' there; it stays with it down to
    # join_until, and goes home when his army does (deviation 332)
    join_above: float = Field(default=1.2, ge=0.0)
    join_until: float = Field(default=0.8, ge=0.0)
    # ... and attacks on its own from push_supply of supply used (near max) until its army out
    # is below push_until supply, then home to rebuild (deviation 351, Steven 2026-12-16:
    # "跟我打+满人口自己推"; his 2v4 ended at 200/200, every tank sieged at home)
    push_supply: float = Field(default=190.0, ge=0.0, le=200.0)
    push_until: float = Field(default=60.0, ge=0.0)


class TeammateStep(_Strict):
    """One step of the teammate's opening: make `item` once its supply is `supply` or more."""

    supply: int = Field(ge=0, le=200)
    item: UnitName


def _teammate_opening() -> list[TeammateStep]:
    """Three gateways on one base before the natural: two AIs attack early in 2v2 (the first
    games with a 19 nexus lost the natural and most probes to two Easy Zergs at 3:00,
    2026-12-13), as the Terran 2v2 default build is one base and three barracks."""
    steps = [
        (14, "PYLON"),
        (16, "GATEWAY"),
        (17, "ASSIMILATOR"),
        (19, "GATEWAY"),
        (20, "CYBERNETICSCORE"),
        (21, "PYLON"),
        (22, "ASSIMILATOR"),
        (24, "GATEWAY"),
        (28, "PYLON"),
        (32, "NEXUS"),
    ]
    return [TeammateStep(supply=n, item=i) for n, i in steps]


def _terran_opening() -> list[TeammateStep]:
    """The defender's opening (deviation 331): builds/terran/tvzmech.yaml's first steps (depot,
    barracks, refinery, the natural at 19) without the reaper and the orbitals, then a factory
    with a tech lab for siege tanks and a bunker at the front."""
    steps = [
        (14, "SUPPLYDEPOT"),
        (15, "BARRACKS"),
        (16, "REFINERY"),
        (19, "COMMANDCENTER"),
        (20, "SUPPLYDEPOT"),
        (21, "FACTORY"),
        (22, "BUNKER"),
        (23, "REFINERY"),
        (25, "FACTORYTECHLAB"),
        (27, "SUPPLYDEPOT"),
    ]
    return [TeammateStep(supply=n, item=i) for n, i in steps]


class TeammateTerranConfig(_Strict):
    """The teammate as Terran (2v3, 2v4: the defender; Steven, 2026-12-15: "人族架坦克好防守";
    deviation 331): siege tanks with a bunker hold the front of its newest base; marines."""

    opening: list[TeammateStep] = Field(default_factory=_terran_opening)
    army_mix: dict[UnitName, float] = Field(
        default_factory=lambda: {"MARINE": 2.0, "SIEGETANK": 1.0}
    )
    max_bases: int = Field(default=3, ge=1)
    factories_per_base: float = Field(default=1.0, ge=0.0)  # each with a tech lab
    barracks: int = Field(default=2, ge=1)  # after the opening, with minerals to spare
    bunkers: int = Field(default=1, ge=0)  # at the front of its newest base
    bunker_marines: int = Field(default=4, ge=0, le=4)
    # an engineering bay, then a missile turret at each base, once enemy air is seen
    turrets: bool = True
    # tanks siege within this of their spot at the front; a threat farther than unsiege_at
    # from the front and from the tank takes it out of siege mode to go there
    siege_spot_radius: float = Field(default=2.5, gt=0.0)
    unsiege_at: float = Field(default=16.0, gt=0.0)
    # while it is out with the army (a join or a push; deviation 351) this many tanks stay at
    # the front (the ones that were; for a lost one the tank nearest the front); the rest go
    # along, sieging where an enemy on the ground is in range and out of siege mode once none
    # is within unsiege_at
    home_tanks: int = Field(default=4, ge=0)


class TeammateConfig(_Strict):
    """The copilot's 2v2 teammate (copilot/teammate/; docs/2v2-proposal.md). On when
    game.allies[0].controller is teammate. T1: it plays its own Protoss game; it does not
    coordinate, guide or talk yet (T2-T4)."""

    # coach: 陪练, Steven's default (2026-12-13); carry and hands_off come later
    mode: Literal["coach"] = "coach"
    # attack: it builds an army and attacks (2v2, T1); defend: it holds its bases and the
    # front, and joins Steven's attack only while his army is out and winning (2v3, 2v4:
    # "一个主防一个主攻"); auto: a Terran teammate defends, a Protoss one attacks (deviation 332)
    role: Literal["auto", "attack", "defend"] = "auto"
    every_s: float = Field(default=0.5, gt=0.0)  # one macro look this often (game seconds)
    opening: list[TeammateStep] = Field(default_factory=_teammate_opening)
    workers_per_base: int = Field(default=16, ge=1)  # on minerals, each nexus
    workers_per_gas: int = Field(default=3, ge=0, le=3)
    max_workers: int = Field(default=44, ge=1)
    max_bases: int = Field(default=3, ge=1)
    # another nexus once the ones it has are this full (workers on minerals / their room) and
    # the opening is done
    expand_at: float = Field(default=0.85, gt=0.0, le=1.0)
    gateways_per_base: float = Field(default=3.0, ge=0.0)
    # gateway units, by share (made at gateways; no warp gate in T1)
    army_mix: dict[UnitName, float] = Field(default_factory=lambda: {"ZEALOT": 1.0, "STALKER": 2.0})
    supply_ahead: int = Field(default=3, ge=0)  # a pylon when free supply < this + 2 a producer
    chrono: bool = True  # chrono boost a busy nexus (probes), later the gateways
    # a building that has not shown this long after its probe was sent: given up (money back)
    build_timeout_s: float = Field(default=25.0, gt=0.0)
    # an item the game refused (not enough money...) is not ordered again for this long; its
    # money stays saved (a pylon refused 5 times in a second, 2026-12-14)
    refused_wait_s: float = Field(default=4.0, ge=0.0)
    # it may spend Steven's money over this much, minerals and gas each (Steven 2026-12-14:
    # "超过 400 就允许他花"); 0: never. Only on a map with the bank markers (S10m), and the map
    # itself lets it only while he has over 400 minerals (team_maps.LEND_ABOVE): less counts as
    # 400
    borrow_above: int = Field(default=400, ge=0)
    army: TeammateArmyConfig = TeammateArmyConfig()
    terran: TeammateTerranConfig = TeammateTerranConfig()  # what differs when it plays Terran
    # the overlay's label at its army (ASCII only: S4) and its color
    label: AsciiText = "MATE"
    color: tuple[int, int, int] = (120, 255, 160)


class Config(_Strict):
    game: GameConfig = GameConfig()
    teammate: TeammateConfig = TeammateConfig()
    lease: LeaseConfig = LeaseConfig()
    intent: IntentConfig = IntentConfig()
    behaviors: BehaviorsConfig
    macro: MacroConfig
    threats: ThreatsConfig = ThreatsConfig()
    hotkeys: HotkeysConfig = HotkeysConfig()
    voice: VoiceConfig = VoiceConfig()
    coach: CoachConfig = CoachConfig()
    auto_group: AutoGroupConfig = AutoGroupConfig()
    overlay: OverlayConfig = OverlayConfig()
    strategist: _Later = _Later()
    telemetry: TelemetryConfig = TelemetryConfig()
    autotest: AutotestConfig = AutotestConfig()
    limits: LimitsConfig = LimitsConfig()
    runs: RunsConfig = RunsConfig()
    reinforce: ReinforceConfig = ReinforceConfig()
    # race -> its settings, from config/races/<race>.yaml (load_config reads them); each one is
    # validated by the race's own model (`SETTINGS` in copilot/races/<race>.py)
    races: dict[str, SerializeAsAny[RaceConfig]] = {}

    @field_validator("races", mode="before")
    @classmethod
    def _races(cls, v: Any) -> Any:
        if not isinstance(v, dict):
            return v
        from copilot.races import settings_model  # the race modules import this module

        out: dict[str, RaceConfig] = {}
        for name, raw in v.items():
            if name not in RACE_NAMES:
                raise ValueError(f"races: unknown race {name!r}; one of {RACE_NAMES}")
            model = settings_model(name)
            if isinstance(raw, model):
                out[name] = raw
            else:
                data = raw.model_dump() if isinstance(raw, BaseModel) else raw
                out[name] = model.model_validate(data)
        return out

    @model_validator(mode="after")
    def _race_overrides(self) -> Config:
        """A race's behaviors / macro overrides must make valid sections (checked at load)."""
        for name, race in self.races.items():
            try:
                if race.behaviors:
                    BehaviorsConfig.model_validate(
                        deep_merge(self.behaviors.model_dump(), race.behaviors)
                    )
                if race.macro:
                    MacroConfig.model_validate(deep_merge(self.macro.model_dump(), race.macro))
                if race.autotest:
                    AutotestConfig.model_validate(
                        deep_merge(self.autotest.model_dump(), race.autotest)
                    )
                if race.lease:
                    LeaseConfig.model_validate(deep_merge(self.lease.model_dump(), race.lease))
            except ValueError as e:
                raise ValueError(f"config/races/{name}.yaml: {e}") from e
        return self

    @model_validator(mode="after")
    def _chat_rules(self) -> Config:
        """voice.chat_rules names the coach's rules (deviation 344)."""
        rules = self.coach.rules()
        unknown = [r for r in self.voice.chat_rules if r not in rules]
        if unknown:
            raise ValueError(f"voice.chat_rules: not a coach rule: {unknown}; one of {list(rules)}")
        return self

    @property
    def race(self) -> RaceConfig:
        """The settings of the race played (game.race)."""
        race = self.races.get(self.game.race)
        if race is None:
            raise KeyError(f"no settings for {self.game.race!r}: config/races/ is not loaded")
        return race

    def default_builds(self) -> dict[str, dict[str, str]]:
        """race -> opponent race -> build key, for `choose_build`."""
        return {name: dict(race.default_builds) for name, race in self.races.items()}

    def for_race(self) -> Config:
        """This config with the played race's `behaviors` / `macro` / `autotest` / `lease`
        overrides."""
        race = self.races.get(self.game.race)
        if race is None:
            return self
        changes = {
            key: value
            for key, value in (
                ("behaviors", race.behaviors),
                ("macro", race.macro),
                ("autotest", race.autotest),
                ("lease", race.lease),
            )
            if value
        }
        return with_overrides(self, changes) if changes else self


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Return base with override applied; nested mappings merge, everything else replaces."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def safe_load(text: str) -> Any:
    """yaml.safe_load with libyaml's C loader when there is one (the same result, several times
    faster: the test suite reads config and builds hundreds of times; Steven, 2026-11-23: no
    test run longer than 3 min)."""
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    return yaml.load(text, Loader=loader)


def _read_yaml(path: Path) -> dict[str, Any]:
    data = safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: top level must be a mapping")
    return data


def load_config(
    override: Path | None = None, default: Path = DEFAULT_CONFIG, races_dir: Path = RACES_DIR
) -> Config:
    """default.yaml, plus each race's config/races/<race>.yaml under `races`, then the override
    file deep-merged onto both (it may change a race's settings: `races: {terran: ...}`)."""
    data = _read_yaml(default)
    races = dict(data.get("races") or {})
    for name in RACE_NAMES:
        path = races_dir / f"{name}.yaml"
        if path.is_file():
            races[name] = deep_merge(_read_yaml(path), races.get(name) or {})
    data["races"] = races
    if override is not None:
        data = deep_merge(data, _read_yaml(override))
    return Config.model_validate(data)


def with_overrides(config: Config, changes: dict[str, Any]) -> Config:
    """A copy of config with nested changes applied and re-validated (CLI flags, scenarios)."""
    return Config.model_validate(deep_merge(config.model_dump(), changes))


def dump_yaml(config: Config) -> str:
    return yaml.safe_dump(config.model_dump(mode="json"), sort_keys=False, allow_unicode=True)
