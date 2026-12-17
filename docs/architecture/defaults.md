# 采纳规则与当前默认值

这一页只放两样高频内容：**改动凭什么进默认**（全仓唯一正本），以及**现行关键默认值的按阶段速查**。
完整的逐条决策日志（1.1–1.107）、量过没采纳的实验（§3）、历史待定项（§4）与全局教训（§5）按需查 [默认值决策日志](defaults-log.md)（代码、测试、运行时输出与历史记录里的 `defaults §1.x` / `defaults.md 1.x` / `§n` 都指日志中的同号节）。

## 采纳规则：改动凭什么进默认

**只有这一份**；入口文件的护栏和开发指南都指向这里。按顺序判，前一条不过就不看后一条：

1. **正确性优先于提速，允许合理的取舍**（owner 2026-09-22 / 10-05）：
   - 流程可以提建议改，但不为提速牺牲提供正确性的设计。
   - 拿一点精度换效率可以进默认，前提是代价量清楚、在可接受范围内，并保留不降精度的选项（例：精度档位 `default` 降辅助流帧率，`high` 保持原精度，见 [1.37](defaults-log.md#137-精度档位---quality-highdefaultfast2026-10-05-owner-定overlay-quality-lang-计划)）。
2. **先有等价性或质量证据**：
   - **不改产物**：逐字节相同（复用判据 `SCHEDULING` 档），或 owner 定的噪声级（`NOISE_EQUIV` 档）——ORT 资源 / 调度类旋钮对账过可直接进这一档；改"读哪一帧 / 怎么读"的不算（owner 2026-09-23，见 [obs 复用判据](README.md#obs-复用判据)）。
   - **改产物**：事件级对账、打字机真值（改提取层必过，owner 2026-09-23）、用途 2 的检测器覆盖（有内容档）+ 重复认领、命中集合作诊断，按三档报漏（[报数口径](../dev-guide/verification.md#报数口径)）。
   - **验证规模**：按 [跑多长](../dev-guide/verification.md#跑多长按证据强度分档owner-2026-09-08) 分档（`sampleset.sh quick` 为一般性改动的 30 分钟集）；动默认路径，证据强度要和它当初进默认时相当。
   - **回归底线**（owner 2026-12-07）：为改质量做的改动，除噪音级抖动外不能有回归，在此底线上求改进。噪音级指变化落在评测本身波动里（阶段 5 画面跳动逐像素差 P99 < 8 算看不出）。超出噪音的回归先用简单、不针对个别素材的办法避开；避不开的不进默认，报 owner。
3. **收益**：
   - 墙钟按差幅分档读（[墙钟](../dev-guide/verification.md#墙钟按差幅分档读owner-2026-09-05)）；**资源占用也是收益**（墙钟噪声档但 CPU / 显存 / 内存明显省的也值得翻，owner 2026-09-20），A/B 墙钟与整棵进程树 CPU 一起报。
   - 只减工作量、不多做重活的优化（例：推理次数只少不多）不必正式测墙钟，保证正确性即可（owner 2026-12-08）。
4. **没有提升也可以采纳**（owner 2026-09-25）：
   - 性能 / 行为在噪声档，但逻辑上更合理更简洁（例：规则从按设备分叉合成一条，[1.27](defaults-log.md#127-ort-线程池不自旋--ort-spin-off2026-09-25-owner-定gpu--cpu-一样perf-nightly-0925-报告)）且非过度设计。
   - 须写清"更合理"在哪和代价是什么，第 2 条证据照旧要有——放宽的只是"必须有提升"。
5. **默认值全局统一，不按素材分叉**：
   - 按设备（GPU / CPU）或运行结构（是否共用服务，owner 2026-10-05）定的不改读数的调度差异不算分叉（[1.17](defaults-log.md#117-rec-池同时两个在途--rec-inflight-22026-09-23decode-buffer)、[1.27](defaults-log.md#127-ort-线程池不自旋--ort-spin-off2026-09-25-owner-定gpu--cpu-一样perf-nightly-0925-报告)、[1.42](defaults-log.md#142-宽识别批封顶多组只起一个-ort-服务2026-10-05resource-计划)）。
   - 按平台挑加速路径也不算分叉，哪怕改读数（owner 2026-12-14）：Apple silicon 上默认走 VideoToolbox 与 CoreML、NVIDIA 机器上走 NVDEC 与 CUDA / TensorRT，同一段素材在两边的产物不逐字一致——和有卡、没卡的机器本来就不一样是同一类。前提是每条路径各自过正确性门（第 2 条），产物靠复用判据区分（`hwaccel` 记解析后的平台值；推理后端按 owner 定的噪声级互相复用，见 [obs 复用判据](README.md#obs-复用判据)）。
   - 按游戏特化走按游戏补丁（owner 2026-09-11）；不为单个病例加特判；决定式是第一道，视觉大模型只可选地裁建轨挑出的难例。
6. **写下来**：
   - 翻了的默认在 [defaults-log.md](defaults-log.md) 记一节（依据、验证规模、代价、回退）并同步本页速查表；量过没采纳的记进 [§3 未采纳实验](defaults-log.md#3-量过之后没有采纳的)；报 A/B 只写臂名（[A/B 的规矩](../dev-guide/verification.md#ab-的规矩)）。

---

## 现行关键默认速查

按阶段列出主要非显然默认值；详细读数、验证规模与回退方式见对应日志条目。

### 阶段 1：解码、采样与推理（`run_ocr2`）

| 旋钮 / 行为 | 现行默认 | 一句话依据 | 日志 |
| --- | --- | --- | --- |
| 帧身份与取帧 | pts `t_us` + 时间桶（`δ = 1000.5 µs`） | 不依赖平均帧率，VFR / 缺口录像不撞号 | [1.79](defaults-log.md#179-帧身份是帧自己的时间戳按时间桶取帧2026-11-23-owner-定帧身份计划) |
| 解码器与硬解 | ffmpeg + `--hwaccel auto`（按平台解析：Apple silicon 上 `videotoolbox`，其余 `cuda`；config 记解析后的值；失败回退软解） | 唯一解码器，av1 提速 3.4×；硬解主要省 CPU | [1.2](defaults-log.md#12-解码器是-ffmpeg2026-09-10-改原-cv2owner-决定全局统一)、[1.8](defaults-log.md#18---hwaccel-cuda2026-09-20owner-定理由是-cpu不是墙钟) |
| 解码分片 `--decode-shards` | 单组 `1`（关）；多组共用广播解码时没给就按 2 路（`run_groups.GROUP_DECODE_SHARDS`）；Apple silicon 上推理走 GPU 时 2 路 | 资源换墙钟：quick 墙钟 +3.3%，整树 CPU −22.9%、提交内存每段约 −2.2 GB；Mac 上 VideoToolbox 单会话卡 vp9 的墙钟，两路 −28% ~ −35% | [1.18](defaults-log.md#118-解码分片--decode-shards默认关2026-09-24-默认开-2-路2026-12-10-owner-改回默认关)、[1.104](defaults-log.md#1104-apple-silicon-上默认两路分片硬解--decode-shards-没给就取-22026-12-16owner-定mac-accel-计划) |
| 精度档位 `--quality` | `default`（开发/基线用 `high`） | `default` 降辅助流帧率换速度；`high` 保留满精度 | [1.37](defaults-log.md#137-精度档位---quality-highdefaultfast2026-10-05-owner-定overlay-quality-lang-计划) |
| 小字补检 `--small-text` | `auto` | 粗检有漏小字证据时原分辨率切块补检 | [1.89](defaults-log.md#189-小字补检---small-text-auto缩图检测漏掉的小字按证据用原分辨率切块补检2026-12-07owner-定翻默认的规则) |
| 框级复用与在线回抠 | `--reuse-v2` + `--refine-fused` + `--reuse-cache-mb 32` | 省 ~32% rec 调用；回抠随主解码在线量证据，不重开视频 | [1.3](defaults-log.md#13---reuse-v2----refine-fused2026-09-17-owner-决定没走五部头对头)、[1.56](defaults-log.md#156-回补缓存---reuse-cache-mb-322026-10-11rec-reads-计划) |
| 按旧框补读 `--reuse-probe` | `2`（相关 ≥ 0.3，≥3 字链） | 给阶段 2 断链续接提供"字还在"的证据 | [1.92](defaults-log.md#192-断链续接与按旧框补读2026-12-07owner-定方向和验收判据) |
| 推理后端 `--backend` | `auto`（装 TRT 走 TRT fp32，否则 CUDA EP；GPU CUDA EP 下 `--det-precision` 默认 fp16，CPU 一律 fp32）。Apple silicon 上默认走 CoreML（GPU），det fp32，每个形状一个定死的 session、`--ort-coreml-static-max 32`（暂定）、rec 批维梯子 `4,16`（[1.103](defaults-log.md#1103-apple-silicon-上-rec-批维梯子默认-416--ort-batch-ladder-没给就取2026-12-16暂按建议执行mac-accel-计划)），见[CoreML 后端](README.md#coreml-后端apple-silicon) | TRT 显著降 rec 核时间与墙钟；CUDA EP det fp16 提速且噪声级等价；CoreML 定死形状比动态快约 5 倍 | [1.58](defaults-log.md#158-det-的半精度--det-precision-默认-fp162026-10-16-owner-定rec-workload-计划)、[1.60](defaults-log.md#160-tensorrt-后端--backend-auto--trt-precision-fp32rec-池-1-个det-profile-上限批-42026-10-16-owner-定trt-后端计划) |
| CPU 推理的进程优先级 | 走 CPU 推理时整棵进程树降到低于正常；GPU 路径不降 | 只在 CPU 被争用时让路；没有 GPU 上的活等它 | [1.101](defaults-log.md#1101-吃满-cpu又没有-gpu-的活在等的步骤降到低于正常的优先级2026-12-13owner-定范围暂按建议执行) |
| 推理显存与调度 | `--ort-share-mem` + `--ort-arena-extend same` + `--ort-cublas-ws :4096:1` + `--ort-spin off`；`--ort-warm` 开，Apple silicon 上关（[1.102](defaults-log.md#1102-apple-silicon-上默认不预热--ort-warm-没给就关2026-12-15暂按建议执行mac-accel-计划)，CoreML 建 session 持 GIL、预热和推理抢） | 控制显存在 6.5 GB 预算内，消除无谓自旋 | [1.13](defaults-log.md#113---ort-share-mem2026-09-23-夜owner自由探索分批提交decode-buffer)、[1.27](defaults-log.md#127-ort-线程池不自旋--ort-spin-off2026-09-25-owner-定gpu--cpu-一样perf-nightly-0925-报告)、[1.41](defaults-log.md#141-ort-显存arena-按需扩---ort-arena-extend-samecublas-工作区---ort-cublas-ws-409612026-10-05resource-计划) |
| 异步 rec 与并发 | `--rec-window 4 --rec-async --rec-inflight auto`（单组 GPU 2、CPU 或多组/`--workers` 共用服务时自动 1）；多组共用一服务 | 读数回来即结算，GPU 上双在途吃吞吐、CPU 与多组共用时避免互挤 | [1.15](defaults-log.md#115-异步-rec--rec-window-4---rec-async---rec-knee-12026-09-23-夜decode-buffer)、[1.17](defaults-log.md#117-rec-池同时两个在途--rec-inflight-22026-09-23decode-buffer)、[1.42](defaults-log.md#142-宽识别批封顶多组只起一个-ort-服务2026-10-05resource-计划) |

### 阶段 2：建轨、聚类与匹配（`build_tracks` / `match`）

| 旋钮 / 行为 | 现行默认 | 一句话依据 | 日志 |
| --- | --- | --- | --- |
| 时间合并与断链续接 | `--gap-frames 1` + `--prefix-min 3` + `--bridge 2` | 半帧余量防 `round()` 抖动；有字还在证据才续接断链 | [§2](defaults-log.md#2-更早定下仍然有效的默认)、[1.92](defaults-log.md#192-断链续接与按旧框补读2026-12-07owner-定方向和验收判据) |
| 在动的字 | 预测连链、横滚拼接、出入屏截断、轨迹关键帧开；停着一跳拆静止 | 避免动字断链/错位；静止跳动拆分放到分组后以不扰动缝合 | [1.93](defaults-log.md#193-在动的字预测连链横滚拼接出入屏截断轨迹关键帧2026-12-08owner-按建议定)、[1.94](defaults-log.md#194-在动的字停着一跳拆成几段静止的叠加里跟着走的字在采样点之间也跟着轨迹2026-12-10暂按建议执行) |
| 空间聚类与缝合 | `--window-sec 60` + `--slot-geom median` + `--slot-reassign`；横竖不互缝 | 分窗防长片串联；中位签名防大成员撑坏槽位 | [§1](defaults-log.md#1-有依据的默认2026-09-08-定的三条--09-11-的---main-move-max--09-21-的---slot-geom)、[1.25](defaults-log.md#125-建轨的三个默认--ui-gate-both名牌打标--slot-reassign2026-09-20)、[1.90](defaults-log.md#190-跨窗缝合不把横排为主和竖排为主的缝在一起2026-12-07owner-定) |
| 主轨挑选与名牌 | 区域给种子、成员逐 run 定；`--main-move-max 0.3`；名牌拿主轨当参照 | 解除"主轨 = 单个区域"脆弱性；动区不当主轨 | [1.95](defaults-log.md#195-主轨按-run-挑区域只给种子成员逐条定名牌拿主轨当参照2026-12-11owner-定) |
| UI 门、注音与内容字 | `--ui-gate both`、`--ruby-mark` 开；内容字统一走 `textfold.is_content_char` | 过滤只打标不删；全局统一内容字定义 | [1.25](defaults-log.md#125-建轨的三个默认--ui-gate-both名牌打标--slot-reassign2026-09-20)、[1.30](defaults-log.md#130-建轨的四项2026-09-26)、[1.88](defaults-log.md#188-不算内容字只留一份定义2026-12-06owner-定) |
| 回抠结算 `--refine` | `auto`（覆盖全部区域；文字效果仅从正文统计） | 建轨末尾用 obs 证据结算帧级起止，不重开视频 | [1.29](defaults-log.md#129-建轨顺带结算回抠build_tracks---refine-auto2026-09-25-owner-定)、[1.65](defaults-log.md#165-回抠覆盖全部区域文字效果只从正文区域统计2026-10-24)、[1.96](defaults-log.md#196-逐格定稿落在窗首时找跳变窗首的格不进逐字格直线2026-12-11owner-定问题与修法由-anson70242-在-issue-3-报告) |
| 阶段 2 产物与切分 | 只写 `*-tracks.json`（不写 SRT）；`--cue-join on` | 机器侧唯一一级产物；同句不切开 | [1.39](defaults-log.md#139-同一句不切开--cue-join-oncue-里的行先分行2026-10-05-owner-批准cue-shape-计划)、[1.82](defaults-log.md#182-阶段-2-不写-srt2026-12-04owner-定) |
| 匹配器喂法与认领 | `--opt feed=scored`；第五遍夹缝认领；纯标点按上下文认 | 按事件"不是字"打分过滤噪声；上下文救短句与纯标点 | [1.67](defaults-log.md#167-第五遍认领短句夹在同一单元相邻两行的认领之间2026-10-24-owner-定方向)、[1.83](defaults-log.md#183-不是字的分数非主轨-noise-组按它判匹配器默认喂法-scored2026-12-04owner-定)、[1.84](defaults-log.md#184-纯标点的-cue-按上下文认2026-12-04owner-定) |
| 匹配产物显示与版式 | 显示协议 `display`；名牌分 `name`/`stray_name`/称号 + 名牌色；`special` 组；版式按视口存；naninovel 认带外条目与主轨外的名牌 | 匹配器声明可见性；短片段靠版式文件补文本框画像 | [1.46](defaults-log.md#146-匹配产物画哪些由匹配器声明显示协议2026-10-07-owner-定)、[1.72](defaults-log.md#172-名牌逐块看挂没挂在认上的台词上称号单列2026-11-05-owner-定)、[1.73](defaults-log.md#173-名牌照游戏的名牌色画特例不上色2026-11-05-owner-定)、[1.74](defaults-log.md#174-特殊上屏形式的台词与提示单独一组默认画2026-11-07-owner-定)、[1.78](defaults-log.md#178-版式文件按游戏画面存匹配时推算游戏画面在录像里的位置2026-11-10owner-交给维护者设计)、[1.98](defaults-log.md#198-魔裁的辩论屏发言选项toast-和主轨外的名牌自动匹配默认画2026-12-13owner-要求判据暂按建议执行) |

### 阶段 3–5：排版、叠加与烧录（`output` / `typeset` / `burn`）

| 旋钮 / 行为 | 现行默认 | 一句话依据 | 日志 |
| --- | --- | --- | --- |
| 不给预设时出什么 | `default`：主轨叠加 `<stem>.ass`（+ 字幕稿）、全部轨叠加 `<stem>-all.ass`（+ 字幕稿）、主轨 SRT `<stem>.srt`；文件名只看取了什么（stem 是 `<tag>[-<lang>]`）；`--burn` 只烧主轨那份，出 `x.burn.mp4`；打字机的半截门按条目性质、所有预设一样；naninovel 推荐 `default` + `lang=cn` | 用户不用先知道有哪些预设，主轨外的字也出；同名即同一批条目 | [1.107](defaults-log.md#1107-不给预设时一次出齐主轨全部轨与-srt文件名只看内容2026-12-16owner-定) |
| 译文分行、摆行与字号 | 照剧本换行 + 文本框画像折行/摆行/定字号；条目证据优先于区域画像；英文按英文版 `latin_em` | 还原目标语言版真实排版，不按原文框数硬切词 | [1.75](defaults-log.md#175-叠加的正文译文照剧本换行按匹配器量的文本框画像折行摆行定字号2026-11-09-owner-定方向)、[1.76](defaults-log.md#176-英文译文按这款游戏英文版的字宽定字号折行2026-11-10owner-交给维护者按已有决策思路推)、[1.91](defaults-log.md#191-叠加排版条目自己的证据和区域画像矛盾时按条目算2026-12-07owner-定) |
| 竖排与拉丁字体 | 竖排自动识别、按列聚排；横排拉丁默认随包 `Barlow Condensed` | 支持竖排原文，窄体避免英文冲出原列宽 | [1.80](defaults-log.md#180-竖排文字竖条框两种读法都读列按列聚和排静态-ui-要同一句一直在2026-11-23owner-要的功能)、[1.87](defaults-log.md#187-竖排列排成横排时的拉丁字体随包的-barlow-condensed2026-12-05) |
| 倾斜的字 | 默认开：事件带检测四点框的 `rbox`，整块按它的角度（长边平方加权）转；首尾高差（最长那行的长边 × tan 角度，取绝对值）不到 max(6 px, 0.2 × 行高) 的当 0；行框摆正、底板跟着转并每边多扩 2 px，打字机行用 `\fscx` 随字变长；阶段 5 抹"转过的矩形 ∩ 外接正框"的多边形；竖排列整组转；《魔裁》辩论屏照剧本角；正文 / extra 不转 | 检测器原生给角度；假倾斜（大号首字、大写和下伸字母把框带斜）的首尾高差只占行高一小部分、和行长无关，真倾斜随行长涨；转过的底板多扩 2 px 后漏字和外接正框一样；多边形擦除在绝区零 s3 上抹的面积是外接正框的 0.66 | [1.99](defaults-log.md#199-倾斜的字按检测框的角度转默认对所有素材开2026-12-13owner-定方向阈值暂按建议执行)、[1.100](defaults-log.md#1100-倾斜的门槛按行高定转过的底板多扩随字变长阶段-5-按多边形抹2026-12-13owner-定数值暂按建议执行) |
| 底板、边距、打字机与取色 | 底板近黑、不透明度 94%，盖原文和译文、逐行；`plate_src=erase` 时只记擦除范围、译文不垫底（开时 30%）；边距 `2 px + 0.05×字号`；主轨外过半截才判打字机；`plate_color` 默认关 | 94% 透出的原文不碍读；抹过原文后底下没有要遮的字；边距随字号缩放；取色开销高且默认近黑底已够用 | [1.61](defaults-log.md#161-叠加底板取画面背景色plate_color默认关2026-10-22-定默认开2026-10-31-owner-改回默认关)、[1.97](defaults-log.md#197-底板拆成原文--译文--形状默认不透明度-94抹原文后译文底板默认关2026-12-12owner-定)、[1.77](defaults-log.md#177-底板边距按字号2-px--005-个字宽2026-11-10-owner-定)、[1.86](defaults-log.md#186-主轨外的字要读到过半截才判打字机2026-12-05owner-定范围和方向) |
| 阶段 5 的进程优先级 | 整步不碰 GPU 时整步降到低于正常；用到 GPU 时只降搜质量值的纯 CPU 子进程 | 吃满 CPU 的让路，喂 GPU 的那一路不让 | [1.101](defaults-log.md#1101-吃满-cpu又没有-gpu-的活在等的步骤降到低于正常的优先级2026-12-13owner-定范围暂按建议执行) |
| 阶段 5 烧录与修补 | 默认底板烧录；`--inpaint` 用 LaMa 整块窄底板（速度档 / `hq` 档）；编码自动顺序 `H.265 硬件 → H.264 硬件 → libx264`（NVENC CQ 26 / libx264 CRF 14，≥30 min 按 VMAF 95 搜）。Apple silicon 上 `auto` 落到 libx264，VideoToolbox 只能指定（`-q:v` 72，越大画质越高）；修补走 CoreML | 换模型与只抹字形均未胜过整块窄底板 + LaMa；VideoToolbox 同画质文件比 libx264 大、CoreML 修补和 CPU EP 在两把尺上读数相同 | [1.70](defaults-log.md#170-阶段-5-的默认烧录路线编码质量修补两档2026-10-31)、[3.2](defaults-log.md#32-阶段-5-的修补换模型换抹的范围2026-12-05不采纳)、[1.105](defaults-log.md#1105-apple-silicon-上阶段-5-默认仍用-libx264videotoolbox-编码只能指定-qv-默认-722026-12-16owner-定mac-accel-计划)、[1.106](defaults-log.md#1106-apple-silicon-上阶段-5-的修补走-coreml2026-12-16暂按建议执行mac-accel-计划) |

---

## 未采纳实验与全局教训

- **量过之后没有采纳的实验**（避免反复重试死路）：[defaults-log.md §3](defaults-log.md#3-量过之后没有采纳的)
- **历史待定项与已删旋钮**：[defaults-log.md §4](defaults-log.md#4-还没定的旋钮在默认关等证据)
- **贯穿全局的教训**（主轨换区域与解耦）：[defaults-log.md §5](defaults-log.md#5-一条贯穿全局的教训)
