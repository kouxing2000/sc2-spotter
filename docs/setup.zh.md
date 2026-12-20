# 安装

[English](setup.md) | **中文**

完整的安装步骤，每台机器做一次。简要版见 README 的[快速开始](../README.zh.md#快速开始)。

陪练在 Windows 上运行，在 Windows 10 上测试过。Mac 版的 StarCraft II 5.0.17 开不了 bot API，陪练在 macOS 上跑不起来；Intel 处理器的 Mac 可以用 Boot Camp 装 Windows 来跑。

## 1. StarCraft II

用 Battle.net 安装 StarCraft II（免费版就行），装在默认位置 `C:\Program Files (x86)\StarCraft II`。从 Battle.net 启动一次，进到主菜单再退出。

- 装在别处时，设环境变量 `SC2PATH` 指向那个目录。
- 陪练绕过 Battle.net 启动游戏，游戏按 `Documents\StarCraft II\Variables.txt` 里的语言（`localeidassets`、`localeiddata`）运行。那个语言的游戏数据还没下载时，第一次启动会先弹出“Preparing game data”下载（英文约 3.6 GB），下完 bot API 才开。SC2 打补丁以后也可能再来一次。

## 2. 地图

下载 Blizzard 的 [Melee 地图包](https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip)，解压密码 `iagreetotheeula`（输入这个密码即表示同意 Blizzard 的 [AI and Machine Learning License](https://blzdistsc2-a.akamaihd.net/AI_AND_MACHINE_LEARNING_LICENSE.html)）。

Windows 的“全部解压缩”会多套一层（`Melee\Melee\`）：把里面那个直接装着 `Simple64.SC2Map` 的 `Melee` 文件夹放进 `C:\Program Files (x86)\StarCraft II\Maps\`（没有 `Maps` 就新建一个）。放好后要能看到 `C:\Program Files (x86)\StarCraft II\Maps\Melee\Simple64.SC2Map`。更多地图见下面的[加地图](#加地图)。

## 3. uv

安装 [uv](https://docs.astral.sh/uv/)，然后新开一个 PowerShell 窗口：

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Python 3.12 由 uv 自动准备。

如果你的命令行跑在一个打包的 Windows 应用里（MSIX 应用，例如 Claude 桌面版），它写进 `AppData` 的文件会被重定向到应用自己的目录，应用外面看不到。先把用户环境变量 `UV_PYTHON_INSTALL_DIR` 设到 `AppData` 以外的目录（例如 `C:\Users\<你>\.local\share\uv\python`）。

## 4. 代码

```powershell
git clone https://github.com/kouxing2000/sc2_assist.git
cd sc2_assist
uv sync
```

`pyproject.toml` 里设置了 `exclude-newer = "7 days"`：uv 只选用发布超过 7 天的版本。

## 5. 检查环境

```powershell
uv run copilot preflight
```

最后一行应是 `result: READY`。不是的话，按它打印的 `fix:` 处理。

倒数第二行 `ids:` 是 burnysc2 的 id 和游戏自己的 `stableid.json` 比的结果：

- `[warn]`：有 id 变了，但陪练没用到；
- `[FAIL]`：陪练用到的 id 变了（这时不开局）；
- `[skip]`：还没有这个文件（游戏启动一次就有）。

## 6. 语音

- **中文**：设置 → 时间和语言 → 语言 → 添加“中文（简体）”，勾选“文本到语音转换”（不想换掉 Windows 的显示语言，就取消勾选“设置为我的 Windows 显示语言”）。教练用找到的第一个中文语音说话（例如 Microsoft Huihui）。
- **英文**：用 Windows 自带的英文语音（Microsoft David）。没装英文语音时，英文的局照样说中文，并提示一句。

语言在开局窗口里选（标签页右边的 语言 中文 | English），命令行是 `--lang zh|en`。窗口第一次打开时用 Windows 的显示语言；`copilot play` 不带 `--lang` 时用配置里的语言（`game.language`，中文）。

## 7. 桌面快捷方式

在仓库目录里运行一次：

```powershell
uv run copilot gui --shortcut
```

桌面上会多一个 “SC2 Spotter” 快捷方式（图标是陪练的：星际争霸 II 的图标改成金色，右下角一个绿底耳机圆章；或者你自己的 [`images\icon.png`](../images/README.md)）。双击它打开开局窗口，不会出现黑色的命令行窗口；可以拖到任务栏或开始菜单固定。它运行的是 `uvw.exe run --directory <仓库> pythonw -m copilot.main gui`（uv 自带的无窗口版本）；仓库换了位置就再运行一次上面那条。2026-12-20 以前这个快捷方式叫 “SC2 Copilot”：桌面上有打开这个仓库窗口的旧快捷方式，这条命令会把它删掉，只留新的。

快捷方式不能直接用 PNG，这条命令会把图标（`icon.png`，或者陪练的）写成 `runs\copilot-icon.ico`。换了 `icon.png` 就再运行一次。Windows 资源管理器会缓存快捷方式的图标：桌面上还是旧图的话，运行 `ie4uinit.exe -show`，或者注销再登录。

窗口怎么用：[usage.zh.md](usage.zh.md#开局窗口)。

## 加地图

burnysc2 只在两层里找地图：`Maps\<名字>.SC2Map` 和 `Maps\<文件夹>\<名字>.SC2Map`。放得更深的找不到，开局窗口的地图列表里也没有。Melee 包里是测试图：Simple64/96/128、Flat32/48/64/96/128、Empty128。

1. 把 `.SC2Map` 文件放进 `C:\Program Files (x86)\StarCraft II\Maps\` 下的一个文件夹（这个目录对 `Users` 组可写，不用管理员）。
2. 重新打开开局窗口，新地图就在列表里；命令行用 `--map 文件名`（不带 `.SC2Map`）。

**天梯地图包**：Blizzard 2017–2019 年的天梯图，每个包 8–34 MB（`Ladder2017Season1.zip` 到 `Ladder2019Season3.zip`，列在 [Blizzard/s2client-proto](https://github.com/Blizzard/s2client-proto#map-packs) 的 “Map packs” 下），地址是 `https://blzdistsc2-a.akamaihd.net/MapPacks/<文件>`。用同一个密码解压进 `Maps\`，检查地图正好在 `Maps` 下一层文件夹里（多套了一层就把里面的文件夹挪上来）。陪练是按 1v1 写的，地图选两人图。

## 队伍图

```powershell
uv run copilot maps make-team Flat64 2v2
```

复制 Flat64，在它的地图脚本里把 1、2 号玩家设成盟友（共享视野）、3、4 号设成盟友、两队互为敌人，写到 `Maps\Teams\Pinned\Flat64_2v2.SC2Map`（原图不动）。每局用它的一份副本开局，副本里写好了每家随机抽的出生点，所以队伍图放在 `Pinned` 里，burnysc2 不去那里找。2026-12-17 以前做的队伍图直接放在 `Maps\Teams`：它们的脚本会挪玩家，这个版本的陪练不读（以前的陪练还在用）。

- 陪练可以在上面打 2v2（`--mode 2v2`，见 [usage.zh.md](usage.zh.md#2v2)）；开局窗口里用 + 加到 2v2 就是它。
- spike S8 也用它：`uv run python -m spikes.s8_teams --map Flat64_2v2`。
- 加 `--teammate` 生成队友版 `Maps\Teams\Pinned\Flat64_2v2_teammate.SC2Map`，给陪练的 2v2 队友用（play、simtest、autotest 的 `--teammate`，见 [usage.zh.md](usage.zh.md#2v2)）。它的脚本还把 2 号的控制和花钱单向交给 1 号、让 2 号能花 1 号的钱（队友只花超过 `teammate.borrow_above` 的）、不让 2 号自己的电脑 AI 打也不让它派探机采气、让你选不上 2 号的单位，并把 2 号的钱告诉陪练（两个看不见的 2 号标记单位）。更新里改了这些时（最近一次 2026-12-14）要重新生成队友图。电脑盟友在这张图上不会打，队友也只在这种图上打。
- 2v3、2v4、3v3：`uv run copilot maps make-team 图名 2v3`（或 `2v4`、`3v3`、`3v3 --teammate`；2v3、2v4 的图总是队友图），要有 6 个或 8 个出生点的图（2v4 要 8 个）。三种都默认用 Slowdive（一张 4v4 天梯图）。Melee 包和暴雪能下载的天梯地图包（都是 1v1 图）里都没有这样的图，这个项目也不带地图。开发时用的是 Battle.net 缓存里的 3v3、4v4 天梯图：在 Battle.net 里开多人房间时，它把地图下载到缓存（`C:\ProgramData\Blizzard Entertainment\Battle.net\Cache`，文件名是哈希、扩展名 `.s2ma`），从那里复制到 `Maps\`、改成 `.SC2Map`；项目里没有做这件事的工具。4v4 还不能打。
- `uv run copilot maps make-team Flat64 1v3`（或 `1v2`）：你是 1 号，一个人对其他人，他们互为盟友。2026-12-15 在这台电脑上给 Flat64 和有 2v2 版本的 8 张四人图都做了。
