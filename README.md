# SC2 Spotter

**English** | [中文](README.zh.md)

[![CI](https://github.com/kouxing2000/sc2-spotter/actions/workflows/ci.yml/badge.svg)](https://github.com/kouxing2000/sc2-spotter/actions/workflows/ci.yml)

An assistant for StarCraft II games against the computer: it plays your side with you, steps in for a moment when a unit needs it (like a spotter at the gym, who lets you lift on your own and takes the bar only when you are about to drop it), takes care of routine macro, and coaches you through a build order by voice.

**[Quick start](#quick-start): one line in PowerShell, about a minute.** · [Features](#features) · [Setup and troubleshooting](docs/setup.md) · [Using it](docs/usage.md)

![Micro: the spotter moves marines out of a Psionic Storm, then splits them against banelings](docs/media/micro.gif)

> Not affiliated with or endorsed by Blizzard Entertainment; StarCraft is a trademark of Blizzard Entertainment, Inc. The spotter runs only in local, offline games against the built-in AI, through Blizzard's official bot API: no memory reading, no simulated input, no Battle.net, no ladder.

## Quick start

You need:

- **Windows 10.** Windows 11 should work, but is not tested yet. The Mac version of StarCraft II has no bot API, so the spotter does not run on a Mac.
- **StarCraft II**, installed with the Battle.net app (the free version is enough) and **started once**: wait for the main menu, then quit.

No Git, no Python and no administrator rights are needed.

1. Open PowerShell: click Start, type `PowerShell` and click **Windows PowerShell** (not "Run as administrator").
2. Paste this line and press Enter:

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1 | iex"
   ```

   In mainland China, this line instead: uv, Python and the packages then come from mirrors in China, but the script and the spotter's code still come from GitHub. raw.githubusercontent.com is often blocked there; if the line cannot connect, see [mainland China](docs/setup.md#mainland-china).

   ```powershell
   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1))) -China
   ```

3. The installer says what it does at each of its 7 steps. It installs [uv](https://docs.astral.sh/uv/), which brings Python, puts the latest release in `%USERPROFILE%\sc2-spotter` and installs the packages. When Blizzard's Melee map pack (the maps the spotter plays on) is missing, it shows Blizzard's AI and Machine Learning License and asks: type `yes` to accept it and download the maps. Then it checks the setup, puts an **SC2 Spotter** shortcut on the desktop and opens the start window. About 30 seconds on a fast connection, about a minute with `-China`.
4. In the start window, pick your race, the computer and a map (**+ Add** adds an ally or another opponent), and press **START GAME**. Next time, double-click **SC2 Spotter** on the desktop.

![The start window in English: a 2v2, you and our teammate (the spotter plays it) against two computers](docs/media/start-window-en.png)

**To update**, run the same line again: the new version replaces the old one, and your games, settings and pictures stay.

The window opens in your Windows display language; 中文 | English, right of the tabs, switches it. For the Chinese voice, add "Chinese (Simplified)" with text-to-speech in Windows' language settings ([voices](docs/setup.md#voices)). Blizzard's official race emblems do not come with the spotter: the **Assists** tab can download them from Blizzard's site, for your own use ([usage](docs/usage.md#the-start-window)).

If the installer stops, it names the step and what to do. Installing by hand (Git or a ZIP), StarCraft II in another folder, mainland China, antivirus prompts, your own settings, uninstalling and troubleshooting: [docs/setup.md](docs/setup.md).

## Features

What holds for every feature:

- **You stay in control.** The spotter takes a unit only for a moment, and the moment you give that unit an order it is yours again (and left alone for a few seconds).
- **You see what it does.** Every unit it holds gets a colored circle and a label (`AI-dodge`, `AI-split`, ...).
- **Every switch** below can be set before the game (the start window's Assists tab, or `--assist`) and changed in the game with its chat command. `!on` / `!off` or the mouse's front side button turns the spotter on and off.
- **`!bug`** in the chat marks a moment the spotter got wrong, to find later in the replay and the log.
- **After each game**, a summary: how often each behavior stepped in and how often you took units back, supply-blocked time, how far the build got.
- **Chinese or English**: the start window, the coach's voice and its chat lines.
- Terran, Protoss and Zerg; 1v1; team games up to 3v3 (2v2, 2v3, 2v4, 3v3), with computer allies or the spotter's own teammate, which plays a second army beside you; and you alone against two or three computers (1v2, 1v3). Each team game draws its start locations: your side together, every enemy across the map. Team games need team maps, which you make once ([Team games](#team-games) below).

### Micro

Each is `on` or `off`.

<!-- assists:micro:start -->

| Name | What it does | Chat | Default |
| --- | --- | --- | --- |
| Dodge spells (`effect_dodge`) | Pulls units out of Psionic Storm, Corrosive Bile, Lurker spines and nukes; flyers (a Battlecruiser, a Viking) out of storms, biles and nukes, never in the middle of a Tactical Jump or a Yamato. | `!dodge` | `on` |
| Split (`baneling_split`) | Spreads your units when Banelings run in. | `!split` | `on` |
| Retreat (`low_hp_retreat`) | Pulls a badly hurt ranged unit back behind the army, firing on the way when an enemy is already in range, at any life; a hurt flyer flies back clear of enemy anti-air (a Battlecruiser keeps firing on the way). | `!retreat` | `on` |
| Blink back (`blink_back`) | A Stalker low on health and out of shields blinks away (once Blink is researched). | `!blink` | `on` |
| Join fights (`auto_join`) | Idle army nearby joins a fight it can win, and stays out of a hopeless one; at your own base it always defends, and idle Queens join too. Armed flyers join a fight they can shoot into. | `!join` | `on` |
| Kite (`kite`) | Ranged units with the longer range shoot and step back, and chase when the enemy retreats. Flyers too; Battlecruisers and Phoenixes shoot as they back off. | `!kite` | `on` |
| Air shoots anti-air first (`air_focus`) | When every army unit near a flyer is in the air (carriers, void rays, Battlecruisers), it shoots the enemies in range that can shoot air first, the most hurt first. Only on your attack-move or with no order, never when you sent it at a unit. | `!aa` | `on` |
| Armed enemies first (`armed_first`) | A unit hitting something harmless (an Evolution Chamber, an Extractor, an Overlord, eggs) switches to an enemy in range that can fight (a Spine Crawler, a Zergling), one that can hit it first, the most hurt first. A unit already on an armed enemy is left alone. Only on your attack-move or with no order. | `!armed` | `on` |
| Dodge unseen fire (`unseen_fire`) | Pulls units out of range of an enemy they cannot see, usually one on high ground. | `!unseen` | `on` |
| Keep formation (`march`) | On a long attack-move, front-liners such as Marauders and Zealots walk in front, fast units stay with the slow core, hurt units keep behind the healthy ones, and support units follow behind. | `!march` | `on` |
| Support safety (`support_safety`) | Medivacs, Warp Prisms, Observers and the like fall back behind the army when shot at. | `!safety` | `on` |
| One-key scout (`scout_run`) | Select units and press the scout key (Ctrl+E): they scout the enemy natural, main and next bases with move commands only, turn away when shot, say what they see, and come back. Any command of yours takes them back. | `!scoutrun` | `on` |
| After scouting (`scout_after`) | What a scout does after its route: go home (workers back to mining, others to your army), watch outside their natural and report their army moving out, or keep circling. One of `home`, `watch`, `loop`. | before the game | `home` |
| Scout key (`scout_key`) | The key that sends the selected units scouting: Ctrl+E (F9 and Ctrl+F9 open SC2's achievements), or F13-F16 (keys SC2 does not use), or none. One of `ctrl+e`, `f13`, `f14`, `f15`, `f16`, `off`. | before the game | `ctrl+e` |

<!-- assists:micro:end -->

### Macro automation

Each is `off`, `remind` (the coach tells you, you do it) or `auto` (the spotter does it).

<!-- assists:macro:start -->

**All races**

| Name | What it does | Chat | Default |
| --- | --- | --- | --- |
| Idle workers (`idle_worker`) | Sends idle workers back to mining, and moves workers to a new base as it finishes. | `!work` | `auto` |
| Auto supply depots / Auto pylons / Auto overlords (`auto_supply`) | Builds supply before you are blocked: Supply Depots, Pylons, Overlords. | `!supply` | `auto` |
| Auto workers / Auto drones (`auto_worker`) | Keeps training workers, up to what your bases can use. | `!scv` | `auto` |
| Auto gas (`auto_gas`) | Puts workers on gas when a gas building is done, and adds or removes them as the build needs gas. | `!gas` | `auto` |
| Auto cancel (`auto_cancel`) | Cancels a building or cocoon that is about to die before it is done, for the refund. | `!cancel` | `auto` |
| Auto deploy (`auto_deploy`) | Siege Tanks, Widow Mines, Lurkers and the like set up when they stop and pack up before they move (Liberators stay yours). | `!deploy` | `auto` |
| Auto build step (`auto_step`) | Makes the build's current step for you when it is left behind. | `!step` | `off` |

**Terran**

| Name | What it does | Chat | Default |
| --- | --- | --- | --- |
| Auto repair (`auto_repair`) | SCVs repair damaged buildings and mechanical units, more SCVs the more is missing (about 15 s a repair). | `!repair` | `auto` |
| Auto stim (`auto_stim`) | Marines and Marauders use Stimpack together as a fight starts. | `!stim` | `auto` |
| Auto Yamato (`auto_yamato`) | Battlecruisers fire the Yamato Cannon at an enemy worth it in range (capital ships, Thors, sieged tanks, casters first), one Battlecruiser a target unless one shot leaves a whole one's worth. | `!yamato` | `auto` |
| Auto scan (`auto_scan`) | Scans for cloaked or burrowed enemies, and for unseen enemies hurting you from high ground. | `!scan` | `auto` |
| Auto MULE (`auto_mule`) | Orbital Commands call down MULEs, keeping energy for a scan when it is needed. | `!mule` | `auto` |

**Protoss**

| Name | What it does | Chat | Default |
| --- | --- | --- | --- |
| Safe shades (`auto_shade`) | Cancels an Adept's shade before it lands in a fight it would clearly lose. | `!shade` | `auto` |
| Auto feedback (`auto_feedback`) | High Templar use Feedback on enemy casters with energy. | `!feedback` | `auto` |
| Auto prismatic alignment (`auto_prismatic`) | Void Rays turn on Prismatic Alignment against armored targets. | `!prismatic` | `auto` |
| Auto guardian shield (`auto_shield`) | Sentries cast Guardian Shield when the army around them is shot by ranged units. | `!shield` | `auto` |
| Auto oracle beam off (`auto_beam`) | Turns an Oracle's beam off when it has had nothing to shoot for a while, to save energy. | `!beam` | `auto` |
| Chrono boost (`auto_chrono`) | Nexuses use Chrono Boost on busy buildings, first on what the build and its plan wait for; on remind it says which building and what for. | `!chrono` | `auto` |

**Zerg**

| Name | What it does | Chat | Default |
| --- | --- | --- | --- |
| Auto transfuse (`auto_transfuse`) | Queens Transfuse units and buildings hurt in a fight. | `!transfuse` | `auto` |
| Auto bile (`auto_bile`) | Ravagers fire Corrosive Bile. | `!bile` | `auto` |
| Auto inject (`auto_inject`) | Queens inject larvae. | `!inject` | `auto` |
| Auto queens (`auto_queens`) | Trains enough Queens: one per Hatchery to inject, plus two for creep. | `!queens` | `auto` |
| Auto creep (`auto_creep`) | Creep Queens place creep tumors, and each tumor spreads once; no Queen goes off to place one while your base is under attack. | `!creep` | `auto` |

<!-- assists:macro:end -->

### Coach

The coach follows a build order for your matchup (`uv run copilot builds` lists them; `!build KEY` switches in the game) and says each next step with its hotkeys; the build's steps and the battle plan's calls also go to the chat, its other lines are voice only (`voice.chat: all` sends every line). Each switch is `on` or `off`.

![The coach during a Terran opening: the next build step on the screen and in the chat](docs/media/coach.gif)

<!-- assists:coach:start -->

| Name | What it does | Chat | Default |
| --- | --- | --- | --- |
| Coach (`coach`) | Voice and chat reminders about macro, and the build order's next step with its hotkeys. | `!coach` | `on` |
| Battle plan (`plan`) | The build's battle plan: when to defend, harass or attack, and how to split the army. | `!plan` | `on` |
| Scouting (`scout`) | When to scout and with what, a reminder when you have not looked for a while, and what new was seen. | `!scout` | `on` |
| Money ready reminder (`build_afford`) | Says a step again once you can pay for it: "Money's ready: Barracks". | `!afford` | `on` |
| More production (`production_more`) | Every production building busy and money banking: "build another Barracks". (Terran, Protoss only.) | `!more` | `on` |
| More gas (`gas_more`) | Gas short and every gas building full: "build another gas". | `!gasmore` | `on` |
| Skip steps left behind (`build_skip`) | Skips a step far behind that you have moved past (off: the build waits for it). | `!skip` | `on` |
| Upgrade reminders (`upgrade_next`) | An upgrade building is idle: says what to research next, or what to build first. | `!upgrade` | `on` |
| Reinforcements (`reinforce`) | Reinforcements for the Computer, so a won fight is not the end: after a big fight you won, remind asks (type !reinforce), auto sends them. They come to 70% of your army by default (its army seen counted; reinforce_percent below, or !reinforce 90 for 90% once), of the units it showed this game, behind its base away from your army; as often as you like. Only in a game you play, team games too (your side's army, an equal part to each Computer still in); the summary and `copilot runs` mark the game. | `!reinforce` | `remind` |
| Reinforcements, % of your army (`reinforce_percent`) | How much the Computer gets each time, as a percent of your army: 50, 70 (the default), 100, 120 or 150. Under 100 you should still win the next fight; over 100 it is a real fight. !reinforce N asks another N for once. One of `50`, `70`, `100`, `120`, `150`. | before the game | `70` |
| Coach lines in the chat (`chat`) | Which of the coach's spoken lines also go to the team chat: steps (the default: the build's steps, money ready, behind, skipped, build first, and the battle plan's calls), all, or off (none; the build's next step still goes once, coach.chat_next). The rest are spoken only; !status and !help always answer in the chat. One of `steps`, `all`, `off`. | before the game | `steps` |

<!-- assists:coach:end -->

### Control groups

Groups 0–8; 9 is the spotter's (it keeps your selection there for a moment).

<!-- assists:groups:start -->

| Name | What it does | Chat | Default |
| --- | --- | --- | --- |
| Auto grouping (`auto_group`) | New army units join a control group, and units of your own group are kept out of it. It waits while you have a worker selected (your build menu stays open) or more than one unit type (your Tab subgroup stays), and for a pause in your clicks. | `!group` | `on` |
| Group production buildings (`auto_group_buildings`) | Finished production buildings (Barracks, Gateways, Hatcheries...) join a control group, at the same moments as the army. | before the game | `off` |
| New army's group (`army_group`) | The group new army units join. One of `0-8`. | before the game | `2` |
| Your own group (`exclude_group`) | Your own group: the spotter never changes it and keeps its units out of the army's group. One of `0-8`, `none`. | before the game | `1` |
| Production buildings' group (`buildings_group`) | The group production buildings join, with production buildings grouping on. One of `0-8`. | before the game | `4` |

<!-- assists:groups:end -->

How each feature behaves in detail: [docs/features.md](docs/features.md).

## Team games

A fresh install plays 1v1 only. A team game needs a team version of the map, made once: `copilot maps make-team` copies the map into `Maps\Teams\Pinned\` with the alliances in its script (the original map is not changed). Flat64, from the Melee pack, has four start locations, enough for these (in PowerShell, in the spotter's folder: `cd $HOME\sc2-spotter` after the one-line install):

```powershell
uv run copilot maps make-team Flat64 2v2              # you and a computer ally against two
uv run copilot maps make-team Flat64 2v2 --teammate   # you and our teammate (the spotter plays it) against two
uv run copilot maps make-team Flat64 1v3              # you alone against three (or 1v2)
```

Reopen the start window and **+ Add** offers the lineups the installed maps have. 2v3, 2v4 and 3v3 need a map with six or eight start locations (a 2v4 needs eight), and neither the Melee pack nor Blizzard's downloadable map packs has one; this project ships no maps. With such a map of your own in `Maps\`, make its versions the same way (`MAP 2v3`, `2v4`, `3v3`, `3v3 --teammate`). Where the maps used in development came from, and the details: [docs/setup.md](docs/setup.md#team-maps). 4v4 is not played yet.

## In the game

- **Mouse side buttons**: the front one (mouse5) turns the spotter on and off, the back one (mouse4) mutes it. Change them under `hotkeys:` in your own settings, `config\user.yaml` ([your settings](docs/setup.md#your-settings)).
- **Chat commands**: type them in the game's chat box. Each switch's command is in the tables above (`!gas remind`, `!kite off`); these are the most used:

| Command | What it does |
| --- | --- |
| `!on` / `!off` | the spotter on / off |
| `!status` | says which switches are off or only remind; every switch goes to the chat |
| `!help` | every command, in the chat |
| `!bug note` | marks this moment, with an optional note |

Every command, including `!build`, `!army` and `!voice`: [docs/usage.md](docs/usage.md#chat-commands).

## Command line

The start window's command line (**Command ▸** under **START GAME**) is the same game as a command, typed in PowerShell in the spotter's folder (`cd $HOME\sc2-spotter` after the one-line install):

```powershell
uv run copilot play --race protoss --vs terran --difficulty Hard --ai-build Rush
uv run copilot play --race zerg --vs protoss --build roach
uv run copilot play --assist auto_gas=off,join=off          # switches at the start
uv run copilot play --mode 2v2 --ally protoss --vs zerg:Hard,terran
uv run copilot play --mode 1v3 --race protoss --vs zerg,terran,protoss   # you alone against three
uv run copilot runs                                         # your last 20 games
```

Every argument, what each game records and the exit codes: [docs/usage.md](docs/usage.md).

## Reporting a problem

1. When the spotter does something wrong, type `!bug` and a short note in the chat.
2. After the game, click "Open run folder" in the start window (or open `runs\<time>\` in the spotter's folder, `%USERPROFILE%\sc2-spotter` after the one-line install), and attach `copilot.log` and `summary.json` to a bug report: [open an issue](https://github.com/kouxing2000/sc2-spotter/issues/new/choose) and pick **Bug report**.

A game that will not start, or a start window that will not open: [troubleshooting](docs/setup.md#troubleshooting).

## Development

Setup, checks, tests and the rules for the code: [CONTRIBUTING.md](CONTRIBUTING.md). How the code fits together and where to add things: [docs/architecture.md](docs/architecture.md). The checks that need a person at the keyboard: [docs/manual-testing.md](docs/manual-testing.md). Changes: [CHANGELOG.md](CHANGELOG.md). Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md). The development log before v0.1.0 (in Chinese) is in git: `git show dev-history:docs/progress.md`.

## License

MIT, see [LICENSE](LICENSE).
