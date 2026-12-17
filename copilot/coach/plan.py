"""The build's game plan: when to defend, harass or attack, and how to split the army
(Steven, 2026-11-26: "我发现我们的 Copilot 不会根据我们的战术告诉我们什么时候该去进攻, 以及
进攻部队大概怎么分. 因为我遵照它的 guide, 就不知道造出来的兵要去干什么"; "是龟缩防守还是主动
骚扰? 我觉得我们可以做得更好一点"; deviation 178). Advice only: the coach says it, writes it
on screen and marks the targets on the map; no command is ever sent for it (rule 4).

A build file's `plan:` is a list of phases, in order (builds/protoss/README.md has the format):

  posture  defend | harass | attack
  when     what starts it (all of them): time ("6:10"), supply, army_supply, a unit and how
           many finished (COLOSSUS: 2), an upgrade researched (BLINKTECH: done). The first
           phase needs none (it is the plan from the start).
  squads   the army split: name (ASCII), units ("rest", or {STALKER: 4}), target (TARGETS
           below), optional say. No control group: the copilot's auto_group keeps the army's
           groups, whose numbers the player picks (Steven 2026-11-30: "我同意尽量避免说定死的编号")
  say      the words when it begins (Mandarin); say_en: in English (game.language en, else
           the label); label: ASCII for the screen (S4)

TARGETS are worked out from the map at the start (read_map_points): our main, its ramp, our
natural and third (the expansions nearest our main), the enemy's main (2v2: the nearest enemy
start, copilot/teams.py), natural, third and main mineral line, the map's middle, and an ally's
main. On a map that gives us fewer than three bases (Simple64; copilot/coach/map_bases.py,
deviation 313) the thirds are the naturals and a phase about a base the map lacks is not said
as written (GamePlan.fit_map).

GamePlan.step (the coach, every interval_s) moves to the next phase once its `when` holds, and
says it with the squads ("主力打对面分矿, 两个先知骚扰对面矿区"); `countdown_s` before a
next phase whose start it can time (a time, an upgrade being researched) it says "再30秒进攻,
等闪烁" once. The armies (ours: our army units going out, no queen and no building: Strength.army;
theirs: enemy army units seen in the last `memory_s`) are weighed as auto_join weighs a fight
(copilot/micro/strength.py):
  - an attack phase while ours are below hold_below x theirs: held, "兵力不够, 先守" (it goes
    once they are at hold_below + hysteresis)
  - before an attack, ours early_above x theirs with early_min_army_supply: "可以提前打"
  - in an attack, ours below retreat_below x theirs or down to lost_share of the most since it
    began: "撤回来, 补兵再打"
  - an enemy army (min_threat) near a townhall of ours: our army away from home, "家里被打,
    主力回防", unless what is at home holds it (home_holds_at: the fight there weighed as
    auto_join weighs one at home, our queens and the defenses that can shoot it counted;
    deviation 230); at home and not attacking, "对面打过来了, 先守住"
  - 2v2: an enemy army near an ally's townhall, "盟友家被打, 去帮盟友"; the ally's army at
    an enemy base while we are not attacking, "盟友在进攻, 跟盟友一起打"
Each warning at most every warn_cooldown_s; one line an evaluation (a phase first).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Literal

from sc2.ids.unit_typeid import UnitTypeId
from sc2.ids.upgrade_id import UpgradeId

from copilot.snapshot import NON_ARMY_TYPES, Point, Snapshot, UnitView, distance
from copilot.spatial import Near
from copilot.unit_forms import base_form

if TYPE_CHECKING:
    from sc2.bot_ai import BotAI

    from copilot.coach.messages import Messages
    from copilot.config import PlanConfig
    from copilot.micro.strength import Strength

POSTURES = ("defend", "harass", "attack")
TARGETS = (
    "our_main",
    "our_ramp",
    "our_natural",
    "our_third",
    "enemy_main",
    "enemy_natural",
    "enemy_third",
    "enemy_mineral_line",
    "map_center",
    "ally_main",
)
ENEMY_BASES = ("enemy_main", "enemy_natural", "enemy_third")
REST = "rest"
PHASE_KEYS = {"posture", "when", "squads", "say", "say_en", "label"}
SQUAD_KEYS = {"name", "units", "target", "say", "say_en"}
WHEN_NUMBERS = ("time", "supply", "army_supply")
TOWNHALLS = frozenset(
    {"COMMANDCENTER", "ORBITALCOMMAND", "PLANETARYFORTRESS", "NEXUS", "HATCHERY", "LAIR", "HIVE"}
)
# a map that gives us fewer than three bases (copilot/coach/map_bases.py, deviation 313): a squad
# sent to a third goes to the natural (our third on Simple64 was the enemy's natural, theirs ours)
SECOND_BASE = {"our_third": "our_natural", "enemy_third": "enemy_natural"}
FALL_BACK_AFTER_S = 10.0  # an attack this old before "fall back" is said (it has to move out)
LOOK_S = 8.0  # a remembered enemy's last spot this close to one of ours, and it is not there: gone

NeedKind = Literal["time", "supply", "army_supply", "unit", "upgrade"]


@dataclass(frozen=True)
class Need:
    """One condition of a phase's `when`."""

    kind: NeedKind
    value: float  # game seconds, supply, army supply, or how many units (1 for an upgrade)
    item: str = ""  # the unit or upgrade


@dataclass(frozen=True)
class Squad:
    name: str  # ASCII
    units: tuple[tuple[str, int], ...]  # UnitTypeId name -> how many; () with rest
    rest: bool  # the army not in another squad
    target: str  # one of TARGETS
    say: str = ""  # its own words (else composed)
    say_en: str = ""  # its own words in English (else composed: game.language en)


@dataclass(frozen=True)
class Phase:
    index: int
    posture: str  # one of POSTURES
    when: tuple[Need, ...]
    squads: tuple[Squad, ...]
    say: str
    label: str  # ASCII
    say_en: str = ""  # the English words (game.language en); else the label


# ---------------------------------------------------------------- the file


def parse_plan(raw: Any, where: str) -> tuple[Phase, ...]:
    """The `plan:` section of a build file; every problem names the file and the phase."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or not raw:
        raise ValueError(f"{where}: plan must be a non-empty list of phases")
    phases = []
    for i, phase in enumerate(raw):
        at = f"{where}: plan phase {i + 1}"
        if not isinstance(phase, dict):
            raise ValueError(f"{at}: must be a mapping")
        unknown = sorted(set(phase) - PHASE_KEYS)
        if unknown:
            raise ValueError(f"{at}: unknown keys {unknown}")
        posture = str(phase.get("posture", ""))
        if posture not in POSTURES:
            raise ValueError(f"{at}: posture must be one of {POSTURES}, got {posture!r}")
        when = _when(phase.get("when"), at)
        if i > 0 and not when:
            raise ValueError(f"{at}: when is missing (only the first phase starts at once)")
        say = str(phase.get("say", "")).strip()
        if not say:
            raise ValueError(f"{at}: say (the words to speak) is missing")
        label = str(phase.get("label", posture.upper()))
        if not label.isascii():
            raise ValueError(f"{at}: label must be ASCII (S4), got {label!r}")
        squads_raw = phase.get("squads")
        if not isinstance(squads_raw, list) or not squads_raw:
            raise ValueError(f"{at}: squads must be a non-empty list")
        squads = tuple(_squad(s, f"{at}: squad {j + 1}") for j, s in enumerate(squads_raw))
        if sum(1 for s in squads if s.rest) > 1:
            raise ValueError(f"{at}: at most one squad takes the rest")
        say_en = _english(phase.get("say_en", ""), f"{at}: say_en")
        phases.append(Phase(i, posture, when, squads, say, label, say_en))
    return tuple(phases)


def _when(raw: Any, at: str) -> tuple[Need, ...]:
    if raw is None:
        return ()
    if not isinstance(raw, dict) or not raw:
        raise ValueError(
            f"{at}: when must map conditions (time, supply, army_supply, a unit or an upgrade)"
        )
    from copilot.coach.build_tracker import parse_time

    needs = []
    for key, value in raw.items():
        name = str(key)
        if name == "time":
            needs.append(Need("time", parse_time(value)))
        elif name in ("supply", "army_supply"):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{at}: {name} must be a positive whole number, got {value!r}")
            needs.append(Need(name, float(value)))  # type: ignore[arg-type]
        elif name in UpgradeId.__members__:
            if value != "done" and value is not True:  # 1 == True: not "done"
                raise ValueError(f"{at}: {name} is an upgrade: say done, got {value!r}")
            needs.append(Need("upgrade", 1.0, name))
        elif name in UnitTypeId.__members__:
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{at}: {name} needs how many (a positive whole number)")
            needs.append(Need("unit", float(value), name))
        else:
            raise ValueError(
                f"{at}: when {name!r} is not time, supply, army_supply, a UnitTypeId or an "
                "UpgradeId name"
            )
    return tuple(needs)


def _squad(raw: Any, at: str) -> Squad:
    if not isinstance(raw, dict):
        raise ValueError(f"{at}: must be a mapping")
    unknown = sorted(set(raw) - SQUAD_KEYS)
    if unknown:
        raise ValueError(f"{at}: unknown keys {unknown}")
    name = str(raw.get("name", ""))
    if not name or not name.isascii() or " " in name:
        raise ValueError(f"{at}: name must be one ASCII word, got {name!r}")
    target = str(raw.get("target", ""))
    if target not in TARGETS:
        raise ValueError(f"{at}: target must be one of {TARGETS}, got {target!r}")
    units_raw = raw.get("units", REST)
    rest = units_raw == REST
    units: list[tuple[str, int]] = []
    if not rest:
        if not isinstance(units_raw, dict) or not units_raw:
            raise ValueError(f"{at}: units must be {REST!r} or map unit names to how many")
        for unit, count in units_raw.items():
            if unit not in UnitTypeId.__members__:
                raise ValueError(f"{at}: {unit!r} is not a UnitTypeId name")
            if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
                raise ValueError(f"{at}: how many {unit} must be a positive whole number")
            units.append((str(unit), count))
    say = str(raw.get("say", "")).strip()
    say_en = _english(raw.get("say_en", ""), f"{at}: say_en")
    return Squad(name, tuple(units), rest, target, say, say_en)


def _english(raw: Any, where: str) -> str:
    """say_en: English words, ASCII (no Chinese slips in; the voice of game.language en)."""
    text = str(raw or "").strip()
    if not text.isascii():
        raise ValueError(f"{where} must be English (ASCII), got {text!r}")
    return text


def need_met(need: Need, snap: Snapshot) -> bool:
    """A `when` condition (the plan's phases, the build's scouting timings): a unit or
    building counts once finished."""
    if need.kind == "time":
        return snap.time >= need.value
    if need.kind == "supply":
        return snap.supply_used >= need.value
    if need.kind == "army_supply":
        return snap.supply_army >= need.value
    if need.kind == "upgrade":
        return need.item in snap.upgrades
    # a sieged tank is a SIEGETANK, an observer in surveillance an OBSERVER (copilot/unit_forms.py)
    done = sum(
        1
        for u in snap.own.values()
        if base_form(u.type_name) == need.item and u.build_progress >= 1
    )
    return done >= need.value


def plan_items(phases: tuple[Phase, ...]) -> tuple[set[str], set[str]]:
    """The units and upgrades the plan's conditions and squads name (for the game data)."""
    units = {n.item for p in phases for n in p.when if n.kind == "unit"}
    units |= {u for p in phases for s in p.squads for u, _ in s.units}
    upgrades = {n.item for p in phases for n in p.when if n.kind == "upgrade"}
    return units, upgrades


def _same_orders(a: Phase, b: Phase) -> bool:
    """The same posture and the same squads (who goes where), whatever the words."""

    def orders(p: Phase) -> tuple[tuple[str, tuple[tuple[str, int], ...], bool, str], ...]:
        return tuple((s.name, s.units, s.rest, s.target) for s in p.squads)

    return a.posture == b.posture and orders(a) == orders(b)


# ---------------------------------------------------------------- the map


def read_map_points(bot: BotAI) -> dict[str, Point]:
    """TARGETS from the map at the start: the expansions nearest each main are its natural
    and third (straight distance); the enemy main is the nearest enemy start (2v2: the allies'
    starts left out; 2v3, 2v4, 3v3: across the map; copilot/teams.py); its mineral line the
    middle of the fields near it. The ally main: the allied town hall nearest ours."""
    from copilot.teams import ALLY, enemy_main_start, enemy_starts
    from copilot.teams import TOWNHALLS as HALLS

    def pt(p: Any) -> Point:
        return (float(p.x), float(p.y))

    ours = pt(bot.start_location)
    out: dict[str, Point] = {"our_main": ours, "map_center": pt(bot.game_info.map_center)}
    with contextlib.suppress(Exception):  # some maps have no ramp burnysc2 can find
        out["our_ramp"] = pt(bot.main_base_ramp.top_center)
    starts = [ours, *(pt(p) for p in bot.enemy_start_locations)]
    # a base is no natural or third when a start location is there (another main)
    expansions = [
        pt(p)
        for p in getattr(bot, "expansion_locations_list", [])
        if all(distance(pt(p), s) > 6.0 for s in starts)
    ]
    for i, p in enumerate(enemy_starts(bot), 1):  # the scout's proxies (2v2: both)
        out[f"enemy_start_{i}"] = pt(p)
    enemy = enemy_main_start(bot)  # 2v3, 2v4: across the map (deviation 349)
    for side, main in (("our", ours), ("enemy", pt(enemy) if enemy is not None else None)):
        if main is None:
            continue
        out[f"{side}_main"] = main
        near = sorted(expansions, key=lambda e: distance(e, main))
        if near:
            out[f"{side}_natural"] = near[0]
        if len(near) > 1:
            out[f"{side}_third"] = near[1]
    if enemy is not None:
        fields = [pt(m.position) for m in bot.mineral_field if m.distance_to(enemy) < 12]
        if fields:
            out["enemy_mineral_line"] = (
                sum(p[0] for p in fields) / len(fields),
                sum(p[1] for p in fields) / len(fields),
            )
    allies = [
        pt(u.position)
        for u in bot.all_units
        if u.alliance == ALLY and u.is_structure and u.type_id.name in HALLS
    ]
    if allies:  # 3v3: two allies; the nearer one's (deviation 357)
        out["ally_main"] = min(allies, key=lambda a: distance(a, ours))
    return out


# ---------------------------------------------------------------- the game


@dataclass(frozen=True)
class Marker:
    """A squad's target on the map (ASCII)."""

    point: Point
    text: str


class GamePlan:
    def __init__(
        self,
        phases: tuple[Phase, ...],
        cfg: PlanConfig,
        messages: Messages,
        name_of: Callable[[str], str],
        label_of: Callable[[str], str],
        townhalls: frozenset[str] = TOWNHALLS,
    ) -> None:
        """`name_of`: an item's words in the coach's language (the coach: the language's
        unit_names first, a build step's say only for an item they lack; rules.plan_names);
        `label_of`: ASCII."""
        self.phases = phases
        self.cfg = cfg
        self.messages = messages
        self.name_of = name_of
        self.label_of = label_of
        self.townhalls = townhalls
        self.at = 0  # the current phase
        self.started_at = 0.0
        self.held = False  # the next phase is an attack waiting for the army
        self._counted: set[int] = set()  # phases whose countdown was said
        self._early: set[int] = set()  # phases whose "attack early" was said
        self._warned: dict[str, float] = {}  # warning -> last said
        self._enemies: dict[int, tuple[UnitView, float]] = {}  # last seen, with when
        self._research: dict[str, float] = {}  # upgrade -> when its research was first seen
        self._wanted_upgrades = {n.item for p in phases for n in p.when if n.kind == "upgrade"}
        # the coach: research ability id -> upgrade name (GameFacts.research)
        self.research_abilities: dict[int, str] = {}
        self.peak = 0.0  # our strength's most since the current attack began
        self.ours = self.theirs = 0.0  # our army going out, the enemy army remembered
        # an enemy army remembered (theirs may be 0 even so: ours all air, none of theirs
        # can shoot air; deviation 305); ours all air: theirs counts only Strength.against_air
        self.seen = False
        self.air_only = False
        self.home_ours = self.home_theirs = 0.0  # the fight at our base (_weigh_home)
        self.points: Mapping[str, Point] = {}
        self.screen: str | None = None
        self.markers: tuple[Marker, ...] = ()
        self.said: list[tuple[float, str, str]] = []  # (game time, kind, words)
        # the scout read a rush or a proxy (copilot/coach/scout.py): no harass or attack begins
        # before this game time unless our army is ahead (early_above)
        self.rush_until = float("-inf")

    @property
    def phase(self) -> Phase:
        return self.phases[self.at]

    @property
    def ratio(self) -> float:
        return self.ours / self.theirs if self.theirs > 0 else float("inf")

    # ------------------------------------------------------------ the map's bases

    def fit_map(self, bases: int, names_missing: Callable[[str], bool]) -> None:
        """The plan on a map that gives us `bases` bases (copilot/coach/map_bases.py, deviation
        313), at the start (before a phase began). Fewer than three: a squad sent to our third
        or theirs goes to the natural. A squad's own words that name a base the map does not
        give (`names_missing`) are made up instead; a phase's say the posture ("防守: 主力守
        分矿"). A phase that waits for more townhalls than the map gives, or that is then the
        phase before it again, is passed (never said). Steven's game (runs/20261215-204223,
        masscarrier on Simple64): "开三矿了, 光子炮、护盾充能器和航母守三矿: 主力守三矿" at 5:10
        on two bases, and the army's target was the enemy's natural (the map's second nearest
        base to our main), the attack's "对面三矿" our own natural."""
        if self.at != 0:
            return
        kept: list[Phase] = []
        for phase in self.phases:
            if kept and any(
                n.kind == "unit" and n.item in self.townhalls and n.value > bases
                for n in phase.when
            ):
                continue  # its moment never comes on this map
            squads = tuple(self._fit_squad(s, bases, names_missing) for s in phase.squads)
            fitted = replace(phase, squads=squads)
            if names_missing(phase.say):
                label = f"{phase.posture.title()} ({bases} bases here)"
                fitted = replace(fitted, say=self.posture_words(phase.posture), label=label)
            if fitted != phase and kept and _same_orders(fitted, kept[-1]):
                continue  # the phase before it again: nothing new to say
            kept.append(fitted)
        self.phases = tuple(kept)

    @staticmethod
    def _fit_squad(squad: Squad, bases: int, names_missing: Callable[[str], bool]) -> Squad:
        target = SECOND_BASE.get(squad.target, squad.target) if bases < 3 else squad.target
        say = "" if names_missing(squad.say) else squad.say
        return replace(squad, target=target, say=say)

    # ------------------------------------------------------------ what holds

    def met(self, need: Need, snap: Snapshot) -> bool:
        return need_met(need, snap)

    def eta(self, phase: Phase, snap: Snapshot, research: Mapping[str, float]) -> float | None:
        """Seconds until the phase can begin, when every unmet condition can be timed: a time,
        or an upgrade being researched (`research`: upgrade -> its research time); else None."""
        waits = [0.0]
        for need in phase.when:
            if self.met(need, snap):
                continue
            if need.kind == "time":
                waits.append(need.value - snap.time)
            elif need.kind == "upgrade" and need.item in self._research and need.item in research:
                waits.append(self._research[need.item] + research[need.item] - snap.time)
            else:
                return None
        return max(0.0, max(waits))

    # ------------------------------------------------------------ the armies

    def _weigh(self, snap: Snapshot, strength: Strength) -> None:
        """Theirs: the enemy army seen in the last memory_s, less the dead and those not
        there any more where one of ours looks (plan scenario 2026-11-26: debug-killed
        roaches are in no dead list; they stayed counted for memory_s)."""
        now = snap.time
        for e in snap.enemies:
            if strength.counts(e, snap.enemy_non_army):
                self._enemies[e.tag] = (e, now)
        keep = self.cfg.memory_s
        here = {e.tag for e in snap.enemies}
        # ours by grid cell: only those near a spot are measured (deviation 281)
        eyes = Near((u.position for u in snap.own.values()), LOOK_S)

        def gone(tag: int, u: UnitView) -> bool:
            if tag in here:
                return False
            return eyes.any_within(u.position)

        self._enemies = {
            t: (u, at)
            for t, (u, at) in self._enemies.items()
            if t not in snap.dead and now - at <= keep and not gone(t, u)
        }
        remembered = [u for u, _ in self._enemies.values()]
        self.seen = bool(remembered)
        # going out: no queen (even one auto_join sent to a fight at home), no building
        self.ours = strength.army_total(snap.own.values(), snap.non_army)
        # ours all in the air: a zealot or a tank of theirs cannot fight it (deviation 305)
        self.air_only = self.cfg.air_counts_anti_air and strength.all_air(
            snap.own.values(), snap.non_army
        )
        if self.air_only:
            remembered = [u for u in remembered if strength.against_air(u)]
        self.theirs = sum(strength.of(u) for u in remembered)
        self._weigh_home(snap, strength)

    def _weigh_home(self, snap: Snapshot, strength: Strength) -> None:
        """A fight at our base (defending; deviation 230). Theirs: the enemy army within
        home_radius of a townhall of ours (home is attacked from min_threat). Ours: what is
        there to meet it, as auto_join weighs a fight at home (copilot/micro/strength.py): our
        units that add to it (the army and queens: Strength.defends) within home_radius of a
        townhall the enemy is at, and our finished defenses there that can shoot those enemies
        (Strength.defense: a spine the ground ones, a spore the air ones, a loaded bunker)."""
        r = self.cfg.home_radius
        halls = self._halls(snap.own.values())
        threat = self._near(halls, snap.enemies, strength, snap.enemy_non_army)
        self.home_theirs = sum(strength.of(e) for e in threat)
        if not threat:
            self.home_ours = 0.0
            return
        hit = [h for h in halls if any(distance(e.position, h) <= r for e in threat)]

        def there(p: Point) -> bool:
            return any(distance(p, h) <= r for h in hit)

        ours = sum(
            strength.of(u)
            for u in snap.own.values()
            if snap.alive(u.tag) and strength.defends(u, snap.non_army) and there(u.position)
        )
        ours += sum(
            strength.defense(d, threat) for d in strength.defenses(snap) if there(d.position)
        )
        self.home_ours = ours

    @property
    def home_holds(self) -> bool:
        """What is at our base (queens, defenses, the army there) is home_holds_at x the
        enemy there: the army need not come back."""
        return self.home_ours >= self.cfg.home_holds_at * self.home_theirs

    def _halls(self, units: Any) -> list[Point]:
        return [u.position for u in units if u.is_structure and u.type_name in self.townhalls]

    def _near(
        self, halls: list[Point], enemies: Any, strength: Strength, non_army: frozenset[str]
    ) -> list[UnitView]:
        """The enemy army within home_radius of these townhalls."""
        r = self.cfg.home_radius
        return [
            e
            for e in enemies
            if strength.counts(e, non_army) and any(distance(e.position, h) <= r for h in halls)
        ]

    def _threat_near(self, halls: list[Point], snap: Snapshot, strength: Strength) -> float:
        near = self._near(halls, snap.enemies, strength, snap.enemy_non_army)
        return sum(strength.of(e) for e in near)

    @staticmethod
    def _middle(units: list[UnitView]) -> Point | None:
        if not units:
            return None
        return (
            sum(u.position[0] for u in units) / len(units),
            sum(u.position[1] for u in units) / len(units),
        )

    # ------------------------------------------------------------ the step

    def step(
        self, snap: Snapshot, strength: Strength, research: Mapping[str, float]
    ) -> tuple[str, str] | None:
        """The plan after this evaluation: (kind, words) to say, or None. `research`: upgrade
        -> its research time (game data)."""
        if not self.phases:
            return None
        self._weigh(snap, strength)
        self._note_research(snap)
        line = (
            self._advance(snap) or self._warnings(snap, strength) or self._countdown(snap, research)
        )
        self.screen = self._screen(snap, research)
        self.markers = self._markers()
        if line is not None:
            self.said.append((round(snap.time, 1), *line))
        return line

    def _note_research(self, snap: Snapshot) -> None:
        """When each upgrade the plan waits for was first seen being researched (its order:
        research_abilities, from the game data)."""
        if not self._wanted_upgrades or not self.research_abilities:
            return
        for u in snap.own.values():
            if not u.is_structure:
                continue
            for o in u.orders:
                item = self.research_abilities.get(o.ability_id)
                if item in self._wanted_upgrades and item not in self._research:
                    self._research[item] = snap.time

    def _advance(self, snap: Snapshot) -> tuple[str, str] | None:
        if self.at + 1 >= len(self.phases):
            return None
        nxt = self.phases[self.at + 1]
        if not all(self.met(n, snap) for n in nxt.when):
            return None
        if self._rushed(nxt, snap):
            return None  # the scout said "先守"
        if nxt.posture == "attack" and self.theirs > 0:
            line = self._hold()
            if line is not None or self.held:
                return line
        self.at += 1
        self.held = False
        self.started_at = snap.time
        self.peak = self.ours
        return ("phase", self.phase_words(nxt))

    def _rushed(self, phase: Phase, snap: Snapshot) -> bool:
        """A harass or an attack waits while the scout's rush read holds, unless ours are
        clearly ahead of an army we saw (none seen: not ahead)."""
        ahead = self.seen and self.ratio >= self.cfg.early_above
        return phase.posture != "defend" and snap.time < self.rush_until and not ahead

    def _hold(self) -> tuple[str, str] | None:
        """The next phase is an attack and our army is short: held (said once), until ours
        reach hold_below + hysteresis x theirs."""
        c = self.cfg
        line_at = c.hold_below + (c.hysteresis if self.held else 0.0)
        if self.ratio >= line_at:
            self.held = False
            return None
        if self.held:
            return None
        self.held = True
        return ("hold", self.messages.reminder("plan_hold"))

    def _warnings(self, snap: Snapshot, strength: Strength) -> tuple[str, str] | None:
        c, now = self.cfg, snap.time
        posture = self.phase.posture
        if posture == "attack":
            self.peak = max(self.peak, self.ours)
            lost = self.ours < c.lost_share * self.peak
            losing = self.theirs > 0 and self.ratio < c.retreat_below
            if now - self.started_at >= FALL_BACK_AFTER_S and (lost or losing):
                line = self._warn("fall_back", now)
                if line is not None:
                    return line
        halls = self._halls(snap.own.values())
        if halls and self.home_theirs >= c.min_threat:
            army = [u for u in snap.own.values() if strength.army(u, snap.non_army)]
            middle = self._middle(army)
            away = middle is not None and all(distance(middle, h) > c.away_radius for h in halls)
            if away:
                if not self.home_holds:
                    return self._warn("home_away", now)
                # the queens and defenses there hold it: the army need not come back (230)
            elif posture != "attack":
                return self._warn("home_hold", now)
        ally_halls = self._halls(snap.allies)
        if ally_halls and self._threat_near(ally_halls, snap, strength) >= c.min_threat:
            line = self._warn("ally_help", now)
            if line is not None:
                return line
        if posture != "attack":
            allied = [a for a in snap.allies if strength.counts(a, NON_ARMY_TYPES)]
            middle = self._middle(allied)
            bases = [self.points[b] for b in ENEMY_BASES if b in self.points]
            at_base = middle is not None and any(
                distance(middle, b) <= c.ally_radius for b in bases
            )
            if at_base and strength.total(allied, NON_ARMY_TYPES) >= c.min_threat:
                line = self._warn("ally_attack", now)
                if line is not None:
                    return line
            attack_later = any(p.posture == "attack" for p in self.phases[self.at + 1 :])
            if (
                attack_later
                and self.at not in self._early
                and self.seen
                and self.ratio >= c.early_above
                and snap.supply_army >= c.early_min_army_supply
            ):
                self._early.add(self.at)
                return ("early", self.messages.reminder("plan_early"))
        return None

    def _warn(self, kind: str, now: float) -> tuple[str, str] | None:
        last = self._warned.get(kind)
        if last is not None and now - last < self.cfg.warn_cooldown_s:
            return None
        self._warned[kind] = now
        return (kind, self.messages.reminder(f"plan_{kind}"))

    def _countdown(self, snap: Snapshot, research: Mapping[str, float]) -> tuple[str, str] | None:
        if self.at + 1 >= len(self.phases) or self.held:
            return None
        nxt = self.phases[self.at + 1]
        if nxt.index in self._counted or nxt.posture == "defend" or self._rushed(nxt, snap):
            return None  # "再30秒防守" tells nothing (simtest 2026-11-26): harass and attack only
        eta = self.eta(nxt, snap, research)
        if eta is None or eta <= 0 or eta > self.cfg.countdown_s:
            return None
        self._counted.add(nxt.index)
        waits = [
            self.name_of(n.item) for n in nxt.when if n.kind == "upgrade" and not self.met(n, snap)
        ]
        words = self.messages.reminder("plan_soon").format(
            seconds=max(1, round(eta / 5.0) * 5) if eta >= 5 else round(eta),
            posture=self.posture_words(nxt.posture),
        )
        if waits:
            words += self.messages.reminder("plan_soon_wait").format(
                what=self.messages.joined(waits, pause=True)
            )
        return ("countdown", words)

    # ------------------------------------------------------------ the words

    def posture_words(self, posture: str) -> str:
        return self.messages.reminder(f"plan_posture_{posture}")

    def squad_words(self, squad: Squad) -> str:
        if squad.say:
            return squad.say
        who = (
            self.messages.reminder("plan_rest")
            if squad.rest
            else self.messages.joined(
                [self.messages.many(n, self.name_of(u)) for u, n in squad.units], pause=True
            )
        )
        return f"{who}{self.messages.reminder(f'plan_to_{squad.target}')}"

    def phase_words(self, phase: Phase) -> str:
        squads = self.messages.joined([self.squad_words(s) for s in phase.squads])
        return f"{phase.say}{self.messages.colon}{squads}" if squads else phase.say

    # ------------------------------------------------------------ the screen

    def when_text(self, phase: Phase) -> str:
        parts = []
        for n in phase.when:
            if n.kind == "time":
                s = round(n.value)
                parts.append(f"{s // 60}:{s % 60:02d}")
            elif n.kind == "supply":
                parts.append(f"@{n.value:g}")
            elif n.kind == "army_supply":
                parts.append(f"army {n.value:g}")
            elif n.kind == "upgrade":
                parts.append(self.label_of(n.item))
            else:
                parts.append(f"{n.value:g} {self.label_of(n.item)}")
        return " + ".join(parts)

    def _screen(self, snap: Snapshot, research: Mapping[str, float]) -> str:
        phase = self.phase
        text = f"PLAN: {phase.posture.upper()} ({phase.label})"
        if self.at + 1 < len(self.phases):
            nxt = self.phases[self.at + 1]
            text += f" -> {nxt.posture.upper()} at {self.when_text(nxt)}"
            eta = self.eta(nxt, snap, research)
            if eta is not None and eta > 0:
                s = round(eta)
                text += f" ({s // 60}:{s % 60:02d})"
            if self.held:
                text += f"  HOLD: army {self.ratio:.1f}x theirs"
        if self.seen:  # AA: theirs that can shoot our air army (deviation 305)
            aa = " AA" if self.air_only else ""
            text += f"  [{self.ours:.0f} vs {self.theirs:.0f}{aa}]"
        if self.home_theirs >= self.cfg.min_threat:  # home is attacked: the fight there
            text += f"  HOME {self.home_ours:.0f} vs {self.home_theirs:.0f}"
        return text

    def _markers(self) -> tuple[Marker, ...]:
        out = []
        for s in self.phase.squads:
            p = self.points.get(s.target)
            if p is None:
                continue
            out.append(Marker(p, f"{s.name} -> {s.target}"))
        return tuple(out)
