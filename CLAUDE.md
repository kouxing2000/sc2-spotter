# SC2 Spotter: notes for coding agents

SC2 Spotter (星际陪练) helps a person play StarCraft II against the built-in AI: short micro takeovers, routine macro, a voice coach. The command is `copilot` and the package is `copilot/`.

Read these first:

- [CONTRIBUTING.md](CONTRIBUTING.md): setup, the checks, game tests, adding a build, the rules for the code.
- [docs/architecture.md](docs/architecture.md): what each module does, the per-step flow, where to add things.
- [docs/manual-testing.md](docs/manual-testing.md): what only a person at the keyboard can check. When a change needs one of these checks, make it start with one command, then stop and say what to run and what to look for. Do not assume the result.

## Rules that protect the project

1. **Check every SC2 enum name** (`UnitTypeId`, `AbilityId`, `EffectId`, `UpgradeId`, `BuffId`) in the installed burnysc2 (grep `.venv/Lib/site-packages/sc2/ids/`, or import it) before you write it. Ids newer than burnysc2 are in `copilot/compat.py`; the game's own list is `data/stableid-98745.json`. An unknown id must never crash a game.
2. **Read game values** (radius, range, cooldown, cost, build time) from the API's game data (`self.game_data`, `unit.ground_range`, `copilot/coach/facts.py`). Only when the API has none, put it in the config with a comment saying it is not verified.
3. **Commands go only through `CommandLedger`** (`copilot/lease/ledger.py`). A behavior returns a `Command`; no module calls `unit.move()`, `unit.attack()` or the like. `tests/test_rules_static.py` enforces it.
4. **Nothing blocks in `on_step`**: no `time.sleep`, no synchronous network call, no synchronous write of a large file, no `subprocess.run`. Use a queue and a background thread, or `Popen` without waiting.
5. **Only local, offline games started by python-sc2.** Never read game memory, never simulate keyboard or mouse input, never connect to Battle.net. Change nothing in the StarCraft II folder except maps added under `Maps\`.
6. **A new behavior comes with** a config entry and its default, a unit test, a scenario in a suite item whose `covers:` names it, its overlay colour and label, and its line in `docs/assists.yaml` (then `uv run copilot docs`).
7. **When the design and the API disagree, the API wins.** Change the code and the docs together and say why in the commit message; never change behavior silently.
8. **Write files with an explicit `encoding="utf-8"`.** Windows defaults to cp1252, and Chinese text then raises `UnicodeEncodeError`.
9. **In-game debug text is ASCII.** SC2 draws nothing for a string with any non-ASCII character in it.

## Games and tests

- Run `uv run copilot preflight` before anything that starts SC2 (the last line should be `result: READY`; exit code 3 means it is not).
- **Each test takes at most 4 minutes of wall time**: one pytest run, one `copilot scenario` command, one autotest game, one suite item. `limits.max_wall_s` in `config/default.yaml` (240 s) ends an unattended game that runs over and fails it. Keep tests small: prefer `copilot autotest --fast` and scenarios staged with debug commands, and put related checks into one game start (`trials.run_together`, a suite group). Do not make a test longer because the limit allows it.
- No test may start SC2, not even from a child process (`tests/conftest.py`, `copilot/no_sc2.py`).
- The game lock: a machine has two slots for unattended games, and a game a person plays (or a realtime autotest) takes them all. Exit code 4 means no slot is free: wait and try again, never stop another game.
- Unattended games (autotest, scenario, simtest, suite, spike) always open windowed. Only games a person plays use the display mode they chose.
- While you work, run the test files you touch (`uv run pytest tests/test_x.py -n 0`); run the whole suite once before you commit. Do not pipe pytest through `grep` or `head`: the names of failing tests get lost.

## Before a commit

The checks in CONTRIBUTING.md, all passing: `ruff check .`, `ruff format --check .`, `mypy copilot spikes scenarios`, `pytest`. After touching an assist or `docs/assists.yaml`, also `uv run copilot docs --check`.

## Recording a change

- A change users can see gets a line in [CHANGELOG.md](CHANGELOG.md), in the top (unreleased) version's section.
- The commit message and the pull request say what changed and why, which checks ran (with their numbers) and which game tests.
- The history before v0.1.0 (a development log and the original specification, in Chinese) is in git: `git show dev-history:docs/progress.md`, `git show dev-history:docs/design.md`. Commit messages from before v0.1.0 that cite "deviation N" refer to that log.
