# Phase 0 spike 结果

每个 spike 跑完后，终端会打印 summary，并写出 `runs/spikes/<id>-<时间>/summary.json`。把结论、关键数字和一小段日志抄到对应小节；运行目录不进 git，这份文件就是长期记录。需要人操作的步骤见 `docs/manual-test.md`。

## 环境

第一次运行任意 spike 后填写；数值来自运行目录的 `meta.json` 和 `events.jsonl` 里的 `start` 事件。

| 项 | 值 |
| --- | --- |
| macOS | 27.2.1 |
| 芯片 | Apple Silicon M4 Pro |
| StarCraft II build（`Base` 号 / `base_build`） | Base98745（5.0.17.98745，来自 `.build.info`）；`base_build` 要等对局真正开始才有 |
| SC2 可执行文件架构（`sc2_binary_archs`） | x86_64（经 Rosetta 2 运行） |
| `SC2PATH` | `/Volumes/Backup/Games/StarCraft II`（项目默认值） |
| burnysc2 / pynput / Python | 7.3.0 / 1.8.2 / 3.12.12 |

## 闸门 G0 汇总

**G0 状态：BLOCKED（2026-11-21）**，项目暂停，恢复计划见 `docs/progress.md`。

S1–S3 必须有结论。S2 失败时停下，由 Steven 决定是否改走方案 B（2v2 共享控制）。S3 的结论写回设计文档第 5 节。S4–S6 失败时按各节写好的备选方案处理，不阻塞。

| Spike | 结论 | 运行目录 | 日期 |
| --- | --- | --- | --- |
| S1 环境 | FAIL：这个 build 开不了 bot API，见 S1 小节 | `runs/spikes/s1-20261121-085850`、`runs/spikes/s1-20261121-090956` | 2026-11-21 |
| S2 共控 | 未运行（G0 BLOCKED） | | |
| S3 人类动作可见性 | 未运行（G0 BLOCKED） | | |
| S4 标注 | 未运行（G0 BLOCKED） | | |
| S5 聊天 | 未运行（G0 BLOCKED） | | |
| S6 输入与语音 | 未运行（G0 BLOCKED） | | |
| S7 性能 | 未运行（G0 BLOCKED） | | |

---

## S1 环境

- 命令：`uv run copilot spike s1`（无人值守，约 1 分钟）
- 通过标准：游戏窗口打开，运行 60 秒游戏时间无报错（summary 里 `verdict: PASS`，`result: Tie`）。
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
- 自动检查（summary）：
  - `bot_moves`=，`bot_moves_effective`=
  - `selection_changed_during_bot_move_loops`=（应为空，或能用人类当时的操作解释）
  - `bot_unit_became_selected_loops`=（应为空）
  - `ui_data_present`=（观测里是否带编队信息）
- Steven 的观察：
  - Phase A 人类操作是否正常：
  - Phase B 选中框是否被 bot 改变：
  - 编队 1 是否被 bot 改变：
- 结论：（PASS / FAIL；FAIL 则停止并决定是否改走方案 B）
- 日志片段：

```text
```

## S3 人类动作可见性【需人工】

- 命令：`uv run copilot spike s3`（72 秒）
- 结论三选一：
  - (a) 人类命令带 `unit_tags`，可见
  - (b) 可见但不带 tags，需要用 `is_selected` 补全
  - (c) 不可见，只用信号 B
- summary 的建议：`suggested_outcome`=
- 各窗口计数（`per_window`）：

| 窗口 | actions | raw_unit_commands（带 tags / 不带） | 其他种类（kind:…） | selection_changes |
| --- | --- | --- | --- | --- |
| quiet | | | | |
| h_move_one | | | | |
| h_move_box | | | | |
| h_stop | | | | |
| select_only | | | | |
| h_train | | | | |
| h_attack_move | | | | |
| bot_only | | | | |
| h_group | | | | |
| h_queue | | | | |

- bot 自己的 raw 指令是否出现在 actions 里（`bot_command_echoed_in_actions`）：
- 只选中、不下命令是否产生 unit command（`select_only_produced_unit_commands`）：
- Steven 确认每个 h_* 步骤都做了：（是 / 漏了哪些）
- 最终结论：
- 写回设计文档第 5 节：（已写 / 待写）
- 日志片段（一条人类命令的 `obs_action` 原文）：

```json
```

## S4 标注

- 命令：`uv run copilot spike s4`（60 秒，需要看一眼画面）
- 通过标准：画面上可见。
- 观察：
  - 农民和主基地的彩色圆圈（`debug_sphere_out`）：
  - 农民头上的 ASCII 标签 `AI-4`…（`debug_text_world`）：
  - 中文标签 `AI·躲` / `AI·散`…：（正常显示 / 方框 / 不显示）
  - 左上角 ASCII 状态行（`debug_text_screen`）：
  - 左上角中文和 ✓ 状态行：
- 结论：（不可见则改用本地网页状态页 `http://127.0.0.1:8765`；中文不显示则标签改用 ASCII）
- 截图（可选）：

## S5 聊天【需人工】

- 命令：`uv run copilot spike s5`（60 秒）
- 通过标准：`self.state.chat` 读到 `!test`。
- 证据：`expected_received`=；`messages` 里的 `player_id` / `own_player`：；`action_chat_entries`：
- 中文消息是否原样收到（可选步骤）：
- 结论：
- 日志片段：

```text
```

## S6 输入与语音【需人工】

- 命令：`uv run copilot spike s6`（2 分钟）
- 通过标准：SC2 在前台时 pynput 能收到 `mouse5` / `F13`；这些键不触发 SC2 自身功能；`say -v Tingting` 非阻塞播放且不造成卡顿。

| 输入 | pynput 收到（次数） | SC2 有没有反应 | `sc2_action_after_input` 记录 |
| --- | --- | --- | --- |
| F13 | | | |
| F14 | | | |
| F15 | | | |
| F16 | | | |
| mouse4 | | | |
| mouse5 | | | |

- 侧键实际发出的输入（`other_inputs_seen`，鼠标驱动可能把侧键映射成别的键）：
- `say_popen_ms`：p50= p95= max=
- `step_interval_ms_speaking` 与 `step_interval_ms_silent`：p50 / p95 / max =
- `queue_latency_ms`（按键到 on_step 看见）：p50= p95=
- 播放时是否感到卡顿（Steven）：
- 结论：（键冲突或收不到时在配置里换键，第 7 节）

## S7 性能

- 命令：`uv run copilot spike s7`（无人值守，90 秒）
- 记录（来自 summary 的 `phases`）：

| game_step | steps_per_s | loops_per_s | loops_per_step_mean | steps_with_extra_loops | interval_ms p50 / p95 / max | burnysc2_step_ms p50 / p95 / max |
| --- | --- | --- | --- | --- | --- | --- |
| 4 | | | | | | |
| 2 | | | | | | |
| 1 | | | | | | |

- 说明：`burnysc2_step_ms` 只含 burnysc2 的 `issue_events` 和 `on_step`；观测往返、状态解析和发送指令都算在 `interval_ms` 里。
- 结论：Phase 1 采用的 `game_step` 是：（理由：躲技能目标反应时间 < 150 ms，第 3 节）
