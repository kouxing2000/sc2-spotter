# Setup

**English** | [中文](setup.zh.md)

Installing SC2 Spotter, keeping it up to date, removing it, and what to do when something does not work. The short version is the README's [Quick start](../README.md#quick-start).

- [What you need](#what-you-need)
- [The one-line install](#the-one-line-install) · [Updating](#updating) · [Installing by hand](#installing-by-hand)
- [Maps](#maps) · [StarCraft II in another folder](#starcraft-ii-in-another-folder) · [Voices](#voices) · [Your settings](#your-settings) · [The desktop shortcut](#the-desktop-shortcut)
- [Mainland China](#mainland-china) · [Antivirus and SmartScreen](#antivirus-and-smartscreen) · [Uninstalling](#uninstalling) · [Troubleshooting](#troubleshooting)

## What you need

- **Windows 10**, where the spotter is developed and tested. Windows 11 should work, but is not tested yet. Both come with Windows PowerShell 5.1, which the installer runs in. The macOS build of StarCraft II 5.0.17 does not open the bot API, so the spotter does not run on macOS; a Mac with an Intel processor can run it under Windows with Boot Camp.
- **StarCraft II**, installed with the Battle.net app (the free version is enough). Start it once from Battle.net, wait for the main menu, then quit: Battle.net then records where the game is, and the spotter finds it there ([StarCraft II in another folder](#starcraft-ii-in-another-folder)).
- An internet connection while you install. The games themselves are offline.

Git, Python and administrator rights are not needed: the installer brings uv, and uv brings Python 3.12.

The spotter starts the game without Battle.net, in the language set in `Documents\StarCraft II\Variables.txt` (`localeidassets`, `localeiddata`). When that language's game data is not on the disk yet, the first start shows "Preparing game data" and downloads it (about 3.6 GB for English); the bot API opens only after that. The same can happen after a StarCraft II patch.

## The one-line install

1. Open PowerShell: click Start, type `PowerShell` and click **Windows PowerShell**. Not "Run as administrator": the spotter installs for your own account.
2. Paste this line and press Enter:

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1 | iex"
   ```

   `irm` downloads [`install.ps1`](../install.ps1) from the repository and `iex` runs it; `-ExecutionPolicy ByPass` lets it run without changing Windows' setting for scripts. In mainland China: [Mainland China](#mainland-china).

The installer works through 7 steps, each with a line that says what it does, in English or Chinese (Windows' display language):

1. **uv**: the uv already on the computer (0.9.17 or later; an older one updates itself with `uv self update`), else Astral's official installer, which puts uv in `%USERPROFILE%\.local\bin` and adds that folder to your PATH.
2. **Download**: the latest release's source code from GitHub, as a ZIP (master when GitHub's API does not answer). No Git.
3. **Install** into `%USERPROFILE%\sc2-spotter`.
4. **Python and the packages**: `uv sync --no-dev` installs Python 3.12 and the packages the spotter needs, without the developers' tools. The first time can take a minute or two.
5. **Maps**: when Simple64 is not installed, it explains Blizzard's AI and Machine Learning License and asks. Type `yes` to accept it, and it runs `copilot maps get-melee` ([Maps](#maps)). Anything else: it shows how to install the maps by hand and stops; run the line again when you want them.
6. **Check**: `copilot preflight`. When the result is not READY, it repeats the `fix:` lines and stops: do what they say, then run the line again (what is done stays done).
7. **Shortcut and start window**: an **SC2 Spotter** shortcut on the desktop ([The desktop shortcut](#the-desktop-shortcut)), then the start window opens.

It takes about 30 seconds on a fast connection. When something fails it stops at once with `Stopped at step N: ...` and the reason ([Troubleshooting](#troubleshooting)). It changes nothing in the StarCraft II folder except `Maps\Melee` (through get-melee), and your PATH only through uv's own installer.

### Options

The line above takes no options. To give some, use this form in a PowerShell window:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1))) -Dir D:\Games\sc2-spotter
```

or run the copy of `install.ps1` that every install has in its folder:

```powershell
powershell -ExecutionPolicy ByPass -File "$HOME\sc2-spotter\install.ps1" -NoLaunch
```

| Option | What it does |
| --- | --- |
| `-Dir DIR` | install into DIR instead of `%USERPROFILE%\sc2-spotter`; give the same `-Dir` again to update that install |
| `-Ref REF` | a branch, tag or commit of the repository instead of the latest release, for example `-Ref master` for changes not released yet |
| `-ZipPath FILE` | install the spotter's source ZIP that you downloaded (a GitHub source ZIP) instead of downloading one |
| `-China` | mirrors in mainland China ([Mainland China](#mainland-china)) |
| `-AcceptMapLicense` | you accept Blizzard's AI and Machine Learning License for the map pack: it does not ask |
| `-NoShortcut` | no desktop shortcut |
| `-NoLaunch` | do not open the start window at the end |
| `-Lang zh`, `-Lang en` | the language of its lines (default: Windows' display language) |

### Typing commands yourself

The commands in these guides, such as `uv run copilot preflight`, are typed in PowerShell in the spotter's folder. After the one-line install, go there first:

```powershell
cd $HOME\sc2-spotter
```

The first `uv run` you type there also installs the developers' tools (pytest, mypy, ruff; about 40 MB, once), which the installer left out. That is harmless. When `-China` installed uv, it is not on your PATH yet: see [Mainland China](#mainland-china).

## Updating

**After the one-line install**, run the same line again (in mainland China the `-China` line), with the same `-Dir` if you gave one. Close the start window and any game first: the installer does not update an install that is running. It installs the latest release:

- The new code replaces the old, and the files the old version had and the new one does not are removed (`.install-manifest.txt` in the folder lists what the installer put there).
- What is yours stays and is never overwritten: `runs\` (your games, and the start window's last choices), `.venv\`, your pictures (`images\*.png`, `images\maps\`) and `config\user.yaml`. Put your changes in `config\user.yaml`, not in `config\default.yaml`: an update replaces `default.yaml`.
- Then the packages, the maps check, the preflight and the shortcut run again, as in a first install.

**A Git clone**: `git pull`, then `uv sync --no-dev` (or `uv sync`, with the developers' tools), and `uv run copilot gui --shortcut` once more: it replaces the shortcut with what the new version runs. The installer does not touch a Git clone's folder.

**A ZIP you unzipped by hand**: unzip the new version into a new folder, copy `config\user.yaml` (and `runs\` and `images\`, if you want them) across, then run `uv sync --no-dev` and `uv run copilot gui --shortcut` in the new folder. Or move to the one-line install, which updates itself.

When `uv run copilot preflight` tells you to update the spotter (after a StarCraft II patch), this is what it means. What changed in each version: [CHANGELOG.md](../CHANGELOG.md).

## Installing by hand

To see each step yourself, or to have a Git clone that you update with `git pull`:

1. StarCraft II, as in [What you need](#what-you-need).
2. uv, in PowerShell; then open a new PowerShell window, so that `uv` is found:

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

3. The code, either way:
   - **Git**: install Git for Windows from <https://git-scm.com/download/win> (the default options are fine), open a new PowerShell window, then:

     ```powershell
     git clone https://github.com/kouxing2000/sc2-spotter.git
     cd sc2-spotter
     ```

   - **A ZIP**: on <https://github.com/kouxing2000/sc2-spotter> click **Code**, then **Download ZIP** (the newest code), or download a release's **Source code (zip)** from the [Releases](https://github.com/kouxing2000/sc2-spotter/releases) page. Unzip it where it is to stay (the desktop shortcut points there), and `cd` into the folder that holds `pyproject.toml` (Windows' "Extract all" adds a folder level).
4. Python and the packages, the maps, the check and the shortcut:

   ```powershell
   uv sync --no-dev
   uv run copilot maps get-melee      # Blizzard's map pack, after you accept its license
   uv run copilot preflight           # the last line should be: result: READY
   uv run copilot gui --shortcut      # puts "SC2 Spotter" on the desktop
   ```

If you move the folder later, run `uv run copilot gui --shortcut` again. For development (`uv sync --locked`, the checks, the tests): [CONTRIBUTING.md](../CONTRIBUTING.md).

## Maps

### The Melee map pack

The spotter plays on Blizzard's Melee map pack, test maps that every StarCraft II bot uses: Simple64, Simple96, Simple128, Flat32, Flat48, Flat64, Flat96, Flat128 and Empty128 (235 KB in all). The installer offers it; any time later:

```powershell
uv run copilot maps get-melee
```

It shows Blizzard's [AI and Machine Learning License](https://blzdistsc2-a.akamaihd.net/AI_AND_MACHINE_LEARNING_LICENSE.html) and asks you to type `yes` (the pack's zip has a password, and using it means you accept the license). Then it downloads the pack from Blizzard and puts the maps in `<StarCraft II>\Maps\Melee`. It does nothing when Simple64 is already installed, and never leaves a half-written Melee folder behind. `--accept-license` skips the question; `--lang zh|en` chooses the language of its messages. Exit code 0: installed, or there already; 1: not accepted, or the download failed; 3: StarCraft II not found.

By hand instead: download [Melee.zip](https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip) and unzip it with the password `iagreetotheeula` (entering it accepts the license). Windows' "Extract all" adds a folder level (`Melee\Melee\`): move the inner `Melee` folder, the one that holds `Simple64.SC2Map`, into `C:\Program Files (x86)\StarCraft II\Maps\` (make `Maps` if it is not there). Afterwards `C:\Program Files (x86)\StarCraft II\Maps\Melee\Simple64.SC2Map` must exist.

### Adding maps

burnysc2 looks for maps only two levels deep: `Maps\<name>.SC2Map` and `Maps\<folder>\<name>.SC2Map`. Maps placed deeper are not found, and the start window does not list them.

1. Put the `.SC2Map` file in a folder under `C:\Program Files (x86)\StarCraft II\Maps\`. The `Users` group can write there; no administrator needed.
2. Reopen the start window and the new map is in the list. On the command line it is `--map <file name>` (without `.SC2Map`).

**Ladder map packs**: Blizzard's ladder maps from 2017 to 2019 come in packs of 8–34 MB each (`Ladder2017Season1.zip` to `Ladder2019Season3.zip`, listed under "Map packs" in [Blizzard/s2client-proto](https://github.com/Blizzard/s2client-proto#map-packs)), at `https://blzdistsc2-a.akamaihd.net/MapPacks/<file>`. Unzip each into `Maps\` with the same password, and check that the maps end up one folder below `Maps` (move an inner folder up if the zip added a level). The spotter is written for 1v1, so pick two-player maps.

### Team maps

```powershell
uv run copilot maps make-team Flat64 2v2
```

This copies Flat64 and, in its map script, makes players 1 and 2 allies (with shared vision), players 3 and 4 allies, and the two teams enemies. It writes `Maps\Teams\Pinned\Flat64_2v2.SC2Map`; the original map is not touched. Each game is made from a copy of it with every player's start location written in, drawn at random, so the team maps live in `Pinned`, a folder burnysc2 does not search. Team maps directly in `Maps\Teams` (made by older versions, whose scripts move players) are not read.

- The spotter plays 2v2 on it (`--mode 2v2`, see [usage.md](usage.md#2v2)); a 2v2 made with the start window's + uses it.
- `--teammate` makes the teammate version, `Maps\Teams\Pinned\Flat64_2v2_teammate.SC2Map`, for the spotter's 2v2 teammate (`--teammate` on `play`; [usage.md](usage.md#2v2)). Its script also gives player 2's control and spending to player 1 (one way), lets player 2 spend player 1's money (the teammate does so only over `teammate.borrow_above`), keeps player 2's own computer AI from playing and from sending probes to gas, keeps you from selecting player 2's units, and shows player 2's bank to the spotter (two hidden marker units of player 2). Make the teammate maps again after an update that changes this. A computer ally does not play on it, and the teammate plays only on it.
- 2v3, 2v4 and 3v3: `uv run copilot maps make-team MAP 2v3` (or `2v4`, `3v3`, `3v3 --teammate`; 2v3 and 2v4 maps are always teammate maps) from a map with six or eight start locations (a 2v4 needs eight). Slowdive, a 4v4 ladder map, is the default for all three. Neither the Melee pack nor Blizzard's downloadable ladder packs (1v1 maps) has such a map, and this project ships no maps. The ones used in development are 3v3 and 4v4 ladder maps that Battle.net downloaded into its cache (`C:\ProgramData\Blizzard Entertainment\Battle.net\Cache`, `.s2ma` files with hashed names) when multiplayer lobbies were opened, copied from there into `Maps\` as `.SC2Map` files; the project has no tool for that. 4v4 is not played yet.
- `uv run copilot maps make-team Flat64 1v3` (or `1v2`): you, player 1, alone against the others, who are allies of each other.

## StarCraft II in another folder

The spotter looks for StarCraft II in this order and takes the first it finds:

1. the folder in the environment variable `SC2PATH`, when it is set;
2. `C:\Program Files (x86)\StarCraft II`, Battle.net's default;
3. the folder Battle.net recorded in `Documents\StarCraft II\ExecuteInfo.txt` (also when your Documents folder is moved or on OneDrive). That file is there once the game has been started once.

So a game installed on another drive is found once you have started it from Battle.net. `uv run copilot preflight` says which folder it uses and where that came from; the start window and `copilot maps` use the same folder. If it is still not found, point the spotter to the folder that holds `Versions` and `Maps`, in PowerShell, with your folder:

```powershell
setx SC2PATH "D:\Games\StarCraft II"
```

Then open a new PowerShell window (and reopen the start window): a window that was already open does not see the change.

## Voices

- **Chinese**: Settings → Time & Language → Language → add "Chinese (Simplified)" and tick "Text-to-speech" (untick "Set as my Windows display language" if you want to keep your display language). The coach speaks with the first Chinese voice it finds (for example Microsoft Huihui).
- **English**: the English voices Windows comes with (Microsoft David, Microsoft Zira).

The language is `auto` by default (`game.language`): the start window and `uv run copilot play` follow Windows' display language, Chinese on a Chinese Windows and English otherwise. The start window's switch (语言 中文 | English, right of the tabs; it remembers your choice), `--lang zh|en`, or `language:` in [your settings](#your-settings) choose another. When no voice of the game's language is installed, the game's output says so and the coach speaks the other language, if that one has a voice; with neither, the output says the coach is silent.

## Your settings

Your own settings go in `config\user.yaml`, in the spotter's folder. There is none until you make it; start from the example:

```powershell
cd $HOME\sc2-spotter
Copy-Item config\user.example.yaml config\user.yaml
notepad config\user.yaml
```

Remove the `#` before the lines you want, and write only what you change. Every setting, with its default and what it does, is in `config\default.yaml`, in the same sections; yours are merged over it. For example, other keys for turning the spotter on and off and for muting it:

```yaml
hotkeys:
  master: f13
  mute: f14
```

- Indent the lines under a section by two spaces, as in the example.
- `uv run copilot play`, the start window and the games it starts, `keytest`, `builds` and `runs` read it; the test commands (autotest, scenario, simtest, suite) do not. `--config FILE` on the command line goes on top of it.
- Updates keep it: the installer never touches it, and Git ignores it. Do not change `config\default.yaml` instead: an update replaces it.
- A setting the spotter does not know, or a value it cannot use, stops the game before it starts, with the file and the key named (from the desktop shortcut, in a message box):

  ```text
  config/user.yaml: settings the spotter cannot use:
    hotkeys.mastr: no such setting (a typo? every setting is in config/default.yaml)
  Change or remove these in config/user.yaml.
  ```

## The desktop shortcut

The installer makes it; by hand, in the spotter's folder:

```powershell
uv run copilot gui --shortcut
```

An "SC2 Spotter" shortcut with the spotter's icon (StarCraft II's, turned gold, with a green headset badge), or your own, [`images\icon.png`](../images/README.md), appears on the desktop. Double-click it to open the start window, with no console window; you can pin it to the taskbar or the Start menu. It runs `uvw.exe run --no-dev --directory <the spotter's folder> pythonw -m copilot.main gui` (uvw is uv's windowless variant). If you move the folder, run the command again. An older "SC2 Copilot" shortcut on the desktop that opens this folder's window is removed, so only the new one is left.

A shortcut cannot show a PNG, so the command writes the icon (`icon.png`, or the spotter's) into `runs\copilot-icon.ico`. After changing `icon.png`, run the command again. Windows Explorer caches shortcut icons: if the desktop still shows the old picture, run `ie4uinit.exe -show`, or sign out and back in.

When the window cannot open, a message box says why ([Troubleshooting](#troubleshooting)). How to use the window: [usage.md](usage.md#the-start-window).

## Mainland China

From mainland China, GitHub and the default servers of uv, Python and PyPI are often slow or out of reach. `-China` takes from mirrors in China whatever has one:

| What | Without `-China` | With `-China` |
| --- | --- | --- |
| uv | Astral's installer (astral.sh) | the uv package on USTC's or Tsinghua's PyPI mirror, checked against the mirror's sha256 |
| Python 3.12 | uv's default download | NJU's mirror (uv's default download if the mirror fails) |
| The packages | pypi.org | USTC's PyPI mirror |
| The install script and the spotter's code | GitHub | GitHub: no mirror |
| The map pack | Blizzard's server | Blizzard's server: no mirror |

In a PowerShell window:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1))) -China
```

It takes about a minute. A uv that is already on the computer is used as it is. Whether each server can be reached depends on your network; when a step fails, the installer names it.

**When raw.githubusercontent.com cannot be reached** (common in mainland China), the line fails before anything is installed. Then get the spotter's source ZIP another way, and run the installer that is in it with `-ZipPath`: the code then comes from that file, not from GitHub.

1. On the [Releases](https://github.com/kouxing2000/sc2-spotter/releases) page, download the latest release's **Source code (zip)**, `sc2-spotter-X.Y.Z.zip` (X.Y.Z is its version), into your Downloads folder, by whatever way reaches GitHub for you.
2. In PowerShell, with your file's name:

   ```powershell
   cd $HOME\Downloads
   Expand-Archive sc2-spotter-X.Y.Z.zip -DestinationPath sc2-spotter-zip
   powershell -ExecutionPolicy ByPass -File sc2-spotter-zip\sc2-spotter-X.Y.Z\install.ps1 -ZipPath sc2-spotter-X.Y.Z.zip -China
   ```

The installer puts the code from the ZIP in `%USERPROFILE%\sc2-spotter` and goes on as usual; afterwards you can delete the ZIP and the `sc2-spotter-zip` folder. To update, do the same with a newer release's ZIP.

**When `-China` installed uv, it is not on your PATH** (the desktop shortcut does not need it). To type `uv` commands, run this once, then open a new PowerShell window (the installer prints this line with uv's folder):

```powershell
& "$HOME\.local\bin\uv.exe" tool update-shell
```

The commands you type in the spotter's folder use the mirror too: the install writes USTC's addresses into the folder's `uv.lock`, so the developers' tools that the first `uv run` fetches come from there as well.

## Antivirus and SmartScreen

Some antivirus programs warn about the spotter or its installer. What they react to:

- **The install line** downloads a script and runs it at once (`irm ... | iex`), as some malware does. You can read [`install.ps1`](../install.ps1) before you run it, or [install by hand](#installing-by-hand).
- **A keyboard and mouse hook for all of Windows** (the pynput library): to catch the mouse side buttons and the hotkeys (the scout key, Ctrl+E) while you play, the spotter receives every key press and mouse button of the whole system while a game runs (and during `copilot keytest`). It acts only on the keys it is set to, keeps no record of the others, and sends none.
- **PowerShell started for each voice line**: the coach speaks with Windows' own speech (System.Speech), through a short PowerShell script started for each line. The script is the same every time; the words travel in an environment variable.

What the spotter never does:

- read the game's memory;
- simulate keyboard or mouse input: it commands units only through Blizzard's bot API;
- connect to Battle.net, or play anything but local, offline games against the built-in AI that it starts itself;
- change anything in the StarCraft II folder, except maps it adds under `Maps\`.

It goes online only for what you ask for: the installer and uv (the code, Python, the packages), `copilot maps get-melee` (Blizzard's map pack) and the race emblems' download (Blizzard's site).

If your antivirus blocks or removes a file (uv.exe, or a file in `.venv\`), restore it and, if you trust the spotter, allow its folder in that program; if a file in `.venv\` is gone, delete the `.venv` folder and run the install line again, which makes it anew. Please tell us in an issue which program it was and what it said.

**SmartScreen** ("Windows protected your PC") checks programs started from files that a browser downloaded. The one-line install downloads with PowerShell, so it usually does not appear. If it does for a file you downloaded yourself, make sure the file came from github.com/kouxing2000/sc2-spotter or astral.sh before you go on.

## Uninstalling

Close the start window and any game first. What the spotter puts on your computer, and how to remove each:

1. **The spotter's folder**: `%USERPROFILE%\sc2-spotter` after the one-line install (or your `-Dir`, or your clone). It holds everything of the spotter's own: the code, `.venv\` (its Python packages), `runs\` (your games with their replays, summaries and logs; the start window's last choices), `config\user.yaml` and your pictures. Copy out of `runs\` what you want to keep, then:

   ```powershell
   Remove-Item -Recurse -Force "$HOME\sc2-spotter"
   ```

2. **The desktop shortcut** "SC2 Spotter": delete it, and unpin it from the taskbar or the Start menu if you pinned it.
3. **The game lock**: `%USERPROFILE%\.sc2-copilot-game.lock` (and `.sc2-copilot-game.lock.2`) is there only while a game runs, or after one was killed; delete it if it is there.
4. **In the StarCraft II folder**: the map pack in `Maps\Melee` and the team maps in `Maps\Teams\Pinned`. Delete them if nothing else uses them (other StarCraft II bots use the Melee pack too). Nothing else there was changed.
5. **`SC2PATH`**, if you set it:

   ```powershell
   [Environment]::SetEnvironmentVariable("SC2PATH", $null, "User")
   ```

6. **uv, its Python and its cache**, only if nothing else on your computer uses uv (other Python projects may). In this order, while uv is still there (when uv is not on your PATH, write `& "$HOME\.local\bin\uv.exe"` where it says `uv`):

   ```powershell
   uv cache clean
   Remove-Item -Recurse -Force "$(uv python dir)"
   Remove-Item -Recurse -Force "$(uv tool dir)"
   Remove-Item "$HOME\.local\bin\uv.exe", "$HOME\.local\bin\uvx.exe", "$HOME\.local\bin\uvw.exe"
   ```

   `%USERPROFILE%\.local\bin` is where the installer puts uv (`(Get-Command uv).Source` shows where yours is). Astral's installer also added that folder to your PATH: if nothing else is in it, remove it under Start → "Edit environment variables for your account" → Path.

## Troubleshooting

**`uv run copilot preflight` is not READY.** Each `[FAIL]` line has a `fix:` line under it: do what it says, then run preflight again. The usual ones:

- *StarCraft II not found*: start the game once from Battle.net, or set `SC2PATH` ([StarCraft II in another folder](#starcraft-ii-in-another-folder)).
- *game binary: no ...\Versions/Base<build> folder*: Battle.net has not finished installing or updating the game; let it finish.
- *maps folder* or *map Simple64*: `uv run copilot maps get-melee` ([Maps](#maps)).
- *ids*: a StarCraft II patch changed something the spotter uses: [update the spotter](#updating), then run preflight again; if it still fails, open an issue with the output. `[warn]` on the ids line (a game version newer than the spotter knows) needs nothing unless a game goes wrong.

**The install line fails at once.**

- *The remote name could not be resolved* or *Unable to connect to the remote server* for raw.githubusercontent.com: your network does not reach GitHub. In mainland China: [Mainland China](#mainland-china).
- *running scripts is disabled on this system*: the line was typed without `-ExecutionPolicy ByPass`; use the lines exactly as written.

**The installer stopped** with `Stopped at step N: ...` and the reason. Fix it and run the line again; what is done stays done. Some reasons:

- *... is a Git clone*: update it with `git pull` and `uv sync`, or install somewhere else with `-Dir`.
- *... already has files that this installer did not put there*: choose a new or empty folder with `-Dir`.
- *SC2 Spotter is running from ...*: close the start window and the game, then run it again.
- *This uv ... is too old and could not update itself*: update uv the way you installed it (for example `winget upgrade astral-sh.uv`).
- Steps 1 or 2 from mainland China: add `-China`.

**Double-clicking the shortcut shows a message box, or nothing.** The message box says why the window could not open and names the log, `runs\start-gui-error.log` in the spotter's folder. If nothing appears at all, open PowerShell in the spotter's folder and run `uv run copilot gui`: the error is printed there. Then run `uv run copilot preflight`; if it says READY and the window still does not open, open an issue and attach `runs\start-gui-error.log`.

**"Another game is running"**, or exit code 4: only one game you play can run at a time. Close the other game or wait for it to end; a game whose process is gone frees the lock by itself.

**No voice.**

- The game's output (the start window's pane, or the console) says so when Windows has no voice for the game's language: add one ([Voices](#voices)).
- The back side button (mouse4) mutes the voice; press it again, or type `!voice on`.

**The mouse side buttons do nothing.** `uv run copilot keytest` shows what the spotter receives when you press a button or key; choose other keys in [your settings](#your-settings). An antivirus program can block the keyboard and mouse hook ([Antivirus and SmartScreen](#antivirus-and-smartscreen)).

**No team games in the start window** (**+ Add** is greyed and says there is no map): make the team maps once ([Team maps](#team-maps)), then reopen the window.

**The game ended when you chose Restart in StarCraft II's menu.** StarCraft II's own Restart cuts the spotter's connection, so the spotter ends there. Type `!restart` in the game chat instead ([usage.md](usage.md#restarting-a-game)).

**"Preparing game data" at the first start** takes a while: StarCraft II downloads the game data of its language ([What you need](#what-you-need)). Wait for it once.

**A message about `config/user.yaml`**: a setting there has a typo or a value the spotter cannot use; the message names the key ([Your settings](#your-settings)).

**Your antivirus blocked or removed a file**: [Antivirus and SmartScreen](#antivirus-and-smartscreen).

**Asking for help**: [open an issue](https://github.com/kouxing2000/sc2-spotter/issues/new/choose), in English or Chinese. For a game that went wrong, type `!bug` and a note in the game chat at that moment; after the game, zip its folder, `runs\<time>\` (the start window's "Open run folder"), and attach it to a **Bug report** ([usage.md](usage.md#what-each-game-records)). For a setup problem, paste the output of `uv run copilot preflight`.
