# Using the spotter

**English** | [中文](usage.zh.md)

The start window item by item, every `copilot play` argument, every chat command, what each game records, and the exit codes. What each assist does: the feature tables in the [README](../README.md#features); in detail: [features.md](features.md).

## The start window

Open it with the desktop shortcut ([setup.md](setup.md#7-the-desktop-shortcut)) or `uv run copilot gui`. Every item has a default: your choices from the last game; the first time, the configuration's.

1. **OUR SIDE**, **ENEMY SIDE (COMPUTERS)**: the window opens on 1v1, one row in each card: **You** and **Opponent 1**. Every row has the same shape: the name, four small race buttons (Terran / Protoss / Zerg / Random; random: SC2 picks one when the game starts), and on a computer's row its **Difficulty** and **Style**. **+ Add** at the right of a card's title adds a player, and the **×** at the end of an added row takes it away (You and Opponent 1 have none). On our side, + opens a small menu of two kinds of ally: **Our teammate**, the one the spotter plays (one at most), and **Computer ally**, SC2's computer. Under each name a small line says what it makes (`makes it 2v2 (one more enemy too)`) and, when it changes the map, which map (`Simple64 has no 2v2 (+teammate): switches to Flat64`). One that cannot stays in the menu, greyed, and its line says why: in a 1v3 the Computer ally says `2v3 maps take only our teammate: a Computer ally would start among the enemies` (those maps start every computer across the map), and with no teammate map installed Our teammate says so. Up and Down move in the menu, Enter picks, Escape or a click anywhere else closes it; Tab reaches our side's +, and Space, Enter or Down opens the menu. The lineups they make: 1v1, 1v2, 1v3, 2v2, 2v3, 2v4 and 3v3. Our side has three players at most: 4v4 is not played yet. A 3v3 has two ally rows: the first has the 2v2's **Computer | Our teammate** switch, the second is always a **Computer ally**. Our teammate added beside a Computer ally goes first and the Computer moves down; a Computer added in a 2v2 or 2v3 with our teammate keeps the teammate first. The × of the Computer leaves a 2v3 with our teammate; the × of the first ally moves the second up, and with a Computer left it is a 2v2 (one enemy fewer too: 2v3 maps take only our teammate). In a 1v1, our side's + adds an enemy too and makes a 2v2. When taking the ally away leaves a lineup no map has, an enemy goes too: with no 1v2 map a 2v2 becomes a 1v1, and a 2v4 becomes a 1v3 (there is no 1v4). Hover the enemies' + or an × and a small box says what it makes (`add one: makes it 1v3`). One that cannot is greyed, and the box says why (`no map for 2v5`); our side's + is greyed when neither kind of ally can be added, and its box says why (`our side has three at most: no 4v4 yet`, or one line for each kind when the reasons differ). A + that changes the map is a paler blue, and its box names the map (`Simple64 has no 1v2: switches to FearandFaithLE`); once pressed, a line under the map list says what happened (`Switched to Slowdive: Flat64 has no 2v3`), until you pick a map yourself. When × takes away an opponent in the middle, the ones below move up a row, and the removed one's choices come back with the next +. All of these are greyed during a game.
2. **Difficulty** (a dropdown with a row of colored blocks to its right, harder to the right; purple are the three cheating levels): VeryEasy, Easy, Medium, MediumHard, Hard, Harder, VeryHard, and the cheating CheatVision (sees the whole map), CheatMoney (extra income), CheatInsane (both, and faster). The box shows the name only; the open list adds a line about each.
3. **Style**: RandomBuild (the computer picks), Rush (early pressure), Timing (a timing attack), Power (a big army push), Macro (economy first), Air (air units). In 1v2, 1v3, 2v3 and 2v4 the computers start on Macro (`game.team_ai_builds`), and you can change them; a style you changed in a lineup is still there when you come back to it.
4. **The teammate**: in a 2v2 the ally row has **Computer | Our teammate** where its name would be: the kind you picked in the + menu, and you can switch it here. With Computer the ally is SC2's computer, with a race, difficulty and style. With our teammate (`--teammate`, [2v2](#2v2)) the map list keeps the maps that have a teammate version (`<map>_2v2_teammate`), the ally's race is Terran, Protoss or Random (random means Protoss), its Zerg button is greyed, and where its difficulty and style would be it says `the spotter plays it: race only`. With no teammate map installed, **Our teammate** is greyed, and hovering it says why. In 2v3 and 2v4 the ally is always our teammate (random means Terran), the row says so (`Our teammate`), and the map moves you and the teammate to neighboring starts ([2v3, 2v4](#2v3-2v4)). An enemy's + that makes a 2v2 with a Computer ally into a 2v3 says so in its box (`(the ally becomes our teammate)`); taking that enemy away again brings back the Computer. Our teammate picked into a 2v3 is still our teammate when an enemy goes and it is a 2v2. In 1v2 and 1v3 you play alone ([1v2, 1v3](#1v2-1v3)). A small line at the bottom of the enemy card says how the lineup's maps place the players: in 2v2 the start locations are random and your ally may be across the map; in 1v2 and 1v3 only the maps you can hold; in 2v3 and 2v4 every computer starts across the map.
5. **Coach build** (its own box below the players, with the build's description under the list): first the default build for this matchup (your race against Opponent 1's), then your race's other builds (each with a one-line description, as `uv run copilot builds` lists them), last none (no build; the coach still reminds you about supply, idle workers and so on). The list changes with your race; with a random race you can only pick the default or none, because the race is not known before the game. A team lineup's default build is the lineup's own.
6. **Map** (the column on the right, titled for example `MAPS FOR 2v4`): one entry per base map, and the open list says which lineups each has, for example `FearandFaithLE — 1v1 1v2 1v3 2v2 (+teammate)`; the box shows the name only. The list has only the maps that play the lineup you have. A plain melee or ladder map (`Maps\Melee`, `Maps\Ladder…`) is a 1v1 only; `<map>_1v2`, `<map>_2v2` and the others in `Maps\Teams` are its team versions. The window picks the file for the lineup: in a 2v2 it is `FearandFaithLE_2v2`, with our teammate `FearandFaithLE_2v2_teammate` (a 3v3 with our teammate: `Slowdive_3v3_teammate`; this file is the command's `--map`). Simple64, Simple96 and Simple128 come first, the Flat and Empty test maps last, marked `(test)`. Below it: the map's own minimap (read from the `.SC2Map` file), its lineups, the file this lineup plays, and how many start locations it has. A test map's minimap is one plain color (the editor saved it without terrain), so the window marks its start locations with green dots and says `test map: no terrain in its minimap` below; Empty128 has no start locations at all, and the box says `no start locations`. In a 1v1 neither team maps nor teammate versions are listed (on a team map, player 2 is your ally). A settings file saved before still opens: one without a lineup is a 1v1, a 4v4 (or a 3v3 with no 3v3 map) goes back to 1v1, and a saved `_2v2` or `_2v2_teammate` file finds its base map.
7. **Assist switches**, on the second tab, **Assists**. On the left are the micro assists (each on / off), the coach and its reminders, reinforcements for the Computer (off / remind / auto, with how much below it: 50% / 70% / 100% / 120% / 150%, [below](#reinforcements-for-the-computer)), the coach lines in the chat (build steps and plan, every line, or none: `voice.chat`), auto grouping (on / off), and below them the three control group numbers ([features.md](features.md#control-groups)) and **One-key scout**: what a scout does after its route (go home, watch their natural, keep circling) and the scout key (Ctrl+E, F13-F16, or none; [features.md](features.md#micro)). On the right are the macro assists (each off / remind / auto), below them your race's own, and at the bottom **RACE EMBLEMS** ([below](#using-official-pictures)). With a random race all three races' are shown, and the spotter uses those of the race SC2 gives you. Each row ends with the chat command that switches it in the game (for example `!gas`). A changed item's name turns blue, and the tab's title says how many are changed (`Assists (2 changed)`); **Reset to defaults** sets them all back to the configuration's defaults. The list is read from the code and the configuration, so assists added later show up here by themselves.
8. **Language** (right of the tabs, 语言 中文 | English): the window's text, the build names and descriptions, the coach's voice and chat, `!help` and `!status` all switch to this language. The first time, it is Windows' display language (Chinese on a Chinese Windows, English otherwise); after that, the last one you chose. One click switches the window at once. On the command line it is `--lang zh|en` (`play`, `gui`, `autotest`, `simtest` and `scenario` take it). The text drawn on the game screen is English in both languages (Chinese cannot be drawn there, spike S4).
9. **Display** (DISPLAY, right of **START GAME**): how StarCraft II opens. `SC2's setting` (the default) opens it the way you last set it in SC2's own options; the item says what that is now, for example `SC2's setting: Fullscreen`. The spotter reads it from `displaymode` in `Documents\StarCraft II\Variables.txt` (only reads it, never writes it); when that file or line is missing it says `SC2's setting: none, windowed` and the game opens windowed. Or pick `Windowed`, `Fullscreen` or `Borderless window` (also called windowed fullscreen). Your choice is remembered like the others; the first time it is the configuration's `game.display_mode` (`sc2`). On the command line it is `--display sc2|windowed|fullscreen|borderless` (`play`, and `scenario sandbox` and `scenario banelings --drill`). Only games you play open this way: unattended games (`autotest`, `scenario`, `simtest`, `suite`, `spike`) always open windowed, and so does `scenario sandbox --waves N` unless you give `--display`. Before 2026-12-04 every game opened windowed.
10. **Screen** (SCREEN, right of **Display**): which monitor StarCraft II opens on. `SC2's setting` (the default) sends SC2 nothing, so it opens where it keeps its own window (`windowx` and `windowy` in `Variables.txt`, only read); when that place is on one of your monitors the item says which, for example `SC2's setting: second (left)`. Below it is one item per monitor: `Main 2880×1800` for the primary monitor, then the others with their size and side of the main one, for example `Second 2560×1440 (left)`. The sizes are the monitors' own pixels (a 2880×1800 laptop screen at 200% scaling, not 1440×900). A chosen monitor gets SC2's `-windowx -windowy -windowwidth -windowheight`: its work area (the screen less the taskbar) when the game is windowed, the whole monitor in fullscreen and borderless. SC2 ignores them in borderless (and opens on the main screen), so once its window shows the spotter moves it onto the chosen monitor (a maximized window is maximized there again); the output says what it did, for example `[copilot] screen: moved SC2 from DISPLAY1 to DISPLAY2 (borderless: the screen -2560,0,2560x1440); now window -2560,0,2560x1440`, or `SC2 already on DISPLAY2 ..., not moved`. Whether true fullscreen can be moved this way is not checked yet. `game.screen_move: false` turns the moving off. Your choice is remembered like the others; if that monitor is not connected next time, the item goes back to `SC2's setting`. On the command line it is `--screen VALUE` wherever `--display` is taken; `uv run copilot screens` lists the values, for example `primary` and `DISPLAY2@-2560,0,2560x1440` (Windows' display name, and where it was when chosen: if Windows numbers it again it is found by that place, and if it moved it is found by its name). A monitor that is gone falls back to `sc2`, and the game's output line says so. Unattended games, and `scenario sandbox --waves N` without `--screen`, always use `sc2`.

The window never gets taller than the screen (less the taskbar): a tab that does not fit scrolls (with the mouse wheel too), and **START GAME** and the buttons below stay in view. A 2v4 (the lineup with the most players) fits whole on a 1920×1080 screen at 125% scaling, without scrolling.

**Command ▸** under **START GAME** unfolds the equivalent `copilot play` command (changed assists become arguments such as `--assist auto_gas=off`), and "Copy" copies it for PowerShell; click it again (**Command ▾**) to fold it away. Press **START GAME**:

- StarCraft II opens as **Display** and **Screen** say; the spotter's voice and the mouse side buttons work as usual. The output pane says how and what was sent to SC2, for example `[copilot] display: windowed (-displayMode 0; chosen); screen: DISPLAY2 2560x1440 at -2560,0 (chosen, its work area): -windowx -2560 -windowy 0 -windowwidth 2560 -windowheight 1400`.
- The window does not freeze; a pane at the bottom shows the game's output (for example `[copilot] random race: SC2 gave you zerg`).
- When the game ends, the spotter saves the replay at once and prints the post-game summary, then StarCraft II stays open 60 seconds more on its own Victory or Defeat screen (`game.end_linger_s`, at most 600, 0: close at once; only games you play, never the tests). After that the spotter closes it; close StarCraft II yourself to finish sooner, for example to start the next game. A game the spotter starts has no score screen (StarCraft II would show a black window), so clicking "Score Screen", or leaving the game any other way, closes StarCraft II within about two seconds (`game.end_close_on_leave: false` keeps the black window until the 60 seconds run out). While StarCraft II is in front, what you type goes into it: S is the Score Screen's key. Once StarCraft II has closed, the window shows the result, for example `Victory as zerg (random), game time 12:34`, with the post-game summary below it. "Open summary" opens `summary.json` in Notepad, "Open run folder" opens the game's folder (the replay is there too), and "Open log" opens all of the game's output (`runs\start-gui.log`).
- Closing the window during a game does not stop the game.
- The switches are what you chose from the first second; in the game you can still change them with chat commands (for example `!gas auto`). The exceptions are the control groups: see [features.md](features.md#control-groups).

Your choices, the assist switches for every race included, are saved in `runs\start-last.json`, so the window opens with the last game's choices; delete the file to go back to the defaults.

**Using official pictures**: put PNG files in the repository's [`images\`](../images/README.md) folder and reopen the window. `terran.png`, `protoss.png`, `zerg.png` and `random.png` replace the emblems drawn on the race buttons; `maps\<map name>.png` (for example `maps\Simple64.png`) replaces that map's minimap preview. The **RACE EMBLEMS** drawn | pictures switch at the bottom right of the **Assists** tab flips every race button on the Game tab between the drawn emblems and your pictures in one click (a race without a picture keeps its emblem); the choice is saved in `runs\start-last.json`. With no race picture in `images\` the switch is greyed and a line under it names the four files; click it to open the folder. Any size works, and transparency is kept; only PNG is read. Git ignores the pictures in this folder, so official pictures stay on your computer. `icon.png` is the icon of the window (its title bar and the banner at the top) and the taskbar, and of the desktop shortcut once you run `uv run copilot gui --shortcut` again ([setup.md](setup.md#7-the-desktop-shortcut)); without it they show the spotter's own icon: StarCraft II's, read from the installed `StarCraft II.exe`, turned gold, with a green badge holding a white headset at the bottom right, so it is not mistaken for the game's (the shortcut changes once you run that command again).

**The official race emblems**: while `images\` has no `terran.png`, `protoss.png` or `zerg.png`, a blue line under the **RACE EMBLEMS** switch says **Download the official emblems from Blizzard's site**. Click it, read the notice (the emblems are Blizzard Entertainment's art and trademarks, not part of SC2 Spotter; they are downloaded from Blizzard's official StarCraft II site, [starcraft2.blizzard.com](https://starcraft2.blizzard.com/en-us/), into `images\` for your own use on this computer) and press **Download**. The window keeps working while it downloads; then the race buttons show the emblems at once, RACE EMBLEMS switches to pictures, and that choice is saved. Pictures already in `images\` are kept, and random has no official emblem (it keeps the drawn "?"). The repository holds no picture and no picture address: the spotter finds the three emblems on Blizzard's page when you click, and asks only Blizzard's site for them. If it fails (no connection, or the site has changed), the window says why and offers to open Blizzard's page in your browser. The same on the command line, which asks you to type `yes` first:

```powershell
uv run copilot images download               # --yes: without asking; --overwrite: replace the ones in images\
```

## `copilot play`

This is what the start window runs in the end (the line **Command ▸** unfolds). Arguments you leave out take their values from [`config/default.yaml`](../config/default.yaml).

| Argument | Values | Default |
| --- | --- | --- |
| `--race` | `terran` `protoss` `zerg` `random` | `terran` |
| `--vs` | `terran` `protoss` `zerg` `random`, or `race:difficulty:style` (for example `zerg:Hard:Rush`); in 2v2 one per opponent, separated by commas | `zerg` |
| `--mode` | `1v1` `1v2` `1v3` `2v2` `2v3` `2v4` `3v3` ([3v3](#3v3); `4v4` is refused for now) | `1v1` |
| `--ally` | your computer ally in 2v2, `race:difficulty:style` (none in 1v2, 1v3; in 2v3 and 2v4 the teammate's race, `terran` or `protoss`; in 3v3 with `--teammate` the first is the teammate's race, the second the computer ally's) | a random race, the first opponent's difficulty (2v3, 2v4, 3v3's teammate: `terran`) |
| `--teammate` | (play, simtest, autotest) the ally is our teammate, not the computer: means `--mode 2v2` (with `--mode 3v3`: the first ally, the second a computer; [3v3](#3v3)), a Protoss ally (`--ally terran`: Terran) and the map's teammate version ([2v2](#2v2)); early (T1). 2v3 and 2v4 always have it. In the start window: **Our teammate** in our side's + menu, or on the 2v2 or 3v3 first ally row | off |
| `--difficulty` | `VeryEasy` `Easy` `Medium` `MediumHard` `Hard` `Harder` `VeryHard` `CheatVision` `CheatMoney` `CheatInsane` | `Medium` |
| `--ai-build` | `RandomBuild` `Rush` `Timing` `Power` `Macro` `Air` | `RandomBuild` |
| `--map` | the file name of any map in `Maps` (without `.SC2Map`) | `Simple64` |
| `--build` | a key listed by `uv run copilot builds`, a build file, or `none` | the matchup's default build |
| `--assist` | `name=value`, more than once or joined with commas: `off` `remind` `auto` for the macro assists, `on` `off` for the others; the name is the id (`auto_gas`) or the chat command's word (`gas`); `all=off` turns every assist off; auto grouping's groups: `army_group=3`, `exclude_group=1` (or `none`), `buildings_group=4`, 0–8, all three different (9 is the spotter's) | the configuration's values |
| `--lang` | `zh` `en` | `zh` |
| `--display` | `sc2` (as SC2's own setting, `Documents\StarCraft II\Variables.txt`; not found: windowed) `windowed` `fullscreen` `borderless` | `sc2` |
| `--screen` | `sc2` (where SC2 keeps its window; nothing sent) `primary` `DISPLAYn` `DISPLAYn@LEFT,TOP,WIDTHxHEIGHT`; `uv run copilot screens` lists them; a monitor that is not connected: `sc2` | `sc2` |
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
uv run copilot builds --check                                        # check every build file, no game (exit 1 on an error)
uv run copilot builds --check tvz211                                 # one build: the findings and its steps, zh / en words
uv run copilot builds --check tvz211 --game                          # then one game (under 4 minutes): PASS when every step got done
uv run copilot runs                                                  # the last 20 games and their totals
uv run copilot runs prune --dry-run                                  # old replays, map copies and test runs that would be deleted now
uv run copilot screens                                               # your monitors and their --screen values
uv run copilot play --display borderless --screen primary            # borderless on the primary monitor
```

With `--race random`, SC2 gives you a race the moment the game starts; only then does the spotter load that race's settings and build, and the terminal prints `[copilot] random race: SC2 gave you zerg; build: pool`.

A click in the console window a `copilot` command runs in no longer holds it up. With Windows' QuickEdit, a click there starts selecting text, and while text is selected Windows holds everything the spotter prints, and the spotter with it (on 2026-12-18 a game froze this way before StarCraft II even started). So while any `copilot` command runs, QuickEdit is off in its window: the mouse selects nothing (to copy text meanwhile, use the window menu's Edit > Mark), and it comes back when the command ends. A selection made while the command is still starting (its first quarter second, or while `uv` starts) still holds it: press Esc in the window. `game.quick_edit_off: false` in a `--config` file leaves QuickEdit on. The start window's games have no console window, so this does not concern them.

## 2v2

You and a computer ally against two computers.

```powershell
uv run copilot play --mode 2v2 --ally protoss --vs zerg:Hard,terran   # the map defaults to Flat64_2v2
uv run copilot simtest --race zerg --mode 2v2 --ally terran --vs protoss,terran --strict
uv run copilot autotest --fast --mode 2v2 --ally protoss:Medium --vs zerg,terran --difficulty Easy
```

- **Map**: it needs a team map, `Maps\Teams\Pinned\*_2v2`, made by `uv run copilot maps make-team Flat64 2v2` ([setup.md](setup.md#2v2-team-maps)). Its map script makes players 1 and 2 allies (with shared vision), and players 3 and 4 allies.
  - 2v2 on a normal map (for example Simple64) is refused: SC2 would play it as a free-for-all.
  - 1v1 on a team map is refused too: it would make your opponent your ally.
  - Without `--map`, the map in `game.team_maps` is used.
- **Start locations** (every team lineup): each game draws them. The map's start locations split into two sides (the halves whose starts are nearest each other; where the map is symmetric either split may be drawn), one side is drawn for yours, and you and your allies get starts on it and the enemies starts on the other. The game is made from a copy of the team map with those starts written in (`start_loc` in each player's row, spike S10ac), saved in the game's run folder next to the replay: the replay opens only while that copy is there (spike S10ad). The terminal prints `[copilot] start locations (seed N): 1: (x, y), ...`, and `summary.json` keeps them under `start_pins`. `--seed` draws the same starts again (and SC2's seed); without it each game draws anew.
- **Result**: per team; you and your ally win or lose together. The post-game summary and `runs\index.jsonl` have `mode`, `allies`, `opponents`, and each player's result.
- **Coach**: when the two opponents are different races, the build and the matchup follow the first opponent, and the terminal says `vs 2 races, the matchup of the first`.
- How the spotter treats your ally: [features.md](features.md#2v2-your-ally).
- **Teammate** (`--teammate`; early): the spotter plays your ally itself, a Protoss on its own base, instead of SC2's computer AI. It needs the map's teammate version, `Maps\Teams\Pinned\<map>_2v2_teammate`, made by `uv run copilot maps make-team Flat64 2v2 --teammate`; `--map Flat64_2v2` picks it. On that map you cannot select or command the teammate's units. It says `MATE: ...` at the left of the screen. It does not work with you, guide you or talk yet.
  - Money: each side keeps its own. When your minerals or gas run short, the game refuses your order instead of taking the teammate's money. The map opens its bank to you only for about 4 game loops (0.2 s) just before the teammate's own orders, because the spotter needs that permission to spend the teammate's money for it. An order of yours inside that window can still use it. The teammate reads its own bank exactly. The other way, it may spend your money only while you have more than 400 minerals: the map checks every game loop, and below that the game refuses its order instead of taking your money. Then it uses what you have over `teammate.borrow_above` (400 by default, minerals and gas each; less counts as 400; `0`: never): with 650 minerals in your bank it may use 250 of them. Its event `teammate_borrowed` and the `borrowed_minerals` count in `teammate_end` say how much it took.
  - Maps made before 2026-12-14 lack this (and let player 2's own AI put 3 more probes on each gas): make them again with `copilot maps make-team`.

  ```powershell
  uv run copilot play --teammate --vs zerg --difficulty Easy
  uv run copilot simtest --teammate --vs zerg --difficulty Easy --minutes 7
  ```

## 1v2, 1v3

You alone against two or three computers.

```powershell
uv run copilot play --mode 1v3 --race protoss --vs zerg,terran,protoss   # the map defaults to FearandFaithLE_1v3
uv run copilot simtest --race protoss --mode 1v3 --vs zerg --map RhoskallianLE_1v3 --long
```

- **Map**: `Maps\Teams\Pinned\*_1v2` or `*_1v3`, made by `uv run copilot maps make-team MAP 1v3`. Its script makes the computers (players 2, 3, 4) allies of each other and all enemies of you (player 1). On a map with four start locations a 1v2 leaves one empty, on your side; a 1v3 there puts one computer on your side, as the map has only two across (with six or eight starts every computer starts across). Start locations as in [2v2](#2v2).
- **Opponents**: `--vs` one per opponent, or one for all of them. `--ally` is refused. The computers play `Macro` (they build up before they attack) unless `--ai-build` or a `--vs` spec says otherwise (`game.team_ai_builds`; the start window sets them to `Macro` when its + makes a 1v2 or 1v3, and you can change them). In a simtest, masscarrier against three Medium computers lost at 8:35 against random builds and held to 14:00 against Macro.
- **Maps**: only maps where one can hold against several: a narrow way out of the natural to wall or hold, rocks that block a way, or an island. `config/map_terrain.yaml` has each installed map's numbers (`uv run copilot maps survey` measures them from the game's grids: the natural's way out in cells, the nearest computer by ground). Two fit: `FearandFaithLE` (the natural's way out 4.7 cells wide, the nearest computer 166 away by ground; the default) and `RustBucketLE` (7.5; 70). Since each game pins every computer across the map, a map also fits when your side's start locations are at least 120 away by ground from the other side's (`across` in the table, `rules.far_min`): a 1v2 on any map with four start locations or more, a 1v3 on six or eight (on four, one computer starts on your side). Every installed ladder map is 120-219 across (CanyonofTribulation 120.4, Ujari 129, the rest 162 or more); the Flat maps are 23-102. The start window lists the ones that fit, the two above first; `--map` still plays any other, and then the coach says once that the map is open. `OldSunTempleLE` has player slots for 2 only. `copilot maps make-team MAP 1v3` takes any map with four start locations or more.
- **Build**: Protoss's default here is `masscarrier`, a late-game carrier build (`default_builds` in `config/races/protoss.yaml`); the other races use the first opponent's default. `--build carrierturtle` turtles on two bases instead: cannons and batteries at the natural by 2:30 (inside its choke on a map that has one), void rays, carriers, the third after six carriers. In simtests against three Medium computers it lost less but had a smaller economy than masscarrier, so it is not the default.
- Result and coach as in 2v2.

## 2v3, 2v4

You and your teammate against three or four computers. The teammate is Terran and defends; you attack. It goes with your attacks, and near max supply it attacks on its own.

```powershell
uv run copilot play --mode 2v3 --race protoss --vs random              # the map defaults to Slowdive_2v3
uv run copilot simtest --mode 2v4 --race protoss --vs random --difficulty Medium --minutes 3
uv run copilot play --mode 2v3 --race terran --ally protoss            # the other way round
```

- **Map**: `Maps\Teams\Pinned\*_2v3` or `*_2v4`, made by `uv run copilot maps make-team Slowdive 2v3` (or `2v4`), from any map with six or eight start locations (a 2v4 needs eight: four across). They are always teammate maps (no `_teammate` suffix). Each game pins you and the teammate on one side and every computer on the other, as in [2v2](#2v2); nobody is moved, so the computers build where they start. A 2v3 or 2v4 map made before 2026-12-17 moves you and the teammate after the start (and has start locations only on the far side), and one made before 21:30 on 2026-12-16 lets player 2's built-in AI send the teammate's idle SCVs across the map. The spotter refuses both and says how to make the map again.
- **The teammate** (as in [2v2](#2v2): you cannot select its units; `MATE: ...` on the screen): Terran, a depot, barracks, refinery, the natural at 19, a factory with a tech lab, a bunker in front of its newest base, siege tanks sieged there in rows, marines in the bunker and the rest with it, more factories and command centers, an engineering bay and a turret a base once it sees enemy air (`teammate.terran`). It defends its bases and yours. It joins your attack while your army is out at an enemy base or fight and worth 1.2 times the enemies there (`teammate.army.join_above`), and goes home when your army does. At 190 supply (`teammate.army.push_supply`) it attacks on its own, and comes home to rebuild once its army out is below 60 supply (`teammate.army.push_until`). Either way its whole army goes, siege tanks too, except 4 that stay at the front (`teammate.terran.home_tanks`). The tanks drive unsieged, siege where an enemy on the ground comes within 13, and unsiege again once none is within 16 (`teammate.terran.unsiege_at`). An attack on its bases or yours still brings it home first. Its line on the screen says `attack (join)` or `attack (push)`. `--ally protoss` gives the 2v2 Protoss teammate, which attacks on its own (`teammate.role`: `auto`, `attack`, `defend`).
- **Build**: Protoss's default here is `teamcarrier`, a greedier `masscarrier`: the teammate holds the way in, so the early third, three stargates, and the fleet moves out with six carriers and +1 air weapons. As Terran (the teammate Protoss) the first opponent's matchup build is used.
- **Opponents**: as in 1v2 and 1v3 (`Macro` unless you say otherwise).

## 3v3

You and two allies against three computers on Slowdive. The allies are either our teammate and a computer, or two computers.

```powershell
uv run copilot play --mode 3v3 --teammate --race protoss --vs random    # you, the teammate (Terran) and a computer ally
uv run copilot play --mode 3v3 --race protoss --vs random               # you and two computer allies
uv run copilot play --mode 3v3 --teammate --ally protoss,zerg           # the teammate Protoss, the computer ally Zerg
```

- **Maps**: `Maps\Teams\Pinned\<map>_3v3` (two computer allies) and `<map>_3v3_teammate` (our teammate is player 2), made by `uv run copilot maps make-team Slowdive 3v3` and `... 3v3 --teammate`, from any map with six or eight start locations.
- **Where everyone starts**: each game pins you and your allies on one side and the three enemies on the other, as in [2v2](#2v2), whatever the races (until 2026-12-17 a list of checked SC2 seeds did this, and a mix of random and set races had none).
- **The teammate**: as in [2v3, 2v4](#2v3-2v4). It commands only its own units, never the computer ally's.
- **The spotter**: SC2 tells it every other player's start, its allies' too; it keeps only the enemies' (`keep_enemy_starts`), so the enemy main is the nearest enemy start, across the map, and an empty start on your side is never taken for an enemy one.
- **Start window**: our side's + makes the 3v3 (two ally rows, [the start window](#the-start-window)).
- **Not yet**: 4v4.

## Chat commands

Type them in the game's chat box. Only messages that start with `!` count; see [`copilot/control/chat.py`](../copilot/control/chat.py).

Each switch has its own command, listed in the README's [feature tables](../README.md#features): `on` / `off` for micro, the coach and auto grouping, `off` / `remind` / `auto` for macro (for example `!kite off`, `!gas remind`, `!chrono auto`). The other commands:

| Command | What it does |
| --- | --- |
| `!on` / `!off` | turn the spotter on / off (the master switch) |
| `!voice on\|off` | voice (mute) |
| `!build list` / `!build KEY` / `!build off` | list the builds, change the build, no build. When you clearly go another way, the coach says once "New style: build prompts paused; to switch, type !build KEY" and names no build step after it; `!build KEY` starts the prompts again with that build |
| `!army list` / `!army NAME` | list / change the current build's army composition |
| `!scout` | the units you have selected go scouting, as the scout key does; with a scouting unit selected, calls it back ([features.md](features.md#micro)). `!scout on\|off` is still the coach's scouting reminders |
| `!reinforce` | reinforcements for the Computer ([below](#reinforcements-for-the-computer)): `!reinforce` sends the amount chosen at the start (70% of your army by default; in a team game of your side's army, split over the Computers still in), `!reinforce 100` 100% this once (any amount); `!reinforce off\|remind\|auto` changes the mode |
| `!restart` | this game again from the start ([below](#restarting-a-game)); only in a game you play, unattended runs ignore it |
| `!status` | says which switches are off and which only remind, then "everything else is on"; sends every switch's state to the team chat |
| `!help` | every command and what it controls, sent to the team chat (the voice says "The command list is in the chat") |
| `!bug note` / `!mark note` | mark this moment: type it when you see the spotter do something wrong, with any note (Chinese works too, or none). The top left of the screen shows `Marked 3:12 (#1)` and the voice says "Marked"; the state at that moment goes into the log, and the post-game summary lists each mark's game time, to look up in the replay ([below](#finding-a-bug-mark-afterwards)) |

Other words for the same switches: [features.md](features.md#other-chat-words).

**Mouse side buttons**: the front side button (mouse5) turns the spotter on and off, the back one (mouse4) mutes it. Change the hotkeys under `hotkeys:` in [`config/default.yaml`](../config/default.yaml); keyboard keys work too (f1–f24, a–z, 0–9), with `ctrl`, `shift`, `alt` before them for a combo (`ctrl+e`: it counts only with exactly those held, left or right alike, once per press). `uv run copilot keytest` shows the name each key and combo is read as.

**The scout key**: `Ctrl+E` by default (`hotkeys.scout`; `F9` alone opens StarCraft II's achievements panel, and so does `Ctrl+F9`). Select one or more units in the game, an SCV or a Reaper for example, and press it: they go scouting while you play on, and the spotter says what they see. Give them any order to take them back, or press the key again with them selected. Choose another key (F13-F16) or none on the start window's **Assists** tab, or in `hotkeys:`; pick a key StarCraft II does not use itself, as the game also receives it. What the scout does after its route is chosen on the same tab ([features.md](features.md#micro)).

### Reinforcements for the Computer

When you win the big fight, the Computer leaves soon after: with its army gone and yours at its door it quits in about a minute, without a word. Reinforcements give it one more army before that, so you get another fight.

- **How much**: 70% of your army now (minerals + gas, by the health left; no workers or buildings), less the Computer's army you can see. Choose 50% / 70% / 100% / 120% / 150% on the start window's **Assists** tab, on the row below reinforcements (`--assist reinforce_percent=100` on the command line, `reinforce.percent` in the configuration); in the game `!reinforce 90` sends 90% this once (20 to 150). Army only: no workers or buildings, so its economy stays beaten; under 100% you should still win this fight.
- **Team games** (1v2, 1v3, 2v2, 2v3, 2v4, 3v3): the amount is of your whole side's army, yours plus your allies' (a Computer ally, or the spotter's teammate), less every enemy's army you can see. Each Computer still in the game gets an equal part, of the units it showed itself (or its race's mix), behind its own town hall. A Computer that has nothing left (no building of its known, and its start seen empty) gets none; its part goes to the others. When every Computer looks that way but the game goes on (one still has buildings you have not found), the one whose building you saw last gets all of it. Your allies never get any.
- **What**: the types it showed, by the most of each seen at once; when too little was seen, its race's mix (`reinforce.mixes`).
- **Where**: behind the Computer's town hall farthest from your army (in a team game: your side's army), at least 25 from every unit of it, never on top of your army. When your army stands on its town halls, farther out (still 25 from your army, and from your side's town halls). They are the Computer's AI's: they defend at home and fight back when you come, but do not push out on their own.
- **When**: **remind** by default. After a won fight (in 60 s you killed 1500 or more of its army, lost under 60% of what you killed, it has under 30% of your army in sight, and yours is at least 2000) the voice asks, and you type `!reinforce`; at most one question every 90 s. **auto** sends them after a won fight; **off** never asks (`!reinforce` still works). Neither asks nor sends when `!reinforce` would send nothing just then. Choose it on the start window's **Assists** tab, in the coach's group, or under `reinforce:` in [`config/default.yaml`](../config/default.yaml). No hotkey unless you set `hotkeys.reinforce` (`f13`, say).
- **Limits**: none: as many as you like, any amount, one right after another; auto waits 90 s after one it sent. Only in a game you play (`copilot play`, the start window; 1v1 or a team game), never in autotest, scenarios, simtest or suites. Once the Computer has left it is too late.
- **Records**: the voice says how much and where, the team chat lists the units, the screen shows `AI-reinforce: 1425 (70%) at main` for a few seconds (a team game: how many Computers it went to, `AI-reinforce: 1650 (100%) to 2 AIs`). The post-game summary has a `reinforce:` line (when, what, its value; a team game what each player got; the requests refused and why), and `events.jsonl` a `reinforce` event for each Computer that got some, with its player id. Every `!reinforce`, hotkey press and auto request is also a `reinforce_request` event, sent or not: the reason, the line said, the armies, the target, which Computers count as in and out; a Computer counted out or back in is a `reinforce_enemy` event.
- **When none are sent**, the voice says why: "Reinforced just now" (a cooldown you set), "Already N reinforcements" (a limit you set), "The Computer's army is big enough already" (the Computer's army you can see already reaches the amount), "No Computer to reinforce" (no Computer building was ever seen, so there is nobody to give them to).

### Restarting a game

`!restart` in the chat plays this game again from the start, on the same StarCraft II. The voice says "Restarting"; the game you leave keeps its run folder, with its replay and summary (result `Restarted`), and the new game gets a new folder and a new start of the spotter with the same settings (race, build, assists, teammate). It takes about 5 to 8 seconds on Simple64 and about 12 to 14 seconds against three Computers, until the new game's clock runs. Type it as often as you like.

- Only in a game you play (`copilot play`, the start window). Scenarios, simtest, autotest and suites ignore it (`!help` says so); the sandbox and the drill say "This game can't be restarted".
- The game restarts through the StarCraft II API (`RequestRestartGame`); when that fails, the spotter leaves the game and starts a new one on the same StarCraft II, which takes as long.
- **Not StarCraft II's own menu Restart**: it cuts the spotter's connection, so the spotter cannot follow the new game. The spotter then ends with one line, `SC2's menu Restart can't be followed; type !restart in the game chat next time`; the voice says it, StarCraft II closes, the run folder keeps what was recorded, and the start window says the same. Use `!restart` instead.

## What each game records

Each game's evidence is written to `runs\<time>\` (`runs\` is not in git):

- `summary.json`: the post-game summary (how often each behavior took over, how often you took the unit back, by a group order too, the time supply blocked, how far the build got, the race you played), also printed in the terminal at the end. Supply blocked counts only while something is really waiting for supply: an idle production building or larva, or an idle townhall while workers are short; a unit still in production at the cap is not a block. The time at the cap either way is `supply_capped_s` (games from before 2026-12-07 counted that as blocked).
- `replay.SC2Replay`: the replay; StarCraft II can open it (the game version has to be the one it was recorded with). Missing after an error or Ctrl+C.
- `events.jsonl`: one line per event (takeovers, handbacks, your orders that took a unit back (`group_order_taken` for an order to a group), voice lines, command echoes, a `state` line every 5 seconds with the economy and the takeovers, and the `mark` of each `!bug`).
- `copilot.log`: every line the game printed in the terminal (the spotter's and burnysc2's), plus every error's traceback, each line starting with the clock time and the game time (`20:28:31.002  3:14 out | ...`), in UTF-8. When you report a problem, attach this file together with `summary.json` (see the [bug report template](../.github/ISSUE_TEMPLATE/bug_report.md)). The last line of the post-game summary is its path.
- `config.snapshot.yaml`: the configuration the game used.

**Old replays are deleted** as each game starts, before StarCraft II opens (`runs` in `config/default.yaml`). Your 5 newest games (`copilot play`, the start window, the sandbox, the drill), the one starting included, keep their `replay.SC2Replay` and a team game's map copy (`<map>_<lineup>.SC2Map`, which the replay needs to open); older ones lose those two files. Tests' replays and map copies go after 24 hours. This deletes nothing else: the folders, `summary.json`, `events.jsonl` and `copilot.log` stay. **Old test runs are deleted whole** too: a test's folder in `runs\` or `runs\spikes\` with a time in its name (`scenario-storm-20261201-100000`, `spikes\s9-20261201-100000`) goes with everything in it once that time is more than 7 days ago (`runs.test_run_days`; 0 keeps them, otherwise at least 2). Your games never go whole, nor folders without a time in the name (`autotest\`, `map-survey\`). Kept however old: the runs the docs cite (`docs\`, the top-level `*.md` and `config\`: the full time, a time alone such as `-093227`, a range, or a name with `*`), the suite's newest 40 runs (it reads their wall times to plan its streams) and the game starting. A game's start spends at most half a second on it, the oldest first, and leaves the rest to the next start; `uv run copilot runs prune` deletes them all at once. The terminal then says `[copilot] removed N old replays and M map copies (X MB), and K test runs older than 7 days (Y MB)`. `uv run copilot runs prune --dry-run` shows what would go now, with how many old runs each reason keeps; `uv run copilot runs prune` deletes it; `runs: {prune: false}` in a `--config` file keeps everything.

### Finding a `!bug` mark afterwards

The post-game summary (in the window and in the terminal) ends with `marks (!bug): 2, at these game times in the replay:`, and each line below it is a number, a game time and your note. Open the game's `replay.SC2Replay` and go to that time. In `copilot.log`, search for `[mark #1]`: the lines below it are the minerals, gas and supply at that moment, the workers at each base, which units the spotter had taken over and why, why it was saving money, how far the build had got, what the coach had just said, and the spotter's last 20 commands.

### All games together

At the end of each game a line is added to `runs\index.jsonl` (date, command, race and opponents, map, build, changed assists, result, length, errors, refused commands, supply-blocked time, marks). `uv run copilot runs` lists the last 20 games with totals below: how often you took units back from each behavior (over 30% is flagged), errors that keep coming back, commands the game refused, the total supply-blocked time, and the latest marks. `--last 50` shows more (0 is all), `--kind play` only the games you played yourself (no autotests or scenarios). A game where the Computer got reinforcements shows `Victory+R`, and counts as `Victory (reinforced)` in the totals, apart from the plain wins.

An error before the game has a folder (for example during preflight) is written to `runs\crash-<time>.log`. The start window's own errors are appended to `runs\start-gui-error.log`.

## One game at a time

Only one game you play can run on a machine at a time: while another game is running, the start window says "Another game is running" and the command line exits with code 4, and neither starts a game. The lock file is `C:\Users\<you>\.sc2-copilot-game.lock`.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | fine |
| `1` | the game failed or a check did not pass; `images download`: not agreed, or the download failed |
| `2` | a configuration or argument error (no game started) |
| `3` | something missing in the setup (preflight NOT READY, no game started) |
| `4` | another game is running |
| `5` | the scenario ran but has no verdict (`banelings` without `--compare`: no control group) |
