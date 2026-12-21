<!--
Thanks for the pull request. English or Chinese are both fine. 中文也可以。
The rules and the checks are in CONTRIBUTING.md:
https://github.com/kouxing2000/sc2-spotter/blob/master/CONTRIBUTING.md
Delete the sections that do not apply.
-->

## What changed, and why

<!-- One or two sentences a player could understand, then the details. Link the issue if there is one ("Fixes #12"). -->

## Kind of change

- [ ] A bug fix
- [ ] A new build, or a change to one (fill in "For a build" below)
- [ ] A new assist or behavior, or a change to one (fill in "For an assist" below)
- [ ] Docs only
- [ ] Something else:

- [ ] Users can see the change, and it has a line in `CHANGELOG.md`

## Checks run

<!-- Paste the last line of each, for example "pytest: 1234 passed, 5 skipped". CI runs the same four on Windows. -->

- [ ] `uv run ruff check .`
- [ ] `uv run ruff format --check .`
- [ ] `uv run mypy copilot spikes scenarios`
- [ ] `uv run pytest`:

**Game tests** (only if the change affects play; they need StarCraft II): which ones and their verdicts, for example `copilot scenario storm`, `copilot suite lean --only kite,march`, or `copilot suite lean --changed`.

```text

```

## For a build

<!-- CONTRIBUTING.md, "Adding a build". No Python is needed for a build. -->

- Source (a Spawning Tool link, a guide or video, the patch; "ours" for whatever no source says):
- Output of `uv run copilot builds --check KEY`:

```text

```

- Verdict of `uv run copilot builds --check KEY --game` (the `PASS` or `FAIL` line, the step lines worth a look) and the StarCraft II version you played it on (the `game binary` line of `uv run copilot preflight`):

```text

```

- [ ] `say_en` written, or the English words are in `say` too and a maintainer should fill in the Chinese
- [ ] Should it be a matchup's default (`default_builds` in `config/races/<race>.yaml`) or go into the race README's table? Say which.

## For an assist

<!-- CONTRIBUTING.md, "Rules for the code", rule 5. -->

- [ ] A configuration entry with its default
- [ ] A unit test
- [ ] A scenario, in a suite item whose `covers:` names it
- [ ] Its own overlay color and an ASCII label
- [ ] Its line in `docs/assists.yaml`, then `uv run copilot docs`
- [ ] Commands go only through `CommandLedger`; nothing blocks in `on_step`
- [ ] Where the design and the real API disagree: the API wins, and this description says what changed and why

## Anything else

<!-- What you could not test, what a reviewer should look at first, screenshots or a short clip of a game. -->
