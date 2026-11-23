# 虫族（zerg）

虫族会话的记录：做了什么、和设计的偏差（Z1、Z2……）、测试结果、Steven 手动打一局虫族时要看什么。能改哪些文件见 `docs/progress.md` 的“神族、虫族会话：各自能改哪些文件”。

## 做了什么（2026-11-23）

起点：分支 `claude/heuristic-bell-b1821e` 的 `86cee4e`（528 个测试）。

**文件**

- `copilot/races/zerg.py`：虫族的 `PROFILE`、`SETTINGS`、`macro`（构造虫族的运营行为）。
- `copilot/races/zerg_settings.py`：`ZergSettings`，在共用的 `RaceConfig` 上加了 `larva:`（幼虫规则）和 `auto_inject:`。
- `copilot/races/zerg_macro.py`：虫族的 auto_worker、auto_supply、auto_inject。
- `copilot/races/zerg_coach.py`：`ZergCoach`，三条规则换成虫族的说法。
- `config/races/zerg.yaml`、`zerg.zh.yaml`：可调的设置、语音用词。
- `builds/zerg/`：三个示例开局 `hgp`（对人族）、`roach`（对神族）、`pool`（对虫族）。
- `tests/test_race_zerg.py`、`test_race_zerg_macro.py`、`test_race_zerg_coach.py`。
- `scenarios/zerg_macro.py`、`zerg_build.py`、`zerg_cocontrol.py`、`zerg_group.py`、`zerg_lowhp.py`、`zerg_common.py`，登记在 `scenarios/__init__.py` 虫族那一行下面。

**游戏事实（`PROFILE`）**

- 农民 DRONE，采矿 HARVEST_GATHER_DRONE / HARVEST_RETURN_DRONE。
- 主城 HATCHERY、LAIR、HIVE；气矿 EXTRACTOR、EXTRACTORRICH。
- `worker_trainers` 是空的：工蜂从幼虫来，不是主城造。
- 人口：OVERLORD，由 LARVATRAIN_OVERLORD 变出来；`supply_footprint` 0（领主不用放）。
- `builder_stays`：True。工蜂变成建筑就没了，不用送回去（不恢复）。
- `quick_return_after` 空，`escorts` False（工蜂不修理）。
- 别名：主城升级后还算孵化场，眼虫算领主，钻地的单位算原来的单位，大龙塔算龙塔。
- 不算部队（`non_army`）：空壳说明里的清单，加上 DRONEBURROWED、QUEENBURROWED。没有叫 LOCUST 的，只有 LOCUSTMP、LOCUSTMPFLYING。
- `!词`：`!inject`（自动注卵），另外 `!drone` = `!scv`，`!overlord` = `!supply`。
- 所有名字都在 burnysc2 7.3.0 里查过（`PROFILE.problems()` 为空，`tests/test_races.py` 检查）。

**运营行为（都能切换 off / remind / auto，默认 auto，只经过租约和账本）**

| 行为 | 做什么 | 标签、颜色 |
| --- | --- | --- |
| auto_supply | 快卡人口时用一只幼虫变领主。规则和人族一样（开局一次一个，之后按人口上涨的速度提前），领主蛋算“在路上”。要造的时候先攒钱（Z3）。 | `AI-overlord`，[120, 200, 255] |
| auto_worker | 工蜂少于目标时用幼虫变工蜂。目标和人族一样（主城和气矿的 ideal_harvesters，最多 70）。给玩家留一份幼虫（Z2）；玩家自己用幼虫后停 3 秒（Z4）。 | `AI-drone`，[255, 255, 120] |
| idle_worker | 共用的那个：闲着的工蜂去采矿。 | `AI-work` |
| auto_inject | 有能量、闲着的女王给附近没注卵的孵化场注卵（Z8）。 | `AI-inject`，[200, 255, 80] |

- 没有 auto_repair：`!repair auto` 会说“这个种族没有自动修理”。
- 花钱的都先 `self.budget.take(...)`：auto_supply（优先级 30）先占，auto_worker（25）只能用剩下的。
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

Z4. **你用幼虫时，auto_worker 停一下**：你用任何幼虫变东西（`LARVATRAIN_*`，从 burnysc2 的 TRAIN_INFO 取），auto_worker `larva.human_pause_s`（3 秒）内不碰幼虫。守则 4 本来只管你下过命令的那个单位；幼虫是一群，你按 Z 的时候副驾抢走一只，你的下一个 Z 就没了。auto_supply 不停：卡人口比少一只兵更糟。

Z5. **女王、领主、眼虫不算部队**：按空壳说明，不进规则 5 的部队数、不被自动编队放进 1 队、不被 auto_join 拉去打、不被 low_hp_retreat 后撤。可是自动编队用的是 SC2 自己的“选全部部队”（F2），F2 选不选女王由游戏决定，结果见下面 `zerg_group`。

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
- 编队命令（Steven："No, keep helping"）：女王走去注卵时，你框选她和别的单位一起移动（≥ 3 个），租约保留，副驾再发一次注卵，注完以后她再跟你的命令走。和 b6395a4 里 auto_supply 的做法一样。只点她一个（1–2 个单位）：马上放手，3 秒冷却。

Z11. **幼虫的租约从不恢复编队命令**：共用规则是“编队命令经过租约，租约结束时把它恢复”。幼虫的租约只有一步，那一步里你框了 3 只以上幼虫按 Z，这只幼虫已经变成蛋了（或者被你的命令用掉了）。再把你的命令发给它，游戏会拒（autotest 里算 echoes missing），或者多变一只你没要的。所以 `zerg_macro.morph_done` 结束租约时不恢复。代码审查发现的（2026-11-23），同时修的还有：你刚命令过的幼虫不再挑（规则 4 会一直拒它，其他幼虫却闲着）；女王的“命令看到过”每次新租约重新算。

Z9. **毒爆拉散不管虫族的单位**：`baneling_split` 的单位还是人族的（陆战队、掠夺者），虫族没有这些，所以它对虫族什么都不做。没改成跳虫：`scenario banelings` 只能放陆战队，测不了。要不要让跳虫、刺蛇躲毒爆（虫族内战），等 Steven 定。

Z10. **快捷键都没核实**：`zerg.yaml` 的 `hotkeys` 是按 SC2 标准键位写的，幼虫的单位写成“S + 单位键”（选中孵化场按 S 选幼虫）。要在游戏里一个一个对一下。语音的单位名用的是常见叫法（跳虫、毒爆、蟑螂、飞龙、女王、领主），不是官方译名。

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
C:\Users\flash\.local\bin\uv.exe run copilot play --race zerg --vs terran --difficulty Medium
```

你自己造建筑（分矿、气矿、血池、女王）和兵，副驾只管工蜂、领主、注卵、闲着的工蜂。

1. **开局**：0 秒副驾变一只工蜂；13/14 时变领主（约 13 秒，幼虫上有 `AI-overlord`）；14/14 等领主出来（约 31 秒）。这段卡人口是标准开局，不是问题。
2. **之后不卡人口**：第二个领主大约 16/22 时就造，之后按速度提前造。告诉我卡过几次、多久（总结里 `supply blocked`）。
3. **工蜂**：血池造好以前幼虫全变工蜂（到 16 只，每个气矿再加 3 只）。血池好了以后副驾只用一半左右，剩下的是你的。
   - 你按 S Z 造跳虫时，副驾 3 秒内不碰幼虫。看看有没有“我要按的幼虫被抢走了”的情况。
   - 觉得副驾造工蜂太多或太少：`config/races/zerg.yaml` 的 `larva.share`（0.5）。`!drone off` 关掉。
4. **注卵**：造两个女王，放在孵化场旁边不动。有 25 能量就自动注卵（女王上有 `AI-inject`）。
   - 女王走过去时你点她走开：副驾马上放手（3 秒内不再碰她）。
   - 你在用的女王（有命令的）副驾不碰；注卵晚了 4 秒，教练说“注卵”。
5. **教练**：3 只幼虫攒在一个孵化场 3 秒，说“幼虫攒满了：造……”，屏幕上 `Make: ...`。领主快卡、卡了说“补领主”（只在 `!overlord remind` 或 off 时）。
6. **开关**：`!inject off|remind|auto`，`!drone ...`，`!overlord ...`，`!status`。`!repair auto` 应该说“这个种族没有自动修理”。
7. **快捷键**：“下一步”说的键（B H、B E、B S、S Z、Q……）对不对，错了告诉我哪个。
8. **自动编队**：1 队里有没有女王、眼虫（`scenario zerg_group` 看到的是 F2 不选女王，见上面）。
9. **语音的叫法**：跳虫、毒爆、蟑螂、领主、女王、工蜂，听着自然吗。
10. **局后**：总结里 on_step p95 < 20 ms，账本 refused 0、never echoed 0。`runs/<时间>/events.jsonl` 里，你按 S Z 时要有 `human_command`，ability 1343（LARVATRAIN_ZERGLING）：这说明 Z4 看得到你用幼虫。
