# Phase 0 spike 结果

每个 spike 跑完后，终端会打印 summary，并写出 `runs/spikes/<id>-<时间>/summary.json`。把结论、关键数字和一小段日志抄到对应小节；运行目录不进 git，这份文件就是长期记录。需要人操作的步骤见 `docs/manual-test.md`。

## 环境

第一次运行任意 spike 后填写；数值来自运行目录的 `meta.json` 和 `events.jsonl` 里的 `start` 事件。

| 项 | Mac（2026-11-21，G0 BLOCKED） | Windows（2026-11-22 起） |
| --- | --- | --- |
| 系统 | macOS 27.2.1 | Windows 10 家庭版 22H2（`Windows-10-10.0.19045-SP0`），Boot Camp |
| 机器 | Apple Silicon M4 Pro | MacBookPro15,1：Intel Core i9-8950HK，16 GB，Radeon Pro 560X |
| StarCraft II build（`Base` 号 / `base_build`） | Base98745（5.0.17.98745，来自 `.build.info`）；没进过对局，所以没有 `base_build` | Base98745；API 报告 `game_version` 5.0.17.98745，`base_build` 98745，`data_version` `7360F2797C4A59583C27507DFCCC48C6` |
| SC2 可执行文件架构（`sc2_binary_archs`） | x86_64（经 Rosetta 2 运行） | x86_64（PE 头） |
| `SC2PATH` | `/Volumes/Backup/Games/StarCraft II`（项目默认值） | `C:\Program Files (x86)\StarCraft II`（项目默认值） |
| burnysc2 / pynput / Python | 7.3.0 / 1.8.2 / 3.12.12 | 7.3.0 / 1.8.2 / 3.12.16 |

## 闸门 G0 汇总

**G0 状态：通过（2026-11-22，Windows）**。
- S1、S2、S7 通过；S3 的结论是 (a)，已写回设计文档第 5 节。
- S4 通过，标签改用 ASCII；S5 通过；S6 通过，F13–F16 没测。
- S2 没有失败，不需要改走方案 B。Mac 上的 BLOCKED 记录（2026-11-21）留在 S1 小节，恢复经过见 `docs/progress.md`。

S1–S3 必须有结论。S2 失败时停下，由 Steven 决定是否改走方案 B（2v2 共享控制）。S3 的结论写回设计文档第 5 节。S4–S6 失败时按各节写好的备选方案处理，不阻塞。

| Spike | 结论 | 运行目录 | 日期 |
| --- | --- | --- | --- |
| S1 环境 | Windows：**PASS**。Mac：FAIL，这个 build 开不了 bot API | Windows：`runs/spikes/s1-20261122-093143`；Mac：`runs/spikes/s1-20261121-085850`、`runs/spikes/s1-20261121-090956` | 2026-11-22 / 2026-11-21 |
| S2 共控 | **PASS**：bot 指令生效（17/20），人类的选中和编队没被改变 | `runs/spikes/s2-20261122-093958` | 2026-11-22 |
| S3 人类动作可见性 | **(a)**：人类命令可见并带 `unit_tags`；bot 自己的指令也会出现，要过滤 | `runs/spikes/s3-20261122-095356`（第 1 次 `s3-20261122-094648` 作废） | 2026-11-22 |
| S4 标注 | **PASS**：圆圈和 ASCII 文字可见；含中文或 ✓ 的文字整串不显示，标签改用 ASCII | `runs/spikes/s4-20261122-095944` | 2026-11-22 |
| S5 聊天 | **PASS**：`!test` 和中文都能从 `self.state.chat` 读到 | `runs/spikes/s5-20261122-100627` | 2026-11-22 |
| S6 输入与语音 | **PASS**（F13–F16 未测）：侧键能收到，SC2 不响应它们；中文语音不阻塞、不卡顿 | `runs/spikes/s6-20261122-103053` | 2026-11-22 |
| S7 性能 | **PASS**（测量值见 S7 小节） | `runs/spikes/s7-20261122-093314` | 2026-11-22 |

---

## S1 环境

- 命令：`uv run copilot spike s1`（无人值守，约 1 分钟）
- 通过标准：游戏窗口打开，运行 60 秒游戏时间无报错（summary 里 `verdict: PASS`，`result: Tie`）。

### Windows（2026-11-22）：PASS

- 运行目录 `runs/spikes/s1-20261122-093143`，09:31 从 Claude 桌面版里运行。
- preflight 为 READY，用的是 Windows 布局：`Versions\Base98745\SC2_x64.exe`、`Support64`、`Maps\Melee\Simple64.SC2Map`。
- 09:31:49 客户端 `launched`，09:32:01 `in_game`，大约 12 秒进局。
- 每 5 秒打印一次状态，共 12 次。补给一直是 12/15，晶体矿从 50 涨到 625；S1 的 bot 不造单位，所以这是预期的。
- 结束时 `Result for player 1 - Bot S1Env(Terran): Tie`，存下了 replay，SC2 正常退出（`Status.quit`）。

```text
  result: Tie
  wall_seconds: 83.5
  game_seconds: 59.8
  steps: 334
  error: None
  status_prints: 12
  verdict: PASS
```

- 在 S1 之前，已经确认过 API 本身能用：
  - 端口检查：`RequestPing`、`RequestAvailableMaps`、`RequestQuit` 都有应答。
  - burnysc2 冒烟局：读到 `game_data`，造 SCV 的指令生效。
  - 经过见 `docs/progress.md` 的“Windows 环境准备”。

### Mac（2026-11-21）：FAIL

- 结论：**FAIL，闸门 G0 BLOCKED（2026-11-21）**。这台 Mac 上的 StarCraft II 5.0.17.98745 开不了 bot API：
  - 不是由 Battle.net 启动时，SC2 会以退出码 1 自行退出。
  - 由 Battle.net 带 `-listen` 启动时，游戏能运行，但不打开 API 端口。
  - 项目暂停，恢复计划见 `docs/progress.md`。

**两次 spike 运行**

| 运行目录 | 开始 | `error` | `steps` | `wall_seconds` |
| --- | --- | --- | --- | --- |
| `runs/spikes/s1-20261121-085850` | 08:58 | `TimeoutError: Websocket` | 0 | 180.3 |
| `runs/spikes/s1-20261121-090956` | 09:09 | `TimeoutError: Websocket` | 0 | 180.3 |

- SC2 子进程（pid 18336、34213）启动 1–2 秒后就退出了，留在 spike 进程下成了僵尸进程（`<defunct>`）。burnysc2 7.3 的 `_connect` 不检查子进程是否还活着，于是一直重试到 180 秒才报 `TimeoutError`。
- 第二次运行前，Steven 从 Battle.net 启动游戏进入主菜单后退出，`Variables.txt` 和 `Accounts/` 都已生成。所以“游戏从未正常启动过”不是原因。
- 系统日志里是正常退出（launchservicesd 记 `QUITTING`，WindowServer 记 `Process death`）。没有崩溃报告，没有 abort；同一时段 280 条 deny/sandbox 日志里，没有一条涉及 SC2。
- 每次失败的启动都留下一个 0 字节的 `GameLogs/… SystemInfo.txt`。
  - Steven 09:06 经 Battle.net 的正常启动，`SystemInfo.txt` 有 1835 字节，`Graphics.txt` 记录的参数是 `-sso=1 -launch -uid s2`，父进程是 `/sbin/launchd`。
  - 两次启动的可执行文件、架构（x86_64）和电脑名（带空格）都相同，所以电脑名不是原因。

```text
2026-11-21 09:01:50.405 -08:00 | INFO     | sc2.sc2process:_close_connection:243 - Closing connection at 65325...
2026-11-21 09:01:50.405 -08:00 | ERROR    | sc2.sc2process:_clean:269 - KILLED
  steps: 0
  error: TimeoutError: Websocket
  verdict: FAIL
```

**换启动方式和参数**

- 保留 stderr，按 burnysc2 的参数单独启动一次（09:02，在两次 S1 之间）：2.2 秒后以退出码 1 退出，stdout 和 stderr 都是空的。
- 经 LaunchServices 启动（09:14）：`open -n -a "…/Base98745/SC2.app" --args <burnysc2 的参数>`。SC2（pid 45170，`launchedByLS=1`）约 0.3 秒后退出，端口一直拒绝连接。所以启动方式不是原因。
- 参数排查（09:17）：每次都直接启动可执行文件，保留 stdout 和 stderr，每 1 秒检查一次。8 种组合全部以退出码 1 退出，结束后没有残留进程。

  | 情况 | 参数 | 退出码 | 存活（秒） | API 应答 | stdout / stderr | 新 `SystemInfo.txt` |
  | --- | --- | --- | --- | --- | --- | --- |
  | A | 不带参数 | 1 | 6.6 | （不监听） | 空 / 空 | 0 字节 |
  | B | `-listen 127.0.0.1 -port N` | 1 | ≤1.0 | 无 | 空 / 空 | 0 字节 |
  | C | B + `-dataDir <SC2PATH>` | 1 | ≤1.0 | 无 | 空 / 空 | 0 字节 |
  | D | B + `-tempDir <临时目录>` | 1 | ≤1.0 | 无 | 空 / 空 | 0 字节 |
  | E | B + `-verbose` | 1 | ≤1.0 | 无 | 空 / 空 | 0 字节 |
  | F | burnysc2 的全部参数 | 1 | ≤1.0 | 无 | 空 / 空 | 0 字节 |
  | G | `-launch -uid s2` + `-listen -port N` | 1 | ≤1.0 | 无 | 空 / 空 | 0 字节 |
  | H | `-launch -uid s2`（不监听） | 1 | ≤1.0 | 无 | 空 / 空 | 0 字节 |

  - 8 个进程在系统日志里的表现相同：每个 64 行 SC2 日志，然后是 `Process death`，没有弹窗或 abort。
  - A 是第一次冷启动，写出 `SystemInfo.txt` 之前用了约 6 秒，之后不到 1 秒就退出了。
  - `-sso=1` 没有测试，它需要 Battle.net 提供的登录凭据。

**Battle.net 带 `-listen` 启动（09:26–09:32）**

- Battle.net 的「Additional command line arguments」填的是 `-listen 127.0.0.1 -port 5001 -displayMode 0`。游戏以 `-sso=1 -listen 127.0.0.1 -port 5001 -displayMode 0 -launch -uid s2` 启动了两次（pid 64901、67466），都能正常运行。
- 两个进程都只监听 `127.0.0.1:6119`，它对 `/sws` 返回 HTTP 404，不是 bot API。`lsof` 每 3 秒查一次，09:27–09:32 之间任何进程都没有监听 5001。
- 09:28:31 还有一次启动留下了 0 字节的 `SystemInfo.txt`，按上面的规律是一次失败的启动。来源不明：那段时间 Claude 只在读日志和查端口，没有启动 SC2。8 秒后，09:28:39 的 pid 67466 正常运行。

**可执行文件里没有 bot API**

- 对 `Versions/Base98745/SC2.app/Contents/MacOS/SC2` 跑 `strings -a`，共 841944 行：
  - 下面这些都是 0 次：`SC2APIProtocol`、`sc2api`、`RequestPing`、`ResponseObservation`、`dataDir`、`tempDir`。前四个是 API 的 protobuf 名字，后两个是 API 模式的启动参数。
  - 普通字符串都能读到：`displayMode` 37 次、`websocket` 50 次、`-sso` 3 次，所以文件没有被整体加密或压缩。
  - `listen`、`port`、`ipv6` 只在 `browserDialog` 附近出现，像是游戏内浏览器的设置。
- 监督方的独立检查结果相同：`SC2APIProtocol`、`RequestPing` 都是 0 次，对照词 `StarCraft` 27 次。
- 推断：这个 build 没有编译进 bot API。直接启动后退出、带 `-listen` 也不开端口，都和这个推断一致。

**第三方对照（只读，没有安装或运行其中任何东西）**

- mpsc2 的验证记录 `evidence/2026-11-01/macos-98310-startup.json`（<https://github.com/devindeng94/mpsc2>）：Mac 版 5.0.17.98310 上，9 种直接启动方式都以退出码 1 退出，API 没有起来；代码段里也找不到 `sc2api`、`RequestCreateGame`、`RequestPing` 等标记。这和我们 Base98745 的现象一致。
- <https://github.com/padillac/MacOS-Starcraft-4.10-Init-Crash-Fix>：
  - 它说 5.0.17（Base98310）在 API 模式下“以状态 1 退出且什么都不打印”，作者没有调查原因。
  - 它修的是 4.10 的另一种崩溃：SIGABRT，`libc++abi: __cxa_guard_acquire detected recursive initialization`。我们这边没有这类痕迹：退出码是 1 而不是 SIGABRT，没有崩溃报告，08:58–09:15 的 7777 条相关日志里也没有 `libc++abi` 或 abort。所以它的 dylib 修补不适用。
- 另外：GameLogs 里 09:12:13、09:12:26 有两个 0 字节的 `SystemInfo.txt`（pid 39675、40467），来源不明。那时第二次 S1 还在等超时（09:09:56–09:12:56），但 burnysc2 每次运行只启动一次 SC2，那个进程是 34213；Claude 在那段时间只读日志，没有启动 SC2。

## S2 共控【需人工】

- 命令：`uv run copilot spike s2`（约 2 分钟）
- 通过标准：人类操作正常；bot 指令生效；人类的选中和编队不被 bot 改变。
- 运行：Windows，2026-11-22 09:39，Steven 操作。运行目录 `runs/spikes/s2-20261122-093958`。
  - 游戏时间 105.0 秒，墙钟 127.1 秒，587 步，`error: None`，`result: Tie`。
- 自动检查（summary）：
  - `bot_moves`=20，`bot_moves_effective`=17。
    - 没生效的是前 3 次（loop 1008、1076、1144，游戏时间 0:45–0:51）。3 次之后，`BOT` 农民的指令都还是 `TERRANBUILD_REFINERY`：它正在造精炼厂，bot 的移动指令没有把它打断。
    - 从 loop 1212（0:54）起，17 次全部生效（`order_after: MOVE`）。
  - `selection_changed_during_bot_move_loops`=[1480]。可以用人类当时的操作解释：
    - 选中在 loop 1492 变化，是 bot 下指令后 12 个 loop（约 0.5 秒），换成了另一个单位，不是 `BOT` 农民。
    - Phase B 里人类的选中一共变了 21 次，大约每秒一次，都是 Steven 自己在点选。
  - `bot_unit_became_selected_loops`=[]：bot 的指令从没让 `BOT` 农民进入人类的选中。
    - loop 1344 和 1616 两次，是 Steven 自己选中了 `BOT` 农民（`bot_unit_selected_before: true`）。bot 的移动照样生效，选中也没变。
  - `ui_data_present`=false：观测里没有编队信息（`control_group_snapshots_logged`=false），编队 1 是否被改变只能靠人眼。
- Steven 的观察（2026-11-22）：
  - Phase A 人类操作是否正常：正常（“S2 I tested seems good”）。
  - Phase B 选中框是否被 bot 改变：没有（“No, all fine”）。
  - 编队 1 是否被 bot 改变：没有（同上）。
  - `BOT` 农民造精炼厂，是不是 Steven 在 Phase A 下的指令：没有回答，待确认。
  - 是否在 Steven 自己的 PowerShell（app 外面）里运行，有没有出现 `D3DCompiler_42.dll` 对话框：没有回答，待确认。
- 对 Phase 1 的影响：正在造建筑的农民，bot 的移动可能打断不了（或者 bot 不该去打断）。租约选单位时要排除正在执行建造指令的农民，或者检查指令有没有生效。
- 结论：**PASS（2026-11-22）**。人类操作正常；bot 指令生效（17/20，没生效的 3 次都发生在农民造建筑时）；人类的选中和编队没有被 bot 改变。不需要改走方案 B。
- 日志片段：

```text
{"event":"bot_move_check","loop":1008,"effective":false,"order_after":"TERRANBUILD_REFINERY","selection_unchanged":true}
{"event":"bot_move_check","loop":1212,"effective":true,"order_after":"MOVE","selection_unchanged":true}
{"event":"bot_move_check","loop":1480,"effective":true,"order_after":"MOVE","selection_unchanged":false,"selected_after":[4316987393]}
{"event":"selection","phase":"B","loop":1492,"added":[4316987393],"removed":[4314628097],"includes_bot_unit":false}
```

## S3 人类动作可见性【需人工】

- 命令：`uv run copilot spike s3`（177 秒；第 1 次运行时是 72 秒的旧时间表，见 `docs/progress.md` 偏差第 11 条）
- 结论三选一：
  - (a) 人类命令带 `unit_tags`，可见
  - (b) 可见但不带 tags，需要用 `is_selected` 补全
  - (c) 不可见，只用信号 B
- 第 1 次运行（Windows，2026-11-22 09:46，`runs/spikes/s3-20261122-094648`）作废：
  - Steven 说游戏里的提示字看不清，操作和时间窗对不上。例如 `quiet` 窗口里有 4 条人类指令，`h_move_one` 窗口里一条也没有，`select_only` 窗口里有 3 条。
  - 能看出来的只有一点：抓到的人类指令都带 `unit_tags`（`raw_unit_commands_with_tags` 等于 `raw_unit_commands`），没有一条不带 tags。
  - 之后把 `SpikeBot.banner` 的字号从 14 调到 22，加了黑色阴影，行距从 0.025 调到 0.045，再重跑。
- 第 2 次运行（Windows，2026-11-22 09:53，新时间表，`runs/spikes/s3-20261122-095356`）：
  - 游戏时间 177.0 秒，墙钟 202.4 秒，990 步，`error: None`，`result: Tie`，没有 `action_errors`。
- summary 的建议：`suggested_outcome`=“(a) human commands visible with unit_tags”。
  - 7 个 `h_*` 窗口都有 unit command，全部带 tags。
  - `command_windows_with_untagged_commands` 和 `command_windows_without_unit_commands` 都是空的。
- 各窗口计数（`per_window`）：

| 窗口 | actions | raw_unit_commands（带 tags / 不带） | 其他种类（kind:…） | selection_changes |
| --- | --- | --- | --- | --- |
| ready | 0 | 0 | — | 1 |
| pause（10 段合计） | 2 | 2（2 / 0） | — | 11 |
| quiet | 1 | 1（1 / 0） | — | 3 |
| h_move_one | 5 | 5（5 / 0） | — | 3 |
| h_move_box | 2 | 2（2 / 0） | — | 3 |
| h_stop | 2 | 2（2 / 0） | — | 0 |
| select_only | 0 | 0 | — | 11 |
| h_train | 3 | 3（3 / 0） | — | 3 |
| h_attack_move | 1 | 1（1 / 0） | — | 3 |
| bot_only | 6 | 6（6 / 0） | — | 4 |
| h_group | 1 | 1（1 / 0） | — | 2 |
| h_queue | 2 | 2（2 / 0） | — | 1 |

- 每一步看到的人类指令（`parsed_unit_command`）：
  - `h_move_one`：`SMART`，带被点的那个农民的 tag 和目标点。这个窗口里还有 Steven 多下的 2 次 `COMMANDCENTERTRAIN_SCV`。
  - `h_move_box`：`SMART`，3 个农民的 tag 都在一条指令里。
  - `h_stop`：`STOP_STOP`，同样 3 个 tag。
  - `h_train`：`COMMANDCENTERTRAIN_SCV`，带主基地的 tag。另有 Steven 多下的 `SMART` 和 `TERRANBUILD_SUPPLYDEPOT`。
  - `h_attack_move`：`ATTACK_ATTACK`，带农民的 tag 和目标点。
  - `h_group`（点主基地，按 1 调出编队，右键地面）：`SMART`，带编队 1 的 2 个农民的 tag。通过编队下的命令也能解析出具体单位。
  - `h_queue`：2 条 `SMART`，`queue=True`，Shift 排队可以分辨。
- “其他种类”一栏全是 0：观测里没有 `action_ui`，也没有 camera 或 feature-layer 动作，只有 `action_raw`。选中和调出编队本身不产生 action，只能从 `is_selected` 看到。
- `quiet` 和 `bot_only` 里也有人类指令（造农民、造精炼厂等），是 Steven 多做的操作，不影响结论。
- bot 自己的 raw 指令是否出现在 actions 里（`bot_command_echoed_in_actions`）：**会**。
  - bot 在 loop 2960 发出 `MOVE_MOVE`，loop 2964 的观测里就出现了同一条（`game_loop: 2960`，同一个 tag、同一个目标点）。
  - bot 的这条移动是 `MOVE_MOVE`（ability 16），人类右键是 `SMART`（ability 1），但人类按 M 也会是 `MOVE`，所以不能只靠 ability 区分。
- 只选中、不下命令是否产生 unit command（`select_only_produced_unit_commands`）：0（这个窗口里选中变了 11 次）。
- Steven 确认每个 h_* 步骤都做了：Steven 说 “done”，没有逐条确认。每个 `h_*` 窗口都出现了对应类型的指令，从记录看每一步都做了。
- 最终结论：**(a) 人类命令可见，并且带 `unit_tags`**。信号 A 作为主信号，不需要用 `is_selected` 补全；bot 自己的指令会出现在 actions 里，必须用 `CommandLedger` 过滤。
- 写回设计文档第 5 节：已写（2026-11-22）。
- 日志片段（一条人类命令和 bot 自己那条指令的 `obs_action` 原文）：

```json
{"event": "obs_action", "window": "h_move_one", "loop": 880, "action": {"action_raw": {"unit_command": {"ability_id": 1, "target_world_space_pos": {"x": 59.54541, "y": 33.37085}, "unit_tags": ["4316987393"]}}, "game_loop": 877}}
{"event": "obs_action", "window": "bot_only", "loop": 2964, "action": {"action_raw": {"unit_command": {"ability_id": 16, "target_world_space_pos": {"x": 59.25952, "y": 27.333252}, "unit_tags": ["4314103809"]}}, "game_loop": 2960}}
```

## S4 标注

- 命令：`uv run copilot spike s4`（60 秒，需要看一眼画面）
- 通过标准：画面上可见。
- 运行：Windows，2026-11-22 09:59，`runs/spikes/s4-20261122-095944`。
  - 游戏时间 59.8 秒，334 步，每一步都画了（`draw_steps` 334），`error: None`。
  - S4 只画图，不给任何单位下指令：农民照常采矿，没有单位被“接管”，标签和 `leased 2` 都是演示文字。Steven 注意到农民没被移动，这是预期的。
- 观察（Steven，2026-11-22）：
  - 农民和主基地的彩色圆圈（`debug_sphere_out`）：看得见。
  - 农民头上的 ASCII 标签 `AI-4`…，以及主基地上的 `CC ascii`（`debug_text_world`）：看得见。
  - 中文标签 `AI·躲` / `AI·散`…：**不显示**。整条都没有，连前面的 `AI` 也没有。
  - 左上角 ASCII 状态行（`debug_text_screen`）：看得见。
  - 左上角中文和 ✓ 状态行（`Copilot ON | 躲✓ 散✓ 撤✗ 闪✓ | 接管 2`）：**不显示**，整行都没有。
- 推断：
  - 含非 ASCII 字符（中文、`·`、✓、✗）的调试文字，整串都不画，不是显示成方框。
  - 这局游戏按英文运行（`Variables.txt` 是 `enUS`）。换成中文环境会不会不一样，没有测。
- 结论：**PASS，但标签要改用 ASCII**。
  - 圆圈和 ASCII 文字在 realtime 对局里看得见，不需要改用本地网页状态页。
  - 第 7 节的中文标签和 ✓/✗ 状态行要改成纯 ASCII，见 `docs/progress.md` 偏差第 12 条。
- 截图：没有。

## S5 聊天【需人工】

- 命令：`uv run copilot spike s5`（60 秒）
- 通过标准：`self.state.chat` 读到 `!test`。
- 运行：Windows，2026-11-22 10:06，Steven 操作，`runs/spikes/s5-20261122-100627`。游戏时间 59.9 秒，334 步，`error: None`，`verdict: PASS`。
- 证据：
  - `expected_received`=true。游戏时间 13.0 秒时 `self.state.chat` 里出现 `!test`。
  - `messages` 里的 `player_id` / `own_player`：两条都是 `player_id` 1，`own_player` true。bot 读到的是自己这一方（也就是人类）发的消息。
  - `action_chat_entries`：空。聊天不出现在观测的 actions 里，只能从 `self.state.chat` 读。
- 中文消息是否原样收到（可选步骤）：收到了。41.2 秒时收到 `" 你好"`，UTF-8 字节 `20 E4 BD A0 E5 A5 BD 20`，原样到达。用 Windows PowerShell 5.1 的 `Get-Content` 看文件时，会显示成 `ä½ å¥½`，那只是它默认不按 UTF-8 读，数据本身没问题。
- 运行中暴露的问题：`summary.json` 是 0 字节。
  - 原因：harness 用 `Path.write_text` 写 `summary.json` 时没指定编码，Windows 上默认 cp1252，写中文时抛 `UnicodeEncodeError`。在这台机器上能复现。
  - 已修：`write_json` 一律用 UTF-8 写，并加了测试。管道输出时，打印不了的字符改为转义，不再报错。
  - 这一次的 `summary.json` 是从 `events.jsonl` 里的 `summary` 事件重建的。
- 结论：**PASS**。`!test` 能从 `self.state.chat` 读到，中文也原样到达。第 7 节的聊天命令可以按设计用 `self.state.chat` 实现。
- 日志片段：

```text
{"event": "chat", "game_time": 13.04, "player_id": 1, "own_player": true, "message": "!test"}
{"event": "chat", "game_time": 41.16, "player_id": 1, "own_player": true, "message": " 你好"}
```

## S6 输入与语音【需人工】

- 命令：`uv run copilot spike s6`（2 分钟）
- 通过标准：SC2 在前台时 pynput 能收到 `mouse5` / `F13`；这些键不触发 SC2 自身功能；`say -v Tingting` 非阻塞播放且不造成卡顿。Windows 上语音换成 SAPI，另加三条标准，见 `docs/progress.md` 偏差第 14、17 条。
- 运行：Windows，2026-11-22 10:30，Steven 操作，`runs/spikes/s6-20261122-103053`。
  - 游戏时间 119.8 秒，670 步，`error: None`。
  - 语音：`Microsoft Huihui Desktop`（SAPI5，zh-CN），`Rate 2`。
  - 运行前 Steven 在“设置 → 语音”里把语音语言设成中文（简体，中国），系统随之装上了 Huihui Desktop，以及 OneCore 的 Huihui、Kangkang、Yaoyao。
  - S6 的 preflight 通过：没有管理员权限，键盘和鼠标钩子都在运行，静音试读成功。

| 输入 | pynput 收到（次数） | SC2 有没有反应 | `sc2_action_after_input` 记录 |
| --- | --- | --- | --- |
| F13 | 0（没测：MacBook 键盘没有这个键） | — | — |
| F14 | 0（同上） | — | — |
| F15 | 0（同上） | — | — |
| F16 | 0（同上） | — | — |
| mouse4 | 3 | 没有（Steven：“No, only the voice”） | 0 |
| mouse5 | 2 | 没有（同上） | 0 |

- 5 次侧键按下时，前台都是 `SC2_x64.exe`，`injected` 都是 false。
  - `foreground_when_input_seen` 里还有 55 次 `claude.exe`：那是 Steven 在 Claude 里打字，只记了次数，没记内容。
  - `spike_elevated`、`sc2_elevated` 都是 false，`uipi_risk` 为 false。
- 侧键实际发出的输入（`other_inputs_seen`，鼠标驱动可能把侧键映射成别的键）：侧键被正确识别成 `mouse4` / `mouse5`（`Button.x1` / `x2`），没有映射成别的键。`other_inputs_seen` 里的 printable、space、backspace、enter 都是打字。
- `say_popen_ms`：p50=3.1 p95=3.8 max=3.8（12 句），低于 Windows 的 10 ms 标准。
- `voice_exits`：`0` 10 次，`interrupted` 2 次，没有失败。
- `step_interval_ms_speaking` 与 `step_interval_ms_silent`：p50 / p95 / max = 181.5 / 188.0 / 199.9 与 181.6 / 187.9 / 207.1，播放时和不播放时没有差别。
- `queue_latency_ms`（按键到 on_step 看见）：p50=96 p95=180。上限就是 `game_step=4` 的 step 间隔（约 182 ms）；`game_step=2` 时会减半。
- 播放时是否感到卡顿（Steven）：没有。中文播放正常（“sound good”）。`Rate 2` 的语速 Steven 没有提出问题。
- 结论：**PASS（F13–F16 未测）**。
  - SC2 在前台时，侧键能收到，SC2 对它们没有任何反应。
  - 中文语音不阻塞，也不造成卡顿。
  - F13–F16 在这台 Windows 上没法测，见 `docs/progress.md` 的已知问题。第 7 节的热键是否改成侧键为主，要等 Steven 决定。

## S7 性能

- 命令：`uv run copilot spike s7`（无人值守，90 秒）
- 记录（来自 summary 的 `phases`）：

- 运行：Windows，2026-11-22 09:33，从 Claude 桌面版里运行。运行目录 `runs/spikes/s7-20261122-093314`。
  - 结果：`verdict: PASS`，`result: Tie`，游戏时间 90.0 秒，墙钟 112.8 秒，共 1175 步。

| game_step | steps_per_s | loops_per_s | loops_per_step_mean | steps_with_extra_loops | interval_ms p50 / p95 / max | burnysc2_step_ms p50 / p95 / max |
| --- | --- | --- | --- | --- | --- | --- |
| 4 | 5.51 | 22.02 | 4.0 | 0 | 182.5 / 188.0 / 200.8 | 0.10 / 0.19 / 0.33 |
| 2 | 11.02 | 22.03 | 2.0 | 0 | 90.8 / 97.5 / 118.6 | 0.13 / 0.27 / 0.47 |
| 1 | 22.21 | 22.21 | 1.0 | 0 | 46.5 / 53.4 / 80.2 | 0.16 / 0.32 / 0.58 |

- 说明：`burnysc2_step_ms` 只含 burnysc2 的 `issue_events` 和 `on_step`；观测往返、状态解析和发送指令都算在 `interval_ms` 里。
- 读法：
  - 三档都跟得上游戏时间：每秒推进约 22 个 loop，`steps_with_extra_loops` 都是 0。
  - step 间隔基本就是 `game_step / 22.4` 秒；burnysc2 自己每步不到 1 ms。
  - 这是空的 `on_step`，在 Simple64 开局、单位很少的情况下测的。真实对局里单位多，观测解析和微操逻辑会让每步变慢。
- 结论（建议，由 Phase 1 定）：
  - 默认的 `game_step=4`，p50 是 182 ms，达不到第 3 节“躲技能反应 < 150 ms”的目标。
  - `game_step=2`：p95 97 ms，留给逻辑的余量约 50 ms。
  - `game_step=1`：p95 53 ms，但步数和观测解析量都是 2 的两倍。
  - 建议 Phase 1 先用 2，在有真实单位数的场景里再测一次 step 的耗时；如果余量不够，再看是否改成 1。

## S8 团队对局（2v2，2026-11-25）

Steven："can we support 2 V2 OR 3 V3 , OR 4V 4"，然后 "start 2 v2 is fine"。

- 命令：`uv run copilot spike s8`。无人值守，快速模式，占一个游戏位，一局约 33 秒墙钟。换地图或顺序：`uv run python -m spikes.s8_teams --map Flat96 --order us,enemy,enemy,ally`。
- 玩家：我们（人族 Bot）、一个“盟友”电脑（神族 Medium）、两个“敌人”电脑（虫族、人族 Medium Rush）。
- 记录：
  - 每个玩家的 id、种族；
  - 起始位置；
  - 雾里、全图打开（`debug_show_map`）以后，每个单位的 owner 和 alliance；
  - 谁打谁：在地图中间放两个玩家的单位各一个，3 秒后看谁掉了血；
  - 大约 4 分钟里各家部队在哪；
  - 杀光“敌人”两家以后游戏结束没有；
  - 最后每个玩家的结果。

### 结果：FAIL，没有队伍，是混战（free-for-all）

| 运行 | 地图 | 顺序 | 我们的起点 | 结果 |
| --- | --- | --- | --- | --- |
| `runs/spikes/s8-20261125-140959` | Flat64 | us, ally, enemy, enemy | (24.5, 22.5) | 全是 Enemy；两两都打；杀光 3、4 以后游戏继续 |
| `runs/spikes/s8-20261125-141159` | Flat96 | us, enemy, enemy, ally | (95.5, 93.5) | 同上 |
| `runs/spikes/s8-20261125-141357` | Flat64 | us, ally, enemy, enemy | (63.5, 61.5) | 同上（我们这边换成 SCV） |
| `runs/spikes/s8-20261125-141741` | Flat64 | 同上 | (63.5, 61.5) | 同上；后期三家都打我们的 SCV |
| `runs/spikes/s8-20261125-141930` | Flat64 | 同上 | (24.5, 61.5) | 同上（试验从 30 秒开始） |
| `runs/spikes/s8-20261125-142139` | Flat64 | 同上 | (24.5, 22.5) | 最终版（下面的判定） |

- 协议里没有队伍。`RequestCreateGame` 的 `PlayerSetup` 只有 type、race、difficulty、player_name、ai_build（在 s2clientprotocol 里查过），`RequestJoinGame` 也没有；burnysc2 的 `create_game` 只发前四个。
- 队伍只能来自地图。装着的 9 张地图（Melee 包）都没有 `Attributes` 文件，也就是没有 game variant；`MapScript.galaxy` 是标准的 melee 初始化，没有任何 alliance 调用。
- 玩家 id 按列表顺序排（`game_info.player_info` 的类型和种族对得上）。
  - burnysc2 要求列表第一个是 Bot 或 Human（`AssertionError: First player needs to be a Human or a Bot`），所以我们总是 1 号。
  - 顺序换了也一样是混战（Flat96 那次把 ally 放到最后）。
- 起始位置每局随机：Flat64 上我们四个角都拿到过，别的玩家也一样。
  - `game_info.player_start_location` 就是我们自己的起点。
  - `game_info.start_locations` 列出另外三个起点，不分谁是谁的。
- alliance：雾里只看得到自己（13 个）和中立（80 个）。打开全图以后，三台电脑的单位都是 `Enemy`，从来没有 `Ally`。
  - burnysc2 会把 alliance 2（Ally）的单位只放进 `all_units`，不放进 `units` 和 `enemy_units`。
  - 4 个玩家时 `enemy_race` 是 None：burnysc2 只在 2 个玩家时填它。
- 谁打谁：
  - 我们的单位打所有电脑。
  - 后期（240 秒以后）电脑的陆战队打我们的 SCV。最后两次运行里，“盟友”2 号两次都打了；三家合计 6 次里 5 次打了。
  - 部队：虫族 3 号去打 2 号的基地，2 号去 3 号那里，3 号的部队在 221 秒到过我们的基地。
  - 注意：游戏前段电脑的单位听它的 AI 指挥，新单位被打也不还手。第 3、4 次运行里，2 到 70 秒的试验谁都没开火；第 1 次运行里，我们的陆战队先打了它们以后，它们之间才打。所以“打了”说明敌对，“没打”什么也说明不了；判定只看后期的试验。
- 结束：杀光两个“敌人”以后游戏继续，“盟友”还在跟我们打。杀光它以后我们才赢。每家的结果：1 Victory，2、3、4 都是 Defeat。如果是 2v2，盟友应该和我们一起 Victory。
- 顺带：`game_info.player_info` 里电脑的 `ai_build` 总是 RandomBuild，我们自己的 difficulty 是 VeryEasy，不管我们设的是什么（看来不回传设置；没有再查）。
- 快速模式下四家一局很快：240 秒游戏时间约 17 秒墙钟，整个 spike 约 33 秒。

### 便宜的办法都试过了

- 换玩家顺序：没用（见上）。
- `run_game` 的参数：都和队伍无关（realtime、portconfig、save_replay_as、game_time_limit、rgb_render_config、random_seed、sc2_version、disable_fog）。
- debug 命令里也没有改 alliance 或改单位主人的命令。
- 地图存成没打包的文件夹（`Maps\SpikeS8\Flat64Folder.SC2Map\`，从 Flat64 解出来的 29 个文件）：SC2 不认，`CreateGameError.InvalidMapPath: ... file doesn't exist`。所以要自己做队伍地图，就得写出打包好的 `.SC2Map`（MPQ）。mpyq 只能读。这个文件夹已经删了。探针是一次性脚本，不进仓库。

## S9 选中建筑（raw_affects_selection，2026-11-29）

Steven："能帮我把所有造出来的造兵建筑自动编队到 4 吗？"，"你可以再切换回我的选中啊"。界面动作只能选中部队、空闲农民、幼虫、折跃门，选不中兵营（偏差 66）。这次试的是：开局打开 `raw_affects_selection`，让 raw 命令选中它命令的单位，在同一个请求里“存 9 队、选中建筑、Append 4、Recall 9”。

- 命令：`uv run copilot spike s9`（`spikes/s9_select.py`）。无人值守，不是 realtime，人族，Simple64，占一个游戏位，约 23 秒墙钟。debug 摆出两个兵营（B1 在造 3 个陆战队、有集结点）、重工厂、星港、传送门、孵化场、7 个陆战队。每个探针是一个请求，下一帧记：选中了谁（raw `is_selected`，所有单位）、控制组、B1 的命令和集结点、请求的结果、`action_errors`。
- 运行：`runs/spikes/s9-20261129-160236`（第 1 轮）、`s9-20261129-160652`（加第 2 轮）、`s9-20261129-161004`（第 3 轮）、`s9-20261129-161122`（最后的版本，PASS，78 个探针）、`s9-20261129-164655`（同一版本，realtime，PASS）。

### 结果：PASS，方案 A 能用

**哪条 raw 命令能选中建筑、又什么都不改**（B1 在造兵、有集结点；之前选中的是 6 个陆战队）

| 命令 | 结果 | 选中 | B1 的命令、集结点 |
| --- | --- | --- | --- |
| STOP | Error | B1 | 没变 |
| STOP（排队） | Error | B1 | 没变 |
| HOLD | Error | B1 | 没变 |
| MOVE 到自己的位置 | NotSupported | B1 | 没变 |
| SMART 点自己 | Success | B1 | 没变 |
| RALLY 到它现在的集结点 | Success | B1 | 没变；但没有集结点的建筑会被设上一个（重工厂、孵化场就被设上了） |
| 切换自动施放（医疗运输机的治疗，它没有这个技能） | Success | B1 | 没变 |
| **切换 SMART 的自动施放** | **Success** | **B1** | **没变**；对正在走的陆战队，走的命令也还在 |
| 空的单位列表 | Error | 没变（还是陆战队） | — |
| 不存在的单位编号 | Error | **什么都没选中** | — |
| Recall 一个空的组（7、8） | Success | 没变 | — |

- 被拒的命令（Error）也会改选中：游戏先选中，再执行。
- 用的是“切换 SMART 的自动施放”：没有单位能自动施放 SMART，所以它只改选中；结果是 Success，不会有被拒的提示。
- `action_errors` 一直是空的，被拒只出现在请求的结果里。

**同一个请求里按顺序生效**

| 他的选中 | 请求 | 之后的选中 | 4 队 |
| --- | --- | --- | --- |
| 3 个陆战队 | Set 9，选中重工厂，Append 4，Recall 9 | 3 个陆战队 | 1（重工厂） |
| 传送门（一个建筑） | Set 9，选中星港，Append 4，Recall 9 | 传送门 | 2 |
| 全部陆战队 | Set 9，五种建筑各选中一次、各 Append 4，Recall 9 | 全部陆战队 | 6 |
| 2 个陆战队 | Set 9，两条移动、一条造兵，Recall 9（副驾的命令） | 2 个陆战队 | — |

- 如果 raw 和 UI 动作不是按顺序生效，4 队里就会是他的陆战队，选中会是建筑。都没有发生。
- 一条 raw 命令只选中一种单位：B1+B2 两个都选中；B1+传送门只选中 B1；重工厂+星港只选中重工厂；六个建筑只选中孵化场；陆战队+兵营只选中陆战队（部队优先，和游戏里框选一样）。所以每种建筑各发一次选中、各 Append 一次。他原来选中的东西混着部队和建筑时（例如他用编队选的），只有 Set 9 / Recall 9 能原样还回去。

**几种特殊的选中**

- 什么都没选中（他选中的陆战队被杀了）：Set 9 不改 9 队，Recall 9 会把 9 队原来的单位选中（试过：还回来的是 9 队里的 2 个陆战队，不对）。改成最后发一次“切换 SMART，单位编号 0”：Success，什么都没选中。
- 选中敌人（异虫的王虫）或者矿：切换 SMART 也能选中它们，`is_selected` 在敌人和中立单位上也看得到，所以能还。选中敌人时 Set 9 是 Success，但 9 队不变。
- 没有隐藏的组：Set 10 是 Error。所以 9 队只能借用，里面原来的单位会丢（和 auto_group 一样）。
- 连着 3 帧 Set 9 / Recall 9：镜头没动（镜头在地图中间，9 队的单位在基地），没有“双击编队跳镜头”。realtime 也跑了一遍（`uv run python -m spikes.s9_select --realtime`，`runs/spikes/s9-20261129-164655`，PASS，34.5 秒墙钟）：三次 Recall 9 隔 4 个游戏帧（0.18 秒），镜头也没动；其余结果和非 realtime 一样。

**API 看不到的，要 Steven 看**：选中的子组（Tab 切到第几组）、面板上正在看的那个单位、屏幕闪不闪、手感。

### 做成功能以后的场景

`uv run copilot scenario building_group [--race R] [--realtime]`：正常开局（运营在下命令），模拟玩家摆好选中，然后造兵建筑出现，每帧比较选中的东西（所有单位的 `is_selected`）。

| 运行 | 种族 | 选中被改的帧 / 检查的帧 | 4 队都对 | 检查期间副驾的命令 | 包起来的请求（saved / clear / units） |
| --- | --- | --- | --- | --- | --- |
| `runs/scenario-building-group-terran-20261129-162654` | 人族 | 0 / 240 | 6/6 | 25 | 11 / 5 / 2 |
| `runs/scenario-building-group-protoss-20261129-162734` | 神族 | 0 / 240 | 6/6 | 26 | 19 / 5 / 5 |
| `runs/scenario-building-group-zerg-20261129-162804` | 虫族 | 0 / 240 | 6/6 | 12 | 5 / 3 / 1 |
| `runs/scenario-building-group-terran-realtime-20261129-162833` | 人族，realtime | 0 / 239 | 6/6 | 26 | 10 / 5 / 2 |

六个阶段：3 个兵、他的主基地、什么都没选中、一块矿、他的 1 队（同时来一个新兵，auto_group 的 2 队更新和偷在同一段时间里）、一个兵加一个建筑（他的 6 队）。虫族开局的孵化场也进了 4 队（8 个）。9 队开局放了他的 3 个兵，结束时是副驾最后一次存的选中（2 个）。

## S10 AI 队友：两个客户端 / 共享控制（2026-12-13，2v2 设计）

Steven 要一个“像朋友一样”的 2v2 队友。设计提案是 `docs/2v2-proposal.md`；这里只记 spike 的结论。脚本在 `docs/2v2-spikes/`（没注册成 `copilot spike`，ruff、mypy 不查），都是窗口模式、无人值守的快速局，占游戏锁，一局 15–20 秒墙钟。

### S10a 两个 API 客户端加两个电脑：FAIL，SC2 不支持

- `docs/2v2-spikes/s10a_two_clients.py`：burnysc2 的 `run_game` 有两个 bot 时会把电脑从玩家列表里丢掉，所以直接调 `_host_game([Bot, Bot, Computer, Computer])` 和 `_join_game`，两个 SC2 进程，`Portconfig(guests=1)`，地图 Flat64_2v2。
- 建局就被拒：`CreateGameError.InvalidPlayerSetup: Only 1v1 is supported when using multiple agents`（`runs/spikes/s10a-two-clients-20261213-191802`）。多个 API 客户端只能打 1v1，所以“队友是第二个 bot”做不了，两个 SC2 进程的负载也没量。

### S10b 一个客户端，地图脚本给共享控制：PASS（`pre2`）

- `docs/2v2-spikes/s10b_shared_control.py`：我们（1 号人族）加三个电脑，Flat64_2v2 的脚本按变体改过（写到 `Maps\Spikes\`，跑完删掉）。3 秒移动 2 号的一个 SCV，6 秒用 2 号的主基地训练 SCV，20 秒用 2 号的 SCV 造补给站；全图打开，记我们的钱、2 号和敌人的单位。
- 结果（`runs/spikes/s10b-control-20261213-192257` 到 `-192924`，表在提案 2.2）：
  - 1、2 互相共享控制（`AllyWithSharedVisionAndControl`，3）：移动 Success，训练和造建筑 `CantSpend`；2 号的对战 AI 闲 1.5 秒就把 SCV 叫回去。
  - 互相共享控制和花钱（4）：都 Success，但 2 号的 AI 花了我们的钱（16 秒时 130，基准 175）。
  - 单向 `libNtve_gf_SetAllianceOneWay(2, 1, …ControlAndSpending)` + `(1, 2, …AllyWithSharedVision)`：电脑不再花我们的钱；2 号的单位照样能指挥，花的是 2 号的钱。
  - 去掉 `MeleeInitAI()` 改成 `AIStart(3/4, false, 0 或 1500)`：2 号不动了，但 3、4 号的 AI 也没起来。`MeleeInitAIForPlayer` 不存在（脚本没编译，地图是空的）。`MeleeInitAI()` 之后再 `AIStart(2, true, 0)`：2 号照样生产。
  - **`pre2`：单向的同盟 + `AIStart(2, true, 0); MeleeInitAI();`**：3、4 号照常发展（农民 24→29），2 号不自己生产（只有我们训练的 SCV 和造的补给站），训练和造建筑 Success、2 号付钱，我们的钱和基准一样。2 号闲下来的农民还会被叫回去采矿。
- 盟友单位看得到：位置、血量、建造进度、buff（带矿）、建筑是否在生产（`is_active`）。看不到：`orders`（一直是空的）、主基地的 `assigned_harvesters` / `ideal_harvesters`、2 号的钱和人口。
- 协议里没有小地图 ping 的动作（`Action` 只有 raw、feature_layer、render、ui、chat）；观测里有自己的镜头中心 `PlayerRaw.camera`。

### S10c–S10g（2026-12-13，Steven 选了方案 B 以后）

脚本 `docs/2v2-spikes/s10c_selection.py`、`s10d_ally_state.py`（S10d、S10e、S10g 合在一局里）、`s10f_voice.ps1`、`s10h_unselectable.py`。详表在 `docs/2v2-proposal.md` 第 10 节。
- S10c 框选、F2、编队会不会带上队友的兵【需人工】：会。Steven 实时框选带上了队友的狂热者，也能命令它们；他定了先避免共同控制。日志因 `!done` 后的 “Not in a game” 丢了，脚本已修。
- S10h（`s10h_unselectable.py`）：地图脚本里 `TriggerAddEventUnitSelected(t, null, 1, true)`，触发时 `UnitSelect(EventUnit(), 1, false)`（只对 2 号的单位）：API 发的框选、单击、右键都选不上、动不了 2 号的单位，副驾按 tag 的 move 照样 Success。`UnitSetState(u, c_unitStateSelectable, false)` 不行：选不上，但 raw 命令也被拒（NotSupported）。F2 本来就不带盟友的单位（`runs/spikes/s10h-unselectable-20261213-220326`、`-220458`）。
- S10d：PASS。2 号的钱 = 50 + 它矿区矿点 `mineral_contents` 的减少 − 5 × 带矿的农民 − 我们用它花掉的；在 75、100、400 三个价位上，估算差 5 时游戏回 `NotEnoughMinerals`、到价时 Success，花钱以后再对也一样（`runs/spikes/s10d-ally-state-pre2-20261213-215136`、`-noai-20261213-215201`）。气没测。
- S10e：2 号的战役 AI 会守家（农民还手、14 格外闲着的狂热者被派过去），对照局里都不动；它不生产、不放星空加速。
- S10f：PASS。PowerShell 5.1 经 WinRT `Windows.Media.SpeechSynthesis` 用康康合成中文（0.37 秒合成 5.56 秒的句子）；文字要经环境变量传。
- S10g：PASS。2 号基地的能量看得到，我们对它放星空加速 Success，buff 看得到。

### S10i 用 2 号的农民放建筑（2026-12-13，T1）

- `docs/2v2-spikes/s10i_ally_build.py`，队友图（pre2 + desel_event），一局快速局（`runs/spikes/s10i-ally-build-20261213-224825`）。
- 放置查询 `RequestQueryBuildingPlacement` 查 2 号水晶塔旁边的传送门：不给 `placing_unit_tag` 时回 `CantBuildTooFarFromBuildPowerSource`（按 1 号的电力算）；`placing_unit_tag` 填 2 号的农民就 Success；没电的地方还是 `CantBuildTooFarFromBuildPowerSource`。所以查询按放置单位的主人算电力。
- 用 2 号的农民造传送门 Success，传送门出现；`RALLY_WORKERS` Success；`NEXUSTRAIN_PROBE` Success，训练时星灵枢纽的 `is_active` 是 true。
- 钱不能这样查（T1 里试过，没留）：`ignore_resource_requirements=False` 的放置查询，就算放置单位是 2 号的农民，比的也是 1 号的钱。队友的估算是 45 时，150 的查询照样 Success；按它去“校准”，估算被抬高 77 次，游戏拒了 197 个命令（`runs/autotest/20261213-230755`）。队友的钱只能靠 S10d 的推算，加上被拒时往下压。

### S10j–S10m Steven 打了两局以后：钱和气（2026-12-14，T1）

Steven 在队友图上打了两局，问：队友的探机怎么总是多、每个气矿上写的都是 6/3、自己钱不够怎么也花得出去、资源是不是共享的。脚本 `docs/2v2-spikes/s10j_shared_money.py`、`s10k_ai_gas_and_spending.py`、`s10l_score_flow.py`、`s10m_bank_beacon.py`，都是窗口模式的快速局，一局 20–25 秒墙钟。

- **S10j 钱是单向共享的**（`runs/spikes/s10j-shared-money-20261214-081131`、`-081247`）：我们的钱是 0 时训练 SCV 照样 Success，SCV 真的出来了（40 秒时 14 个），2 号付的钱，2 号自己接着下的探机被拒（NotEnoughMinerals）。我们的分数 `spent_minerals` 不含 2 号替我们付的，我们的钱正好是 50 + 采到的 − 花掉的。反过来 2 号花不了我们的钱。原因在地图：2 号给 1 号的“控制和花钱”同盟（S10b）也让 1 号的命令在自己钱不够时用 2 号的钱。另外，2 号排队的 5 个探机都回 Success，只出了 1 个：排队的命令钱不够也说 Success。
- **S10k 2 号的 AI 管气，地图一行能停**（`runs/spikes/s10k-ai-gas-spending-20261214-083024`、`-083151`）：给 2 号用 debug 造两个气矿、我们不派探机，原图里 2 号的战役 AI 每 10 秒有 3–5 个不同的探机在采气（Steven 看到的 6/3 = 它的 3 个加队友的 3 个）。`MeleeInitAI();` 后面加 `AISetGasPeonCountOverride(2, 城镇, 0);`（城镇 −1 到 2）以后是 0 个。
  - 反向花钱：`PlayerSetAlliance(1, c_allianceIdSpend, 2, true);` 要放在第二段同盟之后（`libNtve_gf_SetAllianceOneWay` 先 `ClearAlliance`，放在 `MeleeInitAI` 后面会被第二段清掉，第一次就是这样没起作用）。放对以后：2 号的钱是 0 时它的第二个探机 Success，扣的是我们的 50；我们的钱是 30 时训练 SCV Success，先扣光我们的 30，其余 20 从 2 号那里扣。所以游戏先用下命令的人自己的钱，不够的从同盟那边补。
- **S10l 从分数推不出 Steven 花了多少**（`runs/spikes/s10l-score-flow-20261214-083502`）：想用“花掉的 − 已有的东西的价值 − 排队的”算钱的流向。我们一个人花钱（排 5 个机枪兵、轨道、补给站、取消一个机枪兵、取消补给站、杀一个机枪兵）时这个数也不是 0：补给站的 SCV 还在走时就算花了（+100，SCV 开工后回 0），取消补给站后 +100，死一个机枪兵后 +150。不可靠，没用。
- **S10m 地图把 2 号的钱写进单位的血里：PASS**（`runs/spikes/s10m-bank-beacon-20261214-084310`、`-084529`、`-084728`）：地图脚本 `PlayerGetPropertyInt(2, c_playerPropMinerals)` 读得到 2 号的钱。每个游戏循环（`TriggerAddEventTimePeriodic(t, 0.0625, c_timeGame)`）把两个 2 号单位的血设成 矿 + 1、气 + 1（血上限 100001、100002，用来认）。
  - 小虫（Larva）不行：第 1 个循环就从观测里没了，状态设不设都一样（`-084002`、`-084142`）。`InvisibleTargetDummy`、`Beacon_Protoss`、`ShapeCube` 都留着，血从第 1 个循环起就是钱 + 1。用 `InvisibleTargetDummy`，无敌，选不上、点不着、没有提示和血条、不动。
  - 读数：开局 50，它的探机下了以后 0，然后每趟 +5；我们 105、它 55 时我们训练 3 个 SCV（150），它的读数 55 → 10（替我们付了 45）；三个 2 号的探机去采气以后气每趟 +4。都和游戏一致。
  - 没看：Steven 的屏幕上这两个单位看不看得见（应该看不见，名字是“看不见的目标假人”），要他下一局看一眼。

### S10n–S10o 公平：谁能花谁的钱（2026-12-14，T1）

Steven 第三局以后说：“我觉得我们最好当电脑队友……他不超过 400，我们就不借，也没法借，因为会影响他的科技发展”，又说“大家公平一点，我不能借你，你也别借我的低于400”。脚本 `docs/2v2-spikes/s10n_lend_guard.py`、`s10o_payer_switch.py`，窗口模式的快速局，一局约 25 秒墙钟。

- **S10n 地图守住 Steven 的 400：PASS**（`runs/spikes/s10n-lend-guard-20261214-093248`）：队友图的标记触发器每个循环看 1 号的矿，过 400 才开 1 → 2 的花钱（`PlayerSetAlliance(1, c_allianceIdSpend, 2, lend)`，变了才设）。2 号的探机走远、它的钱几乎是 0。我们 50 时它多下一个探机：NotEnoughMinerals，我们的 50 没动；我们 455 时：Success，它 25、我们 25；我们训练 SCV 降到 230 以后：又是 NotEnoughMinerals。
- **反过来，Steven 不花队友的钱：地图上一行做不到**（同一个脚本第二次，`-093500`）：第二段同盟后面加 `PlayerSetAlliance(2, c_allianceIdSpend, 1, false);`。我们 0、它 50 时我们多训练一个 SCV：NotEnoughMinerals，它的 50 没动。但我们给 2 号单位的每个花钱命令也都被拒了，CantSpend，连它用自己的 50 训练探机也是；我们过 400 时它的两个探机 Success，100 全是我们付的，它的 50 没动。也就是说，下命令的那一方要有“花单位主人的钱”的权限：副驾花队友的钱靠的就是 2 → 1 这条，Steven 钱不够时用队友的钱也是这条，游戏分不出是谁的命令。
- **S10o 按单位的主人逐个命令开关：不行**（`runs/spikes/s10o-payer-switch-20261214-093921`）：地图不要上面那行，改成触发器在每个命令（`TriggerAddEventUnitOrder`）和每个技能阶段（`TriggerAddEventUnitAbility`，`c_unitAbilStageAll`）按单位的主人设 2 → 1：2 号的单位开、1 号的关。触发器在游戏扣完钱以后才跑，每个命令看到的是前一个命令留下的开关：我们的命令以后它训练探机被拒（CantSpend，它有 50）；一批里的 [我们的 SCV、它的探机、我们的 SCV] 在我们 0、它 150 时三个都 Success，150 全是它的（触发器在整批以后才跑，不在两个命令中间）。
  - 顺便看到：建筑在下命令时就扣钱，不是 SCV 走到时（补给站和 SCV 在下命令时就把我们的 100 用完了）。
  - 还能试的：副驾先给地图一个信号，地图开 2 → 1 几个循环，副驾下一步才发队友花钱的命令。Steven 选了这个（“Try the switch”），见 S10p–S10q。

### S10p–S10q 先开一下再花：Steven 花不了队友的钱（2026-12-14，T1）

Steven 选了“先开一下”（“Try the switch”）。脚本 `docs/2v2-spikes/s10p_open_ahead.py`（地图的变体，写进 `Maps/Spikes/`，跑完删掉）、`s10q_gate.py`（`copilot maps make-team` 现在写的图），窗口模式的快速局，一局约 30 秒墙钟。

- **S10p 信号怎么给**：
  - 给标记单位下命令不行（`-095658`）：`InvisibleTargetDummy` 没有技能，停止、保持、移动都是 NotSupported，地图收不到命令事件。
  - 用调试接口改第三个标记单位的血（`debug_set_unit_value`），地图的标记触发器每个循环看一次：可以，但这个单位会回血（每个循环超过 0.5）。用 2 开、3 关时，它每个循环读到的都超过 1.5，一直开着，没信号时我们的 SCV 也用了它的钱（`-095903`、`-100038`、`-100127`；`-100218` 加了第四个标记单位，把触发器看到的东西写进血里才看出来）。
  - 改成 1000 开、2000 关，触发器每个循环把血写回 1（`-100525`）：没信号时它的探机 CantSpend、我们的 SCV NotEnoughMinerals。触发器在我们设血以后 2 个循环才看到（game_step 1：188 设，190 才开），所以信号后下一步就发的命令还是被拒；开着的时候（191）我们的 SCV 用了它 45 矿，这就是窗口里的漏洞。
- **S10q 地图上的闸门：PASS**（`runs/spikes/s10q-gate-20261214-101222`，`-101138` 到 X 为止一样）：地图（`copilot/team_maps.py`）第二段同盟后面关掉 2 → 1，触发器看到第三个标记单位的血超过 500 就开 4 个循环，并把剩下的循环数写进血里（1 + 10 × 剩下的），副驾看到至少 2 个循环才发命令。game_step 2，和副驾打的时候一样：
  - 我们 0、它 50：我们的 SCV NotEnoughMinerals；没开时它的探机 CantSpend。
  - 信号后 2 个循环看到开了，它的探机 Success，用它自己的 50。
  - 开着时我们的 SCV（我们 0）Success，用了它的钱：窗口里的漏洞，大约 4 个循环（0.2 秒）。
  - 104 个循环以后再来：NotEnoughMinerals。
  - 我们 465、它 50 时开了再下两个探机：都 Success，先用它的 50，再用我们的 50（465 → 415）。借 Steven 400 以上的钱照旧。

### S10r 实时局里 Steven 还能用到多少队友的钱（2026-12-14，T1）

Steven 没空自己试，叫我代他验。脚本 `docs/2v2-spikes/s10r_greedy_steven.py`：一局实时的 Flat64_2v2_teammate，170 秒（墙钟约 190 秒），对两个 Easy 虫族；副驾只开微操，队友照常；我们的 SCV 原地不动、第一个 SCV 用掉我们的 50，所以我们一直是 0。替身 Steven 每 0.25 秒让指挥中心训练一个 SCV。结果在 `runs/spikes/s10r-greedy-steven-*/result.json`。

- `-112424`（`runs/s10r-20261214-112113`）：194 次，192 次 NotEnoughMinerals，2 次 Success（用了队友的钱）。队友 7 个命令以后不动了：替身在闸门开着时先花了它的钱，它的第一个水晶塔没造成，放弃以后开局没退回去，卡在 15/15（偏差 276 修了）。
- `-112939`（`runs/s10r-20261214-112628`，有 276）：269 次，265 次 NotEnoughMinerals，4 次 Success（1.5%，200 矿）。队友 2:30 时 22 个探机、3 个传送门、控制核心、两个气。
- 结论：闸门在实时局里也管用，Steven 没钱时的命令差不多都被拒；漏的是队友花钱那一下，替身每 0.25 秒试一次才碰上 2–4 次。漏了的时候队友自己那个命令没钱，游戏不一定报拒绝（只是回显没来），队友靠超时放弃再来。

### S10s 地图脚本能不能把电脑挪到我们想要的出生点（2026-12-15，2v3、2v4）

Steven 要“2 打多 ... 比如说 2 打 4”，我们两家要挨着、共用一个路口，可 SC2 的出生点是随机的，也没有设出生点的 native。地图脚本能在 MeleeInitUnits 之后、MeleeInitAI 之前用 `UnitSetPosition` 把一个玩家的开局单位整体平移。脚本 `docs/2v2-spikes/s10s_place.py`：Flat64 的变体（写进 `Maps/Spikes/`，跑完删），2、3、4 号电脑（神族、虫族、人族，Medium，Macro）轮换（2 到 3 的出生点，3 到 4 的，4 到 2 的），我们只看（全图），180 游戏秒，每 30 秒记每个电脑的基地、农民、建筑，建筑离挪过去的基地多远。

- `runs/spikes/s10s-place-20261215-211935`：**FAIL**。单位确实挪过去了，但电脑的 AI 照旧按原来的出生点（`PlayerStartLocation` 还是旧的）造：建筑离挪过去的基地 41–43 格，农民 2:30 停在 16–17 个，虫族一个建筑都没造。
- 结论：电脑挪不动，只能挪 1 号（我们，burnysc2 的出生点按我们的第一个基地算）和 2 号（队友，副驾自己指挥）。

### S10t 2v3、2v4 的地图把我们两家放在哪（2026-12-15）

脚本 `docs/2v2-spikes/s10t_teammate_start.py`：`Maps/Teams/Slowdive_2v3` 和 `_2v4`（`copilot maps make-team Slowdive 2v3`）各开 3 局，我们是 1 号只看（全图），2 游戏秒时记每家的基地、电脑没占的出生点、按同样的量法最好的一对、我们的镜头、burnysc2 的出生点和敌人出生点；每局 4 游戏秒结束（含启动约 20 秒墙钟）。

- 第一版（`runs/spikes/s10t-start-20261215-213131`，只挪队友，挪到离我们最近的空出生点）：6 局队友都挪对了，但每局我们这一边都有电脑，2v4 有一局队友附近的出生点全被电脑占了，队友留在对角（179 格）。
- 第二版（`runs/spikes/s10t-start-20261215-214548`，偏差 330：两家一起挪到电脑没占、相邻（36 格以内）、离最近的电脑最远的一对）：**PASS**，6 局都是能做到的最好的一对；镜头在我们的新基地；`forget_own_start` 以后 burnysc2 的敌人出生点里没有我们自己。离最近的电脑：2v3 是 40.7、40.7、23.4 格，2v4 是 23.4、23.4，和一局没有空着的一对（只挪了队友，最近的电脑 21 格）。
- 第二版漏了一件事：S10t 每局只看 4 游戏秒，没看出挪过去的农民还拿着 MeleeInitUnits 给的采矿指令，走回原来出生点的矿去采（第一局 2v3 模拟局，你这边 3 分钟没有收入）。脚本现在挪完就让农民采新出生点最近的矿（`gf_CopilotFieldNear`）；结果见 `docs/progress.md` 的“2v3、2v4”。
- Slowdive 每边四个出生点，电脑随机放，所以我们这边差不多总有电脑；这是随机出生点的限制，不是脚本的。Slowdive 上有一种 burnysc2 不认识的单位（2009），脚本要跳过它。

### S10u 随机种子能不能把电脑都放到对面（2026-12-15，2v3、2v4）

前四局 2v3、2v4 模拟局（种子 1）：2v3 时一个电脑出生在队友主基地 24 格外（我们这一边），2:11 起一直骚扰，队友 6:00 时丢了分矿、只剩 10–14 个农民；2v4 时离我们最近的电脑 42 格，队友 44 个农民、5 个坦克，守住了。电脑挪不了（S10s），我们挪到了最好的一对（S10t），可 Slowdive 每边四个主基地只隔 21–35 格，我们这边有电脑就等于住隔壁。三个电脑都在对面的机会 2v3 约 1/7，2v4 约 1/35。场景和模拟局一直用 SC2 的随机种子固定出生点（`random_seed`，2026-11-27）。

脚本 `docs/2v2-spikes/s10u_seeds.py`：一个 SC2 进程里每个种子开一局 3 游戏秒（全图），记每家的基地、电脑的出生点、离我们两家最近的电脑；`--check SEED` 先把一个种子换着阵容再开几次。好种子：每个电脑离我们两家都超过 80 格（两边隔 150 格以上）。每次约 200 秒墙钟、16–20 个种子。

- 同样的阵容、同样的种子，出生点每次一样。
- 不影响出生点的：你的种族（神族、人族）、队友的种族、电脑的难度（Medium、Hard）、电脑的打法（Macro、RandomBuild）（`runs/spikes/s10u-seeds-20261215-224027`，种子 9）。
- 影响的：电脑的种族是随机还是定好的。定好的种族里具体是哪族不影响（全虫、全人、虫人神、神人虫一样：`runs/spikes/s10u-seeds-20261215-224454`）。所以种子表按“电脑都随机”和“电脑种族都定好”分两份；一半随机一半定好的不查表。
- 好种子（偏差 334，`game.team_seeds`）：
  - 2v3，电脑都随机：种子 1–23 里 9、12、16、17（`-223639`、`-224027`）；种子都定好：1–20 里 5、9（`-224454`）。
  - 2v4，电脑都随机：1–60 里只有 16 是四个都在对面（`-224501`、`-224838` 和第一次搜的 1–19）；种子都定好：1–20 里只有 5（`-224944`）。四个电脑占八个出生点，都在对面的很少，所以 2v4 的表里也放了只有一个电脑在我们这边最远那头（离我们 40–42 格）的种子：随机 1、2、4、8、12、13，定好 7、9、10、16、19。种子 1 的 2v4 模拟局就是这样的出生点，队友守住了（见 `docs/progress.md` 的“2v3、2v4”）。
- 地图重新生成后（`copilot maps make-team`）出生点的编号可能变，要重跑这个 spike。

### S10v 挪过去的基地新造的农民去哪采矿（2026-12-16，2v3、2v4）

Steven 在 master 上打 2v3（`runs/20261216-092116`，Slowdive_2v3，SC2 种子 9）：“又有农民远程采矿了”，“被我拉回来几个，后面又有去的”。开局的 12 个农民在家采（10–13/16），新造的探机一个个走了。脚本 `docs/2v2-spikes/s10v_rally.py`：一个 SC2 进程里几局短的（25 游戏秒），我们是 1 号；1 秒时记我们基地的集结点离基地多远，然后造一个农民，出来 2 秒后记它的指令目标离基地多远；还从 API 读集结、采矿技能的数据名（`link_name`、`link_index`）。

- 改之前（`runs/spikes/s10v-rally-20261216-092632`）：**原因确认**。melee 开局把基地的农民集结点设在 SC2 原来那个出生点的一块矿上，地图脚本挪了基地，集结点没变。种子 9 的集结点离基地 47.6 格（原来的出生点 201.5, 74.5），种子 1 是 206.9 格（地图对面）；新农民的指令都是去那块矿采（HARVEST_GATHER）。神族、人族、虫族都一样。
- 数据名：`RallyNexus` 0、`RallyCommand` 0、`RallyHatchery` 1（农民集结）、`GeneralRallyWorkers` 0；`ProbeHarvest`、`SCVHarvest`、`DroneHarvest` 0。
- 改了以后（`team_maps.WORKER_RALLY`，地图脚本挪完基地就把它的农民集结点设到新出生点最近的那块矿；`copilot maps make-team Slowdive 2v3`、`2v4` 重新生成）：2v3（`-092835`）和 2v4（四个电脑，`-093104`）都 **PASS**，集结点离基地 6–7.4 格，新农民去 7.0–7.6 格外的矿。种子 9、1 的出生点和改之前一样，种子表不用重查。2v4 那几局没确认我们是不是被挪过（2v3 的种子 9、1 是挪过的）。

### S10w 队友的“门”换一个不在聊天里打字的信号（2026-12-16，2v2、2v3、2v4）

Steven 在 master f959f36 上打 2v3 赢了（`runs/20261216-105245`，16:44），但聊天里全是 “Set Unit Value By Tag ... life” 这样的行，该给他的提示看不到（“其实我前面想抱怨的就是set unit valuevbytag life这样的”）。那是门的信号（S10p、S10q）：队友每次花钱前，copilot 用 `debug_set_unit_value` 改门标记的血量，那局 159 次。脚本 `docs/2v2-spikes/s10w_silent_gate.py`：每种情况把 `Flat64_2v2_teammate` 改一张变体图（放 `Maps/Spikes/`，跑完删掉），一个 SC2 进程里每种一局，窗口模式，结束前给窗口截图（PrintWindow）。

- **原因确认**（`runs/spikes/s10w-silent-gate-20261216-113805`）：每个 debug 请求在聊天里打一行 “CHEAT us: SetUnitValueByTag Life 1000.000000 <tag>”，第一次还多一行 “作弊后成就已禁用”（`selectable-debug.png`）。给单位下原始 STOP 指令什么都不打（`selectable-order.png`）。
- 但门标记（InvisibleTargetDummy）不接指令：STOP 是 Error，没有指令事件；地图给它加上 stop 技能也不行（STOP Error，STOP_STOP、HOLD、MOVE NotSupported，`-114053`）。
- 一只小动物 Scantipede 接：四种指令都 Success，每个 STOP 触发一次 `TriggerAddEventUnitOrder`（`-114053`）。设成不可选就 Error（和 S10h 一样）；可选、但看不见（透明、缩到 1%）、鼠标点不到（Cursorable 关）可以（`-114353` 的 hidden_selectable）。触发器只听 `AbilityCommand("stop", 0)`，所以 STOP、STOP_STOP 开门，HOLD、MOVE 不开。
- 门的规则不变（`-114353`）：开着时队友的探机花自己的 50（O2）；门开着的那几帧里我们的 SCV 也能花它的钱（L，和 debug 信号一样的漏洞）；6 帧后 NotEnoughMinerals（X）。指令的触发器在下指令那一帧就跑，copilot 下一步看到时剩 2 帧（GATE_LOOPS 4；debug 信号那时看到 4），所以 GATE_LOOPS 改成 5。镜头对着盟友基地也看不到那只虫。
- 改了以后的模拟局 `copilot simtest --mode 2v3 --race protoss --vs random --difficulty Medium --minutes 3 --seed 4`（`runs/simtest-protoss-20261216-115002`，SC2 种子 9）：队友和改之前（`-093227`）一模一样（28 个农民、31 人口、同样的建筑），gate_signals 两边都是 28，指令多 28 个（STOP），没有丢的回声。每 20 秒截一次窗口（`shots/`），1:21、3:01 两张聊天里只有教练的 [盟友] 行，没有 CHEAT 行。还剩一种系统行：“本地玩家采集的资源将平分给盟友”，是借钱开关（你过 400 晶矿时开、关）打的，Steven 那局 16 分钟里约 9 次。

### S10x 队友坦克的指令为什么没有回声（2026-12-16，2v3）

同一局（`runs/20261216-105245`）：`teammate_echo_missing` 193 个，185 个是坦克的 MOVE、5 个 UNSIEGE，常常一帧里 9 到 20 个；那局坦克 MOVE 1379 次、架起 288 次、收起 262 次。脚本 `docs/2v2-spikes/s10x_tank_echo.py`，`Flat64_2v2_teammate`，用 debug 给 2 号刷坦克。

- 一开始猜坦克正在架起或收起时收到的指令被吞掉。不是（`-115433`）：正在架起时 MOVE 照样 Success、有回声；对已经架起或正在收起的坦克下 MOVE 是 NotSupported，请求当场就拒了（算拒绝，不算没回声）。
- **2 号的战役 AI 会自己架坦克**（AIStart，S10b、S10e 说的“会守家”）：八辆坦克旁边放十只小狗，AI 把 8 辆都架起来了，我们之后的 MOVE 72、73 个 NotSupported（`-121144`、`-121229`）。地图每 0.5 秒对 2 号的单位调 `AISetGroupScriptControlled(..., true)` 以后，0 辆被架、0 个拒绝（`-121206`、`-121251`；两边小狗都被打死，地图的 4 个标记都在，说明脚本跑了）。
- **一模一样的 MOVE 再下一次，游戏不回声**（`-122437`）：给正在开过去的坦克再下同一个点的 MOVE，Success、没有回声（两次都这样）；偏一格的 MOVE 有回声。copilot 给自己的单位会跳过这种（`BurnySink` 的 SAME_ORDER），但队友单位的指令我们看不到，`_tanks` 每 6 秒（TANK_REORDER_S）把同一个 MOVE 再发一次。模拟局 2v3 种子 1 的 6 分钟：`-121623`（AI 已经不管兵）10 个没回声，每辆新坦克两个，隔 6 秒，坦克照样开过去了。
- 改了（地图让 AI 不管兵，`_tanks` 只在坦克不再靠近时才重发 MOVE）以后：`-122657` 没回声 0 个，每辆坦克一个 MOVE，也没有拒绝。

### S10y 把电脑挪到对面，再告诉它的 AI 新家在哪（2026-12-16，2v4）

Steven 在 master 上打 2v4（`runs/20261216-134841`，Slowdive_2v4，SC2 种子 12），觉得“出生点位不公平，我们跟敌人怎么都混在一起了”。种子 12 是种子表里的（偏差 334）：一个电脑在我们这边最远那头（201.5, 74.5），离队友主基地 40.7 格、离我们 53 格；另外三个在对面（179–197 格）。plan_targets 里的 (202.5, 52.5) 是空的：那是 SC2 原来给队友的出生点，脚本把队友挪走了，plan_targets 列的是除了我们以外所有的出生点，空的也在里面（copilot 把它当成了 enemy_main）。他在 (180, 92) 开的三矿离那个电脑的主基地 27.7 格，6:20 被打。

S10s 挪过电脑，它的 AI 照旧在原来的出生点造。原因在 Blizzard 的 AI 脚本里（`Talv/sc2-data-trigger` 镜像）：`BaseAI.galaxy` 的 `AIMeleeStart` 用 `AIDeclareTown(player, c_townOne, PlayerStartLocation(player))`、`AISetMainTown`、`AIHarvest` 定主基地，波次的集结点也从主基地算；`natives.galaxy` include 了 `AI.galaxy`，所以地图脚本也能调这些 native。脚本 `docs/2v2-spikes/s10y_move_computers.py`：`Maps/Teams/Slowdive_2v4` 的变体（放 `Maps/Spikes/`，跑完删），我们挪之前先把我们这边（电脑少的那边）的电脑整体挪到对面没有电脑的出生点，再在 MeleeInitAI 之后对每个挪过的电脑做一遍 AIMeleeStart 里那几步，用新出生点。一个 SC2 进程，每局 200 游戏秒，我们只看。

- **FAIL，电脑挪不了。** 挪本身没问题：四局里电脑都到了对面（离我们 193.8 格、离队友 197.2 格），我们两家在另一边。可挪过的电脑都不玩了，没挪的照常：
  - 全套（`runs/spikes/s10y-move-computers-20261216-140843`）：种子 1 挪了虫族、神族，200 秒时 17、12 个农民，0 个建筑（没挪的 16–20 个农民、6–8 个建筑、3–6 个兵）；虫族的第二个孵化场造在它原来出生点旁边的一个主基地。种子 3 挪了人族、神族，都是 12 个农民、0 个建筑、0 个兵（没挪的 22 个农民、10–11 个建筑）。
  - 只调 `AIDeclareTown`、`AISetMainTown`，MeleeInitAI 之后马上调一次，或者 0.5 秒时调一次（`-141414`，种子 3）：一样，挪过的 12 个农民、0 个建筑。
- 不调 AI（S10s）它在旧出生点造；调了（怎么调都）它什么都不造。地图脚本挪不了电脑的家。

另外按今天的地图重跑了种子表（`docs/2v2-spikes/s10y_seed_table.py`，用 S10u 的 `play`；`runs/spikes/seedcheck-20261216-142107.json`）：出生点和 S10u 一样。2v3 六个种子电脑都在对面（离我们最近 193.8–197.2 格）；2v4 只有随机 16、定好 5 四个都在对面，另外 11 个都是一个电脑在我们这边 40.7–41.8 格（Steven 那局就是这种）。2v4 定好种族的种子 5 换种族（全虫、全人、虫人神、神人虫）出生点都一样；定好种族又搜了 21–33，没有四个都在对面的（`runs/spikes/s10u-seeds-20261216-142156`）。

**搜更多随机种族的 2v4 种子**（`docs/2v2-spikes/s10y_seed_search.py`，偏差 349）：Steven 定了保留随机种族，2v4 表里只剩随机 16、定好 5。脚本从种子 61 往上搜，用 S10u 的 `play`（每个种子 3 游戏秒），一个 SC2 进程最多 210 秒墙钟，进程之间停 30 秒。每次开 SC2 前看游戏锁：有人的局（play、开局窗口、sandbox、drill）占着、或者有 SC2 在跑却没占锁超过 2 分钟（可能是 Steven 自己开的），就停；别的会话的测试占着就等。两个种子之间看到第二个 SC2（别人的测试开了）就结束这个进程，下一个照样先等。一共最多 3600 秒 SC2，找到 4 个就停。每个种子记四个电脑的位置和离我们、离队友的距离，最近的超过 80 格才算。
- 第一次（`runs/spikes/s10y-seed-search-20261216-143344`，种子 61–85，307 秒 SC2）：**种子 78** 四个都在对面（离我们 197.2–212.4 格，离队友 193.8–211.1 格）。其余 24 个都有一个电脑在我们这边：最近 21.0（3 个）、23.4（14 个）、40.7（4 个）、41.8 格（3 个）。另一个会话的两个 simtest 在我们旁边开了 SC2，搜索按当时的规则停了。之后改成等：另一个会话的场景一个接一个跑了约 20 分钟，第二次（`-144002`）等满 10 分钟停了，第三次等的上限放到 1 小时。
- 第三次（`-145015`，种子 86–173，88 个，SC2 累计 1252 秒，中间有一次让出）：**123、156、162、163、172** 四个都在对面，找够 4 个就停了。和 78 一样，四个电脑占对面的四个出生点，离我们、离队友都是 193.8–212.4 格；我们在哪一边、我们和队友谁在哪个点各种子不同。
- 合计 61–173 共 113 个种子，6 个能用（约 1/19，1–60 里是 1 个）。其余 107 个都有一个电脑在我们这边：最近 21.0 格（15 个）、23.4（60 个）、40.7（15 个）、41.8（17 个）。种子表（偏差 349）：随机种族 16、78、123、156、162、163、172。
- 用种子 16、5 各打一局 2v4 模拟局，回放看出生点：四个电脑都在对面（`docs/progress.md` 偏差 349）。

### S10z 2v4 换 4v4 地图：让电脑一定在对面（2026-12-16）

Steven 定了保留随机种族，又说“换地图，4v4的”。我们的 2v4 用的 Slowdive 本来就是 4v4 天梯图（`Maps\Ladder2026-4v4` 七张之一）。问题不在哪张图，在出生点：八个出生点随机分，四个电脑都在一边大约 35 局一次（S10u、S10y：Slowdive 随机种族 173 个种子里 7 个）。脚本都在 `docs/2v2-spikes/s10z_*.py`，测试图放 `Maps/Spikes/`，跑完删；每次 SC2 不超过 4 分钟，窗口模式，Steven 的 SC2（Battle.net 启动的）开着时不跑。

- **API 定不了出生点**（不用开游戏）：s2clientprotocol 1.0.2 的 `RequestCreateGame` 只有地图、玩家设置、迷雾、种子、实时；`PlayerSetup` 只有类型、种族、难度、名字、AI 风格；没有出生点、队伍、游戏变体。七张图都没有 `Attributes` 文件（没有自定义游戏变体、固定玩家设置）。
- **七张 4v4 图**（`s10z_map_files.py` 读地图文件，直线距离；`s10z_map_game.py` 在游戏里，`runs/spikes/s10z-map-game-20261216-154252`，80 秒）：都是一边四个出生点。

  | 地图 | 一边内 | 两边之间 | 主基地以外的矿 | 主基地到分矿 |
  |---|---|---|---|---|
  | Slowdive | 21–53 | 179–212 | 24 | 22–40 |
  | ConcordLE | 30–96 | 132–188 | 30 | 18–25 |
  | Floodplain | 35–113 | 153–211 | 28 | 17 |
  | OldEstate | 23–59 | 94–209 | 24 | 23–43 |
  | Riptide | 21–91 | 137–186 | 28 | 18–25 |
  | TropicShores | 25–56 | 98–147 | 18 | 22–45 |
  | TuonelaLE | 27–89 | 147–201 | 26 | 20–27 |

  Slowdive 两边离得最远、一边最紧凑。地面距离（跨两边）：Riptide 182–231，Concord 221，Floodplain 202，OldEstate 176，TropicShores 186；Slowdive 有几对没量出来（探测点在不能走的格子上）。主基地斜坡上沿 2–5 格，分矿地面 26–44 格。
- **MapInfo 里的出生点分组**：出生点列表后面，Concord、Floodplain、OldEstate、TropicShores、Tuonela 还有一段：出生点 id 再列一遍（位序），然后是一组掩码，每个是一支队可以占的出生点（Concord：每边四个，每边三个、两个，1v1 每边一个）。Slowdive、Riptide 没有。API 开的 1v1 在 Concord 上只用那两个（`runs/spikes/s10z-seats-ConcordLE-20261216-161319`：八个种子，1 号玩家在两个点上各 4 次，分组的顺序不定谁在哪）；六个人时分组不管用，八个出生点随便分（`-154551`）。给 Slowdive_2v4 加六个单人分组（我们两个、对面四个）也不管用：电脑照样出生在分组外面（`runs/spikes/s10z-fewer-starts-20261216-161452`）。
- **出生点比人少**：只留对面四个出生点，六个人照样开局，1–4 号有出生点，5、6 号什么都没有（两个种子，只改 Objects 和连 MapInfo 一起改都一样）。我们总是 1 号：把电脑排在前面、我们排第五，SC2 还是让我们当 1 号（`runs/spikes/s10z-swap-20261216-161814`）；没有出生点的电脑用脚本给了初始单位，它的 AI 只造农民、不盖房子。所以“电脑当 1–4 号”这条路不通。
- **只留 6 个出生点（4+2）**：电脑在这 6 个里随机，四个都在对面是 15 局一次，比 35 局一次好，但还是要靠种子。
- **六个出生点都放在对面：成了**（`s10z_far6.py`）：Slowdive_2v4 去掉我们这边的四个出生点，在对面加两个，放在对面两个离主基地最近的分矿（110.5, 202.5）、（67.5, 155.5）（离对面主基地 27–28 格，离我们的主基地 152–157 格）。六个人全出生在对面，队伍脚本（偏差 330）把我们和队友挪到我们这边的两个主基地（这边已经没有出生点了，脚本里还记着原来八个位置）。
  - 只改 Objects（`runs/spikes/s10z-far6-20261216-162148`，种子 1–4）和连 MapInfo 的出生点列表一起改（`-162336`，种子 5–8）：八局里四个电脑每局都在对面，离我们两家最近 166.2–176.0 格；我们每局都在（184.5, 37.5）、队友在（202.5, 52.5）。
  - 出生在分矿上的电脑每局 1–2 个，60 秒时和出生在主基地的一样：15–17 个农民、2–3 个建筑。
  - 种族随便选（随机、指定、混着都行），不用种子表。代价：常有一两个电脑的“主基地”是分矿位置，离中间近一些（离我们 166 格，主基地 194 格起），它自己的主基地空着，可以去开。
- **结论（选项）**：
  1. **对面六个出生点**（上面这个）：所有阵容都公平，不用种子；要改共用的 `Slowdive_2v4`（`copilot maps make-team` 生成时改 Objects 和 MapInfo），2v3 也一样（五个人、六个点）。换别的 4v4 图也行，每张图选对面两个分矿，有分组的那五张要先试一下。
  2. **现在的种子表**：只有全随机、全指定公平，混着选只提醒。
  3. **别的 4v4 图加种子表**：每张图约 35 个种子出一个，没有更好。
- **Steven 选了 1**（2026-12-16，“照这个做”）：`copilot maps make-team` 生成 2v3、2v4 时就这样改（`copilot/team_maps.py` 的 `far_side_starts`），种子表和种族混着选的提醒都去掉了（`docs/progress.md` 偏差 349）。

### S10aa 队友的农民为什么跑到地图对面去采矿（2026-12-16，2v4）

Steven 的 2v4（`runs/20261216-194747`）里，队友主基地的矿采完以后，最多 22 个 SCV 去采对面主基地的矿，170 格外。脚本在 `docs/2v2-spikes/s10aa_*.py`；回放的数据在 `runs/spikes/s10aa-replay-20261216-194747/`（不进 git）。测试图放 `Maps/Spikes/`，跑完删；每次 SC2 不超过 4 分钟，窗口模式，Steven 的 SC2 开着时不跑。

- **回放**（`s10aa_far_mining.py`，每 10 秒，以 1 号、2 号的视角各看一遍；`s10aa_far_detail.py`，以 2 号的视角从 950 秒到 1130 秒每秒看一次）：
  - 是 2 号的 SCV，采的是 (63.5, 210.5) 那个主基地的矿，这是 SC2 原来给 2 号的出生点（2 号视角里 `start_locations` 正好少这一个）。1 号的农民到 1090 秒为止一个都没有。
  - 都是对局中间造的 SCV（tag 大）。它们先没有指令站大约 4 秒，然后拿到 `HARVEST_GATHER_SCV`（295），目标是对面的矿。有一个在主基地最后一块矿 (209, 52.5) 采完后 1 秒内就换成了对面的；有一个站在满矿的三矿 (180.5, 92.5) 旁边 (181.8, 96.0)，也被派到对面。
  - 主基地集结的那块矿 997 秒就没了；队友自己整局只派了 7 次闲农民，指令回声里没有这些。
- **spike**（`s10aa_mate_town.py`，种子 1，Slowdive_2v4 的变体，我们神族，队友人族 Medium Macro，四个随机 Medium Macro；1 秒时把队友 3 个 SCV 往中间挪 14 格，再用 debug 给 2 号造 4 个闲着的 SCV；16 秒起用地图触发器把主基地的矿都设成 25，很快采完；到 100 秒）：
  - **原样**（`runs/spikes/s10aa-mate-town-20261216-211013`）：开局就有的 3 个 SCV 一直闲在原地（13.7–14.8 格）；新造的 4 个 100 秒时离主基地 65.7–93.4 格，都往 (110.5, 202.5) 走，那是种子 1 里 2 号原来的出生点。复现了。开局就有的农民是在 `AIStart` 之前就存在的，AI 不管；新造的它管。杀矿、晚 150 秒再做，开局那批都一样不动（`-205250`、`-205531`）。
  - **在脚本里给 AI 指定城镇**（`AIDeclareTown(2, c_townOne, 队友的基地)`、`AISetMainTown`、`AIHarvest`，`-211110` 的 town）：数字跟原样一模一样。改不了 AI 的城镇。
  - **军队触发器连农民也接管**（`AISetUnitScriptControlled`，每 0.5 秒，`-211110` 的 script）：4 个里 3 个留在原地（13.8–14.3 格），1 个还是走了 65.7 格。
  - **触发器每帧跑**（`-211320`）：还是那一个走了。AI 在单位出现的那一帧就派了，早于任何周期触发器。闲着造出来的单位才会这样；训练出来的 SCV 带着基地的集结点出来，不是闲的，0.5 秒的触发器够用。
- **结论**：2v3、2v4 图的军队触发器连农民也接管（地图），队友的闲农民和远处的农民由副驾派到最近的有矿的基地（`docs/progress.md` 偏差 350）。

## S11 电脑什么时候投降、补的兵归不归它（2026-12-14，给电脑补兵）

Steven：“每次玩家好不容易攒了一大堆兵，A 过打过去赢了，电脑很快就投降了……能不能给对手加一点兵”。补兵之前要知道两件事：电脑看什么决定退出（补兵来不来得及）；debug 刷给 2 号的兵，电脑的 AI 会不会用。脚本在 `docs/reinforce-spikes/`（没注册成 `copilot spike`，ruff、mypy 不查），都是窗口模式、无人值守，占游戏锁（另一个会话占着时每 15 秒重试，最多 10 分钟）。

### S10ab 3v3 的电脑盟友：哪些种子让盟友在一边、敌人在另一边（2026-12-17）

Steven 要“添加队友的时候能不能有两种队友？一种是 Copilot 控制的队友……还有一种是普通电脑队友”，后来定了“两个 3v3 先做”：你 + 队友 + 一个电脑盟友打三个，和你 + 两个电脑盟友打三个。电脑挪不动（S10s），也没法告诉它的 AI 新家在哪（S10y），API 不设出生点和队伍（S10z），所以电脑盟友只能靠 SC2 的种子出生在我们这边（偏差 334 的办法）。按均匀随机算，Slowdive 八个出生点（每边四个）上，带队友的 3v3 约 1/9 的种子能用，两个电脑盟友的约 1/12。

脚本 `docs/2v2-spikes/s10ab_ally_seeds.py`：一个 SC2 进程里每个种子开一局 3 游戏秒（全图），我们是 1 号只看；`3v3` 是 2 号人族电脑（队友的位置）加 3 号电脑盟友，`3v3c` 是 2、3 号两个电脑盟友；敌人 4–6 号。电脑（队友的位置除外）都随机种族，`--them fixed` 都是虫族；Medium、Macro。记每家的基地；好种子：电脑盟友在同一边，敌人都在另一边（两边隔 150 格以上）。1 号（和队友）在哪不算：地图会把我们挪过去。`--map`、`--seeds` 在生成好的 3v3 图上重跑给定的种子，另外看地图有没有把我们挪到盟友那边（`placed`）。每次约 200 秒墙钟。

- 在原版 Slowdive（`Maps/Ladder2026-4v4`）上搜：
  - 带队友，随机（`runs/spikes/s10ab-ally-seeds-20261217-085836`）：1–20 里 1、6、12、13、14。
  - 带队友，指定种族（`-090221`）：1–22 里 13、14、19、20。
  - 两个电脑盟友，随机（`-090545`、`-091344`）：1–23 一个都没有（三个敌人在同一边一次都没出现，按均匀随机这样的概率约 3%），24–42 里 24、38、41。
  - 两个电脑盟友，指定种族（`-090917`）：1–19 里 14、19。每个种子各家的位置和带队友那份指定种族的完全一样（2 号是人族还是虫族不影响，跟 S10u 一样：指定的是哪个种族不影响）。种子 19 我们出生在敌人那边，所以这张图也要挪我们（`place_funcs(mate=False)`）。
- 在生成好的图上重跑表里的种子（`Maps/Teams/Slowdive_3v3_teammate`、`Slowdive_3v3`）：
  - 带队友，随机（`-091800`）：5 个都好、都挪对了：我们和队友相邻（21.0–23.4 格），离电脑盟友 21.0–41.8 格，离最近的敌人 179.4–190.2 格。
  - 带队友，指定种族（`-091907`）：4 个都好、都挪对了。
  - 两个电脑盟友，随机（`-092004`）、指定种族（`-092054`，加了种子 20：指定种族时各家位置跟带队友的一样，那边 20 是好的）：24、38、41 和 14、19、20 都好、都挪对了：我们离两个电脑盟友 22.0–41.8 格，离最近的敌人 179.4–190.2 格；种子 38 和 19 SC2 把我们放在敌人那边，地图挪了过来。
- 种子表（偏差 357，`copilot/config.py` 的 `TEAM_SEEDS`、`game.team_seeds`）：`Slowdive_3v3_teammate` 随机 1、6、12、13、14，指定 13、14、19、20；`Slowdive_3v3` 随机 24、38、41，指定 14、19、20。随机和指定混着选没有表。
- 重新生成地图（`copilot maps make-team`）后要用 `--map`、`--seeds` 再查一遍。

### S10ac 把每家的出生点写进地图（MapInfo 的 `start_loc`）（2026-12-17，2v4）

Steven 问组队局（1v3、2v3、2v4、3v3）的出生点为什么这么难控制，这应该是 SC2 的基本功能。已知的：API 没有出生点、队伍（S10z）；地图脚本挪电脑，它的 AI 照旧在 `PlayerStartLocation` 造（S10s），重新告诉它城镇以后干脆不造（S10y）；所以现在是去掉我们这边的出生点、让所有人出生在对面，再把 1、2 号挪回来（S10z，偏差 349；1v3 偏差 358），3v3 的电脑盟友靠种子表（S10ab）。

没试过的一项：编辑器“玩家属性”里每个玩家有一个“出生点”（Start Location），存在 MapInfo 的玩家表里（`start_loc`，0 是随机）。装着的 134 张图全是 0；它写的是出生点 ObjectPoint 的 Id 还是出生点列表里的序号、API 开的局认不认，都不知道（格式说明是社区逆向的 sc2-arcade-watcher `mapinfo.md`）。版本 39 的 MapInfo 里，没有 AI 名字和贴花的玩家行是 23 字节：玩家号（u8）、控制（i32）、队伍（i32，用户位是 -1）、AI 名字的 0、颜色（i32）、`start_loc`（i32，第 14–17 字节）、资源标志（u32）、贴花的 0。

脚本 `docs/2v2-spikes/s10ac_start_loc.py`：原版 Slowdive（`Maps/Ladder2026-4v4`）的变体（放 `Maps/Spikes/`，跑完删），加 2v4 的同盟（`team_maps.team_script`：1、2 对 3–6），不挪任何人（没有 `far_side_starts`、`place_funcs`），只改 1–6 号玩家行的 `start_loc`。我们是 1 号（神族，只看，全图），2–6 号都是电脑（随机种族，Medium，Macro）。钉的出生点（Id 和位置按地图的 Objects 核对过）：1 号 (184.5, 37.5)、2 号 (202.5, 52.5) 在我们这边；3–6 号是对面四个主基地 (45.5, 195.5)、(63.5, 210.5)、(46.5, 173.5)、(84.5, 210.5)。变体：`none`（原样，0）、`id`（ObjectPoint 的 Id）、`idx1`（在 MapInfo 出生点列表里的位置，从 1 数）。种子 1、12、2。一个 SC2 进程里每局 3 游戏秒，记每家第一个基地；再用管用的变体每个种子打一局 90 游戏秒，60、90 秒记每家的农民和离自己基地 20 格以内的建筑，赛后从回放的 tracker events 读每家放的每个建筑在哪、几秒、离自己基地多远（`--annotate`）。开 SC2 前和每局之前看游戏锁、SC2 进程和主 checkout 的 `runs/`，有人在玩就停。两次跑的时候脚本还叫 s10ab，回放里的地图名是 `Slowdive_s10ab_*`。

- 3 秒的局（`runs/spikes/s10ac-start-loc-20261217-102510`，9 局，95 秒墙钟）：
  - `id`：**PASS**。三个种子六家都在钉的位置上。
  - `idx1`：每个种子都和 `none` 一模一样，SC2 当它是 0（随机）。`none` 的种子 1：我们在对面 (45.5, 195.5)，3、5、6 号电脑在我们这边；种子 12：我们在 (184.5, 37.5)，3、4、6 号在我们这边；种子 2：我们在对面，3、4、6 号在我们这边。
  - 钉了以后 API 给的出生点（`game_info.start_locations`）只有另外五家的：盟友 2 号的 (202.5, 52.5) 在里面，没人用的 (163.5, 37.5)、(201.5, 74.5) 不在；`none`、`idx1` 是除了我们以外的七个。
  - `replay.details` 里每家一个队（0–5），三个变体一样：同盟脚本不改那里的队伍。
- 90 秒的局（`runs/spikes/s10ac-start-loc-20261217-102722`，`id`，种子 1、12、2，103 秒墙钟，每局 28–36 秒）：六家又都在钉的位置上。电脑 15 家次，12 家次人族、神族，3 家次虫族（种子 1、2 的 2 号，种子 2 的 6 号）。
  - 60 秒：电脑都是 16–17 个农民。人族、神族离自己基地 20 格内都是基地加两个建筑（补给站加兵营、水晶塔加传送门，第一个 18–21 秒、第二个 41–52 秒）。虫族那时基地旁只有基地：它先开矿，第二个孵化场 51–56 秒放在离主基地 21.6、26.9 格的矿上（2 号是我们这边空着的 (201.5, 74.5)，6 号是对面的 (110.5, 202.5)），血池 70–71 秒、气矿 78–80 秒，离基地 6.0–7.4 格。所以“60 秒基地旁至少两个建筑”按字面虫族不满足，原因是先开矿，不是在别处造。
  - 90 秒：电脑 17–19 个农民，基地旁 3–5 个建筑（含基地，虫族 3 个）。所有建筑除了分矿都在离自己基地 4.5–16.4 格；分矿（21.6–45.9 格，51–83 秒）都是自己主基地附近的矿：对面的 (88, 180)、(67, 155)、(110, 202)，2 号是 (201, 74)。对比 S10s 挪过的电脑：建筑离基地 41–43 格，农民停在 16–17 个，虫族不造。
- 没跑的：从 0 数的位置、Name 里的编号（脚本的 `idx0`、`name`）和队伍字段（`team01`、`team12`）：Id 已经管用，不用再试。
- **结论：能定。** 玩家行的 `start_loc` 写出生点 ObjectPoint 的 Id，API 开的局 SC2 就把这个玩家放在那里，种子、种族都不影响；电脑的 AI 从钉的出生点正常发展（它的 `PlayerStartLocation` 就是那里）。写列表里的位置不管用。格式说明里的“matches an entry in start_loc_ids”指的就是 Id（MapInfo 的出生点列表存的是 Id）。
- 对 copilot 的意思（这次没改代码）：组队图可以直接把每家钉在想要的出生点，能替换掉：
  - `copilot/team_maps.py` 的 `far_side_starts`、`FAR_EXTRA_STARTS`、`_start_list`、`far_alone_sides`：2v3、2v4、1v3 不用再去掉我们这边的出生点、在对面的分矿上加出生点，电脑也不会再出生在分矿上；
  - `place_funcs`（连同 `PLACE_CALL`、`gf_CopilotFieldNear`、`WORKER_RALLY` 的集结点修正、`PAIR_NEAR`）：我们和队友不用挪，S10t、S10v 那种挪过去的农民回旧出生点采矿、集结点留在旧出生点的问题也就没有了；
  - 3v3 的种子表（`copilot/config.py` 的 `TEAM_SEEDS`、`SEEDED_MODES`，`game.team_seeds`，`copilot/teams.py` 的 `checked_seeds`、`starts_risk`，S10ab）：电脑盟友直接钉在我们这边，种族随便选；
  - `copilot/teams.py` 的 `forget_own_start` 要改成从敌人出生点里去掉盟友的：钉了以后 API 的列表里没有我们，但有盟友；
  - 可能也不用了，没测：S10aa 的“军队触发器连农民也接管”（队友的 AI 城镇就是它真正的出生点）。

### S10ad 每次开局现写一份钉好出生点的图（2026-12-17，偏差 359）

Steven 看了 S10ac 说：“我在想，是不是我们每次启动游戏的时候，都可以把地图稍微修改一下，指定出生点。当然，这个指定也是在随机的情况下选择完再指定”，选了“每次开局现写”（Fresh each launch）。开工前要先知道四件事：`RequestCreateGame` 收不收 `Maps/` 外面（运行目录里）的绝对路径；这样开的局，回放打不打得开，图挪走以后呢；MapInfo 里有出生点分组的 12 张天梯图（S10z：Concord 的 1v1 只用分组里的出生点）钉了以后听谁的；开局写一份副本要多久。

脚本 `docs/2v2-spikes/s10ad_launch_copy.py`：一个 SC2 进程，每局 3 游戏秒，我们是 1 号（神族，只看，全图），其余是电脑（随机种族，Medium，Macro），种子 7。图从天梯原图加同盟（`team_maps.team_script`，谁都不挪）生成，再用 `copilot.start_pins` 写一份钉好的副本到运行目录：
  - `slowdive`：Slowdive 2v4，出生点由 `start_pins.seat` 抽（种子 7）；没有分组。
  - `concord`：ConcordLE 2v4（有分组），抽出来的 2、3 号对调（故意跟分组和两边对着干：一个敌人在我们这边，一个盟友在对面）。
  - `augustine`：AugustineFallLE 1v3（六个出生点，有分组），2 号钉在我们这边空着的出生点。
然后开 slowdive 的回放：先把图改名挪走开一次，再挪回来开一次。

结果（`runs/spikes/s10ad-launch-20261217-104218`，63.2 秒墙钟，每局 10.9–16.5 秒）：
- **绝对路径**：能开。burnysc2 的 `maps.Map(Path)` 原样传过去（日志 `Using absolute path`）。
- **钉的出生点压过分组**：三局每家的第一个基地都正好在钉的位置上，包括 Concord 对调的 2、3 号和 Augustine 我们这边的 2 号。
- **回放**：`replay.details` 里存的是副本的绝对路径（第 9 个字符串字段）。图挪走：`RequestStartReplay` 状态 1，错误“7 无法打开地图。”。图在：状态 4，`game_loop` 44，`map_name` Slowdive，`local_map_path` 是运行目录里的副本。所以副本要跟回放一起留着。
- **写副本的时间**：zlib 第 1 级 0.23–0.41 秒（Slowdive 3.5 MB、Concord 2.0 MB、Augustine 1.9 MB）；第 9 级（`mpq.write` 原来的默认）一张 4 MB 的图 1.74 秒。开局用第 1 级（`start_pins.LAUNCH_LEVEL`）。
- **结论**：每次开局现写可行，没有挡路的。脚本最后的打印在 cp1252 下遇到中文图名会崩（`result.json` 已经存好），后来改成只打 ASCII。

### S10ae 钉了出生点以后，军队触发器还要不要接管队友的农民（2026-12-17，2v4，偏差 359）

S10aa：2 号的战役 AI 把它看着造出来的闲农民派到它的城镇 `PlayerStartLocation(2)` 去采矿，那时地图脚本把 2 号挪过，城镇在地图对面，所以 2v3、2v4、带队友的 3v3 图的军队触发器连农民也接管（`WORKERS_SCRIPT`，偏差 350）。钉了出生点以后 2 号不挪，`PlayerStartLocation(2)` 就是它的基地。猜：可以像 2v2 那样把农民还给 AI。不假设，测。

脚本 `docs/2v2-spikes/s10ae_pinned_workers.py`：S10aa 的测法（它的 Watcher 和 judge）搬到现做的 Slowdive 2v4 队伍图上（`make_team_map`，放运行目录），按开局的办法钉（`start_pins.seat`，种子 1：1、2 号一边，3–6 号另一边），SC2 种子 1；我们神族，2 号是人族 Medium Macro 电脑（队友的位置：战役 AI 开着，副驾不指挥），四个随机 Medium Macro。1 秒时把 2 号 3 个 SCV 往中间挪 14 格，再用 debug 给它造 4 个闲着的 SCV；16 秒起地图触发器把它基地 12 格内的矿都设成 25，很快采完；到 100 秒，每 2 秒记它每个 SCV 的位置。变体：`free`（2v2 的触发器：农民归 AI）、`taken`（现在的样子：农民也接管）。

结果（`runs/spikes/s10ae-pinned-workers-20261217-111138`，81.6 秒墙钟）：
- `free`：新造的 4 个 100 秒时离基地 5.4–20.4 格，16 个 SCV 没有一个在 25 格外。中间有时一两个在 25–27 格，位置 (58–59, 210–216)：那是旁边空着的主基地 (63.5, 210.5) 的矿，离它的基地 21 格。自己的矿采完了，AI 把闲农民派到最近的矿上。S10aa 原样那次是 65.7–93.4 格、往地图对面走。
- `taken`：新造的 4 个离基地 5.9–14.6 格，从头到尾没有一个在 25 格外（没人派，闲着）。
- **结论**：钉了出生点，农民不再跑到地图对面。但 AI 还会把农民派去它没占、也不守的空主基地，副驾的队友只管自己基地 12 格内的矿（偏差 350）。所以军队触发器继续连农民也接管，闲农民只由副驾派。

### S11a 回放 Steven 赢的 7 局，从电脑那边看（`s11a_surrender_replay.py`）

- 做法：`RequestStartReplay(observed_player_id=2, disable_fog=True)` 回放 `runs/<局>/replay.SC2Replay`，每 22 帧记一次两边的农民、兵（个数、人口、`calculate_unit_value` 的价值）、基地、生产建筑、建筑种类、电脑的钱和人口、分数（击杀、损失）、聊天。一局回放 54–118 秒墙钟（上限 220 秒）。
- 局：`20261126-094245`（人族 Hard）、`20261127-180521`、`20261129-153551`（虫族 Hard）、`20261204-172623`、`20261206-210858`、`20261210-102755`、`20261210-134803`（虫族 Harder）。证据 `runs/spikes/s11a-surrender-<局>-<时间>/`（这个 worktree 的 `runs/`），`samples.jsonl` 和 `result.json`；`s11a_table.py` 打印每局最后 150 秒。
- **电脑一次都没打字**（回放里看得到 1 号副驾的聊天，所以聊天是录进去的）：退出就是一声不响地离开。
- **退出前它的兵早就没了**：7 局都是兵力不到我们的 10% 以后 30 秒到 4 分钟才退。最后的样子：只剩 1 个建筑（094245、172623、134803），或者没有基地、没有生产建筑、几个农民加几个建筑（180521：毒爆巢和气矿；153551：4 个农民、7 个建筑）。所以它不是一打输就退，是家快被拆光才退。
- **赢的那一仗**：`s11a_trigger.py` 按“60 秒里杀掉它 1500 以上的兵（且不少于我们兵力的 30%）、我们亏的不到杀掉的 60%、它的兵剩不到我们的 30%、我们的兵至少 2000”扫这些样本：7 局都触发，第一次在结束前 157、412、30、199、150、337、148 秒；每次触发时电脑都还有基地和生产建筑。153551 那局只早了 30 秒（最后一仗就把它打光了）。只扫了赢的局，输的局、打得难分难解的局没扫。

### S11b debug 刷给电脑的兵，和它退不退（`s11b_spawned_units.py`）

一局 Simple64，我们人族对电脑虫族（Harder，Power），不是实时，`game_step` 8，全图打开：
- A（10 秒）：给 2 号刷 10 蟑螂、16 跳虫（它主矿朝地图中间 8 格），给我们刷 16 枪兵、4 掠夺者、2 医疗运输机。
- B（70 秒）：我们 A 它的主基地。
- C（它的兵没了或 130 秒）：除了主基地和 4 个农民全杀掉，我们的兵停在离主基地 `--away` 格（默认 12）。`--c-spawn`：C 之后 10 秒在它主基地后面 5 格再刷一次 A 那波兵。230 秒结束。

结果（`runs/spikes/s11b-spawned-20261214-084728`、`-084936`、`-085000`、`-085526`、`-085554`，每局 21–51 秒墙钟）：
- **刷出来的兵归电脑的 AI**：26 个兵 10 秒内挪了大约 10 格摆成防守的样子，停在那里；我们打过去它们还手。
- **它们不自己打出来**：`--away 25 --c-spawn`（`-085000`）补的那波在家里待了 110 多秒，一直没出来。
- **兵堵门口它就退**：只剩主基地加 4 个农民、我们的兵离 12 格时，C 之后大约 58 秒（`-084728`）、72 秒（`-085526`）电脑退出（我们 Victory），没打字。
- **兵离得远它不退**：`--away 25`（`-084936`）126 秒没退。
- **补了兵它不退**：`--away 12 --c-spawn`（`-085554`）补的那波和我们打起来（我们 11 个兵剩 2 个），到 230 秒都没退。

结论：要在打赢那一仗之后、它的家被拆光之前补；补的兵它会用来守家、还手，所以能“再打一仗”，但要你打过去，它不会反推。它退了就来不及了，所以默认在打赢后由教练问（Steven 选了“提醒”）。做成功能以后的场景：`copilot scenario reinforce`（`docs/progress.md` 偏差 264）。

## R1 不关 SC2 重新开始一局（2026-12-16）

Steven 在 `copilot play` 里用 SC2 自己菜单的“重新开始”（`runs/20261216-104423`）：SC2 断开了 API 连接，burnysc2 报 `ClientConnectionResetError`，kill switch 把 SC2 关了；用“离开”（`runs/20261216-092116`）时状态 in_game → launched，再报 “A game has not been started yet”。他问能不能无缝重开，选了“先做 spike”。脚本和英文结果在 `docs/restart-spikes/`（`r1_restart.py`、`r1_table.py`、`README.md`），证据在这个 worktree 的 `runs/spikes/r1-restart-*`，每次 25–110 秒墙钟（`menu --self-test` 有一次因为我把局数给多了，跑了 189 秒）。

- **API 重开（RequestRestartGame）能用**：我们一个 API 客户端加电脑算单人局，Slowdive_2v3 带四个电脑也一样。18 次都成功（in_game、没有错误、`need_hard_reset` 为 false）。SC2 进程和窗口句柄不变，窗口没动过、没最小化；实时局重开后还是实时（每秒 22 个 game loop）。
- **时间**（请求到新一局副驾第一步）：Simple64 约 5 秒（4.5–5.7），Slowdive_2v3 非实时 7.2–7.5 秒、实时 11.9–12.8 秒（响应 7.6–8.5 秒；这张图实时局开始后 SC2 还要停 3.6–4 秒才走钟，新开也一样）。对比重新启动 SC2：Simple64 15.4–17.3 秒，Slowdive_2v3 19.5–23.4 秒（你的两局 2v3 从建运行目录到 in_game 是 18.5、22.7 秒）。
- **种子**：重开沿用建局时的种子，2v3 种子 9、1 每次出生点都一样；Simple64 不给种子时每次重开出生点会变。
- **副驾能干净地重来**：同一个 burnysc2 Client 和 player id，每局一个新的 CopilotBot（`_play_game_ai` 放进循环）。真副驾 2v3（神族，实时）三局都一样：20 游戏秒 223 步，指令 5 发 5 回，没有行为报错，队友用银行标记；1v1 人族 13 发 13 回。重开不重新加入，加入时的界面选项还在（每次观察都有 `feature_layer_data`、`ui_data`，auto_group 要用）。要做的：重置 Client 的 `_game_result` 和调试绘制状态，自己调 `on_end`（关语音、热键，解冻 gc），每局新的运行目录、telemetry、summary；重开前存回放（0.06 秒，每个回放只有自己那一局）。
- **同一个进程开新局（leave、create、join）**也行，时间一样（Simple64 5.6 秒，Slowdive_2v3 实时 12.1–12.6 秒），还能换种子或阵容。
- **组队图**：Slowdive_2v3 种子 9、1，每次 API 重开和每次新局后地图脚本都重新跑了：我们的星灵枢纽在挪过去的位置（和第一局一样），队友在旁边，三个银行标记在、矿的那个 51 涨到 171–176（触发器在跑），队友的基地 1 秒时没有指令（战役 AI），农民集结点离枢纽 6 格，新探机在家采矿（7.4 格）。
- **菜单的“重新开始”和“离开”**：无人值守的局没法点菜单（副驾不模拟键鼠），所以只有你的两份日志和下面的复现：
  - “离开”：连接还在，回的状态是 launched；API 的 RequestLeaveGame 一样。
  - “重新开始”：SC2 关掉连接（“Connection already closed”，然后 `ClientConnectionResetError`）。把 SC2 杀掉时报的是完全一样的两个错，所以光看错误分不出是重开还是 SC2 退出或崩溃。区别在 SC2 还在不在：杀掉以后 kill switch 打 `KILLED`（进程已经没了），你那局重开的日志里没有 `KILLED`（被关时 SC2 还在跑）。只有这一个样本。
  - 局中断开后重连可以：我们自己关掉连接，SC2 马上接受新连接，状态 in_game，游戏一直在走，新连接能发指令，新的 bot 能接上，还能在新连接上 API 重开。
  - **没核实**：菜单“重新开始”之后 SC2 接不接受新连接、重开的那局是不是 in_game。要你来跑一次（见 `docs/manual-test.md` 的“R1”）。
- **建议**：
  1. 做 `!restart`：走 RequestRestartGame（出错或 `need_hard_reset` 时退回同进程开新局）。1v1 约 5 秒、2v3 约 8 秒（12 秒开始走钟），窗口不关，副驾全新、自己的运行目录。要在 `copilot/runner.py` 里自己写主持循环代替 burnysc2 的 `run_game`，再加一个聊天词让 CopilotBot 结束这一局的循环。
  2. 菜单“重新开始”：先跑上面那次人工检查。如果重开的局能在新连接上 in_game，连接断了且 2 秒后 SC2 还在就重连接上，和 `!restart` 一样快，不用重启；不行的话，只在 SC2 还在时重新启动（Simple64 16–17 秒，2v3 约 20–24 秒，窗口会关掉再开）。SC2 没了或“离开”（launched）照旧结束。
  3. 什么都不做：菜单重开会报错、SC2 被关，你得自己再开一局（2v3 加载约 20–24 秒，再加你自己操作的时间）。
