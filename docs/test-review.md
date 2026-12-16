# 测试评估（2026-12-16，第一阶段：报告）

Steven（2026-12-16）："我觉得同时我们需要一个大而深度的测试评估及优化。我不觉得我们现在的测试是紧凑的，每次新加 feature 可能都加了一堆测试，但是也许不是所有的测试都那么必要，或者是有一些更好整合的方式"。

这一份只是报告和提案，**没有删改任何测试**。第二阶段等 Steven 批了再做。数字都是量出来的（来源见文末“数据从哪来”），master 是 `f959f36`（量的时候是 `11be8c7`，只差一个组队地图的提交）。

## 一页结论

| 层 | 现在 | 11-25 审计时 | 主要问题 | 提案后（估计） |
| --- | --- | --- | --- | --- |
| pytest | 3184 个，墙钟 105–125 秒，CPU 合计 310 秒 | 1199 个，约 41 秒 | 墙钟被 **一个文件** 卡住：`test_gui.py` 97 秒全在一个进程里跑 | 不丢覆盖：约 2800 个，墙钟估计 65–75 秒 |
| `suite lean` | 74 项、54 条命令、56 次启动游戏；1106 秒（首尾），2022 游戏墙钟秒 | 27 项，约 10 分钟 | **60% 的时间是启动游戏**（每次 21.8 秒）；两路写死、不平衡（1106 对 916 秒） | 不丢覆盖：约 995 秒；加上要你定的 B：约 875 秒；再改场景（C）：约 745 秒 |
| nightly | 127 项，约 67 分钟 | — | 一共只完整跑过 **一次**（12-01） | 要么定时跑，要么别指望它兜底 |
| 守卫测试 | 每个新开关必须在 lean 里有一项 | — | 每个功能 = 一个新场景 + 一局新游戏（约 +25 秒） | 新规则：子开关不必各占一局 |

最值得做的，按“省得多、丢得少”排：

1. **pytest：把 `test_gui.py` 拆成三个文件**（不删任何测试）。xdist 按文件分给 4 个进程，这个文件一个进程跑 97 秒，其余 213 秒三个进程分，所以整轮至少 97 秒。拆开后下限变成 310 / 4 ≈ 78 秒。再加上不丢覆盖的合并和提速（第 2.5 节），CPU 合计约 310 → 220 秒，墙钟估计 65–75 秒。
2. **lean：整套也按“最长的先排”分两路**（`--changed` 已经这样排了，整套还用写死的两路）。一项不改，1106 → 约 1010 秒。
3. **lean：能合进一局的合进一局**（离线查过能合）：`air_micro` 进 `t-micro`；`carrier_kite`、`air_focus`、`armed_first` 合成一局神族空军。少启动 3 次，约 −65 游戏秒，覆盖不变。
4. **lean：重复的局挪到 nightly**（要你定）：换个种族再跑一遍的（`afford-protoss`、`deploy_overseer`；毒爆的三族建议改成一局跑完，见 C2）、一项两局的只留一局（`auto_step`、`map_bases`）、检查几乎全被别的项覆盖的 `zerg_macro`。合计约 −160 到 −220 游戏秒。前提是 nightly 真的定期跑。
5. **新功能的规则改轻**（要你定，见第 6 节）：子开关不再强制各占一局 lean；场景写成能并进现有一局的 trials 场景；单测按“分支”写，不按“例子”写。这是止住增长的关键：最近 12 个改了 lean 清单的提交里，9 个是“一个新场景 + 一项新的 lean”。

单测里真正的重复不多：四个领域各读了一遍，**不丢覆盖能去掉约 385 个（12%）**，其中约 250 个是把几乎不花时间的参数化（比如每个 build 一个用例，4 个测试 × 49 个 build）收成一个测试，**省的是个数，不是时间**。时间集中在少数几处：建窗口（`test_gui` 约 81 次，每次约 1 秒）、调真的 runner（`test_display`）、一次性的重构对照（`test_step_cost` 把旧代码原样抄了一份，14 秒）、模拟很长的游戏时间（`test_gas_plan`、`test_coach_spend`）。

---

## 1. 现在的测试有哪几层

| 层 | 是什么 | 谁跑、什么时候 |
| --- | --- | --- |
| pytest（`tests/`，170 个文件） | 不启动游戏的单测；4 个 xdist 进程，`--dist loadfile`（一个文件给一个进程） | 每次提交前（守则 8） |
| 场景（`scenarios/`，110 个文件，`copilot scenario NAME`） | 在游戏里摆出一个情形，打分 | 开发时手跑；被套件调用 |
| 套件（`config/suites.yaml`） | `lean` 74 项（合并前），`nightly` 再加 73 项，`investigate`、`realtime`、`value` | lean：合并前；其他很少跑 |
| simtest / autotest | 模拟玩家打一整局（lean 有 2 局，各 7 游戏分钟）；autotest 是普通开局的快测 | lean 里 2 局；nightly 27 个 build |
| 守卫测试 | `tests/test_suite_covers.py`（每个 id 都要在 lean 的 `covers:` 里）、`tests/test_changed.py` + `config/changed.yaml`（每个文件、每个配置键都要有映射规则）、`copilot docs --check`（README 的功能表） | 随 pytest |

增长（git 里数 `def test_`）：

| 日期 | 测试函数 | 测试文件 | 场景文件 |
| --- | --- | --- | --- |
| 11-24 | 927 | 78 | 47 |
| 11-28 | 1610 | 131 | 88 |
| 12-06 | 1802 | 143 | 92 |
| 12-13 | 1968 | 153 | 98 |
| 12-16 | 2220 | 166 | 110 |

参数化以后是 3184 个。最近三天加了 250 个测试函数、12 个场景文件。lean 从 11-26 的 54 项长到今天的 74 项，首尾时间从约 870 秒长到 1106 秒。

## 2. pytest：量出来的

全量一次（`--durations=0 --junitxml`，机器上同时有别的会话的游戏）：**3184 个全过，125 秒**；各测试时间加起来 310 秒。

### 2.1 时间花在哪

| 文件 | 测试数 | 秒 | 累计占比 |
| --- | --- | --- | --- |
| `test_gui` | 75 | 97.4 | 31% |
| `test_integrate` | 12 | 25.4 | 40% |
| `test_display` | 28 | 18.3 | 46% |
| `test_step_cost` | 8 | 14.0 | 50% |
| `test_gas_plan` | 21 | 10.1 | 53% |
| `test_processes` | 3 | 9.5 | 56% |
| `test_rules_static` | 23 | 9.0 | 59% |
| `test_coach_spend` | 68 | 8.4 | 62% |
| `test_changed` | 25 | 7.5 | 64% |
| 其余 161 个文件 | 2864 | 111 | 100% |

- 63 个测试超过 1 秒，合计 167 秒（一半多）；1766 个不到 10 毫秒。
- 最慢的单个：`test_display::test_the_runner_hands_sc2_the_screen` 8.5 秒，`test_gui::test_the_emblems_choice_is_remembered` 8.3 秒（建了 5 个窗口），`test_step_cost::test_auto_repair_picks_the_same_scvs_as_before` 6.7 秒，`test_integrate::test_a_clean_merge_is_checked_in_a_temporary_worktree_then_removed` 6.5 秒，`test_gui::test_the_window_settles_whatever_its_size` 6.5 秒。
- 按导入的东西分：只测 `copilot/` 的 122 个文件、2610 个测试、219 秒；测测试工具（`scenarios/`）的 36 个文件、492 个、88 秒；spike 的 8 个文件、82 个、3 秒。

### 2.2 为什么墙钟是 105–125 秒

`tests/conftest.py` 让 xdist 用 `--dist loadfile`：一个文件整个交给一个进程。`test_gui.py` 一个文件 97 秒，别的进程早跑完了也帮不上。整轮的下限就是 97 秒加上启动。拆成几个文件，下限变成 310 / 4 ≈ 78 秒。

试过把分法换成 `worksteal`（不拆文件，按测试分）：149 秒，还挂了一个（见 2.4）。机器上同时有别的游戏，这个数不准，但至少说明“换分法”不如“拆文件”稳。紧接着在同样的负载下用现在的 `loadfile` 再跑一次：137 秒，全过。

### 2.3 配置值和文案

- 用语法树数了 8067 个 `assert`：**只比配置值和字面量的只有 12 个**（`assert cfg.behaviors.baneling_split.priority == 90` 这种）。11-25 审计后合成了表，这一类已经不多。
- 整句中文 `==` 的 140 个、`in` 的 33 个，集中在 `test_scout`（16）、`test_gui`（15）、`test_switches_in_game`（14）、`test_coach_makers`（11）、`test_building_lost`（8）。改一句话就要改测试，但多数是“这句话就是功能”（教练说什么），留着。
- 结论：钉值、钉文案不是 pytest 慢或多的主要原因。

### 2.4 不稳定的单测

- `test_gui::test_the_window_settles_whatever_its_size`：等 0.3–0.4 秒看窗口有没有再动。机器忙（`worksteal` 那次，旁边有游戏）时挂了：`assert [(1756, 1535, ...)] == []`。它测的是 12-08 那次窗口抖动，值得留，但要改成“等到稳定为止，最多 N 秒”。

### 2.5 重复、可合并、可提速（按领域）

四个只读的子会话按领域把 170 个测试文件全读了（每个重复都要求两边都读过），主会话抽查了其中的个数和几处重复（比如 `test_lease_manager` 的 36 格网格、每个 build 一个用例的 4 × 49、`test_gui` 里 76 处建窗口、`test_race_zerg::test_zerg_is_supported` 和 `test_races::test_profile_names_are_in_burnysc2[zerg]`），都对得上。逐条的清单在附录。

| 领域 | 文件 / 用例 / 秒 | 不丢覆盖能去掉 | 不丢覆盖能省的 CPU | 有小损失的（要你定） |
| --- | --- | --- | --- | --- |
| 微操、租约、账本 | 41 / 623 / 11 | 约 57（其中 33 是 `test_invariant3` 的 3×4×3 网格） | 约 1.5 秒 | 约 8 |
| 运营、教练 | 40 / 817 / 44 | 约 15 | 约 25 秒（不删测试：少走模拟步、少读配置） | 约 63（`coach_steps` 每个 build 走一遍 49 → 3；`test_step_cost` 5 个，13 秒） |
| 种族、配置、语言、组队 | 35 / 947 / 约 20 | 约 275（其中约 250 是收参数化，147 个是按 build 的） | 约 3–4 秒 | 约 26（`test_config_names` 36 → 12 等） |
| 测试工具、界面、进程 | 约 54 / 约 800 / 约 235 | 约 38（`test_gui` 24） | 约 58 秒（`test_gui` 37、`test_display` 10.5、`test_integrate` 4.5） | 几个 |
| **合计** | **170 / 3184 / 310** | **约 385** | **约 88 秒** | **约 100，约 16 秒** |

几类典型的：

- **一个文件卡住全轮**：`test_gui.py` 拆成三个文件（非窗口的逻辑和“对局”页；图片和图标；助手页和布局），共用的夹具搬进 `tests/fakes_gui.py`（`test_fakes` 不许测试文件互相导入）。每个文件约 20–30 秒。
- **同一个流程走了几遍**：`test_gui` 里很多测试各建 2–5 个窗口走差不多的路（记住、换语言、再打开），合起来窗口从约 81 次降到约 50 次。`test_display` 三个 runner 测试调了 36 次真的 `run_copilot_game`（每次约 0.45 秒），它们的情形表和 `test_screens`、`test_sc2_window` 的纯函数测试重了，留约 13 次。
- **一次性的对照留成了常驻测试**：`test_step_cost` 把重构前的代码原样抄了四份（`AutoRepairBefore`、`PlanBefore`、`CoachBefore`、`HomeFightsBefore`），在 300 个种子上比新旧答案是否一样。重构（偏差 280–284）当时有用，现在每改一次这些行为都得改抄本。
- **build 内容的常驻检查**：`test_coach_steps::test_every_build_is_said_step_by_step` 把 49 个 build 每个模拟一遍（2.2 秒）。你 11-27 说过 build “验证过一次就够了”，不用常驻测试；便宜的静态检查（名字是真的、两种语言都有）留着。
- **参数化太细**：每个 build 一个用例的 4 个测试（`test_races::test_every_build_lives_in_its_race_folder`、`test_languages` 的三个），`test_config::test_shipped_defaults` 的 52 行，`test_switches_in_game::test_each_new_behavior_is_an_assist` 的 23 行。各收成一个测试，失败时一次报出所有不对的行。
- **钉 yaml 的**：`kite`、`unseen_fire`、`march_safety`、`march_front`、`fire_back` 各有一个“默认值和名字”的测试，又和 `test_wiring::test_the_names_are_the_ones_written_by_hand_before` 一起把名字钉了两遍；`test_config_defaults` 已经保证 Python 默认值等于 yaml。留一处。
- **重复读配置**：很多测试直接 `load_config()`（每次约 45 毫秒，不缓存），换成 `fakes.config()`（缓存）。
- **静态检查各自解析一遍代码**：`test_rules_static` 9 秒，`test_utf8...` 自己再解析一遍 `copilot/`、`scenarios/`、`spikes/`；共用一份缓存。`test_fakes::test_no_test_file_imports_another` 用语法树解析每个测试文件 2.7 秒，正则就够。
- **同一件事测三遍**：真进程超过截止时间被杀，`test_processes`、`test_suite`、`test_integrate` 各测一次，留 `test_processes`。

可以留着不动的：测试工具自己的测试（`test_trials`、`test_scenario_verdicts`、`test_suite`、`test_changed` 的规则一致性、`test_integrate` 的安全检查、`test_no_sc2`）守的是闸门，游戏跑不出这些；`test_every_race` 是按你“每个种族都要”的要求留的。

## 3. lean：量出来的

来源：`runs/` 里 259 个套件结果（lean 182 个，其中 70 项以上的 10 次），`runs/index.jsonl` 2653 局，`runs/scenario-*/scenario.json` 约 1800 个。

### 3.1 时间花在哪

最新一次全过的（`runs/suite-lean-20261216-084842`）：74 项、54 条命令，首尾 1105.7 秒，游戏墙钟合计 2021.9 秒。

- **启动开销**：5 个一局多项的组，每组的墙钟减去各部分，都是 21.7–21.9 秒。这就是起一次 SC2、进图、退出的代价。lean 一共启动 56 次（`auto_step`、`map_bases` 各两局），**约 1220 秒，占 60%**。
- 一项单独跑大约 25 秒，其中 22 秒是启动；放进组里，同样的东西只要 1–15 秒。`join` 单跑 18 秒，在组里 0.9 秒。
- **最贵的 12 条命令占 806 秒（40%）**：`sim-t-tvz211` 106、`sim-p-sentryblink` 101、`protoss_build` 79、`zerg_build` 77、`gas_plan-zerg` 73、`auto_step` 64（两局）、`map_bases` 58（两局）、`zerg_macro` 56、`t-arena` 55、`zerg_queens` 51、`macro` 44、`t-skills` 42。
- **两路不平衡**：`config/suites.yaml` 里两路是写死的。第 1 路 31 条命令 1105.6 秒，第 2 路 23 条 916.3 秒，首尾就是第 1 路。按“最长的先排给先空出来的那路”（`scenarios/changed.py` 的 `spread()`，`--changed` 已经在用）算，同样这些命令是 1012 秒。

### 3.2 失败和不稳定（证据）

182 次 lean（含只跑一部分的、`--changed` 的）里一共失败过约 50 项次。分三类：

**开发中的失败**（功能还没做完就跑了整套，当天修掉）：`carrier_kite`、`air_focus`、`reinforce`（12-15）、`armed_first`（12-16 早上，偏差 342 修的）。这类说明套件在起作用，不算不稳定。

**反复出现、卡在线上的**（同一个检查，在无关的改动之后时过时不过）：

| 项 | lean 里失败 / 次数 | 证据 |
| --- | --- | --- |
| `sim-p-sentryblink` | 7 / 70 | 4 次是 `[below_benchmark] workers 23 at 5:00 (want 24)`，差一个探机（11-25 那次是 24 对 28） |
| `zerg_build` | 8 / 67 | `inject: False` 5 次、`drones: False` 2 次（`drone_late_gaps ['2:17 +1.8s']` 这种）；最近一次 12-08 |
| `auto_cancel` | 5 / 67 | progress 里记过主会话连跑 15 次过 9 次（蟑螂茧回来又被打死，省 107 对线 150）；12-04、12-15 又挂过，是场景的进化腔放不下（`CantBuildLocationInvalid`） |
| `zerg_queens` | 4 / 61 | 11-26、12-06 |
| `safe_placement` | 2 / 12 | 12-14、12-15，`verdict: FAIL notes []`（没写为什么） |
| `protoss_shield` | 2 / 47 | `once: False`（11-26，两次） |
| `sim-t-tvz211` | 3 / 86 | 两次是机器被占、超过墙钟上限；12-15 一次是 `[auto: refused] the game refused 1 command(s)` |
| `kite_amove` | t-arena 只跑一部分时挂（12-14），整组跑不挂 | `scenarios/changed.py` 的说明里有 |

全部场景运行（含开发时手跑）里失败率高的：`banelings` 13.5%（156 次），`zerg_deploy` 24%，`lowhp` 21%，`zerg_transfuse` 27%，`terran_scan` 50%（30 次里 15 次，多在开发期）。

**基础设施**：`BUSY`（两个位都占着，等不到）、`REFUSED`、`ConnectionAlreadyClosedError`（11-27 `march_deploy`）、超过墙钟上限（11-26 的两局 simtest，机器被占）。这些不是测试本身的问题。

### 3.3 从来没在 lean 里失败过的

跑过 30 次以上、一次没挂的：`logcheck`、`macro`、`coach_steps`、`drain-terran`、`protoss_build`、`gas_plan-zerg`、`afford`、`afford-protoss`、`plan`、`scout`、`spend`、`group`、`banelings`（及 `-zerg`、`-protoss`）、`deploy_observer`、`deploy_overseer`、`protoss_pylons`、`protoss_repower`、`zerg_deploy`、`building_group`、`auto_step`；组里的 `storm`、`march`、`join`、`protoss_beam/feedback/shade/prismatic`、`terran_mule/scan/siege/yamato`、`zerg_bile/transfuse/home`。

“没挂过”不等于没用：它们多半是开发时手跑修好了才进套件，进了以后防的是别人的改动。git 和 progress 里找不到“lean 抓到别人的回归”的明确记录（失败几乎都是开发中的或卡在线上的）。所以这张表只和“重叠”一起看：**没挂过、又和别的项重叠的**，才是挪出 lean 的候选。

### 3.4 重叠

`covers:` 是手写的，粒度粗，只能当线索。逐项看过检查以后，真正重叠的是这些。

**同一个场景换种族**（场景代码一样，只是单位不同）：

| 项 | 秒 | 和谁重 | 它独有的 |
| --- | --- | --- | --- |
| `afford-protoss` | 27.7 | `afford` | 等水晶塔供上电再说 |
| `banelings-zerg` | 25.9 | `banelings`（人族机枪兵） | 小狗躲毒爆 |
| `banelings-protoss` | 27.8 | 同上 | 使徒躲毒爆 |
| `deploy_overseer` | 25.0 | `deploy_observer` | 王虫的监视形态 |

`banelings-workers`（矿区里的 SCV）是另一种情形，不算。`join`、`join-protoss`、`join-zerg` 都在组里，每个约 1 秒，不用动。

**一项里两局**：`auto_step`（开、关各一局，64 秒）、`map_bases`（Simple64、Simple96 各一局，58 秒）。“关”的那局证明开关关了什么都不做；开关本身在 `test_switches_in_game` 里每个种族都测了。

**虫族运营的检查重了三四遍**（看的是各场景报告里的检查名）：

| 检查 | `zerg_build`（77 秒） | `zerg_macro`（56） | `zerg_queens`（51） | `zerg_larva`（36） | `zerg_cocontrol`（33） |
| --- | --- | --- | --- | --- | --- |
| 注卵 | inject | inject_ok | inject_ok | | 注卵租约被抢回 |
| 闲置工蜂 | idle | idle_ok | | | |
| 补领主 | supply、overlords | opening_ok | | supply_ok、early_ok | |
| 带负载 | 整个 build | load_ok、mid_ok | | | |
| 独有 | build、banelings | share_ok（给人留幼虫） | 菌毯、分路、第三矿 | 幼虫不够的提醒 | 抢回 |

`zerg_macro` 只有 `share_ok` 是别人没有的。神族类似：`protoss_build`（79 秒）和 `sim-p-sentryblink`（101 秒）都打一整局神族 build，`protoss_build` 独有的是 `chrono_key_path`。人族的 `macro` 是精确的时间检查（补给、修理、闲置），simtest 只看标记，重叠不大。

**教练一家 10 局**：`coach`、`afford`、`afford-protoss`、`plan`、`scout`、`hints`、`building_lost`、`map_bases`、`spend`、`coach_steps`，合计约 330 游戏秒，其中约 230 秒是启动。它们各测一条规则，摆法都是“普通开局 + debug 推进”，不是 trials 场景，所以现在不能合进一局。

### 3.5 能合进一局的（离线查过）

`scenarios/trials.py` 的 `check_together` 不用开游戏就能判断几项能不能同局（种族、`micro_only`、feature layer、`needs_start`、配置冲突）。查了所有单独跑的 trials 场景：

| 合法 | 不合法（原因） |
| --- | --- |
| `t-micro` + `air_micro`（都是人族、`micro_only`） | `t-arena` + `air_micro`（`micro_only` 不同） |
| `carrier_kite` + `air_focus` + `armed_first` 一局（都是神族、`micro_only`） | 这三个进 `p-arena`（`micro_only` 不同） |
| | `terran_repair`、`zerg_deploy`：要普通开局（`needs_start`），只能当一组的第一个，而 `t-skills`、`z-arena` 的第一个已经是要开局的 |

合了以后少 3 次启动，约 −65 游戏秒，每项照样有自己的报告和判定。

### 3.6 nightly 和 value

`nightly` 127 项、约 67 分钟，**只完整跑过一次**（`runs/suite-nightly-20261201-105718`）；之后都是挑几项跑。`value` 35 次，多在 11-25 到 11-27。所以“挪到 nightly”现在等于“不跑了”，除非 nightly 有固定的时候跑（比如每次推送 origin 之前，或者每周一次）。

## 4. 守卫测试逼每个新功能加什么

最近 12 个改了 lean 清单的提交（`git log -- config/suites.yaml`），多数都改了这些地方（9 个新加了场景文件）：

| 地方 | 谁要求的 |
| --- | --- |
| `config/default.yaml` 一个开关和默认值 | 守则 7；`test_config_defaults`（Python 默认值要等于 yaml） |
| 一个新场景文件 + `scenarios/__init__.py` | 守则 7 |
| `config/suites.yaml` 一项 lean（新的一局，约 +25 秒） | `test_suite_covers`：每个 id、每个子开关（`FEATURES`）都要在某个 lean 项的 `covers:` 里，不然写进 `NOT_IN_LEAN` 说明为什么 |
| `tests/test_suite_covers.py` 的 `FEATURES` 一行 | 同上 |
| `config/changed.yaml` 规则 | `test_changed`：每个跟踪的文件、每个配置键都要被一条规则匹配 |
| `docs/assists.yaml` 中英文描述 + README 两张表 | `copilot docs --check`、`test_feature_tables` |
| 6–19 个新单测 | 守则 7 |
| 颜色和标签 | 守则 7 |
| `docs/progress.md` 一个偏差编号 | 守则 9 |

问题不在哪一条，而在叠起来：一个子开关（`fire_back`、`air_dodge`、`safe_placement`、`abandoned_depot`、`building_lost`、`map_bases`、`carrier_kite`、`air_focus`、`armed_first`……）就是一个新场景 + 一局新游戏。lean 三周从 27 项长到 74 项，主要就是这条。

另外发现 `covers:` 手写会走样：`spend` 场景明明测了“先跳过”和“升级空着”（它的检查 1、2），`covers` 只写了 `coach`；`NOT_IN_LEAN` 里还写着 `coach.build_skip`、`coach.upgrade_next` 是“只有单测”。

## 5. 提案

每项写：省多少（游戏秒是两路加起来的，首尾大约省一半）、覆盖丢了什么、要不要你定。

### A. 不丢覆盖（主会话可定，第二阶段直接做）

| # | 做什么 | 省多少 | 覆盖 |
| --- | --- | --- | --- |
| A1 | `test_gui.py` 拆成三个文件，共用的夹具进 `tests/fakes_gui.py` | pytest 墙钟约 −20 到 −40 秒（不再被一个文件卡住） | 不变 |
| A2 | 单测里不丢覆盖的合并和删除（附录 A，约 385 个），加上提速：缓存配置、少走模拟步、静态检查共用解析、`test_fakes` 用正则、runner 测试留约 13 次 | CPU 约 −88 秒 | 不变：删的是两边都读过的重复，收的参数化一次报出所有不对的行 |
| A3 | `copilot suite lean` 整套也用 `scenarios/changed.py` 的 `spread()` 分两路（最长的先排），不再用写死的两路 | 首尾约 −95 秒（1106 → 约 1010） | 不变，只是顺序 |
| A4 | 合局：`air_micro` 进 `t-micro`；`carrier_kite`、`air_focus`、`armed_first` 合成新组 `p-air` | 约 −65 游戏秒（首尾约 −30 秒） | 不变；每项照样有自己的判定。合之前每组单独跑 3 次，看会不会互相影响（12-14 `kite_amove` 只跑半组时挂过） |
| A5 | `covers:` 改对：`spend` 加 `coach.build_skip`、`coach.upgrade_next`，`NOT_IN_LEAN` 去掉这两条 | 0 | `--changed` 改这两条规则时只跑 `spend`，不再跑所有教练项 |
| A6 | `test_gui::test_the_window_settles_whatever_its_size` 改成“等到稳定为止，最多 N 秒”，不是固定等 0.3 秒 | 约 −1.5 秒 | 不变；机器忙时不再挂 |

做完 A：pytest 约 2800 个、墙钟估计 65–75 秒；lean 首尾约 995 秒，游戏秒约 1957。

### B. 有取舍（要 Steven 定）

每项可以单独批。

| # | 做什么 | 省多少 | 丢什么 | 我的建议 |
| --- | --- | --- | --- | --- |
| B1 | 换种族再跑一遍的 4 项挪到 nightly：`afford-protoss`、`banelings-zerg`、`banelings-protoss`、`deploy_overseer` | 约 −107 游戏秒（首尾约 −50 秒） | lean 里不再有：水晶塔供电再说“钱够了”、小狗和使徒躲毒爆、王虫的监视形态。你 11-26 说过毒爆“每个种族都要” | `afford-protoss`、`deploy_overseer` 挪；毒爆三项改用 C2（一局跑完，每个种族都留着） |
| B2 | 一项两局的只留一局：`auto_step` 只留“开”，`map_bases` 只留 Simple64 | 约 −55 游戏秒 | “关了什么都不做”在真游戏里的证明（`test_switches_in_game` 和单测还在）；Simple96 的三矿那一局（进 nightly） | 做 |
| B3 | `zerg_macro` 挪到 nightly | 约 −56 游戏秒 | 它的检查只有 `share_ok`（给你留幼虫）别人没有，这条有单测（`test_race_zerg_macro::test_the_share_counts_your_eggs_too` 等）；注卵、闲置、补领主 `zerg_build` 都查 | 做 |
| B4 | 单测里有小损失的（附录 B，约 100 个）：`test_step_cost` 的四份旧代码对照、`coach_steps` 每个 build 走一遍 49 → 每族 1 个、`auto_step_finish` 和 `finish_abandoned` 重的 5 个、`test_config_names` 36 → 12 等 | CPU 约 −16 秒 | 见附录 B 每条 | 做（`coach_steps` 那条和你 11-27 “build 验证一次就够了” 一致） |
| B5 | 卡在线上的 lean 项：`sim-p-sentryblink` 的 5:00 探机基准允许差 1 个；`auto_cancel` 的进化腔换个放得下的地方；`safe_placement` 失败时写出为什么；`zerg_build` 注卵检查的边再看一次 | 不省时间，省重跑 | 基准松一个探机 | 做；基准那条要你点头 |
| B6 | 定 nightly 什么时候跑：建议每次推送 origin 之前跑一次（现在 master 比 origin 多 62 个提交），或每周一次 | — | 不定的话，B1–B3 挪过去的就等于不跑 | 定一个 |

做完 A 和 B1–B3：lean 游戏秒约 1740，首尾约 875 秒（比现在少约 21%）。

### C. 更大的改造（可选，单独排期）

都要改场景代码，各需要半天到一天，第二阶段不做，你想要再排。

| # | 做什么 | 省多少 | 代价 |
| --- | --- | --- | --- |
| C1 | 教练一家（B1 以后剩 9 局：`coach`、`afford`、`plan`、`scout`、`hints`、`building_lost`、`map_bases`、`spend`、`coach_steps`）改成 trials 场景，并成 1–2 局 | 约 −170 游戏秒（首尾约 −85 秒） | 每个场景的时间线要改成“从当前状态开始”；一局里前面的规则可能让后面的规则不说话（冷却），要排顺序 |
| C2 | `banelings` 改成 trials 场景，4 项（三个种族加矿区 SCV）一局 | 约 −66 游戏秒，每个种族都留在 lean | 毒爆每波要清场；`banelings --compare` 一边 5 次 |
| C3 | `protoss_build` 的 `chrono_key_path` 检查搬进 `sim-p-sentryblink`，`protoss_build` 挪 nightly | 约 −79 游戏秒 | simtest 的检查多一条 |

全做完（A、B1–B3、C1–C3）：lean 游戏秒约 1480，首尾约 745 秒（比现在少约 33%）。

| 做到 | lean 首尾 | lean 游戏秒 | pytest 墙钟 |
| --- | --- | --- | --- |
| 现在 | 1106 | 2022 | 105–125（机器空时约 105） |
| A | 约 995 | 约 1957 | 估计 65–75 |
| A + B1–B4 | 约 875 | 约 1740 | 估计 60–70 |
| 再加 C1–C3 | 约 745 | 约 1480 | 同上 |

（lean 的估计是按最新一次的墙钟、每次启动 21.8 秒、两路最长先排算的；pytest 的估计是 CPU 合计 / 4 加启动。第二阶段用实测替换。）

## 6. 新功能要加什么：守则 7 的轻量版（提案，由 Steven 改 CLAUDE.md）

现在的守则 7：“新增行为时必须同时加：配置项（默认值）、单测、一个场景、标注颜色和标签。”

它的四样东西本身都对，问题是“一个场景”被守卫测试变成了“一局新的 lean”，而子开关也算行为。提议改成：

> 7. 新增行为时同时加：
>    1. **配置**：开关和默认值（`test_config_defaults` 管 Python 默认值等于 yaml，不再另写钉默认值的测试）。
>    2. **单测**：每个判断分支一个（开、关、边界）；只差数据的情形写成一张表，失败时一次报出所有不对的行。不为默认值、文案单独写测试；文案只在“这句话就是功能”时比，期望用消息模板拼。
>    3. **游戏里的验证**：只在行为取决于游戏怎么反应时（指令收不收、时间、寻路、游戏数据）。写成 trials 场景，并进同种族、同类的现有一局（`t-arena`、`p-arena`、`t-micro`、`t-skills`、`z-arena`、`p-air`）；新开一局要在 `config/suites.yaml` 的注释里写为什么合不进。子开关（`x.y`）不新开场景：在父行为的场景里加一个试验，或者只靠单测。
>    4. **颜色和标签**：只给会接管单位的行为（叠加层上要分得清是谁）；教练的规则不用。
>
> lean 的首尾不超过 15 分钟。超了，新的一项要先合进现有一局、替换掉一项，或者进 nightly。

配套的守卫测试改动（主会话可做，等你批守则）：

- `test_suite_covers`：只要求行为和助手的 id 在 lean 的 `covers:` 里；子开关（`FEATURES`）不再要求，`NOT_IN_LEAN` 里那几条子开关的说明随之去掉。`FEATURES` 表留着当说明，`--changed` 还用它选项。
- 不加新的守卫。lean 的 15 分钟写进 CLAUDE.md 的“测试时长”一节就够，不做成测试（墙钟在 CI 里量不准）。

## 7. 第二阶段怎么做、怎么证明

在 `claude/test-review` 分支上做，不推送，合并由协调会话在你同意后做。

1. **pytest，按领域各一个提交**：A1（拆 `test_gui`）先做，然后 A2、A6 和批了的 B4，按微操、运营教练、种族配置、工具界面四块。每个提交后全量 pytest。
2. **lean**：A3（`spread()`）、A4（合局）、A5（`covers`）和批了的 B1–B3、B5，改 `config/suites.yaml`、`scenarios/suite.py`，`tests/test_suite_covers.py` 跟着改。新组 `p-air` 和加了 `air_micro` 的 `t-micro` 各单独跑 3 次（每次一条命令，不到 2 分钟）。
3. **证明**：
   - pytest：改之前和改之后在同一台机器、同样的负载下各跑一次全量，比个数和墙钟。
   - lean：最后整套跑一次，要全过；比首尾时间和游戏秒（现在 1106 / 2022）。
   - `ruff check .`、`ruff format --check .`、`mypy copilot spikes scenarios`、`copilot docs --check`。
4. **记录**：`docs/progress.md` 写偏差 343（或下一个空号）：做了什么、量到的前后数字、哪些覆盖挪到了 nightly。守则 7 和 CLAUDE.md 不改，只在这里提。

要你定的：A 整批批不批（不丢覆盖，但 A2 要删测试，按你的要求批了才动）；B1–B6 各批不批；守则 7 的新写法；C 要不要排。

## 8. 第二阶段做了什么（2026-12-16，A 批）

Steven 批了 A 批，B、C、守则 7 没动。细节和每条改动在 `docs/progress.md` 的偏差 343。

| | 改之前（master f959f36） | 改之后 |
| --- | --- | --- |
| pytest 个数 | 3184 | 2805 |
| pytest 墙钟（同一台机器交替跑） | 110–131 秒（3 次） | 74–85 秒（4 次） |
| lean 命令 | 54（56 次启动游戏） | 51（53 次） |
| lean 首尾 | 1106 秒（`suite-lean-20261216-084842`） | 1136 秒（`suite-lean-20261216-111021`，74 项全过）；其中约 100 秒在等套件外占着的游戏位，去掉约 1035 秒 |

和第 5 节的估计比：

- pytest 没到 65–75 秒的估计。估计时没算收集：每个进程收集 3184 个测试要 23 秒，主要是 pytest 重写 assert，桌面版的 shell 不让它缓存。只删改测试是 91–95 秒，加了缓存（偏差 343）以后 74–85 秒。Steven 自己的终端本来就有缓存，在那里量的数字会更低，这次为了不打扰他的对局没量。
- A2 第一遍删多了：两个审查子代理逐条对过，19 处其实没有别处覆盖或被削弱，全部放回，最后是 2805 个。
- lean 只量了一次，那次机器比基线那次忙（两次都有的命令慢约 5%），还有两项等了约 100 秒的游戏位，所以和第 5 节的约 995 秒不好直接比；合局省的约 64 游戏秒和估计的 65 对得上。
- A4 合局查出场景框架的两个毛病（`debug_fast_build` 是开关；`ready()` 把游戏时间当成从摆兵起的秒数），改了才稳定；还查出一个产品问题（航母补拦截机时被接管，恢复命令被游戏拒绝），记在偏差 343，没改。

## 附录 A：单测里不丢覆盖的（A2）

“删”是两边都读过的重复；“合”是同样的设置跑两遍，合成一个测试；“收”是参数化收成一个测试、一次报出所有不对的行；“提速”不删测试。

**微操、租约、账本**

- 删：`test_auto_deploy::test_a_mine_gets_your_attack_as_a_move_and_still_deploys_on_the_way`（三条检查都在 `test_your_far_order_undeploys_it_and_is_carried_out` 和 `test_the_review_cases` 里）；`test_auto_deploy::test_an_order_to_one_unit_alone_deploys_it_where_it_stops`（和 `test_your_own_deploy_or_undeploy_is_respected` 第三段一样）；`test_auto_deploy::test_every_race_deploys_its_rows_in_a_game[terran]`；`test_effect_dodge::test_its_request_is_in_no_lease_cap_unless_capped`；`test_zerg_scenarios_run::test_a_game_error_is_a_fail_and_exit_1`（是 `test_shared_scenarios_run::test_a_game_error_is_exit_1_and_never_a_pass` 的前一半）。
- 合：`test_auto_join::test_protoss_a_retreat_is_respected_and_shields_count` 并进 `test_a_retreat_is_left_alone_even_when_winning_and_a_move_in_is_not`（护盾那一行进 `test_health_counts_and_unknown_types_have_a_value`）；`test_lease_manager` 的两个 rule5 “不限额”；`test_controls` 的总开关和 kill switch、两个 FakeListener；`test_arena` 的两个 keep_map；`test_group_orders` 三个同一流程的 3 → 1；`test_auto_join` 四个“不算打架” 4 → 1；规则 0 的四个（`test_lease_manager` 两个、`test_unorderable` 两个）4 → 2；`test_race_protoss_assists`、`test_race_terran_skills`、`test_race_terran_yamato` 里同设置的几对；`test_shared_scenarios_run` 和 `test_zerg_scenarios_run` 合成一张带种族列的表。
- 收：`test_lease_manager::test_invariant3_no_lease_outlasts_max_loops` 3×4×3 = 36 格 → 1 个测试里循环（−33）。
- 钉 yaml 的：`test_kite`、`test_unseen_fire`、`test_march_safety`、`test_march_front`、`test_fire_back` 的“默认值和名字”测试，只留校验的部分，名字只由 `test_wiring::test_the_names_are_the_ones_written_by_hand_before` 钉一处（或者把它换成“每个 id 都有短名和中文名、不重复、顺序对”的规则）。
- 提速：`test_race_terran_yamato` 两个各建 7–8 局、每局走 1 秒，改成每例走一步。

**运营、教练**

- 删：`test_auto_group::test_the_pause_rule_off_updates_at_any_step`；`test_auto_group::test_the_when_defaults_are_the_yaml_s`、`test_the_mixed_default_is_on_in_the_yaml_too`（`test_config_defaults` 管）；`test_auto_step_finish::test_the_orders_and_the_config_are_real` 并进 `test_finish_abandoned` 的同名测试。
- 合：`test_gas_plan` 四个跑同一段“抽到 0”的 3 个（−3）；`test_auto_group` 和 `test_auto_group_buildings` 的三个总结行 → 一张表、三个校验 → 一个；`test_macro` 的三个两矿平衡 → 一张表，`test_auto_supply_done_once_constructing` 并进 `test_auto_supply_when_the_builder_leaves`；`test_build_afford` 一对；`test_coach_spend::test_an_idle_lab_is_told_the_next_level` 并进 `test_an_upgrade_line_twice_at_most`。
- 提速（约 −25 秒）：`test_gas_plan` 每个测试模拟约 80 游戏秒、每 2 帧一步：测试配置里缩短 `watch_s`、`min_change_s` 和各种等待，或每 8 帧一步；`test_coach_spend` 没有检查的长段每 2 秒一步；直接 `load_config()` 的换成 `fakes.config()`；`test_macro`、`test_auto_gas` 等满一整个等待时间的，在测试配置里把等待缩短；`test_plan_names` 每个 build 读一次消息文件，改成每族一次。

**种族、配置、语言、组队**

- 删：`test_race_zerg::test_zerg_is_supported`（`test_races::test_terran_is_supported` 改成三族都查）；`test_race_zerg_macro` 两个重复的（`test_after_the_13_overlord_it_keeps_ahead_at_once`、`test_the_target_counts_extractors_and_eggs`）；`test_race_zerg_queens` 两个（`test_a_creep_queen_you_moved_is_not_walked_back`、`test_your_group_order_keeps_the_walk_back`）；`test_race_zerg_larva::test_larva_piling_up_still_says_make_units`（是 `test_race_zerg_coach::test_larva_piling_up_is_idle_production` 的子集）；`test_race_zerg_team::test_an_allys_unit_is_no_threat`（只测了假的 `snapshot()`）；`test_race_zerg::test_the_matchup_picks_the_zerg_build`；只拿常量比它本身由来的枚举的两个（`test_rules_static::test_rule3_ability_constants_are_the_named_abilities`、`test_race_zerg::test_larva_makes_drones_overlords_and_the_army`）；坏配置里和 `test_config_names` 一模一样的 5 例；`test_teams` 走同一分支的 3 例；`test_switches_in_game::test_skip_and_upgrade_have_english_names`；`test_team_vs_more::test_the_carrier_build_is_protosss_default_in_2v3_and_2v4`；`!repair auto` 在三处测，留 `test_races` 那处。
- 合：`test_race_zerg_macro` 一对、`test_race_zerg_larva::test_the_overlord_report` 并进同一局；`test_switches_in_game::test_the_listing_functions` 和 `test_languages::test_status_and_help_in_each_language`；命令行的 5 个（`test_assists` 两个、`test_random_race` 三个）→ 2 个。
- 收（约 −250 例）：按 build 的 4 个测试 196 → 49 → 1 个每 build 一行的检查；`test_config::test_shipped_defaults` 52 → 1；`test_switches_in_game::test_each_new_behavior_is_an_assist` 23 → 1（改成遍历所有助手，更严）；`test_unit_forms` 11 → 1；`test_rules_static` 的 rule5 8 → 1、rule7 3 → 1；`test_languages::test_chinese_is_the_default` 4 → 1；`test_switches_in_game` 里与种族无关的“游戏里开关规则”12 → 3。
- 提速（约 3–4 秒）：`test_rules_static` 各检查共用一份解析；rule7 的 `_test_text()`、`load_suites` 缓存；多次读配置的（`test_team_vs_more`、`test_teams`、`test_config`、`test_race_protoss`）读一次；`test_feature_tables` 共用目录。

**测试工具、界面、进程**

- `test_gui`：拆成三个文件（A1）；删 `test_a_remembered_f9_scout_key_starts_on_ctrl_e[f9, ctrl+f9]`（`test_launcher::test_a_remembered_f9_scout_key_is_dropped` 已测，下拉框由 `test_the_scout_choices_in_the_window` 测）；同一流程的合并：记住上一局 + 助手记住和重置、显示 + 屏幕、组号 + 探路键、两个图标、两个“没有图片”、三个地图预览、几个下载、`fits_the_screen` 6 → 3 例（留最紧的 1366×768 两例和 1920×1080 100%）、单窗口的测试并进已经走到那一步的测试。约 −24 个、窗口约 81 → 50 次、约 −37 秒。
- `test_display`：三个 runner 测试 36 次 `run_copilot_game` → 约 13 次（交互的 3–4 例、无人值守 1 例、控制台行），约 −10.5 秒；`test_unattended_commands_take_no_display` 和 `test_screens` 的同名测试由 `test_command_line::test_every_command_keeps_its_options` 管（−4）。
- `test_integrate`：a+b 合并跑了三遍，合成两遍；超时那个用 monkeypatch，不用真的睡（约 −4.5 秒）。
- `test_processes` 截止时间 3 秒 → 1.5 秒；`test_suite::test_a_real_command_past_its_deadline_is_killed` 删（`test_processes` 测了杀进程，`test_suite` 另一个测了接线）；`test_fakes` 用正则（−2.5 秒）。
- 其他：`test_cli::test_fails_fast_without_sc2` 两例和别的例子同路径；`test_voice_chat::test_a_line_the_queue_drops_is_not_in_the_chat` 去掉种族参数；`test_command_line` 两个重构遗留的源码 grep；几个只钉默认值的配置测试只留校验。

## 附录 B：有小损失的（B4，要你定）

| 测试 | 丢什么 | 省 |
| --- | --- | --- |
| `test_step_cost` 的四个新旧对照（auto_repair、plan、coach、fights）和 `test_late_game_snapshots_are_varied` | 和重构前代码答案一样的证明（偏差 280–284，一次性的）；`test_near_answers_as_a_scan_of_every_point` 等真正的性质测试留着 | 约 13 秒，−5 |
| `test_coach_steps::test_every_build_is_said_step_by_step` 49 → 每族 1 个 | pytest 不再把每个 build 模拟一遍（你 11-27：build 验证一次就够） | 约 2 秒，−46 |
| `test_auto_step_finish` 里和 `test_finish_abandoned` 走同一个 Finisher 的 5 个 | AutoStep 自己在这几条路上的接线 | −5 |
| `test_config_names` 36 → 每种名字类型 1 例（约 12） | 某个字段的类型被改回普通 `str` 时看不出 | 约 1.4 秒，−24 |
| `test_macro::test_a_damaged_barracks_gets_no_scv_a_tank_and_a_cc_do` | 兵营不修在整条流水线上的检查（单元层面还在） | −1 |
| `test_group_orders::test_two_unit_order_still_takes_back_with_the_cooldown` | 两个单位的抢回，端到端 | −1 |
| `test_auto_join::test_zerg_a_hopeless_fight_is_not_joined` | 虫族的价值加和 | −1 |
| `test_effect_dodge::test_a_battlecruiser_and_a_viking_under_two_biles_both_dodge_at_once` 并进八个机枪兵那个 | 流水线上飞行单位躲胆汁 | −1 |
| `test_pipeline::test_dead_unit_lease_ends_without_a_command` | 流水线层面“死了不发指令”（租约管理层面还在） | −1 |
| `test_random_race::test_the_bot_takes_the_race_sc2_gave` 3 → 1 | 每个种族接手时的 build 总结 | −2 |
| `test_s3_outcome`、`test_s3_schedule`（17 个） | S3 已经结案（a）；以后不再跑 S3 才删 | −17 |

## 数据从哪来

- pytest：`--durations=0 --junitxml`（3184 个，125 秒，机器上同时有游戏）；`worksteal` 对比一次；每个测试的时间按文件加总。
- 语法树：`tests/test_*.py` 里所有函数和 `assert` 用 `ast` 分类（只比配置值、整句中文）。
- 套件：`runs/suite-*/summary.json` 259 个（每项的结论、墙钟、重试、组）；失败项日志的最后几行；`runs/scenario-*/scenario.json` 约 1800 个的结论。
- 能不能同局：直接调 `scenarios.together.part_of` 和 `scenarios.trials.check_together`，不开游戏。
- git：`git log` 里 `def test_` 的数目；改了 `config/suites.yaml` 的提交各改了哪些文件；`docs/progress.md` 里“偶发”的记录。
- 单测的重复：四个只读的子会话按领域读了全部 170 个测试文件，主会话抽查了它们说的重复。
