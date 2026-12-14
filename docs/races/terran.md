# 人族（terran）

人族会话的记录：做了什么、和设计的偏差、测试结果、Steven 打人族时要看什么。人族会话 2026-11-26 开张（Steven："你可以再起一个人族的sub agent"）。以前人族由 Phase 1 和开局窗口会话顺手做，第一批自动技能（矿骡、扫描、兴奋剂、坦克）是开局窗口会话在 `claude/kind-davinci-36825a` 上做的（6dfb2e6、dbb578f），人族会话接过来了。偏差用 `docs/progress.md` 的统一编号，人族的是 180–185（开局窗口会话原来编的 178–182 和 try-all 的 178 作战计划、179 钱够了撞号，2026-11-26 合 try-all 时改成 180–184）。

## 人族会话的文件

- `copilot/races/terran.py`：人族的 `PROFILE`、`SETTINGS`（`TerranConfig`）、`macro`（人族的运营行为和技能）。
- `copilot/races/terran_mule.py`、`terran_scan.py`、`terran_stim.py`：矿骡、扫描、兴奋剂（偏差 182–182）。
- `copilot/races/terran_yamato.py`：大和炮（2026-12-10，偏差 245–248；2026-12-13 的门槛和打死算打中，偏差 253–254）。
- `config/races/terran.yaml`、`terran.zh.yaml`：可调的设置、语音用词。
- `builds/terran/`：人族的开局。
- 人族场景：`terran_mule.py`、`terran_scan.py`、`terran_stim.py`、`terran_yamato.py`、`terran_siege.py`、`terran_deploy.py`，都是 `scenarios/trials.py` 的 spec（开关交替的试验框架，2026-11-26 代码审查第一批）；`scenarios/terran_rig.py` 只剩人族自己的设置（`TerranSpec`）和 `natural()`，共用的小工具在 `scenarios/common.py`。
- 测试：`tests/test_race_terran.py`、`test_race_terran_skills.py`、`test_race_terran_yamato.py`、`test_auto_deploy.py`。
- 共用的 `copilot/micro/behaviors/auto_deploy.py`（三个种族都用）也是人族会话写的；它的单位表在 `config/default.yaml` 的 `macro.auto_deploy.units`，虫族、神族往里加自己的行。

## 作战计划（2026-11-26）

`builds/terran/` 的 10 个 build 都有 `plan:`：每一段说守、骚扰还是打，部队怎么分（几队、去哪）。表和出处在 `builds/terran/README.md`，经过见 `docs/progress.md` 的“人族 build 的作战计划”。计划的 `when` 里不数坦克、雷、解放者（架起、埋下以后是别的类型，数不到）。侦查步骤等共用的那部分进来再加。

## 自动技能（都是 off / remind / auto，默认 auto）

| 技能 | 文件 | 做什么 | 开关 | 标签、颜色 |
| --- | --- | --- | --- | --- |
| auto_mule | `terran_mule.py` | 轨道 50 能量扔矿骡，挑缺农民、剩矿多的基地的富矿；露过隐形或 5:30 以后留一次扫描（偏差 180） | `!mule` | `AI-mule`，[255, 190, 90] |
| auto_scan | `terran_scan.py` | 被看不见的隐形、钻地敌人打，或看得见的东西解释不了的伤害，就扫（偏差 181） | `!scan` | `AI-scan`，[120, 200, 255] |
| auto_stim | `terran_stim.py` | 3 个以上陆战队、掠夺者交战时同一步打针，打不过不打（偏差 182） | `!stim` | `AI-stim`，[255, 80, 80] |
| auto_yamato | `terran_yamato.py` | 升了武器改装（核聚变芯体）、游戏说大和炮好了的大和舰，对射程内值得打的敌人放大和炮：先打对面的大和、航母、风暴舰、母舰、雷神、雷兽、巢虫领主、架起的坦克、对地的解放者、行星要塞、施法单位（剩血至少 72），别的要值 250 以上、剩血至少 120（破坏者不打，腐化者打）；一个目标一艘，除非一炮打完还剩一整炮（240）的血（偏差 245–248、253，下一节） | `!yamato` | `AI-yamato`，[255, 60, 160] |
| auto_deploy（共用） | `copilot/micro/behaviors/auto_deploy.py` | 坦克、寡妇雷、解放者停下就架起、埋下、放圈；你 A 远了先收起再走，到了按兵种的位置再放；路上敌人进射程就地放（偏差 185，下一节） | `!deploy`（`!siege`、`!tank` 同） | `AI-deploy`，[200, 160, 255] |

第一批的 auto_siege（偏差 183）合进了 auto_deploy，不再有两份。

## 大和炮 auto_yamato（2026-12-10，偏差 245–248）

Steven 2026-12-10 要的（“三项都做”）。在这台 SC2（5.0.17）里量的（场景 `terran_yamato`）：要先在核聚变芯体升武器改装（BATTLECRUISERENABLESPECIALIZATIONS）；射程 10，边到边；240 伤害，护甲不减；下令后引导 2.3 秒（这期间游戏照样列出大和炮），然后发射，炮弹飞 0.4–0.5 秒，下令到打中约 2.7 秒；冷却 71.8 秒，从发射算。引导时你下的移动、停止都排在大和炮后面，炮照样打出去。发射以后游戏给这艘大和一个攻击目标的命令（ATTACK_BATTLECRUISER）。

规则、数字和证据在 `docs/progress.md` 的“大和炮自动放”一节（2026-12-13 的改动在“大和炮目标门槛、命中统计、赢后多停几秒”一节：便宜目标的门槛，打死的也算打中），配置在 `config/races/terran.yaml` 的 `auto_yamato:`。要人在键盘前看的在 `docs/manual-test.md` 的“大和炮”一节。

## 自动收放 auto_deploy（偏差 185）

Steven 2026-11-26 的原话：

- “关于技能自动释放，我在想，有些兵种（比如寡妇雷和坦克），默认都让它们埋地或者架起。但是如果我让它们往一个地方 A，系统能自动帮我把它们收起来、移动，然后再重新放下去吗？我不想每次都手动收放”
- “其他有些类似的兵种也都可以照做”
- “当然要根据兵种的不同情况，选择不同的埋设位置。比如说，寡妇雷稍微靠前埋一点，坦克可能往后架一点。”
- 解放者（主会话转来）：“人族好像也有一个飞机，也有类似的特性，我忘记它的名字了”

**单位表**（`config/default.yaml` 的 `macro.auto_deploy.units`；能力名在 burnysc2 7.3.0 和 `data/stableid-98745.json` 里查过，场景里又问了游戏）

| 移动形态 | 部署形态 | 部署 / 收起 | 位置规则 | offset | spacing | reach（部署后射程） | 路上部署 | too_close | 对空 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SIEGETANK | SIEGETANKSIEGED | SIEGEMODE_SIEGEMODE 388 / UNSIEGE_UNSIEGE 390 | `behind` | 3.5 | 2.5 | 13（游戏数据 13.0） | 13 + 2 | 4 | 否 |
| WIDOWMINE | WIDOWMINEBURROWED | BURROWDOWN_WIDOWMINE 2095 / BURROWUP_WIDOWMINE 2097 | `ahead` | 4.0 | 3.0 | 5（待核实：游戏数据里雷没有武器） | 5 + 3 | 0 | 是 |
| LIBERATOR | LIBERATORAG | MORPH_LIBERATORAGMODE 2558（带点）/ MORPH_LIBERATORAAMODE 2560（2554、2556 也算你的） | `ahead`（圈的中心） | 4.0 | 6.0 | 10（游戏数据 10.0） | 地面 10 + 2，圈放在最近的一个上 | 0 | 否；9 以内有敌方空军就不切对地 |

解放者的施放距离 `cast_range` 5（游戏数据 5.0），`at_spot`：部署命令带圈的中心点，自己飞过去，最多飞 `max_adjust`。没有给一群的命令时（停在集结点），圈朝 15 格内最近的敌人，没有就背向我们的主基地，放在它前面 offset。

位置规则：`ahead`（军队前沿再往前 offset）、`behind`（军队后沿再往后 offset）、`with_army`（沿行进方向不动，只横着拉开）、`here`（停在哪就在哪放）。“军队”是你那条命令里不在表里的地面单位（生化部队），方向朝 15 格内最近的敌人，没有就是你命令的方向。同一种单位横着拉开 spacing，按它们站的左右顺序排，最多调 `max_adjust`（6）格。

**其余默认值**：`settle_s` 2（停下没命令这么久就部署）、`arrive_s` 1（你给一群单位的命令带到的地方，军队也停了）、`far` 3（你的命令目标超过这么远才收起）、`order_wait_s` 6、`respect_s` 10（你自己收放的不改回去）、`resume_quiet_s` 5、`quiet_margin` 2、`spot_tolerance` 1、`enemy_radius` 15、`march_s` 60、`pending_s` 1；优先级 38（比所有微操低）。

**规则**（按顺序，详见文件头的说明）

1. **你的命令**：你给架着、埋着的单位下 A、移动、右键、巡逻，目标（点或单位）超过 `far`：先收起，收好以后把你的命令原样再发一次，目的地不变。点射射程内的敌人不算（不收）。游戏对架着的坦克的移动不回声，所以你下命令时选中着的部署单位也算你命令了（`is_selected`）。
2. **路上**：在 A（攻击）、停着或原地不动的单位，敌人进了 reach + engage_margin、又不在 too_close 以内：就地部署。你的命令刚让它出发、还没走出 `far` 时不部署（免得刚收起又架上）。它原来去的地方远，敌人离开 `resume_quiet_s` 后收起，接着去。普通移动（右键）不在路上部署（`on_move` 默认关）：你在摆位置。
3. **停下来**：没有命令（或 hold、stop）`settle_s`，或者你给一群单位的命令到了、军队也停了 `arrive_s`：部署。后一种先走到它的位置（上面的规则），再部署。你只命令它一个：你在摆它，停在哪放在哪。
4. **你自己收放**：你按了它的部署、收起（准确的和通用的能力编号都算）：`respect_s` 内不自动做什么，直到你给它下一个命令。
5. **敌方空军**（`keep_for_air`，解放者 9）：这么近有敌方空军，它不切对地（对地模式打不了空中）。
6. **寡妇雷**：没有自己的武器，游戏拒绝单独给它攻击命令（NotSupported）。你的 A 再发给它时改成移动到同一点，路上照样算攻击。
7. **关掉以后**：副驾或 auto_deploy 关掉一阵再开，以前记的都不算了。

**和平时的规矩相反的地方（守则 9）**：平时“你刚命令过的单位副驾不碰”（`min_human_quiet_ms`，组命令 `keep_through_group_order`）。这个行为正因为你刚下的命令才动手，所以守住一条：只部署、收起、走最后几格，从不换目的地。执行你的命令的那两步（收起、再发你的命令）不管静默期；平时的部署照常要 2 秒静默。

**接口：别的种族怎么加**

在 `config/default.yaml` 的 `macro.auto_deploy.units` 加一行（不用写代码）：

```yaml
      LURKERMP:                       # 虫族会话：潜伏者
        deployed: LURKERMPBURROWED
        deploy: BURROWDOWN_LURKER
        undeploy: BURROWUP_LURKER
        place: ahead                  # 或 with_army
        offset: 2.0
        spacing: 2.0
        reach: 8.0                    # 待核实；场景里读游戏数据
        engage_margin: 2.0
```

- 名字先在 burnysc2 和 `data/stableid-98745.json` 查（守则 3），加载时 `DeployUnitConfig` 会查一遍；场景里再问游戏单位能用哪些能力。
- 部署要指定一个点的（脊针爬虫、孢子爬虫扎根要点在菌毯上；解放者的圈）：`at_spot: true`，部署命令带上它的位置，不先走过去。脊针、孢子的“位置要在菌毯上”虫族会话加了（2026-11-26：表项 `on_creep`、`footprint`，路上不扎是 `engage: false`，见 `docs/races/zerg.md` Z42）。
- 观察者（`OBSERVER` → `OBSERVERSIEGEMODE`，`MORPH_SURVEILLANCEMODE` / `MORPH_OBSERVERMODE`）是飞的：不在“军队”里，自己可以 `with_army` 或 `here`；common logic 会话加。单测 `test_every_race_deploys_its_rows_in_a_game` 里潜伏者、观察者的行能用（只在单测里加了）。
- 有对空的形态要防空军的（像解放者）：`keep_for_air`；部署要指定点的：`at_spot` 加 `cast_range`；你按的别的变形能力也算你的：`also`。
- 对某个种族改默认值：`config/races/<race>.yaml` 的 `macro: { auto_deploy: { ... } }`。
- 加完在 `tests/test_auto_deploy.py` 里加一条，和一个场景（可以照 `scenarios/terran_deploy.py`）。

## 和其他行为的配合

- **march**（common logic 会话在做：一群混合部队去远处时快的不超前）：部署优先。
  - `AutoDeploy.holding(tag, loop)` 为真时 march 不碰（部署着、在变形、等着收起执行你的命令、走向位置、路上部署后准备接着走）；走你的命令那段为假，march 可以调节奏。
  - `AutoDeploy.deployed_types`：部署形态，不算进正在走的那群。
  - march 的优先级要低于 38，auto_deploy 的施法才能骑在它上面；还回去以后 march 看到 `holding()` 为真要放手。
- **support_safety**（同上：辅助单位挨打时退到后面）：优先于部署，优先级高于 38 就行。解放者算战斗单位。

## 测试结果

见 `docs/progress.md` 的“自动收放”一节：单测 28 个、场景 `terran_deploy` 的数字、lean 的结果。

## 没做的

- 高地：位置规则不看高低，不会专门把坦克放上高地。
- 维京落地（主会话说先不放）：那是换打地面目标的模式，不是守一块地方。
- 部署着的解放者碰到敌方空军不会自己切回对空（只是有空军时不切对地）。
- 同种单位拉开只管这一批；场上已经埋着的雷不算进间距。
- 雷的射程 5 没在游戏数据里找到（雷没有武器），待核实。
