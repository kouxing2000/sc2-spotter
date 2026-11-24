# SC2 Copilot

在 Mac 上本地运行的星际争霸 II 副驾驶：人和 bot 同时控制同一方，bot 只在触发条件出现时短暂接管单个兵做微操，人一下命令就交还；另外用中文语音提示运营。只用于 python-sc2 启动的本地对电脑局，所有状态和指令都走 Blizzard 官方 bot API。完整设计见 [`docs/design.md`](docs/design.md)。

**当前阶段：Phase 2（其余微操行为、控制面、自动运营）代码已完成，等闸门 G2 的人工部分。** Phase 1 的闸门 G1 在 2026-11-22 通过。 已有 `copilot preflight`、`play`、`scenario banelings` 和七个 spike（S1–S7）。进度见 [`docs/progress.md`](docs/progress.md)。

**已暂停（2026-11-21）。** 这台 Mac 上的 StarCraft II 5.0.17 开不了 bot API，闸门 G0 是 BLOCKED。同一 build 的 Windows 版里有 API 的代码，计划在一台 Intel Mac 上用 Boot Camp 装 Windows 10 继续：装机步骤见 [`docs/manual-test.md`](docs/manual-test.md) 的“Windows 环境准备”，证据和恢复计划见 [`docs/progress.md`](docs/progress.md)。

## 1. 安装 StarCraft II（外置硬盘）

1. 安装 Battle.net 客户端并登录，安装 StarCraft II（免费版即可）。
2. 安装位置选外置硬盘上的 `/Volumes/Backup/Games`，让游戏装到 `/Volumes/Backup/Games/StarCraft II`。
3. 从 Battle.net 启动一次游戏，进入主菜单后退出（让安装和更新完成）。
4. 装到别的路径时，在 shell 里设置 `export SC2PATH="/实际/路径/StarCraft II"`；不设置时默认 `/Volumes/Backup/Games/StarCraft II`。

外置硬盘没插上时，preflight 会直接报 “external drive 'Backup' is not mounted”。

## 2. 放地图

含 `Simple64` 的 Melee 地图包已下载并解压在 `~/Downloads/sc2-map-packs/Melee/`。游戏装好后执行：

```bash
mkdir -p "/Volumes/Backup/Games/StarCraft II/Maps"
cp -R ~/Downloads/sc2-map-packs/Melee "/Volumes/Backup/Games/StarCraft II/Maps/"
```

地图包来源：<https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip>，解压密码 `iagreetotheeula`（即同意 Blizzard 的 AI and Machine Learning License）。

## 3. 安装依赖

需要 [uv](https://docs.astral.sh/uv/)。Python 3.12 由 uv 自动准备。

```bash
uv sync
```

`pyproject.toml` 里设置了 `exclude-newer = "7 days"`：uv 只会选用发布超过 7 天的版本。

## 4. 检查环境

```bash
uv run copilot preflight
```

依次检查：硬盘已挂载 → `StarCraft II` 目录存在 → `Versions/Base*/SC2.app` 可执行 → `Maps/` 存在 → 找到 `Simple64.SC2Map`。遇到第一个问题就停下，并打印修复办法。全部通过时显示 `result: READY`。

## 5. 运行 spike

```bash
uv run copilot spike        # 列出 S1–S7
uv run copilot spike s1     # 运行其中一个
```

| Spike | 内容 | 需要人吗 |
| --- | --- | --- |
| `s1` | 环境：人族 bot 对电脑（Easy），realtime，60 秒，每 5 秒打印人口和资源 | 否 |
| `s2` | 共控：人正常操作，之后 bot 每 3 秒移动一个农民，检查选中和编队 | 是 |
| `s3` | 人类动作可见性：按提示下命令，记录 `actions` 和 `is_selected` | 是 |
| `s4` | 游戏内标注：圆圈、世界文字、屏幕文字（含中文） | 看一眼 |
| `s5` | 聊天：在游戏里输入 `!test` | 是 |
| `s6` | 热键与语音：F13–F16、鼠标侧键、`say -v Tingting` | 是 |
| `s7` | 性能：空载 `on_step` 的频率和耗时（game_step 4/2/1） | 否 |

需要人的步骤见 [`docs/manual-test.md`](docs/manual-test.md)；结果填进 [`docs/spike-results.md`](docs/spike-results.md)。

每次运行把证据写到 `runs/spikes/<id>-<时间>/`：`meta.json`（版本、架构）、`events.jsonl`（逐条事件）、`summary.json`（结论和数字），对局正常结束时还有 `replay.SC2Replay`（出错或按 Ctrl+C 中断时没有）。`runs/` 不进 git。

退出码：`0` 运行完成且结论不是 FAIL；`1` 对局出错或结论为 FAIL；`3` 环境缺东西（没有启动游戏）。

## 6. 运行副驾

```bash
uv run copilot play --vs zerg --difficulty Medium      # 对电脑打一局（realtime），结束时打印摘要
uv run copilot scenario banelings --compare            # 10 个陆战队对 4 个毒爆，拉散开 / 关各 5 次（闸门 G1）
uv run copilot scenario banelings --compare --gap 6    # 毒爆从 6 格外冲来（默认 4）
uv run copilot scenario banelings --drill              # realtime 练习：在你的基地外练抢回
uv run copilot scenario storm --trials 5               # 敌方闪电风暴，effect_dodge 4 帧内躲
uv run copilot scenario lowhp --trials 5               # 残血陆战队后撤（low_hp_retreat）
uv run copilot scenario blink --trials 5               # 残血追猎闪回（blink_back，神族）
uv run copilot scenario macro                          # 空闲农民、自动补给站、自动修理
```

游戏里：鼠标前侧键（mouse5）开关副驾，后侧键（mouse4）静音；聊天命令 `!on`、`!off`、`!split off`、`!supply remind`、`!status` 等见 [`docs/manual-test.md`](docs/manual-test.md)。

配置在 [`config/default.yaml`](config/default.yaml)，`--config my.yaml` 只需写要改的键。每局的证据在 `runs/<时间>/`：`events.jsonl`、`summary.json`、`config.snapshot.yaml`、`replay.SC2Replay`。

## 7. 权限（S6 和之后的热键）

`s6` 用 pynput 监听全局按键和鼠标。在「系统设置 → 隐私与安全性」里，把运行命令的终端 App（Terminal、iTerm 等）同时加入「辅助功能」和「输入监控」，然后退出并重新打开终端。缺权限时 `s6` 在启动游戏前以退出码 3 结束，并说明要开哪一项。

## 8. 开发检查

```bash
uv run ruff check .
uv run mypy copilot spikes scenarios
uv run pytest
```

测试不需要 StarCraft II：preflight 用假的安装目录测试，另有一项测试确认每个 spike 在缺少游戏时以退出码 3 结束、不创建运行目录。
