# Architecture

How SC2 Spotter's code fits together, for contributors. Setup, the checks and the rules for the code are in [CONTRIBUTING.md](../CONTRIBUTING.md); what each assist does for a player is in [features.md](features.md).

The command is `copilot`, and so is the Python package. The bot side is built on [burnysc2](https://github.com/BurnySc2/python-sc2) (`import sc2`), Blizzard's bot API through python-sc2. Everything runs in one process next to a local StarCraft II that python-sc2 starts.

## The big picture

```
copilot play / the start window
  └─ runner.py        preflight, game lock, run folder, starts SC2 and hosts the game
       └─ bot.py      CopilotBot(BotAI): every step builds a Snapshot, then
            ├─ pipeline.py   Copilot.step(snapshot): pure Python, no awaits
            │    intent → controls → leases → behaviors → coach → reinforcements → commands
            ├─ teammate/     the spotter's own teammate (player 2), when there is one
            ├─ overlay/      circles, labels and status lines drawn with SC2's debug draw
            └─ awaited requests after the step: commands sent, placement queries, chat, spawns
```

The player and the spotter control the same units. The spotter takes a unit only for a moment (a *lease*), and the player's next order to that unit takes it back at once.

## Module map

Line counts are rounded; the biggest modules are marked.

### Running a game

| Module | What it does |
| --- | --- |
| `main.py` (1,200) | The `copilot` command line: every subcommand. It dispatches the test commands into `scenarios/`. |
| `runner.py` | Launches a game: preflight, the game lock, the run folder under `runs/`, hosting SC2 (so that `!restart` can play again on the same SC2), the end of the game and the post-game summary. |
| `bot.py` | `CopilotBot(BotAI)`: builds the Snapshot, runs the pipeline and the teammate, draws the overlay, then sends what the step queued. It decides nothing. |
| `pipeline.py` (870) | `Copilot.step`: the per-step flow below, without burnysc2. |
| `snapshot.py` (1,000) | `SnapshotBuilder` turns burnysc2's state into a read-only `Snapshot`: own units by tag, enemies, allies, effects, the observed commands and errors, the chat, the selection. |
| `preflight.py` | Checks that SC2, its `Maps` folder and Simple64 are where burnysc2 looks, and compares burnysc2's ids with the game's `stableid.json`. |
| `game_lock.py` | Game slots across worktrees: two for unattended games; a game a person plays takes them all. No slot: exit code 4. |
| `wall_limit.py` | The 4-minute limit of one unattended test (`limits.max_wall_s`). |
| `no_sc2.py` | Stops any process started by pytest from starting SC2. |
| `compat.py` | Every place that reaches into burnysc2's private parts, and ids newer than its enums. |
| `ids.py`, `unit_forms.py` | burnysc2's ids against the game's own list (`data/stableid-98745.json`); a unit's other forms (a sieged tank, a burrowed roach). |
| `display.py`, `screens.py`, `sc2_window.py`, `console.py` | How SC2 opens for a person's game (windowed, fullscreen, borderless), on which monitor, moving its window there, and the console's QuickEdit mode switched off while a command runs. |

### The spotter's decisions

| Package | What it does |
| --- | --- |
| `intent/` | `IntentDetector`: which units the player commanded since the last step. |
| `lease/` | `LeaseManager` (who may touch which unit, and when), `CommandLedger` (the only way a command reaches the game), the data model (`Lease`, `LeaseRequest`, `Command`). |
| `micro/` | The behavior interface (`base.py`: `Behavior`, `BehaviorBase`, `ModedBehavior`, `Services`), the registry that builds them in priority order (`registry.py`), optional hooks (`hooks.py`), shared helpers (`geometry.py`, `strength.py` for weighing armies, `damage.py`, `fire.py`, `air.py`, `cast.py`, `home.py`) and one module per micro behavior in `micro/behaviors/` (`scout_run.py` is the biggest, 930). |
| `macro/` | The auto-macro behaviors (`idle_worker`, `auto_supply`, `auto_worker`, `auto_gas`, `auto_cancel`, `auto_step`, and Terran's `auto_repair`), each built by the race's `macro` factory or, when every race has it, by the registry; their base (`MacroBase`, the shared `Budget` so that no two spend the same minerals), building placement and where not to build (`placement.py`, `danger.py`), minerals left per base (`bases.py`). |
| `races/` | One `RaceProfile` per race (`races/base.py`): its worker, town halls, gas and supply buildings, aliases, its own macro behaviors and casts, its coach subclass. `get_race()` is the only way the shared code asks about a race. Race files are `terran*.py`, `protoss*.py`, `zerg*.py`. |
| `coach/` | The voice coach: the rules (`rules.py`, 1,180, with `rules_build.py`, `rules_production.py`, `rules_supply.py`, `rules_skip.py`, `rules_pause.py`, `rules_lost.py`), the build orders (`library.py`, `build_tracker.py`, `build_check.py`), the battle plan (`plan.py`), scouting reminders (`scout.py`), spending, upgrades and the key path (`spend.py`, `upgrades.py`, `key_path.py`), the game data read at the start (`facts.py`), the voice queue (`voice.py`) and the words (`messages.py`). It only talks; it never commands. |
| `control/` | The switches (`switches.py`, `names.py`: every id and chat word written once), chat commands (`chat.py`), global hotkeys with pynput (`hotkeys.py`), applying them each step (`commands.py`), `!status` and `!help` (`listing.py`), and `auto_group.py` (control groups). |
| `overlay/` | `draw.py`: a coloured circle and an ASCII label on every leased unit, and the status lines in the top-left corner. |
| `reinforce.py` (1,000) | Reinforcements for the Computer after a won fight (below). |
| `teammate/` | The spotter's teammate, player 2 (below). `teammate.py` (1,900) is the biggest module after the config and the window. |
| `assists.py` | The catalog of every switch a player can set before a game, read from the code and the config; `--assist`, the start window and the README's tables use it. |

### Team games and maps

| Module | What it does |
| --- | --- |
| `teams.py` | Lineups (1v2 ... 3v3), the map a lineup needs, where the enemies start. |
| `team_maps.py`, `mpq.py` | Team maps made in code (`copilot maps make-team`): alliances, and for the teammate shared control, written into the map script of an `.SC2Map` (an MPQ archive). |
| `start_pins.py` | Each team game's start locations, drawn at random at launch and written into a copy of the map (`start_loc` in each player's row: spike S10ac); the replay opens only while that copy is beside it (S10ad). |
| `map_preview.py`, `map_survey.py`, `map_terrain.py` | A map's minimap and start locations for the window; the terrain survey that picks maps one player can hold against several. |

### The start window

| Module | What it does |
| --- | --- |
| `gui.py` (2,700) | `copilot gui`: the Tk window. It runs the game as `python -m copilot.main play ...` in its own process and shows that process's output and summary. |
| `launcher.py` (900) | The choices behind the window (lineup, races, difficulty, map, build, assists, display) and the `copilot play` command they make; the last game's choices in `runs/start-last.json`. |
| `gui_theme.py`, `images.py`, `official_emblems.py`, `app_icon.py`, `ui_text.py` | The look, the race pictures (Blizzard's emblems downloaded only when the user asks), the icon, and the window's words from `config/ui.<language>.yaml`. |

### Records

| Module | What it does |
| --- | --- |
| `telemetry/log.py` | `events.jsonl`, written by a background thread (nothing blocks `on_step`). |
| `telemetry/recorder.py`, `summary.py`, `state.py`, `bases.py` | What the pipeline records each step, and the post-game summary: how often each behavior took units and how often the player took them back (the override rate), lease lengths, `on_step` time against its 20 ms budget, supply blocks, the build's progress. |
| `telemetry/runlog.py` | `copilot.log`: the console's lines and every traceback. |
| `telemetry/runs.py` | `runs/index.jsonl` and `copilot runs`. |
| `telemetry/refusals.py` | Commands the game refused, against the expected ones in `config/refusals.yaml`. |
| `telemetry/prune.py` (920) | Old replays, map copies and test runs out of `runs/`. |

### Configuration

| Module | What it does |
| --- | --- |
| `config.py` (2,740) | Every config section as a strict pydantic model, the loader and the merge rules (below). Unit, ability, upgrade and effect names are checked against burnysc2 at load time. |

## One step

`CopilotBot.on_step` builds a `Snapshot` and calls `Copilot.step`. The stages run in this order, so that the player's orders are handled before any new takeover:

1. **Answers.** The ledger starts a new frame with SC2's answers to the last step's commands. A unit that cannot take an order is left alone for a while; an order refused for its target goes back to the behavior that sent it.
2. **Intent.** `IntentDetector` finds the units the player commanded:
   - *Signal A*: every raw unit command in the observation carries its unit tags. The bot's own commands come back in the same list, so `CommandLedger.split` removes them first (same unit, same ability, same target, within a few game loops). The rest are the player's.
   - *Signal B*: for a leased unit, its current order against the last one the bot sent it. Changes that happen without the player (arriving, the game auto-acquiring a target) are not take-backs.
   - Selecting units is not a command and never counts.

   `LeaseManager.human_override` ends the leases on those units.
3. **Controls.** Switches queued since the last step, chat commands (`!dodge off`) and hotkeys (`control/commands.py`).
4. **Lease tick.** Leases that are done, timed out, dead or switched off end, and send their restore command. When the master switch has just gone off, no lease survives this frame.
5. **Acquire.** Each switched-on behavior, highest priority first, returns `LeaseRequest`s from `find_triggers`; `LeaseManager.try_acquire` accepts or refuses each. Then the money holds, remind mode (macro behaviors set to remind speak instead of acting), on-screen notices and `auto_group`.
6. **Coach.** The coach's rules, every `coach.interval_s`, each with its own cooldown and priority, put lines on the voice queue and build steps in the chat. Then `reinforce.py` asks or sends after a won fight.
7. **Issue.** For every active lease its behavior's `step` returns a `Command`, and `CommandLedger.issue` sends it, unless the unit has no lease, the player commanded it this frame, or it is the same command as last time.
8. **After.** Telemetry samples, the voice queue pumped (it starts a line with `Popen` and never waits), the spoken lines recorded and sent to the chat.

The pipeline itself never awaits. The bot draws the overlay, steps the teammate, and then makes the awaited requests: the commands the ledger's `BurnySink` queued, placement queries, chat lines, and reinforcement spawns.

In a game a person plays, a behavior that raises an error is switched off for the rest of the game (logged with its traceback, said once) and its leases end; the game goes on (`game.behavior_errors`). Tests and scenarios stop on it instead.

## Taking control and giving it back

`copilot/lease/manager.py` decides; its docstring has every rule. In short:

- Each unit tag is in one state: `FREE`, `LEASED`, `COOLDOWN` or `HUMAN_COOLDOWN`.
- `try_acquire` checks, in order: the unit is ours, alive and can take orders (and is not a worker the player has selected); the master switch and the behavior's switch are on; the unit is not in human cooldown; not in cooldown (emergencies and one-step casts may skip it); the player's last command to it is older than the behavior's `min_human_quiet_ms`; the caps (`lease.max_concurrent`, and `max_fraction` of the army; macro leases have their own cap, `macro_max_concurrent`; a dodge is in neither); a unit leased by another behavior is taken only by a higher priority.
- A lease lasts at most the behavior's `max_duration_s`: a second or two for a dodge, a split or a retreat; longer for joining a fight, a march or a scouting run.
- **Giving back.** When a lease ends because it is done, timed out or switched off, the ledger sends its restore (`prior`: the order the unit had before; `keep`: let it carry on), then the unit cools down (`lease.cooldown_s`). When the player commands the unit, nothing is sent: the player's command is the newest intent, and the unit is left alone for `lease.human_cooldown_s` (3 s, doubling when taken back again and again).
- **Group orders.** An attack-move on the ground to at least `group_order_min_units` units keeps the leases running and becomes the order restored at the end, so a unit dodging a storm finishes the dodge and then follows the attack-move. Any other group order (a right-click, a move, stop) takes the units back like an order to one unit.
- **Kill switch.** `!off` or the front mouse side button turns the master switch off: every lease ends in that frame.
- Workers the player has selected are left alone, so that an open build menu is not closed.

## Configuration

`load_config` (`copilot/config.py`) builds one `Config`:

1. `config/default.yaml`: every section. Each behavior's section is required, and its priority, colour and label live only there. A Python default, where a field has one, equals the YAML's (`tests/test_config_defaults.py`).
2. `config/races/<race>.yaml`, merged under `races.<race>`: the race's settings (a `RaceConfig`, or the race's own subclass, `SETTINGS` in `copilot/races/<race>.py`) and its overrides of the shared `behaviors`, `macro`, `lease` and `autotest` sections, applied for the race played (`Config.for_race`).
3. The player's own settings, `config/user.yaml` (not in git; `config/user.example.yaml` shows how), when it exists and the command reads it: `play`, `gui` and the games it starts, `keytest`, `builds`, `runs`, never the test commands. It is validated on its own first, so a typo is a `SettingsFileError` that names the file and each key (`copilot/main.py` passes it in; tests empty `SC2_COPILOT_USER_CONFIG`, so a test never reads the settings of whoever runs it).
4. An override file, `--config my.yaml`, deep-merged onto all of these.
5. Command-line flags, `--assist id=value` and the start window's choices (`with_overrides`, validated again). Each run folder keeps the result as `config.snapshot.yaml`.

Words are not in `Config`. The coach's lines are `config/messages.<language>.yaml` plus `config/races/<race>.<language>.yaml` (unit and upgrade names); the window's are `config/ui.<language>.yaml`. The two languages, `zh` and `en`, have the same keys and placeholders (`tests/test_languages.py`); `game.language` or `--lang` picks one.

The other files in `config/` belong to the tests: `suites.yaml`, `changed.yaml`, `refusals.yaml`, `simtest.yaml`, and `map_terrain.yaml` (the survey's numbers).

## The teammate

`--teammate` (2v2, 3v3) and the 2v3 / 2v4 lineups give the player an ally that the spotter plays itself, instead of SC2's computer AI.

- SC2 refuses a game with two API clients and Computers ("Only 1v1 is supported when using multiple agents"), so the teammate cannot be a second bot. Instead, the teammate map's script gives player 1 control of player 2's units (one way), turns player 2's own AI off, and lets player 2 spend player 1's money (the teammate does so only above `teammate.borrow_above`). The spotter commands player 2 from the same process.
- `Teammate.step(bot)` runs after the pipeline each step, with its own `CommandLedger` and `BurnySink(ally=True)`. The player cannot select player 2's units (the map deselects them), so every observed command on one is the teammate's own echo, and the spotter's Snapshot leaves those units out.
- The observation shows less for an ally's units: no orders, no harvester counts, no money, no supply. The teammate keeps its own books, and reads its money from two hidden marker units the map gives it (`teammate/bank.py` estimates it on a map without them).
- Decisions: `teammate/plan.py` (what to build next, pure functions) and `teammate/army.py` (`ArmyBrain`, shared with the simulated player of `copilot simtest`). Race differences are in `teammate/kit.py`: Protoss in 2v2, Terran (the defender, tanks behind a bunker) in 2v3 and 2v4.

## Reinforcements

After the player wins a big fight, the Computer usually leaves within a minute. `reinforce.py` gives it one more army: in remind mode the coach asks ("type !reinforce"), in auto mode it sends at once.

- How much: `reinforce.percent` of the player's army value (70% by default), minus the enemy army seen lately. In team games it counts the whole side's army, and each Computer still in the game gets an equal part.
- What and where: the unit types that Computer showed this game, or its race's mix; behind its town hall farthest from the player's army.
- The pipeline decides; the bot spawns the units with `debug_create_unit` after the step. Spawning orders nobody, so it does not go through the `CommandLedger`; it has its own events and summary lines instead.
- Only in games a person plays. Autotest, scenarios (unless one asks), simtest and suites never spawn anything.

## The start window

`copilot gui` (`gui.py`, Tkinter, no extra dependency) shows the choices of `launcher.py`: the players in two cards (our side, the enemy side) with `+` and `×`, the coach's build, the map with its minimap, the display mode and monitor, and an Assists tab built from `assists.py`, so a new assist appears there by itself. **START GAME** runs the same `copilot play ...` command the window shows under **Command**, in its own process with no console; its output goes to `runs/start-gui.log`, which the window polls. The window remembers the last choices in `runs/start-last.json`. Everything a player can choose for a game is in the window, or on the list in `tests/test_window_covers.py` with the reason it is not.

## Where the tests live

| Where | What | Needs SC2 |
| --- | --- | --- |
| `tests/` | pytest unit tests. Fakes in `tests/fakes.py`, `fakes_bot.py`, `fakes_gui.py`. `tests/conftest.py` fails any test that tries to start SC2. Guard tests keep the project consistent: `test_rules_static.py` (the rules a source scan can check), `test_suite_covers.py`, `test_changed.py`, `test_feature_tables.py`, `test_window_covers.py`, `test_languages.py`, `test_config_defaults.py`, `test_build_check.py`. | no |
| `scenarios/` | `copilot scenario NAME`: a small scene laid out with debug commands on Simple64, run unattended and scored. `scenarios/__init__.py` lists them (`INVESTIGATE`: measurements; `YOU`: played by a person). `trials.py` runs a behavior's trials on and off at the same spot; `arena.py` and `together.py` put several in one game start. `synthetic_human.py` orders our units the way a player would, outside the ledger on purpose. | yes |
| `scenarios/simtest.py`, `sim_*.py` | `copilot simtest`: a simulated player follows a build beside the spotter, like a person (reaction time, limited APM, mistakes with `--profile sloppy`), and detectors mark problems. Settings: `config/simtest.yaml`. | yes |
| `copilot/autotest.py` | `copilot autotest`: whole games where the spotter plays alone, each summary checked. | yes |
| `config/suites.yaml`, `scenarios/suite.py`, `changed.py`, `integrate.py` | `copilot suite lean` (before a merge) and the other suites; `--changed` picks the items a change can affect (`config/changed.yaml`); `copilot integrate` merges branches in a temporary worktree and runs the checks there. | yes |
| `spikes/` | `copilot spike sN`: S1–S9, one-off checks of what the API can do (environment, co-control, human-action visibility, overlay, chat, input and voice, performance, teams, selection). Run S1 and S7 after an SC2 patch; S2, S3, S5 and S6 need a person. | yes |
| `copilot/coach/build_check.py`, `scenarios/build_game.py` | `copilot builds --check`: a build file checked without a game, and with `--game` played once. | `--game` only |

Checks that need a person at the keyboard: [manual-testing.md](manual-testing.md).

## Where to add things

### A new assist

A micro behavior (on / off):

1. A module in `copilot/micro/behaviors/<id>.py`: a class on `BehaviorBase` with `find_triggers(snap) -> list[LeaseRequest]`, `step(unit, lease, snap) -> Command | None` and `done(unit, lease, snap) -> bool`. It never sends a command and never touches a lease itself. Whatever it needs from outside (game data, the build's step, other behaviors) it takes in `wire(services)`; optional per-step hooks are in `copilot/micro/hooks.py`.
2. Its section under `behaviors:` in `config/default.yaml` (`enabled`, `priority`, `max_duration_s`, `min_human_quiet_ms`, `restore`, `color`, an ASCII `label` such as `AI-dodge`, and its own settings), and its model in `copilot/config.py`, as a field of `BehaviorsConfig`.
3. Build it in `copilot/micro/registry.py`, add its id and chat word to `MICRO` in `copilot/control/names.py`, and its name to `names:` in both `config/messages.*.yaml`.
4. Its line in `docs/assists.yaml` (English and Chinese), then `uv run copilot docs` to regenerate the README tables.
5. Unit tests in `tests/`, and a scenario in a `config/suites.yaml` lean item whose `covers:` names the id. `tests/test_suite_covers.py`, `test_changed.py` and `test_feature_tables.py` say what is missing.

A macro behavior (off / remind / auto) is the same on `MacroBase` in `copilot/macro/`, with its section under `macro:` and its id in `MACRO`, built by each race's `macro` factory (or by the registry, as `auto_gas` is, when every race has it); in remind mode its `remind(snap)` returns a voice line's key. One that only one race has goes in `copilot/races/<race>_<name>.py`, is built by that race's `macro` factory, has its settings in `config/races/<race>.yaml` and its chat word in the race's `RaceProfile.chat_words`. If it makes sense for every race, put it in the shared code and keep the race differences in the race's profile or config.

### A coach rule

1. A method on `Coach` (or a `rules_<name>.py` module for a larger one) that returns its line, or `None` when it has nothing to say; add it to the `checks` in `Coach._evaluate` (`copilot/coach/rules.py`).
2. A config section under `coach:` in `config/default.yaml` and a model on `CoachRuleConfig` (`enabled`, `cooldown_s`, `priority`, backoff) as a field of `CoachConfig`.
3. Its words under `reminders:` in both `config/messages.zh.yaml` and `config/messages.en.yaml`.
4. If players should switch it in the game, a `CoachRule` in `COACH_RULES` (`copilot/control/names.py`) and a line in `docs/assists.yaml`.
5. Unit tests that step the coach over fake snapshots (see `tests/test_coach*.py`).

### A build

A YAML file in `builds/<race>/`, no Python: see [Adding a build](../CONTRIBUTING.md#adding-a-build).

### A scenario

1. A module in `scenarios/` with `run(cfg, trials=..., **options)`. For a behavior on and off, write a spec for `scenarios/trials.py` (setup, act, measure, verdict) instead of a loop of your own; shared helpers are in `scenarios/common.py`.
2. Register it in `SCENARIOS` in `scenarios/__init__.py`.
3. Put it in a suite in `config/suites.yaml` (lean, nightly, or `investigate` for a measurement), with `covers:`. `tests/test_suite.py` checks that every scenario is somewhere.
4. It must finish within 4 minutes of wall time; prefer adding it to an existing group's game over a game start of its own.

### A voice line

1. Add the key with its words to both `config/messages.zh.yaml` and `config/messages.en.yaml` (under `reminders:` for a coach line), with the same `{placeholders}`. Unit and upgrade names go in `config/races/<race>.zh.yaml` and `<race>.en.yaml`.
2. Say it from the code with `messages.reminder("key")`, as a coach rule's line or through the speaker with a priority.
3. The English words are what an English game says and writes in the chat. Anything drawn on the game screen stays ASCII.

## History

The development log, the spike results and the original specification (all in Chinese) were removed before v0.1.0. They are in git: `git show dev-history:docs/progress.md`, `git show dev-history:docs/spike-results.md`, `git show dev-history:docs/design.md`. Commit messages from before v0.1.0 that cite "deviation N" refer to the log. Spikes S1–S9 are in `spikes/`; the spike results cover those and the team-game spikes S10 and S11, whose scripts are only in that tag.
