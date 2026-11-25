# 测试审计（2026-11-25）

Steven："can we have a double review of our tests, do we need all of them, some of them can be combined, audit them"。

两个独立审计：一个看 `tests/`（单测），一个看游戏里的测试（`scenarios/`、`autotest`、`simtest`、spikes）。主会话又逐条核对了它们的主要说法（第二遍）。两边都只读，没改文件。审计时 try-all 是 `92ad3b9`。

## 结论

- **单测（79 个文件，1199 个测试，约 41 秒）大体是好的**：覆盖了 `copilot/` 里 93% 的语句，各行为的测试基本不重复。真正的问题是几处“一加新功能就坏”的写法、一个偶尔失败的测试，以及它背后的一个真 bug。
- **游戏测试的问题比单测大**：
  - 合并前跑的那套回归测试只覆盖了大约一半的行为；15 个场景从 11-22/23 起就没再跑过，期间 `copilot/` 有 33 次提交。
  - 好几个检查“什么都没测也能过”。
  - 游戏拒绝的命令完全没人数。
- **按新的精简回归套件跑了一遍**（27 项，约 10 分钟，每个行为至少覆盖一次）：25 项通过，2 项失败（`zerg_cocontrol`、`zerg_macro`），都是场景跟不上这周的代码，交给虫族会话。

## 核对过的问题（主会话逐条看过代码）

| # | 问题 | 位置 | 影响 |
| --- | --- | --- | --- |
| 1 | 锁的心跳线程读锁文件失败一次就永远停下 | `copilot/game_lock.py` `beat()`：`read_lock` 在 `OSError`/`ValueError` 时返回 `{}`，`{}.get("token")` 不等于自己的 token，线程 `return` | 超过 30 分钟的局，锁会被当成过期，另一个测试可能中途抢走游戏位。今天那次没查到名字的单测失败，最可能就是 `test_the_owner_keeps_it_fresh` |
| 2 | simtest 只在程序出错时失败，标记再多也算通过 | `scenarios/simtest.py` 结尾 `return 1 if outcome.error else 0` | 模拟测试只能人看，不能当闸门 |
| 3 | “拒绝”只数账本自己的拒绝，游戏拒绝的命令没人数 | simtest 的 `refused` 读 `stats["refused"]`（`ledger.py` 里没租约/被挡的那种）；各场景的 `ledger_refused_0` 也一样 | 299 局里账本拒绝 0 次，游戏拒绝 68 次（Cooldown 24、NotSupported 23、CantFindPlacementLocation 11……），一次都没报出来 |
| 4 | `kite --compare` 风筝一次都没动也能过 | `scenarios/kite.py` 的判定只比“开着别比关着差太多” | 风筝坏了也看不出 |
| 5 | `banelings` 不加 `--compare` 永远是“RAN”，退出码 0 | `scenarios/banelings.py` | 看着像通过 |
| 6 | `kite_amove` 找不到悬崖就悄悄跳过悬崖那几轮 | `scenarios/kite_amove.py` | 那是 `unseen_fire` 唯一的测试 |
| 7 | 全量单测的输出被 `grep`/`head` 过滤，失败的测试名被吞了 | 主会话自己的命令 | 下次失败要能自报姓名：保留 `-rfE` 或 junit 输出，失败后马上 `--lf` |

## 决定（主会话按 Steven“自己能定的就定”做的）

1. **回归套件进仓库**：精简套件（合并前跑，约 10 分钟，两路并行）、夜间套件（精简套件 + 其余场景 + 27 个 build 的 simtest 轮换，约 41 分钟）、调查组（只在需要时或 SC2 打补丁后跑）、实时组（每周或补丁后，单独跑）。用一条命令跑，不再靠 scratchpad 里的脚本。
2. **调查组**（留在仓库，不进任何回归）：`mineout`、`drone_count`、`zerg_morphs`、各个 `--compare` 变体、`sandbox`、`banelings --drill`。`baneling_morph` 已被 `zerg_morphs` 取代，删掉。
3. **simtest 加严格模式**：固定种子的那些局，有标记就算失败。
4. **游戏拒绝的命令要数**：按行为统计，配一个允许名单（比如闪烁冷却中被拒是正常的），名单外的拒绝算问题。打开后很可能先冒出一批真问题（女王 60 次、自动修理 37 次、自动参战 19 次……），逐个查。
5. **补上“空过”的检查**：风筝对比要求该放风筝的对局里确实放了；`banelings` 不加 `--compare` 不算通过；`kite_amove` 找不到悬崖算失败；`logcheck` 写判定。
6. **Spikes S1–S7 退出日常回归**：代码保留。SC2 打补丁或换机器后跑 S1、S7（单独跑，它们不拿游戏锁），S3 手动；S6 只在改语音或热键后跑。
7. **合并游戏**（每启动一次 SC2 约 20 秒）：人族微操几项合成一局、神族辅助几项合成一局，每次精简套件能省约 1 分钟。放在后面做。

## 单测要改的

- **修**：锁的心跳（见上），它的测试改成轮询而不是固定睡 0.3 秒；`< 1.0 秒`这类墙钟断言放宽或改成结构检查；`test_ids` 不直接读游戏正在改写的 `stableid.json`，先复制。
- **一加新东西就坏的写法改成规则**：列出全部行为和优先级的断言、整条状态行的比较、`own("terran") == ["auto_repair"]` 这类；改成“优先级各不相同且递减”“在里面”等。
- **和发布的文件脱钩**：七个 `test_coach` 测试用的是真的 `builds/terran/211.yaml`，改那个 build 就会坏；换成冻结的测试副本。去掉“虫族 build 必须先补领主”这条。
- **合并重复**：约 10 处各自钉住的默认值合成 `test_config` 里一张表；7 处“错的参数在启动 SC2 前就停”合成 `test_cli` 一张表；语音命令行、总开关、build 校验、spike 脚手架各合成一处；复制了 4–6 份的辅助函数搬进 `fakes.py`。约少 20 个测试，主要是好维护，不是省时间。
- **整句中文的断言**（89 处用 `==` 比整句）：用消息文件拼出期望的话，或者只比规则名和关键字；每个句式留一个整句测试。
- **提速**：`test_gui` 每个测试新建一个 Tk 窗口，改成一个模块共用一个，省 3–4 秒。
- **补缺口**：`BurnySink`（命令真正发出去的地方，规则 4）目前单测覆盖为 0；心跳读错一次还能继续；同一秒的运行目录加 `-2`；UTF-8 和规则 7 的静态检查；`preflight.py` 里一处没写编码的 `read_text`。

## 谁来做

| 谁 | 做什么 |
| --- | --- |
| Phase 1 会话 | 锁的心跳；套件命令和清单进仓库、调查组标记；simtest 严格模式；数游戏拒绝的命令并查出来的问题；补“空过”的检查 |
| 开局窗口会话 | 单测整理：默认值表、错参数表、合并重复、辅助函数进 `fakes.py`、Tk 共用、去掉“列全部”的写法、`test_coach` 脱钩、`BurnySink` 等缺口测试 |
| 虫族会话 | `zerg_cocontrol`（注卵租约在人动手前就结束了）和 `zerg_macro`（判定通过，但结束后又调了游戏）两项失败；删 `baneling_morph` |

## 留给 Steven

- `CLAUDE.md` 里 S6 那句已经过时：`docs/spike-results.md` 记着 S6 在 11-22 已经通过（只有 F13–F16 没测，MacBook 键盘没有）。要不要改 `CLAUDE.md`，等 Steven 定。
