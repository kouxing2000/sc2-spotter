# 使用

[English](usage.md) | **中文**

开局窗口的每一项、`copilot play` 的全部参数、全部聊天命令、每局记录了什么、退出码。每个辅助技能做什么，见 [README](../README.zh.md#功能) 里的功能表；细节见 [features.zh.md](features.zh.md)。

## 开局窗口

用桌面快捷方式（[setup.zh.md](setup.zh.md#7-桌面快捷方式)）或 `uv run copilot gui` 打开。每一项都有默认值：上一局的选择，第一次是配置里的。

1. **我方**、**敌方（电脑）**（2026-12-16 起，偏差 352）：窗口打开是 1v1，两张卡片各一行：**你**、**对手 1**。每一行一样：名字，四个小的种族按钮（人族 / 神族 / 虫族 / 随机；随机是游戏开始时由 SC2 给），电脑的行后面是 **难度**、**打法**。卡片标题右边的 **+ 添加** 加一个人，加出来的行最右边的 **×** 去掉它（你和对手 1 没有 ×）。我方的 + 会打开一个小菜单，有两种队友（2026-12-17 起，偏差 353）：**我们的队友**，副驾控制的那个（最多一个）；**电脑队友**，SC2 的电脑。每个名字下面一行小字写着选它变成什么（“变成 2v2（敌方也多一个）”），要换地图时写着换成哪张（“Simple64 没有 2v2（可带队友）：会换成 Flat64”）。选不了的还在菜单里，是灰的，那行小字写着为什么：1v3 时电脑队友写着“2v3 的地图只能带我们的队友：电脑队友会出生在敌人中间”（这些图把电脑都放在地图对面）；一张队友版的图都没有时我们的队友也这样写着。菜单里上下键移动、回车选，Esc 或者点别的地方关掉；Tab 键能走到我方的 +，空格、回车或下键打开菜单。能凑出的阵容：1v1、1v2、1v3、2v2、2v3、2v4、3v3（2026-12-17 起，偏差 357）。我方最多三个人：4v4 还不能打。3v3 有两行盟友：第一行跟 2v2 一样有 **电脑 | 我们的队友** 开关，第二行一直是 **电脑队友**。旁边已经有电脑队友时加我们的队友，队友排第一，电脑挪到第二行；2v2 或 2v3 里已经有我们的队友时加电脑，队友还是第一。去掉电脑剩下 2v3（带我们的队友）；去掉第一个盟友，第二个往上挪，剩下电脑时是 2v2（敌方也少一个：2v3 的地图只能带我们的队友）。1v1 时按我方的 +，敌方也多一个，直接是 2v2。去掉队友后剩下的阵容没有地图能打时，敌方也少一个：没有 1v2 的图时 2v2 去掉队友是 1v1，2v4 去掉队友是 1v3（没有 1v4）。鼠标放在敌方的 + 或 × 上，小框写着按下去变成什么（“加一个：变成 1v3”）。按不了的是灰的，小框写着为什么（“没有 2v5 的地图”）；两种队友都加不了时我方的 + 是灰的，小框写着为什么（“我方最多三人：4v4 还不支持”，两种原因不一样时一种一行）。要换地图的 + 颜色淡一点，小框写着会换成哪张（“Simple64 没有 1v2：会换成 FearandFaithLE”），按下去以后地图下拉框下面一行写着换成了什么（“换成了 Slowdive：Flat64 没有 2v3”），在地图列表里选一张图这一行就没了。× 去掉中间的对手时，后面的对手往上挪一行，去掉的那个的选择留着，下次按 + 时回来。游戏进行中这些按钮都是灰的。
2. **难度**（下拉框，右边一排色块，越往右越难，紫色是作弊的三档）：VeryEasy、Easy、Medium、MediumHard、Hard、Harder、VeryHard，以及作弊的 CheatVision（全图视野）、CheatMoney（额外收入）、CheatInsane（两样都有，还更快）。框里只写名字，打开的列表里每一档后面有一句说明。
3. **打法**：RandomBuild（电脑自己挑）、Rush（早期压制）、Timing（时间点进攻）、Power（大部队强攻）、Macro（先发展经济）、Air（空军）。1v2、1v3、2v3、2v4 时电脑都先设成 Macro（`game.team_ai_builds`），可以再改；每个阵容改过的打法回到这个阵容时还在。
4. **队友**：2v2 时盟友那一行名字的位置是 **电脑 | 我们的队友**：就是你在 + 的菜单里选的那种，也可以在这里换。选电脑，盟友就是 SC2 的电脑，有种族、难度、打法。选我们的队友（`--teammate`，[2v2](#2v2)）时，地图只列有队友版的图（`<图>_2v2_teammate`），盟友只能选人族、神族或随机（随机是神族），虫族的按钮灰掉，难度和打法的位置写着“副驾来打：只选种族”。一张队友版的图都没有时 **我们的队友** 是灰的，鼠标放上去写着为什么。2v3、2v4 的盟友总是我们的队友（随机是人族），那一行写着“我们的队友”，开局时地图把你和队友挪到相邻的出生点（[2v3、2v4](#2v32v4)）。盟友是电脑的 2v2 再加一个对手变成 2v3 时，敌方 + 的小框会写“（盟友会是我们的队友）”；再去掉那个对手，盟友回到电脑。从菜单选我们的队友加成的 2v3，去掉一个对手回到 2v2 时还是我们的队友。1v2、1v3 是你一个人打（[1v2、1v3](#1v21v3)）。敌方卡片最下面一行小字说这个阵容的地图怎么放人：2v2 出生点是随机的、盟友可能在对角；1v2、1v3 只列守得住的图；2v3、2v4 电脑全在对面。
5. **教练的开局**（build，玩家下面单独一块，说明在下拉框下面）：先是这个对阵的默认 build（对阵按你和对手 1 的种族），然后是你这个种族的其他 build（每个后面跟一句说明，和 `uv run copilot builds` 列的一样），最后是 none（不跟 build，教练照样提醒补人口、空闲农民等）。换种族时列表跟着换；选随机种族时只能选默认或 none，因为开局前还不知道是哪个种族。队伍阵容的默认 build 是这个阵容自己的。
6. **地图**（右边一栏，标题是“2v4 的地图”这样）：一张基础地图一项，打开的列表里写着这张图能打哪些阵容，例如 `FearandFaithLE — 1v1 1v2 1v3 2v2（可带队友）`，框里只写图名。列表里只有能打现在阵容的图；纯的对战图（`Maps\Melee`、`Maps\Ladder…`）只能 1v1，`Maps\Teams` 里的 `<图>_1v2`、`<图>_2v2` 这些是它的队伍版。实际用哪个文件窗口按阵容选：2v2 是 `FearandFaithLE_2v2`，带队友时是 `FearandFaithLE_2v2_teammate`（3v3 带队友是 `Slowdive_3v3_teammate`；命令里的 `--map` 就是它）。Simple64、Simple96、Simple128 在最前，Flat 和 Empty 这几张测试图在最后，后面标着“（测试）”。下面是这张图自己的小地图（从 `.SC2Map` 文件里读出来的）、能打的阵容、这个阵容用的文件、有几个出生点。测试图的小地图是一片纯色（编辑器存的时候没有地形），窗口在上面用绿点标出出生点；Empty128 一个出生点都没有，框里写“没有出生点”。在 1v1 里，队伍图和队友版的图都不出现（在队伍图上 2 号玩家是盟友）。以前存的设置文件照样能读：没有阵容的就是 1v1，4v4（或者没有 3v3 地图时的 3v3）回到 1v1，存的 `_2v2` 或 `_2v2_teammate` 都回到同一张基础图。
7. **辅助技能的开关**：在第二个标签页 **辅助** 里。左边是微操（各自 on / off）、教练和它的几项提醒、给电脑补兵（off / remind / auto，下面一行是补多少：50% / 70% / 100% / 120% / 150%，[见下](#给电脑补兵)）、发到聊天的话（只发 build 和作战计划、每句都发、都不发：`voice.chat`，偏差 344）、自动编队（on / off），再下面是编队用的三个队号（见 [features.zh.md](features.zh.md#编队)）和 **一键探路**：探完以后做什么（回家、在对面二矿外放哨、一直绕圈）和探路键（Ctrl+E、F13–F16，或者不用；见 [features.zh.md](features.zh.md#微操)）；右边是运营（各自 off / remind / auto），下面是你这个种族自己的，最下面是 **种族图案**（[见下](#换成官方图片)）。选随机时三个种族的都显示，SC2 给你哪个种族就用哪个的。每一行后面是游戏里切换它的聊天命令（例如 `!gas`）。改过的那一项名字变成蓝色，标签页标题写着改了几项（“辅助（改了 2 项）”）；**全部恢复默认** 全部回到配置里的默认值。列表是从代码和配置读出来的，以后新加的辅助技能会自己出现在这里。
8. **语言**（标签页右边，语言 中文 | English）：窗口的字、build 的名字和说明、教练的语音和聊天、`!help`、`!status` 都换成这个语言。第一次打开时用 Windows 的显示语言（中文 Windows 是中文，其他是英文），以后用你上次选的。点一下窗口马上换。命令行是 `--lang zh|en`（`play`、`gui`、`autotest`、`simtest`、`scenario` 都认）。游戏画面上的字两种语言都是英文（中文画不出来，S4）。
9. **画面**（**开始游戏** 右边）：星际2 用什么方式打开。“跟随星际2设置”（默认）按你上次在星际2自己的选项里设的打开，这一项写着现在是什么，例如“跟随星际2设置：全屏”。副驾从 `文档\StarCraft II\Variables.txt` 的 `displaymode` 读（只读，不改它）；没有这个文件或这一行时写着“跟随星际2设置：没找到，用窗口”，游戏用窗口打开。也可以选“窗口”“全屏”“无边框窗口”（也叫窗口化全屏）。和别的选择一样会记住；第一次是配置里的 `game.display_mode`（`sc2`）。命令行是 `--display sc2|windowed|fullscreen|borderless`（`play`，还有 `scenario sandbox`、`scenario banelings --drill`）。只有你自己玩的局这样打开：无人值守的（`autotest`、`scenario`、`simtest`、`suite`、`spike`）一律用窗口，`scenario sandbox --waves N` 不带 `--display` 时也用窗口。2026-12-04 以前每局都是窗口。
10. **屏幕**（**画面** 右边）：星际2 在哪块显示器上打开。“跟随星际2设置”（默认）什么都不传给星际2，它在自己记住的位置打开（`Variables.txt` 里的 `windowx`、`windowy`，只读）；这个位置在你某块显示器上时，这一项写着是哪块，例如“跟随星际2设置：副屏（左）”。下面每块显示器一项：主显示器是“主屏 2880×1800”，别的写尺寸和在主屏哪一边，例如“副屏 2560×1440（左）”。尺寸是显示器自己的像素（笔记本屏 2880×1800、缩放 200%，不是 1440×900）。选了某块显示器，就给星际2传 `-windowx -windowy -windowwidth -windowheight`：窗口模式用它的工作区（屏幕去掉任务栏），全屏和无边框窗口用整块屏幕。无边框窗口时星际2不认这几个参数（还是在主屏上打开），所以它的窗口一出来，副驾就把它挪到选的那块屏上（原来是最大化的，挪过去再最大化）；输出里有一行说做了什么，例如 `[copilot] screen: moved SC2 from DISPLAY1 to DISPLAY2 (borderless: the screen -2560,0,2560x1440); now window -2560,0,2560x1440`，或者 `SC2 already on DISPLAY2 ..., not moved`。真全屏能不能这样挪还没验证。`game.screen_move: false` 关掉挪窗口。和别的选择一样会记住；下次那块显示器没接上，这一项回到“跟随星际2设置”。命令行是 `--screen 值`，凡是收 `--display` 的命令都收；`uv run copilot screens` 列出这些值，例如 `primary`、`DISPLAY2@-2560,0,2560x1440`（Windows 给显示器的名字，加上选它时的位置：Windows 给它换了编号，按位置找回；它挪了位置，按名字找回）。显示器不在了就退回 `sc2`，这局的输出里那一行会说。无人值守的局，还有不带 `--screen` 的 `scenario sandbox --waves N`，一律用 `sc2`。

窗口不会比屏幕（去掉任务栏）高：放不下的页在页里滚动（鼠标滚轮也行），**开始游戏** 和下面的按钮一直看得到。2v4（人最多的阵容）在 1920×1080、缩放 125% 的屏幕上整页放得下，不用滚。

**开始游戏** 下面的 **命令 ▸** 点开是等价的 `copilot play` 命令（改过的辅助技能是 `--assist auto_gas=off` 这样的参数），“复制”复制下来可以在 PowerShell 里用；再点一下（**命令 ▾**）收起来。按 **开始游戏**：

- StarCraft II 按 **画面**、**屏幕** 选的方式打开；副驾的语音、鼠标侧键都照常工作。下面的输出里有一行说用的是什么、传给星际2的参数，例如 `[copilot] display: windowed (-displayMode 0; chosen); screen: DISPLAY2 2560x1440 at -2560,0 (chosen, its work area): -windowx -2560 -windowy 0 -windowwidth 2560 -windowheight 1400`。
- 窗口不会卡住，下面一块显示这局的输出（例如 `[copilot] random race: SC2 gave you zerg`）。
- 打完时副驾马上存录像、打出赛后摘要，然后星际2在它自己的“胜利”或“失败”画面上多停 60 秒（`game.end_linger_s`，最多 600，0 是不等；只有你玩的局这样，测试不等）。时间到了副驾关掉游戏；想早点结束（比如开下一局）就自己关掉星际2。副驾开的局没有得分画面（星际2 只会黑屏），所以点“得分画面”或者用别的办法离开这局，副驾在两秒左右内关掉星际2（`game.end_close_on_leave: false` 就照旧黑屏停到 60 秒）。星际2 在最前面时你打的字会进游戏，S 就是“得分画面”。星际2关掉以后，窗口显示结果，下面是赛后摘要；“打开总结”用记事本打开 `summary.json`，“打开对局文件夹”打开这局的文件夹（录像也在里面），“打开日志”打开这局的全部输出（`runs\start-gui.log`）。
- 游戏进行中关掉这个窗口，游戏照样打下去。
- 开关从开局就按你选的来；游戏里照样可以用聊天命令改（例如 `!gas auto`）。例外是编队的几项，见 [features.zh.md](features.zh.md#编队)。

选择（包括各个种族的辅助技能开关）记在 `runs\start-last.json`，下次打开窗口就是上一局的选择；删掉这个文件就回到默认。

**换成官方图片**：把 PNG 放进仓库里的 [`images\`](../images/README.md) 文件夹，重新打开窗口就用上了。`terran.png`、`protoss.png`、`zerg.png`、`random.png` 换掉种族按钮上画的图案；`maps\<地图名>.png`（例如 `maps\Simple64.png`）换掉那张图的小地图预览。**辅助** 页右边最下面的 **种族图案** 开关（画的 | 图片）点一下，对局页每一行的种族按钮就在画的图案和你的图片之间切换（没有图片的种族照样用画的图案），选择记在 `runs\start-last.json`。`images\` 里一张种族图片都没有时，这个开关是灰的，下面有一行小字写着要放哪四个文件，点它就打开这个文件夹。多大都行，透明背景会保留；只认 PNG。git 不管这个文件夹里的图片，官方图片只留在你的电脑上。`icon.png` 是窗口（标题栏和顶上的横幅）和任务栏的图标，再运行一次 `uv run copilot gui --shortcut` 也是桌面快捷方式的图标（[setup.zh.md](setup.zh.md#7-桌面快捷方式)）；没有它就用副驾自己的图标：从装好的 `StarCraft II.exe` 里读出星际争霸 II 的图标，改成金色，右下角加一个绿底白色耳机的圆章，和游戏本身的图标分得开（快捷方式要再运行一次上面那条命令才换）。

**官方种族图标**：`images\` 里缺 `terran.png`、`protoss.png`、`zerg.png` 中的任何一个时，**种族图案** 开关下面有一行蓝字 **从暴雪官网下载官方种族图标**。点它，看完说明（这些图标是暴雪娱乐的美术作品和商标，不属于 SC2 Copilot；从暴雪的星际争霸 II 官网 [starcraft2.blizzard.com](https://starcraft2.blizzard.com/en-us/) 下载到 `images\`，只供你自己在这台电脑上用），按 **下载**。下载时窗口照常能用；下完种族按钮马上换成官方图标，“种族图案”开关切到“图片”，这个选择也记下来。`images\` 里已有的图片不会被换掉；随机没有官方图标，照样是画的问号。仓库里没有图片，也没有图片的地址：点的时候副驾才从暴雪的页面上找这三个图标，只向暴雪官网要它们。下载失败（没联网，或者官网改版了）时，窗口会说原因，并可以在浏览器里打开暴雪官网。命令行也一样，要先输入 `yes`：

```powershell
uv run copilot images download               # --yes：不问；--overwrite：换掉 images\ 里已有的
```

## `copilot play`

开局窗口最后执行的就是它（窗口里 **命令 ▸** 点开的那一行）。不写的参数取 [`config/default.yaml`](../config/default.yaml) 里的值。

| 参数 | 可选值 | 默认 |
| --- | --- | --- |
| `--race` | `terran` `protoss` `zerg` `random` | `terran` |
| `--vs` | `terran` `protoss` `zerg` `random`，或 `种族:难度:打法`（例如 `zerg:Hard:Rush`）；2v2 时每个对手一个，用逗号分开 | `zerg` |
| `--mode` | `1v1` `1v2` `1v3` `2v2` `2v3` `2v4` `3v3`（[3v3](#3v3)；`4v4` 暂时会被拒绝） | `1v1` |
| `--ally` | 2v2 时你这边的电脑，`种族:难度:打法`（1v2、1v3 没有；2v3、2v4 是队友的种族，`terran` 或 `protoss`） | 随机种族，难度同第一个对手（2v3、2v4：`terran`） |
| `--teammate` | （play、simtest、autotest）盟友是我们的队友，不是电脑：等于 `--mode 2v2`、神族盟友（`--ally terran` 是人族）、地图的队友版（[2v2](#2v2)）；还很早（T1）。2v3、2v4 总是带队友。开局窗口：我方 + 菜单里的 **我们的队友**，或者 2v2 盟友那一行的 **我们的队友** | 关 |
| `--difficulty` | `VeryEasy` `Easy` `Medium` `MediumHard` `Hard` `Harder` `VeryHard` `CheatVision` `CheatMoney` `CheatInsane` | `Medium` |
| `--ai-build` | `RandomBuild` `Rush` `Timing` `Power` `Macro` `Air` | `RandomBuild` |
| `--map` | `Maps` 里任意一张地图的文件名（不带 `.SC2Map`） | `Simple64` |
| `--build` | `uv run copilot builds` 列出的 key、一个 build 文件，或 `none` | 这个对阵的默认 build |
| `--assist` | `名字=值`，可以写多次，也可以用逗号连起来：运营的 `off` `remind` `auto`，其他的 `on` `off`；名字用 id（`auto_gas`）或聊天命令的词（`gas`）；`all=off` 关掉全部；自动编队的队号：`army_group=3`、`exclude_group=1`（或 `none`）、`buildings_group=4`，0–8，三个互不相同（9 归副驾） | 配置里的值 |
| `--lang` | `zh` `en` | `zh` |
| `--display` | `sc2`（跟随星际2自己的设置，`文档\StarCraft II\Variables.txt`；没找到就用窗口）`windowed` `fullscreen` `borderless` | `sc2` |
| `--screen` | `sc2`（星际2自己记住的窗口位置，什么都不传）`primary` `DISPLAYn` `DISPLAYn@左,上,宽x高`；`uv run copilot screens` 列出来；显示器没接上：`sc2` | `sc2` |
| `--config` | 一个 YAML 文件，只写要改的键，合并到 `config/default.yaml` 上 | 无 |

```powershell
uv run copilot play --vs zerg --difficulty Medium                    # 人族打虫族（默认 build 3rax）
uv run copilot play --race protoss --vs terran --difficulty Hard --ai-build Rush
uv run copilot play --race random --vs random --map Flat64           # 双方都随机；赛后摘要里写着你拿到的种族
uv run copilot play --race zerg --vs protoss --build roach           # 指定 build
uv run copilot play --build none                                     # 不跟 build
uv run copilot play --assist auto_gas=off --assist join=off           # 开局就关掉自动采气和参战
uv run copilot play --race zerg --assist creep=remind,coach=off       # 铺军毯只提醒，教练不说话
uv run copilot play --assist army_group=3                            # 新兵编进 3 队（默认 2）
uv run copilot builds                                                # 列出所有 build 和每个对阵的默认
uv run copilot builds --check                                        # 检查所有 build 文件，不开游戏（有错误时退出码 1）
uv run copilot builds --check tvz211                                 # 查一个 build：问题，加上它的每一步和中英文说法
uv run copilot builds --check tvz211 --game                          # 再打一局（4 分钟内）：每一步都做到了就是 PASS
uv run copilot runs                                                  # 最近 20 局和它们的合计
uv run copilot runs prune --dry-run                                  # 现在会删掉的旧回放、地图副本和测试目录
uv run copilot screens                                               # 你的显示器和 --screen 的值
uv run copilot play --display borderless --screen primary            # 在主显示器上用无边框窗口
```

`--race random` 时 SC2 在开局那一刻给出种族，副驾这时才装上那个种族的设置和 build，终端会打印 `[copilot] random race: SC2 gave you zerg; build: pool`。

在运行副驾命令的控制台窗口里点一下，副驾不会再卡住。Windows 的“快速编辑模式”（QuickEdit）下，在窗口里点一下就开始选字，选着字的时候 Windows 挡住副驾打印的每一行，副驾也就停在那里（2026-12-18 有一局就这样卡在星际2启动之前）。所以副驾的任何命令运行期间，它的窗口里快速编辑是关着的：鼠标选不了字（要复制就用窗口菜单的“编辑 → 标记”），命令结束后恢复。命令还在启动时（最开始约四分之一秒，或者 `uv` 启动的时候）点出来的选择还是会卡住：在窗口里按 Esc。`--config` 文件里写 `game.quick_edit_off: false` 就不关。开局窗口开的对局没有控制台窗口，和这个无关。

## 2v2

你和一个电脑盟友，对两个电脑。

```powershell
uv run copilot play --mode 2v2 --ally protoss --vs zerg:Hard,terran   # 地图默认 Flat64_2v2
uv run copilot simtest --race zerg --mode 2v2 --ally terran --vs protoss,terran --strict
uv run copilot autotest --fast --mode 2v2 --ally protoss:Medium --vs zerg,terran --difficulty Easy
```

- **地图**：要用队伍地图，`Maps\Teams\Pinned\*_2v2`，由 `uv run copilot maps make-team Flat64 2v2` 生成（[setup.zh.md](setup.zh.md#2v2-的队伍图)）。它的脚本把 1、2 号设成盟友（共享视野），3、4 号设成盟友。
  - 2v2 用普通地图（例如 Simple64）会被拒绝：SC2 会把它当混战打。
  - 1v1 用队伍地图也会被拒绝：它会把对手设成你的盟友。
  - 不写 `--map` 时用 `game.team_maps` 里的图。
- **起点**（所有组队阵容，2026-12-17 起，偏差 359；Steven：“每次启动游戏的时候……指定出生点。当然，这个指定也是在随机的情况下选择完再指定”）：每局随机定。地图的出生点分成两边（离得最近的两半；对称的图两种分法都可能抽到），随机抽一边给我们，你和盟友出生在这一边，敌人出生在另一边。游戏用队伍图的一份副本开，副本里写好了每家的出生点（每个玩家行的 `start_loc`，spike S10ac），存在这局的运行目录里、回放旁边：副本在，回放才打得开（spike S10ad）。终端打印 `[copilot] start locations (seed N): 1: (x, y), ...`，`summary.json` 的 `start_pins` 里也有。`--seed` 会抽出同样的出生点（SC2 的种子也一样）；不给就每局重新抽。
- **结果**：按队伍算，你们两个一起赢或一起输。赛后摘要和 `runs\index.jsonl` 里有 `mode`、`allies`、`opponents`，还有每个玩家的结果。
- **教练**：两个对手种族不同时，build 和对阵按第一个对手选，终端会写 `vs 2 races, the matchup of the first`。
- 副驾怎么对待盟友：见 [features.zh.md](features.zh.md#2v2-的盟友)。
- **队友**（`--teammate`；还很早，是 [2v2 提案](2v2-proposal.md) 的 T1）：副驾自己替你打盟友，一个在自己基地的神族，不用 SC2 的电脑 AI。要用地图的队友版 `Maps\Teams\Pinned\<图>_2v2_teammate`，由 `uv run copilot maps make-team Flat64 2v2 --teammate` 生成；`--map Flat64_2v2` 会选上它。那张图上你选不上、也指挥不了队友的兵。它在屏幕左边显示 `MATE: ...`。它还不会配合你、引导你，也不说话。
  - 钱：各花各的。你的矿或气不够时，游戏直接拒你的命令，不会用队友的钱。副驾要靠这个权限才能替队友花它自己的钱，所以地图只在队友下命令前开大约 4 个游戏循环（0.2 秒）；这一下里你的命令还是可能用到它的钱。队友看得到自己准确的钱。反过来，只有你的矿超过 400 时它才能花你的钱：地图每个游戏循环看一次，不到 400 时游戏直接拒它的命令，不会用你的钱。能花时它用你超过 `teammate.borrow_above` 的部分（默认 400，矿和气分开算；比 400 小也按 400；`0` 是从来不花）：你有 650 矿时它最多用 250。事件 `teammate_borrowed` 和 `teammate_end` 里的 `borrowed_minerals` 记着它用了多少。
  - 2026-12-14 以前生成的队友图没有这些（2 号自己的 AI 还会往每个气矿多放 3 个探机）：用 `copilot maps make-team` 重新生成。

  ```powershell
  uv run copilot play --teammate --vs zerg --difficulty Easy
  uv run copilot simtest --teammate --vs zerg --difficulty Easy --minutes 7
  ```

## 1v2、1v3

你一个人，对两个或三个电脑。

```powershell
uv run copilot play --mode 1v3 --race protoss --vs zerg,terran,protoss   # 地图默认 FearandFaithLE_1v3
uv run copilot simtest --race protoss --mode 1v3 --vs zerg --map RhoskallianLE_1v3 --long
```

- **地图**：`Maps\Teams\Pinned\*_1v2` 或 `*_1v3`，由 `uv run copilot maps make-team 地图 1v3` 生成。它的脚本把电脑（2、3、4 号）设成彼此的盟友，都是你（1 号）的敌人。四个出生点的图打 1v2 会空一个，在你们这边；在那里打 1v3，有一个电脑出生在你们这边，因为对面只有两个出生点（六个、八个出生点的图电脑都出生在对面）。起点同 [2v2](#2v2)。
- **对手**：`--vs` 每个对手一个，或者一个代表全部。`--ally` 会被拒绝。电脑默认打 `Macro`（先发展再进攻），`--ai-build` 或 `--vs` 里写了别的就按写的（`game.team_ai_builds`；开局窗口用 + 加到 1v2、1v3 时把电脑都设成 `Macro`，可以再改）。模拟局里 masscarrier 对三个 Medium，电脑随机打法 8:35 输，Macro 撑到 14:00。
- **地图**：只用一个人守得住的图：分矿出口窄、能堵能守，或者有石头挡路，或者是岛图。每张装着的图的数字在 `config/map_terrain.yaml`（`uv run copilot maps survey` 从游戏的格子量出来：分矿出口几格宽、最近的电脑走地面多远）。符合的有两张：`FearandFaithLE`（分矿出口 4.7 格宽，最近的电脑走地面 166 远；默认）和 `RustBucketLE`（7.5；70）。每局都把电脑全放到地图对面以后（偏差 359），你们这边的出生点离对面的走地面至少 120 的图也算（表里的 `across`，`rules.far_min`）：任何四个出生点以上的图打 1v2，六个、八个出生点的图打 1v3（四个的图有一个电脑在你们这边）。装着的天梯图对面都在 120–219 远（CanyonofTribulation 120.4，Ujari 129，其余 162 以上）；Flat 几张图 23–102。开局窗口列出符合的图，上面两张在前；`--map` 还能打别的图，这时教练开局说一次这张图开阔。`OldSunTempleLE` 只有两个玩家位。`copilot maps make-team 地图 1v3` 四个出生点以上的图都能做。
- **build**：神族在这里默认用 `masscarrier`，后期航母打法（`config/races/protoss.yaml` 的 `default_builds`）；别的种族用第一个对手的默认。`--build carrierturtle` 是两矿龟缩：2:30 前分矿有光子炮和护盾充能器（图上分矿有路口就放在路口里面），先虚空辉光舰，再航母，六个航母后开三矿。模拟局对三个 Medium 电脑，它损失少，但经济比 masscarrier 小，所以不是默认（`progress.md` 偏差 316）。
- 结果、教练和 2v2 一样。

## 2v3、2v4

你和队友打三个或四个电脑（Steven，2026-12-15：“一个主防一个主攻”）。队友是人族，主防；你主攻。它跟你一起进攻，人口快满时自己推（2026-12-16：“跟我打+满人口自己推”）。

```powershell
uv run copilot play --mode 2v3 --race protoss --vs random              # 地图默认 Slowdive_2v3
uv run copilot simtest --mode 2v4 --race protoss --vs random --difficulty Medium --minutes 3
uv run copilot play --mode 2v3 --race terran --ally protoss            # 反过来
```

- **地图**：`Maps\Teams\Pinned\*_2v3` 或 `*_2v4`，由 `uv run copilot maps make-team Slowdive 2v3`（或 `2v4`）生成，六个、八个出生点的图都能做（2v4 要八个：对面四个）。总是队友图（没有 `_teammate` 后缀）。每局把你和队友定在一边、电脑都定在另一边，同 [2v2](#2v2)；谁都不挪，电脑在自己出生的地方发展。2026-12-17 以前生成的 2v3、2v4 图开局后会挪你和队友（对面才有出生点），2026-12-16 21:30 以前的还会让 2 号自带的 AI 把队友闲着的 SCV 派到地图对面（偏差 350）。副驾两种都不用，会告诉你怎么重新生成。
- **队友**（同 [2v2](#2v2)：你选不上它的兵；屏幕上显示 `MATE: ...`）：人族，补给站、兵营、气矿，19 人口开分矿，重工厂加科技挂件，最新基地门口一个地堡，攻城坦克在那里排成几排架起来，陆战队进地堡，其余跟着它；再多造重工厂和基地，看到敌人空军后造工程站、每个基地一个导弹塔（`teammate.terran`）。它守自己的基地，也守你的。你的部队出门、在敌人基地或在打仗、价值是那里敌人的 1.2 倍时（`teammate.army.join_above`），它跟你进攻；你的部队回家它也回家。人口到 190（`teammate.army.push_supply`）它自己进攻，出去的部队低于 60 人口（`teammate.army.push_until`）就回家再攒。两种进攻都是全军出动，坦克也去，只在门口留 4 辆（`teammate.terran.home_tanks`）。坦克收着走，地面上的敌人进了 13 格就地架起来，16 格内（`teammate.terran.unsiege_at`）没有敌人了再收起来接着走。它的基地或你的基地被打时，还是先回来守。屏幕上它那一行写 `attack (join)` 或 `attack (push)`。`--ally protoss` 是 2v2 的神族队友，它会自己进攻（`teammate.role`：`auto`、`attack`、`defend`）。
- **build**：神族在这里默认 `teamcarrier`，比 `masscarrier` 贪：队友守路口，所以早开三矿、三个星门，六个航母加空中攻击一级就出门。你打人族（队友神族）时用第一个对手的对局 build。
- **对手**：同 1v2、1v3（默认 `Macro`）。


## 3v3

你和两个盟友打三个电脑，地图是 Slowdive（Steven 2026-12-17：“两个 3v3 先做”；偏差 357）。盟友可以是我们的队友加一个电脑，也可以是两个电脑。

```powershell
uv run copilot play --mode 3v3 --teammate --race protoss --vs random    # 你、队友（人族）和一个电脑盟友
uv run copilot play --mode 3v3 --race protoss --vs random               # 你和两个电脑盟友
uv run copilot play --mode 3v3 --teammate --ally protoss,zerg           # 队友神族，电脑盟友虫族
```

- **地图**：`Maps\Teams\Pinned\<图>_3v3`（两个电脑盟友）和 `<图>_3v3_teammate`（2 号是我们的队友），用 `uv run copilot maps make-team Slowdive 3v3` 和 `... 3v3 --teammate` 生成，六个、八个出生点的图都能做。
- **谁出生在哪**：每局把你和盟友定在一边、三个敌人定在另一边，同 [2v2](#2v2)，电脑选什么种族都一样（2026-12-17 以前靠一张查过的 SC2 种子表，随机和指定种族混着选时没有表）。
- **队友**：跟 [2v3、2v4](#2v32v4) 一样。它只指挥自己的单位，不碰电脑盟友的。
- **副驾**：SC2 告诉它别的每一家的出生点，盟友的也在里面；它只留敌人的（`keep_enemy_starts`），所以敌人主基地是最近的敌人出生点，在地图对面，你们这边空着的出生点不会当成敌人的。
- **开局窗口**：我方的 + 能凑出 3v3（两行盟友，见开局窗口一节）。
- **还没做**：4v4。
## 聊天命令

在游戏聊天框里输入。只认以 `!` 开头的消息，见 [`copilot/control/chat.py`](../copilot/control/chat.py)。

每个开关有自己的命令，列在 README 的[功能表](../README.zh.md#功能)里：微操、教练、自动编队是 `on` / `off`，运营是 `off` / `remind` / `auto`（例如 `!kite off`、`!gas remind`、`!chrono auto`）。其余的命令：

| 命令 | 作用 |
| --- | --- |
| `!on` / `!off` | 打开 / 关掉整个副驾（总开关） |
| `!voice on\|off` | 语音（静音） |
| `!build list` / `!build KEY` / `!build off` | 列出 build、换 build、不跟 build。你明显换了打法时，教练说一次“换打法了，不再提示开局；要换打 !build KEY”，之后不再提 build 的步骤；打 `!build KEY` 就按那个 build 接着提示 |
| `!army list` / `!army NAME` | 列出 / 切换当前 build 的兵种配比 |
| `!scout` | 选中的单位去探路，和探路键一样；选着正在探路的单位时是收回（见 [features.zh.md](features.zh.md#微操)）。`!scout on\|off` 还是教练的侦查提醒 |
| `!reinforce` | 给电脑补兵（[见下](#给电脑补兵)）：`!reinforce` 补开局选的那么多（默认你兵力的 70%；组队局按我方全部的兵，平分给还在的电脑），`!reinforce 100` 这一次补 100%（多少都行）；`!reinforce off\|remind\|auto` 改模式 |
| `!restart` | 这一局从头再来（[见下](#重新开始一局)）；只在你自己玩的局里，无人值守的测试不理它 |
| `!status` | 语音说出关着的和只提醒的开关，最后说“其余都开着”；每个开关的状态发到队伍聊天里 |
| `!help` | 所有命令和它们管什么，发到队伍聊天里（语音说“命令列表发在聊天里了”） |
| `!bug 备注` / `!mark 备注` | 标记这一刻：看到副驾做错了什么就打，备注随便写（中文也行，也可以不写）。屏幕左上显示 `Marked 3:12 (#1)`，语音说“记下了”；这一刻的状态记进日志，赛后摘要列出每个标记的游戏时间，去录像里找（[见下](#bug-标记以后怎么找)） |

同一个开关的其他叫法：见 [features.zh.md](features.zh.md#其他叫法)。

**鼠标侧键**：前侧键（mouse5）开关整个副驾，后侧键（mouse4）静音。热键在 [`config/default.yaml`](../config/default.yaml) 的 `hotkeys:` 里改，可以换成键盘键（f1–f24、a–z、0–9），前面加 `ctrl`、`shift`、`alt` 就是组合键（`ctrl+e`：正好按着这几个修饰键才算，左右都行，按住不放只算一次）。`uv run copilot keytest` 显示每个键和组合键被认成什么名字。

**探路键**：默认 `Ctrl+E`（`hotkeys.scout`；单按 `F9` 会打开星际2的成就面板，`Ctrl+F9` 也会）。游戏里选中一个或几个单位（比如一个工程车或一个死神）按一下，它们就去探路，你接着打，副驾边走边报看到了什么。给它们下任何命令就收回，选着它们再按一次也收回。换别的键（F13–F16）或者不用键，在开始窗口的 **辅助** 页里选，或者改 `hotkeys:`；要选 SC2 自己不用的键，因为游戏也会收到这个键。探完以后做什么也在同一页选（见 [features.zh.md](features.zh.md#微操)）。

### 给电脑补兵

攒了一大波兵 A 过去打赢了，电脑没过多久就退出（它的兵没了、你的兵压在它家门口，大约一分钟它就不声不响地离开，不打 gg）。补兵就是在它退出之前给它刷一波兵，让你再打一仗（Steven，2026-12-14）。

- **补多少**：你现在的兵（晶矿加瓦斯，按剩下的血算；农民、建筑不算）的 70%，减去电脑看得到的兵。开局窗口 **辅助** 页、补兵下面那一行“补兵多少”可以选 50% / 70% / 100% / 120% / 150%（命令行 `--assist reinforce_percent=100`，配置 `reinforce.percent`）；游戏里 `!reinforce 90` 是这一次补 90%（20 到 150 都行）。只补兵，不补农民和建筑，所以它的经济还是打残的样子；不到 100% 这一波你应该还是打得过。
- **组队局**（1v2、1v3、2v2、2v3、2v4、3v3；Steven，2026-12-18，偏差 368）：按我方全部的兵算，你的加上盟友的（电脑盟友，或者副驾的队友），减去看得到的所有敌人的兵。还在的每个电脑平分一份，兵种照它自己出过的（见得太少按它的种族），刷在它自己的基地后面。已经什么都没有的电脑（知道的建筑一个都没了，它的出生点也看过是空的）不补，它那份分给别的电脑。电脑全都像是没东西了、游戏却还没结束（有电脑还有你没找到的建筑），就全给最后看到它建筑的那个电脑（偏差 369）。盟友永远不补。
- **补什么**：它出过的兵种，按它同一时间出过的最多数量配比；见得太少时按种族的默认配比（虫族蟑螂、刺蛇、跳虫、劫掠者，人族枪兵、掠夺者、坦克、医疗运输机，神族追猎、狂热者、不朽者、哨兵；`reinforce.mixes`）。
- **补在哪**：电脑离你的兵（组队局：我方的兵）最远的那个基地后面，离你的每个兵至少 25 格，不会刷在你脸上。你的兵正压在它的基地上时，就刷得更远（照样离你的兵 25 格以上，也离我方的主基地 25 格以上）。补出来的兵归电脑的 AI，先守家，你打过去它会还手，不会自己反推过来。
- **什么时候**：默认是 **提醒**。打赢一波（60 秒里杀掉它 1500 以上的兵、自己亏的不到杀掉的 60%、它看得到的兵剩不到你的 30%、你的兵至少 2000）以后，语音问“打赢了！要给电脑补兵再打一波吗？敲 !reinforce”，你敲了才补；最多 90 秒问一次。**自动**（auto）是打赢就补，**关**（off）是不问不补（`!reinforce` 照样能用）。那一刻敲 `!reinforce` 也补不出东西时，既不问也不补。命令只有英文的，和别的命令一样（中文在游戏里不好敲）。在开局窗口的 **辅助** 页、教练那一组里选，或者改 [`config/default.yaml`](../config/default.yaml) 的 `reinforce:`。热键默认没有，想要就在 `hotkeys.reinforce` 设一个（例如 `f13`）。
- **限制**：没有（Steven，2026-12-15：“没必要加任何限制”）：补几次、补多少、隔多久都随你；“自动”补完一次后等 90 秒再看。只在你自己玩的局里能用（`copilot play`、开局窗口；一对一和组队局都行），autotest、场景、simtest、suite 都不补。电脑一旦退出就补不了了，所以要趁它还有基地的时候补。
- **记录**：补的时候语音说补了多少、在哪，队伍聊天里列出补了哪些兵；屏幕左边显示几秒 `AI-reinforce: 1425 (70%) at main`（组队局说补给了几个电脑：`AI-reinforce: 1650 (100%) to 2 AIs`）。赛后摘要多一行 `reinforce:`（几点补的、补了什么、值多少；组队局还有每个玩家补了什么），`events.jsonl` 里每个补到的电脑一个 `reinforce` 事件，带它的玩家号。每次 `!reinforce`、热键、自动补兵，不管补没补，都有一个 `reinforce_request` 事件：原因、说的话、双方的兵、目标、哪些电脑算在、哪些算出局；电脑被算出局或回来，有一个 `reinforce_enemy` 事件（偏差 369）。
- **没补的时候**语音会说为什么：“刚补过”（你设了间隔）、“这局已经补了几次了”（你设了上限）、“电脑的兵已经够多了”（看得到的电脑兵已经够这次要补的数）、“没看到电脑的建筑，不知道补给谁”（一个电脑建筑都没看到过，没有可以补的对象）。

### 重新开始一局

在聊天里打 `!restart`，这一局在同一个星际2里从头再来（Steven，2026-12-16）。语音说“重新开始”；离开的这一局照样有自己的记录文件夹，录像和摘要都在（结果是 `Restarted`），新的一局有新的文件夹和一个新的副驾，设置不变（种族、build、辅助、队友）。在 Simple64 上大约 5 到 8 秒，打三个电脑大约 12 到 14 秒，新一局的时钟就开始走了。想打几次都行。

- 只在你自己玩的局里能用（`copilot play`、开局窗口）。场景、simtest、autotest、suite 都不理它（`!help` 里写着）；sandbox 和 drill 会说“这局不能重开”。
- 重开走星际2的 API（`RequestRestartGame`）；它失败时，副驾离开这局，在同一个星际2里新开一局，时间差不多。
- **不要用星际2菜单里的“重新开始”**：它会切断副驾的连接，副驾跟不上新的一局。副驾这时只打一行 `SC2's menu Restart can't be followed; type !restart in the game chat next time` 就结束，语音也这么说，星际2关掉，记录文件夹里已经记下的都留着，开局窗口也这么说。要重开就用 `!restart`。

## 每局的记录

每局的证据写在 `runs\<时间>\`（`runs\` 不进 git）：

- `summary.json`：赛后摘要（每个行为接管了几次、被你抢回的比例（整组命令抢回的也算）、卡人口的时间、build 走到哪一步、你玩的种族），结束时也打印在终端里。卡人口只算真有东西在等人口的时候：闲着的生产建筑或幼虫，或者农民不够时闲着的基地；人口到顶但兵还在造，不算。不管等不等、到顶的时间是 `supply_capped_s`（2026-12-07 以前的对局把它算作卡人口）。
- `replay.SC2Replay`：录像，可以用 StarCraft II 打开（游戏版本要和录的时候相同）。出错或按 Ctrl+C 中断时没有。
- `events.jsonl`：逐条事件（接管、交还、你抢回兵的命令（整组的命令是 `group_order_taken`）、语音、指令回声，每 5 秒一次的经济和接管情况 `state`，`!bug` 的标记 `mark`）。
- `copilot.log`：这局终端里显示过的每一行（副驾的、burnysc2 的），加上每一个出错的 traceback，每行前面是时间和游戏时间（`20:28:31.002  3:14 out | ...`），UTF-8。报问题时把这个文件和 `summary.json` 一起附上（见[问题报告模板](../.github/ISSUE_TEMPLATE/bug_report.md)）。赛后摘要最后一行是它的路径。
- `config.snapshot.yaml`：这局用的配置。

**旧回放会删掉**：每局开局、星际2打开以前删（Steven，2026-12-17；`config/default.yaml` 的 `runs`）。你自己打的局（`copilot play`、开局窗口、sandbox、drill）最新的 5 局（算上正要开的这局）留着 `replay.SC2Replay` 和组队局的地图副本（`<图>_<阵容>.SC2Map`，回放要它才打得开），更早的删掉这两种文件。测试的回放和地图副本过 24 小时删。这一条别的都不删：文件夹、`summary.json`、`events.jsonl`、`copilot.log` 都留着。**旧的测试目录整个删掉**（Steven，2026-12-17：“Yes, 7 days”）：`runs\` 或 `runs\spikes\` 下名字里带时间的测试目录（`scenario-storm-20261201-100000`、`spikes\s9-20261201-100000`），这个时间超过 7 天就连同里面的东西一起删（`runs.test_run_days`；0 就不删，否则最少 2）。你自己打的局从不整个删，名字里没有时间的目录（`autotest\`、`map-survey\`）也不删。不管多旧都留着的：文档引用的运行（`docs\`、顶层的 `*.md` 和 `config\`：完整的时间、单独的时间如 `-093227`、一个范围、带 `*` 的名字），套件最新的 40 次运行（它读这些的墙钟时间来分组），还有正要开的这局。每局开局最多花半秒，先删最旧的，剩下的留给下一局；`uv run copilot runs prune` 一次全删。删了的话终端打一行 `[copilot] removed N old replays and M map copies (X MB), and K test runs older than 7 days (Y MB)`。`uv run copilot runs prune --dry-run` 看现在会删哪些，以及每种原因留下了多少个旧目录，`uv run copilot runs prune` 现在就删；在 `--config` 文件里写 `runs: {prune: false}` 就全留着。

### `!bug` 标记以后怎么找

赛后摘要（窗口里和终端里）最后是 `marks (!bug): 2, at these game times in the replay:`，下面每行是编号、游戏时间和你写的备注。打开这局的 `replay.SC2Replay`，拖到那个时间看。`copilot.log` 里搜 `[mark #1]`，下面几行是那一刻的钱、人口、每个基地的农民、副驾接管着哪些单位和原因、为什么存钱、build 走到哪一步、教练刚说过什么、副驾最近发的 20 条指令。

### 所有局的汇总

每局结束时在 `runs\index.jsonl` 加一行（日期、命令、种族和对手、地图、build、改过的辅助技能、结果、时长、出错、被拒的指令、卡人口的时间、标记）。`uv run copilot runs` 列出最近 20 局，下面是合计：每个行为被你抢回的比例（超过 30% 标出来）、反复出现的错误、游戏拒绝的指令、卡人口的总时间、最近的标记。`--last 50` 看更多（0 是全部），`--kind play` 只看你自己打的局（不算 autotest 和场景）。给电脑补过兵的局，结果写成 `Victory+R`，合计里单算成 `Victory (reinforced)`，不和没补兵的胜局混在一起。

开局前就出错（例如 preflight 时）没有这局的文件夹时，写在 `runs\crash-<时间>.log`。开局窗口自己的错误追加在 `runs\start-gui-error.log`。

## 同一时间只开一局

同一台机器同一时间只能开一局有人玩的游戏：另一局还在跑时，开局窗口显示另一局正在跑，命令行以退出码 4 结束，都不会启动游戏。锁文件是 `C:\Users\<你>\.sc2-copilot-game.lock`。

## 退出码

| 退出码 | 意思 |
| --- | --- |
| `0` | 正常 |
| `1` | 对局出错或检查没过；`images download`：没有同意，或者下载失败 |
| `2` | 配置或参数有错（没有启动游戏） |
| `3` | 环境缺东西（preflight NOT READY，没有启动游戏） |
| `4` | 另一局正在跑 |
| `5` | 场景跑完了但没有判定（`banelings` 不加 `--compare`：没有对照组） |
