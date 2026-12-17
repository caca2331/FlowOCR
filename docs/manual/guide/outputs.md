# 输出格式与预设

FlowOCR 的每个阶段都会产出独立文件，后续换预设、改样式不用重跑耗时的识别。这一页讲清楚每份产物是什么、文件名怎么起、7 个内置输出预设怎么选，以及如何按轨道导出 SRT。

## 输出预设总览

第 3 步 `flowocr-render <产物> --preset <预设名>` 的输入可以是第 2 步的轨道文件（`*-tracks.json`），也可以是匹配产物（`*-matched.json`）。
不给 `--preset` 时用 `default`，一次出齐下表里 `default_main`、`default_all`、`default_srt` 三份，不用先知道有哪些预设；只要其中一份就点名那一个（如果匹配器推荐了预设，不给 `--preset` 时用推荐的）。

| 预设名 | 产出什么 | 适用场景 |
| --- | --- | --- |
| `default`（默认） | 下面三份一次出齐：主轨叠加 `v.ass` + 字幕稿、全部轨叠加 `v-all.ass` + 字幕稿、主轨 SRT `v.srt` | 第一次跑、还不知道要哪份时。`--burn` 只烧主轨那份。给 `--opt keep=main\|all`（匹配产物是 `show` 里有 `all`）就只出那一份叠加；轨道文件没有主轨时只出 `v-all.*` |
| `default_main` | 字幕稿 + 叠加 ASS | 成品样式（近黑底板，不透明度 94%）。输入 `*-tracks.json` 时只画主轨和名牌；输入匹配产物时按匹配器默认显示组画 |
| `default_all` | 字幕稿 + 叠加 ASS | 画面上全部文字都画出来。输入 `*-tracks.json` 时包含所有区域（常驻 UI 也在内，方便自己在 Aegisub 里挑留）；匹配产物等同 `--opt show=all` |
| `dev` | 字幕稿 + 叠加 ASS | 范围同 `default_all`，非主轨用浅蓝字、常驻 UI 用黄字、右上角红字标出区域号，专门用来看分轨和排查漏字 |
| `script` | 只写字幕稿（`*.script.ass`） | 打算先在 Aegisub 里校对或翻译、之后再跑 `flowocr-typeset` 出特效时推荐用它。`*-tracks.json` 用 `--opt keep=main`（默认）或 `keep=all`；匹配产物用 `show` / `hide`。写出的稿和 `default_main` / `default_all` 的同名、内容相同 |
| `default_srt` | 只出一份 SRT | 与 `default_main` 同一批条目：一句一条、多行按 SRT 换行；不带名牌、常驻 UI、`special` 组，挂一整场的横幅/未认出名牌也不出。`*-tracks.json` 加 `--opt keep=all` 换全部区域；匹配产物用 `show` / `hide` |
| `matched_srt` | 只出一份 SRT（仅限匹配产物，`v-<语种>-flat.srt`） | 按匹配记录一条一条拍平。认上的出剧本文本（`--opt lang=jp\|cn\|en`），没认上的只在打开 `unmatched` 组时出；`special` 组一律不出 |

跑完 `default` 时终端会列出每个文件是什么、交付用哪份，以及改了哪份字幕稿就对哪份跑的第 4、5 步命令。**交付用 `v.srt`**：建轨目录里的 `v-main.srt` 是 `flowocr-export` 按识别结果原样投影的分析文件，不是交付物。三份怎么分选项、什么时候只出一份，见[精确参考·不给 --preset 时](../reference/cli-and-matching.md#不给---preset-时默认预设-default)。

### 常用渲染选项

- **防止覆盖改过的字幕稿**：第 3 步发现同名的 `*.script.ass` 已存在时会直接报错退出、一个文件都不写，防止不小心冲掉你在 Aegisub 里改好的译文；`default` 的两份稿任一已在就整个拒绝。改过的稿要出成品，照报错里列的命令对它直接跑第 4、5 步；确认要从产物重出请加 `--force`（会冲掉稿里的改动），或者用 `--outdir <目录>` 输出到别处。（最终 ASS、SRT 照常覆盖。）
- **一步连跑到烧录**：使用默认预设或叠加预设（`default`、`default_main`、`default_all`、`dev`）时，可以直接加 `--burn plate|inpaint|hq` 连续跑完第 3、4、5 步（选 `inpaint` 或 `hq` 会自动给要烧的那份加上 `plate_src=erase`）；`default` 只烧主轨那份。
- **写错选项会报错**：预设不认识的 `--opt` 键直接报错，不会悄悄忽略。
- **让 SRT 起点从「整句显示完」算**：给 `default_srt` 加 `--opt start=full`，适合贴合按稳定画面计时的传统字幕工具。
- **匹配产物上的两个细节**：
  - `default_srt` 和 `matched_srt` 默认都过滤掉同一句的回显（如对话记录面板），要保留每一次出现请加 `--opt echo=keep`（见[同一句出现在多处](matching.md#同一句出现在多处)）。
  - 匹配产物**没有** `keep` 选项（传了会报错），控制显示范围一律用 `show` / `hide`。

## 逐轨导出 SRT（`flowocr-export`）

第 2 步 `flowocr-tracks` 只写 `*-tracks.json`，不直接写 SRT。如果你想把每条区域轨各导出一份原始 SRT（按识别结果原样投影、不拼行、带名牌，适合分析或找漏字），运行 `flowocr-export out\v\v-tracks.json`（只导主轨加 `--main`）。按轨号导出与 `--start full` 等完整选项见[精确参考·逐轨导出原始 SRT](../reference/cli-and-matching.md#逐轨导出原始-srtflowocr-export)。

## 主要产物一览

先记住三个常用词：**区域**是画面上一块固定出现文字的地方（对话框、字幕带、UI 角落等），每个区域聚成一条轨；**主轨**是程序判断的主字幕那一条；每条带起止时间的文字称为一条字幕。

| 文件名 | 产出阶段 | 说明 |
| --- | --- | --- |
| `v.jsonl` | 第 1 步 | 每帧读到的文字框与回抠证据（最耗时，后续调参可反复复用） |
| `v-tracks.json` | 第 2 步 | 全部区域、各轨字幕与主轨判定；后续产物都从它生成 |
| `v-matched.json` | 原文匹配 | 对上原文后的匹配产物（含原文、译文、名牌与显示组） |
| `v.script.ass` / `v-all.script.ass` | 第 3 步 | 可在 Aegisub 里直接看、直接改的字幕稿（主轨 / 全部轨；匹配产物带语种，如 `v-cn.script.ass`） |
| `v.ass` / `v-all.ass` | 第 4 步 | 加好底板、打字机、竖排等特效的最终叠加 ASS |
| `v.srt` | 第 3 步 | 主轨 SRT，交付用这份 |
| `v.burn.mp4` | 第 5 步 | 烧录成片（底板烧录为 `x.burn.mp4`，抹原文为 `x.inpaint.mp4`） |

文件名只看内容：主轨是 `<tag>`，全部轨接 `-all`，`dev` 接 `-dev`，匹配产物在 tag 后插入语种。**产物放在视频旁边、`--tag` 又和视频同名时**（`v.mp4` 旁写 `v.srt`、`v.ass`），播放器会把它们当外挂字幕自动加载，也会覆盖那里已有的同名字幕——不想这样就换个 `--outdir` 或 `--tag`。

完整产物清单（含 `v-ref.json`、`v-offmain-<组>.srt`、`v-regions/`）及文件名拼接规律见[精确参考·产物文件清单与命名规则](../reference/cli-and-matching.md#产物文件清单与命名规则)。

## 提示「没有主轨」怎么办？

如果第 2 步提示没有主轨、`flowocr-export --main` 报错，**这不代表没读到字**，只是画面里没有符合主字幕条件的区域。常见原因是字幕长在画面上半部分——为了不把顶部人名带误当主字幕，主轨默认只从画面中下部挑选。

遇到这种情况，可以：
- 照常跑 `flowocr-render out\v\v-tracks.json`（不给 `--preset`）：没有主轨的产物只出全部区域的叠加 `v-all.ass` 和字幕稿 `v-all.script.ass`，不出主轨 SRT；
- 或者用 `flowocr-export` 导出，直接查看 `v-offmain-speech.srt` 和 `v-regions/` 下对应的区域 SRT。

## 分享产物时的隐私提醒

各级中间产物（`.jsonl`、`*-tracks.json` 等）中，位于数据目录或用户主目录下的路径会自动写成相对路径或 `~/…`，不会暴露你的用户名。

> **注意**：如果源视频放在这两处之外（例如另一块硬盘的素材目录 `D:\clips\...`），产物里会照原样记录完整路径，对外分享文件前请留意。

需要写程序解析这些 JSON 产物时，请参考架构文档中的[产物格式说明](../../architecture/artifacts.md)。
