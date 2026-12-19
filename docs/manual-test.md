# 人工测试步骤

这里写的是需要 Steven 在 Mac 前操作或观察的步骤。Phase 0 包括 S2、S3、S5、S6（【需人工】），以及只需要看一眼画面的 S4。Phase 1 起的抢回、热键、聊天命令、语音测试也追加到这里。

每个 spike 结束时，终端会打印 summary 和运行目录（`runs/spikes/<id>-<时间>/`）。把结论和你的观察填进 `docs/spike-results.md` 对应的小节。

在 Windows 上恢复项目时，先按文末的“Windows 环境准备”做一次。下面的“通用准备”和各个 spike 的步骤是按 Mac 写的，在 Windows 上的差别见 `docs/progress.md` 的恢复计划。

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

- 命令：`uv run copilot spike s3`（Windows 上用 `C:\Users\<you>\.local\bin\uv.exe run copilot spike s3`）
- 时长：177 秒（约 3 分钟）
- 目的：确定人类命令能不能从观测里看到（结论 a / b / c），以及 bot 自己的 raw 指令会不会混进来。

先通读下面这张时间表。开头有 15 秒准备时间。之后每一步之前有 4 秒暂停：屏幕上显示橙色的 `S3 PAUSE` 和下一步要做什么，这段时间里手不要动。暂停里的操作只算进 `pause`，不算进任何一步。每一步有 12 秒，屏幕上显示黄色的 `S3 STEP n/10` 和 `DO: …`。终端里每换一个窗口也会打印一行同样的内容。

| 步骤 | 游戏时间 | 窗口 | 要做的事 |
| --- | --- | --- | --- |
| 准备 | 0:00–0:15 | `ready` | 框选 2 个农民，按 Ctrl+1 |
| 1 | 0:19–0:31 | `quiet` | 手离开键鼠，什么都不做（基线） |
| 2 | 0:35–0:47 | `h_move_one` | 点选 1 个农民，右键点地面 |
| 3 | 0:51–1:03 | `h_move_box` | 框选 3 个以上农民，右键点地面 |
| 4 | 1:07–1:19 | `h_stop` | 保持这些农民选中，按 S（停止） |
| 5 | 1:23–1:35 | `select_only` | 框选几个农民，不下任何命令 |
| 6 | 1:39–1:51 | `h_train` | 点主基地，造 1 个农民 |
| 7 | 1:55–2:07 | `h_attack_move` | 选 1 个农民，按 A，再左键点地面 |
| 8 | 2:11–2:23 | `bot_only` | 手离开键鼠：这一步由 bot 自己移动一个农民 |
| 9 | 2:27–2:39 | `h_group` | 点主基地，按 1，再右键点地面 |
| 10 | 2:43–2:55 | `h_queue` | 选 1 个农民，按住 Shift 右键点两个不同的位置 |

要点：

- 每一步只做一次，做完就停手，等下一次暂停。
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
- 目的：游戏在前台时，pynput 能否收到 F13–F16 和鼠标侧键；这些键会不会触发游戏自身功能；中文语音播放时游戏是否卡顿。语音在 Mac 上是 `say -v Tingting`，在 Windows 上是 SAPI 的中文语音（例如 Microsoft Huihui Desktop），由 PowerShell 播放。

**先做一次的准备（Mac）**

1. 系统设置 → 隐私与安全性 → 辅助功能：打开你运行命令的终端 App（Terminal 或 iTerm 等）。
2. 系统设置 → 隐私与安全性 → 输入监控：同一个终端 App 也打开。
3. 退出并重新打开这个终端。缺权限时，spike 在启动游戏前会以退出码 3 结束，并说明要开哪一项。
4. 用 Logitech Options+ 之类的鼠标软件给侧键改过功能的话，先不用改回来。spike 会记录侧键实际发出的是什么。

**先做一次的准备（Windows）**

1. 装中文语音（要管理员权限）：设置 → 时间和语言 → 语言。
   - “中文(中华人民共和国)”已经在首选语言列表里（2026-11-22 查过），但系统里还没有中文语音：点它 → “选项”，在语音（“语音”或“文本到语音转换”）那一项点“下载”。
   - 列表里没有中文的话：“添加首选语言” → 中文（简体，中国），勾选“文本到语音转换”，取消勾选“设置为我的 Windows 显示语言”。
2. 在 PowerShell 里进入仓库目录，运行 `uv run copilot spike s6`。游戏启动前，S6 的 preflight 会：
   - 打印 `[s6] this process is elevated` 或 `not elevated`。终端不需要“以管理员身份运行”：spike 启动的 SC2 和它是同一个权限级别。
   - 检查键盘和鼠标的全局监听能否运行。Windows 上不需要隐私权限。
   - 打印用的中文语音，例如 `[s6] voice: Microsoft Huihui Desktop (zh-CN)`，再用同一条命令静音试读一句。
   - 没有可用的中文语音时，以退出码 3 结束，并说明怎么装。如果它说中文语音只有 OneCore 版本（System.Speech 用不了），先停下，把这段话原样记进 `docs/spike-results.md` 的 S6 小节，不要手动改注册表。
3. 鼠标软件同 Mac 第 4 条：改过侧键的功能也先不用改回来。
4. 键盘：F13–F16 要用带这几个键的外接键盘，MacBook Pro 自带的键盘没有。Boot Camp 的键盘驱动可能把 Apple 键盘的 F13–F15 换成 Print Screen、Scroll Lock、Pause，这时它们出现在 `other_inputs_seen` 里（`print_screen`、`scroll_lock`、`pause`）。SC2 可能把 Print Screen 当截图键、Pause 当暂停键，按的时候注意游戏有没有截图或暂停。

**步骤**

5. 运行命令，点一下游戏窗口让它获得焦点。
6. 依次按下面的键，每个键之间停 2 秒：F13、F14、F15、F16、鼠标后侧键（mouse4）、鼠标前侧键（mouse5）。
   - 每收到一个，终端打印一行，并播报“收到 F13”“收到 侧键四”等。Windows 上这一行末尾还有当时的前台程序，应该是 `foreground SC2_x64.exe`。
   - 左上角的 `Not seen yet:` 列表会逐个变短。
7. 每按一个键，看游戏有没有反应：视角跳动、选中变化、弹出菜单、声音、编队变化等。
8. 游戏时间 0:05 起，每 15 秒会播放一句较长的中文。播放时移动农民、滚动视角，感觉一下画面和操作有没有卡顿。
   - Windows 上每句语音由一个新的 PowerShell 进程播放，按键后大约半秒到一秒才出声（PowerShell 启动和加载语音库）。这不算失败，要看的是游戏卡不卡。
9. 2:00 游戏自动结束。

**记录**：`target_keys_seen`、`mouse_buttons_seen`、`other_inputs_seen`（侧键没被识别成 mouse4/mouse5 时，看这里收到的是什么）、`say_popen_ms`、`voice_exits`、`step_interval_ms_speaking` 和 `step_interval_ms_silent`、`sc2_actions_within_0.5s_of_an_input`，以及你对“游戏有没有对这些键做出反应”和“播放时有没有卡顿”的判断。

- Windows 上再记：`voice`、`foreground_when_input_seen`（按键时的前台程序，应该都是 `SC2_x64.exe`）、`spike_elevated`、`sc2_elevated`、`uipi_risk`。
- `voice_exits` 里应该只有 `"0"`（正常播完）和 `interrupted`（被下一句打断）。有别的退出码，说明那几句没有播出来。

**异常情况**：

- spike 进程意外退出（启动监听时或按键时），或 summary 里 `listeners_alive_after_1s` 有 `false`，就把终端里的报错完整复制到 `docs/spike-results.md` 的 S6 小节。
- Windows：终端出现 `WARNING: SC2 elevated=...`，或 summary 里 `uipi_risk` 是 `true`，说明 SC2 以比 spike 高的权限运行，Windows 可能不把它前台时的按键交给 spike（UIPI）。把这一行复制下来。
- Windows：终端出现 `voice line not started`，或 `voice_exits` 里有 `popen_error`，多半是 Windows Defender 拦下了 PowerShell 命令。看“Windows 安全中心 → 病毒和威胁防护 → 保护历史记录”，把记录和终端里的报错一起抄下来。

---

## Windows 环境准备（在 Intel Mac 上用 Boot Camp，恢复项目时做一次）

macOS 上不用另外装软件：Boot Camp 助理是系统自带的（应用程序 → 实用工具）。Windows 装在 Mac 内置硬盘的一个新分区上，开机时选择进 macOS 还是 Windows。

先装 Windows 10：Boot Camp 官方支持的就是它，不用绕过任何检查，驱动也最省事，StarCraft II、uv 和 Claude Code 都能在上面运行。代价是 Windows 10 从 2025 年 10 月 14 日起不再有安全更新（个人用户的延长安全更新也在 2026 年 10 月 13 日结束），这台机器上不要放重要资料。确认 bot API 在 Windows 上连得上、项目要继续之后，再按第四段原地升级到 Windows 11，文件和应用都会保留。

**一、在 Intel Mac 的 macOS 里准备**

1. 确认型号：苹果菜单 → 关于本机。Boot Camp 支持 2012–2020 年的 Intel MacBook Air 和 MacBook Pro，以及 2015–2017 年的 MacBook。M1 及以后的芯片没有 Boot Camp。
2. 用时光机器完整备份一次。分区出问题时，这是唯一的退路。整个过程 MacBook 一直插着电源。
3. 把 macOS 更新到最新：macOS 13 及以后是“系统设置 → 通用 → 软件更新”，更早的版本是“系统偏好设置 → 软件更新”。
4. 在内置硬盘上腾出至少 128 GB 空闲空间。Windows 最少要 64 GB，StarCraft II 装完约 32 GB，还要留给系统更新和代码。
5. 准备一个 16 GB 以上、里面没有要保留的东西的 U 盘。用“磁盘工具”把它抹掉，格式选 MS-DOS (FAT)，方案选“主引导记录”。
6. 打开 Boot Camp 助理，菜单栏选“操作 → 下载 Windows 支持软件”，存到这个 U 盘。里面是 Mac 硬件在 Windows 下的驱动。
7. 在 macOS 的浏览器里打开微软官网 microsoft.com/software-download/windows10，下载 Windows 10 的 64 位 ISO。在 Mac 上打开时，这个页面会直接给出 ISO 下载；下载链接 24 小时后失效。微软没说这个页面还会保留多久，尽早下载。不要用第三方网站改过的 ISO。
8. 有 USB 转以太网转接头和网线的话准备好（除了 2012 年中的非 Retina MacBook Pro，MacBook 都没有网口）。Windows 安装过程中 Wi-Fi 驱动通常还没装上；没有网线也能装，见第二段第 6 步。

**二、用 Boot Camp 安装 Windows 10**

1. 拔掉时光机器备份盘和其他用不着的外置硬盘，只留这个 U 盘。装机过程中会列出所有磁盘，选错一次就可能抹掉备份。
2. 打开 Boot Camp 助理，保留默认勾选，选择 Windows 10 ISO。助理要求选目标盘时就选这个 U 盘，它会把安装文件和支持软件一起写进去。
3. 用滑块把 Windows 分区设成 128 GB 以上，点“安装”，输入 Mac 密码。Mac 会重启进入 Windows 安装程序。没有自动进入的话，重启时按住 Option（⌥），选 Windows 安装盘。
4. 产品密钥可以选“我没有产品密钥”，以后再激活。未激活的 Windows 能正常用，只是有水印，个性化设置改不了。
5. 选择安装位置时选名为 `BOOTCAMP` 的分区。提示 Windows 无法安装到这个分区时，选中 `BOOTCAMP`，只对它点“格式化”，再点“下一步”。其他分区一个都不要删、不要格式化。之后会自动重启几次。
6. 到联网那一步：插上网线或转接头。都没有的话，点“我没有 Internet 连接”，再点“继续执行受限设置”，建一个本地账户；进桌面后 Boot Camp 装好驱动，Wi-Fi 就能用了。这两条都走不通时，按 Shift + F10（部分 MacBook 要按 Shift + Fn + F10）打开命令提示符，运行 `pnputil /add-driver D:\WindowsSupport\BootCamp\Drivers\*.inf /subdirs /install`，把 `D:` 换成 U 盘的盘符；U 盘里没有 `WindowsSupport` 这一级目录的话，就从路径里去掉它。
7. 进入 Windows 桌面后，Boot Camp 会自动安装 Apple 的硬件驱动，按提示重启。然后反复运行开始菜单里的 Apple Software Update 和 Windows 更新，直到都没有新的更新。
8. 以后开机时按住 Option（⌥），选择进 macOS 还是 Windows。

如果微软已经不提供 Windows 10 的 ISO：第一段第 7 步改从 microsoft.com/software-download/windows11 下载 Windows 11 的 x64 ISO（不要选 ARM64），第二段照做。Boot Camp 助理有的版本不接受 Windows 11 的 ISO；遇到这种情况先停下，把提示原样记下来再决定。安装程序提示“这台电脑无法运行 Windows 11”时，绕过检查：

1. 按 Shift + F10 打开命令提示符，输入 `regedit` 回车。
2. 在注册表编辑器里找到 `HKEY_LOCAL_MACHINE\SYSTEM\Setup`，右键 `Setup` → 新建 → 项，命名为 `LabConfig`。
3. 在 `LabConfig` 里新建两个“DWORD (32 位) 值”：`BypassTPMCheck` 和 `BypassSecureBootCheck`，数值都设为 `1`。
4. 关掉注册表编辑器和命令提示符，点安装程序左上角的返回箭头，再重新往下走。

**三、在 Windows 里装开发环境，确认 bot API**

1. 从 Blizzard 官网下载 Battle.net，登录后安装 StarCraft II。装好后从 Battle.net 启动一次游戏，进到主菜单再退出，确认游戏本身能正常运行。
2. 安装 Git for Windows（git-scm.com/downloads/win）。有了它，Claude Code 用它自带的 Git Bash 执行命令；没有的话只能用 PowerShell。
3. 安装 uv：打开 PowerShell，运行 `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`。
   - 在 Claude 桌面版里装时，uv 管理的 Python 不能放在 `AppData`：桌面版会把写进 `AppData` 的文件重定向到它自己的目录，`uv sync` 会失败。先设好用户环境变量 `UV_PYTHON_INSTALL_DIR`（例如 `C:\Users\<你>\.local\share\uv\python`），再跑 `uv sync`。原因见 `docs/progress.md` 的“Windows 环境准备”。
4. 安装 Claude Code：在 PowerShell 里运行 `irm https://claude.ai/install.ps1 | iex`。
5. 关掉 PowerShell 再打开一个新的，运行 `claude --version` 和 `uv --version`，都能打印版本号就装好了。
6. 取出代码：在 PowerShell 里进入你想放代码的目录，运行 `git clone https://github.com/kouxing2000/sc2_assist.git`。这个仓库是私有的，第一次会弹出浏览器让你登录 GitHub。然后 `cd sc2_assist`，运行 `uv sync`。
7. 放地图：下载 Blizzard 的地图包 https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip ，右键 → 全部解压缩，提示密码时输入 `iagreetotheeula`（这个密码表示同意 Blizzard 的 AI 和机器学习许可协议）。解压结果会多套一层，地图在 `Melee\Melee\` 里：把里面那个直接装着 `Simple64.SC2Map` 的 `Melee` 文件夹放进 `C:\Program Files (x86)\StarCraft II\Maps\`（没有 `Maps` 文件夹就新建一个；Windows 要管理员权限时点“继续”）。放好后必须是 `Maps\Melee\Simple64.SC2Map`，多一层 `Melee` 就找不到地图。
8. 确认 bot API 连得上（不用改代码，几分钟）。在 PowerShell 里运行下面这行，启动方式和 burnysc2 一样（工作目录是 `Support64`，带 `-dataDir`）。`Base` 后面的数字以 `Versions` 目录里实际的为准：

   ```powershell
   $p = Start-Process "C:\Program Files (x86)\StarCraft II\Versions\Base98745\SC2_x64.exe" -WorkingDirectory "C:\Program Files (x86)\StarCraft II\Support64" -ArgumentList '-listen 127.0.0.1 -port 5001 -displayMode 0 -dataDir "C:\Program Files (x86)\StarCraft II"' -PassThru
   ```

   等 15 秒，在同一个 PowerShell 里运行 `Test-NetConnection 127.0.0.1 -Port 5001`，再运行 `$p.HasExited; $p.ExitCode`。
   - `TcpTestSucceeded : True`，而且 `HasExited` 是 `False`：API 端口开了。Mac 上就是卡在这一步。
   - `TcpTestSucceeded : False`，或者 `HasExited` 是 `True`（游戏已经退出，后面那行是退出码；Mac 上是 1）：把这个 PowerShell 窗口里的全部输出原样拷下来。
   - 最后运行 `Stop-Process -Id $p.Id` 关掉游戏（游戏已经退出时这一行会报错，不用管）。
   - Battle.net 装的游戏语言不是英文时，第一次这样启动会先弹出“Preparing game data”窗口，下载约 3.6 GB 英文数据，速度可能只有 1 MB/s 左右。下载完之前端口不会开，不要点 Cancel。下完以后再启动，几秒钟端口就开了。见 `docs/progress.md` 的“Windows 环境准备”。
9. 中文语音（S6 才用到，可以晚点装）：设置 → 时间和语言 → 语言 → 添加首选语言 → 中文（简体），勾选“文本到语音转换”，取消勾选“设置为我的 Windows 显示语言”（除非你想把系统界面也换成中文）。装好后系统里会有中文语音（例如 Microsoft Huihui）。
10. 在 `sc2_assist` 目录里运行 `claude`，按提示在浏览器里登录，把第 8 步的结果告诉它。接下来按 `docs/progress.md` 的恢复计划走：先把 preflight 改成认 Windows，再跑 S1。preflight 现在只认 Mac，没改之前在 Windows 上跑 spike 会以退出码 3 结束，那不说明 Windows 没有 API，也不要去 Battle.net 里修复安装。

**四、升级到 Windows 11（可选，确认 bot API 连得上、项目要继续之后再做）**

升级是为了重新拿到安全更新。这样装的 Windows 11 不符合微软的硬件要求，微软不保证一直提供更新，以后的大版本更新也可能要用同样的方法再装一次。

1. 确认 Windows 分区至少还有 40 GB 空闲。
2. 在 Windows 10 的浏览器里打开 microsoft.com/software-download/windows11，下载 Windows 11 的 x64 ISO（“Windows 11 磁盘映像（ISO）”）。
3. 在文件资源管理器里双击这个 ISO 挂载它，记下它在“此电脑”里的盘符。
4. 用管理员身份打开命令提示符，运行 `D:\setup.exe /product server`（`D:` 换成 ISO 的盘符）。窗口里会出现“Windows Server”字样，但装上的仍是 Windows 11。
5. “更改安装程序下载更新的方式”选“暂时不”，然后选择保留个人文件和应用。升级过程中保持插电，不要按 Option。
6. 升级完成后运行 `winver` 确认版本。硬件驱动有问题时，运行 U 盘里的 `WindowsSupport\BootCamp\Setup.exe`（没有 `WindowsSupport` 这一级就是 `BootCamp\Setup.exe`；U 盘根目录的 `setup.exe` 是 Windows 安装程序，不要运行它），选“修复”，再跑一遍 Apple Software Update 和 Windows 更新。

---

## 天梯地图包（可选，Steven 自己下载，2026-11-23）

现在 `Maps\` 里只有 Melee 测试图（Simple64/96/128、Flat32–128、Empty128）。想在天梯图上打，从 Blizzard 的 s2client-proto 下载地图包。副驾没有替你下载，也没有替你同意许可协议：解压密码本身就是同意协议。

1. 打开 https://github.com/Blizzard/s2client-proto#map-packs ，看一眼 AI and Machine Learning License（https://blzdistsc2-a.akamaihd.net/AI_AND_MACHINE_LEARNING_LICENSE.html ）。下面的文件和大小是 2026-11-23 从 Blizzard 服务器的文件头读到的：

   | 文件 | 大小 |
   | --- | --- |
   | `Ladder2019Season3.zip`（最新，先试这个） | 23.2 MB |
   | `Ladder2019Season2.zip` | 9.5 MB |
   | `Ladder2019Season1.zip` | 9.6 MB |
   | `Ladder2018Season4.zip` | 8.3 MB |
   | `Ladder2018Season3.zip` | 9.8 MB |
   | `Ladder2018Season2_Updated.zip` | 21.4 MB |
   | `Ladder2018Season1.zip` | 20.3 MB |
   | `Ladder2017Season4.zip` | 22.8 MB |
   | `Ladder2017Season3_Updated.zip` | 24.6 MB |
   | `Ladder2017Season2.zip` | 33.6 MB |
   | `Ladder2017Season1.zip` | 32.7 MB |

   下载地址都是 `https://blzdistsc2-a.akamaihd.net/MapPacks/<文件>`，例如 https://blzdistsc2-a.akamaihd.net/MapPacks/Ladder2019Season3.zip 。全部下载约 216 MB。
2. 在文件资源管理器里右键 zip → 全部解压缩，目标填 `C:\Program Files (x86)\StarCraft II\Maps\`。提示密码时输入 `iagreetotheeula`，和 Melee 包一样（输入即表示同意上面的协议）。Blizzard 的说明是直接解压进 `Maps` 文件夹。
3. 检查层级：地图文件要正好在 `Maps` 下面一层文件夹里，例如 `Maps\Ladder2019Season3\AcropolisLE.SC2Map`（文件名以实际为准）。像 Melee 包那样多套了一层（`Maps\Ladder2019Season3\Ladder2019Season3\...`）时，把里面那个文件夹移到 `Maps\` 下，再删掉空的外层。burnysc2 只找两层，更深的找不到。
4. 打开开局窗口：右边 MAP 的列表里应该多了这些图，选中一张，下面写着它的文件夹 `Maps/Ladder2019Season3`。列表里没有时，看是不是放得太深，按第 3 步挪一下。
5. 选一张新图，难度 VeryEasy，打一局。看：
   - 游戏能不能载入这张图（2019 年的图在 5.0.17 上能不能用，还没在这台机器上试过）；
   - 自动补给站的位置、分矿分农民是否正常（这些只在 Melee 图上测过）。
6. 结果告诉 Claude：哪个包、哪张图、能不能载入、副驾有没有异常。Claude 也可以替你下载解压，但解压要输入同意协议的密码，所以要你先明确说可以。

## Phase 1 — 闸门 G1 人工部分

- 目的：
  - 给一两个兵下命令，就能立刻把它抢回来。
  - 给整组 A 地板（3 个兵以上，按 A 再点地面），副驾不退出，接着帮忙，然后把兵交给你的命令（Steven 2026-11-22 定的，见 `docs/progress.md` 偏差第 35 条）。整组右键、移动或别的命令和单个兵一样马上抢回（Steven 2026-12-17，“Right-click gives back”，偏差 355）。
  - 真实对局里 `on_step` 的 p95 < 20 ms。
- 共两步：A 是练习，约 3 分钟；B 是正常打一局，10–15 分钟。
- 进度（2026-11-22）：闸门 G1 已通过。
  - A、B 各跑过一次。之后改成“整组命令不抢回”，A 又按下面的新步骤重跑了一次（`runs/drill-banelings-20261122-124823`）。
  - 结果见 `docs/progress.md` 的“Phase 1 — 闸门 G1 人工部分”和“Phase 1 — 闸门 G1 通过”。
  - 下面的步骤留作以后改动副驾时复查用。
- Phase 1 的代码在 worktree 里，还没合并，所以要在 worktree 目录里运行（它有自己的 `.venv`）。

**准备**

1. 打开 PowerShell，进入 worktree：`cd C:\Users\<you>\workspaces\git\sc2_assist\.claude\worktrees\heuristic-bell-b1821e`
2. 运行 `C:\Users\<you>\.local\bin\uv.exe run copilot preflight`，最后一行应该是 `result: READY`。
3. 游戏窗口出现后先点一下窗口内部，让它获得焦点。

**A. 练习（6 波，两波一组）**

- 命令：`C:\Users\<you>\.local\bin\uv.exe run copilot scenario banelings --drill --gap 4`
- 每波：
  - 你主基地外大约 12 格（朝地图中央方向）出现 10 个陆战队，镜头会自动跳过去。
  - 左上角黄字写着这一波做什么（`DRILL wave n/6`），有 8 秒准备时间。
  - 然后 4 个毒爆冲过来。被副驾接管的陆战队身上有橙色圆圈和 `AI-split` 字样。最上面一行绿字是状态行：`Copilot ON | dodge:-- split:on retreat:-- blink:-- | leased 2`。
- 第 1、2 波（watch）：手不要动，只看。
  - 带圈的陆战队应该躲开毒爆、互相散开，1 秒左右以后圆圈消失，副驾交还控制。
- 第 3、4 波（single）：抢回一个兵。
  - 圆圈一出现，只点选一个带圈的陆战队（单击它，不要框选），再右键地面。
  - 圆圈应该马上消失（下一帧），这个兵照你的命令走。
  - 之后大约 3 秒内，即使毒爆还在旁边，副驾也不会再接管它。
  - 两个兵一起选中再下命令，也算抢回。
- 第 5、6 波（group）：给整组 A 地板。
  - 准备时间里先框选全部 10 个陆战队，等着。
  - 圆圈一出现，就按 A 再点地面，对整组攻击移动。
  - 带圈的陆战队不会马上听你的：圆圈还在，它们继续躲毒爆。一般半秒左右，最多从圆圈出现算起 1.2 秒，圆圈消失后它们就去执行你的 A。
  - 没带圈的陆战队马上照你的命令走。其中有的可能在你下令之后才被接管、出现圆圈：同样是先躲毒爆，再执行你的命令。
  - 想看另一面：在其中一波里改成整组右键地面。圆圈应该马上全部消失（偏差 355），兵照你的右键走，3 秒内副驾不再接管它们。
- 其中一波，只点选一个带圈的陆战队，不下命令：圆圈应该还在，只选中不算抢回。
- 6 波结束后，游戏自动退出，终端打印摘要。

**A 要记的**

- 终端每波一行：`survivors …, leases …, human overrides …, group orders kept …`。
  - 第 3、4 波的 `human overrides` 应该大于 0。
  - 第 5、6 波的 `group orders kept` 应该大于 0，`human overrides` 应该是 0（除非你在这两波里也单独点了一个兵，或者整组右键了）。
- 摘要里的这些行：
  - `overrides by signal: A n`（可能还有 `B n`）
  - `group orders that kept a lease: …`（整组 A 地板）
  - `group orders that took a lease back: …`（整组右键、移动等；没有就不打印）
  - `on_step: p50 … p95 …`
  - 有没有 `human commands overwritten by a bot command …`
- 运行目录（`runs\drill-banelings-<时间>`）。
- 你的观察：
  1. 第 3、4 波：单独下命令的兵有没有不听你的，或者 3 秒内又被副驾拉走？
  2. 第 5、6 波：带圈的兵是不是躲完毒爆就去执行你的整组 A？有没有一直不听你的，或者圆圈消失后停在原地、跑回原来的地方？整组右键时，圆圈是不是马上没了？
  3. 只点选、不下命令时，圆圈有没有消失？
  4. 你的选中或编队有没有自己变？
  5. 有没有卡顿？圆圈、标签、状态行能看清吗？

**B. 正常打一局**

- 命令：`C:\Users\<you>\.local\bin\uv.exe run copilot play --vs zerg --difficulty Medium`
- 像平常一样用人族打，多出一些陆战队。
  - Medium 的电脑不一定会出毒爆（它的 build 是随机的）。没有毒爆时副驾不会接管任何兵，状态行一直是 `leased 0`。这一局照样有用：看 `on_step` 和副驾有没有干扰你。
  - 出了毒爆的话，像 A 一样观察圆圈。单独点一两个带圈的兵下命令能马上抢回，整组右键或移动也一样；整组 A 地板，副驾会先躲完再交给你的命令。
- 结束：赢、输，或者 F10 → Surrender。终端会打印 `Copilot post-game summary`。在终端按 Ctrl+C 也会写出摘要，不过 `error` 一栏会记成中断。

**B 要记的**

- 整个摘要块，尤其是：
  - `on_step: p50 … p95 … max …`。闸门要求 p95 < 20 ms，后面写着 `ok` 或 `OVER the 20 ms budget`。
  - `baneling_split` 的接管次数和 `human override %`。
  - `ledger: … refused`（应该是 0）。
  - 有没有 `group orders that kept a lease`、`group orders that took a lease back`、`human commands overwritten by a bot command …` 这几行。
- 运行目录（`runs\<时间>`）。
- 你的观察：副驾有没有动过你没想让它动的兵？状态行能不能看到？

**失败时**

- 单独下命令的兵不听你的，或者抢回后 3 秒内又被接管：抢回失败，G1 不通过。
- 整组 A 地板以后，带圈的兵过了 1.2 秒还不执行你的命令，或者去了别处：编组命令的处理有问题。
- 整组右键或移动以后，圆圈还在、兵不听你的：偏差 355 的抢回有问题。
- 遇到上面两种情况，把是第几波、大概在第几秒告诉 Claude，它会去对照 `events.jsonl`。
- p95 ≥ 20 ms：把摘要原样贴过来。

---

## Phase 2 — 闸门 G2 人工部分

- 目的（设计第 12 节）：
  - 对 Medium / Hard 电脑实打 3 局。第 1 局已经打完（`runs/20261122-145250`）。Steven 不想再打整局，后两局改成两次沙盒（见 B，偏差 52）；
  - kill switch 一按，副驾马上全部放手；
  - 记下每个行为的抢回率，超过 30% 的要调参或者默认关掉。
- 顺带确认 Phase 2 新加的东西：侧键、聊天命令、语音、三个自动运营行为。
- 代码还在 worktree 里，在 worktree 目录里运行（准备步骤和 G1 一样）。

**注意：自动运营默认是开着的。**

- 副驾会把空闲的 SCV 派去采矿。
- 快卡人口时，副驾会花 100 矿在主基地造补给站。
- 会给 SCV 打开修理的自动施放。建筑或机械单位受伤时，会先用跟着部队的 SCV 修；没有的话，只在基地附近拉一个矿工去修，修完回去采矿。这要花矿，晶矿低于 50 时不修。
- 不想要的话，在游戏里打 `!supply off`（或 `!supply remind`，只提醒）、`!work off`、`!repair off`。

**A. 控制面检查（花 3 分钟）**

- 在沙盒里做就行（B 的命令），不用开整局。
- 开局时左上角的绿字状态行：`Copilot ON | dodge:on split:on retreat:on blink:on join:on | work:auto repair:auto supply:auto | leased 0`。

   - Steven 的罗技 G602（2026-11-22 用 `copilot keytest` 查的）：G4 是 mouse5（开关副驾），G5 是 mouse4（语音静音）。换了鼠标或改了罗技的配置，再跑一次 `copilot keytest` 看。

1. 按鼠标前侧键（mouse5）：听到“副驾关闭”，状态行变红，显示 `Copilot OFF`，带圈的兵马上没有圈。再按一次：听到“副驾开启”。
2. 按鼠标后侧键（mouse4）：静音，状态行末尾出现 `| voice:off`。这时再按 mouse5，应该没有声音，但状态行照样变。再按一次 mouse4：听到“语音开启”。
3. 按 Enter，逐条打下面这些聊天命令，每条后面是应该听到的话：
   - `!split off`：“拉散关”
   - `!split on`：“拉散开”
   - `!status`：“副驾开：全都开着”（有关着的或只提醒的，就先说它们，最后说“其余都开着”）；每个开关的状态发到队伍聊天里
   - `!help`：“命令列表发在聊天里了”，聊天里是每个命令和它管什么
   - `!supply remind`：“自动补给站：提醒”。之后快卡人口时，副驾不再自己造补给站，只说“快卡人口了”。
   - `!supply auto`：“自动补给站：自动”
   - `!join off`：“参战关”；`!join on`：“参战开”
   - `!foo`：“命令没听懂”
4. 看自动运营：
   - 一个 SCV 自己闲下来 6 秒左右（比如造完建筑），会被派去采矿（身上会闪一下绿色的 `AI-work`）。造完补给站的 SCV 不等，马上回去。你自己把它走到某处、按停止或 hold 的 SCV，60 秒内副驾不会派走它，方便你先走过去再下造建筑的命令；
   - 快卡人口时，主基地里会有一个 SCV 带着浅蓝的 `AI-supply` 去造补给站，造完回去采矿。
   - 打起来时，附近空闲的部队（12 格内，5 秒内你没碰过的）会自己 attack-move 加入，身上闪一下粉色的 `AI-join`。你下了 hold 的、架起来的坦克不会动。
   - 拉一两个 SCV 跟着坦克或其他机械单位走：它们停下来时不会被派回去采矿，坦克受伤时它们会去修（黄色的 `AI-repair`）。基地里的建筑受伤时，会有一个矿工过去修，修完回去采矿。

**B. 沙盒：开局就有部队，敌人一波一波来（代替后两局，每次 5–8 分钟）**

- 命令：`C:\Users\<you>\.local\bin\uv.exe run copilot scenario sandbox`
- SC2 的 API 不能读存档，所以用调试命令直接摆出一个中期的局面：
  - 主基地前面：16 个陆战队、4 个掠夺者、2 辆坦克、1 架医疗运输机，外加 3 个空闲的 SCV（给你带着坦克走）。
  - 5000 矿和 5000 气；开局送 5 个补给站，人口够用。
- 30 秒后来第一波，之后每 40 秒一波，从地图中间方向冲向你的部队。三种轮流：
  1. 10 只跳虫 + 8 只毒爆：看拉散（橙色 `AI-split`）。
  2. 4 只蟑螂 + 2 只破坏者：破坏者每 4 秒往你部队中间放一次腐蚀胆汁，看躲技能（`AI-dodge`）。
  3. 4 只刺蛇 + 8 只跳虫。
  - 每波都能看到：残血的兵后撤（`AI-retreat`），附近空闲的兵加入（粉色 `AI-join`），坦克受伤时跟着的 SCV 去修（黄色 `AI-repair`）。
- 左上角黄字显示下一波还有几秒。
- 结束：F10 → Surrender（认输）。结果会显示 Defeat，这是正常的。20 分钟后也会自动结束。终端照常打印 `Copilot post-game summary`。
- 做两次。每次至少打 5 波，下面这些都做到：
  1. A 的控制面检查（第一次做就行）。
  2. 波次来的时候正常指挥。想抢回就给兵下命令（单独点一两个兵，或者整组右键、移动），马上拿回来；整组 A 地板的话，副驾会躲完再执行你的命令。
  3. 副驾正在接管、兵身上有圈的时候，按一次 mouse5（G4）：所有圈应该当场消失。再按一次打开。
  4. 拉 1–2 个空闲的 SCV 跟着坦克走：坦克停下时它们不会被派回去采矿，坦克受伤时它们去修。
  5. 把一个 SCV 走到空地上停着：60 秒内不会被派去采矿。
  6. 给后排几个兵下 hold：打起来时它们不会被 `AI-join` 拉走。
- 想先少打几波试试：`... scenario sandbox --waves 2`，打完 2 波、敌人清完 15 秒后自己结束。

**要记的**

- 每次的摘要块，尤其是：
  - 每个行为的接管次数和 `human override %`。超过 30% 的会被标出来（`<-- over 30%`）。
  - `on_step` 的 p95（要 < 20 ms）。
  - `kill switch: turned off N times, leases left in that frame: 0`：按下 mouse5 的那一帧还剩几个租约，要是 0。不是 0 会标 `<-- G2 FAIL`。
  - `overrides by signal`。
  - 有没有 `human commands overwritten …` 这一行。
- 运行目录（`runs\<时间>`）。
- 你的观察：
  1. kill switch（mouse5）一按，副驾是不是马上全部放手了？
  2. 哪个行为干扰了你：动了你不想让它动的兵、把你故意停着的 SCV 派走了、把跟着坦克的 SCV 派回去采矿、补给站造的位置或者时机不对、修理花的矿太多？
  3. 语音太多还是太少？
  4. A 里的每条命令和按键，有没有不对的？

**失败时**

- kill switch 按下后还有兵带着圈，或者副驾还在动兵：G2 不通过。记下大概是第几分钟。
- 哪个行为的抢回率超过 30%：把摘要贴过来，Claude 会调这个行为，或者把它默认关掉（设计第 12 节）。


## Phase 3 — 闸门 G3 人工部分

- 目的（设计第 12 节）：实打一局，确认两件事：
  1. 播报的频率可以接受；
  2. 卡人口的提醒比真正卡住早至少 5 秒。
- 顺带确认 Steven 要的：提醒下一步时一起说快捷键，画面上也显示。
- 代码还在 worktree 里，在 worktree 目录里运行（准备步骤和 G1 一样）。

**命令**

- `C:\Users\<you>\.local\bin\uv.exe run copilot play --vs zerg --difficulty Medium --build 211`
- `--build` 是教练跟的 build order，用的是示例 `builds/terran/211.yaml`（key `211`，人族 2-1-1）。不加 `--build` 的话，只有通用的提醒，没有“下一步”。

**开局先在聊天里打 `!supply remind`**

- 原因：自动补给站开着（auto，默认）的时候，教练不播卡人口的提醒，这是你要的。可这样 G3 的第 2 条就测不了。
- 打了以后，副驾不再自己造补给站，补给站要你自己造。教练会提醒：
  - 快卡人口时说“快卡人口了”；
  - 卡住时说“卡人口！”；
  - build 里的补给站步骤也会说：“下一步：补给站，B S”。
- 至少打 6–8 分钟、自己造几个补给站以后，想换回来可以打 `!supply auto`。赛后摘要只统计 remind 期间的卡人口。

**会听到的**（文案都在 `config/messages.zh.yaml`）

| 规则 | 什么时候 | 说什么 |
| --- | --- | --- |
| `build_next` | build 的下一步还差 2 人口或 10 秒以内，每步说一次 | “下一步：兵营，B B” |
| `build_behind` | 这一步到点 15 秒还没开始 | “落后了：兵营”，再慢慢说“B B” |
| `supply_soon` | 剩余人口 ≤ 3（人口上限 31 以后是 ≤ 6），也没有补给站在造，8 秒最多一次 | “快卡人口了” |
| `supply_blocked` | 卡住了，5 秒最多一次 | “卡人口！” |
| `idle_production` | 兵营 / 工厂 / 星港空闲 3 秒，钱也够造兵。说该造什么兵，按 build 里 `army:` 的份额选 | “兵营空闲：造掠夺者”，再慢慢说“D” |
| `worker_idle` | 主城空闲 3 秒，农民不够（每矿 16 + 每气 3，最多 70），10 秒最多一次 | “补农民” |
| `bank_minerals` | 晶矿超过 600 持续 5 秒，15 秒最多一次 | “晶矿多了，花钱” |
| `energy_ready` | 轨道指挥部能量 ≥ 50，12 秒最多一次 | “可以扔矿骡” |

- 一次只说一句，两句开头之间至少隔 2.5 秒。
- 快捷键在话后面单独说，说得慢，一个键一个键地说。
- 同一条提醒你一直没理，每次重复都等得更久（10 秒、20 秒、40 秒，最多 60 秒）；你处理了以后从头算。
- 卡人口 > 落后了 > 快卡人口 > 其他。优先级高的一句会打断正在说的那句。
- 排队超过 5 秒的话不再说（可能已经不对了）。
- 左上角状态行下面是一行大一点的白字：`Next: Barracks [B B] @16`。落后了会加 `BEHIND`，build 做完显示 `Build done`。
- 再下面一行黄字，出现 10 秒：`Make: Marauder [D] at Barracks`，就是该造的兵。

**快捷键要你核实**（SC2 默认的 Standard 布局，都还没在游戏里验证过）

- 造建筑：先选 SCV。
- 升级、挂件、研究：先选那个建筑。研究兴奋剂、战斗盾要选科技挂件。

| build 里的步骤 | 教练说的键 | 先选中 |
| --- | --- | --- |
| 补给站 | B S | SCV |
| 兵营 | B B | SCV |
| 气矿 | B R | SCV |
| 升轨道 | O | 指挥中心 |
| 开分矿 | B C | SCV |
| 重工厂 | V F | SCV |
| 兵营反应堆 | C | 兵营 |
| 星港 | V S | SCV |
| 兵营科技挂件 | X | 兵营 |
| 兴奋剂 | T | 科技挂件 |
| 工程站 | B E | SCV |
| 步兵攻击一级 | E | 工程站 |
| 战斗盾 | C | 科技挂件 |

- 哪个不对，记下“步骤名 + 正确的键”。键表在 `config/default.yaml` 的 `coach.hotkeys`。

**太吵的话**

- `!coach off`：关掉所有教练提醒（会说“教练关”，状态行出现 `| coach:off`）。开关、模式切换的播报照常。`!coach on` 再打开。
- G5（mouse4）：所有声音都静音。
- 某一条太频繁：告诉 Claude 是哪条，调它的冷却时间，或者单独关掉（`coach.<规则>.enabled: false`）。

**要记的**

- 赛后摘要里的三行：
  - `coach: N lines spoken (...)`：每条规则说了几次；
  - `build: X/16 steps done`；
  - `supply warnings: K of M blocks warned >= 5 s ahead (leads: ...)`：每次卡人口之前，提前多少秒提醒的。G3 要每次都 ≥ 5 秒。
- 运行目录（`runs\<时间>`）。
- 你的感受：
  1. 播报频率能不能接受？哪条太多、哪条太少、哪条没用？
  2. 卡人口之前有没有及时提醒？
  3. 快捷键哪个不对？
  4. “下一步”的时机合不合适，太早还是太晚？

**失败时**

- 某次卡人口没有提前 5 秒提醒（摘要里 lead 小于 5 或是 none）：把摘要贴过来，Claude 会调 `supply_soon` 的阈值。
- 你觉得太吵、没法接受：说哪几条，Claude 调冷却或默认关掉，再打一局。


**自动编队（Steven 2026-11-22 要的；2026-11-25 改成 2 队）**

- 默认开着。有新的部队出来，或者你改了 1 队，副驾就把 2 队设成“所有部队减去 1 队里的”。1 队是你自己编的，副驾不动它。
- 编队 9 会被拿来临时存你的选中，原来编在 9 里的东西会没了。
- 你什么都没选中时它会等，等你选中自己的单位以后再编。
- 从 2 队拿掉 1 队的兵，用的是 SC2 的“偷”（Ctrl+Alt+数字）。它会把 1 队的兵从**所有别的编队**里拿掉，不只是 2 队：如果你把 1 队的兵也编进了 3 队，编一次以后 3 队里就没有它们了（`scenario group` 量过：3 队从 4 个变成 0 个）。
- 编完要把你的选中还回去，下面这几种还得回去：
  - 选中的是建筑或农民；
  - 按了 1（选中正好是 1 队）；
  - 按了 2；
  - 按了 F2（全部部队）。按了 F2 的话，还回去以后新造的兵也会被选上。
- 只有一种还不回去：选中里一部分是 1 队的兵、一部分不是（例如框选了一大片）。这时副驾先不编，等你选中别的东西再编。这段时间新造的兵还不在 2 队里。
- 要看的：
  1. 按 2：是不是除了 1 队以外的部队都在里面，新造的兵也在？按 1：1 队是不是还是你编的那些？
  2. 编的那一下，你正在选中的东西有没有被换掉？操作有没有被打断？有没有奇怪的声音或画面？
  3. 你平时会不会把同一批兵编进两个队（例如 1 队和 3 队）？会的话，上面说的“偷”会把它们从 3 队里拿掉，告诉 Claude。
  4. 控制组栏里多出来的编队 9 碍不碍事？
- 不想要：聊天 `!group off`。
- 赛后摘要里有一行 `auto group: army put in the group N times`。如果你的选中在编的时候变了，后面会多一句 `your selection changed N times`。


**第二局以后加的（2026-11-22）**

- 自动造农民：主城空闲半秒就造一个 SCV，直到每矿 16 + 每气 3（最多 70）。这时教练不再说“补农民”。不想要：`!scv off`（或 `!scv remind`，只提醒）。
- 自动补给站开局以后会同时造 2–3 个，按你出兵的速度提前造。
- 教练：空闲建筑、补农民、钱多、能量这四类提醒，每分钟最多 6 句。
- 游戏文字换成了中文（`Documents\StarCraft II\Variables.txt` 改成 zhCN，备份是 `Variables.enUS-backup-20261122.txt`）。要改回英文，把备份改回原名。
- 要看的：
  1. 画面上的文字是不是中文了？
  2. 中后期还卡不卡人口？摘要里的 `supply blocked` 一行。
  3. 主城有没有一直在造 SCV？它造 SCV 的时候，你升轨道是不是还顺手（排在后面）？


**选 build（2026-11-22）**

- `copilot builds`：看有哪些 build。
- `copilot play --vs zerg`：不加 `--build`，人族打虫族就跟 `3rax`；打神族 `111`；打人族 `211`。`--build none`：不跟 build。
- 游戏里试：
  1. `!build list`：听到“可选的开局：211，111，3rax”，画面上有一行 `Builds: ...`。
  2. 打到一半 `!build 211`：已经造好的步骤不再提醒，从下一步接着说。
  3. `!army list`，再 `!army mech`：之后兵营 / 工厂空闲时，建议的兵换成机械化那一套。
- 这三个 build 都是示例。你自己的 build：复制一个文件，改 `key`、`name`、`steps`、`army`，放进 `builds/` 就能用。


## 早上的清单（Steven，2026-11-23）

昨晚你不在，能自动测的都测了：`scenario cocontrol` 测抢回，`copilot autotest` 无人值守打整局，见 `docs/progress.md` 的“测试工具”一节。下面这些只有你能判断。闸门都还记成“自动测试通过，等 Steven 确认”。

**0. 先批准提交**

- 第 1 步（每个种族一套文件）和测试工具都还没提交：会话的权限检查拦下了 `git commit`。
- 你看过以后，在分支 `claude/heuristic-bell-b1821e` 的那个会话里说“提交”就行。

**1. 每个种族打一局**

- 人族：`C:\Users\<you>\.local\bin\uv.exe run copilot play --vs zerg --difficulty Medium`
  - 不加 `--build`：人族打虫族跟 `3rax`。
- 神族、虫族：等那两个会话做完，`play --race protoss` / `--race zerg`。
  - 现在会直接报“not supported yet”，退出码 2。
- 别的会话正在跑游戏时，`play` 会以退出码 4 结束，并说是谁在跑。等一下再开。

**2. 只能凭感觉的**

- 卡不卡：打的时候有没有顿一下（on_step 的数字看摘要，但感觉要你说）。
- 看得清吗：Next / Make 两行字、状态行、单位头上的标签。
- 副驾有没有碍事：
  - 抢回来的单位有没有又被拉走；
  - 编队命令（三个以上单位一起）有没有被打断；
  - 自动编队有没有把你的选择弄乱；
  - 语音是不是太吵。
- 你自己做一遍抢回练习（单个抢回、编队命令、只选择不下命令），看跟 `cocontrol` 测的是不是一样。
- 游戏聊天里的中文“下一步：兵营 [B B]”（2026-11-23 加的）：看得清吗？太多或者挡视线的话，配置里 `coach.chat_next: false` 就关掉。

**3. G3 还差的一项：提前 5 秒提醒卡人口**

- 开局在聊天里打 `!supply remind`：自动补给站只提醒，不自己造。
- 故意晚造补给站。
- 看“快卡人口了”是不是在真卡住（0 人口）之前至少 5 秒说的。
- 赛后摘要里有一行 `supply warnings: ... warned >= 5 s ahead (leads: ...)`。


## 开局窗口 “SC2 Copilot”（2026-11-23）

Steven 说命令行菜单不好用（"I don't like this cmd, can you make it a real ui for me"），所以加了一个窗口。命令行菜单（`start.cmd`、`copilot start`）2026-11-30 删掉了（Steven："we don't need command start option"），窗口是唯一的菜单。

**第一次：做桌面快捷方式**

1. 确认仓库目录（`C:\Users\<you>\workspaces\git\sc2_assist`）里已经有这个窗口的代码（`copilot\gui.py`）。
2. 在仓库目录的 PowerShell 里运行一次：

   ```powershell
   uv run copilot gui --shortcut
   ```

   打印 `made C:\Users\<you>\Desktop\SC2 Copilot.lnk ...`，桌面上多一个星际争霸 II 图标的 “SC2 Copilot”。
3. 想放到任务栏：把它拖到任务栏上，或右键 → 固定到“开始”屏幕。

**每次**

1. 双击 “SC2 Copilot”。应该只出现一个窗口（标题 SC2 Copilot），**没有**黑色的命令行窗口。第一次打开要几秒。
2. 看窗口里的默认值：上一局的选择（记在 `runs\start-last.json`）。
3. 点一下 “YOUR RACE” 或 “COMPUTER” 下面的种族卡片：选中的卡片换成那个种族的颜色和边框；Coach build 的列表跟着变，第一项是这个对阵的默认 build，下面一行灰字是它的说明；选 Random 时只剩 default 和 none。
   - 右边 “MAP”：换一张图，上面的小地图跟着换（Simple64 是蓝色的两块高地，Flat 系列是一块平地），下面写着文件夹和出生点个数（Empty128 写着没有出生点）。
   - 1v1 时 Coach build 只列针对所选电脑种族的（2026-11-27，看 build 文件的 `vs:`）。人族对虫族时列表里有 hellbanshee；先选上它，再把 COMPUTER 换成神族：列表里没有 hellbanshee 了，选中的换回第一项（这个对阵的默认 build），状态行写着 `Build hellbanshee is not one for terran vs protoss: the matchup's build instead.`。电脑选 Random 时只列标了 random 的（人族是 211、2v2rax）。2v2 不过滤，和原来一样。
   - Difficulty 旁边的色块：选 Hard 亮到橙色，选 CheatInsane 全亮。
   - 看起来怎么样（颜色、字的大小、窗口在屏幕上放不放得下），告诉 Claude。
   - 标题栏、任务栏和顶上横幅左边应该是副驾的图标（2026-12-17 起：金色的星际争霸 II 图标，右下角绿色耳机圆章）。
   - **Assists** 标签页：左边微操和教练、自动编队，右边运营；人族只显示 TERRAN ONLY，换成虫族就换成 ZERG ONLY，random 三个都显示。点一个开关（例如采气点 `off`）：名字变蓝，标签页标题变成 `Assists (1 changed)`，“Same as” 最后多了 `--assist auto_gas=off`。点 **Reset to defaults** 全部回到默认。关掉窗口再打开，改过的还在。窗口在 200% 缩放下整个放得下（Game 和 Assists 两页都看一下）。
   - 开一局，采气设成 `off`：自己造一个气矿，副驾不往里派农民（只有造它的那个农民在采）；游戏里打 `!gas auto`，几秒内补到 3 个。
   - 官方图片（可选）：照 `images\README.md` 放几张 PNG（例如 `images\zerg.png`、`images\maps\Simple64.png`），重新打开窗口：对应的卡片和地图预览换成你的图片；游戏进行中卡片上的图片变淡。放一个不是 PNG 的文件（例如改了扩展名的 JPG）：窗口照样打开，那一项还是原来的图案。
4. “Same as” 那一行是等价的命令，“Copy” 能复制。
5. 按 **Start game**：
   - 按钮和选项变灰，状态行显示 `[copilot] ...` 的最新一行（random 时是 `SC2 gave you <种族>; build: <key>`）；
   - StarCraft II 开一个窗口；**副驾的语音和鼠标侧键要照常工作**（这在之前的命令行里验证过，这里要再确认一次，因为游戏现在在一个没有窗口的进程里）；
   - 游戏中拖动、缩小这个窗口，它不应该卡住。
6. 打完一局（或 F10 退出这局）：
   - 粗体一行是结果，例如 `Victory as terran, game time 12:34`；关掉 SC2 窗口时是 `No result: StarCraft II was closed ...`；
   - 下面是赛后摘要；“Open summary” 用记事本打开 `summary.json`，“Open run folder” 打开这局的文件夹，“Open log” 打开全部输出；
   - 选项又能用了，可以直接开下一局。
7. 游戏进行中点窗口的关闭按钮：应该先问一句；选“确定”后窗口关掉，游戏照样打下去。
8. 有什么不顺手的（字太小、太宽、顺序、说明文字），告诉 Claude。

## 随机种族、电脑的打法（2026-11-23；原来在开局菜单 `start.cmd` 一节，菜单 2026-11-30 删掉了，改用开局窗口）

1. 你的种族选 Random：开局后窗口下面的输出里有 `[copilot] random race: SC2 gave you <种族>; build: <key>`。看：
   - 游戏里你拿到的种族和这行一样；
   - 语音、自动运营是那个种族的（例如虫族会注卵，神族会星空加速）；
   - 赛后摘要最后一行是 `result: ... as <种族> (random)`。
2. 电脑的打法选 `Rush`：电脑应该很早就来打（几分钟内）。这只能靠你看：bot API 不告诉副驾电脑选了哪种打法。

## 采气、新基地、回声、每步耗时：下一局看什么（2026-11-23）

修的是你那局神族（`runs/20261123-195243`）的问题，详情见 `docs/progress.md` 的同名一节。任何种族打一局都行，打到中后期（10 分钟以上、两三个基地）最好。

1. **采气**：气矿（精炼厂、吸收厂、萃取厂）一造好，1 秒内有 3 个农民过去，头上标 `AI-gas`（青绿色）。从同一个基地的矿上调，不从别的基地调。
   - 你从气矿调走一个农民：这个气矿 60 秒内保持你留下的人数，然后补回 3 个。
   - 你让采气的农民去造建筑：不算调走，马上从矿上补一个。
   - 你自己多送人进一个气矿（超过 3 个）：多的会被送回矿上，不动你刚点的那几个。
   - `!gas off` 关掉，`!gas remind` 只提醒（“气矿缺农民”），`!gas auto` 打开。状态行里是 `gas:auto`。
   - 想每个气矿只要 2 个：配置里 `macro.auto_gas.workers_per_gas: 2`。
2. **新基地**：基地一造好，主基地超过 16 的农民马上过去（以前要超过 18 才动）；之后新基地靠新造的农民补满。
   - 赛后摘要（终端里，`summary.json` 的 `bases` 一样）新的一节 “bases over time”：每分钟一行，每个基地 `已有/ideal`，后面是它的气矿 `g已有/3`，最后是闲着的农民。看有没有基地长时间 19/16 以上、而别的基地或气矿缺人。
   - `new bases:` 一行：每个新基地几点造好、多少秒后第一次满（例如 `#2 done 3:05, full after 90 s`）。新基地主要靠新造的农民补，所以一两分钟是正常的；`never full` 而且别的基地是满的，就是有问题，告诉 Claude。
   - `gas:` 一行：造了几个气矿、几个 10 秒内就有 3 人；慢的会单独列出。
3. **赛后 `summary.json` 的 `ledger`**：
   - `echoes_missing` 应该接近 0；不是 0 的话，`missing_by_behavior` 写着是哪个行为的，把文件夹告诉 Claude。
   - `game_errors`：游戏拒绝的命令（例如 `NotEnoughEnergy`），`errors_by_behavior` 是谁的。
   - `same_order`：单位已经在做同样的事、没再发的命令（正常）。
4. **每步耗时**：`on_step_ms` 的 p95 应该在 10 ms 左右（你那局是 16.6 ms），`max` 应该不再常到 30–50 ms。
5. 有什么不对（采气调人调得太早、太多，或者你想让某个开局少采气），告诉 Claude。

## build 的提醒：下一局听什么（2026-11-23 夜里）

任何种族、任何 build 都行（`copilot play` 默认跟对阵的 build）。详情见 `docs/progress.md` 的“build 的每一步”一节。

1. **错过的一步**：故意晚做一步。应该听到“下一步：……”一次，15 秒后“落后了：……”一次，之后不再说；屏幕上的 `BEHIND` 一直在，做了才消失。
2. **几个同样的建筑**：同一个人口要造两三个的（例如 3gateblink 的两个追猎者、blinkcolossus 74 人口的三个传送门、zvp2base 的两个女王），听到的是“下一步：两个……”“三个……”，屏幕上 `Next: Gateway x3`。做掉一个以后不会再从头说。
3. **缺前置建筑**：故意不造某一步要的建筑（例如神族不造暮光议会就等闪烁那一步，人族兵营不挂科技挂件就等兴奋剂）。应该听到“先造暮光议会，闪烁要用”，屏幕上 `NEED Twilight Council`；同一步最多说两次。
4. 哪一句说得不对、太多或太少，记下时间告诉 Claude（`events.jsonl` 里 `coach` 事件有每一句）。

## 放风筝 kite：下一局看什么（2026-11-24）

详情见 `docs/progress.md` 的“放风筝”一节。最好的情况：远程兵对近战兵（追猎打跳虫、枪兵打狂热者、恶火打跳虫），或者我方兵少对方兵多。

1. A 过去打：远程兵头上出现 `AI-kite`（青色圈），开一枪退一步，再开一枪；对方近战追不上。
2. 对方退了：会追上去打，但不追出 10 格以外，不追进对方的炮台、地刺、地堡射程，也不追进比我方大得多的一堆兵里。
3. 对面射程一样或更远（追猎对追猎、对坦克）：不放风筝，照常打（`AI-kite` 不出现）。
4. 你自己框住三个以上的兵下命令：风筝照样帮你（打完恢复你的命令）；只点一两个兵下命令：这一两个交还给你 3 秒。
5. 不想要：`!kite off`；状态行里是 `kite:on` / `kite:off`。
6. 打完看 `summary.json` 的 `behaviors.kite`（接管次数、被你拿回的比例）和 `on_step_ms` 的 p95（应该还在 10 ms 左右）。觉得退得太多、太少、追得太远，告诉 Claude。

## 存着的钱：下一局看什么（2026-11-24）

详情见 `docs/progress.md` 的“存着的钱”一节。神族最明显（开局存钱造水晶塔）；人族也行，`!supply auto`（默认）。SC2 在农民接到建造命令时就扣钱，所以副驾只在“存钱”和“付钱的那一步”拿着钱。

1. 神族开局快卡人口时，屏幕左上 Make 行下面出现黄色的 `Save 100: Pylon`，这期间副驾自己不拿这笔钱造探机；钱够了马上派探机，`Save` 行消失。人族的 `Save 100: Supply Depot` 只闪一下（够钱的那一步就下命令了）。
2. 离 100 还差很多时（超过 4 秒才攒够）不存钱，照样造探机；差不多够了才开始存。
3. 故意在它存钱的时候花掉（例如多排一个探机）：应该听到“钱被用了，先补水晶塔”一次，8 秒后还没补回来再说一次，之后不再说；钱回来以后副驾照样把水晶塔造上。人族：副驾拿着钱的那一步很短，基本听不到“先补补给站”。
4. 花的是副驾没拿着的钱（还没开始存、或者人口还宽）：不说。
5. 打完看赛后摘要的 `money held for PYLON: N times, mean X s, longest Y s`（`summary.json` 的 `holds`）。觉得存得太早、太晚，或者那句话说得太多，告诉 Claude（`macro.auto_supply.max_hold_s`、`coach.money_taken`）。

## 农民调度：下一局看什么（2026-11-24）

详情见 `docs/progress.md` 的“农民调度”一节。三个种族都有（虫族少造工蜂的那一条还没接上，见那一节）。按每个农民每秒约 0.9 矿估，一局正常的对局大约 7–9 分钟主矿才剩 40%，所以要打长一点，或者看场景：`uv run copilot scenario drain`（三个种族，约 1.5 分钟，无人值守）。

1. 主矿的矿剩到开始时的 40% 左右：听到一次“主矿快挖完了，该开分矿了，B C”（神族 B N，虫族 B H），屏幕 Make 行 `Expand: main 4300 minerals left [B C]`。同一个基地不说第二次；你已经在造新基地时不说。分矿后来也快挖完了说“分矿快挖完了”。
2. 新基地还差十几秒造好时：别的基地多出来的农民（比它用得上的多）离开矿，走到新基地的矿旁边，造好的时候正好到或稍晚一点（每只走多远问游戏的寻路，2026-12-17 偏差 363；以前按直线乘 1.2 算，直路上会早到两三秒、站着等），不会先采一趟又走回主矿。你自己刚点过的农民不动。主矿不多的时候（16/16）不派。
3. 主矿的矿片快挖完时（剩下的每片平均不到 500）：副驾不再为主矿补农民，多出来的派到有空位的基地。
4. 赛后摘要：`minerals left at the end: #1 2100 of 10800 (20%), #2 ...`，和 `idle_worker: workers moved to another base: N (a balancing, b ahead of a new base)`。
5. 觉得提醒太早或太晚、派得太早或太晚、农民少造了，告诉 Claude（`coach.expand_soon.low_share`、`macro.idle_worker.pre_transfer_s` / `pre_transfer_path` / `pre_transfer_ask_path` / `minerals_per_worker`）；不要的话 `coach.expand_soon.enabled: false`、`pre_transfer_s: 0`、`minerals_per_worker: 0`。

## 采气的农民：下一局看什么（2026-11-24）

详情见 `docs/progress.md` 的“采气的农民：看气够不够用来加减”一节。要跟着一个 build（`copilot play` 默认就跟着这个种族的 build）或者有要气的兵种配比，`!gas auto`（默认）。

1. 一直卡在气上（build 到了的那一步、或者配比里的兵，矿够了、气不够）：大约 10 秒后多一个采气的，之后每 15 秒再多一个，直到每个气矿 3 个。
2. 气堆在 200 以上用不掉，矿又紧：看满 30 秒以后拉一个去采矿，之后每 15 秒再拉一个。build 接下来马上要很多气时不拉。
3. 自己拉走几个采气的：气够的时候，副驾不派回去（60 秒以后也不）；一直卡在气上的时候，大约 5 秒后派回去。
4. `!gas remind`：卡在气上时听到“气不够了，派农民去采气”，气堆起来时“气太多了，可以拉几个去采矿”，屏幕 Make 行有 `Gas: bank ..., waiting for ..., N on gas, short -> M`。
5. 觉得拉得太早或太晚、调得太慢或太快，告诉 Claude（`macro.auto_gas.watch_s`、`waiting_share`、`bank_high`、`minerals_short`、`min_change_s`）；不要这个就 `macro.auto_gas.plan: false`（每个气矿永远 3 个）。

## 在建筑里升级或造的：下一局听什么（2026-11-24）

详情见 `docs/progress.md` 的“在建筑里升级的提示”一节。神族闪烁追猎（`copilot play --race protoss --build blink`）最明显。

1. 暮光议会还在造的时候：听到“暮光议会造好后升闪烁”，屏幕 `Next: Blink [Twilight Council: B] ...  AFTER Twilight Council`；这时不说“落后了：闪烁”，也不显示 `BEHIND`。
2. 暮光议会造好：听到一次“暮光议会好了，升闪烁，B”，聊天里是“暮光议会好了，升闪烁 [Twilight Council: B]”。
3. 造好以后不升：15 秒后说一次“落后了：闪烁”（从造好算起）。
4. 人族兴奋剂（科技挂件）、虫族跳虫速度（血池）一样：“兵营科技挂件好了，升兴奋剂” `[Barracks Tech Lab: T]`、“血池好了，升跳虫速度” `[Spawning Pool: M]`。农民造的建筑还是原来的 `[V C]`。
5. 折跃门上造兵的快捷键按和传送门一样算（追猎者 S），没在游戏里核实；不对的话告诉 Claude。

## 标记问题、事后找到（2026-11-24）

Steven：“also make sure we have a mechanism which have good logging for future improve opportunity and debug troubleshoot”。详情见 `docs/progress.md` 的“日志”一节。

1. 正常开一局（窗口或 `uv run copilot play`）。看到副驾做了不对的事（采气派错人、拉散太早、该补的没补……），马上在聊天框里打 `!bug` 加一句备注，例如 `!bug 气矿派了 4 个人`。不想打字就只打 `!bug`。
2. 应该看到：屏幕左上（Save 行下面）白色的 `Marked 3:12 (#1): in the log and the summary` 几秒，语音“记下了”。没反应的话说明聊天没收到，告诉 Claude。
3. 打完看赛后摘要最后几行：`marks (!bug): N, at these game times in the replay:`，每行是编号、游戏时间和备注。窗口里的摘要一样有。
4. 去录像里找：“Open run folder”打开这局的文件夹，双击 `replay.SC2Replay`，拖到那个时间。
5. 把问题告诉 Claude 时，说哪一局（文件夹名）和第几个标记就行。Claude 看 `copilot.log` 的 `[mark #N]` 和 `events.jsonl` 的 `mark` 事件，那里有那一刻的钱、人口、每个基地的农民、副驾接管的单位和原因、存钱、build 的步骤、教练刚说过的话、副驾最近的 20 条指令。
6. 几局以后跑 `uv run copilot runs --kind play`：最近的局、每个行为被你抢回的比例、出过的错、卡人口的时间、所有的标记。哪个行为抢回比例高、哪个错误反复出现，就是下一步要改的地方。
7. 出了错（副驾某个行为报错被关掉、整局崩了）：不用截图，`copilot.log` 里有完整的 traceback；开局前就崩了的看 `runs\crash-*.log`。

## 模拟玩家 `copilot simtest`：怎么看结果（2026-11-24）

不用人：`uv run copilot simtest --race R --build KEY --vs Z --difficulty Easy [--profile sloppy] [--seed N] [--assist name=mode]`。详情见 `docs/progress.md` 的“模拟玩家”一节。

1. 终端最后几行：`ran to the end` 就是过了；`steps done / skipped on purpose / given up`（放弃的写了原因，例如 `no maker free`）、出的兵、听到的提示、故意犯的错、标记。
2. 标记（`marks`）是要看的：每个写了检测器的名字和游戏时间，到回放里那个时间看发生了什么；同样的标记在 `copilot.log` 和 `summary.json` 里，状态和 `!bug` 一样。
3. 想测某个辅助技能：`--assist auto_supply=remind` 让模拟玩家等教练的提醒再补，`=off` 让它自己补；`--profile sloppy` 看副驾怎么应付犯错的玩家。
4. 模拟玩家自己的不足（出兵慢、部队只会守家）会让“钱多生产却闲着”这类标记多一些，先看副驾那边的标记（指令没回声、过时的提示、提醒没来、卡人口）。

## 人族的自动技能：下一局看什么（2026-11-26）

矿骡、扫描、兴奋剂默认都是 auto（`!mule`、`!scan`、`!stim` 加 `off|remind|auto`）。坦克和寡妇雷归共用的自动收放（`!deploy`，`!siege`、`!tank` 也行），见下一节。详情见 `docs/progress.md` 的“人族第一批自动技能”和“自动收放”两节。场景都过了，下面几件只有你在键盘前才能看。

1. （架着的坦克：见下一节“自动收放”。）
2. **兴奋剂**：一群陆战队（3 个以上）攻击移动过去打。敌人进射程时应该同一步一起打针（`AI-stim`），打针以后接着打，不会往回跑。打不过的仗（对面明显多）不打针。哪次打早了、打晚了、该打没打，打 `!bug`。
3. **矿骡和扫描**：轨道到 50 能量就扔矿骡；对面出过隐形单位以后，或者 5:30 以后，留 50 能量给扫描。隐形单位打你的时候应该自动扫。你自己扫过、扔过的那个轨道，副驾 1–3 秒内不动它。
4. 哪个不想要，就 `!xxx off`，或者 `!xxx remind` 只提醒（“可以扔矿骡”“打兴奋剂”“有看不见的敌人在打，扫描一下”）。

## 大和炮（2026-12-10）【需人工】

默认 auto，`!yamato off|remind|auto`。规则见 `docs/progress.md` 的“大和炮自动放”一节（偏差 245–248）。场景 `terran_yamato` 过了（两艘大和对雷神加陆战队只打雷神一炮；对航母和风暴舰一艘打一个；你自己放了以后不补第二炮；提醒模式只说话）。下面几件要你在键盘前看。

```powershell
C:\Users\<you>\.local\bin\uv.exe run copilot play --race terran --vs protoss --difficulty Hard
```

大和要先在核聚变芯体升武器改装，没升之前它什么都不做。

1. **该打的打了没有**：几艘大和 A 过去，对面有航母、风暴舰、雷神、架起的坦克、高阶圣堂这类，进射程（10 格）应该有一艘放大和炮（圈上 `AI-yamato`）。陆战队、跳虫、追猎这类便宜的不打。
2. **不重复**：一个雷神、一艘航母只挨一炮（剩下的血用炮打完），对面的大和（550 血）才会两艘一起打。哪次两艘打了同一个、或者该打没打，打 `!bug 大和`。
3. **你自己放**：你自己点了一艘放大和炮，副驾不会再派另一艘打同一个。你刚给大和下的命令（半秒内）副驾不碰；副驾放炮时你给那艘下命令，它 5 秒内归你。注意：引导那 2.3 秒里你的移动、停止会排在大和炮后面，游戏不让中途取消。
4. **打完以后**：游戏先让放完炮的大和接着打那个目标（场景里雷神那次 2 秒，航母那次 3 秒以上），副驾恢复的原命令（比如你的 A）排在后面。看它打完以后是不是回到你的 A，有没有一直追着那个目标跑远。
5. **提醒模式**：`!yamato remind`，有该打的目标时说“可以放大和炮”，屏幕上写 `AI-yamato: Thor in range` 这类，不自己放。

2026-12-13 改了（偏差 253–254，`docs/progress.md` 最后一节）：不在优先表里的要值 250 以上、剩血至少 120，所以破坏者（200）、眼虫（200）不再挨炮，腐化者（250）照打；感染虫这类施法单位剩 72 以上照打。赛后摘要 `auto_yamato:` 那行是 “N hits seen (K killed)”，打死的也算打中，不应该再是 “0 hits seen”。

## 自动收放：坦克、寡妇雷、解放者（2026-11-26）

默认 auto，`!deploy off|remind|auto`（`!siege`、`!tank` 是同一个开关，坦克、雷一起；解放者 2026-12-14 起不自动，见第 6 条）。规则见 `docs/progress.md` 的“自动收放”一节（偏差 185）。场景 `terran_deploy` 过了；下面几件要你在键盘前看。

```powershell
C:\Users\<you>\.local\bin\uv.exe run copilot play --race terran --vs zerg --difficulty Medium
```

1. **停下来就架**：坦克或寡妇雷停下来、没有命令 2 秒，就架起或埋下（圈上 `AI-deploy`）。刚出工厂的坦克在集结点也会架起。不想要：`!deploy off`。
2. **你 A 过去，它们自己收、走、再放**：编队里有架着的坦克、埋着的雷，加上生化部队，A 到 3 格以外的地方。
   - 应该看到坦克收起、雷钻出来，然后跟着走（收起要 2–3 秒，所以比生化慢一点出发）。
   - 到了以后：雷埋在生化部队前面约 4 格，坦克架在生化部队后面约 3.5 格，几辆横着拉开，不挤一堆。走过去的最后几格（最多 6 格）是副驾调的，目的地还是你点的地方。
   - 最要紧的一件：**副驾看不看得到你给架着的坦克下的命令**。游戏对架着的坦克的移动可能不回声；副驾的办法是看你下命令时选中了哪些单位（场景里用 F2 选中测过，见 `docs/progress.md`）。编队键（1、2……）、框选、F2 都试一下。哪次坦克没动，打 `!bug 坦克没收`。
3. **路上碰到敌人**：A 过去的路上，敌方地面部队进了坦克 15 格（射程 13 + 2）就地架起，敌人进了雷 8 格（空中的也算）就地埋下。敌人走了 5 秒，它们收起接着往你点的地方走，到了再放下。敌人贴脸（4 格以内）时坦克不架，用收起的样子打。
4. **点射不算移动**：架着的坦克，你右键或 A 射程内的一个敌人，坦克不收起，照打。
5. **你自己按 E**：你自己收起或架起的，副驾 10 秒内不改回去；你接着给它命令的话，按新命令来。
6. **解放者**（2026-12-14 起，偏差 297）：副驾不再自动切对地或收起，什么时候架、圈放在哪全由你。看一下：解放者停下来不会自己架，你按 E 架下去的，你 A 走别的兵时它也不会被收起。想要回原来的自动：`config/default.yaml` 里 `macro.auto_deploy.units.LIBERATOR.auto: true`。
7. **觉得位置不对**：雷太靠前、坦克太靠后、拉得太开，告诉 Claude，改 `config/default.yaml` 的 `macro.auto_deploy.units` 里的 `offset`、`spacing`。等的时间是 `settle_s`（2 秒）和 `arrive_s`（1 秒）。

## 自动收放：潜伏者、脊针爬虫、孢子爬虫（2026-11-26，虫族）

和人族的坦克是同一个开关（`!deploy`；虫族也可以打 `!lurker`、`!crawler`、`!spine`、`!spore`）。规则见 `docs/races/zerg.md` 的 Z42。场景 `zerg_deploy` 过了；下面几件要你在键盘前看。

```powershell
C:\Users\<you>\.local\bin\uv.exe run copilot play --race zerg --vs terran --difficulty Medium
```

1. **潜伏者停下就钻**：没有命令 2 秒就钻地。和跳虫、蟑螂一起 A 过去，到了应该钻在部队前沿（场景里有一个常被跳虫挡住，停在前沿后 1–2 格），路上敌方地面部队进了 10 格就地钻。
2. **最要紧的一件：副驾看不看得到你给钻地的潜伏者、扎着的爬虫下的命令**。场景里游戏对它们单独的移动、右键、攻击既不回声也不报错。副驾的办法是看你下命令时它们是不是被选中（F2 全选的部队测过）。编队键、框选、F2 都试一下：钻地的潜伏者跟着部队 A 走了没有？哪次没动，打 `!bug 潜伏者没出土`。
3. **爬虫**：扎着的爬虫单独右键，副驾大概看不到（同上）。先按拔起（U），再右键到菌毯上的地方：到了停 2 秒，它自己在菌毯上扎下，几个之间不挤（每个 2 x 2 格）。
   - 右键到没有菌毯的地方：它不扎，副驾说一次“这里没菌毯，爬虫扎不下”；菌毯铺过来以后它自己扎。
   - 框选两个拔起的爬虫一起右键：场景里一条命令只走了脊针，孢子没动。你在游戏里框选、右键，两个都走了吗？
4. **觉得位置不对**：告诉 Claude，改 `config/default.yaml` 的 `macro.auto_deploy.units` 里 `LURKERMP` 的 `offset`、`spacing`，爬虫找菌毯的范围是 `max_adjust`（6 格）。

## 测试清单：11-26 晚上和 11-27 合进来的（Steven 起床后）

下面这些都在 `try-all` 上，每个功能的场景都无人值守跑过了。11-27 的重构只调结构；改了行为的主要是神族折跃门冷却的算法，前后量过，教练说的话在每局的波动里。下面几件要你在键盘前看，每个种族打一局就能看到大部分。

**先看这几件**（只有你能判断）

1. **教练是不是太吵**：作战计划、侦查、钱够了、再造一个兵营、再造一个气矿，现在都会说话。
   - 每分钟最多 6 句的上限只管“空闲”“补农民”“花钱”“能量满了”（“再造一个兵营”归“空闲”那条）。计划、侦查、钱够了、再造气矿不在上限里。
   - 太多就关掉一个（`!plan off` 等，见最后的开关表），告诉 Claude 关的是哪个。
2. **部署后的单位听不听你的**：监视模式的观察者、固定模式的监察王虫、扎着的爬虫、钻地的潜伏者、架着的坦克。
   - 场景里游戏对它们单独的移动不回声（坦克是“可能不回声”），副驾只能看你下命令时选中了谁。
   - 观察者见下面神族第 5 条；坦克、潜伏者、爬虫见“自动收放：坦克、寡妇雷、解放者”和“自动收放：潜伏者、脊针爬虫、孢子爬虫”两节。
3. **保持阵型（march）是帮忙还是碍事**：它是在你刚下的 A 上动手的，和平时“你刚命令过的不碰”相反。它只调快慢，目的地还是你点的地方。
4. **聊天里的字看不看得清**：`!help`、`!status` 一次发十几行，最长一行 76 个字符。聊天框只显示最近几行，过一会儿就淡掉（游戏菜单的消息记录里能看全）。SC2 聊天一条有没有长度上限，没查过。
5. **作战计划有没有用**：照着它说的分队打，知不知道兵该去哪。屏幕上的 `PLAN:` 一行和地图上的圈看得清吗。

### 1. 人族一局（教练的几样三个种族一样，在这局看）

```powershell
C:\Users\<you>\.local\bin\uv.exe run copilot play --race terran --vs zerg --difficulty Medium
```

不加 `--build`：人族打虫族跟 `hellbanshee`（恶火、死神、女妖，有医疗运输机和坦克）。

1. **钱够了**（`!afford`）：说“下一步：X”时钱不够的那一步，钱够了再说一次“钱够了：X”，带热键；屏幕 Make 行 `Can afford now: X [..]`。
   - “钱够了”扣掉副驾留着的钱，还要人口和要的建筑都有。
   - 每一步最多三次：下一步、钱够了、落后了（从钱够了算起 15 秒）。一开始钱就够的照旧最多两次。
2. **再造一个兵营**（`!more`）：出兵建筑全都在忙 20 秒，副驾没留着的矿一直有 400 以上：“兵营都在忙，钱也攒着：再造一个兵营”，屏幕 `Make: Barracks [B B] (all busy)`。
   - 说的是你最多的那种建筑。说过以后要再忙满 20 秒才说第二次。卡人口、200 人口、已经在造一个、build 这一步就是出兵建筑时不说。
   - 出兵建筑全忙的时候，和说了这句以后 60 秒，不说“晶矿多了，花钱”。
3. **再造一个气矿**（`!gasmore`）：最近 30 秒里一半时间在等气，气矿都满了，矿有 300，某个基地旁边有空气泉：“气不够，气矿都满了：再造一个气矿”，屏幕 `Make: Refinery [B R] (gas short, all full)`。
   - 有气矿没满时不说（那是采气的事）。
4. **侦查**（`!scout`）：hellbanshee 的侦查点是兵营好了、死神出来、女妖出来、5:30 扫描。到点说一次，例如“侦查：派工程车去看气矿数、分矿”。扫描那一步要等一个轨道有 50 能量才说。
   - 150 秒没看到对面的建筑：“很久没看对面了，用扫描去看一眼”（没有 50 能量的轨道就派死神，都没有就派工程车）。
   - 看到新东西：只说上次以后新看到的，最多每 60 秒一次：“又开了一个分矿”（对面出生点以外的主基地比说过的多）、“新发现：感染深渊”（第一次看到的建筑种类），两样都有就合成一句。气矿、补给、地堡炮台爬虫这类防御建筑、数量都不说；没有新东西就不说。屏幕上 `| new 9:39: ...` 是最近一次说的。5:00 前看到对面的建筑在你这一半：“发现对面的野……：可能要早攻，先守”，之后 90 秒作战计划不进骚扰、进攻（兵力明显占优时除外）。
   - 屏幕 `PLAN:` 下面一行：`SCOUT: seen 0:12 ago | ...`。
5. **作战计划**（`!plan`）：hellbanshee 是：先守分矿 → 两个恶火好了，和死神一起去对面三矿 → 两个隐形女妖好了，去对面矿区杀工蜂 → 兴奋剂和攻击一级好了、部队人口 50，生化带坦克推对面三矿。
   - 换阶段时说一句，连着每队怎么分（“3队两个恶火、一个死神打对面三矿，1队主力守分矿”）。
   - 能算出还有多久的（时间点、正在研究的升级），提前 30 秒倒数一次，例如“再25秒进攻，等……”。
   - 按兵力说：要进攻时不到对面 0.8 倍“兵力不够，先守，补兵再打”；1.5 倍以上、部队人口 20 以上“兵力占优，可以提前打”；进攻中掉到 0.6 倍以下“打不过了，撤回来，补兵再打”；家里被打、主力不在家“家里被打了，主力回防”。
   - 只提建议，不发命令。话只有语音和屏幕，不发到聊天。`!plan off`：不说、不画，后台照算。
6. **保持阵型**（`!march`）：6 个以上作战单位 A 到 20 格以外，里面有医疗运输机或比最慢那类快 15% 以上的兵（恶火）。
   - 快的最多领先最慢那类兵的前沿 3 格，医疗运输机跟在前沿后面 2 格，头上 `AI-march`。
   - 敌人进了慢兵 12 格以内，或者前沿到了你的点 6 格以内：全部放开，还原成你自己的 A。
   - 你给其中一个下新命令，那一个马上放开。右键移动不管。
   - 架着的坦克不算进队伍，收起来以后算（和部署一起时见“自动收放”）。
   - 血少的放后面（偏差 356）：血加护盾不到一半的兵，A 过去时保持在血多的最前面那个后面 3 格；站在前面的原地停下，等血多的走过去再跟上。同一种兵（比如 8 个航母、一群虚空）里有血少的也会触发。航母、虚空现在也算作战单位。看：血少的是不是停下让路、没有往回穿过部队，打起来以后是不是照常撤退（残血撤退管）。
7. **辅助单位躲火力**（`!safety`）：医疗运输机挨打，或者进了敌人射程 + 1 格，又没在治疗：退到部队后面，离开所有射程 2 格以外，头上 `AI-safe`。
   - 安全 1 秒以后飞到最近的自己作战单位那里，不飞回原处。
   - 在治疗的不退，除非血不到一半，或者有 4 个以上敌人能打它。装着兵的不管（那是你在空投）。
8. **拉散**（`!split`）：电脑出了毒爆，陆战队、劫掠者、SCV（矿区里采矿的也算）会拉开（`AI-split`）。电脑不出毒爆就看不到。
   - 别的种族打虫族也拉散：神族是狂热者、使徒、高阶圣堂、探机；虫族是跳虫、工蜂。跳虫的好处小（场景里多活一只左右）。
9. **Shift+1 合编队**：自动编队把新兵放进 2 队。按 2，再 Shift+1：合进 1 队的兵马上离开 2 队，选中的变成 1 队（原来的加合进来的）。
   - 只合一部分（按 2，Shift 点掉几个，再 Shift+1）也一样。之后新出的兵只进 2 队，不加进你的选择。`!group off` 关自动编队。
10. 矿骡、扫描、兴奋剂：见“人族的自动技能”。坦克、雷、解放者：见“自动收放：坦克、寡妇雷、解放者”。

### 2. 神族一局

```powershell
C:\Users\<you>\.local\bin\uv.exe run copilot play --race protoss --vs terran --difficulty Medium
```

不加 `--build`：神族打人族跟 `blinkcolossus`（使徒、观察者、巨像）。它没有哨兵、高阶圣堂、先知：想看第 1–3 条，自己造一两个。

1. **守护盾**（`!shield`）：部队被远程兵打了就开；现在还没挨打、但已经有 3 个远程敌人把你的单位放进射程，也开。一个位置只开一个哨兵（`AI-shield`）。
2. **反馈**（`!feedback`）：敌方施法单位（医疗运输机、渡鸦、幽灵、女妖……）有 50 能量以上、在射程里：最近的空闲高阶圣堂去反馈（`AI-feedback`）。
   - 先挑能量最多的；几个圣堂不打同一个。圣堂不会为这个走过去。放完回到原来的命令。射程 10、能量 50 是配置里的数，还没核实。
3. **先知光束**（`!beam`）：光束开着，9 格内 4 秒没有地面上的敌人（单位或建筑），就关掉（`AI-beam`）。刚开的也先等 4 秒。开光束还是你的事。
4. **安全影子**（`!shade`）：影子去的地方明显打不过（对面至少 2 倍、值 200 以上），使徒站的地方又没那么危险：取消影子，使徒留在原地（`AI-shade`）。
   - 影子离使徒不到 3 格，或者只剩不到 0.4 秒，不取消。每个影子只取消一次。
   - 作战计划第二段就是“使徒好了，去对面矿区骚扰”，正好试。
   - **棱光校准**（`!prismatic`，也可以 `!align`、`!voidray`）：虚空辉光舰在打重甲目标（蟑螂、追猎者、坦克、雷神、航母、地堡和炮台这类防御建筑……），技能好了，就替你开（`AI-prism`），同一群里够得着重甲的一起开，说一声“棱光校准”（20 秒内只说一次）。
     - 不开的时候：只有轻甲（跳虫、陆战队员）；重甲加起来不到 250 血盾（一个追猎者不开，两个开）；辉光舰在走（你在拉它走或撤退）；你刚给它下过命令（0.5 秒）。
     - 开完接着打原来的目标（场景里看过：不打断）。技能好没好问的是游戏，冷却中不会去开。
     - 要试：打虫族或人族，造三四个辉光舰去打蟑螂、坦克这种；`!prismatic remind` 换成只提醒（“开棱光校准”）。
5. **观察者的监视模式**（`!deploy`，和坦克是同一个开关）：停下 2 秒多开监视模式（`AI-deploy`）。
   - 和别的兵一起 A 走（F2、编队）：马上收起，跟着走，到了你的点再开。
   - 有敌人能打到它、或刚挨了打：先变回能动的躲开，安全了才开。
   - **最要紧的**：场景里只选观察者一个、给它移动，游戏把命令丢了，不回声也不报错，副驾看不到，它没动。所以只有它一个时，要你自己先关监视模式。
   - 你在游戏里单选它点一下，看动不动；编队键、框选、F2 也都试一下。不对就 `!bug 观察者没收`。
6. **后撤**（`!retreat`）：残血后撤现在算护盾：生命加护盾低于最大生命的 0.35 才撤（`AI-retreat`）。生命 30%、护盾还多的追猎不再往后跑；护盾打光以后和原来一样。
7. **教练**：和人族那局一样，几处不同：
   - “钱够了”要有造好的水晶塔（造了一半的不算）；折跃门出的兵要等折跃门冷却好、有地方折跃。
   - “再造一个”说的是传送门（折跃门算传送门）。
   - 侦查点：16 人口派探机（“侦查：派探机去看气矿数、附近有没有野建筑”），第一个使徒，第一个观察者。
8. 开局第一个补给建筑先拿钱（P10）搬成了共用的，人族也用上了（量过，人族和以前一样；虫族用自己的领主规则）。神族照旧，见“存着的钱”。

### 3. 虫族一局

```powershell
C:\Users\<you>\.local\bin\uv.exe run copilot play --race zerg --vs terran --difficulty Medium
```

不加 `--build`：虫族打人族跟 `zvtroach`（蟑螂、破坏者、女王）。

1. **输血**（`!transfuse`）：交战中血不到一半、少了至少 75、值 100 以上的单位或建筑（跳虫、毒爆、工蜂不算）：菌毯上最近的女王去输（`AI-transfuse`）。
   - 女王留着注卵或放肿瘤的 25 能量；不在菌毯上不输（游戏的规定）。同一个目标 7 秒内不再输。
2. **胆汁**（`!bile`）：破坏者只打不会动的：架着的坦克、对地的解放者、埋着的雷、地堡、会打地面的建筑（`AI-bile`）。几发按血加护盾、每发 60 算够。
3. **监察王虫的固定模式**（`!deploy`）：和观察者一样，见神族第 5 条。场景里只选它一个移动，游戏同样不回声。
4. **侦查**：0:01 第一个领主去对面分矿；18 人口派工蜂；跳虫速度好了两只跳虫去对面分矿和三矿门口；巢穴好了“变一只眼虫，用变形虫去看对面的科技和兵力”。
   - 最后这句要等你有一只 50 能量的监察王虫才说（施法的侦查等能量）。
5. **作战计划**：先守，狂补工蜂 → 四只蟑螂好了，还是守，补工蜂到六十六个 → 攻防一级和蟑螂速度好了，蟑螂破坏者全军进攻（2 队两只蟑螂留在主矿防空投）。
6. **教练**：“钱够了”要有幼虫（单位）或工蜂（建筑）。虫族没有“再造一个兵营”，用原来的“幼虫不够了，家里补个孵化场”；打 `!more` 会说“这个种族没有再造生产建筑”。
7. 潜伏者、爬虫：见“自动收放：潜伏者、脊针爬虫、孢子爬虫”。

### 开关

- 开局就关：开局窗口的 Assists 页（教练的七条在左边 COACH AND CONTROL GROUP，种族技能在右边 MACRO AND SKILLS），或者 `--assist plan=off`（聊天词也行：`--assist afford=off`）。
- 游戏里：微操和教练的规则是 `on|off`；自动收放和种族技能是 `off|remind|auto`，`remind` 只提醒。
- `!status`：语音只说关着的和只提醒的，最后说“其余都开着”；队伍聊天里按组发每个开关。`!help`：聊天里发每个命令和它管什么。
- 教练的规则关着时，状态行末尾多一段，例如 `| plan:off more:off`。

| 命令 | 管什么 | 默认 |
| --- | --- | --- |
| `!afford` | 钱够了提醒 | on |
| `!more` | 再造生产建筑（人族、神族） | on |
| `!gasmore` | 再造气矿 | on |
| `!skip` | 跳过落后的步骤（off：build 一直等这一步） | on |
| `!upgrade` | 升级提醒（攻防等级和闪烁、兴奋剂这类研究） | on |
| `!scout` | 侦查（off：不看、不报、不推迟计划） | on |
| `!plan` | 作战计划（off：不说、不画） | on |
| `!march` | 保持阵型 | on |
| `!safety` | 辅助单位躲火力 | on |
| `!split` | 拉散 | on |
| `!retreat` | 后撤 | on |
| `!deploy` | 自动收放，现在也管观察者、监察王虫（人族也能打 `!siege`、`!tank`，虫族 `!lurker`、`!crawler` 等） | auto |
| `!shield`（`!guardian`） | 自动守护者护盾（神族） | auto |
| `!feedback` | 自动反馈（神族） | auto |
| `!beam`（`!oracle`） | 自动关先知光束（神族） | auto |
| `!shade`（`!adept`） | 安全影子（神族） | auto |
| `!prismatic`（`!align`、`!voidray`） | 自动棱光校准（神族） | auto |
| `!transfuse`（`!transfusion`） | 自动输血（虫族） | auto |
| `!bile` | 自动腐蚀胆汁（虫族） | auto |

**觉得不对**：马上在聊天里打 `!bug` 加一句备注（例如 `!bug 计划说进攻太早`），怎么事后找到见“标记问题、事后找到”。告诉 Claude 哪一局（文件夹名）、第几个标记就行。

## 新地图：Battle.net 下载的天梯图（2026-11-27）

Steven 在 Battle.net 建房间、进多人模式时下载的图，主会话从 Battle.net 缓存（`C:\ProgramData\Blizzard Entertainment\Battle.net\Cache`）复制了依赖虚空之遗的 32 张，放进 SC2 的 `Maps`。缓存里的原文件没动。只依赖虫群之心的两张（JD-2研究站、泥泞都市）没放，Steven 说去掉的两张（Big Game Hunters、Emerald City）也没放。

| 文件夹 | 张数 | 能不能用 |
| --- | --- | --- |
| `Maps\Ladder2026-1v1` | 7 | 每张跑了一局 `autotest --fast`，都过了，每局 80–110 秒 |
| `Maps\Ladder2026-2v2` | 9 | 8 张做了组队版，各跑一局 2v2，都过了（见下） |
| `Maps\Ladder2026-3v3` | 9 | 先放着，以后支持 3v3 |
| `Maps\Ladder2026-4v4` | 7 | 先放着，以后支持 4v4 |

- **1v1**：WashoutLE、AtEternitysEdgeLE、RorschachLE、RainfallLE、BlackrockLE、LockdownLE、SanctuaryIIILE。开局窗口里直接选，或者 `--map BlackrockLE`。
- **2v2**：要选 `Maps\Teams` 里的组队版，例如 `--mode 2v2 --map RustBucketLE_2v2`。
  - 能用的：FearandFaithLE_2v2、NewBedofChaosLE_2v2、ReclamationLE_2v2、RustBucketLE_2v2、RhoskallianLE_2v2，以及 MPQ 修好以后重新做的 Yellowjacket_2v2、FieldsofDeathCE_2v2、UndercurrentLE_2v2（2026-11-27 各跑一局 `autotest --fast --mode 2v2`，人族 2v2rax，都 PASS，每局约 2 分钟：`runsutotest61127-120502`、`-120700`、`-120856`）。
  - OldSunTempleLE 其实是 1v1 图（4 个出生点、2 个玩家位），做不成 2v2。`Maps\Teams\OldSunTempleLE_2v2.SC2Map` 是以前做坏的，现在开局前就会被拒绝，可以删掉。
- 在这些图上打一局，看：自动补给站的位置、分矿和分农民是不是正常。这些以前只在 Melee 图和 2019 年的天梯图上测过。

## 新地图：AI Arena 的 1v1 图（2026-12-16）

Battle.net 里建不了房间（官方、天梯地图列表都是空的），2v2–4v4 的图网上也找不到，Steven 同意下 AI Arena（机器人天梯）的图。主会话从 aiarena.net 每个赛季的地图列表里每张图取最新版，共 42 张（213 MB），放进 `Maps\AIArena`。2019 年已有的 Acropolis、Ephemeron、Thunderbird 和微操图没下。42 张都只依赖虚空之遗，都是 1v1（LastFantasyAIE 有 3 个出生点）。

- 每张跑了一局 `autotest --fast --minutes 3`，种族轮流（人族、神族、虫族，前两张是虫族），42 张都 PASS，每局 52–66 秒：没有被拒的指令，补给没卡过，2 分钟时都是 16 个农民。
- 开局窗口里直接选，或者 `--map PylonAIE_v4`。图名带 AIE 的是 AI Arena 为机器人改过的天梯图版本。

## 中文 / English（2026-11-27）

- 开局窗口右上角的“语言 中文 | English”：点一下，窗口马上换语言并记住（`runs/start-last.json`），已经选好的种族、地图不变。用英文打一局，听教练是不是英文（Windows 自带的 Microsoft David 语音），build 的提醒是不是 “Next: Barracks, B B”；游戏画面上的字两种语言都是英文。

## 教练的后期：跳过的步骤、钱多了花在哪、攻防（2026-11-27）

- 故意不造 build 的某一步（比如 `chargearchon` 的星门），后面的照造、钱攒着：大约一分钟后教练说一次“先跳过星门”，屏幕上 “Skipped: Stargate”，星门造的虚空辉光舰和先知一起跳过，“下一步”和“晶矿多了，先造……”从此说真正的下一步（这局应该会听到第六个传送门和圣堂文献馆）。
- 锻炉（工程站、进化腔）空着、钱够：“锻炉空着：升地面攻击二级”；缺暮光议会（军械库、巢穴）时说“地面攻击二级要先有暮光议会”。每一级最多说两次。
- 生产建筑都在忙还攒着钱：“传送门都在忙，钱也攒着：补到六个传送门”（build 写的数，或按收入算）；够数了还攒着，就说部队缺的建筑（“造圣堂文献馆，高阶圣堂武士要用”）、没有升级建筑时造一个、农民满了开分矿。同一句话最多两次，然后换下一句或不说。看一下这些话会不会太多、说得对不对。
- 关键研究：有 4 个追猎者、暮光议会空着时，教练说“暮光议会空着：升闪烁”（没有暮光议会就说“闪烁要先有暮光议会”）；人族陆战队对应兴奋剂、战斗盾，虫族蟑螂对应蟑螂速度。
- 新的神族 build：`copilot play --build voidray`（双星门虚空辉光舰，Harstem），或者在开局窗口里选它。

## 自动补步骤（auto_step，2026-11-27）

- 默认关。在开局窗口的“运营和技能”里把“自动补步骤”改成 auto，或者游戏里打 `!step auto`（`!step off` 关掉）。
- 试法：选一个 build，故意不造它的某一步（例如先知），钱攒着。那一步到点 30 秒以后，副驾会替你造，并说“帮你造了先知”，屏幕上 “Copilot made: Oracle”。到点超过 90 秒的步骤它不再补，交给“先跳过”。看它造的位置合不合适，有没有抢你正在用的农民或建筑。

## 每一句语音都进聊天（voice.chat，2026-11-29）

（2026-12-16 起默认只发 build 的步骤和作战计划，见文末“聊天只留 build 和作战计划”；配置里 `voice.chat: all` 就是下面写的样子。）

- 默认开，三个种族一样。副驾每念一句，聊天框（队伍频道）同时出一行同样的话，快捷键在方括号里，例如“钱够了：传送门 [B G]”。英文局发英文。没念出来的（排队被挤掉、等太久过期）聊天里也没有；静音（`!voice off`）时聊天里也没有。
- 正常打一局，看三件事：
  1. 聊天框一次能显示几行、一行留几秒（Claude 量不到，要看屏幕）。
  2. 会不会太多、挡视线；build 的“下一步”有没有被挤出去（屏幕左上的 `Next:` 一直在）。
  3. 想不想要“静音但聊天照发”。
- 嫌多：在 `config/default.yaml` 的 `voice:` 里把 `chat` 改成 `steps`（2026-12-16 起的默认）或 `off`（开局窗口和聊天命令里都没有这个开关）。

## 造兵建筑自动进 4 队（auto_group_buildings，2026-11-29）

默认关。要先在你手上试过，才决定要不要默认打开。

- 打开：开局窗口“教练和编队”里把“造兵建筑编队”改成 on；或者 `uv run copilot play --assist auto_group_buildings=on`。只能开局前设，游戏里的 `!` 命令改不了它（`!group off` 只停掉编队，选中照样会被还回来）。
- 打开以后 9 队归副驾用：副驾每次下命令，都先把你当时的选中存进 9 队，再还给你，所以你放在 9 队里的东西会丢。
- 怎么试：正常打一局（人族最好，神族、虫族也行），造兵营、重工厂、星港（神族传送门、机械台、星门，虫族孵化场）。

**看什么**
1. 每个造兵建筑造好时，上面出现 “G4” 三秒；按 4 能选中所有造兵建筑。
2. 副驾在干活时（农民去采矿、造补给、微操），你的选中有没有跳、闪，或者一瞬间变成别的单位又变回来。
   - 最要紧的一条：按了 A（攻击移动）或者技能键、光标还在等你点的时候；选好建筑、虚影跟着鼠标准备放的时候，光标或者虚影会不会自己没了。API 看不到这个，场景测不出来；如果会，这个功能就不能用。
3. 你选了好几种兵、按 Tab 切到第二组时：副驾下命令以后，还停在第二组，还是跳回第一组？面板上你正看着的那个单位有没有变？
4. 点一个敌人的单位或者一块矿看信息：几秒以后还选着它吗？
5. 什么都不选（例如选中的单位死了）：会不会突然选中什么东西？
6. 手感：点兵、框兵、下命令有没有变慢、有没有吞操作。
7. 9 队：双击 9 跳不跳镜头（不该跳）；你自己按 9，会选中副驾最后一次存的东西，这是预期的。

哪里不对，马上在聊天里打 `!bug 选中跳了`（写清楚是哪一条），赛后告诉我是第几条。

## 【需人工】画面：窗口、全屏、无边框窗口、跟随星际2设置（2026-12-04）

你问的“每次都是窗口模式”：以前副驾每局都让星际2用窗口打开（burnysc2 默认传 `-displayMode 0`），不管你自己在星际2里怎么设。现在开局窗口里 **开始游戏** 右边多了“画面”，四项：跟随星际2设置（默认）、窗口、全屏、无边框窗口；会记住上次选的。Claude 没有开全屏的局（会占你的屏幕），下面要你亲眼看。

**待核实的一件事**：星际2 的 `displaymode` 数字（`文档\StarCraft II\Variables.txt` 里那行，也是 `-displayMode` 参数）0 是窗口没有疑问；1 和 2 哪个是全屏、哪个是无边框窗口（星际2选项里叫“窗口化（全屏）”），找不到暴雪的文档，论坛的说法是 1 = 无边框、2 = 全屏，代码先按这个写。你的 Variables.txt 现在是 `displaymode=1`，所以窗口里“跟随星际2设置”后面写的是“无边框窗口”。

**先看一眼**：从 Battle.net 正常打开星际2 → 选项 → 图形，看“显示模式”现在是哪一项，记下来（这就是 1 的意思）。关掉星际2。

**每一项开一局**（VeryEasy、Simple64 就行，进了游戏看完就 F10 退出，每局一分钟左右）：

1. 双击 “SC2 Copilot”。**开始游戏** 右边应该是“画面 [跟随星际2设置：无边框窗口 ▾]”。
2. 选“跟随星际2设置”，开始游戏。窗口下面的输出里有一行 `[copilot] display: borderless (-displayMode 1; SC2's own setting, displaymode=1 in C:\Users\...\Variables.txt)`。看：星际2 打开的样子应该和你从 Battle.net 打开时一样（就是上面记下的那一项）。F10 退出。
3. 选“窗口”，开始：是一个带标题栏的窗口（和以前一样），输出里是 `display: windowed (-displayMode 0; chosen)`。
4. 选“全屏”，开始：输出里 `display: fullscreen (-displayMode 2; chosen)`。看是不是占满整个屏幕、没有标题栏。按 Alt+Tab 切到别的程序：真全屏通常会黑一下、游戏被缩小；再切回来。
5. 选“无边框窗口”，开始：输出里 `display: borderless (-displayMode 1; chosen)`。也占满屏幕，但 Alt+Tab 切出去不黑屏，游戏还留在那块屏幕上。
6. 第 4 和第 5 步如果正好反过来（选“全屏”出来的是无边框，选“无边框窗口”出来的是真全屏），告诉 Claude：只要改 `copilot/display.py` 的 `NUMBERS` 一行。如果 1 和 2 看起来一样，也告诉 Claude。
7. 你有第二块屏幕：这几局“屏幕”先留在“跟随星际2设置”，看全屏和无边框窗口出现在哪块屏幕上。选哪块屏幕的检查在下面“屏幕”一节。
8. 全屏和无边框窗口这两局里，顺便看副驾的语音和鼠标侧键（抢回）是不是照常工作。
9. 关掉开局窗口再打开：画面还是上次选的那项。换到 English：选的那项不变，写成 `SC2's setting: Borderless window` 等。
10. 都试完后，用记事本打开 `文档\StarCraft II\Variables.txt`：`displaymode=` 还是原来的数（副驾只读不写；你在星际2自己的选项里改过的话，是星际2改的）。

**不会变的**：`autotest`、`scenario`、`simtest`、`suite`、`spike` 这些无人值守的测试一律用窗口打开，不管配置里写什么，所以 Claude 跑测试时不会突然全屏占你的屏幕。命令行也能选：`uv run copilot play --display fullscreen`（`sc2`、`windowed`、`fullscreen`、`borderless`）。

### 屏幕：选星际2在哪块显示器上打开（2026-12-06）

你问的“要支持选择哪个屏幕吗？”：**画面** 右边多了“屏幕”。第一项“跟随星际2设置”什么都不传，和以前一样，星际2在它自己记住的位置打开；下面每块显示器一项。选了某块显示器，副驾给星际2传 `-windowx -windowy -windowwidth -windowheight`：窗口模式是那块屏的工作区（去掉任务栏），全屏和无边框窗口是整块屏。Claude 只跑了一局不传这些参数的 autotest，没有在哪块选定的屏幕上开过局，也没开全屏、无边框，下面要你亲眼看。

**待核实的几件事**：
- 全屏和无边框窗口时，星际2 是不是按 `-windowx/-windowy` 选屏幕。论坛上说是，找不到暴雪的文档。
- `-windowwidth/-windowheight` 算不算标题栏和边框。如果不算，窗口模式的窗口会比工作区高出一个标题栏，底边压到任务栏下面。
- 你的 Variables.txt 现在是 `windowx=0 windowy=0 windowstate=3`。3 是最大化：autotest 那局的星际2窗口在笔记本屏上是最大化的。2026-12-04 的时候还是 `windowx=-2560`，后来变了（星际2自己会改这个文件，副驾只读）。不知道命令行给了位置以后，星际2还会不会照 `windowstate=3` 最大化。

**你的两块屏**（`uv run copilot screens` 列出来的，用的是屏幕自己的像素）：
- `primary`：DISPLAY1，笔记本屏 2880×1800（缩放 200%，所以不认 DPI 的程序看到的是 1440×900），工作区 2880×1720。
- `DISPLAY2@-2560,0,2560x1440`：外接屏 2560×1440，在左边，工作区 2560×1400。

星际2 自己认 DPI（Windows 说它是“每个显示器”那种），坐标和上面一样。

**先看一眼**：在仓库目录跑 `uv run copilot screens`，应该是上面两行，再加一行 `sc2 ... now on DISPLAY1`。然后双击 “SC2 Copilot”，“屏幕”下拉里应该是“跟随星际2设置：主屏”“主屏 2880×1800”“副屏 2560×1440（左）”三项。

**每种组合开一局**（VeryEasy、Simple64，进了游戏看一眼就 F10 退出）。每局都看窗口下面输出里那一行，例如 `[copilot] display: windowed (-displayMode 0; chosen); screen: DISPLAY2 2560x1440 at -2560,0 (chosen, its work area): -windowx -2560 -windowy 0 -windowwidth 2560 -windowheight 1400`。

1. 画面“窗口” + 屏幕“副屏”：是不是在外接屏上，占满它的工作区？标题栏看不看得到？底边有没有压到任务栏下面？是不是最大化的样子（标题栏右上角是“还原”按钮）？
2. 画面“窗口” + 屏幕“主屏”：同样的几样，在笔记本屏上看。
3. 画面“无边框窗口” + 屏幕“副屏”，再“主屏”：分别出现在哪块屏？是不是占满整块屏、用那块屏的原生分辨率（看起来清楚）？
4. 画面“全屏” + 屏幕“副屏”，再“主屏”：分别出现在哪块屏？**分辨率**：全屏用的是 Variables.txt 的 `width=1680 height=1050`（16:10）。放在 2560×1440（16:9）的外接屏上会发糊，可能两边有黑边或者被拉宽；放在 2880×1800 的笔记本屏上比例对，但也比原生的糊。无边框窗口用的是屏幕原生分辨率，不会这样。要全屏又要清楚，就在星际2自己的选项里改分辨率（副驾不改 Variables.txt）。
5. 画面随便哪项 + 屏幕“跟随星际2设置”：和以前一样，在星际2自己记住的地方打开。输出里是 `screen: sc2, SC2's own window position, nothing sent (Variables.txt's windowx/windowy: DISPLAY1)`。
6. 每局退出后用记事本看一眼 Variables.txt 的 `windowx`、`windowstate`：星际2 退出时可能把刚才那块屏的位置存进去，于是下次“跟随星际2设置”后面写的屏也跟着变。这是星际2自己写的，副驾只读。
7. 关掉开局窗口再打开：屏幕还是上次选的那项。换到 English：变成 `Second 2560×1440 (left)` 这样，选的不变。
8. 可选：选“副屏”，关掉开局窗口，拔掉外接屏，再打开：“屏幕”回到“跟随星际2设置”，只剩“主屏”一项。命令行 `uv run copilot play --screen DISPLAY2@-2560,0,2560x1440` 照样开局，输出里写着 `DISPLAY2@-2560,0,2560x1440 is not connected now`，星际2 在它自己记住的地方打开。

**哪里不对告诉 Claude**，说清楚是第几步、哪种组合、出现在哪块屏、是不是满屏。如果全屏或无边框窗口不认 `-windowx`（不管选哪块屏都出现在同一块上），这两种模式就改成不传位置，开局窗口里说明屏幕只管窗口模式。如果窗口模式压到了任务栏，就是 `-windowwidth/-windowheight` 不算标题栏，Claude 把窗口改小一点。

### 屏幕：星际2的窗口出来以后，副驾把它挪到选的屏（2026-12-07，偏差 215）

你 2026-12-07 试的那局（无边框窗口 + 副屏，`runs/20261207-214448`）：输出里写着传了 `-windowx -2560 -windowy 0 -windowwidth 2560 -windowheight 1440`，星际2还是在主屏上打开。所以无边框窗口时星际2不认这几个参数（全屏多半也不认，窗口模式没试过）。按你选的办法：星际2的窗口一出来，副驾用 Windows 的窗口函数把它挪到选的那块屏上（只是挪窗口，不是模拟键鼠，也不读游戏内存）：窗口模式挪到那块屏的工作区，无边框和全屏挪到整块屏；原来是最大化的，先还原、挪过去、再在新屏上最大化。已经在选的屏上就什么也不做。这件事在一个后台线程里做，最多等窗口 20 秒（`game.screen_wait_s`）。挪完以后一直看到游戏开始后 3 秒（至少 8 秒，最多 2 分钟），因为星际2进游戏时可能再摆一次窗口；它自己又把窗口挪回去就再挪，一共最多 3 次。参数照传（不碍事）。

Claude 只能开窗口模式的局（全屏、无边框会占你的屏幕），而且今晚你的副屏没接着（`uv run copilot screens` 只列出 DISPLAY1），所以真的挪到副屏要你来看。

**每局都看输出里新的这一行**（在 `[copilot] display: ...` 那行后面几秒；也在这局的 `copilot.log` 里）：
- 挪了：`[copilot] screen: moved SC2 from DISPLAY1 to DISPLAY2 (borderless: the screen -2560,0,2560x1440); now window -2560,0,2560x1440`。窗口模式是 `(windowed: its work area -2560,0,2560x1400)`，最大化的话后面是 `now window ..., maximized`。星际2挪回去过就多一句 `, 2 moves (SC2 put it back)`。一开始就在选的屏上、进游戏时被星际2挪走、又被挪回来的，多一句 `(it was there at first; SC2 moved it as the game started)`。
- 本来就在：`[copilot] screen: SC2 already on DISPLAY1 (windowed; window -13,-13,2906x1746, maximized), not moved`。
- 没挪成：`SC2 did not stay on DISPLAY2: on DISPLAY1 after 3 moves (...)`，或 `SC2's window not found in 20 s ...`，或 `SC2's window not moved to ...: SetWindowPos failed (error N)`。
- “屏幕”选“跟随星际2设置”时没有这一行（什么都不挪）。

**四局**（VeryEasy、Simple64，进了游戏看一眼就 F10 退出；副屏先接好，`uv run copilot screens` 要列出 DISPLAY2）：

1. 画面“无边框窗口” + 屏幕“副屏”（就是你那局）：星际2先在主屏闪一下也没关系，几秒内应该到副屏上、占满整块副屏、清楚（原生分辨率）。输出那行应该是 `moved SC2 from DISPLAY1 to DISPLAY2 (borderless: ...)`。看：鼠标能不能正常移到副屏的四个边（星际2的边缘卷屏）；点击的位置对不对（点到哪就选到哪，不偏）；画面有没有拉伸或只占一部分。
2. 画面“无边框窗口” + 屏幕“主屏”：应该在主屏打开、占满。输出那行多半是 `SC2 already on DISPLAY1 ..., not moved`；如果星际2记住的位置在副屏上，就是 `moved SC2 from DISPLAY2 to DISPLAY1`。
3. 画面“窗口” + 屏幕“副屏”：带标题栏的窗口应该到副屏上，占满它的工作区（或者在副屏上最大化）。输出那行是 `moved ... to DISPLAY2 (windowed: its work area -2560,0,2560x1400)`，或者 `SC2 already on DISPLAY2`（星际2在窗口模式下认了参数）。看标题栏在不在、底边有没有压到任务栏下面。
4. 画面“全屏” + 屏幕“副屏”：**这一项要你确认**。真全屏是独占的，可能挪不动：输出那行如果是 `SC2 did not stay on DISPLAY2 ...`，或者写着挪了但游戏还在主屏上、黑屏、闪、被最小化，告诉 Claude，Claude 就让全屏不挪，开局窗口里说明“屏幕只管窗口和无边框窗口”。如果真到了副屏，看清不清楚、比例对不对（全屏用 Variables.txt 的分辨率，见上面第 4 步）。

**每局还要看**：副驾照常工作（开局的语音、鼠标侧键）；游戏里拖动星际2的窗口（窗口模式）或者 Win+Shift+←/→ 换屏，副驾不会再把它挪回来（它只看到游戏开始后 3 秒，之后就不管了）。

**告诉 Claude**：每局的组合、输出里 `[copilot] screen:` 那一行（原样贴过来）、星际2最后在哪块屏、是不是满屏、鼠标点得准不准；挪的那一下难不难看（闪几下、先小后大）也说一句。

## 【需人工】自动编队不再关掉建造菜单（2026-12-06）

你说的“选了 SCV 还在看造哪个，菜单就没了”：副驾把新兵放进 2 队时要临时改选中、再还给你，还回来时星际2把命令卡重置了。现在：你选着农民（SCV）时它不编；其余时候等你操作的空当（你的命令刚下完，或者 3 秒里没下命令、没改选中）。详情见 `docs/progress.md` 偏差 204。

正常打一局人族（`uv run copilot play`），多出点兵：
1. 选一个 SCV，按 B 或 V，停在菜单上看几秒，同时兵营在出兵：菜单应该一直在。放下建筑以后选别的（按 2，或点兵营）：新兵 3 秒左右进 2 队，或者你下一条命令之后马上进。
2. 部队按 A 先不点，停一两秒再点：光标应该还在。轨道的 E（矿骡）、C（扫描）也试一下。超过 3 秒什么都不做，光标还是可能没，没了告诉 Claude。
3. 新兵刚出来马上按 2：它们在不在里面？如果常常不在、嫌编得晚，告诉 Claude：`auto_group.quiet_s` 可以调小，0 是随时编（只留“选着农民不编”）。
4. 选着 SCV 一直不换（比如看着它造房子）时新兵不进 2 队，这是预期的；换了选中就会编。
5. 打完看摘要里 `auto group:` 那行，“updates that waited (...)” 是等过的次数和原因。哪次菜单或光标又没了，马上在聊天里打 `!bug 菜单没了`。

**2026-12-09 加的两条**（偏差 235、236，`docs/progress.md` “自动编队的另外两处打断”）：
- 选着不止一种兵时（比如陆战队加掠夺者）它也不编：把选中还回去会让你 Tab 切到的组跳回第一组，API 看不到你在哪一组，也没法切回去。只选一种兵、选建筑、选别的时照旧编。
- 造兵建筑编队（`auto_group_buildings`）也按这几条等：选着农民、选着不止一种兵、没有空当都不编。

6. **Tab**：框一群陆战队加掠夺者（或者按 1），按 Tab 切到掠夺者那组，停在那里，同时兵营在出兵：面板上应该一直是掠夺者那组，不会跳回陆战队。这期间新兵不进 2 队；你点兵营、或者只选一种兵以后，3 秒左右（或你下一条命令之后）进 2 队。
7. 打完看摘要里 `auto group:` 那行，“updates that waited (...)” 里有 `mixed selection N`：为这条等过几次。如果觉得打仗时新兵进 2 队太晚，告诉 Claude：`auto_group.wait_while_mixed: false` 就是以前的样子（Tab 的组会被打回第一组）。
8. **造兵建筑编队**（只能开局前开：开局窗口“教练和编队”里“造兵建筑编队”改成 on，或者 `uv run copilot play --assist auto_group_buildings=on`）：选一个 SCV 按 B，停在菜单上，这时另一个兵营正好造好：菜单应该一直在，兵营上的 “G4” 这时不出来；你放下建筑、选了别的以后几秒内出 “G4”，按 4 能选到它。Tab 那条也照第 6 步试一次。
9. 第 8 步那局里，副驾别的命令（农民采矿、造房子、微操）照样会随时存、还你的选中，这些不能等。所以菜单和 Tab 的组还是可能被打断，只是不再是建筑编队打断的。如果常常这样，这个功能就继续默认关（上面“造兵建筑自动进 4 队”那节第 2 条）。

## 【需人工】一键探路：选中单位按 Ctrl+E（2026-12-07；2026-12-08 改成 Ctrl+E）

你说的“我又不想盯着那一个兵，又不想直接 A 过去，也不想右键过去……设置某一个键，就能让这个兵去探路”：选中一个或几个单位按 **Ctrl+E**，副驾带它们去探路，你接着打。路线：对面二矿 → 绕对面主基地一圈（先矿区，再三面；背对矿的那面多半是科技建筑）→ 对面最可能的下两片矿；不知道对面在哪时先看最近的出生点。只发移动，从不发攻击。挨打先直着跑开，再跳过打它的那一片接着走；血量（加护盾）低于一半直接回家。边走边报（语音和聊天），比如“探路：一个基地，一个气矿，一个兵营”，之后只报新看到的；最后一句“探路完：……”也写进赛后摘要。你给它下任何命令就收回；选着它再按一次 Ctrl+E 也收回（它停下）。Claude 跑的是 `uv run copilot scenario scout_run`（无人值守；“按键”是程序直接交给副驾的按键监听：Ctrl 按下、E 按下松开、Ctrl 松开，不是真按键），真按 Ctrl+E 要你来。

**2026-12-07 改成 Ctrl+F9**（偏差 214）：你试过单按 F9，星际2自己会打开成就面板，所以默认键改成 Ctrl+F9（“加组合键 Ctrl+F9”）。

**2026-12-08 改成 Ctrl+E**（偏差 217）：你说“CTRL+F9一样没有用，还像F9一样会触发任务窗口”，问能不能用 Ctrl+E 这样的组合键，所以默认键改成 Ctrl+E，选项里也去掉了 Ctrl+F9。组合键的规则：正好按着 Ctrl（左右都行）再按 E 才算；按着 Ctrl+Shift 再按 E 不算；按住不放只算一次。单按 E 副驾不管，那是星际2自己的键。以前存的“探路键 F9”或“Ctrl+F9”（start-last.json）不再是选项，开局窗口会显示默认的 Ctrl+E。

**探路之后**和**探路键**在开局窗口 **辅助** 页最下面“一键探路”里选，会记住上次选的：
- 探路之后：回家（默认：农民回去采矿，别的兵回大部队，没有大部队就回坡口）、在对面二矿外放哨（停在对面二矿外面，朝我们这边 12 格，看到对面出兵就报“对面出兵了：两个陆战队”这类）、一直绕圈（一圈一圈探，直到被打死或你收回）。
- 探路键：Ctrl+E（默认）、F13–F16（键盘上有的话）、不用探路键。

**一局人族**（`uv run copilot play`，VeryEasy 或 Easy，Simple64 或天梯图都行），“探路之后”先留“回家”：

开局前先看开局窗口 **辅助** 页最下面的“探路键”：应该是 Ctrl+E（上次没改过的话；以前存的是 F9 或 Ctrl+F9 也一样）。不开游戏也能先试键：在仓库目录跑 `uv run copilot keytest`（30 秒），按 Ctrl+E 应该显示 `ctrl_l: ctrl, a modifier ...` 和 `ctrl+e: bound to scout`；按住不放也只有这两行；单按 E 显示 `e: not bound`。

1. 开局一两分钟，选一个正在采矿的 SCV，按 Ctrl+E。听“去探路：一个工程车”，聊天里也有这一句。然后不管它，接着造房子、出兵。
2. 看小地图：它先去对面二矿，再上对面主基地绕一圈，再去旁边的矿区。对面的农民或兵打它时，它应该马上跑开，不站着挨打，也不还手。
3. 听报告：每看到新东西说一句（基地、气矿、兵营/工厂/星港这类、兵力），同样的东西不重复说。路线走完说“探路完：……”，然后它自己回主矿采矿（看它是不是真的在采，不是站在矿边发呆）。
4. 收回：再派一个 SCV（Ctrl+E），走到半路右键点一下矿或者给它任何命令：它就听你的，副驾不再管它、不再说它。再派一次，这次选着它再按一次 Ctrl+E：听“探路取消：一个工程车”，它停下。
5. 什么也不选按 Ctrl+E：听“先选中要去探路的单位”。只选着一个建筑按 Ctrl+E：同样，不派建筑。
6. 选几个单位（比如三个陆战队）按 Ctrl+E：听“去探路：三个陆战队”这类，它们分开走路线的几段（最多 4 个，挑最快的）。
7. 有死神的话派一个：死神直接跳崖走，比 SCV 快。
8. **Ctrl+E 在星际2里本身有没有作用**（要你确认，最要紧的一步）：E 在星际2里是好几个单位的技能键，副驾只管它听到的 Ctrl+E，管不了游戏把 Ctrl+E 当成什么。Claude 不能在游戏里真按键，所以只能你来看。下面每一项都是选着这个单位按一下 Ctrl+E，看游戏自己有没有反应（出了一个瞄准的光标、单位变形、开始造东西、打开什么面板、镜头跳）：
   - **一个 SCV**：只有副驾派它去探路，游戏自己没反应。再试一次：先按 B（建造菜单）再按 Ctrl+E，看会不会开始放一个工程站（B 再按 E 是工程站）。
   - **一个轨道控制基地**（E 是矿骡 MULE）：按 Ctrl+E 会不会出矿骡的瞄准光标。副驾不会派建筑去探路，只说“先选中要去探路的单位”。
   - **一个恶火**（有军械库时它能变成恶火战车，默认键位里变形是 E）：会不会变形。应该只是副驾派它去探路。
   - **一个死神**：游戏自己没反应，只是副驾派它去探路。
   - 哪一项游戏把 Ctrl+E 当成了 E（出了矿骡光标、恶火变形、开始造工程站这类），**告诉 Claude**，说是哪个单位、出了什么，Claude 换默认键。在那之前可以在“探路键”里选 F13–F16 或“不用探路键”。
   - **单按 E**：选着一个 SCV 单按 E（不按 Ctrl）：副驾不说话，SCV 不去探路（E 是星际2自己的）。
   - **按住不放**：选一个 SCV，按住 Ctrl+E 两三秒再松开：只派一次（只听到一句“去探路”），不会派了又马上收回。
   - **别的组合不算**：按住 Ctrl+Shift 再按 E、或者 Alt+E：副驾不派兵（星际2自己有没有反应都没关系）。
   - **F9 和 Ctrl+F9**：副驾都不管了，只是星际2自己的成就面板（Esc 关掉）。
9. 聊天里打 `!scout`：和按 Ctrl+E 一样（选中的单位去探路）。
10. 打完看赛后摘要：有一行 `scout_run: 探路完：……`。“human override”那里探路不会被标成“over 30%”（收回就是它的用法）。

**换“探路之后”各开一局**（每局派一次就够，看完 F10 退出）：

11. “在对面二矿外放哨”：派一个 SCV 或死神。路线走完它停在对面二矿外面，不回家。对面出兵从它旁边过时听“对面出兵了：……”。它在那里挨打就回家。
12. “一直绕圈”：路线走完再走一遍（被打过的地方跳过），直到被打死或你收回。
13. “不用探路键”：按 Ctrl+E 什么也不发生（副驾不说话）；`!scout` 还能用。
14. 关掉开局窗口再打开：两项还是上次选的。换到 English：变成 `Watch their natural`、`No scout key` 这样，选的不变。

**哪里不对告诉 Claude**：第几步、派的是什么单位、它去了哪、说了什么。路线不对（没进对面主基地、在某处来回打转、跑到不相干的地方）时在聊天里打 `!bug 探路`，事后能按时间找到。

## 【需人工】启动窗口不再抖（2026-12-08）

你说的“当我选了特定的一个组合时，这个窗口不停在抖动”，“抖到后面……没有响应了”：会折行的几句字（开始那一行的状态、下面的大字、几段说明）要的宽度跟着窗口的宽度走，窗口没被拖过时就一直在两三个宽度之间来回改。现在这些字不再让窗口变宽，只按给它们的宽度折行。Claude 在这台机器上照你的步骤复现了（中文、你的种族图、Simple96、虫族选 pool12 再点人族），改了以后窗口一秒内就停。详情见 `docs/progress.md` 的“启动窗口抖动……（2026-12-08）”。

用桌面快捷方式打开开局窗口（中文）：

1. 照那次做：虫族打虫族，开局选 pool12，再点人族。开始那一行说“开局 pool12 不是 terran 打 zerg 用的……”，窗口应该不动、不闪。别的组合也随便点几下（种族、电脑、难度、地图、画面、屏幕、English / 中文）。
2. 打一局（VeryEasy，进去就 F10 退出），回来以后下面的大字是这局的结果，再做一遍第 1 步。
3. 用鼠标把窗口拖窄（比里面的东西窄，右边会被截掉，这是预期的）、拖宽、再拖回来：松手以后窗口应该停住，不自己变大小，也不自己跑到别的屏上。
4. 游戏页内容放得下时右边会多一条滚动条宽的空白，这是故意留的（滚动条出来、消失时页面宽度不变）。

**告诉 Claude**：还抖不抖；抖的话是哪个组合、窗口是不是被拖过、截个图。

## 【需人工】女王加进自动参战、家门口照样守、铺军毯让路（2026-12-08）

你说的“我的虫族女王离得很近都不主动参加战斗”“女王应该也属于其中一种兵种啊”：现在敌人打到自己某个造好的主基地 16 格以内（`behaviors.auto_join.home_radius`），自动参战照样守，打不过也上，不说“敌人太多，别添油”；那个主基地 12 格以内（`home_types_radius`，大约是它的菌毯）闲着的女王也上，只打离主基地不远的敌人，不追出去，打完走回原来站的地方。称兵力时女王和能打到来敌的防御建筑（地刺、对空的孢子）算在我们这边。打仗时自动铺军毯不派女王去放肿瘤，走回家的女王改成 A 过去。详情见 `docs/progress.md` 偏差 220–223。Claude 跑的是 `uv run copilot scenario zerg_home`（无人值守，debug 刷出来的兵），真对局要你来。

打一局虫族（例如 `uv run copilot play --race zerg --vs zerg --difficulty Harder --ai-build Timing`，或者 `--ai-build Rush`，让电脑来打你），一直到它打进主矿或分矿：
1. 敌人进到基地附近时，看站在菌毯上、没在干活的女王：应该自己 A 上去（带 `AI-join` 标签）。你自己指挥的女王（5 秒内下过命令的）副驾不动。
2. 敌人退出去、追出菌毯时：女王不应该跟着追出去，打完走回原来的位置（注卵的回到孵化场边上，然后照常注卵）。注卵有没有因为打仗耽误很久，告诉 Claude。
3. 打仗那段时间：铺军毯的女王不应该跑去放肿瘤；正往家走的女王边走边打。
4. 兵比对面少、在自己家门口打：附近闲着的兵照样上，不应该听到“敌人太多，先别上，兵齐了再打”。在外面（离自己主基地远）打不过时，这句话照旧。
5. 打完看赛后摘要：`auto_join:` 那行最后是 “at home N sent into losing fights, queens sent N times (N walked back)”；`auto_creep:` 那行最后是 “a fight at home held N queens' tumors, N walks home as an attack-move”。

**哪里不对告诉 Claude**：女王追出去太远、该上的没上、不该上的（比如在注卵、你刚指挥过的）被拉走、打完注卵断了很久。当时在聊天里打 `!bug 女王`，事后能按时间找到。

## 【需人工】空中单位放风筝、残血撤退、自动参战（2026-12-10）

你问的“我们的大和炮这样的兵种是放风筝的吗？有些空中的单位，因为它们可以边跑边打”：原来三项都只管地面兵。现在空中单位也管（`behaviors.kite.air`、`behaviors.low_hp_retreat.air`、`behaviors.auto_join.air`，默认开）。量下来能边飞边打的只有大和战舰和凤凰（`uv run copilot scenario air_moving`）：它们放风筝时一直往后退，开火不停；维京、女妖这些要停下来打，和地面兵一样一打一退。往后退和残血撤退都走直线，不飞进敌方对空（单位、导弹塔、孢子、光子炮）的射程，也不飞出地图。详情见 `docs/progress.md` 偏差 240–243。Claude 跑的是 `uv run copilot scenario air_micro`（无人值守，debug 刷出来的兵），真对局要你来。

打一局人族对出空军的神族（`uv run copilot play --race terran --vs protoss --difficulty Harder --ai-build Air`），出几个维京、两三艘大和战舰；再打一局神族对出空军的虫族（`--race protoss --vs zerg --ai-build Air`），出凤凰：
1. 维京对射程比它短、又不比它快的空军（大和战舰、虚空辉光舰；飞龙、腐化者、凤凰比维京快，不放）：维京应该打一下退一下（带 `AI-kite` 标签），对方追不上就一直这样；对方退了会追一段。对面有导弹塔、光子炮或孢子时，维京退的方向不应该是往它们底下。
2. 凤凰对飞龙：凤凰应该边打边退，不停下来。
3. 大和战舰残血（35% 以下）、被对空打着时：应该往部队后面飞（没有部队就往家飞，带 `AI-retreat` 标签），路上一直在开火。它不应该从敌人的导弹塔、孢子上面飞过去。
4. 一群空军闲着、附近在打仗：能打到对面的（维京对空军、女妖对地面）应该自己 A 上去（`AI-join`）；医疗运输机、观察者这类不动。对面有比它射程远的对空（比如导弹塔对女妖）、仗又打不过时，不应该去。
5. 你自己指挥的空军（刚下过命令的）副驾不动，和地面兵一样。
6. 打完看赛后摘要：`auto_join:` 那行最后是 “flyers sent N times (N kept off anti-air that out-ranges them)”。

**哪里不对告诉 Claude**：哪种空军、对什么敌人、它做了什么（该退没退、退进对空射程、飞到地图边上卡住、残血的大和没退或者退的时候不打了、不该去的去打了）。当时在聊天里打 `!bug 空军`，事后能按时间找到。

## 【需人工】修理按缺血派人、大和跃迁时不修（2026-12-13）

你问的“怎么大和炮被修理的速度很慢啊？”：现在一个受伤的机械（或基地）派几个 SCV 看缺多少血，想的是 15 秒左右修完，一个目标最多 4 个（`macro.auto_repair.repair_target_s`、`repairers_max`）；钱少（付不起剩下的修理）时还是一个。大和在战术跳跃的时候不派人，落地以后马上修。详情见 `docs/progress.md` 偏差 250–252。Claude 跑的是 `uv run copilot scenario terran_repair`（无人值守，debug 造的大和），真对局要你来。

打一局人族出大和（例如 `uv run copilot play --race terran --build fastbc --vs zerg --difficulty Harder`）：
1. 大和在外面打残了，跳回家：跳的那几秒不应该有 SCV 往落点跑；落地以后应该很快有 SCV 过来修（带 `AI-repair` 标签），三成血以下的来 4 个，大约 15 秒修满（加上走过去的几秒）。
2. 修完 SCV 回去采矿，不应该站着不动。
3. 两艘一起残血回家：一共最多 4 个 SCV，先修血少的那艘。修的时候补给站、补农民照常（不应该因为修理卡人口）。
4. 打完看赛后摘要的 ledger 那行：“refused by the game” 里不应该有 auto_repair 的 NotSupported。

**哪里不对告诉 Claude**：派的人太多（矿上空了）、太少、跳的时候还有人跑过去、落地很久没人修、修的时候卡了人口。当时在聊天里打 `!bug 修理`，事后能按时间找到。

## 【需人工】大和炮不打便宜的残血目标、赢了多停 5 秒（2026-12-13）

你那局 `runs/20261210-134803` 之后改的（“照建议改”）。详情见 `docs/progress.md` 的“大和炮目标门槛、命中统计、赢后多停几秒”一节（偏差 253–255）。Claude 跑了场景 `terran_yamato`（加了一段：破坏者和腐化者，只打腐化者，打死算打中）和一局窗口模式、debug 杀光对面的胜利局（截图里有胜利画面），真对局要你来。

```powershell
C:\Users\<you>\.local\bin\uv.exe run copilot play --race terran --vs zerg --build fastbc
```

1. **大和炮的目标**：对面出破坏者、眼虫、跳虫、蟑螂时，大和不应该对它们放炮；腐化者（满血 200）、雷兽、巢虫领主、感染虫照打。哪次打了不值的、或者该打没打，打 `!bug 大和`。
2. **赛后摘要**：`auto_yamato:` 那行是 “N cast (...), M hits seen (K killed)”。打死的也算，M 不应该是 0（除非一炮都没打中）。
3. **赢了、输了**：游戏结束后星际2多停 60 秒（`game.end_linger_s`；12-17 以前是 5 秒，见偏差 364），能看到“胜利”或“失败”的画面和三个按钮。录像在结果出来时马上存好、摘要马上打出来，所以这 60 秒里点“得分画面”“返回游戏”都可以，录像不会丢（API 开的局没有得分画面，点了以后副驾两秒内关星际2，见偏差 370、371）；时间到了副驾关游戏，想早点结束就自己关掉星际2。60 秒太短或太长告诉 Claude（配置里改，最多 600，0 是不等）。只有你玩的局（`play`、sandbox、抢回练习）等，测试不等。

**哪里不对告诉 Claude**：哪个目标打了不该打、摘要的数对不上回放、结束时没看到画面或者停太久。

## 【需人工】2v2 队友：你的框选、F2、编队会不会带上队友的兵（S10c，2026-12-13）

队友（2 号，神族）要把单位的控制权交给 1 号才能让副驾指挥它（`docs/2v2-proposal.md` 第 2.2 节），而你和副驾是同一个 1 号，所以你的界面也碰得到它的兵。你定了“不需要支持互相用兵”，这次只看你平时的操作会不会不小心带上它们。约 5 分钟，窗口模式，对两个 Very Easy 电脑。

```powershell
.venv\Scripts\python.exe docs\2v2-spikes\s10c_selection.py
```

你的基地前面有 6 个你的机枪兵和 6 个队友的狂热者，镜头一开始就在那里。左上角显示现在是第几步；每做完一步，在聊天里打 `!n` 回车：

1. 拖一个框，把 12 个兵（机枪兵和狂热者）都框进去。
2. 按 F2（选全部部队）。
3. 单击一个狂热者。
4. 再框一次这 12 个，然后在附近的地上右键。
5. 保持选中，按 Ctrl+3，点一下空地，再按 3。

做完打 `!done`（或者等 6 分钟游戏时间）。左上角第二行会实时显示“selected: ours N, ally M”。

告诉我：每一步左上角 ally 的数是不是 0；第 4 步狂热者有没有跟着走；有没有什么奇怪的地方。结果也会写进 `runs/spikes/s10c-selection-<时间>/result.json`，跑完把那个文件夹的名字告诉我就行。

**结果（2026-12-13 第一次）**：框选能带上队友的狂热者，也能命令它们。你定了“better avoid co-control for now”。那次 `!done` 以后脚本报错，日志没写出来，已修。

**可选：亲手看一下“选不上”的办法（`--deselect`）**。地图会把队友的单位一被你选中就从选择里拿掉（S10h 的 `desel_event`，用 API 的点击已经验证过）。步骤和上面一样，这次每一步左上角 ally 都应该是 0，第 4 步狂热者不该动：

```powershell
.venv\Scripts\python.exe docs\2v2-spikes\s10c_selection.py --deselect
```

## 【需人工】2v2 队友 T1：和队友一起打一局（2026-12-13）

T1 做完了：副驾替你打 2 号盟友（神族），自己运营、出兵、守家（也守你的家）、兵够了去打；还不配合你、不说话。详情见 `docs/progress.md` 的“2v2 队友 T1”一节（偏差 256–263），提案第 11 节。代码当时在分支 `claude/2v2-teammate`，现在已经合进 master，在仓库目录里跑：

```powershell
uv run copilot play --teammate --vs zerg --difficulty Easy
```

（地图默认 `Flat64_2v2_teammate`；`--map Yellowjacket_2v2` 等天梯图也可以，会自动用它的队友版。）

1. **屏幕左边**有一行 `MATE: gather | probes 22 | supply 36/47 | bank 150/400` 这样的：部队在干什么（gather / defend / attack / retreat）、探机数、人口、它估的矿和气。
2. **选不上队友的兵**：框选、F2、单击它的狂热者，都不应该选上（一下就没了）。有没有闪一下、或者别扭的地方告诉我。
3. **它自己打**：4:00 左右应该有 22 个以上探机、三个传送门、一些狂热者和追猎者；5:00 前后开分矿。你家门口被打时它的兵应该过来。
4. 它的账不进赛后摘要：在 `runs\<时间>\events.jsonl` 里，`teammate_tick` 每 30 秒一条，`teammate_end` 是整局的。

**告诉 Claude**：GT1 的数（4:00 时 22–24 个探机、36–37 人口，比真人的神族少，因为单矿三门）你觉得行不行；队友有没有添乱（挡路、乱跑、该守的没守）；要不要现在就合进 master、开局窗口里要不要加“盟友：电脑 / 队友”。当时在聊天里打 `!bug 队友`，事后能按时间找到。

**2026-12-14 你打了两局以后改的**（`docs/progress.md` 的“Steven 打了两局以后”，偏差 307–311、269–272）。同样的命令再打一局，这次看：
1. **气**：每个气矿上应该是 3/3（气攒到 200 以后 1/3，掉到 100 以下再回 3/3），不再是 6/3。
2. **探机**：一个基地 22 个，分矿开工以后才往上加；3:30 前后开分矿。
3. **钱**：你钱不够时，游戏应该直接拒你的命令（“矿物不足”），不再用队友的钱（S10q）；只有队友下命令前那 0.2 秒里还可能用到。队友看得到自己准确的钱，不该再出现一个水晶塔连着被拒好几次。你的矿超过 400 时，它会用多出来的那部分（`teammate.borrow_above`，0 是从来不用）；不到 400 时地图让游戏直接拒它的命令（S10n）。赛后 `teammate_end` 里的 `borrowed_minerals` 是它用了多少。
4. **看不见的标记**：地图在队友主基地的位置放了两个“看不见的目标假人”（读它的钱用的）。如果你在它的主基地看到什么奇怪的东西（一个小方块、光圈、能点到的东西），告诉我。
5. **你农民下面的光圈**：还在的话截图（Win+Shift+S，再贴给我），并告诉我 1v1、或者和电脑盟友打 2v2 时有没有。

队友图已经在这台机器上按新脚本重新生成了（9 张）。

**结果（2026-12-14 第三局，`runs/20261214-091150`，5:44 胜）**：队友的命令一个都没被拒；3:58 开分矿；分矿前 22 个探机，结束 34 个；气 3/3，200 以后 1/3；你钱到 455 时它用了 100 矿。你说 “Nothing odd”：主基地没看到奇怪的东西，光圈没再提。详情在 `docs/progress.md` 的“Steven 打了两局以后”末尾。

## 【需人工】给电脑补兵（2026-12-14）

你说的“A 过去打赢了，电脑很快就投降了，不过瘾”。打赢一波以后教练问要不要给电脑补兵，你敲 `!reinforce`（只有英文的，你说中文在游戏里敲着别扭），电脑在它最远的基地后面多出一波兵（默认你兵力的 70%，减去它还剩的；只补兵，不补农民和建筑），你再打一仗。补多少在开局窗口选（50% / 70% / 100% / 120% / 150%）。一局最多 3 次，隔 90 秒。用法见 `docs/usage.zh.md` 的“给电脑补兵”，详情和证据见 `docs/progress.md` 偏差 264–268、`docs/spike-results.md` 的 S11。Claude 跑的是场景 `uv run copilot scenario reinforce`（无人值守：debug 摆一场小仗，问、补、拒绝、改模式都对，PASS），真对局要你来。

打一局你平时打赢的那种（例如虫族 Harder）。从开局窗口开也行：**辅助** 页、教练那一组里有“补兵”（off / remind / auto）和下面的“补兵多少”。

```powershell
C:\Users\<you>\.local\bin\uv.exe run copilot play --race terran --vs zerg --difficulty Harder
```

1. **问**：你的大部队 A 过去打赢一波（对面的兵基本死光、你亏得不多）以后，几秒内语音应该说“打赢了！要给电脑补兵再打一波吗？敲 !reinforce”。问得太早（还没打完）、太晚（它已经退了）、该问没问（打赢了一大波却没说），都打 `!bug 补兵` 记下来。
2. **补**：在聊天里打 `!reinforce` 回车。语音说“给电脑补了……的兵，你兵力的百分之70，在它的主矿”；队伍聊天里列出补了哪些兵；屏幕左边几秒 `AI-reinforce: ... at main`。
3. **看那波兵**：它们应该在电脑基地后面出现，不在你的兵旁边；先守家，你打过去会还手。告诉我：这一波打起来是不是“还能打得过，但能再玩会儿”。太弱就试 `!reinforce 100`（或 120），太强就 `!reinforce 50`；下一局也可以在开局窗口直接选。觉得哪个数合适当默认告诉我。
4. **电脑还投不投降**：补完以后电脑应该不会马上退出；再打赢一次，它又快不行时会再问（隔 90 秒以上）。2026-12-15 起补兵没有次数、间隔和多少的限制（偏差 314），第 4 次、连着敲都会补。
5. **模式**：`!reinforce auto` 以后打赢就自己补，不问；`!reinforce off` 以后不问（`!reinforce` 照样能用）。开局窗口的 **辅助** 页、教练那一组也有这一项。
6. **赛后**：摘要里有一行 `reinforce: N sent to the Computer ...`（几点补的、补了什么、值多少）；`uv run copilot runs` 里这局的结果是 `Victory+R`。

**哪里不对告诉 Claude**：问的时机不对、兵刷在你脸上或者刷进了石头里、补的兵太多打不过或者太少没意思、补完电脑还是很快退了、补的兵站着不动（被你打也不还手）。

## 【需人工】残血撤退边退边打（2026-12-14）

你说的“让残血撤退的机枪兵边退边打”。残血（35% 以下）、被拉回来的地面兵，退的路上武器好了、敌人已经在它射程里，就打一枪再接着退；不为了打往前走。血再少也照样边退边打（2026-12-14 起；以前低于 15% 只跑不打）。空中单位不变。关掉：配置里 `behaviors.low_hp_retreat.fire_back: false`。详情和数字见 `docs/progress.md` 的“残血撤退边退边打”一节（偏差 290–291）。Claude 跑的是 `uv run copilot scenario fire_back`（无人值守，debug 摆的小仗），真对局要你来。

打一局人族对虫族，出机枪兵（例如 `uv run copilot play --race terran --vs zerg --difficulty Harder`），和蟑螂、跳虫打几仗：
1. 残血的机枪兵往回退时（带 `AI-retreat` 标签）应该时不时停下开一枪，打的是射程里血最少的；不应该往敌人那边走。
2. 血很少的（快死的）也照样边退边打，不站住。
3. 退完它停在后面，副驾不会马上又把它派回去（`AI-join` 不带它）。

**哪里不对告诉 Claude**：残血兵退的时候往前走去打、退得太慢被追死（比以前更容易死）、退完又被派回去。当时在聊天里打 `!bug 撤退`，事后能按时间找到。

## 【需人工】空中单位躲技能（2026-12-14）

你问的“我们的大和怎么不会躲火蟑螂的攻击呢？”：以前躲技能只管地面兵。现在空中单位（大和战舰、维京、医疗运输机、解放者……）也躲打得到空中的：腐蚀胆汁、灵能风暴、核弹，不躲潜伏者地刺（只打地面）。飞直线出去，不往本来不在的敌方对空射程里飞（除非每条路都会飞进去）。大和在战术跳跃、放大和炮的时候不动它：放炮时下的命令只会排在炮后面，跳跃本身就是你在躲。关掉空中这部分：配置里 `behaviors.effect_dodge.air: false`。详情见 `docs/progress.md` 偏差 296。Claude 跑的是 `uv run copilot scenario air_dodge`（无人值守，debug 摆的：胆汁开着 0 发打中、关着 2 发都中；风暴开着掉 69、关着 219），真对局要你来。

打一局人族对虫族，出大和（例如你的 fastbc），对面出破坏者：

```powershell
C:\Users\<you>\.local\bin\uv.exe run copilot play --race terran --vs zerg --difficulty Harder
```

1. 破坏者朝大和放胆汁（出现落点标记）时，大和头上出现 `AI-dodge`，往旁边飞开，胆汁落空；飞开以后接着做原来的事（你 A 的继续 A）。
2. 你让大和战术跳跃的时候（跳走之前那一秒多），脚下有胆汁也不动它，照样跳走；放大和炮的时候也不动它（这时挨一发胆汁是正常的）。
3. 维京、医疗运输机在胆汁或风暴里也会飞开；在潜伏者地刺上面不躲。
4. 只有一两艘大和、几发胆汁同时来时，每艘都躲，同时飞开（2026-12-15 你说“两个都修”以后，躲技能不再受“一次只接管军队的 40%”限制，偏差 298）。一群陆战队挨风暴时也是全部一起走。看到有一艘站着挨打、等另一艘躲完才动，告诉我。

**哪里不对告诉 Claude**：大和该躲没躲、飞进对空（导弹塔、孢子、刺蛇堆）里、跳跃或大和炮被打断、躲完不回去做原来的事。当时在聊天里打 `!bug 躲技能`，事后能按时间找到。

## 【需人工】补给站不再修在挨打的地方（2026-12-14）

你说的“我们的建筑能被敌人轻易打到，农民却一直在同一个位置修房子”。现在副驾自己放的建筑（补给站、水晶塔、替你造的 build 步骤、新基地）：最近 60 秒丢过建筑（被打掉，或者快被打掉被取消）的地方 6 格以内不放；看得见的、能打地面的敌人够得着的地方不放（破坏者按胆汁的距离 9 算）。附近没有安全的位置，补给站往主矿里更远的地方放；都不安全就拿着钱等，每 2 秒再找。关掉：配置里 `macro.placement.safe: false`。详情和数字见 `docs/progress.md` 的“建筑不再修在挨打的地方”一节（偏差 295）。Claude 跑的是 `uv run copilot scenario safe_placement`（无人值守，debug 摆一只原地不动的蟑螂），真对局要你来。

打一局人族对虫族（例如 `uv run copilot play --race terran --vs zerg --difficulty Harder`），中期让对面的蟑螂、破坏者打到你主矿边上：
1. 一个在造的补给站被打、被取消以后（带 `AI-cancel`），下一个补给站不应该再放在同一块（6 格以内），也不应该放在还站着的敌人旁边。
2. 敌人一直守在主矿边上时，补给站放到主矿里离它远的地方；整个主矿都不安全时，副驾拿着 100 矿等（屏幕上 `Save 100: Supply Depot`），敌人走了再造。这时候卡人口教练不会说话（auto 模式本来就不说），留意一下你能不能接受。
3. 平时（没有敌人）补给站的位置和以前一样。
4. （2026-12-15 加的，偏差 299）造补给站的 SCV 被打死（或者被你拉走），补给站停在半截：3 秒后，那里安全的话，副驾派一个采矿的 SCV 过去接着造（`AI-supply` 只闪一下：SCV 一开始造，副驾就放手了），造完回去采矿；那里不安全（敌人还在旁边、附近刚丢过建筑、它自己刚挨过打）就不派，该补人口时副驾在安全的地方另放一个，敌人走了再回来把半截的造完。Claude 跑的是 `uv run copilot scenario abandoned_depot`（无人值守，debug 杀掉造补给站的 SCV）。
   （2026-12-15 加的，偏差 303，你说的“Only the copilot's”）打开自动补 build 步骤（`!step auto`）时，副驾替你放下的兵营、工厂、气矿、指挥中心也一样：SCV 死了，安全就派人接着造（`AI-step` 只闪一下），不安全就等着，不另放一个；派人接着造不会再说一遍“帮你造了”。**你自己放的建筑**造到一半 SCV 死了，副驾不管，要你自己派人。同一个场景里 debug 也杀掉副驾的兵营和合成玩家放的兵营的 SCV。

**哪里不对告诉 Claude**：还是在同一个位置一直修、补给站放得离家太远、敌人都走了还一直不造、卡人口太久；半截的补给站没人管、派去的 SCV 被敌人打死、你刚拉走的 SCV 被副驾又派回去。当时在聊天里打 `!bug 补给站`，事后能按时间找到。不想要接着造：配置里 `macro.auto_supply.finish_abandoned: false`（补给站）、`macro.auto_step.finish_abandoned: false`（替你造的 build 步骤）。你自己放的半截兵营被副驾派人接着造了，一定告诉我（不该发生）。

## 【需人工】关键建筑没了，教练提醒补（2026-12-15）

你说的“如果发现是一个关键建筑会影响我们出兵什么的，那我们需要 Copilot 提醒我们去把它 rebuild 出来呀”。auto_step 还是不补（你说的“Leave it as is”），改成教练说：某种关键建筑一个都没了（也没有在造的、没有农民正走过去造），说一次“兵营没了，补一个”，带快捷键；不是造兵建筑的，说它卡住了什么兵：“控制核心没了，追猎者出不来，补一个”。屏幕上 `Rebuild: Barracks [B B] (lost)`。还没补，45 秒后再说，最多再说两次；你放下新的（或者派农民去造）就不说了。关键建筑：造兵的（兵营、工厂、星港、传送门、机械台、星门），或者你这局造过的东西、build 还没做的步骤、build 的部队要用的（控制核心、血池、蟑螂巢、军械库、聚变核心……）。补给站、水晶塔、气矿、基地、地堡、炮台、挂件从来不说；同种的还剩一个也不说。关掉：配置里 `coach.building_lost.enabled: false`。详情见 `docs/progress.md` 的“关键建筑没了，教练提醒补”一节（偏差 304）。Claude 跑的是 `uv run copilot scenario building_lost`（三个种族：`--race protoss`、`--race zerg`；无人值守，debug 杀掉建筑），真对局要你来。

打一局（例如 `uv run copilot play --race protoss --vs zerg --difficulty Harder`），让对面打掉你一个关键建筑（或者自己留一个在外面让它被打）：
1. 只有一个控制核心（兵营、血池）被打掉时，一两秒内听到“控制核心没了，追猎者出不来，补一个”（后面念快捷键）；屏幕上 `Rebuild: ...`。
2. 不补的话 45 秒后再说一次，90 秒后再说最后一次；放下新的以后不再说。
3. 两个传送门丢了一个、补给站或水晶塔丢了、分矿被打掉：都不说。
4. 你的 build 下一步正好是那个建筑（或者下一步要用它，教练说“先造……”）时，这句不说，听 build 那句。

**哪里不对告诉 Claude**：该说没说、不关键的也说了、说的兵不对（例如说了一个你根本不出的兵）、补了还在说、说得太烦。当时在聊天里打 `!bug 补建筑`，事后能按时间找到。

## 【需人工】先打有杀伤力的（2026-12-15）

你看了航母那局说的：“我觉得有时候好像我们的航母优先攻击那些没有杀伤力的建筑。比如说他们的炮台，应该更优先攻击吧，哪怕它们不能对空；当然，对空的更优先。”，后来又说“这种打击顺序有可能不光是航母，可能稍微 common 一点”。新行为 `armed_first`（`!armed`，标签 `AI-armed`）：你 A 过去（或者没给过命令）的兵，不管地面还是空中，正在打没有杀伤力的东西（进化腔、萃取场、孵化场、水晶塔、王虫、幼虫、虫卵、观察者、医疗运输机……，还没造好的建筑也算），射程里又有它打得到、有武器的敌人（脊针、跳虫、蟑螂……），就换过去打：先打能打到它的（地面兵先打能打地面的，空军先打能防空的），血少的先打，目标还在射程里就不换；射程里没有有武器的了，接着走你的 A。已经在打有武器的（游戏自己挑的）就不管，也不会在有武器的之间来回换；农民不算有武器的（不会为了打农民换目标）。全空军时先打防空还是 `!aa` 管（它在前面）。放风筝开枪时也先打有武器的，不打幼虫、虫卵（`kite_too`）。关掉：`!armed off`，或者配置里 `behaviors.armed_first.enabled: false`。详情和数字见 `docs/progress.md` 的“先打有杀伤力的”一节（偏差 312）。Claude 跑的是 `uv run copilot scenario armed_first`（无人值守，debug 摆的：航母、追猎者打进化腔时旁边出一个脊针），真对局要你来。

打一局神族对虫族的航母（例如 `uv run copilot play --race protoss --vs zerg --difficulty Harder --build masscarrier`），也带点地面兵（追猎、不朽），打进对面的分矿或主矿：
1. 航母 A 进对面基地、先打上了进化腔、孵化场这类建筑时，旁边有脊针（或者跳虫、蟑螂），航母应该马上换去打脊针（圈上 `AI-armed`；场景里不到半秒，关着时游戏自己约 2 秒才换；射程外的不管，游戏也不换）；有孢子、女王、刺蛇在射程里时还是先打防空（`AI-aa`）。
2. 地面兵也一样：追猎在打进化腔、萃取场时，旁边的脊针在打它们，它们应该换去打脊针。
3. 你自己点了某个建筑（右键或 A 在建筑上）让它打的，副驾不管；你让它走开的也不管。
4. 已经在打跳虫、蟑螂的不会被换来换去。

**哪里不对告诉 Claude**：该换没换（还在打建筑，旁边的脊针在打你的兵）、你点的目标被换掉、在有武器的敌人之间来回换、为了打一个东西跑出去很远。当时在聊天里打 `!bug 目标`，事后能按时间找到。

## 【需人工】这张图有几个矿，教练按图来（2026-12-15）

你说的“最好根据地图来看。本来就只有两矿，你怎么让我开三基地、四基地啊？能把地图的情况考虑进去吗？”（`runs/20261215-204223`，masscarrier 打虫族，Simple64）。现在开局教练数这张图给你几个矿：主矿，加上没人占、离你的出生点比离对面出生点近的矿（直线距离）。Simple64 两个，Simple96 三个。build 里超出的开矿步骤（三矿、四矿、五矿基地，三矿升轨道，超出气矿数的气矿）悄悄跳过，不说“下一步”“落后了”“钱够了”“先跳过”，auto_step 也不造；“三矿光子炮”这种只说“光子炮”。开局说一次“这张图只有两个矿，后面的开矿步骤跳过，钱多了就多造兵和科技”，屏幕 `Map: 2 bases for us, more skipped`。两个矿都占了以后，钱多了不说“开分矿”，主矿快挖完了也不说。作战计划里守三矿、打对面三矿的改成分矿；masscarrier 5:10 那句“开三矿了……守三矿”不说了（和“先守分矿”一样）。关掉：配置里 `coach.map_bases.enabled: false`。详情见 `docs/progress.md` 的“这张图有几个矿，教练按图来”一节（偏差 313）。Claude 跑的是 `uv run copilot scenario map_bases`（Simple64 和 Simple96 各一局，三个种族：`--race terran`、`--race zerg`；无人值守），真对局要你来。

再打一局一样的（`uv run copilot play --race protoss --vs zerg --build masscarrier`，默认 Simple64）：
1. 开局听到一次“这张图只有两个矿……”，屏幕上 `Map: 2 bases for us, more skipped`。
2. 整局不再听到“开三矿”“开四矿”“开五矿”（下一步、落后了、钱够了、先跳过都没有），也没有“三矿光子炮”“四矿护盾充能器”，只有“光子炮”“护盾充能器”。
3. 两个基地都有了以后，钱多了听到的是“花钱”或者造什么，不是“开分矿”；主矿快挖完了也不说“该开分矿了”。
4. 5:10 左右不再说“开三矿了……守三矿”；八个航母进攻时说“主力打对面分矿”。
5. 换 Simple96（`--map Simple96`）：开局说“这张图只有三个矿……”，三矿照常说，四矿、五矿不说。

**哪里不对告诉 Claude**：还在说三矿四矿、两个矿没占满就不说开分矿、该说的步骤被跳过了、计划里的目标点不对。当时在聊天里打 `!bug 矿`，事后能按时间找到。

## 【需人工】星空加速先加速关键路径、提醒说加速哪个（2026-12-15）

你看了 masscarrier 那局（`runs/20261215-204223`：33 次加速，控制核心 15 次、星门 10 次、星灵枢纽 5 次、舰队航标 2 次）说的：“对开关分清楚是提醒还是自动帮忙加速，这种关键路径上的东西都可以用来加速”。现在 `!chrono`（开关改叫“星空加速”，`!status` 说“星空加速自动 / 提醒 / 关”）先加速 build 和作战计划等着的：作战计划下一阶段要的（masscarrier 的进攻：八个航母、空中攻击一级），build 里标了 `chrono: true` 的步骤（build 的来源在那一步放了星空加速：masscarrier 的使徒、虚空、前四个航母、空中攻击二级），再是 build 里别的还没造好的兵和研究（折跃门科技、闪烁、冲锋）；几个一起等时先加速最晚造好的；剩下的才按原来的固定顺序。`auto` 直接放，被加速的建筑上显示 `AI-chrono: Carrier`（为了什么）；`remind` 不放，只说“星空加速星门：航母”（屏幕上 `Chrono: Stargate (Carrier)`），最多 20 秒一次。只要原来的固定顺序：配置里 `races.protoss.auto_chrono.key_path: false`。详情和测的数字见 `docs/progress.md` 的“星空加速先加速关键路径”一节（偏差 340）。Claude 跑的是 simtest（无人值守，前后各一局同一个 seed），真对局要你来。

打一局 masscarrier（例如 `uv run copilot play --race protoss --vs zerg --difficulty Harder --build masscarrier`）：
1. 开局 `!chrono auto`（默认就是）：星门在造航母时，星空加速应该落在星门上，星门上出现 `AI-chrono: Carrier`，加速完就消失；控制核心在研究空中攻击一级、作战计划在等它时，也会加速它。
2. 有关键的在等时，不会先去加速不在路径上的（例如 build 不出的兵）。
3. 打 `!chrono remind`：不再自己放；有星灵枢纽有能量时，听到“星空加速星门：航母”或者“星空加速控制核心：空中攻击一级”，最多 20 秒一句；屏幕左上角是 `Chrono: Stargate (Carrier)`。
4. 打 `!status`：读出来是“星空加速提醒”（不是“自动星空加速提醒”）；启动窗口的开关叫“星空加速”。
5. `!chrono off`：什么都不说、不放。

**哪里不对告诉 Claude**：加速了不该先加速的（关键的在等）、标签不对或者不消失、提醒说的建筑或东西不对、说得太烦。当时在聊天里打 `!bug 星空加速`，事后能按时间找到。

## 【需人工】2v3、2v4：你主攻航母，人族队友架坦克主防（2026-12-15）

你说的“2 打多……我和人族，人族架坦克好防守，我用航母……一个主防一个主攻，比如说 2 打 4”。详情见 `docs/progress.md` 的“2v3、2v4”一节（偏差 330–333）。代码当时在分支 `claude/2v2-teammate`，现在已经合进 master，在仓库目录里跑：

```powershell
uv run copilot play --mode 2v3 --race protoss --vs random --difficulty Medium
```

（地图默认 `Slowdive_2v3`，2v4 是 `--mode 2v4`、`Slowdive_2v4`；build 默认 `teamcarrier`。开局窗口里模式多了 2v3、2v4，盟友那一行就是队友，只看种族。）

1. **出生点**：开局时你和队友应该在相邻的两个主基地，镜头在你的基地，农民在采你们自己的矿。电脑都在地图对面（偏差 349：地图只在对面有出生点，电脑种族怎么选都一样）。如果镜头开在空地上、基地看起来不对（建筑叠着、农民往别处走），或者电脑就在隔壁，告诉我运行目录（`runs\` 下最新的那个）。
2. **队友**：人族。屏幕左边 `MATE: gather | workers ... | supply ...`。看它：19 人口开分矿；重工厂加科技挂件出坦克；分矿门口一个地堡，陆战队进去；坦克在地堡后面排开架起来；补给站造好就降下去。有没有建筑挡路、坦克乱跑、该架没架。
3. **你进攻时**：你的航母出门打到敌人基地、并且占优时，队友的陆战队会跟过来（坦克留在家）；你回家它也回家。
4. **家被打时**：坦克架着打；别的基地被打，离得远的坦克会收起来过去。

**告诉 Claude**：出生点对不对；队友守得住守不住（几分钟、被什么打掉的）；你觉得它该不该更积极（`teammate.army.join_above`，默认 1.2），坦克该不该也跟着进攻；teamcarrier 是不是太贪。当时在聊天里打 `!bug 队友`，事后能按时间找到。

## 【需人工】2v3、2v4 出生点：电脑都在对面，种族随便选（2026-12-16，偏差 349）

（2026-12-17 偏差 359 起，出生点改成每局开局随机钉，见“组队局的出生点每局随机钉”一节；这一节说的只在对面留出生点、开局挪你和队友都不再用。）

你 2v4 那局（`runs/20261216-134841`，种子 12）说“出生点位不公平，我们跟敌人怎么都混在一起了”：那个种子有一个电脑在你们这边最远那头，离队友主基地 40.7 格。现在 `Slowdive_2v3`、`Slowdive_2v4` 只在地图对面有出生点（对面四个主基地，加上离它们最近的两个分矿；2v3 只加一个），电脑种族怎么选都出生在对面，不用种子表了。代价：常有一两个电脑出生在对面的分矿上（离你们约 166 格，主基地是 194 格起），它自己的主基地空着。详情见 `docs/progress.md` 的偏差 349。

打一局 2v4，电脑种族混着选（`uv run copilot play --mode 2v4 --race protoss --vs random,zerg,random,terran --difficulty Medium`，或者开局窗口选 2v4、把一两个电脑改成指定种族）：
1. 开局窗口的地图说明写着“出生点都在地图对面：电脑全在那边出生……”，没有别的提醒。
2. 开局后看小地图：你和队友在一边的两个相邻主基地，四个电脑都在对面；你们这边另外两个主基地是空的，可以开矿。对面出生在分矿上的电脑也照常发展。
3. 副驾的侦查和作战计划的目标是对面，不会指向你们旁边空着的主基地。

**告诉 Claude**：有没有电脑在你们这边；出生在分矿上的电脑打起来是不是比别的弱或者来得早。

## 【需人工】2v3、2v4：队友的农民不再跑到地图对面（2026-12-16，偏差 350）

你 2v4 那局（`runs/20261216-194747`）说“有时候还农民又去远程采矿去了”：是队友的 SCV，它主基地的矿采完以后，2 号的电脑 AI 把闲着的 SCV 派到了地图对面（SC2 原来给队友的出生点），最多 22 个。现在新的 `Slowdive_2v3`、`Slowdive_2v4`（21:25 重新生成的）不让那个 AI 管队友的农民，队友自己把闲农民派到最近的还有矿的基地，跑远的拉回来。旧图副驾不用，会告诉你重新生成的命令。详情见 `docs/progress.md` 的偏差 350。

正常打一局长一点的 2v3 或 2v4（15 分钟以上，等队友的主基地采完）。不用特别做什么，Claude 看日志。

**告诉 Claude**：有没有看到队友的农民往地图中间或对面走；队友主基地采完以后它的农民是不是去了它的分矿。

## 【需人工】2v3、2v4：队友跟你打，人口快满时自己推（2026-12-16，偏差 351）

你说“我的盟友只是防守…造了一堆坦克也不知道进攻”，选了“跟我打+满人口自己推”。现在：你的部队出门打、占优时，人族队友全军跟你去，坦克也去，只在门口留 4 辆；坦克收着走，敌人进了射程就地架起来。它人口到 190 时不等你也会自己推，部队打掉一大半（剩不到 60 人口）就回家再攒。它的基地或你的基地被打时，它还是先回来守。屏幕上它那一行写 `attack (join)` 或 `attack (push)`。详情见 `docs/progress.md` 的偏差 351。

正常打一局 2v3 或 2v4（`uv run copilot play --mode 2v4 --race protoss --difficulty Medium`，或者开局窗口），打长一点，最好打到它人口满。

**告诉 Claude**：你进攻的时候它的坦克有没有跟上、到了有没有架起来；门口是不是还留着几辆；它满人口以后有没有自己出去推、推完有没有回家；坦克走在路上会不会堵住你的部队或者走散。

## 【需人工】3v3：你 + 队友 + 电脑盟友，或你 + 两个电脑盟友（2026-12-17，偏差 357）

（2026-12-17 偏差 359 起，出生点改成每局开局随机钉，见“组队局的出生点每局随机钉”一节；这一节说的种子表、开局挪人都不再用。）

你选了“两个 3v3 先做”。地图是 Slowdive（`Slowdive_3v3_teammate`、`Slowdive_3v3`，已经生成在 `Maps\Teams`）。电脑挪不动，所以开局用查过的种子，让电脑盟友在你们这边、三个敌人在对面；带队友那张图把你和队友挪到电脑盟友旁边，另一张把你挪到两个电脑盟友那边。开局窗口里我方的 + 加到三个人就是 3v3（第一个盟友有电脑 | 我们的队友开关），也可以用命令行。代码在分支 `claude/2v2-teammate`，在它的工作目录里跑：

```powershell
.venv\Scripts\copilot.exe play --mode 3v3 --teammate --race protoss --vs random --difficulty Medium
```

```powershell
.venv\Scripts\copilot.exe play --mode 3v3 --race protoss --vs random --difficulty Medium
```

（第一条：你、人族队友、一个随机电脑盟友；第二条：你和两个随机电脑盟友。电脑都选随机或都指定种族才有查过的种子；混着选会打印一行提醒，出生点就是 SC2 随机给的。）详情见 `docs/progress.md` 的偏差 357。

**告诉 Claude**：开局你是不是跟盟友在同一边、敌人都在对面；电脑盟友打得正不正常（造兵、扩张、进攻）；队友会不会去指挥电脑盟友的兵（应该不会）；副驾指的敌人基地对不对。

## 【需人工】1v3 的六人、八人图（2026-12-17，偏差 358）

（2026-12-17 偏差 359 起，出生点改成每局开局随机钉，见“组队局的出生点每局随机钉”一节；这一节说的对面加出生点、开局挪你都不再用。）

你问一打三为什么只能选四人图。现在有三张：`Slowdive_1v3`、`Riptide_1v3`（八人图）、`Voracity_1v3`（六人图），已经生成在 `Maps\Teams`。出生点都放在对面（Voracity 的第四个在对面一个分矿上），地图开局把你挪到我们这边离电脑最远的出生点。开局窗口 1v3 的地图列表里，它们排在 FearandFaithLE、RustBucketLE 后面。也可以用命令行（分支 `claude/2v2-teammate` 的工作目录）：

```powershell
.venv\Scripts\copilot.exe play --mode 1v3 --race protoss --vs random --difficulty Medium --map Slowdive_1v3
```

**告诉 Claude**：开局你是不是在一边、三个电脑都在对面；这几张图分矿开阔，一个人守不守得住；还想要哪些六人、八人图（别的 13 张大多有出生点分组，要先做一个 spike）。

## 【需人工】组队局的出生点每局随机钉（2026-12-17，偏差 359）

你说“我在想，是不是我们每次启动游戏的时候，都可以把地图稍微修改一下，指定出生点。当然，这个指定也是在随机的情况下选择完再指定”，选了“每次开局现写”。现在所有组队阵容（1v2、1v3、2v2、2v3、2v4、3v3）每局开局前随机抽：地图的出生点分成两边，抽一边给你们，你和盟友在这边，敌人都在那边；再把写好出生点的队伍图存一份到这局的运行目录（回放旁边），用它开局。谁都不挪，电脑盟友也直接出生在你们这边，种族随便选。终端第一行写 `[copilot] start locations (seed N): 1: (x, y), ...`。六人、八人图（Concord、Tuonela、Augustine 等 16 张）现在都能打 1v2、1v3、2v2、2v3、3v3，八人图还能打 2v4。这个版本的队伍图都在 `Maps\Teams\Pinned`（已经生成好）；直接放在 `Maps\Teams` 的是主 checkout 用的旧图，没动，主 checkout 照常能打。详情见 `docs/progress.md` 的偏差 359。代码在分支 `claude/2v2-teammate`，在它的工作目录里跑：

```powershell
.venv\Scripts\copilot.exe play --mode 3v3 --race protoss --vs random,zerg,terran --ally zerg,protoss --difficulty Medium --map TuonelaLE_3v3
```

```powershell
.venv\Scripts\copilot.exe play --mode 1v3 --race protoss --vs random --difficulty Medium --map ConcordLE_1v3
```

1. 开局看小地图：你和盟友在一边，敌人都在对面；种族混着选也一样。
2. 副驾的侦查和作战计划指向对面，不指向你们这边空着的出生点。
3. 打完在运行目录（`runs\<时间>\`）里有一个 `.SC2Map`（几 MB），回放在它旁边。用 SC2 打开回放能看；这个 `.SC2Map` 删了以后回放就打不开了。
4. 开局窗口：1v2、1v3 的地图列表比以前长（六人、八人图都在里面，Flat 几张不在）；2v3、3v3 也能选别的六人、八人图。

**告诉 Claude**：出生点对不对；新开的六人、八人图一个人守不守得住、队友打得正不正常；运行目录里的地图副本占地方你介不介意（每局 2–4 MB，Claude 没有加清理规则，要不要加由你定）。

## 【需人工】R1：SC2 菜单里的“重新开始”之后副驾能不能接上（2026-12-16）

你在 `copilot play` 里用菜单“重新开始”时副驾报错、SC2 被关（`runs/20261216-104423`）。spike R1（`docs/spike-results.md` 的“R1”，`docs/restart-spikes/README.md`）测到：副驾自己发 API 重开能用（1v1 约 5 秒、2v3 约 8 秒，窗口不关）；断开后重连也能用。只差一件无人值守测不了的事：菜单“重新开始”之后，SC2 还接不接受新连接、重开的那局能不能接上。这是一个 spike 脚本，不是副驾本身（它什么指令都不发），一局 Simple64，大约 3 分钟。在有 `docs\restart-spikes\` 的工作目录里跑：

```powershell
.venv\Scripts\python.exe docs\restart-spikes\r1_restart.py menu --games 5
```

1. 等游戏开始、命令行打出 `[r1 menu] attached`（别的会话的测试占着游戏锁时先等，命令行会打 `waiting for the game lock`）。
2. 在聊天里打 `!restart`：这是 API 重开的原型。看画面：加载几秒、窗口不关，然后命令行又打出 `attached`。
3. 按 F10，选“重新开始”。命令行打出一行 `[r1 menu] {...}`：`probe` 里 `status_final` 是 `in_game`、接着又打出 `attached`，就说明能接上。没接上的话脚本会结束、关掉 SC2，后面几步不用做了。
4. 再“重新开始”一次。
5. F10 选“离开”：脚本在同一个 SC2 里再开一局（命令行 `new game made after the Leave`）。
6. 新的一局里再“重新开始”一次，脚本结束（关掉 SC2 也会结束）。

**告诉 Claude**：运行目录 `runs\spikes\r1-restart-menu-<时间>`（命令行最后一行）；`!restart` 和菜单“重新开始”在画面上看起来各是什么样（有没有加载画面、大概几秒）；哪一步和上面说的不一样。

## 【需人工】聊天只留 build 和作战计划、空闲生产不再来回换（2026-12-16）

你 2v3 那局（`runs/20261216-105245`）说聊天信息太多，看不清该收到的指令；“set unit value by tag life”那些是队友的调试字，2v2 那边改；其余的你说“也精简”。那局 17 分钟进了 123 行。现在：

- **聊天只发要你做的**：build 的步骤（“下一步”“落后了”“钱够了”“先跳过”“先造……”）和作战计划的进攻、防守。别的（造兵建筑空闲、侦查、升级、钱多了、棱光校准、“敌人太多先别上”……）照样念，不发。那一局按这个算是 54 行。`!status`、`!help` 照样发。要回到每句都发：配置里 `voice.chat: all`。
- **造兵建筑空闲不再来回换**：那局星门空闲时“造虚空辉光舰”10 次、“造航母”7 次、“造先知”1 次轮着说（钱够航母就说航母，不够就说更便宜的）；“补到五个星门”和“补到六个星门”轮着说，“补到五个星门”3 分半里说了 11 次。现在按 build 的部队比例只说最缺的那种（航母流就是航母），钱够了才说；舰队航标没好时不说虚空辉光舰（build 里那一个已经有了）；“补到 N 个”补到之前数字不变；同一句话最多一分钟一次。详情见 `docs/progress.md` 的偏差 344。

再打一局一样的（`uv run copilot play --mode 2v3 --race protoss`，默认 teamcarrier；或者开局窗口）：
1. 聊天框里只有“下一步”“落后了”“钱够了”“先跳过”和作战计划那几句；“星门空闲”“新发现”“棱光校准”只听得到，聊天里没有。
2. 星门空着时，有舰队航标以后只听到“星门空闲：造航母”，不会一会儿航母一会儿虚空辉光舰、先知；钱不够航母时不说。
3. “星门都在忙，钱也攒着：补到 N 个星门”数字不变，一分钟最多一次。
4. `!status`、`!help` 还在聊天里。

**哪里不对告诉 Claude**：还是太多、少了你想看的（例如侦查、空闲生产也想在聊天里看）、空闲生产该说没说（建筑一直空着也没提醒）。当时在聊天里打 `!bug 聊天`，事后能按时间找到。

## 【需人工】聊天里打 !restart 重开一局（2026-12-16）

你要的 `!restart` 做好了（偏差 347）：在你自己玩的局里打 `!restart`，副驾存好这一局的录像和摘要，在同一个星际2里从头再来，接上一个新的副驾和新的记录文件夹。无人值守测过（`copilot scenario restart`：Simple64 两次重开约 6 秒，1v3 约 12 到 14 秒），但没人在键盘前看过。大约 5 分钟。

```powershell
uv run copilot play
```

1. 开局几秒后在聊天里打 `!restart`：听到“重新开始”，加载几秒，窗口不关，新的一局从头开始；屏幕左上的副驾状态又出来了。
2. 新的一局里随便下几个命令、等副驾做点事（例如农民自动采矿），再打一次 `!restart`，第三局也一样。
3. 打一局 1v2 或 1v3（开局窗口选，或 `uv run copilot play --mode 1v3`），里面打一次 `!restart`。
4. （可选）按 F10 选菜单里的“重新开始”：现在不会再一屏 traceback，命令行只打一行 `SC2's menu Restart can't be followed; type !restart in the game chat next time`，语音也说，星际2关掉，开局窗口说没有结果、下次打 `!restart`。

**告诉 Claude**：每次重开从打字到能操作大约几秒；有没有哪次没接上（副驾不说话、左上没有状态、命令行报错）；`runs\` 里每局一个文件夹，结果是 `Restarted`、有 `replay.SC2Replay` 的那几个。2v3、2v4 的队友局要等 2v2 那边的改动合进来以后再试（见偏差 347）。

## 【需人工】开局窗口：新功能都在窗口里（2026-12-16）

你要开局窗口体现所有新功能（偏差 346）。窗口里新加了三样，别的新功能原来就在（审计表在 `docs/progress.md` 的偏差 346）。打开窗口（桌面快捷方式，或 `uv run copilot gui`），只看不用开局：

1. **辅助** 页、教练那一组、“补兵多少”下面：**发到聊天的话**，下拉里是“只发 build 和作战计划”（默认）、“每句都发”、“都不发”。选一个，下面“等于命令”最后多了 `--assist chat=all` 之类。
2. **对局** 页选 2v2：盟友那一行最后有 **电脑 | 我们的队友**。点“我们的队友”：盟友的种族只剩人族、神族、random，难度和打法变灰，命令里有 `--teammate`、没有盟友的难度；地图只列有队友版的图（`Maps\Teams\` 里有 `<图>_2v2_teammate`；一张都没有时这个按钮是灰的）。
3. 选 2v3：盟友那一行写着“我们的队友”，种族里没有虫族，难度和打法灰着；地图旁边写着每局随机定出生点：我方都在地图一边，敌人都在另一边（偏差 359 改过这句）。1v2 的地图旁边写着只列守得住的图。

截图在 `docs/media/gui-audit/`（before 是改之前的，after 是改之后的）。

**哪里不对告诉 Claude**：字说得不清楚、还有你想在窗口里选却找不到的（偏差 346 的表里“不放窗口”那几行是我判断没人在开局前改的：总开关、语音、子开关、队友主攻主防……，要哪个说一声）。

## 【需人工】选中的农民副驾不碰（2026-12-16）

你说“一个农民我还没选好要造什么，我的 B 或者 V 都已经被 cancel 了”（偏差 348）：现在你选中的 SCV、探机、工蜂，副驾一个命令也不发，建造菜单不会被它关掉。无人值守测过（`copilot scenario selected_worker`：探机放下水晶塔以后一直选着，10 秒没收到命令，另一个闲着的探机照样被送去采矿；你选别的以后它马上被送去采矿），但没人在键盘前试过。大约 3 分钟。

```powershell
uv run copilot play --race protoss
```

1. 选一个正在采矿的探机，按 B 放一个水晶塔，放下以后**别点别的**，探机一直选着。等 10 秒：它停在原地不动，按 B、V 打开的菜单不会自己关掉。
2. 慢慢在 B 和 V 两个菜单里挑（像你那局那样想一会儿），再放一个建筑。整个过程中菜单不应该被关掉。
3. 点一下别的（部队、主基地或地面）：几秒内那个探机被送回去采矿。
4. 同时看副驾照常：别的闲着的探机还是会被送去采矿，造水晶塔、派人采气用的是别的探机。

赛后摘要里多一行 `workers you had selected, left alone: idle_worker N times (...)`，说副驾为你留下了几次。

**哪里不对告诉 Claude**：菜单还是被关掉（当时在聊天里打 `!bug 菜单`，事后能按时间找到）；或者反过来，你选着农民的时候希望副驾帮你做的事它不做了（例如被毒爆或技能打到时不躲：选中的农民现在也不躲）。不想要这条规则：`lease.leave_selected_workers: false`。

## 【需人工】开局窗口的对局页重做：两张卡片、+ 和 ×（2026-12-16，偏差 352）

你定的新布局做好了（偏差 352）：没有模式按钮，窗口打开是 1v1；左边 **我方**（蓝）、**敌方（电脑）**（红）两张卡片，卡片标题右边的 **+ 添加** 加一个人，加出来的行最右边有 **×**；教练的开局单独一块；地图在右边；**开始游戏** 下面是折起来的 **命令 ▸**；种族图案开关挪到了 **辅助** 页。每一步都有单测，截图在 `docs/media/gui-redesign/`，但没人在你的屏幕上点过。只看窗口、不用开局，大约 5 分钟：

```powershell
uv run copilot gui
```

1. 窗口打开：上一局的选择还在（你上次是 2v4，就是 2v4 的六行；第一次打开是 1v1）。整个对局页不用滚就看得全，**开始游戏** 和下面的三个按钮都在屏幕里。
2. 一路 × 回到 1v1（先 × 掉对手，再 × 掉队友），再从 1v1 开始：敌方的 + 一下是 1v2，再一下是 1v3，再一下是灰的。鼠标放在灰的 + 上，小框写着“没有 1v4 的地图”。
3. 我方的 +：1v3 时按，变成 2v3，地图换成 Slowdive，地图下拉框下面一行蓝字写着“换成了 Slowdive：FearandFaithLE 没有 2v3”这样的话（前面那张图是什么就写什么）。敌方再 + 是 2v4，然后两个 + 都是灰的，放上去各写着为什么（“我方最多三人：4v4 还不支持”“没有 2v5 的地图”；2026-12-17 起 2v4 时我方的 + 是“没有 3v4 的地图”，偏差 357）。
4. × 掉中间的对手（例如对手 2）：下面的对手往上挪一行；再按 +，刚才那个对手的种族、难度、打法回来了。
5. 再一路 × 回到 1v1，按我方的 +：直接是 2v2（敌方也多一个），盟友那一行名字的位置是 **电脑 | 我们的队友**。点“我们的队友”：虫族灰掉，难度和打法的位置写着“副驾来打：只选种族”；点开命令（**命令 ▸**），`--map` 是 `<图>_2v2_teammate`，有 `--teammate`。
6. 打开地图下拉框：每张图后面写着能打的阵容，例如“FearandFaithLE — 1v1 1v2 1v3 2v2（可带队友）”；框里只写图名。选一张别的图，那行蓝字消失。
7. **辅助** 页右边最下面是 **种族图案**（画的 | 图片），点一下，回到对局页，每一行的种族按钮跟着换。
8. 点右上角的 English，再看一遍 2v4：字都是英文，还是不用滚。
9. （可选）按 **开始游戏** 打一局你常打的阵容，看命令和以前一样（命令行的参数一个没改）。

**哪里不对告诉 Claude**：哪一步的样子和上面说的不一样；字太挤、按钮太小、颜色看不清；你的屏幕上哪个阵容要滚或者窗口太宽。这台机器 1920×1080、缩放 125% 量过（2v4 中文 1192×933 像素、英文 1319×958，都放得下），你的屏幕不一样的话告诉我分辨率和缩放。

## 【需人工】副驾自己的图标（2026-12-17，偏差 354）

你选的 E（金色的星际争霸 II 图标，右下角绿底白色耳机圆章）做好了。窗口一打开就用上；桌面快捷方式要你自己再建一次（我不动你的桌面）。大约 1 分钟：

```powershell
uv run copilot gui --shortcut
```

1. 桌面上的 “SC2 Copilot” 换成金色加耳机的图标。还是旧的话，运行 `ie4uinit.exe -show`，或者注销再登录（Windows 会缓存快捷方式的图标）。
2. 双击打开：标题栏、任务栏、顶上横幅左边都是新图标；和星际争霸 II 本身的图标并排时分得开。
3. 任务栏上固定过旧快捷方式的话，取消固定，再把新的拖上去。

`images\icon.png` 放了自己的图时还是用你的图。哪里看着不对（圆章太大、16 像素看不清、颜色不好看）告诉 Claude。

## 【需人工】开局窗口：我方的 + 加两种队友（2026-12-17，偏差 353）

你要的两种队友做好了（偏差 353）：我方的 **+ 添加** 现在打开一个小菜单，**我们的队友**（副驾控制的，最多一个）和 **电脑队友**（SC2 的电脑）。每一项下面一行小字写着选它变成什么、要不要换图；选不了的是灰的，小字写着为什么。命令行的参数一个没改。单测都过了，截图在 `docs/media/gui-redesign/`（`*-ally-menu.png`、`zh-2v2-picked-*.png`），但没人在你的屏幕上点过，尤其是键盘。只看窗口、不用开局，大约 3 分钟：

```powershell
uv run copilot gui
```

1. 一路 × 回到 1v1，按我方的 +：+ 下面出来一个小菜单，两项都是亮的，都写着“变成 2v2（敌方也多一个）”；Simple64 这种没有 2v2 的图，下面还有一行“Simple64 没有 2v2（可带队友）：会换成 Flat64”。鼠标移上去那一项变亮。
2. 点 **我们的队友**：变成 2v2，盟友那一行的开关在 **我们的队友** 上，虫族灰掉，写着“副驾来打：只选种族”；打开 **命令 ▸**，有 `--teammate`，`--map` 是 `<图>_2v2_teammate`。× 掉盟友回到 1v1，再按 +，点 **电脑队友**：开关在 **电脑** 上，有难度和打法，命令里是 `--ally ...`。
3. 菜单开着时按 Esc，或者点窗口别的地方，或者再点一下 +：菜单关掉，什么都没加。
4. 键盘：按 Tab 直到我方的 + 有焦点，按空格（或回车、下键）打开菜单；上下键在两项之间移动（灰的那项跳过），回车选中。
5. 1v1 时敌方 + 两下到 1v3，再按我方的 +：**我们的队友** 亮着（变成 2v3，会换成 Slowdive），**电脑队友** 是灰的，写着“2v3 的地图只能带我们的队友：电脑队友会出生在敌人中间”。点灰的那项：什么都不发生，菜单还开着。
6. 2v2 盟友是电脑时，鼠标放在敌方的 + 上：小框写着“Flat64 没有 2v3：会换成 Slowdive（盟友会是我们的队友）”（前面那张图是什么就写什么）。按下去，2v3 的盟友是我们的队友；再 × 掉一个对手回到 2v2，盟友又是电脑。
7. 点右上角的 English，再看一遍第 1、5 步：菜单是 **Our teammate**、**Computer ally**，字都是英文。

**哪里不对告诉 Claude**：菜单出来的位置挡住了什么；字太小或者灰的那项看不清；键盘哪一步不灵（焦点、空格、上下键、Esc）；菜单点了以后窗口失去焦点或者别的程序跳到前面。

## 换了打法，教练不再提示开局（2026-12-17 偏差 365，2026-12-18 改成偏差 366）

你 3v3 那局（`runs/20261217-210744`）选了 carrierturtle，出的是机械台、暮光议会、闪烁，教练卡在星门到最后。按你 12-18 说的（“不要主动切换 build……只做最简短的提醒，或者告知用户可以通过什么命令来切换到某个 build”）现在是：build 的关键一步（后面好几步都要它，比如航母 build 的星门）落后一分钟，你又出了两样这个 build 里没有的科技（建筑或者闪烁、冲锋这种关键研究），教练说一次“换打法了，不再提示开局；要换打 !build 3gateblink”（库里和你最像的 build；没有合适的就只说前半句），屏幕上 `Build paused (...). !build 3gateblink`，之后这局不再提 build 的任何一步（侦查、人口、升级、作战计划、钱多了“花钱”这些照说）。build 不会自己换。想要提示就打 `!build 3gateblink`（或者 `!build carrierturtle` 回原来的），已经过了的兵和气矿那几步自动跳过。一局只暂停一次；开局后用 `!build` 选的，5 分钟内不暂停。不用专门测：下次正常玩，换了打法 Claude 看日志（`build_pause` 事件和赛后摘要里的 `build paused at ...`）。听着不对（停得太早、不该停的时候停了、建议的 build 不对）告诉 Claude；不想要：配置里 `coach.build_pause.enabled: false`。

## 控制台窗口里点一下，副驾不再卡住（2026-12-18，偏差 367）

12-18 你用 .cmd 开的 2v4 卡在星际2启动之前：窗口里点了一下，标题变成 “Select SC2 Copilot 2v4”，Windows 在选着字的时候挡住副驾的每一行输出，副驾就停在第一行。现在副驾的任何命令运行时，它所在的控制台窗口关掉“快速编辑模式”，命令结束后恢复。不用专门测，下次从控制台窗口开局时顺便看一眼：

1. 开局前后在副驾的控制台窗口里点一下、拖一下：标题不出现 “Select”，什么也选不中，输出照常往下走，游戏不停。
2. 要复制窗口里的字：窗口左上角的图标（或标题栏右键）→ 编辑 → 标记。注意这样选着字时副驾一样会停，复制完（回车）或按 Esc 就接着走。
3. 命令结束、回到命令提示符以后，鼠标又能直接选字了。

窗口刚打开、副驾还在启动的那一下（约四分之一秒，加上 uv 启动的时间）点出来的选择还是会卡住：按 Esc。开局窗口开的对局没有控制台窗口，和这个无关。不想要：配置里 `game.quick_edit_off: false`。哪里不对（还是卡住、命令结束后选不了字）告诉 Claude。

## 【需人工】点“得分画面”直接退出（2026-12-18，偏差 370、371）

12-18 你那局（`runs/20261218-200948`）胜利后点了“得分画面”，星际2 黑屏卡住，你手动关掉的。副驾开的局没有菜单画面，得分画面画不出来。现在结束后那 60 秒里副驾每半秒问星际2 几个问题（ping、query、observation、game_info），你一离开就关掉星际2。真用鼠标点了以后星际2 还回答 ping，但 observation 再也不回答（偏差 371；370 只问 ping，所以真点了还是黑屏）：一次检查 1.5 秒没回完就当你离开了（`game.end_check_within_s`）。Claude 试过不点的 60 秒（不误关）和 API 的“离开这局”（离开后 0.5 秒星际2 进程没了）；真的鼠标点击要你来，下次打完顺便看：

1. （Claude 12-18 22:15 用鼠标真点过：点后约 2.3 秒判定离开、2.9 秒星际2 进程没了，没回答的是 observation，`runs/endleave-check-20261218-221441`。你打完一局再看一次就行。）胜利或失败画面出来后，点“得分画面(S)”：两秒左右星际2 自己关掉，不再黑屏。控制台（或开局窗口的日志）最后是 `[copilot] you left the game: closing SC2`，前面有 `Victory: the replay is saved`，对局文件夹里有 `replay.SC2Replay`；`copilot.log` 里有一行 `end wait: unanswered ...`，写着哪个问题没回答。
2. （Claude 12-18 22:15 用鼠标真点过：回到地图画面，118 次检查都回答了，60 秒到了才关，`runs/endleave-check-20261218-221526`。）另一局点“返回游戏(R)”：星际2 不关，能接着看地图，60 秒到了才关（`60 s are up: SC2 closes`）。这一项要紧：“返回游戏”以后星际2 还回不回答 observation 没试过，要是被关掉了告诉 Claude。
3. 有机会点一下“倒回(W)”看看会怎样（API 局里没试过）：如果星际2 被关掉了、或者倒回能看但被关掉，告诉 Claude。
4. F10 投降：投降就离开了这局，星际2 应该马上关，不等 60 秒。

胜利画面还没点就被关了也告诉 Claude（窗口在前面时你打的字会进星际2，S 就是“得分画面”）。哪里不对告诉 Claude：点了还是黑屏、关得太慢、该停的时候被关了。不想要：配置里 `game.end_close_on_leave: false`（黑屏停到 60 秒，跟以前一样）。
