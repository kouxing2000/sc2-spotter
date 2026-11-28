# SC2 Copilot — 设计文档

Nov 20, 2026 · @Steven Li

## 1. 概述

SC2 Copilot 是一个在 Mac 上本地运行的星际争霸 II 副驾驶：人和 bot 同时控制同一方（方案 A），bot 只在触发条件出现时**短暂租用单个兵**做细微操作，做完立刻归还，人一下命令 bot 就退出。另外提供语音提示下一步该做什么。

**目标（v1）**

- 单兵级微操：躲技能（闪电、腐蚀胆汁等）、陆战队躲毒爆、残血后撤、追猎闪回。
- 每次接管时间短（默认 ≤ 1.5 秒），结束后恢复兵原来的命令。
- 人类永远优先：任何人类命令都会立即终止对该兵的接管。
- 被接管的兵在游戏画面里有可见标记。
- 中文语音提示：卡人口、建筑空闲、build order 到点、技能能量可用。
- 每局记录日志，用于调参（重点看“人类抢回率”）。

**非目标（v1 不做）**

- 天梯 / Battle.net 对战。只在 python-sc2 启动的本地对电脑局里用。
- 宏观自动化（自动造农民、自动造建筑）。人自己运营，bot 只提醒。
  - 2026-11-22 Steven 改了这一条：Phase 2 加三个可以开关的自动运营行为：空闲农民去采矿、SCV 自动修理、自动造补给站，见第 12 节 Phase 2 和 `docs/progress.md` 偏差第 36 条。
  - 它们和微操行为一样，经租约和 `CommandLedger` 下指令，“没有租约就不下指令”仍然成立。
  - 自动造农民、按 build order 自动造建筑仍然不做。
  - 2026-11-27 Steven 又改了这一条，加一个可以开关的“补上漏掉的 build 步骤”：
    - 他的原话："如果我听不到，可不可以让他自己给我造一个？"，选的是“加，可开关”。
    - 默认关。打开以后，build 当前这一步落后超过一段时间、钱也够、前置条件满足，副驾替他造这一步，并说一句“帮你造了某某”。
    - 只造 build 里当前这一步，不自己决定造别的。
    - 和别的行为一样，经租约和 `CommandLedger` 下指令。
    - 自动造农民在这以前已经加了（`auto_worker`）。
- 截屏识别、读内存、模拟键鼠。所有状态和指令都走 Blizzard 官方 bot API。
- 机器学习训练。

**核心设计：租约（Lease）**

bot 对单位的控制权以“租约”形式存在：触发 → 获取租约并记下兵原来的命令 → 每帧下微操指令 → 条件解除 / 超时 / 人类抢回 → 恢复原命令 → 冷却期内不再接管。没有租约的单位，bot 一条命令都不下。这条规则是整个系统的不变量。

## 2. 环境与依赖

直接用 burnysc2（python-sc2 的维护版），v1 不引入 ares-sc2：ares 的管理器默认 bot 拥有全部单位，和租约模型冲突，而且依赖 git submodule + poetry + cython，增加复杂度。ares 和 SC2\_PiGBot 的微操代码只作算法参考。

| 项 | 要求 | 备注 |
| --- | --- | --- |
| 系统 | macOS（Steven 的 Mac） | Apple Silicon 或 Intel 都要在 Phase 0 实测 |
| 游戏 | StarCraft II，Battle.net 客户端安装，免费版即可 | 默认路径 `/Applications/StarCraft II`，可用 `SC2PATH` 覆盖 |
| 地图 | Blizzard API 地图包（[s2client-proto](https://github.com/Blizzard/s2client-proto#map-packs)，压缩包密码 `iagreetotheeula`） | 放进 `/Applications/StarCraft II/Maps/`；开发用 `Simple64`，实战用天梯图 |
| Python | 3.12（burnysc2 要求 ≥ 3.10） | 用 `uv` 管理虚拟环境 |
| 核心库 | `burnysc2` | [BurnySc2/python-sc2](https://github.com/BurnySc2/python-sc2)；枚举名以安装版本的 `sc2.ids` 为准 |
| 热键 | `pynput` | 需在「系统设置 → 隐私与安全 → 输入监控 / 辅助功能」给终端授权 |
| 语音 | macOS 自带 `say` | 中文用 `say -v Tingting`；不需要额外包 |
| 配置 | `pyyaml`、`pydantic` | 配置校验 |
| LLM（Phase 4，可选） | `anthropic` SDK，环境变量 `ANTHROPIC_API_KEY` | 默认模型 `claude-haiku-5-5`（低延迟），可配置 |
| 测试 | `pytest`、`ruff`、`mypy` | 租约逻辑全部可离线单测 |

运行模式固定为 `run_game(..., realtime=True)`：游戏以正常速度进行，bot 的 `on_step` 尽可能频繁被调用。只在本地、离线、对 `Computer` 的局里运行。

## 3. 架构与 on\_step 流水线

整个系统是一个 `CopilotBot(BotAI)`，所有模块在 `on_step` 里按固定顺序运行。顺序保证“人类抢回”先于“新的接管”被处理。

每次 `on_step`：

1. **Snapshot**：从 `self` 构建只读快照（己方单位、敌方可见单位、`self.state.effects`、资源、人口、`self.time`、当前 game loop）。后续模块只读快照。
2. **IntentDetector**：找出本帧被人类下过命令的单位 tag，交给 `LeaseManager.human_override(tags)`。
3. **Controls**：读热键队列和聊天命令，更新开关状态（总开关、各行为开关）。
4. **LeaseManager.tick**：处理超时、单位死亡、行为完成，释放并恢复命令。
5. **Behaviors.find\_triggers**：按优先级遍历已启用的行为，生成 `LeaseRequest`，由 `LeaseManager.try_acquire` 审核。
6. **Behaviors.step**：对每个活跃租约生成一条指令，经 `CommandLedger` 发出并记账。
7. **Coach.tick**：限频（约每 0.5 秒一次），把提醒放进语音队列。
8. **Overlay.draw**：用 debug draw 在游戏里标出被接管的兵和状态栏。
9. **Telemetry**：事件写入内存缓冲，由后台线程写 JSONL。

**性能预算**：步骤 1–6 典型情况 < 10 ms，整个 `on_step` < 20 ms。语音（`say` 子进程）、日志写盘、LLM 请求必须异步，绝不阻塞 `on_step`。躲技能的目标反应时间为从威胁出现在观测中到发出指令 < 150 ms。

**关键设置**：`self.raw_affects_selection = False`（显式设置），确保 bot 的指令不会改变人类当前的选中状态。raw 指令也不影响人类的编队。

## 4. 租约管理器（LeaseManager）

LeaseManager 是唯一有权决定“bot 能不能碰这个兵”的模块，它是纯 Python，不依赖 SC2，可以完全离线单测。每个单位 tag 同一时刻只处于一个状态。

**数据模型**

```python
@dataclass
class OrderSnapshot:          # 接管前单位的命令，用于归还时恢复
    ability_id: int | None    # None = 空闲
    target_tag: int | None
    target_point: tuple[float, float] | None

@dataclass
class Lease:
    tag: int
    behavior: str             # 行为 id，如 "effect_dodge"
    priority: int
    start_loop: int
    max_loops: int            # 由 max_duration_s * 22.4 换算
    prior: OrderSnapshot
    restore: str              # "prior" | "idle" | "hold"
    last_issued: IssuedCommand | None

class EndReason(Enum):
    DONE, TIMEOUT, HUMAN_OVERRIDE, UNIT_DIED, DISABLED, PREEMPTED
```

**状态**：`FREE` → `LEASED` → `COOLDOWN` → `FREE`。人类抢回时进入更长的 `HUMAN_COOLDOWN`。

&#91;embedded content: 租约状态机 · 4 个状态\]

虚线是唯一例外：躲技能这类紧急行为可以跳过普通冷却，但永远跳不过人类抢回后的冷却。

**获取租约（try\_acquire）的审核规则**，按顺序判断，任一不满足即拒绝：

1. 总开关和该行为的开关都打开。
2. 单位不在 `HUMAN_COOLDOWN`（默认 3.0 秒）。
3. 单位不在 `COOLDOWN`（默认 1.0 秒），除非请求标为 `emergency`（仅躲技能可用）。
4. 距离人类上次对该单位下命令已超过该行为的 `min_human_quiet_ms`（躲技能 0，其他默认 400）。
5. 当前活跃租约数 < `max_concurrent`（默认 12），且 < 军队单位数 × `max_fraction`（默认 0.4）。防止 bot 接管整支军队。
6. 若单位已被其他行为租用：新请求优先级更高则抢占（旧租约以 `PREEMPTED` 结束，不恢复命令，直接转给新租约，并继承它的 `prior`），否则拒绝。

通过时记下 `prior = OrderSnapshot(unit.orders[0])`（无命令则为空闲）。

**结束条件（tick）**：行为的 `done()` 为真、超过 `max_loops`、单位死亡、行为被关闭、或人类抢回。人类抢回在同一帧内优先处理，且**不恢复命令**（人类刚下的命令就是最新意图）。

**恢复策略（restore）**，由行为配置：

| 策略 | 动作 | 适用 |
| --- | --- | --- |
| `prior` | 重发接管前的命令（同 ability + 同目标）。目标单位已不存在 → 改为 attack-move 到其最后位置；原本空闲 → 不发指令 | 躲技能、躲毒爆 |
| `idle` | 发 `STOP`，就地待命 | 残血后撤（不能又送回去死） |
| `hold` | 发 `HOLDPOSITION` | 可选 |

**永不违反的不变量**（写成单测）：

- 没有活跃租约的单位，`CommandLedger` 拒绝为其发任何指令（恢复指令是租约结束前的最后一条）。
- 人类抢回后同一帧内，该单位不会再收到 bot 的任何指令，包括恢复指令。
- 任何租约的时长不超过其 `max_loops`。

## 5. 人类意图检测（IntentDetector）

“人一下命令 bot 就退出”取决于能否可靠地识别人类命令。采用两层信号，Phase 0 的 S3 决定主信号是哪一个。

**S3 结论（2026-11-22，Windows，SC2 5.0.17.98745，burnysc2 7.3.0）：(a) 人类命令可见，并且带 `unit_tags`。信号 A 是主信号。** 证据见 `docs/spike-results.md` 的 S3 小节。

- 测过的人类命令都以 `action_raw.unit_command` 出现，并带被命令单位的 tag：右键（`SMART`）、`STOP_STOP`、造农民、`ATTACK_ATTACK`、造建筑。
  - 先按编队键调出编队再右键，指令里带的是编队里每个单位的 tag。
  - Shift 排队的指令 `queue_command=True`。
  - 没有出现不带 tags 的人类命令。所以下面“用 `is_selected` 补全”那一条不需要实现。
- 选中和调出编队本身不产生任何 action（观测里没有 `action_ui`）。这符合“仅选中不算抢回”。
- bot 自己的 raw 指令会出现在下一次观测的 actions 里：同一个 tag、同一个 ability、同一个目标，`game_loop` 字段等于发指令的那个 loop。所以 `CommandLedger` 过滤是必需的。
  - 匹配时要用 bot 实际发出的 ability：例如 burnysc2 的 `move` 发的是 `MOVE_MOVE`，人类右键是 `SMART`。
  - 用 action 自带的 `game_loop` 和 ledger 记的发出 loop 对比，比用“最近 N 帧”更准。
- 每条 action 带 `game_loop`，人类命令在发出后的下一次观测里就能看到（实测：877 发出，880 看到）。

**信号 A（首选）：观测里的 actions**

SC2 API 的 `ResponseObservation.actions` 是“本玩家自上次观测以来执行的动作”，burnysc2 解析为 `self.state.actions` / `self.state.actions_unit_commands`（含 `exact_id`、`unit_tags`、目标）。如果人类在界面上下的命令也出现在这里，就是最干净的抢回信号。

- 这个列表可能同时包含 bot 自己发的 raw 指令。用 `CommandLedger` 过滤：与 bot 在最近 N 帧（默认 8）内发出的（tag, ability, 目标）匹配的动作视为 bot 自己的，丢弃。
- 人类动作可能不带 `unit_tags`（UI 动作作用于“当前选中”）。这种情况下用 `unit.is_selected` 补全：本帧所有被选中的单位都视为被人类下了命令。
- 仅选中、未下命令，不算抢回（人类常常全选军队，否则 bot 永远接管不到任何兵）。

**信号 B（兜底）：命令差异检测**

对每个活跃租约，比较 `unit.orders[0]` 与 `lease.last_issued`：

- ability 不同，或目标 tag 不同，或目标点偏差 > 0.75 → 视为人类抢回。
- 单位变为空闲：若 `last_issued` 是 move 且单位已到达目标点 0.5 以内 → 正常完成；否则视为人类发了 stop。
- 指令发出后开头 2 帧内不做判断（等待指令在观测里生效）。

信号 B 只能发现“已租用单位”的抢回。对未租用单位，用它的命令变化更新 `last_human_command_loop`，供审核规则 4（`min_human_quiet_ms`）使用。

**输出**：`IntentDetector.detect(snapshot) -> set[int]`（本帧被人类命令的 tag），并更新每个 tag 的 `last_human_command_loop`。两个信号都实现，取并集。

## 6. 微操行为规格

每个行为是一个插件，只描述“何时触发、每帧做什么、何时结束”，不自己发指令、不管租约。v1 先做 4 个，按种族无关程度排序。

```python
class Behavior(Protocol):
    id: str
    priority: int                 # 越大越优先
    emergency: bool               # 是否可无视 COOLDOWN
    max_duration_s: float
    min_human_quiet_ms: int
    restore: str                  # "prior" | "idle" | "hold"
    def find_triggers(self, snap: Snapshot) -> list[LeaseRequest]: ...
    def step(self, unit: Unit, lease: Lease, snap: Snapshot) -> Command | None: ...
    def done(self, unit: Unit, lease: Lease, snap: Snapshot) -> bool: ...
```

| 行为 id | 适用单位 | 触发 | 每帧动作 | 结束 | 优先级 / 最长 / 恢复 |
| --- | --- | --- | --- | --- | --- |
| `effect_dodge` | 所有己方地面非建筑单位 | 单位在敌方危险效果半径 + 单位半径 + 0.5 内 | 沿“远离效果中心”方向 move 到安全点 | 已在所有危险区外 + 0.5 | 100（emergency）/ 1.5 秒 / prior |
| `baneling_split` | 陆战队、劫掠者等小型生物单位 | 敌方 BANELING 在 4.0 以内且朝本单位靠近 | move 离开最近毒爆，叠加与邻近己方单位的排斥向量（拉散） | 5.0 内无毒爆 | 90 / 1.2 秒 / prior |
| `low_hp_retreat` | 远程单位（`ground_range ≥ 4`） | `health_percentage < 0.35` 且有敌人在其射程 + 1 内 | move 向己方军队重心后方（或最近医疗艇） | 周围无威胁（敌方射程 + 2 外） | 50 / 2.0 秒 / idle |
| `blink_back` | 追猎者（需闪烁科技） | 护盾 = 0 且 `health_percentage < 0.5` 且闪烁可用 | 一次 `EFFECT_BLINK_STALKER` 向后 8 距离 | 下完指令后下一帧 | 80 / 0.3 秒 / idle |

**实现细节**

- **安全点计算**：从“远离威胁”的方向开始，用 `self.in_pathing_grid(pos)` 检查；不可通行则依次尝试 ±30°、±60°、±90°。都不行则放弃这次请求。公共函数放在 `micro/geometry.py`。
- **危险效果表**放在配置里（`effect_id` → 半径）。初始列表：闪电（psionic storm）、腐蚀胆汁（corrosive bile）、核弹点（nuke）、潜伏者地刺。枚举名必须从已安装的 `sc2.ids.effect_id.EffectId` 里查，禁止凭记忆写。破坏者的净化新星是单位不是 effect，留到 v2。
- **敌方单位按列表配置**：毒爆类威胁单位（BANELING 等）也在配置里，不硬编码。
- **闪烁冷却**：不要每帧调 `get_available_abilities`（异步且慢）。以 `self.already_pending_upgrade(UpgradeId.BLINKTECH) == 1` 判定科技，用本地 `{tag: 可用 loop}` 追踪冷却；冷却时长在实现时查证后写进配置。
- **v2 候选（默认关闭）**：风筝（stutter-step）、独立恒星拉开、对破坏者新星的躲闪。风筝与人类操作冲突最大，必须在抢回率数据支持下才开启。

## 7. 控制面：热键、聊天命令、游戏内标注

人类必须能在不离开游戏的情况下开关 bot，并且一眼看出哪些兵正被接管。热键和聊天命令两套都做，聊天命令是保底。

**热键（`control/hotkeys.py`，pynput 全局监听）**

| 动作 | 默认键 | 说明 |
| --- | --- | --- |
| 总开关（kill switch） | `mouse5`（鼠标侧键） | 关闭时立即结束所有租约（`DISABLED`，按各自策略恢复），并语音播报“副驾关闭” |
| 切换躲技能 / 拉散 / 后撤 / 闪烁 | `F13`–`F16` | 外接键盘有这些键；没有则在配置里改 |
| 语音静音 | `mouse4` | 只关语音，不影响微操 |

热键线程只往线程安全队列里放事件，`on_step` 的 Controls 步骤消费队列。默认键必须在 Phase 0 验证不与 SC2 自身热键冲突。所有键位在 `config/default.yaml` 里可改。

**聊天命令（`control/chat.py`）**

游戏里按 Enter 输入，bot 从 `self.state.chat` 读取。只接受以 `!` 开头的消息：

- `!on` / `!off`：总开关
- `!dodge on|off`、`!split on|off`、`!retreat on|off`、`!blink on|off`
- `!voice on|off`
- `!status`：语音播报当前开关状态

**游戏内标注（`overlay/draw.py`）**

用 python-sc2 的 debug draw，每帧画：

- 每个被租用的单位：`debug_sphere_out` 圆圈，颜色按行为区分；`debug_text_world` 小标签（如“AI·躲”“AI·散”）。
- 屏幕左上角状态行（`debug_text_screen`）：`Copilot ON | 躲✓ 散✓ 撤✗ 闪✓ | 接管 2`。
- 配置项 `overlay.enabled` 可关闭。

若 Phase 0 发现 debug draw 在 realtime 模式下不可见，则改为本地网页状态页（`http://127.0.0.1:8765`，放第二屏幕）。

## 8. 语音教练与 build order

教练只说话不动手：规则引擎每 0.5 秒评估一次快照，把提醒放进带优先级和冷却的语音队列。因为 bot 就是人类这一方，资源、人口、生产队列都是精确值。

**语音输出（`coach/voice.py`）**

- `subprocess.Popen(["say", "-v", voice, "-r", rate, text])`，非阻塞。默认 `voice=Tingting`，`rate=220`。
- 同时只播一句。新消息优先级更高时终止当前 `say` 进程并替换；否则排队，队列上限 3 条，超出丢最旧的低优先级。
- 每条规则有独立冷却；全局最小间隔 2.5 秒，避免啰嗦。
- 微操事件默认不播报（太频繁），只播开关状态变化。

**规则（`coach/rules.py`）**

| 规则 id | 条件 | 播报示例 | 冷却 |
| --- | --- | --- | --- |
| `supply_soon` | `supply_left ≤ 预警值`（早期 3，中期 6，按 `supply_cap` 分段），且没有人口建筑在建，且 `supply_cap < 200` | “快卡人口了” | 8 秒 |
| `supply_blocked` | `supply_left == 0` 且 `supply_cap < 200` | “卡人口！” | 5 秒 |
| `idle_production` | 有生产建筑空闲超过 3 秒且资源够造最便宜的兵 | “兵营空闲” | 10 秒 |
| `worker_idle` | 主城空闲且农民数 < 目标（默认每矿 16 + 每气 3，上限 70） | “补农民” | 10 秒 |
| `bank_minerals` | `minerals > 600`（可配置）持续 5 秒 | “晶矿多了，花钱” | 15 秒 |
| `energy_ready` | 轨道指挥部 / 皇后 / 结晶的能量 ≥ 50（种族相关） | “可以扔矿骡”“注卵”“星空加速” | 12 秒 |
| `build_next` | build order 下一步距到点 ≤ 2 人口或 ≤ 10 秒 | “下一步：兵营” | 每步一次 |
| `build_behind` | build order 当前步已落后 > 15 秒 | “落后了：该造气矿” | 20 秒 |

优先级：`supply_blocked` > `build_behind` > `supply_soon` > 其余。所有文案放在 `config/messages.zh.yaml`，支持英文切换。

**build order 格式（`builds/*.yaml`）**

```yaml
name: "人族 2-1-1 标准开局"
race: terran
steps:
  - { supply: 14, item: SUPPLYDEPOT,  say: "补给站" }
  - { supply: 16, item: BARRACKS,     say: "兵营" }
  - { supply: 16, item: REFINERY,     say: "气矿" }
  - { supply: 19, item: ORBITALCOMMAND, say: "升轨道" }
  - { time: "1:45", item: COMMANDCENTER, say: "开分矿" }
```

- 每步用 `supply` 或 `time`（游戏时间）触发，`item` 必须是 `UnitTypeId` / `UpgradeId` 的合法名字，加载时校验，名字不对直接报错。
- 完成判定：该类型的建筑数 + `already_pending` 达到本步要求的累计数量。
- 步骤数据是示例，实际 build 由 Steven 提供或确认。
- 启动参数 `--build builds/xxx.yaml` 选择，不选则只跑通用规则。

## 9. LLM 战略层（可选，Phase 4）

LLM 只给慢速的战略建议，绝不参与微操或下指令。默认关闭（`strategist.enabled: false`）。

- **频率**：每 45 秒一次（可配置），开局前 2 分钟不请求。
- **运行方式**：独立 asyncio 任务或线程，异步调用 Anthropic Messages API。超时 8 秒；超时或返回时已有更新的请求，则丢弃结果。
- **输入摘要**（JSON，约 300 tokens）：游戏时间、人口 / 上限、晶矿 / 气、农民数、基地数、己方军队构成、已知敌方单位类型（本局见过的记忆）、科技状态、最近 3 条教练提醒。
- **输出要求**：system prompt 要求只回一句中文，≤ 20 字，可直接播报（如“对面很久没出现，防隐形，造个导弹塔”）。以最低优先级进语音队列。
- **模型**：`strategist.model`，默认 `claude-haiku-5-5`。API key 只从环境变量读，不写进代码或配置文件。
- **赛后复盘**（可选）：对局结束后，把 telemetry 摘要（提醒次数、卡人口总时长、build 落后程度、各行为接管与抢回次数）发给 Claude，生成 `reports/<game>.md`。

## 10. 配置、日志、测试

**配置（`config/default.yaml`，pydantic 校验，启动时可用 `--config` 覆盖）**

```yaml
game:
  race: terran            # 人类这一方的种族
  opponent: { race: zerg, difficulty: Medium }
  map: Simple64
  save_replays: true
lease:
  max_concurrent: 12
  max_fraction: 0.4
  cooldown_s: 1.0
  human_cooldown_s: 3.0
  ledger_match_loops: 8
behaviors:
  effect_dodge:    { enabled: true,  priority: 100, max_duration_s: 1.5, restore: prior }
  baneling_split:  { enabled: true,  priority: 90,  max_duration_s: 1.2, restore: prior }
  low_hp_retreat:  { enabled: true,  priority: 50,  max_duration_s: 2.0, restore: idle, hp_threshold: 0.35 }
  blink_back:      { enabled: true,  priority: 80,  max_duration_s: 0.3, restore: idle }
threats:
  effects: {}             # effect 名 → 半径，实现时从 sc2.ids 查证后填
hotkeys: { master: mouse5, mute: mouse4, dodge: f13, split: f14, retreat: f15, blink: f16 }
voice: { enabled: true, voice: Tingting, rate: 220, min_gap_s: 2.5, lang: zh }
overlay: { enabled: true }
strategist: { enabled: false, model: claude-haiku-5-5, interval_s: 45 }
```

**日志（`telemetry/`）**

- 每局一个目录 `runs/<YYYYMMDD-HHMMSS>/`：`events.jsonl`、`replay.SC2Replay`、`config.snapshot.yaml`。
- 租约事件：`{loop, tag, unit_type, behavior, event: acquire|release, reason, duration_loops}`。
- 教练事件：`{loop, rule, text, spoken: bool}`。
- 性能：每 100 帧记一次 `on_step` 耗时的 p50 / p95 / max。
- 赛后在终端打印摘要：各行为接管次数、`HUMAN_OVERRIDE` 占比（抢回率）、平均接管时长、`on_step` p95。抢回率 > 30% 的行为说明它在干扰人类，需要调参。

**测试**

- **单元测试（无需 SC2）**：`LeaseManager`、`IntentDetector` 的差异检测、`CommandLedger` 过滤、各行为的 `find_triggers` / `done`、几何函数、build YAML 加载。用 `tests/fakes.py` 里的假 Unit / Snapshot。第 4 节的三条不变量必须有对应测试。
- **场景测试（需要 SC2，可无人值守）**：`copilot scenario <name>` 用 `self.client.debug_create_unit` 在 Simple64 上布置局面，`realtime=False` 跑快速版。
  - `banelings`：10 个陆战队 vs 4 个冲过来的毒爆。验收：存活陆战队数显著高于关闭行为的对照组（各跑 5 次取平均）。
  - `storm`：用 debug 生成敌方高阶圣堂武士并对己方单位施放闪电。验收：触发后 4 帧内发出躲闪指令。
  - `lowhp`：半血追猎 / 陆战队被敌人攻击。验收：触发后撤，且租约在 `max_duration_s` 内结束。
- **人工测试（需要 Steven 在键盘前）**：验证抢回、热键、聊天命令、语音。每项验证步骤写进 `docs/manual-test.md`。

## 11. 项目结构

仓库名 `sc2-copilot`，用 `uv` 管理，入口命令 `copilot`（`[project.scripts]`）。

```text
sc2-copilot/
├─ pyproject.toml
├─ README.md                 # 安装、地图、权限设置、运行命令
├─ CLAUDE.md                 # 指向本设计文档 + 第 13 节守则
├─ config/
│  ├─ default.yaml
│  └─ messages.zh.yaml       # 语音文案
├─ builds/
│  └─ terran_211.yaml
├─ copilot/
│  ├─ main.py                # CLI：play / scenario / spike
│  ├─ bot.py                 # CopilotBot(BotAI)，只做编排（第 3 节流水线）
│  ├─ config.py              # pydantic 模型
│  ├─ snapshot.py
│  ├─ lease/
│  │  ├─ models.py           # Lease, OrderSnapshot, EndReason
│  │  ├─ manager.py          # LeaseManager（纯 Python）
│  │  └─ ledger.py           # CommandLedger：唯一发指令入口
│  ├─ intent/detector.py
│  ├─ micro/
│  │  ├─ base.py             # Behavior 协议、LeaseRequest、Command
│  │  ├─ registry.py
│  │  ├─ geometry.py         # 安全点、排斥向量、可通行检查
│  │  └─ behaviors/
│  │     ├─ effect_dodge.py
│  │     ├─ baneling_split.py
│  │     ├─ low_hp_retreat.py
│  │     └─ blink_back.py
│  ├─ coach/
│  │  ├─ rules.py
│  │  ├─ build_tracker.py
│  │  └─ voice.py
│  ├─ control/
│  │  ├─ hotkeys.py
│  │  └─ chat.py
│  ├─ overlay/draw.py
│  ├─ strategist/llm.py
│  └─ telemetry/log.py
├─ scenarios/                # 场景定义（debug 布置）
├─ spikes/                   # Phase 0 独立脚本，每个验证一个假设
├─ docs/
│  ├─ spike-results.md
│  └─ manual-test.md
├─ runs/                     # .gitignore
└─ tests/
   ├─ fakes.py
   └─ test_*.py
```

**CLI**

```bash
uv run copilot play --race terran --vs zerg --difficulty Medium --map Simple64 [--build builds/terran_211.yaml]
uv run copilot scenario banelings [--compare]   # --compare：同场景开关行为各跑 5 次
uv run copilot spike s3                         # 运行 Phase 0 某个验证脚本
```

## 12. 分阶段执行计划与验收标准

五个阶段顺序执行，每个阶段末尾有闸门：验收不过不进入下一阶段。标注 【需人工】 的步骤需要 Steven 在 Mac 前操作游戏，Claude Code 在此处停下、说明要做什么、等待结果。

### Phase 0 — 验证（spikes）

每个 spike 是 `spikes/` 下一个独立脚本，结果写入 `docs/spike-results.md`（结论、证据、日志片段）。

- [ ] **S1 环境**：安装依赖；在 Simple64 上 `Bot(Terran) vs Computer(Easy)`，`realtime=True`，每 5 秒打印人口和资源。通过：游戏窗口打开并运行 60 秒无报错。
- [ ] **S2 共控【需人工】**：bot 不下任何指令，Steven 在窗口里正常框选、下命令、造农民。然后 bot 每 3 秒让一个指定农民 move 一次。通过：人类操作正常；bot 指令生效；人类的选中和编队不被 bot 改变。
- [ ] **S3 人类动作可见性【需人工】**：60 秒内把 `self.state.actions`、`actions_unit_commands` 和每个单位的 `is_selected` 变化全部写日志。Steven 按脚本提示下若干命令。结论三选一：(a) 人类命令带 unit\_tags 可见；(b) 可见但无 tags，需配合 `is_selected`；(c) 不可见，只用信号 B。同时记录 bot 自己的 raw 指令是否出现在列表中。
- [ ] **S4 标注**：在 realtime 局里画 `debug_sphere_out` / `debug_text_world` / `debug_text_screen`。通过：画面上可见。
- [ ] **S5 聊天【需人工】**：Steven 在游戏里输入 `!test`。通过：`self.state.chat` 读到。
- [ ] **S6 输入与语音【需人工】**：SC2 在前台时 pynput 能收到 `mouse5` / `F13`；这些键不触发 SC2 自身功能；`say -v Tingting` 非阻塞播放且不造成卡顿。
- [ ] **S7 性能**：空载 `on_step` 耗时与每秒调用次数，记录在结果里，作为后续预算基线。

**闸门 G0**：S1–S3 必须有结论。S2 失败 → 停止，向 Steven 报告，改走方案 B（2v2 共享控制），需要他做决定。S3 结论写回第 5 节并更新 IntentDetector 设计。S4–S6 失败按各节写好的备选方案处理，不阻塞。

### Phase 1 — 核心租约 + 一个行为

- [ ] 项目骨架、配置加载、CLI `play`。
- [ ] `Snapshot`、`LeaseManager`、`CommandLedger`、`IntentDetector`（按 S3 结论）。
- [ ] `effect_dodge` 和 `baneling_split`（先做易于用场景重现的那个）。
- [ ] 游戏内标注、telemetry、赛后摘要。
- [ ] 单测覆盖第 4 节三条不变量 + 审核规则 1–6。

**闸门 G1**：`pytest` 全绿；`scenario banelings --compare` 存活数明显优于对照；【需人工】Steven 实打一局，确认“一下命令就抢回”生效，且赛后摘要显示 `on_step` p95 < 20 ms。

### Phase 2 — 其余行为 + 控制面

- [ ] `low_hp_retreat`、`blink_back`，及对应场景。
- [ ] 恢复策略 prior / idle / hold 全部实现并有测试。
- [ ] 热键、聊天命令、kill switch。
- [ ] 三个自动运营行为（Steven 2026-11-22 加，G1 通过后做）：`idle_worker`（空闲农民去最近还有空位的矿上采矿）、`auto_repair`（SCV 自动修理，优先打开 SC2 自带的修理自动施放）、`auto_supply`（快卡人口时租一个采矿农民，在主基地离坡道远的地方造补给站，造完回去采矿）。
  - 每个都经租约和 `CommandLedger` 下指令。
  - 按守则 7，每个都有：配置项（带默认值）、单测、一个场景、ASCII 标签和颜色。
  - 每个都有三档开关：off / remind（只语音提醒，用第 8 节的 `worker_idle`、`supply_soon`、`supply_blocked`）/ auto。默认 auto，这是 Steven 要的。
  - 细节和风险见 `docs/progress.md` 偏差第 36 条。

**闸门 G2**：【需人工】实打 3 局对 Medium/Hard 电脑；kill switch 按下后同一帧内无任何租约；各行为抢回率记录在案，> 30% 的调参或默认关闭。

### Phase 3 — 语音教练

- [ ] `voice.py` 队列、优先级、冷却、静音。
- [ ] 第 8 节全部规则 + build tracker + 一个示例 build。

**闸门 G3**：规则单测全绿；【需人工】实打一局，Steven 确认播报频率可接受、卡人口提醒比实际卡住早至少 5 秒。

### Phase 4 — LLM 战略层（可选）

- [ ] `strategist/llm.py`，异步、超时、丢弃过期结果。
- [ ] 赛后复盘报告。

**闸门 G4**：开启后 `on_step` p95 不增加超过 2 ms；断网时游戏照常进行。

## 13. Claude Code 执行守则与未决问题

把本节原样放进仓库的 `CLAUDE.md`。

**守则**

1. 严格按 Phase 顺序做，闸门不过不往下走。每个 Phase 结束时在 `docs/progress.md` 写一段：做了什么、闸门结果、已知问题。
2. 遇到【需人工】步骤：先把脚本写好、能一条命令启动，再停下，告诉 Steven 要运行什么、在游戏里做什么、观察什么，等他反馈。不要假设结果。
3. 所有 SC2 枚举名（`UnitTypeId`、`AbilityId`、`EffectId`、`UpgradeId`、`BuffId`）必须在已安装的 burnysc2 里用 `grep` 或 Python 实际查证后再写。游戏数值（半径、冷却、射程）优先从 API 的 game data 读（`self.game_data`、`unit.ground_range`），读不到则写进配置并标注“待核实”。
4. 发指令只能经过 `CommandLedger`。任何模块直接调 `unit.move()` 等都是 bug。可以加一个测试 grep 源码，确保 `ledger.py` 之外没有指令调用。
5. `on_step` 里禁止阻塞：不调 `time.sleep`、同步网络请求、同步写大文件、`subprocess.run`。
6. 只在 python-sc2 启动的本地离线局里运行。不读游戏内存、不模拟键鼠、不连 Battle.net。除了往 `Maps/` 放地图，不修改 SC2 安装目录。
7. 新增行为时必须同时加：配置项（默认值）、单测、一个场景、标注颜色和标签。
8. 提交前跑 `ruff check`、`mypy copilot`、`pytest`。
9. 设计与实际 API 冲突时，以 API 为准，在 `docs/progress.md` 里记录偏差和理由，不要静默改变行为。

**未决问题（开工前或 Phase 0 中由 Steven 确认）**

- [x] 主玩种族？文档默认人族，影响默认行为和示例 build。答：人族（按文档默认）。
- [x] Mac 是 Apple Silicon 还是 Intel？有没有鼠标侧键和 F13–F16？没有的话热键换成什么？答：Apple Silicon（M4 Pro）；有侧键鼠标和 F13–F16，热键保持文档默认。
- [x] 第一版微操的优先顺序是否同意（躲技能 → 躲毒爆 → 闪烁 → 后撤）？答：同意。
- [x] 默认每次接管时长（1.2–2.0 秒）和抢回后冷却（3 秒）是否合适？答：同意。
- [x] 语音用普通话（Tingting）还是英文？答：普通话（Tingting）。
- [x] 提供自己常用的 build order，还是先用示例？答：先用示例。
- [x] （Phase 0 补充）StarCraft II 装在哪里？答：外置硬盘，`SC2PATH=/Volumes/Backup/Games/StarCraft II`（Phase 0 准备时仍在下载）；地图放 `$SC2PATH/Maps/`。
