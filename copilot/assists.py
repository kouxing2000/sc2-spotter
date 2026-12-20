"""The assists that can be switched before a game (Steven, 2026-11-24, asking for the switches
of the assists in the start menu: "把各种辅助技能的开关放在开始菜单里面"): each micro behavior
on/off, each auto-macro behavior off/remind/auto, and the coach and auto_group on/off.

`copilot play --assist auto_gas=off` sets one (repeatable, or a comma list: `--assist
gas=off,join=off`; the chat word works as the name). The start window (copilot/gui.py) shows
them and the flag. In game the chat words still switch
them (!gas auto, !join on...); auto_group is the exception: started off, `!group on` cannot
turn it on (the game starts without the feature layer it needs).

The list comes from the code, not a hand list: the behaviors each race's pipeline builds
(copilot.micro.registry.build_behaviors with that race's config), with their starting values.
A new behavior shows up here (and in the window) once it is built and has its config:

  micro    behaviors.<id>.enabled                    (BehaviorsConfig, config/default.yaml)
  macro    macro.<id>.mode                           (MacroConfig), or a MacroBehaviorConfig
           races.<race>.<id>.mode                    field of the race's settings (SETTINGS)
  general  coach.enabled, auto_group.enabled         (not behaviors: !coach, !group)
           reinforce.mode                            off / remind / auto, as a macro one (the
                                                     Computer's reinforcements: !reinforce;
                                                     MODED_GENERAL, deviation 264)
           coach.<rule>.enabled                      the coach's rules switched on their own
                                                     (copilot/control/switches.py COACH_SWITCHES:
                                                     !plan, !scout, !afford, !more, !gasmore,
                                                     !skip, !upgrade)
  number   auto_group.group, .exclude_group,         the control groups auto_group uses
           .buildings_group                          (GROUP_NUMBERS: army_group=3, exclude_group=
                                                     none...): 0-9 but temp_group (9, the
                                                     copilot's), all different (`clashes`)
  choice   reinforce.percent                         how much (reinforce_percent: 50|70|100|120|
                                                     150, REINFORCE_PERCENTS; with the coach's)
           voice.chat                                which of the coach's lines go to the team
                                                     chat too (chat: steps|all|off; with the
                                                     coach's: deviations 344, 346)
           behaviors.scout_run.after, hotkeys.scout  one of a list (CHOICES; 2026-12-07, "make
                                                     this configurable in option page"): what a
                                                     scout does after its route (scout_after=
                                                     home|watch|loop) and the scout key
                                                     (scout_key=ctrl+e|f13|...|off; off: no
                                                     key)

The numbers (Steven, 2026-11-29: "自动编队是编到哪一队，是用我的默认的 2，还是用用户可以指定的
别的数字") and the choices are no switch: no chat word changes them in game, `all=off` leaves
them.

An assist built for every race is shared; one built for some races only is those races' own
(Terran auto_repair, Protoss auto_chrono, Zerg auto_inject / auto_queens / auto_creep; of the
coach's rules production_more, which Zerg's coach does not have: coach_rule_applies).
"""  # noqa: RUF002 (his words, with their full-width commas)

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, get_args

from copilot.config import (
    RACE_NAMES,
    RANDOM,
    SCOUT_AFTER,
    MacroBehaviorConfig,
    VoiceConfig,
    with_overrides,
)
from copilot.control.chat import BEHAVIOR_WORDS, COACH_WORDS, MACRO_WORDS, MODES
from copilot.control.names import first_words, shared_first
from copilot.control.switches import COACH_SWITCHES, coach_rule_applies

if TYPE_CHECKING:
    from copilot.config import Config

ON, OFF = "on", "off"
ALL = "all"  # --assist all=off: every assist off (the copilot does nothing)
SWITCH = (OFF, ON)
MICRO, MACRO, GENERAL, NUMBER, CHOICE = "micro", "macro", "general", "number", "choice"
NONE = "none"  # a group number not wanted: the config's null (exclude_group)
# (id, its key in the config, chat word): the switches that are not behaviors: the coach, its
# rules switched on their own (deviation 190), auto_group
GENERAL_SWITCHES = (
    ("coach", ("coach", "enabled"), "coach"),
    *(
        (rule, ("coach", *path, "enabled"), first_words(COACH_WORDS)[rule])
        for rule, path in COACH_SWITCHES.items()
    ),
    ("auto_group", ("auto_group", "enabled"), "group"),
    # production buildings into group 4 (2026-11-29): no chat word, it is set at the start only
    # (raw_affects_selection; copilot/control/auto_group.py)
    ("auto_group_buildings", ("auto_group", "buildings"), None),
)
# (id, its key in the config): the control groups auto_group uses (2026-11-29). The id is not
# `group`: that is auto_group's chat word (--assist group=off)
GROUP_NUMBERS = (
    ("army_group", ("auto_group", "group")),  # new army goes here
    ("exclude_group", ("auto_group", "exclude_group")),  # yours: kept out of army_group
    ("buildings_group", ("auto_group", "buildings_group")),  # with auto_group_buildings on
)
# (id, its key in the config, chat word): off / remind / auto like a macro behavior, but no
# behavior: the Computer's reinforcements (copilot/reinforce.py, deviation 264). The window and
# the READMEs show it with the coach (English words only, as every command: 2026-12-14)
MODED_GENERAL = (("reinforce", ("reinforce", "mode"), "reinforce"),)
MODED_GENERAL_IDS = frozenset(i for i, _, _ in MODED_GENERAL)
# How much the Computer gets, a percent of your army (Steven, 2026-12-14: "可以让用户选是 70%、
# 100% 还是 120%"): one of a list, beside reinforce in the coach's block (COACH_CHOICE_IDS);
# `!reinforce N` takes any N in game
REINFORCE_PERCENTS = ("50", "70", "100", "120", "150")
# Which of the coach's lines also go to the team chat (deviation 344; Steven, 2026-12-16: "也精
# 简"): steps (the build's steps and the plan's calls: voice.chat_rules), all, off. In the
# window with the coach's since deviation 346; no chat word
CHAT_MODES: tuple[str, ...] = get_args(VoiceConfig.model_fields["chat"].annotation)
COACH_CHOICES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("reinforce_percent", ("reinforce", "percent"), REINFORCE_PERCENTS),
    ("chat", ("voice", "chat"), CHAT_MODES),
)
COACH_CHOICE_IDS = frozenset(i for i, _, _ in COACH_CHOICES)
MAY_BE_NONE = ("exclude_group",)  # none: no group kept out (buildings: its switch turns it off)
# The scout key's choices in the start window (2026-12-07; Steven: "F9 is okay, make the key
# configurable"). F9 alone opens SC2's achievements panel (his test), so Ctrl+F9 ("加组合键
# Ctrl+F9"; deviation 214); SC2 opened it for Ctrl+F9 too, so Ctrl+E (2026-12-08, "other
# combined key, like ctrl+e?"; deviation 217: docs/manual-test.md asks him to check SC2 does
# nothing with it); F13-F16 SC2 never binds. Any hotkey config.hotkey_name takes works from a
# --config file. A remembered f9 or ctrl+f9 (start-last.json) is not a choice any more: the
# window starts on the default.
SCOUT_KEYS = ("ctrl+e", "f13", "f14", "f15", "f16")
# (id, its key in the config, its choices): one of a list (CHOICE)
CHOICES: tuple[tuple[str, tuple[str, ...], tuple[str, ...]], ...] = (
    ("scout_after", ("behaviors", "scout_run", "after"), SCOUT_AFTER),
    ("scout_key", ("hotkeys", "scout"), (*SCOUT_KEYS, OFF)),
)
OFF_IS_NONE = frozenset({"scout_key"})  # its `off` is the config's null (chat's is "off")


@dataclass(frozen=True)
class Assist:
    id: str  # the behavior id (auto_gas), or coach / auto_group
    kind: str  # MICRO | MACRO | GENERAL
    path: tuple[str, ...]  # its key in the config: ("macro", "auto_gas", "mode")
    races: tuple[str, ...]  # the races that have it (all of RACE_NAMES: shared)
    defaults: Mapping[str, str]  # race -> its value when a game as that race starts
    base: str  # the value at `path` before any race's overrides (random's default)
    word: str | None  # the chat word: "gas" for !gas off|remind|auto
    names: Mapping[str, str]  # race -> the voice's name for it (config/messages.zh.yaml)
    # NUMBER: the groups it takes ("0".."8", maybe "none"); CHOICE: its list (home|watch|loop)
    choices: tuple[str, ...] = ()

    @property
    def values(self) -> tuple[str, ...]:
        if self.kind in (NUMBER, CHOICE):
            return self.choices
        return MODES if self.kind == MACRO else SWITCH

    def takes(self) -> str:
        """Its values in short: "off|remind|auto", "0-8", "0-8|none", "home|watch|loop"."""
        if self.kind != NUMBER:
            return "|".join(self.values)
        digits = sorted(int(v) for v in self.values if v.isdigit())
        runs: list[list[int]] = []
        for d in digits:
            if runs and d == runs[-1][-1] + 1:
                runs[-1].append(d)
            else:
                runs.append([d])
        text = ",".join(f"{r[0]}-{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs)
        return f"{text}|{NONE}" if NONE in self.values else text

    @property
    def shared(self) -> bool:
        return set(self.races) == set(RACE_NAMES)

    def default(self, race: str) -> str:
        """Its value at the start of a game as `race`; random: the config's shared value."""
        return self.defaults.get(race, self.base)

    def name(self, race: str) -> str:
        """The voice's name ("自动采气"): the race's, else the shared file's, else its own race's,
        else the id."""
        own = next((self.names[r] for r in self.races if self.names.get(r)), "")
        return self.names.get(race) or self.names.get(RANDOM) or own or self.id

    def chat(self) -> str:
        """In game: `!gas off|remind|auto`."""
        return f"!{self.word} {'|'.join(self.values)}" if self.word else ""


@dataclass(frozen=True)
class Catalog:
    """Every assist, in the window's order: micro, macro (the shared ones, then each race's own
    in RACE_NAMES order), general."""

    assists: tuple[Assist, ...]
    language: str = "zh"  # the language of the names (catalog's `language`)

    def by_id(self) -> dict[str, Assist]:
        return {a.id: a for a in self.assists}

    def for_race(self, race: str) -> list[Assist]:
        """The assists a game as `race` has; random: every one (SC2 may give any race)."""
        return [a for a in self.assists if race == RANDOM or race in a.races]

    def own(self, race: str) -> list[Assist]:
        """Only `race` has these (and maybe another race, not all)."""
        return [a for a in self.assists if not a.shared and race in a.races]

    def shared(self) -> list[Assist]:
        return [a for a in self.assists if a.shared]

    def find(self, name: str) -> Assist:
        """By id or chat word (auto_gas, gas)."""
        key = name.strip().lower()
        for a in self.assists:
            if key in (a.id, a.word):
                return a
        known = ", ".join(a.id for a in self.assists)
        raise ValueError(f"--assist {name}: no such assist; one of {known}")

    def resolve(self, values: Mapping[str, str]) -> dict[str, str]:
        """{name or chat word: value} -> {id: value}, each value checked (ValueError). `all`
        sets every assist (only `off`, the one value they all take: the copilot does nothing;
        2026-11-25, its value measured with it on and off); a later name still changes one."""
        out: dict[str, str] = {}
        for name, value in values.items():
            if name.strip().lower() == ALL:
                if value.strip().lower() != OFF:
                    raise ValueError(f"--assist all={value}: all takes only off")
                out.update({a.id: OFF for a in self.assists if a.kind not in (NUMBER, CHOICE)})
                continue
            a = self.find(name)
            v = value.strip().lower()
            if v not in a.values:
                if a.kind == NUMBER:
                    raise ValueError(
                        f"--assist {name}={value}: {a.id} takes {a.takes()} (a control group; "
                        f"the one left out is the spotter's, auto_group.temp_group)"
                    )
                raise ValueError(f"--assist {name}={value}: {a.id} takes {' | '.join(a.values)}")
            out[a.id] = v
        return out

    def clashes(self, values: Mapping[str, str], race: str) -> list[tuple[str, str, str]]:
        """The control groups two numbers share with these values (ids) over the race's start:
        [(first id, second id, number)]. The config refuses them (AutoGroupConfig); the window
        offers none of them, --assist says so."""
        seen: dict[str, str] = {}  # number -> the id that has it
        out: list[tuple[str, str, str]] = []
        for a in self.for_race(race):
            if a.kind != NUMBER:
                continue
            value = values.get(a.id, a.default(race))
            if value == NONE:
                continue
            if value in seen:
                out.append((seen[value], a.id, value))
            else:
                seen[value] = a.id
        return out

    def numbers(self) -> list[Assist]:
        return [a for a in self.assists if a.kind == NUMBER]

    def choices(self) -> list[Assist]:
        return [a for a in self.assists if a.kind == CHOICE]

    def changed(self, values: Mapping[str, str], race: str) -> dict[str, str]:
        """The values (ids) that differ from a game as `race`'s start, in catalog order; ids
        the race does not have are left out (random has them all)."""
        mine = {a.id: a for a in self.for_race(race)}
        return {
            i: values[i]
            for i in mine
            if i in values and values[i] in mine[i].values and values[i] != mine[i].default(race)
        }

    def overrides(self, cfg: Config, values: Mapping[str, str]) -> dict[str, Any]:
        """The config changes that start the game with these values (ids or chat words). A
        shared default a race's file replaces (config/races/<race>.yaml `macro:` or
        `behaviors:`) is set there too, so the value holds for every race."""
        changes: dict[str, Any] = {}
        resolved = self.resolve(values)
        for first, second, number in self.clashes(resolved, cfg.game.race):
            given = [i for i in (first, second) if i in resolved] or [second]
            raise ValueError(
                f"--assist {given[-1]}={number}: {first} and {second} would both be group "
                f"{number}; army_group, exclude_group and buildings_group need different groups"
            )
        for assist_id, value in resolved.items():
            a = self.by_id()[assist_id]
            setting: str | bool | int | None
            if a.kind == NUMBER:
                setting = None if value == NONE else int(value)
            elif a.kind == CHOICE:
                setting = None if value == OFF and a.id in OFF_IS_NONE else value
            else:
                setting = value if a.kind == MACRO else value == ON
            _put(changes, a.path, setting)
            section, key = a.path[0], a.path[-1]
            if section in ("behaviors", "macro"):
                owner = a.path[1]  # the behavior's id (scout_after: scout_run's `after`)
                for race_name, race in cfg.races.items():
                    if key in getattr(race, section).get(owner, {}):
                        _put(changes, ("races", race_name, section, owner, key), setting)
        return changes

    def apply(self, cfg: Config, values: Mapping[str, str]) -> Config:
        changes = self.overrides(cfg, values)
        return with_overrides(cfg, changes) if changes else cfg


def _put(tree: dict[str, Any], path: Sequence[str], value: object) -> None:
    for key in path[:-1]:
        tree = tree.setdefault(key, {})
    tree[path[-1]] = value


def _get(cfg: Config, path: Sequence[str]) -> object:
    node: Any = cfg
    for key in path:
        node = node[key] if isinstance(node, Mapping) else getattr(node, key)
    return node


def _text(value: object) -> str:
    if isinstance(value, bool):
        return ON if value else OFF
    return NONE if value is None else str(value)


def _choice_text(value: object) -> str:
    """A CHOICE's value: the config's null is `off` (no scout key)."""
    return OFF if value is None else str(value)


def group_choices(cfg: Config, assist_id: str, base: str) -> tuple[str, ...]:
    """The groups a number takes: 0-9 but temp_group (the copilot's: it holds your selection
    for a moment), and none where the config takes null for it (or has it so)."""
    digits = tuple(str(n) for n in range(10) if n != cfg.auto_group.temp_group)
    return (*digits, NONE) if assist_id in MAY_BE_NONE or base == NONE else digits


def macro_path(cfg: Config, race: str, assist_id: str) -> tuple[str, ...] | None:
    """Where a macro behavior's mode is: the shared macro section, else the race's settings."""
    if assist_id in type(cfg.macro).model_fields:
        return ("macro", assist_id, "mode")
    settings = cfg.races.get(race)
    if isinstance(getattr(settings, assist_id, None), MacroBehaviorConfig):
        return ("races", race, assist_id, "mode")
    return None


def catalog(cfg: Config, language: str | None = None) -> Catalog:
    """The assists of each race's game with this config (each race's behaviors are built once:
    about 25 ms for the three)."""
    from copilot.coach.messages import load_messages
    from copilot.control.switches import BEHAVIOR_IDS, MACRO_IDS
    from copilot.micro.base import ModedBehavior
    from copilot.micro.registry import build_behaviors
    from copilot.races import get_race

    found: dict[str, dict[str, Any]] = {}  # id -> kind, path, word, defaults, names, order
    words = language or cfg.game.language  # the names' language (the window's choice)
    shared_names = load_messages(language=words).names
    general: dict[str, dict[str, str]] = {i: {} for i, _, _ in GENERAL_SWITCHES}  # race -> value
    numbers: dict[str, dict[str, str]] = {i: {} for i, _ in GROUP_NUMBERS}  # race -> value
    chosen: dict[str, dict[str, str]] = {i: {} for i, _, _ in CHOICES}  # race -> value
    for race in RACE_NAMES:
        race_cfg = with_overrides(cfg, {"game": {"race": race}}).for_race()
        settings = race_cfg.races.get(race)
        suggest = settings.suggest if settings is not None else {}
        for assist_id, key, _ in GENERAL_SWITCHES:
            if assist_id not in COACH_SWITCHES or coach_rule_applies(assist_id, suggest):
                general[assist_id][race] = _text(_get(race_cfg, key))
        for assist_id, key in GROUP_NUMBERS:
            numbers[assist_id][race] = _text(_get(race_cfg, key))
        for assist_id, key, _ in CHOICES:
            chosen[assist_id][race] = _choice_text(_get(race_cfg, key))
        profile = get_race(race)
        names = load_messages(race=race, language=words).names
        macro_word = first_words({**MACRO_WORDS, **profile.chat_words})
        micro_word = first_words(BEHAVIOR_WORDS)
        for behavior in build_behaviors(race_cfg, profile).values():
            path: tuple[str, ...] | None
            value: str
            if isinstance(behavior, ModedBehavior):
                kind, path = MACRO, macro_path(race_cfg, race, behavior.id)
                value = behavior.macro_cfg.mode
                word = macro_word.get(behavior.id)
            else:
                switch = race_cfg.behaviors.by_id().get(behavior.id)
                kind = MICRO
                path = ("behaviors", behavior.id, "enabled") if switch is not None else None
                value = _text(switch.enabled) if switch is not None else OFF
                word = micro_word.get(behavior.id)
            if path is None:  # no config to switch it with (tests/test_assists.py catches it)
                continue
            entry = found.setdefault(
                behavior.id,
                {"kind": kind, "path": path, "word": word, "defaults": {}, "names": {}},
            )
            entry["defaults"][race] = value
            entry["names"][race] = names.get(behavior.id, "")
    # the usual order (!status, the overlay), then the others as built (priority)
    micro = shared_first((i for i in found if found[i]["kind"] == MICRO), BEHAVIOR_IDS)
    macro = shared_first((i for i in found if found[i]["kind"] == MACRO), MACRO_IDS)
    every = [i for i in micro + macro if len(found[i]["defaults"]) == len(RACE_NAMES)]
    ordered = list(every)
    for race in RACE_NAMES:  # then each race's own (one some races have: its first race's)
        ordered += [
            i
            for i in micro + macro
            if i not in every and next(r for r in RACE_NAMES if r in found[i]["defaults"]) == race
        ]
    assists = [
        Assist(
            id=i,
            kind=found[i]["kind"],
            path=found[i]["path"],
            races=tuple(r for r in RACE_NAMES if r in found[i]["defaults"]),
            defaults=found[i]["defaults"],
            base=_text(_get(cfg, found[i]["path"])),
            word=found[i]["word"],
            names={**found[i]["names"], RANDOM: shared_names.get(i, "")},
        )
        for i in ordered
    ]
    for assist_id, key, word in GENERAL_SWITCHES:
        assists.append(
            Assist(
                id=assist_id,
                kind=GENERAL,
                path=key,
                races=tuple(r for r in RACE_NAMES if r in general[assist_id]),
                defaults=general[assist_id],
                base=_text(_get(cfg, key)),
                word=word,
                names={RANDOM: shared_names.get(assist_id, "")},
            )
        )
    for assist_id, key, word in MODED_GENERAL:
        assists.append(
            Assist(
                id=assist_id,
                kind=MACRO,
                path=key,
                races=tuple(RACE_NAMES),
                defaults={r: str(_get(cfg, key)) for r in RACE_NAMES},
                base=str(_get(cfg, key)),
                word=word,
                names={RANDOM: shared_names.get(assist_id, "")},
            )
        )
    for assist_id, key, values in COACH_CHOICES:  # after the one they belong to
        base = _choice_text(_get(cfg, key))
        assists.append(
            Assist(
                id=assist_id,
                kind=CHOICE,
                path=key,
                races=tuple(RACE_NAMES),
                defaults={r: base for r in RACE_NAMES},
                base=base,
                word=None,  # set before the game; !reinforce N for once
                names={RANDOM: shared_names.get(assist_id, "")},
                choices=values if base in values else (*values, base),
            )
        )
    for assist_id, key in GROUP_NUMBERS:
        base = _text(_get(cfg, key))
        assists.append(
            Assist(
                id=assist_id,
                kind=NUMBER,
                path=key,
                races=tuple(RACE_NAMES),
                defaults=numbers[assist_id],
                base=base,
                word=None,  # no chat word: !group turns the grouping off and on, not these
                names={RANDOM: shared_names.get(assist_id, "")},
                choices=group_choices(cfg, assist_id, base),
            )
        )
    for assist_id, key, values in CHOICES:
        base = _choice_text(_get(cfg, key))
        assists.append(
            Assist(
                id=assist_id,
                kind=CHOICE,
                path=key,
                races=tuple(RACE_NAMES),
                defaults=chosen[assist_id],
                base=base,
                word=None,  # set before the game: no chat word
                names={RANDOM: shared_names.get(assist_id, "")},
                # with the config's own value when a --config file gave another (key "g")
                choices=values if base in values else (*values, base),
            )
        )
    return Catalog(tuple(assists), language=words)


def differences(cfg: Config, race: str) -> dict[str, str]:
    """The assists a game as `race` started with that differ from the shipped config
    (config/default.yaml and the race's file, without --config or --assist): runs/index.jsonl
    keeps them with the game (copilot/telemetry/runs.py)."""
    from copilot.config import load_config

    shipped = catalog(load_config()).by_id()
    return {
        a.id: a.default(race)
        for a in catalog(cfg).for_race(race)
        if a.id in shipped and a.default(race) != shipped[a.id].default(race)
    }


def parse(texts: Iterable[str]) -> dict[str, str]:
    """`--assist` values ("auto_gas=off", "gas=off,join=off") -> {name: value}; a later one
    wins. Names and values are checked by Catalog.resolve."""
    out: dict[str, str] = {}
    for text in texts:
        for part in text.split(","):
            if not part.strip():
                continue
            name, sep, value = part.partition("=")
            if not sep or not name.strip() or not value.strip():
                raise ValueError(f"--assist {part.strip()!r}: write NAME=VALUE, e.g. auto_gas=off")
            out[name.strip().lower()] = value.strip().lower()
    return out


def argv(values: Mapping[str, str]) -> list[str]:
    """The `copilot play` flags for these values: --assist id=value, one each."""
    return [a for i, v in values.items() for a in ("--assist", f"{i}={v}")]


def describe(values: Mapping[str, str]) -> str:
    """ "auto_gas off, auto_join off" (ASCII: the console and the game's log)."""
    return ", ".join(f"{i} {v}" for i, v in values.items())
