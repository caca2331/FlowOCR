# 让 AI Agent 替你调用 FlowOCR

如果你手头有 **Claude Code**、**Codex**、**Antigravity**、**Cursor**、**OpenCode** 等能执行终端命令和读写本地文件的编码 Agent，完全不用自己记 13 条 `flowocr-*` 命令、手写 `--regions` JSON 或逐行翻译几百条字幕稿——直接用自然语言发 Prompt，让 Agent 替你调用和维护 FlowOCR。

> 纯网页聊天窗口（不能跑本机命令、不能读写本地文件）无法直接驱动 FlowOCR；需要具备终端执行与本地文件能力的编码 Agent。

## 哪些适合交给 Agent，哪些仍建议人把关

| 适合交给 Agent 做 | 仍建议人工把关 |
| --- | --- |
| 检查环境（系统、显卡、ffmpeg、数据目录）、安装与排错 | 用 mpv 挂载叠加 ASS 或试烧短片做视觉验收 |
| 拼接多阶段命令、控制预设与显示组、批量跑多段视频 | `flowocr-timing-check` 筛出的高风险时间疑点摆帧复核 |
| 按自然语言生成 `--regions` 局部识别 JSON 或量出 `--viewport` | 重要成片译文终审与润色 |
| 清理并批量翻译 `*.script.ass`（保留 `fo:` 元数据与竖排分列） | 决定哪些画面水印、常驻 UI 或路牌要留要删 |
| 对接自有 CSV / JSON 剧本写自定义匹配器、输出预设或特效 | 确认来路不明的第三方扩展脚本是否可信 |

## 安装版与源码版如何配合 Agent

- **安装版用户（`uv tool install`，本机没有源码仓库，推荐）**：
  在你的视频文件夹里打开编码 Agent 即可，它可以直接跑 `flowocr-ocr`、`flowocr-paths` 和 `<命令> --help`。涉及精确参数、显示组、改写 `*.script.ass`、写 `--regions` JSON 或自定义扩展时，把 FlowOCR 的**精确参考入口页**地址贴进 Prompt，让它先读再动手：
  - **GitHub Raw Markdown（省 token，推荐给能抓网页的 Agent）**：`https://raw.githubusercontent.com/caca2331/FlowOCR/main/docs/manual/reference/README.md`
  - **在线文档站**：`https://caca2331.github.io/FlowOCR/manual/reference/`
  - **GitHub 源码页**：`https://github.com/caca2331/FlowOCR/blob/main/docs/manual/reference/README.md`

  这三个地址都是最新版的文档；本机装的版本较旧时，参数以本机 `<命令> --help` 为准。
- **源码仓库用户（已 `git clone` 仓库）**：
  在仓库目录里打开 Agent，直接让它读取本地的[精确参考（Agent 操作入口）](../reference/README.md)。注意**不要在同一个任务上混用安装版命令与源码入口**（两者读写的数据目录不同，不确定就让 Agent 先跑 `flowocr-paths` 核实）。
- **离线环境**：
  提前把 `docs/manual/reference/` 下的几份 Markdown 存到本地目录，在 Prompt 里给出本地路径，再配合 `<命令> --help` 使用。

## 写好 Prompt 的四条要点与四条安全护栏

### 四条要点

1. **说清交付目标**：只要 SRT、只要外挂叠加 ASS、默认底板烧录，还是 `--inpaint` 抹原文烧录；视频是什么语言、需不需要对齐游戏文本包或 Naninovel 剧本。
2. **长视频先试跑一小段**：在 Prompt 里写明「先用 `--start 0 --end 60` 试跑提取，或用 `--start/--end` 试烧 30 秒，我确认效果后再跑整片」，免得空等几十分钟才发现参数或语种不对。
3. **复杂规则直接指给它读参考页**：不要让 Agent 凭记忆猜参数名、显示组或 `fo:` 写法，开头加一句「先读 FlowOCR 精确参考入口（贴链接或本地路径），按里面的路由表只读本次需要的参考页再动手」。
4. **写清确认节点**：涉及大批量翻译、覆盖文件或跑整片耗时任务前，让 Agent 先列计划或汇总清单等你点头。

### 四条安全护栏

- **保护改过的字幕稿**：在 Prompt 里叮嘱「不要擅自加 `--force` 覆盖已有的 `*.script.ass`；需要重出时另用 `--outdir` 或先备份」。
- **不要随便删耗时的 `.jsonl`**：第 1 步最花时间，后续换预设、调建轨或重匹配都直接复用 `.jsonl` 和 `*-tracks.json`。
- **不执行来路不明的扩展 `.py`**：自定义匹配器、预设与特效以你当前用户权限直接执行、无沙箱隔离。
- **对外分享中间产物前检查路径隐私**：源视频位于数据目录和用户主目录之外时，中间产物会记录完整本地路径。

---

## 可直接抄改的 Prompt 示例

> 安装版用户在没有本地仓库时，把下面示例里所有 `docs/manual/…` 路径换成对应的 GitHub Raw 链接（或在线文档站地址）即可。

### 1. 首次装环境 + 前 60 秒试跑出 SRT

适合刚接触 FlowOCR、想让 Agent 帮查显卡/ffmpeg 并跑通第一段视频的场景。

```text
请先读 FlowOCR 精确参考入口 `docs/manual/reference/README.md`，然后帮我完成首次试跑：
1. 检查当前系统（Windows / WSL2 / Apple silicon Mac）、是否有可用 GPU、是否已装 ffmpeg 8.0+ 和 flowocr；如果缺依赖或没装好，按对应平台给出安装命令或直接帮我装好，再跑 `flowocr-paths` 和 `flowocr-ocr --help` 验证。
2. 对 `D:\Videos\demo.mp4` 先只跑前 60 秒（`--start 0 --end 60`），建轨并用 `default_srt` 导出主字幕到 `out\demo\`。
3. 跑完把前 10 条 SRT 内容和实际用到的设备/后端（从 `.jsonl` 第一行 `_meta` 读）发给我看；我确认没问题后，再去掉 `--start`/`--end` 跑整部视频。
```

**你需要确认**：设备是否按预期用上 GPU（或确认走 CPU）、前 60 秒主轨字幕是否抓准，再放行整片。

### 2. 无剧本全画面 / 竖排文字：AI 批量翻译 `.script.ass` + 抹原文烧录

适合漫画式全画面翻译、日文综艺竖排说明字或没有剧本的游戏实况——最能发挥 FlowOCR + AI Agent 配合的场景。

```text
请先读 `docs/manual/reference/README.md`，再读里面的 `script-ass-editing.md` 和 `cli-and-matching.md`。
帮我把 `D:\Videos\variety.mp4`（日文界面，含底部字幕和右侧竖排说明字）翻译成简体中文并抹原文烧录：
1. 先提取、建轨，并用 `--preset default_all` 生成 `out\variety\variety-all.script.ass`。
2. 审视这份字幕稿的 Actor 和正文：把明显是频道水印、常驻按键提示的行改成 `Comment:`（列清单告诉我删了哪些），其余对白、路牌和竖排行严格按 `script-ass-editing.md` 的安全契约直接翻译成简体中文（绝不改 `Effect` 列的 `fo:`，不改 `\pos`/`\fs`，带 `;col` 的竖排行按原文列数保留 `\N` 分列）。
3. 用 `--opt plate_src=erase` 跑 `flowocr-typeset`，再先试烧第 0 到 30 秒（`flowocr-burn ... --inpaint --start 0 --end 30`）。
4. 试烧完停下来等我用 mpv 看效果，我确认后再烧整片；不要覆盖我手改过的副本。
```

**你需要确认**：Agent 注释掉的水印/UI 清单有没有误删、试烧 30 秒的译文与抹原文画面是否满意。

### 3. 游戏实况对齐官方文本包或 Naninovel 剧本 + 时间疑点筛查

适合原神 / 星穹铁道 / 绝区零日文录像，或 Naninovel 引擎游戏实况。

```text
请先读 `docs/manual/reference/README.md` 和 `cli-and-matching.md`、`script-ass-editing.md`。
我要给星穹铁道日文实况 `D:\Videos\hsr_ep05.mp4` 出简体中文字幕稿（先不出叠加、不烧录，我要先在 Aegisub 里抽查）：
1. 先跑 `flowocr-paths` 和 `flowocr-gtdbundle starrail` 确认文本包在位且校验通过。
2. 依次运行 `flowocr-ocr`、`flowocr-gamescript`、`flowocr-tracks`（带 `--matcher gametext --matcher-ctx game=starrail`）、`flowocr-match` 和 `flowocr-render --preset script --opt lang=cn`，产物放到 `out\hsr_ep05\`。
3. 如果渲染提示有运行时占位（`[`0:...]`），汇总所有占位和出现次数列给我，等我定名字后再替我统一替换。
4. 用渲染提示给出的完整 `--opt` 跑一次 `flowocr-timing-check out\hsr_ep05\hsr_ep05-matched.json --opt lang=cn --json out\hsr_ep05\timing.json`，跳过回显条目，把高真错率规则（B2 偏慢、A3 挂过起点未盖、A1 同位重叠）按时间戳列成核对表给我。
```

**你需要确认**：占位符（玩家名 / 宠物名）的最终译名，以及核对表里高概率时间疑点是否需要在 Aegisub 里微调。

### 4. 自然语言生成 `--regions` 局部识别配置或主播画中画 `--viewport`

适合有主播摄像头、聊天栏干扰，或游戏画面只占录像一部分（画中画 / 黑边）的场景。

```text
请先读 `docs/manual/reference/README.md` 和 `tuning-and-env.md`。
录像 `D:\Videos\stream.mp4` 是 1080p 主播直播，右下角（画面宽 78%–100%、高 70%–100%）有主播摄像头，右侧（宽 80%–100%）是弹幕栏，前 3 分钟是片头倒计时不需要识别。
1. 请按 `--regions` 的百分比 JSON 格式在 `out\stream\regions.json` 写一份配置：只识别底部 65%–100% 且左侧 0%–80% 的区域，挖掉右下角摄像头，且生效时段从第 180 秒到片尾（`"t": [180, null]`）。
2. 先用这份配置试跑第 180 到 240 秒，建轨并渲一份 `--preset dev` 叠加 ASS 给我检查范围对不对，确认后再跑整片。
```

> 如果是做游戏原文匹配时的画中画裁剪，直接告诉 Agent：「先用 `ffprobe` 和抽帧量出游戏画面在录像里的像素坐标 `x,y,w,h`，传给 `flowocr-tracks --viewport`」。

### 5. 让 Agent 写一个自定义匹配器或输出预设

适合手里有自己的 CSV / TXT / JSON 台词表，或需要定制 SRT 导出格式（如多行拼成一行、按自定义格式导出）的场景。

```text
请先读 `docs/manual/reference/README.md` 和 `extensions.md`。
我有一份自己的日文→中文台词对照表 `D:\Data\glossary.csv`（列为 `jp,cn`），以及已经建好的 `out\clip\clip-tracks.json`。
1. 请按 `extensions.md` 的扩展契约在 `out\clip\` 下写一个自定义匹配器 `csv_matcher.py`（支持 `--opt table=<csv>`、声明 `OPTION_KEYS` 和 `PRESET = "csv_srt.py"`，返回自定义 schema 的匹配产物，把主轨文本按对照表替换并保留未命中原文），再同目录写一个配套输出预设 `csv_srt.py`（声明对应 `ACCEPTS`，输出 SRT）。
2. 在 `out\clip\clip-tracks.json` 上跑通 `flowocr-match` 和 `flowocr-render`，把生成的前 15 条结果发给我验收。
```

**你需要确认**：脚本逻辑与前 15 条匹配/导出结果是否符合预期。

### 6. 批量处理多段视频，或把报错贴给 Agent 自动排错

**批量处理示例**：

```text
请先读 `docs/manual/reference/README.md`。
扫描 `D:\Videos\batch\` 下所有 `.mp4` 文件，依次执行提取、建轨和 `--preset default_srt` 导出到各自子目录 `out\<视频名>\`：
- 如果某段已有 `<视频名>.jsonl`，先确认上次第 1 步是正常跑完的再复用、跳过第 1 步；
- 遇到单个视频失败时记录报错并继续跑下一个，不要中断整批；
- 开始前先列出待处理文件清单和命令模板给我确认，全部跑完汇总每段状态与 SRT 条数。
```

**报错排错示例**：

```text
我运行下面这条 FlowOCR 命令报错了（命令与终端完整报错贴在下面）。
请先读 `docs/manual/reference/README.md` 和 `docs/manual/guide/faq.md`，检查我本机的 `flowocr-paths`、ffmpeg 版本与环境状态，告诉我根因和最小修复步骤；不要自动删我已有的 `.jsonl` 或覆盖改过的 `.script.ass`。

<在这里贴入命令与报错文本>
```
