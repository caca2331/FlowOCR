# 一级产物与导出契约

机器侧的一级产物只有一份 `<tag>-tracks.json`（匹配产物同理为 `*-matched.json`），读写只走 `flowocr.artifacts.tracksio` / `matchedio`，其他格式一律由阶段 3 从它投影（owner 2026-09-08/09）。
人工编辑层（字幕稿 `*.script.ass` 与阶段 4 排版/特效/竖排契约）已独立至 [字幕稿与阶段 4 排版契约](script-ass.md)。

---

## 1. 一级产物只有一份

### `*-tracks.json`（`flowocr-tracks/2`）

`build_tracks` 只写 `<tag>-tracks.json`（不写 SRT，owner 2026-12-04），它是机器侧唯一事实来源；旧格式 `flowocr-tracks/1` 由 `tracksio.load` 当场拒收（报错要求重跑阶段 2，不静默降级）。命令行取值走 `python -m flowocr.artifacts.tracksio <tracks.json> main_track`，不自己 `json.load`（那样校验就丢了）。

```text
schema / tag / meta / frame_us / size / window_sec / n_windows
provenance   : git_head, argv, args, main_track, main_cues（主轨导出成 SRT 时的条数）, main_candidates,
               matcher?（--matcher 时：spec, patch, overridden, ctx）,
               viewport?（--viewport 时：游戏画面在录像里的 [x, y, w, h] 像素，匹配未给 --ctx viewport= 时继承，不分匹配器）
regions[]    : index, label, lang, primary_score, n_windows_present, features,
               align?（left / center / right）, align_how?（{by: stats|vote|none, n, spread, votes}）, panel?
tracks[]     : id("r00" / "main" / "np" / "g-<组>"), kind, region|seed+band|group, label,
               srt（导出这条轨时的文件名，相对 tracks.json 所在目录）, ui_lines[], cues[]
               cues[] : id, t_start, t_end, events[]（顺序即导出行序：先分行，行从上往下、行内从左到右）,
                        hide[]?（同句合并留下的半截行和杂行）, partial[]?（hide 里的半截行，全量视图也不给）, panel_like?
events[]     : id, region, t_start, t_full, t_end, box, text, conf, n_obs, n_independent, flags[],
               boxes[]?（仅 moving：轨迹点 [t_us, box]；进出屏截断/横滚为伸出画面的虚框）, texts[]?,
               rbox?（转过的框 [cx, cy, w, h, deg]，见下）,
               junk?（0–1，"不是字"概率，textscore 小模型打分，只打分不删，用不用、门槛多少由消费方定；旧产物缺失时要它的下游当场报错提示重跑 build_tracks）,
               forks?（分叉，见下）, group? / group_why[]?, main_why?,
               t_full_sampled?, t_full_how?, t_full_end?, t_end_how?（取值见下）
text_effect? : 回抠整段效果统计（samples, verdict?（instant / typewriter / likely-typewriter）, ms_per_char_median?, iqr_over_median?, fade_out_*?；样本 < 8 不写 verdict）
```

**`regions[].align`**：`build_tracks` 落盘前由 `flowocr.analyze.align` 判——区域统计（左沿 / 中心 / 右沿哪个最稳，只用不动的事件）判不出时，由同屏上下相邻的两行成对投票。可选字段：不读对齐的下游照常能读；叠加预设读到缺失则报错要求重跑建轨（只重跑阶段 2）。

**四种 `tracks[].kind`**：

| `kind` | 含义与约束 |
| --- | --- |
| `region` | 一个区域一条。**下游遍历 `tracks` 只认这一种白名单**（见 [四条契约](#2-四条契约) 第 3 条） |
| `main` | 主轨（`id="main"`，有主轨时恰好一条）：逐 run 按主带挑出后重新切 cue，带 `seed`（种子区域号）和 `band`（字幕带比例几何） |
| `nameplate` | 名牌轨（`id="np"`，`uigate.pick_nameplates` 按时间分窗）：与区域轨有意重叠，仅用于导出与不经匹配器的叠加；内置匹配器均不读此轨（名牌作为 cue 里的开头行进来、匹配前剥掉，见[验证与报数](../dev-guide/verification.md#有原文剧本时三档命中集合重复认领)的名牌一条） |
| `group` | 非主轨分组（`id="g-<组>"`，`flowocr.analyze.offmain`，回抠后做）：主轨看不见的非名牌、非纯半截事件按事件（不按区域）分组，一组一条轨 |

**非主轨分组（`group` 轨）判定顺序**（第一条命中即定组，事件上记 `group` 与 `group_why`）：

| 组 | 判据 | `group_why` |
| --- | --- | --- |
| `near_main` | 最先判：在主带上、被"像台词"的门按弱信号挡出主轨的，和种子区域里几何出带、没有强信号的成员（`mainpick`）；带框位 UI / 注音标的不进 | 事件 `main_why` 的原因 |
| `ui` | 框位门、文本门（区域轨或主轨的 `ui_lines`）、注音 `ruby`、区域标签 `ui-static`/`static-overlay`/`clock`、纯数字（有数字、没有字母假名汉字）、门判成确信是 UI 的强信号 | `ui-footprint` / `ui-text` / `ruby` / `label:<标签>` / `numeric` / `gate:<信号名>` |
| `noise` | `junk ≥ 0.5`（`offmain.JUNK_T`，字幕带上亦同；纯标点、低置信度、区域标签 `noise` 只作为模型的特征） | `junk` |
| `speech` | 框中心落在主带范围（种子区域全部框的 5% / 95% 分位，`offmain.band_of_track`）且字高为主带 0.25–3.5×（`offmain.SPEECH_H`）；无主轨时看区域标签 `subtitle`/`dialogue-or-caption` | `band` / `label:<标签>`，另加 `main-hidden`（在主轨 cue 里被当杂行藏掉的） |
| `scene` | 其余画面字 | `label:<标签>` |

- **组 cue**：取自区域轨的 cue——一条区域 cue 里属于这一组的事件（行序不变、去掉半截行）成一条，起止是那条区域 cue 与这些事件一生的交集；同一条区域轨里前后相接、成员相同的几条合成一条；没有事件的组不出轨。组轨投影时全给（不剔 UI、不剔藏起来的杂行）。
- `flowocr-tracks/2` 另有 `main_doubt` 标与 `main_why`，约束见 `tracksio.validate_main`。

**关键 `events[].flags` 与时间边界语义**：
- **运动与截断**：`moving` / `scrolling` / `marquee`。`scrolling` 有两种来源：建轨的滑动判定（轨迹点是读数框），以及 `--link-marquee` 拼出的一次连续横滚（另带 `marquee`：`box` 是看得见部分的并集即条带，弹幕就是整个屏宽；轨迹点是整句虚框）；超过 60 s（`marquee.MARQUEE_SPAN_US`）切段，各段都带 `marquee`，后段的整句可能比条带窄。阶段 3 只按 `marquee` 认条带、按横滚画。`--link-edge` 把出入屏碎片换整句虚框；`--track-keyframes` 补进出屏首末点与起动/停下/拐弯点并填 `track`。横滚拼接与出入屏截断都不跨自选范围的时间切点。
- **停着一跳**：`split_hops` 拆出的静止段在段界填 `hop`（前后段按离开时刻衔接、不做淡出，[defaults-log.md 1.94](defaults-log.md#194-在动的字停着一跳拆成几段静止的叠加里跟着走的字在采样点之间也跟着轨迹2026-12-10暂按建议执行)）。
- **自选范围截断**：`clipped_start` / `clipped_end`（来自 obs `_meta.regions.boundaries`，回抠不找该端自然边界、不量到范围外的时段，UI 占比不补一格）。
- **打标不删**：`ui_filtered`、`ui_footprint`、`nameplate`、`ruby`、`main`、`main_doubt`。
- **`t_full_how`**（回抠填）：首字、全字各记 `agree`（两路同意）/ `single` / `none`；全字只防晚很多——没有两路同意且晚于最早候选超过 `typewriter_fuse.LATE_CAP_US`（166.7 ms）时夹回，记 `capped`；首字另可为 `track`（按轨迹外推的进屏）或 `hop`（停着一跳拆开的后一段，起点放到同一跳量到的离开时刻）。
- **`t_end_how`**（回抠填）：`curve`（字形对比度）/ `ncc`（整框相关系数）/ `open`（测量窗里一直没看到它消失，**`t_end` 只是下界**）/ `moving`（末段还在平移，终点留采样级）/ `track`（按轨迹外推的出屏）/ `hop`（停着一跳拆开的前一段）。后四种都不填 `t_full_end`，阶段 3 含它们的条目不做淡出；`moving` 认重读时终点多容 1 个采样间隔。`hop` 的终点取同一跳几行回抠量到的离开时刻中位（自己没量到的也放到那里）；离开没量到、而前一段只读到一票时取后一段到达的时刻；离开不早于到达时在两者中点切开。
- **`rbox`**（可选，2026-12；字段是加法，版本号保持 `flowocr-tracks/2`，owner 2026-12-13 定）：检测器给的转过的框——中心、摆正时的宽高（`w` 是上边长，竖排一列 `w < h`）、角度（上边相对水平，**逆时针为正**，同 ASS `\frz`；竖排也取上边，即整列的倾斜；归到 ±45° 里，超出的宽高对调、角度差 90°，同一个矩形——检测器给的四点框对斜过 atan(短边/长边) 的长竖条会把长边当上边）。像素、`[cx, cy, w, h]` 一位小数、`deg` 两位。取自 obs 的 `poly`：这个事件的每一票回到同一时刻、同字、框重叠最多的那次读数，只用长短边比 ≥ 2、有 ≥ 2 个非空白字的（`obsio.RBOX_RATIO`；方块框的角度差整 90° 或乱跳，一个字的长框可能是斜杠之类的笔画），文字等于定稿的票优先（打字机的半截读数框短），各分量取中位数。没有可信读数的、在动的（`moving` / `marquee` / `scrolling`）不写。单次读数的角度误差约 atan(6 px / 长边)（p99），用的地方自己按块定阈值。
- **`forks`**（µs、采样级）：并进这个事件、读数却和定下来的文字不同的几段 `[{text, t_start, t_end, n, edge?}]`。按去标点文本（`textfold.bare`）比，连着 ≥ 2 票（`FORK_MIN_OBS`）才记；`scrolling` 不记；没有分叉的事件不写这个键。`edge` 取 `head` / `tail`：这一段之前 / 之后既没有一票读成定下来的文字、也没有别的分叉，其余不写。建轨分不清"同一句读得不一样"还是"同一处换了一句"，切分照旧，采纳与否由匹配器定（只在头尾切）。
- **清理旧产物**：`build_tracks` 开头 `clear_stale_products()` 删除本 tag 旧 provenance、tracks.json 与导出的旧 SRT；`-provenance.json` 已并入 `tracks.json`。（维护者本地 `out/` 里 47 个历史 A/B 臂故意留在旧格式，文档读数出自它们。）

---

### `*-matched.json`（`flowocr-matched/8`）

读写只走 `flowocr.artifacts.matchedio`；阶段 2 判好各层覆盖块写入 `overlay.items`，阶段 3 预设只投影、不重新判断。
- 匹配器声明 `PRESET` / `PRESET_OPTS` 时，`flowocr.analyze.match` 写入 `provenance.recommend = {preset, opts, by}`，`render` 不给 `--preset` 时自动沿用（渲染时不必再加载匹配器）。
- `provenance.params.readables` 记阅读面板层开没开。

#### 认领方式与 `body` 时段
- **`cues[].how`**：`exact`（逐字相等）/ `fuzzy`（相似度过 `--fuzzy`，含打字机半截与读到一大段补漏）/ `contain`（`gametext`：整行落在 cue 里）/ `context`（`naninovel` 靠后文、`gametext` 第五遍夹缝认领）/ `none`（未认上，`ref` 为空）。`ref.score` 恒为诚实相似度，`gametext` 的 `stats.suspect` 不计 `contain` 与 `context`。
- **叠加条目时段**：`extra` 取自身事件时段；`body` 取记录起止（分段时取那一段 cue 的），但起点被同 cue 杂字拉早 > 1.5 采样间隔时挪到正文位置出现时刻（`body_start`），终点夹到这句字最晚消失（`body_end`）。
- **借来的读数**：定起点借来的变体/半截读数记进 `body.events`、排在正文事件之后（别的认领正文事件不借），定终点认的不记（[defaults-log.md 1.66](defaults-log.md#166-正文块定起点借来的读数记进它的事件2026-10-24-owner-定)）。块盖住了它们：选项层、`unmatched` 补画都不再用，名牌层也让出（被认成开头行的借来读数不另画名牌块），打字机也看得见这句字早已在屏。
- 记录本身（`cues[]`）的起止不动；`matched_srt` 出记录时起止取这条记录正文条目的（没有正文条目的照记录）。

#### 显示协议（`display`，`flowocr-matched/6` 起）
所有吃匹配产物的预设（三个叠加预设、`script`、`default_srt`、`matched_srt`、走 `script.build_items` 的用户预设）走同一条可见性规则（`matchedio.visible`，校验在 `matchedio._check_display`）（owner 2026-10-07）：
- **声明**：顶层 `display = {"groups": {组名: {"tier": "always"|"on"|"off", "label": ...}}, "fill": {"tier": "on"|"off"}}`。`always` 直接进默认、关不掉；`on` 默认进、`hide` 关得掉；`off` 默认不进、`show` 打得开。组名由匹配器起；`unmatched`、`unfed` 是每个匹配器必声明的保留组；`all`、`fill` 是选项关键字、不能当组名。
- **组挂在认领上**：每次认领（`cues[].ref`、`cues[].extra[]`）和每个叠加条目带 `group`（声明过、不是保留组）和 `fill`（布尔：认领了但 OCR 没读到这句，即填位）；`body` / `extra` 条目的这两个值和它 `claim` 指向的认领相同；`ref` 为空的记录不带，归 `unmatched`。组不挂在记录上（一条记录可同时装台词和选项按钮）；填位是认领标记、不是组（填位的选项仍在选项组）。
- **保留组的内容不写进产物**：`overlay.fed` 是喂给匹配器的 cue 用到的事件 id（升序）；渲染时按它推（`matchedio.fed_rest`）——`unmatched` = `fed` 里没被任何叠加条目引用的事件，`unfed` = tracks 里不在 `fed`、也没被引用的事件。
- **画不画**：组可见，且不是填位或填位可见。默认可见 = `always` + `on` 组，填位按 `display.fill`；`--opt show=a,b` / `hide=c` 增减，`show=all` 打开全部组加填位。点了没声明的名字、`hide` 一个 `always` 组、`hide=all`、同一名字既 show 又 hide 都报错。叠加条目另须有所选语种文本才画；`unmatched` 可见时，可见但没有所选语种文本的条目退回画它事件的 OCR 原文。阅读面板画出来时，两个保留组的事件扣掉被它盖住的那段时间。
- **`layer` 只定怎么画**（盖在正文行上、独立的块、名牌、称号、阅读面板），不定画不画。
- **`matched_srt`** 只出主认领：`ref` 可见才出，有所选语种文本出剧本文本；没有的、以及 `ref` 为空的记录只在 `unmatched` 可见时出 OCR 原文；`ref` 的组是 `special` 的一律不出。
- 匹配产物禁用 `keep` / `layers` 选项（传了报错，`keep` 只留给 tracks 产物）。回显去重（见下）是 SRT 拍平的规则、不是可见性，叠在可见性之后。
- **名牌两组**（`flowocr-matched/7`，owner 2026-11-05，`matchedio.NAME_GROUPS`）：名牌块逐块看，在屏时正下方挂着认上的 `dialogue`（不是对话记录面板里的旧行）的归 `name`（默认画），其余归 `stray_name`（默认不画：队伍栏、好友列表、头顶名字、对话记录面板里的字）。同一块名牌前后几次出现（同名、同一处、隔得不远，`tracksio.plate_runs`）连成一串，一次挂上整串都算。挂上的名牌里叠在另一块下面或上面、字小一号的为称号，层是 `title`。只改组和层、不改译文（[defaults-log.md 1.72](defaults-log.md#172-名牌逐块看挂没挂在认上的台词上称号单列2026-11-05-owner-定)）。
- **倾斜的块 `roll`**（可选，2026-12；改了带它的条目 `rows` 的含义，但字段是加法、读方都在本仓库，版本号保持 `flowocr-matched/8`，owner 2026-12-13 定）：整块转的度数（逆时针为正，同 ASS `\frz`）。带它的条目 `rows` 是**摆正时**的行框（`analyze.tilt.upright_groups`：成员事件带 `rbox` 的取它的宽高和中心，不带的由外接正框按角度反解；中心绕整块中心转回），整块中心取不动点，正好是摆正行框并集的中心；阶段 3 绕它写 `\org(中心)\frz<roll>`，转回去以后每个事件的中心落回检测到的位置。
  - 角度的来源：《魔裁》辩论屏的发言取剧本 `@printDebate` 的 `roll:`（剧本为准，owner 2026-12-13；检测角和它差 > 2° 的块匹配时数出来）；其余带外条目（选项、Toast）、名牌层、gametext 的选项 / 画面字（`choice_items`）按成员事件 `rbox` 的角度，长边平方加权平均，小于 atan(6 px / 块里最长那行的长边) 的当 0（不写 `roll`）。正文 / extra 条目还不转。
  - naninovel 的带外条目的行框另按剧本那一行补上 OCR 漏读的头尾（`widen_rows`），只补一边时行框并集的中心会偏开一点。
- **名牌译名来源 `name_src`**（两个内置匹配器的名牌条目都带），先查到的算：`speakers`（对上剧本说话人表）→ `terms`（按字形查短名词表；只在这块字挂台词比例达 `TERM_ON_DIALOGUE` 时用，挡掉的块数记 `overlay.stats.name_terms_off`）→ `voted`（逐字查不到时按名牌下那几句台词的说话人投票）→ `fuzzy`（借本片已译出、只差一个字的名牌）→ `null`（无译文）。naninovel 在主轨外认的名牌（`naninovel.plate_events`）只有两种：逐字对上名字表的记 `speakers`，只差一个字的记 `fuzzy`（这里的"差一个字"对的是名字表，不是本片的名牌）。`overlay.stats` 的 `name_from_terms` / `name_from_voted` / `name_from_fuzzy` 是各来源的名牌事件数。
- **名牌字色**：支持名牌字色的游戏，`name` 组里有译名的名牌条目带 `ink`（`true` 用游戏名牌色、`false` 用 `PlainName` 白字），`overlay.name_ink = {"name": "#rrggbb", "title": …}` 记各层名牌色、阶段 3 写进 `Name` / `Title` 样式；没判的（没有这款游戏的名牌色、找不到源视频、naninovel）两样都没有，读的一方当白字（[defaults-log.md 1.73](defaults-log.md#173-名牌照游戏的名牌色画特例不上色2026-11-05-owner-定)）。
- **特殊组 `special`**（owner 2026-11-07，`matchedio.SPECIAL`）：共享层识别的组名。字幕稿里这一组不论哪一层都用 `Special` 样式（按正文行排）；`default_srt`（按样式排除）、`matched_srt`（按 `ref` 的组排除）和走 `script.srt_blocks` 的用户预设一律不出，`show=special` / `show=all` 也不出，`matched_srt` 也不退回出 OCR 原文。游戏文本包匹配器把原神语音字幕里 style 不是 `Normal` 的行和绝区零散条目的 `Tips` / `MiddleTips` 归这一组（默认画）；自写匹配器只在要这套画法时才用这个组名（[defaults-log.md 1.74](defaults-log.md#174-特殊上屏形式的台词与提示单独一组默认画2026-11-07-owner-定)）。

#### 回显判定（`echo`）
`flowocr.analyze.echo` 在匹配后、导出前为同一句剧本行（变体组并到代表行）的重复认领定一次"主"，其余标出是什么；**不改认领本身**。
- **字段**：`cues[]` 每条记录（说的是它的 `ref`）和每条 `extra`（写在 `extra` 自己身上）各带 `echo`（`same_time` / `log` / `replay` / `other`；主和只认领一次的为 `null`）与 `echo_of = [记录下标, slot]`（主那次认领的位置：slot −1 是那条记录的 `ref`，≥ 0 是第几条 `extra`；主自己为 `null`）。`overlay.items` 的 `body` / `extra` 条目带 `claim = [记录下标, slot]`（它是哪次认领）及那次认领的 `echo` / `echo_of`。
- **出现与主**：时段重叠或间隔 ≤ 2 s 聚成同一次"出现"（不分区域）。主在离剧本锚点最近的那次出现里——锚点是 `gamescript.sequence` 的排序时刻（这一行在 obs 里首次被检索到的时刻），`naninovel` 没有锚点、取最早那次；那次出现里多处认领时优先主轨 > 非面板 > 高分 > 更早。
- **判定顺序**：主出现内另一区域 → `same_time`；他次出现中依次判：cue 面板样 → `log`；和主同一区域 → `replay`；另一区域且 ±1 s 内各区合计认领 ≥ 2 条旧行（比首次认领晚 > 10 s）→ `log`；其余（含同次出现里与主同区域、`merge_runs` 没并上的那一截）→ `other`（报警项）。`gametext` 认出的真记录面板（`log_panels`）只要该句存在非记录面板认领，就不参与聚成出现和定主，一律 `log`；一句的认领全是真记录面板时照上面的规则（[defaults-log.md 1.51](defaults-log.md#151-对话记录面板不并进台词框的记录记录里的同一句判-log2026-10-10-owner-定方向检测器三场修复计划)）。
- **SRT 去重**：SRT 预设（`matched_srt`、`default_srt`、走 `script.srt_blocks` 的用户预设）默认过滤 `same_time` / `log`（`--opt echo=keep` 保留），但只在主那次认领确实出进这份 SRT 时才去：`matched_srt` 在主是某条记录的 `ref` 时（`matchedio.record_kept`），`default_srt` 在主认领有叠加条目要出时；主落在 `extra` 上时 `matched_srt` 会照出这一句别处的 `same_time` / `log`。叠加与字幕稿照画。
- 分叉切段条目（naninovel 按分叉切开的 cue）带 `split: true`，阶段 3 不做打字机/淡入淡出。
- `stats.repeat_extra_band_echo`（`naninovel` 是 `repeat_extra_echo`）按四种拆开计数，之和等于 `repeat_extra_band`（`repeat_extra`）。

#### 原文整块、文本框画像与版式文件（`flowocr-matched/8`）
叠加的正文译文按它分行、摆行、定字号；这几样要剧本在手才判得出，所以由匹配器（`analyze.textbox`，两个内置匹配器都写）判、写进产物。阶段 3 出叠加时缺画像或正文条目缺 `block` 直接报错要求重跑匹配（SRT 照常出），`/7` 的产物整个拒收。

**`overlay.textbox[<区域号>]`**（按这一份产物、按区域估；画像只从正文行量，同一区域的选项、offmain、名牌照旧按 `regions[].align`）：

| 字段 | 含义 | 量不出 / 回退 |
| --- | --- | --- |
| `valign` | 文本框竖直对齐 `top` / `bottom` / `center`：按原文整块的行数分组，看首行下沿、末行下沿、首末两行下沿中点哪个不随行数变（按下沿量，Ruby 会撑高上沿） | 不到两种行数或三种都不稳：`top` |
| `pitch` | 行距：相邻两行下沿之差的中位（px） | `null` |
| `em` | 原文一个全角字宽：行宽对行字宽之和的回归斜率（检测框外扩的常数项不算，px） | `null` |
| `chars` | 一行能放几个全角字：只拿被宽度逼出的自动折行当证据（剧本同一行落在两个 OCR 行、断点前后是两个能断开的全角字、不是空格和标点；剧本这一行首屏缺了一整行——第一个 OCR 行前没着落的字到它那截的一半——那处不算，行首只漏读几个字的照从行首算），每条证据给区间 [lo, hi]，取让最多条成立的 lo（并列取大） | 证据不到 2 条、或成立不到一半：`null`（不折） |
| `box_w` | 文本框宽：有 `chars` 时为 `chars × em` | 无 `chars` 且折行证据不到 2 条（游戏超框缩字号、不折）时，整行读全的不同剧本行达 2000 句取最宽那行字格宽 + 0.5 `em`；仍不够为 `null` |
| `align` / `h_inertia` | 横向对齐：只用整行读全的 OCR 行（行首全角左括号、行尾句读点/右括号往外补半个 `em` 换成字格边），左/右/中离散（MAD，以 `em` 计）最小 ≤ 0.25 且小于次好一半时定下，`h_inertia` 为真 | 整行读全不到 5 行、分不开，或判出居中但多行块各行左沿齐、中心不齐时：取 `regions[].align`、不吸 |
| `evidence` | 折行证据条数 | — |
| `latin_em?` | 英文一个拉丁字平均占几个 `em`（日文录像量不出） | 只从版式文件来 |

- **版式文件兜底**（短片段样本不够）：区域中心换到视口里离文件某一条纵/横差 ≤ 0.08 视口高/宽，量出了 `em` 的再要 `em / 视口高` 差 ≤ 10%，区域自己整行读全的行宽过那条框宽 + 0.5 `em` 的不超 5%（至少 2 行才算超），折行证据在那条 `chars` 下成立不少于一半，就用那一条**补量不出的**字段（`em`、`pitch`、判不出的 `valign`、`chars`、`box_w`；对齐只在整行读全的行不到 5 个时补，补了就横向吸附），量得出的照旧用现量。
- **原文整块 `block`**：`body` / `extra` 条目按剧本行号从上到下排的每行框 `[x0, y0, x1, y1]`（剧本一行被折成几行时占几个框；剧本只有一行的条目整块就是 OCR 行）。收进条目的 OCR 行按文字对剧本行、再按位置核（和其余行推出的首行下沿差半个行距以上的不收，同一句读两遍的留位置对得上的）；缺的行先在同一 cue 里找真实事件（缺的首行常被认成名牌），找不到按行距合成。配等长的 `block_src`（`ocr` / `event:<id>` / `synth`）与 `block_drawn_by`（来源事件被别的叠加条目画着时记那个条目在 `overlay.items` 里的下标，否则 `null`）。被借的事件是名牌层的块、下沿又离同区前后各 10 块名牌的下沿中位差半个正文行距以上的，是台词首行被认成名牌：去掉那块名牌、这一行记 `null`（`scriptmatch.yield_to_block`）。**条目的 `rows` 不动**（名牌分组拿正文 `rows` 首行判挂接，补出的首行常正是该名牌事件）。
- **位置惯性**：参照同一区域、时间上前后各 10 条正文/extra 条目的真实行（合成的不算）；每个真实行下沿按 `valign` 换成整块的锚取中位，条目自己的锚差不到半个行高为同一版式、整块各行下沿放到参照位置（行距取参照中位），差得多、吸过去会把某个真实行挪半个行高以上、或参照不到 3 条时用自己的框。同一版式且 `h_inertia` 的区域按参照真实行的对齐边横向吸附（左对齐取左沿 p20、右对齐取右沿 p80、居中取中心中位）；吸附只放宽不收窄，吸附后的框总盖住原框。
- **按字数放宽**：量出了 `em` 的区域，每行期望宽 = 这一屏行该显示的日文墨迹宽 × `em`（行首左括号、行尾句读点/右括号的半格不算），从对齐边往外放到不小于它，只放宽不收窄；窄不到半个 `em`、日文宽过 `chars`、或区域有折行证据而 `chars` 为 `null` 时期望宽超过区域 OCR 行宽 p99 半个 `em` 以上的不放。`block` 是吸附、放宽之后的框。
- **条目级覆盖 `textbox_own`**（没有开关，[defaults-log.md 1.91](defaults-log.md#191-叠加排版条目自己的证据和区域画像矛盾时按条目算2026-12-07owner-定)）：条目自身 OCR 证据与区域画像矛盾时，在条目上写 `textbox_own`（只有改了的字段，加 `by` 记成立的判据：`em`（自己量的字宽与区域差 > 7%）/ `wrap` / `full`（自己的折行证据、整行没折的行与区域 `chars` 冲突）/ `left` / `center`（多行块自身对齐与区域不同）/ `snap`（横向吸附要放宽超 6 个 `em`，整条不吸；自己判出了对齐的条目本来就不横向吸）），阶段 3 拿它盖过区域同名字段。改了 `em` 或 `chars` 时 `box_w` 换成 `chars × em`（只改了字号又没有 `chars` 的去掉）；只有 `snap` 的条目没有画像字段；条目自己的 `em` / `chars` / 对齐也用于按字数放宽（改了 `chars` 的不再卡 p99 上限）。计数在 `overlay.stats.textbox.own`，惯性统计带 `snap_far` / `snap_own_align`。
- **`overlay.stats.textbox` 不只是诊断**：`dev_tools/layout_export.py` 读其中的 `regions[<区域号>].{items, valign.by, box_w.by, align.by, layout.fields}` 和 `viewport.box` 导出版式文件，改这些字段的形状要同步改导出。
  - 暂定的门（依据写在 `src/flowocr/analyze/textbox.py` 各常量的说明里）：自己量 `em` 只用剧本那截 ≥ 10 字、读全（字宽和差 ≤ 半格）、那截前没着落的字 ≤ 1 个、量出的一字宽在本行框高 0.55–1.4 倍内的行，按行宽和 / 墨迹宽和算；`wrap` 在只有一条证据时，区域 `chars` 要宽过它的上界一个字以上才收窄；`full` 要整行读全、没折开的行宽过区域 `chars` 一个字以上；`left` 要多行块各行左沿极差 ≤ 0.25 `em` 且中心差 > 1 `em`，`center` 要中心极差 ≤ 0.5 `em` 且左右沿都差 > 1 `em`（字格按定下的 `em` 量，都量不出时按 OCR 行框高中位 × 0.8 估）。
- **版式文件（`flowocr-layout/2`）**：每游戏一份（`src/flowocr/analyze/layouts/<游戏>.json`，文件名是匹配器认的游戏名；`--ctx layout=<文件>` 换一份、`none` 不用），由 `dev_tools/layout_export.py` 从整场匹配产物导出：只取条目多、量出了一字宽的区域，几份产物里位置和字号相近的并成一条，每个字段只取那份产物自己量出的。位置与长度按游戏画面（视口）量，和录像怎么摆游戏画面无关。
  - 字段：顶层 `schema`（必填）、`game`、`aspect`（导出时游戏画面宽 / 高，必填）、`boxes`；每条 `id`、`dx`（区域中心离视口中心的横向距离 / 视口高，左负右正，必填）、`cy`（离视口顶 / 视口高，必填）、`em_h`（一字宽 / 视口高，必填）、`pitch_em`、`box_em`、`chars`（整数）、`valign`、`align`（这两个只在源产物判得出时有）、`latin_em`（按这款游戏英文版录像手填）、`sources`（诊断）。
  - 读文件时校验（`schema == "flowocr-layout/2"`、`cy` 在 0–1、`dx` 有限、长度与 `aspect` 为正、`valign` / `align` 取画像的取值），不合规报错、点出条目和字段，不写出匹配产物。
  - **视口定位**（`textbox.locate`）：给了就用它（匹配 `--ctx viewport=` → 建轨记下的 `provenance.viewport`；出了录像画面报错）→ 按 `aspect` 居中放进录像（16:9 录像即整个画面），有区域对得上条目就用 → 都对不上时拿每个量出 `em` 的区域配每一条反推（高 = `em / em_h`），要求纵向落在录像里（上下各容 0.08 视口高）、中心横向在录像里、高 ≥ 录像高 1/4、区域与条目的行对得上，几个都行取对上台词最多的 → 仍不行按整个画面、不补，记 `fallback`。诊断 `overlay.stats.textbox.viewport.by` 取 `ctx` / `frame` / `inferred` / `fallback`。
  - **导出不收 `inferred`（反推）和 `fallback` 视口的匹配产物**（主播布局等非满屏录像须给 `--viewport` 或 `--ctx viewport=` 重跑匹配再导出）；改了画像量法（`fit_em`、`fit_chars`、`box_width` 这类）须重导版式文件，没有东西会检查文件过时。

#### 占位、英文译文、样式与 Ruby
- **占位**（`{NICKNAME}`、`{TEXTJOIN#n}` 等运行时才定的值，2026-10-05）：阶段 2 不删——剧本行的 `cn` 与 `jp_tpl`（日文原文模板，有占位时才有；`jp` 照旧是删了占位、匹配用的原文）原样留着。匹配器把猜出的值写入顶层可选的 `fills = {占位: {"value": 值或 null, "by_lang": {"jp", "cn", "en"?}, "how": 来源, …}}`（各语种相同记 `value`，不同记 `by_lang`）。共享层只认花括号，猜值是匹配器特化的，游戏文本包匹配器猜两种：
  - 星铁 `{TEXTJOIN#n}`：按模板锚点从 OCR 原文截出名字、和候选比，相似度 ≥ 0.75 且明显胜过第二名才投；像某个候选又不够像的不投，离所有候选都远才算玩家自定义；截不出就在整句里逐字找候选（剧本固定文字里本就有的不算）。整片投票严格过半（候选按 cue 1 票、自定义按剧本行 ≥ 2 票），认不出用默认项。
  - `{NICKNAME}`：认上的剧本行模板有这个占位的，拿占位前后的字去 OCR 原文里找名字（所有游戏）；认上主角台词时那条 cue 里 `nameplate` 事件的文字（仅原神，owner 2026-10-05）。两个来源一起投票，得票 ≥ 2 且过半才采用。
  - 原神按性别称谓 `{PLAYERAVATAR#SEXPRO[...]}` 与 `{M#...}{F#...}` 不算占位，在阶段 2 按投出的主角性别直接替换。
  - 阶段 3/4 渲染协议见 [script-ass.md](script-ass.md#正文标记占位与-ruby)；SRT 没有阶段 4，标记留在正文里由人改。自读 `cn` / `jp_tpl` 的下游须用 `flowocr.placeholders` 处理花括号。
- **英文译文**（可选载荷，剧本 `flowocr-gameref/7`，匹配产物没升版本）：剧本行另带 `en` / `en_rich` / `speaker_en`，顶层带 `speakers_en`，`terms` 条目与 `textjoins` 候选另带 `en`；认领、叠加条目、选项、阅读面板（`paras.en`）、名牌和 `fills.by_lang` 跟着带 `en`。英文只是载荷：圈单元、认领、名牌投票只看日/中文，名牌认出是谁后按日文名查英文名；`en_rich` 不带注音；阅读面板有一段没对上英文（段数和日文不同）的整块不带 `paras.en`；Naninovel 剧本没有英文。`--opt lang=jp|cn|en` 在产物中一条该语种文本都没有时报错，不静默退回 OCR 原文（`cn` 亦然）。
- **行内样式**（`cn_rich` / `jp_rich`，[defaults-log.md 1.62](defaults-log.md#162-剧本的行内样式带进字幕styleon2026-10-23-owner-定)）：规范标签为 `<b>`/`<i>`/`<u>`/`<s>`/`<color=#rrggbb>`（成对、按层嵌套，`flowocr.richtext`，各游戏原写法统一归一）；和不带样式的那份只差标签、不同时才有，匹配只看不带样式的；可选字段，剧本和匹配产物都没升版本。游戏 Unity 富文本里的字号、对齐和其他标签不带。阶段 3 按 `style=on`（默认）取带样式的那份，纯文字照旧量宽、断行，写字幕稿时把标签投回各行（ASS 行内标签，闭标签回到外层状态，最外层是空的 `\1c`）；SRT 与阅读面板不带（owner 2026-10-23）。
- **Ruby**（同一字段里的 `<ruby=读音>正文</ruby>`，[defaults-log.md 1.63](defaults-log.md#163-剧本的-ruby写进字幕稿阶段-4-画在正文上方rubyon2026-10-23-owner-定)）：读音是纯文字（可含占位花括号）、不嵌套，和样式交叉时拆样式、不拆 Ruby。各来源先归一：原神 `{RUBY#[D]读音}` / `{RUBY#[S]读音}` 标的是读音的中心点，换成中心相同的最小范围（`[D]` 是标记两边各一个字、`[S]` 是标记前一个字；`[D]` 右边没字当 `[S]`、左边没字只包右边那个，`[S]` 左边没字丢掉）；星铁 `{RUBY_B#读音}正文{RUBY_E#}`、绝区零 `<ruby><rt>读音</rt>正文</ruby>` 和 `<ruby=读音>`、Naninovel `<ruby="读音">` 照范围。阶段 3 按 `ruby=on`（默认，和 `style` 各管各的）写成字幕稿里的 Ruby 标记，折行时 Ruby 的正文不拆到两行；SRT 与阅读面板不带。

#### 剧本与游戏文本包（`gtd-bundle/1` 消费端）
- 对白层只依赖剧本，匹配不要求文本包在手边；仅阅读面板层（`--opt readables=1`）匹配时读包内 `readables` 表，按"包指纹 + 主角性别 + 模块代码指纹"缓存，来源记在 `overlay.stats.panel_gametext`。
- 必读表与内容契约主版本见 `gamescript.GAMES`（原神 `quests` / `reminders`，星铁 `missions` / `dialogues` / `sentences`，绝区零 `scenes` / `loose`），缺必读表或任何一张读的表主版本不符当场拒收；可选表（星铁 `cutscene_captions`、原神 `pronouns`、`terms`、星铁 `textjoins`）有才读，旧包没有照常工作。
- 星铁过场字幕（`cutscene_captions`，行类型 `Cutscene`）归显示协议的 `cutscene` 组、不进用途 2 的分母（同绝区零散条目里的过场字幕）。剧本格式没升版本，仅单向兼容：**旧版 flowocr 读含 `Cutscene` 的新剧本不会拒收，会误将其当带内台词**，新版剧本不得交给旧版 flowocr（整套随包升级）。
- 剧本缓存键 = 游戏 + 产剧本的代码指纹 + 包内容指纹，不用 mtime（拷贝/解压会改 mtime 让缓存白白失效，mtime 相同而内容不同又会误命中）；命中时仍核包里用到的文件的存储哈希。
- 剧本的 `provenance.gametext` 记游戏、指纹、`rev`、版本、上游、提取器、是否核过完整性、来源包名，不记绝对路径（逐项见 `gtdbundle.Bundle.provenance`）；包本身的规格在 game-text-data 那边。

---

## 2. 四条契约

1. **判定留在 JSON，导出只做投影**：切分、常驻 UI 判定、主轨挑选、匹配器各层覆盖块均在阶段 2 落盘，导出器不重判（回抠也走同一个导出器）。阅读面板层（`readable_items`）按帧单遍读 obs，依赖 obs 按 `t_us` 非递减（乱序当场报错）。*持续关注项*（owner 要求）：选项/阅读面板/名牌的判定规则是按预览摆帧长出来的，名牌判据会认进键位和 UI，需保持可测特征化，避免按单帧堆特判。
2. **过滤不删事件、只打标**：文本 UI（逐轨 `tracks[].ui_lines`，事件标 `ui_filtered`；同一行在区域轨里够比例、并进主轨后不一定够）、框位 UI（全局 `ui_footprint`）、名牌（`nameplate`）、注音（全局 `ruby`）作用域不同，不可混成一个 flag（混了导出器会把区域轨里判的 UI 带进主轨）。用途 1 要留、用途 2 要剔，同一份数据。
   - 注音（`ruby`：紧贴含汉字正文上方、约半字高、全假名，按几何判）不是 UI，但同样只打标：剔 UI 的投影（`cue_lines` 默认 `drop_filtered=True`、SRT、匹配器、`default_main` 叠加）不给；全部文字的视图（`drop_filtered=False`、`dev` / `default_all`）照给、按 UI 标——几何判据会误标，误标的字要读得回来。
   - 框位 UI 与注音在切 cue 前与正文分离：区域轨里它们自成 cue，主轨不收。
   - 非区域轨只装区域轨 cue 中已有事件（`tracksio.validate` 每次 `load` 校验）；同一条 run 在自己的区域里被切分筛掉的，主轨切分里留下来也拿掉（`build_tracks.within_regions`）。
   - "在不在主轨"按事件 `main` 标判（`tracksio.in_main`），不按区域判（同一区域可以只有部分事件进主轨）。
3. **下游遍历 `tracks` 用白名单 `kind == "region"`，不用黑名单**：防止新增非区域轨（如 `nameplate`、`group`）被重复喂给匹配器（历史回归：名牌轨被喂第二遍导致每 +1 净覆盖多 2.2–7.0 重复认领）。
4. **语义诚实**：未回抠时 `t_full` 必为 `null`（不可用 `t_start` 顶替）；`boxes[]` 只给 `moving` 事件；全为沿用票时 `n_independent` 为 `0`。

---

## 3. 回抠只更新时间

`refine_boundaries` 就地改事件的 `t_start` / `t_full` / `t_end`，再由 `tracksio.refresh_cue_bounds(doc, before)` 同步 cue 边界——**切分一字不动**（`before` 是回抠前的快照 `event_times()`，无快照不改边界）。

| 规矩 | 违背后果 |
| --- | --- |
| cue 边界只认自身成员（起点最早、终点最晚） | 别的轨/cue 碰巧同刻起止的事件会拽歪边界 |
| **有成员跨过切点**才算共享、才一起挪（非时间相接） | 独立相接的后一条会在空白期提前显示 |
| 只夹本条自身不倒挂，**不跨 cue 夹单调** | 允许时间重叠的档位会把后条硬推到前条终点 |

起点口径（`first` / `full`）是导出投影（`tracksio.cue_start`），不写回 JSON（写回后就切不回 `first`）。

---

## 4. 导出

阶段 2 不写 SRT：要文件用 `flowocr-export`（`--main` 仅主轨、`--track <id>` 单轨；文件名取轨的 `srt` 字段：`<tag>-main.srt`、`<tag>-nameplate.srt`、`<tag>-offmain-<组>.srt` 及 `<tag>-regions/`），程序内取 cue 用 `tracksio.track_cues` / `main_cues`（两条路走同一个 `srtio.format_srt` / `parse_srt`，与文件逐条相同）。

```powershell
python -m flowocr.output.export <tracks.json>                                        # 逐轨 SRT
python -m flowocr.output.render <tracks.json> --outdir tmp\ov                        # 默认预设 default（主轨、全部轨各一份字幕稿 + 最终 ASS，加主轨 SRT）
python -m flowocr.output.render <tracks.json> --preset dev --outdir tmp\ov           # 开发视图（全部区域 + 区域号）
python -m flowocr.output.render <tracks.json> --preset script --opt keep=all --outdir tmp\ov  # 只写字幕稿
python -m flowocr.typeset tmp\ov\<tag>-all.script.ass [--preset dev]                 # 改稿后重生成最终 ASS
```

- **防覆盖保护**（owner 2026-11-11：字幕稿是人改的那一层）：`render` 遇同名字幕稿已存在即报错退出、一个文件都不写（加 `--force` 覆盖），报错列出每份已在的稿出成品的阶段 4、5 命令（`script.ScriptExists`）；库调用（驱动、`script.render_script`）默认照写，开关是 `script.OVERWRITE`。
- **文件名**（`script.draft_path` / `out_stem`，owner 2026-12-16）：stem 是 `<tag>[-<lang>]`（matched 的 tag 取对应 tracks 的 `tag`，`script.stem_of`）；只看实际取了哪些、不看预设名——主轨 `<stem>.*`，取全部（tracks `keep=all`、matched `show` 含 `all`）接 `-all`，`dev` 接 `-dev`。字幕稿 `.script.ass`、最终 ASS `.ass`、SRT `.srt` 共用 stem。`name` 选项是 stem（剥掉 `.script.ass` / `.ass` / `.srt`），单个预设原样用。预设对不认识的选项报错。
- **常用预设**：
  - `default`（默认，不给 `--preset` 时）：一次出齐 `default_main`、`default_all` 两份叠加和 `default_srt`，返回 `[主轨最终 ASS, 主轨稿, 全部轨最终 ASS, 全部轨稿, SRT]`；选项按各份认的分，三份都不认的键在写任何文件之前报错；tracks 给了 `keep`、matched 的 `show` 含 `all` 时只出对应的一份叠加，tracks 没有主轨时只出 `default_all` 一份叠加（都不出 SRT，`start` / `echo` 剔掉不报错）；写之前先核完选项、样子、对齐与语种，两份稿任一已在（不给 `--force`）就整个拒绝；`--burn` 只烧主轨那份、替带的 `plate_src=erase` 只给它（`presets._overlay.BURN_PLATE`）。
  - `default_main`：tracks 留主轨 + 名牌轨，matched 按显示协议默认可见组；近黑底板，不透明度 94%（α 0x0F，[1.97](defaults-log.md#197-底板拆成原文--译文--形状默认不透明度-94抹原文后译文底板默认关2026-12-12owner-定)）。
  - `default_all`：tracks 全区域（含 UI），matched 等价 `show=all`（含填位与 `unmatched`/`unfed` 原文）。
  - `dev`：同 `default_all`，UI 黄字 `#ffe033`、非主轨浅蓝 `#73d7ff`、底板内侧右上角红字 `#ff2d2d` 区域号、底板 α 0x80、写效果判定依据。
  - `script`：仅写 `*.script.ass`，和同一取法的叠加预设的稿同名、逐字节相同。
  - `default_srt`：写 `<stem>.srt`（取全部时 `<stem>-all.srt`）；不用 `<tag>-main.srt`，那是 `flowocr-export --main` 的文件名，同名渲到建轨目录会把驱动喂给匹配器的主轨 SRT 悄悄换掉。
  - `matched_srt`：写 `<tag>-<lang>-flat.srt`，只出主认领（规则见[显示协议](#显示协议displayflowocr-matched6-起)）；`-flat` 和 `default_srt` 在同一份产物上写的 `<tag>-<lang>.srt` 分开（SRT 不受防覆盖保护）。

---

## 5. 字幕稿（已独立）

阶段 3 写、阶段 4 读的人工编辑层契约（`*.script.ass`、`fo:…` 参数表、占位与 Ruby、人工覆盖规则、排版与竖排 `col` 行）见 [字幕稿与阶段 4 排版契约](script-ass.md)。

---

## 6. 对账口径

改动产物路径后必跑三项：

1. `python dev_tools/pyrun.py -m pytest`。
2. 同一份 obs 上，改动前后导出 SRT 逐字节比对。
3. `flowocr-export` 重出 SRT 与 `tracksio.track_cues` 逐字节一致，加边界随机扰动 ±0.25 s 压力检（cue 不倒挂、共享成员相邻对不重叠）。
