# 星际陪练（SC2 Spotter）

[English](README.md) | **中文**

[![CI](https://github.com/kouxing2000/sc2-spotter/actions/workflows/ci.yml/badge.svg)](https://github.com/kouxing2000/sc2-spotter/actions/workflows/ci.yml)

对电脑打星际争霸 II 时的陪练：和你一起操作你这一方，兵需要时短暂接管一下，替你做日常的运营，并用语音带你走一套 build order。

**[快速开始](#快速开始)：在 PowerShell 里粘贴一行，一分钟左右装好。** · [功能](#功能) · [安装和常见问题](docs/setup.zh.md) · [使用](docs/usage.zh.md)

![微操：陪练把机枪兵拉出灵能风暴，再对着毒爆虫散开](docs/media/micro.gif)

> 本项目和暴雪娱乐没有关系，也没有得到暴雪的认可或支持；StarCraft 是暴雪娱乐的商标。陪练只在本地、对电脑的离线局里运行，所有状态和指令都走暴雪官方的 bot API：不读游戏内存，不模拟键盘鼠标，不连 Battle.net，不能用在天梯上。

## 快速开始

需要：

- **Windows 10。** Windows 11 应该也行，但还没测试过。Mac 版的 StarCraft II 没有 bot API，陪练在 Mac 上跑不起来。
- **StarCraft II**：用 Battle.net 安装（免费版就行），并且**启动过一次**：进到主菜单再退出。

不需要 Git，不需要 Python，也不需要管理员权限。

1. 打开 PowerShell：点开始菜单，输入 `PowerShell`，点 **Windows PowerShell**（不要选“以管理员身份运行”）。
2. 粘贴下面这一行，按回车：

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1 | iex"
   ```

   在中国大陆用下面这一行：uv、Python 和依赖包从国内镜像下载，但安装脚本和陪练的代码还是从 GitHub 下载。raw.githubusercontent.com 在国内经常连不上；这一行连不上的话，见[国内网络](docs/setup.zh.md#国内网络)。

   ```powershell
   & ([scriptblock]::Create((irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1))) -China
   ```

3. 安装程序一共 7 步，每一步都说它在做什么。它装上 [uv](https://docs.astral.sh/uv/)（uv 会带上 Python），把最新的发布版放到 `%USERPROFILE%\sc2-spotter`，装好依赖包。还没有暴雪的 Melee 地图包（陪练用的地图）时，它显示暴雪的 AI and Machine Learning License（人工智能与机器学习许可）并问你：输入 `yes` 表示接受，然后下载地图。最后它检查环境，在桌面上放一个 **SC2 Spotter** 快捷方式，并打开开局窗口。网络快时大约 30 秒，加 `-China` 大约一分钟。
4. 在开局窗口里选你的种族、电脑和地图（**+ 添加** 加一个盟友或对手），按 **开始游戏**。以后双击桌面上的 **SC2 Spotter** 就行。

![中文的开局窗口：2v2，你和我们的队友（陪练来打）对两个电脑](docs/media/start-window-zh.png)

**更新**：再运行一次同样的那一行。新版本替换旧版本，你的对局记录、设置和图片都留着。

窗口用 Windows 的显示语言打开；标签页右边的 中文 | English 可以切换。中文语音：在 Windows 的语言设置里添加“中文（简体）”，勾选“文本到语音转换”（见[语音](docs/setup.zh.md#语音)）。陪练不带暴雪的官方种族图标：**辅助** 页可以从暴雪官网下载，只供你自己用（见[使用](docs/usage.zh.md#开局窗口)）。

安装程序停下来时，会说停在哪一步、该怎么做。手动安装（Git 或 ZIP）、星际2装在别的文件夹、国内网络、杀毒软件的提示、你自己的设置、卸载和常见问题：见 [docs/setup.zh.md](docs/setup.zh.md)。

## 功能

对所有功能都成立的几条：

- **你说了算。** 陪练只短暂接管一个兵，你一给这个兵下命令，它就还给你（之后几秒内不再碰它）。
- **看得见它在做什么。** 陪练接管的兵都带一个彩色圆圈和标签（`AI-dodge`、`AI-split`……）。
- **下面每个开关**都可以开局前设（开局窗口的“辅助”页，或 `--assist`），游戏里用它的聊天命令改。`!on` / `!off` 或鼠标前侧键开关整个陪练。
- **`!bug`**：陪练做错时在聊天框里打一下，标记这一刻，事后在录像和日志里找。
- **每局结束后**有摘要：每个行为接管了几次、被你抢回了几次、卡人口的时间、build 走到了哪一步。
- **中文或英文**：开局窗口、教练的语音和聊天。
- 人族、神族、虫族都能玩；1v1；最多 3v3 的组队局（2v2、2v3、2v4、3v3），盟友可以是电脑，也可以是陪练自己操作的队友，在你旁边带一支军队；或者一个人打两个、三个电脑（1v2、1v3）。组队局每局随机定出生点：我方在地图一边，敌人都在另一边。组队局要先做一次队伍图（见下面的[组队局](#组队局)）。

### 微操

每项是 `on` 或 `off`。

<!-- assists:micro:start -->

| 名称 | 作用 | 聊天命令 | 默认 |
| --- | --- | --- | --- |
| 躲技能 (`effect_dodge`) | 把兵拉出灵能风暴、腐蚀胆汁、潜伏者的地刺和核弹的范围；空中单位（大和战舰、维京）也躲风暴、胆汁和核弹，战术跳跃和放大和炮的时候不动。 | `!dodge` | `on` |
| 拉散 (`baneling_split`) | 毒爆虫冲过来时把兵散开。 | `!split` | `on` |
| 后撤 (`low_hp_retreat`) | 残血的远程兵退到部队后面，敌人已在射程内就边退边打（血再少也打）；残血的空中单位绕开敌方对空飞回来（大和战舰边退边打）。 | `!retreat` | `on` |
| 闪烁 (`blink_back`) | 没盾、血又少的追猎者闪烁走开（升了闪烁以后）。 | `!blink` | `on` |
| 参战 (`auto_join`) | 附近闲着的部队加入打得过的战斗，打不过的不去；在自己基地门口照样守，闲着的女王也上。有武器的空中单位加入它打得到的战斗。 | `!join` | `on` |
| 放风筝 (`kite`) | 射程更远的远程兵打一下退一下，对方退了就追。空中单位也一样；大和战舰和凤凰边退边打。 | `!kite` | `on` |
| 空军先打防空 (`air_focus`) | 附近的部队全是空军时（航母、虚空、大和），先打射程里能防空的敌人，血少的先打。只在你 A 过去或没有命令时；你点了某个单位就不管。 | `!aa` | `on` |
| 先打有杀伤力的 (`armed_first`) | 打着没杀伤力的东西（进化腔、萃取场、王虫、虫卵）时，射程里有能打的敌人（脊针、跳虫）就换过去打，先打能打到它的，血少的先打。已经在打有武器的就不管。只在你 A 过去或没有命令时。 | `!armed` | `on` |
| 躲看不见的火力 (`unseen_fire`) | 被看不见的敌人（多半在高地上）打时，把兵拉出它的射程。 | `!unseen` | `on` |
| 保持阵型 (`march`) | A 很远时，掠夺者、狂热者这类前排走在最前面，快的兵不跑到慢的前面太远，血少的跟在血多的后面，辅助单位跟在后面。 | `!march` | `on` |
| 辅助单位躲火力 (`support_safety`) | 医疗运输机、棱镜、观察者这类辅助单位挨打时退到部队后面。 | `!safety` | `on` |
| 一键探路 (`scout_run`) | 选中单位按探路键（Ctrl+E）：它们只走不打，去探对面二矿、主基地和下一片矿，挨打就躲开，边走边报看到了什么，探完回来。你给它们下任何命令就收回。 | `!scoutrun` | `on` |
| 探路之后 (`scout_after`) | 探完以后做什么：回家（农民回去采矿，别的回大部队）、在对面二矿外面放哨报出兵，或者一直绕圈探。可选 `home`、`watch`、`loop`。 | 只能开局前设 | `home` |
| 探路键 (`scout_key`) | 派选中的单位去探路的键：Ctrl+E（F9 和 Ctrl+F9 都会打开星际2的成就面板），或者 F13–F16（SC2 自己不用的键），或者不用。可选 `ctrl+e`、`f13`、`f14`、`f15`、`f16`、`off`。 | 只能开局前设 | `ctrl+e` |

<!-- assists:micro:end -->

### 运营自动化

每项是 `off`（关）、`remind`（教练提醒，你自己做）或 `auto`（陪练替你做）。

<!-- assists:macro:start -->

**三个种族都有**

| 名称 | 作用 | 聊天命令 | 默认 |
| --- | --- | --- | --- |
| 空闲农民 (`idle_worker`) | 闲着的农民派回去采矿，新基地快造好时把多的农民挪过去。 | `!work` | `auto` |
| 自动补给站 / 自动水晶塔 / 自动补领主 (`auto_supply`) | 卡人口之前补人口：补给站、水晶塔、领主。 | `!supply` | `auto` |
| 自动造农民 (`auto_worker`) | 一直补农民，补到基地用得上的数量。 | `!scv` | `auto` |
| 自动采气 (`auto_gas`) | 气矿造好就派农民去采，按 build 要的气加人或减人。 | `!gas` | `auto` |
| 自动取消 (`auto_cancel`) | 快被打爆、又来不及造好的建筑或茧，取消掉把钱拿回来。 | `!cancel` | `auto` |
| 自动收放 (`auto_deploy`) | 坦克、寡妇雷、潜伏者这类停下来就架起来，要走时先收起来（解放者归你自己）。 | `!deploy` | `auto` |
| 自动补步骤 (`auto_step`) | build 的这一步落下了，陪练替你做。 | `!step` | `off` |

**人族**

| 名称 | 作用 | 聊天命令 | 默认 |
| --- | --- | --- | --- |
| 自动修理 (`auto_repair`) | SCV 修理受伤的建筑和机械单位，缺血越多派得越多（一次修理大约 15 秒）。 | `!repair` | `auto` |
| 自动兴奋剂 (`auto_stim`) | 开打时陆战队员和掠夺者一起打兴奋剂。 | `!stim` | `auto` |
| 自动大和炮 (`auto_yamato`) | 大和舰对射程内值得打的敌人放大和炮（先打航母、风暴舰、雷神、架起的坦克、施法单位这类），一个目标只派一艘，除非一炮打完还剩一整炮的血。 | `!yamato` | `auto` |
| 自动扫描 (`auto_scan`) | 扫描隐形、埋地的敌人，和在高地上打你又看不见的敌人。 | `!scan` | `auto` |
| 自动矿骡 (`auto_mule`) | 轨道指挥部放矿骡，需要时留着扫描的能量。 | `!mule` | `auto` |

**神族**

| 名称 | 作用 | 聊天命令 | 默认 |
| --- | --- | --- | --- |
| 安全影子 (`auto_shade`) | 使徒的影子要落进明显打不过的战斗时，取消掉。 | `!shade` | `auto` |
| 自动反馈 (`auto_feedback`) | 高阶圣堂武士对有能量的敌方施法单位放反馈。 | `!feedback` | `auto` |
| 自动棱光校准 (`auto_prismatic`) | 虚空辉光舰打重甲目标时开棱光校准。 | `!prismatic` | `auto` |
| 自动守护者护盾 (`auto_shield`) | 周围的部队被远程兵打时，哨兵开守护者护盾。 | `!shield` | `auto` |
| 自动关先知光束 (`auto_beam`) | 先知的光束一阵子没目标就关掉，省能量。 | `!beam` | `auto` |
| 星空加速 (`auto_chrono`) | 星灵枢纽对忙着的建筑放星空加速，先加速 build 和作战计划等着的；提醒模式说加速哪个建筑、为了什么。 | `!chrono` | `auto` |

**虫族**

| 名称 | 作用 | 聊天命令 | 默认 |
| --- | --- | --- | --- |
| 自动输血 (`auto_transfuse`) | 女王给战斗中受伤的单位和建筑输血。 | `!transfuse` | `auto` |
| 自动腐蚀胆汁 (`auto_bile`) | 破坏者放腐蚀胆汁。 | `!bile` | `auto` |
| 自动注卵 (`auto_inject`) | 女王注卵。 | `!inject` | `auto` |
| 自动补女王 (`auto_queens`) | 补够女王：每个孵化场一只注卵，另外两只铺军毯。 | `!queens` | `auto` |
| 自动铺军毯 (`auto_creep`) | 铺军毯的女王放肿瘤，每个肿瘤再扩一次；基地门口在打仗时，不派女王去放肿瘤。 | `!creep` | `auto` |

<!-- assists:macro:end -->

### 教练

教练按你这个对阵的 build order 走（`uv run copilot builds` 列出全部，游戏里 `!build KEY` 换），报下一步和快捷键；build 的步骤和作战计划的进攻、防守也发到聊天框，别的只念不发（`voice.chat: all` 每句都发）。每项是 `on` 或 `off`。

![人族开局时的教练：下一步显示在屏幕上，也发到聊天框](docs/media/coach.gif)

<!-- assists:coach:start -->

| 名称 | 作用 | 聊天命令 | 默认 |
| --- | --- | --- | --- |
| 教练 (`coach`) | 用语音和聊天提醒运营，报 build 的下一步和快捷键。 | `!coach` | `on` |
| 作战计划 (`plan`) | build 的作战计划：什么时候防守、骚扰、进攻，部队怎么分。 | `!plan` | `on` |
| 侦查 (`scout`) | 什么时候派谁去侦查，很久没看对面时提醒，看到了什么新东西。 | `!scout` | `on` |
| 钱够了提醒 (`build_afford`) | 一步说的时候钱不够，钱够了再说一次：“钱够了：兵营”。 | `!afford` | `on` |
| 再造生产建筑 (`production_more`) | 生产建筑都在忙、钱也攒着：“再造一个兵营”。（只有人族、神族。） | `!more` | `on` |
| 再造气矿 (`gas_more`) | 气不够、气矿都满了：“再造一个气矿”。 | `!gasmore` | `on` |
| 跳过落后的步骤 (`build_skip`) | 落后很久、你已经往后做了的步骤，说一次就跳过（关掉：build 一直等这一步）。 | `!skip` | `on` |
| 升级提醒 (`upgrade_next`) | 升级建筑空着时说该升什么，缺建筑时说先造什么。 | `!upgrade` | `on` |
| 补兵 (`reinforce`) | 给电脑补兵，大仗打赢了还能再打一波：打赢一大仗后，“提醒”会问你（敲 !reinforce），“自动”直接补。默认补到你兵力的 70%（算上看到的电脑兵；下面的 reinforce_percent 改默认，!reinforce 90 是这一次补 90%），兵种照它这局出过的，出在它离你部队最远的基地后面；次数和间隔都不限。只在你自己玩的局里有，组队局也行（按我方全部的兵算，还在的电脑每个一样多）；赛后摘要和 `copilot runs` 会标出这局。 | `!reinforce` | `remind` |
| 补兵多少 (`reinforce_percent`) | 每次给电脑补多少，按你兵力的百分之几：50、70（默认）、100、120 或 150。不到 100 下一仗你应该还是打得过；超过 100 就是硬仗了。游戏里 !reinforce N 是这一次补 N%。可选 `50`、`70`、`100`、`120`、`150`。 | 只能开局前设 | `70` |
| 发到聊天的话 (`chat`) | 教练说的话哪些也发到聊天里：steps（默认：build 的步骤、钱够了、落后了、先跳过、先造……，和作战计划的进攻、防守），all（每句都发），off（都不发；build 的下一步照样发一次，coach.chat_next）。别的只念不发；!status、!help 照样回到聊天里。可选 `steps`、`all`、`off`。 | 只能开局前设 | `steps` |

<!-- assists:coach:end -->

### 编队

队号 0–8；9 归陪练（它临时把你的选中存在那里）。

<!-- assists:groups:start -->

| 名称 | 作用 | 聊天命令 | 默认 |
| --- | --- | --- | --- |
| 自动编队 (`auto_group`) | 新造的部队自动编进一个队，你手编的队里的兵不放进去。你选着农民（建造菜单不会被关掉）或不止一种兵（Tab 切到的组不会跳回去）时不动，其余时候等你操作的空当再编。 | `!group` | `on` |
| 造兵建筑编队 (`auto_group_buildings`) | 造好的生产建筑（兵营、传送门、孵化场……）自动编进一个队，和部队编队一样挑时候。 | 只能开局前设 | `off` |
| 新兵进的队 (`army_group`) | 新兵进的队。可选 `0-8`。 | 只能开局前设 | `2` |
| 你手编的队 (`exclude_group`) | 你手编的队：陪练不动它，它里面的兵不放进新兵的队。可选 `0-8`、`none`。 | 只能开局前设 | `1` |
| 造兵建筑进的队 (`buildings_group`) | 造兵建筑进的队，“造兵建筑编队”开着时用。可选 `0-8`。 | 只能开局前设 | `4` |

<!-- assists:groups:end -->

每个功能具体怎么做：[docs/features.zh.md](docs/features.zh.md)。

## 组队局

刚装好只能打 1v1。组队局要用地图的队伍版，做一次就行：`copilot maps make-team` 把地图复制到 `Maps\Teams\Pinned\`，在它的脚本里写好同盟（原图不动）。Melee 包里的 Flat64 有四个出生点，够做这几种（在陪练文件夹里的 PowerShell 运行；一行命令装的，先 `cd $HOME\sc2-spotter`）：

```powershell
uv run copilot maps make-team Flat64 2v2              # 你和一个电脑盟友打两个
uv run copilot maps make-team Flat64 2v2 --teammate   # 你和我们的队友（陪练来打）打两个
uv run copilot maps make-team Flat64 1v3              # 你一个人打三个（或者 1v2）
```

重新打开开局窗口，**+ 添加** 就会列出装着的地图能打的阵容。2v3、2v4、3v3 要有 6 个或 8 个出生点的地图（2v4 要 8 个），Melee 包和暴雪能下载的地图包里都没有，这个项目也不带地图。你自己有这样的图、放进 `Maps\` 以后，照样做它的队伍版（`图名 2v3`、`2v4`、`3v3`、`3v3 --teammate`）。开发时用的图是从哪来的，还有细节：[docs/setup.zh.md](docs/setup.zh.md#队伍图)。4v4 还不能打。

## 游戏里

- **鼠标侧键**：前侧键（mouse5）开关整个陪练，后侧键（mouse4）静音。在你自己的设置 `config\user.yaml` 的 `hotkeys:` 里改（见[你自己的设置](docs/setup.zh.md#你自己的设置)）。
- **聊天命令**：在游戏聊天框里输入。每个开关的命令在上面的表里（`!gas remind`、`!kite off`）；最常用的是：

| 命令 | 作用 |
| --- | --- |
| `!on` / `!off` | 打开 / 关掉整个陪练 |
| `!status` | 说出关着的和只提醒的开关；每个开关的状态发到聊天框 |
| `!help` | 所有命令，发到聊天框 |
| `!bug 备注` | 标记这一刻，备注可以不写 |

全部命令，包括 `!build`、`!army`、`!voice`：[docs/usage.zh.md](docs/usage.zh.md#聊天命令)。

## 命令行

开局窗口 **开始游戏** 下面 **命令 ▸** 点开的那一行就是同一局的命令，在陪练文件夹里的 PowerShell 里运行（一行命令装的，先 `cd $HOME\sc2-spotter`）：

```powershell
uv run copilot play --race protoss --vs terran --difficulty Hard --ai-build Rush
uv run copilot play --race zerg --vs protoss --build roach
uv run copilot play --assist auto_gas=off,join=off          # 开局时的开关
uv run copilot play --mode 2v2 --ally protoss --vs zerg:Hard,terran
uv run copilot play --mode 1v3 --race protoss --vs zerg,terran,protoss   # 一个人打三个
uv run copilot runs                                         # 最近 20 局
```

全部参数、每局记录了什么、退出码：[docs/usage.zh.md](docs/usage.zh.md)。

## 报告问题

1. 陪练做错时，在聊天框里打 `!bug` 加一句备注。
2. 打完后在开局窗口点“打开对局文件夹”（或打开陪练文件夹里的 `runs\<时间>\`；一行命令装的，陪练文件夹是 `%USERPROFILE%\sc2-spotter`），把 `copilot.log` 和 `summary.json` 附到问题报告里：[新建 issue](https://github.com/kouxing2000/sc2-spotter/issues/new/choose)，选 **Bug report**。

游戏开不起来，或者开局窗口打不开：见[常见问题](docs/setup.zh.md#常见问题)。

## 开发

装环境、检查、测试和代码规矩：[CONTRIBUTING.md](CONTRIBUTING.md)。代码怎么组织、新功能加在哪里：[docs/architecture.md](docs/architecture.md)。要人在键盘前做的检查：[docs/manual-testing.md](docs/manual-testing.md)。改动记录：[CHANGELOG.md](CHANGELOG.md)。参与的人都遵守[行为准则](CODE_OF_CONDUCT.md)。这几份是英文的；使用说明有中英两份。v0.1.0 之前的开发日志（中文）留在 git 里：`git show dev-history:docs/progress.md`。

## 许可证

MIT，见 [LICENSE](LICENSE)。
