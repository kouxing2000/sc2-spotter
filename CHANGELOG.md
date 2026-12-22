# Changelog

All notable changes to SC2 Spotter are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/). The command stays `copilot` (`uv run copilot play`, `uv run copilot gui`).

## [Unreleased]

## [0.1.2] - 2026-12-22

### Fixed

- The start window in Chinese is drawn in a Simplified Chinese font (Microsoft YaHei UI). It named none, so on an English Windows Tk took a Traditional Chinese one: 关 and other characters in another shape, commas and colons in the middle of the line. The log under Start draws its Chinese the same way, in either language.
- The log under Start keeps the last 2,000 lines of the game's output, so you can scroll back through it. It kept only the last 4 (the whole output was in `runs\start-gui.log` all along).

## [0.1.1] - 2026-12-21

### Added

- A one-line install for Windows, no Git and no administrator rights needed: `powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1 | iex"` ([`install.ps1`](install.ps1)). It installs uv if needed, downloads the latest release into `%USERPROFILE%\sc2-spotter` (`-Dir`), installs Python and the packages (`uv sync --no-dev`), offers the Melee map pack (after Blizzard's license), runs `copilot preflight`, makes the desktop shortcut and opens the start window. Every step says what it does, in English or Chinese. Running the same line again updates: the new code replaces the old, files the new version no longer has are removed, and your `runs\`, pictures, `config\user.yaml` and `.venv` stay. `-China` uses mirrors for mainland China (uv from a PyPI mirror, packages from USTC's PyPI mirror, Python from NJU's); `-Ref`, `-ZipPath`, `-AcceptMapLicense`, `-NoShortcut`, `-NoLaunch`, `-Lang` are the other options.
- `copilot maps get-melee`: downloads Blizzard's Melee map pack (Simple64 and the other test maps) into StarCraft II's `Maps\Melee`, after showing Blizzard's AI and Machine Learning License and asking you to type `yes` (`--accept-license` to skip the question, `--lang zh|en`). It does nothing when Simple64 is already installed, and never leaves a half-written Melee folder behind.
- Your own settings file, `config/user.yaml`: copy `config/user.example.yaml` (in PowerShell, in the spotter's folder: `Copy-Item config\user.example.yaml config\user.yaml`) and write only what you change, in the same sections as `config/default.yaml` (the language, the display mode, the hotkeys...). It is not in git, so `git pull` never overwrites it; `uv run copilot play`, the start window and the games it starts, `keytest`, `builds` and `runs` read it, the test commands do not, and `--config FILE` goes on top of it. A mistake in it stops the game before it starts with the file and the key named, for example `config/user.yaml: settings the spotter cannot use:` / `  hotkeys.mastr: no such setting (a typo? every setting is in config/default.yaml)`.

### Changed

- The install and troubleshooting guides are written for players: the README starts with the one-line install (what you need, how to open PowerShell, the line and the line for mainland China, what happens next, how to update) above the feature tables, and [docs/setup.md](docs/setup.md) / [docs/setup.zh.md](docs/setup.zh.md) now cover the installer's steps and options, updating, installing by hand with Git or a ZIP, the maps, StarCraft II in another folder, mainland China (with a ZIP install for when raw.githubusercontent.com is blocked), antivirus and SmartScreen prompts, your settings in `config\user.yaml`, uninstalling and a troubleshooting list. Notes for developers moved out of the player guides into CONTRIBUTING.md and docs/manual-testing.md.
- The desktop shortcut runs `uvw run --no-dev ...`: an install without the developers' tools (pytest, mypy, ruff) no longer gets them at the first start. Run `uv run copilot gui --shortcut` again to update an existing shortcut; in a developer's checkout nothing is removed.
- StarCraft II installed outside `C:\Program Files (x86)` (on `D:`, say) is found without `SC2PATH`: when the environment variable is not set and the default folder is not there, the spotter takes the folder Battle.net recorded after the game's first start (`ExecuteInfo.txt` in your Documents folder, also when Documents is moved or on OneDrive). `uv run copilot preflight` says where the folder came from; the preflight, the start window and `copilot maps` all use the same one.
- `uv run copilot preflight` speaks to players: when StarCraft II is not found it says how to point to an install in PowerShell (`setx SC2PATH "D:\Games\StarCraft II"`, then a new PowerShell window) before it mentions installing; ids that changed in the game but that the spotter does not use show as `[ok]`; a game version newer than the spotter knows, or an id the spotter uses that changed, says what to do (update the spotter, or open an issue with the output). The details for developers moved to `uv run copilot preflight --verbose`.
- The language follows Windows' display language by default (`game.language: auto`: Chinese for any Chinese Windows, else English), for `uv run copilot play` as for the start window, so an English Windows no longer gets a Chinese coach. `zh` or `en` set in your settings, `--lang`, or the window's language switch still win.
- When no voice of the game's language is installed, the coach now says so for Chinese as well as English, and speaks the other language if that one has a voice; with neither installed it says the coach is silent, instead of saying nothing.
- `uv run copilot --help` is for players: it says where to start (`uv run copilot gui`, or `uv run copilot play`), lists the players' commands (gui, play, preflight, screens, keytest, maps, runs, builds, images) and where your settings go; the developer commands (autotest, simtest, scenario, suite, integrate, spike, docs) are in a short list "for developers" at the end and work as before.

### Fixed

- The start window no longer says "No maps found" when StarCraft II itself was not found: it says so, and how to point to an install (start the game once from Battle.net, or `setx SC2PATH "D:\Games\StarCraft II"` in PowerShell).
- The start window's note on a missing 2v2 teammate map named the wrong folder; it now gives the command that makes one: `uv run copilot maps make-team Flat64 2v2 --teammate`.
- The bug report template called the start window's command line "Same as"; it is **Command ▸** under START GAME.
- A start window that cannot open (a mistake in your settings, Tk missing, any error before the window is up) no longer vanishes without a word when started from the desktop shortcut: a Windows message box, in your language, says that the window could not open and why, what to try (`uv run copilot preflight`, then an issue with the log), and names the log, `runs\start-gui-error.log`, which has the details.

## [0.1.0] - 2026-12-20

The first public release: a practice partner for StarCraft II games against the computer. It plays your side with you, takes a unit for a moment when it needs help, takes care of routine macro, and coaches you through a build order by voice, in Chinese or English. Tested with StarCraft II 5.0.17 (Base98745) on Windows 10.

### Added

#### How it works with you

- The spotter takes a single unit only for a moment, and the moment you give that unit an order it is yours again; it then leaves the unit alone for 3 seconds, longer if you keep taking it back (3, 6, 12 s).
- Every unit it holds has a colored circle and an ASCII label on the game screen (`AI-dodge`, `AI-split`, ...), and a line at the top left shows its state.
- `!on` / `!off` or the mouse's front side button turns the whole spotter on and off; the back side button mutes the voice.
- Every assist has a switch: set it before the game (the start window's Assists tab, or `--assist`) or in the game with its chat command (`!kite off`, `!gas remind`).

#### Micro

- 12 micro assists, each on or off: dodge spells (Psionic Storm, Corrosive Bile, Lurker spines, nukes; flyers too), split against Banelings, retreat badly hurt ranged units, blink hurt Stalkers back, join fights you can win, kite, air shoots anti-air first, armed enemies first, dodge fire from units you cannot see, keep formation on a long attack-move, keep support units safe, and one-key scouting (Ctrl+E by default) with a choice of what the scout does afterwards.
- When two assists want the same unit: dodge spells, then split, then blink back, then retreat.

#### Macro automation

- 23 macro assists, each `off`, `remind` (the coach tells you) or `auto` (the spotter does it):
  - all races: idle workers, supply, workers, gas, cancel a dying building for the refund, set up Siege Tanks, Widow Mines and Lurkers when they stop, and make the build's current step when you fall behind (off by default);
  - Terran: repair, Stimpack, Yamato Cannon, scans, MULEs;
  - Protoss: safe Adept shades, Feedback, Prismatic Alignment, Guardian Shield, Oracle beam off, Chrono Boost;
  - Zerg: Transfuse, Corrosive Bile, inject, enough Queens, creep tumors.
- Auto grouping: new army units join a control group (2 by default), your own group (1) is never touched, and production buildings can get a group too.

#### Coach and builds

- A voice coach (Windows' built-in text-to-speech) that says each next build step with its hotkeys, what to make in an idle building, when money is ready, when you fall behind, what to build first, when to scout and what was seen, and the build's battle plan (defend, harass, attack). Build steps and the plan's calls also go to the game chat.
- 49 build orders: 20 Protoss, 15 Terran, 14 Zerg, with a default build for each matchup. 37 are adapted from public build guides (mostly Spawning Tool) and name their source in the file; the rest are simple examples and builds of our own for small-map team games. Switch in the game with `!build KEY`, change the army mix with `!army NAME`.
- A build is one YAML file in `builds/<race>/`, no Python needed, with a commented template (`builds/TEMPLATE.yaml`).
- `copilot builds --check` checks a build file without a game: tech order, race, supply and time order, the words in both languages. `--game` then plays one unattended game with a simulated player following the build and gives a PASS or FAIL verdict, in under 4 minutes.
- Reinforcements for the Computer: after a fight you won, `!reinforce` gives the Computer another army (70% of yours by default, 50-150% to choose), so a won fight is not the end of the practice. Only in games you play.
- After each game, a summary: how often each assist stepped in and how often you took units back, supply-blocked time, how far the build got. `!bug` in the chat marks a moment to find later in the replay and the log; `copilot runs` lists your last games with totals.

#### Team games

- 1v1, 2v2, 2v3, 2v4 and 3v3, and you alone against two or three computers (1v2, 1v3).
- Allies can be StarCraft II's computer or the spotter's own teammate, which plays a second army beside you. In 2v3 and 2v4 the teammate is Terran by default: it holds the way in with sieged tanks, joins your attacks and pushes on its own near max supply.
- Each team game draws its start locations: your side together, every enemy across the map.
- `copilot maps make-team MAP MODE` makes the team versions of a map (the original map is not touched).

#### Start window and tools

- A start window (`uv run copilot gui`, or a desktop shortcut from `uv run copilot gui --shortcut`): your race and allies, each computer's race, difficulty (VeryEasy to CheatInsane) and style, the map, the build, every assist switch, display mode and monitor, in Chinese or English. It shows the same game as a `copilot play` command.
- `!restart` plays the game again from the start in a few seconds, on the same StarCraft II.
- When a game ends the replay is saved at once and StarCraft II stays on its Victory or Defeat screen for 60 seconds; clicking "Score Screen" closes it instead of leaving a black window.
- Old replays and test runs are cleaned up as each game starts (your 5 newest games keep their replays); `copilot runs prune` does it at once.
- `copilot preflight` checks the setup; `copilot keytest` shows what a key or mouse button is read as; `copilot screens` lists the monitors.

#### For contributors

- CI on Windows: ruff, ruff format, mypy and about 3,100 unit tests, none of which start StarCraft II.
- About 95 game scenarios (`copilot scenario`), most of them small scenes set up with debug commands, a simulated player (`copilot simtest`), named test suites (`copilot suite lean`, `--changed` for only what a change can affect), and a 4-minute wall-clock limit on every test.
- Every command to the game goes through one place, `CommandLedger`, and a test checks the source for any other.
- English code, configuration, comments and documentation, with the user guides also in Chinese. [docs/architecture.md](docs/architecture.md) maps the code and says where to add things; [docs/manual-testing.md](docs/manual-testing.md) lists the checks that need a person at the keyboard. The development log and the original specification (in Chinese) stay in git under the `dev-history` tag.
- Error messages, summaries, help texts and scenario descriptions give their reasons in plain words, without citing the development log; the test time-limit messages name the configured limit (`limits.max_wall_s`).

#### Safety and offline play

- Runs only in local, offline games against StarCraft II's built-in AI, started by the spotter itself through Blizzard's official bot API (burnysc2).
- No reading of game memory, no simulated keyboard or mouse input, no Battle.net, no ladder. Nothing in the StarCraft II folder is changed, except maps placed in `Maps\`.
- Opens no network service; everything it records stays in the repository's `runs\` folder.

### Known limits

- Windows only. The Mac version of StarCraft II has no bot API, so the spotter cannot run on a Mac.
- Runs from source: Git, [uv](https://docs.astral.sh/uv/) and a few commands (README, Quick start); there is no installer yet.
- Only games against the computer that the spotter starts itself. It cannot load a saved game, join a Battle.net game or be used on the ladder.
- Team games need team maps, made once with `copilot maps make-team` (for example `copilot maps make-team Flat64 2v2`). The Melee map pack's maps have at most four start locations: enough for 2v2 and 1v2 (a 1v3 there puts one computer on your side). 2v3, 2v4 and 3v3 need a map with six or eight start locations, which the Melee pack does not have. 4v4 is not supported yet.
- The spotter's 2v2 teammate is early: it plays its own army but does not plan with you or talk yet.
- Text drawn on the game screen is English only (StarCraft II does not draw Chinese there); the voice, the chat lines and the start window are Chinese or English. The Chinese voice needs Windows' Chinese text-to-speech installed.
- StarCraft II's own menu Restart cuts the spotter off: use `!restart`. A game the spotter starts has no score screen.
- One game you play at a time on a machine.
- After a StarCraft II patch the first start may download game data before the API opens; run `copilot preflight` again.
- Most games played by a person so far were Protoss and Terran; Zerg has had the least real play (the automated tests cover all three races).

[Unreleased]: https://github.com/kouxing2000/sc2-spotter/compare/v0.1.2...HEAD
[0.1.2]: https://github.com/kouxing2000/sc2-spotter/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/kouxing2000/sc2-spotter/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/kouxing2000/sc2-spotter/releases/tag/v0.1.0
