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
