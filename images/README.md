# 开局窗口用的图片

这个文件夹里的图片会显示在开局窗口（“SC2 Copilot”，`uv run copilot gui`）里，跟仓库一起提交（Steven，2026-11-25："why gitignore images, add them to git, we are not profit from it"；仓库在 GitHub 上是私有的）。

现在有的：`terran.png`、`protoss.png`、`zerg.png`，是暴雪《星际争霸 II》官网（starcraft2.blizzard.com 首页的 Races 一栏）上的三个种族徽章（`*_icon_active`），2026-11-25 下载。`random.png` 没有官方的，窗口照样画问号。

| 文件 | 显示在哪里 |
| --- | --- |
| `terran.png`、`protoss.png`、`zerg.png`、`random.png` | 种族卡片上，换掉画出来的图案 |
| `maps\<地图名>.png`，例如 `maps\Simple64.png` | 右边的地图预览，换掉地图自己的小地图 |

- 只认 PNG。网上下载的是 JPG 或 WebP 的话，用“画图”打开，另存为 PNG。
- 多大都行，窗口会按比例缩小；带透明背景的 PNG 会保留透明。
- 地图名就是 `--map` 用的名字（`.SC2Map` 文件名去掉扩展名），大小写要一样。
- 放好后重新打开窗口。读不了的文件会被跳过，照样显示原来的图案或小地图。
- 缩小后的图存在 `runs\image-cache\`，删掉也没关系，下次会重新生成。

窗口左上角和任务栏用的是星际争霸 II 自己的图标，是从你装的 `StarCraft II.exe` 里读出来的，不需要放在这里。
