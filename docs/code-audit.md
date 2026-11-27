# 代码结构审查和重构计划（2026-11-26 夜，主会话）

Steven："如果你的测试完成之后，我想让你做一次源代码的 audit，确保我们有一个比较好的代码结构 做对应的重构"。

三路只读审查，看的是最后一次合并的代码（try-all a7db7e0 加五个会话的最新提交）：

- 核心运行：`pipeline.py`、`snapshot.py`、`config.py`、`lease/`、`control/`、`overlay/`、`main.py`、`runner.py`。
- 行为、教练、种族：`macro/`、`micro/`、`coach/`、`races/`、`teams.py`。
- 测试和场景：`tests/`、`scenarios/`、`config/suites.yaml`。

规模：
- `copilot/` 里，行为和教练这一块 16,333 行；`config.py` 1,659 行，`pipeline.py` 926 行，`coach/rules.py` 1,408 行。
- 测试 109 个文件、28,708 行、1,375 个测试；场景 82 个、23,565 行，`scenarios/simtest.py` 1,335 行。

## 结论

**守住的**
- 守则 4：账本之外没有发指令的调用，`tests/test_rules_static.py` 在查。
- 守则 5：日志和遥测在后台线程写，语音用 `Popen`，`on_step` 里没有阻塞。
- 种族的接口（`RaceProfile`、`problems()`）、钱的模型（Budget、NextStep、Hold）、兵力估计（`Strength`，教练的计划、兴奋剂、影子共用）、`scenarios/arena.py`、模拟玩家的纯函数部分（sim_detectors、sim_army、sim_profile），都是好的，不动。

**要改的，三类**
1. **靠属性名猜着接线**：`pipeline.py` 220–274 行用 `hasattr`、`getattr` 给行为塞 `value_of`、`join`、`deploy_holds`、`build_step` 这些。
   - 每一步又用 `getattr` 找 `note_human_command` 之类的钩子，12 个行为实现了它。
   - 已经撞过名：`AutoJoin.join` 是它的配置，`ProtossShade.join` 却是 AutoJoin 行为本身。
2. **一样的东西写了好几份**：
   - 一次性施法有三种写法：神族算运营租约，虫族不算运营也不算军队，人族用 `cast_lease`。
   - 掉血监视写了五份，“谁在打我”写了两份，人族的代码还 import 神族的文件。
   - 折跃门冷却有两套模型、四处表。
   - `WORKERS` 定义了五次，边到边距离四个函数加七处内联，基地类型集合三份，而且不一样。
   - 每个行为的 id 手写在 6 个以上的地方。
   - 场景的开关对比有四套写法，49 个文件自己跑游戏、自己写 `scenario.json`。
   - 抢回练习三份几乎一样（366、356、418 行）。
   - 测试辅助函数到处 import；`stalker` 定义了 6 次。
3. **测试和工具的漏洞**：
   - **价值报告漏了 8 个微操项**：矿骡、扫描、兴奋剂、坦克、部署、输血、胆汁、潜伏者都跑了，但报告不读它们的结果，也不报“缺了”。
   - 套件和测试工具调子进程不设超时：游戏卡在启动时，整个套件会一直等。
   - `opening_supply`、`xelnaga` 不在任何套件里，没有测试会发现这种遗漏。
   - 守则 7 的静态检查只要场景文件里出现行为名就算过。

## 怎么改

- **只调结构，不改行为。** 会改行为的单独列出来，要量前后，或者等 Steven 定。
- **一个文件同一时间只有一个会话改。** 先由负责共用代码的会话把共用的底子做好、合进来，各种族再把自己的代码搬上去。
- **每一批都要过**：ruff、mypy、pytest 全量、`copilot suite lean`。全部做完后再跑一次 `copilot suite value`，和之前的比，副驾开着的各项数字要在噪声以内。

### 第一批（同时做，文件不重叠）

| 会话 | 做什么 | 来自 |
| --- | --- | --- |
| common logic | **接线**：<br>- `micro/base.py` 加 `Services` 和 `BehaviorBase.wire(services)`，代替 `hasattr` 接线；`Services` 在调用时才读 `coach.facts`，因为开局会换；<br>- 每一步的可选钩子写成 Protocol，开局收集一次；<br>- `copilot/control/names.py` 作为 id、聊天词、显示顺序的唯一来源，`SHORT_NAMES` 从它来；<br>- 游戏数据归 pipeline 管，教练改用 `Coach.set_rule()`，不再从外面改它的属性。 | 核心 1、3、4、8；行为 5（不改语义） |
| 开局窗口 | **命令行和工具**：<br>- `main.py` 用父解析器和 `set_defaults(func=…)`，抽出 `resolve_build()`，参数不变；<br>- `runner` 用 `GameRequest`，burnysc2 的私有访问收进 `compat.py`；<br>- `suite.run_item`、`integrate.run_logged` 加超时，超了算 TIMEOUT；<br>- 测试防卡死（`faulthandler.dump_traceback_later`）；<br>- 套件和注册表对不上的测试，加上 `opening_supply`、`xelnaga`、`zerg_lurker` 进 nightly；<br>- 静音录音的语音桩只留一份；<br>- 守则 7 的静态检查改用 lean 的 `covers`，UTF-8 检查扩到 `scenarios/`、`spikes/`。 | 核心 9、12；测试 4、5、10、12 |
| 神族 | **教练拆分**：<br>- `rules.py` 里的经济预测搬到 `coach/economy.py`；<br>- “说过几次、多久再说”统一成 `SaidLog`；<br>- 规则按类拆成几个模块，`Coach._x` 留薄的转接，虫族、神族的子类照旧能覆盖；<br>- `TellFirst` 搬到 `coach/tell.py`，由基类教练收集。 | 行为 4、7 |
| 人族 | **场景的试验框架**：<br>- `scenarios/trials.py` 照 CastRig 的 Spec（setup、act、measure、verdict）加 `alternating()`；<br>- 一个 `run_scenario()` 统一写固定字段（verdict、game_error、wall_s、details、value_rows），统一退出码；<br>- 先把人族场景搬上去；<br>- 名字带种族、其实是共用的工具（`protoss_rig.spawn`、`terran_rig.available` 等），搬到 `scenarios/common.py`。 | 测试 2、3 |
| 虫族 | **价值报告**：<br>- `scenarios/value.py` 通用地读 `value_rows`，m- 项一行都没有就算“缺了”；<br>- 加单测：价值套件里每个 m- 场景至少出一行；<br>- 人族、虫族的场景补上 `value_rows`；<br>- 另外，`ZergCoach.bot_query` 改用快照里已有的字段，`free_bases_in` 扩一下。 | 测试 1；行为 8 |

### 第二批（第一批合进来以后）

| 会话 | 做什么 | 来自 |
| --- | --- | --- |
| common logic | **施法的共用底子**：<br>- `ModedBehavior`（模式、提醒、计数）从 `MacroBase` 拆出来；<br>- 虫族的 `OneCast` 提升成 `copilot/micro/cast.py` 的 `CastBehavior`；<br>- 加 `copilot/micro/damage.py`（掉血监视，可选跳过自伤）和 `copilot/micro/fire.py`（FireExplainer）；<br>- 共用小工具：`geometry.edge`、`centroid`，`UnitView.life`、`hit_points`，`WORKERS`、`LOOPS_PER_S`，`ALL_TOWNHALLS`（只合一模一样的那两份）；<br>- `MacroBase.unit_types` 的两种意思分开；<br>- 删死代码、改过时的注释。 | 行为 1、2、6、9、11；核心 10、11 |
| common logic（接着） | `Copilot.step()` 按第 3 节的阶段拆开，命令处理搬到 `control/commands.py`，摘要和遥测搬出去；补给站的放法从 `bot.py` 搬到 `macro/placement.py`；配置只留一个来源（行为的段都必填，加“代码默认值等于 yaml”的测试），校验器用 `Annotated` 类型。 | 核心 2、5、6、7；行为 10 |
| 神族、虫族、人族 | 各自的施法搬到 `CastBehavior` 和 `damage.py`；场景搬到 `trials.py`；三份抢回练习合成一个 `TakebackDrill`，带种族钩子。 | 行为 1、2；测试 2、7 |
| 开局窗口 | 测试辅助函数收进 `tests/fakes.py` 和新的 `tests/fakes_bot.py`。 | 测试 11 |

### 先不做，或者要先量、先问

- **施法租约的标记统一**：例如神族的施法不再占运营租约的名额。这会改行为，要 Steven 定。第一批、第二批都保持每个施法现在的标记。
- **折跃门冷却合成一套**（行为 3）：神族会话在第二批前一半做了（4528a89），量了前后，见 `docs/progress.md`。`POWER_FREE` 漏掉 PYLONOVERCHARGED 的 bug 一起修了。还差一个场景：传送门全变成折跃门以后，build 的下一步是追猎者。改了的那两条路现在只有单测在查。
- **虫族施法用整个造价还是变形的造价**（行为 5）：破坏者约 200 对约 100，会改输血的 `min_value` 和胆汁的排序。要重新调，先不动。
- **`protoss_build`、`zerg_build` 改用模拟玩家的手**（测试 6）：风险高，门槛是照现在的玩家调的，先不动。
- **竞技场里的几项合成一局**（测试 8）：Steven 2026-11-27 定了要做（“可以一个里面包含多个相关的”）。人族会话做了（4941581）：`trials.run_together`，lean 里 19 项合成 5 局，value 分 6 组，套件报告里每个子项照样单独一行。没合的：毒爆、`march_deploy`、`deploy_observer`、`deploy_overseer`、`protoss_shield`、`zerg_deploy`（不在 Spec 框架上，或者没有能一起跑的）。
- **模拟玩家拆出计数部分**（测试 9）：开局窗口会话在第二批前一半做了（6eefe28，`scenarios/sim_tally.py`）。
- **`config.py` 拆成包**：可选。

第二批前一半做的时候又找到的（2026-11-27，主会话记）：
- **共用的运营、教练场景还是自己跑游戏、自己写 `scenario.json`**：afford、cancel_refunds、coach、coach_steps、drain、expand、gas、gas_plan、group、hints、mineout、mineout_moves、money、opening_supply、plan、scout、xelnaga，一共 17 个。第二批后一半只搬种族自己的（虫族 4 个、神族 1 个）；这 17 个以后改用 `trials.run_scenario()`，每个都要前后各跑一局。
- **会改行为、所以没合的**：
  - `workers()` 认别名：虫族的别名里有 DRONEBURROWED，加了以后钻地的工蜂也算工人；
  - `plan.py` 的基地集合少了会飞的基地，和 `teams.TOWNHALLS` 合了会改计划。
- **auto_chrono 自己建一个 `WarpTracker`**：和神族教练的那个用同一张表，但不是同一个实例。要共用就得经过 `Services` 接线。
- **同一个意思两个名字**：`notice_cooldown_s`（auto_join、unseen_fire）和 `remind_cooldown_s`（运营行为）。它们在不同的配置类里，先不改。虫族的 `hit_s`、`range` 在第二批后一半改成 `hit_window_s`、`cast_range`。
- **pytest 全量的时间**：合并时 173 秒，机器上没有游戏，已经贴着 Steven 的 3 分钟线。开局窗口会话在第二批后一半先压下来。`CLAUDE.md` 里写的“现在约 25 秒”过时了，2026-11-27 Steven 同意改成 4 分钟上限时一起改成了约 46 秒。
