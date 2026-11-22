# 进度记录

## Phase 0 — 准备（2026-11-20）

**做了什么**

- 初始化 git 仓库，把设计文档复制为 `docs/design.md`。
- 用 uv 建项目，Python 3.12，入口命令 `copilot`（`preflight`、`spike sN`）。依赖为 burnysc2 7.3.0 和 pynput 1.8.2；开发工具是 pytest、ruff、mypy。`[tool.uv] exclude-newer = "7 days"`。
- 写好七个 spike：`spikes/s1_env.py`…`spikes/s7_perf.py`，每个一条命令（`uv run copilot spike sN`），共用 `spikes/_harness.py`。证据写入 `runs/spikes/<id>-<时间>/`，包括 `meta.json`、`events.jsonl`、`summary.json` 和 `replay.SC2Replay`。
- 写好 preflight（`copilot/preflight.py`）：按顺序检查硬盘挂载、安装目录、`Versions/Base*` 下的可执行文件、`Maps/` 目录和 Simple64。遇到第一个问题就停下并给出修复命令，退出码 3，不启动游戏。
- 写好文档：`docs/spike-results.md`（模板）、`docs/manual-test.md`（【需人工】步骤）、`README.md`、`CLAUDE.md`（第 13 节原样）。
- 下载 Blizzard Melee 地图包（含 Simple64）并解压到 `~/Downloads/sc2-map-packs/Melee/`，未放进游戏目录（游戏还没装）。
  - zip 的 SHA-256 为 `aaf7f8a290164d0cd798452eac47a3c90bf96a7c5c6414c76ae6fd383fbd4a93`；Blizzard 不公布校验和，这个值只用于以后比对。
  - 解压密码 `iagreetotheeula` 表示同意 Blizzard AI and Machine Learning License。

**Steven 的决定（第 13 节未决问题，2026-11-20）**

- StarCraft II 装在外置硬盘：`SC2PATH=/Volumes/Backup/Games/StarCraft II`（Phase 0 准备时仍在下载，目录还不完整）；地图放 `$SC2PATH/Maps/`。
- Mac：Apple Silicon，M4 Pro。
- 主玩种族：人族。
- 热键：保持文档默认（有侧键鼠标和 F13–F16）。
- 微操顺序、接管时长与冷却、Tingting 语音、示例 build：都按文档接受。

**与设计文档的偏差（守则 9）**

1. **第 2 节 默认安装路径**：文档默认 `/Applications/StarCraft II`；本机默认 `/Volumes/Backup/Games/StarCraft II`，即 `copilot/preflight.py` 的 `DEFAULT_SC2PATH`，环境变量 `SC2PATH` 可覆盖。理由：Steven 的决定。`copilot` 启动对局前把 `SC2PATH` 写进环境，所以 burnysc2 不会再回退到 Battle.net 的 `ExecuteInfo.txt` 或 `/Applications`。
2. **第 3 节 `self.raw_affects_selection = False`**：burnysc2 7.3.0 只在 `run_game` 里、`join_game` 之前读一次 bot 实例上的这个属性（`sc2/main.py` 的 `_host_game`）；在 `on_start` 或 `on_step` 里设置不起作用。spike 把它写成类属性，Phase 1 的 `CopilotBot` 也要在构造时设置。它的默认值本来就是 `False`。
3. **第 3 节 on_step 频率**：realtime 模式下，bot 每隔 `client.game_step` 个 game loop 才取一次观测，默认值 4 约等于 179 ms，已经超过“躲技能反应 < 150 ms”的目标。所以 S7 分别测 `game_step` 为 4、2、1 的情况，Phase 1 按 S7 的数字定 `game_step`。
4. **第 7 节 鼠标侧键**：pynput 1.8.2 在 macOS 上把所有非左、右键都报成 `Button.middle`（`pynput/mouse/_darwin.py`），用它的公开 API 分不出 mouse4 和 mouse5。S6 用一个只监听的事件 tap 子类读原始按键号（2 = 中键，3 = mouse4，4 = mouse5）；Phase 2 的 `control/hotkeys.py` 也要这样做。
5. **第 12 节 S3 时长**：60 秒的提示窗口之前加了 10 秒准备时间，用来按 Ctrl+1 编组，整局共 72 秒。
6. **第 12 节 S4**：文档没有把 S4 标成【需人工】，但“画面上可见”只能靠人眼判断，所以 `docs/manual-test.md` 里写了 S4 的观察步骤。S4 还测试中文和 ✓ 能否渲染，因为第 7 节的标签用的是“AI·躲”和“躲✓”。
7. **第 13 节 守则 4**：spike 不是产品代码，S2 和 S3 直接调用 `unit.move()`。Phase 1 写“`ledger.py` 之外没有指令调用”的 grep 测试时，范围限定在 `copilot/`。
8. **第 11 节 项目结构**：Phase 0 只建了用得到的部分，即 `copilot/{main,preflight}.py`、`spikes/`、`tests/` 和 `docs/`。`config/`、`builds/`、`scenarios/` 以及 `copilot/` 下 lease、intent、micro 等子包留到 Phase 1 第一项“项目骨架、配置加载、CLI play”。

**闸门 G0**：见下一节，结果是 BLOCKED。

**已知问题**

- preflight 分不清下载完成和下载中途。2026-11-20 下载进行时，`Versions/Base98745/SC2.app/Contents/MacOS/SC2` 已经存在（目录约 9.1 GB），所以放好地图后 preflight 可能在下载完成前就显示 READY。以 Battle.net 显示安装完成为准。
- （仅 Mac）StarCraft II 5.0.17.98745 的 Mac 可执行文件只有 x86_64（`lipo -archs`），在 M4 Pro 上经 Rosetta 2 运行；本机 Rosetta 可用（`arch -x86_64 /usr/bin/true` 退出码 0）。
  - 苹果说 macOS 27 是完整支持 Rosetta 的最后一版。从 macOS 28（预计 2027 年秋）起，Rosetta 只保留给“部分老旧、不再维护的游戏”，StarCraft II 是否在内未知。
  - 升级到 macOS 28 之前，先确认 Blizzard 是否发布了 Apple silicon 原生版。
- spike 的游戏内逻辑（S1–S7 的 `spike_step`）没有在真实对局里跑过，第一次运行可能暴露 API 用法错误；出错时看对应运行目录里的 `events.jsonl`。
- S6 的键盘监听在 macOS 上能否稳定运行，要等实测：pynput 在后台线程处理按键，部分 macOS 版本上出现过兼容问题。
- 依赖设了上限：burnysc2 `<7.4`（preflight 照搬了 7.3 的路径和地图查找逻辑），pynput `<1.9`（S6 覆盖了它的私有成员）。升级前先核对这两处。

## Phase 0 — 闸门 G0（2026-11-21）：BLOCKED，项目暂停

**做了什么**

- 游戏装完后，把 Melee 地图包复制到 `$SC2PATH/Maps/Melee/`，preflight 为 READY。
- 第一次 S1 失败后，保留 stderr 单独启动了一次（09:02）。Steven 经 Battle.net 正常启动过游戏后，第二次 S1 同样失败。之后又试了经 LaunchServices（`open -n -a`）启动、8 种参数组合，最后让 Battle.net 带 `-listen` 启动游戏。
- 为最后一种方式写过一个“连接已在运行的游戏”的 harness 模式。端口一直没打开，这个模式从未连上，已经从代码里删掉。它的改动还留在这台 Mac 本地仓库的 `git stash` 里（`parked: attach-mode experiment`），不要恢复：它的 preflight 要求 5001 端口有应答，在这个 build 上会让每个 spike 都以退出码 3 结束。代码保持 4515f3e 的子进程启动方式，只删掉了 preflight 里一个没人用的 `map_name=None` 分支。
- 找 5.0.15 录像的工作开始后被叫停，没有下载任何录像。

**闸门结果：BLOCKED。** S1 失败，S2–S7 没有运行。这台 Mac 上的 StarCraft II 5.0.17.98745 开不了 bot API。

- 证据（细节和原始数字在 `docs/spike-results.md` 的 S1 小节）：
  - 直接启动：8 种参数组合全部以退出码 1 退出，包括不带参数、只带 Battle.net 自己的 `-launch -uid s2`。其中 7 种在 1 秒内退出，第一次冷启动用了 6.6 秒。两次 S1 都是 `TimeoutError: Websocket`，0 步。
  - Battle.net 带 `-listen 127.0.0.1 -port 5001` 启动：游戏能正常运行，但端口 5001 一直没有打开，进程只监听 6119。
  - `strings` 在 Base98745 的可执行文件里找不到 bot API 的名字：`SC2APIProtocol`、`sc2api`、`RequestPing`、`ResponseObservation` 都是 0 次，而普通字符串都能读到。
  - 第三方项目 mpsc2 在 2026-11-01 对 Mac 版 5.0.17.98310 记录了同样的现象：9 种直接启动都以退出码 1 退出，代码段里也没有 API 的标记。
- 仍然成立的验证：七个 spike 在缺少游戏时都以退出码 3 结束、不启动游戏；preflight 在真实安装上为 READY；S3 的 a/b/c 判定逻辑和 run_spike 的 FAIL 判定有单元测试。

**恢复计划**

首选：Windows。计划是在另一台 Intel Mac 笔记本上用 Boot Camp 装 Windows 10，步骤见 `docs/manual-test.md` 的“Windows 环境准备”。mpsc2 的 README 把 Windows 5.0.15 / Base98370 列为支持的版本（审查时读到，没有在本机验证）。同一份 README 说，在那个 build 上显式传 `-dataVersion` 会让离线聊天崩溃，固定版本时要留意 S5。

Windows 版的现役 build 里有 bot API 的代码（2026-11-21 查证，没用 Windows 机器）：

- Blizzard 公开的版本服务器（`us.patch.battle.net:1119/s2/versions`）显示 us、eu、kr、tw 的现役 build 都是 5.0.17.98745，Windows 和 Mac 共用同一份 build 配置（`7a5f5cc89bdea88ce578d43e6834dd26`）。
- 按这份 build 的安装清单，从 Blizzard CDN 取下 Windows 版 `Versions/Base98745/SC2_x64.exe`：64,977,104 字节，解码后的 MD5 等于清单里的内容键 `30a283a93b79ba7ae5f5162aa547648e`。同一份清单里 Mac 版主程序的 MD5（`d4496dee5643dcd9fb1017891fcfa748`）和大小与本机安装的完全一致，说明清单读对了。
- 字符串计数：

  | 字符串 | Windows `SC2_x64.exe` | Mac `SC2.app/Contents/MacOS/SC2` |
  | --- | --- | --- |
  | `SC2APIProtocol` | 305 | 0 |
  | `sc2api` | 4 | 0 |
  | `RequestPing`、`RequestCreateGame`、`RequestJoinGame`、`ResponseObservation` | 各 2 | 各 0 |
  | `StarCraft`（对照） | 455 | 27 |

- 结论：5.0.17 只在 Mac 版里去掉了 API。这证明 API 的代码在 Windows 版里，不证明运行时一定连得上。
- 这个 exe 的 PE 头写的最低系统版本是 5.2，PE 头不拦 Windows 10。Battle.net 商店页把 Windows 10 列为推荐系统。

1. 在 Windows 上先做不用改代码的端口检查（`docs/manual-test.md`“Windows 环境准备”第三段第 8 步）：以 `Support64` 为工作目录直接启动 `Versions\Base98745\SC2_x64.exe -listen 127.0.0.1 -port 5001 -displayMode 0 -dataDir <SC2 目录>`（和 burnysc2 的启动方式一样），再用 `Test-NetConnection 127.0.0.1 -Port 5001` 看端口开没开，并看进程是不是已经退出。Mac 上就是这一步失败的。装上的 build 如果不是 5.0.17.98745，先在 `Versions\Base*\SC2_x64.exe` 里搜 `SC2APIProtocol`。
   - 现在还不能直接跑 S1：preflight 只认 Mac。在 Windows 上不设 `SC2PATH` 时它报外置硬盘 `Backup` 没挂载；设了 `SC2PATH` 时它找 `SC2.app/Contents/MacOS/SC2`，报可执行文件缺失并建议在 Battle.net 里“扫描和修复”。两种情况都以退出码 3 结束，不说明 Windows 没有 API，也不要去修复安装。
2. 端口检查通过后再写代码。第一次改动要同时改 preflight（下面第一项）和 S6 的 `import Quartz`（热键一项的第一条），否则 Windows 上 pytest 不全绿，提交前的检查过不了；改完再跑 S1 和 S7。其余各项在跑到用它的 spike 之前改：
   - `SC2PATH` 默认值：burnysc2 在 Windows 上默认 `C:\Program Files (x86)\StarCraft II`，可执行文件是 `Versions\Base<build>\SC2_x64.exe`，工作目录是 `Support64`，Battle.net 的 `ExecuteInfo.txt` 在 `Documents\StarCraft II\`。
     - preflight 里的 `DEFAULT_SC2PATH`（外置硬盘）、`MAC_BINARY`（`SC2.app/Contents/MacOS/SC2`）和 `EXECUTE_INFO`（`Library/Application Support/…`）都是 Mac 专用，要按系统区分。
     - `/Volumes` 挂载检查遇到 Windows 路径不会触发。
     - `meta.json` 里的可执行文件架构是用 `lipo` 取的，Windows 上没有这个命令。
   - 语音：`say -v Tingting` 要换成 Windows 的语音合成，例如 PowerShell 调 `System.Speech`（SAPI），或者 pyttsx3（SAPI5），配中文语音（例如 Microsoft Huihui）。中文语音包要在 Windows 设置里另外安装。
     - 播放仍然不能阻塞 `on_step`（守则 5），要放在单独的进程或线程里。
     - S6 用 `say -v '?'` 检查语音是否存在，这一项也要换。
   - 热键：S6 的 `SideButtonListener` 是 macOS 事件 tap 的子类，覆盖了 pynput 的私有类属性 `_EVENTS` 和私有方法 `_handle_message`，只在 macOS 上需要。
     - `spikes/s6_input_voice.py` 在模块开头 `import Quartz`，而 `pyobjc-framework-quartz` 只在 macOS 上安装（`uv.lock` 里的 `sys_platform == 'darwin'`）。`tests/test_spikes_fail_fast.py` 会在测试里逐个导入 spike，所以在 Windows 上 s6 那一项会因为 `ModuleNotFoundError` 失败，要先把这个导入挪到只在 macOS 上执行的地方。
     - Windows 上 pynput 的公开 API 直接把侧键报成 `Button.x1` 和 `Button.x2`，这个子类可以不要。pynput `<1.9` 的上限理由因此只对 Mac 成立。
     - S6 的权限检查（辅助功能、输入监控）是 macOS 专用，Windows 不需要。
     - 但 SC2 如果以管理员身份运行，普通权限的监听可能收不到它前台时的按键（Windows 的 UIPI），S6 要验证这一点。
   - 文档：README 的安装和权限两节，以及 `docs/manual-test.md` 的通用准备和 S6，都是按 Mac 写的，要改。
   - 设计文档里按 macOS 写的地方，实现时逐条记为偏差：第 2 节（系统、pynput 权限、`say`）、第 7 节（热键）、第 8 节（`say` 子进程）、第 10 节（配置里的 `voice: Tingting`）、第 12 节（S6 的通过标准）。
3. 不再适用：Rosetta 的支持期限问题，以及外置硬盘的说明（`DEFAULT_SC2PATH`、挂载检查、`Backup` 盘）。

备选：Mac 加旧版本 5.0.15（Base96883）。成本和风险都比 Windows 高。

- 做法分两步：
  1. 拿到 Base96883 的文件：在游戏里打开一个用 5.0.15（Base96883）录的录像，让客户端下载这个版本。
  2. 另建一个游戏目录，让里面的 build 元数据（`.build.info`）和 Base96883 匹配，再把 `SC2PATH` 指过去。
- 依据：
  - mpsc2 的 README 把它列为在 macOS 上测试过的 build，验证记录的日期是 2026-11-01。记录里 API 报告的版本是 `game_version` 5.0.15.96883，`data_version` 是 `B49DA51995BA9767F4C624034C211342`。
  - mpsc2 能用的配置正是一个单独的引擎目录：记录里 `retail_installation_replaced: false`，build config 是 `275c3e0594f089a29a5d7b1f470511a3`。这个目录是用它自己的工具 `prepare-macos-compat` 做的，那是第三方代码，没有审查过，这里也没有用。
- 风险：
  - 只把 Base96883 下载进现有安装（`.build.info` 是 98745），正是 mpsc2 记录的失败情况：完整的 Base96883 程序配上新版本的 build 元数据，在 API 启动前就退出了。所以光打开录像不够，还要做第 2 步，而我们没有现成的工具。
  - Mac 客户端不一定还提供这个版本的下载。mpsc2 还记录过，零售版更新后现有安装里 Base96883 的可执行文件被删掉了（`executable_present: false`），以后的 Battle.net 更新也可能再删一次。
  - 旧版本也可能拒绝直接启动。
  - burnysc2 方面：
    - 单独目录里只有 Base96883 时，burnysc2 和 preflight 都会选中它，启动代码不用改。
    - 要传 data hash（`-dataVersion`）的话，最省事的是在 `sc2.versions.VERSIONS` 里补一条 5.0.15.96883 的记录，再用 `run_game(sc2_version=...)`。`sc2process` 读的就是这个列表，而 burnysc2 7.3 自带的版本表只到 5.0.14.94137。
    - `paths.latest_executeble` 找不到指定的 `Base*` 目录时，会悄悄退回最新的那个，结果又回到同样 180 秒无声超时的老问题。

**已知问题**

- SC2 启动后马上退出时，burnysc2 7.3 仍会等满 180 秒才报 `TimeoutError: Websocket`：它不检查子进程是否还活着，而且把 SC2 的 stderr 丢掉。人工 spike 遇到这种情况时，终端会安静 3 分钟，看起来像卡住。
- Battle.net 里 StarCraft II 的「Additional command line arguments」还填着 `-listen 127.0.0.1 -port 5001 -displayMode 0`。在这个 build 上它不起作用，正常玩之前可以清掉。

## Windows 环境准备（2026-11-21，Intel Mac + Boot Camp）

还在 Phase 0，闸门 G0 仍是 BLOCKED。这一段只记装机，没有改代码，也没有启动游戏。

**机器**：MacBookPro15,1（2018 款 15 英寸），Intel Core i9-8950HK，16 GB 内存，Radeon Pro 560X；Windows 10 家庭版 22H2（10.0.19045），64 位，C 盘空闲约 175 GB。

**做了什么**（对应 `docs/manual-test.md`“Windows 环境准备”第三段）

- 第 1 步：Battle.net 正在把 StarCraft II 装进 `C:\Program Files (x86)\StarCraft II`，写这段时盘上约 5.6 GB。`Versions\` 下只有 `Base98745`。
  - `Versions\Base98745\SC2_x64.exe` 已经下载完整：64,977,104 字节，MD5 `30a283a93b79ba7ae5f5162aa547648e`，和恢复计划里从 CDN 取的那份相同。字符串计数也相同：`SC2APIProtocol` 305 次，`sc2api` 4 次，`RequestPing`、`RequestCreateGame`、`RequestJoinGame`、`ResponseObservation` 各 2 次。
  - Battle.net 的游戏语言是简体中文（`.product.db` 里是 `zhCN`）。
- 第 2 步：Git for Windows 2.56.1 已装，`core.autocrlf = true`。仓库在 `C:\Users\flash\workspaces\git\sc2_assist`，和 `origin/master` 一致。
- 第 3 步：uv 0.13.9 装在 `C:\Users\flash\.local\bin`。`uv sync` 装了 CPython 3.12.16 和 35 个包（burnysc2 7.3.0、pynput 1.8.2 等，和 `uv.lock` 一致）。Python 的位置见下面的“AppData 重定向”。
- 第 7 步：`Melee.zip` 的 SHA-256 和 Mac 那份相同（`aaf7f8a2…4a93`）。用 Python 的 `zipfile` 解压到 `C:\Users\flash\Downloads\sc2-map-packs\Melee\`，和 Mac 的 `MAP_STAGING_DIR` 布局一样，没有多套一层。9 张图复制到了 `Maps\Melee\`，包括 `Simple64.SC2Map`。SC2 目录的权限是 `BUILTIN\Users` 完全控制，不需要管理员。
- 检查：`ruff check .` 和 `mypy copilot spikes` 都通过；pytest 23 个通过，2 个失败（见下）。

**AppData 重定向（Claude 桌面版）**

- Claude 桌面版是打包应用（MSIX，包名 `Claude_pzs8sxrjxfjjc`）。它启动的命令往 `%APPDATA%`、`%LOCALAPPDATA%` 写的文件会被重定向到 `%LOCALAPPDATA%\Packages\Claude_pzs8sxrjxfjjc\LocalCache\`。`%TEMP%`、`%USERPROFILE%\.local` 和仓库目录不受影响。
- uv 默认把 Python 装进 `%APPDATA%\uv\python`，再建一个 `cpython-3.12-…` 目录联接（junction）指向它。联接指向的是真实路径，那里没有文件，所以第一次 `uv sync` 报 `Missing expected target directory for Python minor version link`。就算装上了，`.venv\pyvenv.cfg` 指向的 Python 在 app 外面也找不到。
- 做法：Python 改装到 `C:\Users\flash\.local\share\uv\python`，并设了用户环境变量 `UV_PYTHON_INSTALL_DIR` 指向它；装在 `AppData` 里的那份已经用 `uv python uninstall` 删掉。`.venv` 的 `home` 现在是 `C:\Users\flash\.local\share\uv\python\cpython-3.12-windows-x86_64-none`，app 里外都能用。
- uv 的下载缓存还在被重定向的 `%LOCALAPPDATA%\uv\cache`。影响只是在 app 外第一次 `uv sync` 时要重新下载。
- 没有验证：用户环境变量（uv 安装器往 `Path` 里加的 `.local\bin`，以及 `UV_PYTHON_INSTALL_DIR`）在 app 外面是否生效。从 app 外运行脚本检查的做法被权限拦下了。

**pytest 的两个失败**（都是 Mac 的假设，属于恢复计划第 2 步“第一次改动”）

- `tests/test_spikes_fail_fast.py::test_spike_fails_fast_without_sc2[s6]`：`spikes/s6_input_voice.py` 开头的 `import Quartz`，恢复计划已经写到。
- `tests/test_preflight.py::test_battle_net_location_hint`：恢复计划里没有这一项。测试里的 `ExecuteInfo.txt` 写的是 Mac 路径 `/Volumes/Other/StarCraft II/…`，preflight 在 Windows 上用 `Path` 把它打印成 `\Volumes\Other\StarCraft II`，测试的子串匹配不上。改 preflight 的 `EXECUTE_INFO` 时一起改这个测试。

**没做的**

- 第 4 步 Claude Code CLI：安装命令被权限拦下。桌面版已经能做所有事，不装也可以。
- 第 9 步中文语音：要用管理员权限改系统设置，留给 Steven；只有 S6 用到。现在系统里只有英文语音（David、Zira、Mark）。
- 第 1 步的“启动一次进主菜单”和第 8 步的端口检查：等下载完成后再做。

**2026-11-22：第 8 步提前试了一次，下载没完成时直接启动会崩溃**

- Battle.net 下载到 28%（7.82 / 27.38 GB）时就允许“进入游戏”。Steven 08:07 从 Battle.net 启动过一次（`Documents\StarCraft II\ExecuteInfo.txt` 已生成），第 1 步算完成。
- 08:14 按第 8 步的命令直接启动 `SC2_x64.exe -listen 127.0.0.1 -port 5001 -displayMode 0 -dataDir …`：7.9 秒后退出，退出码 536936448（`0x20010000`），端口 5001 一直没开，Blizzard 的崩溃报告程序弹了出来（已关掉，没有发送）。
- 崩溃报告在 `Documents\StarCraft II\GameLogs\2026-11-22 08.14.33 DESKTOP-ELJF8IQ B98745 Error\`：
  - 错误是 `e_errorIdStreaming (NGDP:E_BUSY)`，提示“从暴雪服务器下载游戏数据时出错”。
  - NGDP 日志反复出现 `failed to bind Container index at '…\SC2Data/data': 11 (CCE_UNDER_RECONSTRUCTION)`，最后是 `Initialization has been cancelled by busy-timeout`。
- 结论：Battle.net 还在往 `SC2Data/data` 写数据，这时绕过 Battle.net 直接启动的游戏打不开数据存储。从 Battle.net 的“进入游戏”启动能运行，是因为 Battle.net 在协调对存储的访问。这次失败和 bot API 无关，也不是 Mac 上的现象（Mac 上是退出码 1，没有数据错误）。
- 下一步：等 Battle.net 显示 100% 后重做第 8 步。burnysc2 也是直接启动，所以下载完成前同样跑不了 spike。

**2026-11-22：下载完成后重做第 8 步（从 Claude 桌面版里启动），端口仍然没开**

- 08:55 用同样的命令直接启动。游戏没有崩溃，进程一直在运行、响应正常，但 243 秒内端口 5001 一直没开，进程只监听 `127.0.0.1:6119`。之后手动结束了进程。
  - 6119 是一个 HTTP 服务：`/` 和 `/sc2api` 都返回 404，不是 bot API。
  - 这和 Mac 上用 Battle.net 带 `-listen` 启动时的现象一样（只有 6119）。区别是 Windows 的可执行文件里有 API 代码。
- 进程的状态：
  - 4 分钟里只用了约 10 秒 CPU，内存 208 MB，一直没有窗口。带 `-listen` 时，游戏要等经 API 建局后才出窗口，所以没有窗口本身不说明问题。
  - 它一直在连 Blizzard 和 Akamai 的 80 端口，有的连接停在 `SynSent`，看起来是在等某个联网检查，还没走到打开 API 那一步。
- 排除了的原因：
  - 没有崩溃报告，`GameLogs` 里只有 `SystemInfo.txt`（命令行和预期一致）。
  - 游戏没往 `AppData` 写东西，所以没碰上 Claude 桌面版的重定向。
  - Battle.net 的日志只记了发现这个进程（`GameProcessManager - DISCOVERED … pid: 15540`），没有相关的错误。
- 还没排除：游戏是从 Claude 桌面版的沙盒里启动的。第 8 步本来就是让 Steven 在普通 PowerShell 里运行的。
- 为此写了 `runs/port-check/port_check.ps1`（`runs/` 不进 git）。它和第 8 步做的事一样，等端口最多 3 分钟；端口开了就用 `api_ping.py` 发 `RequestPing` 和 `RequestAvailableMaps`，再发 `RequestQuit`。日志存在同一个目录里。

**2026-11-22 09:01：Steven 在普通 PowerShell 里跑第 8 步，游戏报缺 `D3DCompiler_42.dll`**

- 同样的命令和工作目录（`Support64`），这次游戏很快弹出对话框“Failed to load. Critical error during loading process. Required library 'D3DCompiler_42.dll' does not exist.”，进程停在对话框上，只监听 6119。日志：`runs/port-check/port-check-20261122-090146.log`。
- 这个 DLL 其实在 `Support64\D3DCompiler_42.dll`，就在工作目录里：Microsoft 签名有效，文件头是 `MZ`，大小 2,582,888 字节。`Support64` 里还有 `d3dx9_42.dll`、`d3dx11_42.dll`；Windows 自己只有 `D3DCompiler_47.dll`。
- 在 app 外面启动时，游戏越过了 app 里卡住的那一步联网等待，走到了加载图形库。所以那一步卡住多半和 Claude 桌面版的沙盒有关，但没有直接证明。
- Battle.net 的启动方式不同（来自 `GameLogs\* SystemInfo.txt` 的父进程记录）：Battle.net → `Support64\SC2Switcher_x64.exe` → `Versions\Base98745\SC2_x64.exe -sso=1 -launch -uid s2`。08:07 那次是 `SC2_x64.exe` 先经 `SC2Switcher_x64.exe` 重启了自己。burnysc2 和第 8 步都跳过了 switcher，直接启动 `SC2_x64.exe`，靠工作目录 `Support64` 找 DLL。
- 推测（未证实）：这个 build 不再在工作目录里找 DLL（例如改用了 `SetDefaultDllDirectories`），只有经 switcher 启动时才找得到 `Support64` 里的库。
- 下一步：`port_check.ps1` 改成依次试两种启动方式，都不改游戏目录：`path`（把 `Support64` 放进 `PATH`）和 `switcher`（经 `SC2Switcher_x64.exe` 启动，带同样的参数）。“Failed to load.” 对话框会被自动读取并关掉。把 DLL 复制进 `Versions\Base98745\` 能绕过这个问题，但守则 6 不允许改游戏目录（`Maps\` 除外），要 Steven 决定。

**2026-11-22 09:05：第二轮（`path`、`switcher`），游戏启动后先下载数据，90 秒内端口没开**

- 两种方式都没有再弹 DLL 对话框，进程一直在运行，只监听 6119，90 秒内端口 5001 没开。日志：`runs/port-check/port-check-20261122-090536.log`。
  - `switcher`：`SC2Switcher_x64.exe` 原样把参数传给它启动的 `SC2_x64.exe`。
- Steven 看到游戏启动时在下载。盘上的证据：
  - `SC2Data\data\data.025` 在 09:08 写入，`data.001` 在 09:07 写入。
  - 安装目录从 25.76 GB 涨到 26.07 GB。
  - 08:55 那次（从 app 里启动）结束时，`SC2Data\data` 的 `.idx` 也在 08:59 被写过。
- 原因推测：Battle.net 只装了中文数据（`.build.info` 的 Tags 是 `zhCN speech`、`zhCN text`）；`Documents\StarCraft II\Variables.txt` 却写着 `localeidassets=enUS`、`localeiddata=enUS`（08:10 由 Battle.net 启动的那次游戏写入）。绕过 Battle.net 启动时，游戏按英文运行，要先把英文数据流式下载下来。之前在 app 里看到的“联网等待”应该就是这一步，不是沙盒造成的。
- `D3DCompiler_42.dll`：`Support64` 放进 `PATH` 后没有再出现。
- 下一步：用 `path` 方式从 app 里启动一次，最多等 30 分钟（`port_check.ps1 -Variants path -Limit 1800`），每 15 秒记录一次 `SC2Data\data` 的大小，看下载完以后端口会不会开。

**2026-11-22 09:13–09:21：第 8 步通过，Windows 上 bot API 能用**

- 游戏自己的下载窗口（标题 StarCraft II，“Preparing game data”）显示要下载 3,578 MB。速度只有约 0.7 MB/s，Battle.net 自己下载时约 10 MB/s。之前每次没下完就被脚本结束，下次启动从断点继续。
  - `SC2Data\data` 的 `data.*` 总大小看不出下载进度，因为文件是预先分配的。
  - 下载期间 Battle.net 也开着，带宽是共享的。
- `path` 方式（09:13，从 app 里启动）：418 秒时下载完，端口 5001 打开。日志：`runs/port-check/port-check-20261122-091332.log`。
- `direct` 方式（09:20，从 app 里启动，和 burnysc2 一样，不改 `PATH`）：7 秒端口就开了。日志：`runs/port-check/port-check-20261122-092057.log`。
- 两次 API 的应答相同：
  - `RequestPing`：`game_version` 5.0.17.98745，`data_version` `7360F2797C4A59583C27507DFCCC48C6`，`data_build` 和 `base_build` 都是 98745，`status: launched`。
  - `RequestAvailableMaps`：`Melee\` 下 9 张图都在，包括 `Melee\Simple64.SC2Map`。
  - `RequestQuit`：`status: quit`，游戏正常退出。
- 结论：
  - Mac 上卡住闸门 G0 的原因（没有 bot API）在 Windows 上不存在。闸门 G0 本身还要看 S1–S7，现在还没跑。
  - `D3DCompiler_42.dll` 那次错误，多半是英文数据没下完时的副作用。下完以后，`direct` 方式不改 `PATH` 也能启动。但那次错误出现在 app 外面，这次成功是在 app 里面；在 Steven 的 PowerShell 里用 `direct` 方式复查一次（`port_check.ps1 -Variants direct`），才能确认 burnysc2 不需要改 `PATH`。
  - 英文数据现在已经在本地。Battle.net 装的游戏语言不是英文时，第一次绕过 Battle.net 启动要先下载约 3.6 GB，不能中途取消。以后 SC2 打补丁，可能又要下载一次。
**2026-11-22 09:23–09:27：游戏语言改成英文以后，再测一次；burnysc2 冒烟局通过**

- Steven 在 Battle.net 里把 StarCraft II 的语言改成了英文。
  - `.product.db` 在 09:23:44 更新，里面出现了 `enUS`；但 install tags 还是 `zhCN`。
  - Battle.net 没有为 StarCraft II 下载或改动任何数据：09:21 以后 `SC2Data\data` 没有写入；Agent 的更新日志里只有另一个产品（`hsb`）在下载。
  - `Variables.txt` 仍是 `enUS`。
- 端口检查（`direct`，从 app 里启动）：6 秒端口就开了，版本和地图列表都和之前一样。日志：`runs/port-check/port-check-20261122-092452.log`。
- burnysc2 冒烟局：`runs/smoke/smoke_game.py`（`runs/` 不进 git）。
  - 这不是 S1：没有经过 harness 和 preflight，因为 preflight 还不认 Windows。
  - 设置：Terran bot 对 Computer(Zerg, Easy)，Simple64，realtime，`game_time_limit=30`，从 app 里运行。
  - burnysc2 7.3 在 Windows 上自己找到了安装：可执行文件 `Versions\Base98745\SC2_x64.exe`，工作目录 `Support64`。不用改 `PATH`，也没有弹 DLL 对话框。
  - 从启动到进局约 24 秒，整局用了 65 秒。结果 `Result.Tie`（时间到），存下了 replay（8,400 字节），SC2 正常退出。
  - 地图名 `Simple Test Map 64x64`，`map_size` 88×96，开局位置 (28.5, 60.5)。
  - `game_data` 能读：1063 种单位、1380 个技能；Marine 造价 `Cost(50, 0)`，武器射程 5.0。
  - 指令生效：0.4 秒时下令造 SCV，主基地的队列里出现 `COMMANDCENTERTRAIN_SCV`，农民从 12 个变成 13 个。
  - realtime、`game_step=4` 时的 step 间隔：p50 182 ms，p95 188 ms，最大 222 ms，共 165 个间隔。和偏差第 3 条估的约 179 ms 一致；S7 要测 `game_step` 为 2 和 1 的情况。
- 还没验证的只有一点：在 Steven 自己的 PowerShell（app 外面）里，burnysc2 会不会碰上 09:01 那次的 `D3DCompiler_42.dll` 对话框。在 app 外运行一次 `.venv\Scripts\python.exe runs\smoke\smoke_game.py` 就能确认。

- 下一步（恢复计划第 2 步）：
  1. 改 preflight，让它认 Windows。
  2. 把 S6 的 `import Quartz` 挪到只在 macOS 上执行的地方。
  3. 修 `test_battle_net_location_hint`。
  4. pytest 全绿以后，跑 S1 和 S7。
  - S1 的“版本固定”要用这次读到的 `data_version`。

## Phase 0 — 恢复计划第 2 步：代码移植到 Windows，S1、S7 通过（2026-11-22）

**做了什么**

- `copilot/preflight.py`：
  - 按系统选“布局”（`Layout`）：
    - `MAC`：外置硬盘默认路径、`SC2.app/Contents/MacOS/SC2`、`Library/Application Support/…/ExecuteInfo.txt`，检查 `/Volumes` 是否挂载。
    - `WINDOWS`：`C:\Program Files (x86)\StarCraft II`、`SC2_x64.exe`、`Documents\StarCraft II\ExecuteInfo.txt`；工作目录 `Support64` 必须存在，不做挂载检查。
  - `current_layout()` 按 `sys.platform` 取布局。其他系统（例如 Linux）报 `operating system` 失败。
  - Windows 布局的四个值和 burnysc2 7.3 `sc2/paths.py` 的 `BASEDIR`、`BINPATH`、`CWD`、`USERPATH` 一致，有测试核对。
  - 缺地图时，Windows 上给的修复命令是 PowerShell 写法。
  - 原来的 `DEFAULT_SC2PATH`、`MAC_BINARY`、`EXECUTE_INFO` 换成了 `MAC.default_root`、`MAC.binary`、`MAC.execute_info`。
- `spikes/_harness.py`：
  - `meta.json` 加了 `os`（`platform.platform()`）。
  - Windows 上不再调 `lipo`，改从 PE 头读可执行文件架构（`_pe_machine`），这次读到的是 `x86_64`。
- `spikes/s6_input_voice.py`：
  - `import Quartz` 和 `SideButtonListener` 只在 macOS 上定义。
  - 在其他系统上，S6 自己的 preflight（`check_input_and_voice`）返回 `NOT_PORTED`，所以 S6 在启动 SC2 之前就以退出码 3 结束。
  - 移植到 Windows（pynput 的 `Button.x1`/`x2`、SAPI 语音、UIPI 验证）留到跑 S6 之前做。
- 测试：
  - `tests/test_preflight.py` 改成每个用例都对 Mac 和 Windows 两种布局各跑一次，在任何系统上都能跑。新增：按 `sys.platform` 选布局、不支持的系统、Windows 不做挂载检查、Windows 缺 `Support64`、和 burnysc2 的路径表一致、ExecuteInfo 指向同一目录时不给提示。
  - 新增 `tests/test_platform_ports.py`：PE 头解析；在非 macOS 上 S6 停在自己的 preflight。
- 检查：
  - `ruff check .` 通过，`ruff format --check` 没有要改的。
  - `mypy copilot spikes` 通过；加 `--platform darwin` 也通过。
  - pytest 51 个全部通过；之前在 Windows 上失败的 2 个也修好了。
- `uv run copilot preflight` 在这台 Windows 上为 READY。

**闸门**

- S1：PASS（`runs/spikes/s1-20261122-093143`）。
- S7：PASS（`runs/spikes/s7-20261122-093314`）。
  - `game_step` 为 4、2、1 时，step 间隔 p50 分别是 182、91、47 ms，p95 分别是 188、97、53 ms。
  - 建议 Phase 1 先用 `game_step=2`，详见 `docs/spike-results.md` 的 S7。
- 闸门 G0 还没通过：
  - S2、S3、S5 需要 Steven 操作，S4 要他看一眼画面。
  - S6 要先移植到 Windows。
  - `docs/manual-test.md` 里这些 spike 的步骤是按 Mac 写的；在 Windows 上跑之前要改的只有 S6，以及“通用准备”第 1 步（插外置硬盘、`cd ~/…`）。

**与设计文档的偏差（守则 9）**

9. **第 2 节 平台**：设计按 macOS 写。现在 preflight 同时支持 macOS 和 Windows；Windows 的默认安装路径用 Battle.net 和 burnysc2 的默认值。理由：Mac 版 5.0.17 没有 bot API（G0 BLOCKED），项目改到 Windows 上继续（恢复计划）。
10. **第 12 节 S6**：在 Windows 上暂时不能运行，会在启动 SC2 之前以退出码 3 结束，说明还没移植。第 7、8 节的热键和 `say` 语音在 Windows 上的实现，等跑 S6 之前再定，到时逐条记为偏差。

11. **第 12 节 S3 时长（改了偏差第 5 条）**：原来是 10 秒准备加 10 个连续的 6 秒窗口，共 72 秒。现在是 15 秒准备，每一步 12 秒，每一步之前加 4 秒暂停，共 177 秒。理由：Windows 上第一次运行时 Steven 跟不上节奏，提示字也看不清，操作和窗口对不上（`runs/spikes/s3-20261122-094648`）。暂停窗口里的操作单独记在 `pause` 下，不算进任何一步，所以晚了一点的点击不会落进下一步。另外，所有 spike 的屏幕提示（`SpikeBot.banner`）字号从 14 调到 22，并加了黑色阴影。
12. **第 7 节 游戏内标注**：单位标签（“AI·躲”“AI·散”）和状态行（`Copilot ON | 躲✓ 散✓ 撤✗ 闪✓ | 接管 2`）改用纯 ASCII，具体写法在 Phase 2 实现标注时定，例如 `AI-dodge`、`dodge:on`。理由：S4（2026-11-22）里，含中文、`·`、✓ 或 ✗ 的调试文字整串都不显示，纯 ASCII 的文字和圆圈都正常。这正是 S4 小节预先写好的备选方案。
13. **第 7 节 热键（Windows）**：
    - pynput 1.8.2 在 Windows 上直接把侧键报成 `Button.x1`（mouse4）和 `Button.x2`（mouse5），F13–F16 是 `Key.f13`–`Key.f16`。S6 用普通的 `mouse.Listener`；覆盖私有成员的事件 tap 子类只在 Mac 上用。
    - Windows 不需要隐私权限。S6 的 preflight 改为检查键盘和鼠标钩子能不能运行，并记录 spike 是否以管理员权限运行；游戏中每秒记一次前台程序，以及它是否以管理员权限运行。
    - `SC2_x64.exe` 的清单是 `asInvoker`，burnysc2 用 `subprocess.Popen` 启动它，所以 SC2 和 spike 的权限相同，正常情况下 UIPI 不会拦按键。
14. **第 8 节 语音（Windows）**：
    - `say -v Tingting` 换成 PowerShell 5.1 的 System.Speech（SAPI5）。每句仍然是一个 `subprocess.Popen` 子进程，用第一个启用的 zh-CN 语音（例如 Microsoft Huihui Desktop），`Rate = 2`（按 `say -r 220` 估的，待核实）。
    - PowerShell 脚本是固定的，用 `-EncodedCommand` 传进去；要说的文字放在环境变量 `S6_VOICE_TEXT` 里，不进命令行。理由有两条：
      - 移植时 Defender 把两条测试用的 `-EncodedCommand` 命令（09:54）判成 `Trojan:Win32/Commando.C!ml`，拒绝启动。
      - 同一个进程里第一次出现的命令行，Popen 要约 30 ms；重复的命令行只要 2–4 ms。
    - 代价：每句都要先启动 PowerShell、加载语音库，约 0.4–0.5 秒后才出声。Phase 3 的 `coach/voice.py` 可以改成常驻的朗读进程。
    - Defender 以后要是拦下某一句，S6 只丢掉这一句（记为 `popen_error`），游戏不受影响。
15. **第 8 节 中文语音**：System.Speech 只认 SAPI5 的 Desktop 语音（`HKLM\SOFTWARE\Microsoft\Speech\Voices`），看不到 OneCore 语音（`Speech_OneCore`）。系统里只有 OneCore 的中文语音时，S6 的 preflight 停下并说明原因，不改注册表。
16. **第 10 节 配置**：`voice: Tingting`、`rate: 220` 是 macOS 的值。Windows 上对应的是语音的文化名（zh-CN）和 SAPI 的 Rate（-10 到 10）。Phase 3 写配置时，按系统给两组默认值。
17. **第 12 节 S6**：Windows 上的通过标准多三条：
    - 按键时前台是 `SC2_x64.exe`，`uipi_risk` 为 false。
    - `say_popen_ms` 的 p95 低于 10 ms（Mac 上仍是远低于 5 ms）。
    - `voice_exits` 里只有 `0` 和 `interrupted`。
    - 偏差第 10 条（S6 在 Windows 上不能运行）不再适用：S6 已经移植（2026-11-22，见 `spikes/s6_input_voice.py` 和 `tests/test_s6_windows.py`）。现在在这台机器上运行会停在 preflight，因为还没装中文语音。

## Phase 0 — 闸门 G0 通过（2026-11-22，Windows）

**做了什么**

- Steven 在自己的 PowerShell 里跑了 S2–S6，Claude 读运行目录的数据，问清人眼观察的部分，结果写进 `docs/spike-results.md`。
- 跑的过程中改了这些：
  - S3 放慢节奏（偏差第 11 条）。
  - 屏幕提示改大并加阴影。
  - S5 的提示改成 ASCII。
  - `meta.json` 和 `summary.json` 改用 UTF-8 写：S5 的中文聊天让 cp1252 写入失败，`summary.json` 是空的。
  - S6 移植到 Windows（偏差第 13–17 条，由子代理完成，Claude 审过）。

**闸门 G0：通过**

| Spike | 结论 |
| --- | --- |
| S1 环境 | PASS |
| S2 共控 | PASS：bot 指令生效（17/20，没生效的都是在农民造建筑时），人类的选中和编队没被改变；不需要方案 B |
| S3 人类动作可见性 | (a)：人类命令带 `unit_tags`，可见；bot 自己的指令也会出现在 actions 里。已写回设计文档第 5 节 |
| S4 标注 | PASS：圆圈和 ASCII 文字可见；中文和 ✓ 整串不显示，标签改用 ASCII（偏差第 12 条） |
| S5 聊天 | PASS：`!test` 和中文都能从 `self.state.chat` 读到 |
| S6 输入与语音 | PASS：侧键能收到，SC2 不响应它们；中文语音不阻塞、不卡顿。F13–F16 没测 |
| S7 性能 | PASS：`game_step` 为 4、2、1 时，step 间隔 p50 分别是 182、91、47 ms；建议 Phase 1 先用 2 |

**已知问题**

- 第 7 节的热键是 `mouse5` 总开关、`mouse4` 语音静音、`F13`–`F16` 切换四种微操。这台 MacBook 的键盘没有 F13–F16，Steven 也很少用侧键。热键怎么配，要在 Phase 2 做 `control/hotkeys.py` 之前请 Steven 定；聊天命令（`!on`/`!off`、`!dodge on|off` 等）不依赖这些键，可以保底。
- S2 里，正在造建筑的农民没有被 bot 的移动指令打断。Phase 1 的租约要排除正在建造的农民，或者检查指令有没有生效。
- 每句语音都要先启动 PowerShell，约 0.4–0.5 秒后才出声。Phase 3 可以改成常驻的朗读进程。
- `Rate 2` 的语速 Steven 听过，没有提出问题，但没有和 Mac 的 `say -r 220` 对比过。
- Phase 1 的范围，以及从哪一项开始，还没定。

**之前的已知问题（Phase 0 移植时记录）**

- （已解决）S1、S7 和冒烟局都是从 Claude 桌面版里运行的，当时不知道在 Steven 自己的 PowerShell 里，burnysc2 会不会遇到 09:01 那次的 `D3DCompiler_42.dll` 对话框。S2–S6 都是 Steven 在自己的 PowerShell 里跑的，游戏都正常进局，没有出现这个对话框。所以那次只是英文数据还没下完时的副作用。
- 每次运行的终端里都有两行 `Saved replay`（burnysc2 7.3 存了两次 replay），文件只有一个，不影响结果。
