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
