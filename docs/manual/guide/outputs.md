# 输出格式与预设

FlowOCR 的每个阶段都会产出独立文件，后续换预设、改样式不用重跑耗时的识别。这一页讲清楚每份产物是什么、文件名怎么起、6 个内置输出预设怎么选，以及如何按轨道导出 SRT。

## 输出预设总览

第 3 步 `flowocr-render <产物> --preset <预设名>` 的输入可以是第 2 步的轨道文件（`*-tracks.json`），也可以是匹配产物（`*-matched.json`）。

| 预设名 | 产出什么 | 适用场景 |
| --- | --- | --- |
| `default`（默认） | 字幕稿 + 叠加 ASS | 成品样式（近黑底板，不透明度 94%）。输入 `*-tracks.json` 时只画主轨和名牌；输入匹配产物时按匹配器默认显示组画（如果匹配器推荐了预设，不给 `--preset` 时会用推荐预设） |
| `default_all` | 字幕稿 + 叠加 ASS | 画面上全部文字都画出来。输入 `*-tracks.json` 时包含所有区域（常驻 UI 也在内，方便自己在 Aegisub 里挑留）；匹配产物等同 `--opt show=all` |
| `dev` | 字幕稿 + 叠加 ASS | 范围同 `default_all`，非主轨用浅蓝字、常驻 UI 用黄字、右上角红字标出区域号，专门用来看分轨和排查漏字 |
| `script` | 只写字幕稿（`*.script.ass`） | 打算先在 Aegisub 里校对或翻译、之后再跑 `flowocr-typeset` 出特效时推荐用它。`*-tracks.json` 用 `--opt keep=main`（默认）或 `keep=all`；匹配产物用 `show` / `hide` |
| `default_srt` | 只出一份 SRT | 与 `default` 同一批条目：一句一条、多行按 SRT 换行；不带名牌、常驻 UI、`special` 组，挂一整场的横幅/未认出名牌也不出。`*-tracks.json` 加 `--opt keep=all` 换全部区域；匹配产物用 `show` / `hide` |
| `matched_srt` | 只出一份 SRT（仅限匹配产物） | 按匹配记录一条一条拍平。认上的出剧本文本（`--opt lang=jp\|cn\|en`），没认上的只在打开 `unmatched` 组时出；`special` 组一律不出 |

### 常用渲染选项

- **防止覆盖改过的字幕稿**：第 3 步发现同名的 `*.script.ass` 已存在时会直接报错退出，防止不小心冲掉你在 Aegisub 里改好的译文。确认要覆盖请加 `--force`，或者用 `--outdir <目录>` 输出到别处。（SRT 预设照常覆盖。）
- **一步连跑到烧录**：使用叠加预设（`default`、`default_all`、`dev`）时，可以直接加 `--burn plate|inpaint|hq` 连续跑完第 3、4、5 步（选 `inpaint` 或 `hq` 会自动帮你加上 `plate_src=erase`）。
- **让 SRT 起点从「整句显示完」算**：给 `default_srt` 加 `--opt start=full`，适合贴合按稳定画面计时的传统字幕工具。
- **匹配产物上的两个细节**：
  - `default_srt` 和 `matched_srt` 默认都过滤掉同一句的回显（如对话记录面板），要保留每一次出现请加 `--opt echo=keep`（见[同一句出现在多处](matching.md#同一句出现在多处)）。
  - 匹配产物**没有** `keep` 选项（传了会报错），控制显示范围一律用 `show` / `hide`。

## 逐轨导出 SRT（`flowocr-export`）

第 2 步 `flowocr-tracks` 只写 `*-tracks.json`，不直接写 SRT。如果你想把每条区域轨各导出一份原始 SRT（按识别结果原样投影、不拼行、带名牌，适合分析或找漏字），用 `flowocr-export`：

```powershell
flowocr-export out\v\v-tracks.json               # 导出全部：主轨、名牌、非主轨分组、逐区域
flowocr-export out\v\v-tracks.json --main        # 只导出主轨 v-main.srt（没有主轨时报错）
flowocr-export out\v\v-tracks.json --track r03   # 只导出指定轨（如 r03、np、g-speech）
```

加上 `--start full` 会另存为 `*-full.srt`，不会覆盖默认那份。

## 产物文件一览与命名规则

先记住三个常用词：**区域**是画面上一块固定出现文字的地方（对话框、字幕带、UI 角落等），每个区域聚成一条轨；**主轨**是程序判断的主字幕那一条；每条带起止时间的文字称为一条字幕。

| 文件名 | 产出阶段 | 说明 |
| --- | --- | --- |
| `v.jsonl` | 第 1 步 | 每帧读到的文字框与回抠证据；第一行 `_meta` 记录了设备与参数 |
| `v-tracks.json` | 第 2 步 | 全部区域、各轨字幕、主轨判定和来源信息；后续产物都从它生成 |
| `v-ref.json` | 圈剧本 | 游戏文本包路线独有：从包里圈出这段视频涉及的剧本对话 |
| `v-matched.json` | 原文匹配 | 对上原文后的匹配产物（含原文、译文、名牌与显示组） |
| `v-<名>.script.ass` | 第 3 步 | 可在 Aegisub 里直接看、直接改的字幕稿 |
| `v-<名>.ass` | 第 4 步 | 加好底板、打字机、竖排等特效的最终叠加 ASS |
| `v-<名>.mp4` | 第 5 步 | 烧录成片（原样底板为 `x.mp4`，抹原文为 `x.inpaint.mp4`） |
| `v-main.srt` | `flowocr-export` | 主轨字幕（找到主轨时生成） |
| `v-nameplate.srt` | `flowocr-export` | 说话人名牌（识别出来时生成） |
| `v-offmain-<组>.srt` | `flowocr-export` | 主轨之外的字，按组拆成：`near_main`（疑似主轨）、`speech`（主字幕带上的疑似台词，主轨漏句先查这里）、`scene`（画面字）、`ui`（疑似常驻界面字）、`noise`（多半是图标或花纹误读） |
| `v-regions/v-regionNN-<标签>.srt` | `flowocr-export` | 每个区域单独一份 SRT；标签有 `subtitle`、`dialogue-or-caption`、`text-wall`、`misc`、`noise` 等 |

### 文件名规律

第 3、4、5 步不指定输出路径时，默认写在输入文件旁边（第 3 步可用 `--outdir`，第 4、5 步可用 `-o` 改位置）：

- **字幕稿与叠加 ASS**：格式为 `<tag>[-<语种>]-<预设或范围>`。
  - 从 `v-tracks.json` 出：`v-default`、`v-default_all`、`v-dev`；`script` 预设叫 `v-main`（主轨）或 `v-all`（`keep=all`）。
  - 从匹配产物出，中间多一段语种（`jp` / `cn` / `en`，不给默认 `jp`）：例如 `v-cn-default`、`v-cn-main`、`v-cn-all`。
  - 第 4 步产出的叠加 ASS 与字幕稿同名，只是去掉 `.script`（`v-cn-main.script.ass` → `v-cn-main.ass`）。
- **SRT 预设**：`default_srt` 写出 `v-default.srt`（`keep=all` / `show=all` 时为 `v-default_all.srt`，匹配产物带语种如 `v-cn-default.srt`）；`matched_srt` 写出 `v-<语种>.srt`（如 `v-cn.srt`）。

## 提示「没有主轨」怎么办？

如果第 2 步提示没有主轨、`flowocr-export --main` 报错，**这不代表没读到字**，只是画面里没有符合主字幕条件的区域。常见原因是字幕长在画面上半部分——为了不把顶部人名带误当主字幕，主轨默认只从画面中下部挑选。

遇到这种情况，可以：
- 用 `flowocr-render out\v\v-tracks.json --preset default_all` 导出全部区域；
- 或者用 `flowocr-export` 导出，直接查看 `v-offmain-speech.srt` 和 `v-regions/` 下对应的区域 SRT。

## 分享产物时的隐私提醒

各级中间产物（`.jsonl`、`*-tracks.json` 等）中，位于数据目录或用户主目录下的路径会自动写成相对路径或 `~/…`，不会暴露你的用户名。

> **注意**：如果源视频放在这两处之外（例如另一块硬盘的素材目录 `D:\clips\...`），产物里会照原样记录完整路径，对外分享文件前请留意。

需要写程序解析这些 JSON 产物时，请参考架构文档中的[产物格式说明](../../architecture/artifacts.md)。
