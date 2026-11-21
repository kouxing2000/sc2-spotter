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

**闸门 G0**：还没开始。StarCraft II 仍在下载，S1–S7 都没运行过。目前只验证了：七个 spike 在缺少游戏时都以退出码 3 结束、不启动游戏；preflight 和 burnysc2 在同一个假安装目录上找到同一张 Simple64；S3 的 a/b/c 判定逻辑有单元测试。

**已知问题**

- preflight 分不清下载完成和下载中途。2026-11-20 下载进行时，`Versions/Base98745/SC2.app/Contents/MacOS/SC2` 已经存在（目录约 9.1 GB），所以放好地图后 preflight 可能在下载完成前就显示 READY。以 Battle.net 显示安装完成为准。
- StarCraft II 5.0.17.98745 的 Mac 可执行文件只有 x86_64（`lipo -archs`），在 M4 Pro 上经 Rosetta 2 运行；本机 Rosetta 可用（`arch -x86_64 /usr/bin/true` 退出码 0）。
  - 苹果说 macOS 27 是完整支持 Rosetta 的最后一版。从 macOS 28（预计 2027 年秋）起，Rosetta 只保留给“部分老旧、不再维护的游戏”，StarCraft II 是否在内未知。
  - 升级到 macOS 28 之前，先确认 Blizzard 是否发布了 Apple silicon 原生版。
- spike 的游戏内逻辑（S1–S7 的 `spike_step`）没有在真实对局里跑过，第一次运行可能暴露 API 用法错误；出错时看对应运行目录里的 `events.jsonl`。
- S6 的键盘监听在 macOS 上能否稳定运行，要等实测：pynput 在后台线程处理按键，部分 macOS 版本上出现过兼容问题。
- 依赖设了上限：burnysc2 `<7.4`（preflight 照搬了 7.3 的路径和地图查找逻辑），pynput `<1.9`（S6 覆盖了它的私有方法）。升级前先核对这两处。
