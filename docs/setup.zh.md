# 安装

[English](setup.md) | **中文**

星际陪练怎么装、怎么更新、怎么卸载，出了问题怎么办。简要版见 README 的[快速开始](../README.zh.md#快速开始)。

- [需要什么](#需要什么)
- [一行命令安装](#一行命令安装) · [更新](#更新) · [手动安装](#手动安装)
- [地图](#地图) · [星际2装在别的文件夹](#星际2装在别的文件夹) · [语音](#语音) · [你自己的设置](#你自己的设置) · [桌面快捷方式](#桌面快捷方式)
- [国内网络](#国内网络) · [杀毒软件和 SmartScreen](#杀毒软件和-smartscreen) · [卸载](#卸载) · [常见问题](#常见问题)

## 需要什么

- **Windows 10**，陪练在它上面开发和测试。Windows 11 应该也行，但还没测试过。两者都自带 Windows PowerShell 5.1，安装程序就在它里面运行。Mac 版的 StarCraft II 5.0.17 开不了 bot API，陪练在 macOS 上跑不起来；Intel 处理器的 Mac 可以用 Boot Camp 装 Windows 来跑。
- **StarCraft II**：用 Battle.net 安装（免费版就行）。从 Battle.net 启动一次，进到主菜单再退出：这样 Battle.net 会记下游戏装在哪里，陪练从那里找到它（见[星际2装在别的文件夹](#星际2装在别的文件夹)）。
- 安装时要联网。打游戏本身是离线的。

不需要 Git、Python，也不需要管理员权限：安装程序会装上 uv，uv 会装上 Python 3.12。

陪练绕过 Battle.net 启动游戏，游戏按 `Documents\StarCraft II\Variables.txt` 里的语言（`localeidassets`、`localeiddata`）运行。那个语言的游戏数据还没下载时，第一次启动会先弹出“Preparing game data”下载（英文约 3.6 GB），下完 bot API 才开。SC2 打补丁以后也可能再来一次。

## 一行命令安装

1. 打开 PowerShell：点开始菜单，输入 `PowerShell`，点 **Windows PowerShell**。不要选“以管理员身份运行”：陪练装在你自己的账户下。
2. 粘贴下面这一行，按回车：

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1 | iex"
   ```

   `irm` 从仓库下载 [`install.ps1`](../install.ps1)，`iex` 运行它；`-ExecutionPolicy ByPass` 让它能运行，又不改 Windows 对脚本的设置。在中国大陆：见[国内网络](#国内网络)。

安装程序一共 7 步，每一步都有一行说明它在做什么，用中文或英文（按 Windows 的显示语言）：

1. **uv**：电脑上已经有 uv 就用它（要 0.9.17 或更新；旧的会用 `uv self update` 自己更新），没有就用 Astral 官方的安装程序装，它把 uv 放在 `%USERPROFILE%\.local\bin`，并把这个文件夹加进 PATH。
2. **下载**：从 GitHub 下载最新发布版的源代码 ZIP（GitHub 的 API 没响应时下载 master）。不用 Git。
3. **安装**到 `%USERPROFILE%\sc2-spotter`。
4. **Python 和依赖包**：`uv sync --no-dev` 装上 Python 3.12 和陪练要用的包，不装开发者的工具。第一次可能要一两分钟。
5. **地图**：没装 Simple64 时，它说明暴雪的 AI and Machine Learning License（人工智能与机器学习许可）并问你。输入 `yes` 表示接受，它就运行 `copilot maps get-melee`（见[地图](#地图)）。输入别的：它显示手动安装地图的步骤，然后停下；想要地图时再运行一次那一行。
6. **检查**：`copilot preflight`。结果不是 READY 时，它把 `fix:` 行再列一遍，然后停下：照着做，再运行一次那一行（已经做完的部分会保留）。
7. **快捷方式和开局窗口**：桌面上放一个 **SC2 Spotter** 快捷方式（见[桌面快捷方式](#桌面快捷方式)），然后打开开局窗口。

网络快时大约 30 秒。出错时它马上停下，打印 `在第 N 步停止：……` 和原因（见[常见问题](#常见问题)）。星际2的文件夹里它只改 `Maps\Melee`（通过 get-melee），PATH 只由 uv 自己的安装程序改。

### 参数

上面那一行不能带参数。要带参数，在 PowerShell 窗口里用这种写法：

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1))) -Dir D:\Games\sc2-spotter
```

或者运行装好的文件夹里自带的那份 `install.ps1`：

```powershell
powershell -ExecutionPolicy ByPass -File "$HOME\sc2-spotter\install.ps1" -NoLaunch
```

| 参数 | 作用 |
| --- | --- |
| `-Dir 文件夹` | 装到这个文件夹，不装到 `%USERPROFILE%\sc2-spotter`；更新这份安装时也要带同样的 `-Dir` |
| `-Ref REF` | 用仓库的某个分支、标签或提交，不用最新发布版，例如 `-Ref master` 装还没发布的改动 |
| `-ZipPath 文件` | 用你下载好的陪练源代码 ZIP（GitHub 的源代码 ZIP），不再下载 |
| `-China` | 用中国大陆的镜像（见[国内网络](#国内网络)） |
| `-AcceptMapLicense` | 你已接受地图包的暴雪 AI and Machine Learning License：不再问 |
| `-NoShortcut` | 不建桌面快捷方式 |
| `-NoLaunch` | 最后不打开开局窗口 |
| `-Lang zh`、`-Lang en` | 它说明文字的语言（默认：Windows 的显示语言） |

### 自己输入命令

这些说明里的命令，比如 `uv run copilot preflight`，都是在陪练文件夹里的 PowerShell 里输入的。一行命令装的，先进到那里：

```powershell
cd $HOME\sc2-spotter
```

你在那里第一次输入 `uv run` 时，还会装上安装程序没装的开发者工具（pytest、mypy、ruff；约 40 MB，只装一次）。这没有坏处。uv 是 `-China` 装上的话，它还不在 PATH 里：见[国内网络](#国内网络)。

## 更新

**用一行命令装的**：再运行一次同样的那一行（中国大陆用带 `-China` 的那一行），装的时候带了 `-Dir` 就带同样的 `-Dir`。先关掉开局窗口和正在打的游戏：陪练正在运行时，安装程序不更新它。它装上最新的发布版：

- 新代码替换旧代码，旧版本有、新版本没有的文件会删掉（文件夹里的 `.install-manifest.txt` 列着安装程序放进去的文件）。
- 你自己的东西都留着，从不覆盖：`runs\`（你的对局记录，还有开局窗口上一次的选择）、`.venv\`、你的图片（`images\*.png`、`images\maps\`）和 `config\user.yaml`。你的改动写在 `config\user.yaml` 里，不要改 `config\default.yaml`：更新会把 `default.yaml` 换掉。
- 然后依赖包、地图检查、preflight 和快捷方式像第一次安装一样再走一遍。

**Git 仓库**：`git pull`，然后 `uv sync --no-dev`（或者 `uv sync`，连开发者工具一起装），再运行一次 `uv run copilot gui --shortcut`：它按新版本的运行方式重建快捷方式。安装程序不碰 Git 仓库的文件夹。

**手动解压的 ZIP**：把新版本解压到一个新文件夹，把 `config\user.yaml`（想留的话还有 `runs\`、`images\`）复制过去，然后在新文件夹里运行 `uv sync --no-dev` 和 `uv run copilot gui --shortcut`。或者改用一行命令安装，以后它自己会更新。

`uv run copilot preflight` 让你更新陪练时（星际2打补丁以后），说的就是这些。每个版本改了什么：[CHANGELOG.md](../CHANGELOG.md)（英文）。

## 手动安装

想自己看着每一步装，或者想要一个能用 `git pull` 更新的 Git 仓库：

1. StarCraft II，见[需要什么](#需要什么)。
2. 在 PowerShell 里装 uv，然后新开一个 PowerShell 窗口，这样才找得到 `uv`：

   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```

3. 取代码，两种办法选一种：
   - **Git**：从 <https://git-scm.com/download/win> 安装 Git for Windows（默认选项就行），新开一个 PowerShell 窗口，然后：

     ```powershell
     git clone https://github.com/kouxing2000/sc2-spotter.git
     cd sc2-spotter
     ```

   - **ZIP**：在 <https://github.com/kouxing2000/sc2-spotter> 点 **Code**，再点 **Download ZIP**（最新的代码），或者在 [Releases](https://github.com/kouxing2000/sc2-spotter/releases) 页面下载某个发布版的 **Source code (zip)**。解压到打算一直放着的地方（桌面快捷方式指向那里），再 `cd` 进装着 `pyproject.toml` 的那个文件夹（Windows 的“全部解压缩”会多套一层）。
4. Python 和依赖包、地图、检查、快捷方式：

   ```powershell
   uv sync --no-dev
   uv run copilot maps get-melee      # 暴雪的地图包，接受它的许可以后才装
   uv run copilot preflight           # 最后一行应是 result: READY
   uv run copilot gui --shortcut      # 桌面上多一个 “SC2 Spotter”
   ```

以后换了文件夹位置，就再运行一次 `uv run copilot gui --shortcut`。做开发（`uv sync --locked`、检查、测试）：见 [CONTRIBUTING.md](../CONTRIBUTING.md)（英文）。

## 地图

### Melee 地图包

陪练用暴雪的 Melee 地图包，星际2的 bot 都用的测试图：Simple64、Simple96、Simple128、Flat32、Flat48、Flat64、Flat96、Flat128 和 Empty128（一共 235 KB）。安装程序会问你装不装；以后随时可以：

```powershell
uv run copilot maps get-melee
```

它显示暴雪的 [AI and Machine Learning License](https://blzdistsc2-a.akamaihd.net/AI_AND_MACHINE_LEARNING_LICENSE.html)，要你输入 `yes`（地图包的 zip 有密码，使用这个密码就表示接受许可）。然后从暴雪下载地图包，把地图放进 `<星际2>\Maps\Melee`。已经装了 Simple64 时什么都不做；不会留下写了一半的 Melee 文件夹。`--accept-license` 不问；`--lang zh|en` 选它说明文字的语言。退出码 0：装好了，或者本来就有；1：没有接受，或者下载失败；3：没找到星际2。

也可以手动装：下载 [Melee.zip](https://blzdistsc2-a.akamaihd.net/MapPacks/Melee.zip)，用密码 `iagreetotheeula` 解压（输入这个密码即表示接受许可）。Windows 的“全部解压缩”会多套一层（`Melee\Melee\`）：把里面那个直接装着 `Simple64.SC2Map` 的 `Melee` 文件夹放进 `C:\Program Files (x86)\StarCraft II\Maps\`（没有 `Maps` 就新建一个）。放好后要能看到 `C:\Program Files (x86)\StarCraft II\Maps\Melee\Simple64.SC2Map`。

### 加地图

burnysc2 只在两层里找地图：`Maps\<名字>.SC2Map` 和 `Maps\<文件夹>\<名字>.SC2Map`。放得更深的找不到，开局窗口的地图列表里也没有。

1. 把 `.SC2Map` 文件放进 `C:\Program Files (x86)\StarCraft II\Maps\` 下的一个文件夹（这个目录对 `Users` 组可写，不用管理员）。
2. 重新打开开局窗口，新地图就在列表里；命令行用 `--map 文件名`（不带 `.SC2Map`）。

**天梯地图包**：Blizzard 2017–2019 年的天梯图，每个包 8–34 MB（`Ladder2017Season1.zip` 到 `Ladder2019Season3.zip`，列在 [Blizzard/s2client-proto](https://github.com/Blizzard/s2client-proto#map-packs) 的 “Map packs” 下），地址是 `https://blzdistsc2-a.akamaihd.net/MapPacks/<文件>`。用同一个密码解压进 `Maps\`，检查地图正好在 `Maps` 下一层文件夹里（多套了一层就把里面的文件夹挪上来）。陪练是按 1v1 写的，地图选两人图。

### 队伍图

```powershell
uv run copilot maps make-team Flat64 2v2
```

复制 Flat64，在它的地图脚本里把 1、2 号玩家设成盟友（共享视野）、3、4 号设成盟友、两队互为敌人，写到 `Maps\Teams\Pinned\Flat64_2v2.SC2Map`（原图不动）。每局用它的一份副本开局，副本里写好了每家随机抽的出生点，所以队伍图放在 `Pinned` 里，burnysc2 不去那里找。直接放在 `Maps\Teams` 里的队伍图（旧版本做的，脚本会挪玩家）陪练不读。

- 陪练可以在上面打 2v2（`--mode 2v2`，见 [usage.zh.md](usage.zh.md#2v2)）；开局窗口里用 + 加到 2v2 就是它。
- 加 `--teammate` 生成队友版 `Maps\Teams\Pinned\Flat64_2v2_teammate.SC2Map`，给陪练的 2v2 队友用（`play` 的 `--teammate`，见 [usage.zh.md](usage.zh.md#2v2)）。它的脚本还把 2 号的控制和花钱单向交给 1 号、让 2 号能花 1 号的钱（队友只花超过 `teammate.borrow_above` 的）、不让 2 号自己的电脑 AI 打也不让它派探机采气、让你选不上 2 号的单位，并把 2 号的钱告诉陪练（两个看不见的 2 号标记单位）。更新里改了这些时要重新生成队友图。电脑盟友在这张图上不会打，队友也只在这种图上打。
- 2v3、2v4、3v3：`uv run copilot maps make-team 图名 2v3`（或 `2v4`、`3v3`、`3v3 --teammate`；2v3、2v4 的图总是队友图），要有 6 个或 8 个出生点的图（2v4 要 8 个）。三种都默认用 Slowdive（一张 4v4 天梯图）。Melee 包和暴雪能下载的天梯地图包（都是 1v1 图）里都没有这样的图，这个项目也不带地图。开发时用的是 Battle.net 缓存里的 3v3、4v4 天梯图：在 Battle.net 里开多人房间时，它把地图下载到缓存（`C:\ProgramData\Blizzard Entertainment\Battle.net\Cache`，文件名是哈希、扩展名 `.s2ma`），从那里复制到 `Maps\`、改成 `.SC2Map`；项目里没有做这件事的工具。4v4 还不能打。
- `uv run copilot maps make-team Flat64 1v3`（或 `1v2`）：你是 1 号，一个人对其他人，他们互为盟友。

## 星际2装在别的文件夹

陪练按这个顺序找 StarCraft II，用找到的第一个：

1. 环境变量 `SC2PATH` 里的文件夹，设了的话；
2. `C:\Program Files (x86)\StarCraft II`，Battle.net 的默认位置；
3. Battle.net 记在 `Documents\StarCraft II\ExecuteInfo.txt` 里的文件夹（“文档”文件夹挪了位置或者在 OneDrive 上也找得到）。游戏启动过一次，这个文件就有了。

所以装在别的盘上的游戏，从 Battle.net 启动过一次就找得到。`uv run copilot preflight` 会说它用的是哪个文件夹、从哪里知道的；开局窗口和 `copilot maps` 用的也是这个文件夹。还是找不到的话，在 PowerShell 里把陪练指向装着 `Versions` 和 `Maps` 的那个文件夹（换成你的文件夹）：

```powershell
setx SC2PATH "D:\Games\StarCraft II"
```

然后新开一个 PowerShell 窗口（开局窗口也重新打开）：已经开着的窗口看不到这个改动。

## 语音

- **中文**：设置 → 时间和语言 → 语言 → 添加“中文（简体）”，勾选“文本到语音转换”（不想换掉 Windows 的显示语言，就取消勾选“设置为我的 Windows 显示语言”）。教练用找到的第一个中文语音说话（例如 Microsoft Huihui）。
- **英文**：用 Windows 自带的英文语音（Microsoft David、Microsoft Zira）。

语言默认是 `auto`（`game.language`）：开局窗口和 `uv run copilot play` 跟着 Windows 的显示语言走，中文 Windows 是中文，其他是英文。开局窗口的开关（标签页右边的 语言 中文 | English；会记住你的选择）、`--lang zh|en`，或者[你自己的设置](#你自己的设置)里的 `language:` 可以换成另一种。没装这局语言的语音时，这局的输出里会说一句，教练改说另一种语言（那种语言有语音的话）；两种都没有时，输出里说教练这局不出声。

## 你自己的设置

你自己的设置写在陪练文件夹里的 `config\user.yaml`。一开始没有这个文件，从示例复制一份：

```powershell
cd $HOME\sc2-spotter
Copy-Item config\user.example.yaml config\user.yaml
notepad config\user.yaml
```

去掉想用的那几行前面的 `#`，只写你要改的。每个设置、它的默认值和作用都在 `config\default.yaml` 里，分节一样；你写的会合并到它上面。例如换掉开关陪练和静音的键：

```yaml
hotkeys:
  master: f13
  mute: f14
```

- 一节下面的行缩进两个空格，和示例一样。
- `uv run copilot play`、开局窗口和它开的游戏、`keytest`、`builds`、`runs` 读它；测试命令（autotest、scenario、simtest、suite）不读。命令行上的 `--config 文件` 再盖在它上面。
- 更新时它会留着：安装程序从不碰它，Git 也忽略它。不要改 `config\default.yaml`：更新会把它换掉。
- 陪练不认识的设置、用不了的值，会让游戏在开局前停下，并说出是哪个文件、哪个键（从桌面快捷方式打开时，显示在一个消息框里）：

  ```text
  config/user.yaml: settings the spotter cannot use:
    hotkeys.mastr: no such setting (a typo? every setting is in config/default.yaml)
  Change or remove these in config/user.yaml.
  ```

## 桌面快捷方式

安装程序会建；手动建的话，在陪练文件夹里运行：

```powershell
uv run copilot gui --shortcut
```

桌面上会多一个 “SC2 Spotter” 快捷方式（图标是陪练的：星际争霸 II 的图标改成金色，右下角一个绿底耳机圆章；或者你自己的 [`images\icon.png`](../images/README.md)）。双击它打开开局窗口，不会出现黑色的命令行窗口；可以拖到任务栏或开始菜单固定。它运行的是 `uvw.exe run --no-dev --directory <陪练文件夹> pythonw -m copilot.main gui`（uvw 是 uv 自带的无窗口版本）。文件夹换了位置就再运行一次上面那条。桌面上打开这个文件夹窗口的旧快捷方式 “SC2 Copilot” 会被这条命令删掉，只留新的。

快捷方式不能直接用 PNG，这条命令会把图标（`icon.png`，或者陪练的）写成 `runs\copilot-icon.ico`。换了 `icon.png` 就再运行一次。Windows 资源管理器会缓存快捷方式的图标：桌面上还是旧图的话，运行 `ie4uinit.exe -show`，或者注销再登录。

窗口打不开时，会弹一个消息框说原因（见[常见问题](#常见问题)）。窗口怎么用：[usage.zh.md](usage.zh.md#开局窗口)。

## 国内网络

在中国大陆，GitHub 以及 uv、Python、PyPI 的默认服务器经常很慢或者连不上。`-China` 让有国内镜像的东西都从镜像下载：

| 下载的东西 | 不加 `-China` | 加 `-China` |
| --- | --- | --- |
| uv | Astral 的安装程序（astral.sh） | 中科大（USTC）或清华的 PyPI 镜像上的 uv 包，按镜像给的 sha256 校验 |
| Python 3.12 | uv 默认的下载地址 | 南大（NJU）的镜像（镜像不可用时改用 uv 默认的地址） |
| 依赖包 | pypi.org | 中科大的 PyPI 镜像 |
| 安装脚本和陪练的代码 | GitHub | GitHub：没有镜像 |
| 地图包 | 暴雪的服务器 | 暴雪的服务器：没有镜像 |

在 PowerShell 窗口里运行：

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/kouxing2000/sc2-spotter/master/install.ps1))) -China
```

大约一分钟。电脑上已经有 uv 时照样用它。每个服务器连不连得上要看你的网络；哪一步失败，安装程序会说出来。

**raw.githubusercontent.com 连不上时**（在国内很常见），这一行在装任何东西之前就会失败。这时用别的办法拿到陪练的源代码 ZIP，再用 ZIP 里的安装程序加 `-ZipPath` 安装：代码就从这个文件里来，不从 GitHub 下载。

1. 在 [Releases](https://github.com/kouxing2000/sc2-spotter/releases) 页面，下载最新发布版的 **Source code (zip)**，即 `sc2-spotter-X.Y.Z.zip`（X.Y.Z 是版本号），放进“下载”文件夹；用你能连上 GitHub 的任何办法都行。
2. 在 PowerShell 里运行（换成你的文件名）：

   ```powershell
   cd $HOME\Downloads
   Expand-Archive sc2-spotter-X.Y.Z.zip -DestinationPath sc2-spotter-zip
   powershell -ExecutionPolicy ByPass -File sc2-spotter-zip\sc2-spotter-X.Y.Z\install.ps1 -ZipPath sc2-spotter-X.Y.Z.zip -China
   ```

安装程序把 ZIP 里的代码装到 `%USERPROFILE%\sc2-spotter`，后面的步骤照常；装完可以删掉 ZIP 和 `sc2-spotter-zip` 文件夹。以后更新，拿新发布版的 ZIP 照样做一遍。

**uv 是 `-China` 装上的话，它不在 PATH 里**（桌面快捷方式用不到它）。想自己输入 `uv` 命令，运行一次下面这一行，再新开一个 PowerShell 窗口（安装程序会打印这一行，带着 uv 所在的文件夹）：

```powershell
& "$HOME\.local\bin\uv.exe" tool update-shell
```

你在陪练文件夹里自己输入的命令也走镜像：安装时把中科大的地址写进了文件夹里的 `uv.lock`，所以第一次 `uv run` 下载的开发者工具也从那里来。

## 杀毒软件和 SmartScreen

有的杀毒软件会对陪练或它的安装程序报警。它们针对的是这几件事：

- **安装那一行**下载一个脚本并马上运行（`irm ... | iex`），有的恶意软件也这么做。你可以先看看 [`install.ps1`](../install.ps1) 再运行，或者[手动安装](#手动安装)。
- **整个 Windows 的键盘鼠标钩子**（pynput 库）：为了在你打游戏时接到鼠标侧键和热键（探路键 Ctrl+E），游戏进行时（以及运行 `copilot keytest` 时），陪练会收到整个系统的每一次按键和鼠标按键。它只对设好的那几个键做事，不记录别的键，也不发出任何按键。
- **每句语音启动一次 PowerShell**：教练用 Windows 自带的语音（System.Speech）说话，每说一句启动一个很短的 PowerShell 脚本。脚本每次都一样，要说的话放在一个环境变量里传过去。

陪练从来不做的事：

- 读游戏的内存；
- 模拟键盘或鼠标：它只通过暴雪的 bot API 指挥单位；
- 连 Battle.net，或者打它自己开的本地、离线、对内置电脑的游戏以外的任何东西；
- 改星际2文件夹里的任何东西，只会往 `Maps\` 下面加地图。

它只在你要的时候才联网：安装程序和 uv（代码、Python、依赖包）、`copilot maps get-melee`（暴雪的地图包），以及下载种族图标（暴雪官网）。

杀毒软件拦截或删掉了文件时（uv.exe，或者 `.venv\` 里的文件），先恢复它；你信得过陪练的话，在那个软件里允许陪练的文件夹。`.venv\` 里的文件没了的话，删掉整个 `.venv` 文件夹，再运行一次安装那一行，它会重新建好。也请提一个 issue 告诉我们是哪个软件、它说了什么。

**SmartScreen**（“Windows 已保护你的电脑”）检查的是浏览器下载的文件启动的程序。一行命令安装用 PowerShell 下载，所以一般不会出现。如果你自己下载的文件弹出了它，先确认文件来自 github.com/kouxing2000/sc2-spotter 或 astral.sh，再继续。

## 卸载

先关掉开局窗口和正在打的游戏。陪练在你电脑上放了这些东西，分别这样删：

1. **陪练文件夹**：一行命令装的是 `%USERPROFILE%\sc2-spotter`（或者你的 `-Dir`、你的 Git 仓库）。陪练自己的东西全在里面：代码、`.venv\`（它的 Python 包）、`runs\`（你的对局，带录像、摘要和日志；开局窗口上一次的选择）、`config\user.yaml` 和你的图片。先把 `runs\` 里想留的复制出来，然后：

   ```powershell
   Remove-Item -Recurse -Force "$HOME\sc2-spotter"
   ```

2. **桌面快捷方式** “SC2 Spotter”：删掉它；固定到任务栏或开始菜单的也取消固定。
3. **游戏锁**：`%USERPROFILE%\.sc2-copilot-game.lock`（还有 `.sc2-copilot-game.lock.2`）只在游戏进行时，或者游戏被强行关掉以后才有；有的话删掉。
4. **星际2文件夹里**：`Maps\Melee` 里的地图包和 `Maps\Teams\Pinned` 里的队伍图。没有别的程序用就删掉（别的星际2 bot 也用 Melee 地图包）。那里别的东西都没改过。
5. **`SC2PATH`**，你设过的话：

   ```powershell
   [Environment]::SetEnvironmentVariable("SC2PATH", $null, "User")
   ```

6. **uv、它的 Python 和缓存**：只在电脑上没有别的东西用 uv 时才删（别的 Python 项目可能在用）。趁 uv 还在，按这个顺序运行（uv 不在 PATH 里的话，把下面的 `uv` 换成 `& "$HOME\.local\bin\uv.exe"`）：

   ```powershell
   uv cache clean
   Remove-Item -Recurse -Force "$(uv python dir)"
   Remove-Item -Recurse -Force "$(uv tool dir)"
   Remove-Item "$HOME\.local\bin\uv.exe", "$HOME\.local\bin\uvx.exe", "$HOME\.local\bin\uvw.exe"
   ```

   安装程序把 uv 放在 `%USERPROFILE%\.local\bin`（`(Get-Command uv).Source` 显示你的在哪里）。Astral 的安装程序还把这个文件夹加进了 PATH：文件夹里没有别的东西的话，在开始菜单搜“编辑账户的环境变量”，在 Path 里删掉它。

## 常见问题

**`uv run copilot preflight` 不是 READY。** 每个 `[FAIL]` 行下面有一行 `fix:`：照着做，再运行一次 preflight。常见的有：

- *StarCraft II not found*：从 Battle.net 启动一次游戏，或者设 `SC2PATH`（见[星际2装在别的文件夹](#星际2装在别的文件夹)）。
- *game binary: no ...\Versions/Base<build> folder*：Battle.net 还没装完或更新完游戏；等它弄完。
- *maps folder* 或 *map Simple64*：`uv run copilot maps get-melee`（见[地图](#地图)）。
- *ids*：星际2的补丁改了陪练用到的东西：[更新陪练](#更新)，再运行 preflight；还是不行就提一个 issue，附上输出。ids 那一行是 `[warn]`（游戏版本比陪练认识的新）时不用管，除非游戏里出了问题。

**安装那一行一运行就失败。**

- raw.githubusercontent.com 报 *The remote name could not be resolved*（无法解析远程名称）或 *Unable to connect to the remote server*（无法连接到远程服务器）：你的网络连不上 GitHub。在中国大陆：见[国内网络](#国内网络)。
- *running scripts is disabled on this system*（此系统上禁止运行脚本）：输入时漏了 `-ExecutionPolicy ByPass`；照着上面的写法原样输入。

**安装程序停下了**，打印 `在第 N 步停止：……` 和原因。解决之后再运行一次那一行；已经做完的部分会保留。可能的原因：

- *…… 是一个 Git 仓库*：用 `git pull` 和 `uv sync` 更新它，或者用 `-Dir` 装到别处。
- *…… 里已经有不是这个安装程序放进去的文件*：用 `-Dir` 选一个新的或空的文件夹。
- *星际陪练正在从 …… 运行*：关掉开局窗口和游戏，再运行一次。
- *这个 uv …… 太旧，而且没能自动更新*：用你当初装 uv 的方式更新它（例如 `winget upgrade astral-sh.uv`）。
- 在中国大陆停在第 1 或第 2 步：加上 `-China`。

**双击快捷方式弹出消息框，或者什么都没发生。** 消息框会说窗口为什么打不开，并给出日志的位置：陪练文件夹里的 `runs\start-gui-error.log`。什么都没出现的话，在陪练文件夹里打开 PowerShell，运行 `uv run copilot gui`：错误会打印在那里。然后运行 `uv run copilot preflight`；它说 READY 而窗口还是打不开的话，提一个 issue，附上 `runs\start-gui-error.log`。

**“另一局正在跑”**，或者退出码 4：同一时间只能开一局你自己玩的游戏。关掉另一局，或者等它打完；进程已经没了的那一局会自己放开锁。

**没有语音。**

- 这局的输出（开局窗口下面那一块，或者命令行窗口）里会说 Windows 没有这局语言的语音：装一个（见[语音](#语音)）。
- 鼠标后侧键（mouse4）是静音；再按一下，或者打 `!voice on`。

**鼠标侧键没反应。** `uv run copilot keytest` 显示你按一个键或鼠标键时陪练收到了什么；在[你自己的设置](#你自己的设置)里换别的键。杀毒软件也可能拦住键盘鼠标钩子（见[杀毒软件和 SmartScreen](#杀毒软件和-smartscreen)）。

**开局窗口里打不了组队局**（**+ 添加** 是灰的，说没有地图）：先做一次队伍图（见[队伍图](#队伍图)），再重新打开窗口。

**在星际2菜单里点了“重新开始”，这局就结束了。** 星际2自己的“重新开始”会切断陪练的连接，所以陪练到这里就结束。要重开就在游戏聊天里打 `!restart`（见 [usage.zh.md](usage.zh.md#重新开始一局)）。

**第一次启动时“Preparing game data”很久**：星际2在下载它那个语言的游戏数据（见[需要什么](#需要什么)）。等它一次就好。

**提示 `config/user.yaml` 有问题**：那里有个设置写错了，或者值陪练用不了；提示里写着是哪个键（见[你自己的设置](#你自己的设置)）。

**杀毒软件拦截或删掉了文件**：见[杀毒软件和 SmartScreen](#杀毒软件和-smartscreen)。

**去哪里问**：[新建 issue](https://github.com/kouxing2000/sc2-spotter/issues/new/choose)，中文英文都行。游戏里出了问题，当时就在游戏聊天里打 `!bug` 加一句备注；打完后把这局的文件夹 `runs\<时间>\`（开局窗口的“打开对局文件夹”）打成 zip，附到 **Bug report** 里（见 [usage.zh.md](usage.zh.md#每局的记录)）。安装上的问题，贴上 `uv run copilot preflight` 的输出。
