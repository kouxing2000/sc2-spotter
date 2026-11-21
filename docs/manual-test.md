# 人工测试步骤

这里写的是需要 Steven 在 Mac 前操作或观察的步骤。Phase 0 包括 S2、S3、S5、S6（【需人工】），以及只需要看一眼画面的 S4。Phase 1 起的抢回、热键、聊天命令、语音测试也追加到这里。

每个 spike 结束时，终端会打印 summary 和运行目录（`runs/spikes/<id>-<时间>/`）。把结论和你的观察填进 `docs/spike-results.md` 对应的小节。

## 通用准备（每次开始前）

1. 插上外置硬盘 `Backup`，在终端里进入仓库目录：`cd ~/workspaces/git/sc2_assist`。
2. 运行 `uv run copilot preflight`，确认最后一行是 `result: READY`。不是的话，按它打印的 `fix:` 处理。
3. spike 会自己启动一个 StarCraft II 窗口，不需要先打开 Battle.net。把终端窗口放在游戏窗口旁边：终端会打印当前步骤，游戏窗口左上角也会显示同样的提示。
4. 游戏窗口出现后，先点一下窗口内部，让它获得键盘焦点。
5. 想中途停止：在终端按 Ctrl+C。summary 会显示一个连接错误并判为 FAIL，这一次的结果作废，重新运行即可。

---

## S2 共控

- 命令：`uv run copilot spike s2`
- 时长：1 分 45 秒（游戏时间到 1:45 自动结束）
- 目的：人和 bot 同时控制同一方时，人的操作是否正常；bot 的指令是否生效；bot 是否会改变你的选中和编队。

**Phase A，0:00–0:45（左上角黄字 `S2 PHASE A`）：bot 不发任何指令**

1. 框选 3–4 个农民，右键点地面，确认他们走过去。
2. 点主基地（Command Center），造 1–2 个农民。点按钮或用快捷键都可以。
3. 框选另外 2 个农民，按 Ctrl+1 编成 1 队。点一下别处取消选中，再按 1，确认这 2 个农民被选中。
4. 再做几次平常的操作：移动视角、让农民回去采矿。

观察：所有操作和平时一样响应。

**Phase B，0:45–1:45（左上角橙字 `S2 PHASE B`）：bot 每 3 秒移动一次带紫色圆圈和 `BOT` 字样的农民**

5. 选中几个别的农民（不要选 `BOT` 那个），然后不动鼠标，看 bot 移动 `BOT` 农民时你的选中框有没有变化。
6. 每隔十来秒按一次 1，确认 1 队还是原来那 2 个农民。
7. 给你选中的农民下几次移动命令，确认仍然正常。

观察：`BOT` 农民大约每 3 秒来回走一次；你的选中和 1 队不受 bot 的动作影响。终端每次 bot 移动打印一行，如果出现 `<-- selection changed`，回想当时你自己有没有在点选。

**记录**：summary 里的 `bot_moves`、`bot_moves_effective`、`selection_changed_during_bot_move_loops`、`bot_unit_became_selected_loops`、`ui_data_present`，以及你对三条通过标准（人类操作正常 / bot 指令生效 / 选中和编队不变）的判断。

**失败时**：人的操作不正常，或者 bot 改变了你的选中或编队，都算 S2 失败。按闸门 G0 停止，由你决定是否改走方案 B（2v2 共享控制）。

---

## S3 人类动作可见性

- 命令：`uv run copilot spike s3`
- 时长：72 秒
- 目的：确定人类命令能不能从观测里看到（结论 a / b / c），以及 bot 自己的 raw 指令会不会混进来。

先通读下面这张时间表。每个步骤只有 6 秒，在当前步骤时间内做完，屏幕上同时会显示下一步要做什么。

| 步骤 | 游戏时间 | 窗口 | 要做的事 |
| --- | --- | --- | --- |
| 0 | 0:00–0:10 | `ready` | 准备：框选 2 个农民，按 Ctrl+1 |
| 1 | 0:10–0:16 | `quiet` | 手离开键鼠，什么都不做（基线） |
| 2 | 0:16–0:22 | `h_move_one` | 点选 1 个农民，右键点地面 |
| 3 | 0:22–0:28 | `h_move_box` | 框选 3 个以上农民，右键点地面 |
| 4 | 0:28–0:34 | `h_stop` | 保持这些农民选中，按 S（停止） |
| 5 | 0:34–0:40 | `select_only` | 框选几个农民，不下任何命令 |
| 6 | 0:40–0:46 | `h_train` | 点主基地，造 1 个农民 |
| 7 | 0:46–0:52 | `h_attack_move` | 选 1 个农民，按 A，再左键点地面 |
| 8 | 0:52–0:58 | `bot_only` | 手离开键鼠：这一步由 bot 自己移动一个农民 |
| 9 | 0:58–1:04 | `h_group` | 点主基地，按 1，再右键点地面 |
| 10 | 1:04–1:10 | `h_queue` | 选 1 个农民，按住 Shift 右键点两个不同的位置 |

要点：

- 漏了或做错了某一步，就等它结束后整个重跑一次，这样每个窗口里只有那一种操作。
- 用默认快捷键：S 是停止，A 是攻击移动，Ctrl+数字编队。

**记录**：summary 里的 `suggested_outcome`、`per_window`、`command_windows_without_unit_commands`、`command_windows_with_untagged_commands`、`select_only_produced_unit_commands`、`bot_command_echoed_in_actions`。再写一句：你是否每个 `h_*` 步骤都做了。

**判断**：`suggested_outcome` 是按各窗口的计数推出的建议，前提是你确实做了每一步。只有原始 unit command 才算“看得到的命令”，选中、编队调用、移动镜头不算。哪个 `h_*` 窗口出现在 `command_windows_without_unit_commands` 里，说明要么漏了这一步，要么这种命令 bot 看不到；同时出现在 `command_windows_with_other_actions_only` 里，说明 bot 只看到了界面动作。最终结论 (a) / (b) / (c) 写进 `docs/spike-results.md`，再写回设计文档第 5 节。

---

## S4 标注（只需看一眼）

- 命令：`uv run copilot spike s4`
- 时长：60 秒
- 目的：确认 debug draw 在 realtime 对局里看得见，以及中文和 ✓ 能不能显示。

看这些东西有没有出现（镜头需要对着自家基地，开局时默认就是）：

1. 离主基地最近的 8 个农民身上各有一个彩色圆圈（红、绿、蓝、黄轮换）。
2. 头 4 个农民头上显示中文标签 `AI·躲`、`AI·散`、`AI·撤`、`AI·闪`；其余农民显示 `AI-4`…`AI-7`。
3. 主基地有白色圆圈和 `CC ascii` 字样。
4. 左上角有两行绿字：一行 ASCII（`S4 ASCII status line | t= … | leased 2`，秒数会变），一行 `Copilot ON | 躲✓ 散✓ 撤✗ 闪✓ | 接管 2`。

**记录**：上面每一项看得见吗？中文和 ✓ 是正常显示、显示成方框，还是根本不显示？可以截一张图（Cmd+Shift+4）。

---

## S5 聊天

- 命令：`uv run copilot spike s5`
- 时长：60 秒（到时自动结束）
- 目的：确认你在游戏聊天框里输入的消息，bot 能从 `self.state.chat` 读到。

1. 游戏窗口获得焦点后，按 Enter 打开聊天框。
2. 输入 `!test`，按 Enter 发送。
3. 终端应打印 `[s5] PASS: '!test' received in self.state.chat`，左上角提示变成绿色。
4. 可选：再按 Shift+Enter（发给所有人），输入 `中文测试`，按 Enter，看终端能否原样打印这条中文。
5. 游戏时间到 1:00 自动结束。

**记录**：`expected_received`、`messages` 里每条消息的 `player_id` 和 `own_player`、`action_chat_entries`（聊天是否也出现在观测的 actions 里）、中文是否原样收到。

---

## S6 热键与语音

- 命令：`uv run copilot spike s6`
- 时长：2 分钟
- 目的：游戏在前台时，pynput 能否收到 F13–F16 和鼠标侧键；这些键会不会触发游戏自身功能；`say -v Tingting` 播放时游戏是否卡顿。

**先做一次的准备**

1. 系统设置 → 隐私与安全性 → 辅助功能：打开你运行命令的终端 App（Terminal 或 iTerm 等）。
2. 系统设置 → 隐私与安全性 → 输入监控：同一个终端 App 也打开。
3. 退出并重新打开这个终端。缺权限时，spike 在启动游戏前会以退出码 3 结束，并说明要开哪一项。
4. 用 Logitech Options+ 之类的鼠标软件给侧键改过功能的话，先不用改回来。spike 会记录侧键实际发出的是什么。

**步骤**

5. 运行命令，点一下游戏窗口让它获得焦点。
6. 依次按下面的键，每个键之间停 2 秒：F13、F14、F15、F16、鼠标后侧键（mouse4）、鼠标前侧键（mouse5）。
   - 每收到一个，终端打印一行，并播报“收到 F13”“收到 侧键四”等。
   - 左上角的 `Not seen yet:` 列表会逐个变短。
7. 每按一个键，看游戏有没有反应：视角跳动、选中变化、弹出菜单、声音、编队变化等。
8. 游戏时间 0:05 起，每 15 秒会播放一句较长的中文。播放时移动农民、滚动视角，感觉一下画面和操作有没有卡顿。
9. 2:00 游戏自动结束。

**记录**：`target_keys_seen`、`mouse_buttons_seen`、`other_inputs_seen`（侧键没被识别成 mouse4/mouse5 时，看这里收到的是什么）、`say_popen_ms`、`step_interval_ms_speaking` 和 `step_interval_ms_silent`、`sc2_actions_within_0.5s_of_an_input`，以及你对“游戏有没有对这些键做出反应”和“播放时有没有卡顿”的判断。

**异常情况**：spike 进程意外退出（启动监听时或按键时），或 summary 里 `listeners_alive_after_1s` 有 `false`，就把终端里的报错完整复制到 `docs/spike-results.md` 的 S6 小节。
