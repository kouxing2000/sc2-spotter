# Contributing to SC2 Spotter

Thanks for your interest. Bug reports, fixes, new builds and new assists are all welcome. Everyone taking part is expected to follow the [code of conduct](CODE_OF_CONDUCT.md); what changed in each version is in the [changelog](CHANGELOG.md).

A note on language: the code, the configuration, the [README](README.md) and the user guides ([setup](docs/setup.md), [usage](docs/usage.md), [features](docs/features.md)) are in English, and so are the comments; Chinese appears where it is the subject (voice lines, the Chinese configuration and guides). Issues and pull requests in English or Chinese are both fine.

How the code fits together, and where to add a new assist, coach rule, scenario or voice line: [docs/architecture.md](docs/architecture.md). The checks that need a person at the keyboard: [docs/manual-testing.md](docs/manual-testing.md). The development history before v0.1.0 (a log and the original specification, in Chinese) is kept in git under the `dev-history` tag: `git show dev-history:docs/progress.md`; commit messages from before v0.1.0 that cite "deviation N" refer to that log.

## Setup

The spotter runs on Windows (see [docs/setup.md](docs/setup.md); players install with the one-line `install.ps1`, which gives no Git clone and leaves out the dev tools).

1. Install [uv](https://docs.astral.sh/uv/). It installs Python 3.12 itself.

   If your shell runs inside a packaged Windows app (an MSIX app, such as the Claude desktop app), files it writes under `AppData` are redirected into the app's own folder, where nothing outside the app sees them. Set the user environment variable `UV_PYTHON_INSTALL_DIR` to a folder outside `AppData` first (for example `C:\Users\<you>\.local\share\uv\python`).
2. Clone the repository and install the dependencies, exactly as locked:

   ```powershell
   git clone https://github.com/kouxing2000/sc2-spotter.git
   cd sc2-spotter
   uv sync --locked
   ```

   `pyproject.toml` sets `exclude-newer = "7 days"`, so uv never resolves a release younger than a week. Commit `uv.lock` with any dependency change; CI installs with `uv sync --locked` and fails if the lock is out of date.
3. For the game tests only: install StarCraft II and the Melee map pack (`uv run copilot maps get-melee`; [docs/setup.md](docs/setup.md#maps)), then check with `uv run copilot preflight` (the last line should be `result: READY`). The unit tests do not need the game.

   `uv run copilot preflight --verbose` adds the developers' `dev:` lines. The `ids` line compares burnysc2's ids with the game's list for the installed build: the repo's copy, `data/stableid-<build>.json` (from a Legacy of the Void game), when there is one, else the game's own `stableid.json` (`Documents\StarCraft II\`, rewritten from the last game's data at every start, so after a game on Blizzard's 2010 maps it is another data set). A player sees `[ok]` when every id the spotter uses is the game's (the ones that differ are named in `dev:` only), `[warn]` on a build newer than the repo has a copy for, `[skip]` when the list cannot be read, and `[FAIL]` when an id the spotter uses moved or was renamed: then no game starts, and the fix is the game's id in `copilot/ids.py` (or `copilot/compat.py` for an id newer than burnysc2), not burnysc2's enum. After a patch, save the game's `stableid.json` from a Legacy of the Void game as `data/stableid-<build>.json` ([manual-testing.md](docs/manual-testing.md#after-an-sc2-patch-or-on-a-new-machine)).

## The checks

Run these before every commit; CI runs the same on every push and pull request ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)):

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy copilot spikes scenarios
uv run pytest
```

- pytest runs in four processes (pytest-xdist, one test file per process), about 50 seconds in all. While you work, run only the test files you touch (`uv run pytest tests/test_x.py -n 0`; `-n 0` saves the seconds of starting the processes), and the whole suite once before you commit.
- **No test may start StarCraft II**, not even from a child process: [`tests/conftest.py`](tests/conftest.py) fails any test that tries. Tests that need a game use fakes.
- CI has no StarCraft II: `SC2PATH` points at an empty folder. To run the tests the way CI does:

  ```powershell
  New-Item -ItemType Directory -Force -Path "$PWD\no-sc2" | Out-Null
  $env:SC2PATH = "$PWD\no-sc2"; uv run pytest
  ```

  Tests that need the Melee map pack skip themselves when it is not installed, and say why.
- [`tests/test_rules_static.py`](tests/test_rules_static.py) reads the source and enforces the rules below that can be checked that way.

## The README's feature tables

The tables of switches in [README.md](README.md#features) and [README.zh.md](README.zh.md#功能) are generated from the code ([`copilot/feature_tables.py`](copilot/feature_tables.py)): the names, chat commands, defaults and races come from `copilot.assists.catalog`, and the one-line descriptions from [`docs/assists.yaml`](docs/assists.yaml), in English and Chinese. Only the text between the `<!-- assists:...:start -->` and `<!-- assists:...:end -->` markers is generated; the rest of each README is written by hand.

After adding or changing an assist (or its line in `docs/assists.yaml`), regenerate them:

```powershell
uv run copilot docs           # rewrites the tables in both READMEs
uv run copilot docs --check   # only says whether they are out of date
```

[`tests/test_feature_tables.py`](tests/test_feature_tables.py) fails when a README's tables differ from what the generator makes, or when an assist has no description in `docs/assists.yaml`, and names it.

## Tests that start the game

These need StarCraft II, run unattended (except where noted), and write their evidence to `runs\` (not in git): `runs\autotest\...`, `runs\scenario-...` and so on.

`uv run copilot --help` lists the commands for players; these developer commands (autotest, simtest, scenario, suite, integrate, spike, docs) are in a short list at its end, and each has its own `--help`.

```powershell
uv run copilot autotest --race terran --vs zerg,terran,protoss --fast   # the spotter plays by itself; each summary is checked
uv run copilot autotest --race random --vs zerg --ai-build Rush --fast   # random race, the computer rushes
uv run copilot scenario                         # list the scenarios: regression (in which suite), measurement, played by you
uv run copilot scenario banelings --compare     # 10 Marines vs 4 Banelings, split on / off 5 times each (gate G1)
uv run copilot scenario banelings --drill       # realtime practice: take units back outside your base (needs a person)
uv run copilot scenario storm --trials 5        # an enemy Psionic Storm that effect_dodge avoids (Marines held in place; how many live)
uv run copilot scenario macro                   # idle workers, auto Supply Depots, auto repair
uv run copilot scenario sandbox                 # realtime, you get an army to fight with from the start
uv run copilot simtest --race protoss --build blink --vs zerg --difficulty Easy   # the simulated player (below)
uv run copilot simtest --race terran --build tvtstd --profile sloppy --assist auto_supply=remind
uv run copilot builds --check tvz211 --game     # one build played through: PASS when every step got done (Adding a build)
uv run copilot spike                            # spikes S1-S8 (below)
```

- `copilot scenario <name>`: a small scene set up with debug commands, measured over a few trials. Some compare a behavior on and off (`--compare`).
- `copilot autotest --fast`: a whole game where the spotter plays by itself, about 36 seconds.
- A machine has two game slots for unattended tests, and a game a person plays takes the whole machine; exit code 4 means no slot is free: wait and try again. Games a person plays (`play`, sandbox, drill) have no time limit and are not tests. The other exit codes: [docs/usage.md](docs/usage.md#exit-codes).

### Every test takes at most 4 minutes

- One test (an autotest game, one `copilot scenario` command, one `pytest` run) must finish within **4 minutes of wall-clock time**. The code enforces it: `limits.max_wall_s` in [`config/default.yaml`](config/default.yaml) (240 seconds); past it, the test leaves the game and fails. Realtime autotest games are shortened to 3.3 minutes by themselves.
- Keep tests efficient, not just under the limit: prefer `autotest --fast` and small scenes set up with debug commands, and run related trials in one game launch (`trials.run_together` in [`scenarios/trials.py`](scenarios/trials.py)). A new or changed scenario that does not fit is split or given fewer trials.

### The simulated player, `copilot simtest`

It does only what is not the spotter's job. A player driven by a seed follows the build: makes buildings, expands, takes gas, researches, trains units in buildings, then keeps making the army composition, gathers the army at the natural and fights enemies at its door.

- Assists set to auto are left to the spotter; remind ones it does a little after the coach says so; off ones it does itself.
- It plays like a person: a reaction time after it sees something, a cap on actions per minute, one thing at a time. `--profile sloppy` also makes mistakes on purpose (skips a build step, spends the money the spotter holds, pulls workers off gas, grabs units the spotter is using, ignores reminders).
- It runs in fast mode, 8 game minutes by default (about 1.5 minutes of wall-clock time). The settings are in [`config/simtest.yaml`](config/simtest.yaml).
- It sets marks like `!bug` by itself (`auto`, with the detector's name): supply blocked too long, money banked while production idles, commands refused or not echoed, the spotter and the player fighting over a unit, stale coach hints, one base over-saturated while another has room, waiting on gas with gas buildings empty, a reminder that should have come and did not. The post-game summary lists their game times, and `runs\index.jsonl` has `auto_marks`.
- A run with no errors passes; marks are problems found, not failures. With `--strict`, any mark is a failure (every simtest in the suites uses it).

Team games take the same `--mode`, `--ally` and `--teammate` as `copilot play` ([docs/usage.md](docs/usage.md#2v2)), on the team maps of [docs/setup.md](docs/setup.md#team-maps):

```powershell
uv run copilot simtest --race zerg --mode 2v2 --ally terran --vs protoss,terran --strict
uv run copilot autotest --fast --mode 2v2 --ally protoss:Medium --vs zerg,terran --difficulty Easy
uv run copilot simtest --teammate --vs zerg --difficulty Easy --minutes 7
uv run copilot simtest --race protoss --mode 1v3 --vs zerg --map RhoskallianLE_1v3 --long   # a one-off full game, past the 4 minutes
uv run copilot simtest --mode 2v4 --race protoss --vs random --difficulty Medium --minutes 3
```

### Test suites, `copilot suite`

Named lists of tests in [`config/suites.yaml`](config/suites.yaml), run unattended; each item is one `copilot` command (each at most 4 minutes).

```powershell
uv run copilot suite                 # list the suites
uv run copilot suite lean            # before a merge: about 15 minutes start to end (two games at once, about 28 minutes of games), every behavior at least once
uv run copilot suite nightly         # lean plus the other scenarios, a simtest of each of the 27 builds and 12 2v2 value games: about 67 minutes start to end (two games at once, about 129 minutes of games)
uv run copilot suite investigate     # measurement, not regression: when a question needs it answered, or after an SC2 patch
uv run copilot suite realtime        # the realtime autotests (they take the whole machine): weekly or after a patch
uv run copilot suite lean --only storm,coach   # only some of the items
uv run copilot suite lean --changed --dry-run   # which lean items your changes can affect, and why; runs nothing
uv run copilot suite lean --changed             # run those (since the merge base with master, uncommitted changes too)
uv run copilot suite lean --changed a03e504^!   # one commit's changes (or A..B, A...B, or a REF to compare with)
```

- Two items run side by side (two game slots); when both slots are taken (exit code 4), it waits and tries again. Each try gets at most `limits.max_wall_s` plus 60 seconds (for starting and stopping), after which it is stopped together with the SC2 it started and the item counts as TIMEOUT.
- Each item's output is in `runs\suite-<name>-<time>\<item>.log`. At the end it prints a table and writes `summary.json`; the table's last line is the seconds from start to end, and "wall s in all" above it adds up each game's time (with two at once, about twice as much).
- Exit code `0` when every item passed, `1` otherwise. Each item's game summary is read too: a command of the spotter's that the game refused and that is not in [`config/refusals.yaml`](config/refusals.yaml) (the refusals to expect, each with its reason) makes the item REFUSED.
- `--changed [REF]` maps each changed file with [`config/changed.yaml`](config/changed.yaml): docs and unit tests run no game ("nothing to run", exit code 0); a behavior's, cast's or macro module's files, its scenario, its config section (`behaviors.kite:` in `config/default.yaml`, a field of its model in `copilot/config.py`) run the lean items whose `covers:` name it, plus a small smoke set (`logcheck`, the nightly `auto-terran` autotest, `sim-t-tvz211`); the shared core (the ledger and leases, the intent detector, the snapshot, `bot.py`, the runner, `compat.py`, the config loader, `strength.py`, the coach's core, the scenario harness, `pyproject.toml` and `uv.lock`, the builds) and any file no rule matches run the full lean. A file whose code or data did not change (comments, docstrings) runs nothing. A group (several items in one game) runs whole when one of its items is picked: a part's result can depend on the parts before it in that game (`--only` plays just the parts named). It prints each file's mapping, the items and why, and the estimated time (from the last suite runs' wall times) before it runs; `--dry-run` only prints. REF defaults to local `master` (merges land there before they are pushed, so `origin/master` would usually mean the full lean); on master itself only uncommitted changes count, so give the commits (`HEAD~1`, `A..B`, `C^!`). [`tests/test_changed.py`](tests/test_changed.py) fails when a tracked file or a config key matches no rule.
- Each item has `covers:`: the ids of the behaviors or assists it tests (the same as in the start window), sub-features with their own switch (like `auto_gas.plan`), or the kind of test (`simtest`, `takeback`, ...). [`tests/test_suite_covers.py`](tests/test_suite_covers.py) checks that every id in the code is in some item of lean; a new behavior with no item makes that test fail and name it. Ones deliberately left out of lean are in that test's `NOT_IN_LEAN`, each with a reason. [`tests/test_suite.py`](tests/test_suite.py) also checks that every scenario in `scenarios/__init__.py` is in lean or nightly, or is a measurement (`INVESTIGATE`, and in investigate), or is played by a person (`YOU`).

### Spikes

Spikes are in no suite; run them on their own (S1–S7 take no game lock, S8 takes one game slot). After an SC2 patch or on a new machine, run S1 and S7; S3 needs a person at the keyboard; after changing the voice or hotkeys, run S6; once you have team maps, run S8. What to do in the ones that need a person: [docs/manual-testing.md](docs/manual-testing.md#after-an-sc2-patch-or-on-a-new-machine). S8 (team games) needs a team map first: `uv run copilot maps make-team Flat64 2v2`, then `uv run python -m spikes.s8_teams --map Flat64_2v2`.

### Merging branches: `copilot integrate`

`uv run copilot integrate BRANCH [BRANCH ...]` merges the branches in a temporary worktree outside the repository (starting from `--base`, default `master`), runs ruff, mypy, pytest and `copilot suite lean` there (`--suite nightly|none`, `--only a,b`, `--changed`: only the lean items the merged branches can affect), and prints a table with the tested tree's hash; logs go to `runs\integrate-<time>\`. It never pushes, and never changes master: `--apply` (the same merges in this checkout, only if everything passed and the tree matches) is refused onto master, so the merge into master stays a person's. If a branch adds a dependency, run `uv sync` first.

## Adding a build

A build is one YAML file in `builds/<race>/` (`terran`, `protoss`, `zerg`): the steps the coach says in order, the army mix it asks for, and optionally a battle plan and scouting timings. No Python is needed.

1. **Copy the template** and name the file after the build's key:

   ```powershell
   Copy-Item builds\TEMPLATE.yaml builds\protoss\mybuild.yaml
   ```

   [`builds/TEMPLATE.yaml`](builds/TEMPLATE.yaml) explains every field in its comments. It is checked with the other files and never played.
2. **Fill it in.** The fields in short (the details, with examples: the race READMEs, [Protoss](builds/protoss/README.md) for the plan, scouting, chrono and the two languages, [Terran](builds/terran/README.md), [Zerg](builds/zerg/README.md)):
   - `name`, `description` (`{ zh: ..., en: ... }`; the English description is ASCII: it is shown on the game screen), `key` (one ASCII word, unique in the race, typed in `--build` and `!build`), `race`, `vs` (the opponents it is for).
   - `steps`: each with `supply: N` or `time: "m:ss"`, an `item` (burnysc2's `UnitTypeId` or `UpgradeId` name: `GATEWAY`, `STALKER`, `BLINKTECH`), `say`, optional `say_en` and `label`; `chrono: true` for Protoss where the source chrono boosts it.
   - `army`: each unit's share of the army; `armies`: other mixes for `!army NAME`.
   - `plan` and `scout`: optional.
   - In the header comment: where the build comes from (a Spawning Tool link, a pro's guide or video, the patch); "ours" for whatever no source says.
3. **Two languages.** The coach speaks Chinese or English (`--lang en`). `say` is the Chinese line and `say_en` the English one (ASCII); without `say_en` the step says its `label`, with "second", "third"... where `say` counts. If you do not write Chinese, put the English words in `say` too and say so in the pull request: a maintainer fills in the Chinese. Every unit and upgrade the plan or an army mix names needs words in `config/races/<race>.zh.yaml` and `<race>.en.yaml` (`unit_names`, `upgrade_names`); the check below names any that is missing.
4. **Check it, no game needed:**

   ```powershell
   uv run copilot builds --check mybuild      # by key, or a file path; no argument: every file in builds\
   ```

   It loads the file as a game does, then checks:
   - the tech order: each step's maker, tech requirement, add-on and upgrade level are made by an earlier step or there at the start (a town hall and workers; Zerg's larva and overlord). The requirements are burnysc2's tables, as the coach reads them: a Twilight Council before Blink, a Spawning Pool before Zerglings, a tech lab before a Marauder, a Lair before Lair tech, +1 before +2;
   - every item, army unit, plan unit and scout is of the build's race, and something makes it (`WARPGATE`, `SIEGETANKSIEGED` are forms: name `GATEWAY`, `SIEGETANK`);
   - supply never goes down from one step to the next, and time never goes back (a drone that becomes a building takes one supply off: Zerg's "18 gas, 17 pool" is fine); no supply over 200;
   - the plan waits only for what the build makes; the words above; a key given twice in a YAML mapping; the race's folder, and keys unique within a race.

   Each problem names the file, the step and what to fix, for example `builds/protoss/mybuild.yaml: step 13 (BLINKTECH): error: needs TWILIGHTCOUNCIL first ...`. **Errors** mean a game would not follow the build as written (or not load it); **warnings** are allowed but look wrong. The exit code is 1 when there is an error. Then it prints the build's timeline: each step's supply or time, item, Chinese and English words, and `C` for chrono. CI runs the same check on every file in `builds\` ([`tests/test_build_check.py`](tests/test_build_check.py)), so a pull request with an error fails.
5. **Check it in a game** (needs StarCraft II, [setup](docs/setup.md)):

   ```powershell
   uv run copilot builds --check mybuild --game      # --vs RACE: another opponent; --seed N
   ```

   After the check above passes, it plays one unattended game (windowed, under 4 minutes of wall time): the simulated player of `copilot simtest`, careful profile (no mistakes on purpose, a person's reaction time and APM; a step it cannot do 60 s after it is due it gives up), follows the build with the spotter beside it, in fast mode, against a VeryEasy Computer of the build's first `vs` race on Simple128. It stops when every step is done, when the player has been through the list and nothing more got done for 20 game seconds, or before the 4 minutes are up. The verdict:
   - `PASS: 23/23 steps done`: the coach counted every step done (as in a game: started counts). Steps the spotter's auto_supply took over, and steps for a base the map does not have, count and are named.
   - `FAIL`: the first step not done and why: the player gave it up (and its reason: not affordable, nothing to make it at...), it was due and still open at the end, or it never came due (or came due in the last 20 s) because the game check ran out of time or the game ended (your plan's attack can beat the VeryEasy computer). That last kind says "out of time: not proven wrong": a long build, not a wrong one; look at the steps it reached.
   - Then every step: planned supply or time against when it was started, and a line for steps started much later than planned (over 8 supply or 30 s): not a failure, but worth a look at the timings.
   - The details are in `runs\buildgame-<key>-<time>\buildgame.json`; the game's summary says Defeat because the check leaves the game when it is done.

   Exit code 0 on PASS, 1 on FAIL, 4 when another game holds the machine (wait and try again). For a harder test, `uv run copilot simtest --race protoss --build mybuild --vs zerg --difficulty Medium` plays 8 game minutes against a real opponent.
6. **The pull request**: the build's source (a link), the output of `copilot builds --check KEY`, and the game check's verdict lines with the SC2 version you played it on. If it should be a matchup's default (`default_builds` in `config/races/<race>.yaml`) or go into the race README's table, say so.

## Rules for the code

1. **Commands go only through `CommandLedger`** ([`copilot/lease/ledger.py`](copilot/lease/ledger.py)). Any other module calling `unit.move()`, `unit.attack()` or the like directly is a bug, and a test greps the source for it.
2. **Nothing blocks in `on_step`**: no `time.sleep`, no synchronous network calls, no synchronous writes of large files, no `subprocess.run`.
3. **Check every SC2 enum name** (`UnitTypeId`, `AbilityId`, `EffectId`, `UpgradeId`, `BuffId`) against the installed burnysc2, with `grep` or Python, before you use it. Read game values (radius, cooldown, range) from the API's game data first (`self.game_data`, `unit.ground_range`); if the API does not have one, put it in the configuration and mark it as not yet verified.
4. **Only local, offline games** started by python-sc2. No reading game memory, no simulated keyboard or mouse input, no Battle.net. Nothing in the StarCraft II folder is changed, except maps placed in `Maps\`.
5. **A new behavior comes with**: a configuration entry with its default, a unit test, a scenario (in a suite item whose `covers:` names it), its own overlay color and label, and its line in [`docs/assists.yaml`](docs/assists.yaml) (then `uv run copilot docs`). The labels drawn on the game screen must be ASCII: SC2 does not draw a string with any non-ASCII character in it.
6. **When the design and the real API disagree, the API wins.** Change the code and the docs together, and say why in the commit message and the pull request, instead of changing behavior silently.
7. **Write files with an explicit `encoding="utf-8"`**: the default encoding on Windows may be a legacy code page, and Chinese text then raises `UnicodeEncodeError`.
8. **Shared where it applies**: if a feature makes sense for all three races, put it in the shared code (`copilot/coach/`, `copilot/macro/`, `copilot/micro/`) with the race differences in the race's configuration or hooks, and test it for each race.

## Pull requests

- Work on a branch, keep the change focused, and describe what it does and why.
- A change users can see gets a line in [CHANGELOG.md](CHANGELOG.md), in the top (unreleased) version's section.
- Say which checks you ran, with their numbers (for example "pytest: 1234 passed, 5 skipped"), and which game tests (scenario names, `suite lean --only ...`) if the change affects play.
- Before you commit: `ruff check`, `ruff format --check`, `mypy` and `pytest` all pass.
- Contributions are under the project's [MIT license](LICENSE).

## Reporting a bug

Use the [bug report template](.github/ISSUE_TEMPLATE/bug_report.md). Type `!bug <note>` in the game chat at the moment something goes wrong; the post-game summary lists the mark, and the game's folder in `runs\` has the log and the replay ([docs/usage.md](docs/usage.md#what-each-game-records)).
