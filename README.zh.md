# SC2 Copilot

[English](README.md) | **中文**

> **声明**：本项目和暴雪娱乐（Blizzard Entertainment）没有关系，没有得到暴雪的认可或支持。StarCraft 是暴雪娱乐的商标。副驾只在本地、对电脑的离线局里运行，所有状态和指令都走暴雪官方的 bot API：不读游戏内存，不模拟键盘鼠标，连不上 Battle.net，不能用在天梯或任何联网对局里。
>
> **Disclaimer**: this project is not affiliated with or endorsed by Blizzard Entertainment. StarCraft is a trademark of Blizzard Entertainment, Inc. The copilot runs only in local, offline games against the built-in AI, through Blizzard's official bot API: it does not read game memory, does not simulate keyboard or mouse input, cannot connect to Battle.net, and cannot be used on the ladder or in any online game.

本地运行的星际争霸 II 副驾驶。你和 bot 同时控制同一方：

- **微操**：bot 只在需要时短暂接管单个兵（躲技能、躲毒爆、闪烁、残血后撤），你一下命令就交还。
- **运营**：自动补农民、补人口、修理、星空加速、注卵，在基地之间分农民。
- **教练**：用普通话（或英文）语音提醒运营，跟着一套 build order 报下一步。

只在 python-sc2（burnysc2）启动的本地对电脑局里运行，所有状态和指令都走 Blizzard 官方 bot API；不读内存、不模拟键鼠、不连 Battle.net。人族、神族、虫族都能玩。完整设计见 [`docs/design.md`](docs/design.md)，进度和与设计的偏差见 [`docs/progress.md`](docs/progress.md)。

项目在 Windows 10 上运行（2018 款 Intel MacBook Pro，Boot Camp）。Mac 版的 StarCraft II 5.0.17 开不了 bot API，在 Apple Silicon Mac 上跑不起来，见 [`docs/progress.md`](docs/progress.md) 的闸门 G0。

## 截图和动图

![微操：副驾把机枪兵拉出灵能风暴，再对着毒爆虫散开](docs/media/micro.gif)

微操（实时）：高阶圣堂武士对原地不动的机枪兵放灵能风暴，副驾把每个兵拉出来（`AI-dodge`），随后毒爆虫冲过来，副驾把机枪兵散开（`AI-split`）；这是测试摆出来的场景（`copilot scenario storm`、`copilot scenario banelings`），敌方单位由测试生成。

![人族开局时的教练：下一步显示在屏幕上，也发到聊天框](docs/media/coach.gif)

人族开局时的教练（两倍速，这段的语言是英文）：左上角是 build 的下一步和快捷键、该造什么、作战计划和侦查，说出来的每句话也发到聊天框（“Money's ready: Factory”“Barracks idle: make Marine”），模拟玩家照 build 造建筑，副驾补农民和人口。

![中文的开局窗口](docs/media/start-window-zh.png)

开局窗口（第 2 节）：选你的种族、电脑的种族、难度和打法、教练的 build 和地图，下面是等价的命令和“开始游戏”；每项辅助在“辅助”页开关。

![副驾接管的机枪兵，每个带圆圈和 AI-dodge 标签](docs/media/dodge-storm.png)

副驾接管的兵都带一个圆圈和标签，这里是灵能风暴下的 `AI-dodge`。

![中文教练：屏幕左上角和聊天框](docs/media/coach-zh.png)

中文教练：左上角是下一步、作战计划和侦查（游戏画面上只能画英文），说的话以中文发到聊天框；这张取自不按实时跑的测试局，所以聊天框里积了好几行。

## 1. 准备（只做一次）

完整的装机步骤（Boot Camp、Battle.net、uv、Claude Code）在 [`docs/manual-test.md`](docs/manual-test.md) 的“Windows 环境准备”。简要：

1. 用 Battle.net 安装 StarCraft II（免费版就行），装在默认位置 `C:\Program Files (x86)\StarCraft II`。从 Battle.net 启动一次，进到主菜单再退出。装在别处时，设环境变量 `SC2PATH` 指向那个目录。
2. 放地图：下载 Blizzard 的 [Melee 地图包](https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip)，解压密码 `iagreetotheeula`（输入这个密码即表示同意 Blizzard 的 [AI and Machine Learning License](https://blzdistsc2-a.akamaihd.net/AI_AND_MACHINE_LEARNING_LICENSE.html)）。放好后要能看到 `C:\Program Files (x86)\StarCraft II\Maps\Melee\Simple64.SC2Map`。更多地图见第 6 节。
3. 安装 [uv](https://docs.astral.sh/uv/)：`powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`。Python 3.12 由 uv 自动准备。在 Claude 桌面版里运行时，先设用户环境变量 `UV_PYTHON_INSTALL_DIR=C:\Users\<你>\.local\share\uv\python`（桌面版会重定向写进 `AppData` 的文件，原因见 [`CLAUDE.md`](CLAUDE.md)）。
4. 取代码、装依赖：

   ```powershell
   git clone https://github.com/kouxing2000/sc2_assist.git
   cd sc2_assist
   uv sync
   ```

   `pyproject.toml` 里设置了 `exclude-newer = "7 days"`：uv 只选用发布超过 7 天的版本。
5. 检查环境：`uv run copilot preflight`，最后一行应是 `result: READY`。不是的话，按它打印的 `fix:` 处理。倒数第二行 `ids:` 是 burnysc2 的 id 和游戏自己的 `stableid.json` 比的结果：`[warn]` 是有 id 变了但副驾没用到，`[FAIL]` 是副驾用到的变了（这时不开局），`[skip]` 是还没有这个文件（游戏启动一次就有）。
6. 中文语音：设置 → 时间和语言 → 语言 → 添加“中文（简体）”，勾选“文本到语音转换”（见 [`docs/manual-test.md`](docs/manual-test.md) 的 Windows 准备第 9 步）。教练用找到的第一个中文语音说话（例如 Microsoft Huihui）。

## 2. 开一局：桌面上的 “SC2 Copilot”

**第一次**：在仓库目录的 PowerShell 里运行一次下面这条，桌面上会多一个 “SC2 Copilot” 快捷方式（图标是星际争霸 II 的）：

```powershell
uv run copilot gui --shortcut
```

以后**双击它**就打开一个窗口，不会出现黑色的命令行窗口。快捷方式可以拖到任务栏或开始菜单固定。它运行的是 `uvw.exe run --directory <仓库> pythonw -m copilot.main gui`（uv 自带的无窗口版本）；仓库换了位置就再运行一次上面那条。

窗口里每一项都有默认值（上一局的选择，第一次是配置里的）：

1. **你的种族**、**电脑**：点一张种族卡片，terran / protoss / zerg / random（random：游戏开始时由 SC2 随机给）
2. **难度**（旁边一排色块，越往右越难，紫色是作弊的三档）：VeryEasy、Easy、Medium、MediumHard、Hard、Harder、VeryHard，以及作弊的 CheatVision（全图视野）、CheatMoney（额外收入）、CheatInsane（两样都有，还更快）
3. **电脑的打法**（Computer's style）：RandomBuild（电脑自己挑）、Rush（早期压制）、Timing（时间点进攻）、Power（大部队强攻）、Macro（先发展经济）、Air（空军）
4. **地图**：`Maps` 里实际装了的地图，Simple64、Simple96、Simple128 在最前，Flat 和 Empty 这几张测试图在最后，后面标着 `(test)`；右边显示这张图自己的小地图（从 `.SC2Map` 文件里读出来的）、它在哪个文件夹、有几个出生点。测试图的小地图是一片纯色（编辑器存的时候没有地形），窗口在上面用绿点标出出生点，下面写 `test map: no terrain in its minimap`；Empty128 一个出生点都没有，框里写 `no start locations`
5. **教练的 build**（Coach build）：先是这个对阵的默认 build，然后是你这个种族的其他 build（每个后面跟一句说明，和 `uv run copilot builds` 列的一样），最后是 none（不跟 build，教练照样提醒补人口、空闲农民等）。换种族时列表跟着换；选 random 种族时只能选默认或 none，因为开局前还不知道是哪个种族。
6. **辅助技能的开关**：在第二个标签页 **Assists** 里。左边是微操（躲技能、拉散、后撤、闪烁、参战，各自 on / off）和教练、自动编队（on / off），再下面是自动编队用的三个队号（新兵进的队，默认 2；你手编、副驾不动的队，默认 1，也可以选 none 不要；造兵建筑进的队，默认 4，“造兵建筑编队”开着才用）：0–8 里选，三个队互不相同，下拉里只列空着的，9 归副驾（它临时存你的选中），不能选；右边是运营（空闲农民、补人口、补农民、采气，各自 off / remind / auto：关 / 只提醒 / 自动做），下面是你选的种族自己的（人族自动修理；神族星空加速；虫族注卵、补女王、铺军毯）。选 random 时三个种族的都显示，SC2 给你哪个种族就用哪个的。每一行后面是游戏里切换它的聊天命令（例如 `!gas`）。改过的那一项名字变成蓝色，标签页标题写着改了几项（`Assists (2 changed)`）；**Reset to defaults** 全部回到配置里的默认值。列表是从代码和配置读出来的，以后新加的辅助技能会自己出现在这里。
7. **模式**（右上角 MODE）：1v1、2v2、3v3、4v4。只有 `Maps\Teams\` 里有这个模式的队伍图（例如 `uv run copilot maps make-team Flat64 2v2` 生成的 `Flat64_2v2`，出生点够用）才能选，别的灰着，写着 `no team map yet`。选 2v2 时：电脑那一栏变成 OPPONENT 1（教练的 build 按它的种族选），下面多两行：你的盟友（Your ally）和 Opponent 2，各自选种族、难度、打法，都可以 random；地图列表只剩 2v2 的队伍图，旁边写着出生点是随机的、盟友可能在对角。1v1 和以前一样，1v1 的列表里也不会出现队伍图（在队伍图上 2 号玩家是盟友）。都记在 `runs\start-last.json`；以前存的文件没有模式，就是 1v1。
8. **语言**（标签页右边，语言 中文 | English）：窗口的字、build 的名字和说明、教练的语音和聊天、`!help`、`!status` 都换成这个语言，默认中文。点一下窗口马上换，并记在 `runs\start-last.json`；命令行是 `--lang zh|en`（`play`、`gui`、`autotest`、`simtest`、`scenario` 都认）。英文用 Windows 自带的英文语音（Microsoft David）；没装英文语音时这局照样说中文，并提示一句。游戏画面上的字两种语言都是英文（中文画不出来，S4）。

窗口不会比屏幕（去掉任务栏）高：放不下的页在页里滚动（鼠标滚轮也行），“Same as” 和 **Start game** 一直看得到。

下面的 “Same as” 是等价的 `copilot play` 命令（改过的辅助技能是 `--assist auto_gas=off` 这样的参数），“Copy” 复制下来可以在 PowerShell 里用。按 **Start game**：

- StarCraft II 自己开一个窗口；副驾的语音、鼠标侧键都照常工作。
- 窗口不会卡住，下面一块显示这局的输出（例如 `[copilot] random race: SC2 gave you zerg`）。
- 打完（或在 SC2 里按 F10 退出这局）后，窗口显示结果，例如 `Victory as zerg (random), game time 12:34`，下面是赛后摘要；“Open summary” 用记事本打开 `summary.json`，“Open run folder” 打开这局的文件夹（录像也在里面），“Open log” 打开这局的全部输出（`runs\start-gui.log`）。
- 游戏进行中关掉这个窗口，游戏照样打下去。
- 开关从开局就按你选的来；游戏里照样可以用聊天命令改（例如 `!gas auto`）。只有一个例外：自动编队（auto_group）开局关掉的话，这局里 `!group on` 打不开它（它要的界面开局时没有建）。“造兵建筑编队”（auto_group_buildings，默认关：造好的兵营、传送门、孵化场这些自动进 4 队，9 队归副驾用）也只能开局前设，没有聊天命令。三个队号也只能开局前选；游戏里 `!status` 会说现在用的是哪几队（例如“自动编队开（3队，不动1队）”）。

选择记在 `runs\start-last.json`（辅助技能的开关也在里面，各个种族的都记着），下次打开窗口就是上一局的选择。

**换成官方图片**：把 PNG 放进仓库里的 [`images\`](images/README.md) 文件夹，重新打开窗口就用上了。`terran.png`、`protoss.png`、`zerg.png`、`random.png` 换掉种族卡片上画的图案；`maps\<地图名>.png`（例如 `maps\Simple64.png`）换掉那张图的小地图预览。多大都行，透明背景会保留；只认 PNG。git 不管这个文件夹里的图片，官方图片只留在你的电脑上。窗口和任务栏的图标、标题栏左边的图标是星际争霸 II 自己的，直接从装好的 `StarCraft II.exe` 里读。

**喜欢命令行的**：窗口里“等于命令”那一行（Copy 复制）就是同一局的 `uv run copilot play ...`，可以在 PowerShell 里直接运行；参数见下一节。

同一台机器同一时间只能开一局：另一局还在跑时，窗口显示 “Another game is running”，命令行以退出码 4 结束，都不会启动游戏（锁文件 `C:\Users\<你>\.sc2-copilot-game.lock`）。

## 3. `copilot play`：用命令行开局

开局窗口最后执行的就是它（窗口里的“等于命令”）。不写的参数取 [`config/default.yaml`](config/default.yaml) 里的值。

| 参数 | 可选值 | 默认 |
| --- | --- | --- |
| `--race` | `terran` `protoss` `zerg` `random` | `terran` |
| `--vs` | `terran` `protoss` `zerg` `random`，或 `种族:难度:打法`（例如 `zerg:Hard:Rush`）；2v2 时每个对手一个，用逗号分开 | `zerg` |
| `--mode` | `1v1` `2v2`（`3v3` `4v4` 还没有地图，会被拒绝） | `1v1` |
| `--ally` | 2v2 时你这边的电脑，`种族:难度:打法` | 随机种族，难度同第一个对手 |
| `--difficulty` | `VeryEasy` `Easy` `Medium` `MediumHard` `Hard` `Harder` `VeryHard` `CheatVision` `CheatMoney` `CheatInsane` | `Medium` |
| `--ai-build` | `RandomBuild` `Rush` `Timing` `Power` `Macro` `Air` | `RandomBuild` |
| `--map` | `Maps` 里任意一张地图的文件名（不带 `.SC2Map`） | `Simple64` |
| `--build` | `uv run copilot builds` 列出的 key、一个 build 文件，或 `none` | 这个对阵的默认 build |
| `--assist` | `名字=值`，可以写多次，也可以用逗号连起来：运营的 `off` `remind` `auto`，其他的 `on` `off`；名字用 id（`auto_gas`）或聊天命令的词（`gas`）；自动编队的队号：`army_group=3`、`exclude_group=1`（或 `none`）、`buildings_group=4`，0–8，三个互不相同（9 归副驾） | 配置里的值 |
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
uv run copilot runs                                                  # 最近 20 局和它们的合计（第 5 节）
```

`--race random` 时 SC2 在开局那一刻给出种族，副驾这时才装上那个种族的设置和 build，终端会打印 `[copilot] random race: SC2 gave you zerg; build: pool`。

**2v2**（Steven 2026-11-25："start 2 v2 is fine"）：你和一个电脑盟友，对两个电脑。

```powershell
uv run copilot play --mode 2v2 --ally protoss --vs zerg:Hard,terran   # 地图默认 Flat64_2v2
uv run copilot simtest --race zerg --mode 2v2 --ally terran --vs protoss,terran --strict
uv run copilot autotest --fast --mode 2v2 --ally protoss:Medium --vs zerg,terran --difficulty Easy
```

- **地图**：要用队伍地图，`Maps\Teams\*_2v2`，由 `uv run copilot maps make-team Flat64 2v2` 生成。它的脚本把 1、2 号设成盟友（共享视野），3、4 号设成盟友。
  - 2v2 用普通地图（例如 Simple64）会被拒绝：SC2 会把它当混战打。
  - 1v1 用队伍地图也会被拒绝：它会把对手设成你的盟友。
  - 不写 `--map` 时用 `game.team_maps` 里的图。
- **起点**：随机，你和盟友可能离得很远。
- **结果**：按队伍算，你们两个一起赢或一起输。赛后摘要和 `runs\index.jsonl` 里有 `mode`、`allies`、`opponents`，还有每个玩家的结果。
- **副驾怎么对待盟友**：不碰盟友的单位，不把它们当威胁，也不把它们当目标。盟友的视野你也有。
- **教练**：两个对手种族不同时，build 和对阵按第一个对手选，终端会写 `vs 2 races, the matchup of the first`。

## 4. 游戏里

- **鼠标侧键**：前侧键（mouse5）开关整个副驾，后侧键（mouse4）静音。热键在 [`config/default.yaml`](config/default.yaml) 的 `hotkeys:` 里改，可以换成键盘键（f1–f24、a–z、0–9）。`uv run copilot keytest` 显示每个键被认成什么名字。
- **聊天命令**：在游戏聊天框里输入（只认以 `!` 开头的消息，见 [`copilot/control/chat.py`](copilot/control/chat.py)）：

  | 命令 | 作用 |
  | --- | --- |
  | `!on` / `!off` | 打开 / 关掉整个副驾（总开关） |
  | `!dodge on\|off` | 躲技能（effect_dodge） |
  | `!split on\|off` | 躲毒爆时拉散（baneling_split） |
  | `!retreat on\|off` | 残血后撤（low_hp_retreat） |
  | `!blink on\|off` | 追猎闪回（blink_back，神族） |
  | `!join on\|off` | 附近闲着的部队加入战斗（auto_join） |
  | `!kite on\|off` | 放风筝：射程更远、不比对方慢的远程兵打一下退一下，对方退了就追（kite，标签 `AI-kite`）；没有视野的敌人（例如在高地上往下打的）不打 |
  | `!unseen on\|off` | 躲看不见的火力：兵被看不见的敌人打（多半是没有视野的高地上），拉出它的射程，旁边会挨打的一起；你在它挨打以后下过命令的不管（unseen_fire，标签 `AI-unseen`），教练说一句“高地上有看不见的敌人，拉开或拿视野” |
  | `!march on\|off` | 保持阵型：A 过去（远、6 个以上、混合部队）时，快的兵最多领先慢的核心 3 格，辅助单位跟在后面 2 格；碰到敌人就全部放开，最后还原成你自己的 A（march，标签 `AI-march`） |
  | `!safety on\|off` | 辅助单位躲火力：医疗运输机、棱镜、观察者等没事做时挨打或进了射程，就退到部队后面，再跟着部队；在治疗、折跃、反隐的不躲，除非血低或打它的人多；装着兵的（空投）不管（support_safety，标签 `AI-safe`） |
  | `!voice on\|off` | 语音（静音） |
  | `!coach on\|off` | 教练的提醒；语音本身不关 |
  | `!group on\|off` | 新造的部队自动编进 2 队；1 队是你自己编的，里面的兵会从 2 队拿掉（auto_group；队号在开局窗口的 Assists 里改，`--assist army_group=3`） |
  | `!build list` / `!build KEY` / `!build off` | 列出 build、换 build、不跟 build |
  | `!army list` / `!army NAME` | 列出 / 切换当前 build 的兵种配比 |
  | `!work off\|remind\|auto` | 空闲农民去采矿（idle_worker）：关 / 只提醒 / 自动做 |
  | `!repair off\|remind\|auto` | 自动修理（auto_repair，人族） |
  | `!supply off\|remind\|auto` | 补人口（auto_supply） |
  | `!scv off\|remind\|auto` | 补农民（auto_worker） |
  | `!gas off\|remind\|auto` | 气矿造好就派 3 个农民去采（auto_gas，三个种族都有） |
  | `!cancel off\|remind\|auto` | 快被打爆、又来不及造好的：在造的建筑和虫族的茧，取消掉（auto_cancel，三个种族都有）。建筑返还 75%、虫族工蜂回来；茧里的单位回来。研究、在造的兵、巢穴/轨道这类升级，建筑被打掉游戏自己会退钱，所以不取消。remind：说“快取消！” |
  | `!deploy off\|remind\|auto` | 自动收放：坦克、寡妇雷、解放者这类停下来就架起来，要走时先收（auto_deploy，三个种族都有；人族也可以打 `!siege`、`!tank`） |
  | `!plan on\|off` | 作战计划：build 里写的防守 / 骚扰 / 进攻什么时候开始、部队怎么分（教练的 plan，屏幕 `PLAN:` 一行和地图上的目标一起关） |
  | `!scout on\|off` | 侦查提醒：什么时候派谁去看、很久没看对面了、看到了什么（教练的 scout，屏幕 `SCOUT:` 一行） |
  | `!afford on\|off` | 钱够了提醒：一步说的时候钱不够，钱够了再说一次“钱够了：兵营”（教练的 build_afford） |
  | `!more on\|off` | 再造生产建筑：兵营都在忙、钱也攒着，说“再造一个兵营”（人族、神族；虫族是幼虫不够的提醒） |
  | `!gasmore on\|off` | 再造气矿：气不够、气矿都满了，说“再造一个气矿” |
  | `!skip on\|off` | 跳过落后的步骤：build 的一步落后很久、你已经往后做了，说一次“先跳过星门”，接着提醒下一步；关掉后 build 一直等这一步（屏幕 `BEHIND`） |
  | `!upgrade on\|off` | 升级提醒：升级建筑空着，说“锻炉空着：升地面攻击二级”、“暮光议会空着：升闪烁”，缺建筑时说先造什么 |
  | `!status` | 语音说出关着的和只提醒的开关，最后说“其余都开着”；每个开关的状态发到队伍聊天里 |
  | `!help` | 所有命令和它们管什么，发到队伍聊天里（语音说“命令列表发在聊天里了”） |
  | `!bug 备注` / `!mark 备注` | 标记这一刻：看到副驾做错了什么就打，备注随便写（中文也行，也可以不写）。屏幕左上显示 `Marked 3:12 (#1)`，语音说“记下了”；这一刻的状态记进日志，赛后摘要列出每个标记的游戏时间，去录像里找（第 5 节） |

  种族自己的词：人族 `!mule`（矿骡）、`!scan`（扫描隐形的和高地上看不见的）、`!stim`（兴奋剂）；神族 `!chrono`（星空加速）、`!probe`、`!pylon`、`!shield`（守护者护盾）、`!feedback`（反馈）、`!beam`（先知光束没目标就关）、`!shade`（使徒影子那边打不过就取消）、`!prismatic`（虚空辉光舰打重甲目标时开棱光校准，也可以打 `!align`、`!voidray`）；虫族 `!inject`（注卵）、`!drone`、`!overlord`、`!queens`（补女王：每个孵化场一只注卵的，加两只铺军毯的）、`!creep`（铺军毯的女王放肿瘤，肿瘤再扩）、`!transfuse`（输血）、`!bile`（腐蚀胆汁），用法同 `!work`，例如 `!chrono off`。
- **画面**：被副驾接管的单位有彩色圆圈和标签（例如 `AI-dodge`、`AI-split`）；屏幕左上角一行显示副驾状态，下面是 build 的下一步。build 的下一步也会用中文发到队伍聊天里。
- **build 的提醒**：每一步快到时说一次“下一步：……”；错过了，15 秒后再说一次“落后了：……”，之后只在屏幕上显示 `BEHIND`。同一时间要造几个同样的东西，说“下一步：两个传送门”（屏幕 `Gateway x2`）。这一步要的建筑还没有（例如闪烁要暮光议会），说“先造暮光议会，闪烁要用”（屏幕 `NEED Twilight Council`），同一步最多两次。在建筑里升级或造的（闪烁在暮光议会、兴奋剂在科技挂件、追猎者在传送门），那个建筑还在造时说“暮光议会造好后升闪烁”（屏幕 `AFTER Twilight Council`），不算落后；造好时说一次“暮光议会好了，升闪烁”。屏幕和聊天里的快捷键带上建筑：`[Twilight Council: B]`；农民造的建筑还是 `[V C]`。
- **采气的农民**：副驾看最近 30 秒气用得怎么样：总有东西在等气（build 到了的那一步，或兵种配比里要气的兵，矿够、气不够），就多派一个去采气（每个气矿最多 3 个；你拉走的在 5 秒后补回去）；气一直堆在 200 以上没花、矿又不够，就拉一个去采矿（build 马上要很多气时不拉）。每 15 秒最多调一次。气够的时候你拉走的就让它空着。没有 build 也没有要气的兵种配比时，还是每个 3 个。`!gas remind` 时说“气不够了，派农民去采气” / “气太多了，可以拉几个去采矿”，屏幕上有数字。
- **农民调度**：一个基地的矿只剩开始时的 40% 时，说一次“主矿快挖完了，该开分矿了”（之后的基地说“分矿”），屏幕 Make 行 `Expand: main 4300 minerals left [B C]`；你已经在造新基地时不说。新基地快造好时（最多提前 `macro.idle_worker.pre_transfer_s` 30 秒），别的基地多出来的农民（比它用得上的多的）提前走过去，造好就采。矿快挖完的基地每 250 矿只算一个农民（`minerals_per_worker`），所以副驾不再为它补农民，多的派到有空位的基地。赛后摘要有每个基地剩多少矿、副驾挪了几个农民。
- **存着的钱**：副驾为补给建筑存钱或付钱时，屏幕上是黄色的 `Save 100: Pylon`（只在拿着钱的时候；最多提前 `macro.auto_supply.max_hold_s` 4 秒开始存）。你花掉了它存着的钱、又快卡人口了，说“钱被用了，先补水晶塔”（人族“补给站”；虫族的领主还没接上），每次最多两次，auto 时也说。赛后摘要有 `money held for PYLON: ...`。

## 5. 每局的记录

每局的证据写在 `runs\<时间>\`（`runs\` 不进 git）：

- `summary.json`：赛后摘要（每个行为接管了几次、被你抢回的比例、卡人口的时间、build 走到哪一步、你玩的种族），结束时也打印在终端里。
- `replay.SC2Replay`：录像，可以用 StarCraft II 打开（游戏版本要和录的时候相同）。出错或按 Ctrl+C 中断时没有。
- `events.jsonl`：逐条事件（接管、交还、语音、指令回声，每 5 秒一次的经济和接管情况 `state`，`!bug` 的标记 `mark`）。
- `copilot.log`：这局终端里显示过的每一行（副驾的、burnysc2 的），加上每一个出错的 traceback，每行前面是时间和游戏时间（`20:28:31.002  3:14 out | ...`），UTF-8。报问题时把这个文件和 `summary.json` 一起附上（见 [问题报告模板](.github/ISSUE_TEMPLATE/bug_report.md)）。赛后摘要最后一行是它的路径。
- `config.snapshot.yaml`：这局用的配置。

**`!bug` 标记以后怎么找**：赛后摘要（窗口里和终端里）最后是 `marks (!bug): 2, at these game times in the replay:`，下面每行是编号、游戏时间和你写的备注。打开这局的 `replay.SC2Replay`，拖到那个时间看。`copilot.log` 里搜 `[mark #1]`，下面几行是那一刻的钱、人口、每个基地的农民、副驾接管着哪些单位和原因、为什么存钱、build 走到哪一步、教练刚说过什么、副驾最近发的 20 条指令。

**所有局的汇总**：每局结束时在 `runs\index.jsonl` 加一行（日期、命令、种族和对手、地图、build、改过的辅助技能、结果、时长、出错、被拒的指令、卡人口的时间、标记）。`uv run copilot runs` 列出最近 20 局，下面是合计：每个行为被你抢回的比例（超过 30% 标出来）、反复出现的错误、游戏拒绝的指令、卡人口的总时间、最近的标记。`--last 50` 看更多（0 是全部），`--kind play` 只看你自己打的局（不算 autotest 和场景）。

开局前就出错（例如 preflight 时）没有这局的文件夹时，写在 `runs\crash-<时间>.log`。开局窗口自己的错误追加在 `runs\start-gui-error.log`。

`runs\start-last.json` 是开局窗口记住的上一局设置，删掉就回到默认。

## 6. 加地图

burnysc2 只在两层里找地图：`Maps\<名字>.SC2Map` 和 `Maps\<文件夹>\<名字>.SC2Map`。放得更深的找不到，开局窗口的地图列表里也没有。现在装的是 Melee 测试图：Simple64/96/128、Flat32/48/64/96/128、Empty128。

1. 把 `.SC2Map` 文件放进 `C:\Program Files (x86)\StarCraft II\Maps\` 下的一个文件夹（这个目录对 `Users` 组可写，不用管理员）。
2. 重新打开开局窗口，新地图就在列表里；命令行用 `--map 文件名`（不带 `.SC2Map`）。

Blizzard 的天梯地图包（Ladder 2017–2019，每个 8–34 MB）的下载和解压步骤见 [`docs/manual-test.md`](docs/manual-test.md) 的“天梯地图包”。副驾是按 1v1 写的，地图选两人图。

**2v2 的队伍图（程序生成）**：`uv run copilot maps make-team Flat64 2v2` 复制 Flat64，在它的地图脚本里把 1、2 号玩家设成盟友、3、4 号设成盟友、两队互为敌人，写到 `Maps\Teams\Flat64_2v2.SC2Map`（原图不动）。出生点是随机的。副驾可以在上面打 2v2（`--mode 2v2`，见第 3 节）；开局窗口里选 2v2 就是它。spike S8 也用它（`uv run python -m spikes.s8_teams --map Flat64_2v2`）。3v3、4v4 要 6 个、8 个出生点的图，Melee 包里没有。

## 7. 测试和开发

怎么装、检查、提交改动见 [`CONTRIBUTING.md`](CONTRIBUTING.md)（英文）。

无人值守的整局测试和场景测试（结果在 `runs\autotest\...`、`runs\scenario-...`）。单个测试最多 4 分钟（Steven 的规定，11-23 是 3 分钟，11-27 放宽到 4 分钟；`limits.max_wall_s`，240 秒）：一局 autotest 或一条 `copilot scenario` 命令超过了就离开游戏、算失败；realtime 的 autotest 每局自动缩到 3.3 分钟。有人玩的局不限。

```powershell
uv run copilot autotest --race terran --vs zerg,terran,protoss --fast   # 副驾自己打，检查每局摘要
uv run copilot autotest --race random --vs zerg --ai-build Rush --fast   # 随机种族、电脑 Rush
uv run copilot scenario banelings --compare     # 10 个陆战队对 4 个毒爆，拉散开 / 关各 5 次（闸门 G1）
uv run copilot scenario banelings --drill       # realtime 练习：在你的基地外练抢回（需人工）
uv run copilot scenario storm --trials 5        # 敌方闪电风暴，effect_dodge 躲开（陆战队按住不动，看活下来几个）
uv run copilot scenario                         # 列出场景：回归（在哪个 suite）、测量用的、你自己玩的
uv run copilot scenario macro                   # 空闲农民、自动补给站、自动修理
uv run copilot scenario sandbox                 # realtime，一开局就有一支部队给你打
uv run copilot spike                            # spike S1–S8（需人工的步骤见 docs/manual-test.md；S8：团队对局，见 docs/spike-results.md）
uv run copilot simtest --race protoss --build blink --vs zerg --difficulty Easy   # 模拟玩家（下面）
uv run copilot simtest --race terran --build tvtstd --profile sloppy --assist auto_supply=remind
```

**模拟玩家 `copilot simtest`**（Steven："模拟一个玩家只做 Copilot 以外的事情"）：一个按种子来的玩家照着 build 打（造建筑、开矿、采气、升级、在建筑里造兵，然后按兵种配比一直出兵，部队在分矿集合、打到家门口的敌人），只做不是副驾的事：辅助技能在 auto 的留给副驾，remind 的等教练说了、过一会儿再做，off 的自己做。像人一样：看到东西以后有反应时间、每分钟的操作有上限、一次只做一件事；`--profile sloppy` 还会故意犯错（跳过 build 的一步、花掉副驾存着的钱、把采气的农民拉走、抢副驾正在用的单位、不理提醒）。快速模式，默认 8 分钟一局（墙钟约 1.5 分钟）。它自己会打 `!bug` 一样的标记（`auto`，带检测器的名字：卡人口太久、钱多生产却闲着、指令被拒或没回声、副驾和玩家抢一个单位、过时的教练提示、基地超了别的有空位、等气但气矿空着、该来的提醒没来），赛后摘要列出标记的游戏时间，`runs\index.jsonl` 里有 `auto_marks`。跑完没出错就算过；标记是发现的问题，不算失败。加 `--strict` 时有标记就算失败（suite 里的 simtest 都带）。设置在 `config/simtest.yaml`。

**测试集 `copilot suite`**（2026-11-25 的测试审查）：`config/suites.yaml` 里有名字的一组测试，无人值守地跑完，每项是一条 `copilot` 命令（各自不超过 4 分钟）。两路并行（两个游戏位），两个位都被占（退出码 4）就等一会儿再试；每试一次最多 `limits.max_wall_s` 加 60 秒（起停的余量），超了就连它起的 SC2 一起结束，这一项算 TIMEOUT；每项的输出在 `runs\suite-<名字>-<时间>\<项>.log`，最后打印一张表并写 `summary.json`（表的最后一行是从头到尾用了多少秒；它上面的“wall s in all”是各局时间加起来，两路同时跑，约是前者的两倍）。退出码：每项都过是 `0`，否则 `1`。每项还会读它的对局摘要：游戏拒绝了副驾的指令、又不在 `config/refusals.yaml`（预料之中的拒绝，每条写了原因）上的，这一项算 REFUSED。

```powershell
uv run copilot suite                 # 列出测试集
uv run copilot suite lean            # 合并前：从头到尾约 17 分钟（两局同时跑，对局时间加起来约 34 分钟），每个行为至少一次
uv run copilot suite nightly         # lean 加其余场景、27 个 build 的 simtest 和 12 局 2v2 价值对局：从头到尾约 67 分钟（两局同时跑，对局时间加起来约 129 分钟）
uv run copilot suite investigate     # 测量，不是回归：有问题要它回答或 SC2 打补丁以后
uv run copilot suite realtime        # realtime 的 autotest（占整台机器）：每周或打补丁以后
uv run copilot suite lean --only storm,coach   # 只跑其中几项
```

每一项下面有 `covers:`：它测的行为或辅助技能的 id（和开局窗口里的一样）、有自己开关的子功能（`auto_gas.plan` 这样）、或者测试的种类（`simtest`、`takeback`……）。`tests/test_suite_covers.py` 检查代码里的每个 id 都在 lean 的某一项里；新加的行为没有对应的项，这个测试就失败并说出名字。故意不放进 lean 的写在那个测试的 `NOT_IN_LEAN` 里，带原因。`tests/test_suite.py` 还检查 `scenarios/__init__.py` 的每个场景都在 lean 或 nightly 里，或者是测量（`INVESTIGATE`，并且在 investigate 里），或者是人玩的（`YOU`）。

**合并 `copilot integrate`**（2026-11-25，`docs/agent-harness.md` 第 2 条）：主会话一周来手工做的合并流程，一条命令：

```powershell
uv run copilot integrate claude/branch-a claude/branch-b               # 合进 try-all 试一下，不改这里
uv run copilot integrate claude/branch-a --suite none                  # 只跑 ruff、mypy、pytest
uv run copilot integrate claude/branch-a --only macro,kite_amove       # 只跑这几项游戏测试
uv run copilot integrate claude/branch-a claude/branch-b --apply       # 都过了才真的合进这里的 try-all
```

- 在仓库外面建一个临时副本（`%TEMP%\sc2-integrate-<时间>`，从 `--base` 开始，默认 `try-all`），按给的顺序合并（`--no-ff`，提交信息 “Merge <分支> into <base>”）。有冲突就停下，列出文件，副本留着给你看。
- 在副本里跑 ruff、mypy、pytest，每个的完整输出各存一个日志（不过滤），再跑 `copilot suite lean`（`--suite nightly`，或 `--only` 只跑几项；`--suite none` 不跑游戏）。
- 打印一张表（步骤、结果、时间、日志）和测过的树的哈希；日志和 `summary.txt` / `summary.json` 在 `runs\integrate-<时间>\`。
- `--apply`：都过了，而且这里正在 `--base` 上、没有改动，才在这里做同样的合并；合完的树要和测过的一样，不一样（或者合并有冲突）就只撤回这条命令自己做的提交，说清楚。
- 最后删掉临时副本（Windows 有时占着文件删不掉，就说一声，不算失败；`--keep` 留着）。它从不 push，也从不动 master。
- 检查用的是这个项目的 Python：分支要是加了新的依赖，要先 `uv sync`。

spike 不在任何测试集里（要单独跑；S1–S7 不占游戏锁，S8 占一个游戏位）：SC2 打补丁或换机器以后跑 S1 和 S7；S3 需要人在键盘前；改了语音或热键以后跑 S6；有了队伍地图以后跑 S8。

提交前的检查（测试不启动 StarCraft II：`tests/conftest.py` 会让任何启动游戏的测试直接失败）：

```powershell
uv run ruff check .
uv run ruff format --check .
uv run mypy copilot spikes scenarios
uv run pytest
```

pytest 分四个进程跑（pytest-xdist，每个测试文件归一个进程），全量约 50 秒；只跑一两个测试时加 `-n 0`，省掉起进程的几秒。

退出码：`0` 正常；`1` 对局出错或检查没过；`2` 配置或参数有错（没有启动游戏）；`3` 环境缺东西（preflight NOT READY，没有启动游戏）；`4` 另一局正在跑；`5` 场景跑完了但没有判定（`banelings` 不加 `--compare`：没有对照组）。

## 许可证

MIT，见 [`LICENSE`](LICENSE)。
