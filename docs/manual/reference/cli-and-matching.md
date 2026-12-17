# CLI 协议、匹配与烧录规格

本页集中记录产物命名、逐轨导出、原文匹配与烧录的精确命令行规格。概念与选型见[输出格式与预设](../guide/outputs.md)、[原文匹配](../guide/matching.md)与[烧进视频](../guide/burn.md)。

---

## 产物文件清单与命名规则

### 全产物一览

以 `--tag v` 为例：

| 文件名 | 产出阶段 | 说明 |
| --- | --- | --- |
| `v.jsonl` | 第 1 步（`flowocr-ocr`） | 每帧文字框与回抠证据；第一行 `_meta` 记设备、后端与参数 |
| `v-tracks.json` | 第 2 步（`flowocr-tracks`） | 全部区域、各轨字幕、主轨判定与来源信息；后续产物均由它派生 |
| `v-ref.json` | 圈剧本（`flowocr-gamescript`） | 游戏文本包路线独有：从包里圈出的本段剧本对话 |
| `v-matched.json` | 原文匹配（`flowocr-match`） | 对上原文后的匹配产物（含原文、译文、名牌与显示组） |
| `v.script.ass` / `v-all.script.ass` | 第 3 步（`flowocr-render`） | 可在 Aegisub 或程序里编辑的字幕稿（主轨 / 全部轨；`dev` 预设是 `v-dev.script.ass`） |
| `v.ass` / `v-all.ass` | 第 4 步（`flowocr-typeset`，叠加预设连跑） | 含底板、打字机、竖排等特效的最终叠加 ASS |
| `v.srt` | 第 3 步（`flowocr-render` 默认预设或 `default_srt`） | 主轨 SRT（一句一条，交付用这份；全部轨是 `v-all.srt`） |
| `v.burn.mp4` / `v.inpaint.mp4` | 第 5 步（`flowocr-burn`） | 烧录成片（底板烧录为 `x.burn.mp4`，抹原文为 `x.inpaint.mp4`） |
| `v-main.srt` | `flowocr-export` | 主轨原始字幕（找到主轨时生成；按识别结果原样投影，是分析用的，不是交付物） |
| `v-nameplate.srt` | `flowocr-export` | 说话人名牌（识别出来时生成） |
| `v-offmain-<组>.srt` | `flowocr-export` | 主轨之外的分组：`near_main`（疑似主轨）、`speech`（主字幕带疑似台词，主轨漏句优先查它）、`scene`（画面字）、`ui`（疑似常驻 UI）、`noise`（多为图标/花纹误读） |
| `v-regions/v-regionNN-<标签>.srt` | `flowocr-export` | 逐区域 SRT；标签含 `subtitle`、`dialogue-or-caption`、`text-wall`、`misc`、`noise` 等 |

### 文件名规律

第 3、4、5 步不指定输出路径时，默认写在输入文件同目录（第 3 步用 `--outdir`，第 4、5 步用 `-o` 改位置）：

- **第 3 步的 stem**：`<tag>[-<语种>]`。输入 `v-tracks.json` 是 `v`；输入 `v-matched.json` 插入语种（`jp` / `cn` / `en`，省略默认 `jp`），如 `v-cn`（tag 取匹配产物对应的 `*-tracks.json` 里记的 `tag`，`--opt tracks=` 指了别的 tracks 就取那份的）。
- **后缀只看内容、不看预设名**：
  - 主轨（`keep=main`，匹配产物是默认显示组）：`<stem>.script.ass`、`<stem>.ass`、`<stem>.srt`。`default_main`、默认预设的主轨那份、`script` / `default_srt` 不给 `keep` 时都是它。
  - 全部轨（`keep=all`，匹配产物是 `show` 里有 `all`）：接 `-all`，如 `v-all.script.ass`、`v-cn-all.ass`、`v-all.srt`。`default_all`、默认预设的全部轨那份是它；`default_main --opt keep=all` 也写 `v-all.*`。
  - `dev` 预设：`<stem>-dev.script.ass`、`<stem>-dev.ass`。
  - 同名就是同一份东西：`script --opt keep=all` 和 `default_all` 写的 `v-all.script.ass` 逐字节相同。
- **`--opt name=`**：给的是 stem，带 `.script.ass` / `.ass` / `.srt` 扩展名的先剥掉（`x`、`x.ass`、`x.script.ass` 都是 `x`）。单个预设原样用、不接 `-all`；默认预设给全部轨那份接 `-all`（`x.*` 与 `x-all.*`），SRT 写 `x.srt`。
- **`matched_srt`**：写出 `<stem>-flat.srt`（如 `v-cn-flat.srt`），和默认预设 / `default_srt` 在同一份匹配产物上写的 `v-cn.srt`（叠加上可见的那批、一句一条）分开；`-flat` 是把匹配记录整份拍平的那份。
- **第 4 步**：去掉 `.script`，`v-cn.script.ass` → `v-cn.ass`。
- **第 5 步**：`x.ass` → `x.burn.mp4`，抹原文为 `x.inpaint.mp4`。
- **产物和视频放在一起时**：`--outdir` 指向视频所在目录、`--tag` 又和视频同名（`v.mp4` 旁写 `v.srt` / `v.ass`）时，播放器会把它们当外挂字幕自动加载，也会覆盖那里已有的同名字幕。

### 不给 `--preset` 时（默认预设 `default`）

`flowocr-render <产物>` 不给 `--preset`、匹配产物里也没有匹配器推荐时用 `default`，一次出齐三份：

| 份 | 等于 | 文件 |
| --- | --- | --- |
| 主轨的叠加 | `default_main` | `<stem>.ass`、`<stem>.script.ass` |
| 全部轨的叠加 | `default_all` | `<stem>-all.ass`、`<stem>-all.script.ass` |
| 主轨的 SRT | `default_srt` | `<stem>.srt` |

- **选项按各份认的分**：两份叠加拿第 3、4 步的选项（`show` / `hide` / `lang` / `tracks` / `style` / `ruby` / `why` / `typewriter` / `fade`、底板等阶段 4 选项、`name`），SRT 拿 `start` / `echo`（以及 `show` / `hide` / `lang` / `tracks` / `name`）。三份都不认的键在写任何文件之前报错；单个叠加预设、`script` 和 `matched_srt` 预设同样对不认识的键报错。
- **给了取哪些就只出一份**：输入 `*-tracks.json` 时给 `--opt keep=main|all` 等同于 `--preset default_main|default_all`，只出那一份叠加、不出 SRT（匹配产物上 `keep` 照旧报错）；匹配产物的 `show` 里有 `all` 时只出 `default_all` 那一份。只出一份叠加时，SRT 专属的 `start` / `echo` 剔掉并打印提示，不报错。
- **没有主轨**：`*-tracks.json` 的 `provenance.main_track` 为空时只出 `default_all` 那一份叠加（`<stem>-all.*`），没有主轨 SRT，打印一句说明。
- **写之前先核完**：选项、第 4 步的样子与取值、`start` / `echo`、对齐判定与语种都先核；不给 `--force` 时，两份字幕稿任一已在就整个拒绝、一个文件都不写，报错里列出每份已在的稿和出成品的命令（`flowocr-typeset <稿> [--opt …]` 与 `flowocr-burn <x.ass>`）。最终 ASS 和 SRT 不受这道保护，照常覆盖。
- **跑完的说明**：打印每个文件是什么、交付用哪份（同目录的 `<tag>-main.srt` 是 `flowocr-export` 的分析投影，不是交付物），以及改了哪份稿就对哪份跑的第 4、5 步命令。
- **`--burn`**：只烧主轨那份（`<stem>.burn.mp4` / `<stem>.inpaint.mp4`），另外两份照写；`inpaint` / `hq` 自动加的 `plate_src=erase` 只给主轨那份，全部轨那份照常带底板。

### 逐轨导出原始 SRT（`flowocr-export`）

第 2 步 `flowocr-tracks` 只写 `*-tracks.json`，不写 SRT。`flowocr-export` 按识别结果原样投影（不拼行、带名牌，适合分析或排查漏字）：

```powershell
flowocr-export out\v\v-tracks.json               # 导出主轨、名牌、非主轨分组与逐区域 SRT
flowocr-export out\v\v-tracks.json --main        # 仅主轨 v-main.srt（无主轨时报错）
flowocr-export out\v\v-tracks.json --track r03   # 仅指定轨（如 r03、np、g-speech）
flowocr-export out\v\v-tracks.json --start full  # 起点按整句显完算，另存为 *-full.srt，不覆盖默认份
```

---

## 原文匹配精确规格

### 参数分工、推断与优先级

- **三类 `键=值` 参数**：
  - `flowocr-tracks --matcher-ctx`：传给匹配器的 `cluster_patch`（如 `game=starrail` 启用星铁版式微调），并记入 `*-tracks.json`。后续 `flowocr-match` 只自动继承其中的 `game`，且要求 `--matcher` 的写法与建轨时完全相同（内置名换成模块全名、`.py` 换了相对路径的起点都不算相同）；其他键（如 `layout=`）不继承，匹配时要用 `--ctx` 重新给。
  - `flowocr-match --ctx` / `--opt`：交给匹配器；`--ctx` 显式给定 `game=` 或 `viewport=` 时覆盖建轨时记的值。未知键名会打 `⚠` 警告并列出合法键，仍继续跑完但该键无效。
  - `flowocr-render` / `flowocr-typeset --opt`：控制预设与排版特效。
- **游戏名自动推断**：观测文件名取到第一个 `-` 为止、去掉末尾数字后正好是 `gi` / `hsr` / `zzz` 时（如 `gi2-0101.jsonl`、`hsr.jsonl`），`flowocr-gamescript` 可省略 `--game`。
- **文本包位置与冲突**：默认放数据目录 `gametext/`（不用解压，解压目录也认）；命令行 `--gametext <文件或目录>` 或环境变量 `FLOWOCR_GAMETEXT` 可覆盖。同一款游戏不可同时放两个不同版本（zip 与其解压目录并存不算两份）。换新包只需重跑 `flowocr-gamescript` 与 `flowocr-match`，不必重跑 OCR 和建轨。
- **语种无文本**：渲染 `*-matched.json` 时，若所选 `--opt lang=` 一条文本都没有会直接报错。
- **阅读面板（`gametext`）**：需带 `readables` 表的包（原神 0.2.0+、星铁 0.2.1+，绝区零暂不支持；缺表直接报错）。匹配时显式开启且传入观测文件，渲染时再开 `panel` 组：
  ```powershell
  flowocr-match out\v\v-tracks.json --matcher gametext --ctx ref=out\v\v-ref.json --opt readables=1 --opt obs=out\v\v.jsonl --out out\v\v-matched.json
  flowocr-render out\v\v-matched.json --preset script --opt lang=cn --opt show=panel
  ```
- **Naninovel 专属参数**：
  - 认法：台词按主轨（字幕带）匹配，剧本按文件顺序走，跳着玩、回放、分支都能接上；选项、辩论屏发言、Toast 在画面其他位置的文字里找，只认这段录像播到了的剧本文件里的行，辩论屏发言按行拆开、读到大半就算；名牌按角色名表认，OCR 读错一个字也认，但名牌在屏时要有认上的、正是这个人说的台词，图鉴里的角色名不当名牌。
  - 建轨传 `--matcher naninovel --matcher-ctx game=mocai` 套用《魔裁》内置版式文件（其他 Naninovel 游戏不传 `game=mocai`）。
  - 说话人中文名默认读剧本目录上一级 `CharacterNames.bytes`，路径不同时传 `--ctx names=<文件>`。
  - 常用 `--opt`：`merge_gap=<秒>`（同句隔多久再显才拆两条，默认 `2`）、`start=<秒>`、`end=<秒>`（只匹配指定时段）。
  - `flowocr-render <matched.json>` 不给 `--preset` 时走匹配器推荐的 `default --opt lang=cn`（一次出齐主轨叠加、全部轨叠加和主轨中文 SRT）；要按匹配记录整份拍平的 SRT 用 `--preset matched_srt --opt lang=cn`（写 `<stem>-flat.srt`）。

### 完整显示组（`show` / `hide`）与填位（`fill`）

显示组分三档：`always`（必画，不可关）、`on`（默认画，用 `--opt hide=<组>` 关）、`off`（默认不画，用 `--opt show=<组>` 开）。

| 匹配器 | 默认画（`always` / `on`） | 默认不画（`off`） |
| --- | --- | --- |
| `gametext` | `dialogue`（`always`，台词）、`name`（名牌与称号）、`choice`（选项）、`offband`（带外台词/居中旁白）、`cutscene`（过场字幕）、`narration`（黑屏旁白）、`special`（横幅、战斗喊话与提示） | `ui`（界面文字）、`elsewhere`（别处重现台词如对话记录）、`stray_name`（未挂在台词上的名字）、`panel`（阅读面板）、`unmatched`（未译出原文）、`unfed`（未送匹配区域） |
| `naninovel` | `dialogue`（`always`，台词）、`name`（名牌）、`choice`（选项）、`debate`（法庭辩论屏发言）、`toast`（Toast 提示）、`unmatched` | `stray_name`、`unfed` |

规则与约束：
- 匹配产物**禁用 `keep=`**（传了报错），只认 `show=` / `hide=`；多个组用逗号分隔（如 `--opt show=ui,unmatched`）。
- 同一组不能既 `show` 又 `hide`；写错组名直接报错并列出该产物支持的全部组名。
- `--opt show=all` 打开全部组与填位（`default_all` / `dev` 预设即如此），可再配合 `hide=` 关掉指定组；不支持 `hide=all`。
- **填位（`fill`）**：匹配器推断应有但 OCR 未读到的认领（如漏读选项），默认开启。它不是独立组而是认领标记：填位选项仍属 `choice` 组，`hide=choice` 连它一起关，`--opt hide=fill` 只关填位。
- 开启 `panel`（阅读面板）时，被面板盖住时段内的 `unmatched` 与 `unfed` 不会重画。
- `special` 组在字幕稿里用独立 `Special` 样式，所有 SRT 预设（`default_srt`、`matched_srt`）一律不出这一组。

### 回显形态与 SRT 过滤

同一句在录像中出现多次时，最早一次一般标为「主」（游戏文本包匹配器能认出的对话记录面板不当「主」；认不出的对话记录面板比正文先出现时，「主」会落在对话记录那一次），其余标为回显：

| 回显标记 | 含义 | SRT 默认行为 | 叠加 ASS 默认行为 |
| --- | --- | --- | --- |
| `same_time` | 同一时刻别处的同一句 | 过滤 | 画出 |
| `log` | 对话记录面板里的旧台词 | 过滤 | 画出 |
| `replay` | 同一位置隔一阵再次出现（回放/重来） | 保留 | 画出 |
| `other` | 其余情形 | 保留 | 画出 |

要在 `default_srt` / `matched_srt` 中保留全部出现，加 `--opt echo=keep`。叠加 ASS 里同一句在画面上换位置时按位置分段画。

### 名牌判定门、版式文件与 `--viewport`

- **名牌识别门槛与色样**：同一名字须在片段内首末相隔 ≥ 30 秒且配过 ≥ 3 句不同台词才会认成名牌；台词未认上时其上方名牌也不画；短片段或仅说一两句的角色会落入未认上原文（Naninovel 默认在 `unmatched` 画出，样式 `StrayName`；`gametext` 默认不画，加 `--opt show=unmatched` 才画）。字色按种（同名字同位置）抽几帧量，偶尔量错会让该种名牌整批画成白字（`PlainName`），找不到源视频时也统一退回白字。匹配产物里名牌条目的 `name_src` 记录译名来源（剧本说话人 / 短名词表 / 容错推断）。
- **短片段版式文件**：片段太短量不出对话框宽度时自动套用随包版式（内置原神、星铁、绝区零、《魔裁》）。禁用加 `--ctx layout=none`，换自定义文件加 `--ctx layout=<文件>`（从整场匹配产物导出自己的版式文件需源码安装并运行 `dev_tools/layout_export.py`）。
- **`--viewport` 像素坐标**（`左上角x,左上角y,宽,高`，单位像素；勿与 `--regions` 的 0–100% 混淆）：匹配时会自动推算游戏画面在录像里的位置并打印在日志的「游戏画面」一行；当该行显示推算失败或坐标有误（主播布局 / 画中画 / 黑边）时手动传入。推荐建轨时写入，也可匹配时临时覆盖（两边都给以匹配时为准）：
  ```powershell
  flowocr-tracks out\v\v.jsonl --outdir out\v --tag v --matcher gametext --matcher-ctx game=starrail --viewport 240,0,1440,810
  flowocr-match out\v\v-tracks.json --matcher gametext --ctx ref=out\v\v-ref.json --ctx viewport=240,0,1440,810 --out out\v\v-matched.json
  ```

### 游戏文本包完整性与指纹核对（`flowocr-gtdbundle`）

- 读包时自动校验文件哈希及每张表的内容契约主版本；契约主版本不匹配会报错并指明表名（需同时更新 FlowOCR 与 game-text-data 并重新打包）。
- 核对正式发布指纹（对照 game-text-data 的 `releases/<游戏>/fingerprints.tsv`；`rev` 形如 `1+0a1b2c3d` 为本地打包，不在表中）：
  ```powershell
  flowocr-gtdbundle starrail              # 核验全部文件哈希并打印指纹
  flowocr-gtdbundle starrail --field json # 输出指纹、rev 与上游版本等完整来源 JSON
  ```

---

## 烧录精确规格（`flowocr-burn`）

- **输入与输出**：输入必须是第 4 步叠加 ASS（`*.ass`，不是 `*.script.ass`）。源视频路径已写在 ASS 头；源视频挪位置时补 `--video <路径>`。输出默认写在 ASS 同目录（`x.ass` → `x.burn.mp4`，抹原文为 `x.inpaint.mp4`），`-o` 覆盖；输出不会落在源视频或 ASS 上（`-o` 指过去直接报错）；原子写，失败或 Ctrl-C 不留半成品。
- **`--inpaint` 语法与前置**：
  - 必须写在 ASS 路径之后：`flowocr-burn x.ass --inpaint`（默认档）或 `flowocr-burn x.ass --inpaint hq`（更细，慢约七成）。
  - 第 4 步须加 `--opt plate_src=erase` 写入擦除范围（或第 3 步叠加预设直接 `--burn inpaint|hq`）；擦除范围只贴原文、不含译文伸出去的部分。另加 `--opt plate_tr=on` 给译文垫的薄底照常画、不会被抹。未加 `plate_src=erase` 的现行稿仍可烧（按底板范围抹且不画底板，底板超出原文时打印提示）；0.3.0 之前旧稿或开过底板取色的稿会直接报错。
  - 只抹第 4 步记下的范围，自定义 `--fx` 扩展画的图形框不会被抹。
- **一步连跑**：第 3 步默认预设或叠加预设（`default` / `default_main` / `default_all` / `dev`）加 `--burn plate|inpaint|hq` 连跑第 3、4、5 步（选 `inpaint` / `hq` 自动给要烧的那份加 `plate_src=erase`）；默认预设只烧主轨那份。
- **编码器（`--codec`）**：
  - 默认 `auto`：Windows / Linux 按 `hevc_nvenc` → H.264 硬件编码 → `libx264` 顺选；Apple silicon Mac 上 `auto` 直接选 `libx264`（`hevc_videotoolbox` / `h264_videotoolbox` 同画质体积明显偏大，不进自动选择，需显式 `--codec` 指定）。
  - `--device cpu` 让整步不碰显卡（inpainting 走 CPU，编码器仅从 `libx264` / `libx265` 挑）；只想编码走 CPU 而修补仍用 GPU 时，只传 `--codec libx264`。
- **画质与 VMAF 自动寻优（`--quality` / `--target`）**：
  - 方向差异：NVENC 与 `libx264` / `libx265` 的 CRF **越小画质越高**；Apple VideoToolbox 的 `-q:v`（1–100）**越大画质越高**。
  - 未显式传 `--quality` 时：短于 30 分钟用保守高画质默认（NVENC 等硬件 `26`、VideoToolbox `72`、`libx264` `14`）；30 分钟及以上自动抽样试压约 2 分钟寻找 VMAF 95 的参数。
  - 强制寻优加 `--quality auto`，改目标分加 `--target <分>`（需带 `libvmaf` 的完整 ffmpeg；缺 `libvmaf` 时自动寻优退回默认质量，显式 `--quality auto` 直接报错）。
- **其他规格**：分辨率、帧率与音轨默认沿用源视频（mp4 不兼容的音轨自动转 AAC），可用 `--size 宽x高`、`--fps <帧率>` 覆盖；截段试烧用 `--start <秒> --end <秒>`（时间按原片对齐）；输出色深固定 8-bit `yuv420p`（10-bit / HDR 源会降为 8-bit）。
