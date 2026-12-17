# FlowOCR 精确参考（Agent 操作入口）

本目录是 FlowOCR 用户操作的精确规格与边界真相源，供外部编码 Agent 替用户调用、改稿、写扩展与排错时按需查阅，也供进阶用户查表。常规概念、首次上手与视觉选型见[使用手册首页](../README.md)。

## 五阶段数据流与命令速查

```text
视频 -> [1 提取] v.jsonl -> [2 建轨] v-tracks.json (-> [可选匹配] v-matched.json) -> [3 导出] *.script.ass / *.srt -> [4 排版] *.ass -> [5 烧录] *.mp4
```

完整命令行参数运行 `<命令> --help` 查看，本参考只记契约、规则与易踩坑。

| 命令（`uv tool install`） | 源码模块入口（`python -m …`） | 作用 |
| --- | --- | --- |
| `flowocr-ocr` | `flowocr.extract.supervisor`（或 `flowocr.extract.run_ocr2`） | 第 1 步：视频 → 帧级观测 `*.jsonl` |
| `flowocr-tracks` | `flowocr.analyze.build_tracks` | 第 2 步：`*.jsonl` → 区域文字轨 `*-tracks.json` |
| `flowocr-gamescript` | `flowocr.analyze.gamescript` | 游戏文本包路线：从包里圈出视频涉及的剧本 `*-ref.json` |
| `flowocr-match` | `flowocr.analyze.match` | 原文匹配：`*-tracks.json` → `*-matched.json` |
| `flowocr-export` | `flowocr.output.export` | 按轨道导出原始 SRT（主轨 / 名牌 / 非主轨分组 / 逐区域） |
| `flowocr-render` | `flowocr.output.render` | 第 3 步：按预设输出 `*.script.ass` / 叠加 `*.ass` / `*.srt`（可 `--burn` 连跑 4、5） |
| `flowocr-timing-check` | `flowocr.output.timing_check` | 检查产物中起止时间疑点（只读，支持 `--json`） |
| `flowocr-typeset` | `flowocr.typeset` | 第 4 步：`*.script.ass` → 最终叠加 `*.ass`（`--restore` 反向还原） |
| `flowocr-burn` | `flowocr.burn` | 第 5 步：叠加 `*.ass` 烧进视频（默认底板；`--inpaint` 抹原文） |
| `flowocr-gtdbundle` | `flowocr.analyze.gtdbundle` | 核对游戏文本包完整性与指纹 |
| `flowocr-paths` | `flowocr.paths` | 查看当前生效的数据目录与路径解析结果 |
| `flowocr-models` | `flowocr.models` | 列出 / 下载 / 离线安装 ONNX 模型（含韩俄泰与 `lama`） |
| `flowocr-trt` | `flowocr.trt` | 安装 / 查看 / 卸载可选 TensorRT 后端库与引擎缓存 |

## 操作前必守的硬不变量

1. **安装版与源码版数据目录不同，不要混用**：
   - `uv tool install` 安装版：数据目录（放 `models/`、`gametext/`、`trt/`、`coreml/`）默认在 `%LOCALAPPDATA%\flowocr`（Windows）或 `~/.local/share/flowocr`（Linux / macOS，设了 `XDG_DATA_HOME` 在其下）。
   - 源码运行（`git clone`）：数据目录在仓库根目录（git worktree 解析回主 checkout），可用激活后的 `.venv` 或 `uv run --no-sync <命令>` 运行。
   - 不确定时先跑 `flowocr-paths`；环境变量 `FLOWOCR_DATA_ROOT` 可覆盖数据目录。命令行里指定的输出路径（如 `--out out\v\v.jsonl`）永远相对当前工作目录。
2. **第 1 步最耗时，长视频先试跑一小段，绝不随便删 `.jsonl`**：
   - 长视频先用 `--start 0 --end 60` 试跑提取，或用 `flowocr-burn <x.ass> --start 60 --end 90` 试烧确认效果后再跑整片。
   - 第 1 步的 `*.jsonl` 与第 2 步的 `*-tracks.json` 可反复复用：换预设、改样式重跑第 3 步秒级完成；改建轨或匹配参数无需重跑第 1 步。
   - 复用已有的 `*.jsonl` 前先确认它是跑完的：第一行 `_meta.complete` 为 `true`（中途断掉的为 `false`），否则重跑第 1 步。
3. **保护用户改过的字幕稿，不得盲目加 `--force`**：
   - `flowocr-render` 发现同名 `*.script.ass` 已存在时会直接报错退出、一个文件都不写（默认预设两份稿任一已在就整个拒绝），以防冲掉人工改过的译文（最终 ASS、SRT 照常覆盖）。改过的稿要出成品就照报错里列的命令直接跑第 4、5 步；要从产物重出先另存副本、换 `--outdir`，或明确征得用户确认再加 `--force`。
4. **`--inpaint` 位置与 `plate_src=erase` 前置**：
   - `--inpaint` 必须写在 ASS 文件路径**之后**（`flowocr-burn out\v\v.ass --inpaint`）；写在前面会被当成档位名报 `invalid choice`。
   - 用 `--inpaint` 抹原文烧录前，第 4 步须加 `--opt plate_src=erase` 记下原文范围（或第 3 步默认预设、叠加预设直接 `--burn inpaint` / `--burn hq` 自动给要烧的那份加上）。
5. **参数分工、`*-matched.json` 限制与日文界面前提**：
   - 建轨传 `--matcher-ctx`，匹配传 `--ctx` / `--opt`，渲染与排版传 `--opt`。
   - 输入 `*-matched.json` 时**没有 `keep=`**（传了直接报错），控制显示范围一律用 `--opt show=` / `--opt hide=`；输入 `*-tracks.json` 时才用 `keep=main|all`。
   - 游戏文本包匹配（`gametext`）要求录像为**日文界面**（中文界面对不上；中/英文是在对上日文后输出的译文）。
6. **平台与 ffmpeg 约束**：
   - 各平台均需 **ffmpeg 8.0+ 完整构建**（`ffmpeg` / `ffprobe` 在 `PATH` 上，含 `showinfo` 滤镜；6.1 会在部分素材上取帧出错）。
   - Apple silicon Mac 装 `flowocr[cpu]`（内置 CoreML，识别与抹原文默认走 GPU）和原生 arm64 `ffmpeg-full`（非精简版 `ffmpeg`）；传 NVIDIA 专用参数（`--backend trt|cuda`、`--hwaccel cuda`、`--det-precision fp16`、`--device gpu:1`）会直接报错；全走 CPU 用 `--device cpu --hwaccel=`。
7. **扩展安全与产物路径隐私**：
   - 自定义 `.py` 扩展以当前用户权限直接执行、无沙箱，绝不运行来路不明的脚本。
   - 源视频位于数据目录与用户主目录之外时，中间产物会原样记录绝对路径，对外分享前须提醒用户。

## 按任务找参考页

按用户诉求或场景命中第一列，只打开需要的页面：

| 场景 / 触发词 | 读取文档 | 涵盖内容 |
| --- | --- | --- |
| 选 7 个输出预设、`--burn`、`start=full`、底板选项（`plate_src` / `plate_tr` / `plate_shape` / `plate_fill` / `plate_opacity`） | [输出预设总览](../guide/outputs.md#输出预设总览) · [底板选项](../guide/editing.md#底板原文译文形状底色) | 7 个预设对照、常用渲染选项与 5 项底板默认值 |
| 原文匹配全流程（原神 / 星铁 / 绝区零文本包、Naninovel 剧本命令顺序与日文界面前提） | [原文匹配](../guide/matching.md) | 文本包准备、完整 5 步命令、Naninovel 基本流程与样式/Ruby 开关 |
| 首次安装、系统要求、ffmpeg 8.0+ 与 macOS `ffmpeg-full` 安装 | [安装与环境](../quickstart/install.md) | Windows / WSL2 / Apple silicon 安装步骤与依赖校验 |
| 产物命名规则、默认预设一次出齐的三份、`flowocr-export` 逐轨导出、匹配显示组（`show`/`hide`/`fill`）、回显、文本包指纹、`--viewport` / `layout`、烧录编码器 / `--quality` / VMAF | [CLI 协议、匹配与烧录规格](cli-and-matching.md) | 文件名公式、全产物清单、`gametext` 13 组与 `naninovel` 8 组、回显四形态、`flowocr-gtdbundle`、`flowocr-burn` 编码与画质规则 |
| 直接修改或批量翻译 `*.script.ass`、Effect 列 `fo:` 微语法、单行底板覆写、倾斜文字 `\org/\frz`、竖排 `;col` 与 `FLOWOCR_FONTS`、`flowocr-timing-check --json` | [字幕稿程序化编辑与排版契约](script-ass-editing.md) | Agent 改稿安全规则、`fo:` 字段语法、竖排横排与字体排查、`timing-check` JSON 巡检 |
| 局部识别 `--regions` JSON、多组 `run_groups`、GPU/CPU/CoreML/TensorRT 底层开关与缓存、阶段 2 进阶开关（`--main-band*` / 动字四开关）、环境变量、离线模型与源码安装 | [局部识别、加速与环境参考](tuning-and-env.md) | `--regions` JSON schema、CoreML/TRT 参数与缓存、阶段 2 开关、环境变量总表、离线与源码安装细节 |
| 编写自定义匹配器、输出预设或第 4 步排版特效（Python） | [自定义扩展开发契约](extensions.md) | 入口函数签名、4 个模板说明、`PRESET`/`ACCEPTS`/`CONTEXT_KEYS`/`OPTION_KEYS`、自定义显示组与兼容边界 |
| 按终端报错关键词定位原因与修复步骤 | [常见问题与排错](../guide/faq.md) | 全部常见报错与现象对照（唯一报错查表来源） |
| 用程序读取 `*-tracks.json` / `*-matched.json` 内部 JSON 结构 | [一级产物与导出契约](../../architecture/artifacts.md) | Schema 字段与四条产物契约（读写走 `flowocr.artifacts.tracksio`） |
| 常规概念、选型对比与图文示例 | [使用手册首页](../README.md) | 快速上手、完整指南与示例总索引 |
