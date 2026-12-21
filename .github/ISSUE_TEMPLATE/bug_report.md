---
name: Bug report
about: The spotter did something wrong, crashed, or would not start a game
title: ""
labels: bug
assignees: ""
---

<!-- English or Chinese are both fine. 中文也可以。 -->

## What happened

<!-- What you saw, and what you expected instead. Which assist or behavior (for example `AI-split`, auto_gas, the coach's build step)? -->

## The `!bug` marks

<!--
Type `!bug <note>` in the game chat at the moment it happens (docs/usage.md, "What each game records").
Paste the end of the post-game summary, from the line `marks (!bug): N, at these game times in the replay:`,
and from the game's `copilot.log` the block under each `[mark #N]` line.
-->

```text

```

## The game's folder

<!--
Zip the game's folder, `runs\<time>\`, and attach it. It holds:
  summary.json, copilot.log, events.jsonl, config.snapshot.yaml, replay.SC2Replay
The last line of the post-game summary is the path of its copilot.log.
If the error came before the game had a folder, attach `runs\crash-<time>.log` instead
(or `runs\start-gui-error.log` for the start window).
-->

## How to reproduce

<!-- The command, or the start window's command line (click "Command ▸" under START GAME, then Copy), for example:
     uv run copilot play --race zerg --vs protoss --difficulty Hard --build roach -->

```powershell

```

## System

- Windows version (`winver`):
- StarCraft II version (the `game binary` line of `uv run copilot preflight`, for example `Base98745`):
- Game language (`localeidassets` in `Documents\StarCraft II\Variables.txt`, for example enUS):
- SC2 Spotter version (the one-line install: the `# version:` line of `.install-manifest.txt` in its folder; a Git clone: `git rev-parse --short HEAD`):
- Output of `uv run copilot preflight`:

```text

```
