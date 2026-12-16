# 多个 Claude 会话怎么一起改这个项目（新会话先读）

这是 `docs/agent-harness.md` 第 6 项，记的是 11-23 到 11-25 实际在用、证明有效的做法。规格仍以 `docs/design.md` 为准，规则以 `CLAUDE.md` 为准；这里只讲分工和流程。

> 2026-12-03 起没有 `try-all` 了：开源前删掉了这个集成分支，合并直接进本地 `master`，push 要 Steven 同意。下面的流程已经按 `master` 改过。

## 会话和分工

| 会话 | 分支 | 负责的文件 |
| --- | --- | --- |
| 主会话（协调） | 直接在 `master` 上 | 不写功能代码。只做：交代任务、看结果、在临时副本里合并测试、合进本地 `master`、写文档（`docs/test-audit.md`、`docs/agent-harness.md`、本文件） |
| common logic（原 Phase 1，Steven 11-26 改名） | `claude/heuristic-bell-b1821e` | 共用代码：租约、账本、`pipeline`、运营（`copilot/macro/`）、教练（`copilot/coach/`）、微操、`snapshot`、`runner`、`game_lock`、`main.py` 的命令行、模拟玩家和测试工具（`scenarios/sim*`、`scenarios/suite.py`、`config/suites.yaml`）、`tests/conftest.py` |
| 神族 | `claude/stoic-chebyshev-eaf614` | `copilot/races/protoss*`、`config/races/protoss*`、`builds/protoss/`、`docs/races/protoss.md`、神族场景；临时也接共用的小活（例如风筝、不认识的单位编号、`copilot integrate`） |
| 虫族 | `claude/jolly-lumiere-ec8068` | `copilot/races/zerg*`、`config/races/zerg*`、`builds/zerg/`、`docs/races/zerg.md`、虫族场景、`scenarios/zerg_common.py` |
| 人族（11-26 新开："你可以再起一个人族的sub agent"） | `claude/terran-dc4c65` | `copilot/races/terran*`、`config/races/terran*`、`builds/terran/`、`docs/races/terran.md`、人族场景；共用的部署行为（坦克、寡妇雷、潜伏者……收起走过去再部署） |
| 开局窗口 | `claude/kind-davinci-36825a` | `copilot/gui.py`、`copilot/launcher.py`、`copilot/map_preview.py`、`copilot/images.py`、`copilot/mpq.py`、`copilot/team_maps.py`、日志（`copilot.log`、`!bug`、对局索引）；11-26 以前顺手做过人族，之后交给人族会话 |

两个会话要改同一个文件时，由主会话先说清谁改哪部分；`docs/progress.md` 大家都往末尾追加（合并时 git 自动保留两边）。

## 交代任务的格式

主会话发给会话的每份任务都包括：

1. **Steven 的原话**（中文原样引用），以及他同意了什么。
2. **现在的状态**：`master` 在哪个提交，先快进（fast-forward）到它；相关的发现，带文件和行号、对局文件夹。
3. **要做什么、做完是什么样**：分条写；拿不准的地方写明“你来定，说清楚选了什么”。
4. **不许碰的文件**：别的会话正在改的。
5. **要跑的检查**：三族通用的，每个种族都要测；ruff、mypy、pytest（完整输出，不过滤）；相关场景或 `copilot suite lean --only ...`；每个测试不超过 3 分钟；游戏位忙（退出码 4）就等着重试。
6. **提交规矩**：只在自己的分支上本地提交，不推送，不合进 master；`docs/progress.md` 末尾追加；做完回报。

会话回报时说：提交号、改了什么、检查结果（带数字）、没做或没验证的、需要 Steven 定的。

## 合并流程

1. **不信回报，信证据**：看提交（`git log`、`git show --stat`）、对局日志或 `copilot runs`，必要时自己看代码。
2. **在临时副本里合并**（`git worktree add --detach`），按顺序合各分支。
3. **跑检查**：ruff、mypy、pytest、`copilot suite lean`，以及这次改动相关的模拟对局（`copilot simtest ... --strict`）。
4. **都过了才合进本地 `master`**（快进；push 等 Steven 同意）：同样顺序合并，再确认 `git diff <测过的提交> HEAD` 为空（树完全一样）。
5. **清理**：删掉临时副本；把各会话的分支快进到新的 `master`（让它们自己做）。

`copilot integrate`（`docs/agent-harness.md` 第 2 项，在做）会把第 2–4 步变成一条命令。

## 测试的规矩（细节见 `CLAUDE.md`、`docs/test-audit.md`）

- **时间**：单个测试不超过 3 分钟；两个游戏位，人玩的局独占机器。
- **测试套件**：合并前跑 `copilot suite lean`（从头到尾约 17 分钟，两局同时跑；每个功能至少一项）；夜里可以跑 `nightly`。只想跑改动影响得到的那几项：`copilot suite lean --changed`（先加 `--dry-run` 看挑了哪些、为什么；`copilot integrate ... --changed` 同理），规则在 `config/changed.yaml`。
- **模拟对局用严格模式**：有标记就算失败；游戏拒绝的命令只允许 `config/refusals.yaml` 里列的。
- **pytest 的规矩**：全量输出不要用 `grep`/`head` 过滤，失败后马上 `--lf`，别让失败的测试名丢掉；任何测试都不许启动 SC2，包括另起的进程（11-23、11-25 各出过一次事）。
- **检查本身也要查**：“什么都没测也能过”的检查当 bug 修。

## 模拟玩家是舞台，不是选手（2026-11-25 定）

Steven："我们花了那么多精力去写一个主控的 AI，不能直接借助电脑本来的逻辑吗？我们的关键点是要测我们的 Copilot 呀"，又说 "Yes, do that"。

- SC2 不能让电脑自带的 AI 和我们的程序共用一个玩家，所以“人”这一边只能是真人或者我们写的模拟玩家。电脑的 AI 已经用在对手和 2v2 的队友上。
- 模拟玩家只需要做到：照 build 走、把钱花出去、被打会还手、像人一样会犯错，好让副驾遇到真实的局面。到这一步就停，不再往“更会打仗”上投入。
- 副驾好不好，看它负责的事，开和关副驾比一比：卡人口、建筑和农民闲着的时间、存着没花的钱、基地之间是否平衡、气是否够用、少下了多少命令；微操看对照场景救下了多少兵。输赢只当冒烟测试（能打完、没出错），不当作衡量标准。
- 以后真要更强的“人”，先评估现成的开源 bot（比如基于 python-sc2 的 Sharpy）当它的手，不要自己从头写。

## 能三个种族都用的，就三个种族都用（2026-11-26 定）

Steven："钱够了再提醒 这个是所有种族通用的。我觉得你要确保，如果适用的话，我们很多逻辑不是只在同一个种族上起作用"。

- 新功能先问：别的种族用得上吗？用得上就写进共用代码（`copilot/coach/`、`copilot/macro/`、`copilot/micro/`），种族之间的差别放进种族的配置或钩子里，不要写在某个种族自己的文件里。
- 共用的功能，每个种族各有一个测试：单测里三个种族各一个，场景至少换着种族跑。只用一个种族测的，不算做完。
- 只能用于一个种族的（例如人族修理、虫族注卵、神族星空加速），在进度文档里写一句为什么别的种族没有。
- 一个种族的会话做出了别的种族也该有的东西（例如虫族的 Z37 在造的基地算进农民目标、Z39 给 build 的下一步留钱），回报里要写出来，由主会话交给共用代码的负责人。
- 交代任务时，主会话写明这件事是三族通用还是只给一族。

## 省 token（2026-11-27 量过）

Steven："你同时看看我们所有的子 Agent，它们利用 token 的效率是否高效，包括跑测试、读测试产生的报告，会不会有些 token 浪费的情况"。

**量出来的**（主会话读了六个会话的对话记录，11-22 到 11-27）
- 模型每调一次工具，都要把整个上下文重读一遍。六个会话每次平均重读 34–50 万 token，上下文一直涨到快 100 万才自动压缩。
- 所以大约八成的花费是“重读上下文”，模型自己写的字约一成，工具输出（测试结果、日志、读的文件）只占很小一部分。
- 上下文超过 40 万时的调用，占了约四分之三的花费；20 万以下的只占 5% 左右。
- 份额：common logic 36%、神族 21%、主会话 18%、开局窗口 13%、虫族 7%、人族 5%。

**所以省 token 就是两件事：上下文小一点，来回少一点**
- **大文件不整个读**：先 Grep 找行号，再读那几十行（Read 带 offset、limit）。同一个文件不要读好几遍，读过的结论记下来。整个读进来的文件会一直留在上下文里，以后每一次调用都要再付一遍。
- **几条只读的命令放进一次调用**，不要一条一条地问。
- **测试**：改代码时只跑相关的测试文件（`pytest tests/test_x.py`），提交前跑一次全量。common logic 五天跑了 339 次全量 pytest。
- **看结果**：先看判定和没过的那几项（`summary.txt`、`scenario.json` 的 verdict、checks）。过了就不看日志；没过才看，看日志先 grep。
- **等**：10 分钟以内跑得完的（一个场景、几项 lean、pytest），直接在前台跑（超时设 600000），一次调用就拿到结果。更长的放后台，用一个结束时才响一次的 Monitor 或 `run_in_background`，不要每行一个事件，不要 sleep 轮询。
- **回报**：中途不发进度，做完回报一次。会话每结束一回合，主会话就被叫醒一次，也要重读它自己的上下文。
- **子代理**：只在要读很多文件、只要一个结论的时候用。
- **主会话**：不看中途的进度通知，只处理做完的回报；`list_events` 只在回报说不清时才查。

## 游戏数据以游戏为准

- **编号**：以游戏自己的 `stableid.json` 为准，仓库里存了 5.0.17 的副本 `data/stableid-98745.json`；SC2 每次启动都会按上一局的数据重写本机那份。新用的技能还要在游戏里问单位“现在能用哪些技能”。
- **地图**：只用依赖 Void（虚空之遗）数据的地图；只依赖 Liberty 的老图玩不到新单位，不放进 `Maps\`。
- **组队**：组队地图用 `copilot maps make-team` 在地图脚本里设好结盟，API 本身不能分队。
- **不认识的编号**：一律不能让游戏崩溃。

## 谁来做决定

- **Steven 定**：推送、合进 master、需要同意条款的下载、改他定过的规则、`CLAUDE.md`、方向性的取舍、会长时间占用机器的安排。
- **主会话可以定**：小的设计细节和工具；要在 `docs/progress.md` 里写明“这是主会话定的”，并引用 Steven 授权的原话（例如“no need ask for my confirm for those you can decide”）。
- **会话**：在交代的范围内自己判断；超出范围的、要改设计的，回报给主会话，不自己改。
