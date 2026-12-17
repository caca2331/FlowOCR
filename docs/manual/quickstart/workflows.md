# 三种常见用法

跑通第一段视频之后，日常最常用的基本就是下面三条路。这里只给最短的命令，想调细节时点每节末尾的完整指南即可。

---

## 路线一：只要一份 SRT 字幕

如果你只需要纯文本字幕（用来做常规字幕，或者给语音识别去重），前两步不变，第 3 步换个预设就行：

```powershell
flowocr-ocr video.mp4 --out out\v\v.jsonl
flowocr-tracks out\v\v.jsonl --outdir out\v --tag v
flowocr-render out\v\v-tracks.json --preset default_srt
```

这样会在 `out\v\` 里只生成 `v.srt`（不给 `--preset` 时它也会和叠加字幕一起出）：只保留主字幕，一句一条，自动去掉了名牌和常驻 UI。

> 想导出全部区域的 SRT、逐条轨分别导出，或者把每条的开始时间改成「整句完全显示时」，请看[输出格式与预设](../guide/outputs.md)。

---

## 路线二：画面文字自己翻回原位

漫画式视频翻译、综艺花字、没有剧本的游戏实况都走这条路——把画面各处的文字全抓出来，自己在字幕稿里改成译文，再让 FlowOCR 自动重新排版贴回原位。

```powershell
# 1. 读字 & 建轨
flowocr-ocr video.mp4 --out out\v\v.jsonl
flowocr-tracks out\v\v.jsonl --outdir out\v --tag v

# 2. 用 default_all 导出画面全部区域的字幕稿
flowocr-render out\v\v-tracks.json --preset default_all
```

接下来进入人工改稿和成片：

1. 用 **Aegisub** 打开 `out\v\v-all.script.ass`（同时载入原视频对照）。
2. 把需要翻译的行直接改成译文；不想画的行（比如频道水印、常驻按键提示、日文汉字上方单独成行的[振り仮名](../guide/tuning.md#画面注音主轨范围与动态文字)）直接删掉或注释掉，保存。
3. 重新生成特效字幕并烧进视频：

```powershell
# 方案 A：默认压底板烧录（快，CPU 也能跑）
flowocr-typeset out\v\v-all.script.ass
flowocr-burn out\v\v-all.ass

# 方案 B：先抹掉原文，再叠上白字黑边译文（接近原生字幕）
flowocr-typeset out\v\v-all.script.ass --opt plate_src=erase
flowocr-burn out\v\v-all.ass --inpaint
```

![多位置画面文字翻译回填前后对比](../../assets/multi-region-overlay.png)

> 如果只翻主字幕、不翻界面其他位置，把上面 `flowocr-render` 里的 `--preset default_all` 换成 `--preset script`，改 `v.script.ass` 即可。
> 深入用法见[字幕稿编辑与特效排版](../guide/editing.md)、[烧进视频](../guide/burn.md)，也可以先看[全画面与竖排翻译示例](../examples/screen-translation.md)。

---

## 路线三：对上游戏原文与官方译文

如果你在做 **原神、崩坏：星穹铁道、绝区零** 的日文界面实况，或者 **Naninovel 引擎** 游戏（如《魔法少女ノ魔女裁判》），可以把 OCR 结果直接对上官方原文和译文，省去手敲原文和译文。

下面以**崩坏：星穹铁道**出中文译文为例（录像需为**日文界面**）：

1. 先按 [game-text-data](https://github.com/caca2331/game-text-data) 的说明自己打好游戏文本包（`.zip`），直接放进 FlowOCR 数据目录的 `gametext\` 文件夹里（直接安装版默认在 `%LOCALAPPDATA%\flowocr\gametext\`，找不到就跑 `flowocr-paths` 查看，不用解压）。
2. 按顺序跑完提取、圈剧本、建轨、匹配和出字幕稿：

```powershell
flowocr-ocr video.mp4 --out out\v\v.jsonl
flowocr-gamescript out\v\v.jsonl --out out\v\v-ref.json --game starrail
flowocr-tracks out\v\v.jsonl --outdir out\v --tag v --matcher gametext --matcher-ctx game=starrail
flowocr-match out\v\v-tracks.json --matcher gametext --ctx ref=out\v\v-ref.json --out out\v\v-matched.json
flowocr-render out\v\v-matched.json --preset script --opt lang=cn
```

3. 用 Aegisub 打开 `out\v\v-cn.script.ass` 抽查校对、保存，再出特效和烧录：

```powershell
# 抹掉原文烧录（若只压底板，去掉 --opt plate_src=erase 和 --inpaint）
flowocr-typeset out\v\v-cn.script.ass --opt plate_src=erase
flowocr-burn out\v\v-cn.ass --inpaint
```

原神和绝区零把上面命令里的 `starrail` 换成 `genshin` 或 `zzz` 即可；想要英文译文把 `lang=cn` 换成 `lang=en`。

> 想看完整的游戏文本包选项（阅读面板、过场字幕、占位符、显示组控制）、Naninovel 剧本用法，请看[原文匹配完整指南](../guide/matching.md)，或跟着[RPG 全流程手把手教程](../examples/rpg-walkthrough.md)实际跑一遍。

---

> **不想自己拼命令或逐行翻字幕稿？** 以上三条路线（含全画面 AI 批量翻译 `.script.ass`、自动生成 `--regions` 局部识别配置、批量处理与排错）都可以直接交给编码 Agent 代跑，见[让 AI Agent 替你调用 FlowOCR](../guide/use-with-agent.md)。
