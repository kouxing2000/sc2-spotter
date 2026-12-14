# 2v2：像朋友一样的 AI 队友（设计提案）

2026-12-13。Steven 当天选了方案 B，队友先用神族、默认陪练，决定见第 9 节；T0 的进展见第 10 节，T1（队友自己打一局）见第 11 节。

Steven 的原话："我想我们需要增加一下 2V2 模式。我觉得我们需要一个更好的队友，一个除了能通过语音提醒你，同时也能更好地配合你、引导你的队友，就像一个真正的朋友在你身边带着你玩一样。"

## 0. 结论

- **“队友是另一个独立的 bot”这条路走不通**：SC2 自己拒绝。两个 API 客户端加电脑的局，`RequestCreateGame` 返回 `InvalidPlayerSetup: Only 1v1 is supported when using multiple agents`（S10a）。所以也不用担心这台 MacBook Pro 开两个 SC2 吃不吃得消。
- **能走通的路：让电脑盟友把它的单位交给副驾指挥**。在队伍图的脚本里加两行，2 号（电脑盟友）把“共享控制 + 共享花钱”单向给 1 号（Steven），并让 2 号自己的电脑 AI 不再做主（S10b）。这样副驾在同一个进程里就能完整地操作队友：采矿、造建筑、出兵、打仗，花的是队友自己的钱，Steven 的钱一分不动。只有一个 SC2 进程，负载和现在的 2v2 一样。
- 推荐方案 B（第 3 节）：队友是我们自己写的 AI，住在副驾里，用的是 2 号的基地和钱。它看得到 Steven 的一切（资源、部队、他正在打哪里），所以能真的配合和引导。
- 最大的工程风险：盟友单位的“命令”在观测里看不到（`orders` 永远是空的），钱和人口也看不到。队友只能靠自己记账（它下了什么命令、花了多少钱），再用游戏的拒绝（`NotEnoughMinerals`）和看得到的字段纠正（第 2.3 节、第 7 节）。

## 1. 现在已经有的

- **2v2 对电脑**（偏差 146、175）：`--mode 2v2 --ally RACE --vs A,B`，玩家是 `[我们, 电脑盟友, 电脑, 电脑]`。盟友是游戏自带的电脑 AI，副驾不能指挥它，只在 `Snapshot.allies` 里看到它的单位（共享视野）。
- **队伍图**：`copilot maps make-team` 在 `MapScript.galaxy` 的 melee 初始化里加同盟。`Maps\Teams\` 里已经有 9 张：Flat64_2v2，以及 Steven 下的 2026 天梯 2v2 图（FearandFaithLE、FieldsofDeathCE、NewBedofChaosLE、ReclamationLE、RhoskallianLE、RustBucketLE、UndercurrentLE、Yellowjacket）。
- **能自己打完一局的“手”**：simtest 的模拟玩家（`scenarios/simtest.py`、`sim_races.py`、`sim_army.py` 的 `ArmyBrain`）。它按 build 造建筑、出兵、集结、守家、进攻、打不过就撤，三个种族都在 2v2 里跑过（偏差 175 的表）。它现在是测试台，副驾不 import 它。
- **副驾自己的运营和微操**：auto_worker、auto_supply、idle_worker、auto_gas、auto_step、各种族的技能、躲技能、风筝、自动参战、家门口的仗（`copilot/micro/home.py`）。
- **说话**：教练的语音队列（`copilot/coach/voice.py`，Windows 上是 SAPI5 的慧慧），每句同时发到队伍聊天（`voice.chat`）；Steven 用 `!` 聊天命令和热键（pynput）控制副驾。

## 2. 技术可行性（证据）

规则 3：都在已装的 burnysc2 7.3.0 和 SC2 5.0.17.98745 上实测过。脚本在 `docs/2v2-spikes/`，结果在 `runs/spikes/s10*`（不进 git），摘要也记进了 `docs/spike-results.md` 的 S10。每次都是窗口模式、无人值守的快速局，一局 15–20 秒墙钟。

### 2.1 两个客户端：不行（S10a）

- burnysc2 的 `run_game` 在有两个 bot 时会把电脑从玩家列表里丢掉（只把 `players_non_computer` 交给 `_host_game`），所以脚本直接调 `_host_game([我们, 队友, 电脑, 电脑])` 和 `_join_game`，两个 SC2 进程，`Portconfig(guests=1)`。
- SC2 在建局时就拒绝：`CreateGameError.InvalidPlayerSetup: Only 1v1 is supported when using multiple agents`（`runs/spikes/s10a-two-clients-20261213-191802`）。这是游戏本身的限制，不是 burnysc2 的。多个 API 客户端只能打 1v1。
- 所以“队友是第二个 bot、各开一个 SC2”不可能；两个 SC2 进程的负载也就不用量了。

### 2.2 共享控制：行（S10b）

一个 API 客户端（我们，1 号，人族）加三个电脑（2 号人族盟友，3、4 号敌人），地图是改过脚本的 Flat64_2v2。每局约 40 游戏秒：3 秒时让 2 号的一个 SCV 走开，6 秒时用 2 号的主基地训练一个 SCV，20 秒时用 2 号的 SCV 造补给站；全程记我们的钱、2 号和敌人有什么。打开了全图（`debug_show_map`），好数敌人的农民。

| 变体（脚本里改的） | 指挥 2 号的单位 | 训练 / 造建筑 | 我们的钱（16 / 24 / 40 秒） | 2 号自己的 AI | 3、4 号的 AI |
| --- | --- | --- | --- | --- | --- |
| 基准：没人花我们的钱 | | | 175 / 275 / 450 | | |
| `ctl`：1、2 互相共享控制（设置 3） | 移动 Success，走到了 | `CantSpend` | 175 / 275 / 450 | 在：闲下来 1.5 秒就把 SCV 叫回去采矿，自己出 SCV、造补给站 | 在 |
| `spend`：互相共享控制和花钱（设置 4） | Success | Success | **130 / 145 / 320** | 在，而且**花了我们的钱** | 在 |
| `oneway`：只有 2 给 1 控制和花钱 | Success | `NotEnoughMinerals`（2 号的 AI 把钱花光了） | 175 / 275 / 455 | 在 | 在 |
| `noai_start`：去掉 `MeleeInitAI()`，改成 `AIStart(3/4, false, 0)` | Success，SCV 停在那里 | Success | 175 / 275 / 450 | 不在 | **也不在**（农民一直 24） |
| `noai_apm`：同上，apm 1500 | Success | Success | 175 / 275 / 455 | 不在 | 也不在 |
| `noai_forplayer`：`MeleeInitAIForPlayer(3/4)` | 地图是空的：这个函数不存在，脚本没编译，谁都没有单位 | | | | |
| `campaign2`：`MeleeInitAI()` 之后 `AIStart(2, true, 0)` | Success | `NotEnoughMinerals` | 175 / 275 / 450 | 还在 | 在 |
| **`pre2`：单向（同 `oneway`），`AIStart(2, true, 0)` 放在 `MeleeInitAI()` 之前** | **Success** | **Success，2 号付钱** | **175 / 275 / 450** | **不自己生产**（SCV 12→13 只是我们训练的那个，只有我们造的补给站） | **在**（农民 24→29） |

`pre2` 就是要的组合，地图脚本里是这两处：

```c
libNtve_gf_SetAllianceOneWay(2, 1, libNtve_ge_AllianceSetting_AllyWithSharedVisionControlAndSpending);
libNtve_gf_SetAllianceOneWay(1, 2, libNtve_ge_AllianceSetting_AllyWithSharedVision);
...
AIStart(2, true, 0); MeleeInitAI();
```

- 方向：`SetAllianceOneWay(2, 1, …)` 是 2 号把控制和花钱给 1 号。1 号不给 2 号花钱的权限，所以电脑碰不到 Steven 的钱（`spend` 那一行是反例）。
- 谁付钱：副驾用 2 号的单位训练和造建筑，花 2 号的钱（`noai_start`、`pre2` 里我们的钱和基准一样）。没有“花钱”权限时游戏回 `CantSpend`；2 号钱不够时回 `NotEnoughMinerals`。
- `AIStart(2, true, 0)` 把 2 号先启动成“战役 AI”（只听脚本的那种），`MeleeInitAI()` 之后就不再给它启动对战 AI。证据是 2 号不出农民、不造建筑。它还会做一件事：闲下来的农民会被叫回去采矿（`pre2` 里走开的 SCV 2 秒后回去了）。别的还会不会做（比如被打时自动反击）没测。
- 2 号是 `Computer`，游戏照常按对战规则判胜负；2 号的建筑全没了，它出局，Steven 接着打。
- 这台机器上：`AllyWithSharedVisionAndControl = 3`、`AllyWithSharedVisionControlAndSpending = 4` 是从 Blizzard TriggerLibs 的镜像（Talv/sc2-data-trigger 的 `NativeLib_h.galaxy`）逐字读到的；`AIStart(int player, bool isCampaign, int apm)` 逐字读到；`libNtve_gf_SetAllianceOneWay` 没读到原文，但地图编译通过、效果对。

### 2.3 盟友的单位看得到什么

`pre2` 里 10 秒和 30 秒各记了一次（`runs/spikes/s10b-control-20261213-192924`）：

- **看得到**：位置、血量、建造进度（补给站 0.33）、buff（`CARRYMINERALFIELDMINERALS`，带着矿）、建筑在不在生产（`is_active`：训练 SCV 时 True，完了 False）。
- **看不到**：命令（所有盟友单位的 `orders` 都是空的，有控制权也一样）、主基地上的 `assigned_harvesters` / `ideal_harvesters`（都是 0）、2 号的钱、人口、科技。能量这次没测到（没有施法单位）。
- 影响：副驾现在很多地方靠 `unit.orders` 判断“闲着”“在采矿”“在训练什么”。队友的单位得靠自己记账：它下了什么命令（`CommandLedger` 本来就记），加上看得到的字段（位置变没变、带不带矿、建筑 `is_active`）推断。钱：开局 50，加上 2 号矿区矿点 `mineral_contents` 的减少和气矿的减少，减去自己花的；游戏回 `NotEnoughMinerals` 时往下修。人口从单位算。

### 2.4 小地图 ping：API 做不了

- s2clientprotocol 的 `Action` 只有 `action_raw`、`action_feature_layer`、`action_render`、`action_ui`、`action_chat`，没有 ping；人在小地图上 ping，观测里也不会出现（S3 只看到命令）。
- 替代：
  - 观测里有 Steven 的镜头中心（`PlayerRaw.camera`）。“来这里”“打这里”可以是：看着那个地方按一个热键。
  - 队友要指给 Steven 看的地方：在游戏里画圈和箭头（debug draw，只有一个客户端的局里一直能用，S4），加一句语音和聊天（“我去你右边的分矿”）。画的只在大地图上，小地图上没有。

### 2.5 聊天和语音

- 只有一个客户端，所以队友说的聊天会以 Steven 自己的名字出现在队伍聊天里，只能加前缀，比如“[队友] 我来了”。
- SAPI5（现在教练用的）只有慧慧一个中文声音。这台 Windows 的 OneCore 语音里还有康康（男）和瑶瑶（女），但要换一种调用方式（WinRT 的 `Windows.Media.SpeechSynthesis`），能不能在 PowerShell 5.1 里不阻塞地播，没测。退路是慧慧换个语速，加聊天前缀。

### 2.6 机器

i9-8950HK（6 核 12 线程）、Radeon Pro 560X 4 GB、16 GB 内存（测时空闲约 10 GB）。方案 B 只有一个 SC2 进程，和现在的 2v2 一样（2v2 autotest 的 `on_step` p95 6.3–6.8 ms，偏差 175 之后的记录）。队友的大脑在同一个 `on_step` 里跑，要守住设计第 3 节的预算（p95 < 20 ms）。

## 3. 三种方案

| | A. 队友是第二个 bot | **B. 共享控制，我们自己的队友（推荐）** | C. 电脑盟友，副驾只说话 |
| --- | --- | --- | --- |
| 能不能做 | 不能（2.1） | 能（2.2） | 能，现在就是这样，只差说话 |
| 队友自己运营、打仗 | | 我们写：从 simtest 的模拟玩家和副驾的运营、微操来 | 游戏的电脑 AI，打得还行，但不理 Steven |
| 跟 Steven 配合 | | 想怎么配合都行：一起推、来帮忙守、分头打、补兵种 | 做不到。最多在关键时刻“借”它的部队，但它的 AI 会抢回去（`ctl`：闲 1.5 秒就叫回去），也会花自己的钱乱造 |
| 引导 Steven | | 能：队友知道 Steven 的一切，能按他的水平决定打法和说什么 | 只能说：看共享视野里盟友和敌人在干什么 |
| 说话像朋友 | | 能：它说的就是它自己在做的（“我出了两个坦克，跟你一起推”） | 只能替电脑说话，说的未必是电脑真的要做的 |
| 工作量 | | 大（第 7 节 T1 最大） | 小 |
| 风险 | | 盟友的命令和钱看不到（2.3）；改了地图脚本 | 低 |

我的建议：做 B。C 可以作为 B 的第一步顺带得到（T3 的说话先用在 C 上也行），要不要先单独上 C 由 Steven 定（问题 1）。

## 4. 队友能做什么（方案 B）

### 4.1 自己运营和打仗

- 用 2 号的种族（问题 2），按一套 build 开局：农民、补给、气、扩张、生产建筑、科技，和副驾给 Steven 用的是同一套 `builds/` 和运营行为。
- 出兵、集结、守家、进攻、打不过就撤：从 `ArmyBrain` 来；微操用副驾已有的行为（躲技能、拉散、残血后撤、风筝、技能）。
- 打法有几档强弱（问题 3）：APM 上限、反应时间、会不会微操、build 多紧。simtest 的“profile”（反应时间、APM、故意犯错）就是现成的旋钮。

### 4.2 跟 Steven 配合

队友每一步都知道 Steven 的资源、人口、部队在哪、在打谁、家里有没有被打（副驾本来就有这些）。

- **一起进攻**：Steven 的部队出门朝某个敌人走，队友在路上和他会合，一起打同一个目标；或者 Steven 喊“一起上”。不会自己冲进去送。
- **来帮忙守**：Steven 家门口在打仗（`home.py` 的判断）而且打不过，队友派兵来，并说“撑住，我 15 秒到”。反过来队友家被打，它先自己守，需要时喊 Steven。
- **分头打**：Steven 推一边，队友去骚扰另一个敌人的农民，或者守两家之间的路口。
- **兵种互补**：看两个敌人在出什么，再看 Steven 在出什么，补 Steven 缺的（对面一堆飞龙而 Steven 全是机枪兵，队友就多出防空）。
- **侦察和报告**：队友去看，回来告诉 Steven（“左边那个虫族在出蟑螂，大概 20 只”）。
- **Steven 可以直接用队友的兵**：共享控制下 SC2 允许 Steven 自己选中并指挥 2 号的单位。他一下命令，那个单位就归他，队友让开（和现在副驾的“人一下命令 bot 就退出”一样），过一会儿再收回去（问题 4）。

### 4.3 按 Steven 的水平引导

- 看他的水平：`runs/index.jsonl` 里过去几局的数（卡人口时长、空闲生产、农民数、胜负），加这一局实时的数。
- 三种带法（问题 3）：
  - **带飞**：队友打得强，替 Steven 扛压力，Steven 只管练自己的。
  - **陪练**：队友跟 Steven 同一个节奏，按时间点提醒他一起出门，少帮忙多提醒，让 Steven 自己多做。
  - **放手**：队友打自己的，只在 Steven 叫的时候来。
- 赛后队友说两三句：哪一波配合得好，哪里 Steven 可以早一点（用现在赛后摘要的数）。

### 4.4 说话像朋友

- 说的都是真的：它要做的事、它看到的事、它对 Steven 的建议。不说空话，不复述教练已经说过的。
- 短，口语化，有称呼（问题 5），比如：“我先开矿，你帮我看着点前面”“我这有 8 个追猎了，2 分半一起推？”“别急，等我两个坦克”“漂亮！”“你家里来人了，我过去”。
- 和教练不抢话：教练和队友共用一个语音队列（同一时间只有一个声音），按优先级排。队友的声音和教练分开（问题 5、7）。
- 频率：比教练少。有冷却、有优先级，打仗时只说要紧的。
- 以后可选：用 Claude（设计第 9 节的 strategist，默认关）把模板句子变得更自然。要联网和 API key（问题 9）。

### 4.5 Steven 怎么指挥队友

- **聊天命令**（现在就能读 `!` 开头的消息）：比如 `!b 跟我`、`!b 守家`、`!b 来帮我`、`!b 一起上`、`!b 打左边`、`!b 自由`（问题 6）。
- **热键 + 镜头**：看着一个地方按键，“来这里”或“打这里”，目标是镜头中心。现在占着的键：`mouse5` 总开关、`mouse4` 静音、`ctrl+e` 探路（问题 6）。
- **直接用它的兵**：4.2 最后一条。
- **什么都不说**：队友按 4.2 自己判断。

### 4.6 队友怎么告诉 Steven

- 语音（主要的）和队伍聊天（前缀“[队友]”，2.5）。
- 游戏里画圈和箭头：它要去的地方、要一起打的目标（2.4）。
- 状态行（overlay 的那一行加一段）：`队友: 集结 24 人口 | 2:30 一起推`。

## 5. 怎么做（架构）

- **地图**：`copilot maps make-team <图> 2v2 --buddy`（或新的 kind `2v2buddy`）按 `pre2` 生成，脚本里的标记不同，`map_problem` 认得出来。9 张队伍图都重新生成一份。
- **配置**：`game.allies[0]` 多一个 `controller: computer | buddy`；新的一节 `teammate:`（开关、带法、强弱、声音、称呼、热键、聊天前缀……），都有默认值（守则 7）。
- **队友的视角**：从 1 号的观测造一份“2 号视角”的 `Snapshot`：own 是 2 号的单位，allies 是 Steven 的，钱和人口来自队友自己的账（2.3），单位的命令来自账本记的（看不到的那部分）。这样副驾已有的运营和微操行为可以拿来给队友用。要先查清哪些模块直接读 burnysc2 的 `BotAI`（`self.minerals`、`self.units`、`already_pending`、`unit.orders`），这是 T0 的一项。
- **租约和账本**（守则 4 的不变量不变）：
  - 队友的单位归一个单独的租约域，只有队友的行为能租；副驾给 Steven 的行为不碰 2 号的单位。
  - `CommandLedger` 只在队友有租约时才给 2 号的单位发命令；回声照样靠账本对（队友的命令是 1 号发的，会出现在 1 号的 `state.actions` 里）。
  - Steven 给 2 号的单位下了命令（IntentDetector 看得到，T0 要验证），就是“人类抢回”，队友让开，冷却后再收。
- **大脑**：把 simtest 的模拟玩家里“做决定”的部分（build 节奏、出兵、`ArmyBrain`）挪进 `copilot/teammate/`，“手”换成经账本给 2 号的单位发 raw 命令。测试台还能用同一份。
- **配合层**：读 Steven 的快照（他的部队重心、去向、家门口的仗、资源），决定队友这一步的姿态（自己发展 / 会合 / 增援 / 一起打 / 分头打），再交给大脑。
- **说话**：`TeammateVoice` 和教练共用一个 `Voice` 队列，队友有自己的声音参数和文案文件（`config/messages.zh.yaml` 里新的一节）。
- **性能**：队友的大脑可以隔一步跑一次；重的计算（找建筑位置）用缓存；按守则 5 不阻塞。

## 6. 分阶段、闸门和测试

每个测试照 CLAUDE.md：不超过 4 分钟墙钟，优先快速模式和 debug 摆的小场景，相关的几项合在一次启动里。T 阶段按顺序做，闸门不过不往下走。

**T0 验证（S10a、S10b 已做；剩下的）**
- S10c：实时局里的共享控制，【需人工】约 5 分钟。Steven 在 `pre2` 的图上：框选、F2、编队会不会带上 2 号的兵；他给 2 号的兵下命令，`state.actions` 里看不看得到（抢回靠这个）；auto_group（F2 编 2 队）会不会把 2 号的兵编进去。
- S10d：队友的钱算得准不准：一局快速局里按 2.3 的办法推算 2 号的钱，用游戏的 `NotEnoughMinerals` 和一次 `debug` 全图对比。
- S10e：2 号“战役 AI”还会做什么：被打时会不会自己反击、会不会把我们派出去的农民叫回去（已见过一次）、建筑会不会自己修。
- S10f：第二个声音（OneCore 的康康）能不能不阻塞地播。
- S10g：盟友施法单位的能量看不看得到。
- 代码审计：哪些模块直接读 `BotAI` 或 `unit.orders`，“2 号视角”要改多少。
- **闸门 GT0**：S10c 的结论（Steven 框选时带不带队友的兵，以及抢回能不能看到）；钱的误差在可接受范围内（比如 ±50）；第 9 节的问题都有答案。

**T1 队友自己打一局（还不配合）**
- buddy 地图、配置、2 号视角的快照、队友的租约域和账本、钱和人口的账、从模拟玩家挪出来的大脑，先做一个种族（问题 2）。
- 测试：单测（账、租约域、视角快照、账本拒绝没租约的 2 号单位）；`copilot autotest --fast --mode 2v2 --buddy`；simtest 2v2：模拟玩家扮 Steven，队友对两个 Easy 电脑。
- **闸门 GT1**：队友 4:00 时农民和人口到 build 的目标附近（具体数 T0 后定）；被游戏拒绝的命令很少；`on_step` p95 < 20 ms；simtest 2v2 打两个 Easy 能赢。

**T2 配合**
- 姿态层：会合、增援、一起打、分头打、兵种互补；聊天命令、热键加镜头；Steven 用队友的兵时让开。
- 场景（debug 摆，各自 1 分钟以内）：Steven 家门口被打 → 队友的兵 N 秒内到；Steven 的部队出门 → 队友在路上会合；Steven 喊“守家” → 队友回家；Steven 给队友的兵下命令 → 队友让开、冷却后收回。
- **闸门 GT2**：场景全过；【需人工】Steven 打一局对两个 Medium，说配合有没有用、有没有添乱。

**T3 说话像朋友**
- 队友的声音、文案、频率、和教练合用队列；聊天前缀；画圈和箭头；状态行。
- 测试：单测（队列里教练和队友的优先级、冷却）；`simtest` 里数队友说了几句、有没有和教练抢。
- **闸门 GT3**：【需人工】Steven 打一局，说频率和口吻行不行。

**T4 按水平引导**
- 看水平（历史和实时）、三种带法、赛后几句话。
- **闸门 GT4**：【需人工】Steven 用两种带法各打一局。

**以后（不在这次范围）**：用 Claude 说话（问题 9）；3v3、4v4（还没有 6、8 个出生点的图）；队友给 Steven 钱（游戏允许盟友之间给资源，API 没有这个动作，可能要地图脚本接聊天命令来做，没测）。

## 7. 风险

1. **命令看不到**（2.3）：队友只能靠记账推断单位在干什么。漏记（比如 2 号的战役 AI 把农民叫回去、Steven 动了它的兵）会让它以为单位闲着或在做别的。缓解：用看得到的字段校对（位置、带矿、建筑 `is_active`），租约到期就重新看。
2. **钱看不到**：推算有误差。缓解：`NotEnoughMinerals` 往下修；宁可少算。
3. **副驾已有的行为读 `BotAI`**：给 2 号视角用要改不少地方。T0 的审计会给一个数。
4. **Steven 框选带上队友的兵**：会打乱 Steven 的操作和 auto_group。要 S10c 看了才知道；如果会，可能要关掉 Steven 对队友的控制（地图脚本只给“看”不给“控”是做不到的：控制权是给 1 号这个玩家的，副驾和 Steven 是同一个玩家）。
5. **2 号的战役 AI 还会做的事**：S10e 查。
6. **改地图脚本**：用编辑器重存会丢；SC2 打补丁可能改脚本库。生成器会检查。
7. **性能**：两份“大脑”在一个 `on_step` 里。缓解：队友隔步跑、缓存。
8. **聊天里的名字**：队友的话以 Steven 的名字出现（2.5）。

## 8. 跟设计文档的关系

设计第 12 节闸门 G0 写过：“S2 失败 → 改走方案 B（2v2 共享控制）”。S2 通过了，那时没走；这次“共享控制”换了个用处：不是让 Steven 和 bot 共用一方，而是让我们的队友用 2 号的基地和钱。真的开工时，按守则 9 在 `docs/progress.md` 记偏差（2v2 队友是设计里没有的新功能）。

## 9. Steven 的决定（2026-12-13）

原话："做 B，队友先用神族，默认陪练，不需要支持互相用兵，先不支持指挥队友，队友声音分开，电脑难度可选，我们菜单复用，地图让用户可选，先不做声音风格"。

| 问题 | 决定 | 对设计的影响 |
| --- | --- | --- |
| 1. 方案 | **B** | 按第 5、6 节做；C 不单独做 |
| 2. 队友的种族 | **先做神族** | T1 只做神族的大脑（模拟玩家的神族那一份最先挪过来）；别的种族以后 |
| 3. 默认带法 | **陪练** | `teammate.mode` 默认 `coach`（陪练）；带飞、放手先不做。强弱跟着陪练走：和 Steven 同一个节奏，不替他扛 |
| 4. 互相用兵 | **不需要** | 不做“Steven 用队友的兵”。控制权只能给 1 号整个玩家，Steven 的界面照样能碰到 2 号的兵，所以 S10c 仍要看框选、F2、编队会不会带上；他真的动了队友的兵，队友当作抢回让开（只为安全，不当功能）。队友也从不碰 Steven 的兵（现在就是） |
| 5. 人设 | **先不做声音风格** | 名字、称呼、口吻先不做，用一套中性的默认文案 |
| 6. 指挥队友 | **先不支持** | 4.5 的聊天命令、热键、镜头目标都不做；队友按 4.2 自己判断。T2 只剩“自己判断的配合” |
| 7. 队友和教练 | **声音分开** | 队友有自己的声音（S10f 验证康康；不行就慧慧换语速），和教练共用一个队列、不同时说 |
| 8. 对手和地图 | **电脑难度可选，地图让用户可选，菜单复用** | 开局菜单（start window）和命令行照现在的 2v2 选对手的种族、难度和地图；多一个“盟友：电脑 / 队友”的选项，队友时地图列表只列 buddy 版的队伍图 |
| 9. Claude 说话 | 没单独答；按“先不做声音风格”，先不做 | |
| 10. Steven 碰到队友的兵（S10c 以后补的） | **先避免共同控制** | 原话：“seems I can select all”、“and control them”、“I feel if in this case, it will be like a mess if both I and team mate want control”、“better avoid co-control for now”。地图脚本把 2 号的单位一被 1 号选中就从选择里拿掉（S10h 的 `desel_event`）：Steven 框不住、点不住、命令不了队友的兵，副驾的指令照样到。第 4 行里“他真的动了队友的兵，队友当作抢回让开”就不需要了：2 号的租约域没有“人抢回”这回事 |

下面的章节保留原来的写法作记录；和这张表冲突的地方以这张表为准。

## 10. T0 进展（2026-12-13）

| 项 | 结论 | 证据 |
| --- | --- | --- |
| S10c 框选、F2、编队会不会带上队友的兵【需人工】 | **会**。Steven 实时跑了一次：框选能把队友的狂热者一起选上，也能命令它们（“seems I can select all”、“and control them”）。他的结论是先避免共同控制（第 9 节第 10 行）。这次的日志丢了：打 `!done` 离开以后 burnysc2 还想把调试文字发给游戏，报 “Not in a game”，`result.json` 没写出来；已修（离开前清掉调试文字，日志无论如何都写），`--smoke` 会自己打一次 `!done` 检查这条路 | Steven 的原话；`runs/spikes/s10c-selection-20261213-215810`（空的） |
| S10h 能不能让 Steven 碰不到、副驾照样指挥 | **能：`desel_event`**。四个图各一局（快速、无人，用 API 发和鼠标键盘一样的界面动作：F2、全屏框选、单击狂热者、框选后右键，再由副驾按 tag 发 move）。`pre2`（Steven 看到的那样）：框选带上 6 个狂热者、单击选中 1 个、右键后它们走了 8.9；F2 从来不带。`unsel`（单位设成不能选）：选不上，但副驾的 move 也被拒（NotSupported），不能用。`desel`（每 1/16 秒把它们从 1 号的选择里拿掉）和 `desel_event`（一被 1 号选中就拿掉）：都选不上、右键不动，副驾的 move Success、走了 6 多。用 `desel_event`（事件触发，不轮询）。实时由人来点还没看：`s10c_selection.py --deselect` 可以让 Steven 用同样的五步再看一次 | `runs/spikes/s10h-unselectable-20261213-220326`、`-220458`；`docs/2v2-spikes/s10h_unselectable.py` |
| S10d 队友的钱算不算得准 | **PASS，算得准**。估算 = 50 + 2 号矿区矿点 `mineral_contents` 的减少 − 5 × 带着矿的农民 − 我们用它的单位花掉的。拿游戏核对：估算 70 时 75 的气矿“钱不够”、75 时成功；95 / 100 的水晶塔、395 / 400 的基地也一样；花掉 150（训练 3 个农民）以后 395 / 400 再对一次也一样。两局（2 号有战役 AI、谁都没有 AI）都对。气还没算（这局没造气矿） | `runs/spikes/s10d-ally-state-pre2-20261213-215136`、`-noai-20261213-215201` |
| S10e 2 号的战役 AI 还会做什么 | **会守家**。85 秒在 2 号矿区放 4 只敌方跳虫、14 格外放 1 个闲着的 2 号狂热者：`pre2` 里农民还手（跳虫掉血）、狂热者被派过去；对照局（谁都没有 AI）里跳虫满血、狂热者不动。它不生产、不放星空加速（2 号基地的能量从 50 一直涨，我们放之前没掉过）。闲着的农民会被叫回去采矿（S10b） | 同上 |
| S10f 队友的声音分开 | **PASS**。Windows PowerShell 5.1 经 WinRT（`Windows.Media.SpeechSynthesis`）能用 OneCore 的康康：两小句的中文（“我先开矿，你帮我看着点前面。两分半一起推。”）0.37 秒合成出 5.56 秒的 WAV，两句之间有停顿。文字要像教练一样经环境变量传（脚本文件没有 BOM 时中文会被当成 cp1252 读坏，第一次就是这样）。只写了 WAV，没放出声音；播放可以在同一个 PowerShell 进程里用 `System.Media.SoundPlayer` | `docs/2v2-spikes/s10f_voice.ps1`；做 T3 时放进 `copilot/coach/voice.py` |
| S10g 盟友的能量 | **PASS**。2 号基地的能量看得到（50 → 85.4），我们对它放的星空加速 Success，能量掉 50，buff `CHRONOBOOSTENERGYCOST` 看得到 | 同 S10d |
| 代码审计：“2 号视角”要改多少 | 见下面 | |

**代码审计的要点**（子代理读的代码，行号是 671d0db 时的）
- `Snapshot` 的类型不用改：只有 `loop`、`step`、`time`、`own` 是必填的，不检查单位是谁的。2 号的单位用 `view(u, True)` 造（这样 buff、带矿都在），再把账本记的命令填进去。`allies` 换成 Steven 的单位；`base`、敌人的起点、科技、人口、钱换成 2 号的。
- 账本：`CommandLedger.issue` 只看租约，但 `BurnySink.send` 遇到不是自己的单位就不发（`copilot/lease/ledger.py:560`，`not unit.is_mine`），要放行 2 号的单位。每个玩家一套 LeaseManager 和账本。
- 直接读 `BotAI` 的：放置建筑那条路（`macro/placement.py`、`races/protoss_placement.py`、`protoss_supply.py`、`protoss_warpgates.py`、`protoss_chrono.py`）全接在 1 号的建筑、起点、电力上。
- 靠单位命令的地方很多（idle_worker、auto_supply、auto_gas、auto_step、cast.py 的“正在施法”、教练）；靠 `assigned_harvesters` 的（auto_gas、auto_worker、idle_worker）对 2 号都看不到。IntentDetector 的信号 B 对 2 号要关掉，只用信号 A。
- 估计：躲技能、拉散、残血后撤、神族的护盾和能量转移基本不用改；闪回、自动参战、施法类、auto_worker 小改；auto_supply、auto_step、auto_gas、idle_worker、神族的星空加速、折跃门、补电要大改。

**据此对 T1 的建议**（不改 Steven 定的东西，只是做法）：队友的运营（农民、补给、气、建筑、生产、星空加速）在 `copilot/teammate/` 里为神族单独写，用 2 号视角的快照和自己记的账（命令、钱、矿上的农民数），参考 simtest 神族的那一份；不把副驾现有的运营行为都改成“哪个玩家都能用”。微操里“基本不用改”的那几个直接复用。这样 T1 不动给 Steven 用的那些行为，1v1 不受影响。

**闸门 GT0 的三条**：S10c 有结论了（会带上，Steven 定了避免共同控制，S10h 找到了办法）；钱算得准（S10d，误差 0）；第 9 节的问题都有答案。我认为 GT0 过了，等 Steven 确认；他要是想先亲手试一下 `desel_event`，跑 `s10c_selection.py --deselect`（约 5 分钟）。S10e 的“战役 AI 会守家”先接受：队友自己守家时它会帮倒忙还是帮忙，T1 的测试里看；有没有办法关掉，T1 里再找。

**对 T1 的影响**：buddy 图的脚本多一段 `desel_event` 触发器（`copilot/team_maps.py` 生成，和 `pre2` 的两处改动放一起）；2 号的租约域不用 IntentDetector 去认“人的命令”，`state.actions` 里提到 2 号单位的命令只会是副驾自己的。

## 11. T1 进展（2026-12-13）

Steven 说“进 T1”。做完了，在分支 `claude/2v2-teammate`（没合进 master）。详情、偏差 256–263、证据在 `docs/progress.md` 的“2v2 队友 T1”。

- 怎么用：`uv run copilot play --teammate --vs zerg --difficulty Easy`（`simtest`、`autotest` 也有 `--teammate`）。地图要先生成队友版：`uv run copilot maps make-team Flat64 2v2 --teammate`；Flat64 和 8 张天梯 2v2 图已经生成。
- 队友是神族，单矿三门再开矿，狂热者和追猎者 1:2，自己守家（也守 Steven 的家）、兵够了去打。屏幕左边一行 `MATE: ...`。还不配合、不引导、不说话（T2–T4）。
- 和上面写的做法不一样的：没有“2 号视角的快照”，队友直接读观测再加自己的账（偏差 256）；租约域是 2 号的全部单位，没有人抢回，因为 Steven 选不上它们（偏差 257）；名字是 `--teammate` 不是 `--buddy`（偏差 258）；T1 不用折跃门，也没复用微操（偏差 259）。
- 新 spike S10i：放置查询填 2 号的农民就按 2 号的电力算；要求资源的查询比的却是 1 号的钱，所以钱只能靠推算（`docs/spike-results.md`）。
- **闸门 GT1**：simtest 2v2（模拟玩家扮 Steven）对两个 Easy：Flat64 对虫族胜（6:43），Yellowjacket 对人族胜（7:23）；4:00 时队友 22–24 个探机、36–37 人口（这个 build 的目标是满一个基地，22 个）；三局一共被游戏拒了 1 个命令；实时 on_step p95 7.6 ms。我认为过了，**等 Steven 确认 4:00 的数**（比真人的神族少，单矿三门的缘故）。
- 要 Steven 做的：亲手打一局 `uv run copilot play --teammate --vs zerg --difficulty Easy`，看屏幕上、选兵、队友的打法有没有别扭的地方；定 GT1 的数；决定合不合进 master、开局窗口里要不要先加“盟友：电脑 / 队友”。
