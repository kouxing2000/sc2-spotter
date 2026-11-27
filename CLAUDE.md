# SC2 Copilot

设计文档 `docs/design.md` 是规格，以它为准。阶段进度和与规格的偏差记在 `docs/progress.md`，spike 结论记在 `docs/spike-results.md`，需要 Steven 在键盘前做的步骤写在 `docs/manual-test.md`。

## M4 Mac 上的事实（规格里没有）

下面几条只对 Steven 的 M4 Mac 成立。项目现在在 Windows（一台 Intel Mac 上用 Boot Camp 装的 Windows 10）上继续，见下一节和 `docs/progress.md`。preflight 按系统选布局（`copilot/preflight.py` 的 `MAC`、`WINDOWS`），两边都能用。

- Mac：Apple Silicon M4 Pro，macOS 27。
- StarCraft II 装在外置硬盘：`SC2PATH=/Volumes/Backup/Games/StarCraft II`。这是 `copilot/preflight.py` 里的 `MAC.default_root`，环境变量 `SC2PATH` 可覆盖；`copilot` 启动对局前会把它写进环境，burnysc2 因此用同一个目录。
- 地图放 `$SC2PATH/Maps/`。含 Simple64 的 Melee 地图包已下载解压在 `~/Downloads/sc2-map-packs/Melee/`。
- 一切需要游戏运行的步骤先跑 `uv run copilot preflight`；它报 NOT READY 时 spike 以退出码 3 结束，不会启动游戏。
- 不往 `/Applications` 写任何东西。
- 项目暂停：这台 Mac 上的 SC2 5.0.17.98745 没有 bot API，spike 都跑不起来（闸门 G0 BLOCKED）。同一 build 的 Windows 版里有 API 的代码，恢复计划（首选 Intel Mac 上的 Windows 10）见 `docs/progress.md`，装机步骤见 `docs/manual-test.md` 的“Windows 环境准备”。恢复前不要再在这台 Mac 上跑 spike。

## Windows 机器上的事实（2018 款 MacBook Pro，Boot Camp，Windows 10）

详情见 `docs/progress.md` 的“Windows 环境准备”一节。

- SC2 装在 `C:\Program Files (x86)\StarCraft II`（`WINDOWS.default_root`）。`uv run copilot preflight` 为 READY。2026-11-22 的结果：S1、S2、S4、S5、S7 通过，S3 的结论是 (a)。S6 已经移植到 Windows，但要先在系统设置里装中文的“文本到语音转换”（SAPI5 Desktop 语音），否则停在 S6 的 preflight（退出码 3）。
- Steven 跑 spike 时（会启动 SC2，并占用 `.venv\Scripts\copilot.exe`），不要改 `pyproject.toml`，也不要跑会重装项目的 `uv` 命令：uv 会因为 `copilot.exe` 被占用而失败。
- 游戏里的调试文字只能用 ASCII：含中文、`·`、✓ 的字符串整串都不画（S4）。
- 写文件一律显式用 `encoding="utf-8"`：这台 Windows 的默认编码是 cp1252，写中文会抛 `UnicodeEncodeError`（S5 的 `summary.json` 就是这样坏的）。

- Claude 桌面版是打包应用，它启动的命令写进 `%APPDATA%` 和 `%LOCALAPPDATA%` 的文件会被重定向到 `%LOCALAPPDATA%\Packages\Claude_pzs8sxrjxfjjc\LocalCache\`，app 外面看不到。`%TEMP%`、`%USERPROFILE%\.local` 和仓库目录不受影响。工具的安装位置和数据不要放进 `AppData`。
- uv 在 `C:\Users\flash\.local\bin`，它管理的 Python 在 `C:\Users\flash\.local\share\uv\python`（用户环境变量 `UV_PYTHON_INSTALL_DIR`）。在 app 里装或找 Python 前，确认当前 shell 里有这个变量；没有就先 `$env:UV_PYTHON_INSTALL_DIR = "C:\Users\flash\.local\share\uv\python"`，否则 uv 会装进被重定向的 `AppData`。新开的 shell 也要先把 `C:\Users\flash\.local\bin` 加进 `$env:Path`，直到 app 重启。
- 地图包解压在 `C:\Users\flash\Downloads\sc2-map-packs\Melee\`，已复制到 `C:\Program Files (x86)\StarCraft II\Maps\Melee\`。SC2 目录对 `Users` 组是完全控制，往 `Maps\` 放地图不需要管理员。
- bot API 在这台机器上能用：2026-11-22 的端口检查通过，版本 5.0.17.98745，`data_version` `7360F2797C4A59583C27507DFCCC48C6`。Battle.net 装的是中文（zhCN），绕过 Battle.net 启动时游戏按 `Documents\StarCraft II\Variables.txt` 的 `localeidassets` / `localeiddata` 运行。原来是 `enUS`，2026-11-22 按 Steven 的要求改成了 `zhCN`（备份 `Variables.enUS-backup-20261122.txt`）。约 3.6 GB 的英文数据已经下载到本地；以后 SC2 打补丁，第一次启动可能又要先下载，这期间端口不开，不要当成 API 坏了。复查用 `runs/port-check/port_check.ps1`（不进 git）。

## 测试时长（Steven 的规定）

- 单个测试不超过 4 分钟墙钟时间，测试要高效，小一点没关系。
  - Steven 2026-11-23 定的是 3 分钟（"单个测试的时间不能超过3分钟"、"尽量把测试弄得小一点也没关系"），2026-11-24 要求写进本文件。
  - 2026-11-27 放宽到 4 分钟："不用非得3分钟，4分钟也能接受，但是我希望我们的测试是效率比较高的那种"。
  - 一个测试 = 一局 autotest、一条 `copilot scenario` 命令、一次 `pytest`（现在约 46 秒）。
- 代码里有上限：`config/default.yaml` 的 `limits.max_wall_s`（240 秒；人族会话在把它从 180 改过来）。超了就离开游戏、放开机器锁、算失败；realtime 的 autotest 每局自动缩短，给上限留出余量。有人玩的局（`play`、sandbox、drill）不限。
- 优先用 `copilot autotest --fast`（一局约 36 秒）和用 debug 摆出来的小场景。新加或改的场景必须在 4 分钟内跑完，太长就拆小或减少试验次数。不要因为上限放宽了就把测试做长；相关的几项尽量合在一次游戏启动里跑（`trials.run_together`）。

## 常用命令

```bash
uv sync                          # 安装依赖（uv 只解析发布超过 7 天的版本）
uv run copilot preflight         # 检查 SC2、硬盘挂载和 Simple64
uv run copilot spike             # 列出 S1–S7
uv run copilot spike s3          # 运行某个 spike，证据写入 runs/spikes/
uv run copilot start            # 菜单：种族（可 random）、电脑种族/难度/打法、地图、build，记在 runs/start-last.json（start.cmd 同）
uv run copilot play             # 对电脑打一局（realtime），赛后打印摘要，证据写入 runs/<时间>/（--race random、--ai-build Rush 等见 README）
uv run copilot builds           # 列出 build（--build KEY；游戏里 !build list / !build KEY / !army NAME）
uv run copilot scenario banelings --compare [--gap 4]   # 闸门 G1 的自动部分（无人值守）
uv run copilot scenario banelings --drill               # 抢回练习（需人工，realtime）
uv run ruff check . && uv run mypy copilot spikes scenarios && uv run pytest
```

## 第 13 节：Claude Code 执行守则与未决问题（原样摘自 `docs/design.md`）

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
