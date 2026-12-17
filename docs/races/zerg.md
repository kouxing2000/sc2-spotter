# 虫族（zerg）

虫族会话的记录：做了什么、和设计的偏差（Z1、Z2……）、测试结果、Steven 手动打一局虫族时要看什么。能改哪些文件见 `docs/progress.md` 的“神族、虫族会话：各自能改哪些文件”。

## 做了什么（2026-11-23）

起点：分支 `claude/heuristic-bell-b1821e` 的 `86cee4e`（528 个测试）。

**文件**

- `copilot/races/zerg.py`：虫族的 `PROFILE`、`SETTINGS`、`macro`（构造虫族的运营行为）。
- `copilot/races/zerg_settings.py`：`ZergSettings`，在共用的 `RaceConfig` 上加了 `larva:`（幼虫规则）和 `auto_inject:`。
- `copilot/races/zerg_macro.py`：虫族的 auto_worker、auto_supply、auto_inject，和女王的分工 `QueenRoles`。
- `copilot/races/zerg_queens.py`：auto_queens（造女王，Z13）。
- `copilot/races/zerg_creep.py`：auto_creep（铺军毯，Z14）。
- `copilot/races/zerg_coach.py`：`ZergCoach`，三条规则换成虫族的说法。
- `config/races/zerg.yaml`、`zerg.zh.yaml`：可调的设置、语音用词。
- `builds/zerg/`：三个示例开局 `hgp`（对人族）、`roach`（对神族）、`pool`（对虫族）。
- `tests/test_race_zerg.py`、`test_race_zerg_macro.py`、`test_race_zerg_coach.py`、`test_race_zerg_queens.py`。
- `scenarios/zerg_macro.py`、`zerg_build.py`、`zerg_cocontrol.py`、`zerg_group.py`、`zerg_lowhp.py`、`zerg_queens.py`、`zerg_common.py`，登记在 `scenarios/__init__.py` 虫族那一行下面。

**游戏事实（`PROFILE`）**

- 农民 DRONE，采矿 HARVEST_GATHER_DRONE / HARVEST_RETURN_DRONE。
- 主城 HATCHERY、LAIR、HIVE；气矿 EXTRACTOR、EXTRACTORRICH。
- `worker_trainers` 是空的：工蜂从幼虫来，不是主城造。
- 人口：OVERLORD，由 LARVATRAIN_OVERLORD 变出来；`supply_footprint` 0（领主不用放）。
- `builder_stays`：True。工蜂变成建筑就没了，不用送回去（不恢复）。
- `quick_return_after` 空，`escorts` False（工蜂不修理）。
- 别名：主城升级后还算孵化场，眼虫算领主，钻地的单位算原来的单位，大龙塔算龙塔。
- 不算部队（`non_army`）：空壳说明里的清单，加上 DRONEBURROWED、QUEENBURROWED。没有叫 LOCUST 的，只有 LOCUSTMP、LOCUSTMPFLYING。
- `!词`：`!inject`（自动注卵）、`!queens` 或 `!queen`（自动补女王）、`!creep`（自动铺军毯），另外 `!drone` = `!scv`，`!overlord` = `!supply`。状态行上是 `inject:`、`queens:`、`creep:`。
- 所有名字都在 burnysc2 7.3.0 里查过（`PROFILE.problems()` 为空，`tests/test_races.py` 检查）。

**运营行为（都能切换 off / remind / auto，默认 auto，只经过租约和账本）**

| 行为 | 做什么 | 标签、颜色 |
| --- | --- | --- |
| auto_supply | 快卡人口时用一只幼虫变领主。规则和人族一样（开局一次一个，之后按人口上涨的速度提前），领主蛋算“在路上”。要造的时候先攒钱（Z3）。血池造好以前，等到幼虫能补满剩下的人口再造（Z38）。build 开局人口就该下的建筑（12 血池）先用钱（Z46）。 | `AI-overlord`，[120, 200, 255] |
| auto_worker | 工蜂少于目标时用幼虫变工蜂。目标和人族一样（主城和气矿的 ideal_harvesters，最多 70）。在造的孵化场也算进目标（Z37）。给玩家留一份幼虫（Z2），玩家 8 秒没用幼虫、build 的这一步又不是幼虫变的单位时那份也用（Z36）；玩家自己用幼虫后停 3 秒（Z4）；build 的下一步要的矿先留给玩家（Z39），开局人口就该下的建筑（12 血池）从第一帧起留（Z46）。 | `AI-drone`，[255, 255, 120] |
| idle_worker | 共用的那个：闲着的工蜂去采矿。 | `AI-work` |
| auto_transfuse | 女王给交战中残血、值钱的单位或建筑输血；女王要站在菌毯上，留够注卵或肿瘤的能量（Z40）。 | `AI-transfuse`，[255, 120, 170] |
| auto_bile | 破坏者只往不会动的目标丢腐蚀胆汁，算够发数（Z41）。 | `AI-bile`，[190, 255, 60] |
| auto_inject | 有能量、闲着的注卵女王给自己的孵化场注卵；附近没有自己女王的孵化场她也注（Z8、Z12）。 | `AI-inject`，[200, 255, 80] |
| auto_queens | 血池好了以后，女王少于“每个孵化场 1 只 + 2 只铺军毯的”时，闲着的孵化场造一只（Z13）。build 的下一步要的矿先留着，build 这一步是女王时先存钱造它（Z45）。 | `AI-queen`，[255, 140, 210] |
| auto_creep | 铺军毯的女王有 25 能量就往下一个分矿和前方放肿瘤；埋好的肿瘤能扩的时候扩一次（Z14）。 | `AI-creep`，[190, 90, 255] |

- 没有 auto_repair：`!repair auto` 会说“这个种族没有自动修理”。
- 花钱的都先 `self.budget.take(...)`：auto_supply（优先级 30）先占，auto_queens（28）其次，auto_worker（25）只能用剩下的。
- 同一步里两者共用幼虫：auto_supply 先挑一只，auto_worker 不会再拿到它（`zerg_macro.Larva`）。幼虫先从幼虫最多的孵化场拿，让每个孵化场都能继续出幼虫（SC2 自然幼虫满 3 只就停，待核实）。

**教练（`ZergCoach`）**

- 空闲生产（idle_production）：虫族的生产是幼虫，所以改成“幼虫攒满了”：一个造好的孵化场有 3 只幼虫（`larva.full`），持续 `idle_s`（3 秒）。说出该造什么：开局的 `army:` 份额，没有就用 `suggest.LARVA` 里第一个能造、造得起的。“幼虫攒满了：造跳虫”，快捷键 S Z。
- 补农民（worker_idle）：没有主城造农民，改成有幼虫等了 `idle_s`、工蜂（加上蛋里的）少于目标、造得起。和人族一样，只在 auto_worker 不是 auto 时说。
- 能量（energy_ready）：女王的能量是用来注卵的。附近有女王能量够（`casters.QUEEN`，25），一个孵化场没注卵、也没有女王在去的路上，持续 `auto_inject.late_s`（4 秒），就说“注卵”。任何模式都说；auto 时只在副驾注不了的时候才会说（女王在执行你的命令、没有租约名额）。
- 人口：共用规则，领主蛋算一个在路上。`zerg.zh.yaml` 把两句改成“快卡人口了，补领主”“卡人口！补领主”。
- 开局里的领主步骤：auto_supply 是 auto 时跳过（共用规则，按 `supply_item`）。

## 与设计文档的偏差（守则 9）

Z1. **虫族自己的 auto_worker、auto_supply**：设计里造农民靠主城、造人口建筑靠农民去放。虫族两样都从幼虫来，所以在 `zerg_macro.py` 里另写（`LarvaDrones`、`LarvaOverlords`），id 还是 `auto_worker`、`auto_supply`，开关、教练、状态行都照旧。`LarvaOverlords` 继承共用的 `AutoSupply`，只换了“在路上”怎么算和怎么下令。

Z2. **给玩家留一份幼虫**（任务要求“keep a configurable share of larva for the player”）：
- 规则：只有在“工蜂蛋（算上这只）≤ `larva.share` ×（幼虫 + 所有蛋）”时才变一只工蜂。默认 0.5：你手上的幼虫和正在孵的蛋，至少一半是你的。
- 你自己的蛋也算在分母里：你在造兵时，副驾也能跟着造一点工蜂；你不用幼虫时，它也只用一半。
- 血池造好以前，幼虫只能变工蜂和领主，所以用 `larva.opening_share`（1.0，全部）。
- 结果：没人用幼虫时，总留着一些幼虫没用；只要一个孵化场不到 3 只，自然幼虫就不停，所以造工蜂慢得不多（`scenario zerg_macro`：血池好了以后 75 秒里还变了 15 只工蜂）。
- 都在 `zerg.yaml` 的 `larva:` 下面，可以改。

Z3. **开局 13 领主，并且先攒钱**：
- `macro.auto_supply.early_supply_left` 虫族是 1：开局 12/14 先变一只工蜂，13/14 再变领主，就是标准的“13 领主”。人族是 3。
- `macro.auto_supply.late_from_cap` 虫族是 15（人族 31）：只有第一个领主按开局的“一次一个、剩 1 人口才造”。之后马上按人口上涨的速度提前造，最多 3 个同时在路上。
  - 原因：`scenario zerg_macro` 第一次跑，人口上限 28 时还在开局规则里，剩 1 人口才造下一个，注卵带来的一批幼虫马上用完人口：28/28 卡了 18 秒，36/36 又卡 4 秒。改了以后见下面的测试结果。
  - 代价：第二个领主在 16/22 左右造，比标准的“19 领主”早一点（多花 100 块早 20 秒左右），换来不卡人口。
- 共用的 `AutoSupply` 要钱够了才占钱。虫族不这样就会卡很久：钱在 50–99 时 auto_worker 先把它花在工蜂上，14/14 以后再等 100 块，领主晚 5 秒以上。所以虫族的 auto_supply 一要造就把手上的钱占住（最多 100），工蜂等它。
- `lead_s` 还是共用的 25 秒（领主蛋 18 秒，待核实；幼虫可能要等最多 11 秒）。`tests/test_races.py` 也假定虫族没改它。
- 2026-12-09 查过 Steven 一局（`runs/20261208-204719`）摘要里的 “卡人口 12.9 秒”：0:13 钱够就下领主、0:18 第 14 只工蜂、0:31 领主出来，就是这段 14/14，不是领主晚（`docs/progress.md` 2026-12-09 那节）。

Z4. **你用幼虫时，auto_worker 停一下**：你用任何幼虫变东西（`LARVATRAIN_*`，从 burnysc2 的 TRAIN_INFO 取），auto_worker `larva.human_pause_s`（3 秒）内不碰幼虫。守则 4 本来只管你下过命令的那个单位；幼虫是一群，你按 Z 的时候副驾抢走一只，你的下一个 Z 就没了。auto_supply 不停：卡人口比少一只兵更糟。

Z5. **女王、领主、眼虫不算部队**：按空壳说明，不进规则 5 的部队数、不被自动编队放进 1 队、不被 low_hp_retreat 后撤。auto_join 原来也不拉它们；2026-12-08 起女王例外：自己基地门口打仗时，主基地附近闲着的女王也上（`behaviors.auto_join.home_types`，偏差 220）；2026-12-09 起看游戏的菌毯：她站在菌毯上，要打的敌人也在菌毯上，而且都在那个主基地 20 格以内（`home_types_creep`、`home_types_radius`，偏差 231）。教练的作战计划称家门口的仗时也算女王（出门的部队不算；偏差 230）。可是自动编队用的是 SC2 自己的“选全部部队”（F2），F2 选不选女王由游戏决定，结果见下面 `zerg_group`。

Z6. **运营租约名额 6**（`lease: { macro_max_concurrent: 6 }`）：注卵（女王走过去要几秒）、领主、注卵后一次 3–4 只工蜂、闲着的工蜂，同时要名额，共用的只有 2 个。幼虫的租约下一步就结束。

Z7. **autotest 的门槛**：
- `spawn: { SPAWNINGPOOL: 1, QUEEN: 1, OVERLORD: 1 }`（主会话按我的请求加的钩子 3f2872c，只在 autotest 里用）：没人造血池就没有女王、没有注卵。女王占 2 人口（开局 12/14 → 14/14），所以一起放一个领主，人口才像真实对局里第一个女王出来时那样。13 领主的开局改在 `scenario zerg_macro` 里查。
- 卡人口门槛虫族是 16 秒（共用 8 秒）：不放领主时，标准 13 领主从第 14 只工蜂（约 17 秒）到领主出来（约 31 秒）就是 14/14，约 14 秒。这是虫族开局本来的样子。
- `min_acquires`：auto_worker 4（12 → 16 只工蜂）、auto_supply 1、auto_inject 6（一个女王 5 分钟约 9 次）。没有 idle_worker：工蜂孵出来就自己去采矿，造建筑的工蜂变成建筑，没有人族那个“补给站造完回去”的 1 次。
- Steven 2026-11-23（看到 autotest 只在采矿）："avoid current test, which just running meanlessly, only mining no other activitity tested, it is consuming too much time"。所以每个种族只跑一局 realtime 的 autotest（只为了量 on_step p95），其余用有动作的场景测：`zerg_build`（合成人类打开局）、`zerg_cocontrol`（抢回）、`zerg_macro`（注卵、幼虫份额、加压）。任务里写的“对人族 2 局、对神族 1 局、对虫族 1 局”没有跑完：只跑了对人族 1 局 realtime。

Z8. **自动注卵**（Steven："Yes, both"）：
- 只用闲着的女王（在执行你命令的不碰），能量 ≥ `min_energy`（25，待核实），孵化场在 `max_distance`（10）以内（她自己的孵化场）。
- 一个孵化场一只女王，最近的配对先。已经有注卵、或者有女王在去的路上，就不派。
- 租约在孵化场有了 QUEENSPAWNLARVATIMER、或者女王的注卵命令出现过又没了（注完了或者被拒）时结束，恢复方式 keep（女王留在原地）。最长 8 秒。
- remind 模式它自己不说话，和 auto_supply 一样：教练的“注卵”在任何模式下、注卵晚了时都会说。所以 remind 和 off 一样。
- 编队命令（Steven："No, keep helping"；偏差 355 起只剩 A 地板）：女王走去注卵时，你框选她和别的单位一起 A 地板（≥ 3 个），租约保留，副驾再发一次注卵，注完以后她再跟你的 A 走。和 b6395a4 里 auto_supply 的做法一样。框选一起右键、移动或别的命令（Steven 2026-12-17，“Right-click gives back”），或者只点她一个（1–2 个单位）：马上放手，3 秒冷却。

Z11. **幼虫的租约从不恢复编队命令**：共用规则是“编队命令经过租约，租约结束时把它恢复”。幼虫的租约只有一步，那一步里你框了 3 只以上幼虫按 Z，这只幼虫已经变成蛋了（或者被你的命令用掉了）。再把你的命令发给它，游戏会拒（autotest 里算 echoes missing），或者多变一只你没要的。所以 `zerg_macro.morph_done` 结束租约时不恢复。代码审查发现的（2026-11-23），同时修的还有：你刚命令过的幼虫不再挑（规则 4 会一直拒它，其他幼虫却闲着）；女王的“命令看到过”每次新租约重新算。

Z9. **毒爆拉散不管虫族的单位**：`baneling_split` 的单位还是人族的（陆战队、掠夺者），虫族没有这些，所以它对虫族什么都不做。没改成跳虫：`scenario banelings` 只能放陆战队，测不了。要不要让跳虫、刺蛇躲毒爆（虫族内战），等 Steven 定。2026-11-26 改了：名单按种族分，虫族是跳虫和工蜂（Z43）。

Z10. **快捷键都没核实**：`zerg.yaml` 的 `hotkeys` 是按 SC2 标准键位写的，幼虫的单位写成“S + 单位键”（选中孵化场按 S 选幼虫）。要在游戏里一个一个对一下。语音的单位名用的是常见叫法（跳虫、毒爆、蟑螂、飞龙、女王、领主），不是官方译名。

**女王（Steven 2026-11-23 睡前：“虫族女王有没有记得多造几个？有负责注卵的，也有负责去铺军毯的”）**

Z12. **女王分工 `QueenRoles`**（`zerg_macro.py`，auto_inject、auto_queens、auto_creep 共用一份，每步算一次）：
- 每个造好的孵化场（主巢、虫巢也算）最多一只注卵女王：`auto_inject.max_distance`（10）以内最近的那只。
- 一直是她：活着、还在范围里就不换。你把她调走了、附近又没有别的女王，也还是她（回来接着注）。她不在时有另一只女王走进范围，就换成那只。
- 其他女王都是铺军毯的女王（钻地的女王只算数量，不分工）。
- auto_inject 现在只用注卵女王：先注自己的孵化场；旁边有个没有自己女王的孵化场，她也注（两个孵化场挨着、只有一只女王时和以前一样两个都注）。铺军毯的女王不注卵。

Z13. **自动补女王 auto_queens**（`zerg_queens.py`，`!queens off|remind|auto`，默认 auto）：
- 目标：每个造好的孵化场 `per_hatchery`（1）只 + `creep_queens`（2）只，最多 `max_queens`（8）。血池没好时是 0。
- 女王数：活着的（钻地的也算）+ 孵化场正在造的 + 刚下令、观察里还没看到的（2 秒）。你自己造的也算。
- 哪个孵化场造：闲着的、造好的。先是还没有注卵女王的（女王在它旁边出来，就成了它的注卵女王），再是不是主基地的（你要把主基地升主巢，造女王时升不了），再按 tag。一个孵化场一次一只，不排队。
- 钱：经过共用的 Budget，在领主之后、工蜂之前。缺的是注卵女王时先攒钱（`save_for_inject`，和领主的 Z3 一样，工蜂等它）；缺的只是铺军毯的女王时，只用别人这一步没占的钱。人口 2：这一步占下（和工蜂共用的 `zerg_macro.Larva`），工蜂只算剩下的人口（`zerg_cocontrol` 里两只女王和两只工蜂同一步对着剩下的 4 人口下了令，游戏丢掉了两只工蜂）。
- 你：你给某个孵化场下过命令（取消、集结点、升主巢），它 `human_hold_s`（20 秒）里不造女王（比规则 4 的 3 秒长：你取消了副驾的女王，它不会 3 秒后又造）。
- remind 模式：少于目标、有闲着的孵化场、钱够 150 时说“补女王”，最多 30 秒一次。
- 运营租约名额改成 8（Z6 的 6 加上女王、铺军毯的女王和肿瘤）。

Z14. **自动铺军毯 auto_creep**（`zerg_creep.py`，`!creep off|remind|auto`，默认 auto）：
- 谁放：铺军毯的女王（Z12），闲着、能量 ≥ `min_energy`（25，待核实）、`safe_distance`（10）内没有敌人、你 `human_hold_s`（20 秒）内没给她下过命令（你让她放肿瘤或注卵不算）。还有埋好的肿瘤（CREEPTUMORBURROWED）：游戏说它现在能扩的（`get_available_abilities` 里有 BUILD_CREEPTUMOR_TUMOR，auto_creep 在跑时每秒问一次）。
- 往哪放：目标是最近的 `next_bases`（3）个你没占的分矿（离你的出生点比离敌人的近），和“前方”：从你的出生点往敌人出生点走 `front`（45%）的那个点。已经有军毯的目标算到了。在女王周围（最远 `queen_reach` 12）或肿瘤周围（最远 `tumor_reach` 9，游戏是 10，待核实）一圈圈的点里，选离目标最近的、有军毯、能放建筑的点。
- 不放在：分矿的位置 `keep_off_base`（6.5）以内（肿瘤会挡住孵化场）、矿 `keep_off_minerals`（2.5）以内、斜坡上下口 `keep_off_ramp`（3）以内、建筑边上（半径外再 1.5）、别的肿瘤 `min_gap`（5）以内、敌人附近、比“前方”更靠近敌人的地方。
- 肿瘤要让军毯离目标近至少 1 格，否则 5 秒后再看，4 次还没有就不管它了。目标全到了就不放（能量留给注卵、输血）。
- 怎么放：女王的租约发一次 BUILD_CREEPTUMOR_QUEEN（那个点）；那里出现肿瘤、或者她的命令出现过又没了、或者 2 秒都没出现，就结束。走过去时你框她和别的单位一起移动：租约保留，再发一次（和注卵一样）。肿瘤的租约发一次 BUILD_CREEPTUMOR_TUMOR，下一步结束，这个肿瘤就用掉了（每个只扩一次）；游戏拒了就不算用掉，过一会再试。你自己扩的肿瘤也算用掉。你（或你的女王）放的肿瘤，副驾也会在它能扩时帮你扩一次。
- remind 模式：有铺军毯的女王闲着、有能量时说“可以铺军毯”，最多 30 秒一次。
- `tumors: false` 只让女王放、肿瘤留给你。

Z15. **加在共用代码里的小钩子**（任务说共用的钩子要小、要说明）：
- `copilot/pipeline.py` 的 `Copilot.reports()`：有 `report()` 方法的行为，把结果放进总结的 `reports`；里面的 `line` 打印在赛后总结里（`copilot/telemetry/summary.py` 加了 3 行）。一个 report 出错只记下错误，总结照样写出来。
- `copilot/overlay/draw.py` 的 `SHORT_NAMES` 加了 `queens`、`creep`。
- `tests/test_races.py` 里状态行的测试原来拿 `auto_creep` 当“没有短名字的种族行为”的例子，改成一个虚构的 `auto_nydus`。
- （2026-11-24）`copilot/coach/rules.py` 加了两个空的钩子 `_supply_blocked_auto`、`_supply_soon_auto`：auto_supply 是 auto 时，原来这两条直接不说，现在调这两个方法，共用的返回空（照旧不说），虫族的教练重写它们（Z18）。

**Steven 2026-11-24 同意的三件事（"Yes, those three"）**

Z16. **注卵女王用多余的能量放肿瘤**（auto_creep 的 `spare`，`inject_queens: true`）：
- 只在能量 ≥ `inject_min_energy`（50）时放，放完至少还有 25 留给下一次注卵。
- 只放在她自己孵化场的军毯上：离孵化场 `inject_reach`（8.5）以内（她站在那里还在 auto_inject 的 10 以内），离分矿位置 6.5 以外，其余和铺军毯女王的规则一样（往目标方向、不挡矿和斜坡、离别的肿瘤 5 以上）。
- 只在她孵化场的注卵还剩至少 `inject_margin_s`（8 秒）时放（一次注卵 `inject_s` 29 秒，待核实）。副驾没看到注卵开始的（第一次看到时已经注着了）当作不知道，不放。
- 放完以后走回她的孵化场旁边（Z17 的走回）。
- 稳定注卵时女王每 29 秒回 22.8 能量、用 25，能量攒不到 50；只有漏了注卵、或者一开始能量多时才会放。
- 游戏拒绝的点（`CantFindPlacementLocation`：`zerg_queens` 第一次跑时同一个点被拒了 3 次，网格说能放、游戏说不能）这局不再选，附近 1.5 以内也不选。铺军毯的女王也一样。

Z17. **铺军毯的女王在两次肿瘤之间走回孵化场**（auto_creep 的 `home`，`home: true`）：
- 闲着、能量不够放肿瘤（或者没有地方放）、离最近的造好的孵化场超过 `home_distance + home_slack`（4 + 4 = 8）的铺军毯女王，走到离那个孵化场 4 的地方（在她那一侧）。离所有孵化场都超过 25 的不管（她在那里有原因）。
- 只是移动（MOVE），从不攻击：不打架。
- 你 20 秒内命令过的女王不碰（和放肿瘤一样）；你框选她和别的单位一起移动时租约保留，副驾再发一次（和注卵一样）。
- 能量回到 25 时她从孵化场旁边走出去放下一个肿瘤。

Z18. **auto 模式下副驾造不出领主时，教练也说“补领主”**（`supply_warn`，`zerg_coach.py`）：
- 原来 auto_supply 是 auto 时教练从不说人口（Steven 2026-11-22 的规则）。现在虫族加一个例外：你把钱或幼虫都用在自己的单位上、副驾造不出领主时，以前会没有任何提醒地卡人口。
- 卡人口：0 人口、没有领主在路上（蛋、正在变的），持续 `starved_s`（3 秒）：“卡人口！补领主”。
- 快卡：人口上限 ≥ `from_cap`（15，开局的 13 领主是副驾自己的节奏）、剩 ≤ `supply_left`（2）、最近 `rising_s`（15 秒）人口在涨（你在造东西）、没有领主在路上，持续 3 秒：“快卡人口了，补领主”。
- 有领主在路上时都不说。冷却、退避、优先级用共用的 supply_blocked / supply_soon 的。后面跟着领主的快捷键（S V）。
- `supply_warn.enabled: false` 关掉。

**Steven 2026-11-24 又加的两件事（"好，让虫族会话也提前补领主，同时，虫卵不够是不是会提醒补基地"）**

Z19. **幼虫少的时候早点补领主**（auto_supply 的 `early_overlords`，`zerg_macro.LarvaOverlords`）：
- Steven 问“缺领主提醒，不是自动补吗”：auto 模式下副驾会补领主；Z18 那句只在你的单位把幼虫或钱都用掉、副驾补不了的时候说。这一条让它在你用掉最后一只幼虫之前先补。
- 开局以后（人口上限 ≥ 15），闲着的幼虫 ≤ `scarce_larva`（1）只时，把“提前多久”从 `lead_s`（25 秒）加长 `extra_lead_s`（12 秒，大约一个孵化场出下一只幼虫的时间，待核实）：按现在的人口增长速度，37 秒内会要的领主现在就要。要了就先攒 100 块（和 Z3 一样，工蜂等它），有幼虫就拿。
- 不多造：路上的领主照样算，最多 3 个在路上；幼虫多（2 只以上闲着）时还是原来的规则；开局的 13 领主不变。
- 和神族的“开局水晶塔先攒钱”（`ProtossSupply.saving`）是同一个办法。
- 总结里多一行：`auto_supply: overlords: N morphed by the copilot, M early (larva scarce)`。
- `early_overlords.enabled: false` 关掉。

Z20. **幼虫不够时提醒补孵化场**（教练，`zerg_coach.py` 的 `larva_short`）：
- 原来教练只在幼虫攒满时说“幼虫攒满了：造……”。现在反过来：最近 `short_s`（20 秒）里平均每个孵化场闲着的幼虫不超过 `max_idle_per_hatchery`（0.5 只，你的单位一孵出来就用掉）、手上有 `min_minerals`（300，一个孵化场的钱，待核实）、注卵都按时（有注卵晚了就先说“注卵”）、没卡人口（卡了先补领主）、人口没到 200、也没有正在造或正在去造的孵化场：说“幼虫不够了，去分矿补个孵化场”或“幼虫不够了，家里补个孵化场”，后面跟 B H。
- 说分矿的条件：有一个没人占的分矿，离你的某个孵化场 `expand_within`（40）以内、离你的出生点比离敌人的近、`safe_distance`（15）以内看不到敌人。地图的分矿位置、敌人的主城、盟友的主城和出生点都从快照读（`copilot.teams.free_bases_in`，每个种族共用；2026-11-26 代码审查前是教练自己在 `bot_query` 里读）。否则说家里（补一个生产用的孵化场）。
- 屏幕上：`Make: Hatchery [B H] at a new base` 或 `at home`。
- 用的是教练的 idle_production 这条规则（和“幼虫攒满了”正好相反，不会同时成立）：冷却 10 秒、退避 2 倍、每分钟上限都一样。共用代码没改。
- 第一版的条件是“20 秒里一只闲着的幼虫都没有”：`zerg_larva` 里合成人类每 2.5 秒把幼虫用光，幼虫在两次之间总会闲一会，这句一次都没说。改成看平均。
- `larva_short.enabled: false` 关掉。

Z21. **领主的存钱接上共用的“存着的钱”**（Steven 2026-11-24：“如果前面想预留的钱，结果被我不小心花掉了怎么办”；共用部分是主会话的 5ec67cd，偏差 97）：
- 屏幕上 `Save 60: Overlord`（共用的，之前就有）。现在虫族也有另外两件：
  - 存钱只在 `max_hold_s` 秒内能攒够时才开始（`Budget.allow_saving`）。收入按正在采矿的工蜂算（共用的那个数的是这个行为自己的单位，对虫族是幼虫，会以为每秒只有 1 块，永远不存）。
  - 你花掉了副驾为领主存着的钱、又快卡人口时，教练说“钱被用了，先补领主”（共用的 `money_taken`，auto 模式下也说）。
- 虫族的 `max_hold_s` 是 10 秒（共用 4 秒）：开局 13/14 时离 100 块还有约 9 秒（12 只工蜂），4 秒的话第 14 只工蜂会先把钱花掉，14/14 要等约 25 秒，而不是现在的约 13 秒（Z3 的 13 领主）。之后工蜂多了，100 块很少要 4 秒以上。
- 一次一句：同一次（从要领主到下了命令）`money_taken` 在说的时候，虫族自己的“卡人口！补领主”“快卡人口了，补领主”（Z18）不说。Z18 留给另一种情况：钱在、但幼虫被你用光了（`money_taken` 管不到）。
- 检查（合并 5ec67cd 以后，两局同时跑）：
  - pytest 996 个，34 秒。新的单测：13 领主从 9 秒外开始存（12 只工蜂）；3 只工蜂时 37 秒外不存、钱给工蜂；你花掉存着的钱时整条管线说“钱被用了，先补领主”，虫族自己的补领主不说；一次一句（`money_short` 在时 Z18 不说，不在时说）。
  - `zerg_money`（新，墙钟 27 秒）PASS：副驾为 13 领主存到 60 时合成人类用它变了一只工蜂，0.54 秒后说了一次“钱被用了，先补领主”，同一次里虫族自己的人口提醒 0 句；领主 17.0 秒下（没花的话约 13 秒）；最长一次存钱 12.0 秒（你花掉的 50 块要再攒约 5 秒）。第 1 次 FAIL 是场景的错：存到 40 时让合成人类变工蜂，钱不够，游戏没让变，所以本来就不该说。
  - `zerg_macro` PASS（墙钟 52 秒）：开局卡人口 13.5 秒（以前 13.5–13.7），领主 30.7 秒孵出来；中段 0.1 秒、加压 0.0 秒。总结：存钱 14 次，平均 2.1 秒，最长 8.0 秒。
  - `zerg_larva` PASS（35 秒）：卡人口 0.0 秒，早补领主 3 个，幼虫不够的提醒 3 次。
  - `autotest --fast`：对人族、神族、虫族都 PASS，各 62 秒，卡人口 0.0 秒，refused 0，missing 0。

Z22. **女王的价钱、被丢掉的命令、先告诉你再自己做**（Steven 2026-11-24："'有一次副驾下了补女王的命令，钱却不够，被游戏拒了'，我觉得这种情况可以先告诉用户自己去做，同时过个几秒再去检查用户有没有做。如果没有做的话，自己去做。"）：
- 为什么被拒：配置里女王 150 块（写着“待核实”），这个版本的游戏数据是 175（教练读的 GameFacts 里就是 `QUEEN: [175, 0]`）。银行里有 150–174 块时副驾以为够了，游戏拒绝（`NotEnoughMinerals`）。在 reason 里加上钱以后跑 `zerg_macro`：`2 queens of 4; 150 of 150 minerals free` 被拒，下一次 175 块成功；之前一局 `zerg_macro` 拒了 4 次，同一个孵化场连着 3 次。现在 `auto_queens` 开局从游戏数据读女王的价钱和人口（`bot_query` 里的 `calculate_cost` / `calculate_supply_cost`，守则 3），配置的 `cost` 改成 175，只在读不到数据时用。
- 被拒或被丢掉的命令不再算作“在造”。游戏报错（`NotEnoughMinerals` 等）是一种；另一种是你在同一步花了钱：游戏回答 Success，然后悄悄丢掉命令，没有错误（`zerg_tell` 第 2 次：6 个命令没回声、0 个被拒）。所以孵化场在 `DROPPED_S`（1 秒）内没带上这个命令就算 dropped；这段时间里你命令过这个孵化场的不算。刚下了命令、还没显示出来的孵化场，不再拿来造第二只。
- 先告诉你（auto 模式，`tell_first_s` 5 秒）：副驾要一只女王，有空的孵化场和人口，但钱不够；或者它的命令因为钱被拒、被丢掉。这时教练说一次“补女王”（`reminders.queens_short`，冷却还是 `remind_cooldown_s` 30 秒）。然后轮到你：从这句话起，到钱够了以后 5 秒。这段时间里副驾不造，钱也留着不给它的工蜂（只留它自己能用的那份，领主的钱照样先给领主）。这段时间里女王的数目涨了（你造的），这一次就结束，副驾不再造这一只；没涨的话，副驾在你的时间过后自己造。话没说出来（冷却中、教练关了）就不等你，副驾照原来的办法造。
  - 为什么从“钱够了”起算 5 秒：说这句话的时候钱通常还不够，你也造不了。要是从说话起算，钱在 5 秒以后才够时副驾一够就造，你根本没有机会。
  - 一次一句：从缺一只女王到有人造了是一次。这一次已经说过“补女王”，中间副驾的命令又被拒，不再说第二遍。缺女王但暂时没有空的孵化场或人口时，这一次不结束。
  - 屏幕上：副驾给女王存的钱也显示 `Save 175: Queen`（共用的显示，`Budget.describe`）。总结里 `money held for QUEEN` 也是它：注卵女王的存钱（Z3）以前就有，只是没显示。
- 写成可以复用的：`TellFirst`，里面没有虫族的东西。行为有一个 `tell`，虫族教练在 `bot_query` 里找一次（教练和行为是分开建的），每一步把行为要说的话说出来（`take`），优先级和 remind 模式的话一样（50）。共用代码没改。共用的工蜂、补给要不要也这样做，见 `docs/progress.md` 偏差 130 下面。
  - 现在（2026-11-27 代码审查第二批起）：`TellFirst` 在共用的 `copilot/coach/tell.py`，原来的 `copilot/races/zerg_tell.py` 已经删了。任何种族的教练都说它的话：管线在建副驾时把每个行为的 `tell` 交给教练一次（`Coach.collect_tellers`），`Coach.step` 每一步取它们的话；虫族教练不再在 `bot_query` 里找。单测还是 `tests/test_race_zerg_tell.py`。
- 总结一行：`auto_queens: queens ... ; 2 trained by the copilot, 0 refused by the game; cost 175 (game data); told you first N times: you made it A, the copilot after your turn B`。
- `tell_first_s: 0` 关掉（钱够就造，和以前一样）。
- 检查（合并 try-all `90b6508` 以后）：
  - pytest 1046 个，60 秒（这时别的会话也在跑）。新的 `tests/test_race_zerg_tell.py` 18 个：`TellFirst` 自己（说一次、等钱、钱够后 5 秒、你的那只结束这一次、中间死了一只不算你的、没说就不等、冷却、不缺了或模式离开 auto 就结束、0 是关）；整条管线（付不起：说一次、没钱一直等、钱够后 5 秒副驾造；你的时间里工蜂不花这笔钱；你造的那只结束这一次、副驾不造；被拒：不算在造、说、等、再造；别的原因被拒不说；被丢掉：不再拿那个孵化场、1 秒后算 dropped、说；你命令过的不算 dropped；关掉；教练关了；冷却）；价钱从游戏数据读、读不到用配置；教练找一次 `tell`。
  - `zerg_tell`（新，墙钟 33 秒）PASS：血池出现 0.18 秒后说“补女王”；钱够 5.00 秒后轮到副驾时，合成人类在同一步先用这笔钱变工蜂，游戏丢掉副驾的命令（没有错误），1.07 秒后算 dropped，同一步再说“补女王”；钱又够了 5.0 秒后副驾造（被丢掉的那只不算）；然后放一个分矿孵化场，又说一次，合成人类在钱够 1 秒后自己造，副驾那一次一只都没造。价钱 175（游戏数据），游戏没有拒绝别的。前 5 次 FAIL 都是场景的错：第一次轮到副驾时领主的钱先拿走了（合成人类等错了步）；两个孵化场时被拒那一次已经被另一个孵化场的话说过（一次一句，是对的）；一个孵化场时女王要等 13 领主的人口；后来没有幼虫可花。
  - `zerg_queens` PASS（墙钟 57 秒，9 项）：71.5 秒 4 只女王，和以前一样；副驾造了 4 只，被拒 0。
  - `zerg_build` PASS（墙钟 93 秒）：账本 108 发 108 回声，被拒 0（try-all 上是被拒 1、没回声 3）。合成人类打 hgp 自己造了 4 只女王，副驾 2 只（以前副驾发 6–8 次，包括被拒的），最后都是 6 只。有一次合成人类和副驾在同一步对同一个孵化场下了女王（两边看的是同一个画面），副驾那只排在后面，租约算“你抢回”（这局 auto_queens 2 个租约 1 个，总结标了 50%）。
  - `zerg_macro` PASS（墙钟 69 秒）：女王被拒 4 → 0；开局卡人口 13.7 秒（以前 13.5–13.7），中段、加压 0.0 秒。
  - `autotest --race zerg --fast` PASS（墙钟 68 秒）：refused 0、missing 0，卡人口 0.0 秒。女王 3 只，到目标 3；副驾造了 2 只（auto_queens 租约 2，以前 4，以前的包括被拒的），说了 1 次“补女王”，你的时间过后副驾自己造的。

Z23. **快挖完的基地不补工蜂**（Steven 2026-11-24："主矿矿快干了，就把农民拖到副矿，不用补过多的农民。/ 考虑到每个矿的资源情况，需要一些农民调度。"；共用部分是 Phase 1 的 34048f9，偏差 98）：
- `LarvaDrones.target` 里每个造好的孵化场（虫穴、主巢）按共用的 need 算（`copilot/macro/bases.py`：SC2 的 ideal_harvesters，最多每剩 `minerals_per_worker`（250）块矿一只工蜂），以前是 SC2 的 ideal（快挖完的矿片 SC2 还是每片算 2 只）。气矿照旧按 ideal。
- 和共用的 auto_worker 有一处不同：按 per_base 估的退路只在 SC2 一个数都没有（ideal 全是 0：测试里）时用。一个基地 need 是 0、SC2 还说 16 时，不为它造工蜂（共用的那个这时会退回每基地 16）。
- 提前派到新基地、基地之间平衡、“主矿快挖完了”的提醒、赛后的剩余矿，虫族以前就有（idle_worker 和教练是共用的）。
- 检查（合并 34048f9 以后）：
  - pytest 1060 个，42 秒。新的 3 个（`tests/test_race_zerg_macro.py`）：主矿每片剩 300（共 2400）时目标 10、有 12 只就不造（满的时候照旧造到 16）；主矿快挖完、分矿是满的：目标 10 + 16，为分矿造；主矿挖完了（need 0，SC2 还说 16）：目标 0，不退回 per_base。
  - `scenario drain --race zerg` PASS（墙钟 33 秒）：主矿剩 3 片、2700 块，SC2 的 ideal 变成 6；分矿造好前工蜂一直是 13（开始 13），一只都没为主矿造；提前派 6 只，造好 0.1 秒后都在；账本 23 发 23 回声。这个场景里删了矿片，SC2 的 ideal 自己就降了，分不出 need 和 ideal。
  - 所以又跑了一次 `minerals_per_worker: 1000`（`--config`，墙钟 33 秒，PASS）：满的主矿 10800 块，need 11、SC2 说 16。开局那一秒副驾一只工蜂都没造（12 只；250 时造了 1 只，13 只），分矿造好前一直 12 只；主矿删到 2700 以后 need 3，提前派 8 只（250 时 6 只）；auto_worker 的租约 3 个（250 时 7 个），都在分矿造好以后。也就是说工蜂的数目是 need 定的，不是 SC2 的 ideal。
  - `autotest --race zerg --fast` PASS（墙钟 62 秒）：2、4 分钟 16 只工蜂，卡人口 0.0 秒，refused 0、missing 0，和以前一样（这局的矿都还满，need 就是 ideal）。

Z24. **工蜂目标往前看 120 秒**（Steven 2026-11-24："如果考虑到有三矿，我们就不需要造满三矿的农民，主矿的农民可以少一点，毕竟快要挖光了。然后把农民挪到三矿，最多两矿半"，同意往前看："Yes, add it"；共用部分是 Phase 1 的 cb6e612，偏差 162）：
- `LarvaDrones.target` 里每个造好的孵化场按 `self.bases.need_ahead(snap, h)` 算（Z23 是 `need`）：`idle_worker.lookahead_s`（120）秒以后的需要，两只工蜂到那时会挖空的矿片（每片每秒 `field_rate_s` 1.79，120 秒 215 块）算 0，每 250 块一只的上限按那时剩下的算。新基地不变。只有造工蜂的目标往前看：快挖空的矿片上的工蜂留到挖完（idle_worker 的平衡、闲工蜂、空位照旧按现在的需要，`lookahead_moves` 关着）。`lookahead_s: 0` 和 Z23 一样。
- 顺带和共用的 auto_worker 对齐（775ebac）：退回 per_base 的条件加了“一片矿都不知道”。矿片没了以后 SC2 自己的 ideal 也是 0，以前虫族这时会退回每孵化场 16（没有气矿时）；现在只有测试里什么都没有时才退回。
- 检查（合并 cb6e612 以后）：
  - pytest 1071 个，42 秒。新的 3 个（`tests/test_race_zerg_macro.py`）：主矿一半矿片剩 200、一半 1500 时现在需要 16、120 秒后 8，目标 8，有 12 只不造（`lookahead_s: 0` 时造 3 只）；每片 500 时现在 16、120 秒后 10；SC2 报 0、知道别处的矿片时目标 0，什么都不知道时 16。Z23 的两个按新数改了（每片 300：目标 10 → 3，分矿 10 + 16 → 3 + 16）。
  - `scenario drain --race zerg` PASS（墙钟 36 秒），数和 Z23 一样（13 只、提前派 6、0 refused）：删剩的 3 片每片 900，120 秒后还在，往前看的数也是 6。
  - `autotest --race zerg --fast` PASS（墙钟 69 秒）：2/4 分钟工蜂 16/16，卡人口 0.0 秒，refused 0、缺回声 0。这么短的局里没有一片矿会在 120 秒内挖完，所以和以前一样。没跑 `scenario mineout_moves` 的虫族版。

Z25. **工蜂目标里的抽气房按 auto_gas 的计划算**（Steven 2026-11-24："我觉得更简化一点就是，根据现在剩余气的情况，你来决定安排多少个农民。哪怕我把他拖走了，但是你发现气不够了，你就把他拖进去"、"如果发现气矿总是不够用的，就多拖；如果发现气满了用不了了，就少拖"；共用部分是 Phase 1 的 153ae75，偏差 163）：
- `LarvaDrones.target` 里每个造好的抽气房按 `self.gas_count(g, snap)` 算，以前是 SC2 的 ideal（3）。气堆起来、共用的 auto_gas 把一个抽气房减到 1 时，目标里它就只算 1 只，不为空着的位置造工蜂（不改的话多造的会去采矿）。auto_gas 不在 auto（最近 2 秒没动过）时照旧算 SC2 的 3。
- 不用新接线：registry 把共用的 AutoGas 加进虫族的运营行为，并把它的 `slots` 给每个运营行为（`gas_slots`），LarvaDrones 也在里面。退回 per_base 的条件照旧看 SC2 的 ideal。
- 检查（合并 6e941e0 以后）：
  - ruff、mypy 通过；pytest 1093 个，47 秒。新的 1 个（`tests/test_race_zerg_macro.py`）：16 只工蜂、1 个蛋、1 个抽气房，auto_gas 把它计划成 1 时目标是 16 + 1，不造工蜂（旧代码是 19，测试失败）；计划是 3 或 auto_gas 关着时照旧造 2 只。
  - 游戏里的检查（`scenario gas_plan`、`scenario drain --race zerg`、`autotest --race zerg --fast`）在主会话的合并副本上跑，数字由主会话报告。这里没跑：两个游戏位都在用，主会话让先提交。

Z26. **跳虫变毒爆虫的指令是 4124**（主会话转来 Phase 1 的 simtest 发现，Steven 2026-11-24 同意修：“Yes, fix them”）：
- 在 SC2 5.0.17 里查过（`scenario baneling_morph`，墙钟 22 秒；2026-11-25 删了，`scenario zerg_morphs` 的 BANELING 行代替它，Z30）：game data 里 BANELING 的 creation ability 还是 80（`MorphZerglingToBaneling`），但它 `available: False`；burnysc2 表里的 `MORPHTOBANELING_BANELING`（4121）在这个版本是 `ObserverMorphtoObserverSiege`。两个都发给跳虫，SC2 回 `NotSupported`，没有 action error（所以模拟玩家只看到“下了指令、没出来”：它的 SyntheticHuman 不看 SC2 的回答）。有毒爆虫巢时 SC2 给跳虫列的能力里有 4124：game data 名字是 `MorphToBaneling`（按钮 Baneling，available），burnysc2 的枚举把 4124 叫成 `MOTHERSHIPCLOAK_ORACLECLOAKFIELD`（它的 id 是另一个版本的）。
- 4124 怎么下：对跳虫一条指令，不要目标、不要 queue，只要一个标签（原始指令和 burnysc2 的 `UnitCommand` 都行，SC2 回 Success）。跳虫的标签不变，马上变成 BANELINGCOCOON，身上带着 4124 的指令，14.2 秒后变成 BANELING。花 25 矿 25 气（game data 里 BANELING 的 50/25 是整个毒爆虫的价，减去跳虫的 25/0；burnysc2 的 `calculate_cost` 也是 25/25），不另占人口（0.5，和跳虫一样），要造好的毒爆虫巢（tech_requirement 96）。
- 改了：`scenarios/zerg_common.py` 的 `baneling_morph(bot)` 从 game data 按名字找（available 的 `MorphToBaneling`，没有就用 available 的 creation ability，再没有用 burnysc2 的），一局查一次。模拟玩家（`scenarios/sim_races.py` 的 `creation_id`，只改了毒爆虫那一处）和 `scenario zerg_build` 都用它；`pending` 因此把带 4124 的茧算成在路上的毒爆虫。`zerg_build` 数毒爆虫时把茧也算上（以前只数变好的，14 秒里会多变），还记下变出来的（`banelings_made`，按标签数见过的茧和毒爆虫），新检查 `banelings`：下过变形就要变出来至少一个（以前 `units_ordered` 记了 12 个，一个都没有）。
- 检查：
  - `scenario baneling_morph` PASS（22 秒）：80 和 4121 NotSupported；4124 原始指令和 burnysc2 都变出毒爆虫，各花 25/25；`baneling_morph` 选的是 4124。
  - `copilot simtest --race zerg --build pool --vs terran --difficulty Easy --seed 1`（墙钟 90 秒，跑完 8:00，平局）：毒爆虫指令 31 次，31 只不同的跳虫身上都看到 4124（4:24 到 7:53），没有一次“下了没来”；跳虫 55、蟑螂 14。存的矿：平均 202、最多 1265（Phase 1 的同一局：没 skip guard 时平均 903–1103、最多 5155–5910；有 skip guard 时 250、1570，毒爆虫一个没有）。
  - `scenario zerg_build` PASS（游戏 68 秒）：毒爆虫指令 10 次、变出 10 只（以前 12 次、0 只），账本 0 refused。
  - pytest 1136 个，41 秒；新的 6 个（`tests/test_baneling_morph.py`）：5.0.17 的 game data 选 4124；名字不 available 时不用；creation ability available 时用它；最后才用 burnysc2 的；一局查一次；模拟玩家发和数的都是 4124。
- 没改的（主会话的）：教练的 `GameFacts.creation` 里 BANELING 还是 game data 的 80（`copilot/coach/facts.py`），所以 build 里的毒爆虫步骤和兵种比例数不到茧（茧带的是 4124），变好以前算没做。改法：BANELING 用 `MorphToBaneling` 的 id（可以借 `baneling_morph` 的查法）。蟑螂变破坏者、腐化变巢虫、刺蛇变潜伏者的 id 没查过。

Z27. **虫族各个变形的指令（5.0.17）**（主会话要的，给 Phase 1 改教练的 `GameFacts.creation`，`copilot/coach/facts.py`；这里没改 `copilot/`）：
- `scenario zerg_morphs`（新的，墙钟 26 秒，PASS）：debug 只摆每个变形要的（毒爆虫巢、蟑螂巢、潜伏者巢、大飞龙塔、血池、分矿一个虫穴、感染深渊，几个王虫给人口，5000/5000），助手全关。每个变形一个源单位，先发 game data 的 creation ability，被拒再发源单位列出来的那个，再发 burnysc2 的；每个都是一条原始指令、一个标签、不要目标。
- 结果：只有毒爆虫的 id 不对（Z26），别的都是 game data 列的 id，也是 SC2 给源单位列的，一发就成。

| 变成 | 从 | game data 的 creation ability | SC2 给源单位列的（game data 名字） | 能用的 | 花费（实测） | 时间（实测 / game data） |
|---|---|---|---|---|---|---|
| BANELING | ZERGLING | 80 `MorphZerglingToBaneling`（available False，NotSupported） | 4124 `MorphToBaneling` | 4124 | 25 / 25 | 14.3 / 14.3 秒 |
| RAVAGER | ROACH | 2330 `MorphToRavager` | 2330 | 2330 | 25 / 75 | 12.1 / 12.1 秒 |
| LURKERMP | HYDRALISK | 2332 `MorphToLurker` | 2332 | 2332 | 50 / 100 | **18.0** / 24.7 秒 |
| OVERSEER | OVERLORD | 1448 `MorphToOverseer` | 1448 | 1448 | 50 / 50 | 12.0 / 11.9 秒 |
| BROODLORD | CORRUPTOR | 1372 `MorphToBroodLord` | 1372 | 1372 | 150 / 150 | 24.2 / 24.2 秒 |
| LAIR | HATCHERY | 1216 `UpgradeToLair` | 1216 | 1216 | 150 / 100 | 57.1 / 57.1 秒 |
| HIVE | LAIR | 1218 `UpgradeToHive` | 1218 | 1218 | 200 / 150 | 71.4 / 71.4 秒 |

- burnysc2 的 TRAIN_INFO 除了毒爆虫（4121，这个版本是 `ObserverMorphtoObserverSiege`）也都对。
- 变形中的样子（教练数“在路上”用）：源单位标签不变，一直带着变形的指令。毒爆虫茧 BANELINGCOCOON 带 4124、RAVAGERCOCOON 带 2330、LURKERMPEGG 带 2332、OVERLORDCOCOON 带 1448、BROODLORDCOCOON 带 1372；虫巢升级时类型还是 HATCHERY（带 1216）、LAIR（带 1218），好了才变。所以 `BuildTracker.have` 和 `army_count` 按 creation 的 id 数指令，只有毒爆虫数不到（茧带 4124，creation 是 80）。
- 花费：实测的和 burnysc2 的 `calculate_cost` 一样。game data 里单位的 cost 是整个单位的价（毒爆虫 50/25、虫穴 475/100、孵化场 325/0），变形的价是两者之差。game data 里 4124 这个能力的 cost 是 0/0（`calculate_ability_cost`），毒爆虫的 25/25 是 burnysc2 自己写死的；别的变形能力的 cost 和实测一样。
- 时间：潜伏者的 game data 时间（24.7 秒）比实测（18.0 秒）多 6.7 秒，教练的 `GameFacts.times` 会把潜伏者算晚。别的都对得上（±0.1 秒）。
- 给 Phase 1 改 `facts.py`：BANELING 的 creation 用 game data 里 available 的 `MorphToBaneling`（`scenarios/zerg_common.py` 的 `baneling_morph` 是这个查法）；花费别换成 `calculate_ability_cost`（4124 是 0/0），照旧 `calculate_cost`；潜伏者的时间要不要改成实测的 18 秒，看教练用不用它。

Z28. **抽气房里的工蜂也算**（主会话转来，Steven 2026-11-24："if necessary, after mege, do more round of integration test, make sure you capture most of those serious bugs"；神族会话的 ec2ffe8，偏差 105）：
- 毛病：`LarvaDrones` 数工蜂只数观测里看得见的（`own_count(snap, DRONES)`），在抽气房里面的工蜂不在观测里，所以每有一只在里面就多变一只。共用的 auto_worker 也是这样（神族 43 个探机对目标 41）。
- 先在游戏里查了 SC2 的工蜂人口（`food_workers`，burnysc2 的 `supply_workers`）数什么（新场景 `scenario drone_count`，墙钟 26 秒，PASS）：两个工蜂蛋在变时 `food_workers` 12，等于看得见的 12（人口用了 14）：蛋不算；工蜂变成抽气房那一步 12 → 11：变建筑的那只两边都不算了；3 只采气时看得见的在 12 和 13 之间跳，`food_workers` 一直 13：多半时间有一只在里面。所以“看得见的和 `food_workers` 取大的，再加蛋”不会把蛋算两次。
- 改了：`copilot/races/zerg_macro.py` 加 `drones_alive(snap)`（看得见的和 SC2 工蜂人口取大的），`LarvaDrones` 和教练的“补农民”（`zerg_coach.py` 的 `_worker_idle`）都用它。变建筑的工蜂不用另算：它已经不是工蜂了，副驾该补一只。
- `scenario zerg_build` 的工蜂检查以前用 SC2 的 ideal 和看得见的工蜂（和 protoss_build 以前一样两处不对）：现在按副驾自己的目标（流水线上一步的快照）、工蜂也按 `drones_alive` 那样数；新检查 `drones_not_over`：目标已经够了还开始变的工蜂蛋是 0（`OVER_TARGET_OK`）。
- 检查：
  - pytest 1176 个，48 秒；新的 2 个：16 只看得见、2 只在里面、1 个蛋、目标 19 时不变（旧的算法变 2 只，测试失败）；教练：14 只看得见、`food_workers` 16 时不说“补农民”（旧的说）。
  - `scenario zerg_build` PASS（游戏 72 秒）：多变 0 只，结束时目标 53、工蜂 53，晚 0.0 秒。把旧的数法放回去再跑一次：FAIL `drones_not_over`，多变 6 只（1:49 20/19，3:43–4:19 36/35、38/37、39/37），结束时 39 只对目标 34。
  - `autotest --race zerg --fast` PASS（62 秒）：2/4 分钟工蜂 16/16，卡人口 0.0 秒，refused 0、缺回声 0。

Z29. **“幼虫不够了”只在幼虫真是瓶颈时说**（主会话转来的 round-2 simtest z-zvtbane：sloppy、对 Air、种子 37，`runs/simtest-zerg-20261124-235413`）：
- 那局模拟玩家没造血池（Phase 1 在修模拟玩家）。教练在 2:32、2:43、3:03 说了三次“幼虫不够了，家里补个孵化场，B H”。看了那局的事件：主会话说“工蜂到目标了”不对，2:15 到 3:08 副驾一直报工蜂差 16 到 5 个（目标 35），每只幼虫一出来就被拿去变工蜂（13 个租约），存着 640–1055 矿。所以 Z20 的条件（20 秒里平均每个孵化场最多 0.5 只闲幼虫、300 矿）是满足的；可是说造孵化场不对：没有血池就没有女王、没有注卵，缺的是血池（教练 1:39 已经说了“落后了：血池”），多一个孵化场多出来的幼虫也只能变工蜂和王虫。
- 改了（`copilot/races/zerg_coach.py`）：`_larva_short` 多一个条件 `larva_unit_wanted`：build 的兵种比例里（没有就 `suggest.LARVA`）有一个从幼虫出的兵（不算工蜂、王虫：它们是 auto_worker 和 auto_supply 的），它的建筑造好了（Zerg 的 aliases：虫穴算孵化场），钱也够。没有就不说。所以没血池不说；比例只有蟑螂时没蟑螂巢或者气不够也不说。
- 检查：
  - pytest 1177 个，52 秒；新的 1 个（`tests/test_race_zerg_larva.py`）：没血池、幼虫一出来就被变工蜂、700 矿：不说（旧的说，测试失败）；没血池、幼虫攒着：也不说（“幼虫攒满了”也不说，没东西可造）；有血池：说；只有蟑螂的比例：没蟑螂巢不说、没气不说、都有才说。原来的幼虫不够测试都加了血池（它们测的是别的原因）。
  - 同一局 simtest 重跑（`copilot simtest --race zerg --build zvtbane --vs terran --difficulty Medium --ai-build Air --seed 37 --profile sloppy`，墙钟 87 秒；血池照样没造，build 3/29）：2:05–3:12 一样是 13 个工蜂租约、差 16 到 4 个、存 695–1125 矿，“幼虫不够了”0 次（以前 3 次）；教练说的是 build_next 2、build_behind 2、bank_minerals 8。

Z30. **测试审计里虫族的三件事**（Steven 2026-11-25："can we have a double review of our tests, do we need all of them, some of them can be combined, audit them"；`docs/test-audit.md`，主会话的精简回归 27 项里虫族的两项失败）：
- `scenario zerg_cocontrol` 第 3 次（select）FAIL“注卵租约在人动手前就结束了”：场景跟不上代码，不是副驾提前结束租约。auto_creep 从 2026-11-24 起把注卵女王多出来的能量拿去放肿瘤（debug 给了她 200），放完让她走回孵化场；下一次注卵到时她已经在孵化场边上，一下就注了，租约 0.18 秒就 done，比假人的 0.3 秒早。这个演练测的是注卵租约的抢回，所以场景里把 auto_creep 关了（肿瘤有自己的场景）。
- `scenario zerg_macro` 判定都过了，但 exit 1（`ProtocolError: A game has not been started yet`）：场景在自己的钩子里 `leave()`，`CopilotBot.on_step` 接着跑副驾那一半，auto_creep 的 `bot_query` 去问肿瘤的能力，游戏已经离开了。35 个场景都是这样结束的（虫族 11 个），只有那一步碰巧有查询或指令时才出错。所以改在 `copilot/bot.py`：场景的钩子离开游戏以后这一步就停（和墙钟上限的 leave 一样）。只停还不够：burnysc2 的 `_after_step` 看到上一步画过、这一步没画，会发“清掉画的东西”，这个请求没有 ProtocolError 保护（zerg_cocontrol 第一次重跑：`Not in a game`）；`_left_game` 把“上一步画过”和排着的画、动作都清掉。没按 simtest 的办法（不 leave，等游戏时间上限）：zerg_macro 206 秒就完了，上限 320 秒，每次要多跑两分钟游戏时间，别的场景也一样。
- `scenario baneling_morph` 删了：`zerg_morphs` 有 BANELING 那一行（在游戏里查），`tests/test_baneling_morph.py` 不用游戏查那个查法。它和 `zerg_morphs`、`drone_count` 共用的 `ASSISTS_OFF`、`PLAIN`、`ability_name` 搬到 `scenarios/zerg_common.py`。`zerg_morphs` 和 `drone_count` 留着，进“调查组”。
- 检查：pytest 1200 个，45 秒（新的 1 个，`tests/test_wall_limit.py`：场景离开游戏这一步就停，也不再要清画；没有这个判断时测试失败）。`scenario zerg_cocontrol` 两次 PASS（墙钟 33 秒，4 次试验都过、exit 0）；`scenario zerg_macro` 两次 PASS（54、55 秒，判定都过、`game_error: None`、exit 0）。
- 顺带看到的（没改）：`tests/test_rules_static.py` 的规则 4 grep 只认开头是 `"""` 的行当 docstring，`copilot/bot.py` 里 `_do_actions` 的 `self.client.actions(...)`（burnysc2 自己的那一处，合理的例外）只是因为前面的 docstring 引号单双数刚好才没被看见；我新加的 docstring 一开始把单双数翻了，这一行就报出来了。我把引号放到单独一行，让单双数和以前一样。最好把这一行明着写进 `NOT_UNIT_COMMANDS`（Phase 1 的测试文件）。

Z31. **每个基地都有注卵女王**（Steven 2026-11-25："I found in one of the test, for zerg , not every base has queue" / "I mean queen"）：
- 数据（主会话查的 simtest 摘要）：simtest-zerg-20261125-011350 结束时 4 个基地、7 个女王，只有 2 个注卵（creep 5，目标 6）；011216 3 个基地 3 个注卵、6 个 creep；011606 3 个基地 2 个注卵。原因：`QueenRoles` 只把离孵化场 `max_distance`（10）以内的女王给它当注卵女王，新开的分矿旁边没有女王；auto_queens 只看总数（`count >= target` 早就够了），多的女王都成了 creep 女王，也没有谁把一个派过去。
- 改了：
  - `QueenRoles`（`copilot/races/zerg_macro.py`）：原来的规则不动（在范围内最近的；你挪走了、别人也不在附近：还是她的）。还没有注卵女王的孵化场，从 `creep_queens`（2）以外多出来的女王里拿离它最近的，不管多远；你在 auto_creep 的 `human_hold_s`（20 秒）内命令过的不拿。拿到的从此是它的注卵女王，走过去的路上记在 `fetching` 里，路上别的女王离得近也不换（不会翻来翻去）；到了范围内就和别的注卵女王一样。`uncovered`：还没有的孵化场。creep_queens 现在是“缺注卵女王时留给铺毯的个数”：4 个基地 7 个女王是 4 注卵 3 creep。
  - auto_inject：被拿去的女王闲着、离她的孵化场还远时，租一步，下一条移动到离孵化场 `WALK_TO`（4）的地方（她走着不闲，auto_creep 不会拉她回去）；到了以后照常注卵。
  - auto_queens：除了总数，还看 `uncovered`（减去在训练的）：有孵化场没注卵女王、又没有多的可拿时，即使总数够了也训练一个，先在那个孵化场（trainers 本来就先挑没有注卵女王的）。没有血池时不训练。
  - 摘要多了“N fetched to a base without one, M bases without one at the end”。
- 检查：
  - pytest 1337 个，54 秒；新的 7 个（`tests/test_race_zerg_queens.py`）：远处的新基地拿 creep_queens 以外最近的女王（`creep_queens` None 时照旧不拿）；只剩 creep_queens 个时不拿、记为 uncovered；她走着时路过的 creep 女王不抢，到了也不变；你命令过的 20 秒内不拿、过了再拿；4 基地 7 女王是 4 注卵 3 creep；被拿去的女王收到一条移动、走着时不再发；没有能拿的女王时在那个基地训练一个（总数已经够了）。
  - `scenario zerg_queens` 加了第十项 `third`：阶段开始 20 秒时 debug 一个造好的孵化场（离所有女王和孵化场 16 以上，离 auto_creep 的 front 目标 22 以上）和主基地一个多的女王。PASS（墙钟 47 秒）：0.18 秒内有了注卵女王，21.2 秒到了范围内，那个基地注卵 2 次，没在那里训练女王，前两个基地的注卵女王一次没换；肿瘤 3、多余能量的肿瘤 3、扩散 2，十项都过。第一次把孵化场放在地图中间：它的军毯盖住了 front 目标，Simple64 上我们两个基地都占了，auto_creep 没有目标就一个肿瘤都不放了（`zerg_creep.goals`；场景放错了地方，不是这次改的毛病），所以改成离 front 远的地方。用旧的角色（不拿）跑：FAIL，新基地 35.9 秒才有，在那里训练了 2 个。
  - 同一局 simtest 重跑（`copilot simtest --race zerg --build zvpmacro --vs protoss --difficulty Medium --ai-build Air --map Simple128 --seed 63`，就是 011350，墙钟 153 秒）：以前 7 个女王 2 注卵 5 creep；现在 7 个女王 4 注卵 3 creep，拿了 2 次，结束时 0 个基地没有。第三个基地 5:20 造好，同一秒派人，5:30 注上；第四个 8:00 造好时也拿了一个（游戏结束，没走到）。
  - `copilot suite lean --only zerg_queens,zerg_build,zerg_macro,zerg_cocontrol`：4 个都 PASS（zerg_cocontrol 37 秒、zerg_build 133 秒〔有两次是等游戏位〕、zerg_queens 57 秒、zerg_macro 62 秒）。

Z32. **铺毯女王分到不同的基地和方向**（Steven 2026-11-25："did we try to balance them between bases?"）：
- 以前：注卵女王只按远近给（Z31 修了，每个基地一个就是注卵的平衡）；铺毯女王都朝同一批目标（next_bases 和 front）放肿瘤，等能量时走回*最近的*孵化场，所以会挤在一个基地。
- 改了（`copilot/races/zerg_creep.py`）：auto_creep 给前 `creep_queens`（2）个铺毯女王各一条 lane：自己的目标和自己的家。挑法：先挑别的 lane 没有的目标、再挑别的 lane 没有的家，再挑离目标近的家，最后挑她走得最少的。她的肿瘤只朝自己的目标放；等能量时回自己的家（离家 home_distance，离任何孵化场 HOME_MAX 以内就会走回去，家远也走）。目标还没盖上军毯、家还在，lane 就不变；目标到了（盖上了）或家没了，按同样的规则换一条（新基地占了一个目标时那条 lane 也换）。目标比 lane 少时共用目标、家不同；没有目标了只剩家。超过 creep_queens 的铺毯女王（玩家自己多造的、多出来的）没有 lane：照旧朝任何目标、回最近的孵化场；摘要里写“N creep queens beyond creep_queens”。没有加防守之类的新角色。
- 摘要多了 lanes N（goals G, homes H）、changed、beyond creep_queens。
- 检查：
  - pytest 1341 个，59 秒；新的 4 个（`tests/test_race_zerg_queens.py`）：三个基地、两个铺毯女王都站在主基地、两个目标（SOUTH 和 FRONT）：一个从分矿去 front，一个从主基地去 SOUTH，肿瘤各朝自己的方向，每个基地都有注卵女王；几次规划以后 lane 不变，SOUTH 盖上军毯后只有那一个换（换到 front、家和另一个不同），changed 1；没能量的女王走回自己的家（分矿），不是最近的主基地（以前她站着不动）；第三个铺毯女王没有 lane、照样放肿瘤。
  - `scenario zerg_queens` 加了第十一项 `lanes`：PASS（墙钟 50 秒），两个铺毯女王 lane 不同、最后各在自己的家（分矿和主基地），每个基地都有注卵女王；Simple64 上阶段末目标都盖满了，所以两条都是只有家（goals 0、homes 2），换过 2 次。
  - 同一局 simtest（种子 63，Simple128）三次的军毯：以前 30.4%、只修注卵 29.7%、注卵 + lanes 30.0%；3、4、5、6、7、8 分钟分别是 8.4/9.2/14.7/26.0/28.6/30.4、8.4/9.2/14.6/24.5/27.7/29.7、8.4/9.2/14.6/25.0/27.7/30.0。女王放的肿瘤 30、32、30，扩散 29、28、23。lanes 2（两个目标、两个家），换过 1 次。也就是说两个铺毯女王确实分开了，但这一局总的军毯面积没有变：限制它的是能量和肿瘤数，不是方向。lanes 那局最后 6 个女王（最多 7），死了一个，没查是哪一个。
  - `copilot suite lean --only zerg_queens,zerg_build,zerg_macro,zerg_cocontrol`：4 个都 PASS（36、86、55、61 秒）。

Z33. **2v2：两个敌人、一个盟友**（Steven 2026-11-25："can we support 2 V2 OR 3 V3 , OR 4V 4"，"start 2 v2 is fine"；Phase 1 在 runner 里加 2v2、在副驾里加盟友，启动器会话加菜单）：
- burnysc2 里：盟友的单位在 `bot.all_units`（alliance 2），不在副驾的己方单位里，也不在敌人里（快照拿的是 all_own_units 和 enemy_units），所以本来就不算威胁，`safe_distance` 只看敌人。`enemy_start_locations` 是除了自己以外的所有出生点：2v2 里也包括盟友的。
- 新文件 `copilot/races/zerg_team.py`：盟友的单位、主基地、建筑；敌人的出生点 = 其他出生点去掉附近（15 以内）有盟友主基地的那个（组队对战开局就能看见盟友的基地；看见之前所有其他出生点都可能是敌人）。Phase 1 的共用 helper（`enemy_starts()` 之类）进来以后换成它们。
  - 现在：2026-11-26 起换成了共用的 `copilot/teams.py`（三个种族都用：`enemy_starts`、`nearest_enemy_start`、`ally_halls`、`ally_buildings`），`copilot/races/zerg_team.py` 已经删了。auto_creep 和虫族教练在 `bot_query` 里用它们。单测还是 `tests/test_race_zerg_team.py`。
- auto_creep（`zerg_creep.py`）：`Geography` 多了 `enemies`（所有敌人出生点）和 `allies`（盟友的主基地），每 `TEAM_S`（5 秒）在 bot_query 里重读一次。front 我选的是**每个敌人出生点一个**（各 45%），这样两条铺毯 lane 自然各走一个方向；“不超过 front”按离那个点最近的敌人出生点算。next_bases：要比**任何一个**敌人出生点都离你近，盟友占了的基地不算目标。盟友的建筑和你的一样留出 `keep_off_structure`（贴着放游戏会拒），离盟友基地近的肿瘤没问题。
- 教练（`zerg_coach.py`）：“去分矿补个孵化场”的空基地不能是盟友的，也不能离任何一个敌人出生点比离你近；这些原来每 5 秒重读，2026-11-26 起从快照读（每一步）。
- 对手种族：虫族代码里没有按对手种族的逻辑，build 是共用代码按 `config/races/zerg.yaml` 的 `default_builds` 和对手种族挑的；2v2 用第一个对手（Phase 1 那边定），这边没改。
- 检查：pytest 1377 个，57 秒；新的 6 个（`tests/test_race_zerg_team.py`，假的 2v2：你 (50,50)、敌人 (150,50) 和 (50,150)、盟友 (130,130)，盟友还占了你旁边 (40,80) 的一个基地）：盟友的出生点不算敌人（没看见盟友基地时都算）；两个 front，盟友的基地不是目标（1v1 的看法会把它当目标）；三个基地都占了、两个铺毯女王：lane 各拿一个 front、肿瘤各朝自己的；盟友的建筑留出 keep_off，但肿瘤还在它旁边；快照的敌人里没有盟友；教练的空基地不是盟友的，也不是离第二个敌人更近的。`copilot suite lean --only zerg_queens,zerg_build,zerg_macro`：3 个都 PASS（58、91、61 秒）。
- 没做的：游戏里的 2v2 simtest。Phase 1 的 `--mode 2v2` 还没进 try-all（e9c0094 里只有 `copilot maps make-team`），进来以后在 Flat64_2v2 跑一局（3 分钟以内），看肿瘤是往敌人出生点去、不往盟友基地去，再换成共用的 helper。

Z34. **simtest 更严的检测器抓到的两件虫族的事**（Phase 1 的 `player_stalled`、`below_benchmark` 和 strict；27 次重跑，`suite-nightly-20261125-174705`）：
- **auto_creep 被拒 `CantSeeBuildLocation` 一次**（r3-zerg-hgp，5:01）：是肿瘤的扩散（1733，`BUILD_CREEPTUMOR_TUMOR`），在 (93.5, 35.5)。军毯不给视野，低处的肿瘤看不到悬崖上面，所以肿瘤范围内的点也可能看不见。改了（`zerg_creep.py`）：`GridCreep` 也读游戏的视野（`state.visibility`，2 = 现在看得见），肿瘤的扩散只挑现在看得见的点；一个都看不见就不扩散（和找不到点一样，过会儿再试）。女王的肿瘤不变：她先走过去，27 局里一次没被拒，限制她只会少了点。没加进 `config/refusals.yaml`：原因修了，剩下的只有一步之内视野变了的情况，真出现了应该看见，不该被白名单盖住。
- **r3-zerg-zvtbane（remind 模式）的三个标记**：同一个种子重跑三个都还在（这边没有可改的）：
  - 7:14 的 `player_stalled`（人口 73 平了 90 秒，存 2320 矿）：不是卡人口。5:30 到 8:00 人口从 71 掉到 35（单位被 Hard 人族打死），上限一直 84–90，所以不该有补领主的提醒。这段时间虫族的提醒一直在说：“幼虫攒满了：造跳虫”每 10–40 秒一次，“补农民”每 10–15 秒，“晶矿多了，花钱”6:06、6:46、7:16。是模拟玩家没反应（Phase 1 在看）。
  - 3:35 的 `reminder_missing`（没有 worker_idle）：虫族的“补农民”要有一只幼虫闲了 3 秒（和闲着的主基地一样），而这段时间幼虫一出来就被用掉了：3:02–3:45 玩家变了 11 只（8 次跳虫、3 只工蜂、1 个领主）。加了临时日志（没提交）重跑确认：3:04 到 3:45 大多一只幼虫都没有，有也在 2 秒内用掉；3:45.5 第一次有一只闲了 3.2 秒，3:45 就说了“补农民”。所以虫族的规则说得没错；simtest 的 `_expected` 对虫族把“主基地没在造”当成该说，可是孵化场从来不造工蜂。建议 Phase 1（`scenarios/simtest.py`）：虫族改成“有一只幼虫闲了 3 秒、工蜂不够”才算该说。
  - 5:00 工蜂 31（基准 32）：remind 模式下工蜂是玩家造的，幼虫都给了跳虫，同上。
- 检查：pytest 1437 个，68 秒；新的 3 个：肿瘤的扩散只去看得见的点（看不见的最好的点不选；全看不见就不扩散；旧代码会选看不见的那个）；女王的肿瘤不管视野；`GridCreep.visible` 读游戏的视野（2 看得见、1 只探过、出界不算；没给视野时都算看得见）。`simtest ... --build hgp ... --seed 59 --strict`：PASS，0 个标记，0 refused，没有任何 command_error（扩散 33 次）。`simtest ... --build zvtbane ... --seed 64 ... --strict`：同样三个标记，FAIL（原因见上，不在虫族这边）。`copilot suite lean --only zerg_queens,zerg_build`：都 PASS（51、79 秒）。

Z35. **2v2 小地图的一基地 build：`onebase`**（Steven 2026-11-25："when 2 v 2, and small map, should avoid create new base"，"还是发现2V2小地图，怎么还在开二基地呀 这所有的种族应该都不开吧"）：
- `builds/zerg/onebase.yaml`：16 血池、17 气，两个女王、四只跳虫，20 蟑螂巢、第二个气，四只蟑螂，第三个女王，进化腔、远程攻击一级、巢穴、蟑螂速度；兵种比例蟑螂 10、跳虫 4、破坏者 2。**没有任何 HATCHERY 步**：幼虫靠注卵（auto_inject），一个基地大约 22 只工蜂（矿 16、两个气 6）。主矿里补一个孵化场对幼虫有帮助，但 HATCHERY 步对模拟玩家（`sim_races` 总是去下一个分矿）和教练（“开分矿”）都是开分矿，所以留给你自己。名字在加载时都查过（规则 3），`copilot builds` 里有。
- 教练：这个 build 的步骤里没有“开分矿”。幼虫不够的那句（Z20）以前只要附近有空基地就说“去分矿补个孵化场”；现在 build 里没有 HATCHERY 步时只说“家里补个孵化场”（`ZergCoach.build_expands`）。主矿快挖完时的“该开分矿了”（共用的 expand_soon）照旧，那是对的。
- 2v2 实测（Flat64_2v2，盟友人族 Medium，对手神族 Medium + 人族 Medium，副驾开着，8 分钟，每局墙钟 134–143 秒）。对比的是今天的默认（2v2 用对第一个对手的 1v1 默认：对神族是 zvpmacro）：

| build | 种子 | 结束时军队价值 | 击杀价值 | 损失价值（军队） | 结束时基地 | 结束时工蜂 | 教练说“分矿/三矿” |
| --- | --- | --- | --- | --- | --- | --- | --- |
| onebase | 1 | **2725** | 6475 | **825** | 1 | 22 | 只有 7:51 的 expand_soon |
| onebase | 2 | **2050** | **5900** | **1775** | 1 | 20 | 只有 7:27 的 expand_soon |
| zvpmacro | 1 | 2000 | **7825** | 1800 | 2 | 37 | build_next 开分矿、开三矿、分矿孢子 |
| zvpmacro | 2 | 400 | 4375 | 2475 | 1（分矿没造成） | 19 | 开分矿 2 次，“去分矿补个孵化场” 18 次，“先造开分矿” 6 次；6:40 player_stalled |

  - 四局都是平局（8 分钟到了）。onebase 两局结束时军队都更大、损失都更少；击杀种子 2 更多、种子 1 少一些（种子 1 击杀减损失 5650 对 6025，种子 2 4125 对 1900）。两局都只有一个基地，教练没有提开分矿（除了主矿快挖完）。
  - onebase 两局都有 `below_benchmark`（2:59、4:59 工蜂少于基准）：一个基地最多 22 只，基准是按 1v1 开分矿的曲线定的，对这个 build 不适用。
  - 结论：onebase 在这两局比 zvpmacro 好（军队和损失两局都好，击杀一胜一负），可以做 2v2 的默认。只跑了两个种子。
- `config/races/zerg.yaml` 的 `2v2: onebase` 是主会话在按模式选 build 合进来以后加的（`6bc33d9`）。

Z36. **你一阵子不用幼虫，你那份也拿来造工蜂；价值报告按 auto_worker 自己的数来数工蜂**（主会话转来，Steven 2026-11-25：“我们的关键点是要测我们的 Copilot 呀”。价值报告 `suite-value-20261125-214734` 的虫族 1v1，每 10 分钟：开着副驾工蜂生产闲着 166 秒、关着 48 秒；兵的生产闲着 275 秒对 63 秒）：
- **先查原因**（临时日志，没提交；种子 1，开着）：
  - 第一轮只记了副驾自己也算工蜂不够的那些步：70% 被 Z2 的那一份挡住（一半幼虫留给你，可模拟玩家一阵子不用），14% 是 Z4 停的 3 秒，9% 是钱先给了 auto_supply。
  - 按这个加了下面的 `share_release_s` 以后，那一份一次都没再挡住，可报告的数没降（174 对 48）。
  - 第二轮按报告自己的条件记（有幼虫、50 矿、有人口、工蜂比目标少）：78 秒里有 54 秒副驾已经到了目标，报告还算不够。原因是报告数的是看得见的工蜂加工蜂蛋，气矿里的工蜂看不见（Z28）；副驾数的是 SC2 的工蜂人口（`food_workers`）。人族、神族的 auto_worker 有 `worker_count`（偏差 105），报告用的是它；虫族的 `LarvaDrones` 没有，报告就自己数。
  - 所以闲着的时间大半是尺子数错了。剩下的 24 秒：Z4 停的 15 秒，钱 7 秒，这一步已经在变 5 秒。
- **改了**（`copilot/races/zerg_macro.py`、`zerg_settings.py`、`config/races/zerg.yaml`）：
  - `LarvaDrones.worker_count`：活着的工蜂（气矿里的也算）加在路上的，就是它自己拿来和目标比的数。报告（`scenarios/simtest.py` 的 `_workers_enough`）现在用它，开着和关着都是这一把尺子。
  - `larva.share_release_s`（8 秒）：你 8 秒没用幼虫变任何东西，工蜂又不够，副驾就把你那份也用上（份额当 1.0），直到你再用一只幼虫。你在用幼虫时照旧是 Z2（留一半），你一用，Z4 照旧停 3 秒。设成 0 就永远留着，和以前的 Z2 一样。
  - 选 8 秒的理由：比 Z4 的 3 秒长，你补兵中间停几秒不会被抢走；又比注卵一轮短，攒下的幼虫不会放半分钟。
  - 摘要多一行：副驾变了几只工蜂，其中几只用的是你那份。
- 场景 `zerg_macro` 测的就是 Z2 那一份（场景里没人用幼虫），所以场景里设了 `share_release_s: 0`。
- **结果**（虫族 1v1 对神族 Medium，Simple96，种子 1、2，每 10 分钟的平均）：

| 代码 | 尺子 | 开着：工蜂生产闲着（秒） | 开着：兵的生产闲着（秒） | 关着：工蜂 / 兵（秒） | 工蜂 5:00 | 工蜂 8:00 |
| --- | --- | --- | --- | --- | --- | --- |
| 以前（Phase 1 的那次） | 旧 | 166 | 275 | 48 / 63 | 31 | 53 |
| 加了 `share_release_s` | 旧 | 174.2 | 239.7 | 48 / 74.2 | 32 | 53 |
| `share_release_s: 0`（就是 Z2） | 新 | 97.6 | 287.1 | — | 31.5 | 52 |
| **现在**（`suite-value-20261126-000246`） | 新 | **34.1** | **238.4** | 31.5 / 59.8 | 32 | 50 |

  - 关着时 5:00、8:00 的工蜂是 35、62。
  - 新尺子下，Z2 那一份的作用是 97.6 到 34.1，开着和关着的 31.5 差不多了。`share_release_s: 0` 那两局是单独跑的 simtest，同样的种子，数是我按每局结束的时间折成 10 分钟的（和报告的算法一样）。
  - 现在这两局里，副驾变的工蜂有一半左右用的是你那份（55 只里 27 只，52 只里 27 只）。
  - 8:00 只有种子 1 的数，种子 2 在 7:33 就赢了。
- **兵的生产闲着没降多少，不是副驾占着幼虫**：
  - 报告里虫族这一项只看有没有 3 只以上的幼虫，不看钱。
  - 开着时 auto_inject 注了 35 次、23 次。关着时模拟玩家不注卵（`not played: auto_inject, auto_queens`），幼虫少得多，很少攒到 3 只。
  - 看有钱的时候：幼虫闲着、又存了 500 以上（`player_idle_banked_s`），开着是 21.2、3.4 秒，关着是 96.3、15.1 秒。
  - 所以这一项量的大多是幼虫比钱多。建议 Phase 1：虫族只在够造最便宜的兵时才算闲着。
- **工蜂还是比关着少**（5:00 少 3 只，8:00 少 12 只）：这次的改动没改变工蜂数（31.5 到 32，52 到 50；只有两个种子，一改游戏就分岔）。
  - 副驾的目标是故意定低的：快挖完的矿按往前看的需要算，气多了少拖（Z23–Z25）。关着时模拟玩家按每矿 16、每气 3 造。
  - 还有一件没查的：目标只算造好的孵化场。第二轮日志里 1:50 到 2:15，分矿还没好，副驾停在 19 只，钱从 155 攒到 525。
- 检查：pytest 1510 个全过（新的 3 个：你 8 秒没用幼虫时用你那份、只把超出 Z2 的那几只算成用你那份；你一用就回到 Z2，`share_release_s: 0` 一直是 Z2；`worker_count` 把气矿里的工蜂算上，和目标一样是 19）。ruff、mypy 通过。`suite value` 四局 PASS，每局墙钟 126–179 秒，0 个标记。`suite lean --only zerg_larva,zerg_macro,zerg_queens,zerg_money,zerg_build` 5 项都 PASS。

Z37. **在造的孵化场也算进工蜂的目标**（主会话转来，Z36 留下的问题：1:50 到 2:15 分矿还没好，副驾停在 19 只工蜂，钱从 155 攒到 525）：
- 规则：一个在造的孵化场，如果在 `idle_worker.lookahead_s`（120 秒，Steven 定的“往前看”）以内造好，就按它将来的矿算进目标：一片矿 2 只（`BaseMinerals.future_ideal`，idle_worker 往新基地送工蜂也用它）。旁边没有矿的孵化场（家里补的）算 0。
- 造好要多久：游戏数据里孵化场的建造时间（规则 3，`Larva.read_game_data`，在 `bot_query` 里读一次）乘剩下的进度。读不到就当已经造好。孵化场的建造时间通常是 71 秒（这次没在日志里核实），比 120 秒短，所以一开始造就算进去。
- 为什么这样：工蜂蛋要 12 秒，走到分矿还要时间，分矿一好就该有人采。多出来的工蜂先在主矿采（主矿过了 16 个还能采，只是慢一点），分矿造好以后 idle_worker 把它们挪过去（Z23 的往前看也是这个意思）。
- 配置：`larva.count_building`（true；false 就只算造好的）。2026-11-26 起三族通用，搬到 `macro.auto_worker.count_building`（`copilot/macro/auto_worker.py`，偏差 188）。

Z38. **血池造好以前，领主等到幼虫能补满再造**（主会话转来：种子 1 开着副驾时分矿 0:55，关着 0:47）：
- 原因：开着副驾时，auto_supply 在 0:34.8、16/22 造了第二个领主（`supply 6 left`）。Z3 让虫族在上限 15 以后就按共用的 `late_supply_left: 6` 提前造，这 100 块正好是分矿差的那 8 秒（0:50 时 205 矿，0:55.5 才开分矿）。关着时模拟玩家只造了 0:17 那一个领主，0:48 就开了分矿。
- 规则：血池造好以前，幼虫只能变工蜂（1 人口）或领主，女王、兵都还不能造。所以 auto_supply 的领主要等到“剩下的人口 + 在路上的领主”不超过幼虫在领主出来以前能用掉的人口才造。能用掉的人口是：闲着的幼虫减去领主自己用的那只，加上每个孵化场在 `lead_s`（25 秒）里自然出的幼虫（每 `larva.spawn_s` 一只，11 秒，待核实；在造的孵化场从造好时算起）。
- 它只会让领主等，不会多造：共用规则和 Z19 不要的领主，它也不要。血池一造好就只用 Z3 的规则（女王、兵会一下子用掉很多人口）。
- 例子：3 只闲着的幼虫，16/22 时最多能补 5（2 + 3），所以等；17/22 时造。13 领主不变。只剩一只幼虫时是 19/22，就是标准的“19 领主”。
- 这个上限是硬的：这时幼虫只能变 1 人口的工蜂，所以不会因为它卡人口（下面 1v1 开着副驾卡人口 13.9 秒，关着 133.1 秒）。
- 配置：`larva.overlord_bound`（true）、`larva.spawn_s`（11）。摘要里记血池以前领主等了几秒（这几局都是 56 秒左右）。

Z39. **build 的下一步要的矿，副驾先不花**（同一局：0:57 开气矿以后，副驾 1:01、1:06、1:20.5 两只、1:28 一只地造工蜂，模拟玩家等 200 块造“17 血池”，到 1:33 才造，关着是 1:13。Z37 让目标更早变大，会更糟）：
- 规则：build 的当前一步（教练的 `status.current`，`copilot/pipeline.py` 的 `_build_step` 交给 auto_worker，`NextStep`）：
  - 按人口的步，人口到它以前的工蜂照常造；到了以后（按时间的步到了时间），这一步的矿（游戏数据的价）先留给你，工蜂只用多出来的钱。
  - 钱在攒的时候一直留；钱够了以后再给你 `larva.build_react_s`（6 秒，模拟玩家反应 0.8–4 秒）去做，你没做，工蜂就照常造。
  - 一步到了 `larva.build_yield_s`（20 秒）你还没做（不按 build 打，或者模拟玩家放弃了），也照常造。
  - 气还没到的步不留（跳虫速度 100/100：你也造不了，工蜂不用等）。
  - auto_queens 开着 auto 时，女王那一步不留：auto_queens 自己在 Budget 里留了 175，再留一次就是同一个女王留两份。
- 配置：`larva.build_yield_s`（20；0 就不留）、`larva.build_react_s`（6）。摘要里记工蜂为这个等了几秒。2026-11-26 起三族通用，搬到 `macro.auto_worker.build_yield_s`、`build_react_s`（偏差 188）。
- 第一版没有 6 秒这一条，工蜂一局等了 75–77 秒，多半是在等模拟玩家还没走到的那些步（见下面的女王）。加上以后是 46–48 秒。

Z36 补一条：**build 的当前一步是幼虫变的单位（跳虫、蟑螂……，`LARVA_UNITS`，从 burnysc2 的 TRAIN_INFO 取，工蜂除外）时，不放你那份幼虫。** 你 8 秒没用幼虫，可能正是在等钱或者等幼虫造它（第一轮 `suite-value-20261126-010227` 种子 1：教练记的两只跳虫 3:30，关着 2:03；加了这条以后 2:40–2:41）。

**结果**（虫族 1v1 对神族 Medium，Simple96，种子 1、2，每 10 分钟的平均；分矿、血池、三矿是教练的 build 记下的时间）：

| 代码 | 工蜂生产闲着（秒） | 工蜂 5:00 | 工蜂 8:00 | 分矿 | 血池 | 三矿 |
| --- | --- | --- | --- | --- | --- | --- |
| Z36 以后（`suite-value-20261126-000246`） | 34.1 | 32 | 50 | 0:55 | 1:33 | 3:51、4:08 |
| **现在**（`suite-value-20261126-022153`） | 101.3 | **48** | **64** | **0:47、0:48** | **1:17、1:18** | 3:51、3:59 |
| 现在但 `build_yield_s: 0`（单独两局） | 29.3 | 50 | 70 | 0:47、0:48 | 1:33 | 3:46、3:53 |
| 关着副驾（现在） | 53.1 | 35 | 62.5 | 0:48 | 1:13 | 3:25、3:32 |

- 分矿和关着一样了（Z38）。血池从 1:33 到 1:17（Z39；关掉 Z39 还是 1:33）。工蜂 5:00 多了 16 只，8:00 多了 14 只（Z37）。
- 工蜂生产闲着变多了，原因有两个，都是故意的：
  - 目标变大了（在造的孵化场也算），工蜂“不够”的时间变长；
  - Z39 留给你的钱（一局 46–48 秒）报告也算闲着。
  - 关掉 Z39，闲着只有 29.3 秒，比关着副驾的 53.1 还少，工蜂也多一些（50、70），可血池晚 20 秒。我留着 Z39：副驾的钱不该挡你的 build。不想要就设 `build_yield_s: 0`。
- 三矿还是比关着晚 20–30 秒，不是副驾的钱：是模拟玩家的问题（`scenarios/simtest.py`，交给 Phase 1）。
  - 开着副驾时，build 的女王是 auto_queens 造的，教练的 build 已经记成做完了。可模拟玩家自己的步子（`_copilots` 只跳过补给建筑）还停在女王那一步，要自己再造一个。
  - 它又要留着 auto_queens 存的 175（`leaves_held`），所以要有 350 才动，等的时候也不出兵。
  - 两个女王步各等 `step_give_up_s`（60 秒）才放弃（这次两局都是 2:30–2:31、3:30–3:32，“not affordable”），后面的两只跳虫（3:32–3:40，关着 2:03–2:15）、跳虫速度、三矿都跟着晚。
- 2v2（Flat64_2v2，onebase，盟友人族 Medium，对手神族 + 人族 Medium，`suite-value-20261126-022735`），开 / 关：
  - 工蜂生产闲着 21.1 / 6.5 秒（主会话转来的上一次是 97.4 / 8.6，那时模拟玩家的孵化场还有问题）；
  - 工蜂 5:00 是 21.5 / 24，8:00 是 22 / 32：一个基地加两个气，副驾的目标就是 22，关着时模拟玩家造多了；
  - 血池 0:42–0:43 / 0:34–0:35：build 写的是“16 血池”，开着时就在 16 人口造；关着时模拟玩家提前 2 人口（`supply_ahead`）就造了。和今天的改动无关。
- 检查：pytest 1529 个全过（新的 12 个：Z37 三个、Z38 两个、Z39 六个、Z36 一个；另外改了 Z3 的一个）。ruff、mypy 通过。`suite lean` 的 5 个虫族项都 PASS（zerg_build 的“工蜂晚了”按 Z39 算：留给 build 的钱不算晚）。value 1v1 四局、2v2 四局都 PASS，每局游戏墙钟 120–175 秒。

**虫族第一批自动技能（Z40–Z42）**（主会话转来，Steven 2026-11-26：“再帮我想一下，还有哪些兵种的哪些技能是可以自动释放的？比如说神族的使徒？”，主会话列了单子后：“交给会话做第一批吧”）。输血和腐蚀胆汁在 `copilot/races/zerg_casts.py`，经 `zerg.py` 的行为列表加进来；都是 off / remind / auto，默认 auto，配置在 `config/races/zerg.yaml`。潜伏者钻地后来改了分工（主会话 2026-11-26）：并进三个种族共用的部署行为 auto_deploy，爬虫也进去了（Z42）。

先在游戏里查（守则 3，新场景 `scenario zerg_casts`，调查组）。id 在 burnysc2 和 `data/stableid-98745.json` 里都对得上，游戏也列出来、接受：

| 技能 | id | 游戏列出来 / 回答 | 量到的 |
| --- | --- | --- | --- |
| 输血 | 1664 `TRANSFUSION_TRANSFUSION` | 女王列出 1664；Success | 50 能量（49.9，含回能）；立刻 +75 血（30.7 → 106.2），命令后 0.36 秒生效；`TRANSFUSION` buff 7.14 秒，之后满血；施法距离 7（game data）。**女王必须站在菌毯上**：在菌毯上输给菌毯外的蟑螂 Success，菌毯外输给菌毯上的 NotSupported |
| 腐蚀胆汁 | 2338 `EFFECT_CORROSIVEBILE` | 破坏者列出 2338；Success | 命令后 2.23 秒落地，60 伤害（打 1 甲的地堡也是 60：不算护甲）；效果 `RAVAGERCORROSIVEBILECP` 在 0.09–1.52 秒看得到；施法距离 9（game data）。上一发命令后 7.05 秒再丢被拒（Cooldown） |
| 潜伏者钻地 | 2108 `BURROWDOWN_LURKER` / 2110 `BURROWUP_LURKER` | 潜伏者列出 2108（没钻时还列 19 `SCAN_MOVE`：它没武器，攻击移动是 19）；Success | 钻下、钻出各一步之内类型就变了；钻地后射程 8、伤害 20（game data）。**给钻地的潜伏者下移动命令：NotSupported** |

还查到一件共用的事：施法的租约如果在命令的下一步就结束，restore prior 会把单位原来的命令（例如女王的攻击）还给它，有施法时间的技能就被打断了（探针：攻击中的女王，蟑螂 72 → 60，没加上血）。所以这里的施法租约都等施法出去（输血：目标身上有 buff 或女王的能量掉了）或者单位身上没有这个技能的命令了，才结束。别的种族做有施法时间的技能也会碰到（共用的教训）。

Z40. **自动输血 `auto_transfuse`**（`!transfuse` / `!transfusion`，中文名“自动输血”，remind 说“女王输血”，标签 `AI-transfuse`，颜色 [255, 120, 170]）：
- 目标：自己的单位或造好的建筑，同时满足：
  - 血不到一半（`below` 0.5），而且少了至少一次的量（`min_missing` 75，不浪费）；
  - 值钱（`min_value` 100 矿 + 气，game data 的价）：小狗、毒爆、工蜂不输；
  - 在交战：`hit_window_s`（2 秒，原来叫 `hit_s`）内掉过血；
  - 身上没有输血的 buff，`target_cooldown_s`（7 秒）内没给它输过。
- 女王：站在菌毯上（游戏的菌毯图，`bot_query` 每步读一次）；离目标 `cast_range` 7（原来叫 `range`）+ `walk`（1.5）以内，最近的那个；能量要够 50 + 她的活要留的：注卵女王留 `inject_keep`（25，下一次注卵），铺菌毯的女王留 `creep_keep`（25，下一个肿瘤），别的女王不留。角色用 `QueenRoles`（和 auto_inject、auto_queens、auto_creep 同一个）。一只女王一步只输一个目标，一个目标一步只有一只女王。
- 优先级 47：高于 kite（45）、auto_join、auto_inject；低于 low_hp_retreat（50）。女王在走去注卵时也可能被叫来输血，留的能量保证她还能注卵。restore prior：输完回去做原来的事。租约不算宏观的名额（`macro = False`），也不算守则 5 的部队比例（一下的施法）。

Z41. **自动腐蚀胆汁 `auto_bile`**（`!bile`，“自动腐蚀胆汁”，remind 说“胆汁打不会动的”，`AI-bile`，[190, 255, 60]）：
- 只打不会动的：架起的攻城坦克、对地的解放者、钻地的寡妇雷和潜伏者（看得见的）、力场，加上快照的 `enemy_defense`（光子炮、脊针、行星要塞、地堡这些会打地面的建筑）。会动的部队交给你。
  - 孢子、导弹塔、护盾电池不打：它们不打地面，快照里没有（`copilot/snapshot.py` 是共用的，这次没改）。
- 要几发：⌈(血 + 护盾) / 60⌉，减去已经在空中的（我们的和你的，`land_s` 2.3 秒以内、落点在目标半径 + 0.5 以内）。最值钱的目标先（game data 的价），每发用最近的、在射程 `cast_range`（9，原来叫 `range`）内、`cooldown_s`（7.5 秒）内没丢过的破坏者。你丢的胆汁也算：那只破坏者进冷却，那一发算在空中。
- 冷却 7.5 秒：7 秒时游戏拒过两次（命令后 7.05 秒），真的大概是 7.14 秒（标准速度 10 秒）从施法那一刻算，待核实。
- 优先级 47，restore prior。

Z42. **潜伏者、脊针爬虫、孢子爬虫进共用的部署表**（主会话转来，Steven 2026-11-26：“你 A 或移动它们时，拔起、走过去，到了在菌毯上扎下。没菌毯怎么办你定”，“潜伏者跟着部队前沿钻地”）。行为是人族会话的 `copilot/micro/behaviors/auto_deploy.py`（三族共用，偏差 185）。虫族在 `config/default.yaml` 的 `macro.auto_deploy.units` 加了三行，代码里加了爬虫要的三个表项。原来的 auto_lurker（补丁在共享笔记 `zerg-lurker-auto_lurker.patch`）不用了。
- **潜伏者** `LURKERMP` → `LURKERMPBURROWED`，钻下 2108 `BURROWDOWN_LURKER`、钻出 2110 `BURROWUP_LURKER`；通用的 3661、3662 也算你按的。
  - 位置 `ahead`，offset 1：钻在跳虫、蟑螂这些地面部队的前沿再往前 1 格，两个之间隔 2。
  - 路上敌方地面单位进到 8 + 2 以内，就地钻（和坦克一样）。
  - 没钻时它没武器：你的 A 游戏显示成 19 `SCAN_MOVE`，副驾再发给它时改成移动（和寡妇雷一样），路上照样算攻击。
- **两种爬虫**：脊针 `SPINECRAWLERUPROOTED` → `SPINECRAWLER`（扎根 1729、拔起 1725），孢子 `SPORECRAWLERUPROOTED` → `SPORECRAWLER`（1731、1727）。
  - 通用的 3680、3681 写在 `also` 里。
  - 位置 `here`（停在哪就在哪附近扎）。`at_spot`：扎根命令带点。
- **新加的表项**（三族都能用，人族的行不受影响）：
  - `engage: false`：路上不扎，只在停下的地方扎。爬虫拔起来走的时候打不了人，路上扎下去就到不了你要它去的地方。
  - `on_creep: true`、`footprint: 2`：扎根的点要求 2 x 2 格都有菌毯、能放建筑、上面没有别的建筑（我们的、对面的、这一步刚给别的爬虫选的）。在停下的地方 6 格（`max_adjust`）以内找最近的。菌毯用游戏的格子图，auto_deploy 的 `bot_query` 读，只在有爬虫的时候读，晚一步。
  - **没菌毯的地方（我定的）**：
    - 不扎，留在拔起的样子，说一次“这里没菌毯，爬虫扎不下”（`no_creep`，走教练的队列，15 秒最多一次）。
    - 等菌毯铺过来（肿瘤、新的孵化场），它自己扎。
    - 不把它送回有菌毯的地方：目的地是你定的（偏差 185 守住的那条）。
- **你下命令**：A、移动、右键到 3 格以外，扎着的先拔起，拔好后把你的命令原样再发，到了停下 2 秒（一群一起走的 1 秒）在菌毯上扎。你自己按拔起、扎根的，10 秒内不自动做什么，直到你下一个命令。
- **聊天**：`!lurker`、`!burrow`、`!crawler`、`!spine`、`!spore` 都是 `!deploy`。remind 模式说“潜伏者钻地，爬虫扎下”“先出土、拔起爬虫再走”。
- **改了别人的共用代码**（都很小）：
  - `GridCreep`（菌毯、放置格子）从 `zerg_creep.py` 挪到 `copilot/snapshot.py`，auto_creep 和 auto_deploy 共用一份。
  - auto_deploy：爬虫的租约要带 `structure=True`。游戏把爬虫（扎着、拔起的都是）算建筑，租约管理不给不说明的请求，第一次跑被拒了 629 次。
  - auto_deploy：走到位置的路上被挡住、停在半路的，再走一次（`MAX_WALKS` 2），然后就地部署。潜伏者往部队前沿走时常被跳虫挡住。
  - `scenarios/arena.py` 的 `Clearing` 加了 `our_home=True`：我们开局的基地留着，带它的菌毯。debug 放的肿瘤几乎不铺菌毯：30 秒后离肿瘤 2 格的地方还没有菌毯。

**游戏里查到的**（守则 3，`scenario zerg_deploy` 的 facts，auto_deploy 关着）
- 各形态游戏自己列出的能力：

| 形态 | 能力 | 建筑 |
| --- | --- | --- |
| `SPINECRAWLER` | 1, 4, 23, 1725（拔起） | 是 |
| `SPINECRAWLERUPROOTED` | 1, 4, 16, 17, 18, 19, 1729（扎根） | 是 |
| `SPORECRAWLER` | 1, 4, 23, 1727 | 是 |
| `SPORECRAWLERUPROOTED` | 1, 4, 16, 17, 18, 19, 1731 | 是 |
| `LURKERMP` | 1, 4, 16, 17, 18, 19, 23, 2108 | 否 |
| `LURKERMPBURROWED` | 1, 4, 23, 2110, 2550 | 否 |

- game data 的射程：扎着的脊针 7、孢子 7，钻地的潜伏者 8（伤害 20，Z42 原来查过）。
- **给扎着的爬虫、钻地的潜伏者单独下移动、右键、攻击，游戏既不回声也不报错**，副驾看不到。和架着的坦克一样（偏差 185）。办法：
  - 下命令时它们被选中，同时给别的单位下了命令（F2 全选的部队），副驾按选中算你命令了它们（`by_selection`）。场景里潜伏者就是这样拔起来的。
  - 爬虫是建筑，F2 选不到。单独移动爬虫，要你自己先按拔起（U），再右键。副驾负责到了在菌毯上扎下。
- 一条移动命令同时给拔起的脊针和孢子，游戏只执行脊针的（回声里只有脊针，孢子没有命令，也没有报错）；单独给孢子就走。人在游戏里框选两个爬虫右键是不是也这样，要 Steven 看（`docs/manual-test.md`）。副驾自己再发你的命令时是一个单位一条，不受影响。
- 一组命令（扎着的脊针、钻地的潜伏者、一只跳虫）的回声里只有跳虫。

**场景** `scenario zerg_deploy`（lean 一项，micro only，竞技场，约 35 秒墙钟）和 `scenario zerg_lurker`（value 里的 `m-lurker`）
- 爬虫：先是你的移动给扎着的脊针和孢子，游戏没执行（`heard` 假，和上面的事实一样）。人自己拔起，再一个一个移到 B（11 格外，主矿另一边的菌毯上）：18.8 秒后两个都扎在 B 的菌毯上（离 B 0 和 2，相隔 2）。再拔起、移到 C（9 格内没有菌毯）：它们留在拔起的样子，`no_creep` 记了 2 次。再移回 A：37 秒后都扎回菌毯上。
- 潜伏者（开）：生成 4.1 秒后自己钻地。F2 全选、A 到 16 格外：0.27 秒后开始钻出，11.7 秒后在 B 附近重新钻地（离 B 1.0 和 2.5）。副驾给它们定的位置在跳虫前沿前 0.3–0.4 格；它们实际开始钻地的地方，一个在前沿前 0.4，一个在前沿后 1.8。跳虫挡在路上，走了两次也没走到。这几次跑的数都差不多：总有一个停在跳虫里，最多在前沿后 2.2，都在跳虫中线前后。
- 潜伏者（关，`--compare`）：人自己让它们钻地，同样 A 过去：一步没动（0.0）。`--compare` 时 `scenario.json` 的 `value_rows` 有一行：潜伏者最后离你 A 的点多远（开：重新钻地的地方；关：原地），价值报告读得到（2026-11-26 代码审查）。zerg_deploy 不在 value 套件里（lean 里不带 `--compare`，没有这一行）。
- 路上：一起 A 过去，B 后面 3 格站着 4 个机枪兵。两个潜伏者在离 B 8.6 的地方就地钻地（射程 8 + 2）；机枪兵去掉后，15.1 秒在 B 附近重新钻地。
- 游戏一次都没拒绝副驾的命令（`refusals` 空）。

Z43. **毒爆拉散：虫族是跳虫和工蜂**（主会话转来，Steven 2026-11-26：“我觉得你要确保，如果适用的话，我们很多逻辑不是只在同一个种族上起作用”）。`baneling_split` 是三族共用的，名单在 `config/default.yaml` 的 `behaviors.baneling_split.units`，按种族分（详情和三族的数字在 `docs/progress.md` “毒爆拉散三族都用”）。虫族的：
- `ZERGLING`、`DRONE`：game data 里都是 Light（毒爆打轻甲 16 + 19，一下打死跳虫，工蜂 40 血挨两下死）。刺蛇（也是 Light，90 血）没加：要 3 个毒爆，虫族内战少见。
- 量到的好处小：8 只跳虫对 2 个毒爆，开着平均多活 1.4 只（lean，5 回对 5 回；关着一只不剩）；16 只对 4 个只多 0.3（3 回对 3 回）。原因：守则 5 的部队比例一次只让 40% 的跳虫走开；没被租的跳虫自己冲上去咬毒爆（近战，碰上就炸）；租约结束后被拉开的也回头再咬。场景 `banelings --race zerg` 用 8 对 2，门槛 0.5 只（lean 的 `banelings-zerg`）。2026-11-27 起场景每一步重发毒爆的命令（原来电脑在两次之间把毒爆往我们基地带，结果跟着出生点变），出生点也固定了：两种出生点上跳虫多活 1.0 和 1.4 只，关着一只不剩（`docs/progress.md`“毒爆拉散和出生点”）。
- 工蜂在矿区（`scenario banelings_workers --race zerg`，12 只工蜂，6 个毒爆沿矿线滚过来）：5 回对 5 回开着多活 2.4 只（3 回对 3 回时只多 0.3，那次是运气）；拉开的工蜂 1 秒多就回去采矿。门槛 1.0，不在 lean 里（lean 测人族的 SCV）。

Z44. **作战计划和侦查**（主会话转来，Steven 2026-11-26：“现在是守、是骚扰，还是打”，“提醒一下去做侦查”）。`builds/zerg/` 的 10 个 build 都有了 `plan:` 和 `scout:`（机制是共用的，偏差 178、186；格式 `builds/protoss/README.md`）。一览、时机的来源和“我们自己的”在 `builds/zerg/README.md` 和 `docs/progress.md` 的“虫族 build 的作战计划和侦查步骤”。
- 对位默认的 build：`zvtroach`（对人族）先守、补工蜂，攻防一级和蟑螂速度好了全军打对面三矿；`zvpmacro`（对神族）先守、跳虫速度好了骚扰、8:00 打；`zvzstd`（对虫族）先守、跳虫骚扰、蟑螂速度和 6 只蟑螂打；`hgp`（对随机）毒爆速度好了打；`onebase`（2v2）守斜坡，8 只蟑螂和升级好了跟盟友一起打。
- 侦查：0:01 第一个领主去对面分矿；人口 17–18 派工蜂看气矿和野建筑；跳虫（头两只，或跳虫速度好了）看分矿、三矿、兵力；巢穴好了变一只眼虫，用变形虫看科技和兵力。
- 机制在虫族用不上的地方（分队的话、`when` 不认别名、缺的目标和 `look`）记在 `docs/progress.md`，留给共用部分。

**场景**（`scenario zerg_transfuse | zerg_bile`，共用 `scenarios/zerg_fight.py`，lean 各一项，value 里 `m-transfuse`、`m-bile`）：
- 先清场（Steven 2026-11-26：“能不能直接把兵种做好，设置好两军交战这样的场景？”）：用共用的竞技场 `scenarios/arena.py` 的 `Clearing`（2026-11-26 换的，原来自己写的那份删了）。两边的单位都杀掉，只留我们开局后面的一个补给站和对面开局的主基地；地图一直全开（`keep_map`），对手的兵在哪都能命令、能数。
- 没用 `micro_only`：它会把种族的行为都去掉，输血和胆汁也在里面；改成别的辅助都关，只开要测的那个。
- 输血的交战放在菌毯上（场地上放几个肿瘤，等菌毯铺到）：女王离开菌毯就不能输。
- 每次试一回：我方的兵先摆好（胆汁的破坏者由模拟的人按住不动，过了租约的安静时间），然后对手的兵在 `gap` 外出现；会冲的每步都下攻击移动（电脑会在中间给它们自己的命令）。一方没了或者 25 秒就结束，只杀这一回造出来的（按 tag）。
- `--compare`：开、关轮流；`scenario.json` 里有 `value_rows`（what、on、off、better，`scenarios/value.py` 的 `value_row`），给 value 报告用。2026-11-26 代码审查以前价值报告不读它们（m-transfuse、m-bile、m-lurker 一行都没出，也没说缺）；现在 `value_rows` 是唯一的开关对比格式，m- 项没有一行就算缺。
- 结果（`--compare`，2026-11-26）：

| 场景 | 设置 | 开 | 关 |
| --- | --- | --- | --- |
| zerg_transfuse | 4 蟑螂 + 2 女王（200 能量）对 4 狂热者，菌毯上，3 回对 3 回 | 每回输 2 次；我方损失 0（3 回都是 0） | 每回丢 1 女王 + 1 蟑螂（275） |
| zerg_bile | 4 破坏者按住不动，对 2 辆架起的坦克 + 1 个没电的光子炮，8.5 远（坦克射程 13，破坏者 6），2 回对 2 回 | 每回丢 4–6 发；平均打掉 2 个目标；丢 2.5 个破坏者（250） | 打掉 0 个；4 个破坏者全丢（400） |

- 两个场景游戏都没拒过命令（0 个 command_error）。

**真对局**：`simtest --race zerg --build zvtroach --vs terran --difficulty Medium --map Simple96 --seed 1 --strict`，默认电脑和 `--ai-build Timing` 各一局：模拟玩家造了 14 个破坏者，可 8 分钟里两边一次都没交战（看到的敌方部队价值 0，平局），输血和胆汁都放了 0 次（那时潜伏者也还在：0 次；模拟玩家的默认兵种里没有潜伏者）。按主会话后来的话，不再为每个技能跑完整的 simtest；合并时主会话用 lean 里的模拟对局查有没有抢单位。

Z45. **自动补女王跟着 build 走 `follow_build`**（主会话转来：2026-11-27 虫族四个开局各打一局，hgp、zvpmacro、zvtbane 在 auto_queens 自动时都放弃了三矿，关掉 auto_queens 就走完了）：
- 让：build 的当前一步不是女王、Z39 正在给它留矿（同一个 `step_hold`：按时间的步到了时间，按人口的步到了女王会让人口越过它的时候；`build_yield_s` 20 秒以内；气够了；钱够了以后 `build_react_s` 6 秒以内），女王只用多出来的钱，给注卵女王攒的钱也一样。这时候不说“补女王”：钱是 build 的，不是不够。
  - 以前：hgp 2:45–3:05、zvtbane 同样时候，女王先花掉三矿的 300（造的是 build 里三矿后面那两个女王），20 秒一过工蜂接着花，模拟玩家 60 秒后放弃；zvpmacro 3:34 第四个女王用了攒到 280 的钱。
- 存：build 的当前一步是女王、人口或时间到了，这一步是副驾的（Z39 不给它留，`copilot_makes`），所以像注卵女王一样先存钱，工蜂等着；女王已经够目标也造一只（没有在造的女王时：副驾看到的这一步晚一步，刚下的那只还没算进去）。
  - 以前：zvpmacro 的第三个女王（铺军毯的）2:44 成了当前一步，工蜂一直抢钱，3:17 才造出来，后面的三矿跟着晚了。
- 只给虫族：只有虫族的女王是副驾自己造、又写在 build 里的东西。别的种族副驾造的（人口建筑）教练已经当作做完了（`rules_build.skipper`），不会挡 build。
- 配置：`auto_queens.follow_build`（默认 true；false 就和以前一样）。摘要的 auto_queens 一行多了“为 build 的这一步等了几秒、造了 build 的几个女王”（`yielded_s`、`for_build`）。
- 单测：`tests/test_race_zerg_queens.py` 的六个（让着、和 Z39 一样的时间、6 秒以后接着造、存钱造 build 的女王、够目标也造一只、接线）。
- 场景：没有新写。覆盖它的是 `copilot simtest` 跑 hgp、zvpmacro、zvtbane（默认设置，Simple128，Easy）：三局都一步没放弃，结果在 `docs/progress.md` 的“auto_queens 让着 build 的下一步”。

Z46. **开局人口就该下的建筑（12 血池），从第一帧起留着它的钱**（主会话转来，2026-12-04 的 simtest `runs/simtest-zerg-20261204-191029`：pool12 的血池 0:42 才下，应该在 0:17 左右；三族共用，偏差 203）：
- 原因有三个：
  - 第 0 帧 auto_worker 就造了一只工蜂。教练在一步里排在行为后面，第 0 帧还没看过 build，`_build_step` 给的是 None，Z39 没有步可留。
  - 有了这只工蜂就是 13/14，auto_supply 照 Z3 在 0:13 变 13 人口的领主（Z38 留着这个领主），存钱时模拟玩家要留着它的 100。
  - Z39 的 `build_yield_s`（20 秒）从 0:00 算，0:20 到期时钱还不到 200（12 个工蜂攒 150 要 17 秒左右，前面又被领主和工蜂花掉），工蜂接着造。
- 规则：
  - 教练还没看过 build 时（一局的第一帧；`!build` 换了 build 以后的那一下），流水线用 `BuildTracker.peek` 算出当前一步给行为，不改跟踪器（不记完成、不记开局有什么），跳过 auto_supply 管的领主步，和教练一样。
  - build 的当前一步是工蜂造的建筑（burnysc2 的 `TRAIN_INFO[DRONE]`），按人口、人口不超过第一帧的人口（`NextStep.at_start`：12 血池），游戏时间在 `opening_hold_s`（40 秒）以内：它的钱从第一帧起留着，没有 Z39 的 20 秒；钱够了以后照旧给你 `build_react_s`（6 秒）去下。
  - 这时 auto_supply 只用这一步的钱以外的钱：不够就不造领主，也不为它存钱（存了模拟玩家会再留 100，要 300 才下血池）。紧急的人口（偏差 170）照旧优先，开局里不会有。
- 标准开局不变：13 领主、17 孵化场、18 气、17 血池这些步都不是“第一帧就该下的”，Z38、Z39 照旧，第一只工蜂也照旧在 0:00（第一帧看到的是 16 或 17 人口的孵化场，前面的工蜂照旧造）。
- 配置：`macro.auto_worker.opening_hold_s`（40；0 就和以前一样）。
- 单测：`tests/test_race_zerg_macro.py` 三个（12 血池过了 20 秒还留、钱够了 6 秒、40 秒以后和关掉时照 Z39；13/14 时领主等血池、不存钱、标准的 13 领主照旧；第一帧看得到 build 的这一步，hgp 的第一只工蜂照旧），`tests/test_worker_steps.py` 两个（人族、神族的 12 兵营 / 12 传送门一样留；补给站、水晶塔不用它的钱），`tests/test_build_tracker_orders.py` 一个（`peek`）。
- 结果（`copilot simtest --race zerg --build pool12 --vs zerg --difficulty Easy --map Simple64`，种子 1）：血池从 0:42 到 0:17（模拟玩家的命令；以前 0:41.6）。数字和 zvtbane 的对照在 `docs/progress.md` 的“12 血池的钱从第一帧留着”。pool12 的气矿随后挪到血池后面（来源 InnI、MaXGrig），跳虫速度不再被模拟玩家放弃：22/22，0 个标记（`runs/simtest-zerg-20261204-221456`）。

## 测试结果（2026-11-23）

基础：主会话的 `e43a9c6`（从 `86cee4e` 快进，中间有共用测试修正、`autotest.spawn`、未知 ability id 不再崩溃、编队命令只重发一次）。

**单元测试**：`uv run ruff check . && uv run mypy copilot spikes scenarios && uv run pytest` 全部通过，620 个。虫族自己的：`tests/test_race_zerg.py`（资料、设置、语音、开局）、`test_race_zerg_macro.py`（工蜂、领主、幼虫份额、暂停、攒钱、注卵、编队命令、空闲工蜂）、`test_race_zerg_coach.py`（幼虫攒满、补农民、注卵晚了、领主的说法、开局里的领主步骤）。

**场景（都不是 realtime）**

| 场景 | 结果 | 数字 |
| --- | --- | --- |
| `zerg_macro` | PASS（3 次） | 0.09 秒第一只工蜂；12.95 秒、13 人口下领主；同时只有 1 个领主蛋；开局卡 13.5–13.7 秒；3 只空闲工蜂 0.18 秒去采矿；两个孵化场在女王出现后 0.09–0.18 秒注卵，75 秒里注卵 6 次；幼虫份额 840 步里 0 次超出，变了 15 只工蜂；中段卡人口 0.0 秒（改 `late_from_cap` 之前是 21 秒）；加压（82 只跳虫，到 0.5 人口/秒）卡人口 0.0 秒；账本 42 发 42 回声 |
| `zerg_group` | PASS | 1 队 4 → 5 → 7：F2 不选女王，选眼虫 |
| `zerg_lowhp` | PASS 3/3 | 蟑螂被租给 low_hp_retreat，离敌人 5.8 → 8.0，24–26/45 loops |
| `zerg_cocontrol --trials 2` | PASS 8/8（第 3 次） | single 2/2（2 步放手，冷却 2.95 秒）；group 2/2（租约保住，重发 1 次注卵，注上以后 0.09 秒恢复你的编队命令）；select 2/2；larva 2/2（暂停后 0.13、7.7 秒恢复）；账本 55 发 55 回声。第 2 次 6/8 的两个失败是场景的问题（注卵在 2 秒检查前就打完；场景先补满了工蜂），改了以后通过 |
| `zerg_build` | PASS（第 4、6 次） | 合成人类打 `hgp`：15/15 步、41 跳虫、22 毒爆、3 个孵化场；开局以后卡人口 0.0 秒；领主、工蜂都不晚（0.0 秒）；两个有女王的孵化场都注了卵，注卵租约 13 次；空闲工蜂 0.0；工蜂 2/3/4/5/6 分钟 18/25/31/50/55；账本 76 发 76 回声；p95 7.7 ms（不是 realtime）。56 秒墙钟打 6 分钟游戏。第 6 次在主会话的 37b1939 上（共用的分农民 8940bac 和它的修正）：一样都通过，idle_worker 在基地之间挪了 20 次工蜂，账本 102 发、99 回声，没回声的 3 个都是场景造成的（2 次合成人类同一步花了钱，1 次它抢了副驾的幼虫）。第 5 次在 8940bac 上崩在共用代码里（两个基地多出的工蜂一样多时排序出错），已经报给主会话、由它修了 |

**女王和军毯（Z12–Z14，2026-11-23 晚，基础 `18644d7`）**

- 单元测试：ruff、ruff format、mypy 通过；pytest 787 个全部通过。新的 `tests/test_race_zerg_queens.py`：分工（一个孵化场一只、一直是她、调走了还是她、死了换人）、注卵女王也注没有女王的孵化场、铺军毯的女王不注卵；补女王（血池前不造、到目标为止、目标可调、先给没女王的孵化场、主基地最后、训练中和刚下令的算数、钱/人口/忙时不造、注卵女王攒钱而铺军毯的不攒、同一步里女王和工蜂共用人口、你命令过的孵化场 20 秒不造、remind、report）；铺军毯（往分矿放、不挡分矿/矿/斜坡、没理由不放、目标都到了不放、不超过前方、你调走的女王 20 秒不碰、编队命令保住租约、你抢回、模式）；肿瘤（扩一次、被拒再试、没路就不管、`tumors: false`、你扩的算用掉、太久不能扩算用掉）；bot 那边（读格子、只在要的时候问、每秒一次）；总结里的两行、一个 report 出错不影响总结、状态行短名。
- `scenario zerg_queens`（新，不是 realtime）PASS 第 1 次：开局放血池、分矿孵化场、两个领主、全部资源，不放女王。71.5 秒有 4 只女王（注卵 2、铺军毯 2，副驾造了 4 只）；之后 100 秒里两个孵化场各注卵 4 次；女王放了 3 个肿瘤，肿瘤扩了 2 次，地图上 5 个肿瘤，没有一个在分矿位置 6.5 以内或斜坡口 3 以内；军毯 967 → 1306 格；合成人类调走一只铺军毯的女王，15 秒里副驾没租她、她没有肿瘤命令；账本 45 发 45 回声；p95 2.8 ms；40 秒墙钟。总结：`auto_queens: queens 4 at the end (inject 2, creep 2), most 4, target 4; 4 trained by the copilot`，`auto_creep: tumors: queens placed 3 (sent 3), 2 spread from tumors; 5 on the map at the last sample (most 5); creep 45.3% of the placeable ground`。Simple64 上离你比离敌人近的分矿只有自己的分矿（已经占了），所以目标只有“前方”，肿瘤扩得不多。
- 回归（Steven 2026-11-23 新规矩：单个测试墙钟不超过 3 分钟；我的跑法超过 180 秒就连 SC2 一起杀掉）。都在女王和军毯打开的情况下：
  - `autotest --race zerg --vs terran,protoss,zerg --fast`（带 spawn，5 分钟游戏）：3 局都 PASS，每局墙钟约 70 秒；p95 2.9–3.1 ms，refused 0，missing 0，卡人口 0.0 秒，2 分钟、4 分钟 16 只工蜂；租约 auto_queens 4、auto_creep 12–13、auto_inject 10、auto_supply 2、auto_worker 4。（三个对手是一条命令连着跑的，合起来约 3.5 分钟；以后一个对手一条命令。）
  - `zerg_macro` PASS，墙钟 48 秒：数字和以前一样（开局卡 13.7 秒，中段、加压 0.0 秒，注卵 6 次，幼虫份额 0 次超出，15 只工蜂）。
  - `zerg_build` PASS，墙钟 69 秒：开局后卡人口 0.0 秒，领主、工蜂不晚，女王租约 6、肿瘤 7；账本 87 发 83 回声，没回声的 2 个是合成人类同一步花了钱（`spend`），游戏另外拒了 auto_queens 2 次 NotEnoughMinerals（同样是合成人类先花了钱）。
  - `zerg_cocontrol` PASS（第一次墙钟 27 秒、第二次 28 秒）：第一次账本 45 发 43 回声，缺的 2 个是 auto_worker 的工蜂：0 秒时两只女王（4 人口）和两只工蜂同一步对着剩下的 4 人口下令。改成同一步共用人口（上面 Z13）以后第二次 43 发 43 回声。卡人口 17.8 秒（以前 5.7 秒）还在：这个场景 0 秒就给血池和全部资源，两只女王一下拿走 4 人口，共用的领主规则开局时还没有人口增长的记录，觉得路上 1 个领主就够，5 秒后才补。真打时女王在 1:45 左右才有，那时已经有记录；场景不检查人口。
  - `zerg_queens` 第二次 PASS，墙钟 48 秒（游戏 171 秒）：数字同第一次。
  - `zerg_group` PASS，墙钟 25 秒（1 队 4 → 5 → 7，F2 还是不选女王）；`zerg_lowhp` PASS，墙钟 23 秒。

**Steven 同意的三件事（Z16–Z18，2026-11-24，基础 `41f5da2`）**

- 单元测试：ruff、mypy 通过；pytest 942 个全部通过，22 秒。新的：教练 auto 模式下卡人口 3 秒后说、有领主蛋时不说、快卡（人口在涨、剩 2、没有领主在路上）、开局 13 领主不说、人口不动时不说、能关；注卵女王多余能量放肿瘤（能量 50 以上、注卵还剩 8 秒以上、没看到注卵开始的不放、能关）、放完走回；铺军毯女王走回（等能量时、没地方放时、近的不走、太远不走、你命令过的不走、编队命令保住租约）；游戏拒绝过的点不再选。
- `zerg_queens`（扩展到 9 项，墙钟 40–50 秒）PASS 两次：
  - 第一次（墙钟 50 秒）：注卵女王给了 100 能量，放了 1 个多余的肿瘤，离她的孵化场 8.5；铺军毯女王走回 3 次，没有一只在外面等超过 6 秒；杀掉所有领主、蛋和幼虫后 3.8 秒教练说“卡人口！补领主”，之前 auto 模式下一句人口提醒都没有。发现：多余的肿瘤发了 4 次只放下 1 个，游戏 3 次拒绝同一个点（`CantFindPlacementLocation`），改成拒绝过的点不再选（Z16）。
  - 第二次（墙钟 40 秒）：多余的肿瘤放了 2 个，账本 52 发 52 回声，游戏没有再拒绝。
- `autotest --fast`，一个对手一条命令：对人族 PASS（墙钟 52 秒）、对神族 PASS（60 秒）、对虫族 PASS（约 70 秒）；卡人口都是 0.0 秒，p95 2.7–3.1 ms，refused 0，missing 0；auto_creep 租约 24–29（以前 12–13：多了走回和多余的肿瘤）。

**幼虫少时早点补领主、幼虫不够时提醒补孵化场（Z19、Z20，2026-11-24）**

- 单元测试：pytest 956 个（合并 c8e72b4 以后 984 个）全部通过，约 30 秒。新的 `tests/test_race_zerg_larva.py`：幼虫少时早补（开局不变、幼虫多时不变、路上有领主时不补、能关、总结一行）；幼虫不够（说家里、说分矿、分矿有敌人时说家里、各种不说的情况、冷却、能关、幼虫攒满照旧、按游戏的 loop 计时窗口也够 20 秒）。
- `zerg_build`（墙钟 71 → 75 秒）之前、之后都 PASS：开局以后卡人口 0.0 → 0.0 秒；工蜂 2/3/4/5/6 分钟 18/25/34/38/38 → 18/22/33/38/38（3 分钟少 3 只，最后一样）；领主租约 12 → 11。这个场景的合成人类给副驾留 150 块，本来就不卡。
- `zerg_larva --compare`（新，每局墙钟约 30 秒，两局一共约 60–70 秒）：合成人类每秒把闲着的幼虫都变跳虫。

  | 次数 | 早补领主 | 卡人口 | 领主（早补的） | 工蜂 | 幼虫不够的提醒 |
  | --- | --- | --- | --- | --- | --- |
  | 1 | 开 / 关 | 0.0 / 0.0 秒 | 5（3）/ 4 | 11 / 16 | 0 / 0（条件的问题，见下） |
  | 2 | 开 / 关 | 0.0 / 0.0 秒 | 5（3）/ 4 | 14 / 12 | 3 / 3 |
  | 3 | 开 / 关 | 0.0 / 0.0 秒 | 5（3）/ 4 | 14 / 13 | 3 / 3 |

  - 两边都不卡人口：合成人类卡人口时用不了幼虫，幼虫就留给了副驾的领主。所以这个场景里早补领主没有东西可修，只是早了（7 个里 3 个是早补的）、多了一个领主。
  - 工蜂没有变慢：三次平均 13.0（开）对 13.7（关），次与次之间差得比这还多。
  - 幼虫不够的提醒第 1 次一次都没说：先是“20 秒里一只闲着的都没有”在每秒都用幼虫的人面前也不成立（两次之间总会闲一会），改成平均；然后按游戏的 loop 计时，窗口总差一点到 20 秒，修好并加了测试。之后每局说 3 次（冷却 10、20 秒），说的是“家里”（Simple64 没占的分矿都离敌人近）。
- 第 1 次的两局都卡了 17.8 秒：场景开局放的两个女王在 0 秒就把人口占满（20/20），和 `zerg_cocontrol` 一样。场景改成开局多放两个领主以后就没有了。
- 合并 `c8e72b4`（两个游戏位置）以后：`zerg_queens` PASS（墙钟 54 秒），`autotest --race zerg --vs terran --fast` PASS（62 秒，卡人口 0.0 秒），两个 `zerg_larva --compare` 同时跑各 69 秒。

**autotest**：`copilot autotest --race zerg --vs terran --difficulty Medium --games 1`（realtime，带 spawn）：PASS，p95 5.2 ms，refused 0，missing 0，空闲 0.0 工蜂·秒，卡人口 0.0 秒，2 分钟、4 分钟都是 16 只工蜂，租约 auto_inject 9、auto_supply 1、auto_worker 4。之前不带 spawn 的 `--fast` 3 分钟冒烟：卡人口 14.0 秒（就是 13 领主的开局），其余同上。

**场景跑出来、改掉的问题**

- 中段卡人口：开局规则一直用到人口上限 31，28/28 卡了 18 秒（Z3 的 `late_from_cap: 15`）。
- burnysc2 的 `calculate_cost(LARVA)` 每局报一次 ERROR：教练不再要幼虫的游戏数据。
- 代码审查（Z11 和注卵的编队命令）。
- 主会话说共用代码要加“基地之间分农民”（Steven 看到主矿 27/16）。虫族的新工蜂在它那只幼虫的孵化场孵出来、就在那里采矿，所以 auto_worker 现在先用“还有空位”（assigned < ideal）的孵化场的幼虫；领主不管在哪孵，还是先用幼虫最多的孵化场的（`Larva.free(room_first=True)`，有测试）。

**一个要 Steven 知道的发现：你把钱全花在兵上时，副驾造不出领主**

- `zerg_build` 第 2 次：合成人类每 3 秒用 2 只幼虫造跳虫、毒爆，一有钱就花。它在每一步里比副驾先下命令，副驾攒不到 100 块：从 213 秒到 232 秒造不出领主，44/44 卡了 13 秒。工蜂也一样：3 到 4 分钟一直是 25 只。
- 副驾没法抢你的钱（SC2 里钱留不住），这是 auto_supply 做不到的事。之后的场景改成合成人类造兵时给副驾留 150（一个领主加一只工蜂），就不卡了（第 4 次 0.0 秒）。
- 真打的时候，如果你像那样一直造兵：可以留一点钱，或者在快卡的时候自己补领主。auto 模式下教练不提醒人口（Steven 原来定的规则）。要不要让虫族的教练在“副驾想造领主、但钱或幼虫被用光了好几秒”时也提醒“补领主”，等 Steven 定。

## Steven 手动打一局虫族：看什么

命令（默认跟 `hgp` 开局；对神族 `roach`，对虫族 `pool`）：

```powershell
C:\Users\<you>\.local\bin\uv.exe run copilot play --race zerg --vs terran --difficulty Medium
```

你自己造建筑（分矿、气矿、血池）和兵，副驾管工蜂、领主、女王、注卵、铺军毯、闲着的工蜂。

1. **开局**：0 秒副驾变一只工蜂；13/14 时变领主（约 13 秒，幼虫上有 `AI-overlord`）；14/14 等领主出来（约 31 秒）。这段卡人口是标准开局，不是问题。
2. **之后不卡人口**：第二个领主大约 16/22 时就造，之后按速度提前造。告诉我卡过几次、多久（总结里 `supply blocked`）。
   - 你一直用幼虫造兵、幼虫总是不够时，副驾会早一点补领主（Z19），总结里 `auto_supply: overlords: ... M early`。觉得领主多了：`early_overlords.extra_lead_s`（12）调小或 `enabled: false`。
3. **工蜂**：血池造好以前幼虫全变工蜂（到 16 只，每个气矿再加 3 只）。血池好了以后副驾只用一半左右，剩下的是你的。
   - 你按 S Z 造跳虫时，副驾 3 秒内不碰幼虫。看看有没有“我要按的幼虫被抢走了”的情况。
   - 觉得副驾造工蜂太多或太少：`config/races/zerg.yaml` 的 `larva.share`（0.5）。`!drone off` 关掉。
4. **女王**：血池好了以后，副驾在闲着的孵化场造女王（孵化场上有 `AI-queen`），到“每个孵化场 1 只 + 2 只”为止。
   - 分矿好了就会给分矿造它的注卵女王。看总结里的 `auto_queens: queens N at the end (inject ..., creep ...)`。
   - 你要升主巢时主基地正在造女王：副驾尽量用别的孵化场造铺军毯的女王，但主基地的第一个女王还是它造。碰到了告诉我。
   - 你取消副驾的女王：那个孵化场 20 秒内不再造。觉得女王太多或太少：`zerg.yaml` 的 `auto_queens.creep_queens`（2）。`!queens off` 关掉。
5. **注卵**：每个孵化场的注卵女王有 25 能量就自动注卵（女王上有 `AI-inject`）。
   - 女王走过去时你点她走开：副驾马上放手（3 秒内不再碰她）。
   - 你在用的女王（有命令的）副驾不碰；注卵晚了 4 秒，教练说“注卵”。
   - 注卵女王能量攒到 50 以上（漏过注卵时）会在自己孵化场旁边放一个肿瘤再回来（Z16），注卵不会因此晚。觉得碍事：`auto_creep.inject_queens: false`。
6. **铺军毯**：另外两只女王有 25 能量就往分矿、往前方放肿瘤（`AI-creep`），埋好的肿瘤过一会自己往前扩一次。
   - 看肿瘤有没有挡住你要放分矿的位置、矿区、斜坡口。挡了告诉我在哪。
   - 你调走一只铺军毯的女王（比如去防守）：20 秒内副驾不碰她。之后她闲着，副驾会让她回军毯边上放肿瘤。觉得 20 秒太短：`auto_creep.human_hold_s`。
   - 她放完肿瘤、能量不够时会自己走回最近的孵化场旁边（Z17），不留在军毯边上。看看她来回走是不是碍事。
   - 军毯铺到离敌人家多远停：`auto_creep.front`（0.45）。总结里有 `auto_creep: tumors: ...; creep N% of the placeable ground`。
   - `!creep off` 关掉；`!creep remind` 时副驾不放，有女王闲着时说“可以铺军毯”。
7. **教练**：3 只幼虫攒在一个孵化场 3 秒，说“幼虫攒满了：造……”，屏幕上 `Make: ...`。领主快卡、卡了说“补领主”：`!overlord remind` 或 off 时照常说；auto 时只在副驾造不出领主（你把钱或幼虫都用在兵上）、也没有领主在路上 3 秒时说（Z18）。告诉我这句来得是不是太晚、太早或太多。
   - 幼虫 20 秒都不够用、手上有 300 以上时，说“幼虫不够了，去分矿补个孵化场”或“家里补个孵化场”（Z20），屏幕上 `Make: Hatchery [B H] ...`。告诉我说得是不是太早、太多，说的地方对不对。
8. **开关**：`!inject off|remind|auto`，`!queens ...`，`!creep ...`，`!drone ...`，`!overlord ...`，`!status`。`!repair auto` 应该说“这个种族没有自动修理”。
9. **快捷键**：“下一步”说的键（B H、B E、B S、S Z、Q……）对不对，错了告诉我哪个。
10. **自动编队**：1 队里有没有女王、眼虫（`scenario zerg_group` 看到的是 F2 不选女王，见上面）。
11. **语音的叫法**：跳虫、毒爆、蟑螂、领主、女王、工蜂，听着自然吗。
12. **局后**：总结里 on_step p95 < 20 ms，账本 refused 0、never echoed 0。`runs/<时间>/events.jsonl` 里，你按 S Z 时要有 `human_command`，ability 1343（LARVATRAIN_ZERGLING）：这说明 Z4 看得到你用幼虫。
13. **先告诉你再自己做**（Z22）：血池好了、钱不够时听到“补女王”。钱够了以后 5 秒内自己在孵化场按 Q：副驾不再造这一只；不按的话 5 秒后副驾造。觉得 5 秒太短或太长告诉我（`races.zerg.auto_queens.tell_first_s`）。局后总结的 `told you first N times: you made it A, the copilot after your turn B`。
