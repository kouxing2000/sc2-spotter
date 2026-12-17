# Setup

**English** | [中文](setup.zh.md)

The full setup, once per machine. The short version is the README's [Quick start](../README.md#quick-start).

The copilot runs on Windows. It was developed and tested on Windows 10, on a 2018 Intel MacBook Pro under Boot Camp. The macOS build of StarCraft II 5.0.17 does not open the bot API, so the copilot does not run on a Mac (gate G0 in [`progress.md`](progress.md)). The step-by-step setup used for this project, Boot Camp included, is "Windows 环境准备" (Windows setup, in Chinese) in [`manual-test.md`](manual-test.md).

## 1. StarCraft II

Install StarCraft II with Battle.net (the free version is enough), in the default folder `C:\Program Files (x86)\StarCraft II`. Start it once from Battle.net, wait for the main menu, then quit.

- Installed somewhere else: set the environment variable `SC2PATH` to that folder.
- The copilot starts the game without Battle.net, in the language set in `Documents\StarCraft II\Variables.txt` (`localeidassets`, `localeiddata`). When that language's game data is not on the disk yet, the first start shows "Preparing game data" and downloads it (about 3.6 GB for English); the bot API opens only after that. The same can happen after a StarCraft II patch.

## 2. Maps

Download Blizzard's [Melee map pack](https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip). The zip password is `iagreetotheeula`; by entering it you accept Blizzard's [AI and Machine Learning License](https://blzdistsc2-a.akamaihd.net/AI_AND_MACHINE_LEARNING_LICENSE.html).

Windows' "Extract all" adds a folder level (`Melee\Melee\`): move the inner `Melee` folder, the one that holds `Simple64.SC2Map`, into `C:\Program Files (x86)\StarCraft II\Maps\` (make `Maps` if it is not there). Afterwards `C:\Program Files (x86)\StarCraft II\Maps\Melee\Simple64.SC2Map` must exist. More maps: [Adding maps](#adding-maps) below.

## 3. uv

Install [uv](https://docs.astral.sh/uv/), then open a new PowerShell window:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

uv sets up Python 3.12 by itself.

If your shell runs inside a packaged Windows app (an MSIX app, such as the Claude desktop app), files it writes under `AppData` are redirected into the app's own folder, where nothing outside the app sees them. Set the user environment variable `UV_PYTHON_INSTALL_DIR` to a folder outside `AppData` first (for example `C:\Users\<you>\.local\share\uv\python`).

## 4. The code

```powershell
git clone https://github.com/kouxing2000/sc2_assist.git
cd sc2_assist
uv sync
```

`pyproject.toml` sets `exclude-newer = "7 days"`: uv only uses releases published more than 7 days ago.

## 5. Check the setup

```powershell
uv run copilot preflight
```

The last line should be `result: READY`. If it is not, do what its `fix:` line says.

The line before it, `ids:`, compares burnysc2's ids with the game's own `stableid.json`:

- `[warn]`: an id changed that the copilot does not use;
- `[FAIL]`: an id the copilot uses changed (no game starts then);
- `[skip]`: the file is not there yet (it appears once the game has run).

## 6. Voices

- **Chinese**: Settings → Time & Language → Language → add "Chinese (Simplified)" and tick "Text-to-speech" (step 9 of the Windows setup in [`manual-test.md`](manual-test.md)). The coach speaks with the first Chinese voice it finds (for example Microsoft Huihui).
- **English**: the English voice Windows comes with (Microsoft David). Without an English voice, an English game speaks Chinese and says so once.

The language is chosen in the start window (语言 中文 | English, right of the tabs) or with `--lang zh|en`. The window first opens in Windows' display language; `copilot play` without `--lang` uses the configuration's (`game.language`, Chinese).

## 7. The desktop shortcut

Run this once in the repository folder:

```powershell
uv run copilot gui --shortcut
```

An "SC2 Copilot" shortcut with the copilot's icon (StarCraft II's, turned gold, with a green headset badge), or your own, [`images\icon.png`](../images/README.md), appears on the desktop. Double-click it to open the start window, with no console window; you can pin it to the taskbar or the Start menu. It runs `uvw.exe run --directory <repository> pythonw -m copilot.main gui` (uv's windowless variant). If you move the repository, run the command again.

A shortcut cannot show a PNG, so the command writes the icon (`icon.png`, or the copilot's) into `runs\copilot-icon.ico`. After changing `icon.png`, run the command again. Windows Explorer caches shortcut icons: if the desktop still shows the old picture, run `ie4uinit.exe -show`, or sign out and back in.

How to use the window: [usage.md](usage.md#the-start-window).

## Adding maps

burnysc2 looks for maps only two levels deep: `Maps\<name>.SC2Map` and `Maps\<folder>\<name>.SC2Map`. Maps placed deeper are not found, and the start window does not list them. The Melee pack has the test maps Simple64/96/128, Flat32/48/64/96/128 and Empty128.

1. Put the `.SC2Map` file in a folder under `C:\Program Files (x86)\StarCraft II\Maps\`. The `Users` group can write there; no administrator needed.
2. Reopen the start window and the new map is in the list. On the command line it is `--map <file name>` (without `.SC2Map`).

**Ladder map packs**: Blizzard's ladder maps from 2017 to 2019 come in packs of 8–34 MB each (`Ladder2017Season1.zip` to `Ladder2019Season3.zip`, listed under "Map packs" in [Blizzard/s2client-proto](https://github.com/Blizzard/s2client-proto#map-packs)), at `https://blzdistsc2-a.akamaihd.net/MapPacks/<file>`. Unzip each into `Maps\` with the same password, and check that the maps end up one folder below `Maps` (move an inner folder up if the zip added a level). The copilot is written for 1v1, so pick two-player maps. Step by step, in Chinese: "天梯地图包" (ladder map packs) in [`manual-test.md`](manual-test.md).

## 2v2 team maps

```powershell
uv run copilot maps make-team Flat64 2v2
```

This copies Flat64 and, in its map script, makes players 1 and 2 allies (with shared vision), players 3 and 4 allies, and the two teams enemies. It writes `Maps\Teams\Pinned\Flat64_2v2.SC2Map`; the original map is not touched. Each game is made from a copy of it with every player's start location written in, drawn at random (deviation 359), so the team maps live in `Pinned`, a folder burnysc2 does not search. Team maps made before 2026-12-17 are right in `Maps\Teams`: their scripts move players, so this copilot does not read them (the copilot before it still does).

- The copilot plays 2v2 on it (`--mode 2v2`, see [usage.md](usage.md#2v2)); a 2v2 made with the start window's + uses it.
- Spike S8 uses it too: `uv run python -m spikes.s8_teams --map Flat64_2v2`.
- `--teammate` makes the teammate version, `Maps\Teams\Pinned\Flat64_2v2_teammate.SC2Map`, for the copilot's 2v2 teammate (`--teammate` on play, simtest and autotest; [usage.md](usage.md#2v2)). Its script also gives player 2's control and spending to player 1 (one way), lets player 2 spend player 1's money (the teammate does so only over `teammate.borrow_above`), keeps player 2's own computer AI from playing and from sending probes to gas, keeps you from selecting player 2's units, and shows player 2's bank to the copilot (two hidden marker units of player 2). Make the teammate maps again after an update that changes this (the last, 2026-12-14). A computer ally does not play on it, and the teammate plays only on it.
- 3v3 and 4v4 need maps with 6 and 8 start locations, which the Melee pack does not have.
- `uv run copilot maps make-team Flat64 1v3` (or `1v2`): you, player 1, alone against the others, who are allies of each other. Made on this computer on 2026-12-15 for Flat64 and the eight 4-player maps that have a 2v2 version.
