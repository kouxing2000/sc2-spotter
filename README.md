# SC2 Copilot

**English** | [中文](README.zh.md)

> **声明**：本项目和暴雪娱乐（Blizzard Entertainment）没有关系，没有得到暴雪的认可或支持。StarCraft 是暴雪娱乐的商标。副驾只在本地、对电脑的离线局里运行，所有状态和指令都走暴雪官方的 bot API：不读游戏内存，不模拟键盘鼠标，连不上 Battle.net，不能用在天梯或任何联网对局里。
>
> **Disclaimer**: this project is not affiliated with or endorsed by Blizzard Entertainment. StarCraft is a trademark of Blizzard Entertainment, Inc. The copilot runs only in local, offline games against the built-in AI, through Blizzard's official bot API: it does not read game memory, does not simulate keyboard or mouse input, cannot connect to Battle.net, and cannot be used on the ladder or in any online game.

A StarCraft II copilot that runs on your own computer. You and the bot control the same side at the same time:

- **Micro**: the bot takes over a single unit for a moment, only when it has to (dodging spells, splitting against banelings, blinking back, retreating at low HP), and hands it back the moment you give that unit an order.
- **Macro**: it trains workers, builds supply, repairs, uses Chrono Boost, injects larvae, and moves workers between bases.
- **Coach**: voice reminders about macro in Mandarin (or English), and the next step of a build order as you play it.

It runs only in local games against the computer started by python-sc2 (burnysc2), and all state and commands go through Blizzard's official bot API: no memory reading, no simulated keyboard or mouse, no Battle.net. Terran, Protoss and Zerg are all playable. The full design is in [`docs/design.md`](docs/design.md); progress and deviations from the design are in [`docs/progress.md`](docs/progress.md).

**The design and development documents in [`docs/`](docs/) are written in Chinese**, and so are the notes some build files quote. The code, the configuration and this README are in English, and so are the comments, but many comments (in the code and in the configuration files) quote the author's requests in the original Chinese, to show where a behavior came from; the English around a quote says what it asks for. The start window, the coach and the in-game chat commands work in both languages (section 2, item 8).

The project runs on Windows (developed and tested on Windows 10). The macOS build of StarCraft II 5.0.17 does not open the bot API, so the copilot does not run on a Mac; see gate G0 in [`docs/progress.md`](docs/progress.md).

## What it looks like

![Micro: the copilot moves marines out of a Psionic Storm, then splits them against banelings](docs/media/micro.gif)

Micro in real time: a High Templar storms marines held in place and the copilot pulls each one out (`AI-dodge`), then banelings run in and it spreads the marines (`AI-split`); these are staged test scenes (`copilot scenario storm`, `copilot scenario banelings`) whose enemy units the test spawns.

![The coach during a Terran opening: the next build step on the screen and in the chat](docs/media/coach.gif)

The coach during a Terran opening, at twice real time: the top left shows the build's next step with its hotkeys, what to make, the battle plan and scouting, and each line it speaks also goes to the chat ("Money's ready: Factory", "Barracks idle: make Marine"), while a simulated player builds and the copilot trains SCVs and supply.

![The start window in English](docs/media/start-window-en.png)

The start window (section 2): your race, the computer's race, difficulty and style, the coach's build and the map, the same game as a command, and Start; every assist is on the Assists tab.

![Marines taken over by the copilot, each with a circle and an AI-dodge label](docs/media/dodge-storm.png)

Every unit the copilot has taken over gets a circle and a label, here `AI-dodge` under a Psionic Storm.

![The coach's lines on the screen and in the chat](docs/media/coach-en.png)

The coach on the screen (`Next:`, `Make:`, `PLAN:`, `SCOUT:`) and in the chat; the StarCraft II client on this machine runs in Chinese, which is why the game's own labels, such as the chat's sender, are Chinese.

## 1. Setup (once)

The step-by-step setup used for this project (in Chinese, written for Windows 10 under Boot Camp: Battle.net, uv, the bot API port check, voices) is "Windows 环境准备" (Windows setup) in [`docs/manual-test.md`](docs/manual-test.md). In short:

1. Install StarCraft II with Battle.net (the free version is enough), in the default folder `C:\Program Files (x86)\StarCraft II`. Start it once from Battle.net, wait for the main menu, then quit. If you install it somewhere else, set the environment variable `SC2PATH` to that folder.
2. Maps: download Blizzard's [Melee map pack](https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip); the zip password is `iagreetotheeula` (by entering it you accept Blizzard's [AI and Machine Learning License](https://blzdistsc2-a.akamaihd.net/AI_AND_MACHINE_LEARNING_LICENSE.html)). Afterwards `C:\Program Files (x86)\StarCraft II\Maps\Melee\Simple64.SC2Map` must exist. More maps: section 6.
3. Install [uv](https://docs.astral.sh/uv/): `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`. uv sets up Python 3.12 by itself. If your shell runs inside a packaged Windows app (an MSIX app, such as the Claude desktop app), files it writes under `AppData` are redirected into the app's own folder, where nothing outside the app sees them; set the user environment variable `UV_PYTHON_INSTALL_DIR` to a folder outside `AppData` first (for example `C:\Users\<you>\.local\share\uv\python`).
4. Get the code and install the dependencies:

   ```powershell
   git clone https://github.com/kouxing2000/sc2_assist.git
   cd sc2_assist
   uv sync
   ```

   `pyproject.toml` sets `exclude-newer = "7 days"`: uv only uses releases published more than 7 days ago.
5. Check the setup: `uv run copilot preflight`; the last line should be `result: READY`. If it is not, do what its `fix:` line says. The line before it, `ids:`, compares burnysc2's ids with the game's own `stableid.json`: `[warn]` means an id changed that the copilot does not use, `[FAIL]` one it does use changed (no game starts then), `[skip]` the file is not there yet (it appears once the game has run).
6. Chinese voice: Settings → Time & Language → Language → add "Chinese (Simplified)" and tick "Text-to-speech" (step 9 of the Windows setup in [`docs/manual-test.md`](docs/manual-test.md)). The coach speaks with the first Chinese voice it finds (for example Microsoft Huihui). English coaching uses the English voice Windows comes with (section 2, item 8).

## 2. Starting a game: "SC2 Copilot" on the desktop

**The first time**: run this once in PowerShell in the repository folder, and an "SC2 Copilot" shortcut (with the StarCraft II icon) appears on the desktop:

```powershell
uv run copilot gui --shortcut
```

From then on, **double-click it** to open a window, with no black console window. You can pin the shortcut to the taskbar or the Start menu. It runs `uvw.exe run --directory <repository> pythonw -m copilot.main gui` (uv's windowless variant); if you move the repository, run the command above again.

Every item in the window has a default (your choices from the last game; the first time, the configuration's):

1. **Your race**, **Computer**: click a race card, terran / protoss / zerg / random (random: SC2 picks one when the game starts)
2. **Difficulty** (the row of colored blocks beside it, harder to the right; purple are the three cheating levels): VeryEasy, Easy, Medium, MediumHard, Hard, Harder, VeryHard, and the cheating CheatVision (sees the whole map), CheatMoney (extra income), CheatInsane (both, and faster)
3. **Computer's style**: RandomBuild (the computer picks), Rush (early pressure), Timing (a timing attack), Power (a big army push), Macro (economy first), Air (air units)
4. **Map**: the maps actually installed in `Maps`, Simple64, Simple96 and Simple128 first, the Flat and Empty test maps last, marked `(test)`. On the right: the map's own minimap (read from the `.SC2Map` file), the folder it is in, and how many start locations it has. A test map's minimap is one plain color (the editor saved it without terrain), so the window marks its start locations with green dots and says `test map: no terrain in its minimap` below; Empty128 has no start locations at all, and the box says `no start locations`
5. **Coach build**: first the default build for this matchup, then your race's other builds (each with a one-line description, as `uv run copilot builds` lists them), last none (no build; the coach still reminds you about supply, idle workers and so on). The list changes with your race; with a random race you can only pick the default or none, because the race is not known before the game.
6. **Assist switches**: on the second tab, **Assists**. On the left are the micro assists (dodge, split, retreat, blink, join the fight, each on / off), the coach and auto grouping (on / off), and below them the three control groups auto grouping uses: the group new units join (default 2); the group you make yourself, which the copilot leaves alone (default 1, or none); the group production buildings join (default 4, only used when "Group production buildings" is on). Choose from 0–8, all three different; the drop-downs list only free ones, and 9 belongs to the copilot (it keeps your selection there for a moment), so it cannot be chosen. On the right are the macro assists (idle workers, supply, workers, gas, each off / remind / auto: off / remind only / do it), and below them your race's own (Terran auto repair; Protoss Chrono Boost; Zerg inject, queens, creep). With a random race all three races' are shown, and the copilot uses those of the race SC2 gives you. Each row ends with the chat command that switches it in the game (for example `!gas`). A changed item's name turns blue, and the tab's title says how many are changed (`Assists (2 changed)`); **Reset to defaults** sets them all back to the configuration's defaults. The list is read from the code and the configuration, so assists added later show up here by themselves.
7. **Mode** (MODE, top right): 1v1, 2v2, 3v3, 4v4. A mode can only be chosen when `Maps\Teams\` has a team map for it with enough start locations (for example `Flat64_2v2`, made by `uv run copilot maps make-team Flat64 2v2`); the others are greyed out and say `no team map yet`. In 2v2, the computer column becomes OPPONENT 1 (the coach's build is chosen by its race), and two rows appear below it: Your ally and Opponent 2, each with its own race, difficulty and style, any of them random; the map list keeps only the 2v2 team maps, with a note that the start locations are random and your ally may be across the map. 1v1 works as before, and team maps never show in the 1v1 list (on a team map, player 2 is your ally). All of it is saved in `runs\start-last.json`; a file saved before modes existed means 1v1.
8. **Language** (right of the tabs, 语言 中文 | English): the window's text, the build names and descriptions, the coach's voice and chat, `!help` and `!status` all switch to this language; the default is Chinese. One click switches the window at once and saves the choice in `runs\start-last.json`; on the command line it is `--lang zh|en` (`play`, `gui`, `autotest`, `simtest` and `scenario` take it). English uses the English voice Windows comes with (Microsoft David); if there is no English voice, the game speaks Chinese and says so once. The text drawn on the game screen is English in both languages (Chinese cannot be drawn there, spike S4).

The window never gets taller than the screen (less the taskbar): a tab that does not fit scrolls (with the mouse wheel too), and "Same as" and **Start game** stay in view.

Below them, "Same as" is the equivalent `copilot play` command (changed assists become arguments such as `--assist auto_gas=off`), and "Copy" copies it for PowerShell. Press **Start game**:

- StarCraft II opens its own window; the copilot's voice and the mouse side buttons work as usual.
- The window does not freeze; a pane at the bottom shows the game's output (for example `[copilot] random race: SC2 gave you zerg`).
- When the game ends (or you leave it with F10 in SC2), the window shows the result, for example `Victory as zerg (random), game time 12:34`, with the post-game summary below it; "Open summary" opens `summary.json` in Notepad, "Open run folder" opens the game's folder (the replay is there too), and "Open log" opens all of the game's output (`runs\start-gui.log`).
- Closing the window during a game does not stop the game.
- The switches are what you chose from the first second; in the game you can still change them with chat commands (for example `!gas auto`). One exception: if auto grouping (auto_group) is off at the start, `!group on` cannot turn it on in that game (what it needs is not set up at the start). "Group production buildings" (auto_group_buildings, off by default: finished Barracks, Gateways, Hatcheries and so on join group 4; group 9 is the copilot's) can also only be set before the game, and has no chat command. The three group numbers can only be chosen before the game too; in the game, `!status` says which groups are in use (for example "Auto grouping on (group 3, not 1)").

Your choices are saved in `runs\start-last.json` (the assist switches too, for every race), so the window opens with the last game's choices.

**Using official pictures**: put PNG files in the repository's [`images\`](images/README.md) folder and reopen the window. `terran.png`, `protoss.png`, `zerg.png` and `random.png` replace the emblems drawn on the race cards; `maps\<map name>.png` (for example `maps\Simple64.png`) replaces that map's minimap preview. Any size works, and transparency is kept; only PNG is read. Git ignores the pictures in this folder, so official pictures stay on your computer. The icon of the window, the taskbar and the left of the title bar is StarCraft II's own, read straight from the installed `StarCraft II.exe`.

**If you prefer the command line**: the window's "Same as" line (Copy copies it) is the same game as a `uv run copilot play ...` command you can run in PowerShell; the arguments are in the next section.

Only one game can run on a machine at a time: while another game is running, the window says "Another game is running" and the command line exits with code 4, and neither starts a game (the lock file is `C:\Users\<you>\.sc2-copilot-game.lock`).

## 3. `copilot play`: starting a game from the command line

This is what the start window runs in the end (the window's "Same as"). Arguments you leave out take their values from [`config/default.yaml`](config/default.yaml).

| Argument | Values | Default |
| --- | --- | --- |
| `--race` | `terran` `protoss` `zerg` `random` | `terran` |
| `--vs` | `terran` `protoss` `zerg` `random`, or `race:difficulty:style` (for example `zerg:Hard:Rush`); in 2v2 one per opponent, separated by commas | `zerg` |
| `--mode` | `1v1` `2v2` (`3v3` and `4v4` have no maps yet and are refused) | `1v1` |
| `--ally` | your computer ally in 2v2, `race:difficulty:style` | a random race, the first opponent's difficulty |
| `--difficulty` | `VeryEasy` `Easy` `Medium` `MediumHard` `Hard` `Harder` `VeryHard` `CheatVision` `CheatMoney` `CheatInsane` | `Medium` |
| `--ai-build` | `RandomBuild` `Rush` `Timing` `Power` `Macro` `Air` | `RandomBuild` |
| `--map` | the file name of any map in `Maps` (without `.SC2Map`) | `Simple64` |
| `--build` | a key listed by `uv run copilot builds`, a build file, or `none` | the matchup's default build |
| `--assist` | `name=value`, more than once or joined with commas: `off` `remind` `auto` for the macro assists, `on` `off` for the others; the name is the id (`auto_gas`) or the chat command's word (`gas`); auto grouping's groups: `army_group=3`, `exclude_group=1` (or `none`), `buildings_group=4`, 0–8, all three different (9 is the copilot's) | the configuration's values |
| `--config` | a YAML file with only the keys to change, merged over `config/default.yaml` | none |

```powershell
uv run copilot play --vs zerg --difficulty Medium                    # Terran vs Zerg (default build 3rax)
uv run copilot play --race protoss --vs terran --difficulty Hard --ai-build Rush
uv run copilot play --race random --vs random --map Flat64           # both random; the summary says which race you got
uv run copilot play --race zerg --vs protoss --build roach           # choose a build
uv run copilot play --build none                                     # no build
uv run copilot play --assist auto_gas=off --assist join=off           # auto gas and join off from the start
uv run copilot play --race zerg --assist creep=remind,coach=off       # creep only reminds, the coach is quiet
uv run copilot play --assist army_group=3                            # new units go to group 3 (default 2)
uv run copilot builds                                                # every build, and each matchup's default
uv run copilot runs                                                  # the last 20 games and their totals (section 5)
```

With `--race random`, SC2 gives you a race the moment the game starts; only then does the copilot load that race's settings and build, and the terminal prints `[copilot] random race: SC2 gave you zerg; build: pool`.

**2v2**: you and a computer ally against two computers.

```powershell
uv run copilot play --mode 2v2 --ally protoss --vs zerg:Hard,terran   # the map defaults to Flat64_2v2
uv run copilot simtest --race zerg --mode 2v2 --ally terran --vs protoss,terran --strict
uv run copilot autotest --fast --mode 2v2 --ally protoss:Medium --vs zerg,terran --difficulty Easy
```

- **Map**: it needs a team map, `Maps\Teams\*_2v2`, made by `uv run copilot maps make-team Flat64 2v2`. Its map script makes players 1 and 2 allies (with shared vision), and players 3 and 4 allies.
  - 2v2 on a normal map (for example Simple64) is refused: SC2 would play it as a free-for-all.
  - 1v1 on a team map is refused too: it would make your opponent your ally.
  - Without `--map`, the map in `game.team_maps` is used.
- **Start locations**: random; your ally may be far away.
- **Result**: per team; you and your ally win or lose together. The post-game summary and `runs\index.jsonl` have `mode`, `allies`, `opponents`, and each player's result.
- **How the copilot treats your ally**: it does not touch your ally's units, and treats them neither as threats nor as targets. You see what your ally sees.
- **Coach**: when the two opponents are different races, the build and the matchup follow the first opponent, and the terminal says `vs 2 races, the matchup of the first`.

## 4. In the game

- **Mouse side buttons**: the front side button (mouse5) turns the whole copilot on and off, the back one (mouse4) mutes it. Change the hotkeys under `hotkeys:` in [`config/default.yaml`](config/default.yaml); keyboard keys work too (f1–f24, a–z, 0–9). `uv run copilot keytest` shows the name each key is read as.
- **Chat commands**: type them in the game's chat box (only messages that start with `!` count; see [`copilot/control/chat.py`](copilot/control/chat.py)):

  | Command | What it does |
  | --- | --- |
  | `!on` / `!off` | turn the whole copilot on / off (the master switch) |
  | `!dodge on\|off` | dodge spells (effect_dodge) |
  | `!split on\|off` | split against banelings (baneling_split) |
  | `!retreat on\|off` | retreat at low HP (low_hp_retreat) |
  | `!blink on\|off` | Stalkers blink back (blink_back, Protoss) |
  | `!join on\|off` | idle army nearby joins the fight (auto_join) |
  | `!kite on\|off` | kiting: ranged units with the longer range, no slower than the enemy, shoot and step back, and chase when it retreats (kite, label `AI-kite`); enemies they have no vision of (for example ones shooting down from high ground) are left alone |
  | `!unseen on\|off` | step out of fire you cannot see: a unit hit by an enemy it cannot see (usually on high ground without vision) is pulled out of its range, together with the units next to it that would be hit; units you have ordered since it was hit are left alone (unseen_fire, label `AI-unseen`), and the coach says "Unseen enemies on the high ground: pull back or get vision" |
  | `!march on\|off` | keep formation: when you attack-move far (6 units or more, a mixed army), the fast units stay at most 3 cells ahead of the slow core, and support units follow 2 cells behind; on contact everything is let go, and in the end it gives back your own attack-move (march, label `AI-march`) |
  | `!safety on\|off` | support units out of fire: a Medivac, Warp Prism, Observer and the like with nothing to do that is hit or in range falls back behind the army and then follows it; units healing, warping in or detecting do not move unless low on HP or targeted by many; loaded ones (drops) are left alone (support_safety, label `AI-safe`) |
  | `!voice on\|off` | voice (mute) |
  | `!coach on\|off` | the coach's reminders; the voice itself stays on |
  | `!group on\|off` | newly made army units go to control group 2; group 1 is the one you make yourself, and its units are taken out of group 2 (auto_group; change the groups on the start window's Assists tab, or `--assist army_group=3`) |
  | `!build list` / `!build KEY` / `!build off` | list the builds, change the build, no build |
  | `!army list` / `!army NAME` | list / change the current build's army composition |
  | `!work off\|remind\|auto` | idle workers go mining (idle_worker): off / remind only / do it |
  | `!repair off\|remind\|auto` | auto repair (auto_repair, Terran) |
  | `!supply off\|remind\|auto` | build supply (auto_supply) |
  | `!scv off\|remind\|auto` | train workers (auto_worker) |
  | `!gas off\|remind\|auto` | send 3 workers to a gas building as soon as it is done (auto_gas, all three races) |
  | `!cancel off\|remind\|auto` | cancel what is about to die before it is done: buildings in progress and Zerg cocoons (auto_cancel, all three races). A building gives back 75% and a Zerg drone comes back; a cocoon gives back its unit. Research, units in training and upgrades such as Lair or Orbital Command are refunded by the game when the building dies, so they are not cancelled. remind: says "Cancel it now!" |
  | `!deploy off\|remind\|auto` | siege and unsiege: Siege Tanks, Widow Mines, Liberators and the like set up when they stop and pack up before they move (auto_deploy, all three races; Terran also takes `!siege` and `!tank`) |
  | `!plan on\|off` | the battle plan: when the build's defend / harass / attack phases begin and how the army splits (the coach's plan; also turns off the `PLAN:` line on the screen and the targets on the map) |
  | `!scout on\|off` | scouting reminders: when to send what to look, that you have not looked at the enemy for a long time, what was seen (the coach's scout; the `SCOUT:` line on the screen) |
  | `!afford on\|off` | money-ready reminder: when a step is said before you can pay for it, it is said again once the money is there, "Money's ready: Barracks" (the coach's build_afford) |
  | `!more on\|off` | more production: every Barracks busy and money banking, it says "build another Barracks" (Terran, Protoss; Zerg gets a not-enough-larvae reminder) |
  | `!gasmore on\|off` | more gas: gas short and every gas building full, it says "build another gas" |
  | `!skip on\|off` | skip steps left behind: when a build step is far behind and you have moved past it, it says once "Skip Stargate for now" and goes on to the next step; when off, the build waits on that step (`BEHIND` on the screen) |
  | `!upgrade on\|off` | upgrade reminders: an upgrade building is idle, so it says "The Forge is idle: research Ground Weapons Level 2" or "The Twilight Council is idle: research Blink", and names the building to make first when there is none |
  | `!status` | says which switches are off and which only remind, then "everything else is on"; sends every switch's state to the team chat |
  | `!help` | every command and what it controls, sent to the team chat (the voice says "The command list is in the chat") |
  | `!bug note` / `!mark note` | mark this moment: type it when you see the copilot do something wrong, with any note (Chinese works too, or none). The top left of the screen shows `Marked 3:12 (#1)` and the voice says "Marked"; the state at that moment goes into the log, and the post-game summary lists each mark's game time, to look up in the replay (section 5) |

  Each race's own words: Terran `!mule` (MULEs), `!scan` (scanning for cloaked units and unseen enemies on high ground), `!stim` (Stimpack); Protoss `!chrono` (Chrono Boost), `!probe`, `!pylon`, `!shield` (Sentry Guardian Shield), `!feedback` (Feedback), `!beam` (the Oracle's beam turned off with no target), `!shade` (an Adept's shade cancelled when it would lose the fight), `!prismatic` (Void Rays turn on Prismatic Alignment against armored targets; also `!align`, `!voidray`); Zerg `!inject` (inject larvae), `!drone`, `!overlord`, `!queens` (more Queens: one injecting per Hatchery plus two for creep), `!creep` (creep Queens place tumors, and tumors spread), `!transfuse` (Transfusion), `!bile` (Corrosive Bile). They work like `!work`, for example `!chrono off`.
- **On the screen**: units the copilot has taken over get a colored circle and a label (for example `AI-dodge`, `AI-split`); a line at the top left shows the copilot's state, with the build's next step below it. The build's next step is also sent to the team chat, in the coach's language.
- **Build reminders**: each step is said once when it is nearly due, "Next: ..."; if it is missed, 15 seconds later "Behind: ..." once, and after that only `BEHIND` on the screen. Several of the same thing at once are said as one, "Next: 2 Gateways" (on the screen `Gateway x2`). When the step needs a building you do not have yet (Blink needs a Twilight Council), it says "Build a Twilight Council first, Blink needs it" (on the screen `NEED Twilight Council`), at most twice for the same step. For things researched or made in a building (Blink in the Twilight Council, Stimpack in the Tech Lab, Stalkers in a Gateway), while that building is still being made it says "Research Blink when the Twilight Council is done" (on the screen `AFTER Twilight Council`), which does not count as behind, and once it is done, "Twilight Council is done: research Blink". The hotkeys on the screen and in the chat include the building: `[Twilight Council: B]`; buildings made by workers stay `[V C]`.
- **Workers on gas**: the copilot looks at how gas was used over the last 30 seconds. When something keeps waiting for gas (the build's current step, or gas units in the army composition, with enough minerals but not enough gas), it sends one more worker to gas (at most 3 per gas building; ones you pull off come back after 5 seconds). When gas keeps piling up over 200 unspent and minerals are short, it moves one worker to minerals (not when the build is about to need a lot of gas). At most one change every 15 seconds. When there is enough gas, workers you pull off are not replaced. With no build and no gas units in the army composition, it keeps 3 per gas building. With `!gas remind` it says "Not enough gas: send workers to gas" / "Too much gas: move a few workers to minerals", with numbers on the screen.
- **Moving workers between bases**: when a base's minerals are down to 40% of what it started with, it says once "The main is mining out: time to expand" (later bases are named as such), and the Make line on the screen says `Expand: main 4300 minerals left [B C]`; not when you are already making a new base. When a new base is nearly done (at most `macro.idle_worker.pre_transfer_s`, 30 seconds, early), the workers other bases have to spare (more than they can use) walk over ahead of time and start mining when it is done. A base that is nearly mined out counts one worker per 250 minerals left (`minerals_per_worker`), so the copilot stops training workers for it and sends the extra ones to bases with room. The post-game summary has the minerals left at each base and how many workers the copilot moved.
- **Money held**: when the copilot saves or pays for a supply building, the screen shows a yellow `Save 100: Pylon` (only while it holds the money; it starts saving at most `macro.auto_supply.max_hold_s`, 4 seconds, early). If you spend the money it was holding and supply is about to block, it says "The money was spent: Pylon first" (Terran: Supply Depot; the Zerg Overlord is not hooked up yet), at most twice each time, in auto mode too. The post-game summary has `money held for PYLON: ...`.

## 5. What each game records

Each game's evidence is written to `runs\<time>\` (`runs\` is not in git):

- `summary.json`: the post-game summary (how often each behavior took over, how often you took the unit back, the time supply blocked, how far the build got, the race you played), also printed in the terminal at the end.
- `replay.SC2Replay`: the replay; StarCraft II can open it (the game version has to be the one it was recorded with). Missing after an error or Ctrl+C.
- `events.jsonl`: one line per event (takeovers, handbacks, voice lines, command echoes, a `state` line every 5 seconds with the economy and the takeovers, and the `mark` of each `!bug`).
- `copilot.log`: every line the game printed in the terminal (the copilot's and burnysc2's), plus every error's traceback, each line starting with the clock time and the game time (`20:28:31.002  3:14 out | ...`), in UTF-8. When you report a problem, attach this file together with `summary.json` (see the [bug report template](.github/ISSUE_TEMPLATE/bug_report.md)). The last line of the post-game summary is its path.
- `config.snapshot.yaml`: the configuration the game used.

**Finding a `!bug` mark afterwards**: the post-game summary (in the window and in the terminal) ends with `marks (!bug): 2, at these game times in the replay:`, and each line below it is a number, a game time and your note. Open the game's `replay.SC2Replay` and go to that time. In `copilot.log`, search for `[mark #1]`: the lines below it are the minerals, gas and supply at that moment, the workers at each base, which units the copilot had taken over and why, why it was saving money, how far the build had got, what the coach had just said, and the copilot's last 20 commands.

**All games together**: at the end of each game a line is added to `runs\index.jsonl` (date, command, race and opponents, map, build, changed assists, result, length, errors, refused commands, supply-blocked time, marks). `uv run copilot runs` lists the last 20 games with totals below: how often you took units back from each behavior (over 30% is flagged), errors that keep coming back, commands the game refused, the total supply-blocked time, and the latest marks. `--last 50` shows more (0 is all), `--kind play` only the games you played yourself (no autotests or scenarios).

An error before the game has a folder (for example during preflight) is written to `runs\crash-<time>.log`. The start window's own errors are appended to `runs\start-gui-error.log`.

`runs\start-last.json` holds the start window's settings from the last game; delete it to go back to the defaults.

## 6. Adding maps

burnysc2 looks for maps only two levels deep: `Maps\<name>.SC2Map` and `Maps\<folder>\<name>.SC2Map`. Maps placed deeper are not found, and the start window does not list them. The Melee test maps are installed now: Simple64/96/128, Flat32/48/64/96/128, Empty128.

1. Put the `.SC2Map` file in a folder under `C:\Program Files (x86)\StarCraft II\Maps\` (the `Users` group can write there, no administrator needed).
2. Reopen the start window and the new map is in the list; on the command line it is `--map <file name>` (without `.SC2Map`).

How to download and unzip Blizzard's ladder map packs (Ladder 2017–2019, 8–34 MB each) is in "天梯地图包" (ladder map packs) in [`docs/manual-test.md`](docs/manual-test.md). The copilot is written for 1v1, so pick two-player maps.

**2v2 team maps (made in code)**: `uv run copilot maps make-team Flat64 2v2` copies Flat64 and, in its map script, makes players 1 and 2 allies, players 3 and 4 allies, and the two teams enemies, written to `Maps\Teams\Flat64_2v2.SC2Map` (the original map is not touched). Start locations are random. The copilot can play 2v2 on it (`--mode 2v2`, see section 3); choosing 2v2 in the start window uses it. Spike S8 uses it too (`uv run python -m spikes.s8_teams --map Flat64_2v2`). 3v3 and 4v4 need maps with 6 and 8 start locations, which the Melee pack does not have.

## 7. Testing and development

How to set up, check and contribute: [`CONTRIBUTING.md`](CONTRIBUTING.md).

Unattended full-game tests and scenario tests (results in `runs\autotest\...` and `runs\scenario-...`). A single test may take at most 4 minutes of wall-clock time (a project rule; `limits.max_wall_s`, 240 seconds): an autotest game or a `copilot scenario` command that runs longer leaves the game and counts as failed; realtime autotest games are shortened to 3.3 minutes by themselves. Games a person plays have no limit.

```powershell
uv run copilot autotest --race terran --vs zerg,terran,protoss --fast   # the copilot plays by itself; each summary is checked
uv run copilot autotest --race random --vs zerg --ai-build Rush --fast   # random race, the computer rushes
uv run copilot scenario banelings --compare     # 10 Marines vs 4 Banelings, split on / off 5 times each (gate G1)
uv run copilot scenario banelings --drill       # realtime practice: take units back outside your base (needs a person)
uv run copilot scenario storm --trials 5        # an enemy Psionic Storm that effect_dodge avoids (Marines held in place; how many live)
uv run copilot scenario                         # list the scenarios: regression (in which suite), measurement, played by you
uv run copilot scenario macro                   # idle workers, auto Supply Depots, auto repair
uv run copilot scenario sandbox                 # realtime, you get an army to fight with from the start
uv run copilot spike                            # spikes S1–S8 (steps for a person: docs/manual-test.md; S8, team games: docs/spike-results.md)
uv run copilot simtest --race protoss --build blink --vs zerg --difficulty Easy   # the simulated player (below)
uv run copilot simtest --race terran --build tvtstd --profile sloppy --assist auto_supply=remind
```

**The simulated player, `copilot simtest`**, does only what is not the copilot's job: a player driven by a seed follows the build (makes buildings, expands, takes gas, researches, trains units in buildings, then keeps making the army composition, gathers the army at the natural and fights enemies at its door). Assists set to auto are left to the copilot; remind ones it does a little after the coach says so; off ones it does itself. It plays like a person: a reaction time after it sees something, a cap on actions per minute, one thing at a time; `--profile sloppy` also makes mistakes on purpose (skips a build step, spends the money the copilot holds, pulls workers off gas, grabs units the copilot is using, ignores reminders). It runs in fast mode, 8 game minutes by default (about 1.5 minutes of wall-clock time). It sets marks like `!bug` by itself (`auto`, with the detector's name: supply blocked too long, money banked while production idles, commands refused or not echoed, the copilot and the player fighting over a unit, stale coach hints, one base over-saturated while another has room, waiting on gas with gas buildings empty, a reminder that should have come and did not); the post-game summary lists their game times, and `runs\index.jsonl` has `auto_marks`. A run with no errors passes; marks are problems found, not failures. With `--strict`, any mark is a failure (every simtest in the suites uses it). The settings are in `config/simtest.yaml`.

**Test suites, `copilot suite`**: named lists of tests in `config/suites.yaml`, run unattended; each item is one `copilot` command (each at most 4 minutes). Two run side by side (two game slots); when both slots are taken (exit code 4), it waits and tries again; each try gets at most `limits.max_wall_s` plus 60 seconds (for starting and stopping), after which it is stopped together with the SC2 it started and the item counts as TIMEOUT. Each item's output is in `runs\suite-<name>-<time>\<item>.log`; at the end it prints a table and writes `summary.json` (the table's last line is the seconds from start to end; "wall s in all" above it adds up each game's time, and with two at once it is about twice as much). Exit code: `0` when every item passed, `1` otherwise. Each item's game summary is read too: a copilot command the game refused that is not in `config/refusals.yaml` (the refusals to expect, each with its reason) makes the item REFUSED.

```powershell
uv run copilot suite                 # list the suites
uv run copilot suite lean            # before a merge: about 17 minutes start to end (two games at once, about 34 minutes of games), every behavior at least once
uv run copilot suite nightly         # lean plus the other scenarios, a simtest of each of the 27 builds and 12 2v2 value games: about 67 minutes start to end (two games at once, about 129 minutes of games)
uv run copilot suite investigate     # measurement, not regression: when a question needs it answered, or after an SC2 patch
uv run copilot suite realtime        # the realtime autotests (they take the whole machine): weekly or after a patch
uv run copilot suite lean --only storm,coach   # only some of the items
```

Each item has `covers:`: the ids of the behaviors or assists it tests (the same as in the start window), sub-features with their own switch (like `auto_gas.plan`), or the kind of test (`simtest`, `takeback`, ...). `tests/test_suite_covers.py` checks that every id in the code is in some item of lean; a new behavior with no item makes that test fail and name it. Ones deliberately left out of lean are in that test's `NOT_IN_LEAN`, each with a reason. `tests/test_suite.py` also checks that every scenario in `scenarios/__init__.py` is in lean or nightly, or is a measurement (`INVESTIGATE`, and in investigate), or is played by a person (`YOU`).

**Merging, `copilot integrate`** (item 2 of `docs/agent-harness.md`): the merge workflow of the development sessions ([`docs/agents.md`](docs/agents.md)) in one command:

```powershell
uv run copilot integrate claude/branch-a claude/branch-b               # try merging them into try-all, nothing changes here
uv run copilot integrate claude/branch-a --suite none                  # only ruff, mypy, pytest
uv run copilot integrate claude/branch-a --only macro,kite_amove       # only these game tests
uv run copilot integrate claude/branch-a claude/branch-b --apply       # merge into try-all here only if everything passed
```

- It makes a temporary worktree outside the repository (`%TEMP%\sc2-integrate-<time>`, starting from `--base`, default `try-all`) and merges the branches in the given order (`--no-ff`, commit message "Merge <branch> into <base>"). On a conflict it stops, lists the files, and keeps the worktree for you to look at.
- In the worktree it runs ruff, mypy and pytest, saving each one's full output to its own log (unfiltered), then `copilot suite lean` (`--suite nightly`, or `--only` for a few items; `--suite none` runs no games).
- It prints a table (step, result, time, log) and the hash of the tree it tested; the logs and `summary.txt` / `summary.json` are in `runs\integrate-<time>\`.
- `--apply`: only when everything passed, and this checkout is on `--base` with no changes, does it make the same merges here; the merged tree must be the same as the one tested, and if it is not (or a merge conflicts), it undoes only the commits this command made, and says so.
- In the end it deletes the temporary worktree (Windows sometimes keeps files open so it cannot; it says so, and that is not a failure; `--keep` keeps it). It never pushes, and never touches master.
- The checks use this project's Python: if a branch adds a dependency, run `uv sync` first.

Spikes are in no suite (run them on their own; S1–S7 take no game lock, S8 takes one game slot): after an SC2 patch or on a new machine, run S1 and S7; S3 needs a person at the keyboard; after changing the voice or hotkeys, run S6; once you have team maps, run S8.

The checks before a commit (the tests never start StarCraft II: `tests/conftest.py` fails any test that tries):

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy copilot spikes scenarios
uv run pytest
```

pytest runs in four processes (pytest-xdist, one test file per process), about 50 seconds for all of it; for one or two tests add `-n 0` to save the seconds of starting the processes.

Exit codes: `0` fine; `1` the game failed or a check did not pass; `2` a configuration or argument error (no game started); `3` something missing in the setup (preflight NOT READY, no game started); `4` another game is running; `5` the scenario ran but has no verdict (`banelings` without `--compare`: no control group).

## License

MIT, see [`LICENSE`](LICENSE).
