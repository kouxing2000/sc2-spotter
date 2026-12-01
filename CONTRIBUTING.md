# Contributing to SC2 Copilot

Thanks for your interest. Bug reports, fixes, new builds and new assists are all welcome.

A note on language: the code, the configuration and the [README](README.md) are in English, and so are the comments, though many of them quote the author's requests in the original Chinese (the English around a quote says what it asks for); but the specification ([`docs/design.md`](docs/design.md)) and the development notes in [`docs/`](docs/) are written in Chinese. Issues and pull requests in English or Chinese are both fine.

## Setup

The copilot runs on Windows (see [README section 1](README.md#1-setup-once)).

1. Install [uv](https://docs.astral.sh/uv/). It installs Python 3.12 itself.
2. Clone the repository and install the dependencies, exactly as locked:

   ```powershell
   git clone https://github.com/kouxing2000/sc2_assist.git
   cd sc2_assist
   uv sync --locked
   ```

   `pyproject.toml` sets `exclude-newer = "7 days"`, so uv never resolves a release younger than a week. Commit `uv.lock` with any dependency change; CI installs with `uv sync --locked` and fails if the lock is out of date.
3. For the game tests only: install StarCraft II and the Melee map pack (README section 1), then check with `uv run copilot preflight` (the last line should be `result: READY`). The unit tests do not need the game.

## The checks

Run these before every commit; CI runs the same on every push and pull request ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)):

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy copilot spikes scenarios
uv run pytest
```

- pytest runs in four processes (pytest-xdist), about 50 seconds in all. While you work, run only the test files you touch (`uv run pytest tests/test_x.py -n 0`), and the whole suite once before you commit.
- **No test may start StarCraft II**, not even from a child process: [`tests/conftest.py`](tests/conftest.py) fails any test that tries. Tests that need a game use fakes.
- CI has no StarCraft II: `SC2PATH` points at an empty folder. To run the tests the way CI does:

  ```powershell
  New-Item -ItemType Directory -Force -Path "$PWD\no-sc2" | Out-Null
  $env:SC2PATH = "$PWD\no-sc2"; uv run pytest
  ```

  Tests that need the Melee map pack skip themselves when it is not installed, and say why.
- [`tests/test_rules_static.py`](tests/test_rules_static.py) reads the source and enforces the rules below that can be checked that way.

## Tests that start the game

These need StarCraft II, run unattended (except where noted), and write their evidence to `runs\` (not in git):

- `uv run copilot scenario <name>`: a small scene set up with debug commands, measured over a few trials (`uv run copilot scenario` lists them). Some compare a behavior on and off (`--compare`).
- `uv run copilot autotest --fast`: a whole game where the copilot plays by itself, about 36 seconds.
- `uv run copilot simtest ... --strict`: a simulated player follows a build with the copilot beside it; any automatic mark is a failure.
- `uv run copilot suite lean`: before a merge, a named list of the above that covers every behavior at least once (about 17 minutes, two games side by side). `--only a,b` runs a few items.
- Spikes (`uv run copilot spike`): run on their own after an SC2 patch or a change to voices or hotkeys (README section 7).

A machine has two game slots for unattended tests, and a game a person plays takes the whole machine; exit code 4 means no slot is free: wait and try again. Games a person plays (`play`, sandbox, drill) have no time limit and are not tests.

### Every test takes at most 4 minutes

- One test (an autotest game, one `copilot scenario` command, one `pytest` run) must finish within **4 minutes of wall-clock time**. The code enforces it: `limits.max_wall_s` in [`config/default.yaml`](config/default.yaml) (240 seconds); past it, the test leaves the game and fails.
- Keep tests efficient, not just under the limit: prefer `autotest --fast` and small scenes set up with debug commands, and run related trials in one game launch (`trials.run_together` in [`scenarios/trials.py`](scenarios/trials.py)). A new or changed scenario that does not fit is split or given fewer trials.

## Rules for the code

These come from section 13 of [`docs/design.md`](docs/design.md), the specification.

1. **Commands go only through `CommandLedger`** ([`copilot/lease/ledger.py`](copilot/lease/ledger.py)). Any other module calling `unit.move()`, `unit.attack()` or the like directly is a bug, and a test greps the source for it.
2. **Nothing blocks in `on_step`**: no `time.sleep`, no synchronous network calls, no synchronous writes of large files, no `subprocess.run`.
3. **Check every SC2 enum name** (`UnitTypeId`, `AbilityId`, `EffectId`, `UpgradeId`, `BuffId`) against the installed burnysc2, with `grep` or Python, before you use it. Read game values (radius, cooldown, range) from the API's game data first (`self.game_data`, `unit.ground_range`); if the API does not have one, put it in the configuration and mark it as not yet verified.
4. **Only local, offline games** started by python-sc2. No reading game memory, no simulated keyboard or mouse input, no Battle.net. Nothing in the StarCraft II folder is changed, except maps placed in `Maps\`.
5. **A new behavior comes with**: a configuration entry with its default, a unit test, a scenario (in a suite item whose `covers:` names it), and its own overlay color and label. The labels drawn on the game screen must be ASCII: SC2 does not draw a string with any non-ASCII character in it.
6. **When the design and the real API disagree, the API wins.** Record the deviation and the reason in [`docs/progress.md`](docs/progress.md) instead of changing behavior silently.
7. **Write files with an explicit `encoding="utf-8"`**: the default encoding on Windows may be a legacy code page, and Chinese text then raises `UnicodeEncodeError`.
8. **Shared where it applies**: if a feature makes sense for all three races, put it in the shared code (`copilot/coach/`, `copilot/macro/`, `copilot/micro/`) with the race differences in the race's configuration or hooks, and test it for each race.

## Pull requests

- Work on a branch, keep the change focused, and describe what it does and why.
- Say which checks you ran, with their numbers (for example "pytest: 1234 passed, 5 skipped"), and which game tests (scenario names, `suite lean --only ...`) if the change affects play.
- Before you commit: `ruff check`, `ruff format --check`, `mypy` and `pytest` all pass.
- Contributions are under the project's [MIT license](LICENSE).

## Reporting a bug

Use the [bug report template](.github/ISSUE_TEMPLATE/bug_report.md). Type `!bug <note>` in the game chat at the moment something goes wrong; the post-game summary lists the mark, and the game's folder in `runs\` has the log and the replay (README section 5).
