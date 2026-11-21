# Phase 0 spike 结果

每个 spike 跑完后，终端会打印 summary，并写出 `runs/spikes/<id>-<时间>/summary.json`。把结论、关键数字和一小段日志抄到对应小节；运行目录不进 git，这份文件就是长期记录。需要人操作的步骤见 `docs/manual-test.md`。

## 环境

第一次运行任意 spike 后填写；数值来自运行目录的 `meta.json` 和 `events.jsonl` 里的 `start` 事件。

| 项 | 值 |
| --- | --- |
| macOS | |
| 芯片 | Apple Silicon M4 Pro |
| StarCraft II build（`Base` 号 / `base_build`） | |
| SC2 可执行文件架构（`sc2_binary_archs`） | |
| `SC2PATH` | |
| burnysc2 / pynput / Python | |

## 闸门 G0 汇总

S1–S3 必须有结论。S2 失败时停下，由 Steven 决定是否改走方案 B（2v2 共享控制）。S3 的结论写回设计文档第 5 节。S4–S6 失败时按各节写好的备选方案处理，不阻塞。

| Spike | 结论 | 运行目录 | 日期 |
| --- | --- | --- | --- |
| S1 环境 | | | |
| S2 共控 | | | |
| S3 人类动作可见性 | | | |
| S4 标注 | | | |
| S5 聊天 | | | |
| S6 输入与语音 | | | |
| S7 性能 | | | |

---

## S1 环境

- 命令：`uv run copilot spike s1`（无人值守，约 1 分钟）
- 通过标准：游戏窗口打开，运行 60 秒游戏时间无报错（summary 里 `verdict: PASS`，`result: Tie`）。
- 结论：
- 证据：`status_prints`=，`game_seconds`=，`wall_seconds`=，`error`=
- 日志片段：

```text
```

- 后续动作：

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
