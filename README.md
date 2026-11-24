# SC2 Copilot

本地运行的星际争霸 II 副驾驶。你和 bot 同时控制同一方：

- **微操**：bot 只在需要时短暂接管单个兵（躲技能、躲毒爆、闪烁、残血后撤），你一下命令就交还。
- **运营**：自动补农民、补人口、修理、星空加速、注卵，在基地之间分农民。
- **教练**：用普通话语音提醒运营，跟着一套 build order 报下一步。

只在 python-sc2（burnysc2）启动的本地对电脑局里运行，所有状态和指令都走 Blizzard 官方 bot API；不读内存、不模拟键鼠、不连 Battle.net。人族、神族、虫族都能玩。完整设计见 [`docs/design.md`](docs/design.md)，进度和与设计的偏差见 [`docs/progress.md`](docs/progress.md)。

项目在 Windows 10 上运行（2018 款 Intel MacBook Pro，Boot Camp）。Mac 版的 StarCraft II 5.0.17 开不了 bot API，在 Apple Silicon Mac 上跑不起来，见 [`docs/progress.md`](docs/progress.md) 的闸门 G0。

## 1. 准备（只做一次）

完整的装机步骤（Boot Camp、Battle.net、uv、Claude Code）在 [`docs/manual-test.md`](docs/manual-test.md) 的“Windows 环境准备”。简要：

1. 用 Battle.net 安装 StarCraft II（免费版就行），装在默认位置 `C:\Program Files (x86)\StarCraft II`。从 Battle.net 启动一次，进到主菜单再退出。装在别处时，设环境变量 `SC2PATH` 指向那个目录。
2. 放地图：下载 Blizzard 的 [Melee 地图包](https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip)，解压密码 `iagreetotheeula`（输入这个密码即表示同意 Blizzard 的 [AI and Machine Learning License](https://blzdistsc2-a.akamaihd.net/AI_AND_MACHINE_LEARNING_LICENSE.html)）。放好后要能看到 `C:\Program Files (x86)\StarCraft II\Maps\Melee\Simple64.SC2Map`。更多地图见第 6 节。
3. 安装 [uv](https://docs.astral.sh/uv/)：`powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`。Python 3.12 由 uv 自动准备。在 Claude 桌面版里运行时，先设用户环境变量 `UV_PYTHON_INSTALL_DIR=C:\Users\<你>\.local\share\uv\python`（桌面版会重定向写进 `AppData` 的文件，原因见 [`CLAUDE.md`](CLAUDE.md)）。
4. 取代码、装依赖：

   ```powershell
   git clone https://github.com/kouxing2000/sc2_assist.git
   cd sc2_assist
   uv sync
   ```

   `pyproject.toml` 里设置了 `exclude-newer = "7 days"`：uv 只选用发布超过 7 天的版本。
5. 检查环境：`uv run copilot preflight`，最后一行应是 `result: READY`。不是的话，按它打印的 `fix:` 处理。
6. 中文语音：设置 → 时间和语言 → 语言 → 添加“中文（简体）”，勾选“文本到语音转换”（见 [`docs/manual-test.md`](docs/manual-test.md) 的 Windows 准备第 9 步）。教练用找到的第一个中文语音说话（例如 Microsoft Huihui）。

## 2. 开一局：双击 `start.cmd`

仓库根目录的 [`start.cmd`](start.cmd) 打开一个菜单，一项一项问你，每一项都有默认值，直接回车就是默认：

1. **你的种族**：terran / protoss / zerg / random（random：游戏开始时由 SC2 随机给）
2. **电脑的种族**：terran / protoss / zerg / random
3. **难度**：VeryEasy、Easy、Medium、MediumHard、Hard、Harder、VeryHard，以及作弊的 CheatVision（全图视野）、CheatMoney（额外收入）、CheatInsane（两样都有，还更快）
4. **电脑的打法**：RandomBuild（电脑自己挑）、Rush（早期压制）、Timing（时间点进攻）、Power（大部队强攻）、Macro（先发展经济）、Air（空军）
5. **地图**：`Maps` 里实际装了的地图，带编号
6. **教练的 build**：这个对阵的默认 build、你这个种族的其他 build（和 `uv run copilot builds` 列的一样），或 none（不跟 build，教练照样提醒补人口、空闲农民等）。选 random 种族时只能选默认或 none，因为开局前还不知道是哪个种族。

可以输入编号，也可以输入名字；`q` 退出。选择会记在 `runs\start-last.json`，下次打开先显示上一局的设置，**回车一下就按上一局再开一局**，输入 `c` 重新选。开局前会打印等价的命令（`Same as: uv run copilot play ...`），记下来可以直接用。对局结束后窗口不会自动关，方便看赛后摘要。

想固定到桌面或任务栏：右键 `start.cmd` → 发送到 → 桌面快捷方式。在 PowerShell 里也可以：

```powershell
uv run copilot start
```

同一台机器同一时间只能开一局：另一局还在跑时，命令以退出码 4 结束，不会启动游戏（锁文件 `C:\Users\<你>\.sc2-copilot-game.lock`）。

## 3. `copilot play`：用命令行开局

菜单最后执行的就是它。不写的参数取 [`config/default.yaml`](config/default.yaml) 里的值。

| 参数 | 可选值 | 默认 |
| --- | --- | --- |
| `--race` | `terran` `protoss` `zerg` `random` | `terran` |
| `--vs` | `terran` `protoss` `zerg` `random` | `zerg` |
| `--difficulty` | `VeryEasy` `Easy` `Medium` `MediumHard` `Hard` `Harder` `VeryHard` `CheatVision` `CheatMoney` `CheatInsane` | `Medium` |
| `--ai-build` | `RandomBuild` `Rush` `Timing` `Power` `Macro` `Air` | `RandomBuild` |
| `--map` | `Maps` 里任意一张地图的文件名（不带 `.SC2Map`） | `Simple64` |
| `--build` | `uv run copilot builds` 列出的 key、一个 build 文件，或 `none` | 这个对阵的默认 build |
| `--config` | 一个 YAML 文件，只写要改的键，合并到 `config/default.yaml` 上 | 无 |

```powershell
uv run copilot play --vs zerg --difficulty Medium                    # 人族打虫族（默认 build 3rax）
uv run copilot play --race protoss --vs terran --difficulty Hard --ai-build Rush
uv run copilot play --race random --vs random --map Flat64           # 双方都随机；赛后摘要里写着你拿到的种族
uv run copilot play --race zerg --vs protoss --build roach           # 指定 build
uv run copilot play --build none                                     # 不跟 build
uv run copilot builds                                                # 列出所有 build 和每个对阵的默认
```

`--race random` 时 SC2 在开局那一刻给出种族，副驾这时才装上那个种族的设置和 build，终端会打印 `[copilot] random race: SC2 gave you zerg; build: pool`。

## 4. 游戏里

- **鼠标侧键**：前侧键（mouse5）开关整个副驾，后侧键（mouse4）静音。热键在 [`config/default.yaml`](config/default.yaml) 的 `hotkeys:` 里改，可以换成键盘键（f1–f24、a–z、0–9）。`uv run copilot keytest` 显示每个键被认成什么名字。
- **聊天命令**：在游戏聊天框里输入（只认以 `!` 开头的消息，见 [`copilot/control/chat.py`](copilot/control/chat.py)）：

  | 命令 | 作用 |
  | --- | --- |
  | `!on` / `!off` | 打开 / 关掉整个副驾（总开关） |
  | `!dodge on\|off` | 躲技能（effect_dodge） |
  | `!split on\|off` | 躲毒爆时拉散（baneling_split） |
  | `!retreat on\|off` | 残血后撤（low_hp_retreat） |
  | `!blink on\|off` | 追猎闪回（blink_back，神族） |
  | `!join on\|off` | 附近闲着的部队加入战斗（auto_join） |
  | `!voice on\|off` | 语音（静音） |
  | `!coach on\|off` | 教练的提醒；语音本身不关 |
  | `!group on\|off` | 自动把全部部队编进 1 队（auto_group） |
  | `!build list` / `!build KEY` / `!build off` | 列出 build、换 build、不跟 build |
  | `!army list` / `!army NAME` | 列出 / 切换当前 build 的兵种配比 |
  | `!work off\|remind\|auto` | 空闲农民去采矿（idle_worker）：关 / 只提醒 / 自动做 |
  | `!repair off\|remind\|auto` | 自动修理（auto_repair，人族） |
  | `!supply off\|remind\|auto` | 补人口（auto_supply） |
  | `!scv off\|remind\|auto` | 补农民（auto_worker） |
  | `!gas off\|remind\|auto` | 气矿造好就派 3 个农民去采（auto_gas，三个种族都有） |
  | `!status` | 说出当前各个开关的状态 |

  种族自己的词：神族 `!chrono`（星空加速）、`!probe`、`!pylon`；虫族 `!inject`（注卵）、`!drone`、`!overlord`，用法同 `!work`，例如 `!chrono off`。
- **画面**：被副驾接管的单位有彩色圆圈和标签（例如 `AI-dodge`、`AI-split`）；屏幕左上角一行显示副驾状态，下面是 build 的下一步。build 的下一步也会用中文发到队伍聊天里。

## 5. 每局的记录

每局的证据写在 `runs\<时间>\`（`runs\` 不进 git）：

- `summary.json`：赛后摘要（每个行为接管了几次、被你抢回的比例、卡人口的时间、build 走到哪一步、你玩的种族），结束时也打印在终端里。
- `replay.SC2Replay`：录像，可以用 StarCraft II 打开（游戏版本要和录的时候相同）。出错或按 Ctrl+C 中断时没有。
- `events.jsonl`：逐条事件（接管、交还、语音、指令回声）。
- `config.snapshot.yaml`：这局用的配置。

`runs\start-last.json` 是菜单记住的上一局设置，删掉就回到默认。

## 6. 加地图

burnysc2 只在两层里找地图：`Maps\<名字>.SC2Map` 和 `Maps\<文件夹>\<名字>.SC2Map`。放得更深的找不到，菜单会提示哪些文件太深。现在装的是 Melee 测试图：Simple64/96/128、Flat32/48/64/96/128、Empty128。

1. 把 `.SC2Map` 文件放进 `C:\Program Files (x86)\StarCraft II\Maps\` 下的一个文件夹（这个目录对 `Users` 组可写，不用管理员）。
2. 重新打开 `start.cmd`，新地图就在列表里；命令行用 `--map 文件名`（不带 `.SC2Map`）。

Blizzard 的天梯地图包（Ladder 2017–2019，每个 8–34 MB）的下载和解压步骤见 [`docs/manual-test.md`](docs/manual-test.md) 的“天梯地图包”。副驾是按 1v1 写的，地图选两人图。

## 7. 测试和开发

无人值守的整局测试和场景测试（结果在 `runs\autotest\...`、`runs\scenario-...`）：

```powershell
uv run copilot autotest --race terran --vs zerg,terran,protoss --fast   # 副驾自己打，检查每局摘要
uv run copilot autotest --race random --vs zerg --ai-build Rush --fast   # 随机种族、电脑 Rush
uv run copilot scenario banelings --compare     # 10 个陆战队对 4 个毒爆，拉散开 / 关各 5 次（闸门 G1）
uv run copilot scenario banelings --drill       # realtime 练习：在你的基地外练抢回（需人工）
uv run copilot scenario storm --trials 5        # 敌方闪电风暴，effect_dodge 躲开
uv run copilot scenario macro                   # 空闲农民、自动补给站、自动修理
uv run copilot scenario sandbox                 # realtime，一开局就有一支部队给你打
uv run copilot spike                            # Phase 0 的 spike S1–S7（需人工的步骤见 docs/manual-test.md）
```

提交前的检查（测试不启动 StarCraft II：`tests/conftest.py` 会让任何启动游戏的测试直接失败）：

```powershell
uv run ruff check .
uv run mypy copilot spikes scenarios
uv run pytest
```

退出码：`0` 正常；`1` 对局出错或检查没过；`2` 配置或参数有错（没有启动游戏）；`3` 环境缺东西（preflight NOT READY，没有启动游戏）；`4` 另一局正在跑。
