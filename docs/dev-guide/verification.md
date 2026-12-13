# 验证与报数

改完怎么验、数字怎么报。每一条都是踩过坑后定下的规矩；各把评测尺与真值的详细计分/标注协议见 [评测尺与真值口径](rulers.md)，具体代码与数据陷阱见 [已知的坑](pitfalls.md)。

---

## 素材代号

开发文档里的读数按代号写；素材与真值只在维护者本地（`data/`），不随仓库发布。

| 代号 | 含义 |
| --- | --- |
| `yuka`、`input1`–`input5`、`f1`–`f5`、"五部整片" | 视觉小说《魔裁》（naninovel 引擎）五段直播录像，各 6–11 小时，有原文剧本；`f<N>` / `yuka-f<N>` 是简写。`yuka-f5 14840–14900 s` 表示直接用 `run_ocr2 --start/--end` 取窗，不切原文件 |
| 头对头的基线 | 随上述五段来的日文字幕（`lower<N>_jp.ass`，人工框选 + 旧 OCR + 旧对齐生成，非人工定稿）；`head2head.sh` 拿 flowocr 主轨与它比命中 |
| `gi` / `hsr` / `zzz` / `wuwa` | 原神 / 崩坏：星穹铁道 / 绝区零 / 鸣潮游戏直播录像：`gi1`、`gi2`、`hsr`、`zzz` 为整场，带 `-s<N>`（如 `gi-s1`、`hsr-s2`）为切片 |

---

## 先定指标，再看结果

任何"更好 / 更差"的说法都必须落到事先定义的指标上，不接受看完结果再定标准。

- **基本指标**：轨道召回 / 误报、时间边界误差、文本 CER。
- **用途 2 主尺**：重心在**漏条 / 幽灵条目 / 切分口径 / 时间精度**。有原文剧本的素材上，臂间主尺为**疑似漏字幕判断器的输出覆盖（有内容 ≥3 字档）+ 重复认领**（`gametext` 与《魔裁》臂间皆然）；命中集合降为诊断尺；对《魔裁》基线 ASS 的头对头仍用命中三档。
- **先怀疑评测口径，再怀疑算法**：`compare_timing` 默认 `--match auto`（无文本参照退回 overlap 并明说）、配上 0 条非零退出、汇总必打"配上/总数"、样本 < 20 不报 P90；A/B 必用 `--pair-report` + `--common-with` 取交集。
- **离线重放只给实现看得见的东西**（reuse-budget 计划）：
  - **变化只能靠端点发现**：不能拿真值扫窗口中间找变化点（开天眼）。
  - **触发用原始文本不等，不用严格内容变化**：实现分不出抖动还是真变；损害统计才用严格判据。
  - 配对表替不了端到端模拟（错误会串、产物是 run、可回补、成本按框宽算）。

---

## 跑多长：按证据强度分档（owner 2026-09-08）

| 改动性质 | 素材总时长 | 驱动 / 样本集 |
| --- | --- | --- |
| 一般性改动 | **≤ 30 分钟** | `bash dev_tools/sampleset.sh quick` |
| 需要大量证据 / 阶段性结论 | **120–240 分钟** | `bash dev_tools/sampleset.sh evidence` |
| 更大规模 | **先说清为什么** | 五部整片等（非必要不跑） |

- **本地样本集**（`data/samples.json`）：`quick`（30 min）/ `evidence`（~150 min）/ `holdout2`（ui-gate 留出集）/ `zh`（中文 + 非满屏 + 弹幕，已成开发集）/ `vertical`（竖排 ~18 min）/ `fresh`（四款游戏新场次 180 min，**样本外，只检验不调参**）。
- 《魔裁》窗口用 `run_ocr2 --start/--end`（保持原片绝对时间戳，素材只读）；不量效率的臂可并行跑。

### 按子系统的必跑门

| 改动的层 | 必跑工具与口径 | 细则 |
| --- | --- | --- |
| 提取层（`run_ocr2`、解码、det/rec、回抠证据） | 打字机真值（owner 2026-09-23）：单臂 `typewriter_eval.py`，比臂 `evalset.py` 的 `typewriter` 尺（`data/eval/typewriter-5.json`） | [打字机真值](rulers.md#打字机真值与文字效果尺typewriter_eval--fx_eval--ass_framediff) |
| 建轨（`build_tracks`） | 先跑 `dev_tools/track_health.py`（条/h、时长中位、逐字重复率、常驻短行占比；防止碎片化拉高下游召回） | — |
| 聚类（窗内 / 跨窗缝合） | `flowocr.analyze.slot_pairs` + `dev_tools/h_ratio_ruler.py`（看逐对翻转清单；真翻默认须新抽留出集只看一次） | [聚类的尺](rulers.md#聚类的尺slot_pairs) |
| ASS 时间 / 效果标签或切段（`\t`、`\fad`、`\move`） | `dev_tools/ass_framediff.py`（libass 逐帧比像素，只许事件端点差 1 帧；字符串守卫抓不到渲染错） | [ass_framediff](rulers.md#打字机真值与文字效果尺typewriter_eval--fx_eval--ass_framediff) |

### 小样本上的结论不外推

- 60 秒切片不能外推到长片（空间聚类曾在此翻车）；40 分钟窗也不足以代表 6 小时整片（`f5` 整片上字幕带被串进巨区）。
- 短窗口上"主轨挑选"本来就偏脆（5 分钟最密窗与 20 分钟窗表现可反转）。
- **报窗口数据必须连「整片还没验」一起报。**

---

## A/B 的规矩

1. **同一段素材、同一段落**：跨文件比倍数连大小关系都会反；同文件内"跑哪一段"方差比"跑多长"大十倍，探针一律带 `--start` 并报清段落。
2. **固定开销对称**：两臂要么都算启动开销，要么都不算；拆进程读数把起动（端到端 − `wall_sec`）和稳态分开读。
3. **对照臂显式写出关掉的旋钮**：默认值一翻，空参数会塌成同一条臂。跑前过 `dev_tools/arm_check.py`（核对**解析后的生效配置**）。驱动开臂：`sampleset.sh` / `run_full_ocr.sh` 用 `OCR_ARGS` + `ARM`（只给前者会被拦）；`head2head.sh` / `gametext_eval.sh` 用 `SUFFIX` + `BUILD_ARGS`。回抠同理：默认 `--refine auto`（按 obs 里的在线证据结算），对照臂写 `--refine off`；在线证据的质量只能用打字机真值量，没有开视频的离线测量可以对照。
4. **只准写臂名，不准写「默认 vs X」**（audit-5）："默认"会变，翻默认前先把旧默认冻成命名臂（如 `FORCE=1 SUFFIX=-band0 BUILD_ARGS="..."`），文档里永远写明两条臂名（如 `-band0 → 默认`）；臂名写进文档后不再复用跑别的参数。`head2head.sh` 在 `SUFFIX` 为空时会打印当前默认值指纹（`build_tracks.py --print-defaults`，落 `tmp/h2h/defaults.txt`），指纹变了即默认变了。
5. **一次只改一条，一条一对账**："改完没变"是最便宜的证伪。建轨对账用 `tracks_identical.py`（先跑同版本 A/A）；事件级对账用 `arm_events.py`（IoU ≥ 0.7 + 时间重叠）。
6. **区分确定性路径与默认异步路径**：
   - **默认异步 rec 池**不是逐次可复现的（批组合随机器忙闲变，conf 末位与读哪些帧会抖；owner 定这种抖动不防，长窗也会有少量文本与边缘证据差）。不能用 `obs_identical`，改用 `obs_textdiff` / `rec_engine_accept` + `arm_events`，并**实测 A/A 底噪与 A/B 并排报**。短窗 A/A 干净不保证长窗也干净；没有合格真值的窗口不计准确性通过。
   - **逐字节对账**（结构重构、只改时机）走确定性路径：`--device cpu --hwaccel= --rec-window 0`（同机、同 ORT、同线程数下除 `_meta` 逐字节一致；跨机器是否也逐字节相同没有依据），先跑 A/A 再比 A/B。
7. **新收益旋钮叠在已上线收益之上**：对照臂必须已含当前默认收益（如 `--det-prefetch 2`），避免把旧收益错算进新旋钮。

---

## 墙钟：按差幅分档读（owner 2026-09-05）

开发机兼作日常主力机，按差幅分档判读；别把"机器可能不干净"当成放弃墙钟数的理由。

| 差幅 | 判读 |
| --- | --- |
| 明显正向提升（远超 5%） | 显然有效 |
| ≈ 5% | 大概率真提升，换时间点复现一遍 |
| < 5% | 可能是噪声，换时间点复现 |
| 意外大幅负向波动 | 先怀疑外部负载，再怀疑代码退化 |

- **跑法**：墙钟 A/B 必须用交错驱动 `dev_tools/ocr_ab.sh`（同段紧挨着、逐对换先后），不拿两次整批结果相比。ABBA 仍抵不掉正好落在中间两次的瞬时负载，读到意外反向先看逐次时间顺序再加对数。
- **定位 vs 判快慢**：同一次运行的 `_meta.stage_sec` / `run_ocr2 --timeline` / cProfile 用于定位瓶颈（[优化之前先 profile](pitfalls.md#优化之前先-profile)），快慢以交错墙钟复测为准；调用数与平均批不能代理墙钟（[调用数、平均批不是墙钟的代理](pitfalls.md#调用数平均批不是墙钟的代理)）。
- **墙钟与资源一起报**：资源占用也算收益（[采纳规则](../architecture/defaults.md#采纳规则改动凭什么进默认)）。`ocr_ab.sh` 经 `dev_tools/jobcpu.py` 与 `resmon.py` 记录整棵进程树（含 ORT 服务、ffmpeg、已退子进程）的 CPU 秒、提交内存峰值、按角色私有工作集及显存上界 `gpu_bound_mb`（旁注 `<产物>.cpu.json`）。共享显存平时非 0，判"溢到系统内存"须对照不压显存的运行。
- **提取效率算总账**：把回抠时间算进去（默认 `--refine-fused` 把回抠压到每 5 min 0.5–0.7 s，代价是 OCR 遍约 +30%）。

---

## 报数口径

通用红线：
- **每个写进文档的数都要能从产物里数回来**：一条 = 一个 SRT cue，数 SRT 用 `grep -c -- '-->'`；代码里一律走 `flowocr.artifacts.srtio` 与 `evalkit`。
- **报"0"必连筛掉多少一起报**：写清筛子名称与过滤条件（如复用判据的"高置信长文本严重不一致"不能写成"真错字幕 = 0"：那把尺要求 conf ≥ 0.9、内容 ≥ 3 字、非前缀、相似度 < 0.6，筛掉的比留下的多得多，证明不了漏条 / 误并 / 幽灵事件）。
- **报门分必写全参数**：门真值按框位先摆帧盲标、打分只读判据输出；留出集一旦用来调参就不再是留出。
- **统计禁忌**：峰值不跨 worker 相加；指标门不能等于接受门（如 `scriptmatch` 可疑改写门须高于 `--fuzzy`）；判据 A 救了 B 救不了的情形，不能拿 B 去审 A（匹配错认只能抽样摆帧）。

### 疑点工具与摆帧判读

- **去留看独有命中**（owner 2026-10-07）：疑点/清单类工具只要能报出别的规则报不出的真错就留；精度用于排序与写进手册，不当去留门槛。
- **摆帧容差须小于要量的差**：容差 0.5 s 时取帧要离起止 ≥ 0.6 s；改动在容差内时须在新旧两时刻之间摆帧看谁更近真边界。

### 有原文剧本时：三档、命中集合、重复认领

- **疑似真漏分三档**（owner 2026-09-06）：纯标点 / trivial 1–2 字 / 有内容 ≥3 字（`evalkit.triviality()` 唯一口径；内容字由 `textfold.is_content_char` 统一定义，空白、`\N`、Unicode P*/S*、长音 `ー`、促音 `ッ`/`っ` 不算；匹配器的纯标点 `textfold.punct_only`、建轨和匹配器的字数门用同一份，聚类尺筛 run 的 `pair_features.content_len` 有意不同）。跨 2026-12-05 前后代码比较须同版重跑建轨、匹配和量尺（`arm_table` 的检测器表按代码指纹拒比，**上半张剧本对齐表不拒**，只重跑量尺会静默产出不可比结果）。
- **三档不跨臂直接比**：`gap_short + gap_long` 是命中的镜像，邻条命中会重分桶。臂间看 `dev_tools/arm_table.py`，集合差看 `dev_tools/hit_delta.py`（命中集合差按三档拆是合法的）。
- **命中集合的分辨力看样本大小**：quick 片段上有内容档只有几十条命中，只换一个不该影响产物的旋钮（`--workers`）就能让它 ±1，所以"全 0"只读成没看到反例，报数写明命中数和分母。
- **疑似漏字幕判断器是用途 2 主尺**（owner 2026-10-07）：`dev_tools/miss_detect.py` 在 `gametext` 与《魔裁》（`naninovel --span-ref`）上输出覆盖（只数有内容 ≥3 字档）+ 重复认领；详细五类定义、变体/成对行消歧、B 清单与漏报口径见 [评测尺·miss_detect](rulers.md#疑似漏字幕判断器miss_detectpy)。
- **命中要有 OCR 文本支撑，填位另记**（2026-10-05）：认领时段内喂入 OCR 须有读数撑住该行（`script_align.supports`：共有内容字占这一行过半，或 ≥3 字且占那条 OCR 过半；1–2 字的行要字全在）才计命中，其余记「填位」，防止往主轨灌垃圾 cue 虚增命中。`hit_delta` 恒按这个口径（填位单列），`script_align --fill-ocr` 在 JSON 里多给 `dialogue_hit_text` / `dialogue_fill`，`h2h_report` / `arm_table` 有这两个字段就用。
- **代价用「重复认领」量**：某剧本行出现次数超出剧本条数的部分。它是**报警，不是确诊的错误数**：真实重播也会让它涨，两臂各自的数相减不是错误增量的下界，看臂间增量（地板 1.4–2.8%，审计三时五部《魔裁》的读数）；"其他"里也含同一次显示被一闪而过的别的 cue 隔开、合并没并上的那一截（同区域、和主相接），不是错认但照样报警。
  **按代表行数计**（owner 2026-10-06 定）：同一句的两种说法（变体组）各被认领一次也算重复，和覆盖同口径；那天之前的产物按原始 key 数（zzz 整场 228 → 236），跨这天比要用同一份代码把两臂都重算。
  `scriptmatch` 拆带内 / 带外（`stats.repeat_extra_band` / `repeat_groups_band`）：带外是文本包里的 UI 文案、散条目、选项，本来就反复上屏。带内再按回显判定拆 **重播 / 回显 / 其他**（`stats.repeat_extra_band_echo`；重播 = `replay`，回显 = `same_time` + `log`，其他 = `other`，判法见 [回显判定](../architecture/artifacts.md#回显判定echo)）——**报警只看带内「其他」**（`naninovel` 没有带内外之分，拆全部，`stats.repeat_extra_echo`）。`unmatched_subs` 在匹配产物上恒为 0，不可用。
- **纯标点行不强求**（owner 2026-09-17 / 12-04）：检测到的纯标点 cue 由匹配器按上下文认（[defaults-log.md 1.84](../architecture/defaults-log.md#184-纯标点的-cue-按上下文认2026-12-04owner-定)），未检出的不补；别为保护它堆机制。
- **名牌不单独成条喂给匹配器**（审计三）：独立名牌 cue 会抢含人名的剧本行（每 +1 净覆盖多 2.2–7.0 重复认领）。两内置匹配器均不读名牌轨（[四条契约](../architecture/artifacts.md#2-四条契约)第 3 条）：`gametext` 的 `main` 喂法取主轨、其余喂法取区域轨，名牌作为 cue 里的一行进来，匹配前把判中的开头行剥掉（`game_align.head_lines` / `strip_heads`：判中的名字是 cue 里仅有的一行时这条 cue 不参与认领；从没作为非末行出现过的名字判不中，照常参与匹配）；`naninovel` 只取主轨 cue 的文本。`merge_nameplate` 只留作 `head2head.sh` 的对照臂（`MERGE_NAMEPLATE=1`）。
- **可疑改写**：认领后 OCR 与剧本相似度（取 cue 各读法的最大）< 0.85 的 cue；0.85 只用来圈出要摆帧的尾巴，不是合格线。`contain` 与 `context` 不在分布内，报数须说明。摆帧真值每素材抽 20–30 条（含一批 `contain`），判 right / partial / wrong / unclear。
- **自选范围（`--regions`）**：每个识别组是独立 OCR 线，命中、覆盖、重复认领按组单独报，跨组同句不算重复认领。
- **跨日期对比注意**：`game_align` 在 2026-10-05 / 10-10 / 10-24 增补了认领遍次，跨日期对比须用同一版代码重算两臂。

### 归因：问"这一处发生了什么"

- 归因判据只能问"这一处发生了什么"，不能做全局模糊搜（短句在剧本里重复率极高：1–2 字 84.9%、3–4 字 57.5%）。用 `dev_tools/match_probe.py`（cue 侧非循环配对）和 `dev_tools/probe_gap_locate.py`（位置判据 + 三档）。
- 匹配后 `.ass` 文本已替换为剧本原文，拿它量匹配器是循环论证。
- 淡入淡出低对比帧上的内容行是调参权衡不是噪音，**先摆帧再算比例**。
- 复用类改动的打字机时间损害拆三档报：像素没变 / 读数往返 / 其余。
- 叠加层（ASS 块）改动须**块数与总上屏时长一起报**。
- 判读规则不求完备，方向是决定式清噪 → 可选 LLM 清噪 → 合并；不为单个病例加特判。

### 比臂：逐条配对

单看各尺合计容易因"两臂测到的条目不同"失真。比臂统一走 `dev_tools/evalset.py compare`（共同集合上比数、单边测到单列、转移矩阵逐格列、`regression` 回归集 vs `holdout` 留出集严格隔离）；命中集合分歧处须摆帧定性，不把命中数高的一臂直接判赢（`hit_delta` 出分歧集合）。各尺（`evalset` / `events_eval` / `delivery_cases` / `slot_pairs` / `fx_eval`）完整规格见 [评测尺与真值口径](rulers.md)。

- **判读方法**：比两臂的文本哪个更对，别靠读例子，抽样带种子、分层，报可判定的对数；验收抽两臂之间真正变化的事件按画面标，不数"低于自己阈值的条数"。

---

## 追溯：产物要能追溯到是哪一版代码产的

- `build_tracks` 将 provenance（`git_head`、`argv`、`code_fp`）写入 `*-tracks.json`；`run_ocr2` 的 `_meta` 写入解析后的生效 `config` 和 `code_fp`。
- `git_head()` 在 `flowocr.provenance.DIRTY_PATHS`（`dev_tools/` / `explore/` / `src/`）有未提交改动时缀 `+dirty`；**要引用进文档的表必须先提交再重跑**。
- **代码指纹 `code_fp`**：`.py` 按 AST 去注释、排版和裸 docstring 计算（`help=` 与日志文案仍计入），非 `.py` 按统一换行字节算。报表比指纹不比 HEAD，报数前先核对工具打印的指纹与 HEAD。
- **复用与缓存失效**：obs 复用比解析后的生效 `config`（[obs 复用判据](../architecture/README.md#obs-复用判据)）；`head2head.sh` / `gametext_eval.sh` 按 `argv` 与代码指纹自动失效（`build_tracks.cache_stale`：建轨的指纹表、`--cluster learned` / `lines` 另记的指纹、回抠结算的指纹，任一对不上就重建；`FORCE=1` 强刷；`argv` 不比 `--outdir`/`--tag`/`--viewport`，旧轨道要补记游戏画面位置得 `FORCE=1`）。取主轨一律读 provenance 的 `main_track`（`tracksio.main_cues` / `flowocr-export --main`），**不许 glob 猜**（字典序事故：2026-09-07 label 一变就是新文件名，`ls … | head -1` 按字典序挑中了隔夜的坏产物）；`build_tracks` 开头自动 `clear_stale_products()` 清旧产物。
- 追溯覆盖整链（含 `merge_nameplate` 写 `*-nameplate.json`）；探针重建某层时参数必须从 provenance 读取，不用函数默认值。两臂各自的分层/分类总数相减不是"变化了多少"，须逐条对账（`probe_band_layers --vs`）。
