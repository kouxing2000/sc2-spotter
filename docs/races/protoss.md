# 神族（protoss）

这个文件归神族会话：进度、与设计文档的偏差（编号 P1、P2……）、需要 Steven 在键盘前做的步骤。能改哪些文件见 `docs/progress.md` 的“神族、虫族会话：各自能改哪些文件”。

## 神族支持（2026-11-23）

Steven 要另外两个种族，由并行的会话来做；神族这边照人族已有的副驾做一套。他的决定：自动星空加速、自动注卵都要（"Yes, both"），所有自动行为默认 auto；人族不要自动矿骡；先用示例 build。

**做了什么**

- `copilot/races/protoss.py`：神族的 `PROFILE`、`SETTINGS`（`ProtossConfig`）、`macro` 工厂。
  - 农民 PROBE，主城 NEXUS，气矿 ASSIMILATOR / ASSIMILATORRICH，人口建筑 PYLON（`PROTOSSBUILD_PYLON`，2x2）。
  - `builder_stays=False`：探机放下水晶塔就走，auto_supply 的租约在指令被接下后结束，`prior` 让它回去采矿。
  - 别名：GATEWAY 也算 WARPGATE，ASSIMILATOR / ASSIMILATORRICH，PYLON / PYLONOVERCHARGED，WARPPRISM / WARPPRISMPHASING，OBSERVER / OBSERVERSIEGEMODE。
  - `non_army`：ADEPTPHASESHIFT（使徒的影子）、INTERCEPTOR、DISRUPTORPHASED（干扰者的球）、ORACLESTASISTRAP（静滞陷阱）、OBSERVER、OBSERVERSIEGEMODE。
  - `escorts=False`：探机不会修，没有“跟着机械部队”的事。
  - `chat_words`：`!chrono`（auto_chrono），另外 `!probe` 等于 `!scv`，`!pylon` 等于 `!supply`。
  - `coach=ProtossCoach`。
- 运营行为（`macro`）：
  - `idle_worker`、`auto_supply`、`auto_worker`：共用的类，用神族的名字和数值；
  - `auto_chrono`：神族自己的（`copilot/races/protoss_chrono.py`）；
  - 没有 `auto_repair`：`!repair auto` 会说“这个种族没有自动修理”。
- `auto_chrono`（守则 7：配置、单测、场景、标签 `AI-chrono`、颜色 [160, 120, 255]）：
  - 星灵枢纽能量 ≥ `energy`（50）+ `keep_energy`（0），就对一个忙着的建筑放星空加速（`EFFECT_CHRONOBOOSTENERGYCOST`）。
  - “忙着”：有指令（在造、在研究）；折跃门要等到所有通电的折跃门都在冷却才算（下面的 WarpTracker：游戏不说是哪一个在冷却，都在冷却时挑哪个都对）。已经有 `CHRONOBOOSTENERGYCOST` buff 的、副驾 `pending_s`（1.5 秒）内刚加速过的不算。
  - 按 `targets` 的顺序挑：控制核心（折跃门科技）、锻炉、暮光议会、机械研究所、舰队航标、圣堂档案馆、机械台、星门、星灵枢纽（探机）、折跃门、传送门。几个枢纽同一步各加速一个不同的。
  - 刚空闲不到 `fresh_idle_s`（1 秒）的枢纽不出手：auto_worker 马上要在它那里造探机，星空加速的租约结束后有 1 秒冷却，会把探机拖后。
  - 租约在枢纽上（`structures`），下一步就结束，`keep`。人 3 秒内命令过的枢纽不碰（守则 4）。
  - remind：枢纽有能量、又有忙着的建筑时说“可以星空加速”，最多每 20 秒一次。off：什么都不做也不说。
  - 不花矿，不用 `Budget`。
- 折跃门（`copilot/races/protoss_warpgates.py` 的 `WarpTracker`，见 P2）：
  - 折跃门从来没有训练指令，快照看不出它闲不闲；SC2 5.0.17 别的地方也看不出来（P2 的试验）。
  - 数折跃：折跃进来的兵一出现就是“正在折跃”（build_progress < 1），传送门造出来的兵出现时已经造好。每个新的折跃单位占一个折跃门，占多久按 `warpgate_cooldowns`（狂热者 20 秒，实测；其余未核实）。
  - 空闲的折跃门 = 通电、完工的折跃门 − 还在冷却的折跃次数；是哪几个不知道，教练就当 tag 最小的那几个空闲。
  - 快照里单位没有 build_progress（都是 1.0），所以用共用钩子 `bot_query` 每一步读一次 bot（流水线之后，不算 on_step 时间）。只读，不发请求，不发指令。教练和 auto_chrono 各有一个。
- 教练 `ProtossCoach`（`copilot/races/protoss_coach.py`）：
  - 折跃门按 WarpTracker 数出来的空闲个数算空闲；之后 idle_production 跟人族兵营一样说“折跃门空闲：造追猎者”加快捷键，画面上 `Make: Stalker [S] at Warp Gate`。
  - 其余是共用的：补农民（枢纽）、卡人口（水晶塔）、build 步骤（auto_supply 在 auto 时水晶塔步骤跳过）。
- `config/races/protoss.yaml`：
  - `default_builds`：对虫 `stargate`，对人 `robo`，对神 `blink`，random `robo`。（这是最初的；2026-11-23 起是研究来的 `chargearchon`、`blinkcolossus`、`sentryblink`，random `robo`；2026-11-25 加了 2v2 自己的 `onebase`，见 `docs/progress.md`。）
  - `suggest`：WARPGATE、GATEWAY → STALKER、ZEALOT；ROBOTICSFACILITY → IMMORTAL、OBSERVER；STARGATE → VOIDRAY、ORACLE。WARPGATE 写在 GATEWAY 前面：两个都能造的兵，“在造”按传送门的训练指令数（折跃没有指令）。
  - `casters: {}`（见 P3）。
  - `hotkeys`、`labels`：标准布局，全部未核实。
  - `macro:`：auto_supply 标签 `AI-pylon`、`lead_s` 22（水晶塔 18 秒 + 走路，未核实）；auto_worker 标签 `AI-probe`。
  - `auto_chrono:`：上面的全部设置和默认值。
  - `autotest:`：见下面“autotest”。
- `config/races/protoss.zh.yaml`：兵种和建筑的中文名；`names`：自动星空加速、自动水晶塔；`reminders`：可以星空加速、“快卡人口了，造水晶塔”、“卡人口！造水晶塔”。
- `builds/protoss/`：三个示例 build，每个都有 `army:` 和 `armies:`。
  - `stargate`（PvZ）：开矿、星门先知，之后冲锋和攻防；
  - `robo`（PvT）：一门开矿、机械台、闪烁、巨像；
  - `blink`（PvP）：两门闪烁追猎，之后开矿和机械台。

**所有名字都在 burnysc2 7.3.0 里查过**（守则 3）：`RaceProfile.problems()` 和 `tests/test_races.py` 查 PROFILE 里的每一个；`AutoChronoConfig.targets` 加载时查；能力 `EFFECT_CHRONOBOOSTENERGYCOST`（3755）、`PROTOSSBUILD_PYLON`（881）、`NEXUSTRAIN_PROBE`（1006）、`HARVEST_GATHER_PROBE`（298）、`WARPGATETRAIN_ZEALOT`；buff `CHRONOBOOSTENERGYCOST`；升级 `WARPGATERESEARCH`、`CHARGE`、`BLINKTECH`、`ADEPTPIERCINGATTACK`。

**测试**

- `tests/test_race_protoss.py`（25 个）：神族的值、设置、build、语音词；auto_chrono 挑目标、能量和保留、两个枢纽、刚空闲的枢纽、探机快造好的枢纽、折跃门冷却、重挑目标、remind 冷却；流水线里开局的探机、星空加速、水晶塔和探机回去采矿；人刚命令过的枢纽；`!chrono remind/off`、`!probe`、`!pylon`、`!repair`；WarpTracker 数折跃、读 bot 不发请求、`bot_query` 不发指令；教练的折跃门、传送门、补农民、“造水晶塔”。
- `tests/test_races.py`（共用约定）现在也把神族当成已支持来查。
- pytest、ruff、mypy 的结果见下面“结果”。
- 另外一处改动：auto_chrono 不用“探机快造好了”的枢纽放（`finish_guard_s`，1.2 秒）。`protoss_build` 第一次跑时，星空加速的租约冷却（1 秒）让 9 个探机晚了最多 1 秒；加了以后整局只晚了 0.7 秒。

**场景**（`scenarios/__init__.py` 神族那一行下面）

- `copilot scenario protoss_macro`：空闲探机去采矿；放一个水晶塔、放下后探机马上回去采矿；枢纽能造就造探机；枢纽在造、有 50 能量就被加速；一个传送门（debug）由合成人类造狂热者，要被加速；一个折跃门（debug，全部升级），教练数到它空闲要在画面上说 `... at Warp Gate`，合成人类折跃一个狂热者后，auto_chrono 要数到它在冷却并加速它；最后传送门造完狂热者自己变成折跃门，游戏要继续跑（见下面“发现的共用问题”1）。
- `copilot scenario protoss_cocontrol [--trials N]`：`scenario cocontrol` 的四种抢回，换成探机去放水晶塔的租约（神族没有修理租约），带 3 个追猎者：single、group（租约保留、bot 重发、放下后恢复成人的编队命令）、select、unleased。
- `copilot scenario protoss_build`：负载测试。合成人类照默认的 PvZ build（`stargate`）打：探机放建筑再排队回去采矿、气矿一次派 3 个、研究和兵在建筑上下、控制核心以后所有空闲的兵营一直出兵（折跃门找开阔、有电的地方折跃）；副驾同时做运营。查：开局以后的卡人口、枢纽缺农民时空闲的秒数、空闲探机、星空加速有没有用在枢纽以外、build 做完了多少、账本、错误。不开 realtime，6 分钟游戏时间。“缺农民”按副驾自己的目标算（auto_worker 的：每个基地往后看的需要，气矿按 auto_gas 的计划），探机连气矿里的一起数（SC2 的工人人口）；另外查副驾没有多造（`probes_not_over`）。2026-11-24 以前按 SC2 的理想数（16 + 每个气矿 3）和看得见的探机算，计划少要一个采气、两个探机在气矿里时就算“缺”，副驾对的时候也判 FAIL（偏差 105）。
- `copilot scenario protoss_pylons [--compare]`：副驾放 8 个水晶塔，查间隔、每个供电范围里能不能放传送门、离开矿区和斜坡、人放的水晶塔不动（P12）。`--compare` 再用共用的放法打一局对比。

**每个测试多长时间**（Steven 2026-11-23："单个测试的时间不能超过3分钟"；墙钟时间含启动 SC2，2026-11-23 晚上量的）

| 测试 | 游戏时间 | 墙钟 |
| --- | --- | --- |
| `scenario protoss_pylons` | 12–15 秒（上限 60 秒，整局 90 秒） | 一局约 20 秒；`--compare` 两局，整条命令 45 秒（第二局是共用放法的对比，它的 FAIL 不算） |
| `scenario protoss_macro` | 51 秒 | 23 秒 |
| `scenario protoss_cocontrol` | 39 秒 | 22 秒一轮（`--trials 3` 约 70 秒） |
| `scenario protoss_build` | 6 分钟（上限 7 分钟） | 65–73 秒，最长的一个（共用放法那局 93 秒） |
| `autotest --fast`（神族） | 3 分钟 | 约 37 秒一局；对三个种族各一局约 2 分钟 |
| `pytest tests/test_race_protoss*.py` | — | 10 秒（50 个，最慢的 0.9 秒） |

不再跑 realtime 的 autotest。

**测试怎么做（2026-11-23，Steven："keep mining, what is the test point"，"can you think about how to make those test more efficient"，选了 "Yes, do it"）**

- 无人值守的 autotest 只是“没人玩”的耐久测试：前 40 秒以后就只剩采矿。它唯一离不开 realtime 的检查是 on_step p95。
- 所以：每个种族只打 1 局 realtime 的 autotest（看 on_step），其余都用 `--fast`；对手种族对一个不出兵的 5 分钟局几乎没影响。
- 有负载的检查放进 `protoss_build`（一局 fast 大约 1.5–2 分钟），代替那几局只看采矿的 realtime。
- 共用工具的改进建议发给了主会话（一次拿锁跑完对手矩阵、固定随机种子、`autotest.minutes` 之后的 `min_workers` 不算失败）；同一份计划也发给了虫族会话，免得两边重复做。

**与设计文档的偏差（守则 9）**

- P1. **自动星空加速 `auto_chrono`**：设计里没有（第 1 节的非目标里也没有自动施法）。Steven 2026-11-22 说 "Yes, both"，所以加了，默认 auto，`!chrono off|remind|auto`。挑目标的顺序、`fresh_idle_s` 都是照常见打法定的，Steven 没看过，写在 `protoss.yaml` 里可以改。
- P2. **折跃门的冷却靠数折跃**（守则 9：以 API 为准）：
  - 开始的做法是 `get_available_abilities` 看 `WARPGATETRAIN_ZEALOT`（burnysc2 自己的例子也这么做）。2026-11-23 用一个一次性的探针局试了：折跃一个狂热者以后，这个能力一直都在列表里；冷却期间再折跃，游戏回 NotEnoughCharges（21），+4 到 +19 秒都被拒，+21 秒才接受。折跃门没有指令、没有 buff、weapon_cooldown 是 0；用原始指令折跃也不会回显在观察的 actions 里，没法知道是哪个门用的。
  - 所以改成数折跃（上面的 WarpTracker）。已知的不准：被星空加速的门实际冷却更快，副驾会晚一点才说它空闲；取消的折跃也算到冷却结束；冷却时间除了狂热者都没核实。
  - auto_chrono 只在所有通电的折跃门都在冷却时才加速折跃门（那时挑哪个都对）；人一轮把门都用掉的时候正好是这样。
- P3. **神族没有 `casters`**：教练的 energy_ready 对神族不说话。枢纽的能量归 auto_chrono：auto 时它自己放，remind 时它说“可以星空加速”，off 时不说。要是再让教练按 50 能量提醒，auto 时也会一直说（教练看不到 auto_chrono 的模式）。
- P4. **水晶塔放的位置**：找位置的中心跟补给站一样（主矿里、离开斜坡和矿区 `base_offset` 7）。原来位置也跟补给站一样，一个挨一个；2026-11-23 晚上改成分散放，给传送门留地方，见 P12。`lead_s` 改成 22（水晶塔 18 秒 + 走路，未核实）。
- P5. **只有放水晶塔的探机马上回去采矿**（`quick_return_after`，跟人族只对补给站一样）。人让探机放别的建筑（传送门等），放完它会空闲 `idle_s`（6 秒）再被派去采矿，给人留时间接着用它造下一个。
- P6. **“不算部队”里有观察者**：它不能打，auto_join、low_hp_retreat 本来就不会动它；放进去以后也不算规则 5 的部队数，新造一个不会触发自动编队。敌人的拦截机也不算“在打架”，航母本体离得远时 auto_join 不会因为拦截机去打（已知、少见）。
- P7. **屏幕上的标签是 `AI-probe`、`AI-pylon`、`AI-chrono`**；状态行的短名还是共用的 `scv`、`supply`（`copilot/overlay/draw.py` 是共用文件），神族的 `chrono` 已经有了。语音名字：auto_supply 改叫“自动水晶塔”，auto_worker 还是“自动造农民”。
- P8. **快捷键全部未核实**（跟人族一样），见下面的清单。
- P9. **没供电的建筑**：快照里看不到供电。
  - 原来：一个在造东西、但水晶塔被打掉的建筑，auto_chrono 还会给它加速（浪费 50 能量）；教练也会把没供电、空着的传送门当成空闲。
  - 2026-11-23 晚上改了：auto_chrono 和教练都在 `bot_query` 里读 bot 的 `is_powered`（`protoss_warpgates.unpowered`，只读，不发请求；枢纽、水晶塔、气矿不需要供电，不算）。没供电的建筑不加速，也不算空闲。晚一步（`bot_query` 在流水线之后）。
  - 验证：单测（`test_chrono_skips_a_building_whose_pylon_died`、`test_the_coach_does_not_call_an_unpowered_gateway_idle`）。`is_powered` 在游戏里读得到，WarpTracker 一直在用它（`protoss_macro` 通过）；没在游戏里专门打掉一个水晶塔试。
  - 折跃门不受影响：WarpTracker 本来就只数通电的。
- P11. **运营名额 4（共用的是 2）**：`protoss.yaml` 的 `lease: { macro_max_concurrent: 4 }`。神族有 4 个运营行为，再加上 idle_worker 的平衡，租约都很短（放水晶塔的探机走 2–3 秒，其余一步）。名额 2 的时候，两个去放水晶塔的探机占满了名额，两个枢纽都闲了 3 秒（`protoss_build`：auto_worker 被规则 5 拒了 32 次）；改成 4 以后 0 次。
- P10. **开局的第一个水晶塔先拿钱**（Steven 2026-11-23："supply block should be avoided as much as possible"，权衡让这个会话定："you decide for me"）：
  - 共用的 Budget 只在付得起时才占钱，开局加速过的探机每 50 块都先花掉，第一个水晶塔 17–19 秒才放，37 秒才好，人口 21 秒就满了（autotest 卡 15.1–15.5 秒）。
  - `copilot/races/protoss_supply.py`（继承共用的 AutoSupply）：开局（人口上限 < 31）剩的人口 ≤ `pylon_save_supply_left`（2，也就是第二个探机那时）、要造水晶塔但钱不够时，把现有的钱全占住，auto_worker 那一步造不了探机；同时先让 bot 找好位置。开局以后照共用的规则。
  - 结果（`protoss_build`）：第一个水晶塔 15.2 秒放下，开局卡人口 15.4 → 4.6 秒；代价是第二个探机晚了大约 4 秒。`protoss.yaml` 的 `pylon_save_supply_left: 0` 关掉。
  - 所以神族 autotest 的卡人口门槛改回共用的 8 秒（之前临时放到 18）。没再打 autotest（Steven 不要只采矿的局），数字来自 `protoss_build` 的开局，那一段跟 autotest 一样。
- P12. **水晶塔分散放**（Steven 2026-11-23："神族的农民造水晶塔的时候，要记得把它放得分散一点，不要挤在一起，否则兵营不好造"，他说的是传送门；`docs/progress.md` 偏差 100）。见下面“水晶塔分散放”一节。
- P13. **开局的水晶塔早一个人口**：`protoss.yaml` 的 `macro.auto_supply.early_supply_left: 4`（共用的是 3）。
  - 为什么：P12 以后 `protoss_build` 开局以后卡人口 1.1、1.9、1.3 秒（3 局都卡，都在 23/23），同一版代码关掉分散放（`pylon_placement.enabled: false`）两局都是 0.0。走路时间差不多（60–74 对 68 帧），是 20/23 以后 3 个人口 19–21 秒就用完，正好是 18 秒的水晶塔加走路，差一点就卡；分散放以后合成人类的 build 时间变了一点，3 局都落在卡的那边。
  - 改成 4 以后：`protoss_build` 3 局（左边 2 局、右边 1 局）开局以后都是 0.0，开局 4.6–5.4 秒（跟原来一样），枢纽缺农民只晚 0.0–0.7 秒；`autotest --fast` 对三个种族 3/3 PASS，卡人口 5.4–5.6 秒（只在开局，原来也是这样）。
  - 代价：第二个水晶塔的 100 块早几秒占住。第一个水晶塔照 P10（钱不够时 2 个人口才占钱），这条只让 auto_supply 早一点想要它。
- P14. **开局卡人口回到原来的 4.6 秒**（主会话 2026-11-23 晚上："Protoss supply block in fast autotests went up from 4.6 s to 5.4-5.6 s"）：
  - 原因：P12 第一个水晶塔也按分散的规则放，放在 (27, 54)；共用的放法给的是 (26.66, 53.75)。差 0.4 格，离它最近的采矿探机就换了一个，多走 10 帧（50 对 40），人口也早 6 帧满。固定种子的 `autotest --fast` 每局都多 0.8 秒。`early_supply_left: 4` 跟这个没关系：同一种子开和不开，事件一模一样。
  - 改法：第一个水晶塔（还没有任何水晶塔，人的也算，也没有在路上的）放在共用的位置（`pylon_placement.shared_first: true`）；从第二个起分散。
  - 结果：`autotest --fast --vs zerg,terran,protoss`（种子 1）卡人口 4.6 / 4.6 / 5.6 秒，跟 try-all 18644d7 一模一样（之前 5.4 / 5.4 / 5.6），3/3 PASS，p95 1.3–1.5 ms；`protoss_pylons` PASS（first 1、room 4、closer 5，6 格那档最近 6.0）。
  - `protoss_build` 原来不固定种子，同一版代码开局卡人口每局 4.6–5.6 秒不等，比不出前后。现在固定种子 1（`SEED`），三局对比：现在的代码、改之前的样子（共用放法 + `early_supply_left: 3`）、分散 + 3，开局都是 4.6 秒、开局以后都是 0.0；最近的两个水晶塔 6.0 / 2.0 / 6.0。
  - 赛后摘要的 `closest two` 按游戏实际放的格子算（共用放法给的 (26.66, 53.75) 实际在 (27, 54)），不再报 5.67。

**发现的共用问题（已报给主会话，共用文件不归这个会话改）**

1. **（已修，38da8d4）传送门自己变成折跃门时副驾崩溃**：`KeyError: 4115`。
   - 折跃门科技研究完以后，空着的传送门会自己变成折跃门。SC2 5.0.17 给这个变形的指令用了 ability 4115，burnysc2 7.3.0 的 AbilityId 里没有它。
   - `copilot/snapshot.py` 读 `unit.orders`（还有 `is_constructing_scv`）时，burnysc2 去查 `game_data.abilities[4115]`，KeyError，整局停掉。
   - `protoss_macro` 场景里每次都在 48.2 秒重现：场景在快照之前读原始 proto，记下 `GATEWAY:4115`。
   - 真人对局里，折跃门科技一好就会碰上。
   - 主会话那边修了：快照直接读 `unit._proto.orders`，不认识的 id 记进 telemetry `unknown_ids`。重跑 `protoss_macro` 到传送门变形：PASS，游戏没停。
   - 神族的场景代码也改成读原始 proto（`abilities()`、`boosted()`），不用 burnysc2 的 `Unit.orders` / `buffs`。
2. **（已修，b6395a4）补给建筑的租约碰到人的编队命令时不重发**：`copilot/macro/auto_supply.py`。
   - `step()` 每个租约只发一次指令，编队命令之后不会重发造水晶塔（人族的补给站也一样）；
   - 探机（`builder_stays=False`）这边，`done()` 把“造的指令被人的 MOVE 换掉”当成“放下了”，两步以后租约就结束了，探机跟着人的编队命令走，副驾另派一个探机去放。
   - `protoss_cocontrol` 的 group 三轮都没过（bot_resent）。
   - 主会话那边修了：租约保留、重发原来的造指令，放下以后恢复人的编队命令。重跑 `protoss_cocontrol`：group 三轮都 PASS（恢复编队命令用了 0.09–0.27 秒）。
3. **（已修，e43a9c6）编队命令之后重发了两次**：重发和编队命令在同一步，`following_group_order()` 用的是 `<=`，下一步又发一次；SC2 不回显重复的那一次，`protoss_cocontrol` 每个 group 轮次多 1 个 echoes_missing。
4. （已修，3debae1）合成人类不能命令建筑。
5. （已修，90f0b24、ae9ac66）共用测试假设神族、虫族没有资料；虫族 worktree 的 pytest 曾经不拿机器锁就启动了 SC2。
6. **（已修，7533cf9）分矿刚好时，副驾自己的平衡指令被当成人的命令**：2:42 分矿刚好，idle_worker 把主矿多的 3 个探机派到分矿的矿上（HARVEST_GATHER_PROBE）；下一步这 3 条的回显没对上账本，被当成人的命令（signal A），租约按“人抢回”结束、3 秒人类冷却，echoes_missing 3。后面几轮平衡都对上了。猜是分矿的矿那时还是快照（看不见），回显里的目标 tag 跟发出去的不一样。主会话改了：idle_worker 优先挑看得见的矿，账本按位置也能对上换了 tag 的目标。重跑 `protoss_build`：账本 70/70、0 missing，没有误判成人的命令。
7. **（已修，8940bac、37b1939）农民不会转到分矿**，修的时候又出了一个崩溃（两个基地多出来的一样多时排序比较 UnitView）。现在 idle_worker 会把多的农民转到有空位的基地，`protoss_build` 的饱和检查过了。

## 水晶塔分散放（2026-11-23 晚上，P12，偏差 100）

Steven（睡前）："神族的农民造水晶塔的时候，要记得把它放得分散一点，不要挤在一起，否则兵营不好造"（兵营指传送门）。

**原来**：共用的放法（`copilot/bot.py` 的 `default_supply_spot`，burnysc2 的 `find_placement`，`placement_step=2`）在找位置的中心附近找第一个能放的格子，每个新水晶塔都贴着上一个。人族的补给站照旧用它。

**现在**：`copilot/races/protoss_placement.py`，经 `ProtossSupply.find_spot`（bot 的放置钩子：auto_supply 有 `find_spot` 就用它，没有就用共用的）。只管副驾自己的水晶塔；你放的不动，只是副驾也跟它隔开。

第一个水晶塔（还没有任何水晶塔，人的也算，也没有在路上的）放在共用的放法给的位置（`shared_first`）：没有可以隔开的，而且 P10 的开局是照那个位置调的。原来第一个也按下面的规则放，位置差 0.4 格，挑到了另一个探机，多走 10 帧，fast autotest 的开局卡人口每局多 0.8 秒（4.6 → 5.4 秒）。

从第二个起，在找位置的中心（还是 `base_offset` 7）`search_radius`（14）以内，一个 2×2 的位置要：

- 在主矿的高地上（从出生点按高度漫填，`main_area`，每局算一次）。第一局没有这条：半径够到了主矿悬崖下面，探机要绕斜坡走，8 秒的租约到时，同一个位置被反复给出。
- 能放（地图的放置网格），不压在任何建筑、矿、气、石头上，也不压在计划中的建筑上（探机身上带坐标的建造指令，人的也算；刚派出去的水晶塔）。
- 跟任何建筑之间空 `structure_gap`（1）格，不贴着。
- 离每个水晶塔（自己的、任何进度的、计划中的）至少 `min_spacing`（6）。主矿放满了（Simple64 的主矿 572 格，放 5–6 个），按 1 格一步降到 `min_spacing_floor`（4）。
- 离每条“主城到矿/气”的线至少 `mining_clearance`（2.5）：矿区和采气的路。离斜坡和斜坡口（顶上再往里 `ramp_approach` 5）至少 `ramp_clearance`（4）。
- 供电范围里能放下 `gateway_slots`（2）个 3×3 的传送门（中心在供电半径以内、格子能用、互不重叠、不压水晶塔）。供电半径从 API 读（`power_sources`），还没有水晶塔时用 `power_radius` 6.5（未核实）。
- 一个位置给过 `spot_tries`（2）次还没造起来，就不再给。

挑法：每个间隔档，离中心最近、有传送门空间的 `verify`（8）个在前，没有空间的在后，一次批量问游戏（`can_place`），第一个游戏说能放的就是。都不行，再问一次“packed”（不管间隔和空间，其余照旧）；还不行才用共用的放法，所以这条规则不会造成卡人口。每次回答记一条 `pylon_spot` 事件（位置、档、间隔、空间、耗时），赛后摘要多一行 `pylon spots: N, closest two X apart (setting 6.0); room 5, closer 5`（`summary.json` 的 `placement`）。`pylon_placement.enabled: false` 回到共用的放法。

**场景** `copilot scenario protoss_pylons [--compare]`：不开 realtime，`debug_all_resources`、`debug_fast_build`（水晶塔一放下就好，供电范围马上是真的）；合成人类在 4 秒时自己放一个水晶塔（在主矿中间）；场景在地图中间刷狂热者把人口用掉，逼 auto_supply 一个接一个放。副驾放好 8 个就检查：

| 检查 | 要求 | 分散放（PASS，右边出生） | 分散放（左上出生） | 共用放法（`--compare`） |
| --- | --- | --- | --- | --- |
| 副驾的水晶塔 | ≥ 6 | 8 | 8 | 8 |
| 任意两个水晶塔（含人的）最近 | ≥ 4（floor） | 4.0 | 4.0 | 2.0 |
| 6 格那档的（加人的）最近 | ≥ 6，至少 4 个 | 6.0，5 个 | 见下 | — |
| 每个水晶塔供电范围里游戏接受的传送门位置 | 每个 ≥ 1 | 13–50 个 | 10–50 个 | 5–15 个 |
| 离矿区的线最近 | ≥ 2.5 | 2.5 | 2.5 | 2.1 |
| 离斜坡的路最近 | ≥ 4 | 5.66 | 4.83 | 12.1 |
| 人放的水晶塔 | 还在原地 | 在 | 在 | 在 |
| 档 | 没有 packed / shared | room 5、closer 5 | room 5、closer 5 | — |
| 账本 | 0 refused | 21/21 | 22/22 | 21/21 |

- Simple128（主矿大，`--config` 里 `game: { map: Simple128 }`）：PASS，8 个全在 6 格那档（room 11 次），任意两个最近 6.0，每个供电范围里 22–73 个传送门位置，离矿区的线 2.69，离斜坡的路 21.5，账本 23/23。所以降档只在很小的主矿里才用到。
- 加了这条以后重跑别的神族场景（50136ce）：`protoss_build` PASS（账本 76/76；6 个水晶塔，最近 6.0，room 5、spaced 1；开局以后卡人口 1.1 秒，原来几次是 0.0，P13 改了以后 0.0）、`protoss_macro` PASS、`protoss_cocontrol` PASS（12/12）。`autotest --fast --vs zerg,terran,protoss`：3/3 PASS，p95 1.7–1.8 ms，refused 0、missing 0（这几局没人玩，只放 1 个水晶塔）。
- 左上那局场景报了 FAIL，是场景自己的错：它拿人下令的点（33.3, 55.4）去量，水晶塔实际对齐到格子上的 (33, 55)；副驾量的是实际位置，正好 6.0。改成量实际位置以后重跑，就是 PASS 那局。
- 第一版（没有高地、没有降档）：主矿悬崖下面的位置被反复给出（租约 8 秒到时）；主矿放满以后一下子掉到 packed（3 格）。都已改掉，见上面。
- 每次找位置的耗时最多 21.5–22.6 ms（`pylon_spot` 的 `ms`），在 on_step 里，但在计时的流水线之外，每个水晶塔一次；主矿满了的时候最慢（要扫完所有位置）。
- 已知：只在主矿里找。主矿放满以后（Simple64 大约 10 个，间隔降到 4）就是 packed，再往后是共用的放法；不会放到分矿。要不要放到分矿，等 Steven 说。

## 电池过载、守护者护盾、没电的建筑（2026-11-24，P15–P17，偏差 101–103）

Steven 批准了这三项："好，做这三项"。没做的（Steven 说先不做）：观察者跟着部队、锻炉升级、闪电/反馈/干扰者、自动派探机侦察。

三项都照别的运营行为的样子：配置项（`config/races/protoss.yaml`）、off / remind / auto、聊天命令、画面标签和颜色、语音（`protoss.zh.yaml`）、单测（`tests/test_race_protoss_assists.py`）、场景。都只经过租约和 CommandLedger；人刚下过命令的单位不碰（`min_human_quiet_ms`）。能量消耗、半径都不在游戏数据里（API 的 AbilityData 只有矿和气），写在配置里，标着“未核实”。

- P15. **自动电池过载 `auto_overcharge`：停下了，没合进来**（SC2 5.0.17 里没有这个技能，见下面；代码在本地分支 `claude/protoss-overcharge-parked`）。做好的样子：
  - 什么时候放：一个护盾电池（造好、有电、身上没有 BATTERYOVERCHARGE、2 秒内没放过）附近 10 格内有至少 2 个敌人的部队（不算农民），而且电池 6 格内有自己的单位或建筑 2 秒内掉过血或护盾。一个电池一次。
  - 谁放：离电池最近、有 50 能量的枢纽（游戏数据里有施法距离就按它）。打起来的时候还会问一次游戏这个枢纽现在能不能放（`get_available_abilities`，只在有电池要放的时候问），游戏说冷却中就不放。
  - 跟星空加速抢能量：有电池要放的时候，那个枢纽 auto_chrono 不用（`keep_for`），打仗优先。优先级 30，比造探机（25）和星空加速（15）都高。
  - remind：说“护盾电池过载”。
  - 用的是 `BATTERYOVERCHARGE_BATTERYOVERCHARGE`（4107）、buff `BATTERYOVERCHARGE`（301），都在 burnysc2 里查过。burnysc2 里还有一个 `NEXUSSHIELDOVERCHARGE`，场景会记下游戏给枢纽的是哪一个。
- P16. **自动守护者护盾 `auto_shield`**（`copilot/races/protoss_shield.py`，`!shield` / `!guardian`，标签 `AI-shield`）
  - 什么时候放：哨兵有 75 能量；它 4.5 格内至少 2 个自己的部队（哨兵自己算），这些单位身上都还没有护盾；至少 2 个远程敌人（地面射程 ≥ 2：机枪兵、刺蛇、追猎者、蟑螂……；跳虫、狂热者、毒爆是近战，不算）够得着它们；这些单位 1.5 秒内掉过血或护盾。
  - 一个地方只放一个：几个哨兵在一起时，罩住单位最多的那个放；离它 4.5 格以内的哨兵这一步和它的护盾在的时候都不放。离得远的另一场仗可以另放一个。
  - 瞬发、不打断哨兵自己的命令（场景查），所以租约一步、restore keep；你 0.5 秒内刚命令过的哨兵不碰（可能是你自己要放）。优先级 45：比 auto_join（40）高，比 low_hp_retreat（50）、闪烁、躲技能低。
  - remind：说“开守护者护盾”。
- P17. **没电的建筑**（`protoss_supply.py`、`protoss_coach.py`）
  - 教练：造好的建筑没电 1 秒以后说（之后 20 秒一次，又有建筑没电马上说）。auto_supply 在 auto：“建筑没电了，副驾补水晶塔”；不在 auto：“建筑没电了，补个水晶塔”加水晶塔的快捷键（B E）。画面上 `No power: N buildings`。共用教练的规则表要改共用配置，所以这条是神族教练自己的，排在共用规则后面。
  - auto_supply（auto）：放一个能让这些建筑重新有电的水晶塔：尽量多的建筑中心在供电半径 - 0.5 以内，能放、不压建筑、离开矿区和斜坡的路（不管间隔、空间和主矿高地：建筑在哪就在哪）。钱从共用的 Budget 里占 100。已经有水晶塔在路上（没造好的、派出去的、探机身上带的，人的也算）能罩住它们，就不再放；敌人的部队在 8 格内时探机先不去（教练照样说）。这时候正好要为人口造的水晶塔也放到那里去。
  - 原来（P9）没电的建筑只是不加速、教练不说它空闲。

**场景**（都固定种子 1，不开 realtime）

- `copilot scenario protoss_overcharge`（只在停下的分支上）：主矿一个水晶塔和电池，三个狂热者由合成人类原地防守，十只跳虫从枢纽那边冲过来；第一次挨打时把枢纽能量设成 60（星空加速和电池过载同一步都想要 50），电池必须先拿到。
- `copilot scenario protoss_shield`：两个哨兵四个追猎者；先四只跳虫（不能放），再六个机枪兵（只放一个，2.5 秒内，另一个 6 秒内不放，放的哨兵还带着人下的攻击移动）。
- `copilot scenario protoss_repower`：一个水晶塔、两个传送门，把水晶塔打掉：教练 3 秒内说，12 秒内两个传送门重新有电，只有一个新水晶塔罩着它们。

**P15 停下了：SC2 5.0.17 里没有电池过载。**场景里第一次挨打时枢纽有 60 能量，问游戏这个枢纽现在能用什么（`get_available_abilities`）：只有星空加速、群体召回、造探机、集结点、`SMART`、`CANCEL_QUEUEPASIVE` 和一个 `NULL_NULL`，没有 `BATTERYOVERCHARGE`（也没有 `NEXUSSHIELDOVERCHARGE`）。副驾问过游戏，知道放不了，所以既没放也没替电池留能量，星空加速照常用了。

网上的补丁说明：5.0.14 去掉了电池过载，枢纽换成“能量补充”（Energy Recharge：50 能量，给一个自己的单位或建筑补 100 能量，冷却 60 秒，射程 8，后来 12）；5.0.17 把大部分平衡回滚到 5.0.15，没看到说电池过载回来了。`NULL_NULL` 多半就是能量补充：它的 id 比 burnysc2 7.3.0 新，burnysc2 认不出。

**结果（2026-11-24，固定种子 1，不开 realtime）**

| 场景 | 结果 | 数字 | 墙钟 |
| --- | --- | --- | --- |
| `protoss_shield` | PASS | 跳虫 6 秒：0 次；机枪兵：第一次挨打后 0.54 秒开了护盾，只有一个哨兵开（6 秒内另一个没开），开的哨兵还带着人下的攻击移动（ATTACK_ATTACK） | 24 秒 |
| `protoss_repower` | PASS | 水晶塔死后 1.34 秒教练说（`No power: 2 buildings`），4.46 秒两个传送门重新有电，只放了一个水晶塔：死掉的那个少了 8 人口，为人口要的水晶塔正好放到补电的位置 | 24 秒 |
| `autotest --fast --vs zerg,terran,protoss` | 3/3 PASS | 卡人口 4.6 / 4.6 / 5.6 秒（跟以前一样），p95 1.6–1.8 ms，refused 0、missing 0 | 共 111 秒 |

前几局没过、改了的：
- 守护者护盾第一局晚了 4 秒：追猎者跑在哨兵前面先挨打，离哨兵超过 4.5，不算“护盾下的单位挨打”。改成 6.5 格内挨打就算部队在挨打（`hit_reach`），罩住的单位还是按 4.5 数。
- 补电第一局：水晶塔刚好（fast build 下马上好）的下一步，传送门的“没电”还没更新，又要了一个位置（没造）。改成：只要有自己的水晶塔（好没好都算）罩得住，就不再放。
- 补电后两局多放了一个：死掉的水晶塔让人口少了 8，为人口要的水晶塔先放到了平常的位置。两个原因：补电等 1 秒（`after_s`，现在 0），还有找位置在 `bot_query` 之前，这一步还不知道哪些没电。现在找位置时直接从 bot 读一次（`targets_now`）。

所以这一项的代码、测试和场景（都通过，只有游戏里放不了）放在本地分支 `claude/protoss-overcharge-parked`，没合进这个分支。要不要改成“能量补充”（比如给挨打的护盾电池、没能量的哨兵或高阶圣堂补能量），当时等 Steven 定：它的 id 不在 burnysc2 里（守则 3），账本也要能发 burnysc2 不认识的 id（共用代码）。

**P15 结束（2026-11-24）：能量补充不做。**Steven 的回答："不用做了"。所以 P15 到此为止：神族没有自动电池过载，也没有自动能量补充；本地分支 `claude/protoss-overcharge-parked` 留着不动（不删、不合）。

## Steven 的神族人工对局：清单

一局就够：`copilot play --race protoss --vs zerg --difficulty Medium`（默认 build `stargate`）。

1. **开局**：探机一直在造（`AI-probe`），开局第一个水晶塔由副驾放（`AI-pylon`），放下的探机马上回去采矿。卡人口的时候语音说“造水晶塔”。
2. **星空加速**：枢纽在造探机、有 50 能量时，画面上 `AI-chrono` 一闪，枢纽有加速的光。
   - 你自己放一次星空加速：副驾 3 秒内不碰那个枢纽，也不会再给同一个建筑加速。
   - 打 `!chrono remind`：不再自动放，改成说“可以星空加速”（最多 20 秒一次）；`!chrono auto` 换回来。
3. **控制核心研究折跃门科技**：副驾先给控制核心加速；研究好以后传送门变成折跃门，游戏不能停。
4. **折跃门**：
   - 一轮把折跃门都用掉以后，副驾给折跃门加速；
   - 冷却好了，教练说“折跃门空闲：造……”，画面上 `Make: ... at Warp Gate`。看它是不是在真的能折跃的时候说，有没有说得太早或太晚。
5. **水晶塔的位置**（P12）：副驾的水晶塔在主矿里、彼此隔开 6 格左右（主矿放满了才近一点，最近 4 格），离开矿区、气矿的路和斜坡。看每个水晶塔的供电范围里是不是都能放下传送门，间隔是太大还是太小（`protoss.yaml` 的 `pylon_placement.min_spacing`）。你自己放的水晶塔副驾不动。
6. **快捷键**（全部未核实）：“下一步”说的快捷键对不对：水晶塔 B E、传送门 B G、气矿 B A、控制核心 B Y、机械台 V R、星门 V S、暮光议会 V C、探机 E、追猎者 S、狂热者 Z、折跃门科技 G、闪烁 B、冲锋 C。不对的告诉我改 `config/races/protoss.yaml`。
7. **抢回**：一个探机正在去放水晶塔时，你右键它去采矿：副驾马上放手，3 秒内不再派它。
8. **`!repair auto`**：说“这个种族没有自动修理”。`!status` 里有 `chrono`。
9. 结束后把 `runs/<时间>/summary.json` 的路径发给我（看 auto_chrono 的次数、被拒的规则）。

## 结果（2026-11-23，基于 7533cf9）

**检查**：`uv run ruff check .`、`ruff format --check`、`uv run mypy copilot spikes scenarios` 都通过；`uv run pytest` 606 个全部通过（神族自己的 25 个）。

**场景（都不开 realtime）**

| 场景 | 结果 | 数字 |
| --- | --- | --- |
| `protoss_macro` | PASS | 空闲探机 0.18–0.27 秒去采矿；水晶塔 10.4 秒放下，放的探机 0.27 秒后回去采矿，同时最多 1 个；探机 0.09 秒开始造；枢纽 1.07 秒被加速，能量少 49；传送门 0.98 秒被加速；折跃门空闲 3.75 秒后画面上 `Make: Zealot [Z] at Warp Gate`；折跃后 0.18 秒数到冷却，0.27 秒加速折跃门；传送门自己变成折跃门（4115），游戏照常；账本 12/12 |
| `protoss_cocontrol --trials 3` | PASS 12/12 | single 2 步放手、冷却 2.95 秒；group 租约保留、重发 1 次、放下后 0.18–0.36 秒恢复编队命令；select、unleased 都没抢回；账本 32/32，0 missing |
| `protoss_build`（第一次） | PASS | 16 步做了 14 步（锻炉和攻击一级在 60 秒内没钱，跳过）；2 个枢纽、9 个探机上气、13 个兵（6 次折跃）；开局以后卡人口 0.0 秒；枢纽缺农民时比 0.5 秒多等的只有 0.7 秒；空闲探机 0.0；6 分钟 42 个农民；星空加速：控制核心 2、星门 3、暮光议会 1、枢纽 4；账本 61/61，0 missing |
| `protoss_build`（P10 以后，加了饱和检查） | FAIL：只有 saturation | 开局卡人口 4.6 秒（原来 15.4），开局以后 0.0；第一个水晶塔 15.2 秒；第二个探机为水晶塔等了 3.7 秒，开局以后只晚 0.7 秒；空闲探机 0.0；账本 69/69；一个基地 19–29/16、另一个 1–9/16（3、5、6 分钟），共用的问题，等主会话的修复 |
| `protoss_build`（37b1939 的农民平衡 + 运营名额 4） | PASS | 6 分钟跑完，所有检查都过：两个基地 20/16、18/16，没有过饱和；开局卡人口 5.6 秒，开局以后 0.0；开局以后枢纽只晚 0.7 秒（名额 2 的时候 3.9 秒）；空闲探机 0.0；43 个农民；星空加速：控制核心 2、星门 1、锻炉 3、枢纽 4；账本 71 发 68 回、0 refused、3 missing（见“发现的共用问题”6） |
| `protoss_build`（7533cf9，最后一次） | PASS | 所有检查都过；两个基地 19/16、20/16；开局卡人口 4.7 秒、开局以后 0.0；开局以后枢纽只晚 0.8 秒；空闲探机 0.0；43 个农民；账本 70/70、0 refused、0 missing，没有人类抢回 |
| `blink`（现在是完整的神族副驾，不再 micro_only） | PASS | 账本 6/6 |

**autotest（realtime，只为 on_step p95）**：`--race protoss --vs zerg --difficulty Medium --games 2` 两局都 PASS（`runs/autotest/20261123-115701`）：

- p95 2.0 / 2.8 ms；refused 0，missing 0；空闲 0.0 农民·秒；2 分钟、4 分钟都 16 个农民；
- 租约：auto_chrono 1、auto_supply 1、auto_worker 4；
- 卡人口 15.5 / 15.1 秒，都在开局（见下）。
- 另外一局 `--fast` 冒烟（5 分钟）也一样，只有卡人口 15.4 秒超过了当时的 8 秒门槛。
- 对人族、对神族的 realtime 没打完就停了（Steven：只看采矿，没意义）。对一个不出兵的局，对手种族没影响；对手的默认 build 选得对不对，单测查过。

**autotest 校准（神族，`config/races/protoss.yaml` 的 `autotest:`）**

| 项 | 门槛 | 看到的 |
| --- | --- | --- |
| 每局时长 | 3 分钟（`minutes: 3`；共用的 4 分钟检查在游戏之后，跳过） | 第 40 秒以后只采矿 |
| 卡人口 | ≤ 8 秒（共用的；先放到 18 秒，P10 以后改回 8） | 之前 15.1–15.5 秒，都在开局；P10 以后开局 4.6 秒（`protoss_build`） |
| 租约次数 | auto_worker ≥ 4、auto_supply ≥ 1、auto_chrono ≥ 1 | 4、1、1 |
| 其余 | 共用的（p95 < 20 ms、refused 0、missing 0、空闲 ≤ 10、2 分钟 16 个农民） | 都过 |

- 为什么原来开局卡 15 秒：第一个水晶塔要的 100 块钱跟加速过的探机抢。17 秒（14 人口）才攒够，19 秒放下，37 秒造好，跟标准的 14 水晶塔开局差不多。人口 21 秒就满了，但枢纽在造第 15 个探机，造到大约 33 秒，所以枢纽真正因为卡人口闲着的只有大约 4 秒。
- 后来照 Steven 的话改了（P10）：开局的第一个水晶塔先拿钱，开局卡人口 4.6 秒。

**发现（没改）**

- **农民不会转到分矿**（Steven 在 `protoss_build` 里看到 “27/16”）：已经由主会话修了（8940bac、37b1939，idle_worker 的 `balance`），见“发现的共用问题”7。
- **气矿的农民**：造探机时算上了气矿（每个完工的气矿 +3，`protoss_build` 6 分钟 42 个 = 2×16 + 3×3 + 1）。当时副驾不会自己派探机采气；后来 Steven 在神族对局以后要了，主会话加了三个种族共用的 `auto_gas`（`docs/progress.md` 偏差 83，`copilot scenario gas` 神族 PASS）。auto_supply 借走一个采气的探机去放水晶塔，放完 `prior` 让它回去采气。
- **auto_worker 在一片矿 16 个就停**（共用的规则：每个主城 16 个，每个气矿 3 个）。开分矿之前不会多造，分矿好了才有人去。标准打法会先多造几个再转过去。`protoss_build` 里人是在教练说“下一步”时就造（差 2 人口以内），不然人口卡在 16，build 走不下去。这是共用的规则，人族也一样。
